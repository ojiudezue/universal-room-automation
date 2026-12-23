# Plan re-review: NM alerts cycle 1 (after the two plan reviews were folded in)

Plan: `PLANNING_nm_alerts_cycle1_noise_and_no_void.md` (rewritten 2026-12-23). Prior reviews:
`REVIEW_plan_nm_alerts_cycle1_completeness.md`, `REVIEW_plan_nm_alerts_cycle1_buildpredict.md`.
Code: `develop` HEAD `763cf9f94`. Read-only. Line numbers are `domain_coordinators/notification_manager.py` (NM)
unless another file is named. HVAC and presence STATE_OF_PLAY docs were not read: no HVAC or presence code is in scope.

**Verdict: FIX-THE-PLAN.** Prior findings: 17 FIXED, 6 PARTIAL, 0 NOT FIXED. New findings: 0 CRITICAL, 6 HIGH,
9 MEDIUM, 4 LOW. Each HIGH is a one-paragraph plan edit, so this is a short fix pass, not a rewrite.

---

## Job 1: prior findings

| Finding | Verdict | Evidence |
|---|---|---|
| Comp C1 (INV-LS false: bucket, silence, floors) | PARTIAL | D1.1 and D1.2 are correct (`Severity` is an `IntEnum`, `base.py:40`). D1.3 can't work as written (new H2). D1.1 also misses a third bucket site, the dry-run branch in `_gate_channels_for_notify` at :5784, which still computes `life_safety = severity == CRITICAL` (new M1) |
| Comp C2 (router early return, matrix key) | FIXED | D6.4 puts the filter first, before the `person_cfg is None` return at :5996-6003. The generation token goes into the key at :6112 |
| Comp H1 / Build C1 (effective pref, not stored pref) | FIXED | D2.2 and D2.3 key on `effective_pref`. The primary test is named |
| Comp H2 (V6 failed send) | FIXED | D2.4. `_send_companion` returns early under dry run (:2823-2825). The plan's "as `_send_whatsapp` already does" pins dry run to True (:2908-2910). There is a residual at the summary path (new M3) |
| Comp H3 / Build H1 (V1 options) | PARTIAL | The choice is made (keep the early return, move it, write explicitly). But moving it after dedup creates a repeated-row loop with latch-on-delivery callers (new H1) |
| Comp H4 (summary silent unless something is held) | FIXED | D2.6 |
| Comp H5 (backlog) | FIXED | D2.6 lookback. There is a small edge (new L4) |
| Comp M1 / Build H3 (reader enumeration) | PARTIAL | §4 is complete inside NM and `button.py`. `config_flow.py:9796/9811/9832` reads and writes `CONF_NM_PERSONS` and is not in the allowlist, so the package-wide grep test will fail or push the builder to rewrite the form (new M5) |
| Comp M2 (timer rebuild) | FIXED | D6.2 |
| Comp M3 (dry-run held rows) | PARTIAL | The new helper passes `dry_run`, but the existing fallback write at :2437-2441 still passes no `dry_run` (default 0, `database.py:4788`). The plan says that site shares the `queued` set. It does not say the site routes through the helper or passes `dry_run`, so dry-run digest-pref rows still leak into real summaries |
| Comp M4 (V4 widening) | FIXED | D2.5: widen by channel, never by severity, still bounded by `id <= max_id` (`database.py:4963-4968`) |
| Comp M5 (two writers, one event) | FIXED | One `queued` set per notify |
| Comp M6 (weekly digest nesting) | FIXED | Accepted in D2.8 |
| Build C2 (life-safety-only residents get summaries) | FIXED | `class_filter` label, INV-LS-ONLY-RESIDENT, no timer. The guard inside the helper must be a return, not an assert (new H3) |
| Build H2 (derived dict shape) | FIXED | D6.1 literal dict. `notify.mobile_app_<slug>` matches `service_name.split(".", 1)` (:2827) |
| Build H4 (home-awake quiet push) | FIXED | D3 + D4, with a goal-fidelity residual (new M7) and a Live criterion that won't discriminate (new M6) |
| Build M1 (never saved) | FIXED | D6.6 |
| Build M2 (half-saved) | FIXED | D6.3 |
| Build M3 (bucket / failure outcomes) | FIXED | INV-NO-VOID now treats a denied token or a failed send as a void |
| Build M4 (grouping criterion) | FIXED | D5 exact fixture (but see L2) |

