# EC strategy revision build 1: Review A (local correctness)

Branch `feature/ec-strategy-revision-b1` @ 0c6934a44, base develop 2066e42ea (`2066e42ea..0c6934a44`).
Framing A only: arithmetic, clamps, bounds, None handling, units, per-site logic. Not covered here: tests, lifecycle, completeness.
No pytest run (static review; another suite was running).

## Verified (holds)

| Check | Evidence | Verdict |
|---|---|---|
| Need formula uses √RTE, not /η | Plan line 289 states `need = reserve + margin × kWh / (√η × capacity) × 100`, with √η as the discharge efficiency. Code `energy_battery.py` `_resolve_buffer_need` matches. The producer converts battery ΔSOC to AC with `× √rte` (`energy_forecast_tomorrow.py` `window_net_load_forecast`), and the seam converts back with `/ √rte`, so the two are consistent. | PASS |
| Units | energy_history grid/export are kW; `× dt_h` gives kWh (same convention as the existing period-mix `get_energy_history_kwh_rows`). `_battery_capacity_kwh` normalises Wh to kWh (`energy_battery.py:5207-5213`). The fallback `BATTERY_CAPACITY_KWH=40.0` is in kWh. need is in %. | PASS |
| `reserve_soc` term is the static operator reserve, not the live emitted reserve | Only assigned at `energy_battery.py:510` | PASS |
| Bounds ordering | `eff = min(cap, max(need, drain_floor))`, then `max(eff, tick_floor)`, then `min(100, eff)`. With cap < drain floor, eff = cap (legacy behaviour), and R1 then cannot fire (`drain+solar < cap` is false). need > 100 is clamped by cap. The inclement tick floor is set before the stamp (`:7139` precedes `:7454`), and the entry reset is at `:6792`. | PASS |
| Forecast staleness / min-days | key mismatch, kwh None, days < 3 and \|age\| > 2 days all return the cap. Bad timestamp types also fall back to the cap. The producer returns None when n < min_days. | PASS |
| Local bucketing / DST | Rows are naive UTC (`log_energy_history` uses `utcnow`). They are tagged UTC, converted with `as_local`, and bucketed by local hour. `since` comes from `local_day_bounds_utc_naive(today-14)`, consistent with `first_day`. The window code does aware wall-clock `+1h` stepping, and a 05-09 window does not touch the DST hours. Midnight-crossing windows are rejected as (None, 0), which fails closed. | PASS |
| Shared CTE change (`database.py:114,122`) | All four `FROM eh` consumers (`:3251`, `:3297`, `:5513`, `:5531`) select named columns. None uses `SELECT *` or positional columns, so adding `battery_level` breaks no caller. | PASS |
| `_forecast_gate_open` extraction | Logic is identical to the old inline if/elif (an early return on poor; otherwise the D2 neighbour check). | PASS |
| Raw `_peak_buffer_target` reads remaining | Only setter, validator (`:8679`, `energy.py:12299`), anomaly payload (`energy.py:12344`), Number round-trip property (`energy.py:12472/12491`), seam itself. No decision read left. No consumer reads the status-dict `peak_buffer_target` key. | PASS |
| Kill switches, byte-identical | R2 OFF gives source "disabled" and eff = cap at every site. R1 OFF gives `_tick_r1_floor=None`, `_r1_raised=False`, and every branch reverts to legacy. Only new status attributes are added. | PASS (see L4 for the pre-heat nuance) |
| Margin knob | `set_buffer_need_margin` clamps to [1.0, 2.0] and maps NaN/junk to 1.2. The Number clamps on seed, and HA enforces min/max on set. The key is in the reload-suppress set and the setter dispatch. | PASS |
| R1 latch reset | Reset on: switch OFF (setter), arbitrage disabled, chunk reset (`_reset_attain_state`), attain start (`:6708`), and boundary change (equality on the boundary datetime). The per-tick entry reset of `_tick_r1_floor` is at `:6797`. | PASS |
| R1 consumers apply only above the drain floor | WAIT floor (`_arbitrage_wait_floor`): `r1 > drain_floor`. Drain fallback: `_r1_raised = r1 > drain_target`. Hold leg: `max(soc, r1)`. The inclement floor still composes by max afterwards. The EV release flows through the ledger (`current_park_floor` reads `_last_reserve_level`), as plan F9 requires. | PASS |
| Pre-heat gate | `min(50, eff-5)`. With the switch OFF it is exactly 50. | PASS |

