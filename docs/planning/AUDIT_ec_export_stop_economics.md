# AUDIT — EC export stop economics (REV 6 — Economic export stop, analysis)

2026-12-02. Read-only analysis for the EC energy strategy revision arc
(`ARC_ec_energy_strategy_revision.md`; plan `PLANNING_ec_energy_strategy_revision.md` REV 3 / REV 5). No production
code changed. Charter anchors: G2 export more in summer peak "when safe", G3 savings first, C1 no false anchor on the
core algorithm, C3 peak guarding must hold.

**Operator question.** On the committed summer week the as-built guard (stop = max(reserve, floor, need%), margin
1.35, recomputed every tick) saved $7.69/week vs $7.57 for the REV 5 fixed daily stop at margin 1.6, despite 21.2 kWh
of peak import. Is the fixed peak-import allowance (20 kWh/summer = 1.18 kWh/week) a false anchor?

**Short answer.** Yes. The allowance is a false anchor: at PEC's symmetric credit, a peak kWh exported and later
re-imported costs only delivery + transmission (4.3 c), against 16.2 c earned. Peak import kWh is the wrong thing to
cap. What needs protecting is evening/outage reserve, robustness to a credit cut, and battery wear. Even so, the
fixed daily stop at margin 1.6 (REV 5) is still the right thing to ship, because the extra dollars from a
looser stop are small ($11/summer), they cost a lot of evening reserve, and they disappear under a credit cut. The
change is to the ACCEPTANCE criterion, not the stop rule. Detail below.

---

## Part 1 — Export / import economics (verified against the tariff)

Source: PEC *Tariff and Business Rules*, effective 2026-10-01,
https://mypec.com/wp-content/uploads/tariff/Tariff_and_Business_Rules.pdf (§500.1.13 credit table; residential DG
<50 kW schedule, Note 1), and https://mypec.com/dg-interconnection-rates/.

| # | Assumption in code / harness | Verdict | Evidence |
|---|---|---|---|
| a | Export credit = import energy rate in the same TOU period, every hour (`energy_const.py:15-66` `PEC_TOU_RATES`, export_rate == import_rate) | **VERIFIED** (base-power component) | Tariff lists identical charge and credit rates: summer off-peak 0.043481, mid 0.093169, peak 0.161843; shoulder/winter off 0.043481, mid 0.086442. Hours match the repo tuples. "Received Energy will determine the credit for surplus energy ... credited toward TOU Base Power Charges." |
| b1 | Delivery + transmission are charged on gross imports only; exports get no delivery/transmission credit | **VERIFIED** | Delivery 0.022546 and TCOS 0.020688 $/kWh bill on Delivered Energy only. The credit offsets TOU Base Power Charges only. URA imports-only cost: `energy_tou.py:562-564`, `energy.py:14093-14096`, `energy_billing.py:803`. |
| b2 | Transmission rate in code | **REFUTED (small)** | `energy_const.py:68-72` `transmission_per_kwh` 0.019930 and the fallback at `energy_tou.py:408-409`. Tariff TCOS is 0.020688. Understates import cost by 0.076 c/kWh (~1.8 % of delivery+TCOS). The replay harness uses `_DELIVERY` 0.0425 vs tariff 0.043234. Immaterial to every ranking below. Worth a Tier-1 card. |
| b3 | Credit behaves like cash | **PARTLY REFUTED** | Credit offsets base-power charges only (not delivery, TCOS or the $32.50 service charge). Unused credit carries month to month and **expires at calendar-year end** with no cash-out. Netting is per billing cycle on a two-register meter, with credit priced by TOU period. In the replay, June and July credit exceeds that month's base-power charge (as-built: June $106 credit vs $89 base, July $202 vs $179). Aug/Sep (and Oct-Dec) absorb the carryover, so the annual cap does not bind today. It would bind if export grew well beyond these levels. |
| b4 | Export caps / DG fees | **UNVERIFIABLE (partial)** | No export cap or DG fixed charge in the schedule read. <50 kW residential limit, 12-month commitment. The interconnection fee schedule was not scanned. |
| c | Billed $ match symmetric credit + delivery on imports | **UNVERIFIABLE** | There is no bill table in the URA DB. `AUDIT_smarthub_bill_actual_2026_10_18.md`: the SmartHub monthly sensor reads 0 since 2026-06-02. `energy_daily` is self-consistent: 2026-07-03..08 implied import ≈ $0.087-0.090/kWh (base + ~0.043 delivery+TCOS), implied export ≈ $0.12-0.14/kWh (period-weighted base only, no delivery credit). That matches the model but is URA's own arithmetic, not a bill. 07-02 (`recorder_backfill`, $0.31 for 100.9 kWh) is a data defect. |

**Economic consequence.** In the peak window a kWh exported earns 16.18 c. If it is later needed and imported at
peak, it costs 16.18 + 4.32 = 20.51 c. The round trip costs 4.32 c, not 20.5 c. If the kWh is not needed, the
counterfactual is keeping it for the evening/overnight, worth ≈ off-peak + delivery = 8.67 c. The economically
correct export threshold is therefore:

