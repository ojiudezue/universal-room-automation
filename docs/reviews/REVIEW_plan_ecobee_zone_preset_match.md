# Plan review: PLANNING_ecobee_zone_preset_match.md (WIGTON-ECOBEE-ZONE-PRESET-MATCH-1)

Reviewer: ura-reviewer (adversarial plan review, Tier 2-DB, completeness + build-prediction + framing G). Read-only.
Date: 2026-12-23. Code base: `develop` @ `d95922fc3`.

I read `docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md` completely (header entries, §0-§12, §10 ledger C1-C41)
before reviewing. No §10 claim is re-asserted below; the plan stands correctly on C40/C41.

## Verdict: FIX (plan edits only; Tier 2-DB stands, no Tier 3 escalation)

## Verified, holds

| Claim | Evidence |
|---|---|
| One chokepoint, four callers | `_branch_for` defined `hvac_strategy.py:1437`; callers `:1696` (hold_needs_reassert), `:2025` (hold_preset), `:2103` (pin_preset), `:2236` (set_preset_range). `_hold_select` is called only at `:2038`, `:2105`, `:2241`, each behind a `_branch_for` HELD_SELECT answer. `emit_select_comfort` is called only in `_hold_select` (`:1953`). No `_branch_for` / `HELD_SELECT` / `emit_select_comfort` use outside `hvac_strategy.py` / `hvac_setpoint.py` (grep, whole integration). No branch consumer outside the four, no select write that bypasses `_branch_for`: no Tier 3 trigger |
| Rung 2 today forces R whatever the style | `hvac_strategy.py:1457-1458` |
| Settle machinery exists and is window-end safe | `preset_of` `:1496-1527`, `_settle_candidate` `:1576-1606` |
| `settled` is (heat, cool); plan's swap to (cool, heat) is right | `reference_setpoints` `:1755-1756` does the same swap |
| `wake` cannot reach the check unguarded | `wake` is not an S1 target (`HOUSE_STATE_PRESET_MAP`, `hvac_const.py:1428-1438`: waking → home) |
| Stored composition vs baseline compare is like-for-like | both sides `wire_range`d (`set_preset_range` `:2223-2228`, `_baseline_wire` `:1349-1355`) |
| Brand split | match rule, latch, recheck, Repair, NM, display all in `hvac.py`; adapter gains a READ (`device_comfort`, `select_hold_age_s`) and one context answer read like `_ctx_hold_style`. Fits the thin-adapter rule |
| Carrier / Generic byte-identical path | `_branch_for` lives on the ecobee strategy only; base `device_comfort` None |
| Live fact F1 re-checked (Wigton recorder, read-only) | 12-21 18:54:51 Downstairs 72/77, Master Suite 63/71 → 18:54:53 70/75, Upstairs 70/75; stable to 19:01:01. Latest rows 12-23 02:47-02:53: Upstairs 70/73, Downstairs 70/73, Master Suite 67/77. Matches F1 and F4 |
| Knobs on the ladder | recheck / deadline rung 1 with kill semantics; tolerance reused |

## Findings (ranked)

### HIGH-1 (INV-PM leak; Bug Class #53) — the verdict producer sits after S1 `continue`s
`hvac.py:3716` (`_note_hold_mismatch`, the planned neighbour) is reached only after the D7 night-trust `continue`, the
row-1 transient hold `continue` and the pending-arm hold `continue` (and earlier per-zone skips). The plan's own INV-PM
lists "a verdict never computed because the call sits after a `continue`" as a break, and then places the call there.
Repro (legal config): Wigton, style `select`, Sleep pair 70/73, device Sleep comfort 70/75 (live today). House enters
`sleep` → S1 selects Sleep. Zone empties overnight with a zone person home → D7 `continue` every tick → verdict never
computed → device runs 70/75 all night, no Repair, no NM; a borrow return in that window pins through `pin_preset` with
the verdict still `unchecked` (True) and re-selects the device numbers.
**Plan edit:** run `_note_comfort_match` for every zone on full passes BEFORE the first per-zone `continue` (it keys on
the HELD label, so it needs no S1 target), or in its own loop right after the climate-state refresh. State in §3.2 that
a `continue` branch keeps whatever the unit holds (no write) but the verdict, Repair and pin-site answer are current.
Add test `test_verdict_computed_on_d7_and_row1_hold_ticks`.

### HIGH-2 (framing G) — O1 range fallback changes what is delivered; must be an operator call, not a default
Operator's approved wording: "selects the mode, and flags it if the thermostat drifts". It says nothing about
replacing the select with a range. O1 (fallback to range) is a risk reduction that changes the delivered behaviour: on
any mismatch the unit is NOT preset-driven. Measured today, all three units mismatch (Upstairs/Master Suite Home 70/75,
Downstairs 72/77 vs zone pairs 71/74, 70/73, 71/74), so on deploy the house behaves exactly as it does now (range holds)
plus a Repair, and preset-driven arrives only after Omonele edits the comfort settings in the ecobee app. That may be
the right default, but the plan must:
- put O1 to the operator as a binding choice before build (present the measured consequence above), not ship it as
  bold default;
- make the dependency explicit in §0 and §9: preset-driven = (Omonele's app edits) AND (unit Heat/Cool Min Delta ≤ the
  zone gap: every Home/Sleep pair is a 3-4 °F gap; §5b records Min Delta 5 on Upstairs/Master Suite; live 70/73 holds
  suggest it was lowered, but confirm before asking her to set 3 °F comfort gaps, or the check can never match).

