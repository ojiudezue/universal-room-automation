# Arc sequence — 2026-12-20 (operator stepped away)

Operator order, verbatim: "Wigton first, Garage and Training mode next in that order." Standing: "drive to finish each
time even if I interrupt with new ideas", "I want it done without sharding and done well", "start a drift check and
correct against deferral and sharding that is unnecessary and causes card sprawl". Prompt decisions go to the operator
over WhatsApp and iMessage (operator 2026-12-20).

Status marks: [x] done · [~] running · [ ] queued · [op] waiting on the operator or household.

## A. Wigton

| # | Item | Card | Status |
|---|---|---|---|
| A1 | Charger-only energy profile: build, 3 reviews + mutation, fix-up, full-suite name-diff, my own golden + mutation check, README, deploy, Madrone unchanged check, enable EC at Wigton (charger slot A, rate plan none), confirm zero commands | WIGTON-EVSE-EVIQO-1 | [~] fix-up running |
| A2 | Tonight 23:30: first dark Laundry entry turns the light on; house reaches sleep | WIGTON-URA-REENABLE-1 | [ ] due 23:30 |
| A3 | Heating/cooling at Wigton: after Omonele marks the thermostat section done; decide winter pre-heat (fixed 05-06 window) and per-zone heat numbers for that house | WIGTON-URA-REENABLE-1, DPM-PER-ZONE-HEAT-1 | [op] |
| A4 | People and places: household installs the app with background location | WIGTON-PEOPLE-PLACES-1 | [op] |
| A5 | Dashboard imagery: visual check (browser extension disconnected) | V9-WIGTON-IMAGERY-1 | [op] look |

## B. Garage (one completion cycle, no new cards)

| # | Item | Status |
|---|---|---|
| B1 | Camera vehicle evidence counts only from exterior cameras (an interior camera or laser sees the car only after the door opens) | [ ] |
| B2 | Open on early evidence with no Bluetooth wait: GPS approach, zone-triggered high-accuracy location, in-car signal; Bluetooth is a last resort | [ ] |
| B3 | Omonele's shut-by-time daily close through `request_close(D, "schedule")` (folded from GARAGE-CLOSE-BY-TIME-1) | [ ] |
| B4 | Wigton enablement steps for when the ratgdo32 disco is fitted (config only) | [ ] |
| B5 | Plan → 2 plan reviews + framing G → build → 4 reviews → operator checkpoint → deploy → live check | [x] plan (3 reviews FIX-PLAN → rev 2, 8ff016f30) [x] B0 probe (AUDIT_garage_completion_b0.md) [x] build approved [ ] build (Fable, operator OK 12-20) [ ] reviews [ ] checkpoint [ ] deploy |

Card: GARAGE-ARRIVE-DEPART-AUTO-1.

## C. Training (after B's plan is out) — plan rewrite dispatched 12-20 in parallel with the garage build

Rewrite `PLANNING_decision_training_mode.md` as one clean doc: setup calibration (day-0 fit from the house's own
history, a few guided steps, run-on re-fit, guard rail instead of a graduation gate), opt-in only where a number truly
varies by house; garage open threshold first; rework the URA Training dashboard to show setup progress. Card:
DECISION-TRAINING-MODE-1 (TRAINING-DASHBOARD-1 folded in).

## D. Side items

| Item | Card | Status |
|---|---|---|
| Hallway camera ghost: measured (one camera, today only, no actuator cost → no new URA code); temporary doorway mask applied 18:10; verify 12-21 11:00; remove on return | CENSUS-STATIONARY-CAMERA-PHANTOM-1 | [x] mask on, [ ] verify, [ ] remove on return |
| Energy function isolation: re-check the residual at the charger ship; close if nothing matters | EC-FUNCTION-ISOLATION-1 | [ ] at A1 ship |

## Drift check 2026-12-20 18:05

| Operator said | Where it drifted | Correction | Status |
|---|---|---|---|
| "done without sharding and done well" (garage) | Garage card sat in shipped_organic with a stale "approve deploy" next while three charter pieces (exterior-only vehicle evidence, early-evidence open, shut-by-time) were unbuilt; shut-by-time was a separate inbox card | One completion cycle on the garage card; GARAGE-CLOSE-BY-TIME-1 folded in and closed | fixed |
| "training is setup... we win no trophies by running training" | TRAINING-DASHBOARD-1 sat in review showing the old graduation-gate model as its own card | Folded into the training rewrite; card closed | fixed |
| "Auto is fine" (vacation) | VACATION-MODE-FRAGILE-1 sat in investigating, implying work | Parked with the operator's words and a revival trigger | fixed |
| Card sprawl | LOCK-REGIME-CONTEXT-UNMARKED-1 in inbox with no consumer now that training is opt-in for hard questions | Parked with trigger | fixed |
| Card sprawl | EC-FUNCTION-ISOLATION-1 largely delivered by the charger-only build | Linked to the charger card; disposed at that ship | fixed |
| Parsimony on new code | Camera ghost fix could have become a new house-state rule | Measure first; mask only if new, removed on return | holding |
| Drive to finish | Nothing parked silently; A3/A4/A5 wait on the household, named above | — | zero drift |

Tooling note: the card patch helper silently ignored an `append` key, which dropped two refinement lines on
CENSUS-STATIONARY-CAMERA-PHANTOM-1; restored in this pass.

