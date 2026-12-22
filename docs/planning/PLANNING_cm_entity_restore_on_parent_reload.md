# PLANNING: Coordinator Manager entities restore on a parent (integration) reload

Card: **EC-SWITCH-RESTORE-ON-RELOAD-1** (`docs/planning/kanban.data.yaml`). Planner: ura-planner, 2026-12-21.
Tier: **2-DB (elevated, regression-prone entry lifecycle)**. Not built. No version in this doc.

Read first, completely: `docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md` (HVAC switches/numbers live on the CM
entry and are in scope; nothing in §10 is re-asserted here). Memory: `feedback_parent_entry_reload_watchdog_hazard`
(incl. the 2026-09-06 root-cause correction and the 2026-12-05 CM-reload measurement),
`project_reload_storm_refuted_restart_storm_live`, `project_cm_reload_suppression_cycle_stack`.
`docs/QUALITY_CONTEXT.md` classes in play: #38 (listener leak), #43 (coordinator-absent), #53 (computed-but-not-consumed,
one missed site), #7 (stale data source).

---

## 0. Problem (measured at Wigton 2026-12-21)

A parent (integration) entry reload builds NEW domain coordinators while the Coordinator Manager (CM) entry's
switch/number/select/time entities stay alive. Each entity pushed its operator value onto the OLD coordinator at
`async_added_to_hass`; nothing pushes it onto the NEW one, which runs its constructor default.
Observed: `switch.ura_energy_coordinator_evse_tou_management` off → CM energy save → on 2 s later
(`energy.py:661` default True).

Reload chain (verified this session):
- CM options listener: `_EC_CONSTRUCTION_ENTITY_KEYS - OPTIONS_RELOAD_SUPPRESS_KEYS` changed → `_schedule_parent_reload`
  (`__init__.py:8980-8997`) → `async_reload(parent)` (`__init__.py:8158-8173`).
- Parent unload stops and pops `coordinator_manager` (`__init__.py:~5985-5988`); CM entry is NOT unloaded
  (CM unload branch `__init__.py:6061-6116` runs only for the CM entry itself).
- Parent setup builds fresh coordinators (`EnergyCoordinator(...)` `__init__.py:4219`; HVAC seeded by
  `_seed_hvac_runtime_tunables_from_options` `__init__.py:4540`/`:7239`).

**Every path that reloads the parent** (the fix must cover all, so it cannot live at one caller):
1. `_schedule_parent_reload` (CM listener, `__init__.py:8171`).
2. `_cm_save_and_reload` (config_flow.py:4357): writes CM options at `:4369` (the CM listener may fall through to a CM
   reload BEFORE the parent reloads) and schedules the parent reload at `:4392-4393`. Always races; see §5.
3. Integration entry self-reload on its own options change (`__init__.py:9137`; minus
   `INTEGRATION_OPTIONS_RELOAD_SUPPRESS_KEYS`).
4. Operator "Reload" on the integration entry in the HA UI / `homeassistant.reload_config_entry`.

Other reload paths, for the invariant: **HA restart** (all entities re-add after coordinators exist or via the existing
deferred-on-READY restore — the boot path, not broken); **CM entry reload** (entities re-add against the live
coordinators — restores through each entity's own path; measured safe 2026-12-05); **room entry reload** (room
entities restore onto the room coordinator, which is rebuilt in the same entry — not this bug; out of scope).

## 1. Institutional context verified

### Greps run (this session)
- `grep -n "_schedule_parent_reload|async_forward_entry_setups|async_unload_platforms|SIGNAL_.*COORDINATOR_READY" __init__.py`
  → parent forward `:4911`/`:5020`, CM forward `:5164`, unloads `:5777`/`:6048`/`:6115`/`:6123`, helper `:8158`, call `:8997`.
- `grep -n "async_reload(" __init__.py config_flow.py` → `__init__.py:8171`, `:9137`; `config_flow.py:2299` (ZM),
  `:4393` (parent). These are the four parent-reload paths above (plus the UI).