`export the next kWh while P(it is needed later in the window) < (credit − v_keep) / (peak + delivery − v_keep)`

That gives P* = (16.18 − 8.67) / (20.51 − 8.67) = **0.635** at today's tariff. At a 75 % credit (12.14 c) it gives
**0.293**. In other words, today's tariff makes it worth exporting until there is a ~64 % chance of a later shortfall.
The 1.18 kWh/week cap sits nowhere near that economic boundary.

## Part 2 — Full-summer replay (Jun 1 - Sep 30 2026, 108 replay days = 15.4 weeks)

Method: the real `BatteryStrategy` + `TOURateEngine` at the two git revisions, `git archive`'d into a scratch dir
(builder worktree untouched). I used the committed replay harness unchanged except for: the span set to the full summer;
an export-credit factor; per-day stats; and a DTG OFF→ON counter. Fixture: `ec/b2_full_summer.json` (hourly true
load/solar). Revisions: **as-built** = `eeef55902` (max form, per tick, margin 1.35); **fixed** = `874467657`
(REV 5: stop = max(floor, reserve + need%), computed once per day and held, no re-arm). The **economic** variant used
`874467657` with `export_stop_level` swapped for: stop = max(Export floor, reserve + kWh→% of the (1−P*) quantile of
the trailing-14-day remaining-peak-window net load). That empirical distribution is the forecast-error distribution
around the 14-day mean forecast. The stop is held daily, like REV 5. "Saved" = current-strategy cost − variant cost
over the same days (terminal SOC valued). Current strategy: 0 kWh peak import, mean SOC at 20:00 = 69 %, min 13.9 %.

### Today's tariff (credit = 100 % of import energy rate)

| Variant | $ saved / summer | Peak import kWh | Export kWh (DTG) | Worst-day peak import | Days > 1 kWh | Mean SOC 20:00 | Days ending peak at reserve (≤12 %) | DTG ON events |
|---|---|---|---|---|---|---|---|---|
| As-built, per tick, 1.35 | **104.57** | 254.1 | 3171 | 7.9 | 76 | — | — | **157** |
| Fixed daily, 1.4 | 99.30 | 58.7 | 2621 | 5.5 | 17 | — | — | 108 |
| **Fixed daily, 1.6 (REV 5)** | **92.94** | **29.6** | 2416 | 3.6 | 11 | **24.9** | **21** | 108 |
| Fixed daily, 1.8 | 83.86 | 15.7 | 2196 | 2.2 | 8 | — | — | 108 |
| Fixed daily, 2.0 | 73.66 | 5.3 | 1982 | 1.3 | 1 | 34.9 | 7 | 106 |
| Economic P*=0.635, floor 20 | 103.94 | 195.9 | 3030 | 9.0 | 50 | 13.9 | 64 | 108 |
| Economic P*=0.635, floor 30 | 104.56 | 169.4 | 2986 | 9.0 | 46 | — | — | 108 |
| Economic P=0.30, floor 20 | 101.47 | 62.9 | 2689 | 7.2 | 20 | — | — | 108 |
| Economic P=0.10, floor 20 | 95.67 | 22.1 | 2454 | 5.5 | 8 | 23.8 | 23 | 108 |
| Economic P=0.02, floor 20 | 84.86 | 13.9 | 2218 | 5.2 | 6 | — | — | 107 |

"Min SOC at 20:00" is 10 % (the Enphase reserve) for **every** export variant and 13.9 % for today's strategy. Below
the export stop the battery keeps serving the house down to `reserve_soc`. So the Export floor does **not** protect an
evening/outage reserve; `reserve_soc` does. The columns that discriminate are mean SOC at 20:00 and the count of days
the peak ends at reserve (blank cells: not instrumented in that run).

### Stress: credit cut to 75 % of the import energy rate (both arms re-priced)

| Variant | $ saved / summer | Peak import kWh |
|---|---|---|
| As-built, per tick, 1.35 | **−6.80 (loses money)** | 254.1 |
| Fixed daily, 1.4 | 10.11 | 58.7 |
| Fixed daily, 1.6 | 12.00 | 29.6 |
| Fixed daily, 1.8 | 11.85 | 15.7 |
| Fixed daily, 2.0 | 10.14 | 5.3 |
| Economic P*=0.293 (re-derived), floor 20 or 30 | 9.67 | 61.1 |
| Economic P=0.10, floor 20 | 13.21 | 22.1 |

### What the numbers say

1. **The savings curve has a flat top.** Fixed 1.6 → economic optimum buys $11/summer for +166 kWh peak import and +614
   kWh battery throughput, i.e. **≈1.8 c per extra kWh cycled**. Step by step: 1.6 → P 0.10 earns 7.2 c/kWh, 0.10 → 0.30
   earns 2.5 c, 0.30 → 0.635 earns 0.7 c. Any realistic battery wear cost (several c/kWh) erases the last two steps.
   `PEAK_EXPORT_WEAR_COST_CENTS` defaults to 0 (`energy_const.py:1622`), so the code's wear gate does not see this today.
