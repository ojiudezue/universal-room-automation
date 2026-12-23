# Plan review: NM multi-alarm repeat, stop-on-clear amendment (§1A, §2 exit 4, §7A, D0b, D7)

Tier 3 plan review, framing D (try to break it). Read-only, 2026-12-23. Code: develop @ dcc26f498.
Plan: `docs/planning/PLANNING_nm_multi_alarm_repeat.md`.

**Verdict: FIX.** The structure is sound: per-key verdict, cutoff-scoped ack, `unknown` never exits, the post-ACK
path is unchanged, and the relapse sits outside every dedup window. Two HIGHs and several MEDIUMs need plan edits
before build. None of them makes the alarm stop while a hazard is live, except H1 if the builder misses the ROC
stamp site. Most of the rest make the feature latch forever (fail-safe but silent) or re-send the all-clear.

## Ground truth used

- Binary `water_leak` is raised at **HIGH**, not CRITICAL: `safety.py:1870-1873`. A binary leak only becomes CRITICAL
  as **FLOODING** (`safety.py:1879-1887`, 1918-1953).
- The ROC humidity-rise hazard is `WATER_LEAK` (`safety.py:675-679`, 870), with a z-score severity that can be
  CRITICAL (`safety.py:766`). Its raise happens in the intent/evaluate path (`safety.py:1789-1824`), **not** in the
  state listener at `safety.py:1584`.
- Live Madrone `notification_log`: `water_leak` rows are HIGH only (14 rows, 11-28 to 12-19). There are no CRITICAL
  smoke, CO or flooding rows in retention.
- Discovery is config-first (room `CONF_WATER_LEAK_SENSOR`, CM global lists). The location of a global sensor comes
  from the registry area (entity, then device) mapped to a URA room. If that fails it falls back to
  `_location_from_entity_id`, which guesses from the name (`safety.py:1482-1564`, pre-existing). Discovery runs
  inside `try/except` marked "non-fatal" (`safety.py:1270-1290`).
- The listener returns early on unavailable/unknown (`safety.py:1592-1600`).
- `acknowledge_matching_notifications` swallows exceptions and returns `None` (`database.py:5134-5163`). Timestamps
  are `utcnow().isoformat()` at microsecond resolution (`database.py:4826`, 5155).
- CRITICAL dedup is 60 s (`safety.py:933-938`). `HAZARD_MIN_HOLD_S` is 300 (`safety.py:270`). The rearm types are
  smoke, CO and water_leak; flooding is not one of them (`safety.py:280-282`), but flooding pops at once when no leak
  sensor is wet (`safety.py:1854-1859`), so its relapse is `is_new`.
- **Wigton:** URA is live there. The DB has rows through 2026-12-23 (exterior_person, overheat from Safety,
  hvac_override), and there are 22 URA config entries. The CM has no smoke or leak sensors configured; only
  `nm_cooldown_*` keys are set. The plan's §7A/D0b line "Wigton: URA disabled" is **wrong**.

## Findings (ranked)

### H1 (HIGH): the `water_leak` "binary provenance" clear path is unreachable, and its guard is wired to the wrong site
A CRITICAL `water_leak` row can only come from ROC (binary leak is HIGH). So rule 6's "binary provenance" clear never
applies to a real LS alarm. B-HIGH-1 is then held off only by the "ROC raised this boot" record. §4 places that record
in the state listener (`S:1584`), but the ROC raise happens in the evaluate path (`S:1789-1824`). If a builder follows
§4, a ROC CRITICAL `water_leak:Laundry` in a room with a dry binary leak sensor clears 300 s later while humidity is
still rising. B-HIGH-1 is then back.
Repro: Laundry has a humidity sensor and a binary leak sensor (off). Humidity rises at z ≥ the CRITICAL band, the ROC
`water_leak:Laundry:roc` is CRITICAL and NM pages. The ROC record sits in the listener and never fires. The binary
sensor has been off ≥ 300 s, so the verdict is `cleared` and the alarm stops while the leak goes on.
Rule 6 also needs "K's unacked rows' first_ts", but the signature `ls_clear_verdict(hazard_type, location)` is sync
with no DB access and no row data. The builder must either add a parameter or a DB read; the plan specifies neither.
**Edit:** make `water_leak` **never clearable** (it moves to the latch list in rule 3) and delete rule 6. Clearable
leak alarms are `flooding` only. This removes the ROC stamp and the `first_ts` problem, and loses nothing measured,
since no CRITICAL binary `water_leak` row can exist. Add test `test_water_leak_critical_never_clears` (ROC
CRITICAL, dry binary sensor in the same room, hold elapsed: verdict `unknown`).

