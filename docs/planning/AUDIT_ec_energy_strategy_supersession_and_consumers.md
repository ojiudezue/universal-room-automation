# AUDIT: EC energy strategy revision — supersession + consumer gaps (post-ship)

Written 2026-12-05 01:30 CST (`date` run). Read-only audit; no code, config or live state changed.
Rule: CLAUDE.md "Post-Ship Supersession & Consumer-Gap Audit". Repo HEAD read: `42d818eae` (develop).
Live version context: v5.108.47 installed (README_v5.108.47 validated 2026-12-04). HA 2026.11.3.

Read in full before writing: `README_v5.108.45/46/47.md`, `ARC_ec_energy_strategy_revision.md`,
`PLANNING_ec_energy_strategy_revision.md` (REV 3 to REV 6, "B0 results", REV 4 decisions D-5'..D-14),
`PLANNING_ec_strategy_dashboard_ura_v8.md` (header + §0). Code read at the cited file:line. Live reads:
`ssh ha` (HA REST `states`, recorder `home-assistant_v2.db`, URA DB `notification_log` / `arbitrage_cycles`,
`.storage/lovelace.ura_v8`).

Headline: the arc left **2 DELETE items (both trivial), 4 KEEP+WIRE, 12 KEEP+DOCUMENT**. No direct
`RestoreStateData.last_states` read remains. The material findings are consumer gaps, not dead code: the ura_v8
dashboard was never updated (one tile still points at a removed entity), and the DTG "hands-off" branch ignored an
armed schedule for ~8 hours on 12-04.

---

## 1. Supersession triage (pre-existing energy-domain code the arc could obsolete)

Sweep scope: `domain_coordinators/energy*.py`, `energy_const.py`, `sensor.py`/`number.py`/`switch.py`/`config_flow.py`/
`__init__.py` energy paths, old pre-peak / `peak_buffer_target` / arbitrage-charge paths, ARBITRAGE_RTE readers,
very-poor / keep-charge remnants, every `last_states` read in the integration. Method: grep for every name, then read
each hit's call site (not the arc's diff).

Buckets: DELETE = dead AND no use case AND footgun. KEEP+WIRE = dead/duplicated but a should-be-consuming gap.
KEEP+DOCUMENT = dead or redundant today, plausible future/portability use; one-line comment only.