2. **The as-built and the economic optimum are not safe** in the charter's sense. On 64 of 108 days, P*=0.635 ends the
   peak at reserve, against 21 days for fixed 1.6. Mean SOC at 20:00 is 14 % vs 25 %. The as-built also toggles DTG
   157 times vs 108 (chasing, REV 5).
3. **Robustness picks the middle.** A 25 % credit cut turns the as-built into a net loss and collapses every variant
   to $10-13. Fixed 1.6 / 1.8 and P=0.10 stay at the top of that range. Aggressive settings lose the most when the tariff
   moves.
4. **Fixed 1.6 is close to the efficient frontier.** The quantile stop at P=0.10 beats fixed 1.6 on total $ (+$2.7)
   and total import (22 vs 30 kWh). It loses on worst day (5.5 vs 3.6 kWh) and needs a distribution calculation instead
   of mean × margin. That gain does not pay for the extra ingredient.

## Part 3 — Recommendation

**Is the fixed allowance a false anchor? Yes, as an acceptance criterion.** Peak kWh imported is not a cost or a
safety quantity at PEC's tariff: its net cost is 4.3 c/kWh of delivery + TCOS. Capping it at 1.18 kWh/week rules out
dollars the charter (G2/G3) asks for, and C1 forbids exactly that. Replace it with criteria that measure what matters:

- **R-1 money:** summer cost ≤ current (already `test_season_cost_not_worse`).
- **R-2 robustness:** at an export credit of 75 % of the import energy rate, the revised summer still costs ≤ current.
  This is a real discriminator: the as-built fails it (−$6.80), fixed 1.6 passes (+$12.00).
- **R-3 evening reserve:** fraction of summer days ending the peak at reserve ≤ a stated bound (fixed 1.6: 21/108 ≈ 19 %).
  This is the quantity "safe" should mean. It replaces kWh imported.
- Keep peak import kWh as a **reported** number, not a gate.

**Stop rule to ship: REV 5 as written (fixed daily stop, sum form, margin 1.6, no re-arm).** It has the fewest
ingredients: one forecast, one limit write, one ON/OFF a day. It captures 89 % of the as-built dollars (92.94 vs 104.57)
and the most dollars under the credit-cut stress, with 7× less peak import and a quarter of days ending at reserve
instead of most. Do **not** ship the economic/quantile stop. Park it with this revival trigger: a measured battery
wear cost < 1 c/kWh AND B0 showing the export rate and stop latency hold, or a tariff change that moves P* by > 0.2.

**Margin 1.6** stays the default (Advanced option, range 1.0-2.0). It is now an explicit $-vs-evening-reserve dial,
not an import cap. 1.4 is +$6.4/summer for +29 kWh import and more reserve-ending days. 2.0 is −$19 for a 35 % mean
evening SOC. **Export floor 20 %** stays: it only matters on low-need days, and floor 30 changed nothing material.
It is not an outage reserve. If the operator wants SOC held for outages through the evening, that is `reserve_soc` (or
an evening-reserve knob), a separate decision. Do not raise the Export floor for that purpose.

Small findings to card (no action in this doc):
- TCOS constant 0.019930 → 0.020688 (`energy_const.py:68-72`, `energy_tou.py:408-409`). Tier 1.
- `_export_wear_gate_ok` (`energy_battery.py:5837-5856`) uses the import rate as the export credit (the comment says
  "PEC import = export rate"). That is true today, but it should read `export_rate` from `PEC_TOU_RATES` so a credit cut
  flows into the gate. Tier 1.
- Annual credit expiry: watch June/July credit > base charges. If exports grow, a year-end view of carried credit
  is needed. Not binding today.

**B0 (2026-12-03 13:00) answers that matter for this choice:**
- **Export power (11.5 kW assumed):** scales every $ figure about proportionally. It does not change the ranking.
- **Stop latency / overshoot:** one event per day with the fixed stop. Above ~5 min, set `DTG_STOP_OVERSHOOT_PCT`.
- **Whether the vendor 16:00-19:00 schedule window governs export:** if it does, 19:00-20:00 is self-consumption, the
  fixed stop is conservative, and $ shrink for all variants.
- **Whether self-consumption continues below the limit:** irrelevant to the fixed stop. It only matters for reviving the
  parked per-tick or economic forms.
- Limit step granularity: round up (already in `874467657`).

**Limits of this analysis.** 15-min ticks; no battery power cap; one summer of load. P* uses trailing-14-day
climatology (n=14), so the quantile is coarse. The SOC-at-20:00 columns were instrumented on four runs only. Billed-$
reconciliation was not possible (no bill data since June). Scratch artefacts (not committed):
`/private/tmp/claude-501/-Users-okosisi-Code-universal-room-automation/b0f1b104-7b3f-48a2-939a-2880b7315b1b/scratchpad/econ6/`
(`harness_body.py`, `runner_tail.py`, `out_*.jsonl`).

---

## REV 6a — Adaptive economic stop with a wear term (operator follow-up, 2026-12-02)

