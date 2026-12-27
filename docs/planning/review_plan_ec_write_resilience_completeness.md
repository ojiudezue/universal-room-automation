# Plan review (Tier 3, framing 1: COMPLETENESS): PLANNING_ec_enphase_write_resilience.md

Reviewer: ura-planner, 2026-12-25, develop @ c3372cdd1. Read-only greps; no live HA (ha-mcp down). HVAC/presence docs
not read (energy only, no HVAC/presence surface touched).

Verdict: **FIX IN PLAN before build.** 2 HIGH completeness gaps (a second breaker consumer missed by D4; a pre-existing
reserve re-send gate missed by D3 and the prior-art claim), several MEDIUM.

## HIGH

**H1. D4 covers one of two grid-charge breaker consumers.** `grid_charge_intent` is computed at `energy.py:8807`
inside `_execute_breaker_safe_dispatch` (:8691), but the EV-start path gates separately on
`decision_grid_charge or self._cfg_breaker_blocks_ev_start()` (`energy.py:9013`, predicate `:9156`). A physics leg
added only at :8691 leaves the EV-start gate reading the cloud switch / ledger during the measured 6-min tail.
Bug Class #53. Fix: name both sites in §7 and D4; the leg is one helper consumed by both; add
`test_breaker_physics_blocks_ev_start_path`. Also state whether prior-plan A3 (stale `off` read is not "provably
off", `PLANNING_ec_enphase_resilience_and_p1_adjust.md:131`, "pre-existing chokepoint left to R3") is now in scope;
R3 is this cycle, so the deferral trigger fires.

**H2. D3 ignores an existing reserve re-send gate, and §1.3's prior-art claim is wrong.** §1.3 says the only backoff
idioms are `:740-800` and the pending ladder. But `energy.py:6555 _overlay_should_send` (EC-EVSE-HOLD-RESERVE-RESEND-1
E4) already gates the EVSE-hold reserve overlay at `:6716` and `:6833`, and `_reserve_emit_value`
(`energy_battery.py:403`, used at :8577 and :9149) does a same-value drop. The reserve write at `energy.py:6835` is
missing from §7. A second gate stacked on E4 can hold an EVSE-hold reserve write, and the EVSE hold is the consumer
that most needs it. Fix: list 6716/6835 as reserve emission sites; pick one of (a) D3 applies to CFG only, (b) D3
exempts overlay writes the way it exempts `force_redispatch`. (a) is simpler; reserve re-sends are already gated three
ways.

## MEDIUM

**M1. The gate site is post-dispatch.** The §7 "dispatch tap" (`energy.py:11836-11905`) runs after the call and
already holds `dispatch_result`. The real pre-call site is `_execute_service_action` (~`energy.py:9235-9256`). The plan
must say what a suppressed call does at the tap: is the ledger still stamped (yes per D3), is `verifier.schedule`
called, is `_note_battery_dispatch_outcome` called. The answer changes `_self_heal_consecutive`
(`energy_write_verify.py:818-916`), the churn trip-wire, and D5's `attempts`. Specify it.

**M2. Do not repurpose `_deferred_episode_open`.** It is the D5 `control_change_pending` anomaly coalescer
(`energy_write_verify.py:297, 1694-1696, 1739`). Turning it into the episode record changes anomaly-row coalescing,
which contradicts D2's "anomaly rows stay as today". Use a sibling dict.

**M3. NM enumeration is incomplete and ignores the existing latch.** There are 12 `_maybe_fire_nm` call sites
(`energy_write_verify.py:783, 895, 1081, 1381, 1412, 1721, 1774, 1848, 2269, 2665, 2857, 2909`). §7 omits **2665
`hardware_noncompliance`, which defaults to severity "critical"** (`:1870`), and **2909 `pending_write_standdown`**.
`_maybe_fire_nm` already latches once per (surface, alert_type) per calendar day (`:1867-1880`), so "7-25 CRITICAL per
episode" comes from distinct alert_types plus channel fan-out, not repeats. D2 has to say how the episode gate
composes with the daily latch (replace it or wrap it). Its discriminating criterion should count distinct alert_types
per episode.

**M4. INV-W2 is not falsifiable against alternating intent.** INV-W1 exempts any value change, so an ON/OFF/ON
strategy flap (SOC touches the reserve, then the reserve rises) is never throttled. Either bound the flap rate or put
it in non-goals with the churn trip-wire as the backstop.

**M5. The summary channel is unresolved.** "Builder to cite" for the landed-late summary line (§1.3, D2) leaves a
build-time design choice in a Tier-3 plan. Name the NM entry point now or drop the summary line (Q4).

**M6. Out-of-tap battery writers are not dispositioned.** `energy_dtg.py:157 _call` writes Enphase select, number,
button and switch entities with its own `notify` (`energy_dtg.py:308, 336, 418`). `force_redispatch` calls the service
directly (`energy_battery.py:9155`). State that both are out of scope or route them. A DTG cloud 502 is the same
episode class.

## LOW
- The zero-fire trip-wire's "7 days" and "once per week" are inline literals. Make them knobs.
- Rollback-immediate and the TOU bypass have no kill knob. Either cover them with the backoff kill or document that.
- `is_reserve_verifiable` (`:302`) reads OK-status freshness. With D3 suppressing reserve re-sends it stays False
  longer, so the blind-window guard holds (fail-closed, acceptable). Say so in §4.
- R3's prior Live criterion and A11 (`p1_adjust.md:139`) are carried, but the plan does not mark A11 closed.

## Checks that passed
- The institutional-context section is present and the greps are cited. Exceptions are H2 and M3.
- INV-W1, W3, W4 and W5 are falsifiable as written.
- Knobs are on rung 1 with kill values for the main switches.
- The D1 and D2 discriminators are good: cloud-only vs physics on 12-22/12-25, and HIGH vs CRITICAL.
