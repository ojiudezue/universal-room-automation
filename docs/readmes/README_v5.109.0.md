# v5.109.0 — Garage auto-open for arriving people, decision training mode, and the garage close fixes

**Cards:** GARAGE-ARRIVE-DEPART-AUTO-1 (Tier 3), DECISION-TRAINING-MODE-1 (Tier 3, built in the same arc).
**Plans:** `docs/planning/PLANNING_garage_arrive_depart.md` (rev 2 + operator amendment + Amendment 2 + review amendments),
`docs/planning/PLANNING_decision_training_mode.md`. Probes: `AUDIT_garage_d0_t0_probe_2026_12_20.md`,
`AUDIT_garage_sensor_chatter_2026_12_20.md`. Review record: `docs/reviews/code-review/v5.109.0_garage_arrive_depart.md`.

## Why

Operator 2026-12-20: open the garage for an arriving resident with nothing pressed, close it when they leave, and close an
empty garage. "I think the phone will be all we have in some cases... Each weak but all together gives high confidence...
calculate the probabilities of false positive if we layer these... specify the minimum signal necessary (with a default)."
"We have to set a reasonable default. Maybe measured per house during training mode. We don't want operators to have to
guess." "Training mode is a feature by itself." "We solve this through detecting false opens and closing quickly. False
negatives we deal with by having a fail safe, ie a button that says I'm arriving... 'I think you're arriving. True?'"
"Done without sharding and done well... get to done and measure after and adjust."

Identity model: the arrival producer emits an **F5** fact (P is arriving at door D, graded) and consumes **F1** (the person
and their own trackers). Auto-open is an **access-class consumer**: it never opens on camera evidence alone, and its policy
lives in the consumer, not the producer.

## What