Operator lean: an economic stop "changes nothing while staying savings optimized" if rates change. Test: the
break-even shortfall probability is **recomputed from the rates in force**:
`P* = (credit − v_keep − wear) / (peak + delivery − v_keep)`, with peak 16.18 c, delivery+TCOS 4.32 c (tariff),
v_keep 8.67 c, credit 100 % or 75 % of the peak rate. Wear is charged per extra exported kWh. Same harness, fixture
and revision (`874467657`), stop held daily, Export floor 20, full summer of 108 days. "$ saved" is before wear. The
"net @2c" column subtracts 2 c × DTG export kWh, so variants compare on equal wear accounting.

| Credit | Variant | P* | $ saved | Net @2c wear | Peak import kWh | Worst day | Days ending peak at reserve | Mean SOC 20:00 | DTG ON / day |
|---|---|---|---|---|---|---|---|---|---|
| 100 % | Fixed 1.6 | — | 92.94 | 44.6 | 29.6 | 3.6 | 21 | 24.9 | 1.0 |
| 100 % | Fixed 1.8 | — | 83.86 | 39.9 | 15.7 | 2.2 | 11 | 29.9 | 1.0 |
| 100 % | Econ, wear 0 | 0.635 | 103.94 | 43.3 | 195.9 | 9.0 | 64 | 13.9 | 1.0 |
| 100 % | Econ, wear 1 c | 0.550 | 103.54 | 44.6 | 159.2 | 8.4 | 59 | 15.1 | 1.0 |
| 100 % | Econ, wear 2 c | 0.466 | 102.60 | 45.3 | 132.2 | 8.4 | 55 | 16.4 | 1.0 |
| 100 % | Econ, wear 3 c | 0.381 | 101.97 | 46.3 | 101.9 | 8.4 | 45 | 17.6 | 1.0 |
| 75 % | Fixed 1.6 | — | 12.00 | −36.3 | 29.6 | 3.6 | 21 | 24.9 | 1.0 |
| 75 % | Fixed 1.8 | — | 11.85 | −32.1 | 15.7 | 2.2 | 11 | 29.9 | 1.0 |
| 75 % | Econ, wear 0 | 0.293 | 9.67 | −44.0 | 61.1 | 7.2 | 37 | 19.2 | 1.0 |
| 75 % | Econ, wear 1 c | 0.208 | 11.58 | −40.3 | 41.1 | 6.1 | 33 | 20.8 | 1.0 |
| 75 % | Econ, wear 2 c | 0.124 | 13.35 | −36.6 | 24.5 | 5.5 | 25 | 22.9 | 1.0 |
| 75 % | Econ, wear 3 c | 0.039 | 12.37 | −33.1 | 15.3 | 5.5 | 12 | 28.0 | 1.0 |

**Estimator robustness (wear 0; trailing window length):**

| Credit | 7 days | 14 days | 28 days |
|---|---|---|---|
| 100 % ($ / peak import kWh / days at reserve) | 103.89 / 164 / 65 | 103.94 / 196 / 64 | 103.27 / 226 / 68 |
| 75 % | 9.12 / 66 / 37 | 9.67 / 61 / 37 | 8.96 / 72 / 42 |

The dollars barely move with window length (±$0.7). Peak import moves ±30 %. With n=7-28 samples, the tail quantile
behind P* ≤ 0.1 is set by the one or two worst days in the window (at n=14 and P=0.04, it is the max). The estimate is
coarse but self-limiting, because the floor and reserve bound the downside.

**Wear anchor.** The Enphase IQ Battery 5P datasheet gives "Limited warranty >60% capacity, up to 15 years or 6,000
cycles" (datasheet:
https://signaturesolar.com/content/documents/Enphase/Battery/IQ%20Battery-5P-DSH-00010-2.0-EN-US-2023-07-26%20(1).pdf;
also https://www.solarpowerworldonline.com/2023/05/enphase-launches-new-residential-lfp-battery-15-year-warranty/).
That is VERIFIED as a cycle/term figure. No MWh throughput figure was found; that is UNVERIFIED. Read as economics, 15
years × 365 = 5,475 cycles, which is under 6,000. At ≤ ~1 full cycle/day the warranty ends on the calendar, not on
cycles, so the warranty-implied marginal wear of extra export is ≈ 0 c/kWh. Real LFP fade from extra cycling is not
zero, but I could not verify a per-kWh figure. The installed cost per 5P is also UNVERIFIED. So **0-1 c/kWh is
defensible, and 2-3 c is conservative.**

**What the rerun shows.**
1. **Adaptation works in direction but not in amount.** At a 75 % credit the recomputed rule (P* 0.29) earns $9.67, less
   than fixed 1.6 ($12.00), which changes nothing. The rule's own model (v_keep = off-peak + delivery, a 14-day climatology
   quantile) is not accurate enough for its "optimum" to beat a fixed margin. The rule adapts to the rate, but its
   inputs are the error. It beats fixed 1.6 at 75 % only with a 2-3 c wear term, and that is a fitted knob, not an
   economic truth.
2. **At today's rates the economic rule earns about $9-11/summer more** (102-104 vs 92.94). It pays for that with 3-6× the peak import,
   a worst day of 8-9 kWh vs 3.6, and 45-64 days ending peak at reserve vs 21. On equal 2 c wear accounting the two are
   tied (45.3 vs 44.6).