| # | Item | file:line | Bucket | Superseded by | Reason |
|---|---|---|---|---|---|
| D1 | `EnergyCoordinator.arbitrage_target` property, `set_arbitrage_target`, and the `self._battery._arbitrage_target = v` write in `set_peak_buffer_target` | `energy.py:12709-12726`, `13036` | **DELETE** | `peak_buffer_target` / `set_peak_buffer_target` (`energy.py:12729-12736`, `13031`) | Zero readers of `_arbitrage_target` anywhere in `custom_components` (grep `_arbitrage_target\b`: only the write at 13036); zero callers of `set_arbitrage_target`/`.arbitrage_target` in integration or `quality/tests` (grep). Docstring says "D6 / v4.6.0 removes the alias"; we are at v5.108.47. A written-never-read attribute is a footgun (looks like a live knob). Not an HA-visible surface (Python property only; the strategy-sensor attribute `arbitrage_target` is a different object, see W2). Removal needs one test touch: allowlist tuple `("energy.py","arbitrage_target")` at `quality/tests/test_ec_strategy_revision_b1.py:1037` (the lint asserts `found <= _ALLOW`, so leaving it is harmless). |
| D2 | Unused imports `CONF_ENERGY_OFFPEAK_DRAIN_VERY_POOR`, `DEFAULT_OFFPEAK_DRAIN_VERY_POOR` | `config_flow.py:5710,5715,6053,6059`; `energy.py:94,120` | **DELETE** (imports only) | very_poor tier retired (REV 4 D-12) | Per-file occurrence counts: config_flow.py 2+2 (all import lines), energy.py 1+1 (import lines); no use. The constants themselves stay (W3, K4). Lint-level only. |
| W1 | ura_v8 tile "Night drain · very poor" bound to `number.ura_energy_coordinator_off_peak_drain_very_poor` | `.storage/lovelace.ura_v8` (live, read 01:2x CST); plan §1 | **KEEP+WIRE** | Number removed by `migrate_retire_very_poor_drain` (`number.py:2104-2120`) | Live file still contains the entity id (1 hit), `arbitrage_target` (1), `peak_buffer_target` (2, one with the hard-coded name "Peak Buffer Target", now "Max Pre-Peak Fill"). Zero hits for `battery_efficiency`, `summer_peak_export`, `buffer_need`, `size_overnight`, `dtg_`, `window_forecast_source`. The planned dashboard update (`PLANNING_ec_strategy_dashboard_ura_v8.md`, arc map "with Build 2") has not been applied. See gap G1. |
| W2 | Strategy-sensor attribute `arbitrage_target` (duplicate of `peak_buffer_target`) | `energy_battery.py:9385` | **KEEP+WIRE** | `peak_buffer_target` (`:9386`) | Cut was deferred in REV 4 C because ura_v8's "Grid charge to" card reads it. Move the card to `peak_buffer_target` (W1), then cut. Test pin: `quality/tests/test_ec_strategy_revision_b2.py:1791` lists it under `kept`. |
| W3 | Retired option key as a bare literal `"energy_offpeak_drain_very_poor"` (and the unique-id literal) instead of the constant | `__init__.py:8152`; `number.py:2104`; const at `energy_const.py:1500` | **KEEP+WIRE** | `CONF_ENERGY_OFFPEAK_DRAIN_VERY_POOR` | Numbers-get-names: the const exists, three sites each re-type it. Wire `RETIRED_CM_OPTION_KEYS` to the const (and keep the const alive instead of D2-style removal). Cosmetic, Tier 1. |
| W4 | User-facing NM text names a renamed control: "raise Overnight Fill Margin" | `energy.py:10887-10889` (string split across two lines, so a one-line grep misses it) | **KEEP+WIRE** | Number renamed "Fill Safety Margin" (`number.py:2152`, README_v5.108.46 entities table) | The shortfall trip-wire tells the operator to turn a knob by a name that no longer exists in the UI. Same class: docstring `energy_battery.py:5703` says "Size Overnight Grid Fill" (now "Smart Battery Fill"). |
| K1 | Second R1 flag `_prepeak_preserve_enabled` + EC `prepeak_preserve_enabled` property/setter pair | `energy_battery.py:807,6047`; `energy.py:12750-12759` | KEEP+DOCUMENT | merged "Smart Battery Fill" (`buffer_need_enabled` setter drives both, `energy.py:12744-12750`) | Two flags, one switch. 14 tests set `_prepeak_preserve_enabled` independently (e.g. `test_ec_strategy_revision_b1.py:369,432,576`; `b2_replay.py:165`) and the setter clears `_r1_latch` when OFF. Collapsing is a Tier 2 refactor for no behaviour gain. Document "driven only by `buffer_need_enabled`". |
| K2 | `DEFAULT_ENERGY_PREPEAK_PRESERVE_ENABLED` | `energy_const.py:1560`; `energy_battery.py:41,807` | KEEP+DOCUMENT | same as K1 | Boot default for K1's flag; live. |
| K3 | `"very_poor"` key mirrored into `_drain_targets`; `validate_threshold_ladder` very_poor branches | `energy_battery.py:767`; `energy.py:285-288,12683`; `energy_const.py:2161-2290`; sensor attr cut at `energy_battery.py:9478` | KEEP+DOCUMENT | tier retired; very_poor days read the Poor value | The *solar class* `very_poor` still exists (`energy_battery.py:2807,3041,3075`), so the drain dict still needs the key. The validator's very_poor checks are now tautological (key always equals poor) but harmless and cover hand-built dicts. Add "mirrors poor" comment at the validator. |
| K4 | `DEFAULT_OFFPEAK_DRAIN_VERY_POOR` | `energy_const.py:1493` (comment 1491-1492) | KEEP+DOCUMENT | `DEFAULT_OFFPEAK_DRAIN_POOR` | Only live reader is the last-resort fallback `energy_battery.py:767`. Comment "Operator may tune toward 40" is false after D-12. Fix comment. |
| K5 | Constant name `ARBITRAGE_RTE` and its comment | `energy_const.py:314-322` | KEEP+DOCUMENT | `BatteryStrategy.round_trip_efficiency` (`energy_battery.py:5649-5660`) | Still live as Number default/fallback (`number.py:2098`, `energy_battery.py:831,5657,5659`, `energy.py:12837,12839`, `4219`). Comment at 320-321 ("`EnergyCoordinator._ARBITRAGE_RTE` is a separate 0.90, not changed here") is now false: that property reads the accessor (`energy.py:4213-4219`). Name is arbitrage-only but the value now feeds R2, export stop, wear gate, savings. Keep name (renaming touches the persisted-value path); fix comment. |
| K6 | `arbitrage_round_trip_efficiency` docstring "constant for v4.3.0" | `energy.py:4921-4923` | KEEP+DOCUMENT | accessor | Live consumer `sensor.py:12405` (display attr `round_trip_efficiency_assumption`). Value is now the per-home Number, not a constant. |
| K7 | Stale "0.9 RTE" comments | `number.py:1740`; `energy_const.py:1523` | KEEP+DOCUMENT | 0.85 default | Physics-floor reasoning for the 120-minute lead-time floor; comment-only. |
| K8 | DDL default `round_trip_efficiency REAL NOT NULL DEFAULT 0.90` | `database.py:1693` | KEEP+DOCUMENT | rows now written with the explicit RTE (`energy.py:4421,4781`) | Live rows confirm: `arbitrage_cycles` 12-02 and earlier 0.9, from 12-03 0.85 (SQL below). Do NOT change the DDL default or back-fill; past rows must keep their write-time RTE. |
| K9 | One-time migrations: `migrate_r1_r2_switch_merge` + `R1R2_MERGE_FORCE_OFF_KEY`; `migrate_retire_very_poor_drain`; `_drop_retired_cm_option_keys` | `switch.py:1733-1770`; `__init__.py:6093`; `number.py:2104-2120`; `__init__.py:8152` | KEEP+DOCUMENT | n/a | Operator is rolling URA to more homes (memory: Single User No Back-Compat — CHANGING; portability imperative). Keep until every install has run them. |
| K10 | `restore_compat.get_stored_state` legacy branch `last_states.get` | `restore_compat.py:28-31` | KEEP+DOCUMENT | `async_get_stored_state` (HA 2026.11) | Needed while the test venv is HA 2026.2.3 (README_v5.108.47). Delete the legacy branch only when the venv moves to >= 2026.11. |
| K11 | Old rename migration `_migrate_arbitrage_target_to_peak_buffer` | `__init__.py:1129-1225` | KEEP+DOCUMENT | v4.5.0 rename, flag-gated | Pre-existing, idempotent, flag `arbitrage_target_rename_migration_done`. Unchanged by this arc; listed so the sweep is explicit. |
| K12 | HVAC-side old behaviour: pre-heat gate legacy `50` | `energy.py:9785-9796`, `PREHEAT_SOC_GATE_MAX_PCT` | KEEP+DOCUMENT | `min(50, effective − 5)` only when `_buffer_need_source == "need"` | Byte-identical fallback is the designed fail-closed path; live. |

