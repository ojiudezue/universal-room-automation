"""Tests for scripts/kanban_ship.py — BOARD-CURRENCY-1 rung 1 helper.

Exercised as pure logic (no shelling out). Six behaviors from the card are
covered, each with a NAMED test the mutation drill can point at:

  (a) refuses with no --cards        → covered indirectly via CLI validate rc
  (b) refuses on unknown card ID     → test_validate_rejects_unknown_id
  (c) --no-cards proceeds + logs     → deploy.sh integration (bash-level)
  (d) named cards get shipped_organic + shipped_version + last_reconciled bumped
                                       → test_mark_shipped_updates_status_version_and_meta
  (e) simulated write failure warns + exits 0
                                       → deploy.sh wrapper behavior; helper's
                                         atomic-write property is tested in
                                         test_atomic_write_aborts_on_corruption
  (f) YAML-corrupting write aborts write only
                                       → test_atomic_write_aborts_on_corruption
"""

from __future__ import annotations

import difflib
import shutil
import sys
from pathlib import Path

import pytest
import yaml

# libyaml's C loader when available: same SafeLoader constructors/resolvers, ~10x
# faster scanner/parser on the 20k-line board (TEST-STRATEGY-REARCH-1 runtime).
_YAML_SAFE_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def _yaml_safe_load(stream):
    return yaml.load(stream, Loader=_YAML_SAFE_LOADER)  # noqa: S506 - safe loader

# The helper lives under scripts/, not on the default test path. Import it
# by prepending the repo's scripts/ dir — mirrors how scripts/probes/ tests
# reach their subjects.
REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import kanban_ship  # noqa: E402


LIVE_BOARD = REPO_ROOT / "docs" / "planning" / "kanban.data.yaml"


@pytest.fixture
def board_copy(tmp_path: Path) -> Path:
    """A private mutable copy of the live board — never touch the real file."""
    dst = tmp_path / "kanban.data.yaml"
    shutil.copy(LIVE_BOARD, dst)
    return dst


# ---------------------------------------------------------------------------
# Loader + validator
# ---------------------------------------------------------------------------


def test_load_board_returns_dict_with_cards(board_copy: Path) -> None:
    board = kanban_ship.load_board(board_copy)
    assert isinstance(board, dict)
    assert "cards" in board
    assert len(kanban_ship.all_card_ids(board)) > 0


def test_validate_rejects_unknown_id(board_copy: Path) -> None:
    """(b) unknown IDs are surfaced BEFORE any mutation. deploy.sh keys off
    the non-empty return list to refuse pre-push."""
    board = kanban_ship.load_board(board_copy)
    missing = kanban_ship.validate_ids(board, ["BOARD-CURRENCY-1", "DEFINITELY-NOT-A-CARD"])
    assert missing == ["DEFINITELY-NOT-A-CARD"]


def test_validate_accepts_known_id(board_copy: Path) -> None:
    board = kanban_ship.load_board(board_copy)
    assert kanban_ship.validate_ids(board, ["BOARD-CURRENCY-1"]) == []


def test_candidate_cards_are_in_progress_or_review(board_copy: Path) -> None:
    board = kanban_ship.load_board(board_copy)
    for c in kanban_ship.candidate_cards(board):
        assert c["status"] in kanban_ship.CANDIDATE_STATUSES


# ---------------------------------------------------------------------------
# Mutation
# ---------------------------------------------------------------------------


def test_mark_shipped_updates_status_version_and_meta(board_copy: Path) -> None:
    """(d) the load-bearing write. Named cards get status + shipped_version;
    meta.last_reconciled bumped to today (injected)."""
    board = kanban_ship.load_board(board_copy)
    # Pick any two known IDs deterministically.
    ids = kanban_ship.all_card_ids(board)[:2]
    mutated, unknown = kanban_ship.mark_shipped(board, ids, "5.99.0", "2026-08-09")
    assert unknown == []
    hit = {c["id"]: c for c in mutated["cards"] if c["id"] in ids}
    for cid in ids:
        assert hit[cid]["status"] == "shipped_organic", cid
        assert hit[cid]["shipped_version"] == "v5.99.0", cid
    assert mutated["meta"]["last_reconciled"] == "2026-08-09"