3. **Toggles are not a differentiator.** Every daily-held form is 1.0 ON/day. Only the per-tick as-built was 1.45/day.

**Verdict.** The adaptive economic rule with a wear term is **not** the better single design.
- It does not "change nothing": its correctness depends on two new assumptions the operator would own, v_keep and the
  wear c/kWh.
- At the stressed rate it underperforms the fixed stop unless the wear knob is tuned.
- It roughly triples the days the house enters the evening at reserve.
- Complexity and risk: a per-day empirical quantile over a trailing window, with a tail estimate from ≤28 samples; two
  new knobs (wear, v_keep); a rate read at decision time, which is a new cross-module dependency on the TOU table's
  export rate; and a rare-fire tail behaviour (a worst day of 8-9 kWh) that is hard to observe organically. The fixed
  stop has one knob and one forecast.

The fixed 1.6-1.8 daily stop is already rate-robust in the replay ($12 at 75 %, the top of the range). The cheap way
to get the adaptation the operator wants is to have the **plan gate read the export rate**. `_export_wear_gate_ok` (and
any future export-credit check) should read `export_rate` from `PEC_TOU_RATES`, so that a credit cut below the refill
cost plus wear switches export off altogether. That is one line, and it covers the dangerous case (the as-built loses
money at 75 %); the economic stop only fine-tunes it. Recommendation unchanged: ship REV 5 (fixed daily, 1.6), card the
export-rate read, and park the economic stop with its revival trigger (verified wear < 1 c/kWh and a v_keep measured
from data).

---

## REV 6b — margin decision table (operator rubric, 2026-12-02)

This is the same full-summer replay (108 days, Jun-Sep 2026), REV 5 fixed daily stop at `874467657`, Export floor 20,
reserve 10. Economic rows are for reference only (recomputed P*; wear term 0 or 2 c).

Column definitions:
- **$ saved** is relative to today's strategy at a 100 % credit.
- **@75 %** is the same with the export credit at 75 % of the import energy rate.
- **@1c wear** is $ saved − 1 c × export kWh.
- **Throughput** is battery discharge kWh (AC side) over the summer.
- **Evening cover** is the mean hours the 20:00 SOC could carry the replayed house net load from 20:00 before reaching
  10 %.

| Strategy | $ saved | $ @75 % | $ @1c wear | Export kWh | Throughput kWh | Peak import kWh | Worst day kWh | SOC 20:00 mean / median / p10 / min | Days ≤ 12 % at 20:00 | Evening cover h |
|---|---|---|---|---|---|---|---|---|---|---|
| Today (no export) | 0 | 0 | 0 | 0 | 3396 | 0 | 0 | 69.3 / 71.9 / 47.0 / 13.9 | 0 | 2.57 |
| Fixed 1.4 | 99.30 | 10.11 | 73.09 | 2621 | 3588 | 58.7 | 5.5 | 20.6 / 19.1 / 10.0 / 10.0 | 31 | 0.55 |
| **Fixed 1.6** | **92.94** | **12.00** | **68.78** | 2416 | 3585 | 29.6 | 3.6 | 24.9 / 24.7 / 10.0 / 10.0 | 21 | 0.73 |
| Fixed 1.8 | 83.86 | 11.85 | 61.90 | 2196 | 3576 | 15.7 | 2.2 | 29.9 / 30.0 / 11.1 / 10.0 | 11 | 0.95 |
| Fixed 2.0 | 73.66 | 10.14 | 53.84 | 1982 | 3565 | 5.3 | 1.3 | 34.9 / 34.2 / 13.2 / 10.0 | 7 | 1.16 |
| Fixed 2.2 | 61.94 | 6.67 | 44.38 | 1756 | 3542 | 0.7 | 0.4 | 39.8 / 39.6 / 18.9 / 10.0 | 4 | 1.37 |
| Econ, wear 0 (ref) | 103.94 | 9.67 | 73.64 | 3030 | 3582 | 195.9 | 9.0 | 13.9 / 10.0 / 10.0 / 10.0 | 64 | 0.24 |
| Econ, wear 2 c (ref) | 102.60 | 13.35 | 73.95 | 2865 | 3582 | 132.2 | 8.4 | 16.4 / 11.9 / 10.0 / 10.0 | 55 | 0.36 |

All fixed margins switch DTG on once a day (1.0/day). The as-built per-tick rule was 1.45/day.

**Throughput barely moves (+5-6 % over today) even though 1.8-2.6 MWh is exported.** Energy exported at peak is
energy the battery would otherwise have discharged into the evening house load anyway. So "1 c per exported kWh" is a
heavy over-charge of real wear: the extra cycling is about 150-190 kWh per summer. The @1c column is therefore a
deliberately pessimistic bound.

**Reading the rubric.** Each step of 0.2 in margin costs about $6-12 of summer savings and buys about +5 points of mean
20:00 SOC and about +0.2 h of evening cover. 1.6-1.8 is the flat top of the 75 %-credit column (the rate-change hedge). An
evening margin "on average" of about 25-30 % SOC (0.7-1.0 h of cover) means 1.6 or 1.8. If you want every typical
evening to keep roughly an hour of cover (p10 > 10 %), the answer is 1.8 or above. The economic rule buys about $10 at the
cost of almost all evening margin (median at reserve).