- `grep -n "deferred_landing|COORDINATOR_READY" *.py` → READY re-land prior art:
  `HVACGuestModeActuationSwitch` (`switch.py:2451-2601`, `deferred_landing_restore_entity`, HVAC doc §110 "Switch 01
  re-lands its last value on a rebuilt (unresolved) coordinator on READY"), `HVACDynamicPresetSwitch`
  (`switch.py:2157-2428`, one-shot deferred), `HVACPreConditioningSwitch` (`switch.py:2721-2792`, one-shot deferred),
  EC factory switches (`switch.py:1462-1700`, subscribed unconditionally but no-op once `_deferred_restore` is False),
  two HVAC Numbers (`number.py:3685-3816`), `binary_sensor.py:3871`, `button.py:1841`/`:2021`.
- AST enumeration script (scratch, reproduced in Appendix A): 92 entity classes in switch/number/select/time/button that
  reach a domain coordinator via `coordinator_manager`.
- Builder branch `worktree-agent-adb0e698304bcb2bc` (`fd7fecbe0`, `2faee91a5`): +54 lines `switch.py` (EC factory:
  `_known_value` + weakref `_bound_ec_ref` + `_reconcile_ec` on READY / entities-update), real-platform tests
  `quality/tests/test_ec_switch_restore_on_reload.py`.

### REUSE / BUILD verdict per piece
| Piece | Verdict |
|---|---|
| CM entry reload as the restore mechanism | **REUSED** `hass.config_entries.async_reload` (HA core); CM unload branch `__init__.py:6061-6116` + CM setup `:5040-5164` already restore every entity through its own path; cost measured 2026-12-05 (≈400 entities, 1-2 s, worst API 146 ms, no watchdog) |
| "CM must re-add after parent reload" flag | **NEW** one `hass.data[DOMAIN]` key (`cm_rebind_pending`). Grep of `const.py`, `__init__.py` for `rebind|cm_reload_pending|parent_reload` → no equivalent. `cm_last_applied_options` (`__init__.py:8227`) is a different concern (diff snapshot) |
| Per-entity READY re-apply mixin | **REJECTED** (see §3, option C) |
| Builder's EC instance tracking | **DROP** (see §3, D4) |
| State-write hold marker + predicate | **NEW** `cm_state_write_hold` key, `_cm_state_write_held` in `cm_rebind.py` (build file); no equivalent after grep for `write_hold|state_hold` |
| Kill switch | **NEW** module const `CM_REBIND_ON_PARENT_RELOAD_ENABLED` (rung 1) — no equivalent after grep of `const.py` |

### Prior plans consulted
- `PLANNING_cm_option_writeback_reload_suppression.md` (v4.7.26/27): made `entry.options` the sole source for EC/HVAC
  Numbers and dropped RestoreEntity there — so those Numbers seed their value at entity `__init__` and push at
  `async_added_to_hass`; a CM re-add re-pushes them for free.
- `PLANNING_reload_watchdog_hazard.md`, `AUDIT_integration_options_reload_classification.md`,
  `PLANNING_integration_reload_comprehensive_2026_09.md`: the stall is the PARENT's singleton teardown under live
  children, not CM. This plan adds a CM reload AFTER the parent is fully set up, so it adds no work inside the stall
  window.
- `PLANNING_room_config_reload_suppression.md`: room scope, unaffected.

### Code surveyed
`__init__.py` 4205-4235, 5040-5050, 5975-6000, 6060-6125, 8150-8200, 8940-9010; `switch.py` 1405-1710 (+builder diff);
`number.py` 1349-1420, 2830-2920; `energy.py` 330-352, 14922-14935.

## 2. Falsifiable invariant

**INV-RB:** After ANY parent reload path (§0 items 1-4) completes, and within `CM_REBIND_DEADLINE_S` (30 s) of the
parent's `async_setup_entry` returning, for EVERY CM-entry switch/number/select/time entity whose value is applied to a
domain coordinator, the value the running coordinator uses equals the value the entity shows, which equals the value
the operator last set. And no path makes the entity show the coordinator's default as if the operator had chosen it.

Break it with: a parent reload where the CM entry is not LOADED (disabled / setup error), a parent reload while a CM
reload is already in flight, two parent reloads back-to-back, a parent setup that FAILS (unload ran, setup raised), a
CM save that changes a construction key AND a non-allowlisted key in one save (both the parent reload and the CM reload
`_rest` path at `__init__.py:8999-9004` fire), and master switch `CONF_DOMAIN_COORDINATORS_ENABLED` off.

Accepted window (stated, not hidden): between new-coordinator start and CM re-add (seconds), the new coordinator runs
defaults. This is the same window a cold boot has today, guarded by the same deferred-restore machinery. D0 measures it.

## 3. Options weighed (marginal benefit)

Config-first: no knob or option fixes this; the only operator workaround is re-toggling every affected entity after
each energy-mapping save. Code is needed.

| Option | Covers all ~N classes? | New ingredients | Verdict |
|---|---|---|---|
| **B (recommended): reload the CM entry once after every parent setup that followed a parent unload** | Yes, through each entity's own restore path, no per-class code | One flag + one scheduled `async_reload` of a cheap entry | **Simplest that captures ~100 %** |
| A (builder): unload CM platforms inside parent unload, re-forward them inside parent setup | Yes | Driving another entry's platforms from inside parent unload/setup (non-standard; runs on HA stop too); adds work INSIDE the parent's stall window | Same coverage as B, more risk in the hazardous window. Reject |
| C: generic re-apply on `SIGNAL_*_COORDINATOR_READY` in a shared mixin | Only classes migrated to it (92 candidates, ~5 coordinator signals) | 92-site migration; Bug Class #53 by construction | Reject: one missed class = the bug |
| D: apply construction keys in place (no parent reload) | Only path 1; paths 2-4 still break | Rebuilding EC entity wiring live | Reject as primary; optional later perf work |
| E: restart instead of reload | Yes | ~5 min outage per save; contradicts the 12-05 measurement that CM saves are safe any hour | Reject |

B vs A margin: A only saves the (already accepted) seconds window if platforms were re-forwarded before coordinators
start, which A does not do either (entities need the coordinator to exist). So A's marginal benefit is ~0 and its
marginal ingredient is new work inside the watchdog-hazard window.

## 4. Producer / consumer

- **Producer** of the value a coordinator runs on: (1) constructor default; (2) parent-setup seeding from `cm_config`
  (e.g. `EnergyCoordinator(reserve_soc=...)` `__init__.py:4219`, `energy.py:351` off-peak drain targets from the
  `ec` dict, `_seed_hvac_runtime_tunables_from_options`); (3) entity push at `async_added_to_hass` / deferred READY;
  (4) entity setter on toggle; (5) options in-place apply `_apply_in_place`. On a parent reload only (1)+(2) run. Values
  covered by (2) are NOT exposed; values living only in (3)/(4) are. Fire check: Wigton 12-21 shows (3) never re-fires on
  a parent reload (evse_tou_management flipped).
- **Consumers:** every coordinator decision reading the attribute (trust decisions, e.g. EVSE TOU gating, HVAC preset
  logic); entity `is_on`/`native_value` (display). Asymmetry: switches whose `is_on` reads the coordinator live SHOW the
  default (exposed-visible); Numbers/selects that cache `self._value` SHOW the operator value while the coordinator
  runs (1)/(2) (exposed-hidden, worse) unless (2) seeds the same key.
- **New producer:** `cm_rebind_pending` → CM reload. Zero-fire trip-wire: counter `cm_rebinds_total` +
  `parent_setups_after_unload_total` on the existing CM diagnostics surface (D3); an anomaly fires when a parent
  setup-after-unload is not followed by a rebind within the deadline.

## 5. Site enumeration and hook rules

**HA core behaviour the hook relies on (checked in the repo venv, HA 2026.2.3,
`homeassistant/config_entries.py`; the builder MUST re-cite from the live HA 2026.12.x source and record the version):**
- `ConfigEntries.async_reload` takes `entry.setup_lock` and runs unload, then setup, inside it (`config_entries.py:2285-2320`).
  Two reloads of one entry therefore SERIALIZE: the second waits and then does a full unload and setup of its own.
  A rebind scheduled while a CM reload is in flight is not lost. It runs after the in-flight one, against the coordinators
  that exist at that point.
- On HA stop, `_async_shutdown` (`config_entries.py:2176-2180`) calls `entry.async_shutdown()` per entry and does NOT
  call `async_unload_entry`. So a stop never sets the flag. Guard anyway: no rebind is scheduled when `hass.is_stopping`.

**Hook rules (both in `__init__.py`; the only place parent unload/setup run, so all four §0 paths are covered):**
1. **Set:** in the parent unload branch (`entry_type == ENTRY_TYPE_INTEGRATION`, around `:5985`), set
   `hass.data[DOMAIN]["cm_rebind_pending"] = True` whenever a CM entry EXISTS and is not `disabled_by`, whatever its state
   (LOADED, SETUP_IN_PROGRESS, mid-reload). Never test LOADED here.
2. **Gate at parent setup end** (after coordinators start and their READY signals fire, before `return True`):
   pop the flag. Schedule `hass.async_create_task(async_reload(cm_entry_id))` (untracked-ok, same rationale as `:8170`)
   iff ALL of:
   (a) coordinators actually STARTED: a local flag `_cm_coordinators_started` set only after the manager's `async_start`
   returns (build `ee8e8c6ce`, `__init__.py:~4646`), passed to the setup-end helper. Do NOT test
   `hass.data[DOMAIN]["coordinator_manager"]`: it is stored BEFORE `async_start` (`__init__.py:4641`), so it is present
   when start raised and the error was swallowed (`~:4851`). The flag is False on master off and on a swallowed init/start
   failure (corrected 2026-12-21 from build evidence);
   (b) a CM entry exists and is not disabled;
   (c) `not hass.is_stopping`;
   (d) `CM_REBIND_ON_PARENT_RELOAD_ENABLED`.
   It NEVER skips because a CM reload is in flight (serialization above). If (a) fails, the flag is popped and logged at
   INFO (`cm rebind skipped: no coordinators`) and is NOT counted as a miss (D3). Parent setup that RAISES leaves the
   flag set; the next successful parent setup discharges it, and a restart clears `hass.data`.
3. Callers `:8171`, `:9137` and `config_flow.py:4392` stay unchanged.
4. **Races, all covered by serialization:** the mixed save (`__init__.py:8999-9004`) and `_cm_save_and_reload` can both start a
   CM reload BEFORE the parent reload. That reload re-adds the entities onto the OLD coordinators, and the post-setup
   rebind then re-adds them onto the new ones. Two CM reloads are acceptable; zero CM reloads after the new coordinators
   start is not.
5. **No loop:** CM setup writes its own options (`:5080`, `_drop_retired_cm_option_keys` `:5469`) before its listener
   is armed, and none of those keys are construction keys, so a rebind never schedules a parent reload. A test pins this.

6. **State-write hold for the EC factory switches (build finding 2026-12-21, option (b) below).** Build `ee8e8c6ce`
   D0 over 159 CM entities: 39 lose their value without the rebind and 10 still do with it. The 10 are the EC factory
   switches (`battery_aware_ev_charging`, `energy_saver_pre_cool`, `evse_solar_aware_charging`, `evse_tou_management`,
   `grid_arbitrage`, `grid_import_cap`, `load_shedding`, `occupancy_weighted_prediction`, `smart_battery_fill`,
   `summer_peak_export`).
   - **Mechanism:** their `is_on` reads the coordinator attribute live. The new EC's READY / entities-update signals make
     them call `async_write_ha_state`, which publishes the NEW EC's default. HA saves that state when the rebind removes
     the entity (`restore_state.py:251-266`), so the re-added entity restores the default.
   - **Rule:** a marker `hass.data[DOMAIN]["cm_state_write_hold"]` is set in `mark_cm_rebind_pending` (parent unload).
     While it is set, the factory's NON-operator write paths skip `async_write_ha_state`, so the state machine keeps
     showing the operator's value until the rebind removes and re-adds the entity. The skipped paths are
     `_handle_entities_update`, the non-deferred branch of `_handle_ec_ready`, and `_retry_restore`. One shared predicate
     `_cm_state_write_held(hass)` in `cm_rebind.py` serves all three.
   - **Not held:** `async_turn_on` / `async_turn_off`. An operator toggle inside the window is a new operator value: it
     is written to the new EC and to state, and the rebind restores it. The restore landing inside `async_added_to_hass`
     is also not held: it runs after the re-add, by which time the hold is discharged.
   - **Discharge (suppression needs a discharge):** (i) at the START of the CM entry's unload (`__init__.py:6061`),
     before platforms unload, so removal saves the held state; (ii) on the rebind-skipped path (rule 2 gate false);
     (iii) a backstop `async_call_later(CM_REBIND_DEADLINE_S)` that clears it and counts a D3 miss. A test pins each one.
     Cold boot never sets it.

**Decision for the 10, options weighed:**
| Option | Sites | Watchdog window | Verdict |
|---|---|---|---|
| (a) unload the CM entry at the START of parent unload (builder-tested: 0 mismatches) | 1 | Adds a CM platform unload INSIDE the parent unload, the hazardous window (memory 2026-09-06: the stall is parent teardown under live children) | Reject: it works, but it puts load in the one place we must not |
| **(b) hold the factory's non-operator state writes while a rebind is pending** | 3 call sites + 1 predicate, one class (`_ec_switch_factory`) | No added work in the parent unload (setting a dict key) | **CHOSEN**: smallest safe site; the hold has three discharges |
| (c1) save the operator value in options (option F for the EC factory only) | 12 keys x 4 sites | none | Reject now: it is the F missed-site surface, parked in §12 |
| (c2) stop `is_on` reading live (cache the operator value in the entity) | factory `is_on` plus every setter | none | Reject: it changes the display-vs-truth contract for every path and hides real EC changes (the options in-place apply) |

**Side effects of one extra CM reload (verdicts):**
| Effect | Site | Verdict |
|---|---|---|
| Camera twin health torn down and rebuilt | `__init__.py:6106-6114`, `:5457-5459` | ACCEPT with a guard: while it is absent, rooms "page every device" (code comment). The test asserts that a rebind sends no NM/page; if it does, the builder adds a short hold, which is a plan amendment |
| D-NEST device-tree sweep handles torn down and re-armed | `:6098` | ACCEPT: idempotent sweep. The test asserts no device-registry write on a rebind with an unchanged tree |
| R1/R2 merge force-off flag popped | `:6086-6091` | ACCEPT: one-shot migration flag whose pop is its intended discharge |
| NM knob cache invalidated | `:6066-6071` | ACCEPT: re-read from options |
| `cm_last_applied_options` snapshot cleared, then re-seeded at setup end | `:6081-6083` | ACCEPT: the re-seed equals current options, so no spurious diff |
| In-memory state of CM entities WITHOUT RestoreEntity or options seeding is reset | Appendix A rows `restore=0 opts=0` | PRE-EXISTING on every CM reload today; B adds more CM reloads. D0 runs a CM-reload-only variant. Every class that loses its value there is LISTED in D0's report and carded (not fixed here) |
| Startup/boot notifications | CM setup | Test: a rebind sends no NM and no "restarted" message |

The entity classes are in Appendix A (92 rows, AST-derived, a hypothesis only). D0's registry enumeration is the authority.

## 6. Deliverables

### D0: Real-reload exposure harness (measure first, go/no-go)
A test that sets up integration + CM entries on the real platforms (pattern from the builder's
`test_ec_switch_restore_on_reload.py`), sets every CM switch/number/select/time to a NON-default value, runs
`hass.config_entries.async_reload(parent)`, and for each entity compares the entity value against the coordinator
attribute it drives. Output: the exposed list (expected to confirm the 13 EC factory switches, the HVAC/Security/Safety switches + the Number/Select claims, and
to show which "worse" Numbers are actually seeded by (2) and therefore safe, e.g. `_HVACTunableNumber` keys covered by
`_seed_hvac_runtime_tunables_from_options`).
- **Fail closed (#62):** enumerate the CM entry's switch/number/select/time entities from the ENTITY REGISTRY
  (`er.async_entries_for_config_entry`). Every one must have either an entity→coordinator-attribute mapping in the
  test table or an explicit, reasoned exclusion. An unmapped entity FAILS the test.
- Two variants: after a parent reload, and after a CM-only reload (the pre-existing loss list, §5 table).
- **Verify:** on develop (no fix) the harness reports ≥1 mismatch, including `evse_tou_management`.
- **Test:** `test_cm_rebind_on_parent_reload.py::test_d0_exposure_matrix_pre_fix` (marked expected-fail on develop
  baseline, then flipped by D1).

### D1: CM rebind after parent reload
Flag + scheduled CM reload per §5; kill const `CM_REBIND_ON_PARENT_RELOAD_ENABLED = True` (rung 1; False = today's
behaviour); deadline const `CM_REBIND_DEADLINE_S = 30` (rung 1, trip-wire only).
- **Verify:** D0 matrix shows zero mismatches after a parent reload for every exposed class.
- **Verify (discriminating):** the CM entry's entities get a NEW `async_added_to_hass` call (count) after the parent
  reload; under a different failure (CM reload ran BEFORE parent setup finished) the matrix still mismatches — the test
  asserts order: rebind starts after parent setup returned.
- **Verify:** kill const False → matrix mismatches exactly as D0 baseline (proves the hook is load-bearing).
- **Verify:** master switch off, or CM init failed → flag popped, INFO line, no reload, no miss counted. CM entry
  disabled → no flag. A CM entry mid-reload at parent unload → flag set, and the rebind runs after (serialized).
- **Verify (D0 is the proof):** the matrix over the registry's 159 CM entities shows 0 mismatches after a parent reload.
  The Wigton repro (`evse_tou_management` off → parent reload → still off; strict-xfail in `ee8e8c6ce`) loses its xfail
  marker and passes. Without the hold (mutation), exactly the 10 EC factory switches mismatch.
- **Mutation anchors (hold):** remove the guard in each of `_handle_entities_update`, `_handle_ec_ready` and
  `_retry_restore` → `test_d1_ec_factory_hold_<site>` goes RED for each; remove discharge (i) → a test asserting the
  switch updates normally after the rebind goes RED; remove backstop (iii) → `test_d1_hold_backstop_discharges` goes RED.
  Also `test_d1_toggle_during_window_survives_rebind` and `test_d1_gate_uses_started_flag_not_manager_presence`.
- **Test:** `test_d1_cm_save_and_reload_race`, `test_d1_rebind_never_reloads_parent` (parent setup count stays 1 across a rebind),
  `test_d1_no_rebind_when_cm_init_failed`, `test_d1_no_rebind_when_stopping`, `test_d1_flag_set_while_cm_reloading`,
  `test_d1_rebind_sends_no_nm`, `test_d1_all_four_parent_reload_paths` (options listener, `_cm_save_and_reload`, integration self-reload,
  direct `async_reload`), `test_d1_mixed_save_order`, `test_d1_parent_setup_failure_keeps_flag`,
  `test_d1_back_to_back_parent_reloads_one_rebind_each`, `test_d1_cm_not_loaded_noop`,
  `test_d1_restart_path_unchanged` (cold setup: no rebind).
- **Mutation anchors (Review C):** delete the flag set; delete the setup-end pop; invert the LOADED check → a named
  test goes RED for each.

### D2: Watchdog / stall guard
The rebind runs after parent setup returns, as its own task, never inside parent unload/setup.
- **Verify:** no `await` on the CM reload inside parent setup (AST/grep test `test_d2_rebind_not_awaited_in_setup`).
- **Live:** stall monitor (`/home/okosisi/stallmon.py`: 2 s API probe + house state + container StartedAt) during the
  Wigton check; pass = no API gap > 2 s, container restarts unchanged.

### D3: Trip-wire
The counters live in `hass.data[DOMAIN]["cm_rebind_stats"]` (`parent_setups_after_unload`, `rebinds_scheduled`,
`rebinds_skipped_no_coordinators`, `last_*_ts`). They reset only on restart, NOT on the CM reload they count.
The CM diagnostics entity only DISPLAYS them. An anomaly goes to NM when a parent setup-after-unload with (a)-(d) true
has no rebind scheduled within `CM_REBIND_DEADLINE_S`.
- **Test:** `test_d3_tripwire_fires_when_rebind_suppressed`, `test_d3_counters_survive_cm_reload`.

### D4: Builder branch disposition (operator-confirmed 2026-12-21: DROP)
The `switch.py` changes on `worktree-agent-adb0e698304bcb2bc` are not merged and not carried into this plan. Only its
real-platform test harness idea is reused in D0. No parked revival; option F (§12) is the path if the window ever matters.

## 7. Live (MADRONE, operator 2026-12-21)
Hazard: at Madrone, a parent reload is the integration-entry reload with the watchdog history. Run it only while the
house is awake, with `/home/okosisi/stallmon.py` running and the operator told first.

**Key choice (fixes review M-8).** Every lifetime-counter key is persisted: `save_envoy_cache` (`energy.py:3280-3290`)
and `save_midnight_snapshot` (`energy.py:3150-3162`, `database.py:5978-6054`) store them, and the RTE measure reads
charged/discharged. So no lifetime key qualifies. Rule: before the check, the orchestrator reads Madrone's CM options and
picks a key in `EC_CONSTRUCTION_ENTITY_KEYS` (`energy_const.py:3224-3245`) that satisfies all of:
- its attribute is not read by `save_envoy_cache`, `save_midnight_snapshot`, `energy_rte_measure`, reserve, drain or EVSE logic (grep proof in the check record);
- it is UNSET or unused at Madrone (candidate: `CONF_ENERGY_UTILITY_METER_ENTITY` when Madrone uses the utility
  statistic-id path, which leaves the legacy meter branch dormant; verify that).
If no key qualifies, use path 4 instead: the operator presses Reload on the integration entry. It runs the same unload and
setup hook with no option change, and the D1 tests already cover the save paths. Record which one was used and why.

**Steps:**
1. Record the UI value AND the coordinator value of every D0-exposed entity (D0 report list). Set
   `switch.ura_energy_coordinator_evse_tou_management` and one HVAC switch to non-default.
2. Save 1 (change the chosen key), then wait 60 s.
3. **Abort path:** if save 1 shows an API gap over 2 s, a watchdog miss or a container restart, do NOT do save 2 live.
   Restore the key's value in options at the next planned restart (an options edit with HA down, or the first save after
   boot, bundled with a deploy restart). Record a FAIL on D2.
4. Otherwise do save 2 (revert).
5. Pass: each save logs the parent reload, then `cm rebind scheduled`; within 30 s every listed entity's UI value =
   coordinator value = the step-1 value; stallmon clean; house state unchanged; `cm_rebind_stats` counters equal; and
   `sensor.ura_coordinator_manager_ura_setup_duration` shows the setups with no restart beside them.

## 8. Numbers and knobs
| Name | Value | Rung | Why |
|---|---|---|---|
| `CM_REBIND_ON_PARENT_RELOAD_ENABLED` | True | 1 module const | Back-out switch; False = today's behaviour exactly |
| `CM_REBIND_DEADLINE_S` | 30 | 1 module const | Trip-wire bound only; drives no behaviour |

## 9. Non-goals
Removing the parent reload for construction keys (option D); the integration-entry stall (Option C/D decoupling,
separate card); room-entry reloads; making coordinators wait for entity restore (closing the seconds window); per-class
READY migration; any change to coordinator defaults.

## 10. Tier
**Tier 2-DB elevated** (trust-hierarchy ripple across EC/HVAC/Security/Safety entities via entry lifecycle; watchdog
history). Three framings: A = correctness of the hook across the four paths + failure/ordering cases;
B = lifecycle/races (concurrent reloads, setup failure, HA stop during reload, listener leaks #38);
C = test authority via per-site mutation on D1 anchors. Not Tier 3: one hook site pair, no per-emission-site threading.
One adversarial plan review before build.

## 11. Operator decisions (2026-12-21)
1. The seconds window is acceptable; the complete fix (option F) is sized in §12 before choosing.
2. Builder EC switch code: dropped.
3. Live check at Madrone (§7).

## 12. Option F (complete fix) and B+F

**F:** extend the v4.7.26/27 "entry.options is the sole source" pattern to every exposed switch/select: a toggle writes
its value into CM options through the in-place-apply allowlist, and parent setup seeds the coordinator from `cm_config`
at construction, so a rebuilt coordinator never runs a default (closes the window B accepts).

**Count (AST-verified, Appendix A, this session; switch/select/time classes that push to a coordinator and read no
options):** 27 switch classes + 3 select classes + 0 time (`EVChargeOnsetTimeEntity` `time.py:187` already reads
options). Buttons are stateless and excluded. Of the 27 switches, `_ECSwitch` (`switch.py:1380`) is one factory class
with 12 instances (12 option keys) and `_PresenceKillSwitchBase` (`switch.py:4055`) has 4 subclasses (4 keys).

**Where F is wrong or impossible (excluded, 7 classes):**
- `EgressIdentityFaceFailsafeDrillSwitch` (`switch.py:939`): a drill; persisting it is wrong.
- `HVACGuestModeActuationSwitch` (`switch.py:2432`): deliberate tri-state, "no saved state → OFF" and the S10
  restore semantics (HVAC STATE_OF_PLAY Batch C); an options seed would change that rule. Already re-lands on READY.
- `_HouseStateOverrideSelectBase` / `CMHouseStateOverrideSelect` (`select.py:228`, `:313`): a transient operator
  override; seeding it at construction would re-assert a stale override after every reload and restart.
- `ZonePresenceModeSelect` (`select.py:359`): builder confirms entry ownership; if it is a Zone Manager entity it is
  out of scope here.
- Crossing/Interior vision shadow/authority switches (`switch.py:1056`, `:1119`, `:1194`): builder confirms whether
  their coordinator is rebuilt by the parent (if they live on a singleton that survives, F is unnecessary).
**Migrating set:** about 22 switch classes = about 37 option keys (12 EC + 4 presence + about 21 singles). The exact
list is fixed by D0, which proves which are actually exposed.

**Per-class work:** (1) a new `CONF_*` key in `const.py` / `energy_const.py` / `hvac_const.py`; (2) the toggle writes
options BEFORE `async_write_ha_state` (the `OffPeakDrainNumber` setter pattern, `number.py:1349`); (3) drop
RestoreEntity / deferred-restore / retry chain; (4) a seed line in parent setup for the owning coordinator (EC ctor
kwargs `__init__.py:4219` or a setter after build; HVAC `_seed_hvac_runtime_tunables_from_options` `:7239`; Security,
Safety, Presence, Compliance seeders do not exist and are NEW); (5) add the key to `OPTIONS_RELOAD_SUPPRESS_KEYS`
(`__init__.py:7699-7925`) plus an `_apply_in_place` dispatch entry; (6) a one-time migration seeding options from the
entity's last restored state, or the first boot after ship reverts every switch to default (the largest single risk).

**Files:** `switch.py`, `select.py`, `__init__.py` (allowlist, apply dispatch, 5 seeders, migration), `const.py`,
`energy_const.py`, `hvac_const.py`, the coordinators' ctors/setters (`energy.py`, `hvac.py`, `security.py`,
`safety.py`, `presence.py`, compliance), tests. No `strings.json` (the keys are not form fields).

**Risks:** options-write churn (every toggle = an `async_update_entry` and a listener fire; diffed and allowlisted, so
no reload, but a missed allowlist key = a CM reload per toggle; an EC construction key collision = a PARENT reload per
toggle, the Madrone watchdog hazard); Bug Class #53 by construction (about 37 keys x 4 sites: setter, allowlist, apply
dispatch, seeder; one missed seeder = this bug again for that key); migration correctness; the toggle-vs-options race
(entity write and listener apply on the same key).