def test_mark_shipped_preserves_untouched_cards(board_copy: Path) -> None:
    board = kanban_ship.load_board(board_copy)
    all_ids = kanban_ship.all_card_ids(board)
    target = all_ids[0]
    untouched_ids = all_ids[1:]
    pre = {c["id"]: dict(c) for c in board["cards"] if c["id"] in untouched_ids}
    mutated, _ = kanban_ship.mark_shipped(board, [target], "9.9.9", "2026-08-09")
    post = {c["id"]: c for c in mutated["cards"] if c["id"] in untouched_ids}
    for cid in untouched_ids:
        assert post[cid].get("status") == pre[cid].get("status")
        assert post[cid].get("shipped_version") == pre[cid].get("shipped_version")


def test_mark_shipped_version_prefix_is_normalised(board_copy: Path) -> None:
    board = kanban_ship.load_board(board_copy)
    target = kanban_ship.all_card_ids(board)[0]
    mutated, _ = kanban_ship.mark_shipped(board, [target], "v1.2.3", "2026-08-09")
    hit = next(c for c in mutated["cards"] if c["id"] == target)
    assert hit["shipped_version"] == "v1.2.3"  # not "vv1.2.3"


# ---------------------------------------------------------------------------
# Atomic write
# ---------------------------------------------------------------------------


def test_atomic_write_roundtrip(board_copy: Path) -> None:
    original = board_copy.read_text(encoding="utf-8")
    board = kanban_ship.load_board(board_copy)
    target = kanban_ship.all_card_ids(board)[0]
    new_text, unknown = kanban_ship.mark_shipped_text(
        original, [target], "5.99.0", "2026-08-09"
    )
    assert unknown == []
    kanban_ship.atomic_write_yaml(board_copy, new_text)

    reloaded = _yaml_safe_load(board_copy.read_text())
    assert reloaded["meta"]["last_reconciled"] == "2026-08-09"
    hit = next(c for c in reloaded["cards"] if c["id"] == target)
    assert hit["status"] == "shipped_organic"
    assert hit["shipped_version"] == "v5.99.0"


def test_atomic_write_aborts_on_corruption(board_copy: Path) -> None:
    """(f) if the temp file cannot round-trip as a valid kanban board, the
    write aborts and the ORIGINAL file is untouched. deploy.sh treats this as
    a warning, not a deploy abort."""
    original_bytes = board_copy.read_bytes()

    # Corrupt text that safe_load will parse as something other than a board.
    corrupt = "just: a: scalar\n"
    with pytest.raises(Exception):
        kanban_ship.atomic_write_yaml(board_copy, corrupt)

    # Original file survived.
    assert board_copy.read_bytes() == original_bytes
    # No leftover .tmp files.
    leftovers = list(board_copy.parent.glob(f"{board_copy.name}.*.tmp"))
    assert leftovers == [], f"stale temp files: {leftovers}"


# ---------------------------------------------------------------------------
# H1 — REAL board round-trip preserves hand-authored prose byte-for-byte
# outside the edited lines.
# ---------------------------------------------------------------------------


def _card_has_key(text: str, cid: str, key: str) -> bool:
    """Does card `cid`'s block already carry `  <key>:`? (living-board aware)."""
    import re as _re
    m = _re.search(rf"^- id: {_re.escape(cid)}\n(.*?)(?=^- id: |^\S)", text, _re.M | _re.S)
    return bool(m and _re.search(rf"^  {_re.escape(key)}:", m.group(1), _re.M))


def _card_has_status(board_path: Path, card_id: str) -> bool:
    text = board_path.read_text(encoding="utf-8")
    in_card = False
    for line in text.splitlines():
        if line.startswith("- id: "):
            in_card = line.split(":", 1)[1].strip() == card_id
            continue
        if in_card and line.startswith("  status:"):
            return True
        if in_card and line.startswith("- id: "):
            in_card = False
    return False


