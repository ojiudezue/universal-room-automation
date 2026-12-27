# Plan review: PLANNING_ec_enphase_write_resilience.md (Tier 3, framing 2 build-prediction + framing G)

Reviewer: ura-planner, 2026-12-25. Plan not edited. Line refs are to the plan file unless a code path is given.
HVAC/presence state-of-play docs: not read (energy-only plan; no HVAC/presence surface touched).

Verdict: **FIX IN PLAN before build** (2 HIGH build-prediction, 1 HIGH goal-fidelity, several MEDIUM).

## HIGH

**H1. D4 wiring will leak past the EV-resume guard.** Plan :276-279 says "treat grid charge as ON for the EV-resume
guard". In code, `grid_charge_intent = decision_grid_charge or live_grid_charge_on` (energy.py:8807) is RETURNED
from `_execute_breaker_safe_dispatch` (:8887) and fed as `grid_charge_on=` to at least 7 downstream consumers
(energy.py:8324, 8338, 8387, 8411, 8420, 8939, 8967) and to `_note_cfg_unknown_forced` (R2-8 page). The obvious
build is `grid_charge_intent |= physics`, which changes TOU/drain/EVSE decisions and the R2-8 page, not just the
pause. INV-W4 (:161) only forbids True→False flips, so it would not catch this widening. Plan must name a separate
local (e.g. `physics_charge_hold`) consumed only by `pause_reason`, list the consumers it must NOT reach, and add a
test that each downstream `grid_charge_on` is unchanged. Also: no discharge if Enphase charges autonomously for
hours (feedback_suppression_needs_discharge); name the release condition and whether it pages.

**H2. Backoff semantics are ambiguous in three places a builder must guess.**
- Offsets vs intervals: `DEFAULT_WRITE_RESEND_BACKOFF_S = (300,600,1200,2400,3600)` "after the episode opened"
  (:258) plus Live "+5/+10/+20/+40" (:273) reads as cumulative offsets; the name `_BACKOFF_S` and "every 3600 s"
  read as intervals (5/15/35/75 min). INV-W2's count "len + 1 bypass" (:156) then differs by interpretation, and
  whether the initial send counts is unstated.
- Ordering when several fire on one tick: intent change (reset), rollback-immediate, stakes-rise bypass, schedule
  slot, `force_redispatch` exemption, degraded-telemetry suppression (:267). Give a precedence list. Rollback is
  detected by D1 in the verify sweep, not on the strategy tick: say how "first re-send after rollback is immediate"
  crosses that boundary, and whether the bypass/rollback consumes a schedule slot.
- Gate site is not located: :317-318 admits the call site is unknown and energy.py:11840-11905 is post-dispatch
  (it reads `dispatch_result`). The self-heal appends a fresh action every tick (energy_battery.py:8715-8835); if
  the gate lands in the strategy instead of the tap, the ledger-stamp invariant (:265-266) breaks. Require the wire-in
  anchor in the plan, not at build time.

**G1 (goal fidelity). The witness abstains exactly where S1 money is lost.** S1 includes "CFG stuck ON into
mid-peak or peak" (:226), but the OFF leg abstains when solar > 500 W (:139, :208). Afternoon peak has solar, so the
highest-stakes case falls back to the cloud verifier, the thing #4 was meant to stop trusting. Either define a
solar-aware OFF test (battery_power_w > solar + margin means grid charging) or state plainly that #4 covers night
CFG only and the operator accepts that. Do not ship it as "verify at the battery" without that line.

## MEDIUM

- **M1. INV-W3 vs re-evaluated stakes.** Stakes re-evaluate at TOU boundaries (:224); an S2 episode that already
  sent HIGH then rises to S1. Is a CRITICAL allowed (two pages) or not? INV-W3 says one. Decide.
- **M2. Reserve surface has no never-landed definition.** D2 says dispatch failures page only when never-landed
  fires (:236), but never-landed is a CFG physics outcome; reserve has no physics witness (:333). A builder will
  either silence reserve paging or keep old paging. Specify reserve's episode outcomes (local reserve witness).
- **M3. "Abstain → existing cloud verifier result, unchanged" (:209)** contradicts D2 "replaces today's per-signal
  pages". Does abstain route through the episode or restore the old per-signal NM? Say which.
- **M4. Close semantics.** Close on intent change or 6 h cap after a page: the close notice text "landed at HH:MM"
  (:237) is false. Define superseded/expired notices (or none). Bug Class #67: the episode id must be stamped by
  the producer and carried on every NM/anomaly row; the pager must not infer boundaries from row timing.
- **M5. Headroom input.** `reserve - SOC` (:138): which reserve, commanded or local witness, when a reserve write is
  itself pending? S2 uses "target" (:227): define it (arbitrage target? attain target?).
- **M6. No-power during the window.** `battery_power_w` goes None for ~20 min nightly (:173). If power is None for
  part of the 300/1800 s window, does never-landed still fire at 1800 s? Require: any abstain sample before a pass
  forbids never-landed.
- **M7. Over-severity vs constraints.** Q1 default "S1 CRITICAL repeats until acked" (:345) conflicts with "energy
  is not life-safety" and v5.109.17 gentle repeats. Default should be page once (or gentle schedule), operator opt-in
  for repeat.

## LOW / test strategy

- Every test must inject `now` (wall-clock coupling) and drive the real `BatteryStrategy` + verifier, not a fake
  coordinator (v5.8.0 incident). Name one integration replay test over the D0 fixture end to end (tick → gate →
  verifier → NM count).
- Knobs: S2 "arbitrage reserve raise" has no threshold; the summary-line entry point is unverified (:78), leave
  it as a builder blocker, not a guess. `DEFAULT_CFG_OUTCOME_WINDOW_S` 300 equals one tick; a 60 s Envoy poll + tick
  phase can push a 1.2 min landing past 300 s. Consider 420.
- Restart resets backoff and episodes (:331): state that the first post-boot tick re-sends (fine) and may re-page.

## Framing G summary

- #4 (did the charge change take effect at the battery): delivered for CFG at night; not for peak OFF (G1).
- #2 (backoff): delivered once H2 is resolved.
- Paging by severity and eventual outcome: delivered (D2 matrix, late = summary, close notice), subject to M1/M7.
- Over-build: D4 is beyond the three asks. It is a real measured exposure but adds a new leg into the breaker
  chokepoint. Recommend splitting D4 into its own card/cycle now (the plan already allows it at :341). D5 and the
  zero-fire trip-wire are required by standing rules, not creep.
- Hard constraints: no new write path (gate only suppresses): OK. Brand logic in write-verify layer: OK. Energy not
  life-safety: violated by Q1 default (M7).
