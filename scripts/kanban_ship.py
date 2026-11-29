#!/usr/bin/env python3
"""kanban_ship.py — release-coupled board reconciliation for BOARD-CURRENCY-1.

Two responsibilities:

1. **Validation** (pre-push): given a set of card IDs, verify every ID exists
   in ``docs/planning/kanban.data.yaml``. Missing IDs are printed and a
   non-zero exit code is returned so ``deploy.sh`` can REFUSE before it has
   pushed anything. Also exposes a candidates listing (in_progress + review)
   for the "you forgot --cards" error message.

2. **Mutation** (post-push): for each supplied card ID, set
   ``status: shipped_organic`` and ``shipped_version: v<version>``, and bump
   ``meta.last_reconciled`` to today. Writes atomically via a temp file that
   is re-parsed before rename, so a corrupting write aborts the WRITE (not
   the deploy). Per the BOARD-CURRENCY-1 safety constraint, callers that
   invoke this AFTER the push must never exit non-zero on failure — this
   module returns rc>0 but deploy.sh wraps the call.

Usage:
    kanban_ship.py list-candidates [--file PATH]
    kanban_ship.py validate ID[,ID...] [--file PATH]
    kanban_ship.py mark-shipped ID[,ID...] --version X.Y.Z [--file PATH] [--today YYYY-MM-DD]
"""

from __future__ import annotations

import argparse
import json
import datetime as _dt
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Iterable

import yaml

# libyaml's C loader when available: same SafeLoader constructors/resolvers, ~10x
# faster scanner/parser on the 20k-line board (TEST-STRATEGY-REARCH-1 runtime).
_YAML_SAFE_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def _yaml_safe_load(stream):
    return yaml.load(stream, Loader=_YAML_SAFE_LOADER)  # noqa: S506 - safe loader

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_YAML = REPO_ROOT / "docs" / "planning" / "kanban.data.yaml"

# Statuses that make a card a legitimate "you shipped this" candidate.
CANDIDATE_STATUSES = ("in_progress", "review")


# ---------------------------------------------------------------------------
# Pure functions — the meat of the helper, exercised by unit tests.
# ---------------------------------------------------------------------------


def load_board(path: Path) -> dict:
    """Load the kanban YAML. Raises on parse error — callers decide."""
    with open(path, "r", encoding="utf-8") as fh:
        data = _yaml_safe_load(fh)
    if not isinstance(data, dict) or "cards" not in data:
        raise ValueError(f"{path}: not a valid kanban board (missing 'cards')")
    return data


def all_card_ids(board: dict) -> list[str]:
    return [str(c.get("id")) for c in board.get("cards", []) if c.get("id")]


def candidate_cards(board: dict) -> list[dict]:
    """Cards eligible to be marked shipped: in_progress or review."""
    return [
        c for c in board.get("cards", [])
        if c.get("status") in CANDIDATE_STATUSES
    ]


def validate_ids(board: dict, ids: Iterable[str]) -> list[str]:
    """Return the subset of *ids* that are NOT present on the board."""
    known = set(all_card_ids(board))
    return [i for i in ids if i not in known]


# ---------------------------------------------------------------------------
# Arc-close gate (ARC-CLOSE-GATE-1, operator-coined 2026-10-14): shipping part
# of an arc must not silently leave its siblings open. Siblings = cards that
# share a non-empty `batch` with a shipped card, share or point at its
# `links.parent`, or are joined by `sibling_of`. An open sibling (any status
# other than done / shipped_organic / parked) that is neither in this ship nor
# explicitly cut with a reason blocks the deploy.
# ---------------------------------------------------------------------------

ARC_CLOSED_STATUSES = ("done", "shipped_organic", "parked")


def _as_list(v) -> list[str]:
    if not v:
        return []
    if isinstance(v, (list, tuple)):
        return [str(x) for x in v if x]
    return [str(v)]


def _arc_keys(card: dict) -> tuple[str, list[str], list[str]]:
    links = card.get("links") if isinstance(card.get("links"), dict) else {}
    batch = str(card.get("batch") or "").strip()
    parents = _as_list(links.get("parent")) + _as_list(card.get("parent"))
    sibs = _as_list(links.get("sibling_of")) + _as_list(card.get("sibling_of"))
    return batch, parents, sibs


