# Worklog — December 2026 session

## Release index (auto-appended at deploy)

- 2026-12-01 17:50 **v5.108.45** — v5.108.45 — Energy strategy revision, Build 1 (R1 + R2) (cards: EC-WINTER-PREPEAK-DRAIN-WASTE-1)
- 2026-12-03 14:38 **v5.108.46** — v5.108.46 — EC strategy revision Build 2: summer peak export (DTG), peak guard, per-home battery RTE (cards: EC-WINTER-PREPEAK-DRAIN-WASTE-1,EC-SUMMER-PEAK-EXPORT-ARBITRAGE-1)
- 2026-12-04 05:24 **v5.108.47** — v5.108.47: read RestoreEntity stored state on HA 2026.11 (cards: RESTORE-STATE-HA2026-11-COMPAT-1)
- 2026-12-04 06:13 **v5.108.48** — v5.108.48: restore-state hotfix follow-up (review LOWs) (cards: RESTORE-STATE-HA2026-11-COMPAT-1)
- 2026-12-05 01:42 **v5.108.49** — v5.108.49: energy-strategy arc close (export-schedule safety + cleanup) (cards: EC-SUMMER-PEAK-EXPORT-ARBITRAGE-1)
- 2026-12-05 02:39 **v5.108.50** — v5.108.50: Summer Peak Export zero-fire trip-wire (cards: EC-SUMMER-PEAK-EXPORT-ARBITRAGE-1)
- 2026-12-05 17:30 **v5.108.51** — v5.108.51 — ura-v9 display additions (URA-V9-DASHBOARD-1 D1) (cards: URA-V9-DASHBOARD-1)
- 2026-12-05 18:45 **v5.108.52** — v5.108.52 — Crossing list restore timezone fix (Tier 1) (cards: EGRESS-CROSSING-RESTORE-TZ-1)
- 2026-12-06 09:49 **v5.108.53** — v5.108.53 — Create room window/temperature/humidity entities only when their input is set (Tier 1) (cards: URA-UNAVAILABLE-ENTITY-HYGIENE-1)
- 2026-12-06 16:49 **v5.108.54** — v5.108.54 — Weather provider staleness measured from last report, not last condition change (cards: URA-WEATHER-PROVIDERS-ALL-STALE-1)
- 2026-12-09 12:30 **v5.108.55** — v5.108.55 — Census finds Frigate per-person sensors under full face names (cards: FRIGATE-FACE-FULLNAME-LASTCAMERA-1)
- 2026-12-10 06:43 **v5.108.56** — v5.108.56 — Short-cycle count uses a 5-minute cutoff for heating runs (cards: HVAC-SHORT-CYCLE-HEAT-MODE-1)
- 2026-12-10 08:25 **v5.108.57** — v5.108.57 — HVAC health checks and a weather-normalised cooling metric (cards: HVAC-ANOMALY-BLIND-1,HVAC-EQUIPMENT-HEALTH-OBSERVABILITY-1)
- 2026-12-13 21:27 **v5.108.58** — v5.108.58 — Bathroom fan stuck-sensor loop, camera recovery note, presence diagnostics refresh, NM agent echoes (cards: HUMIDITY-FAN-STUCK-DWELL-LOOP-1,CAMERA-STREAM-RECOVERY-LOW-MISSING-1,PRESENCE-DIAG-SENSOR-FROZEN-1,NM-INBOUND-IGNORE-AGENT-PREFIX-1)
- 2026-12-14 17:27 **v5.108.59** — v5.108.59 — Music following skips Spotify Connect on the MA path, number-knob double unsubscribe, outage ledger cloud timeout (cards: MF-SPOTIFY-CONNECT-MA-PATH-1,DP-NUMBER-DOUBLE-UNSUB-1,EC-OUTAGE-LEDGER-CLOUD-SWEEP-TIMEOUT-1)
