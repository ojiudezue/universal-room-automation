# AUDIT: battery round-trip efficiency re-measure (EC energy strategy revision arc, G3)

Measured 2026-12-01 19:xx CDT. Read-only. Source: HA recorder hourly long-term statistics on the live DB
(`/config/home-assistant_v2.db`, via `ssh ha sqlite3 -readonly`), 2026-04-11 12:00 to 2026-12-01 18:00 local
(5327 hourly rows, 234.3 days, 75 gaps >1 h).

## Answer

| Quantity | Value | Note |
|---|---|---|
| Lifetime-counter ratio D/C (Apr-Dec) | 0.804 (6884 kWh out / 8562 kWh in) | monthly 0.785-0.811, stable all seasons |
| Cycle-matched D/C (SOC matched within 0.5 pt, both ends at stable SOC, 3-30 day windows, n=31074 overlapping windows) | median 0.806, p10 0.770, p90 0.814 | includes standby top-up in "charged" |
| **Standby (idle top-up counted as charged)** | **~2.2 kWh/day (90 W)**; 1.7-1.9 kWh/day Sep-Nov (70-78 W), 2.5-2.7 summer (100-112 W) | see method 3 |
| **RTE excluding standby (AC out / AC in)** | **0.855 central, range 0.84-0.87** (0.844 at 1.7 kWh/d, 0.868 at 2.7 kWh/d) | cycle-matched median, p10-p90 0.842-0.867 at 2.17 |
| Independent regression cross-check | 0.87-0.89 (95% CI 0.85-0.92) | collinear with time, wide CI; consistent, not tighter |

**Value for arbitrage decisions: 0.85** (excluding standby, as asked). Current constant `ARBITRAGE_RTE = 0.90`
(`custom_components/universal_room_automation/domain_coordinators/energy_const.py:315`) overstates by about 0.045-0.05;
if the decision ledger must also bear standby, 0.81 is the all-in figure. 0.90 is above even the
upper bound (0.887 max window, 0.92 regression CI top), so it is not supported by data.

## Method

1. Counters: `sensor.envoy_482543015950_lifetime_battery_energy_discharged` / `_charged` (statistics_meta ids 5655/5658,
   MWh, hourly `state`, has_sum; the `_2` series 7380/7381 is identical since 2026-10-06). SOC: `sensor.envoy_482543015950_battery`
   (id 5662, hourly mean). Enphase counters are AC-side, so D/C is already AC-out/AC-in.
2. Cycle-matched: pick pairs of hours (i,j), 3-30 days apart, where hourly-mean SOC is stable (|dSOC|<0.7 each side) and
   |SOC_i - SOC_j| <= 0.5 pt; ratio = dD/dC over the pair. Glitch hours excluded (see caveats).
3. Standby: of 5326 hourly deltas, only 80 have both counters near zero, but 2102 hours have discharge = 0 and charged
   between 0 and 0.3 kWh. In those hours charged ticks at median 87 W (mean 90.6 W), at all SOC bands (0-20: 89 W,
   20-50: 84 W, 80+: 127 W, small n). Nights end with the battery sitting at the reserve floor
   (SOC flat at exact reserve integers, e.g. 7/8/10/19/29) while this trickle keeps arriving. Interpretation (inference,
   not verified against Enphase docs): the trickle replaces the battery's own idle draw, and it is booked as "charged".
   Independent support: the regression intercept (standby term) fitted 2.6 kWh/day (95% CI 1.3-3.4, 24 h windows).
   Standby-adjusted ratio = dD / (dC - s * days) with s in {1.7, 2.17, 2.7}.
4. Regression: per window dD = a*dC - cap*dSOC - s*days (24 h, 72 h, 168 h windows). Without standby: a = 0.806-0.813 (CI 0.80-0.82).
   Fitted cap = 0.34-0.37 kWh per SOC pt (nameplate ~40 kWh = 0.40; the available_battery_energy/SOC ratio gave 0.40 for SOC>40).

## Queries

```
sqlite3 -readonly /config/home-assistant_v2.db "select id,statistic_id from statistics_meta where statistic_id like 'sensor.envoy_482543015950%' and (statistic_id like '%batter%' or statistic_id like '%charge%')"
-- hourly pull (a=discharged 5655, b=charged 5658, c=SOC 5662)
select a.start_ts,a.state,b.state,c.mean from statistics a left join statistics b on b.start_ts=a.start_ts and b.metadata_id=5658
 left join statistics c on c.start_ts=a.start_ts and c.metadata_id=5662 where a.metadata_id=5655 order by a.start_ts
```
Analysis scripts (python/numpy) were in the session scratchpad, not committed.

## Caveats

- Hourly SOC mean (not point value) blurs window ends by up to ~1 pt (~0.35 kWh); windows of 3-30 days at 100-300 kWh throughput keep this under ~0.3% of dC.
- Counter glitches: 2026-08-07/11/12/20/21 hours with +/-1700-2400 kWh transient dips that recover next hour, and several +30 kWh single-hour catch-up steps (Apr 16, Jul 18, Oct 15). They are excluded from pair endpoints; monthly Aug ratio (0.811) unaffected.
- Standby value is inferred from the idle charged trickle, not from a direct power sensor; the ratio's sensitivity is +/-0.012 across 1.7-2.7 kWh/day.
- Sign/scale of 0.85 is a whole-fleet average over varied power levels; efficiency at high charge/discharge power may differ (no power-binned analysis done).
- Sub-hourly (5 min) data exists only for the last ~8 days, not used.
- ARBITRAGE_RTE feeds `sqrt(RTE)` leg math (energy_const.py:1515); moving 0.90 to 0.85 shrinks the modelled arbitrage spread, which is the point of this measurement (G3).
