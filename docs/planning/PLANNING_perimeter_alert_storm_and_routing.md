# PLANNING — Perimeter alert storm: one alert per visit, and outdoor-person routing

Cards: **PERIMETER-ALERT-STORM-AWAY-1** (primary), **NM-ROUTING-FORM-UNREAD-1** (folded in; it blocks the routing half).
Operator decision 2026-12-22, PICK A, verbatim: *"One visit becomes one alert, and outdoor-person alerts go only to push and WhatsApp."* Approved as "1 + 2" (Frigate required zone on the Sonoff window camera, an operator-side config action already in progress, plus this build).
Status: plan, not reviewed. Do not build until the plan review below has run and its findings are fixed in this file.

Identity model: this cycle **consumes F4-ish facts** (a person detected by an exterior camera at time T, optionally with a name) and is in the **notification consumer class** (manual §5.5(b)). It produces no F1-F5 fact. It never feeds the census and never acts on identity (naming stays at the existing >= 0.9 follow-up rule; this cycle does not change it).

---

## 0. Institutional context verified

### 0.1 Docs read
- `docs/Coordinator/IDENTITY_FUSION_CAMERAS_MANUAL.md`: §4.5 "Perimeter surfaces" (zone legs, demote-only gates D3/D5/D6/D10.5, "That was <name>" follow-up, scoped egress mute) and §5.5 (consumer classes, safety doctrine (a), thresholds (b), measure gate (c)) read in full. The other sections (platform `_2` rules, census, transit) were skimmed by heading only; nothing in this plan resolves a platform or person from an entity name.
- `docs/planning/PLANNING_exterior_person_escalation.md`: INV-XP at line 43. **This cycle deliberately changes INV-XP** (see §2): INV-XP promises one CRITICAL per camera per cooldown; this plan folds later cameras of the same visit into one alert.
- HVAC / presence state-of-play docs: not applicable (no HVAC, no occupancy/presence input touched).
- Card bodies: both cards read in full in `docs/planning/kanban.data.yaml` (lines 33231, 33233), including `INSTANCE_2026_12_22_sonoffwindow`, `operator_decision_2026_12_22`, `finding_2026_12_22_routing`, `operator_2026_12_22_sonoff`. Sibling card NM-WHATSAPP-SECOND-LINE-SENDER-1 (line 33232) read for the non-goal boundary.

### 0.2 Prior-art scan, REUSE or BUILD per piece

