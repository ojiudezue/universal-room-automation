# Wigton: URA holds Omonele's thermostat numbers (HVAC enable)

Status: plan, not reviewed. Date 2026-12-21. Card WIGTON-URA-REENABLE-1 (Stage 3), related DPM-PER-ZONE-HEAT-1.
Operator (2026-12-21): "Do it without her. Ura manages thermostats and actually has an arrester to manage changes.
We should use that. Check hc things we should turn on please and show in the hvac tab as well. See madrone as reference".

I read `docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md` completely (including §5b, §9e and the §10 ledger) before
writing this plan. I did not re-assert any §10 claim.

## 0. Bottom line

- **Upstairs and Downstairs: config only.** Her numbers for those two units are the same (Home 72/77, Sleep 71/76, Away
  68/78). Set the house-wide winter Seasonal Baselines to those numbers, turn on Custom Preset Ranges (switch 01) and
  put all three thermostats' zones in the rollout. URA then writes and holds the heat_cool range itself.
- **Master Suite (Home 71/76, Sleep 69/74, Away 67/77) cannot be held exactly without a code change.** S10 always takes
  the heat side from the house-wide baseline (`hvac.py:4640-4663` `_s10_desired`). The per-zone cooling bound comes
  only from DPM, which lives inside the Energy coordinator, and `PresetOverride.heat_low/heat_high` are "reserved; not
  exposed" (`preset_overrides.py:40-66`). The fix is card DPM-PER-ZONE-HEAT-1 (Tier 2-DB). Until it ships, Master Suite
  gets the house numbers: 1 °F warmer at Home, 2 °F warmer at Sleep, 1 °F warmer at Away. Decision D1 covers this.
- **The units will run in `heat_cool`, not `heat`.** This is forced by code, not chosen. The B1 enforcer
  (`hvac.py:2854-2925`) switches any heat_cool-capable zone to heat_cool on every full tick, with an explicit
  operator ruling (2026-06-16) not to exempt `heat`. In winter the cool leg is 5 °F above the heat leg (77 or 76), so
  cooling starts only if a room passes 76-77 °F. Live temperatures 21 Dec: 72-75 °F.

## 1. Institutional context verified

| Item | Verdict | Where |
|---|---|---|
| Per-preset numbers URA composes | REUSED: Seasonal Baselines `hvac_baseline_<season>_<preset>_<heat/cool>` (24 CM options) | `hvac_const.py:1291-1350`; `hvac_preset.get_seasonal_setpoints` `hvac_preset.py:126-160` |
| URA writes a range on an ecobee | REUSED: Branch R, only when S10 stored a composition for (entity, preset, season), or freeze/vacation/unmapped/no select | `hvac_strategy.py:1343-1372` `_branch_for`; `effective_range` `:1269` |
| Default ecobee behaviour without S10 | Branch S selects the unit's own comfort setting, and the unit then holds its own numbers. Live 12-21: Upstairs Home = heat 70, so Branch S does NOT hold her numbers | `hvac_strategy.py:1177`; operator finding 12-21 |
| S10 | REUSED: switch 01 `switch.ura_hvac_coordinator_01_custom_preset_ranges` (key `_guest_mode_actuation_enabled`) + options `hvac_s10_rollout_zone_ids` | `hvac.py:4281-4310`, `_s10_pass` |
| Per-zone heat | NEW code needed (card DPM-PER-ZONE-HEAT-1, pre_planning). Grep of const.py, hvac_const.py, preset_overrides.py, dynamic_preset.py, config_flow found no per-zone heat field | card `why` field, re-read 12-21 |
| Min heat/cool gap | REUSED: `hvac_thermostat_min_delta_f` = 5 on all four Wigton ZM zones (live) | §4.1 adapter row |
| Arrester | REUSED, unchanged | `hvac_override.py:4377-4535`; `hvac_const.py:696-699` |
| Dashboard | REUSED: `scripts/ura_v9/pages.py` `climate` / `climate_stats`; `house.py:184` `climate_style` | §5 below |

Docs read: HVAC STATE_OF_PLAY (complete), `RUNBOOK_wigton_ura_reenable.md`, the S10/CPR sections of STATE_OF_PLAY (Batch
C, the stale-range settle). I did not read `PLANNING_hvac_w1c_p2_ecobee.md` (2421 lines) or the arrester planning docs in
full; their shipped content is summarized in STATE_OF_PLAY §0 and the code was read directly. Reviewer: spot-check the
ecobee plan's "Builder notes (option C)".