## Drift check 2026-12-20 20:30

| Operator said | Where it drifted | Correction | Status |
|---|---|---|---|
| "press to not need [the Bluetooth wait] ... or the magic evaporates" | Garage plan rev 1 filed the ~half of arrivals that wait for Bluetooth as a residual | Rev 2: explicit pick T11, location levers as deliverables, 60% target + trip-wire | fixed |
| "we win no trophies by running training" | Garage plan rev 1 kept auto-open behind the retired 21-day / 30-hit gate | Rev 2: auto-open live at default threshold from the turn-on action (T12) | fixed |
| "Don't fuck up ura with this" | Plan said attach iCloud3 trackers to each person, which would change HA's own home/away for every coordinator | Builder told: link inside URA's person profile, leave person.* alone | fixed |
| Charger "drive to finish" | Charger release went through 3 fix rounds (battery-house turn-on mid grid-charge found by the 4th review) | Fixed 5fa536f75; full-suite run pending, then ship tonight | in progress |
| Training next, in order | Training waited serially behind the garage build | Plan rewrite dispatched in parallel (planning only; no code collision) | fixed |
| Registry, not names | v9 generator hand-maps iCloud3 trackers to people (house.py:31) | Derive from the new profile field after the garage ship; noted on the garage card | queued |

## Status reconcile 2026-12-21 18:06 (operator asked "have you finished the arc")

| # | Item | Status now | Evidence |
|---|---|---|---|
| A1 | Charger-only energy | [x] shipped v5.109.1; 12-21 Wigton switched to the bill rate (flat 13.8c, rate_file) with charge-by-rate off | WIGTON-EVSE-EVIQO-1 |
| A2 | Dark Laundry entry + sleep | [x] PASS 12-20 night (three dark entries lit within 1-2 s; sleep 23:00:35) | WIGTON-URA-REENABLE-1 check_2026_12_21_overnight |
| A3 | Wigton heating/cooling | [op] Omonele's thermostat section | WIGTON-URA-REENABLE-1 |
| A4 | Wigton people + places | [op] phone steps | WIGTON-PEOPLE-PLACES-1 |
| A5 | Wigton dashboard imagery | [op] look on a phone | V9-WIGTON-IMAGERY-1 |
| B1-B3 | Exterior-only vehicle evidence, early open, shut-by close | [x] v5.109.2 | README_v5.109.2 |
| B4 | Wigton garage enablement steps | [x] RUNBOOK_wigton_ura_reenable.md Stage 3b; [ ] step 5 still has the pre-one-step manual in-car pick, simplify | runbook |
| B5 | Build, reviews, deploy, live check | [x] v5.109.2 + simplicity v5.109.4 + car count v5.109.5, fixes v5.109.6/7, live-validated 12-21; [op] real drives after return (due 2027-01-02) | GARAGE-ARRIVE-DEPART-AUTO-1 |
| C | Training as setup | [x] v5.109.3 shipped; [~] S0 lights-on probe dispatched; [ ] D5 setup dashboard (operator: do it when finishing training) | DECISION-TRAINING-MODE-1, TRAINING-CANDIDATES-1 |
| D | Hallway camera ghost | [x] no detections since the mask; [ ] remove mask on return (due 2027-01-02) | CENSUS-STATIONARY-CAMERA-PHANTOM-1 |
| D | Energy function isolation | [ ] dispose now | EC-FUNCTION-ISOLATION-1 |
| new | Wigton Energy tab | [~] builder running | V9-WIGTON-ENERGY-TAB-1 |
| new | Energy switch reverts to on after a reload | [~] builder running | EC-SWITCH-RESTORE-ON-RELOAD-1 |

Drift: the arc doc itself went stale for a day (last reconcile 12-20 20:30) while B and C shipped; two shipped cards (GARAGE-ONE-STEP-TURN-ON-1, DECISION-TRAINING-MODE-1) still carried pre-ship "next" text. Corrected in this pass.

## Status reconcile 2026-12-21 20:05 (operator: "Be sure to finish the arc")

| # | Item | Status now |
|---|---|---|
| A1 | Charger-only energy | [x]; live reload bug flipped charge-by-rate ON at 19:01, restored by hand; fix v5.109.8 in final full-suite run |
| A3 | Wigton heating/cooling | [~] enable rolled back 19:02 (ecobee comfort-select gap); Tier-3 plan reviewed + revised (PLANNING_ecobee_hold_and_per_zone_heat.md); Build 1 (range hold) building as v5.109.9; Build 2 (per-zone, Master Suite) next; then re-enable + regenerate dashboard |
| A4 | Wigton people + places | [op]; Omonele app location confirmed working; madroneair removed from person.omonele |
| A5 | Wigton dashboard | [x] Energy+Car merged, Climate tab built, 3 car photos; [op] look on a phone |
| B4 | Runbook step 5 | [x] rewritten to the one-step turn-on |
| C | Training D5 setup dashboard | [ ] next free slot (operator: when finishing training; training shipped, S0 done) |
| D | Energy function isolation | [x] disposed done (independent switches exist; pre-heat residual covered by switch 28) |
| D | Ghost mask removal / real garage drives | [op] on return, due 2027-01-02 |

Drift check: none against the operator's words. Two reviews caught real bugs before ship (reload poll bypass; snapshot scope). Card sprawl: no new cards this round (findings folded onto existing cards).