def test_real_board_textual_edit_minimal_diff(board_copy: Path) -> None:
    """H1: mutation of the REAL board must change ONLY the target lines.

    Prior implementation (yaml.safe_dump round-trip) rewrote every card's
    hand-authored prose. This test pins the property that the writer touches
    only status/shipped_version on named cards and meta.last_reconciled.
    """
    original = board_copy.read_text(encoding="utf-8")
    board = kanban_ship.load_board(board_copy)
    # Pick two known cards that HAVE a plain `  status:` line so we can
    # deterministically account for the diff.
    # Only cards not already shipped_organic: marking an already-shipped card
    # replaces its status with an identical line (no diff), which would make
    # the count arithmetic state-dependent in yet another way.
    targets = [c["id"] for c in board["cards"]
               if _card_has_status(board_copy, c["id"])
               and c.get("status") != "shipped_organic"][:2]
    assert len(targets) == 2, "need two cards with plain status: lines to run this test"

    new_text, unknown = kanban_ship.mark_shipped_text(
        original, targets, "5.99.0", "2099-12-31"
    )
    assert unknown == []

    # Structural: still a valid board with expected mutations.
    parsed = _yaml_safe_load(new_text)
    assert str(parsed["meta"]["last_reconciled"]) == "2099-12-31"
    for cid in targets:
        card = next(c for c in parsed["cards"] if c["id"] == cid)
        assert card["status"] == "shipped_organic"
        assert card["shipped_version"] == "v5.99.0"

    # Line-count invariant, derived from CURRENT board state rather than a
    # frozen snapshot (2026-08-11 lesson: pinning exact counts to a specific
    # card's status broke the moment the deploy gate legitimately shipped
    # that card — a living document invalidates snapshot oracles):
    #   per target: 1 status line REPLACED (+1/-1)
    #     + shipped_version INSERTED (+1) if absent, else REPLACED (+1/-1)
    #   + meta.last_reconciled REPLACED (+1/-1).
    inserts = sum(
        0 if _card_has_key(original, cid, "shipped_version") else 1
        for cid in targets
    )
    exp_plus = len(targets) * 2 + 1          # status + shipped_version + meta
    exp_minus = len(targets) + (len(targets) - inserts) + 1
    orig_lines = original.splitlines()
    new_lines = new_text.splitlines()
    delta = len(new_lines) - len(orig_lines)
    assert delta == inserts, f"expected +{inserts} lines, got {delta}"

    # Strict diff: only the exact edited lines differ. No prose reflow.
    diff = list(difflib.unified_diff(orig_lines, new_lines, n=0, lineterm=""))
    plus = [l for l in diff if l.startswith("+") and not l.startswith("+++")]
    minus = [l for l in diff if l.startswith("-") and not l.startswith("---")]
    assert len(plus) == exp_plus, f"expected {exp_plus} added, got {len(plus)}:\n" + "\n".join(plus)
    assert len(minus) == exp_minus, f"expected {exp_minus} removed, got {len(minus)}:\n" + "\n".join(minus)
    for l in plus:
        assert (
            "status: shipped_organic" in l
            or "shipped_version: v5.99.0" in l
            or "last_reconciled: " in l
        ), f"unexpected added line: {l!r}"


def test_real_board_idempotent_reship(board_copy: Path) -> None:
    """Re-shipping the same card must NOT duplicate shipped_version."""
    original = board_copy.read_text(encoding="utf-8")
    board = kanban_ship.load_board(board_copy)
    # A card that already carries shipped_version would make the first ship an
    # in-place replace (delta 0), so pick one without it.
    unshipped = {c["id"] for c in _yaml_safe_load(original)["cards"]
                 if "shipped_version" not in c}
    target = next(cid for cid in kanban_ship.all_card_ids(board)
                  if cid in unshipped and _card_has_status(board_copy, cid))
    once, _ = kanban_ship.mark_shipped_text(original, [target], "5.99.0", "2026-08-09")
    twice, _ = kanban_ship.mark_shipped_text(once, [target], "5.99.1", "2026-08-09")
    # Two ships = one insert (first time) + one in-place replace (second time);
    # net line delta over original is +1, not +2.
    assert len(twice.splitlines()) - len(original.splitlines()) == 1
    parsed = _yaml_safe_load(twice)
    card = next(c for c in parsed["cards"] if c["id"] == target)
    assert card["shipped_version"] == "v5.99.1"


# ---------------------------------------------------------------------------
# CLI wrappers (thin — just verify exit codes deploy.sh depends on)
# ---------------------------------------------------------------------------


def test_cli_validate_returns_1_on_unknown(board_copy: Path) -> None:
    rc = kanban_ship.main(["validate", "NOPE-1,ALSO-NOPE", "--file", str(board_copy)])
    assert rc == 1


def test_cli_validate_returns_0_on_known(board_copy: Path) -> None:
    known = kanban_ship.all_card_ids(kanban_ship.load_board(board_copy))[0]
    rc = kanban_ship.main(["validate", known, "--file", str(board_copy)])
    assert rc == 0


def test_cli_list_candidates_runs(board_copy: Path, capsys) -> None:
    rc = kanban_ship.main(["list-candidates", "--file", str(board_copy)])
    assert rc == 0
    # Doesn't crash on the real board — enough for a smoke check.
    capsys.readouterr()


# ---------------------------------------------------------------------------
# ARC-CLOSE-GATE-1 — shipping part of an arc must not leave siblings open.
# ---------------------------------------------------------------------------