### H2 (HIGH): an alarm that clears through `unavailable` is never stamped, so it repeats forever and the trip-wire stays silent
The stamp rule is "hazard→clear stamps; →unavailable deletes". An `unavailable→off` transition is not a hazard→clear
transition. The seed covers only sensors that read clear at setup. Two common paths are left with no stamp:
(a) After a restart, Zigbee/ZHA entities are `unavailable` when Safety sets up (no seed), then turn `off`.
(b) A sensor clears, blips `unavailable` (stamp deleted), then comes back `off`.
In both, every contributor reads clear but has no stamp. Rule 7 then returns `"active"` ("clear but not yet held")
for good. That is not reason 4/5, so `nm.ls_clear_unknown_persistent` never fires. The result is a silent
latch-until-ack that looks like a working feature.
**Edit:** stamp `now` on **any** transition into the clear side from a non-clear prior (hazard, unavailable/unknown,
`old_state is None`, or no existing stamp), and delete the stamp on any move off the clear side. In rule 7, a clear
contributor with no stamp is a defect: return `"unknown"` with a reason code the trip-wire counts, not `"active"`.
State that the delete must sit **before** the early return at `S:1592-1600`. Tests: `test_unavailable_then_off_stamps`
and `test_boot_unavailable_then_off_clears_after_hold`.

### M1 (MEDIUM): a failed clear ack causes repeated "All clear" messages and audit rows every round
`acknowledge_matching_notifications` returns `None` both on success and on error. If the UPDATE fails (for example
a locked DB, which has happened before: see the write-flood incident memo), NM writes the `ls_cleared` audit row,
sends "All clear" and drops K. The next round re-derives K (rows still unacked), gets `cleared` again, and sends a
second "All clear". For the slot key, the §7 step 5 re-derive promotes the same key again. That loops at the key's
cadence.
**Edit:** the cutoff variant returns `bool` (or a rowcount; `None` on error). On failure the key counts as **live**
for this round: no audit row, no all-clear, no drop, and a WARNING log. Test: DAO raises, so there is no all-clear
and the key stays in the repeat set.

### M2 (MEDIUM): partial discovery can set readiness, so a subset of contributors stands in for "all"
Discovery is wrapped in non-fatal `try/except` (`S:1270-1290`). If `_discover_sensors` throws partway, a room's
second smoke detector may go undiscovered. With `_ls_clear_ready` set "at the end of async_setup", C becomes a
subset of the real contributors. Repro: Kitchen detectors A and B are both ON before the restart. Discovery raises
after A. A turns off and holds 300 s, so the verdict is `cleared`, while B is still ON but was never discovered.
**Edit:** set `_ls_clear_ready` only when `_build_room_mappings`, `_discover_sensors` and `_subscribe_to_sensors`
all complete without an exception, and log the reason when they do not. Test: discovery raises, so the verdict is
`unknown`.

### M3 (MEDIUM): D0b and the fire check rest on the false "Wigton disabled" claim
The verdict **does** have a consumer at Wigton (NM and Safety are live). Wigton has no smoke or leak sensors
configured, so every LS key there resolves to C empty, which means `unknown` and a per-key
`ls_clear_unknown_persistent` trip-wire. Today that matters only through operator extras and `freeze_risk`, both of
which latch anyway.
**Edit:** strike "URA disabled" in §7A and D0b. D0b reads the Safety-discovered LS contributor inventory at **both**
houses (Wigton: zero) and confirms that the trip-wire's per-key-set renotify will not page Wigton for a structurally
latched class. Exclude never-clearable classes (rule 3) from the trip-wire's reason 4/5, so it does not fire on
intended latches. A trip-wire that fires on design intent would itself become noise.