def open_arc_siblings(board: dict, ids: Iterable[str]) -> dict[str, list[str]]:
    """Return {open_sibling_id: [shipped ids it is an arc-sibling of]}."""
    ship = set(ids)
    cards = [c for c in board.get("cards", []) if c.get("id")]
    by_id = {str(c["id"]): c for c in cards}
    out: dict[str, list[str]] = {}
    for sid in ship:
        sc = by_id.get(sid)
        if sc is None:
            continue
        s_batch, s_parents, s_sibs = _arc_keys(sc)
        for c in cards:
            cid = str(c["id"])
            if cid in ship or c.get("status") in ARC_CLOSED_STATUSES:
                continue
            batch, parents, sibs = _arc_keys(c)
            related = (
                (s_batch and batch == s_batch)
                or sid in parents
                or cid in s_parents
                or bool(set(parents) & set(s_parents))
                or sid in sibs
                or cid in s_sibs
            )
            if related:
                out.setdefault(cid, []).append(sid)
    return out


def parse_arc_cuts(raw: str) -> dict[str, str]:
    """`ID:reason;ID:reason` -> {ID: reason}. Empty reasons are dropped."""
    cuts: dict[str, str] = {}
    for part in (raw or "").split(";"):
        if ":" not in part:
            continue
        cid, reason = part.split(":", 1)
        cid, reason = cid.strip(), reason.strip()
        if cid and reason:
            cuts[cid] = reason
    return cuts


def record_arc_cuts_text(source: str, cuts: dict[str, str], version: str) -> str:
    """Insert `arc_cut_<ver>: "<reason>"` right after each cut card's id line."""
    ver = (version if version.startswith("v") else f"v{version}").replace(".", "_")
    lines = source.splitlines(keepends=True)
    for cid, start, _end in reversed(_find_card_blocks(lines)):
        if cid in cuts:
            if _is_flow_line(lines[start]):
                edited = _edit_flow_card_line(lines[start], {f"arc_cut_{ver}": cuts[cid]})
                if edited is not None:
                    lines[start] = edited
                else:  # review LOW-2: never skip silently
                    print(f"WARN: arc cut NOT recorded on {cid} (card text the writer "
                          "cannot edit)", file=sys.stderr)
                continue
            reason = cuts[cid].replace("\\", "\\\\").replace('"', '\\"')
            lines.insert(start + 1, f'  arc_cut_{ver}: "{reason}"\n')
    return "".join(lines)


def mark_shipped(
    board: dict,
    ids: Iterable[str],
    version: str,
    today: str,
) -> tuple[dict, list[str]]:
    """Return a mutated copy of *board* with the named cards marked shipped.

    Returns (mutated_board, unknown_ids). If any id is unknown, the mutation
    is applied to the recognised ones anyway and the unknowns are returned so
    the caller can decide (deploy.sh calls validate first, so at this stage
    unknowns should be impossible).
    """
    unknown: list[str] = []
    id_set = set(ids)
    ver = version if version.startswith("v") else f"v{version}"
    known = set(all_card_ids(board))
    for i in id_set:
        if i not in known:
            unknown.append(i)

    for card in board.get("cards", []):
        if card.get("id") in id_set:
            card["status"] = "shipped_organic"
            card["shipped_version"] = ver

    meta = board.setdefault("meta", {})
    meta["last_reconciled"] = today

    return board, unknown


# ---------------------------------------------------------------------------
# H1 FIX — textual (line-anchored) edit path.
#
# The prior implementation round-tripped the whole board through
# ``yaml.safe_dump``, which reflowed every card's hand-authored prose at
# ~80 columns (1296 → 1455 lines measured on the real board). The file's
# readability IS the point, so the writer edits TEXT and only PARSES to
# validate. Rules:
#   * Cards begin with ``- id: <ID>`` at column 0. A card block runs up to
#     the next ``- id:`` at column 0, or the next top-level key (``[a-z]``
#     at column 0), or EOF.
#   * ``status:`` inside a card is a 2-space-indented line; we replace it
#     in place preserving indentation.
#   * ``shipped_version:`` is inserted immediately after ``status:`` if
#     absent, or replaced in place if present (idempotent — re-shipping
#     the same card must not duplicate the key).
#   * ``meta.last_reconciled`` sits at 2-space indent inside the top-level
#     ``meta:`` block; both quoted ('YYYY-MM-DD') and unquoted forms
#     preserved by matching the existing value's quoting style.
#   * Everything else stays byte-identical.
# ---------------------------------------------------------------------------


