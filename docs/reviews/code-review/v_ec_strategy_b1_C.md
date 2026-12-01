# EC strategy revision b1 — Tier 3 Review C (test authority, real per-site source mutation)

Branch feature/ec-strategy-revision-b1, HEAD dbe521393, base 2066e42ea. Worktree agent-a5d89aa91aaa0c7f5.
Method: ONE production-source line mutated per run (line-anchored, restored in `finally`), `PYTHONDONTWRITEBYTECODE=1`,
`__pycache__` cleared before each run. Primary set = the two cycle files (104 tests, baseline all green).
Every GREEN row re-run against a WIDER set (battery/attain/arbitrage/ec_stage/inclement ~3875 tests, cfg/switch/number
~4255, history/forecast ~396-733) before being called a finding. `git status` clean after every drill (only the three
reviewer .md files untracked). Pre-existing wide-set baseline reds (unmutated): 1 failed
(`test_perimeter_switch_labels_flow_parity::test_ai_person_check_select_name_id_and_option_labels`) + 3 errors
(`test_hvac_pull_energy_constraint_at_setup`) — unrelated, excluded from groups.

Totals: ~154 distinct single-line mutations (spec1-3) plus 43 widened re-runs of every GREEN row (spec4).
GREEN in cycle files, then caught by the wide set: R02 (116 reds), N01 (test_async_setup_primes_buffer_need_before_timer),
D01, I02. All other cycle-file GREEN rows stayed GREEN in the wide set and are the findings below.

## RED (load-bearing, specific test named) — abbreviated
| Site | Mutation | RED test(s) |
|---|---|---|
| seam cap clamp (5536) | drop min(cap) | test_need_clamped_to_cap, test_cap_below_drain_floor_cap_wins |
| tick-floor cap clamp (5544) | drop min(cap) | test_tick_floor_never_lifts_target_above_cap |
| tick floor ignored | eff=eff | test_need_target_never_below_inclement_floor, test_tick_floor_never_lifts... |
| drain-floor lower bound | need only | test_need_clamped_to_drain_floor_very_poor, test_floor_above_target_drain_floor_wins_under_cap |
| buffer_need switch ignored | `if False` | test_buffer_need_switch_off_is_cap, test_switch_off_decision_byte_identical_to_no_forecast |
| season / pre-dawn gate | dropped | test_season_gate_alone_excludes_summer / test_buffer_need_winter_evening_keeps_cap |
| window end, key match, min-days, staleness (upper) | dropped | test_buffer_need_winter_predawn, ..._forecast_missing_uses_cap[*], ..._age_boundary |
| need formula (sqrt RTE, margin, reserve, ceil) | each | test_buffer_need_winter_predawn, test_need_margin_extremes[*] |
| deadband / held seed | dropped | test_need_deadband_mid_window[8.8-36] |
| effective() / stamp (eff, source, need) | each | test_status_exposes_raw_and_effective, test_preheat_gate_* |
| EFF read sites: rung 4236/4248, phase 4668, arb 4869/4879/4902, attain entry 5792/5795, projection 5855, CHARGE pin 5891/5926/5948, HOLD pin 5989/6005, adoption 6265/6270/6280, latch exit 6481, midpeak 7422, determine_mode stamp 7526, chunk-hold floor 7624, 7703 | raw cap | each has a named *_effective test (see list in run log) + AST lint test_raw_peak_buffer_reads_only_in_allowlist (catches ALL raw-read reintroductions) |
| R1 enable/arbitrage-switch | ignore | test_drains_when_no_refill_switch_off, test_winter_each_rule_pays_its_way (+ 116 wide-suite tests for arbitrage-off leg) |
| R1 latch hold / target re-decide / ratchet min | dropped | test_r1_latch_no_flap_across_projection_flip, test_r1_write_count_per_night_le_2, test_r1_redecides_when_target_changes, test_r1_redecide_never_raises_floor |
| R1 grid_fill_path both legs, solar term, floor=min(soc,target) | each | test_r1_wait_floor_when_charge_scheduled, test_no_drain_when_refill_scheduled, test_r1_solar_surplus_cancels_refill, test_r1_below_drain_floor_parks_at_soc_legacy |
| R1 chunk-reset + attain-start discharge | dropped | test_r1_latch_reset_on_chunk_reset_and_attain_start |
| R1 consumers: WAIT floor (4833/4836), drain raise (7762/7764), hold_reserve (7822) | dropped | test_r1_wait_floor_when_charge_scheduled, test_no_drain_when_refill_scheduled, test_r1_write_count_per_night_le_2 |
| R1 decision assignment (7527) | not assigned | test_no_drain_when_refill_scheduled + 5 more |
| R1 snapshot/restore/persist registration | each | test_r1_latch_survives_restart_without_ratchet, test_r1_latch_persists_through_real_save_restore |
| preheat gate (switch-off, source, margin, call site) | each | test_preheat_gate_legacy_when_switch_off, ..._not_need_sized, ..._tracks_effective_target |
| forecast tick wiring, push, key, computed_at | each | test_forecast_tick_pushes_window_forecast, test_restart_first_tick_uses_primed_forecast |
| prime at setup (N01) | dropped | RED only in WIDE set: test_async_setup_primes_buffer_need_before_timer (cycle files stay GREEN; covered, in another file) |
| kill-switch setters, margin setter clamps, margin Number push/writeback, switch attr names | each | test_kill_switch_properties_route_to_battery, test_ec_switch_entities_drive_battery_flags, test_buffer_need_margin_setter_clamps, test_buffer_need_margin_number_pushes_to_battery |
| window_net_load_forecast: battery term, eta, sign, min_days, hour window, tz, dt_h, naive-UTC | each | test_window_net_load_forecast_* |
| reload-suppress key (I02) | dropped | wide: test_options_reload_suppress_keys_membership_exact |