Config-first: everything below except Master Suite exactness and the dashboard generator is configuration.

## 2. Falsifiable invariant

**INV-W1:** with HVAC on at Wigton, for each of Upstairs and Downstairs, whenever URA's zone preset is P ∈ {home, sleep,
away} and no gate (person-protected hold, arrester episode, live borrow) is active, the unit's live state is
`heat_cool` with `target_temp_low` = her heat number for P and `target_temp_high` = her cool number for P, within one full
tick plus 5 min. It fails if a unit sits on its own comfort numbers (e.g. heat 70 at Home) for more than 10 min with no
gate active.

**INV-W2:** with HVAC on, no unit ever receives a cool leg below 76 °F (winter, all presets).

## 3. How URA holds her numbers (Q1)

Chain (code-verified):
1. S1 picks the zone's preset from the house state (`HOUSE_STATE_PRESET_MAP`).
2. The adapter's `hold_preset` → `_branch_for`. With nothing stored this season it SELECTS the comfort (Branch S). The
   unit's own comfort numbers then apply, and they are wrong.
3. S10 (full ticks, switch 01 ON, zone in `hvac_s10_rollout_zone_ids`) computes `(baseline heat, baseline cool or DPM
   cool_high)` and calls `set_preset_range`. On the ecobee this stores the range for (entity, preset, season) and, if
   the zone holds that preset, upgrades the select hold to a RANGE write in the same call (STATE_OF_PLAY header,
   option C).
4. From then on `_branch_for` returns Branch R for that preset: URA writes the heat_cool range, whole degrees, min gap 5.

A range is sent only when the LIVE mode is heat_cool with both legs numeric; otherwise the write is DEFERRED (§4.1). The
B1 enforcer makes the mode heat_cool on the first full tick, so the deferral clears on the next tick.

Expected first-hour behaviour: tick 1, B1 heat→heat_cool (the unit fills 67/72 from heat 70; measured, §7) and S1 selects
the comfort. Tick 2 or later: S10 stores the range and writes her numbers. Up to ~10-15 min on the unit's own numbers, once
per preset per season. On S10 skip rules: the 600 s post-preset-change settle is Carrier-only (it needs `hold_activity`,
which the ecobee lacks), so it does not delay Wigton.

**DPM must stay off at Wigton** (`switch.ura_hvac_coordinator_02_dynamic_preset_auto_adjust` reads off live). With DPM on,
`cool_high` would come from the weather buckets, not her numbers. The CM options have no `dynamic_preset_enabled` key.

**Seasons:** `WINTER_MONTHS = {12,1,2}` (`hvac_const.py:1245`). In March the shoulder baselines apply. Set shoulder and
summer to the same numbers (her list is not seasonal), or the unit drifts to the defaults in March (shoulder default Home
74/70).

**Vacation:** not in her list. Set vacation = away (68/78). Then `_branch_for` vacation follows away.

### Numbers to set (CM options, rung 2; current Wigton value: absent = defaults)

| key (× winter, shoulder, summer) | value |
|---|---|
| `home_heat` / `home_cool` | 72 / 77 |
| `sleep_heat` / `sleep_cool` | 71 / 76 |
| `away_heat` / `away_cool` | 68 / 78 |
| `vacation_heat` / `vacation_cool` | 68 / 78 |

## 4. The arrester at Wigton (Q2)

When someone turns a wall dial on a unit URA holds with a range, the legs no longer match `held`, so `preset_of` reads
`manual`. The arrester measures the changed leg against the held range (`reference_setpoints` = `effective_range`):

| Change | What URA does | Site / knob |
|---|---|---|
| < 1 °F | Not an override. S1 re-holds the preset on the next tick (§9e) | `OVERRIDE_NORMAL_DELTA` 1.0, rung 1 |
| 1-3 °F | 5 min grace, then a compromise halfway between hers and the person's for `hvac_compromise_minutes` (default 15, clamp 5-15), then back to the preset | `OVERRIDE_NORMAL_GRACE_MINUTES` 5 (rung 1); `hvac_compromise_minutes` (rung 2) |
| ≥ 3 °F | 2 min grace, then revert; HIGH NM "Severe override" | `OVERRIDE_SEVERE_GRACE_MINUTES` 2, `OVERRIDE_SEVERE_DELTA` 3.0 |
| Escape hatch | "Keep my changes" `switch.ura_hvac_coordinator_temp_arrester_override`: the person's setting stands up to 6 h (`COMFORT_OVERRIDE_MAX_S`) | gate (a/b) |
| Named immune persons | `hvac_arrester_immune_persons` (Madrone: the operator). Their changes stand until next activity / house-state change / 4 h | gate (a/b) |
| Arrester off | `switch.ura_hvac_coordinator_20_override_arrester` OFF: changes are logged, never reverted, and S1 leaves `manual` alone (gate d) | |

