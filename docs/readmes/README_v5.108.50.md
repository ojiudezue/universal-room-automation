# v5.108.50: Summer Peak Export zero-fire trip-wire

Cards: EC-SUMMER-PEAK-EXPORT-ARBITRAGE-1

Summer Peak Export only acts on summer peak hours (16:00-20:00), so it can't be validated live until summer. This
adds the fire-check trip-wire required by CLAUDE.md, so a silent failure is caught in code, not by a calendar reminder.

## What changed

- **What it watches.** When Summer Peak Export is ON in the summer TOU season, URA counts consecutive summer days
  that had peak hours in which it never armed the Discharge-To-Grid schedule. Days without a peak tick (HA down)
  neither count nor reset.
- **When it alerts.** At 7 days (`EXPORT_ZERO_FIRE_DAYS`) it sends one medium notice, "Summer peak export has not run
  in N days". The notice names the most frequent skip reason (wear gate, inclement, leg unhealthy, not configured,
  SOC untrusted, ...) and what to check.
- **What resets it.** One armed day resets the count. So does a gap of more than 30 days
  (`EXPORT_ZERO_FIRE_STALE_DAYS`), so a new summer starts clean.
- **Persistence and quiet seasons.** The count survives restarts in the energy KV store, with at most one write per
  day. It is fully inert in winter or with the feature OFF: no notice, no KV I/O.
- **Attributes.** The strategy sensor gains `peak_export_zero_fire_days` and `peak_export_zero_fire_reason`.

## Reviews (Tier 1)

One review, SHIP. Its MEDIUM (days closed at the first peak edge) and LOW (cross-season carry-over) were fixed and
mutation-tested. Record: `docs/reviews/code-review/v5.108.50_export_zero_fire.md`.

## Validated 2026-12-05 (restart 06:04 CST, house state home_day)

| Check | Result | Evidence |
|---|---|---|
| Boot | PASS | No URA ERROR or Traceback since 12:04:50Z; `manifest.json` version v5.108.50 |
| Winter inert | PASS | `peak_export_zero_fire_days` 0, `peak_export_zero_fire_reason` None; feature OFF and winter season, so no NM and no KV write |

The streak counting and the notice are proven in-suite. The first summer with the feature ON is the organic check
(revisit trigger).