### Truth table (R2, capacity 40 kWh, reserve 10, RTE 0.90 so √η = 0.9487, margin 1.2, cap 90, drain 20)

| forecast kWh | need_pct | need | eff |
|---|---|---|---|
| 0 | 10.0 | 10 | 20 (drain floor) |
| 8 | 10 + 9.6/37.95×100 = 35.30 | 36 | 36 |
| 20 | 10 + 63.2 = 73.2 | 74 | 74 |
| 30 | 10 + 94.9 | 105 | 90 (cap) |
| any, tick floor 60 | — | — | max(eff, 60), which can exceed the cap (intended: inclement wins) |
| any, forecast missing, stale, other window, or < 3 days | — | — | 90 (cap) |

## Findings

| ID | Sev | Class | file:line | Finding |
|---|---|---|---|---|
| L1 | LOW | Coincidental equality (#63)-adjacent | `energy_battery.py` `_decide_prepeak_preserve` (latch hit returns `latch["floor"]` with no target re-check) | The latch is keyed on the boundary only, not on the target it was computed against. Repro: winter boot at 21:00, before the forecast push. The seam returns the cap (90), so the latch stores floor = min(SOC 60, 90) = 60. The forecast then arrives and eff becomes 37. The WAIT/drain floor stays at 60, above the CHARGE/HOLD target, which contradicts the F5 bound stated in `_resolve_buffer_need`. The effect is conservative: it holds energy rather than buying it, and buys no grid. The opposite case is possible too: a latch with floor=None while eff is small, then the target rises to the cap, so the battery drains and attain refills (today's behaviour). Optional fix: store `target` in the latch (it is already stored) and re-decide when `int(target) != latch["target"]`. |
| L2 | LOW | Under-scoped predicate (informational) | `_decide_prepeak_preserve` `grid_fill_path` | The refill predicate is "forecast gate open OR winter pre-dawn window". Attain itself is all-season and does not depend on the day class (docstring `:5700-5713`). So a shoulder or summer night with a good-class target day, where `drain+solar < target`, can still be refilled by attain while R1 drains. This mirrors the replay's predicate (`dayclass in (poor, very_poor) or pre-dawn`), so it is plan-faithful, and it errs toward today's behaviour. Noting it for D/plan owner. |
| L3 | LOW | Producer bias | `energy_forecast_tomorrow.py` `window_net_load_forecast` | The battery leg uses the first and last SOC samples inside the window. Grid sums `kW×dt_h` over the same rows, including the last row's interval to window end, but the SOC delta stops at the last row's start. That misses about one 15-min interval of battery delivery (≈1/16 of a 4-h window), so the estimate is biased low. Margin 1.2 covers it. A possible fix is to take soc_last from the first row at or after `end_hour`. |
| L4 | LOW | Byte-identity nuance | `energy.py` `_preheat_soc_gate` | With the switch ON but source=cap (summer, shoulder, daytime windows), the gate is `min(50, cap-5)`, not 50. It differs from legacy only if the operator cap is below 55 (live cap is 90, so no live change). To make every non-need source exactly legacy, gate on `_buffer_need_source == "need"`. |
| L5 | LOW | Display staleness | `energy_battery.py` `_display_buffer_target` / status `peak_buffer_target` | The stamp is written only on the off-peak path (`:7454`). During peak or mid-peak, and right after an operator cap change, the attribute shows the previous off-peak tick's value. Display only; the Number round-trip reads the raw property. |
| L6 | LOW | New raise surface | `_resolve_buffer_need` calls `_drain_target_for(now)` | This call is unguarded by design (as documented). But the seam is now called from about 10 sites per tick, including `_adopt_attain_state_from_hardware` and the mid-peak continuation, which before only read an int. It can raise only when the source reaches the "need" path. Same failure surface as the existing drain consumers. Accept, or note it in the B review. |

No CRITICAL, HIGH or MEDIUM findings.

## Summary statistics

| Sev | Found | Must-fix |
|---|---|---|
| CRITICAL | 0 | 0 |
| HIGH | 0 | 0 |
| MEDIUM | 0 | 0 |
| LOW | 6 | 0 (L1 and L4 are cheap in-cycle LOW fixes, recommended) |

## Verdict: SHIP (framing A)