Recommended for this household: arrester ON, compromise 15, immune persons empty at first (D3), Keep-my-changes on the
tab. **Comfort grace / SOC floor** (`hvac_comfort_grace_min`, `hvac_comfort_soc_floor_pct`) is the battery comfort-delay
gate. It is Madrone-specific; leave the defaults.

**Device settings that matter (§9e ruling a, the `thermostat_hold_action_not_set` Repair):** each ecobee should have Hold
Action "Until I change it" and its own schedule off. With "until next activity", every schedule step ends URA's hold. The
unit then reads `manual` and the arrester treats it as a person: phantom overrides, reverts, and HIGH NMs for steps of
3 °F or more. These settings are on the unit or in the ecobee app, not in HA. Decision D2.

## 5. HC inventory diff (Q3)

Madrone values are live (12-21). Wigton: `hvac_coordinator_enabled` false, so all HVAC entities read `unavailable`/`disabled`
and the CM options carry no HVAC keys (defaults apply). Note: entity ids differ between the houses. Wigton's ids are
newer and numbered, e.g. `switch.ura_hvac_coordinator_01_custom_preset_ranges` and `sensor.ura_hvac_coordinator_50_zone_0_status`;
Madrone has `..._guest_mode_actuation` and `..._zone_1_status`.

| Control | Madrone | Wigton rec | Why |
|---|---|---|---|
| HVAC coordinator enabled (CM option) | on | **ON** | the point |
| 00 enabled / zone intelligence / per-zone control | on | ON | core |
| 10 observation mode | off | **ON for step 2, then OFF** | dry run first (runbook Stage 3) |
| 01 Custom Preset Ranges + `hvac_s10_rollout_zone_ids` | on, [zone_3] | **ON, all three thermostat zones** | the only path that holds her numbers |
| 02 DPM auto adjust / `dynamic_preset_enabled` | on (energy) | **OFF** | would override her cool numbers; needs the EC |
| 20 override arrester | on | ON | operator asked for it |
| Temp arrester override ("Keep my changes") | off | off, shown on tab | escape hatch |
| `hvac_arrester_immune_persons` | [oji] | [] (D3) | |
| `hvac_compromise_minutes` | 5 | 15 (default) | gentler for a family house |
| 26 AC nudge / 25 AC reset / AC ramp master / 15 ramp-down energy-aware | on/on/true/on | **OFF** | Carrier+SPAN AC-load features; Wigton zones have no `hvac_ac_load_sensor`, `hvac_ac_ramp_zone_enabled` false; winter |
| D5 duty cycle, runtime caps, coast preset preservation | on | OFF | energy coast/shed (Madrone battery/TOU) |
| Comfort grace 20 / SOC floor 85 | set | default | battery-only (Madrone-specific) |
| 28 predictive conditioning / precool / preheat forecast | on | **OFF** | energy pre-cool needs PV; the winter pre-heat runs 05:00-06:00 on a hard-coded window whatever the rate plan (STATE_OF_PLAY 12-20 residual) and would borrow at Wigton |
| 35 pre-arrival conditioning (window 20) | on | OFF until G11 (Omonele enrolled) | needs F5 arrival producers |
| 31 fast room response | on | ON | |
| 46 vacancy auto-off / `zone_vacancy_sweep_enabled` | on | OFF at first | it also switches off lights; rooms are still in runbook Stage 2 |
| 47 entry wait / 48 vacancy delay / 52 return window | 3 / 5 / 10 | default 1 / **15** / 10 | the empty-zone setback depends on mmWave the runbook still rates flickery; 15 min damps that |
| 50 max zone occupied h | 4 | 4 | |
| Wait for Presence (consensus defer) | on | ON | |
| 27 egress window pause | on | OFF (no window sensors on HVAC zones known) | |
| 40 fan control | on | OFF | Fan Mode defaults; revisit per room |
| 45 solar cover management | on | OFF | Madrone blinds |
| HVAC health alerts | on | ON | ecobee: `health_entities` empty, so it is quiet |
| `energy_rate_plan_source` | (legacy) | rate_file live; **set `none` if no file is loaded** (D4) | with `none` the HVAC constraint is neutral (`normal`, offset 0) |