**Tests:** D0 matrix after a parent reload with B disabled (F alone must be zero-mismatch); per-key AST completeness lint
(every migrated `CONF_*` appears in allowlist + dispatch + a seeder); migration test from restored state; per-site
mutation for each seeder (Review C); cold-boot round trip.

**Tier:** F = Tier 3 (one value threaded through 4 sites x about 37 keys, the missed-site failure mode). B = Tier 2-DB.

**Size (builder-hours, estimate):** B about 4-6 h build + tests. F about 25-35 h build + about 37-key test matrix, plus
4 Tier-3 reviews and two plan reviews.

**B+F:** ship B now (closes the user-visible bug on all reload paths). Park F with revival trigger: "a coordinator
decision measured acting on a constructor default inside the rebind window" (the D3 trip-wire is extended to record
the first decision tick inside the window). B stays useful after F as the backstop for any key F misses.

**Recommendation:** B now, F parked. F's marginal benefit is closing a seconds window the operator accepts and that boot
already has. It costs about 6x the build plus Tier-3 review, a 37-key missed-site surface, and a migration that can
revert every switch on its first boot.

## Appendix A: AST enumeration (hypothesis; D0 is authority)
Columns: file:line, class, RestoreEntity/last-state read, reads entry.options, READY signals subscribed.
```
switch.py:848	EnergyObservationModeSwitch	restore=1	opts=0	ready=-
switch.py:939	EgressIdentityFaceFailsafeDrillSwitch	restore=1	opts=0	ready=-
switch.py:1056	CrossingVisionShadowSwitch	restore=1	opts=0	ready=-
switch.py:1119	CrossingVisionCensusAuthoritySwitch	restore=1	opts=0	ready=-
switch.py:1194	InteriorVisionSwitch	restore=1	opts=0	ready=-
switch.py:1288	MemoryNMConditioningSwitch	restore=1	opts=0	ready=-
switch.py:2012	ECEvTouSwitch	restore=1	opts=0	ready=ENERGY
switch.py:2147	HVACDynamicPresetSwitch	restore=1	opts=0	ready=ENERGY
switch.py:2432	HVACGuestModeActuationSwitch	restore=1	opts=0	ready=HVAC
switch.py:2609	HVACPreConditioningSwitch	restore=1	opts=1	ready=HVAC
switch.py:2799	HVACOverrideArresterSwitch	restore=1	opts=0	ready=HVAC
switch.py:2931	HVACTempArresterOverrideSwitch	restore=0	opts=1	ready=-
switch.py:3084	HVACACResetSwitch	restore=1	opts=0	ready=HVAC
switch.py:3218	HVACACNudgeSwitch	restore=1	opts=0	ready=HVAC
switch.py:3358	HVACObservationModeSwitch	restore=1	opts=0	ready=HVAC
switch.py:3498	HVACConsensusDeferGateSwitch	restore=1	opts=0	ready=-
switch.py:3567	HVACD5EnableSwitch	restore=1	opts=1	ready=-
switch.py:3651	ComplianceConsensusDeferGateSwitch	restore=1	opts=0	ready=-
switch.py:3725	SafetyObservationModeSwitch	restore=1	opts=0	ready=-
switch.py:3815	SecurityObservationModeSwitch	restore=1	opts=0	ready=-
switch.py:3905	PresenceObservationModeSwitch	restore=1	opts=0	ready=PRESENCE
switch.py:4055	_PresenceKillSwitchBase	restore=1	opts=0	ready=PRESENCE
switch.py:4307	HVACZoneIntelligenceSwitch	restore=1	opts=0	ready=-
switch.py:4385	HVACZoneSweepSwitch	restore=1	opts=0	ready=HVAC
switch.py:4499	HVACSolarCoverSwitch	restore=1	opts=0	ready=-
switch.py:4580	HVACACRampMasterSwitch	restore=1	opts=1	ready=HVAC
switch.py:4778	HVACPreArrivalSwitch	restore=1	opts=0	ready=-
switch.py:4854	HVACFastRoomResponseSwitch	restore=1	opts=0	ready=-
switch.py:4931	HVACHealthAlertsSwitch	restore=1	opts=0	ready=HVAC
switch.py:5013	HVACFanControlSwitch	restore=1	opts=0	ready=HVAC
switch.py:5560	SecurityDelegateLightsSwitch	restore=1	opts=0	ready=-
switch.py:5694	SecurityLockoutOptionSwitch	restore=0	opts=1	ready=-
switch.py:6263	HVACEgressWindowPauseSwitch	restore=1	opts=1	ready=HVAC
switch.py:6657	OptimizerKillSwitch	restore=1	opts=1	ready=-
switch.py:1380	_ECSwitch	restore=1	opts=0	ready=ENERGY
number.py:441	ZoneEntryDwellNumber	restore=0	opts=1	ready=-
number.py:535	ReturnWindowMinutesNumber	restore=0	opts=1	ready=-
number.py:614	PreArrivalWindowMinutesNumber	restore=0	opts=1	ready=-
number.py:702	VacancyGraceMinutesNumber	restore=0	opts=1	ready=-
number.py:797	VacancyGraceConstrainedNumber	restore=0	opts=1	ready=-
number.py:894	MaxOccupancyHoursNumber	restore=0	opts=1	ready=-
number.py:965	ComfortGraceMinutesNumber	restore=0	opts=1	ready=-
number.py:1057	ComfortSOCFloorNumber	restore=0	opts=1	ready=-
number.py:1159	_HVACD5NumberBase	restore=0	opts=0	ready=-
number.py:1187	HVACDutyCycleWindowMinutesNumber	restore=0	opts=1	ready=-
number.py:1243	HVACDutyCycleCoastPctNumber	restore=0	opts=1	ready=-
number.py:1296	HVACDutyCycleShedPctNumber	restore=0	opts=1	ready=-
number.py:1349	OffPeakDrainNumber	restore=0	opts=1	ready=-
number.py:1474	PeakBufferTargetNumber	restore=0	opts=1	ready=-
number.py:1613	InclementBlindFullHoldFloorNumber	restore=0	opts=1	ready=-
number.py:1738	ArbitrageChargeLeadTimeNumber	restore=0	opts=1	ready=-
number.py:1876	EVBatteryDrainSOCNumber	restore=0	opts=1	ready=-
number.py:1998	_ECKnobNumber	restore=0	opts=1	ready=-
number.py:2141	BufferNeedMarginNumber	restore=0	opts=1	ready=-
number.py:2261	FillPrioritySOCNumber	restore=0	opts=1	ready=-
number.py:2380	ExcessSolarSOCNumber	restore=0	opts=1	ready=-
number.py:2505	BayesianCellStalenessNumber	restore=0	opts=1	ready=-
number.py:2594	_RoutineNumberBase	restore=0	opts=1	ready=-
number.py:3461	DynamicPresetDwellMinutesNumber	restore=0	opts=1	ready=-
number.py:3533	DynamicPresetHysteresisFNumber	restore=0	opts=1	ready=-
number.py:3623	HVACEgressPauseThresholdNumber	restore=0	opts=1	ready=HVAC
number.py:3735	HVACEgressResumeDelayNumber	restore=0	opts=1	ready=HVAC
number.py:3844	FanInterferenceHoldNumber	restore=0	opts=1	ready=-
number.py:3976	EnergyPreCoolOffsetNumber	restore=0	opts=1	ready=-
number.py:4682	_InteriorVisionCapNumber	restore=0	opts=1	ready=-
number.py:4804	_ChatterCMNumberBase	restore=0	opts=1	ready=-
number.py:5123	ExcessSolarConfirmNumber	restore=0	opts=1	ready=-
number.py:2839	_HVACTunableNumber	restore=0	opts=1	ready=-
number.py:3310	_HVACZoneKwhThresholdNumber	restore=1	opts=0	ready=-
number.py:4118	_DPNumber	restore=0	opts=1	ready=-
select.py:228	_HouseStateOverrideSelectBase	restore=0	opts=0	ready=-
select.py:313	CMHouseStateOverrideSelect	restore=0	opts=0	ready=-
select.py:359	ZonePresenceModeSelect	restore=0	opts=0	ready=-
select.py:428	RoutineNotificationModeSelect	restore=0	opts=1	ready=-
select.py:789	EnergyPreCoolScopeSelect	restore=0	opts=1	ready=-
select.py:874	DrainPrecedenceHouseLoadSourceSelect	restore=0	opts=1	ready=-
select.py:1063	HVACGate4PredicateModeSelect	restore=0	opts=1	ready=-
select.py:1227	InteriorDescribeAccessSelect	restore=0	opts=1	ready=-
time.py:187	EVChargeOnsetTimeEntity	restore=0	opts=1	ready=-
button.py:770	ClearBayesianBeliefsButton	restore=0	opts=0	ready=-
button.py:830	ResetPresenceTimersButton	restore=0	opts=1	ready=-
button.py:1035	_ACRampButton	restore=0	opts=0	ready=-
button.py:1180	HVACRebaselineAirflowButton	restore=0	opts=0	ready=-
button.py:1361	AcknowledgeRoutineChangesButton	restore=0	opts=0	ready=-
button.py:1443	AnomalyDiagnosticDumpButton	restore=0	opts=0	ready=-
button.py:1590	VacuumDatabaseButton	restore=0	opts=0	ready=-
button.py:1704	DecisionTrainingButton	restore=0	opts=0	ready=-
button.py:1762	GarageImArrivingButton	restore=0	opts=0	ready=-
button.py:1804	GuestLeftButton	restore=0	opts=0	ready=PRESENCE
button.py:1873	MemoryCompactNowButton	restore=0	opts=0	ready=-
button.py:1951	EVSEForceChargeButton	restore=0	opts=0	ready=ENERGY
button.py:2161	_OptimizerCMButtonBase	restore=0	opts=1	ready=-
```