### Garage closing (D1 empty-garage close, D2 departure close)
- **Empty-garage close:** a door open with nobody in the garage closes after `GARAGE_EMPTY_CLOSE_MIN` (5 min) when a
  still-capable input exists, or `GARAGE_EMPTY_CLOSE_MIN_MOTION_ONLY` (20 min) when the only healthy input is motion (the
  opener's own motion counts). Prerequisites (Amendment 2): door state from the opener entity, one healthy occupancy input,
  the opener's photo-eye. Cameras and BLE are not required. A garage with no healthy input asks instead of acting: one
  notification per open episode with a **Close** action.
- **Departure close:** a person leaving with the door open closes it after `GARAGE_DEPART_CLOSE_S` (60 s).
- **One command path:** every URA garage open or close goes through `_issue_garage_command`
  (`security_garage_auto.py`), which checks door health, the per-door in-flight lock, the read-back window (30 s plus the
  opener's own Closing Delay, capped at 300 s), and re-checks every gate after its last await. The security sweep and the
  lockdown close are routed through it. A lockdown close refused only because a command was in flight retries once.
- **Chatter fix:** motion from the opener's own device (registry device_id) is exempt from the chatter detector, so a busy
  but real opener motion sensor is not thrown out.
- Kill switch: `switch.ura_security_garage_auto_close` (default on).

### Arrival confidence (D3) and auto-open (D4)
- **Producer** (`arrival_approach.py`, person layer): fuses independent evidence groups with likelihood ratios, at most one
  per group, one phone-GPS value per person: approach inside `AUTO_OPEN_APPROACH_RADIUS_M` (1500 m) at driving speed,
  in-car signal (phone car Bluetooth, Android Auto/CarPlay, activity in_vehicle, a Shortcut toggle), house BLE edge, garage
  vehicle detection. Acts on nothing.
- **Auto-open** fires only when ALL hold: the auto-open switch is on, the person is on the allowlist (empty by default, so
  nothing opens until the operator adds someone), training has graduated or the operator accepted a threshold, the score is
  at or above the learned threshold, the minimum-signal rule is met (default `in_car`), the house is not in sleep or vacation,
  no security alert or recent lockdown, no lockout, and it has not already opened for this episode.
- **Ask prompt:** a score in the band just below the open threshold sends "I think <name> is arriving. True?" with Yes/No.
  Yes opens (still gated), and both answers train the model.
- **Fail-safe:** `button.ura_garage_im_arriving_<person>` per allowlisted person opens through the same gates without
  needing graduation (a human asked), and counts as a missed arrival.
- **False opens close fast:** with a confirm entity configured, a URA open with no entry closes after `AUTO_OPEN_NO_ENTRY_S`
  (180 s) and is labelled false. Without one, the episode ends "unconfirmed" and the training page asks for a confirm sensor.

### Decision training mode (T1-T3, Coordinator Manager)
- `decision_calibration.py`: a generic calibrator any access decision can register with. It labels outcomes (hit, false,
  miss, unconfirmed) from the ledger of URA commands (a URA command within 30 s plus the opener's delay, or a URA write
  context, is never a human label), keeps per-group likelihood tables seeded from Madrone's prior
  (`DECISION_PRIOR_GARAGE_OPEN_V1`), and computes the threshold that meets the operator's tolerance.
- The one number the operator owns: **target false opens per month** (default 1.0). Graduation needs
  `TRAINING_MIN_POSITIVES` (30) hits, `TRAINING_MIN_SUBJECT_POSITIVES` (8) per person, `TRAINING_MIN_DAYS` (7), recall at
  least 0.5, and at least 0.80 confidence the target is met. At `TRAINING_MAX_DAYS` (21) without graduation it declines and
  pages the best operating point it found, with Accept / Keep training / Off buttons.
- `sensor.ura_decision_training` shows state, counts and the learned threshold.

### Surfaces
- Numbers: open confidence override (0 = use learned), ask confidence, approach radius, no-entry seconds.
- Switches: `switch.ura_security_garage_auto_close`, `switch.ura_security_garage_auto_open`.
- Security options: auto-open people, in-car sensors, confirm sensors, required evidence, target false opens per month.
- All new option keys are read live and are on the reload-suppress list (no integration reload on change).

## Tier 3 review

Five framing-disjoint reviews (A local, B lifecycle, C per-site mutation, D adversarial completeness, G goal fidelity), one
fix-up round (18 findings, `6eb897c9f`), then a guard fix-up (`e970a6bd7`) after the full suite caught 10 guard regressions
(own-entity id construction, a Bug Class #34 shadow import, reload-suppress scope, person-awareness ratchet). Details in the
review record. Two HIGH defects were in the plan's own label definitions (a driver closing the door behind them was a false
open; the no-entry close ran without a confirm sensor) and were amended in both plans.

## Known limits
- A no-entry close timer does not survive an HA restart; the empty-garage close covers that door.
- The person list for the departure close is read at setup; a new person needs a Security Coordinator reload.
- A room rule that runs an operator-built scene containing a garage open bypasses the gates (pre-existing, accepted).
- Camera car recognition (model, colour, plate) is parked; "car recognised" is the phone being in the car.
- The daily scheduled close (GARAGE-CLOSE-BY-TIME-1) is a separate card.

## Validated 2026-12-20 (post-restart, both houses on v5.109.0)

| Criterion | Result | Evidence |
|---|---|---|
| Training sensor present, garage_open registered | PASS | Madrone `sensor.ura_decision_training` = 1, attrs `decisions.garage_open.state = training`, threshold None, table_version 1, all counts 0. Wigton = 0, `decisions: {}` (no garage configured: pure no-op, as designed) |
| Kill switches present and on; allowlist empty so no URA open can fire | PASS | `switch.ura_security_garage_auto_close` on, `switch.ura_security_garage_auto_open` on at both houses; no `button.ura_garage_im_arriving_*` exists (no allowlisted person yet) |
| No setup failure / UnboundLocalError | PASS | `ha core logs`: 0 URA ERROR/Traceback lines since boot at Madrone and at Wigton; all URA entries loaded (Madrone 50, Wigton 22) |
| Garage A opener motion no longer flagged as chattering | PENDING (organic) | Needs a day of opener motion; check the chatter notices for the GDO blaQ motion entity after 12-21 |
| Next URA garage close goes through the helper and is not labelled human | PENDING (organic) | First sweep / empty-garage close after restart; read the decision log reason + training ledger |
