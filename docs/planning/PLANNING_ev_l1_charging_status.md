# PLANNING: L1 charging status from circuit power (EV-L1-CHARGING-STATUS-1)

Status: plan, written 2026-12-08 (unattended overnight pass). Not reviewed. No code written.
Card: `EV-L1-CHARGING-STATUS-1` (energy thread). Tier: **2** (justification in §9).

## 0. Problem in one paragraph

`SmartPlugController.get_status()` reports an L1 socket as `charging` whenever it is on and not paused
(`energy_pool.py:4799`) and assigns it `L1_ESTIMATED_POWER_W` = 1440 W (`energy_pool.py:4779`,
`energy_const.py:1845`). Sockets 1 and 2 of the Garage A Moes outlet switch together on a schedule, so with
no car plugged in URA shows `sensor.ura_ev_charging_status` = `charging` and 2 x 1440 = 2.88 kW. The L1 "charger"
is one 4-port outlet (2 AC + 2 USB) with no meter, on the Emporia Garage Plugs circuit
(`sensor.garage_plugs_power_minute_average`). Measured 11-29..12-07: base 120-250 W (spikes to ~550 W); every real
charge window 1400-1670 W. Rule (ENERGY_COORDINATOR_MANUAL §2.4): drawing = circuit >= ~1000 W; L1 W ~= circuit - ~200 W.
Operator 12-07: self-contained on power draw, no car integrations, no need to know which socket, one device.

## 1. Institutional context verified

### 1.1 Docs read
- `CLAUDE.md` (project), `docs/Coordinator/ENERGY_COORDINATOR_MANUAL.md` §2.4 "Chargers on this house" (the table is
  the physical ground truth this plan implements) and §2.4a (drain precedence, L1 auto-hold).
- `docs/QUALITY_CONTEXT.md` Bug Class #7 (stale/assumed data source, line 297) and #53 (computed-not-consumed).
- `docs/reviews/URA_CODE_TRACING_METHODOLOGY.md` (producer -> entry/exit -> consumers).
- `docs/planning/AUDIT_l1_charger_circuit_and_draw.md` (probe, 12-07). Note: its headline names SPAN
  `sensor.span_panel_subpanel_power` and suggests Mazda `plugged_in` gating; both are superseded by the operator's
  12-07 ruling and the Emporia Garage Plugs measurement recorded on the card (`measured_2026_12_07`). The car path is
  dropped (operator: "drop the car-integration path entirely").
- Card body in `docs/planning/kanban.data.yaml:37208` (all operator quotes and measurements).
- Prior plans skimmed by filename + header: `AUDIT_ev_sensor_surface.md` (EV-SENSOR-CLEANUP-1, origin of the per-plug
  `power_entity` branch), `PLANNING_SMART_PLUG_HARDENING.md`, `PLANNING_v4.7.6_evse_solar_aware_charging.md` (D6.3
  plug peer entries, C-M5 `assume_charging_when_on`), `PLANNING_evse_drain_precedence.md` (L1 auto-hold),
  `PLANNING_evse_charge_onset_time*.md` (onset acts on the switch).
- Memory: `project_ev_drain_precedence_cycle.md` (index line), `feedback_config_first_before_code.md`,
  `feedback_registry_not_name_guessing.md`, `feedback_portability_imperative.md`,
  `project_cm_reload_suppression_cycle_stack.md` (new CM options key must be checked against the no-reload allowlist).

### 1.2 Greps run and verdicts

```
git grep -n "L1_ESTIMATED_POWER_W\|assume_charging_when_on\|l1_charger\|L1_CHARGER\|CONF_EV_L1\|l1_plug" -- custom_components/
git grep -n "plug_entries\|l1_charger_active\|_smart_plugs\.get_status\|plug_status\b" -- '*.py'
git grep -n "\[\"charging\"\]\|get(\"charging\"\|\.get(\"power\")\|\[\"power\"\]" -- '*.py'
git grep -n "power_entity\"\|assume_charging_when_on" -- '*.py' ':!quality'
git grep -n "\.ev_status\b" -- '*.py'
grep -n "smart_plug\|l1\|L1" domain_coordinators/energy_forecast*.py domain_coordinators/energy_drain_precedence.py
```

