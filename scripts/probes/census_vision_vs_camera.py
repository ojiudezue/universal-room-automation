"""D1 query: the census vision-vs-camera comparison series
(CENSUS-AWARENESS-SERIES-1; PLANNING_census_vision_comparison_and_ledger_
availability.md §5 D1). Read-only.

Run ON the HA host (stdlib only, read-only SQLite URI):

    ssh ha "python3 -" < scripts/probes/census_vision_vs_camera.py

Optional env: PROBE_DAYS (default 7), URA_DB (default the live URA DB).

Reports, over ``census_awareness_series`` rows (memory_episodes):
 1. row count by write_reason, by ledger_state, boot-window rows;
 2. share of TIME per aware_agreement case while ledger_state = known, split
    by anchor kind (known_kind; ``empty`` only until Ship 2 adds night /
    restore anchors); time weight = until the next row (capped at the
    heartbeat + 60 s so a writer gap is not credited);
 3. distribution of guest_vis_raw - guest_cam while known;
 4. known share of time overall (bar e input, by kind);
 5. the join: nearest census_snapshots row (house) per series row, and the
    crossing_vision_shadow rows (count + ok share) in the window.
Rows whose ledger_state = known but L is null are the broken-accessor
sentinel and are counted separately.
"""
from __future__ import annotations

import bisect
import collections
import datetime as dt
import json
import os
import sqlite3

DB = os.environ.get(
    "URA_DB", "/config/universal_room_automation/data/universal_room_automation.db")
DAYS = int(os.environ.get("PROBE_DAYS", "7"))
HEARTBEAT_CAP_S = 3600 + 60
TYPE = "census_awareness_series"

con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=DAYS)).isoformat()
rows = []
for started, attrs in con.execute(
        "select started_at, attrs_json from memory_episodes where episode_type=? "
        "and started_at >= ? order by started_at", (TYPE, since)):
    try:
        a = json.loads(attrs)
    except ValueError:
        continue
    a["_t"] = dt.datetime.fromisoformat(started).timestamp()
    rows.append(a)

print(f"{TYPE}: {len(rows)} rows since {since}")
if not rows:
    raise SystemExit(0)
print("by write_reason", dict(collections.Counter(r.get("write_reason") for r in rows)))
print("by ledger_state", dict(collections.Counter(r.get("ledger_state") for r in rows)))
print("in_boot_window rows", sum(1 for r in rows if r.get("in_boot_window")))
print("unknown reasons", dict(collections.Counter(
    r.get("unknown_reason") for r in rows if r.get("ledger_state") != "known")))
sentinel = [r for r in rows if r.get("ledger_state") == "known" and r.get("L") is None]
print("sentinel (known but L null = broken accessor):", len(sentinel))

now = dt.datetime.now(dt.timezone.utc).timestamp()
span = collections.defaultdict(float)
agree = collections.defaultdict(lambda: collections.defaultdict(float))
diffs = collections.Counter()
for i, r in enumerate(rows):
    nxt = rows[i + 1]["_t"] if i + 1 < len(rows) else now
    w = max(0.0, min(nxt - r["_t"], HEARTBEAT_CAP_S))
    if r.get("in_boot_window"):
        continue
    span["all"] += w
    if r.get("ledger_state") == "known":
        kind = r.get("known_kind") or "?"
        span[f"known:{kind}"] += w
        agree[kind][str(r.get("aware_agreement"))] += w
        gv, gc = r.get("guest_vis_raw"), r.get("guest_cam")
        if gv is not None and gc is not None:
            diffs[int(gv) - int(gc)] += 1

total = span["all"] or 1.0
print("\nknown share of time (bar e input), by kind:")
for k, v in sorted(span.items()):
    if k.startswith("known:"):
        print(f"  {k[6:]}: {100 * v / total:.1f} %")
print("\naware_agreement share of known time, by kind:")
for kind, cases in agree.items():
    tot = sum(cases.values()) or 1.0
    print(f"  {kind}: " + ", ".join(f"{c} {100 * v / tot:.1f} %" for c, v in sorted(cases.items())))
print("\nguest_vis_raw - guest_cam (rows while known):", dict(sorted(diffs.items())))

snap_t, snap_v = [], []
for ts, unid, ident, tot in con.execute(
        "select timestamp, unidentified_count, identified_count, total_persons from census_snapshots "
        "where zone='house' and timestamp >= ? order by timestamp", (since[:19],)):
    try:
        snap_t.append(dt.datetime.fromisoformat(ts).timestamp())
        snap_v.append((unid, ident, tot))
    except ValueError:
        pass
mismatch = 0
for r in rows:
    i = bisect.bisect_left(snap_t, r["_t"])
    if 0 < i <= len(snap_t) and snap_v[i - 1][0] != r.get("guest_cam"):
        mismatch += 1
print(f"\njoin census_snapshots: {len(snap_t)} house snapshots; series rows whose guest_cam "
      f"differs from the preceding snapshot's unidentified_count: {mismatch} (snapshots are "
      "throttled to ~2 min, so a small number is expected)")
shadow = list(con.execute(
    "select attrs_json from memory_episodes where episode_type='crossing_vision_shadow' and started_at >= ?",
    (since,)))
ok = 0
for (a,) in shadow:
    try:
        ok += json.loads(a).get("status") == "ok"
    except ValueError:
        pass
print(f"crossing_vision_shadow rows in window: {len(shadow)} (ok {ok})")
