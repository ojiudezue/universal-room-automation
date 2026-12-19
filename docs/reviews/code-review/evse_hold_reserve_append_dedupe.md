# Review record — EC-EVSE-HOLD-RESERVE-RESEND-1 (EVSE-hold overlay reserve send/skip gate)

Tier 3. Prior art: `docs/planning/AUDIT_evse_hold_reserve_resend_prior_art.md` (the every-tick re-send was an accident: the
v3.11.0 overlay append was never routed through the strategy's deadband/reference gate). Plan:
`docs/planning/PLANNING_evse_hold_reserve_append_dedupe.md`. Build 931dffda7, fix-up 6caeed251, base tag
`pre-review-evse-hold-dedupe` (6a27cf0b0).

## Plan reviews (both REVISE -> fixed in the plan before build)

| ID | Sev | Finding | Bug class | Fixed |
|---|---|---|---|---|
| P2-H1 | HIGH | Rule C is never gap-gated: untrusted local + stale cloud keeps sending every tick; INV-H3/Live were unconditional | Unscoped invariant | Scoped INV-H3 + Live; stale-cloud row accepted |
| P2-H2 | HIGH | In-place leg E3 churns the same way when hold > desire | #53 missed site | E3 brought into scope |
| P2-M1 | MED | Verifier None + cloud == hold skips (plan said send) | Spec contradicts reused code | Restated; boot one-shot send added |
| P2-M2 | MED | Overlay nudge resets the strategy's nudge clock | Shared-state side effect | Overlay never nudges; clock saved/restored |
| P1-M1 | MED | Nudge at 100 is 99 -> overlay could emit below hold | Invariant leak at extreme | Overlay always emits H |
| P1-M2 | MED | Ledger stamp value on send/nudge/skip left to builder | Under-specified seam | Specified |
| LOWs | LOW | Verifier lookup, low-SOC guard exposure, trip-wire boot gap, int(H), tuple guard | — | Folded in |

## Code reviews

| ID | Sev | Finding | Bug class | Fixed |
|---|---|---|---|---|
| A-M1 / B-M1 / D-L3 | MED | E3 re-gated the strategy's own action when the overlay did not raise it: could strip a nudge (raise stuck 2 below) or drop a blind release / lowering correction | Overlay overrides a rule it does not own (#63 concept split) | Yes: gate only when the overlay raised; pass-through otherwise + tests (a)(b)(c) |
| D-L1 | LOW | Hold could sit at H-1 for the whole session (old every-tick send healed it) | Behaviour regression inside deadband | Yes: below-H send, spaced by the 900 s same-value gap (<= 4/h) |
| B-L1 | LOW | Observation mode consumed the boot one-shot without dispatching | Flag consumed on a no-op path | Yes |
| C-27 | LOW | Production default of the boot flag never executed by tests (hollow anchor, #62) | Hollow test anchor | Yes: real __init__ test |
| C-25 | LOW | Heartbeat except path untested | Untested fail-open | Yes |
| A-L1 | LOW | Overlay call overwrites `_reserve_reference_source` (display only) | Side effect | Documented |
| D-M1 | MED (pre-existing) | On a raise while cloud already reads H, plain H is dropped as same-value (no overlay nudge) | Pre-existing hole | Deferred: card EC-EVSE-HOLD-OVERLAY-NUDGE-1 |
| B-L2 | LOW (pre-existing) | Ledger anchor flips when strategy value < H | Pre-existing watchdog blind spot | Noted |

Mutation: builder 14/14 RED (build), 13/13 RED (fix-up); Reviewer C 25/28 RED, the 3 GREEN closed in the fix-up or
equivalent. Orchestrator re-ran two real source mutations on 6caeed251: E4 gate -> `if True` 41 failed; below-H branch
-> `if False` 2 failed; restored, 85 passed, git status clean.

## Summary

| Severity | Found | Fixed | Deferred / accepted |
|---|---|---|---|
| CRITICAL | 0 | 0 | 0 |
| HIGH | 2 (plan) | 2 | 0 |
| MEDIUM | 8 (4 plan, 4 code incl. 1 pre-existing) | 7 | 1 (D-M1, carded) |
| LOW | ~12 | ~10 | 2 accepted/pre-existing |

Recurring classes: missed emission site (#53), overlay overriding a decision it does not own, hollow anchor (#62).
QUALITY_CONTEXT candidate: "An overlay that composes on top of another component's decision must act only on the delta it
adds; re-deciding the untouched part substitutes its rules for the owner's."
