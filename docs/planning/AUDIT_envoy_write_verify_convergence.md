# AUDIT: do alerted Envoy write-verification divergences and generator runs settle by themselves? (D7a)

Cycle: NM alerts cycle 1 (`PLANNING_nm_alerts_cycle1_noise_and_no_void.md` D7a). Read-only probe, 2026-12-23, Madrone
(`ssh ha`). Scripts were one-shot `ssh ha "python3 -" < script` reads of the URA DB (`notification_log`,
`anomaly_log`, `ura_activity_log`) and the HA recorder. Loki was not needed: the recorder and `anomaly_log` answered
the question.

## Entities (resolved from the Coordinator Manager options, never by name)
| Role (options key) | Entity |
|---|---|
| `energy_cloud_charge_from_grid_oracle_entity` | `switch.iq_battery_hacs_charge_battery_from_grid` |
| `energy_cloud_reserve_oracle_entity` | `number.iq_battery_hacs_battery_reserve` |
| `energy_charge_from_grid_entity` (local witness) | `switch.enpower_482348004678_charge_from_grid` |
| `energy_generator_entity` | `sensor.generac_2325624_status_2` |
| `energy_grid_enabled_entity` (`_grid_outage_active` reads it) | `switch.enpower_482348004678_grid_enabled` |

Recorder retention: the oldest oracle row is 12-15 05:00 local. Events before that have NM and `anomaly_log` rows only.

## Write verification: per event (local time, CST)
| First NM row | Title | Commanded | Oracle after the alert | Converged on its own? |
|---|---|---|---|---|
| 11-23 13:28 | Battery command churn: reserve_soc | (count alert) | n/a | n/a |
| 11-24 14:48 | not applied: charge_from_grid | on | no recorder history | unknown |
| 11-24 14:53 | reverted: charge_from_grid | on | no recorder history | unknown |
| 12-05 15:01 | not applied: charge_from_grid | off | no recorder history | unknown |
| 12-08 15:04 | command failed: charge_from_grid | off | no recorder history | unknown |
| 12-08 15:19 | not applied: charge_from_grid | off | no recorder history | unknown |
| 12-12 03:23 | not applied: charge_from_grid | off | no recorder history | unknown |
| 12-16 02:52 | self-heal loop + not applied + reverted (one episode) | on | off until on@03:02, then off@03:06 | **transient**: matched 10 min after, reverted 4 min later |
| 12-16 23:32 | not applied: reserve_soc | 48 | 10.0 until 48.0@23:51 | **yes, 18 min** |
| 12-17 17:49 | Reserve not following URA | (gateway check) | n/a | n/a |
| 12-20 15:59 | not applied: charge_from_grid | on | off, unavailable, off (to 21:59) | **no** within 6 h |
| 12-21 14:30 | command failed: charge_from_grid | on | on@14:35, off@14:50, on@15:00 | flapping, matched 5 min after |
| 12-22 02:46 | not applied: charge_from_grid | on | off, unavailable, off (to 08:46) | **no** within 6 h |

`anomaly_log` agrees: `write_verification_failed` / `write_reverted` rows at each alert, `battery_write_failed`
(`ClientResponseError`) at 12-16, and long `write_local_witness_divergence` runs (12-12, 12-13, 12-14, 12-21) where the
local Enpower switch never followed.

### Answer for the mismatch/reverted episodes with evidence (the only kinds a settle timer would hold)
| Episode | Outcome |
|---|---|
| 12-16 02:52 charge_from_grid | transient match, reverted after 4 min (not settled) |
| 12-16 23:32 reserve_soc | settled, 18 min |
| 12-20 15:59 charge_from_grid | never within 6 h |
| 12-22 02:46 charge_from_grid | never within 6 h |

Stable self-convergence: **1 of 4** (25 %). Counting the transient as converged: 2 of 4 (50 %), which is still not
"more than half". Time-to-converge of the ones that did: 10 min (transient), 18 min; p90 about 18 min.

**Yes/no: does an alerted divergence later converge without intervention? NO** (not for more than half of the
events). The verifier already waits `DEFAULT_WRITE_VERIFY_WINDOW_S` (900 s) plus its sweep before alerting, so what
reaches NM is mostly a divergence that persists.

**Consequence for D7b:** the severity ladder ships. The settle timer is **parked**. Revival trigger: a re-run of this
probe over at least 10 mismatch/reverted episodes with recorder history shows more than half settle on their own at a
p90 well under `WRITE_VERIFY_NM_CRITICAL_AFTER_S`.

`WRITE_VERIFY_NM_CRITICAL_AFTER_S` = 3600 s. Every observed self-convergence happened within 18 min of the alert; the
non-converging events never converged inside 6 h, so their p90 is unbounded and the plan's floor of 1 h applies.

## Generator runs
| NM CRITICAL | Weekday | Evidence | Reading |
|---|---|---|---|
| 11-25 12:33 | Wed | NM only (pre-retention) | midday, fits exercise |
| 12-01 11:59 | Tue | NM; `ura_activity_log` local-only off-grid observation 11:54 (not a cloud episode) | midday, fits exercise |
| 12-08 22:05 + 23:05 | Tue | NM only; no cloud off-grid episode logged | night run, unexplained (possible outage, possible re-latch after `unavailable`) |
| 12-16 12:36 | Wed | recorder: generator `Running` 12:32:25 → `Ready` 12:45:02 (13 min); `grid_enabled` = on throughout | exercise with the grid up |

The outage ledger's cloud calendar (`energy_outage_ledger.py`, `OUTAGE_CALENDAR_GENERATOR_SUBSTR`) records generator
events only inside off-grid episodes (11-16 "turned on as per Automatic profile", 11-17 "error"). It carries **no**
exercise runs (nothing for 12-16). So the exercise window comes from the new rung-1 constant
`GENERATOR_EXERCISE_WINDOW`: weekdays Tuesday and Wednesday, 11:30-13:30 local (the three midday runs fell on Tue/Wed
between 11:59 and 12:36).