_CARD_START_RE = re.compile(r"^- id:\s*(\S+)\s*$")
# KANBAN-SHIP-FLOW-CARDS-1: one-line flow-mapping cards, e.g.
#   - {"id": "CARD-1", "title": "...", "status": "review", ...}
# Before this, such a line was folded into the PREVIOUS block card's range and
# mark-shipped skipped it silently (four shipped cards stayed in review).
_FLOW_CARD_START_RE = re.compile(r"""^- \{\s*["']?id["']?\s*:\s*["']?([^"',}\s]+)""")


def _is_flow_line(line: str) -> bool:
    return line.startswith("- {")


def _edit_flow_card_line(line: str, updates: dict) -> str | None:
    """Return *line* with *updates* applied to its flow mapping, or None.

    The card must be a complete single-line mapping (the format the board
    writers emit); anything else returns None so the caller reports it
    instead of corrupting the file. Re-emitted as one JSON line, which is
    valid YAML flow style and matches how these lines are written.
    """
    body = line.rstrip("\n")
    try:
        card = _yaml_safe_load(body[2:])
    except yaml.YAMLError:
        return None
    if not isinstance(card, dict) or "id" not in card:
        return None
    card.update(updates)
    nl = "\n" if line.endswith("\n") else ""
    return "- " + json.dumps(card, ensure_ascii=False, default=str) + nl
_TOPLEVEL_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*:")
_STATUS_LINE_RE = re.compile(r"^(?P<indent>  )status:\s*(?P<val>\S+)\s*$")
_SHIPVER_LINE_RE = re.compile(r"^(?P<indent>  )shipped_version:\s*(?P<val>\S.*)$")
_META_LR_RE = re.compile(
    r"^(?P<indent>  )last_reconciled:\s*(?P<q>['\"]?)(?P<val>[^'\"\n]+)(?P=q)\s*$"
)


def _find_card_blocks(lines: list[str]) -> list[tuple[str, int, int]]:
    """Return [(card_id, start_idx, end_idx_exclusive), ...] for every card.

    A card block starts on its ``- id:`` line and ends at the next card OR
    the next top-level key OR EOF. Only lines *between* ``cards:`` and the
    next top-level key are considered.
    """
    blocks: list[tuple[str, int, int]] = []
    n = len(lines)
    # Find the cards: section boundaries.
    cards_start = None
    cards_end = n
    for i, line in enumerate(lines):
        if line.rstrip("\n") == "cards:":
            cards_start = i + 1
            break
    if cards_start is None:
        return blocks
    for j in range(cards_start, n):
        line = lines[j]
        # A top-level key that is not a card start ends the cards section.
        if line and line[0] not in " \t" and not line.startswith("- "):
            if _TOPLEVEL_KEY_RE.match(line):
                cards_end = j
                break

    # Walk the cards section collecting card start lines.
    starts: list[tuple[str, int]] = []
    for j in range(cards_start, cards_end):
        stripped = lines[j].rstrip("\n")
        m = _CARD_START_RE.match(stripped) or _FLOW_CARD_START_RE.match(stripped)
        if m:
            starts.append((m.group(1), j))
    for k, (cid, s) in enumerate(starts):
        e = starts[k + 1][1] if k + 1 < len(starts) else cards_end
        blocks.append((cid, s, e))
    return blocks