## 6. Dashboard (Q4)

`climate_style` (`house.py:184-188`) returns `hvac` only if `sensor.ura_hvac_coordinator_zone_1_status` exists as a URA
entity. `climate()` (`pages.py:106-121`) hard-codes zones 1-3 by literal entity id, plus Madrone-named rows (`..._guest_mode_actuation`
absent; ease-off, precool, solar covers, AC savings). Wigton's ids are `..._50_zone_0_status` etc., so with HVAC on,
Wigton would still get the `climate_stats` thermostat tiles. **Generator change required (scripts only, not the
integration):** resolve the zone status / preset sensors and the behaviour switches through the registry by unique_id
(the registry-not-names rule), loop over however many zones exist, and drop rows whose switch is missing or which are
Madrone-only (ease-off, AC saved, solar covers when there is no battery or covers). Add a "Holding" line per zone that
shows the held range. Tier 1, one review, with a dry run against both houses' registries.

## 7. Measurements (supervised, operator-authorized 2026-12-21)

| Time (CST) | Unit | Step | Result |
|---|---|---|---|
| 18:47:14 | Downstairs | before | heat, 70, select `unknown`, room 72, idle |
| 18:47:17 | Downstairs | `set_hvac_mode heat_cool` | heat_cool 67/72 within 3 s (the unit's own fill; heat leg dropped 3 °F) |
| 18:47:20 | Downstairs | `set_temperature` 72/77 | 72/77 within 3 s; held at +30 s; select still `unknown` (range hold, not a comfort) |
| 18:47:53 | Downstairs | restore | heat 70, as before |

Findings: Downstairs accepts heat_cool and a 72/77 range (Auto heat/cool had only been confirmed on the other two units,
§5b). Contradiction to STATE_OF_PLAY §5b: Upstairs' select reads `home` in `heat` live (§5b says it reads `unknown` in heat;
Upstairs is on the Home hold set at 18:39). Fix §5b in the same commit as this plan's review. The arrester and the wall
dial were not tested: that needs a person at the unit.

## 8. Steps (apply while Wigton is awake; each step's restart/reload impact stated)

| # | Action | Live check | Impact | Rollback |
|---|---|---|---|---|
| 1 | CM options: the 24 baselines (§3), compromise 15, rate plan per D4, rollout = the three thermostat zone ids (read the ids from the ZM first) | options read back | CM options save (measured safe 1-2 s, no stall) | restore saved options JSON |
| 2 | Enable HVAC with observation mode ON | coordinator loaded; zone status sensors show the 3 thermostats; `climate_write` rows = 0 for 30 min | CM reload of the HVAC coordinator | `hvac_coordinator_enabled` false |
| 3 | Set switches per §5 (off list first, then 01 ON, 02 OFF) | states read back | none | toggle back |
| 4 | Observation mode OFF | within 10 min: each unit heat_cool; `climate_write` rows B1 then S1 then `S10_preset_range`; legs 72/77 (Home) | writes start | observation ON, then put units back on heat 72/71/72 |
| 5 | Sleep at ~23:00 (house sleep) | legs 71/76 on all three (Master Suite gets 71/76, not 69/74, until D1 ships) | — | — |
| 6 | Dashboard regen after the generator fix | Climate tab shows zones + "Keep my changes" | panel reload | previous json |

Do not restart Wigton while the house sleeps.

### Acceptance criteria
- **Live:** INV-W1, a one-shot read of the three climate states + `climate_write` rows at the next Home and Sleep transitions.
  Discriminates: a unit on its own comfort reads heat 70 / the select names the comfort; a URA range reads her numbers with
  the select `unknown`.
- **Live:** no `climate_write` with a cool leg < 76 (INV-W2).
- **Live:** if the household turns a dial, one `override_detected` row with the delta, then a compromise or revert per §4.
- **Live:** no `thermostat_hold_action_not_set` Repair. If one appears, it is evidence for D2.
- **Test:** none (no integration code). The generator change gets `scripts/ura_v9/tests` coverage.