**Does the replay price the whole day? YES.** The cost line runs on every 15-min tick of every period
(`quality/tests/test_ec_strategy_revision_b2_replay.py:162` `while t < end:` →
`:244` `cost += imp * (rate + _DELIVERY) - exp * rate`). That covers the 20:00-21:00 mid-peak, overnight off-peak
imports after the battery hits reserve, and any grid charging (`:214-216`, `imp = gc + max(net, 0.0)`). The end of the
run's remaining energy is credited at off-peak + delivery (`:248`). So the evening and overnight cost of a lower 20:00
SOC is inside every $ figure above.

**Shoulder (Mar-May, Oct-Nov) and winter (Dec-Feb): export is never active, and off is correct.**
- In code: `_summer_peak_hours_left_today` (`energy_battery.py:5817-5835`) only returns hours whose season is
  `summer` and whose period is `peak`. Shoulder and winter have no `peak` period (`energy_const.py:36-66`: off_peak and
  mid_peak only), so the plan predicate is never true. `test_winter_and_shoulder_export_inert` (replay `:276`) asserts
  0 kWh exported.
- Economics: a mid-peak export earns 8.64 c. Replacing that kWh costs off-peak 4.35 c + delivery/TCOS 4.32 c = 8.67 c,
  and ÷ RTE 0.85 = 10.20 c if grid-refilled. That is a loss of 0.03 c/kWh at perfect efficiency and 1.56 c/kWh at real
  RTE, before wear. Solar-sourced energy is no better: kept, it avoids an 8.67 c evening/overnight import, which is
  still above the 8.64 c credit. Exporting outside summer peak loses money on every kWh, so off is correct.

---

## REV 6c — per-forecast drain floor (operator follow-up, 2026-12-02)

**Did the earlier replay vary the class per day? Yes, but with perfect foresight.**
`test_ec_strategy_revision_b2_replay.py:170/172` (at `874467657`) set the Solcast today/tomorrow entities each tick to the
*actual* fixture solar sum. With `solar_classification_mode="automatic"` (`:134`), `classify_tomorrow_solar` /
`classify_solar_day` (`energy_battery.py:2789-2818`, `:3055-3082`) classify it per day against
`SOLAR_MONTHLY_THRESHOLDS` (`energy_const.py:81-94`). So the drain floor (`offpeak_drain_targets` excellent 10 / good 15 /
moderate 20 / poor 30, `:135`) did vary per day, but from actuals, not from the forecast the live code saw.

**This rerun uses the stored forecast.** URA's own `energy_forecast_log` (`pred_solar_kwh`) only starts 2026-11-03, so it
cannot cover summer. I used the same Solcast entities the live code reads, from HA long-term statistics:
`sensor.solcast_pv_forecast_forecast_today` (statistics_meta 26) and `..._forecast_tomorrow` (27), hourly `state`,
2026-05-17..10-01. Each tick reads the value as of the previous completed hour (no lookahead), and the live classifier
code runs on it.
- Coverage: **108/108 days had a stored 20:00 tomorrow forecast. 0 defaulted. 165,888/165,888 tick reads were
  stored, 0 fell back.**
- Tomorrow classes at 20:00: excellent 88, good 11, moderate 4, poor 5, very_poor 0. Automatic mode never returns
  very_poor: `classify_tomorrow_solar` bottoms out at `poor`.

**Does a drain floor above current SOC charge from the grid? No, it only holds** (feature/ec-strategy-b2, read-only).
The off-peak drain branch: `energy_battery.py:8265` `if soc > drain_target` → drain to the target. Otherwise `:8287`
`hold_reserve = int(soc)` → `_result(... reserve_level=hold_reserve)`, with `charge_from_grid` left at its default `False`
(`_result` signature `:8563-8568`). Grid charging comes only from other legs: the R1/R2 pre-window refill floor
(`_r1_floor`, `:8231-8234`), the inclement tick floor (`:8237`), arbitrage CHARGE on a poor target day, and the
summer export-day fill (`_export_fill_applies`, `:4172`, `:5578`).

### Results (108 days; "today" re-run with the same stored-forecast classes: cost $731.78, grid top-up 1,939 kWh)

Gates: mean SOC 20:00 ≥ 30 %; evenings ending ≤ 12 % ≤ 11; worst-day peak import ≤ 3 kWh.

