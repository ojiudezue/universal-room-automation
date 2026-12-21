# PLANNING — Energy Coordinator charger-only profile

Card: **WIGTON-EVSE-EVIQO-1** (approved, operator 2026-12-20: "install this on Wigton... the first real energy device").
Status: plan, awaiting Tier 2-DB plan review. No version in this doc (assigned at deploy).

Goal: the Energy Coordinator (EC) must run correctly in a house that has **one EV charger and nothing
else** (no solar, no battery, no Envoy, no SPAN, no known rate plan), and then be enabled at Wigton with
the EVIPOWER DFK9 (Eviqo add-on) in EVSE slot A. Portability fix, not a Wigton workaround
(memory `feedback_portability_imperative`). Madrone must be byte-identical.

---

## 0. Institutional context verified

### 0.1 Probe re-verification (the card's scope_probe is a hypothesis; each item re-read)

| # | Probe claim | Verified? | Evidence |
|---|---|---|---|
| P1 | No rate file → built-in PEC table | **YES** | `energy_tou.py:66` `self._rates = rate_table or PEC_TOU_RATES`; absent file → `cls(file_status="absent")` `energy_tou.py:137`; toggle off → `cls(file_status="disabled")` (also PEC) `energy_tou.py:113`. There is no "no rates" state today. |
| P2 | EVSE TOU Management default ON turns charger off every tick above bottom rate | **YES** | `energy_pool.py:1371-1409` (`above_bottom_rate` → `switch.turn_off`, idempotent re-pause, no `_paused_by_us` guard). Switch default `switch.py:2006-2009` `default=True`. |
| P3 | Off-peak ensure-on | **YES** (location approximate) | ensure-on leg referenced `energy_pool.py:219,277,557,1017`; builder re-anchors exact line. |
| P4 | Blind-window guard pauses ON charger off-peak with no SOC | **YES** | `energy_pool.py:1410-1440` (Row 2.5, engages via `_blind_window_guard_engaged`); `energy.py:4944-4981` `blind_hold_active = (not envoy_available) and soc is None` — with no Envoy both are true permanently. |
| P5 | "Battery level unknown before rate change" page fires even in observation mode | **YES** | `energy_battery.py:2403-2458` (docstring: "Fires in observation mode too"); called each tick `energy_battery.py:7342`. |
| P6 | Needs Add Coordinator, not just enable flag | not re-verified here; D3 step 1 makes the operator confirm on the live flow. |
| **NEW-1** | (probe missed) **"Envoy Offline" NM page** | **FIRES** | `energy.py:3806-3840` `_track_envoy_availability`: `envoy_available` (`energy_battery.py:4010`) is False forever with no Envoy → page at the 3rd tick. |
| **NEW-2** | (probe missed) Envoy validation would block EC | **NO — does not block** | `__init__.py:3970` validation runs only `if envoy_eid:`; `config_flow.py:6259` same. Blank Envoy = EC registers, unvalidated. Good; no change. |

### 0.2 Madrone's live rate source (ssh ha, 2026-12-20)
CM options: `energy_tou_rate_file = universal_room_automation/tou_rates.json`, `energy_tou_rate_file_enabled = True`;
file present (`/config/universal_room_automation/tou_rates.json`, 1553 B, `"utility": "PEC"`). So Madrone runs
`file_status="ok"` from its file, **not** the built-in fallback. Madrone battery keys present:
`energy_envoy_entity`, `energy_stream_battery_soc_entity`, `energy_cloud_battery_soc_fallback_entity`,
`energy_reserve_soc_entity`.

### 0.3 REUSE / NEW per proposed piece (prior-art scan: code + plans + memory)

