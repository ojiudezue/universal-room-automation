#!/usr/bin/env python3
"""Which native release-matrix rows could a new Kiosk Satellite release unblock? (PLANNING_ks_native_dashboard.md §16)

Reads the public GitHub releases of jxlarrea/kiosk-satellite (one unauthenticated GET, no user or project data sent),
keeps the releases newer than release_matrix.yaml `ks_version_seen`, keyword-matches their notes against the matrix's
`blocked_on` tags and prints the rows each match could unblock. It changes nothing: flip native/caps.py KS_CAPS and
the matrix row by hand once a capability is verified on a panel, then bump `ks_version_seen`.

  .venv-ha/bin/python scripts/ura_v9/ks_release_watch.py [--all]

Exit codes: 0 no matching release, 10 a newer release matched a blocked row, 2 network / API error.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path

import yaml

URL = "https://api.github.com/repos/jxlarrea/kiosk-satellite/releases?per_page=100&page={page}"
MAX_PAGES = 5
MATRIX = Path(__file__).resolve().parent / "release_matrix.yaml"

KEYWORDS = {
    "list_sort": [r"\bsort", r"\border(ed|ing)? by\b"],
    "list_filter": [r"\bfilter"],
    "chart_card": [r"\bchart", r"\bgraph", r"\bstatistics"],
    "history_access": [r"\bhistory\b", r"\bstatistics\b", r"\brecorder\b"],
    "per_user_condition": [r"\buser condition", r"\bper[- ]user\b", r"\blogged[- ]in user\b", r"\bhome assistant user\b"],
    "html_card": [r"\bhtml\b", r"\biframe\b", r"\bweb ?page card\b", r"\bwebview card\b"],
    "popup_page_depth": [r"\bpopup", r"\bsubview", r"\bnested\b", r"\bsub-?page"],
}


def _v(s):
    m = re.search(r"(\d{4})\.(\d+)\.(\d+)", s or "")
    return tuple(int(x) for x in m.groups()) if m else None


def fetch(seen=None):
    """Pages until a page holds nothing newer than `seen` (releases come newest first), at most MAX_PAGES."""
    out = []
    for page in range(1, MAX_PAGES + 1):
        req = urllib.request.Request(URL.format(page=page), headers={"Accept": "application/vnd.github+json", "User-Agent": "release-watch"})
        with urllib.request.urlopen(req, timeout=20) as r:
            batch = json.loads(r.read())
        out += batch
        if len(batch) < 100 or (seen and all((_v(_tag(x)) or (0,)) <= seen for x in batch)):
            break
    return out


def _tag(rel):
    return rel.get("tag_name") or rel.get("name") or ""


def match(releases, matrix, seen):
    blocked = {}
    for key, row in matrix["features"].items():
        cell = row["native"]
        if isinstance(cell, dict) and cell.get("blocked_on") and cell["blocked_on"] != "design":
            blocked.setdefault(cell["blocked_on"], []).append(key)
    hits = []
    for rel in releases:
        v = _v(_tag(rel))
        if not v or (seen and v <= seen):
            continue
        body = (rel.get("name") or "") + "\n" + (rel.get("body") or "")
        for tag, rows in blocked.items():
            for kw in KEYWORDS.get(tag, []):
                m = re.search(kw, body, re.I)
                if m:
                    line = next((ln.strip() for ln in body.splitlines() if re.search(kw, ln, re.I)), "")
                    hits.append((".".join(map(str, v)), tag, rows, line[:160]))
                    break
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="ignore ks_version_seen")
    a = ap.parse_args()
    matrix = yaml.safe_load(MATRIX.read_text())
    seen = None if a.all else _v(matrix.get("ks_version_seen"))
    import urllib.error
    try:
        releases = fetch(seen)
    except (urllib.error.URLError, OSError, ValueError) as e:
        print(f"ERROR: could not read the KS releases: {e}", file=sys.stderr)
        return 2
    newer = [r for r in releases if _v(_tag(r)) and (seen is None or _v(_tag(r)) > seen)]
    print(f"ks_version_seen {matrix.get('ks_version_seen')}; {len(newer)} newer release(s): " + ", ".join(_tag(r) for r in newer))
    hits = match(releases, matrix, seen)
    if not hits:
        print("No blocked native row matched the newer release notes.")
        return 0
    for ver, tag, rows, line in hits:
        print(f"{ver}  {tag:<20} could unblock: {', '.join(rows)}\n           note: {line}")
    return 10


if __name__ == "__main__":
    sys.exit(main())