## 9. Non-goals
Per-zone heat (DPM-PER-ZONE-HEAT-1); AC ramp/nudge at Wigton; pre-arrival before G11; ecobee comfort-number writes
(Branch D, parked); any change to the B1 heat_cool rule.

## 10. Tier
Config + the arrester at a second house: **Tier 2** for the enable (two plan-level checks: a goal-fidelity check on
Master Suite, an adversarial check on §5), Tier 1 for the generator. Runbook gates: Stage 3 says HVAC waits for G11
(Omonele enrolled). Enabling now skips that gate: D5.

## 11. Decisions for the operator
- **D1** Master Suite: accept the house numbers (1-2 °F warmer) until DPM-PER-ZONE-HEAT-1 ships, OR leave Master Suite
  out of the rollout and have someone set that unit's comfort settings to 71/76, 69/74, 67/77 (Branch S then holds them).
- **D2** Who sets Hold Action "Until I change it" and turns off the units' schedules, and when. Without it, expect phantom
  overrides at each schedule step.
- **D3** Immune persons: none (recommended), or Omonele (her dial changes stand up to 4 h).
- **D4** Is a rate file loaded at Wigton? If not, set `energy_rate_plan_source` to `none`.
- **D5** Skip runbook gate G11 for HVAC presets only (nothing here needs presence except the setback timing, and pre-arrival
  stays off).
- **D6** Vacancy setback per zone: today S1 sends an empty zone to Away 68/78 after the vacancy delay. Keep it (15 min), or
  hold all zones at the house preset until the mmWave gate G5 passes. UNVERIFIED which switch does that without side effects; check before
  choosing it.

## Plan review 2026-12-21

Reviewer: ura-reviewer, one adversarial pass, framings A (correctness/safety) + G (goal fidelity). I read
`HVAC_ARCHITECTURE_STATE_OF_PLAY.md` completely (incl. §5b, §9e, §10) first. Read-only: no HA or code change.
Verdict: **FIX-PLAN** (two HIGH, plan-text fixes only; no code needed to apply Upstairs/Downstairs).

Verified, holds: `_s10_desired` takes the low side from the house baseline and `cool_high` only from the override engine
(`hvac.py:4640-4668`); the only override source is the EC's `_dynamic_preset_overrides` (`hvac.py:4682-4686`), and
`PresetOverride.heat_low/heat_high` are reserved (`preset_overrides.py:40-66`). B1 forces heat_cool every full tick with
the 2026-06-16 "no heat exemption" ruling (`hvac.py:2854-2925`, capability via `hvac_override.py:4711-4722`). `_branch_for`
ladder as stated (`hvac_strategy.py:1343-1372`); vacation selects `away` only while away is not stored. Winter energy
pre-heat sits on the hard-coded 05:00-06:00 window (`hvac_predict.py:95-96`, `:823-841`) but is behind the switch-28 gate,
which returns early when OFF (`hvac_predict.py:518`, `~:594`), so "28 OFF" does suppress it. The comfort-delay gate fails
closed with no SOC (`hvac_override.py ~2910-2919`), so leaving the battery knobs at default is safe. Baseline key names are
`hvac_baseline_<season>_<preset>_<heat|cool>` (`hvac_const.py:1296-1342`), vacation included. Dashboard claims
(`house.py:184-188`, `pages.py:106-121` literal zones 1-3) hold.