def mark_shipped_text(
    source: str,
    ids: Iterable[str],
    version: str,
    today: str,
) -> tuple[str, list[str]]:
    """Textual, byte-preserving edit of the kanban YAML.

    Mutates ONLY the target ``status:`` / ``shipped_version:`` lines inside
    the named card blocks, and the ``meta.last_reconciled`` line. Returns
    (new_text, unknown_ids).
    """
    ver = version if version.startswith("v") else f"v{version}"
    id_set = set(ids)
    # Keep the trailing newline structure identical: splitlines(keepends=True).
    lines = source.splitlines(keepends=True)

    # --- meta.last_reconciled --------------------------------------------
    # Scoped to the top-level meta: block (from `meta:` at col 0 to next
    # top-level key). Preserve the existing quote style if any.
    in_meta = False
    for i, line in enumerate(lines):
        stripped = line.rstrip("\n")
        if stripped == "meta:":
            in_meta = True
            continue
        if in_meta:
            if stripped and stripped[0] not in " \t":
                # Exited meta block.
                break
            m = _META_LR_RE.match(stripped)
            if m:
                q = m.group("q") or ""
                nl = "\n" if line.endswith("\n") else ""
                lines[i] = f"{m.group('indent')}last_reconciled: {q}{today}{q}{nl}"
                break

    # --- per-card status + shipped_version --------------------------------
    blocks = _find_card_blocks(lines)
    known = {cid for cid, _, _ in blocks}
    unknown = [i for i in id_set if i not in known]
    # Known ids whose card could not be edited are reported with the
    # unknowns, so the caller warns instead of claiming success.
    unedited: list[str] = []

    # Process from the end of the file backwards so insertions do not
    # shift earlier block indexes.
    for cid, start, end in reversed(blocks):
        if cid not in id_set:
            continue
        if _is_flow_line(lines[start]):
            edited = None
            # review LOW-1: trailing blank / comment lines do not make a
            # one-line card multi-line.
            if all(not l.strip() or l.lstrip().startswith("#") for l in lines[start + 1:end]):
                edited = _edit_flow_card_line(
                    lines[start], {"status": "shipped_organic", "shipped_version": ver}
                )
            if edited is None:
                unedited.append(cid)
            else:
                lines[start] = edited
            continue
        status_idx = None
        shipver_idx = None
        indent = "  "
        for j in range(start, end):
            stripped = lines[j].rstrip("\n")
            m_s = _STATUS_LINE_RE.match(stripped)
            if m_s and status_idx is None:
                status_idx = j
                indent = m_s.group("indent")
                continue
            m_v = _SHIPVER_LINE_RE.match(stripped)
            if m_v and shipver_idx is None:
                shipver_idx = j
        if status_idx is None:
            # No plain `status:` line (quoted or exotic form) — skip rather
            # than corrupt, and REPORT it (it used to be silent).
            unedited.append(cid)
            continue
        nl = "\n" if lines[status_idx].endswith("\n") else ""
        lines[status_idx] = f"{indent}status: shipped_organic{nl}"
        ship_line = f"{indent}shipped_version: {ver}{nl}"
        if shipver_idx is not None:
            lines[shipver_idx] = ship_line
        else:
            lines.insert(status_idx + 1, ship_line)

    return "".join(lines), unknown + sorted(unedited)


def _validate_text_as_board(text: str) -> None:
    """Parse *text* and confirm it is a well-formed kanban board.

    Raises ValueError on any structural regression. Used by
    ``atomic_write_yaml`` to abort a corrupting write BEFORE it clobbers
    the original file.
    """
    parsed = _yaml_safe_load(text)
    if not isinstance(parsed, dict) or "cards" not in parsed:
        raise ValueError("post-write verify: YAML no longer a valid kanban board")
    if not isinstance(parsed["cards"], list):
        raise ValueError("post-write verify: 'cards' is not a list")


def atomic_write_yaml(path: Path, text: str) -> None:
    """Write *text* to *path* atomically after validating it parses as YAML.

    Text-in / text-out: no dict serialisation, so hand-authored prose is
    preserved byte-identical outside the edited lines. If the temp file
    cannot be re-parsed as a valid kanban board, the temp file is removed
    and the original *path* is left untouched.
    """
    tmp_fd, tmp_path = tempfile.mkstemp(
        prefix=path.name + ".", suffix=".tmp", dir=str(path.parent)
    )
    tmp = Path(tmp_path)
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        # Re-read from disk to validate exactly what will be renamed into place.
        with open(tmp, "r", encoding="utf-8") as fh:
            _validate_text_as_board(fh.read())
        os.replace(tmp, path)
    except Exception:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
        raise


# ---------------------------------------------------------------------------
# CLI plumbing.
# ---------------------------------------------------------------------------


def _split_ids(raw: str) -> list[str]:
    return [x.strip() for x in raw.split(",") if x.strip()]


def cmd_list_candidates(args: argparse.Namespace) -> int:
    board = load_board(Path(args.file))
    cands = candidate_cards(board)
    if not cands:
        print("(no cards currently in_progress or review)")
        return 0
    for c in cands:
        print(f"  {c.get('id')}  [{c.get('status')}]  {c.get('title', '')}")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    board = load_board(Path(args.file))
    ids = _split_ids(args.ids)
    if not ids:
        print("ERROR: no card IDs supplied", file=sys.stderr)
        return 2
    missing = validate_ids(board, ids)
    if missing:
        print(
            "ERROR: unknown card ID(s): " + ", ".join(missing),
            file=sys.stderr,
        )
        return 1
    return 0