## Build finding 2026-12-21 (build `ee8e8c6ce`) — resolved
- 10 EC factory switches still lost their value after the rebind (state written from the new EC before removal): fixed by §5 rule 6 (option b) and the D1 hold tests.
- The coordinator gate tested manager presence, which is set before `async_start`: fixed in §5 rule 2(a) (started flag).

## Plan review 2026-12-21 (ura-reviewer, FIX-PLAN) — resolved ledger
- HIGH-1 (LOADED / in-flight guards drop the rebind; `_cm_save_and_reload` path; HA serialization): fixed in §0 path 2, §5 HA-core block + rules 1/2/4, D1 tests `test_d1_cm_save_and_reload_race` / `test_d1_flag_set_while_cm_reloading`.
- HIGH-2 (hook fires with no coordinators): fixed in §5 rule 2(a) and the D1 verify line `test_d1_no_rebind_when_cm_init_failed`.
- HIGH-3 (counters reset by the reload they count): fixed in D3 (`hass.data` stats, `test_d3_counters_survive_cm_reload`).
- MEDIUM-4 (CM reload side effects): fixed in the §5 side-effects table and `test_d1_rebind_sends_no_nm`.
- MEDIUM-5 (loop): fixed in §5 rule 5 and `test_d1_rebind_never_reloads_parent`.
- MEDIUM-6 (HA stop): fixed in the §5 HA-core block (stop does not unload, `config_entries.py:2176-2180`), rule 2(c), `test_d1_no_rebind_when_stopping`.
- MEDIUM-7 (hollow D0): fixed in D0 (registry enumeration, fails closed).
- MEDIUM-8 (live key not harmless; no abort): fixed in §7 (key rule + path-4 fallback + abort path).
- LOW-9 (HA version): recorded in §5 (checked on 2026.2.3 in the venv; builder must re-cite from the live 2026.12.x source).


