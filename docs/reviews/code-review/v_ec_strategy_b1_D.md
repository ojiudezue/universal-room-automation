# EC strategy revision build 1 — Review D (adversarial completeness, diff-blind)

Branch `feature/ec-strategy-revision-b1` @ 0c6934a44, base 2066e42ea (three-dot). Plan:
`docs/planning/PLANNING_ec_energy_strategy_revision.md` (§9 I-1/I-2/I-5, F10 path list).
No HVAC/presence logic reviewed beyond the `_preheat_soc_gate` consumer (energy-side read only).
Tests not run (framing D).

## Invariants, falsifiable form

- **I-1:** in a winter pre-dawn target window with a trusted forecast, no `charge_from_grid=True`
  emission outside the inclement exemptions targets anything above `effective_peak_buffer_target`,
  and the effective target never exceeds the operator cap except through an exempt inclement path.
- **I-2:** while an R1 latch is set, no off-peak emitter writes a reserve below the latched floor,
  and the latched floor never exceeds min(SOC at latch, target).
- **I-5:** no season worse on grid cost, worst-night SOC, EV-ready time.

## Surface re-enumeration (I-1)

`grep charge_from_grid=True energy_battery.py` → 5 sites (matches `CFG_TRUE_EMISSION_SITES`):

| Site | file:line | Target read | Verdict |
|---|---|---|---|
| Arbitrage CHARGE | energy_battery.py:4909 | `effective_peak_buffer_target(now,"off_peak")` :4865 | covered |
| Attain CHARGE | :5898 | eff(now, tou_period) :5833 | covered |
| Attain entry predicate | :5734 | eff | covered |
| Attain charging→holding exit | :6419 | eff | covered |
| Restart adoption | :6203 | eff | covered (but see D-LOW-1) |
| Mid-peak continuation | :7350 | eff; gated `season=="summer"` after eval | covered, inert in winter |
| Rung classifier / phase HOLD | :4232, :4664 | eff | covered |
| Completed-chunk HOLD | :7552 | `_off_eff_target` | covered |
| Storm full-hold precharge x2 | :7192, :7212 | `decision.reserve_floor` | exempt (plan F10) |
| Pre-onset precharge | :7275 | `decision.preonset_target` | exempt |
| Manual/service path | — | none exists (grep of all `charge_from_grid` outside energy_battery/const) | n/a |
| External readers of raw cap | energy.py:4277 (log, now display stamp), :12299/:12344 (validator/persist), :12472/:12491 (properties, no decision consumer found) | display/validation | not decision paths |

No raw `_peak_buffer_target` read remains on a decision path (raw reads only at :767 init,
:5539/:5555 seam, :8339 display fallback, :8679 persist).

## Findings

### D-HIGH-1 — the seam lifts the target ABOVE the cap with the inclement tick floor, turning a non-buying partial hold into an arbitrage/attain grid buy
`energy_battery.py:5521-5524`:
```python
tick_floor = getattr(self, "_tick_reserve_floor", None)
if tick_floor is not None:
    eff = max(eff, int(tick_floor))
```
Applied after `min(cap, ...)`, so `eff > cap` whenever the registered inclement floor exceeds the
cap. Every covered site then compares SOC against it and emits `charge_from_grid=True`.

Repro (legal: cap Number min 30, `number.py:82`; partial-hold floor default 50,
`energy_const.py:865`; the two knobs are independent): cap = 40, winter, 01:00 off_peak,
partial_hold active (floor 50), trusted forecast (need 33), drain floor 30, SOC 42.
- Base (cap path): SOC 42 ≥ 40 → phase HOLD / attain refused (`soc >= target`), CFG False,
  reserve folded to 50 → no grid buy.
- Branch: eff = max(min(40, max(33,30)), 50) = 50; SOC 42 < 50 → attain enters (no solar pre-dawn,
  projection < 50) or CHARGE if the gate opens → `charge_from_grid=True`, reserve 50 → ~3 kWh grid
  buy above the operator cap.