def _arc_board() -> dict:
    return {"meta": {}, "cards": [
        {"id": "A-1", "status": "review", "batch": "arc-x"},
        {"id": "A-2", "status": "planned", "batch": "arc-x"},
        {"id": "A-3", "status": "parked", "batch": "arc-x"},
        {"id": "P-1", "status": "review", "links": {"parent": "EPIC-1"}},
        {"id": "P-2", "status": "inbox", "links": {"parent": "EPIC-1"}},
        {"id": "C-1", "status": "in_progress", "links": {"parent": "A-1"}},
        {"id": "S-1", "status": "pre_planning", "links": {"sibling_of": "P-1"}},
        {"id": "LONE", "status": "review"},
        {"id": "DONE-SIB", "status": "done", "batch": "arc-x"},
    ]}


def test_arc_siblings_found_by_batch_parent_and_sibling_of() -> None:
    b = _arc_board()
    assert set(kanban_ship.open_arc_siblings(b, ["A-1"])) == {"A-2", "C-1"}
    assert set(kanban_ship.open_arc_siblings(b, ["P-1"])) == {"P-2", "S-1"}


def test_arc_check_ignores_closed_and_shipped_together() -> None:
    b = _arc_board()
    # parked / done siblings are dispositions, not open work
    assert "A-3" not in kanban_ship.open_arc_siblings(b, ["A-1"])
    assert "DONE-SIB" not in kanban_ship.open_arc_siblings(b, ["A-1"])
    # shipping the whole set clears the gate
    assert kanban_ship.open_arc_siblings(b, ["A-1", "A-2", "C-1"]) == {}
    assert kanban_ship.open_arc_siblings(b, ["LONE"]) == {}


def test_arc_check_cli_refuses_then_passes_with_cut(tmp_path: Path) -> None:
    p = tmp_path / "board.yaml"
    p.write_text(yaml.safe_dump(_arc_board()), encoding="utf-8")
    assert kanban_ship.main(["arc-check", "A-1", "--file", str(p)]) == 1
    assert kanban_ship.main(["arc-check", "A-1", "--file", str(p),
                             "--cut", "A-2:next cycle;C-1:different objective"]) == 0
    # a cut with no reason does not count
    assert kanban_ship.main(["arc-check", "A-1", "--file", str(p),
                             "--cut", "A-2:;C-1:different objective"]) == 1


def test_record_arc_cuts_writes_reason_on_card_only(board_copy: Path) -> None:
    before = board_copy.read_text(encoding="utf-8")
    # Use the first BLOCK-style card: the live board's first card can be a
    # one-line flow card (TEST-SUITE-POLLUTION-AND-STALE-DRILLS-1, 12-10),
    # where the cut rewrites that line instead of adding an indented one.
    # Flow cards are covered by test_record_arc_cuts_on_flow_card_keeps_valid_yaml.
    cid = next(
        (l[len("- id: "):].strip() for l in before.splitlines() if l.startswith("- id: ")),
        None,
    )
    if cid is None:
        pytest.skip("live board has no block-style card")
    after = kanban_ship.record_arc_cuts_text(before, {cid: 'cut "for now"'}, "5.103.57")
    added = [l for l in difflib.ndiff(before.splitlines(), after.splitlines()) if l.startswith("+ ")]
    assert added == ['+   arc_cut_v5_103_57: "cut \\"for now\\""']
    reparsed = _yaml_safe_load(after)
    card = next(c for c in reparsed["cards"] if c["id"] == cid)
    assert card["arc_cut_v5_103_57"] == 'cut "for now"'


# ---------------------------------------------------------------------------
# KANBAN-SHIP-FLOW-CARDS-1: one-line (flow-style) cards
# ---------------------------------------------------------------------------

_MIXED = (
    "meta:\n"
    "  last_reconciled: '2026-11-01'\n"
    "cards:\n"
    "- id: BLOCK-1\n"
    "  title: block card before a flow card\n"
    "  status: review\n"
    '- {"id": "FLOW-1", "title": "flow card", "status": "review", "tier": 1}\n'
    "- id: BLOCK-2\n"
    "  status: inbox\n"
    '- {"id": "FLOW-2", "title": "last flow card", "status": "inbox"}\n'
    "parked:\n"
    "- title: x\n"
)


def _cards(text: str) -> dict:
    return {c["id"]: c for c in _yaml_safe_load(text)["cards"]}


