#!/usr/bin/env python3
"""Run the stored revival queries of parked kanban cards (PARKED-TRIGGER-WATCH-1).

A parked card may carry ``trigger_sql``: ONE read-only SELECT on the URA database
that returns a row only when the card's revival trigger has fired. Date triggers
do not belong here; they use the card's ``due:`` field (kanban_render.py --due).

Every query runs in a single ssh session against a database opened read-only.
Nothing is written anywhere, and the board is not changed: whoever runs this
reads the hits and re-lanes the cards.

Exit codes (a failed query is never reported as quiet):
  0  every query ran, nothing fired
  1  at least one query could not be evaluated (or ssh / the data file failed)
  2  every query ran and at least one trigger fired
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
DATA = REPO / "docs" / "planning" / "kanban.data.yaml"
URA_DB = "/config/universal_room_automation/data/universal_room_automation.db"
QUERY_TIMEOUT_S = 20  # per query, on the HA host
SSH_TIMEOUT_S = 120  # whole run

# Runs on the HA host (stdlib only). mode=ro refuses writes; execute() refuses
# more than one statement, so a stored query cannot do anything but read.
_REMOTE = """
import json, sqlite3, time
db, limit, queries = json.loads({payload!r})
out = {{}}
for cid, sql in queries.items():
    try:
        con = sqlite3.connect("file:" + db + "?mode=ro", uri=True)
        try:
            end = time.monotonic() + limit
            con.set_progress_handler(lambda: time.monotonic() > end, 10000)
            row = con.execute(sql).fetchone()
        finally:
            con.close()
        out[cid] = {{"row": None if row is None else [str(v)[:120] for v in row]}}
    except Exception as err:
        out[cid] = {{"error": "%s: %s" % (type(err).__name__, err)}}
print(json.dumps(out))
"""


def collect(cards: list[dict]) -> dict[str, object]:
    """trigger_sql of every PARKED card, by card id."""
    return {
        c["id"]: c["trigger_sql"]
        for c in cards
        if c.get("status") == "parked" and "trigger_sql" in c
    }


def run(queries: dict[str, object], db: str, command: list[str]) -> dict[str, dict]:
    """Evaluate the queries; every id asked for is present in the result."""
    results = {
        cid: {"error": "trigger_sql is not a non-empty string"}
        for cid, sql in queries.items()
        if not isinstance(sql, str) or not sql.strip()
    }
    valid = {cid: sql for cid, sql in queries.items() if cid not in results}
    if not valid:
        return results
    script = _REMOTE.format(payload=json.dumps([db, QUERY_TIMEOUT_S, valid]))
    try:
        proc = subprocess.run(
            command, input=script, capture_output=True, text=True, timeout=SSH_TIMEOUT_S
        )
        answers = json.loads(proc.stdout) if proc.returncode == 0 else {}
        problem = proc.stderr.strip()[-200:] or f"exit {proc.returncode}, no result"
    except (OSError, ValueError, subprocess.TimeoutExpired) as err:
        answers, problem = {}, f"{type(err).__name__}: {err}"[:200]
    for cid in valid:
        results[cid] = answers.get(cid) or {"error": problem}
    return results


def report(results: dict[str, dict]) -> int:
    errors = {c: r["error"] for c, r in results.items() if "error" in r}
    fired = {c: r["row"] for c, r in results.items() if r.get("row") is not None}
    for cid, row in sorted(fired.items()):
        print(f"FIRED  {cid}: {' | '.join(row)}")
    for cid, err in sorted(errors.items()):
        print(f"ERROR  {cid}: {err}")
    quiet = len(results) - len(fired) - len(errors)
    print(
        f"[kanban_trigger_check] {len(results)} stored triggers: "
        f"{len(fired)} fired, {quiet} quiet, {len(errors)} not evaluated"
    )
    return 1 if errors else 2 if fired else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--data", type=Path, default=DATA)
    ap.add_argument("--host", default="ha", help="ssh host that holds the database")
    ap.add_argument("--db", default=URA_DB)
    args = ap.parse_args(argv)
    try:
        cards = yaml.safe_load(args.data.read_text())["cards"]
    except (OSError, KeyError, TypeError, yaml.YAMLError) as err:
        print(f"[kanban_trigger_check] cannot read {args.data}: {err}", file=sys.stderr)
        return 1
    command = ["ssh", "-o", "ConnectTimeout=15", args.host, "python3 -"]
    return report(run(collect(cards), args.db, command))


if __name__ == "__main__":
    sys.exit(main())