### MEDIUM-1 — stale persisted settle at boot contradicts §3.4
`held` (select, with `settled`) is persisted and rehydrated. `device_comfort` as specified returns any settled select
hold whose label maps to P, so on the first full tick after a restart (before R2 re-selects) the verdict is derived
from the LAST boot's settle, the exact thing §3.4 says must not happen. Same for `select_hold_age_s`: a rehydrated
unsettled select is instantly past the 900 s deadline → `unverifiable` at boot.
**Plan edit:** both reads return None unless the select was issued this boot (e.g. `t_issued_wall` ≥ the adapter's boot
wall, or the `(zone, entity)` is in `_last_sent_select`). Add to `test_restart_rechecks_via_r2`.

### MEDIUM-2 — Repair plumbing: level-triggered evaluator deletes what it does not want
`_check_zone_comfort_repairs` (`hvac.py:7799-7887`) runs at the top of the full pass (`:2840`), before the per-zone
loop, and deletes every `raised` key not in its `want` set. A Repair raised elsewhere would be deleted next pass, and
one sourced from this evaluator lags the verdict by one tick (plan acceptance says "raised on that tick").
**Plan edit:** build `want` for `thermostat_comfort_mismatch_<E>_<P>` from the verdict store inside this evaluator; add
its prefix to `_prefixes`; either move the evaluator after the per-zone loop or change the acceptance to "by the next
full tick". Use a SEPARATE per-thermostat NM day dict (not `_hold_mismatch_nm_day`, `:7933`), or the two trip-wires
suppress each other.

### MEDIUM-3 — "match" must be re-evaluated per settle, not latched
Plan text does not say whether `match` is sticky. Repro: matched select of Home; Omonele edits Home comfort in the app
mid-hold → legs move → `preset_of` `manual` → arrester S4 `pin_preset` → re-select → new `settled` = new device numbers.
If the verdict stays `match`, the unit runs her new numbers unflagged until the daily recheck.
**Plan edit:** a check = one settle, identified by `t_issued_wall`; recompute whenever `device_comfort` yields a settle
not yet checked; `comfort_checks_today` counts settles. Test `test_new_settle_after_reselect_rechecks`.

### MEDIUM-4 — `set_preset_range` step (3) is a select write site with a different gate set
`set_preset_range` (`:2213-2241`) DOWNGRADES a held range to a select in the same call when `_branch_for` now says S.
A verdict expiry (recheck, pair change) flips that answer, so S10 (all three Wigton zones are in the rollout) can issue
the re-select instead of S1. S10's skip matrix (STATE_OF_PLAY §4.2 S10 row) covers a/b, live borrow, egress, same-tick
S1, but not gate (c) (arrester grace/compromise). Possible path: a person's wall change opens a grace on Upstairs; the
verdict expires; S10 reaches `set_preset_range(home)` and the downgrade selects during the grace. Whether S10 actually
reaches the call on an unchanged value was not proven here (rate/same-value rules).
**Plan edit:** list it in §3.6 and §5 as a fifth reach of the verdict (same chokepoint, so not Tier 3), state which
gates apply, and add `test_s10_downgrade_respects_gate_c` (or prove S10 never reaches step 3 on an unchanged pair).

### MEDIUM-5 — `unverifiable` latched 24 h after a non-heat_cool spell
A select while the unit is in `heat` (Wigton went to `heat` at 19:01:39 on 12-21) never settles → `unverifiable` → range
for 24 h even after heat_cool returns. That is a safe direction but loses preset-driven for a day per episode.
**Plan edit:** expire `unverifiable` on the first readable heat_cool full tick (or give it its own short recheck).

### LOW-1 — brand-named constants in shared code
`ECOBEE_COMFORT_RECHECK_S` / `ECOBEE_COMFORT_VERIFY_DEADLINE_S` are consumed by the shared match rule in `hvac.py`.
Name them brand-neutral (`THERMOSTAT_COMFORT_*`) to keep the split readable.

### LOW-2 — E10 return value
`refresh_preset_ranges()` result is discarded today (`hvac.py:2836-2838`); it also reports zones whose only change was
the min gap. Harmless (an extra re-select); say so.

### LOW-3 — display churn
`checked_at` inside `comfort_ranges` changes per check on a recorded attribute. Keep it off the recorder or accept and
say so; the Carrier / style-`range` attribute must stay byte-identical (already tested).

### LOW-4 — INV-AR-PM wording
Between a settle (taken by an arrester event read) and the next full tick, `reference_setpoints` returns the device's
settled numbers, not `zp`. State the window as accepted rather than "on every tick".

### LOW-5 — lint vs display
"`device_comfort` single caller" holds only if the display reads the verdict store. Say so in E9.

## Goal fidelity (framing G)
- Each thermostat on its own numbers, no Master Suite offset: delivered (per-zone values kept, O3; display shows zone
  numbers on all three).
- Preset-driven: delivered only where the unit's comfort matches; today none do (measured). Conditional on operator-side
  edits (HIGH-2).
- Flag drift: delivered at each select/recheck; fix HIGH-1 / MEDIUM-3 so the flag is not silently skipped.
- Brand split: kept.
- Risk reduction that changes the deliverable: O1 (HIGH-2). Everything else reduces risk without changing what is
  delivered.

## Must-fix before build
HIGH-1, HIGH-2 (operator decision recorded in the plan), MEDIUM-1..5 as plan edits. LOWs: fold in.
