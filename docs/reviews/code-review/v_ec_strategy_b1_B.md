# EC strategy revision b1: Review B (integration / state machine / async-lifecycle)

Branch `feature/ec-strategy-revision-b1` @ 0c6934a44, base develop 2066e42ea (three-dot). Tier 3, framing B.
No pytest run (suite in flight elsewhere). Static read of the diff plus surrounding call sites.

## Findings

| # | Sev | Site | Finding | Class |
|---|---|---|---|---|
| B-M1 | MEDIUM | energy_battery.py:6197-6219 (adoption), energy.py:7116 + 8930-8998 (forecast scheduling) | The R2 window forecast is in memory only and is first produced by `_forecast_tick`, which is scheduled in the `finally` of the first decision cycle. Tick 1 after restart or reload therefore sees `_window_net_forecast=None`, so the effective target is the cap. The restart adoption comment says the effective target stops a cap-90 re-arm after reboot, but on the boot tick it cannot. Repro: winter, 02:00 restart, R2 already holding at 37% (cfg OFF), SOC 38. Adoption returns `inactive`, then `_attain_is_needed` compares 38 against the cap of 90 and enters charging: cfg ON plus a reserve-90 cloud write. On tick 2 the forecast is present, the target becomes 37, and the battery goes to HOLDING: cfg OFF plus a reserve-37 write. Cost: two extra cloud writes (more pending_write exposure) and about one tick of off-peak grid charge per restart. The same tick also decides the R1 latch against cap 90 instead of 37, but attain start resets the latch, so it is re-decided on tick 2. Self-healing and fail-closed by design, but the claim in the code is false. Fix: prime `_refresh_buffer_need_forecast` once at setup before the decision timer arms, or make the qualifying window return `forecast_missing → hold-current` for the first N ticks. | Restart ordering / claim not consumed on boot path |
| B-L1 | LOW | energy.py `_preheat_soc_gate` | With the switch ON outside winter, effective = cap, and the gate is `min(50, cap-5)`. When the operator cap is below 55 (slider min 30) the pre-heat gate drops below the legacy 50 in every season. This is not byte-identical to develop for low-cap configurations. Pre-heat also needs off_peak and a cold forecast, so the impact is small. | No-op path drift |
| B-L2 | LOW | energy_battery.py `_display_buffer_target` / status `peak_buffer_target` | The stamp is written only on off_peak ticks. During peak and mid_peak, or right after a switch flip or a cap change, the attribute shows the last off-peak effective value. Display only. Note that `peak_buffer_target` now changes meaning from cap to effective, and external dashboard readers are not audited here. | Stale display stamp |
| B-L3 | LOW | energy_battery.py `buffer_need_window` hour walk | `end + timedelta(hours=1)` on an aware datetime is wall-clock arithmetic. On a DST night this can mis-size `end` by an hour. The pre-dawn window starts at 05:00, after the 02:00 transition, so there is no practical effect. | DST |

## Cleared (holds because)
- **Inclement precedence:** `_tick_reserve_floor` is registered at energy_battery.py:7139, before the stamp at :7454. `_resolve_buffer_need` takes `max(eff, tick_floor)`, and full_hold, the pre-onset precharge and the storm guard short-circuit earlier, so R2 never lowers them. The R1 drain raise composes under the existing `max(drain_target, _tick_reserve_floor)`.
- **Attain still fills when needed:** the entry, the charging exit, HOLD and adoption all read the same `effective_peak_buffer_target(now, tou_period)`. The seam fails closed to the cap on a missing, stale, wrong-key or under-3-day forecast. `determine_mode` has no await, so the stamp and every per-site read in a tick see the same inputs. The attain-charging exit compares against the same eff value as the entry, so it cannot flap.
- **R1 write volume:** the latch is keyed on the boundary datetime. The floor is `min(soc_at_latch, target)` and is held verbatim, so there is no follow-SOC ratchet. The latch is cleared only on a chunk reset (TOU into off_peak), attain start, or the switch going OFF. That gives one reserve write per night in steady state. The inputs are forecasts, not SOC, so refill and drain do not flap.
- **EV drain-release / grid-import guard / load shed:** none of these is touched. The R1-raised drain target flows into the existing DP value stamp, which makes the drain finish sooner and releases EV to grid, so a release is not suppressed. The guard code paths are unchanged.
- **Completed-chunk HOLD owners:** these now gate on `_off_eff_target is not None`, which is None iff the cap is None (same as before), and pin to eff. Both are consistent with the CHARGE and HOLD pins.
- **Lifecycle:** `_refresh_buffer_need_forecast` runs inside the existing single-flight tracked task `ura_ec_forecast_refresh`, which `_cancel_utility_refresh` cancels at teardown. CancelledError is re-raised. The DB read is aiosqlite `_db_read`, which is off-loop and read-only (no write queue). No new timers or listeners on EC. The Number deferred-retry dispatcher unsub goes through `async_on_remove` and is idempotent. The margin key is in `OPTIONS_RELOAD_SUPPRESS_KEYS` plus `_EC_SETTER_DISPATCH`, so a knob turn causes no reload.
- **No-op path (both switches OFF):** eff equals the cap at every site. `_forecast_gate_open` is a verbatim extraction. R1 returns None and the latch is cleared. Pre-heat is 50. Differences from develop: additive status attributes, and the `%d`→`%s` log format. `_gate_is_open` HOLD adds an `is not None` guard, which only matters when the cap is None; the old code would have raised there.
- **Season seam:** the season comes from the boundary hour (Nov 30 21:00 → Dec 1 05:00 is a winter window), and the forecast key includes the season.

## Summary
| Sev | Found | Must-fix |
|---|---|---|
| CRITICAL | 0 | 0 |
| HIGH | 0 | 0 |
| MEDIUM | 1 | recommended in-cycle |
| LOW | 3 | optional |

**Verdict: SHIP** (no CRITICAL or HIGH findings). Recommended in-cycle fix: B-M1, prime the forecast before the first tick, or correct the adoption comment.