| Piece | Verdict | Existing symbol |
|---|---|---|
| Per-camera cooldown | REUSE (kept, becomes inner limit) | `PERIMETER_ALERT_COOLDOWN_SECONDS=300` const.py:2519; gate perimeter_alert.py:1504-1553; stamp :2047 |
| Cross-NVR camera collapse | REUSE (already keyed by camera) | `_camera_key_for_sensor` perimeter_alert.py:2387; comment "Cycle 2 fused-sourcing dedup" :1505. It already collapses `g5_bullet_person_detected` and `g5_bullet_person_occupancy_2` to `g5_bullet`. The duplicates are a race, not a key problem (D2). Note: this key is a slug strip, i.e. a name guess; replacing it with a registry lookup is REGISTRY-NOT-NAMES-1, a non-goal here |
| In-flight guard | REUSE, FIX ordering | check `_dispatch_in_flight` :1561, add :1999, awaits between at :1746/:1750 (gates), :1798 (snapshot), :1950/:1960 (LLM enrichment) |
| "Visit" across cameras | BUILD (small) | Considered and rejected for reuse: exterior track linker tracks (`TRACK_LINK_WINDOW_S=180` const.py:2993) are adjacency-scoped and close after 3 min, and the linker judgment layer is behind the "Path Aware Notifications" switch (:1638). The 12-21 visit ran 92 min across 13 cameras. NM dedup `_is_deduplicated` (notification_manager.py:1937) keys on location = sensor entity_id, so it cannot see a cross-camera visit. `PERIMETER_BURST_WINDOW_S` (:2586) is a per-camera history, not a gate. No `visit` concept exists in perimeter/NM code (grep `visit` over the package: hits only in presence, dwell, bayesian, person-profile files) |
| Severity-raise detection | REUSE | `Severity` ordering; `_severity_for_current_house_state` :2148 |
| Classification-transition exemption ("Person Escalated") | REUSE, re-scoped | `_classification_transition_exemption_permitted` :1523, title const `PERIMETER_EXEMPTION_TITLE` :215 |
| Late identity follow-up | REUSE unchanged | `_arm_identity_followup` :6140, `_followup_check` :6200, `_async_send_identity_followup` :6246 (`quiet=True`, no repeat chain) |
| Stop a CRITICAL repeat chain cleanly | REUSE | `_cap_repeat_home(reason=..., digest=False)` notification_manager.py:3521 (acks rows, starts cooldown, writes outcome row; only `reason=="repeat_capped_home"` marks the home budget) |
| Suppression record | REUSE | `_record_suppression` :2909 (in-memory) and the gate-decision episode writer (`PERIMETER_GATE_EPISODE_TYPE` const.py:2678, writer :4848, batched via `log_memory_episode`) |
| Router per-person config read | FIX (read side) | `_get_person_cfg` notification_manager.py:5779; reads at :5914 (DND), :5999, :6021 (router), :6051, :6058 (branch label), :6134 (materialize, reads raw `CONF_NM_PERSONS` directly, not via `_get_person_cfg`) |
| Form write | REUSE unchanged | config_flow.py:10661-10679 writes top-level `{person_id: ...}` maps under `CONF_NM_PERSON_ROUTING_MATRIX` / `_HAZARD_OVERRIDES` / `_DND_BYPASS_SEVERITIES` (const.py:5414/5415/5418); keys are in `_NM_C_KEYS` reload-suppress set __init__.py:7124-7133 |
| New constants | NEW: `PERIMETER_VISIT_GAP_S`, `PERIMETER_VISIT_MAX_S`, `PERIMETER_VISIT_STORM_ALARM` | No equivalent after grep of const.py, config_flow.py, number.py/switch.py/select.py, domain_coordinators/*, docs/planning/*perimeter* |
| New NM method | NEW thin wrapper `async_end_repeat_for(coordinator_id, hazard_type, reason)` | Calls `_cap_repeat_home`; no equivalent public entry point (grep `def async_` in notification_manager.py) |
| New CONF / entity / DB column | NONE | Diagnostics ride the existing exterior open-tracks diagnostic sensor (`sensor.py:4784` family) and gate-decision episode rows |

Greps run (abridged): `grep -rn "PERIMETER_ALERT_COOLDOWN\|exterior_person\|perimeter_alert" custom_components/...`; `grep -n "\[audit\]\|repeat\|_emit_audit_row\|_get_person_cfg" domain_coordinators/notification_manager.py`; `grep -n "CONF_NM_PERSON_(ROUTING_MATRIX|HAZARD_OVERRIDES|DND_BYPASS_SEVERITIES)"` across NM, config_flow, __init__, const; `grep -rln -i "visit"` over the package; `ls docs/planning | grep -i "perimeter|nm_|notif|alert"`.

### 0.3 Prior plans and audits consulted
`PLANNING_exterior_person_escalation.md` (INV-XP, D4 snapshot); `PLANNING_nm_cycle_c_routing_matrix.md` and `PLANNING_nm_cycle_c2_routing_ui.md` (router layering, C-INV-1); `PLANNING_perimeter_consolidation.md`; `PLANNING_perimeter_egress_mute_scoped.md`; `PLANNING_perimeter_fp_build_2026_11.md`; `PLANNING_safety_nm_refire.md` (life-safety cadence); the NM-PERIMETER-REPEAT-STORM-1 code comments (home cap + budget, notification_manager.py:3343-3519). Audits by filename: `AUDIT_perimeter_*` (fp, path, silence, snapshot, settings/masks). None defines a visit.

### 0.4 Memory bodies relevant
`feedback_alert_latency_over_precision` (send now; late identity is a follow-up), `reference_identity_model_f1_f5`, `feedback_registry_not_name_guessing`, `feedback_suppression_needs_discharge`, `feedback_fire_check_and_forward_trace`, `feedback_parent_entry_reload_watchdog_hazard` (why the routing fix is read-side), `feedback_marginal_benefit_pushback`.

### 0.5 Config-first check
- Per-visit dedup: no knob does it. The 300 s per-camera cooldown is a module constant; raising it would not merge cameras.
- Routing: blocked by NM-ROUTING-FORM-UNREAD-1 (live check 2026-12-22: `nm_person_routing_matrix`, `nm_person_hazard_overrides`, `nm_person_dnd_bypass_severities` all None; one recipient, `person.oji_udezue`; global floors pushover CRITICAL, companion HIGH, whatsapp CRITICAL, imessage CRITICAL). After D4 ships, the routing is a form action (§5 D5), no further code.
- Sonoff window volume: operator-side Frigate required zone (card part 1) is config and is not in this build.

---

## 1. Measured facts (fire check), Madrone URA DB `notification_log`, 7 days to 2026-12-22

Probe: `/private/tmp/claude-501/s/453826036758/scratchpad/visitprobe.py`, run via `ssh ha "python3 -" <`. One row per dispatched alert = the per-recipient summary row (`recipient_id` not null, route_reason not repeat/ack).

- 285 exterior_person dispatches; **267 paging** (134 CRITICAL to companion+imessage+pushover+whatsapp, 133 HIGH to companion only). 219 "Person Detected", **48 "Person Escalated"** (the classification-transition exemption bypassing cooldown).
- Per camera (paging): sonoffwindow 86, g5_bullet 68, rear_ptz 28, front_side_ptz 13, armcrestpooloverhead 12, hot_tub 10, pool_equipment 10, back_yard 9, utilities_ptz 8, garage_b 7, two Reolink study-porch keys 13, armcrest 3.
- **Cross-NVR duplicates: 29 same-camera pairs < 10 s apart** (e.g. 12-21 16:38:58-16:39:00: `rear_ptz_person_detected` + `rear_ptz_person_occupancy_2`, `g5_bullet_person_occupancy_2` + `g5_bullet_person_detected`, all four dispatched). Same camera key, so this is the in-flight race in §0.2, not a key mismatch.
- **Repeat re-pages: 194 rows** `route_reason='repeat'`, `message='[audit]'`, all `delivered=1`, all channel `companion,imessage,pushover,whatsapp`.
- Gap distribution between consecutive paging dispatches, house-wide: <10 s 56, 10-60 s 57, 1-2 min 25, 2-5 min 23, 5-10 min 12, 10-15 min 14, 15-20 min 6, 20-30 min 11, 30-60 min 16, 1-2 h 18, >2 h 28.
- Per camera: <10 s 29, 10-60 s 18, 1-2 min 5, 2-5 min 14, **5-10 min 37** (the 300 s cooldown artifact: the same person re-alerts on each camera every 5 min), 10-15 min 17, 15-20 min 10, 20-30 min 22, longer 102.
- Visits by house-wide gap window W (267 alerts): W=300 s → 106; 600 → 94; **900 → 80**; 1200 → 74; 1800 → 63; 3600 → 47. Largest visit at W=900: 2026-12-21 15:46Z, 73 alerts over 92 min; next 20 alerts/22 min (12-16), 15/22 min (12-17).
- Security intruder path fire check: `coordinator_id='security'` rows, 30 days: `hazard_type='intruder'` **0**, `lock_unverified` 196, NULL 74. The intruder path has not fired in 30 days (no armed entry), so it is untested live. That is a finding for the reviewers, not a blocker.

**Visit-window choice: 900 s, house-wide.** House-wide because one person walks across many cameras (12-21: 13 camera keys in one walk), and per-camera gaps are dominated by the 300 s cooldown artifact. 900 s because 60% of house-wide gaps are under 5 min and the curve flattens after 15 min: 300→900 removes 26 alerts, 900→1800 removes 17 more but starts merging events 15-30 min apart that are more plausibly separate (a delivery, then the gardener). Expected effect on the last 7 days: 267 paging alerts → about 80 visit alerts plus severity break-throughs, and the 194 re-pages bounded by visit close.

---

## 2. Falsifiable invariants

**INV-VISIT (the cycle's guarantee).** With `PERIMETER_VISIT_GAP_S > 0`: between the first paging (≥ HIGH) exterior_person dispatch of a visit and the visit's close, no further exterior_person dispatch at a severity ≤ the visit's highest dispatched severity reaches any phone channel, on any path (fresh edge, second NVR leg, classification-transition exemption, egress late re-alert, held-gate release, concurrent triggers). A visit closes `PERIMETER_VISIT_GAP_S` after its last accepted sighting, or when it is `PERIMETER_VISIT_MAX_S` old.

**INV-NO-SILENCE (what dedup can never do).** Dedup never suppresses:
1. the first paging sighting after a visit closes, or after `PERIMETER_VISIT_MAX_S`;
2. a sighting whose resolved severity is strictly above the visit's highest dispatched severity (e.g. house goes home → away mid-visit: HIGH → CRITICAL);
3. any notification whose `hazard_type` is not `exterior_person` (security `intruder`/`investigate` from `security.py:1345/:1883`, `exterior_vehicle`, life-safety, everything else). The visit gate lives only inside `PerimeterAlertManager._async_handle_perimeter_trigger`; NM gains no hazard-agnostic suppression.

Reviewer D falsifies these with a concrete legal-config repro (values + state + event timing).

**Change to INV-XP (explicit).** INV-XP said "exactly one CRITICAL per camera per cooldown". After this cycle: one alert per visit, plus break-throughs on severity raise. The per-camera cooldown stays as an inner limit. INV-XP text in `PLANNING_exterior_person_escalation.md` gets a supersession note in the ship commit.

**INV-RACE.** Two triggers for the same camera key can never both reach `nm.async_notify`: the in-flight key is reserved in the same synchronous step as the check (no `await` between), and released on every exit.

**INV-ROUTE (NM-ROUTING-FORM-UNREAD-1).** A value saved by the NM routing form for person P changes `_route_for_recipient(P, ...)`, `_recipient_bypasses_dnd(P, ...)`, `_route_branch_label` and the legacy materialization skip for P; with nothing saved, every routing decision is byte-identical to today (C-INV-1).

---

## 3. Producer and consumer checks

**Producer: a paging exterior_person dispatch.** Inputs: an ON edge of a perimeter person sensor (Protect `_person_detected`, Frigate `_person_occupancy[_2]`, Amcrest `_smart_motion_human`, Frigate zone sensors), per-camera cooldown, egress mute, severity from house state (`NM_HAZARD_EXTERIOR_PERSON_CONTEXTUAL_SEVERITY`: CRITICAL in away/vacation/sleep/home_night, const.py:2922), demote-only gates, LLM enrichment. Health: edges are noisy on Sonoff window (316 of 72 h rows per the card probe, partly fixed by the 12-22 Frigate street mask); the 12-21 visitor was face-labelled as family on 10 cameras (FRIGATE-DOOR-FACE-TUNING-1, not this card), and names did not suppress alerts, correctly per §5.5(a).

**Producer: the `[audit]` rows every 5 min.** Traced: `async_notify` → for CRITICAL and not `quiet`, `_enter_alerting` (notification_manager.py:2549-2555 → :3256) → `_schedule_repeat` (:3370) → `_repeat_alert` (:3722). `_repeat_alert` **re-sends to every channel the router allows** (`_send_pushover`/`_send_companion`/`_send_whatsapp`/`_send_imessage`, :3816-3849) and then writes ONE audit row per resend with `message="[audit]"`, `channel` = channels fired, `delivered=1` if any fired (:3877-3893). No per-channel rows because only the original `async_notify` writes those. **They reach phones.** Cadence: `NM_REPEAT_PHASE1_S=300` for the first `NM_REPEAT_PHASE1_WINDOW_S=3600`, then 1800 s. While home, the NM-PERIMETER-REPEAT-STORM-1 home cap stops it at 1 h (`NM_REPEAT_HOME_CAP_S`); while away nothing stops it but an ack or a newer CRITICAL taking the slot (which restarts the ladder). The "15-80 min" chains in the card are this. In scope: D3.

**Consumers of the dispatch** (who reads it): NM `async_notify` (phone channels, digest, TTS/lights by global gate); `_last_alert` (cooldown), `_record_burst_alert` (XCORR burst denominator), `_arm_identity_followup`, linker `note_alert_dispatched` + transition ledger (:2045-2107); `last_alert_time` property (:2277, display). Trust decisions: the cooldown and burst denominator. A folded sighting must not stamp these as if dispatched (otherwise the burst gate and the exemption ledger drift); it does keep the visit alive.

**Consumers of the routing config:** `_route_for_recipient` (initial send gate via `_gate_channels_for_notify` :5658-5766 and the per-person send loop; repeat loop :3813), `_recipient_bypasses_dnd` (:5914), `_route_branch_label` (:2248, audit label, display), `_migrate_legacy_severity_to_matrix` (:6134, decides whether to materialize).

**Forward trace.** Paging dispatch → phone notification (yes, all four channels today) → operator action. Security escalation for an away intrusion is NOT driven by this producer: `SIGNAL_NM_EXTERIOR_PERSON` is a placeholder "Not built" (:2039-2041). The escalating signal is the security coordinator's entry verdict (`security.py:1883`, hazard `intruder` when `EntryVerdict.ALERT_HIGH`, a life-safety hazard on the 30 s repeat cadence), plus the unknown-person lockdown (`security.py:1345`). Neither passes through `PerimeterAlertManager`, so the visit gate cannot suppress them (INV-NO-SILENCE.3). Within the perimeter path, the visit's first alert is still CRITICAL when away and still starts the repeat chain; D3 only ends that chain when the person has not been seen for 15 min.

**Router seam (where the gate sits).** Routing is an INTERSECTION: a channel fires only if the global per-channel severity floor allows it (`_channel_qualifies`, :5739 and repeat :3816-3842) AND the per-person router allows it. An override can only narrow. Consequence for the operator setting, see D5.

---

## 4. Emission / decision-site enumeration (re-run by the plan reviewer)

exterior_person `async_notify` sites in `perimeter_alert.py`:
1. `_do_dispatch` inside `_async_finish_perimeter_dispatch` (:2026), reached from `_async_handle_perimeter_trigger` (:1453), itself called from `_on_perimeter_event` (:4533) and the egress late re-alert (:5536, `egress_realert=True`). **Gated by D1.**
2. `_async_send_identity_followup` (:6257), `quiet=True`, no repeat chain. **Not gated** (a follow-up names a visit; it is not a new alert). Unchanged.
3. Vehicle `_do_vehicle_dispatch` (:3531), `NM_HAZARD_EXTERIOR_VEHICLE`. **Out of scope** (not person).
4. Egress-mute trip-wire (:5759), `hazard_type=None`, MEDIUM. Out of scope.

In-flight key writers: :1999, :5111 (`_apply_single_source_gate` hold), :6056/:6072 (`_apply_egress_identity_gate` hold); release at :1756, :1768, :2004, :2109 and inside the gates. D2 must cover every one.

Repeat-chain entry: `_enter_alerting` (:3256) only from `async_notify` (:2549). Repeat sends: `_repeat_alert` only.

Router reads: listed in §0.2; the builder re-greps `CONF_NM_PERSON_` in `domain_coordinators/` and `sensor.py`/`button.py` before claiming coverage.

---

## 5. Deliverables

### D1: One alert per visit (house-wide visit gate)
In `PerimeterAlertManager`, keep one in-memory visit record: `opened_at`, `last_seen_at`, `max_severity_sent`, `first_camera`, `cameras_seen`, `folded_count`, plus a close timer. A visit opens on the first dispatched exterior_person alert at ≥ HIGH. Sub-HIGH (digest) dispatches neither open nor extend a visit and are not gated.

Gate placement: after the demote-only gates resolve the pre-enrichment severity (after :1753), before snapshot capture and LLM enrichment (so a folded sighting spends no LLM call; the VLM gate is demote-only, so post-VLM severity ≤ pre-VLM). Decision, made synchronously together with a house-wide visit reservation (no `await` between check and reservation):
- no open visit, or visit older than `PERIMETER_VISIT_MAX_S` → dispatch, open a new visit on success;
- open visit and severity > `max_severity_sent` → dispatch (break-through), title stays "Person Escalated", raise `max_severity_sent` on success;
- otherwise → fold: extend `last_seen_at` (re-arm close timer), add the camera to `cameras_seen`, increment `folded_count`, write a gate-decision row `gate: visit, suppressed: true` with the visit's open time, release the per-camera in-flight key, roll back any transition-exemption seed, and return. Do NOT stamp `_last_alert`, burst history, follow-up, or linker ledger.
- the classification-transition exemption no longer pages on its own inside a visit; it pages only if it also raises severity (it already only applies to escalating classes, so this is the "same-severity escalated" case the 48 rows show).
A failed dispatch does not open/raise the visit (mirrors A-M1). Close timer: `async_call_later`, handle stored, cancelled on teardown (`suppression needs a discharge`); visit state is in-memory, so a restart starts fresh (fails toward one extra alert, never toward silence).

#### Acceptance criteria
- **Verify:** away, one sighting on camera A then on B, C 2 min and 6 min later at CRITICAL → exactly one `async_notify`; under the plausible different failure "per-camera cooldown only" the same input gives three.
- **Verify:** visit open at HIGH (home), house flips to away, next sighting resolves CRITICAL → dispatches (break-through); a further CRITICAL sighting 1 min later folds.
- **Verify:** sighting 16 min after the last one (gap > 900) → new alert; sighting at 61 min of a continuous visit → new alert (MAX cap).
- **Verify:** with `PERIMETER_VISIT_GAP_S = 0`, a replay of the 12-21 16:15-16:40 sequence produces the same dispatch list as today (byte-identical kill switch).
- **Verify:** a security `intruder` NM notify during an open visit is delivered (gate is not on that path).
- **Test:** `test_perimeter_visit_gate.py::test_cross_camera_folds`, `::test_severity_raise_breaks_through`, `::test_gap_reopens`, `::test_max_age_reopens`, `::test_kill_switch_byte_identical`, `::test_failed_dispatch_does_not_open_visit`, `::test_fold_does_not_stamp_cooldown_or_burst`, `::test_close_timer_cancelled_on_teardown`, `::test_exemption_same_severity_folds`. Tests drive `_async_handle_perimeter_trigger` with a real `PerimeterAlertManager`, not a hand-built visit.
- **Live:** next real visit: `notification_log` shows one paging exterior_person summary row for it and ≥ 1 `perimeter_gate_decision` episode with `gate=visit, suppressed=true`; diagnostic attributes `visits_opened`, `sightings_folded`, `visit_breakthroughs` on the exterior open-tracks diagnostic sensor are non-zero. Discriminates from "nothing happened" (no sightings) because `sightings_folded > 0` needs folded edges.

### D2: Close the in-flight race (cross-NVR duplicates)
Move the per-camera in-flight reservation to the check at :1561 (add in the same synchronous block, before the first `await`). Every exit between there and `_do_dispatch`'s `finally` must release it: egress/held-gate early returns (:1753-1760), the `except BaseException` (:1766), the new D1 fold, enrichment exceptions. The gates' own holds (:5111, :6056, :6072) become idempotent adds and must not release a key they did not take (builder audits each gate's release path and documents ownership).

#### Acceptance criteria
- **Verify:** two triggers for `g5_bullet_person_detected` and `g5_bullet_person_occupancy_2` 50 ms apart, with a 2 s enrichment await → one `async_notify`. Under today's code → two (the 29 measured pairs).
- **Verify:** after any exit (fold, gate drop, exception, teardown), `_dispatch_in_flight` is empty.
- **Test:** `test_perimeter_inflight_race.py::test_concurrent_nvr_legs_one_dispatch`, `::test_inflight_released_on_every_exit` (parametrized over each exit), `::test_gate_hold_does_not_double_release`.
- **Live:** 7 days after ship, the probe's "same-camera pairs < 10 s" count is 0 (was 29/7 d).

### D3: End the exterior_person repeat chain when its visit closes
Add `NotificationManager.async_end_repeat_for(coordinator_id, hazard_type, reason)`: if the active slot is REPEATING/ALERTING and matches `(coordinator_id, hazard_type)`, call `_cap_repeat_home(reason=reason, digest=False)`; else no-op. On visit close, `PerimeterAlertManager` calls it with `("perimeter_alert", "exterior_person", "repeat_visit_closed")`. An away intrusion keeps re-paging every 5 min while the person is still being seen; it stops 15 min after the last sighting or on ack. Life-safety hazards cannot match (hazard compare), and an `intruder` slot is never touched.

Decision to confirm with the operator at plan approval: the alternative is "no repeats at all for exterior_person". Recommended as written, because an unacknowledged away intrusion that is still in the yard should keep paging.

#### Acceptance criteria
- **Verify:** CRITICAL visit, sightings continue 20 min → repeats at 5 and 10 and 15 and 20 min; sightings stop at 20 min → at 35 min the chain ends, outcome row `route_reason=repeat_visit_closed`, `acknowledged=1`, no more `repeat` rows. Under today's code repeats continue to 60 min and beyond.
- **Verify:** active slot is a smoke/intruder alert → `async_end_repeat_for` is a no-op.
- **Verify:** the home repeat budget is not marked by this reason (only `repeat_capped_home` marks it).
- **Test:** `test_nm_end_repeat_for.py::test_ends_matching_chain`, `::test_noop_on_other_hazard`, `::test_noop_on_life_safety`, `::test_does_not_mark_home_budget`; `test_perimeter_visit_gate.py::test_visit_close_ends_repeat`.
- **Live:** for the next away visit, `repeat` rows for exterior_person stop within one repeat interval after `last_seen_at + 900 s`, followed by one `repeat_visit_closed` row.

### D4: Router reads what the routing form saves (NM-ROUTING-FORM-UNREAD-1)
**Direction: fix the read side.** `_get_person_cfg(P)` returns a merged view: the person's `CONF_NM_PERSONS` entry, overlaid with `self._config[KEY].get(P)` for the three form keys when present. Form-saved values win; inner keys remain as fallback (only tests set them). `_migrate_legacy_severity_to_matrix` (:6134) and `_route_branch_label` callers switch to the same merged accessor. No data migration (both houses have None at top level and no inner keys).

Why read side, not write side: (1) the form writes top-level options keys that are already in the reload-suppress set `_NM_C_KEYS` (__init__.py:7124-7133), so a save applies live without a Coordinator Manager reload; writing into `nm_persons` would change a key outside that set and trigger a CM reload on every save (parent-entry reload hazard memory). (2) The form's render path already reads the top-level keys (`_get_current`, config_flow.py:10683-10685), so the form and router agree with one change instead of two. (3) The persons editor (config_flow.py:9796-9832) rebuilds `nm_persons` from its own pending copy; nesting routing inside it would add a second writer to that list.

#### Acceptance criteria
- **Verify (seam test, hollow-anchor rule):** drive the real options-flow step with an override `{person.x: {exterior_person: {CRITICAL: {companion: true, whatsapp: true, pushover: false, imessage: false}}}}`, take the saved `data`, feed it as entry options to a real `NotificationManager`, call `_refresh_config()`, then `_route_for_recipient("person.x", "exterior_person", CRITICAL)` → `{companion, whatsapp}`. Under today's code → all four.
- **Verify:** same seam for a saved DND-bypass set and a saved 2D matrix.
- **Verify:** nothing saved → router output equal to today for every (hazard, severity) in the vocabulary × the live channel floors (C-INV-1 table test).
- **Test:** `test_nm_routing_form_seam.py::test_override_saved_by_form_is_routed`, `::test_matrix_saved_by_form_is_routed`, `::test_dnd_saved_by_form_is_read`, `::test_unset_is_byte_identical`, `::test_materialize_skips_person_with_form_matrix`.
- **Live:** after D5, `notification_log` summary row for the next exterior_person CRITICAL shows `matrix_branch=hazard_override` and `channel=companion,whatsapp`.

### D5: Operator setting (config action after ship, not code)
Through Coordinator Manager → Notifications routing form, for `person.oji_udezue`: hazard override `exterior_person`: CRITICAL → {companion, whatsapp}; HIGH → {companion}. MEDIUM/LOW unchanged (digest). This also routes the repeat chain and the identity follow-up (same hazard).

Pushback recorded: HIGH (home-state) outdoor alerts cannot reach WhatsApp today, because the global WhatsApp floor is CRITICAL and routing is an intersection. "Only push and WhatsApp" is met by removing iMessage and Pushover; it does not require adding WhatsApp at HIGH. If the operator wants WhatsApp at HIGH, it is still config: lower `nm_whatsapp_severity` to HIGH and save a 2D matrix for Oji whose HIGH row is {companion} so other hazards are unchanged. A code change letting an override widen past the floor is parked (trigger: operator asks for it, or a second recipient makes the matrix workaround unworkable).

#### Acceptance criteria
- **Live:** one routed exterior_person alert (real or `button.ura_send_test_perimeter_alert`) arrives on phone push and WhatsApp, not on iMessage or Pushover; its summary row has `matrix_branch=hazard_override`.

### D6: Regression trip-wire
Daily or hourly check inside `PerimeterAlertManager`: more than `PERIMETER_VISIT_STORM_ALARM` paging exterior_person dispatches in any 60 min → one NM MEDIUM anomaly ("perimeter alert storm: N alerts in 1 h"), at most once per 24 h. This catches the dedup regressing; it is not a calendar watch.

#### Acceptance criteria
- **Verify:** 7 dispatches in 60 min with alarm 6 → one MEDIUM notify; 8th does not re-notify within 24 h; alarm 0 → never.
- **Test:** `test_perimeter_visit_gate.py::test_storm_tripwire_fires_once`, `::test_storm_tripwire_disabled_at_zero`.
- **Live:** none expected to fire; presence of the counter attribute `storm_tripwire_last` on the diagnostic sensor.

---

## 6. Knobs

| Name | Default | Rung | Why | Kill switch |
|---|---|---|---|---|
| `PERIMETER_VISIT_GAP_S` | 900 | 1, module const (perimeter section of const.py) | Suppresses security-adjacent alerts; a change should be reviewed. Value from §1 gap data | `0` = no visit gate, byte-identical to today |
| `PERIMETER_VISIT_MAX_S` | 3600 | 1 | Bounds how long one visit can stay silent; the 92-min 12-21 walk gives 2 alerts | `0` = no cap |
| `PERIMETER_VISIT_STORM_ALARM` | 6 | 1 | Expected ≤ 2-3 paging alerts/h after D1; 6 means the gate is not working | `0` = trip-wire off |
| `PERIMETER_ALERT_COOLDOWN_SECONDS` | 300 | 1 (existing) | Unchanged, inner limit | n/a |
| Routing override (D5) | unset | 2, options flow (existing form) | Per-person, operator-set | Clear the override |

No Number entity: these are not tuned by observation day to day, and a live slider that silences security alerts is the wrong governance.

---

## 7. Non-goals
- WhatsApp alerts arriving silently (self-chat): **NM-WHATSAPP-SECOND-LINE-SENDER-1**, separate card.
- Frigate required zone on the Sonoff window camera: operator/homelab config (card part 1).
- Face mislabels on exterior cameras: FRIGATE-DOOR-FACE-TUNING-1.
- Naming the person in the alert: PERIMETER-ALERT-NAME-PERSON-1. Identity behavior is unchanged (follow-up rule ≥ 0.9, never suppresses).
- Replacing `_camera_key_for_sensor`'s slug strip with a registry lookup: REGISTRY-NOT-NAMES-1.
- A "still there / now at X" rolled update message: parked. The repeat chain (D3) already re-pages while the person is seen. Revival trigger: operator asks for location updates inside a visit.
- Vehicle and animal alerts; NM life-safety cadence; the home repeat budget.
- Letting a hazard override widen past the global severity floor (parked, D5).
- Any DB schema change.

---

## 8. Tier classification
**Tier 2, reviewed under the 3-framing protocol (Tier 2-DB protocol, standing policy for regression-prone work) plus framing G.** Trigger: it changes alert suppression on a security-adjacent path and touches the shared NM router read used by every hazard (C-INV-1). No DB trigger fires (no schema, no DAO, no payload change; gate rows reuse the existing episode writer). Not Tier 3: the suppression is confined to one emission site of one hazard, the security intruder path is structurally outside it, and every new number has a byte-identical kill switch. The operator may elevate.

Plan review before build: one adversarial plan review (re-run §4 enumeration, confirm INV-NO-SILENCE.3 by grep of every `hazard_type=` emitter, confirm D2 exit list).
Build reviews: A local correctness (visit state machine, severity compare, router merge precedence); B async/lifecycle/races (reservation ordering, close timer discharge, teardown, restart, NM slot matching in D3); C mutation (`ura-reviewer-mutation`: neuter the fold return, the reservation-before-await, the break-through compare, the router overlay, the D3 hazard match; each must turn a named test red); G goal fidelity (does the house now send one alert per visit to push + WhatsApp, without silencing an away intrusion?).

Pre-deploy snapshot: the §1 probe output is the baseline (267 paging / 7 d, 29 races, 194 repeats).
