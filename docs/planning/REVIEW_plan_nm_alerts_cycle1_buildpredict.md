# Plan review, framing 2: adversarial build-prediction + goal fidelity

Plan: `docs/planning/PLANNING_nm_alerts_cycle1_noise_and_no_void.md` (develop, 2026-12-22). Read-only review.
Code read: `domain_coordinators/notification_manager.py` (V1 :1845-1887, gates :1890-1975, TTS gate :2125-2145,
V2 :2195-2252, fallback/audit :2420-2505, DND floor :5932-5965, `_get_person_cfg` :5815, `_route_branch_label`
:6079-6110, `_setup_digest_timers` :6341, `_fire_digest` :6425-6460, `_deliver_digest` :6509), `database.py:4911-4975`,
`button.py:110-118`. Live options read-only from `/config/.storage/core.config_entries` at both houses.
HVAC/presence docs not read: no HVAC or presence code is in scope for this review.

Verdict: **FIX THE PLAN BEFORE BUILD.** 2 CRITICAL, 4 HIGH, 4 MEDIUM, 2 LOW.

## Live config ground truth (read 2026-12-22)
- Madrone CM options: 31 `nm_*` keys, `nm_persons=[person.oji_udezue, delivery_pref=digest]`, companion/pushover/whatsapp/imessage enabled.
- Wigton CM options: 31 `nm_*` keys, `nm_persons=[person.oji, delivery_pref=digest]`, only companion enabled.
- Neither house has an IMMEDIATE-pref recipient.

## CRITICAL

**C1. The plan targets "IMMEDIATE-pref" recipients, but every live void is a DIGEST-pref recipient coerced to IMMEDIATE.**
`notification_manager.py:2195-2199` coerces `effective_pref = IMMEDIATE` for any HIGH/CRITICAL or security-image emit.
V2 (:2219-2223) tests `effective_pref`. Both houses have one digest-pref person, so the 17 Madrone / 21 Wigton voids are
digest-pref people at HIGH. The plan says "IMMEDIATE-pref" eight times (D1.1, D1.3, D1.5, acceptance, test names), and
D1 Verify specifies "an IMMEDIATE-pref person". A builder who keys on stored `delivery_pref` builds a no-op at both houses
and passes every listed in-suite test. Repro: Wigton, Sleep, HIGH `exterior_vehicle` with image, `person.oji` digest-pref.
The build passes `test_v2_dnd_immediate_writes_held_row` and the row is still voided.
Fix: say "effective_pref == IMMEDIATE (stored or coerced)" everywhere, and add `test_v2_digest_pref_coerced_high_held`
as the primary live-shape test. The Live criterion ("quiet_hours_suppressed count = 0") does discriminate, but only after
deploy.

**C2. D3 "life safety only" residents get a summary of every non-life-safety alert.** D3.4 makes the router return ∅
for these recipients and calls that "an explicit class filter". But `_route_branch_label` (:6079-6110) labels it from
stored overrides/matrix only, and a derived person has neither, so it returns `"legacy_fallback"`. D1.3 then holds
every IMMEDIATE + legacy_fallback + no-channel case for the summary, and D1.5 gives that person a morning timer. Result:
the residents the operator said get "only life safety" receive a daily digest of everything. That is the opposite of
the 12-22 decision. Repro: fresh install, owner + resident with phone; HIGH `lock_unverified`; the resident gets a held
row, and it appears in their 08:00 summary. The D3 acceptance "reaches the owner only" checks sends, not summary rows,
so it passes. Fix: a distinct branch label `class_filter` (or the filter applied before the held decision), excluded
from V3. Add acceptance: "resident has zero `delivered=0` fallback rows after a non-LS HIGH", plus no morning timer
for `life_safety_only` people.

## HIGH

**H1. V1 "delete the early return" is offered as the simplest form, and it is wrong as written.** V1 (:1845) runs
BEFORE the silence window (:1890), the perimeter silence window, and dedup (:1947). Option (b), "write the held row at
V1", bypasses dedup/cooldown/silence, so a chattering vehicle writes N rows. That breaks INV-ONE-PER-EVENT and
INV-NO-VOID's own exclusion of dedup and silence. Option (a), deleting it, is mostly safe for TTS/lights because
`_global_dnd_ok` (:2135) re-gates them. But the plan does not list the other things the early return guards: bucket
tokens in `_gate_channels_for_notify` (:5761 does skip DND-vetoed recipients), `_quiet_suppressions` (exported at
`sensor.py:9821`, which goes dead), and activity-log `notification_sent` entries (:2505) that would now fire for every
quiet-hours alert. Fix: pick option (a), state the order (V1 removed; per-person V2 decides after silence and dedup),
forbid option (b), and say what happens to `quiet_suppressions` (repoint it to count V2 holds, or retire it with a note).

**H2. The derived recipient dict shape is unspecified, and `_get_person_cfg` reads stored config directly.**
`_get_person_cfg` (:5815-5819) reads `self._config.get(CONF_NM_PERSONS)` and overlays `_NM_FORM_PERSON_KEYS`. It must go
through `_persons()` too, and the derived dict must carry the stored-shape keys the readers index: `CONF_NM_PERSON_ENTITY`,
the companion handle key used by `handle_keys[ch]` (:5757), `DELIVERY_PREF`, `DIGEST_MORNING`. If the builder carries the
phone service under a new key (e.g. `phone_service`), every derived send no-ops at `if not person_cfg.get(handle_keys[ch])`.
Fix: write out the derived dict literally in the plan. `life_safety_only` is an extra in-memory key; say where the router
reads it.