---

## Job 2: new findings

### HIGH

**H1. Moving V1 after dedup makes latch-on-delivery callers write a held row every dedup window all night.**
Today V1 (:1845-1887) returns False *before* `_is_deduplicated` stamps the key (:1947), so a retry is free and writes
no row. `fire_stuck_signal` (`_stuck_signal_nm.py:236-254`) re-offers on every tick when `async_notify` returns
False ("the discharge"). `manager.py:1170` also reads `_delivered`. With D2.1 the sequence becomes:
1. Tick 1: dedup stamps, V1 writes a held row and returns False.
2. Later ticks: dedup returns False.
3. When the window expires (900 s at MEDIUM), V1 writes another held row.

Repro: a fresh install (the D6 population: derived owner, `delivery_pref=immediate`), Sleep, and a MEDIUM stuck signal.
That gives about 30 held rows per night for one event, which breaks INV-ONE-PER-EVENT. Madrone and Wigton don't show
it at MEDIUM, because their digest-pref person sets `any_digest_recipient` (:1865-1870) and V1 doesn't fire.
**Fix in plan:** when V1 holds at least one row, `async_notify` returns True (the alert was delivered to the summary).
Add `test_v1_hold_returns_true_stuck_signal_latches` with a two-tick fake clock across the dedup window.

**H2. D1.3's floor fallback is blocked by the channel gate and the severity floor, so it can never send.**
The per-person send guard is `_channel_gate.get(ch) and ch in _router_allowed` (:2288 and siblings).
`_gate_channels_for_notify` skips a channel the router excludes (:5772-5774) and then requires `_channel_qualifies`
(:5778). `_take_channel_once` also checks `_channel_qualifies` before the bucket (:5679). In D1.3's case (companion
floor CRITICAL, HIGH leak), `_channel_qualifies("companion", HIGH)` is False (:6332-6334), so the gate is False. Adding
companion to `_router_allowed` still sends nothing. The D1.1 bucket exemption doesn't help, because the floor check
comes first. **Fix in plan:** say the fallback send happens *outside* the `_channel_gate` guard. It calls `_send_<ch>`
directly with the recipient's handle, takes no token, and logs `route_reason=ls_floor_fallback`. The fallback must
also run when the router set is non-empty but every allowed channel's gate is False. The test must use the real
`_gate_channels_for_notify`, not a stub.

**H3. "Asserted inside it" on the life-safety path is the wrong failure mode.** D2 says the helper never runs for
life safety ≥ HIGH "(asserted inside it)", and lists `life_safety_only` recipients in the same sentence. V2 (:2217)
runs *before* the router, so a derived `life_safety_only` resident in quiet hours reaches V2 on every non-life-safety
HIGH. If the builder writes `assert`, an AssertionError escapes `async_notify` mid-loop, and every later recipient,
the owner included, gets nothing. Under `python -O` the assert disappears and the row is written. **Fix in plan:** the
guards are `if ...: log + return` (fail toward sending, never raise). V2 checks `_ls_only_ids` before calling the
helper. Add `test_ls_only_resident_quiet_hours_no_raise_owner_still_sent`.