| # | Sev | Finding | Evidence | Required plan change |
|---|---|---|---|---|
| R1 | HIGH (G) | DPM-PER-ZONE-HEAT-1 is scoped too narrowly to fix Master Suite. Her Master Suite COOL numbers also differ from the house (76/74/77 vs 77/76/78), and the only per-zone cool source is DPM, which this plan must keep OFF at Wigton (§3). A heat-only card leaves Master Suite 1-2 °F off on the cool leg too. | `hvac.py:4682-4686`; card text "heating numbers" | Re-scope the card to a per-zone Home/Sleep/Away/Vacation **range** (heat AND cool), stored per zone (Zone → Thermostat step), independent of the EC and DPM. It must reach every baseline consumer, not only `_s10_desired`: ecobee `effective_range` / `reference_setpoints` (arrester), pre-arrival `_resolve_baseline_range`, S11/S13 returns (Bug Class #53). Byte-identical when unset. §0 and D1 must say Master Suite is off on both legs until then. |
| R2 | HIGH (A/G) | Step 4 (writes on, arrester on) is not gated on D2. With Hold Action "until next activity" and the ecobee schedule running, each schedule step ends URA's hold; `preset_of` then reads `manual`, the arrester books a person and reverts, and a step of 3 °F or more sends a HIGH "Severe override" NM. The arrester would be governing the ecobee's schedule, not people's wall changes, which defeats the operator's ask. | §9e ruling a; §5b "units DO run a schedule" | Make D2 a precondition of step 4, or state explicitly that step 4 runs with arrester OFF (gate d, passive: changes logged, never reverted) until D2 is done, then turn the arrester ON as its own step with a live check (no `override_detected` row at the next schedule boundary). Name who can do D2 remotely (ecobee app/account) given "do it without her". |
| R3 | MEDIUM (A) | Observation mode does not silence the arrester. The startup audit runs before the observation gate (`hvac.py:2459-2468` vs `:2525`), and `hvac_override.py` has no observation check, so a wall change in step 2 can produce S3/S4 writes. Step 2's live check "0 `climate_write` rows for 30 min" can then fail for a reason the plan does not anticipate. Egress also ticks in observation mode (`hvac.py:2455`), but 27 is OFF. | grep `observation` in `hvac_override.py`: none | In step 3's "off list first", turn arrester 20 OFF for steps 2-3 and turn it on at step 4 (or later, per R2). Reword the step-2 check accordingly. |
| R4 | MEDIUM (A) | Notifications may reach the household. HIGH NMs from this enable: severe override, `s1_reclaim_rate_high`, the three S10 latch NMs, `s10_settle_held`, the restart marker, plus the `thermostat_*` Repairs. The plan does not state where HIGH NMs go at Wigton. | §4.2 S10 row; §9e build note | Add a pre-step: read the Wigton NM routing and confirm HIGH goes to the operator only. |
| R5 | MEDIUM (G) | D1 option 2 ("someone sets that unit's comfort settings") conflicts with "do it without her" unless the operator can edit comfort settings remotely. Option 1 makes the master bedroom 2 °F warmer at Sleep (71 vs 69), the largest comfort miss in the plan. | operator words | D1: state which person or app does option 2. If nobody can, recommend option 1 and rank the R1 card high. Do not pick option 2 by default. |
| R6 | LOW (A) | INV-W2 ("no cool leg below 76") will be violated by her own Master Suite Sleep 74 once R1 ships. | §0 numbers | Change it to "cool leg >= the configured cool for that zone/preset, and >= 74". |
| R7 | LOW (A) | S10 stores a range only for the preset the zone currently holds (heat_cool, both feeds name it), so the first entry into Sleep, Away and (vacation=away) each spends one or two ticks on the unit's own comfort. §3 says this but step 5's live check expects 71/76 at the first Sleep. | `hvac.py` S10 row (§4.2) | Step 5 check: 71/76 within 15 min of house Sleep, not at the transition. |
| R8 | LOW (A) | "Rollout = the three thermostat zone ids (read from the ZM)": the rollout takes HVAC zone ids, and Wigton has four ZM zones on three thermostats (`..._50_zone_0_status` naming). | §1 HVAC zone ≠ house zone | Read the ids from the HVAC zone status sensors / `hvac.zones`, not from the ZM zone list. |

Order and restart: steps 1-6 need no HA restart (CM options save + HVAC coordinator reload only); "no restart while the
house sleeps" holds. Rollback is present on every step except 5 (read-only) and 3 (toggle back, fine).

Goal fidelity: Upstairs and Downstairs get exactly her numbers held by URA with the arrester governing changes; no risk
reduction changed what is delivered (observation first, vacancy delay 15, and pre-arrival off are sequencing/damping, not
scope cuts). Master Suite is the one gap, it is a real code limit, and it is disclosed; R1 makes its fix actually cover it.
The HVAC tab requires the generator change (§6) and is correctly a separate Tier-1 item.

## Apply log 2026-12-21 (orchestrator-directed; options flow over REST, no .storage edits, no restart)

Operator decisions applied: D1 house numbers everywhere now; D2 trust + watch the arrester; D3 immune = `person.omonele`
(registry platform `person`); D4 rate file loaded; D5 start now on BLE/room sensors; pre-arrival ON (geofence = the
`person.*` not_home→home edge, `presence.py` `_handle_geofence_change`; her `person.omonele` is fed by
`device_tracker.omonele_android`, registry platform `mobile_app`). Flag: `person.omonele` also lists
`device_tracker.madroneair` (platform `mobile_app`, a Mac), which can move her home/away state. Not changed.

| Time (CST) | Step | Result |
|---|---|---|
| 18:54 | backup `/config/.storage/core.config_entries.bak-2026-12-21-hvac` | ok |
| 18:54 | NM routing (R4) | HIGH → companion → `person.oji` only (`nm_persons` has one entry). PASS |
| 18:54:50 | add HVAC (options flow `add_coordinator` → `addc_hvac`): arrester OFF, immune [person.omonele], compromise 15, AC reset/fans/covers/precool/preconditioning/sweep OFF, grace 15, dwell 1, return 10, max occ 4 | create_entry; coordinator up; HVAC zone ids: zone_0 = Downstairs, zone_1 = Master Suite, zone_2 = Upstairs |
| 18:54:51 | first tick | B1 heat→heat_cool on all three; S1 SELECTED the Home comfort (Branch S) → Upstairs 70/75, Master Suite 70/75, Downstairs 72/77 (the units' own Home comforts) |
| 18:55:43 | `hvac_baseline_presets`: 24 baselines = 72/77, 71/76, 68/78, vacation 68/78 (all seasons); rollout [zone_0, zone_1, zone_2] | create_entry, read back ok |
| 18:56:15 | switches per §5 (02/26/25/15/28/35/40/45/46/27/runtime cap/20 OFF; 01/31/30/00 ON) | all read back; 01 resolved ON 18:56:10 |
| 18:57:50 | settings: `pre_arrival_sources` [geofence, ble]; switch 35 ON | read back ok |
| 18:56-19:01 | INV-W1 check | **FAIL**: Upstairs + Master Suite stayed 70/75, no S10 write, `preset_range_by_zone` empty |
| 19:02:03 | **ROLLBACK**: observation ON, switch 00 enabled OFF; units → heat 72 / 71 / 72 (her Home) | Upstairs heat 72 (room 74), Master Suite heat 71 (72), Downstairs heat 72 (72) |

**Root cause (code, `hvac_strategy.py:2045-2049`, ecobee `set_preset_range`):** a range equal to the Seasonal Baseline
DELETES the stored entry (`if want == self._baseline_wire(...): self._ranges.pop(key)`). With DPM off, `_s10_desired`
always returns the baseline, so nothing is ever stored, `_branch_for` stays on Branch S and the unit holds its OWN comfort
numbers. §3 of this plan was wrong: "S10 + baselines = Branch R" is false on an ecobee. The baseline numbers reach a unit
only through Branch R, and Branch R needs a stored range that differs from the baseline. **There is no config path to
hold her numbers on an ecobee without one of:** (a) a code change: an ecobee/house option "always hold ranges" (Branch R
whenever a baseline exists), or the per-zone range card below; (b) setting the units' own comfort settings to her numbers
(ecobee app/unit), after which Branch S holds them.

Also noted: Upstairs read 75 °F with a 75 cool leg at 19:00. The unit's own Home comfort is 70/75, so with URA selecting
comforts in winter, cooling could start. Another reason not to leave Branch S on.

Left as is: HVAC options (baselines, rollout, immune, pre-arrival sources) and switch states are stored. Coordinator
switch 00 OFF + observation ON = no writes. The units are in heat at 72/71/72.

### Follow-up (rescoped per operator D1 + review R1)
DPM-PER-ZONE-HEAT-1 → per-zone Home/Sleep/Away/Vacation RANGE (heat and cool), stored per zone (Zone → Thermostat),
no Energy/DPM dependency, reaching every baseline reader (S10 `_s10_desired`, ecobee `effective_range` /
`reference_setpoints`, pre-arrival `_resolve_baseline_range`, S11/S13 returns). Byte-identical when unset. It must
ALSO decide the ecobee "hold numbers" branch: today a range equal to the baseline is never held (the root cause above),
so the card needs an explicit per-house/per-thermostat "URA holds the numbers" choice. Tier 2-DB minimum (Tier 3
recommended: it changes `_branch_for` for every ecobee preset).