### M4 (MEDIUM): one dead leak sensor anywhere in the house latches every flooding alarm
Rule 4 makes every binary leak sensor in the house a contributor to flooding. One dead garage leak sensor then turns
every flooding alarm into `unknown` (latch plus trip-wire). This fails safe and matches the dead-sensor doctrine,
but it means one bad battery disables the feature for the most common LS class.
**Edit:** keep the house-wide set for the multi-sensor (joined-location) key. For the sustained single-room key
(the location is one room, `S:1939-1953`), use that room's sensors. Spell out how to tell the two apart: a location
containing `", "` means the joined form (sorted join, `S:1923`). Test both.

### L1 (LOW): `_ls_paged_this_boot[key]` is never pruned, so the all-clear can reach people from an earlier episode
Q2 ack is global, so no recipient who acked an episode will get its all-clear. Without pruning, though, an earlier
episode's recipients carry over. Repro: key K is paged to {A, B}; B acks; routing changes so a relapse of K pages
{A}; K then clears and the all-clear goes to A and B.
**Edit:** pop the key on every exit (ack, clear, stale sweep). The entry is the recipient set of the current
episode.

### L2 (LOW): the CO "clear line" is underspecified
Rule 5 says "above Safety's clear line" but does not say which band's threshold minus `CO_CLEAR_OFFSET_PPM`
(`S:1974`) applies. Pin it to the lowest band at which Safety raises CO, minus the offset, and read it from the
same constant (no copy). Test at threshold−offset ±1.

### L3 (LOW): the cutoff assumes a monotonic wall clock
`timestamp <= cutoff` uses `utcnow()` strings at microsecond resolution, so a relapse row in the same second is
fine in practice. An NTP step backwards between the cutoff and the relapse insert would ack the relapse. Accept
this, and note it in §7A races.

## Prior-HIGH constraint check (§1A against code)

| ID | Holds? | Evidence / gap |
|---|---|---|
| F2 | Yes | Verdict per round, slot plus derived (§7A consumer) |
| R1 | Yes | Hold ≥300 s > CRITICAL dedup 60 s (`S:935`). Relapse is `is_new` through the pop, or the rearm (`S:2491-2496`) for smoke/CO/leak. Flooding pops at once (`S:1859`), so it is `is_new` |
| R2 | Yes | Rules 1-3 return `unknown` |
| N1 | Partly | Verdict reads live states, but readiness can be set after a partial discovery (M2), and no-stamp-but-clear reads `active` (H2) |
| N1c | Yes | Teardown's first statement |
| N2 | Yes | Per-key verdict and cutoff ack scoped by location |
| N3/S2 | Yes | D7 observables are real |
| B-HIGH-1 | **No as written** | H1: the ROC record is placed in the listener, but ROC raises in the evaluate path; the rule-6 `first_ts` input is missing |
| HIGH-1 (rev3) | Yes | Raise, `is_new` and rearm are untouched |
| F1 | Yes | `is_hazard_active` and post-ACK unchanged |
| Dead-sensor | Yes | Rule 5, but see H2 for recovery from dead |

## Probes requested in the brief

- **Mapping is registry-based?** Partly. Room sensors come from URA config keys. Global sensors map through the
  entity/device area to a URA room, with a pre-existing name-guess fallback (`S:1512-1514, 1548-1564`). The verdict
  reuses `_sensor_locations`, the same map that produced the row's location, so the two agree. The fallback is the
  one name guess left; flag it under REGISTRY-NOT-NAMES-1, not this cycle.
- **Multi-sensor room / one clear, one dead:** all must be clear, and dead means `unknown`. Correct.
- **Sensor shared by rooms:** `seen_entity_ids` gives first-room-wins (`S:1407-1427`), so the row and the verdict
  agree.
- **Cutoff vs a same-second row:** fine at µs resolution (L3).
- **Quiet hours:** LS bypasses DND (`NM:6603-6604`). The all-clear bypass is Q6 and is open. The kill switch is
  guarded.
- **Restart:** fine for detectors ON at boot. Broken for unavailable-at-boot then off (H2).
- **STOP_ON_CLEAR True + MULTI False:** no verdict calls, slot-only behaves as today. Correct. Add a test that
  asserts zero `ls_clear_verdict` calls under that combination.
- **flooding / water_leak / ROC:** H1 (`water_leak` should latch), M4 (flooding contributor scoping).

## Must-fix before build
H1, H2 (plan edits above). Fix M1-M4 in the same plan pass; the LOWs are one-line edits.