| Piece | Verdict | Evidence |
|---|---|---|
| Battery-present concept | **NEW** `battery_configured` (EC property, computed once at setup from config) | `grep -rn "has_battery\|battery_configured\|_battery_present\|battery_absent\|no_battery"` over `domain_coordinators/*.py` + `*.py`: zero hits. Inputs REUSED: `CONF_ENERGY_ENVOY_ENTITY` `energy_const.py:1443`, `CONF_ENERGY_BATTERY_SOC_ENTITY` :448, stream/cloud SOC + `energy_reserve_soc_entity` keys (live CM). |
| Rate-plan source selector | **NEW** `CONF_ENERGY_RATE_PLAN_SOURCE` (rung 2), **subsumes nothing**; REUSES `CONF_ENERGY_TOU_RATE_FILE_ENABLED` `energy_const.py:1439` and `CONF_ENERGY_TOU_RATE_FILE` (`__init__.py:559-570` resolver) unchanged | `grep -n "RATE_PLAN\|rate_plan" const.py domain_coordinators/energy_const.py config_flow.py`: none. The existing toggle cannot express "none": disabled = PEC (`energy_tou.py:113`). |
| EVSE command gate | **REUSE** the existing EVSE controller + dispatch (`EVSEController.determine_actions` `energy_pool.py:1319`, `_execute_service_action` `energy.py:8838`, `_write_amps` `energy_pool.py:4984`); add one predicate, no new path | — |
| Flat-rate option instead of "none" | **REJECTED** (see §6) | manual `ENERGY_COORDINATOR_MANUAL.md:908` confirms a flat `off_peak` file validates — and then ensure-on turns the charger ON every off-peak tick. |
| EV display sensors | **REUSE** existing slot-A sensors fed from `energy_evse_a_*` | slot keys `energy_const.py:1409-1428`. |
| Energy today/month | **REUSE** HA `utility_meter` helpers (operator action, no code) | Eviqo exposes only `sensor.evipower_dfk9_session_power` (kWh, total_increasing) per card fit_check. |

Prior docs consulted: `PLANNING_ec_blind_window_evse_guard.md` (INV-BW1, guard predicates), `PLANNING_evse_charge_onset_time_v2_ensure_on.md` (ensure-on site), `PLANNING_evse_drain_precedence.md` (DP owner), `RUNBOOK_wigton_ura_reenable.md` (Wigton gates G1..), `ENERGY_COORDINATOR_MANUAL.md` (flat-rate note :908). Memory: `feedback_portability_imperative`, `reference_ec_config_surface`, `project_ev_drain_precedence_cycle`, `project_charge_onset_correct_site`, `feedback_config_first_before_code`.

### 0.4 Config-first check
No existing setting yields "EC observes the charger but never commands it and never pages about a battery":
observation mode still pages (P5) and still runs the Envoy-offline page (NEW-1); EVSE TOU switch OFF stops the
TOU pause but not ensure-on/onset/blind-window/DP owners and restores at default ON on first boot (race);
a flat rate file makes ensure-on actively turn the charger on. Code is required.

### 0.5 Identity model
Not in the identity domain (no F1-F5 fact produced or consumed).

---

## 1. Falsifiable invariants

- **INV-1 (battery-absent):** with `battery_configured == False`, in ANY reachable path the EC never sends an NM
  page whose subject is the battery/Envoy/SOC/grid-fill/export/storm-guard, never engages the blind-window
  guard or drain-precedence on an EVSE, and never issues a service call to a battery/Enpower/Envoy entity.
- **INV-2 (no rate plan, widened after plan review):** with `rate_plan_source == "none"`, in ANY reachable path
  the EC performs **no rate-driven actuation of any kind**: (a) no service call (switch on/off, number set_value)
  whose target is a configured EVSE switch or current-limit entity (slot A/B, small-EVSE peers), whichever owner
  (TOU, ensure-on, onset, excess-solar, solar-follow, blind-window, DP, load-shed, fill-priority, force-charge,
  restore/reconcile) produced it; (b) the `SIGNAL_ENERGY_CONSTRAINT` payload to HVAC is the neutral constraint
  (no coast / shed / pre-cool derived from a TOU period); (c) no other TOU-period consumer (pre-cool, DPM,
  `hvac_covers.py:407 update(energy_constraint)`) acts on a PEC period the house does not have; (d) no load
  shedding, grid import cap or excess-solar charging (fix-up 2026-12-20, Review B #4: under "No rate plan" URA
  never starts, stops or throttles the charger on its own). The only EVSE / plug / current-limit commands are the
  one-time hand-back of a hold URA itself placed before the switch (`_release_own_holds_for_no_rate_plan`, through
  the narrow `_dispatch_own_release`). `none` is valid only with no battery: the options form rejects it when
  `battery_configured_from` is True, and a stored `none` meeting a battery resolves to `legacy` (one WARNING).
