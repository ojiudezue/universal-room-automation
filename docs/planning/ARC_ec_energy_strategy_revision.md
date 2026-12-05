# ARC: Energy strategy revision (charter + map)

Marked ambitious by operator 2026-12-01: "make this a legitimate arc and drive to finish it asap. Not dribble.
And put in a drift check every 3 turns to accomplish it. And don't spawn frivolous cards that could be folded in."

Plan (build spec): `PLANNING_ec_energy_strategy_revision.md` (Tier 3, approved 2026-12-01).
Parent card: EC-WINTER-PREPEAK-DRAIN-WASTE-1. All arc work folds into it or its one child; no new cards.

## Goals (operator, verbatim)

- G1 "preserving battery after peak depending on threshold left is key."
- G2 "export more aggressively in the summer during peak to gain the arbitrage ... when safe to do so. Ie we
  know battery threshold + exports will still cover peak rates safely."
- G3 "The main objective is energy savings first." (wear is secondary)
- G4 "We have to make sure the recommended changes work for all seasons." / "adjust the energy strategy once
  even if we have to have tou branches to it"
- G5 "make sure the other parts of energy do not get worse"
- G6 Knobs in the plan; "Should reserve soc float per season?" (answered D-3: no)

## Hard constraints

- C1 "Don't want a false anchor or restriction to the core algo."
- C2 No Enphase TOU mode: "we sacrifice our algo for theirs. Unless we switch to it when we need it and back."
- C3 Peak guarding must hold (operator-approved 2026-12-02, REV 6 rubric replaces the fixed import bound): summer cost not
  worse than no-export at 100% and at 75% export credit; mean SOC at 20:00 >= 30%; evenings ending at the floor <= 1 in 10;
  worst-day peak import <= 3 kWh. Export safety margin 2.0.
- C4 One controller writes the battery ("It should run one algo").
- C5 No HA restart while the house sleeps.

## Non-goals

Strategy selection per home (portability) — folded onto the parent as `followon_strategy_profile`, after arc close.

## Arc map

| Step | Serves | Status |
|---|---|---|
| Build 1: R1 + R2 + buffer seam | G1 G3 G4 G5 | shipped v5.108.45; validated live 12-02 (held 39, no refill, covered 05-09) |
| B0: supervised DTG export test | G2 C3 | ran 12-04 17:05: export 13 kW beyond load, limit stops it (≤1 min), arm ~3 min, vendor window governs, NO self-consumption below the limit while the window is open (disarm at stop is load-bearing). Mid-window OFF → resume: v3 on 12-05 17:03 |
| Build 2: R3b export + evening sizing + RTE + merges + docs | G1-G6 C3 | shipped v5.108.46 (12-03); restore-state hotfix v5.108.47/48 (12-04), validated live |
| Docs: docstring `energy_battery.py` export claim, manual §2.1, NET_TOMORROW_MODEL line | G5 | with Build 2 |
| R2 zero-fire trip-wire (forecast-missing → NM) | G5 | with Build 2 |
| RTE: measured 0.855 ex-standby; per-home setting (0.85) + monthly measure-and-warn | G3 | in Build 2 (operator 12-02: no follow-ons) |
| R2 margin 1.2 -> 1.4 (174-day replay) + shortfall trip-wire | G1 G3 | live knob set 12-02; default + trip-wire in Build 2 |
| ura-v8 dashboard: fix cards on removed/merged entities + strategy/efficiency/export cards | G5 | staging 12-05 (review before save) |
| Turn-on: Enphase DTG schedule 16:00-20:00 + URA DTG entities (options) + Summer Peak Export ON | G2 | after v3 passes (operator 12-03: "if everything passes, turn it on") |
| Supersession / consumer-gap audit | G5 | running 12-05 |
| Nightly counterfactual scoring | G3 G4 | CUT (operator 12-02): one-shot report docs/reports/ec_strategy_scoring_v1_2026-12-02.html |

## Drift checks

Every 3 operator turns and at each milestone: table `operator said | drift | correction | status`.