| Proposed piece | Verdict | Evidence |
|---|---|---|
| L1 plug list | REUSED `CONF_ENERGY_L1_CHARGER_ENTITIES` | `energy_const.py:1424`, options field `config_flow.py:6582` |
| Per-charger circuit power entity `CONF_ENERGY_L1_CIRCUIT_POWER_ENTITY` | **NEW** | Only per-socket `plug_config["power_entity"]` exists (`energy_pool.py:4760`). It cannot be repurposed: (a) it is per socket, so one circuit maps to sockets 1 and 2 = double count; (b) it has no base subtraction; (c) it is **not operator-reachable**: `__init__.py:4121-4132` builds `plug_config` with `self_modulates` only, no options-flow field writes `power_entity` or `assume_charging_when_on`. No `CONF_*L1*POWER*` / `*CIRCUIT*` in `const.py` or `energy_const.py`. |
| Draw threshold `CONF_ENERGY_L1_DRAW_THRESHOLD_W` (1000) | **NEW** | No L1 draw threshold. `DP_L1_RATE_THRESHOLD_KW` = 3.0 (`energy_const.py:2589`) is a different concept (charger-class cutoff for drain precedence), do not reuse. |
| Base subtraction `CONF_ENERGY_L1_CIRCUIT_BASE_W` (200) | **NEW** | No equivalent. |
| L1 nominal rate | REUSED `L1_ESTIMATED_POWER_W` (unconfigured fallback only) and `DP_CHARGER_RATE_L1_KW` 1.4 (`energy_const.py:2590`, unchanged) | |
| Status carrier | REUSED `plug_entries` shape (`energy_pool.py:4827`): `is_on, power, status, charging, power_source, energy_status` | add `power_source` value `"circuit"` / `"circuit_unavailable"` only |
| Charge-window binary sensor | REUSED `EnergyL1ChargerBinarySensor` (`binary_sensor.py:3229`, `energy.py:14756`), semantics unchanged (see open question Q1) | |
| Trip-wire | REUSED attribute surface on `sensor.ura_ev_charging_status` (`sensor.py:11751`); no AnomalyDetector exists on the EC (anomaly `record_observation` callers are hvac.py / music_following.py only), so no new detector is proposed (§6) | |

## 2. PRODUCER check

There is exactly one producer of L1 power and L1 charging: `SmartPlugController.get_status()`
(`energy_pool.py:4719-4864`), looped per configured socket (`self._plugs`).

| Derivation | Code | Wins when | Health today |
|---|---|---|---|
| Per-socket measured power | `energy_pool.py:4760-4777` reads `plug_config[eid]["power_entity"]` | key present and numeric | **Never fires**: key is never populated (`__init__.py:4121-4132`). Dead branch. |
| Per-socket estimate | `energy_pool.py:4779` `1440 if is_on else 0` | always (today) | Wrong: assumes a car per on-socket; 2 sockets on = 2880 W with 0 W real draw |
| `charging` | `energy_pool.py:4799` `is_on and not paused and assume_charging_when_on` | always | Wrong: `assume_charging_when_on` is never set, so `charging == is_on and not paused` |
| `energy_status` | `energy_pool.py:4806-4825` pause classifier then charging/idle/off | always | inherits the wrong `charging` |
| Charge window (binary) | `energy.py:14756` `l1_charger_active` = any socket `on` | always | Correct for "window open", not for "drawing" |