| Strategy | $ saved | $ @75 % | Mean SOC 20:00 (gate ≥30) | Evenings ≤12 % (gate ≤11) | Worst-day peak import (gate ≤3) | Throughput kWh | Export evenings → poor next day | Next-day extra grid top-up kWh / $ | SOC 21:00 mean / p10 | SOC 07:00 mean / p10 | Peak import on a non-export day |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Today (no export) | 0 | 0 | 69.0 ✓ | 1 ✓ | 0.76 ✓ | 3549 | — | — | 45.6 / 17.1 | 11.1 / 10.0 | — |
| **Fixed 1.8** | **85.28** | 13.25 | 29.9 **✗ (by 0.1)** | 11 ✓ | 2.19 ✓ | 3642 | 5 of 108 | 570 / 49.01 | 15.2 / 10.0 | 10.7 / 10.0 | 0 days |
| **Fixed 2.0** | **74.42** | 10.98 | 34.9 ✓ | 7 ✓ | 1.32 ✓ | 3667 | 4 of 106 | 570 / 49.01 | 18.0 / 10.0 | 10.9 / 10.0 | 1 day |
| Econ, wear 0 | 105.70 | 11.32 | 13.9 ✗ | 64 ✗ | 9.02 ✗ | 3596 | 5 of 108 | 593 / 50.94 | 10.5 / 10.0 | 10.2 / 10.0 | 0 days |
| Econ, wear 2 c | 104.35 | 14.89 | 16.4 ✗ | 55 ✗ | 8.38 ✗ | 3598 | 5 of 108 | 589 / 50.62 | 11.0 / 10.0 | 10.3 / 10.0 | 0 days |

How to read the new columns:
- **Next-day extra grid top-up** = the next day's grid-charge kWh/$ in the export arm minus today's arm, summed over the
  days after an export evening. It is *identical* for 1.8 and 2.0 (570 kWh), so it is not caused by how deep tonight's
  export went. It is the export-day fill (operator option A: fill target 100, grid buy bounded by the cap) topping up
  before the next export day. It is already inside "$ saved", because the replay prices the whole day (REV 6b). The
  drain floor itself never buys.
- **Sunrise SOC is unchanged by export.** On the 88 excellent-forecast nights the floor is 10 %, so today's strategy also
  reaches ~10-11 % by 07:00. Export spends energy that would have been drained overnight anyway. The evening (20:00-21:00)
  is where the reserve difference lives.
- **Poor days after export are rare** (4-5 evenings). On those nights the floor is 30 %. The battery holds rather than
  buys, and the export stop at 1.8/2.0 leaves 30-35 % on average at 20:00.
- **Non-export-day peak import:** 0-1 day in every variant, so export does not leak peak import into the following day.

**Rubric verdict.**
- **Fixed 2.0 passes all three gates:** $74.42 (the class-realistic rerun gains about $0.8 over REV 6b).
- **Fixed 1.8 misses the mean-SOC gate by 0.1 point** (29.9 vs 30) and passes the others, at +$10.86/summer over 2.0.
- **The economic stop fails all three gates** at either wear setting.
- If the 30 % gate is a hard line, ship **2.0**. If "about 30 %" is the intent, 1.8 is the dollar-better pass. A
  margin between 1.8 and 2.0 (e.g. 1.85) would clear the gate. That needs one more run; I did not run it.

---

## REV 6d — harness reconciliation (2026-12-02)

The builder's committed replay (`feature/ec-strategy-b2` @ `81d5363da`, `test_ec_strategy_revision_b2_replay.py` +
`fixtures/b2_full_summer.json`) at margin 2.0 reported: $77.18 saved, $17.06 at a 75 % credit, worst day 1.41 kWh, mean
SOC at 20:00 29.4 %, 17 evenings ≤ 12 %, and for today 63.3 % / min 10.0. REV 6b/6c reported $73.66, 34.9 %, 7 evenings,
and today 69 % / min 13.9. I ran my runner against THEIR revision and THEIR fixture (archived read-only), recording
both snapshot definitions in the same run. Their numbers reproduce exactly.

| Candidate cause | Finding |
|---|---|
| Fixture | **Not a cause.** `cmp` of my `b2_full_summer.json` and theirs: byte-identical (same 170 gap-filled hours). |
| Capacity / RTE / grid kW / delivery | **Not a cause.** Same harness constants (40 kWh, RTE 0.85, 15 kW, 0.0425). |
| Forecast class inputs | **Not a cause.** Both use per-day class from the fixture's actual solar (`:170/172`). REV 6c's stored-Solcast run was a separate sensitivity. |
| "At reserve" threshold | **Not a cause.** Both use SOC ≤ 12 % (theirs: `10 + _AT_RESERVE_SLACK_PCT`). |
| **20:00 snapshot definition** | **Cause of ALL the SOC differences.** Mine is read at the START of the 20:00 tick (before its physics), i.e. the SOC at the instant peak ends. Theirs (`_run`, after the physics block: `if t.hour == 20 and t.minute == 0 ... soc_at_20.append(e / _CAP_KWH * 100.0)`) is read AFTER the 20:00-20:15 tick has discharged into the house, i.e. the SOC at **20:15**. The same run at `81d5363da`, margin 2.0, gives **pre-tick 34.8 % / 7 evenings, post-tick 29.4 % / 17**. For today: pre 69.3 / min 13.9, post 63.3 / min 10.0. 15 minutes of mid-peak house load (~2-2.5 kWh ≈ 5-6 points) explains the whole gap. |
| **Code revision** | **Cause of ALL the $ and worst-day differences.** `874467657` → `81d5363da` changes: TCOS 0.020688, wear gate reading the export rate, held stop re-raised by live floors (D-MED-2), the A-LOW-3 tally fix, and the **D-LOW-2 grid-cap margin** (`energy_battery.py` `_result`: stop export-day grid charging at `_xcap − one decision tick at BATTERY_MAX_CHARGE_KW`). The harness does not set `_decision_interval_min`, so the default is 5 min: 30.72 kW × 5/60 / 40 kWh = **6.4 SOC points lower export-day grid fill**. Isolation at `81d5363da` with only `BATTERY_MAX_CHARGE_KW` patched to 0 (margin off) returns exactly **$73.66 / $10.14 / worst 1.32**, the REV 6b figures. So the D-LOW-2 margin alone accounts for +$3.52 (+$6.92 at 75 %) and the worst-day 1.32 → 1.41. It buys less off-peak grid before export days and leaves 20:00 SOC unchanged (29.5 vs 29.4 post-tick). |
| R2 evening sizing lowering pre-peak fill in summer | **Not a cause** in this delta. The R2 code is unchanged between the two revisions (only the A-LOW-3 tally display value changed), and the isolation above leaves no residual. |