- **INV-3 (Madrone byte-identical):** with Madrone's config (key absent, Envoy + SOC configured, rate file
  enabled and present) the action list, NM sends and sensor states are identical to pre-cycle for every tick.

Reviewer D's job is to break each of these with a legal config.

---

## 2. Producer / consumer checks

**`battery_configured` (NEW).** Producer: computed once at EC init = any non-empty of
`energy_envoy_entity`, `energy_battery_soc_entity`, `energy_stream_battery_soc_entity`,
`energy_cloud_battery_soc_fallback_entity`, `energy_reserve_soc_entity`. Config-derived, so no
health dependency and no flap; a reload is the only way it changes. Consumers: the gated sites in §3.
Fire check: Madrone = True (all five set), Wigton = False. Trip-wire: none needed (config, not an event).

**`rate_plan_source` (NEW).** Producer: options flow; key absent ⇒ `rate_plan_source_for_absent_key` (orchestrator decision 2026-12-20, one rule shared by runtime and form default): `legacy` if a battery is configured or `CONF_ENERGY_TOU_RATE_FILE_ENABLED` is on (default on), else `none` (`legacy` = today's behaviour: file if
enabled+valid else PEC). Values: `legacy`, `rate_file`, `builtin_pec`, `none`. Consumer:
`__init__.py:4155-4175` engine construction (`none` still constructs the PEC engine so arithmetic code
paths are unchanged — see non-goal N3) + the EVSE gate `evse_control_permitted` + an attribute on
the TOU period sensor. Forward trace: `none` must reach every EVSE emission owner (§3 table B).

**Charger values at Wigton.** Producer: Eviqo MQTT. `sensor.evipower_dfk9_power` is **kW**. Already
handled on the decision paths: `energy_pool.py:1135-1139` and `:5036-5046` normalise by `unit_of_measurement`.
One raw read remains: `energy.py:8898-8905` reads the charger power state raw into the actuation-log
description (LOW, display only). Fix: route it through the same normalisation helper (builder extracts the
`energy_pool.py:1135` logic into one shared helper if none exists). Consumer: EV power/state sensors, `_get_evse_state`
`is_on` (read from the switch).

---

## 3. Emission / decision-site enumeration