Dependency health: socket switch states are healthy (63 transitions in 8 days, audit). The new dependency,
`sensor.garage_plugs_power_minute_average` (Emporia Vue), is a 1-minute average: measured base 120-250 W hourly means,
spikes ~550 W, charge windows 1400-1670 W, so a 1000 W threshold has >= 450 W margin on both sides in the measured
window. Ground truth is external (Emporia meter vs the audit's own SPAN step test), not another URA number.

Fire check (has the producer ever been right?): `ev_charging_status` flipped `charging` within ~20 s of every
socket-on 12-01..12-07 with the car unplugged (card `evidence_2026_12_07`), so the existing `charging` flag is a
false positive on roughly every scheduled window; true positives in the 8-day window: 3 charge windows.

## 3. CONSUMER + call-site check

Every reader of the L1 entries, enumerated with `git grep` (re-run by the plan reviewer, do not trust this list).

### 3.1 Readers of L1 `charging` / `power` (the values this cycle changes)

| # | Reader | file:line | Class | Effect of fix |
|---|---|---|---|---|
| C1 | `EVChargerController.get_status` merges `plug_entries` into the EV status dict | `energy_pool.py:3484-3485` | carrier | pass-through |
| C2 | `sensor.ura_ev_charging_status` state (`charging` if any entry `charging`) | `sensor.py:11718-11726` | display | stops reading `charging` with no car |
| C3 | same sensor, `extra_state_attributes` (copies entries) | `sensor.py:11751` | display | per-socket power drops to the circuit-derived value on one socket |
| C4 | `_derive_per_bay_state` (state + `actual_kw` from `power`) -> `per_bay_state` attr | `sensor.py:11609-11680`, called `:11769` | display | L1 rows show idle/charging correctly |
| C5 | `get_energy_summary()["smart_plugs"]` | `energy.py:14846` | display (summary/dashboard API) | same as C3 |
| C6 | `_log_charger_actuation` reads `plug_config[target].get("power")` | `energy.py:8777-8787` | diagnostic log | **pre-existing key mismatch** (`"power"` vs producer's `"power_entity"`), always None. Fix in D2: read the charger circuit entity. |
| C7 | Dashboards ura-v8 / ura-v9 | HA dashboard config / `docs/dashboard-prototypes` | display | already infer from the circuit (12-07); no change, see D5 |

### 3.2 Decision readers that look like consumers but are NOT (verified)

| Reader | file:line | Why it does not see L1 |
|---|---|---|
| `_is_any_evse_charging` (EVSE battery hold) | `energy.py:4928-4934` | iterates `self._ev._evse` (L2 only) via `_get_evse_state` |
| Drain-precedence pause set + re-scan | `energy.py:5985-5987`, `:6004-6006` | iterates `self._ev._evse` only |
| Drain-precedence eval inputs (`any_evse_charging`, `charger_rate_kw`, L1 auto-hold) | `energy_drain_precedence.py:657, 665` | built from L2 EVSE state; L1 auto-hold is a rate test, not fed by plugs |
| EV load total for the arbitrage solar ladder | `energy_pool.py:3029-3039` | iterates `self._evse` only |
| Grid-cap / solar-stop checks | `energy_pool.py:2252, 2485, 2500` | L2 `state["charging"]` |
| Solar-follow | `energy_pool.py:5342, 5611` | L2 bays only |
| Load forecast | `energy_forecast.py`, `energy_forecast_tomorrow.py` | no `smart_plug` / L1 reference (grep empty) |

**Finding (card correction):** the card's `why` says the phantom L1 load "feeds energy decisions (drain/fill
priority, onset gate)". It does not. The 2.88 kW / `charging` value is display-only today. The card text should be
corrected when the plan is harvested.

### 3.3 Actuation readers of the socket switch (unchanged by design)

These act on the socket's `on` state, never on `charging`/`power`: TOU pause `determine_actions`
(`energy_pool.py:3911`, reads `state.state == "on"` at `:3973`, `:4013`, `:4036`), battery-drain pause
(`:4221`, `:4287`), fill-priority pause (`:4503`, `:4612`), charge-onset `_charge_on_or_defer` (`:3800`), load-shed
(`energy.py:10393-10481`). Turning off an open socket with no car is harmless, and the operator wants the window
semantics kept. Policy lives in the consumer: we do not gate these on draw.

Consumer count: **6 readers of the changed values (C1-C6, all display/diagnostic, 0 trust decisions)**, plus the
dashboards (C7, already fixed), 7 verified non-consumers, 5 switch-state actuation paths left alone.

## 4. Config surface

- One new optional options-flow field on the Coordinator Manager energy step, next to
  `CONF_ENERGY_L1_CHARGER_ENTITIES` (`config_flow.py:6581-6586`): `CONF_ENERGY_L1_CIRCUIT_POWER_ENTITY`,
  `EntitySelector(domain="sensor", device_class="power")`. The operator picks the entity; URA never guesses it from a
  name. At runtime URA reads `hass.states.get(<configured id>)` only. The selector filters by device_class from the
  registry; no string test anywhere.
- Two calibration fields in the same step: `CONF_ENERGY_L1_DRAW_THRESHOLD_W`, `CONF_ENERGY_L1_CIRCUIT_BASE_W`
  (NumberSelector, W). Labels per the label style guide: "L1 circuit power sensor", "L1 drawing above (W)",
  "L1 circuit base load (W)".
- Add a clear-field entry to the clear list at `config_flow.py:1090` pattern (`("l1_circuit_power", ...)`).
- `strings.json` / `translations/en.json`: update the description at line 1128 ("Charge status is derived from switch
  state") to say status comes from the circuit sensor when set.
- Wiring: `__init__.py:4109-4132` passes the three values to `SmartPlugController(...)` (new kwargs, defaults None /
  1000 / 200).
- Reload: check whether the new keys belong on the CM no-reload allowlist (memory
  `project_cm_reload_suppression_cycle_stack.md`). They change `SmartPlugController` construction, so a reload is
  acceptable unless the builder makes them live-settable; state the choice in the build.
- **Migration:** none needed. The keys are optional and absent on every existing entry. Absent = byte-identical
  legacy behavior (1440 W per on socket, `charging` from switch), so a second install with no circuit configured is
  unchanged (portability). Existing `CONF_ENERGY_L1_CHARGER_ENTITIES` and `<plug>_self_modulates` keys are untouched.
  On this house, enabling it is an operator action (pick the Emporia Garage Plugs sensor) after deploy; the README
  says so. No config-entry version bump.

## 5. Numbers get knobs

| Knob | Default | Rung | Why |
|---|---|---|---|
| `CONF_ENERGY_L1_DRAW_THRESHOLD_W` | 1000 W | 2, options flow | Per-house physical calibration (depends on what else lives on that circuit); set once, rarely changed. Value 0 is rejected (min 100) so it cannot read base load as charging. |
| `CONF_ENERGY_L1_CIRCUIT_BASE_W` | 200 W | 2, options flow | Measured base 120-250 W; a different house has a different base. Power = max(circuit - base, 0). 0 is legal (meter dedicated to the outlet). |
| Debounce | none | n/a | The Emporia sensor is already a 1-minute average and the measured gap is >= 450 W on both sides of 1000 W. A debounce adds a timer and state for no measured benefit. Revival trigger: `l1_draw_transitions_today` (D3) > 20 on a day with one real charge. |
| Kill switch | circuit entity unset | n/a | Clearing the circuit field returns to legacy behavior exactly. |

Not rung 3 (Number entity): nothing here is policy tuned by observation, and Number entities add persistence
machinery. If the operator later wants to tune the threshold from a dashboard, promote it then.

## 6. Falsifiable invariants

**INV-L1-1:** With `CONF_ENERGY_L1_CIRCUIT_POWER_ENTITY` configured, if the circuit reading is below the draw
threshold, unavailable, unknown or non-numeric, then no `plug_entries` entry has `charging: True` and the sum of
`power` across all L1 entries is 0, in every reachable path (any socket on/off combination, any pause owner, restart,
circuit entity missing at boot).

**INV-L1-2:** With the circuit configured and drawing, the sum of `power` across L1 entries is
`max(circuit - base, 0)` exactly once (never multiplied by the number of on sockets), and it is attributed only if at
least one socket is on and not paused; if every socket is off, L1 charging is False regardless of circuit power
(something else on the circuit).

**INV-L1-3 (no-op path):** With the circuit unset, `get_status()` output is byte-identical to pre-cycle for every input.

Falsification attempts a reviewer should run: sockets 1+2 on, circuit 1500 -> exactly one entry carries 1300 W;
sockets off, circuit 1500 -> no charging; socket 1 paused by fill-priority, socket 2 on, circuit 1500 -> entry 2
carries it; circuit `unavailable` with sockets on -> no charging, power 0, `power_source: circuit_unavailable` (never
the 1440 W fallback); threshold 1000 with base 1200 (legal, independent fields) -> drawing True but power clamps to
0, and `charging` is False (settled Rev 2: `charging` requires `circuit >= threshold AND circuit - base > 0`).

Since no trust decision consumes these values (§3.2), the invariant's blast radius is display and logs.

## 7. Deliverables

### D1: Circuit-based L1 power and charging in `SmartPlugController.get_status()`
When the circuit entity is configured: read it once per `get_status()` call (not per socket). `drawing = numeric and
circuit >= threshold and circuit - base > 0`. Choose the attribution socket = first entry in `self._plugs` order that
is on and not paused. That entry gets `power = circuit - base`, `charging = drawing`, `power_source = "circuit"`;
every other socket gets `power = 0`, `charging = False`. `energy_status` keeps its pause classifier, then
`charging`/`idle`/`off` as today, so an open socket with no draw reads `idle`. Circuit not numeric: all entries
`charging False`, `power 0`, `power_source "circuit_unavailable"`. Add a top-level `l1_circuit` dict to the returned
status: `{entity, threshold_w, base_w, drawing, attributed_to}` (Rev 2: no raw `reading_w` attribute, because the
sensor copies every attribute and a per-minute value writes a recorder row each change; `drawing` only flips on real
transitions). **Merge site (Rev 2, HIGH-1):** the EVSE status merge at `energy_pool.py:3484-3490` copies only
`plug_entries` and `pause_reason_human`; add `status["l1_circuit"] = plug_status["l1_circuit"]` there when the key is
present, so it reaches `sensor.ura_ev_charging_status`. Without this edit the D1/D3 Live criteria cannot pass.
The dead per-socket `power_entity` branch and `assume_charging_when_on` are left in place this cycle and skipped
when the circuit is configured (supersession triage in §10).

#### Acceptance criteria
- **Verify:** sockets 1+2 on, circuit 210 W -> both entries `charging False`, total power 0, `energy_status idle`.
  (Under the old code: both `charging True`, 2880 W. Discriminates.)
- **Verify:** sockets 1+2 on, circuit 1550 W -> exactly one entry `charging True, power 1350`; total 1350, not 2700.
- **Verify:** all sockets off, circuit 1550 W -> no entry charging.
- **Verify:** circuit `unavailable`, sockets on -> no charging, power 0, `power_source circuit_unavailable`.
- **Verify:** circuit unset -> output equals the pre-cycle output for the same inputs (golden dict compare).
- **Test:** `test_l1_circuit_below_threshold_not_charging`, `test_l1_circuit_drawing_attributed_once`,
  `test_l1_circuit_drawing_sockets_off_not_charging`, `test_l1_circuit_unavailable_no_fallback_1440`,
  `test_l1_circuit_paused_socket_skipped_for_attribution`, `test_l1_base_above_threshold_clamps_not_charging`,
  `test_l1_circuit_unset_byte_identical`, `test_ev_charging_status_sensor_exposes_l1_circuit` (drives the real merge +
  sensor attributes; must go RED if the merge line is removed) (all in a new `quality/tests/test_l1_circuit_charging_status.py`, driving the
  real `SmartPlugController` with `hass.states` fixtures, no hand-built status dicts).
- **Live:** with sockets on and the CX-90 unplugged, `sensor.ura_ev_charging_status` = `idle` and its
  `l1_circuit.drawing` = false while `sensor.garage_plugs_power_minute_average` reads below 1000 W; during the next real
  charge it reads true with exactly one plug entry carrying power.

### D2: Config surface + wiring + activity-log fix
Options-flow fields (§4), `__init__.py` wiring, strings/translations, clear-list entry in the exact
`(key, conf, label)` tuple shape of `config_flow.py:1090`. Fix C6: `_log_charger_actuation`
reads the configured circuit entity for plug targets instead of the non-existent `"power"` key.

#### Acceptance criteria
- **Verify:** options flow round-trips the three fields; clearing the entity field removes the key and restores
  legacy output.
- **Verify:** an entity picker restricted to `sensor` + `device_class: power`; no code path derives the entity from a
  name.
- **Test:** `test_options_flow_l1_circuit_fields_round_trip`, `test_l1_circuit_clear_restores_legacy`,
  `test_charger_actuation_log_reads_l1_circuit_power`.
- **Live:** after the operator sets the field, the EC options page shows the Emporia sensor and the activity log for
  the next scheduled socket toggle carries a real wattage (not None).

### D3: Self-check trip-wire (zero-fire visibility, no new detector)
Attributes in `l1_circuit`: `last_drawing_at` (ISO, restored only from live state, not persisted), and
`unavailable_since` when the circuit is not numeric. Plus `l1_draw_transitions_today` counter (reset at local
midnight) as the debounce revival trigger. **Rev 2 (MEDIUM-1):** these stamps and the counter are updated ONLY by a
state-change listener on the configured circuit entity (`async_track_state_change_event`, registered at controller
setup, unsubscribed on unload and re-registered when the option changes); `get_status()` only reads them, so display
pollers (`energy.py:13654`, `:14846`) cannot change them by reading. **Rev 2 (MEDIUM-3):** the silence page is in
scope and uses the existing EC helper `_send_nm_alert` (`energy.py:11376`; the reviewer's `:387` was wrong): severity
`low`, once per outage episode (latched until the next numeric read), "L1 circuit unavailable > 60 min while a socket
is on". The 60 min is a module constant (rung 1, `L1_CIRCUIT_UNAVAILABLE_PAGE_S`). No new AnomalyDetector.

#### Acceptance criteria
- **Verify:** `unavailable_since` set on the first non-numeric read, cleared on the next numeric read.
- **Test:** `test_l1_circuit_unavailable_since_set_and_cleared`, `test_l1_draw_transitions_counter_midnight_reset`,
  `test_l1_status_reads_do_not_mutate_counters` (call `get_status()` N times, counters unchanged),
  `test_l1_circuit_unavailable_page_once_per_episode`.
- **Live:** `l1_circuit.last_drawing_at` populates during the next real L1 charge; `unavailable_since` is null.

### D4: Docs
ENERGY_COORDINATOR_MANUAL §2.4: replace the "Known URA gap" bullet with the shipped behavior and the options-flow
step. Card text correction from §3.2. README for the release with the Live criteria above.

#### Acceptance criteria
- **Verify:** §2.4 cites the new CONF keys at file:line and no longer says URA counts 1440 W per socket when the
  circuit is configured.

### D5 (no build): dashboards
ura-v8 and ura-v9 already infer from the circuit. After ship they may read `l1_circuit` instead. Not this cycle; card
it as `URA-V9-DASHBOARD-1` follow-up if the operator wants one source of truth.

## 8. Non-goals
- No car-integration signal (Mazda `plugged_in`, SOC) anywhere in the L1 path.
- No change to any actuation path (TOU, drain, fill-priority, onset, load-shed); they keep acting on the socket switch.
- No change to L2 EVSE status, drain precedence, `DP_L1_RATE_THRESHOLD_KW`, `DP_CHARGER_RATE_L1_KW`.
- No L1 entry added to any battery decision or load forecast (it is not in one today and this cycle does not add it).
- No per-socket identification, no "which car" inference.
- No new Number entities, no DB schema change, no new per-bay power sensor for L1.
- No deletion of the dead per-socket `power_entity` / `assume_charging_when_on` code this cycle (see §10).
- No change to `binary_sensor.ura_energy_l1_charger_garage_a` semantics (Q1).

## 9. Tier

**Tier 2.** Touches `energy_pool.py`, `energy.py` (log helper), `config_flow.py`, `__init__.py`, strings: multiple
files plus a new config surface, so above Tier 1. Not Tier 2-DB: no DAO, schema, persisted payload or dispatched
event shape change (the `ev_charging_status` attributes gain a key; recorder sees an attribute change, not a payload
contract). Not Tier 3 and not elevated under the regression-prone standing policy: §3.2 verifies that no battery,
drain, reserve, arbitrage or forecast decision reads L1 `charging`/`power`, and §3.3 leaves every actuation path
untouched. The regression-prone triggers (strategy logic, shared primitive, cross-coordinator ripple) do not fire.
If the plan reviewer finds any decision reader of `plug_entries` that §3 missed, the cycle becomes Tier 2-DB-elevated
(3 reviews) and the invariant gains that consumer.

Plan review: one adversarial plan review before build (Tier 2 rule), whose first job is re-running the §3 greps.

Code review framings (two, parallel, disjoint):
- **A, correctness + config extremes:** INV-L1-1..3 at threshold/base inversions (base >= threshold), threshold at
  min, circuit at exactly threshold, negative/NaN readings, all socket/pause combinations, byte-identical no-op path.
- **B, lifecycle + surfaces + consumer completeness:** options-flow round trip and clear, reload vs allowlist,
  boot with the circuit entity not yet loaded, counter midnight reset, independent re-grep of every `plug_entries` /
  `get_status` / `.ev_status` reader to confirm no decision consumer.
Then live validation and README write-back.

## 10. Supersession triage (pre-filled for the post-ship audit)

| Item | file:line | Bucket | Reason |
|---|---|---|---|
| Per-socket `power_entity` branch | `energy_pool.py:4752-4777` | DELETE after live validation (card it) | Never reachable from config; per-socket mapping of a shared circuit double-counts, so it is a footgun |
| `assume_charging_when_on` | `energy_pool.py:4783-4799` | DELETE after live validation (same card) | Never reachable from config; superseded by circuit draw |
| `L1_ESTIMATED_POWER_W` | `energy_const.py:1845` | KEEP | Still the unconfigured fallback (portability) |
| `l1_charger_active` | `energy.py:14756` | KEEP (distinct semantics: window open) | see Q1 |

## 11. Parsimony / marginal benefit

The value is honest display: `ev_charging_status` stops saying `charging` and stops showing 2.88 kW when nothing
draws. Since no decision consumes it, the simplest version captures nearly all of it: one circuit read, a threshold
compare, a base subtraction, attribute to one socket. D1 + D2 are the cycle; D3 is a few attributes and the minimum
trip-wire the producer rule asks for.

Rejected as not paying their way:
- A synthetic charger-level entry (new key `l1_garage_a`) instead of attributing to one socket: cleaner model, but
  every display consumer (C2-C5) and the dashboards would need to learn a new key shape. Attribution keeps the shape.
  Revival trigger: a second L1 charger on the same install.
- Debounce/hysteresis: no measured flapping (gap >= 450 W). Revival trigger in §5.
- Auto-learning the base from history: measured base is stable at 120-250 W; a fixed knob is enough. Revival trigger:
  operator reports false idle/charging after adding loads to the Garage Plugs circuit.
- Feeding L1 draw into drain precedence or the load forecast: real, but a separate Tier 3 decision change; card it
  if wanted.

## 12. Open questions for the operator

- **Q1:** `binary_sensor.ura_energy_l1_charger_garage_a` has `device_class: plug` ("plugged in") but means "a
  socket is on" (charge window open). Keep as-is, rename to "L1 charge window", or switch it to "drawing"? Plan
  default: keep, no change.
- **Q2:** confirm the operator will set the circuit field after deploy (the plan does not pre-fill it; no name
  guessing), or authorize the deploy README to include that one options-flow step as part of live validation.

## Plan review 2026-12-08 (adversarial)

Reviewer re-ran the §3 greps independently (`_smart_plugs`, `plug_entries`, `get_status(`, `ev_status`, `get_energy_summary`, `L1_ESTIMATED_POWER_W`, `power_entity`, `assume_charging_when_on`).

**Consumer enumeration: confirmed.** No decision reader of L1 `charging`/`power`. `_smart_plugs` decision paths (`energy.py:7796-7908`, load-shed `:10393-10481`, onset `sensor.py:9980`, `binary_sensor.py:3205`, `energy.py:8480`) read pause sets / switch state / onset fields, never `get_status()` output. `ev_status` readers: `sensor.py:10211` (battery strategy reads only `paused_by_*`, `force_charge_until_iso`), `:11718/:11751/:11812` (display; `:11812` keys `garage_a/b`, not plug ids). `get_energy_summary` reader `binary_sensor.py:3034` reads envoy keys only. `__init__.py:4121-4132` claim verified: `plug_config` holds `self_modulates` only. Tier 2 stands.

Findings:
- **HIGH-1 (Bug #53, plan gap):** D1 puts a top-level `l1_circuit` dict on `SmartPlugController.get_status()`, but the merge at `energy_pool.py:3484-3490` copies only `plug_entries` and `pause_reason_human`. As written, `l1_circuit` never reaches `sensor.ura_ev_charging_status` and the D1/D3 Live criteria fail. Plan must name the merge site edit (C1 is not pass-through for this key) plus a test that asserts `l1_circuit` in the sensor's attributes.
- **MEDIUM-1:** D3 counter `l1_draw_transitions_today` inside `get_status()`: that method runs from several display readers (`energy.py:13654`, `:14846`) at poll cadence, so a counter or `unavailable_since` stamp there is reader-order dependent. Compute in the EC tick, or make it idempotent per reading.
- **MEDIUM-2 (recorder):** `l1_circuit.reading_w` changes every poll on an attribute-copying sensor (`sensor.py:11751`); that creates a recorder row each poll (cf. the B-H1 note at `energy_pool.py:3492`). Round it or keep it out of attributes.
- **MEDIUM-3:** the NM helper exists: `_send_nm_alert` (`energy.py:387`). Make D3 bullet definite; do not leave it as "drop or card".
- **LOW-1:** clear-list entry should follow `config_flow.py:1090` exact tuple shape `(key, conf, label)`.
- **LOW-2:** resolve the INV-L1-2 base>=threshold choice in the invariant itself (charging requires power>0), not "decide in review".

Verdict: **FIX-PLAN-FIRST** (HIGH-1).

### Rev 2 fixes applied 2026-12-08 (overnight orchestrator)

| Finding | Fix in plan |
|---|---|
| HIGH-1 merge drops `l1_circuit` | D1 names the `energy_pool.py:3484-3490` merge edit + `test_ev_charging_status_sensor_exposes_l1_circuit` |
| MEDIUM-1 reader-order counters | D3 stamps/counter move to a circuit state-change listener; `get_status()` read-only + non-mutation test |
| MEDIUM-2 recorder churn | `reading_w` removed from attributes; Live criterion uses `drawing` |
| MEDIUM-3 NM helper | D3 page definite via `_send_nm_alert` (`energy.py:11376`, verified; review's `:387` was wrong), low, once per episode, 60 min rung-1 constant |
| LOW-1 clear-list shape | D2 cites `config_flow.py:1090` tuple shape |
| LOW-2 base >= threshold | settled in §6: charging needs `circuit - base > 0` |

Also verified (HA REST 12-08): `sensor.garage_plugs_power_minute_average` has `device_class: power`, unit W, so the
power-filtered entity picker will list it. Status: READY-TO-BUILD (all HIGH fixed in the plan). Build waits on the
review lane draining below three cards (WIP cap) and on operator Q1/Q2 only if the operator wants a different default.