## GREEN rows that survive widening (findings)
Severity is test-authority severity (the production line is present and, where noted, reachable).

| ID | Site (file:line) | Mutation | Reachable? | Sev |
|---|---|---|---|---|
| F1 | database.py:122 (`eh` CTE column list) / `get_energy_history_window_rows` 5522-5541 | drop `battery_level` from outer CTE -> final SELECT fails | YES: producer swallows the SQL error, returns `[]`, R2 silently never sizes (fails closed to cap). No test runs the new DAO against a real sqlite schema (D01 only caught via the shared-CTE test of the OTHER DAO). | MEDIUM-HIGH |
| F2 | switch.py:430-431 (`ECBufferNeedSwitch`/`ECPrepeakPreserveSwitch` in `async_setup_entry`) | not registered | YES: both rung-3 kill switches would not exist; tests build the classes directly | MEDIUM |
| F3 | switch.py:1714/1718 `default=True` | default False | YES: fresh install ships R1/R2 OFF (operator mandate: ship ON) | MEDIUM |
| F4 | energy.py:9007 lookback `FORECAST_PERIOD_MIX_DAYS` | days=1 | YES: never reaches min_days, R2 silently dead | MEDIUM |
| F5 | energy_forecast_tomorrow.py:382 export term | solar export ignored | YES: net load over-estimated (target raised, wasteful, still <= cap) | MEDIUM |
| F6 | energy_forecast_tomorrow.py:374 (today excluded / first_day), :393 (n<2), :402 max(0), :358 end<=start | each | partial-today / stale-day / negative-mean leakage into need | LOW-MED |
| F7 | energy_battery.py:5625 R1 `soc is None` guard | drop | YES: determine_mode reaches off_peak with soc None when envoy_avail (6944 only blind-exits when BOTH); `int(soc)` TypeError in decision path | MEDIUM |
| F8 | energy_battery.py:5514 capacity fallback | drop | YES: `_battery_capacity_kwh()` returns None if entity unknown and no LKG (5224); unguarded divide in decision path | MEDIUM |
| F9 | energy_battery.py:5527 deadband `held[0] == start` | ignore | YES: previous night's held need leaks into new window (<=2pt) | LOW |
| F10 | energy.py:8998 rate-limit, :9016 last-recorded, :8992 win-None return, :9009 capacity fallback | each | DB query every forecast tick / summer TypeError warning; perf+log noise | LOW |
| F11 | energy_battery.py:5666 R1 `_request_state_save()` | drop | latch change not marked dirty (persisted only on another save trigger) | LOW |
| F12 | energy_battery.py:5678/5695 snapshot/restore `target`, :8893 status `prepeak_preserve_floor` | each | restored latch re-decides (ratchet-min keeps I-2); status attr untested | LOW |
| F13 | energy.py:9674 preheat MAX clamp | drop | gate could exceed 50 when eff>55 (operator decision D-4) | LOW-MED |
| F14 | energy.py:363 margin seed from options; __init__.py:7414 live dispatch | each | redundant with Number push; options-flow live edit path untested | LOW |
| F15 | energy_battery.py:6862 `_tick_r1_floor = None` entry reset | drop | stale floor only reaches `_arbitrage_wait_floor` display callers | LOW |
| F16 | energy_battery.py:5639 `<` vs `<=`, 4833 / 7762 `>` vs `>=`, 7576/7600 / 5616 target-None guards, 5619 mins<=0, 5545 min(100), 5518 max(0,kwh), 5518/5511 future-stale | boundary / unreachable | equal-value or unreachable (cap is `int()`-coerced at EC construction; Number max 100; producer clamps kwh>=0): EQUIVALENT mutants, no action | n/a |

## Invariant verdict (test authority)
- "effective target never exceeds cap" (S01, S02): RED, named tests. HOLDS and is pinned.
- "no grid charge above cap": every EFF read site + the AST allowlist lint are RED-on-neuter. PINNED.
- "R1 never raises a floor": ratchet-min (R13), floor=min(soc,target) (R11/R12), WAIT/drain/hold consumers (R20/R25/R26): RED. PINNED.
- "switches off = byte-identical": S06 + R01 RED (test_switch_off_decision_byte_identical_to_no_forecast, test_drains_when_no_refill_switch_off). PINNED for logic; NOT pinned for registration/default (F2, F3) or for the producer being alive (F1, F4).

## Verdict: FIX-REQUIRED (test-only; no production defect found)
No CRITICAL/HIGH production bug. Must-add tests before ship:
1. F1: execute `get_energy_history_window_rows` against the real schema (extract DDL from production source) and assert a non-empty row tuple incl. battery_level.
2. F2/F3: assert both switches are instantiated by `switch.async_setup_entry` and default to ON.
3. F4/F5/F6: feed `_refresh_buffer_need_forecast` a stub DB and assert the lookback `since` bound and the push; add an export-term case and a partial-today row to `window_net_load_forecast` tests.
4. F7/F8: `_decide_prepeak_preserve(soc=None)` and `_resolve_buffer_need` with `_battery_capacity_kwh() is None` must not raise.
Optionally F9-F14 (LOW).
Mutation harness: scratchpad c_drill_runner.py + c_spec{1-4}; tree left clean.