**Which numbers are right for the operator's rubric.**
- **Dollars and worst day: use `81d5363da`** (the code that will ship). REV 6b/6c dollar figures are about $3.5 low at
  2.0.
- **SOC at 20:00: use the PRE-tick read** (the SOC at the instant the peak window ends). The operator asked for
  "battery margin on summer evenings" measured at the end of peak, and the 30 % gate was set while reading REV 6b's
  pre-tick column. The builder's post-tick read is the 20:15 SOC. It is not wrong, but it measures a different moment, so
  the same 30 % gate is about 5 points stricter under it. The builder's strict-xfail
  `test_full_summer_evening_reserve_gates` resolves by moving the `soc_at_20` append ABOVE the physics block (a test-only
  edit). Then 2.0 passes.

### Full rubric at the correct harness (`81d5363da`, committed fixture, 108 days)

Four gates:
- **G1:** mean SOC at 20:00 ≥ 30 %.
- **G2:** evenings ≤ 12 % on ≤ 10 of 108.
- **G3:** worst-day peak import ≤ 3 kWh.
- **G4:** revised costs no more than today at a 75 % credit ($ @75 % ≥ 0).

| Margin | $ saved | $ @75 % (G4) | Export kWh | Throughput kWh | Peak import kWh | Worst day (G3) | SOC 20:00 pre-tick mean / median / p10 / min (G1) | Evenings ≤12 % pre (G2) | SOC 20:15 (post) mean / evenings ≤12 % | Evening cover h | DTG ON/day | All 4 gates (pre-tick) | All 4 gates (post-tick read) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Today | 0 | 0 | 0 | 3396 | 0 | 0 | 69.3 / 71.9 / 47.0 / 13.9 | 0 | 63.3 / 2 | 2.57 | 0 | — | — |
| 1.8 | 87.71 | 19.01 ✓ | 2170 | 3549 | 16.5 | 2.83 ✓ | 29.9 ✗ / 30.0 / 11.1 / 10.0 | 11 ✗ | 24.8 / 28 | 0.95 | 0.99 | ✗ | ✗ |
| **2.0** | **77.18** | **17.06 ✓** | 1954 | 3535 | 5.7 | **1.41 ✓** | **34.8 ✓** / 34.2 / 13.2 / 10.0 | **7 ✓** | 29.4 ✗ / 17 ✗ | 1.16 | 0.97 | **✓** | ✗ |
| 2.1 | 72.00 | 16.12 ✓ | 1840 | 3531 | 2.9 | 0.95 ✓ | 37.4 ✓ / 37.1 / 16.9 / 10.0 | 6 ✓ | 31.8 ✓ / 14 ✗ | 1.26 | 0.97 | ✓ | ✗ |
| 2.2 | 66.32 | 14.63 ✓ | 1727 | 3513 | 0.7 | 0.39 ✓ | 39.7 ✓ / 39.4 / 18.9 / 10.0 | 4 ✓ | 34.1 ✓ / 12 ✗ | 1.36 | 0.95 | ✓ | ✗ |
| 2.4 | 55.68 | 11.46 ✓ | 1521 | 3506 | 1.8 | 1.17 ✓ | 44.4 ✓ / 43.8 / 21.7 / 10.0 | 1 ✓ | 38.6 ✓ / 7 ✓ | 1.55 | 0.88 | ✓ | ✓ |

**Verdict.**
- With the end-of-peak (pre-tick) read, the read the gates were set on, **2.0 is the lowest margin passing all four
  gates**: $77.18/summer, $17.06 at a 75 % credit, worst day 1.41 kWh, mean 34.8 %, 7 evenings at reserve.
- If the operator instead means "SOC after the first 15 minutes of the evening" (post-tick), the lowest passing margin is
  **2.4** ($55.68). Its binding gate is G2 (2.2 has 12 evenings).
- This is a definition choice for the operator, not a harness error. The code, fixture and inputs agree once both reads
  are taken from the same run.