## Build fix-ups 1-2 (2026-12-21, builder): snapshot replaces the EC-factory hold
Rule 6's write hold is superseded. Review A/B found the 30 s platform poll
(`should_poll` default True) writes past any per-class guard. The parent unload now snapshots the
operator-set, restorable CM entities (registry domain in switch/number/select/time AND the live entity is
a `RestoreEntity`; sensors/binary_sensors are coordinator outputs and are never re-asserted), and the CM
unload re-asserts them immediately before its platforms unload, so HA's restore cache saves the operator
value. Operator service calls in the window (entity/device/area/label targets via
`async_extract_referenced_entity_ids`, plus `all`) drop their entities from the snapshot. A failed parent
setup (SETUP_ERROR, via `entry.async_on_state_change`) drops flag, snapshot and listeners; a snapshot older
than `CM_REBIND_SNAPSHOT_MAX_AGE_S` (600 s) is never re-asserted; on HA stop inside the window the snapshot
is re-asserted and the restore cache dumped again (restore_state's own stop listener runs first);
entities unavailable/restored at snapshot time fall back to the restore cache's `last_states`.

**Accepted residual:** a signal-driven `async_write_ha_state` that lands during the yields inside the CM
platform unload (between the re-assert and that entity's own removal) can still overwrite a re-asserted
value. HA removes entities in series and most removals do not yield, so the window is a few loop turns; a
fix would need per-entity hooks in every class, which is the missed-site surface this design avoids.
