# PLANNING — Perimeter alert storm: one alert per visit, and outdoor-person routing

Cards: **PERIMETER-ALERT-STORM-AWAY-1** (primary), **NM-ROUTING-FORM-UNREAD-1** (folded in; it blocks the routing half).
Operator decision 2026-12-22, PICK A, verbatim: *"One visit becomes one alert, and outdoor-person alerts go only to push and WhatsApp."* Approved as "1 + 2" (Frigate required zone on the Sonoff window camera, an operator-side config action, plus this build).
Status: plan, revised after plan review (2026-12-22). Build after the orchestrator confirms the revision.

Identity model: this cycle **consumes F4-ish facts** (a person detected by an exterior camera at time T, optionally with a name) and is in the **notification consumer class** (manual §5.5(b)). It produces no F1-F5 fact, never feeds the census, and never acts on identity (naming stays at the existing ≥ 0.9 follow-up rule, unchanged).

---

## 0. Institutional context verified

### 0.1 Docs read
- `docs/Coordinator/IDENTITY_FUSION_CAMERAS_MANUAL.md`: §4.5 "Perimeter surfaces" and §5.5 (consumer classes, safety doctrine (a), thresholds (b), measure gate (c)) read in full; other sections skimmed by heading. Nothing here resolves a platform or person from an entity name.
- `docs/planning/PLANNING_exterior_person_escalation.md`: INV-XP (line 43). **This cycle deliberately changes INV-XP** (§2).
- HVAC / presence state-of-play docs: not applicable (no HVAC or presence input touched).
- Both cards read in full in `docs/planning/kanban.data.yaml` (lines 33231, 33233), including `INSTANCE_2026_12_22_sonoffwindow` and the operator decisions; sibling NM-WHATSAPP-SECOND-LINE-SENDER-1 (line 33232) read for the non-goal boundary.

### 0.2 Prior-art scan, REUSE or BUILD per piece

