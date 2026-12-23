# Plan review: NM alerts cycle 1, framing 1 (completeness)

Plan: `PLANNING_nm_alerts_cycle1_noise_and_no_void.md`. Code: `develop` working tree, 2026-12-22.
Framing: re-enumerate every surface independently. All line numbers are `domain_coordinators/notification_manager.py`
(NM) unless they name another file. HVAC/presence STATE_OF_PLAY docs not read: no HVAC or presence code is in scope.

Verdict: **FIX THE PLAN BEFORE BUILD.** 2 CRITICAL, 5 HIGH, 6 MEDIUM, 3 LOW.

---

## CRITICAL

**C1. INV-LS is false on pre-existing paths. As written, framing D will break it on day one.**
INV-LS says "under any stored or derived configuration, a severity ≥ HIGH life-safety alert reaches at least one
channel of every recipient". These are three reachable counterexamples, none in the diff:
- Token bucket: `_take_channel_once` :5663 and `_channel_ready` :5627 exempt life safety only when `severity ==
  CRITICAL`. A HIGH `water_leak` (or an extra life-safety hazard at HIGH) during a burst that empties the companion
  bucket is dropped (`_enqueue_overflow`). Repro: 10 MEDIUM/HIGH alerts in a minute, then a HIGH leak.
- Silence (C4b) :1890-1896 suppresses every non-CRITICAL alert, life-safety HIGH included. The perimeter safeword gate
  :1925 exempts life safety. C4b does not.
- Stored floors and overrides: the legacy router :6007-6012 applies `_channel_qualifies` floors to life safety. A
  stored companion floor of CRITICAL means a HIGH leak reaches nobody. A stored all-false hazard override for a
  life-safety hazard returns ∅ :6043-6048. Only mutes are cleared for life safety (:6015).
**Fix in plan:** either restate INV-LS with its real scope (CRITICAL only, or "absent an explicit stored floor,
override, or silence") and list the exceptions, or add the bucket and C4b fixes as D1 items. Silently accepting a
falsifiable invariant guarantees a framing D DO-NOT-SHIP.

**C2. D3's `life_safety_only` filter can be bypassed by the router's early return, and the materialized-matrix cache
ignores derived values.**
- `_route_for_recipient` returns `legacy` straight away when `_get_person_cfg(recipient_id)` is None (:6013). Before the
  filter can apply, `_get_person_cfg` :5819 must resolve derived persons. If the filter is coded after the existing
  early returns, any miss yields the full legacy set. Repro: a derived resident, HIGH `lock_unverified`, and a
  `_get_person_cfg` that misses (derived list rebuilt and the id changed). The resident gets a companion push, which
  breaks the operator rule "only life safety goes to others". The plan must say: **the class filter is the first
  statement of `_route_for_recipient`, before the materialized/legacy computation**. Test: a derived resident with
  `_get_person_cfg` forced to None still gets ∅ for a non-life-safety hazard.
- `_legacy_matrix_key` :6108-6146 hashes the raw `self._config` enabled keys and the raw persons ids.
  `_migrate_legacy_severity_to_matrix` :6162-6205 reads the raw persons :6176, and the router prefers
  `_materialized_matrix` :5996. A derived companion enable or a derived recipient change (registry/phone change) does
  not change the key, so routing keeps the stale matrix until an options save. Repro: fresh install, owner installs the
  phone app after setup, derivation recomputes, the key is unchanged, and the materialized matrix still says companion
  False. Smoke reaches only TTS/lights. The plan lists `:6121` as a channel reader but not :6129/:6176 as persons
  readers, and it does not require a derivation-generation token in the key.

## HIGH

**H1. V2 and V3 are scoped to "IMMEDIATE-pref", but the voids are keyed on `effective_pref`.** HIGH/CRITICAL coerce
every person to IMMEDIATE (:2194-2199). The V2 DND skip :2217-2252 therefore fires for digest-pref people at HIGH.
Those are exactly Madrone's 7 HIGH voids, and Madrone is digest-pref. The existing fallback :2425-2449 requires
`effective_pref == DIGEST`, so a digest-pref person's HIGH with no channel (V3) is also void. D1 items 1 and 3 must key
on `effective_pref == IMMEDIATE` (any stored pref), or the Madrone voids survive the cycle. As written, item 3's Live
query ("quiet_hours_suppressed count = 0 at both houses") would pass at Wigton and could fail at Madrone, or the other
way round if the builder reads "IMMEDIATE-pref" literally.

**H2. V6 (new): transport failure counts as "fired" or as void.** `_send_companion` :2797-2878 swallows exceptions and
returns None. The loop appends `companion` to `fired_for_person` unconditionally (:2323-2324), and the same is true for
pushover and imessage. A dead companion service gives `bucket_outcome=accepted`, `delivered=1`, and nothing arrives.
WhatsApp is the reverse: `_wa_ok=False` gives `NM_DELIVERED_FAILED` and, if it was the only channel,
`no_channel_fired`. That is a void outside D1's held path whenever the branch is `hazard_override` (Madrone's 12-22
exterior_person override is companion+WhatsApp). INV-NO-VOID's "a channel fired" means a call was attempted, not that it
was delivered. The plan should either name V6 and decide (hold on send failure / count as failed), or narrow INV-NO-VOID
to "a send was attempted".

