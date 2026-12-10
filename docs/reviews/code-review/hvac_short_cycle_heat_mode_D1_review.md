# Review: HVAC short-cycle heat-mode threshold (HVAC-HEALTH-ANOMALY D1)

- Branch `feature/hvac-short-cycle-heat-mode` @ `f355639ef`, base `a1f847497` (`git diff a1f847497 f355639ef`, verified).
- Tier 1, one adversarial pass, framing A (local correctness, edge cases, blast radius).
- Read first: `docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md` (whole doc, incl. §10 ledger), `docs/QUALITY_CONTEXT.md`.
- **Verdict: SHIP.** No CRITICAL, HIGH or MEDIUM findings.

## Findings

| # | Sev | Site | Finding | Bug class |
|---|---|---|---|---|
| A-L1 | LOW | `hvac.py` `_emit_and_reset_short_cycles` (no-detector branch ~8072, multi-day-gap branch ~8096) | `_short_cycles_today_by_mode = {}` is added at all three reset sites, but only the normal rollover site is tested (`test_by_mode_counts_reset_on_rollover`). The other two resets have no test. Display only, so a miss there shows stale per-mode counts and nothing else. | #53 (one-missed-site coverage) |
| A-L2 | LOW (accepted, documented) | `hvac.py` ~995-1000 | After a mid-day restart, `short_cycles_today_by_mode` restarts at zero while `_short_cycles_today` is restored from `__short_cycles_today`, so the per-mode split can sum to less than the total. The code comment says so. Display only. | restart / RAM-only state |
| A-I1 | INFO | `sensor.py` `HVACAnomalySensor.extra_state_attributes` | The new attribute is recorded (not in `_unrecorded_attributes`). It is a small nested dict that changes a few times a day at most. No recorder bloat concern. | — |

## Cleared (holds because ...)

- **Every reader of the changed `_short_cycle_on_since` shape.** At `f355639ef` the only production writers and readers are in `hvac.py`: init (996), the boot-restore comment (1378, not restored), three `pop` drops (7939/7945/7955), the tuple stamp (7966) and the tuple unpack (7973). No other module or sensor reads it. The legacy test at `test_hvac_short_cycle_producer.py:891` stores a bare datetime, but the next event goes down the `old_state` unavailable drop path before the unpack. RAM-only, so no persisted legacy shape can reach the unpack.
- **Threshold selection.** `heating` → 300 s, everything else that can be a start (`cooling`) → 600 s. `active_states` is still `("cooling", "heating")`, unchanged. A run that switches mode with no idle keeps its start action, because neither branch fires. Both directions are tested.
- **Which `hvac_action` values ha_carrier emits** (installed `ha_carrier/climate.py:269-291`): only `off`, `idle`, `fan`, `heating`, `cooling`. A heating or cooling call with idle equipment is forced to `idle`. It never emits `preheating`, `defrosting` or `drying`, and `heat_cool` is a mode, not an action. So no run that counted under the old rule now escapes: cooling runs are unchanged, a non-active start stamps nothing (as before), and only heating runs of 300-599 s stop counting (the intended change). `HVACAction` is a StrEnum, so `== "heating"` matches and the dict keys serialise as plain strings.
- **zone_1 `hvac_action` reliability** (state of play §9.9 says it read `cooling` on every row on 09-26): the plan's §2.1 probe found 18 zone_1 heating runs (p50 9.8 min), so heating is reported today. If it regressed, zone_1 heating would fall back to 600 s, which is the old behaviour, not a new leak.
- **Day boundary.** The `by_mode` increment comes after the straddle-discard `return`, so the total and the per-mode split cannot diverge on a midnight-straddling run. Tested (`test_heating_run_straddling_midnight`).
- **Restart / reload.** The in-flight stamp is not restored (pre-existing, intended). `by_mode` is a fresh dict on a new coordinator instance. The getter returns copies, and the sensor wraps it in try/except.
- **Knob ladder.** `SHORT_CYCLE_THRESHOLD_HEAT_S` is a rung-1 `Final` with its reasoning in a comment. The plan's "0 = never count heating runs" holds by arithmetic (`duration < 0` is never true).
- **Probe `scripts/probes/hvac_health_indicators_probe.py`.** Read-only: every connect uses a `mode=ro` URI and every statement is a SELECT or PRAGMA. It contains no credentials, hosts or personal data beyond entity ids.
- **Tests are not hollow.** The harness execs the real method source and now injects the real `hvac_const` values. Drills run on the branch worktree, restored, `git status` clean:
  - `start_action == "heating"` → `False`: 4 RED (`test_heating_run_under_10min_not_counted_above_5min`, `test_heating_boundary_299_300[300-0]`, `[301-0]`, `test_mode_switch_without_idle_uses_start_action`).
  - by-mode increment → `pass`: 4 RED (`test_heating_run_under_5min_counted`, `test_cooling_threshold_unchanged`, `test_mode_switch_cool_to_heat_without_idle_uses_cooling`, `test_heating_run_straddling_midnight`).
  - Both cycle files: 107 passed.

## Summary

| Severity | Found | Fixed | Deferred |
|---|---|---|---|
| CRITICAL | 0 | - | - |
| HIGH | 0 | - | - |
| MEDIUM | 0 | - | - |
| LOW | 2 | 0 | 2 (A-L1 optional test add; A-L2 accepted) |

Bug class frequency: #53 coverage x1, restart/RAM-only x1. No new bug class for QUALITY_CONTEXT.md.