Same shape with a pre-onset prepare floor above the cap (`inclement.py:1440` registers
`preonset_target`, up to 100): arbitrage buys to the prepare floor OUTSIDE the frozen
`preonset_buy_hours` schedule (INV-9) — the pre-onset site yields to a running CHARGE
(:7246-7247).
This falsifies plan F10 ("Partial-hold 50 and full-hold 60 ... drive a grid charge only through the
inclement grid-buy path") and the storm doctrine (grid buys need a forecast). It is also
asymmetric: the cap path (summer, 17:00 window, forecast missing) never adds the tick floor.
Class: #63 coincidental equality (target vs floor conflated) / new writer to a governed buy.
**Fix:** clamp after the max — `eff = min(int(cap), max(eff, int(tick_floor)))` — and let
`_floor_reserve` / the `_reserve_action` fold raise the reserve as today.
`test_need_target_never_below_inclement_floor` (cap 90, floor 50) still passes; add a cap-40 /
floor-50 case asserting eff ≤ cap and no CFG True at SOC 42.

### D-LOW-1 — forecast is in-memory only; first post-restart tick fails closed to the cap
`_window_net_forecast` is not persisted; producer runs in the background task scheduled from the
tick (energy.py `_maybe_schedule_forecast_refresh`), so the first decision tick after a winter-night
restart reads cap (90). Restart adoption (:6203) can then return "charging" and emit one tick of
CFG True toward 90 before the next tick drops to need and exits to holding. Bounded to ~1 tick
(~1.5 kWh). Fail-closed = today's behaviour, so not an I-1 leak by its letter ("trusted forecast"),
but plan F10's "restart adoption covered (EFF)" is hollow for that tick. Optional: persist the
forecast with `computed_at` (max-age guard already exists) or skip the adoption CHARGE decision when
`buffer_need_window` is set and the forecast is missing.

### D-LOW-2 — R1 latch not persisted → re-latch after restart can exceed min(SOC at original latch, target)
`_r1_latch` (:799) is excluded from the persisted state (:8670-8679). Repro: winter daytime off_peak,
poor target day, 17:00 window (cap 90), drain floor 20: latch 09:30 SOC 30, solar 20 → floor 30.
Solar lifts SOC to 55 by 13:00; HA restart → re-latch floor = min(55, 90) = 55. The reserve rises
30→55 mid-chunk, which is exactly the per-tick ratchet I-2 forbids, through the restart seam. Cost
impact roughly neutral (less later grid buy). Accept with a doc note, or persist the latch keyed by
boundary.

### D-LOW-3 — latched floor goes stale when the effective target moves within a night
The latch stores `target` at latch time and is held verbatim per boundary (:5603-5605); the forecast
refreshes hourly and the drain floor can change. A floor latched against the cap on a first
post-restart tick (D-LOW-1) stays at min(SOC, 90). The HOLD branch preempts once SOC ≥ the new eff
(:4245 → rung_2 → HOLD at eff), so no reserve lower than eff is written. No money leak found; note
only.

### D-LOW-4 — hourly forecast recompute can move eff by ±1-2 % mid-charge
Each hourly refresh (and the `today` roll at midnight) changes the 14-day mean, so the CHARGE/HOLD
reserve can step by a point or two inside one night → extra cloud reserve writes. Consider a
1-2 % hysteresis on the stamped eff or a once-per-night freeze of the need value.

## Cleared

- I-2 off-peak emitters: WAIT floor (:4828), completed-chunk HOLD (:7552, eff ≥ floor when eff
  unchanged), arbitrage CHARGE/HOLD (eff), attain (eff), drain fallback (:7689-7695), hold branch
  (:7749-7750) all respect the latch; latch resets at chunk reset (:6143), attain start (:6710),
  kill switch (energy.py setter). Holds because each site reads `_tick_r1_floor`, entry-reset at
  :6800 and set once at :7455 before any emitter.
- EV release (I-5 EV-ready): `compose_release_floor` (:424) reads `current_park_floor()` = the
  commanded reserve, which includes R1 → EV release happens near the R1 floor, not later.
- Config extremes: cap 30 vs drain 30 → eff 30 (= cap). Cap 30 vs drain 40 → eff 30, WAIT floor 40
  above target: pre-existing inversion (config invariant #2, detect-only), R1 inert (40+0 ≥ 30).
  Margin 1.0/2.0 clamped (energy.py `set_buffer_need_margin`), tested. Cap None → eff None, every
  site guards, `_preheat_soc_gate` → 50. Inclement floor above cap → D-HIGH-1.
- Deferred siblings untouched: summer, shoulder and the 17:00 winter window return the cap
  (`BUFFER_NEED_SEASONS={"winter"}`, `PREDAWN_LATEST_START_HOUR=11`, :5446-5449); mid-peak
  continuation summer-gated.
- Producer: rows ordered by timestamp (database.py new query `ORDER BY timestamp`), so
  soc_first/soc_last are well defined; fewer than 3 days → None → cap.

## I-5 residual (not falsifiable statically)
Margin 1.0 sizes to the mean window net load, so about half of nights run short before the window
ends (import at mid_peak rate). Worst-night SOC is still reserve (same as today). The replay is the
authority for (a); not re-litigated here.

## Invariant checklist

| Invariant | Result |
|---|---|
| I-1 every grid-charge path targets eff (not raw cap) | PASS for routing; **LEAK** on eff ≤ cap (D-HIGH-1) |
| I-2 never below latched floor while refill scheduled | PASS |
| I-2 never ratchets above min(SOC at latch, target) | PASS in-process; LOW leak through restart (D-LOW-2) |
| I-5 grid cost / worst-night SOC / EV-ready | PASS statically except D-HIGH-1's extra buy at cap < inclement floor |

## Summary

| Sev | Found | Must fix |
|---|---|---|
| CRITICAL | 0 | — |
| HIGH | 1 | D-HIGH-1 |
| MEDIUM | 0 | — |
| LOW | 4 | optional (fix-LOWs-in-cycle: D-LOW-1, D-LOW-2 are small) |

Verdict: **FIX-REQUIRED** — D-HIGH-1 (clamp the tick-floor max back under the cap + cap<floor test).