**H4. D1.4's "(and no TTS/lights)" contradicts INV-LS-OWNER and the operator's 12-23 call.** INV-LS-OWNER fires when
no recipient gets a channel. D1.4 also requires that TTS and lights did not fire. Repro: saved `nm_persons=[]`, TTS
enabled, smoke CRITICAL while the owner is away. TTS speaks in an empty house, and the owner's phone gets nothing. The
operator said life safety "still goes to the owner". The D1 acceptance ("saved `nm_persons=[]`, smoke → owner's phone
gets it") doesn't pin TTS state, so a fixture with TTS off passes. **Fix in plan:** drop the TTS/lights clause. Add the
acceptance row "TTS enabled + empty list + smoke → owner's phone still gets it".

**H5. Recipients added by the owner fallback can't be re-paged and can't acknowledge.** INV-LS says a CRITICAL enters
the repeat engine. The repeat loop iterates the persons list only (:3827-3840), so an owner who isn't in it never gets
a repeat. Companion-action identity (:4404-4410) restricts acks to configured persons (`allowed=configured`), so the
owner's Acknowledge tap resolves to None. Smoke then repeats on TTS until someone acks it some other way. **Fix in
plan:** keep the fallback recipient in an in-memory `_ls_owner_fallback_ids` for the active episode. The repeat loop
and the companion ack allowlist both read it, and it clears on ack. Or state the limitation as an explicit INV-LS
exception and get the operator's ruling. Test: `test_owner_fallback_repeats_and_can_ack`.

**H6. D7b's CRITICAL-by-age escalation can't fire, because the existing per-day latch blocks it.**
`_maybe_fire_nm` latches on `f"{surface}:{alert_type}"` per day and stamps after the send
(`energy_write_verify.py:1845-1862`). D7b sends HIGH once when the window expires, then wants CRITICAL at
`WRITE_VERIFY_NM_CRITICAL_AFTER_S` for the same surface and alert_type. The latch suppresses that second call the same
day. The listed tests (`test_self_heal_loop_critical`) use a different alert_type, so they pass while the age
escalation is dead. **Fix in plan:** key the latch on `(surface, alert_type, severity)`, or give the escalation its own
alert_type (`persistent_mismatch`). Add `test_persistent_high_then_critical_same_day`.

### MEDIUM

**M1. D1.1 misses the third bucket life-safety site.** In the dry-run branch of `_gate_channels_for_notify`, :5784
still computes `life_safety = severity == CRITICAL and ...`. Dry run will log "bucket would block" for a HIGH leak
that the live path now exempts. That makes the dry-run observation disagree with production. Add the site to D1.1 and
to the mutation list ("four sites" becomes five).

**M2. V1 and V2 disagree about stored `delivery_pref=off` at HIGH.** HIGH and CRITICAL coerce every stored pref,
including `off`, to IMMEDIATE (:2194-2203). The `off` skip at :2202 is therefore dead at HIGH. D2.1 tells V1 to
exclude stored `off` from held writes. V2 keys on the effective pref, so a stored-`off` person who reaches V2 (for
example a security alert with an image) gets a held row. INV-NO-VOID calls stored `off` an explicit stop. Pick one
rule, effective pref (consistent with H1/C1), and state it at both sites.

**M3. V6 stops at the alert path, but the summary path has the same hole.** `_deliver_digest` treats companion,
pushover and iMessage as sent without checking (:6533-6545, :6562-6584). Only WhatsApp checks its result. A dead
companion service at 08:00 marks every held row `delivered=2`, and the alert disappears one step later than it did
before. D2.4 should make `_deliver_digest` count a send only on True, since the bool now exists.

**M4. D7b generator: the grid-status producer isn't named, and one case is undefined.** The runtime grid signal
already exists: `WriteVerifier._grid_outage_active(battery) -> Optional[bool]` (`energy_write_verify.py:2350`, used
by `energy.py:11195`). `energy_outage_ledger.py` and `OUTAGE_CALENDAR_GENERATOR_SUBSTR` (`energy_const.py:3348`) also
exist. The plan names neither (REUSE, cite them), so the builder may write a new grid reader. The ladder covers grid
up inside the window, grid down, and unknown. **Grid up outside the exercise window** is missing (an unscheduled run
with the grid up, or a stale grid reading). Give it a severity; HIGH is the conservative choice. The generator latch
is `_alerted_running` (`energy_circuits.py` ~:533-542), one per run, so the grade has to be decided once, at the
first `running` tick. Say whether the grid status is read at that tick or after a settle delay.

**M5. The package-wide accessor grep test needs `config_flow.py` in its allowlist.** The form step reads and writes
`CONF_NM_PERSONS` (`config_flow.py:9796, 9811, 9832`), and D6.5 adds a pre-fill there. The test as specified allows
"exactly one raw read plus the listed exception". List `config_flow.py` as a writer/pre-fill exception (and the
`const.py` comments, if the grep is textual).

**M6. D4's Live criterion won't discriminate at either house.** D4 says the audit `route_reason` is
`home_awake_quiet` "unless the caller passed one". The perimeter producer passes one whenever enrichment ran or failed
(`perimeter_alert.py:2083`, `:2139-2140`; vehicles `:3924`, `:3982`). So a correct build shows `enriched`, not
`home_awake_quiet`, and the Live check fails. A builder who overrides the caller's reason to pass the check destroys
the enrichment audit. Use a discriminating observation: the first-fire rows have `acknowledged=1` (quiet sets
`_row_ack=1`, :2118), there are no `[audit] repeat` rows, and the companion payload has no `critical` (in-suite). Or
add a separate audit flag.

**M7. Goal fidelity: is "one quiet push" one message?** Madrone's `exterior_person` CRITICAL override is companion +
WhatsApp. D4 keeps severity and routing, so home-awake at Madrone sends a quiet push *and* a WhatsApp text. The
operator said "one quiet push". Either cap D4 to the recipient's first push-capable channel (companion, then pushover),
or record in §9 that the operator accepts two quiet messages. Don't leave it implicit.

**M8. D7b's converge window is a new deferred timer in the energy coordinator, with no discharge or restart
specified.** A divergence detected and then restarted mid-window is silently dropped (no NM, and the latch isn't
stamped, but there is no re-detection unless the verifier re-raises). The plan also doesn't say how a flap
(converge, then diverge again) restarts the window. Marginal-benefit check: D3 alone collapses the 139 CRITICAL rows
to about 12 events × channels. The window saves roughly 12 HIGH pushes a month and adds a state × time seam to a
cost-and-safety coordinator. Recommend D7b ship the ladder only (alert_type → severity, CRITICAL for
stand-down/self-heal/persistent) unless D7a shows that more than half the events converge inside a window well under
the existing `DEFAULT_WRITE_VERIFY_WINDOW_S`. Park the timer with that revival trigger. If it is kept, specify the
discharge (fire at the window, persist pending across restart or re-evaluate at boot) per
`feedback_suppression_needs_discharge`.

**M9. The Repairs issue `nm_no_life_safety_recipient` has no clear condition, and D6's Live check uses an undefined
number.** Say when the issue is deleted: on an options save that yields a life-safety route, or when the next
life-safety alert routes normally. Otherwise it stays forever. Separately, D6 Live says `derive_misses` = "the
expected count" without the count. Write the number for each house (from the registry: phones per resident), or the
check can't fail.

### LOW

- **L1.** Under page-once, a non-life-safety CRITICAL's wall-panel lease is released only by TTL, because the ack
  paths that release leases (:4078, :4182) need an active slot. That is already true of today's delivered-only
  branch. Say so in D3.3.
- **L2.** D5 fixture: real stuck-signal rows carry `hazard_type='stuck_signal'` with `location=kind`
  (`const.py:7190-7191`, `_stuck_signal_nm.py:243-244`), not a room. Build the fixture from real row shapes.
- **L3.** D2.4: say whether a failed send is still appended to `channels_fired` (the activity log and
  `_emit_nm_dispatch_anomaly` at :2525 read it). It should not be.
- **L4.** D2.6: if an immediate-pref person has `delivered=0` rows older than the lookback and nothing newer, no
  summary is sent, nothing is marked, and `nm_held_not_summarised` fires on every check forever. Drain them by a
  separate bounded mark when the lookback read is empty.

---

## Operator-decision fidelity
- "1 operator by default, only life safety to others": met (D6.4, INV-LS-ONLY-RESIDENT), subject to H3.
- "Home and awake = one quiet push, no siren, no repeat": the mechanism is met (D4 quiet form + D3). "One" is open
  (M7), and the Live proof is broken (M6).
- "Only life safety repeats": met (D3). The owner-fallback repeat gap is H5.
- "Routine divergences that converge might not qualify for CRITICAL": met in intent. The escalation path is dead (H6),
  and the timer is over-built for its margin (M8).
- "Cars at night stay in the summary": met. V1/V2 hold them, and D4 excludes `home_night` and `sleep`.
- "Empty saved list: life safety still reaches the owner": contradicted by the TTS clause (H4) and incomplete for
  repeat and ack (H5).

## Summary counts
| | Count |
|---|---|
| Prior findings FIXED / PARTIAL / NOT FIXED | 17 / 6 / 0 |
| New CRITICAL | 0 |
| New HIGH | 6 (V1 retry rows, D1.3 gate-blocked, assert on LS path, owner fallback TTS clause, owner not in repeat/ack, D7b latch blocks escalation) |
| New MEDIUM | 9 |
| New LOW | 4 |

**FIX-THE-PLAN.** Fold in H1-H6 and M1-M9. A full third plan review isn't needed: one reviewer can confirm the six
HIGH edits against the cited lines.

## Verification of re-review fixes (2026-12-23)

Read-only check of plan §10 against the code at the cited lines. No plan or code edits.

| Item | Verdict | Evidence |
|---|---|---|
| H1 V1 retry rows | FIXED | D2.1 returns True when a row is held; `_stuck_signal_nm.py:245-251` latches unless `delivered is False`, so the re-offer loop ends |
| H2 floor fallback gate-blocked | FIXED | D1.3 calls `_send_<ch>` outside `_channel_gate` and `_channel_qualifies`, covers empty and all-gates-False sets, real-gate test named |
| H3 assert on LS path | FIXED | D2 helper guards are `if ...: debug; return False`, "no assert"; V2 pre-checks `_ls_only_ids` |
| H4 owner fallback TTS clause | FIXED | D1.4 trigger counts per-person channels only, "TTS and lights do not count"; TTS-enabled acceptance + test |
| H5 owner not in repeat/ack | FIXED | `_ls_owner_fallback_ids` unioned into the repeat loop (raw read at `notification_manager.py:3827`) and the ack allowlist (`:4404-4410`, `allowed=configured`); clears on ack and boot |
| H6 latch blocks escalation | FIXED | key is `f"{surface}:{alert_type}"` (`energy_write_verify.py:1845`); separate `persistent_mismatch` alert_type gets its own latch |
| PARTIAL C1 third bucket site | FIXED | D1.1 lists `:5784` dry-run branch; six-site drill |
| PARTIAL H3 (V1 options) | FIXED | via H1 |
| PARTIAL M1/M5 config_flow allowlist | FIXED | §4 allowlist names `config_flow.py:9796, 9811, 9832` (reads confirmed in 9790-9835) |
| PARTIAL M3 existing fallback dry_run | FIXED | D2 intro converts `:2425-2449` to call the helper, which writes the current `dry_run` |
| PARTIAL Build C2 helper guard | FIXED | as H3 |
| PARTIAL H2/M3 summary path | FIXED | D2.4 applies the True-only rule to `_deliver_digest`; failed flush marks nothing |

**New pieces vs INV-LS and double sends**

- Direct-send LS fallback: no INV-LS break. **One double-send gap:** D1.3 doesn't say the fallback send is appended to
  `fired_for_person` / counted as a per-person channel. If it isn't, D1.4's "no per-person channel for any recipient"
  stays true and the owner, when the owner is the R that got the floor fallback, gets a second send.
- Owner in repeat episode: no double send if the union is by person id (owner already in `persons()` appears once).
  Plan says "union", acceptable; a test assertion on one repeat per round would pin it.
- `persistent_mismatch`: latch per (surface, alert_type) per day, so at most one HIGH + one CRITICAL per surface/day. No double.
- `home_awake_quiet` above override: `NM_SECURITY_HAZARDS` = {exterior_person, exterior_vehicle} (`const.py:2852`),
  disjoint from the base LS set (`const.py:5254`). LOW: an operator-added *extra* LS hazard (union helper) naming one of
  those would be capped to one quiet push with no repeat. One clause fixes it: D4 gate also requires
  `not is_life_safety_hazard(...)`.

**Verdict: FIX-THE-PLAN**, two one-line edits, no re-review needed:
1. D1.3: the floor-fallback send appends to `fired_for_person`/`channels_fired` on True, so D1.4's owner trigger sees
   it. Add `test_floor_fallback_owner_not_double_sent`.
2. D4.1 (LOW): `_home_awake_security` also requires `not is_life_safety_hazard(self.hass, hazard_type)`.