**H3. The reader enumeration misses `button.py:110-118`, and `hvac_override.py` does not read `CONF_NM_PERSONS`.**
`button.py:118` iterates `_cm_config.get(CONF_NM_PERSONS)` outside the coordinator, so it cannot call `self._persons()`.
The plan's example `hvac_override.py:880-907` has no `CONF_NM_PERSONS` hit (grep). Fix: list `button.py`, make the accessor
reachable from outside (a public `nm.persons()`), and widen the source-grep trip-wire test to the whole package, not just
notification_manager.py.

**H4 (goal fidelity). "Security while home and awake: one quiet push, no siren, no repeat" has no deliverable.** The plan
quotes it as binding and then delivers none of it: no-repeat for non-LS CRITICAL is Q4 (deferred), and the push level is
untouched. Companion CRITICAL sends `"critical": 1, "volume": 1.0` (:2850), which is not quiet. D3's fresh-install owner
gets a critical-sound push and repeats for an exterior_person CRITICAL while awake at home. The operator would expect
"defaults that match what I said" in the cycle titled out-of-box defaults. Fix: either (a) add the one gate at
`_enter_alerting` (Q4) plus a home+awake security push at the normal sound, as D5, or (b) state the deferral as an
explicit operator decision in Non-goals, with the card, instead of a quoted "binding" decision the cycle does not honour.
Silent deferral is the drift `ura-arc` rule 'no silent deferral' exists for.

## MEDIUM

**M1. D3 "never saved" detection: a click-through save is indistinguishable from an explicit off.** The pre-cycle form
writes every `*_ENABLED` with `default=False` (`config_flow.py:9706-9780`). Both live houses carry all 31 keys, so both
are correctly "stored". But any house that opened and saved the NM step before this ships (or saves another CM step
that round-trips NM keys) has `nm_companion_enabled=False` stored, and INV-EXPLICIT locks it off forever. That is the
mere-mortal case the cycle is for. The reverse (stored read as unsaved) cannot happen. The builder must also confirm
whether *other* CM options steps write NM keys. Not verified by the plan, and I did not walk every step. Fix: state the
limit in the plan and the README; consider a one-time "derived suggestion" attribute when stored channels are all False
and persons is empty.

**M2. Partial stored state mixes sources.** `CONF_NM_PERSONS` absent but `nm_companion_enabled` stored (or the reverse)
gives derived persons with stored channels. The plan derives per key and does not say whether that is intended. Add a
test for each half-state.

**M3. V3 treats rate-limit (bucket) and send-failure as held, but INV-NO-VOID calls bucket a duplicate gate.** At :2482
"no channel fired" covers router-empty, bucket-denied, handle-missing and send-exception. D1.3 holds all of them for
legacy_fallback. Either bucket-denied rows are held (then fix the invariant text) or they are not (then V3 must tell them
apart). Also say the audit outcome: through `_queue_summary_row` setting `_digest_queued`, the audit row reads
`digest_queued`, not `held_for_summary`. Name which one the live query counts.

**M4. D2 Verify does not discriminate.** "≤ 1,174 lines" passes with grouping by `(title, location)`, which is the
measured key, while the spec says `(hazard_type or title family, location)`. "Title family" is undefined. Also D2
groups across days in one flush, but the measured key was per day. Fix: define the key exactly, and assert a fixture's
exact line count.

## LOW
- **L1.** `NM_HOLD_FOR_SUMMARY_ENABLED=False` is said to turn off "V4/V5 widenings also". Say whether it restores the V1
  early return under option (a). Otherwise the kill switch is not pre-cycle.
- **L2.** V4 widening: `get_pending_digest` would return HIGH `digest` rows written by the NM-NO-CHANNEL-FIRED-1 fallback
  path before deploy (`delivered=0`, never read). The first post-deploy summary will carry a backlog. That is harmless
  but should be predicted in the Live criterion so it is not read as a bug.

## Restart / ordering (question C)
- Derived recipients are recomputed "on options refresh and registry change (debounced)". `_setup_digest_timers` runs at
  setup. If the derivation awaits `hass.auth.async_get_owner()` and mobile_app entries load after URA (mobile_app is not in
  URA's dependencies as far as this review checked), the first derivation at boot can be empty. Then no timers are set
  and the INFO log says "no recipients". Specify: derive after `EVENT_HOMEASSISTANT_STARTED`, and re-arm the timers on
  every re-derive (the debounced listener must cancel and re-create the timers, not only swap the list).
- The stored-vs-derived check is key presence in `entry.options`. At both live houses every key is present, so they read
  as stored. No misread is possible there (see M1 for the reverse risk on other installs).

## Summary counts
| Severity | Count |
|---|---|
| CRITICAL | 2 (C1 digest-pref coercion, C2 LS-only residents summarised) |
| HIGH | 4 (V1 option ambiguity, derived dict shape, reader enumeration, goal gap on quiet push/no repeat) |
| MEDIUM | 4 |
| LOW | 2 |

D4 (config instead of code) meets the goal for Madrone: it is the operator's own 12-22 override shape, and the parked cap
is correctly priced. It does nothing for the "quiet push, no repeat" half, which is H4.