The builder re-runs these greps on the branch and adds any site not listed (Bug Class #53). Greps:
`grep -n "_send_nm_alert(\|_send_boundary_page(\|_safe_notify(\|self._notify(\|fire_stuck_signal(" domain_coordinators/energy*.py`
and `grep -n "services.async_call(\|_execute_service_action(\|_write_amps(" domain_coordinators/energy*.py`.

**Table A — NM pages reachable with no solar/battery/Envoy/SPAN (INV-1).**

| Site | Page | Fires at charger-only today? | Disposition |
|---|---|---|---|
| `energy_battery.py:2403-2458` (call :7342) | Battery level unknown before rate change | YES (P5) | GATE on `battery_configured` (return before dwell bookkeeping) |
| `energy_battery.py:2460-2482` `page_cfg_unknown_forced` | CFG unknown forced | builder verifies | GATE |
| `energy.py:3806-3840` `_track_envoy_availability` | Envoy Offline | YES (NEW-1) | GATE (skip tracking entirely) |
| `energy.py:6903` `_report_must_start_by_held` | Car charging start held | only if DP/blind-window holds | Unreachable once those are gated; GATE anyway on `evse_control_permitted` (no hold can exist) |
| `energy.py:7910` | EVSE power sensor unavailable | possible (Eviqo cloud outage) | JUSTIFIED KEEP — device-health page about the configured charger, valid in any house |
| `energy.py:8085` circuit_anomaly | SPAN circuits | no SPAN configured → builder verifies inert | verify; GATE on circuits configured if not inert |
| `energy.py:8104` Generator | generator entity | not configured → verify inert | verify |
| `energy.py:10872` Storm Guard | Enphase storm guard | needs Enphase entity → verify inert | GATE on `battery_configured` |
| `energy.py:10980`, `:11014` overnight grid fill | battery fill | `battery is None` return at :10966 | verify; GATE on `battery_configured` (cheap belt) |
| `energy.py:11083` grid-charging for storm | battery | battery-only | GATE |
| `energy.py:13106`, `:13227` export zero-fire / export load-shed | battery export | battery-only | GATE |
| `energy.py:13696` EVSE paused for battery fill | fill-priority | battery-only owner | GATE |
| `energy_dtg.py:178,308,336,418` | Enphase DTG schedule | Enphase cloud switch | GATE reconciler on `battery_configured` (no switch configured ⇒ verify it no-ops, then gate) |
| `energy_rte_measure.py:293` | battery RTE monthly | battery counters absent | GATE |
| `energy.py:387,401` notify lambdas (injected) | whatever owners they wrap | builder traces owners | per owner |
| TOU file rejected page `__init__.py:4183` | rate file rejected | only when a file exists and is bad | KEEP (no file at Wigton) |

**Table B — EVSE / battery service calls (INV-1, INV-2).**

| Site | Owner | Gate |
|---|---|---|
| `energy_pool.py:1319` `EVSEController.determine_actions` (TOU pause :1405, blind-window :1410-1530, ensure-on, onset, excess-solar) | EVSE TOU/ensure-on/onset/solar | **Single consumer-side gate** in `_execute_service_action` (below) PLUS early `return []` when `not evse_control_permitted` so pool bookkeeping (`_paused_by_us`, holds) stays empty |
| `energy_pool.py:4984` `_write_amps` (callers :5092 restore, :5493 solar-follow, :5571) | current-limit writes | gate inside `_write_amps` |
| `energy.py:6580, 6731, 6878, 7041` DP transition / reversion / must-start release / restore reconcile | drain precedence | gate on `battery_configured and evse_control_permitted` at the top of each |
| `energy.py:8838` `_execute_service_action` (all 20+ callers :7703-:10648) | everything routed | **backstop**: drop + debug-log any action whose target is a configured EVSE switch/limit entity when `not evse_control_permitted`; drop any battery-entity target when `not battery_configured` |
| `energy_battery.py:9135` `force_redispatch` | battery writes | GATE on `battery_configured` |
| `energy_dtg.py:157` | DTG switch | GATE (Table A row) |
| load-shed EVSE owners (`_paused_by_load_shed`, `energy_pool.py:708`) | load shed | covered by the `_execute_service_action` backstop; load shedding is a non-goal, not re-designed |

The backstop at `_execute_service_action` is the guarantee; the per-owner gates keep bookkeeping honest
(an owner that thinks it paused a charger it never paused would later "resume" it). Both are required.
`evse_control_permitted` = `rate_plan_source != "none"`.

**Table C — rate-driven actuation outside the EVSE (INV-2b/c; added after plan review, verified).**

| Site | What it does | Gate |
|---|---|---|
| `energy.py:9933` `_update_hvac_constraint(tou_period)` → `energy.py:10028-10033` `async_dispatcher_send(SIGNAL_ENERGY_CONSTRAINT, self._build_energy_constraint())` (builder `energy.py:10044`) | publishes coast/shed/pre-cool to HVAC every cycle from the PEC period | under `none`, publish the **neutral** constraint (the same object the EC publishes in an off-peak/normal mode; builder names it by file:line) and skip the mode-change actuation log |
| `hvac_covers.py:407` `update(energy_constraint)` | covers react to the constraint | covered by the neutral constraint; verify no other TOU read |
| pre-cool producers (`coordinator.py:7008-7012`, `hvac.py:285,569,5695 _energy_precool_zones`) | pre-cool ahead of a peak | builder traces whether any reads the TOU period directly rather than via the constraint; gate each direct reader |
| DPM / other TOU-period readers | — | builder runs `grep -rn "tou_period\|SIGNAL_ENERGY_CONSTRAINT\|get_current_period" custom_components/universal_room_automation/ --include='*.py'` (hits today: `sensor.py`, `coordinator.py`, `database.py`, `hvac.py`, `signals.py`, `inclement.py`, `energy*.py`) and classifies each hit as display / log / actuation; every actuation hit gets a gate or a written justification |

Because this cycle now touches the HVAC constraint path, the builder and every reviewer read
`docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md` completely first (CLAUDE.md 5b).

**Table A additions (plan review item 5).**

| Site | Page | Disposition |
|---|---|---|
| `energy_write_verify.py:1614` `WriteVerifier.record_dispatch_failed` (reached from `energy.py:11506` and `energy_battery.py:9153`) | dispatch-failed pages for reserve/battery surfaces | builder verifies it cannot be reached when `battery_configured=False` (callers are battery writes gated in Table B); if any EVSE surface reaches it, it stays (charger dispatch failure is a valid page) |
| `energy_write_verify.py:273` + anomaly detector → NM (reserve cloud-oracle stale anomaly, ~700-711) | reserve oracle stale | verify inert with no reserve entity; GATE on `battery_configured` if not |

**Reads, not commands (plan review item 6).** `energy.py:9083` and `:9285` (`weather.get_forecasts`) and
`energy_outage_ledger.py:389` (`calendar.get_events`) are service *reads*. The `_execute_service_action` backstop
filters by **target entity of command services** only; it never drops these.

---

## 4. Deliverables

### D1: Battery-absent profile
`battery_configured` property on the EC (computed at init, §2). Gate every Table A/B battery row.
Also suppress `blind_hold_active` → False when not configured (the guard has no battery to protect).

**Acceptance criteria**
- **Verify:** charger-only config, 2h simulated ticks incl. a PEC boundary: zero NM sends (NM mock call count 0),
  vs. pre-fix: ≥1 "Battery level unknown" and 1 "Envoy Offline" (discriminates: a still-broken gate shows the count, a
  broken NM wiring would also show 0 at Madrone config — see next).
- **Verify:** same harness with Madrone config + Envoy forced unavailable still sends "Envoy Offline" (proves the gate is
  the config, not a dead NM path).
- **Verify:** charger-only, off-peak, charger ON: blind-window guard never engages; no `switch.turn_off` from Row 2.5.
- **Test:** `test_charger_only_no_battery_pages`, `test_charger_only_envoy_offline_not_paged`,
  `test_madrone_envoy_offline_still_paged`, `test_charger_only_blind_window_inert`, `test_battery_configured_derivation`
  (each of the five keys alone ⇒ True; none ⇒ False).
- **Live (Wigton):** 24h after enable, NM history at Wigton has zero EC pages; `sensor.ura_energy_coordinator_*` diagnostic
  attribute `battery_configured: false`.
- **Live (Madrone):** attribute `battery_configured: true`; battery/Envoy NM titles over 24h equal the pre-deploy snapshot set.

### D2: Rate-plan source + EVSE actuation gate
New options-flow field `CONF_ENERGY_RATE_PLAN_SOURCE` (select: `legacy` / `rate_file` / `builtin_pec` / `none`) in the
Energy step. Absent key absent ⇒ `rate_plan_source_for_absent_key` (orchestrator decision 2026-12-20, one rule shared by runtime and form default): `legacy` if a battery is configured or `CONF_ENERGY_TOU_RATE_FILE_ENABLED` is on (default on), else `none`. Madrone (battery) ⇒ `legacy`, unchanged, no migration write. The form default is the
value the runtime resolves (`rate_plan_form_default` = `resolve_rate_plan_source`), so the form never shows a value the
runtime is not running; an untouched default on an install with no stored key is not written (it changes nothing).
Keying on the Envoy alone would silently strip EVSE control from a SOC-only, no-Envoy install.
`rate_file` = file required (missing/rejected ⇒ treated as `none` for actuation + existing rejected-file page);
`builtin_pec` = PEC regardless of file. With `none`: the engine is still built (N3), EVSE gate closed (§3 Table B),
TOU period sensor gains attribute `rate_plan_source: none`. EC still reports charger power/state/energy.

**Acceptance criteria**
- **Verify:** `none` + EVSE TOU switch ON + mid-peak + charger ON: zero `switch.*`/`number.*` calls to slot-A entities
  over a 24h simulated day (vs pre-fix: one `switch.turn_off` per tick in mid-peak and ensure-on in off-peak).
- **Verify:** `none`: each Table B owner forced to want an action (force-charge on, onset time reached, excess-solar
  stubbed) still emits nothing to EVSE entities; backstop logs the drop.
- **Verify:** `legacy` with Madrone's options ⇒ identical action list to a recorded pre-cycle tick sequence (golden test).
- **Verify:** `rate_file` with file missing ⇒ no EVSE commands (fail closed), not PEC.
- **Verify:** `none` + mid-peak tick ⇒ the `SIGNAL_ENERGY_CONSTRAINT` payload equals the neutral constraint (pre-fix:
  a coast/shed mode); `legacy` + same tick ⇒ non-neutral (discriminates a dead signal from a correct gate).
- **Test:** `test_rate_plan_none_hvac_constraint_neutral_midpeak`, `test_rate_plan_none_no_evse_commands_all_owners`, `test_rate_plan_none_backstop_drops`,
  `test_rate_plan_absent_key_is_legacy_golden`, `test_rate_plan_rate_file_missing_fails_closed`,
  `test_options_flow_rate_plan_default_soc_only_no_envoy_is_legacy`, `test_options_flow_rate_plan_default_bare_is_none`,
  `test_actuation_log_evse_power_kw_normalised`.
- **Live (Wigton):** at 17:00 the published HVAC energy constraint is neutral (EC constraint sensor/attribute);
  charger charging through 17-21: `switch.evipower_dfk9_charging` history shows no off transition with URA context;
  a charge session appears on a **URA** EV sensor (slot-A power/energy), not only on the utility_meter helpers.
- **Live (Madrone):** at least one TOU-boundary transition on `switch.garage_a` carries URA context (gate not
  over-closed); `rate_plan_source` resolves `legacy`; the set of battery/Envoy NM titles over 24h diffs exactly
  against the pre-deploy snapshot (no title missing, none new).

### D2b: INV-3 golden test (plan review item 2)
Fixture generated **on the pre-cycle commit** (tag `pre-review-<version>`) with Madrone's option shape: Envoy set,
stream + cloud SOC + reserve entity set, rate file enabled and present (PEC file copied into the fixture), rate-plan key
**absent**, EVSE slot A with switch + limit. Drive one PEC day at 5-min ticks including at least one TOU boundary
(mid-peak entry and exit) and one Envoy-unavailable flap (≥3 ticks unavailable, then back). Per tick record:
`EVSEController.determine_actions` output, every `_execute_service_action` call (service, target, data), every
`_send_nm_alert` call (title, severity), and the `SIGNAL_ENERGY_CONSTRAINT` payload. Commit the recording as JSON.
On the branch, replay and assert **exact equality**.
- **Mutation proof:** force `battery_configured=False` ⇒ RED (Envoy Offline page missing); force
  `evse_control_permitted=False` ⇒ RED (boundary pause missing, constraint neutral).
- **Test:** `test_madrone_golden_day_byte_identical`.

### D3: Wigton enablement (operator steps + one validation pass; no code)
1. Create two `utility_meter` helpers over `sensor.evipower_dfk9_session_power` (cycle daily, monthly). Optional:
   builder confirms whether slot-A today/month keys are required by the flow; if optional, still create them (the EV
   energy sensors are the logging the operator asked for).
2. Wigton CM → enable energy coordinator (Add Coordinator flow if the enable flag alone does not register EC; record which).
3. Energy step: Envoy blank, battery keys blank, rate plan `none` (harmless to set; required while the legacy rate-file
   toggle is on, which is its default — with the toggle off and no battery the absent key already resolves `none`), slot A: power `sensor.evipower_dfk9_power`, switch
   `switch.evipower_dfk9_charging`, limit `number.evipower_dfk9_current_limit`, today/month = the helpers.
4. Reload/restart per Wigton runbook (`RUNBOOK_wigton_ura_reenable.md` gates still apply; no restart while house sleeps).
5. When the questionnaire returns a rate plan: write `tou_rates.json`, set source `rate_file` (separate operator decision).

**Acceptance criteria**
- **Live:** EC entities exist at Wigton, `battery_configured: false`, `rate_plan_source: none`; one charge session
  logged in the EV energy today sensor; zero EC NM pages; zero URA-context writes on the charger.

### D4: Docs
`ENERGY_COORDINATOR_MANUAL.md` new section "Charger-only house" (the two predicates, the site tables, the selector);
README with the live-validation table written back at both houses.

---

## 5. Knobs

| Number / choice | Knob | Rung | Why / kill-switch |
|---|---|---|---|
| Rate plan source | `CONF_ENERGY_RATE_PLAN_SOURCE` | 2 options flow | per-house structure, set rarely. `none` = EVSE actuation kill switch. |
| Battery present | none (derived from config) | — | deriving from configured entities avoids a second source of truth that could disagree with the entity keys. |
No new numeric thresholds.

## 6. Marginal-benefit notes
- **Flat rate file instead of `none`** (config-only): rejected. Ensure-on turns the charger ON every off-peak tick, which
  is URA overriding the human; the switch-default race on first boot remains.
- **Per-owner gates only, no backstop:** rejected; that is the exact one-missed-site shape. Backstop only, no per-owner
  gates: rejected; owners would hold phantom pause bookkeeping.
- **Auto-detect battery from live entity health:** rejected; flaps on outages and would silence Madrone's real Envoy-offline page.

## 7. Non-goals
- N1 Solar, load shedding, SPAN at Wigton.
- N2 Smart charging at Wigton (TOU scheduling arrives only when a rate file exists; separate card if wanted).
- N3 Cost/billing display with `none`: the engine still prices on PEC internally; cost sensors at Wigton are not
  meaningful until a rate file exists. Card the residual **EC-COST-DISPLAY-NO-RATE-PLAN** rather than null-pathing the
  engine (that touches every arithmetic consumer and breaks INV-3 risk budget).
- N4 Changing Madrone's options; no migration write.

## 8. Tier
**Tier 2-DB (3 framing-disjoint reviews + live validation + README write-back)**, standing policy for energy-strategy,
regression-prone work. Not Tier 3: it adds gates that only *remove* actions and is a no-op on Madrone's config,
proven by the golden test; but the 20+ `_execute_service_action` callers make reviewer framing B a completeness pass.
Framings: **A** correctness of the two predicates + options flow + kW units; **B** completeness: independent re-grep of
Tables A/B, break INV-1/INV-2 with a legal config (e.g. SOC entity set but no Envoy; `rate_file` with bad file);
**C** test authority by per-site mutation (remove the backstop, remove each per-owner gate, confirm a named test goes RED);
plus framing G goal fidelity (charger visible and logged at Wigton, not just silenced).
