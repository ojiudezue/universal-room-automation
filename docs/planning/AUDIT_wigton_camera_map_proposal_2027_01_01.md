# Wigton outdoor camera map: proposal for the operator to confirm

Card: CAMERA-MAP-PER-HOUSE-AUTO-1. Measured 2027-01-01 at 02:02 CST, read-only. Nothing in URA was changed.

## Proposed neighbours (tick or strike)

| # | Pair | Hand-offs in 90 s | Expected by chance | Direct next sighting | Typical gap |
|---|---|---|---|---|---|
| 1 | Balcony Driveway and Front Doorbell | 385 | 40 | 250 | 25 s |
| 2 | Balcony Driveway and Right Front | 328 | 60 | 202 | 21 s |
| 3 | Right Front and Upstairs Balcony | 224 | 27 | 174 | 18 s |
| 4 | Right Front and Front Doorbell | 276 | 46 | 143 | 35 s |
| 5 | Balcony Driveway and Upstairs Balcony | 195 | 22 | 105 | 12 s |
| 6 | Front Doorbell and Upstairs Balcony | 130 | 17 | 49 | 25 s |
| 7 | Backyard and Back Gym | 40 | 0 | 28 | 19 s |
| 8 | Outdoor Kitchen and Backyard | 34 | 1 | 19 | 38 s |
| 9 | Right Front and Right Side | 21 | 1 | 11 | 33 s |
| 10 | Back Gym and Right Side | 14 | 0 | 10 | 15 s |

Read as a shape: the front is one cluster (Right Front, Balcony Driveway, Front Doorbell, Upstairs Balcony), the back is
a chain (Outdoor Kitchen, Backyard, Back Gym), and Right Side joins the two.

## Questions the data cannot settle

- **Left Side:** only 5 sightings in 11 days, so no neighbours are proposed. Which cameras is it next to?
- **Front Doorbell and Outdoor Kitchen:** 51 hand-offs against 15 by chance, 47 s apart. Is there a direct path, or do
  people walk through the house? Left out for now.

## How it was measured

- Source: Wigton's Home Assistant recorder, 2026-12-21 to 2027-01-01 (10.8 days), the nine UniFi Protect
  person-detected sensors. Cameras were resolved through the entity and device registries, not by name.
- Hand-off: a person sighting starts on one camera and another starts on the second camera 2 to 90 seconds later, in
  either direction. One sighting can count in several pairs.
- Chance: the same count with one camera's times moved by 1, 2 and 3 days each way, averaged.
- Direct next sighting: the second camera is the very next one to see a person.

Limits: detections are not identities, so two people on two cameras at once count as a hand-off. The family was coming
and going, so pairs near the front door carry most of the data. Right Side has only 15 sightings.

## Check against a known answer

The same method on Madrone's last 7 days, compared with the map the operator validated there: every pair with at least 10
hand-offs and 3 times chance was a real neighbour (7 of 7). It found 7 of the 13 map pairs among the ten cameras that saw
anyone. So a listed pair can be trusted more than a missing one: quiet cameras simply have too little data. Below 10
hand-offs it also picked up wrong pairs, which is why Left Side gets no proposal.

Scripts: `scripts/probes/camera_handoff_probe.sql` and `scripts/probes/camera_handoff_probe.py`.