| Piece | Verdict | Existing symbol |
|---|---|---|
| Per-camera cooldown | REUSE (kept as inner limit) | `PERIMETER_ALERT_COOLDOWN_SECONDS=300` const.py:2519; gate perimeter_alert.py:1504-1553; stamp :2047 |
| Cross-NVR camera collapse | REUSE | `_camera_key_for_sensor` :2387 already maps `g5_bullet_person_detected` and `g5_bullet_person_occupancy_2` to `g5_bullet`. The duplicates are a race (D2). The key is a slug strip (a name guess); registry replacement is REGISTRY-NOT-NAMES-1, a non-goal |
| In-flight guard | REUSE, FIX ordering | check `_dispatch_in_flight` :1561, add :1999; awaits between at :1746/:1750 (gates), :1798 (snapshot), :1950/:1960 (LLM enrichment) |
| "Visit" across cameras | BUILD (small) | Linker tracks (`TRACK_LINK_WINDOW_S=180` const.py:2993) are adjacency-scoped, close after 3 min, and sit behind the "Path Aware Notifications" switch (:1638); the 12-21 visit ran 92 min over 13 cameras. NM `_is_deduplicated` (notification_manager.py:1937) keys on location = sensor entity_id, so it cannot see a visit. `PERIMETER_BURST_WINDOW_S` (:2586) is per-camera history, not a gate. No `visit` concept in perimeter/NM code |
| Classification-transition exemption ("Person Escalated") | REUSE, re-scoped inside a visit | `_classification_transition_exemption_permitted` :1523, `PERIMETER_EXEMPTION_TITLE` :215 |
| Late identity follow-up | REUSE unchanged | `_arm_identity_followup` :6140, `_followup_check` :6200, `_async_send_identity_followup` :6246 (`quiet=True`) |
| Take the ack slot but start no repeat chain | REUSE pattern | `_enter_alerting` :3256, sibling of the home-budget branch :3346-3350, `_cap_repeat_home(reason=..., digest=False)` :3521 (marks the home budget only when `reason=="repeat_capped_home"`, :3537) |
| Suppression record | REUSE | `_record_suppression` :2909; gate-decision episode writer (`PERIMETER_GATE_EPISODE_TYPE` const.py:2678, writer :4848, `log_memory_episode`) |
| Router per-person read | FIX (read side) | `_get_person_cfg` notification_manager.py:5779; reads :5914 (DND), :5999, :6021 (router), :6051, :6058 (`_route_branch_label`, called at :2248), :6134 (materialize, reads raw `CONF_NM_PERSONS`); `_legacy_matrix_key` :6067-6092 |
| Form write | REUSE unchanged | config_flow.py:10661-10679 writes top-level `{person_id: ...}` under `CONF_NM_PERSON_ROUTING_MATRIX` / `_HAZARD_OVERRIDES` / `_DND_BYPASS_SEVERITIES` (const.py:5414/5415/5418); keys in the `_NM_C_KEYS` reload-suppress set __init__.py:7124-7133 |
| New constants | NEW: `PERIMETER_VISIT_GAP_S`, `PERIMETER_VISIT_MAX_S`, `PERIMETER_VISIT_MIN_SEVERITY`, `PERIMETER_VISIT_STORM_ALARM` | No equivalent after grep of const.py, config_flow.py, number/switch/select.py, domain_coordinators/*, docs/planning/*perimeter* |
| New NM repeat-skip reason | NEW string `repeat_skipped_one_per_visit` | No equivalent; sibling of `repeat_skipped_home_budget` |
| New CONF / entity / DB column | NONE | Diagnostics ride the existing exterior open-tracks diagnostic sensor (sensor.py:4784 family) and gate-decision episode rows |

Greps run (abridged): `PERIMETER_ALERT_COOLDOWN|exterior_person|perimeter_alert` over the package; `\[audit\]|repeat|_emit_audit_row|_get_person_cfg` in notification_manager.py; `CONF_NM_PERSON_(ROUTING_MATRIX|HAZARD_OVERRIDES|DND_BYPASS_SEVERITIES)` across NM, config_flow, __init__, const; `-i visit` over the package; `ls docs/planning | grep -i "perimeter|nm_|notif|alert"`.

### 0.3 Prior plans and audits consulted
`PLANNING_exterior_person_escalation.md` (INV-XP); `PLANNING_nm_cycle_c_routing_matrix.md`, `PLANNING_nm_cycle_c2_routing_ui.md` (router layering, C-INV-1); `PLANNING_perimeter_consolidation.md`; `PLANNING_perimeter_egress_mute_scoped.md`; `PLANNING_perimeter_fp_build_2026_11.md`; `PLANNING_safety_nm_refire.md`; NM-PERIMETER-REPEAT-STORM-1 code (notification_manager.py:3343-3519). `AUDIT_perimeter_*` by filename. None defines a visit.

### 0.4 Memory bodies relevant
`feedback_alert_latency_over_precision`, `reference_identity_model_f1_f5`, `feedback_registry_not_name_guessing`, `feedback_suppression_needs_discharge`, `feedback_fire_check_and_forward_trace`, `feedback_parent_entry_reload_watchdog_hazard`, `feedback_marginal_benefit_pushback`.

### 0.5 Config-first check
- Per-visit dedup: no knob does it; the 300 s cooldown is a module constant and cannot merge cameras.
- Routing: blocked by NM-ROUTING-FORM-UNREAD-1 (live 2026-12-22: the three top-level keys are None; one recipient `person.oji_udezue`; global floors pushover CRITICAL, companion HIGH, whatsapp CRITICAL, imessage CRITICAL). After D4 it is a form action (D5).
- Sonoff window volume: operator-side Frigate required zone, outside this build.

---

## 1. Measured facts (fire check), Madrone `notification_log`, 7 days to 2026-12-22

Probe: `/private/tmp/claude-501/s/453826036758/scratchpad/visitprobe.py` via `ssh ha "python3 -" <`. One dispatched alert = one per-recipient summary row (`recipient_id` not null, route_reason not repeat/ack).

- 285 exterior_person dispatches; **267 at ≥ HIGH** (134 CRITICAL to companion+imessage+pushover+whatsapp, 133 HIGH to companion). 219 "Person Detected", **48 "Person Escalated"** (cooldown-bypassing exemption).
- Per camera: sonoffwindow 86, g5_bullet 68, rear_ptz 28, front_side_ptz 13, armcrestpooloverhead 12, hot_tub 10, pool_equipment 10, back_yard 9, utilities_ptz 8, garage_b 7, Reolink study-porch keys 13, armcrest 3.
- **Cross-NVR duplicates: 29 same-camera pairs < 10 s apart** (e.g. 12-21 16:38:58-16:39:00: both `rear_ptz` legs and both `g5_bullet` legs dispatched).
- **Repeat re-pages: 194 rows**, `route_reason='repeat'`, `message='[audit]'`, all `delivered=1`, all to all four channels.
- House-wide gaps between consecutive ≥ HIGH dispatches: <10 s 56, 10-60 s 57, 1-2 min 25, 2-5 min 23, 5-10 min 12, 10-15 min 14, 15-20 min 6, 20-30 min 11, 30-60 min 16, 1-2 h 18, >2 h 28.
- Per camera: <10 s 29, 10-60 s 18, 1-2 min 5, 2-5 min 14, **5-10 min 37** (the 300 s cooldown artifact), 10-15 min 17, 15-20 min 10, 20-30 min 22, longer 102.
- Visits by house-wide gap W: 300 s → 106; 600 → 94; **900 → 80**; 1200 → 74; 1800 → 63; 3600 → 47. Largest at 900: 2026-12-21 15:46Z, 73 alerts over 92 min.
- Security path, 30 days: `coordinator_id='security'` with `hazard_type='intruder'` **0 rows** (`lock_unverified` 196, NULL 74). The intruder path is untested live; flagged for reviewers.

**Visit window: 900 s, house-wide.** House-wide because one person crosses many cameras (13 keys on 12-21) and per-camera gaps are dominated by the cooldown artifact. 900 s because 60% of gaps are under 5 min and the curve flattens after 15 min: 300→900 removes 26 alerts, 900→1800 only 17 more while merging events 15-30 min apart that are plausibly separate. Expected: 267 alerts/week → about 80 plus severity break-throughs, and zero exterior_person re-pages.

---

## 2. Falsifiable invariants

**INV-VISIT.** With `PERIMETER_VISIT_GAP_S > 0`: from the first exterior_person dispatch at ≥ `PERIMETER_VISIT_MIN_SEVERITY` until the visit closes, no further exterior_person message at a severity ≤ the visit's highest dispatched severity reaches any phone channel, on any path: fresh edge, second NVR leg, classification-transition exemption, egress late re-alert, held-gate release, concurrent triggers, **or an NM repeat**. A visit closes `PERIMETER_VISIT_GAP_S` after its last accepted sighting, or at `PERIMETER_VISIT_MAX_S` age.

**INV-NO-SILENCE.** The visit machinery never suppresses:
1. the first qualifying sighting after a visit closes or ages out;
2. a sighting whose resolved severity is strictly above the visit's highest dispatched severity;
3. any notification whose `hazard_type` is not `exterior_person` (security `intruder`/`investigate` from security.py:1345/:1883, `exterior_vehicle`, every `NM_LIFE_SAFETY_HAZARDS` member const.py:5232, everything else). The visit gate lives only in `PerimeterAlertManager._async_handle_perimeter_trigger`; the NM repeat skip keys strictly on `hazard_type == "exterior_person"`;
4. a visit's alert because its first dispatch failed: if the opening dispatch fails, the newest sighting held against the reservation is dispatched (§5 D1, pending-visit window).

Reviewer D falsifies these with a concrete legal-config repro (values, state, event timing).

**Change to INV-XP (explicit).** INV-XP promised one CRITICAL per camera per cooldown, and implicitly the NM repeat ladder for each. After this cycle: one alert per visit, plus break-throughs on severity raise, and no exterior_person repeats. The per-camera cooldown stays as an inner limit. The ship commit adds a supersession note to INV-XP in `PLANNING_exterior_person_escalation.md`.

**INV-RACE.** Two triggers for the same camera key can never both reach `nm.async_notify`: the in-flight key is reserved in the same synchronous step as the check (no `await` between) and released on every exit (D2 list).

**INV-ROUTE.** A value saved by the NM routing form for person P changes `_route_for_recipient(P, ...)`, `_recipient_bypasses_dnd(P, ...)`, `_route_branch_label` and the legacy materialization for P; with nothing saved, every routing decision is byte-identical to today (C-INV-1).

---

## 3. Producer and consumer checks

**Producer: an exterior_person dispatch.** Inputs: ON edge of a perimeter person sensor (Protect `_person_detected`, Frigate `_person_occupancy[_2]`, Amcrest `_smart_motion_human`, Frigate zone sensors), per-camera cooldown, egress mute, severity from house state (`NM_HAZARD_EXTERIOR_PERSON_CONTEXTUAL_SEVERITY`: CRITICAL in away/vacation/sleep/home_night, const.py:2922), demote-only gates, LLM enrichment. Health: Sonoff window is noisy (316 of 72 h rows per the card probe, partly fixed by the 12-22 Frigate mask); the 12-21 visitor was face-labelled as family on 10 cameras (FRIGATE-DOOR-FACE-TUNING-1) and names correctly did not suppress alerts (§5.5(a)).

**Producer: the `[audit]` rows every 5 min.** Traced: `async_notify` → for CRITICAL and not `quiet`, `_enter_alerting` (notification_manager.py:2549-2555 → :3256) → `_schedule_repeat` (:3370) → `_repeat_alert` (:3722), which re-sends to every router-allowed channel (:3816-3849) and writes one audit row per resend, `message="[audit]"`, `delivered=1` if any channel fired (:3877-3893). Only the original `async_notify` writes per-channel rows. **These reach phones.** Cadence 300 s for the first hour, then 1800 s; at home the existing home cap stops it at 1 h; away, only an ack or a newer CRITICAL (which restarts the ladder) stops it. These are the card's "15-80 min" chains. D3 removes them for exterior_person.

**Consumers of the dispatch:** NM `async_notify` (phone channels, digest, TTS/lights by global gate) and the ack slot; `_last_alert` (cooldown), `_record_burst_alert` (XCORR denominator), `_arm_identity_followup`, linker `note_alert_dispatched` + transition ledger (:2045-2107); `last_alert_time` (:2277, display). Trust decisions: cooldown and burst denominator. A folded sighting must not stamp these.

**Consumers of the routing config:** `_route_for_recipient` (initial gate `_gate_channels_for_notify` :5658-5766, per-person send loop, repeat loop :3813), `_recipient_bypasses_dnd` (:5914), `_route_branch_label` (:2248, audit label), `_migrate_legacy_severity_to_matrix` (:6134).

**Forward trace.** Dispatch → phone notification → operator. Away-intrusion escalation is NOT driven by this producer: `SIGNAL_NM_EXTERIOR_PERSON` is a placeholder, "Not built" (:2039-2041). The escalating signals are the security coordinator's entry verdict (security.py:1883, hazard `intruder` on `EntryVerdict.ALERT_HIGH`, life-safety, 30 s repeats) and the unknown-person lockdown (security.py:1345). Neither passes through `PerimeterAlertManager` or matches `exterior_person`, so this cycle cannot suppress them. Within the perimeter path, an away visit still opens with a CRITICAL alert (Pushover siren and companion critical sound intact; it is NOT sent `quiet`) and still holds the ack slot; it simply does not re-page.

**Router seam.** Routing is an intersection: a channel fires only if the global per-channel severity floor (`_channel_qualifies`, :5739, repeat :3816-3842) AND the per-person router allow it. An override can only narrow (consequence in D5).

---

## 4. Emission / decision-site enumeration (re-run by the plan reviewer)

exterior_person `async_notify` sites in `perimeter_alert.py`:
1. `_do_dispatch` in `_async_finish_perimeter_dispatch` (:2026), reached from `_async_handle_perimeter_trigger` (:1453), called from `_on_perimeter_event` (:4533) and the egress late re-alert (:5536, `egress_realert=True`). **Gated by D1.**
2. `_async_send_identity_followup` (:6257), `quiet=True`, never enters the repeat path. **Not gated** (it names a visit, not a new alert). Unchanged.
3. Vehicle `_do_vehicle_dispatch` (:3531, `NM_HAZARD_EXTERIOR_VEHICLE`). Out of scope.
4. Egress-mute trip-wire (:5759, `hazard_type=None`). Out of scope.

NM repeat entry: `_enter_alerting` (:3256), only from `async_notify` (:2549). **Gated by D3.** Repeat sends: `_repeat_alert` only (no chain is ever scheduled for exterior_person after D3). Restart: `restore_persistence_state` (:1301) can restore a REPEATING slot; D3 must also cover a restored exterior_person slot (see D3).

In-flight key writers: :1999, :5111 (`_apply_single_source_gate` hold), :6056/:6072 (`_apply_egress_identity_gate` hold). Exits that must release (D2): listed in D2.

Router reads: §0.2. The builder re-greps `CONF_NM_PERSON_` in `domain_coordinators/`, `sensor.py`, `button.py` before claiming coverage.

---

## 5. Deliverables

### D1: One alert per visit (house-wide visit gate)
`PerimeterAlertManager` keeps one in-memory visit record: `opened_at`, `last_seen_at`, `max_severity_sent`, `first_camera`, `cameras_seen`, `folded_count`, and a pending-dispatch slot. A visit opens on the first successful exterior_person dispatch at ≥ `PERIMETER_VISIT_MIN_SEVERITY` (HIGH). Lower-severity (digest) dispatches neither open nor extend a visit and are not gated.

**Qualifying threshold (MEDIUM-4 resolution).** "Qualifies for a visit" is the named constant `PERIMETER_VISIT_MIN_SEVERITY = "HIGH"`, not the router outcome. Why: severity is the producer's own value, fixed before NM; a router-outcome definition would make the visit change whenever the operator edits per-person routing (a cross-coupled ingredient), and would differ per recipient while the visit is house-wide. HIGH is where today's alerts start reaching a phone immediately (companion floor HIGH; MEDIUM/LOW go to digest).

**Gate placement.** After the demote-only gates resolve the pre-enrichment severity (after :1753), before snapshot capture and LLM enrichment. A folded sighting spends no LLM call; the VLM gate is demote-only, so post-VLM severity ≤ pre-VLM. Visit expiry is evaluated lazily at decision time from `last_seen_at` and `opened_at` (no close timer; nothing to discharge, nothing to leak across restart).

**Decision**, synchronous with the reservation (no `await` between check and reserve):
- No open visit (none, gap expired, or older than `PERIMETER_VISIT_MAX_S`) and no pending dispatch → reserve the pending slot with this sighting and dispatch.
- Pending dispatch in flight (pending-visit window) → hold this sighting against the reservation: record it as `held_latest` (newest wins; earlier held ones are counted as folded), release its per-camera in-flight key, return. Exception: severity strictly above the pending severity → it takes the break-through path below.
- Open visit, severity > `max_severity_sent` → dispatch as a break-through (title "Person Escalated"); on success raise `max_severity_sent`.
- Otherwise → fold: `last_seen_at = now`, add camera to `cameras_seen`, `folded_count += 1`, write a gate-decision row `gate: visit, suppressed: true` with the visit's `opened_at`, release the per-camera in-flight key, roll back any transition-exemption seed, return. Do NOT stamp `_last_alert`, burst history, follow-up or linker ledger.

**Resolving the pending slot.** On success: open the visit (`opened_at = last_seen_at = dispatch time`, `max_severity_sent`), fold any `held_latest` into it (`last_seen_at` = its time). On failure (NM absent, exception, teardown, HA stopping): if `held_latest` exists and is still within `PERIMETER_VISIT_GAP_S`, the reservation transfers to it and it is dispatched through the same path (its own snapshot/enrichment); otherwise the slot clears and the next sighting starts fresh. A failed dispatch never opens or raises a visit (mirrors A-M1).

Inside a visit the classification-transition exemption pages only if it also raises severity; same-severity "escalated" hops fold (the 48 measured rows).

Build notes:
- **LOW-5:** an edge dropped by the per-camera cooldown or the egress mute returns before the visit gate, so it does NOT extend `last_seen_at`. A person who stays on one camera for longer than the gap can therefore reopen a visit after 15 min. This fails toward one extra alert, never toward silence; accepted.
- Restart: the visit record is in memory, so after a restart the next sighting opens a new visit (one extra alert at most).
- Every D1 exit (fold, hold, pending-transfer, failure) releases the per-camera in-flight key per the D2 list.

#### Acceptance criteria
- **Verify:** away, sightings on cameras A, B, C at 0, 2 and 6 min, all CRITICAL → one `async_notify`; under "per-camera cooldown only" (today) → three.
- **Verify:** visit open at HIGH (home), house flips to away, next sighting CRITICAL → dispatched; another CRITICAL 1 min later folds.
- **Verify:** sighting 16 min after the last accepted one → new alert; sighting at 61 min of a continuous visit → new alert.
- **Verify:** A's dispatch fails (NM raises) while B and C were held during it → C is dispatched, B counted folded; under a "fold into pending" design with no transfer → zero alerts (the silence this criterion guards).
- **Verify:** `PERIMETER_VISIT_GAP_S = 0` → a replay of 12-21 16:15-16:40 yields today's dispatch list exactly.
- **Verify:** a security `intruder` notify during an open visit is delivered.
- **Test:** `test_perimeter_visit_gate.py::test_cross_camera_folds`, `::test_severity_raise_breaks_through`, `::test_gap_reopens`, `::test_max_age_reopens`, `::test_kill_switch_byte_identical`, `::test_failed_dispatch_does_not_open_visit`, `::test_pending_visit_failed_dispatch_releases_to_sibling`, `::test_pending_visit_holds_concurrent_sighting`, `::test_fold_does_not_stamp_cooldown_or_burst`, `::test_exemption_same_severity_folds`, `::test_cooldown_dropped_edge_does_not_extend_visit`. Tests drive `_async_handle_perimeter_trigger` on a real `PerimeterAlertManager`.
- **Live:** the next real visit has one ≥ HIGH exterior_person summary row in `notification_log` and ≥ 1 `perimeter_gate_decision` episode with `gate=visit, suppressed=true`; diagnostic attributes `visits_opened`, `sightings_folded`, `visit_breakthroughs` are non-zero. `sightings_folded > 0` requires folded edges, so it separates "working" from "no sightings".

### D2: Close the in-flight race (cross-NVR duplicates)
Reserve the per-camera in-flight key in the same synchronous block as the check at :1561, before the first `await`. Each exit between there and `_do_dispatch`'s `finally` releases it. Complete exit list (the same list applies to D1's fold, hold and pending exits):
- :1573 in-flight early return (a concurrent trigger that found the key taken; it must NOT release the owner's key — ownership check);
- egress/held-gate `not _proceed` return (:1753-1760) — release unconditionally once reserved early, not only `if _held`;
- `except BaseException` around finish (:1766-1769);
- :1931 NM-absent/no-dispatch return inside `_async_finish_perimeter_dispatch` — release unconditionally (today only `if held`);
- `_async_hold` release on exception (:4984) and on teardown/stopping (:4988) — keep, and make them no-ops for a key this trigger does not own;
- enrichment/snapshot exceptions before :1999;
- `_do_dispatch` teardown short-circuit (:2004) and `finally` (:2109);
- D1 fold, hold and pending-transfer returns.
The gates' holds (:5111, :6056, :6072) become idempotent adds; the builder documents single ownership (one release per reservation).

#### Acceptance criteria
- **Verify:** `g5_bullet_person_detected` and `g5_bullet_person_occupancy_2` triggers 50 ms apart with a 2 s enrichment await → one `async_notify` (today: two, the 29 measured pairs).
- **Verify:** after every exit in the list, `_dispatch_in_flight` is empty; a concurrent loser's early return leaves the owner's key in place.
- **Test:** `test_perimeter_inflight_race.py::test_concurrent_nvr_legs_one_dispatch`, `::test_inflight_released_on_every_exit` (parametrized over the list), `::test_loser_does_not_release_owner_key`, `::test_gate_hold_does_not_double_release`.
- **Live:** the probe's "same-camera pairs < 10 s" is 0 over the 7 days after ship (baseline 29).

### D3: exterior_person CRITICAL takes the ack slot but starts no repeat chain
In `_enter_alerting`, add a sibling of the home-budget branch (:3346-3350): if `hazard_type == "exterior_person"` (exact string, `NM_HAZARD_EXTERIOR_PERSON`), call `_cap_repeat_home(reason="repeat_skipped_one_per_visit", digest=False)` and return. Effect: the first alert still goes out at full CRITICAL (not `quiet`, so Pushover siren and companion critical stay, :2279/:2306), the slot ends in the same state an ack reaches (rows acked, cooldown started, outcome row written), and no `_repeat_alert` is ever scheduled. `_cap_repeat_home` marks the home budget only for `reason == "repeat_capped_home"` (:3537), so this reason leaves it untouched; the build asserts that.

Ordering: the life-safety slot hold (`_life_safety_slot_holds_against`, :3274) runs first and is unchanged; an intruder or smoke alert in the slot is never displaced or capped by exterior_person. Any other hazard, including every `NM_LIFE_SAFETY_HAZARDS` member (const.py:5232) and `intruder`, keeps today's repeat behavior.

Restart: a pre-ship REPEATING exterior_person slot restored by `restore_persistence_state` is also capped on its next `_repeat_alert` tick (same hazard check at the top of `_repeat_alert`, before any send), so an old chain cannot survive the upgrade.

#### Acceptance criteria
- **Verify:** away, one exterior_person CRITICAL → per-channel rows + summary row, then one outcome row `route_reason=repeat_skipped_one_per_visit`, `acknowledged=1`, and zero `repeat` rows in the next 60 min (today: 12).
- **Verify:** the first send still uses CRITICAL sound (Pushover priority/siren and companion critical flags as today).
- **Verify:** `intruder` CRITICAL → repeats at the life-safety cadence as today; an exterior_person CRITICAL arriving while an intruder slot is active does not cap the intruder chain.
- **Verify:** home repeat budget unchanged after a `repeat_skipped_one_per_visit`.
- **Verify:** a restored REPEATING exterior_person slot sends nothing on its next tick and is capped.
- **Test:** `test_nm_exterior_person_no_repeat.py::test_exterior_person_starts_no_repeat`, `::test_first_send_keeps_critical_sound`, `::test_intruder_still_repeats`, `::test_life_safety_slot_not_displaced`, `::test_does_not_mark_home_budget`, `::test_restored_exterior_slot_capped_on_tick`.
- **Live:** for the next exterior_person CRITICAL, `notification_log` shows one `repeat_skipped_one_per_visit` row and no `repeat` rows for that hazard (baseline 194/7 d).

### D4: Router reads what the routing form saves (NM-ROUTING-FORM-UNREAD-1)
**Direction: fix the read side.** `_get_person_cfg(P)` returns a **copy** of the person's `CONF_NM_PERSONS` entry (never the aliased options dict, LOW-7) overlaid with `self._config[KEY].get(P)` for the three form keys when present; form values win, inner keys remain a fallback (only tests set them). Switch `_route_branch_label`'s caller (:2248) and `_migrate_legacy_severity_to_matrix` (:6134) to the same accessor; because :6134 then depends on the form keys, `_legacy_matrix_key` (:6067-6092) adds the three top-level keys to its hash so a form save re-materializes (LOW-8). No data migration: both houses have nothing saved.

Why read side: (1) the form's top-level keys are already in the reload-suppress set `_NM_C_KEYS` (__init__.py:7124-7133), so a save applies live; writing into `nm_persons` would change a key outside that set and reload the Coordinator Manager on every save (parent-entry reload hazard). (2) The form's render path already reads the top-level keys (config_flow.py:10683-10685), so one change aligns form and router. (3) The persons editor (config_flow.py:9796-9832) rebuilds `nm_persons` from its own pending copy; nesting routing there adds a second writer.

#### Acceptance criteria
- **Verify (seam test):** drive the real options-flow step with override `{person.x: {exterior_person: {CRITICAL: {companion: true, whatsapp: true, pushover: false, imessage: false}}}}`, feed the saved data as entry options to a real `NotificationManager`, `_refresh_config()`, then `_route_for_recipient("person.x", "exterior_person", CRITICAL)` → `{companion, whatsapp}` (today: all four).
- **Verify:** same seam for a saved DND-bypass set and a saved 2D matrix; a form-saved matrix stops materialization for that person.
- **Verify:** nothing saved → router output equals today's for every (hazard, severity) × live floors (C-INV-1 table).
- **Verify:** mutating the dict returned by `_get_person_cfg` does not change entry options.
- **Test:** `test_nm_routing_form_seam.py::test_override_saved_by_form_is_routed`, `::test_matrix_saved_by_form_is_routed`, `::test_dnd_saved_by_form_is_read`, `::test_unset_is_byte_identical`, `::test_materialize_skips_person_with_form_matrix`, `::test_legacy_key_changes_on_form_save`, `::test_person_cfg_is_copy`.
- **Live:** after D5, the next exterior_person CRITICAL summary row shows `matrix_branch=hazard_override`, `channel=companion,whatsapp`.

### D5: Operator setting (config action after ship, not code)
Through Coordinator Manager → Notifications routing form, for `person.oji_udezue`: override `exterior_person`: CRITICAL → {companion, whatsapp}; HIGH → {companion}. MEDIUM/LOW unchanged (digest). This also routes the identity follow-up (same hazard).

**Operator question (ask at plan approval):** should HIGH (home-state) outdoor alerts also reach WhatsApp? Today they cannot: the global WhatsApp floor is CRITICAL and routing is an intersection. **Default: no, push only at HIGH.** If yes, it is still config: lower `nm_whatsapp_severity` to HIGH, save a 2D matrix for Oji whose HIGH row is {companion} (so other hazards are unchanged), and set the exterior_person HIGH override to {companion, whatsapp}. A code change letting overrides widen past the floor is parked (trigger: operator asks, or a second recipient makes the matrix workaround unworkable).

#### Acceptance criteria
- **Live:** one exterior_person alert (real or `button.ura_send_test_perimeter_alert`) arrives on phone push and WhatsApp only; its summary row has `matrix_branch=hazard_override`.

### D6: Regression trip-wire
Counted on dispatch (no timer, LOW-6): each successful ≥ HIGH exterior_person dispatch appends to a rolling 60 min list; when the count exceeds `PERIMETER_VISIT_STORM_ALARM`, send one NM MEDIUM anomaly ("perimeter alert storm: N alerts in 1 h") with `hazard_type=None`, at most once per 24 h.

#### Acceptance criteria
- **Verify:** 7 dispatches in 60 min with alarm 6 → one MEDIUM notify; the 8th does not re-notify within 24 h; alarm 0 → never.
- **Test:** `test_perimeter_visit_gate.py::test_storm_tripwire_fires_once`, `::test_storm_tripwire_disabled_at_zero`.
- **Live:** not expected to fire; attribute `storm_tripwire_last` present on the diagnostic sensor.

---

## 6. Knobs

| Name | Default | Rung | Why | Kill switch |
|---|---|---|---|---|
| `PERIMETER_VISIT_GAP_S` | 900 | 1, module const | Suppresses security-adjacent alerts; changes should be reviewed. Value from §1 | `0` = no visit gate, byte-identical |
| `PERIMETER_VISIT_MAX_S` | 3600 | 1 | Bounds one visit; the 92-min 12-21 walk gives 2 alerts | `0` = no cap |
| `PERIMETER_VISIT_MIN_SEVERITY` | `"HIGH"` | 1 | Where alerts reach a phone immediately; producer-owned value, independent of routing | n/a (set to `"CRITICAL"` to scope visits to away/night only) |
| `PERIMETER_VISIT_STORM_ALARM` | 6 | 1 | Post-D1 expectation ≤ 2-3/h; 6 means the gate failed | `0` = off |
| exterior_person no-repeat (D3) | on | 1 | Operator ruling "one visit becomes one alert" | Removing the branch is a reviewed code change by design; tied to `PERIMETER_VISIT_GAP_S`: when `0`, D3 is skipped too (full today behavior) |
| `PERIMETER_ALERT_COOLDOWN_SECONDS` | 300 | 1 (existing) | Unchanged inner limit | n/a |
| Routing override (D5) | unset | 2, options flow (existing form) | Per-person | Clear the override |

No Number entities: these are not tuned day to day, and a live slider that silences security alerts is the wrong governance.

---

## 7. Non-goals
- Silent WhatsApp delivery (self-chat): **NM-WHATSAPP-SECOND-LINE-SENDER-1**.
- Frigate required zone on the Sonoff window camera: operator/homelab config.
- Face mislabels: FRIGATE-DOOR-FACE-TUNING-1.
- Naming the person in the alert: PERIMETER-ALERT-NAME-PERSON-1. Identity behavior unchanged.
- Registry lookup for `_camera_key_for_sensor`: REGISTRY-NOT-NAMES-1.
- Any re-page or "still there / now at X" message inside a visit. Parked; revival trigger: operator asks for in-visit updates.
- Vehicle and animal alerts; life-safety and intruder repeat cadence; the home repeat budget.
- Overrides widening past the global severity floor (parked, D5).
- Any DB schema change.

---

## 8. Tier classification
**Tier 2, reviewed under the 3-framing protocol (standing policy for regression-prone work) plus framing G.** Trigger: changes alert suppression and repeat behavior on a security-adjacent path, and the per-person router read used by every hazard (C-INV-1). No DB trigger (no schema, DAO or payload change; gate rows reuse the episode writer). Not Tier 3: suppression is confined to one hazard's emission site and one `_enter_alerting` branch keyed on that hazard; the security intruder path is structurally outside it; the visit gate has a byte-identical kill switch. The operator may elevate.

Build reviews: **A** local correctness (visit state machine, pending transfer, severity compare, router merge precedence, materialization key); **B** async/lifecycle/races (reservation ordering, D2 exit ownership, pending-slot failure transfer, `_enter_alerting` ordering vs the life-safety slot, restored REPEATING slot); **C** mutation (`ura-reviewer-mutation`: neuter the fold return, the reserve-before-await, the pending transfer, the break-through compare, the D3 hazard match, the router overlay; each must turn a named test red); **G** goal fidelity (one alert per visit, push + WhatsApp only, no silencing of an away intrusion).

Pre-deploy baseline: §1 probe output (267 alerts ≥ HIGH / 7 d, 29 race pairs, 194 repeats).
