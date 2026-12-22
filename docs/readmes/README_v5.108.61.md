# v5.108.61 — EV-charge battery hold stops re-sending the same reserve every tick; four overnight fixes

**Cards:** EC-EVSE-HOLD-RESERVE-RESEND-1 (Tier 3), NM-ECHO-GUARD-SEND-RACE-1 (Tier 1), OPT-HEALTH-SENSOR-DOUBLE-UNSUB-1
(Tier 1), TEST-SUITE-POLLUTION-AND-STALE-DRILLS-1 (tests only), D7-PERIMETER-PAIR-DRILL-STALE-1 (tests only).
Operator approvals 2026-12-19: "Ship the four reviewed overnight fixes today? Yes"; "Deploy the battery reserve fix at the
next morning window".

## Why

**EVSE-hold re-send (Tier 3).** While an EV charges, URA holds the home battery reserve so the battery is not drained into
the car. The hold overlay (`_apply_evse_battery_hold`, energy.py) appended a reserve write on every 5-minute decision tick
even when the battery already held that exact value: 24 identical "set reserve 48" calls 12-18 00:09-02:00, tripping the
write-churn alarm (13/h vs 12). Prior-art audit (`docs/planning/AUDIT_evse_hold_reserve_resend_prior_art.md`): an accident
from v3.11.0 — the overlay's append leg was never routed through the strategy's send/skip gate. 113 of 166 writes in the
12-11..12-18 window were same-value repeats with no corrective value. (The CRITICAL "Envoy write not applied" seen the same
night is unrelated: stale cloud.)

**NM echo race.** Our own iMessage/WhatsApp alerts could come back as inbound "commands" and get a "Sorry, I didn't
understand" reply, because the echo guard recorded the sent text only after the blocking send returned.

**Optimizer health sensors** unsubscribed their finding listener twice, logging "Unable to remove unknown dispatcher" on
every room reload.

## What

- **D1 — EVSE-hold overlay sends only when it must.** Both overlay legs (E3 in-place when the hold raises the strategy's
  value; E4 append) now go through `_overlay_should_send`, which reuses the strategy's `_reserve_reference_decision`
  (rules C/T/L/G, deadband 2, 900 s same-value gap) against the trusted local reserve, else the cloud value. It also sends
  when the reference reads below the hold (`H`), once after boot (RAM flag `_evse_overlay_booted_send_done`, not consumed in
  observation mode), and never emits the strategy's nudge value. E3 only gates when the overlay actually raises the
  strategy's value; otherwise the strategy action passes through untouched. The ledger is stamped to `H` on send and skip,
  so the reversion sweep and the 2700 s effective-desire trip-wire still compare hardware to `H`.
  `EVSE_HOLD_RESERVE_REFRESH_S = 0` (energy_const.py; heartbeat off, both plan reviewers). Invariants INV-H1..H4 in
  `docs/planning/PLANNING_evse_hold_reserve_append_dedupe.md`.
- **NM echo guard** seeds the outbound text before the blocking send; on exception it undoes only its own stamp
  (`notification_manager.py`).
- **Optimizer health sensors** register the unsubscribe only in `_signal_unsubs` (sensor.py).
- **Tests only:** stub URA packages get a real `__path__` (5 files now pass run alone); a stale D7 perimeter pair drill is
  retired; the kanban_ship arc-cut test picks a block-style card.

## Review

EVSE: Tier 3 — two plan reviews (REVISE → fixed), code reviews A/B FIX-REQUIRED (one shared MED, fixed), C/D SHIP;
orchestrator mutations RED (E4 `if True` → 41 failed; below-H `if False` → 2 failed), restored clean. 85 new tests
(`quality/tests/test_evse_hold_reserve_append_dedupe.py`); 4 existing tests re-pinned. Record:
`docs/reviews/code-review/evse_hold_reserve_append_dedupe.md`. Overnight fixes: Tier 1 Review A SHIP each; candidate
`candidate/overnight-1218` name-diff 0 new failures.
Release candidate `candidate/rel-1219-morning` full-suite name-diff vs develop: see Validated.

## Expected changes after deploy (not regressions)

- Fewer reserve writes and fewer `reserve_write` activity rows during EV charging; a skipped overlay tick writes no
  activity row (by design).
- No more "Sorry, I didn't understand" replies to our own alerts.

## Validated 2026-12-19 (restart 06:35:48 CST, up 06:39:19, house home_day)

| Criterion | Result | Evidence |
|---|---|---|
| Release installed | PASS | Marketplace websocket `marketplace/repository/refresh` + `marketplace/repository/install` v5.108.61 (HA MCP down); `update.universal_room_automation_update` installed v5.108.61; manifest on disk v5.108.61; config check `valid` (only the pre-existing `fan` platform warnings); PR #741 merged (76 files, +6424/-2825 incl. the develop backlog since v5.108.60) |
| Clean boot | PASS | Loki `{job="haos",container="homeassistant"}` since 06:36:50: 0 ERROR/Traceback lines naming `universal_room_automation` (158 ERROR/Traceback lines total, all other integrations: tuya_local 78, config_entries, BLE). Shutdown-time errors at 06:36:30-36 (executor shutdown, bond session closed) dismissed |
| Optimizer health double-unsub | PASS (boot) | 0 `Unable to remove unknown dispatcher` lines since boot; the room-reload case stays organic |
| EVSE hold: ≤2 reserve writes per charging hour | PASS (validated 2026-12-22 overnight) | Real charge 12-19 12:53:57-13:47:55 CST, up to 12.2 kW (`sensor.span_panel_garage_a_evse_power`). Hold 12:58:56-13:53:59: ONE `reserve_write` (65 -> 85, owner `evse_battery_hold`; ~11 expected before the fix), then one release write to 65. `sensor.envoy_482543015950_reserve_battery_level` held 85 from 12:59 to 13:53. Zero churn rows in anomaly_log since 12-19 12:39Z. A daytime charge, same hold path. The 12-21 note "no real EV charge since the ship" was wrong: it only read the 00:00-05:00 windows. |
| NM echo guard | PENDING (organic) | Needs the next perimeter alert; check notification_inbound echo dropped by rail 1 |

## Live validation (as written pre-deploy)

- **EVSE:** the next overnight EV charge: ≤ 2 reserve writes per charging hour (recorder `call_service` number.set_value on
  the reserve entity), no `battery_write_churn` reserve_soc row in anomaly_log, reserve held at the hold value throughout
  (local Envoy reserve sensor), and the local witness trusted that night.
- **NM echo:** after the next perimeter alert, notification_inbound shows its echo dropped by rail 1; no "unknown" row and no
  "Sorry, I didn't understand" reply.
- **Optimizer health:** 0 "Unable to remove unknown dispatcher" lines naming `_on_finding` in Loki after a room reload.
- **Clean boot:** no URA ERROR/Traceback after restart in Loki.