Counts: **DELETE 2, KEEP+WIRE 4, KEEP+DOCUMENT 12.**

### Remaining direct `last_states` reads (asked explicitly)

`grep -rn "\.last_states\|last_states\b" custom_components --include='*.py'` returns only `restore_compat.py` docstring lines
and the `getattr(restore_data, "last_states", None)` fallback at `restore_compat.py:31`. The three call sites use
`get_stored_state`: `__init__.py:1824-1826` (v5.7.1 migration), `__init__.py:7333,7371` (HVAC zone-kWh seed),
`switch.py:1752-1757` (R1/R2 merge). **Zero direct reads remain.** Falsifier that would disprove: a `.last_states`
attribute access in any other file; none found. Residual risk: the HA 2026.11 branch (`async_get_stored_state`) cannot
run in the HA 2026.2 test venv, so its only authority is the live validation (README_v5.108.47: PASS for the retired
switch removal and no `Zone-kWh seed UNRESOLVED`) plus extracted-function tests with a fake. Other HA-2026.11 removals
of the same class are **unknown** (not swept; out of this audit's scope).

### Old RTE constants (asked explicitly)

All RTE math now routes through `BatteryStrategy.round_trip_efficiency` (`energy_battery.py:5649`). Readers re-grepped:
`energy_battery.py:5606` (R2 need), `:5859` (export wear gate), `:5964` (export stop), `energy.py:4216` (savings, via
`_ARBITRAGE_RTE`), `energy.py:9134,13020` (forecast producers pass `rte=`), `sensor.py:10081` (measured sensor setting),
`sensor.py:12405` (display). No hard-coded `0.90` multiplier or divisor remains in `energy*.py` (grep for `[*/] 0.9x`
and for `0.9` near battery/charge words: none outside comments K7/K8). The only independent `sqrt(rte)` outside the
battery is the window-load producer `energy_forecast_tomorrow.py:390`, which receives the same accessor value.

---

## 2. Producer / consumer map (each new value)

Trust = a decision/actuation path acts on it. Display = shown only.

### 2.1 `buffer_need` (need-sized fill target; attr `buffer_need_pct`, source `window_forecast_source`)

PRODUCER
- Forecast input: `EnergyCoordinator._refresh_buffer_need_forecast` `energy.py:9089-9141` (14-day mean of the window's
  true net load from `energy_history`; refresh limit `BUFFER_NEED_FORECAST_REFRESH_S`=3600 `energy_const.py:1574`, runs in the
  forecast background task, prime at `energy.py:1337,9054`) via `window_net_load_forecast`
  `energy_forecast_tomorrow.py:335-402` (grid net + SOC delta x capacity x sqrt(RTE)).
- Need arithmetic: `_resolve_buffer_need` `energy_battery.py:5565-5630`:
  `need = ceil(reserve + margin * kWh / (sqrt(RTE) * capacity) * 100)`, dead-band `BUFFER_NEED_DEADBAND_PCT`=3
  (`energy_const.py:1581`), bounded `[drain floor, cap]`, then inclement tick floor clamped to the cap (`:5619-5629`).
  Fail-closed sources: `disabled`, `cap_window`, `forecast_missing`, `forecast_other_window`,
  `forecast_insufficient_history`, `forecast_stale` (all return the cap).
- Dependency health (live, 01:26 CST): `window_net_load_forecast_days` = 14, `kwh` = 9.58, margin 1.4,
  `window_forecast_source` = `need`, `buffer_need_pct` = 46 (strategy sensor attrs).

CONSUMERS
| Consumer | file:line | Class |
|---|---|---|
| `effective_peak_buffer_target` seam used by every decision site | `energy_battery.py:4310,4747,4948,6226,6325,6423,6699,6915,7218,7905` | TRUST (charge/hold/attain/arbitrage actuation) |
| Raw-cap reads (validators, grid-buy cap on export days) | `energy_battery.py:5891` (`_export_grid_cap`), `energy.py:12540,12585` (`_check_threshold_ladder`) | TRUST, CAP by design; guarded by AST lint `test_raw_peak_buffer_reads_only_in_allowlist` (`test_ec_strategy_revision_b1.py:1038-1060`) |
| HVAC pre-heat SOC gate `min(50, effective − 5)` only when source == `need` | `energy.py:9785-9796` | TRUST (but per HVAC state-of-play it only drives exit-timer reschedule / `_energy_offset` / comfort-risk sensor, plan REV 4 note) |
| Arbitrage-cycle log line, status narration (`_threshold_position`, `_next_action_estimate`) | `energy.py:4341`, `energy_battery.py:8943,8971` | DISPLAY (uses `_display_buffer_target` stamp, never re-derives) |
| Strategy-sensor attrs `peak_buffer_target`, `buffer_need_pct`, `window_forecast_source`, `buffer_need_last_night`, `buffer_need_last_shortfall` | `energy_battery.py:9385-9410` | DISPLAY. Readers: ura_v8 reads only `arbitrage_target` + `peak_buffer_target` (live file). PWA reads neither. |
| R2 trip-wire / shortfall queues → NM | `energy.py:10819-10905`, tally `energy_battery.py:5693`, `_r2_tripwire_pending`/`_r2_shortfall_pending` | TRUST-adjacent (operator notice) |

FIRE CHECK (recorder, `sensor.ura_energy_coordinator_battery_strategy` state rows by local day, count of state writes):
| Day | `need` | `cap_window` | other |
|---|---|---|---|
| 12-01 | 360 | 370 | 2146 rows with no attr (pre-deploy, attr absent) |
| 12-02 | 960 | 1919 | 0 |
| 12-03 | 1228 | 1647 | 0 |
| 12-04 | 1920 | 952 | `cap` 1 row (boot tick after the 06:07 restart) |
| 12-05 (to 01:28) | 176 | 0 | 0 |
Producer fires daily. **Zero rows** of `forecast_missing / forecast_stale / forecast_insufficient_history / disabled`
in five days, so every fail-closed branch and the zero-fire trip-wire have never fired live (consistent with 0 NM rows
titled "Overnight grid fill not sized": `notification_log`, `coordinator_id='energy'`, since 12-01). Shortfall trip-wire:
`buffer_need_last_shortfall` = null; 0 NM "Overnight grid fill fell short". Falsifier checked: 12-03 05-09 window
import 0.32 kWh with SOC 43 → ~20 (README / card note), i.e. no reserve-floor import, so null is the correct reading, not a
dead producer. The evening window is sized too (`buffer_need_last_night` window_start 12-04 17:00, 97 sized evaluations,
0 unavailable).

### 2.2 Battery Round-Trip Efficiency (setting) and measured value

PRODUCER (setting): Number `number.py:2087-2101` (`BatteryRoundTripEfficiencyNumber`, default `ARBITRAGE_RTE` 0.85, 0.70-0.98)
→ `_EC_SETTER_DISPATCH` `__init__.py:7436` → `EnergyCoordinator.set_battery_rte` `energy.py:12828-12841` →
`BatteryStrategy._rte`, read through `round_trip_efficiency` `energy_battery.py:5649-5660`.
CONSUMERS (setting): R2 need `:5606`; export wear gate `:5859`; export stop `:5964`; savings `energy.py:4216` (rows store
RTE at write time, `:4421,4781`; export rows `:4719`); window forecasters `energy.py:9134,13020`; display `sensor.py:12405`.
All TRUST except the display attr. Live: Number 0.85; `arbitrage_cycles` rows: 0.90 through 12-02, 0.85 from 12-03 (11
rows 12-03 after the 14:45 restart, 79 on 12-04), i.e. the savings path took the new value.

PRODUCER (measured): `measure_rte` `energy_rte_measure.py:49`, scheduled by `RteMeasurer.maybe_schedule`
(`:193`, called in the decision-cycle `finally` `energy.py:7205`), stores `battery._rte_measured` (`:176-279`), 30-day
window, startup delay 900 s, interval 30 d (`energy_const.py:331-343`). Live: 0.855, `measured_days` 29.9, status ok,
`measured_at` 2026-12-03T15:00:38-06:00 (sensor attrs). Fired once in 2 days; next due about 01-02.
CONSUMERS (measured): `sensor.py:10079-10087` (Battery Efficiency Measured, DISPLAY) and the monthly NM when
|measured − setting| > 0.03 (`energy_rte_measure.py:283-295`, LOW). **No decision path reads the measured value, by operator
design** ("auto measurement itself is not a setting", card operator_2026_12_02_scope). Not a gap; recorded so nobody wires it.

### 2.3 R3b Summer Peak Export (`export_planned_today`, `dtg_desired`, `export_stop_level`)

PRODUCER: `_evaluate_export_plan` `energy_battery.py:5862` (switch, DTG configured+healthy `:5869-5871`, summer peak hour left
`:5820`, no inclement, trusted SOC, wear gate `:5840-5860`); stop level `export_stop_level` `:5921` (floors `:5972`, need term
uses `sqrt(RTE)` `:5964`); `dtg_desired` `:5984`; per-tick capture `:7825-7842`; hourly forecast producer
`energy.py:12983-13025`. Reconciler `DtgReconciler` `energy_dtg.py:45-381`, driven from the decision-cycle `finally`
(`energy.py:7200`, `_dtg_reconcile_tick` `:12843-12893`).
CONSUMERS: the ONE writer `DtgReconciler._call` `energy_dtg.py:127-137` (Enphase cloud switch/limit/schedule/day switches/save
button) = TRUST (actuation). Savings export row `energy.py:4719` (display/accounting). Load-shed trip-wire
`energy.py:12947-12981` (NM LOW). Summer fill + grid cap on export days `energy_battery.py:5894,5891`.
FIRE CHECK: `peak_export_reason` = `disabled`, `dtg_reason` = `not_planned`, `dtg_desired` false on all 4156 strategy states
since 12-03 14:45 (recorder); 0 `:export` rows in `arbitrage_cycles` (SQL); 0 DTG NM in `notification_log`. Zero fire is
**expected** (switch OFF, winter), and the leg has therefore never run end to end in production; the B0 harness (not URA)
armed the real schedule on 12-04. The mid-window OFF → resume link is pending the v3 test at 12-05 17:03.

### 2.4 `restore_compat.get_stored_state`
PRODUCER: HA `RestoreStateData` (`async_get_stored_state` on 2026.11). CONSUMERS (all TRUST, startup decisions):
`__init__.py:1824` (v5.7.1 legacy), `__init__.py:7333,7371` (per-zone AC kWh seed; wrong value falls back to 0.8 kW, the
"unsafe direction" per code), `switch.py:1752-1757` (merge migration). Fire check: README_v5.108.47 validation (no
`Zone-kWh seed UNRESOLVED`, retired switch gone). The `HVAC: seeded N` INFO line was not observable (INFO not in the
container log); the seed's success is therefore proven by absence of the failure WARNING, not by a positive line.

---

## 3. Should-be-consuming gaps (highest value first)

Measured first (measure-before-build): the producers above fire daily (R2) or monthly (RTE) or never (R3b, expected).
None is sparse, so no consumer is capped by producer rarity. The gaps are surfaces and safety nets.

| # | Gap | Value | Tier | Card exists? |
|---|---|---|---|---|
| G1 | **ura_v8 Energy tab was never updated.** Dead tile on the removed `off_peak_drain_very_poor` Number ("Entity not available" row), card value still on duplicate `arbitrage_target`, control still labelled "Peak Buffer Target", and no card for Smart Battery Fill, Fill Safety Margin, Battery Efficiency vs Measured (colour status was an explicit operator ask), Summer Peak Export, `buffer_need_pct`/window outcome. Evidence: live `.storage/lovelace.ura_v8` greps above. Operator 12-02 "We have to plan for updates to the URA-8 dashboard": plan written (`PLANNING_ec_strategy_dashboard_ura_v8.md`, commit 4e2c87314), "folded into Build 2, no new card", arc map row still says "with Build 2". README_v5.108.46 lists no dashboard step in what shipped or in the validation table. | High: operator-requested deliverable, the operator-facing view of everything the arc changed; one hard break today | 1 (JSON edit with backup, `ura-builder`; plan exists) | **No dedicated card.** Lives only as the text field `dashboard_in_arc_2026_12_02` on EC-WINTER-PREPEAK-DRAIN-WASTE-1 (`kanban.data.yaml:22813`), which is `shipped_organic`. Per the soak-exit rule it needs a disposition. NEW card needed (or reopen the parent). |
| G2 | **DTG hands-off branch cannot see a stray armed schedule.** With Summer Peak Export OFF and `armed_day != today`, `_reconcile` returns `hands_off` before the "armed outside peak" trip-wire (hands-off return at `energy_dtg.py:293` precedes the trip-wire at `:307-313`). Observed: `switch.battery_wall_iq_battery_hacs_discharge_to_grid_schedule` was `on` from 12-04 17:09:02 to 12-05 01:17:39 CST (recorder, 2094 `on` rows; B0 harness left it armed with the day switches wrong, plan "B0 results"; operator disabled it 01:20). Zero NM in that window (`notification_log`, no export-schedule titles). The design reason (B-LOW-1: do not fight an operator's own Enphase-app schedule) is sound, but nothing tells the operator "a DTG schedule is armed and URA is not managing it". The same mis-armed state before turn-on would export every day at the vendor window. | Medium-High: prevents an unintended battery-to-grid export that URA's own safety net exists to catch | 1-2 (one low NM in the hands-off branch, once per day, when the switch reads ON; policy stays "do not turn it off") | No. NEW card (or fold into the EC-SUMMER-PEAK-EXPORT-ARBITRAGE-1 turn-on checklist). |
| G3 | **Reconciler treats a raised service call as failure even if the write landed.** B0 saw the integration answer HTTP 400 on writes that still landed (README_v5.108.46 row, plan "Test-harness defects"). `DtgReconciler._call` (`energy_dtg.py:127-137`) returns False on any exception; `_prepare_arm` (`:164`) then returns False on a failed select/limit write (`:192-200`) and never records `_last_limit_written`, so the next tick rewrites; each such tick calls `_count_failure`, and 3 consecutive (15 min at the 5-min decision interval, `energy_const.py:289`, `DTG_MISMATCH_TICKS_UNHEALTHY` `:1660`) latch the leg unhealthy for the day with a HIGH NM, which stops export. A failed `turn_on` that lands leaves `armed_day` unset (set only when `ok`, `:338`), so the post-window OFF is not "expected" (`:307`) and the "armed outside peak" alert can fire (`:313`). Whether the HA service call raises on that 400 is **unknown**: the 400 was seen by the harness over REST, not by an in-process `hass.services.async_call`. Falsifier: v3 run at 12-05 17:03, or one supervised in-process call logged. | Medium: could make R3b self-latch unhealthy on day 1 of turn-on, or alert spuriously | 2 (needs the v3 result first; fix, if needed, is "re-read observed state after a raised write before counting a failure") | No. Park behind the v3 result; card if the integration raises. |
| G4 | Reconciler diagnostics not surfaced: `last_outcome`, `write_count`, `armed_day`, `_mismatch_ticks` live only on the object (`energy_dtg.py:80-97`); strategy attrs show only `peak_export_*`/`dtg_*` desire fields (`energy_battery.py:9411-9416`), and unhealthy appears only as a `peak_export_reason`. | Low-Medium: first-week debugging of R3b relies on log greps | 1 | No. Fold into G1's export card (attrs) or the turn-on checklist. |
| G5 | PWA Energy tab (`~/Code/ura-dashboard-pwa/src/components/tabs/Energy.tsx:158-262`) shows the OPERATOR cap as "Peak buffer target" with fallback range 30-95 and says "SOC the battery attains before peak"; it does not show the effective (need-sized) target, Smart Battery Fill, Battery Efficiency or export state. It is not broken by the retirements (its drain list has four Numbers, no very_poor, `:182-187`). | Low (PWA is secondary; charter targeted ura_v8) | 1 | No. Decide in the dashboarding workstream whether the PWA mirrors EC strategy. |
| G6 | Forecast cache is not invalidated when the RTE Number changes: `set_battery_rte` (`energy.py:12828-12841`) leaves `_window_net_forecast` / `_buffer_need_forecast_last`, so a new RTE applies to the need formula at once but the forecast (which embeds `sqrt(RTE)` on the battery term, `energy_forecast_tomorrow.py:390`) is up to `BUFFER_NEED_FORECAST_REFRESH_S` = 1 h old. The two effects largely cancel; bounded at one hour. | Low | 1 | No. LOW; fold into the next energy Tier 1. |
| G7 | NM text names a renamed control (W4): "raise Overnight Fill Margin" (`energy.py:10887-10889`). The trip-wire exists to prompt that exact action. | Low-Medium (the notice is the only operator path to the knob) | 1 | No. Fold into the G1/W-batch (one string). |
| G8 | Severity routing: all R2/RTE/load-shed trip-wires are `low`, which `notification_log` shows is digest-queued (`LOW`, `digest_queued`, `delivered=2`, e.g. "EVSE Paused for Battery Fill" 2026-12-04 15:00 UTC), not pushed. A shortfall or an RTE drift reaches the operator at digest time. This matches the alert-latency rule only if the digest is timely; for a shortfall that is a mid-peak cost event after the fact, so acceptable. DTG `unhealthy`/`outside peak` are `high` (companion). | Info | n/a | n/a |

### Top 3
1. **G1** ura_v8 never updated (hard break + operator ask unfulfilled; no card, parent is organic).
2. **G2** DTG hands-off branch is blind to a stray armed schedule (observed 8 h, no NM).
3. **G3** DTG reconciler counts a landed-but-raised write as a failure (unverified; decide after the 12-05 17:03 v3 result).

---

## 4. Evidence log (SQL and reads, all read-only)

- Recorder (`/config/home-assistant_v2.db`): strategy-sensor attr `window_forecast_source` by local day (table in 2.1);
  `peak_export_reason`/`dtg_reason`/`dtg_desired` grouped since 2026-12-03 14:00: `disabled|not_planned|0` 4156 rows
  (14:45:42 12-03 to 01:27:58 12-05), one `no_decision` row at 06:16:27 12-04 (post-restart boot tick), 810 rows with no attr
  (before 14:45 restart); DTG switch states since 12-03 14:00: `off` 4551, `on` 2094 (12-04 17:09:02 to 12-05 01:17:39),
  `unavailable` 2 (06:08-06:16 12-04 restart).
- URA DB: `select ... from arbitrage_cycles where timestamp>='2026-11-28' group by round_trip_efficiency, day` → 0.9 through
  12-02, 0.85 from 12-03; `count(*) where basis_source like '%:export'` → 0.
  `notification_log` where `coordinator_id='energy'` since 12-01: no rows titled "Overnight grid fill not sized/fell short",
  "Battery export schedule …", "Battery efficiency …", "Load shedding on battery export days"; LOW rows are `digest_queued`.
- HA REST (`/api/states`, 01:26 CST): battery_strategy attrs (need 46, forecast 9.58 kWh/14 d, margin 1.4, source `need`,
  `prepeak_preserve_floor` 46, `buffer_need_last_shortfall` null, `peak_export_planned` false), Battery Efficiency Measured
  0.855 ok / 29.9 days, Battery Efficiency Number 0.85, Summer Peak Export `off`.
- Dashboard: `/config/.storage/lovelace.ura_v8` string search (counts: `arbitrage_target` 1, `peak_buffer_target` 2,
  `off_peak_drain_very_poor` 1, all new names 0).
- Not available: the home-assistant MCP (down); live DTG behaviour on a raised-but-landed write (unknown, G3).
- Not measured (out of scope or unknown): HA 2026.11 API removals beyond `last_states`; whether the PWA is deployed from
  this tree.

## 5. Plan-completion note (what the arc deferred, for the record)

From the arc map: "ura-v8 dashboard" row is **not done** (G1). R2 zero-fire trip-wire, margin default 1.4 and shortfall
trip-wire, RTE Number + measure-and-warn, docstring/manual fixes: done in code (manual is current at
`docs/Coordinator/ENERGY_COORDINATOR_MANUAL.md:54-111,501,839-841`); the `energy_battery.py`/`energy_const.py` comment
fixes in K5-K7 and the label strings in W4 remain. Nightly scoring: cut by operator (one-shot report). Turn-on of Summer
Peak Export: pending v3 (12-05 17:03).


## Status update 2026-12-05 (orchestrator)

- **G1 resolved.** The ura-v8 Energy view was saved 12-05 about 02:20 CST, after this audit's live read. Re-grep: `off_peak_drain_very_poor` 0, `keep_charge_for_planned_refill` 0, `"Peak Buffer Target"` 0; new cards and controls present. As-built: `docs/dashboards/ura_v8_ec_strategy_b2_cards.md`. The KEEP+WIRE dashboard tile item is resolved with it.
- **G2, G3, the shortfall notice label and the two DELETE items** go into one arc-close hotfix (v5.108.49) after the v3 B0 run (12-05 17:03), which settles G3's falsifier.