**H3. V1 deletion ("simplest correct form") has at least six side effects the plan does not name.** V1 :1845-1887 sits
*before* the silence check, dedup, boot-settle, TTS/lights and the trailer. Removing it means quiet-hours alerts:
(a) stamp the dedup cache :1947, so the same alert after quiet hours ends, inside the dedup window, is suppressed and
only appears in the summary; (b) burn TTS and lights tokens, because `_tts_gate`/`_lights_gate` call `_channel_ready`
:2140-2157 before `_global_dnd_ok` is applied, which can starve a later non-life-safety CRITICAL TTS; (c) write an
`activity_logger` "notification_sent … via none" entry :2512; (d) overwrite `_last_notification` and increment
`_notifications_today_count`/by-severity :2540-2552 (dashboard display); (e) run `_maybe_fire_no_route_tripwire`;
(f) run `_gate_channels_for_notify`, which recomputes quiet hours per person and channel. **Recommend the plan pick the
explicit-write form** (keep the early return, write held rows for each recipient whose V2 would hold), not leave a
choice to the builder. Offering two options where one is clearly right is itself a plan-review finding.

**H4. V5 is not byte-identical for IMMEDIATE-pref people: the optimizer, music and room-rules sections bypass the
heartbeat skip.** `_fire_digest` :6417-6420 treats `pending or opt_section` as non-heartbeat. A non-empty
`_build_optimizer_digest_section()` sends a daily summary with nothing held, and the music-following and room-rules
lines are always appended (:6467-6472). Every newly timed IMMEDIATE-pref person (all of Wigton's) would get a new daily
message. The plan's claim "byte-identical when nothing is held" holds only if `_fire_digest` for a V5-only recipient
sends **only when held rows exist**, with no optimizer, music or room-rules sections. State that precisely and test it.

**H5. V5 backlog dump.** `get_pending_digest` reads every historic `delivered=0` row for the person, with no time
bound. IMMEDIATE-pref persons have never been flushed, so any old `delivered=0` LOW/MEDIUM rows will appear in the first
morning summary after deploy. Known writers: the "Repeats stopped" rows :3608-3624, written for **every** person
regardless of pref, and any pre-NM-NO-CHANNEL-FIRED-1 rows. The plan needs a pre-deploy probe (count `delivered=0`,
`message!='[audit]'` rows per IMMEDIATE-pref person at both houses) and a decision: mark the backlog `delivered=2` at
migration, or bound the first read by the deploy time.

## MEDIUM

**M1. Persons-reader enumeration is incomplete.** The plan lists 15 sites. The full set is 20. Missed:
- :6129 `_legacy_matrix_key` persons ids (see C2). Behaviour changes under D3: yes.
- :6176 `_migrate_legacy_severity_to_matrix`. Changes: yes. This is the router's source of truth.
- :6908 test-notification service. Changes: yes (the test reaches derived persons).
- :5860 `async_mute_person_channel` validation via `_get_person_cfg`. Changes: yes (mute works for derived persons
  only if the accessor is used).
- `button.py:110-135` builds a mute button per stored person from `entry.data/options` directly. **Outside NM.** Under
  D3 a derived recipient gets no mute button. That is display/control and LOW risk, but it is the kind of repo-wide
  reader §4 says to record.
Trust-decision readers whose behaviour D3 changes on a fresh install. The plan should rule on each:
- :3995-4007 `_operator_person_entities` = `persons[0]`. This grants security-ack authority (:3990) and interior
  describe access (:5410). The derived list **must put the owner first**, and the plan does not say so. The "first
  admin with a person" fallback would hand security-ack authority to a non-owner admin.
- :4406 companion-action identity (`allowed=configured`) and :5475 `_send_reply`. Derived residents become
  able to ack via companion actions, including acking a life-safety CRITICAL and stopping its repeat for everyone
  (`async_acknowledge`). That may be intended, but it is a trust change and should be stated.
- :5405 describe-access `residents` list. Derived residents gain interior-describe eligibility.
- :1622 security-ack fallback WARNING names `persons[0]`.
- :4561/:4570/:4579 inbound matchers. Derived persons have no phone, key or handle, so these are inert. Record them as
  "not changed".
Outside NM, `hvac_override.py:880-907` matches `person.*` by `user_id` and does not read `CONF_NM_PERSONS`. Not a
recipient reader.

**M2. Digest timers capture `person_cfg` at setup** (`partial(self._fire_digest, person_id, person_cfg)` :6359). D3
says "recomputed on options refresh and on registry change (debounced)". The timers must be torn down and rebuilt on
that recompute, or `_deliver_digest` sends to a stale companion service. The plan does not mention timer rebuild.

**M3. Held rows written during dry run leak into a real summary.** `log_notification(..., NM_DIGEST_FALLBACK_CHANNEL,
0)` has no `dry_run` argument (:2437-2441), and `get_pending_digest` does not filter `dry_run`. Today that is a
pre-existing quirk of one fallback. D1 multiplies the write sites (V1, V2, V3). Require held rows to carry
`dry_run=1` in dry run, and have the widened V4 reader exclude `dry_run=1`.

**M4. The V4 widening's safety argument is incomplete.** "No other HIGH row can match, because real HIGH sends are
`delivered=1`" is true for `channel='digest'`. It needs one more clause: the "Repeats stopped" writer :3623 also uses
`NM_DIGEST_FALLBACK_CHANNEL` (MEDIUM, already read). Also state that `mark_digest_delivered`'s widened UPDATE keeps
`message != '[audit]'`-agnostic draining bounded by `id <= max_id`. Today it is restricted to LOW/MEDIUM, so HIGH
`[audit]` rows were never drained. Widening by `channel='digest'` only, not by severity, keeps HIGH audit rows (channel
NULL or a fired list) out. Write that down so the builder does not widen by severity instead.

**M5. Two digest-row writers on the same notify are not covered by "reuse the existing local".** `_digest_queued`
resets per recipient at :2273 and is set by the per-channel digest writes :2296-2394 and the fallback :2442. The V1
explicit write (if kept per H3) happens *before* the loop, outside that local's scope. The helper's dedup flag must be
per (notify, recipient) and visible to both the pre-loop V1 write and the in-loop V2/V3 writes, or a recipient that V1
holds and the loop then processes writes two rows. This breaks INV-ONE-PER-EVENT. (It only arises if V1 is kept and the
loop is still entered, e.g. the security-image escape at :1880.)

**M6. Regime weekly digest.** `_send_regime_weekly_digest` :8074-8106 calls `async_notify`. If that call is LOW/MEDIUM
with no channel for an IMMEDIATE-pref person, D1 item 3 now holds it into the next morning summary, so a weekly digest
gets nested inside a daily summary. That is harmless but a behaviour change. It is reachable only if the regime select
is `weekly_digest`. Name it in the producer table, or exclude `coordinator_id` regime from held rows.

## LOW

**L1.** D1's held rows change `no_channel_fired` counts. The trip-wire input (`_no_route_times.append` :6282) and
`count_no_route_since` both drop for held V3 cases. The plan says the summary line is unchanged, but its *count* will
fall. Note it, so a lower `nm_no_route` rate is not read as a regression signal.
**L2.** The `_is_deduplicated` gate :1947 runs before the life-safety computation, so a second smoke page within the
dedup window is deduped. That is pre-existing and intended (the repeat engine owns re-pages). List it among INV-LS's
explicit exceptions alongside C1.
**L3.** `_quiet_suppressions` remains in-memory only. If V1 is kept (H3), the held audit row closes the measurement gap
the plan names in §1.3. Make the V1 explicit write emit the same `held_for_summary` audit row as V2.

---

## Q3/Q5 checks

**Life-safety CRITICAL walk (INV-LS, CRITICAL only).**
- `enabled`/kill switch :1788-1794: explicit stop, accepted.
- V1: `_recipient_bypasses_dnd(None)` returns True for HIGH+ life safety :5951, so it passes.
- Silence: CRITICAL is exempt.
- Perimeter silence: exempt.
- Dedup: applies (L2).
- Boot-settle: exempt.
- TTS/lights: `_global_dnd_ok` is true. The bucket is exempt for CRITICAL life safety.
- Per-person V2: bypass first, so it passes.
- Router: mute cleared, but a stored override or floor can return ∅ (C1).
- `_gate_channels_for_notify`: exempt from the bucket at CRITICAL.
- `_enter_alerting` :2593 is gated `not quiet`. Only `perimeter_alert.py:6703` passes `quiet=True`, and that is not
  life safety.
- Repeat loop :3827-3840: same bypass, routed through the router.
After D1's reorder, CRITICAL holds **provided** the held branch sits inside the existing `not _dnd_bypass` condition and
V1's write is gated `not is_life_safety_hazard`. At HIGH it does not hold today (C1: bucket, C4b).

**Parked-plan triggers fired by this cycle.**
- `PLANNING_perimeter_alert_storm_and_routing.md:205` parked "overrides widen past the floor" with trigger "a second
  recipient makes the matrix workaround unworkable". D3 adds second recipients only on fresh installs with no stored
  overrides, so it does not fire. D4's Madrone override (companion+WhatsApp at CRITICAL) is within the stored floors.
- The plan's own D4 park trigger is coherent.
- No parked NM kanban card has a trigger this cycle fires. NM-MULTI-ALERT-TRACKING-1, NM-RECOVERY-AGEBOUND-1 and
  NM-DIGEST-MARK-RACE-1 are done. D1 must not regress NM-DIGEST-MARK-RACE-1's high-water-mark invariant (the plan
  keeps it).

## Operator-decision fidelity
- "1 operator gets alerts by default. Only life safety goes to others by default": met by D3 only if C2 (filter first)
  and M1 (owner first) are fixed.
- "Security while home and awake = one quiet push, no siren, no repeat": the plan relies on v5.109.13 and D0 and adds
  nothing. Acceptable, but D0 verifies only the *away* visit shape. There is no D0 query for the home-awake quiet push
  (`quiet=True` → `_row_ack=1`, no `_enter_alerting`). Add one row to D0.
- Registry-not-names: the D3 phone resolution uses `slugify("mobile_app_" + device_name)` plus `has_service`. That
  derives a *service name*, which is HA's own naming rule, verified by existence, so it is acceptable. Require a
  logged and counted miss when `has_service` is false, per the rule's fallback clause.
