# v5.108.42: record vision vs camera census counts, and show what holds the crossing ledger (CENSUS-AWARENESS-SERIES-1)

Released 2026-11-29. PATCH bump. Ship 1 of `docs/planning/PLANNING_census_vision_comparison_and_ledger_availability.md`.

## Why

On Thanksgiving the census peaked at 17 people (4 residents + 13 guests) at 15:56. That number came from the camera
count. The clip-based crossing count added nothing: the crossing ledger had been `unknown` since 2026-11-20 (no
empty-house anchor in 9 days, and every restart wipes it), and its values were only unrecorded attributes, so no
history existed to compare vision against sensors (`docs/planning/AUDIT_census_vision_count_unknown_ledger_2026_11_29.md`).
The operator wants vision kept off the lead but the comparison recorded, so it can inform and maybe later replace the count.

## What changed

- **Comparison series (D1).** `PersonCensus._series_note`, called once from `_compute_awareness` after the awareness
  result is built, in its own try. It writes a `census_awareness_series` row to `memory_episodes` (node
  `census:house`) with the camera guest count, the vision guest count, ledger state, agreement, identified count and
  total. Written on change (throttled to 60 s; ledger-state changes skip the throttle and carry the holders), plus an
  hourly heartbeat. At most one write in flight; up to 4 rows queue behind it and state-transition rows are never
  replaced. Rows during presence boot settle are tagged `in_boot_window`. Retention 400 days, pruned nightly, node-scoped.
- **Query script.** `scripts/probes/census_vision_vs_camera.py` (read-only) answers "vision vs sensors" from the series.
- **Holders visible (D2c).** `holders` (top 5), `last_anchor_kind` and `known_kind` on the unrecorded `crossing_ledger`
  attribute of the Outside: Open Tracks diagnostic. `sensor.ura_census_people_around` gains `ledger_unknown_reason`
  and `ledger_last_anchor_kind` (unrecorded, change only on ledger transitions).
- **Night-anchor probe (D0).** `scripts/probes/ledger_night_anchor_probe.py`: the proposed night reset fired 5 of 7
  nights 11-22..11-29 and matched the Guest Bedroom 1 guest on all 5. Result in
  `docs/planning/AUDIT_ledger_night_anchor_probe_2026_11_29.md`. The night anchor itself is Ship 2
  (CROSSING-LEDGER-NIGHT-ANCHOR-1), not in this release.

Vision does not lead: `CROSSING_VISION_AWARENESS_VISION_LEADS` stays False and every trust output (census payload,
`census_snapshots`, AWAY inputs, house-state guest gate, `aware_guests`) is unchanged, proven by a differential replay
test and three golden variants.

## Knobs

| Knob | Default | Rung | Note |
|---|---|---|---|
| `CENSUS_AWARENESS_SERIES_ENABLED` | True | module constant | False turns the series off |
| `CENSUS_AWARENESS_SERIES_MIN_INTERVAL_S` | 60 | module constant | throttle between change rows |
| `CENSUS_AWARENESS_SERIES_HEARTBEAT_S` | 3600 | module constant | 0 turns the heartbeat off |
| `CENSUS_AWARENESS_SERIES_RETENTION_DAYS` | 400 | module constant | 0 or less keeps everything |
| `CENSUS_AWARENESS_SERIES_PENDING_MAX` | 4 | module constant | rows queued behind an in-flight write |
| `CROSSING_VISION_LEDGER_HOLDERS_SHOWN` | 5 | module constant | holders listed in diagnostics |

## Review

Tier 3 plan (two plan reviews, prior-art sweep), Ship 1 built with three framing-disjoint reviews: A (data integrity)
SHIP, B (async/lifecycle/invariant) SHIP, C (mutation) FIX-REQUIRED on two test gaps, fixed in `260916172` and
re-drilled. Full suite 260916172 vs develop 416ea0d9d: 23930 passed, 0 new failures.
Reviews: `docs/reviews/code-review/v_census_awareness_series_{A,B,C}.md`.

## Known limits

- The series reads `unknown` until the ledger anchors; the night anchor (Ship 2) is what makes it useful.
- During a reload a row can carry `in_boot_window: false` (display tag only).
- The D0 probe rebuilds person ids inline because it runs on the HA host without the URA package.

## Live validation

Pending (written back after restart).