def cmd_mark_shipped(args: argparse.Namespace) -> int:
    path = Path(args.file)
    ids = _split_ids(args.ids)
    if not ids:
        print("ERROR: no card IDs supplied", file=sys.stderr)
        return 2
    today = args.today or _dt.date.today().isoformat()
    # Load to validate ID membership up front (deploy.sh validates before push
    # too — this is defence in depth for direct CLI use).
    board = load_board(path)
    known = set(all_card_ids(board))
    unknown_upfront = [i for i in ids if i not in known]
    original_text = path.read_text(encoding="utf-8")
    new_text, unknown = mark_shipped_text(original_text, ids, args.version, today)
    # Combine unknowns from both surfaces (dict + text) for reporting.
    for u in unknown_upfront:
        if u not in unknown:
            unknown.append(u)
    if unknown:
        print(
            "WARN: card(s) NOT marked shipped (unknown id, or card text the writer cannot edit): " + ", ".join(unknown),
            file=sys.stderr,
        )
    atomic_write_yaml(path, new_text)
    print(
        f"kanban_ship: marked {len(ids) - len(unknown)} card(s) shipped_organic "
        f"at v{args.version.lstrip('v')}; meta.last_reconciled={today}"
    )
    return 0


def cmd_arc_check(args: argparse.Namespace) -> int:
    board = load_board(Path(args.file))
    ids = _split_ids(args.ids)
    cuts = parse_arc_cuts(args.cut or "")
    open_sibs = open_arc_siblings(board, ids)
    uncovered = {k: v for k, v in open_sibs.items() if k not in cuts}
    if not uncovered:
        if cuts:
            print(f"arc-check: {len(cuts)} sibling(s) cut with a reason; arc closed.")
        return 0
    by_id = {str(c.get("id")): c for c in board.get("cards", [])}
    print("ERROR: shipping part of an arc leaves open sibling card(s) (ARC-CLOSE-GATE-1):",
          file=sys.stderr)
    for cid, of in sorted(uncovered.items()):
        c = by_id.get(cid, {})
        print(f"  {cid}  [{c.get('status')}]  sibling of {', '.join(of)}  — {c.get('title', '')}",
              file=sys.stderr)
    print('  Ship them in this release (--cards), park them with a trigger, or cut them:\n'
          '  --arc-cut "ID:reason;ID:reason"  (the reason is written onto the card).',
          file=sys.stderr)
    return 1


def cmd_record_arc_cuts(args: argparse.Namespace) -> int:
    path = Path(args.file)
    cuts = parse_arc_cuts(args.cut)
    if not cuts:
        return 0
    new_text = record_arc_cuts_text(path.read_text(encoding="utf-8"), cuts, args.version)
    atomic_write_yaml(path, new_text)
    print(f"kanban_ship: recorded arc cut on {len(cuts)} card(s)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list-candidates", help="print in_progress + review cards")
    p_list.add_argument("--file", default=str(DEFAULT_YAML))
    p_list.set_defaults(func=cmd_list_candidates)

    p_val = sub.add_parser("validate", help="verify card IDs exist on the board")
    p_val.add_argument("ids")
    p_val.add_argument("--file", default=str(DEFAULT_YAML))
    p_val.set_defaults(func=cmd_validate)

    p_mark = sub.add_parser("mark-shipped", help="mark cards shipped_organic + bump last_reconciled")
    p_mark.add_argument("ids")
    p_mark.add_argument("--version", required=True)
    p_mark.add_argument("--file", default=str(DEFAULT_YAML))
    p_mark.add_argument("--today", default=None, help="override today (YYYY-MM-DD) for tests")
    p_mark.set_defaults(func=cmd_mark_shipped)

    p_arc = sub.add_parser("arc-check", help="refuse if shipped cards leave open arc siblings")
    p_arc.add_argument("ids")
    p_arc.add_argument("--cut", default="", help='"ID:reason;ID:reason"')
    p_arc.add_argument("--file", default=str(DEFAULT_YAML))
    p_arc.set_defaults(func=cmd_arc_check)

    p_rec = sub.add_parser("record-arc-cuts", help="write arc_cut_<ver> reasons onto cut cards")
    p_rec.add_argument("--cut", required=True)
    p_rec.add_argument("--version", required=True)
    p_rec.add_argument("--file", default=str(DEFAULT_YAML))
    p_rec.set_defaults(func=cmd_record_arc_cuts)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