def test_flow_card_is_its_own_block_not_folded_into_previous() -> None:
    blocks = kanban_ship._find_card_blocks(_MIXED.splitlines(keepends=True))
    ids = [cid for cid, _, _ in blocks]
    assert ids == ["BLOCK-1", "FLOW-1", "BLOCK-2", "FLOW-2"]
    spans = {cid: (s, e) for cid, s, e in blocks}
    assert spans["FLOW-1"][1] - spans["FLOW-1"][0] == 1
    assert spans["BLOCK-1"][1] == spans["FLOW-1"][0]


def test_mark_shipped_edits_flow_card() -> None:
    after, unknown = kanban_ship.mark_shipped_text(_MIXED, ["FLOW-1"], "5.108.9", "2026-11-11")
    assert unknown == []
    cards = _cards(after)
    assert cards["FLOW-1"]["status"] == "shipped_organic"
    assert cards["FLOW-1"]["shipped_version"] == "v5.108.9"
    assert cards["FLOW-1"]["tier"] == 1 and cards["FLOW-1"]["title"] == "flow card"
    # neighbours untouched, still one line per flow card
    assert cards["BLOCK-1"]["status"] == "review"
    assert cards["FLOW-2"]["status"] == "inbox"
    assert len(after.splitlines()) == len(_MIXED.splitlines())


def test_mark_shipped_mixed_block_and_flow_together() -> None:
    after, unknown = kanban_ship.mark_shipped_text(
        _MIXED, ["BLOCK-1", "FLOW-1", "FLOW-2"], "v5.108.9", "2026-11-11")
    assert unknown == []
    cards = _cards(after)
    for cid in ("BLOCK-1", "FLOW-1", "FLOW-2"):
        assert cards[cid]["status"] == "shipped_organic", cid
        assert cards[cid]["shipped_version"] == "v5.108.9", cid
    assert cards["BLOCK-2"]["status"] == "inbox"


def test_unparseable_flow_card_is_reported_not_silent() -> None:
    broken = _MIXED.replace('"title": "flow card"', '"title": "flow card"\n  "dangling": 1')
    # FLOW-1 now spans two lines; the writer must refuse and REPORT it.
    after, unknown = kanban_ship.mark_shipped_text(broken, ["FLOW-1"], "5.108.9", "2026-11-11")
    assert unknown == ["FLOW-1"]


def test_cli_mark_shipped_flow_card_real_board(board_copy: Path, capsys) -> None:
    board = kanban_ship.load_board(board_copy)
    text = board_copy.read_text(encoding="utf-8")
    flow_ids = [cid for cid, s, _ in kanban_ship._find_card_blocks(text.splitlines(keepends=True))
                if text.splitlines()[s].startswith("- {")]
    if not flow_ids:
        pytest.skip("live board has no flow-style card today")
    cid = flow_ids[0]
    assert cid in kanban_ship.all_card_ids(board)
    rc = kanban_ship.main(["mark-shipped", cid, "--version", "5.999.0",
                           "--file", str(board_copy), "--today", "2026-11-11"])
    assert rc == 0
    card = next(c for c in kanban_ship.load_board(board_copy)["cards"] if c["id"] == cid)
    assert card["status"] == "shipped_organic"
    assert card["shipped_version"] == "v5.999.0"
    assert "NOT marked" not in capsys.readouterr().err


def test_record_arc_cuts_on_flow_card_keeps_valid_yaml() -> None:
    after = kanban_ship.record_arc_cuts_text(_MIXED, {"FLOW-1": 'cut "later"'}, "5.108.9")
    cards = _cards(after)  # parse error here = the old line-insert corruption
    assert cards["FLOW-1"]["arc_cut_v5_108_9"] == 'cut "later"'
    assert "arc_cut_v5_108_9" not in cards["BLOCK-1"]


def test_flow_card_followed_by_blank_and_comment_is_edited() -> None:
    src = _MIXED.replace(
        '"status": "review", "tier": 1}\n',
        '"status": "review", "tier": 1}\n\n# a comment\n')
    after, unknown = kanban_ship.mark_shipped_text(src, ["FLOW-1"], "5.108.9", "2026-11-11")
    assert unknown == []
    assert _cards(after)["FLOW-1"]["status"] == "shipped_organic"


def test_record_arc_cuts_reports_uneditable_flow_card(capsys) -> None:
    broken = _MIXED.replace('"title": "flow card"', '"title": "flow card"\n  "dangling": 1')
    kanban_ship.record_arc_cuts_text(broken, {"FLOW-1": "later"}, "5.108.9")
    assert "arc cut NOT recorded on FLOW-1" in capsys.readouterr().err
