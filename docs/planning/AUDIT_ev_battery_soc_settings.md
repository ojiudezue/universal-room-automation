# AUDIT: the three EV-vs-battery SOC settings (redundant, overlapping or distinct?)

Read-only probe. Written 2026-12-02 ~18:10 CST (HA host `date` = CST; December is CST, not CDT).
Nothing was edited, reloaded or committed other than this file.

## 1. Answer

**Genuinely distinct triggers, but badly labelled, and one of them (Resume at 95) is nearly dormant outside summer.**
They are NOT a pause/resume pair, despite the UI help text saying so.

| Setting (live) | Real job | One-line plain meaning |
|---|---|---|
| `EV Drain-Protection SOC Floor` = 80 (`energy_ev_battery_drain_soc`) | Stop a charging EV from pulling a battery that is *actually discharging* below 80% | "Below 80%, the car may not eat the battery." |
| `Pause EV Until Battery SOC` = 85 (`energy_fill_priority_soc`) | Daytime "battery first": hold EVs off while battery < 85% AND the solar forecast still has >= 5 kWh to come | "Let the sun fill the battery to 85% before the car gets any." |
| `Resume EV at Battery SOC` = 95 (`energy_excess_solar_soc`, unique_id `..._excess_solar_soc`) | Switch EVs ON during a TOU pause when battery >= 95% AND forecast >= 5 kWh | "Battery is full and sun remains: start the car even though the clock says wait." |
| switch `Battery-Aware EV Charging` = on (`_dp_enabled`) | Drain-Precedence (DP): a night-time strategy that deliberately drains the battery into the house first, then lets the car start. | Does **not read any of the three numbers** (see 3.4). |

Mislabel found: the help text and class docstring claim "Pause until 85, resume at 95" is an asymmetric dead band
(`strings.json:1153,1155`; `number.py:2225-2229`; `number.py:2109-2112`). Code says otherwise: fill-priority
**resumes at its own threshold** (`resume_soc_met = soc >= soc_threshold`, `energy_pool.py:2831`), never at 95. The 95 knob
is a separate "start" rule in a different function (`determine_excess_solar_actions`, `energy_pool.py:1832`).

## 2. Producer and consumer (every site, cited)

Producers (operator-set, three Number entities, `number.py`): drain `:1863-1971`, fill `:2105-2210`, resume/excess `:2225-2330`.
Each setter calls `EnergyCoordinator.set_*` first (`energy.py:12677`, `:12697`, `:12717`) then writes entry.options; boot seed from
options at `energy.py:569` (drain), `:623` (fill), `:421` (excess). Config-flow fields: `config_flow.py:6849,6871,6938`.

Single consumption seam: one per-tick snapshot `safely_ordered_ladder()` (`energy.py:7378-7391`, defined `:12420-12460`) so no setting
changes mid-tick. Ladder rules enforced there: fill is clamped DOWN to excess (invariant #4), drain is clamped UP to reserve
(invariant #5) (`energy_const.py:2146-2147`, `energy.py:12445-12453`). Raw values still raise a `threshold_ladder_violation`
anomaly (`energy.py:12290-12380`). There is **no** invariant relating drain to fill.

| Setting | Consumer (file:line) | Trust decision or display |
|---|---|---|
| drain 80 | L2 EV pause/release `energy.py:7568` -> `energy_pool.py:2307 determine_battery_drain_actions` (arm `:2468-2501`, release `:2532-2570`); L1 plug twin `energy.py:7737`; "soc_recovered" attribute `energy.py:7547`; blind-window liveness guard `energy.py:5036` | trust (actuates `switch.turn_off/on`) |
| fill 85 | L2 `energy.py:7633` -> `energy_pool.py:2697 determine_fill_priority_actions` (arm `:2828`, resume `:2831`, re-pause latch `:2815`, `energy_const.py:1671-1678` band=3); L1 plug twin `energy.py:7765`; NM trip text `energy.py:12897-12985`; arbitrage hand-off `energy_pool.py:3231-3254`; status/display `energy.py:13063,14252` | trust + display |
| excess/resume 95 | `energy.py:7448` -> `energy_pool.py:1832 determine_excess_solar_actions` (on `:2087-2178`, off `:2208-2222`) | trust |
| battery_aware switch | `_dp_enabled` `energy.py:464`, `switch.py:1894-1903`; DP tick `energy.py:5581,5828`, `energy_drain_precedence.py` | trust |

Gate dependencies: fill AND excess are both inside `if self._excess_solar_enabled` (`energy.py:7423` and `:7588`), i.e. the
switch `switch.ura_energy_coordinator_evse_solar_aware_charging` (live `on`; `switch.py:1693`). Turning that off disables fill + excess
but NOT drain. Drain has no switch (only Force-Charge bypasses it, `energy_pool.py:2394`).

Owner precedence (declared `energy_pool.py:3436`): `fill_priority > drain > grid_cap > arbitrage > TOU > excess_solar`.
Excess-solar will not turn on a charger held by a stronger peer (`_stronger_peer_holds`, `energy_pool.py:2127`); never runs in `peak` (`:1862`).

## 3. Where and when each acts

TOU (from live `tou_rates.json`): winter Dec-Feb off-peak 00-05, 09-17, 21-24, mid-peak 05-09, 17-21, **no peak**; shoulder Mar-May+Oct-Nov off-peak 00-17, 21-24,
mid 17-21; summer Jun-Sep off 00-14, 21-24, mid 14-16 + 20-21, peak 16-20.

| Gate | Time of day | Season | Condition needed | Release / hysteresis |
|---|---|---|---|---|
| Fill 85 | **Daylight only**: off-peak daylight (`is_daylight`), mid-peak only if a peak is still ahead; inert in peak and in night off-peak (`energy_pool.py:2756-2800`, doc `:2705-2740`) | all; shows daily Nov-Dec | SOC < 85 AND solcast remaining >= 5 kWh | resume at SOC >= 85 or forecast <= 4 kWh; re-pause only below 82 after a SOC resume |
| Drain 80 | **Any hour**, but in practice overnight off-peak (daytime fill already holds the car so it is not "charging") | all | EV charging AND battery discharging > 100 W AND SOC < 80 | release: daytime SOC >= 85 with solar replenishing; overnight at release-floor + 2 and only when onset gate (01:00) / must-start-by (03:00) / DP-forced permits; sticky band floor +/- 2 |
| Resume 95 | **Mid-peak and off-peak, never peak**; only does something when TOU is pausing the car, i.e. mid-peak | summer mid-peak (14-16, 20-21), early shoulder | SOC >= 95 AND remaining >= 5 kWh | none: flips off the moment either input drops (`energy_pool.py:2208`); `AUDIT_excess_solar_and_evse_prior_art.md:58` already flags no deadband |
| Battery-Aware (DP) | overnight, EV plugged, off-peak | all | its own eval (needed kWh, charger kW, house load, must-start-by 03:00) | its own state machine |

### 3.1 Interaction in SOC bands (live 80 / 85 / 95)

| Battery SOC | Daytime, forecast healthy | Night off-peak |
|---|---|---|
| < 80 | fill holds car (drain moot, car not charging) | drain arms if battery is discharging into the car; released at floor+2 / 01:00 onset / 03:00 backstop |
| 80-84 | fill holds car | car may run on battery; drain not armed |
| 85-94 | car runs on normal TOU rules (fill released) | same |
| >= 95 | car runs; **Resume 95** additionally overrides a TOU pause (mid-peak) | no effect (no forecast need, and off-peak already allows charging) |

Consequences:
1. **Drain 80 is shadowed by Fill 85 in daylight** (the car is already held, so drain's "EV charging" precondition is false). Drain only acts when fill is inert: night, low forecast, post-peak.
2. **Resume 95 is shadowed by the TOU schedule in off-peak** (cars already allowed) and by the `peak` skip; it only has an effect in mid-peak windows with forecast >= 5 kWh. In winter that never happens (see 4).
3. The drain "daytime release" is `threshold + 5` (`energy_pool.py:2566`, `energy_const` doc above) = 85 today, **coincidentally equal** to Fill's 85: two different meanings sharing one number (the "coincidental equality masks a concept split" smell). Raise Drain to 85 and its release silently becomes 90.
4. **Battery-Aware does not consume any of the three.** DP's drain target is the composed off-peak drain target (10/15/20/30/50 observed in `decision_log` context `drain_target_soc`), stamped at `energy_battery.py:7789` and consumed at `energy.py:5590-5596`; the comment there says explicitly "NOT the static `_ev_battery_drain_soc` knob". `energy_drain_precedence.py` has no reference to any of the three.

## 4. Fire check (measured, with source and window)

Sources: HA recorder (`/config/home-assistant_v2.db`, **purge_keep_days: 7**, so 7-day state history only; long-term stats back to 2026-04-11),
URA DB `decision_log`, `notification_log` (from 2026-11-02). No durable per-gate log exists for drain or excess-solar beyond 7 days
(`decision_log` has only `dp_eval`, `blind_window_*` for energy). HA core log is journald and not reachable from the host shell.
Window "30-60 days" is therefore only fully measurable for fill and DP.

| Gate | Window | Result | Source |
|---|---|---|---|
| Fill 85 | 2026-11-02..12-02 (31 days) | **Acted on 31 of 31 days** (daily NM trip "EVSE Paused for Battery Fill", 77 rows, hazard `evse_fill_priority`) | `notification_log` SQL on URA DB |
| Fill 85 | last 7 days | 9 pause episodes, holds of 74-400 min (e.g. 11-27 07:07->13:42 at SOC 8->86; 12-02 09:00->15:40 at SOC 14->90). Nov 25-30 onset 07:07 (shoulder, daylight off-peak); Dec 1-2 onset 09:00 (winter: mid-peak 05-09 has no peak ahead, so holds only start when off-peak starts at 09:00) | recorder `sensor.ura_energy_coordinator_ev_charging_status` attr `paused_by_fill_priority` |
| Drain 80 | last 7 days | **6 onsets, 5 nights, plugs only** (`switch.smartplug_moes_wifi_garagealeftfront_socket_1/2`), all at 00:00-01:27, SOC 18-42. **Zero** on `garage_a/garage_b`. All holds released at SOC 10-39 or 91 (12-01 04:39 after grid fill) | same attr `paused_by_battery_drain` |
| Drain 80 vs a lower value | last 7 days | EV-power samples (5-min grid, >500 W) at SOC 50-79: **0**; at SOC < 50: 37. So moving 80 -> 50 would have changed nothing this week. Limit: only 7 days, only L2 power sensors, only winter. | recorder states join |
| Resume 95 | last 7 days | **0** `excess_solar_active` / `excess_solar_evses` onsets. Solcast remaining at 17-21 h max 0.94 kWh (needs >= 5); 05-09 h SOC ~10 | recorder attrs + `sensor.solcast_pv_forecast_forecast_remaining_today` states |
| Resume 95 | 2026-04..12 (proxy only) | hours where SOC max >= 95 in a non-off-peak hour AND an EV drew > 500 W: Apr 1, May 15, Jun 14, Jul 10, Aug 19, Sep 14, Oct 5, Nov 0, Dec 0. Upper-bound proxy: also includes peak-hour straddles and the self-modulating `garage_b`, so it overstates URA excess-solar. Real fire count: **unknown** (no per-fire record; solcast remaining not in long-term stats) | LTS `statistics` for `sensor.envoy_482543015950_battery`, `garage_a/b_power_minute_average` |
| Battery-Aware (DP) | 2026-10-03..12-02 (61 days) | 10,159 HOLD_ONLY evals, 239 HOLD_PRE_EVAL, 624 TRANSITIONED evals on **10 days** (Oct 8, 9, 10, 11, 19, 20, 22, 23, 24; Nov 29). Zero TRANSITIONED between Oct 25 and Nov 28. 4,966+309 evals `already_below_target` | `decision_log` `dp_eval` |

Falsifiers I went and got: (a) "Resume 95 is dead in winter" would be disproved by an excess-solar claim or EV draw at SOC >= 95 in Nov/Dec: none in 7-day attrs, 0 proxy hours Nov-Dec. (b) "Drain is shadowed by Fill in daytime" would be disproved by a daytime drain onset: all 6 onsets are 00:00-01:27. (c) "Settings are redundant" would be disproved by a distinct trigger per gate, which exists (measured discharge vs forecast+SOC vs full-battery start), so I do not call them redundant.

Forward trace (does each producer reach an action): all three reach `switch.turn_off/turn_on` via `_execute_service_action`; the DP switch reaches actuation through the DP state machine, independent of these numbers.
Zero-fire trip-wire: none exists for drain or excess-solar; fill has the daily NM trip. A sustained zero on Resume 95 is invisible today.

## 5. Findings (ranked)

1. **HIGH (clarity):** UI text and docstrings describe a 85/95 pause-resume dead band that the code does not implement (fill resumes at 85). The names "Resume EV at Battery SOC" and "Pause EV Until Battery SOC" invite the operator to think they are one hysteresis loop.
2. **MED:** drain "release at +5" is hidden coupling (reads as 85, equals fill 85 by coincidence).
3. **MED:** Resume 95 has no off-hysteresis (flips when either SOC or forecast crosses), and no zero-fire/fire counter.
4. **LOW:** no ladder invariant between drain and fill; harmless at 80 < 85, unvalidated otherwise.
5. Not a finding: Battery-Aware switch vs the numbers. Independent by design.

## 6. Options

Marginal-benefit note: the saving from any merge is one slider. Every merge changes behavior in a seam with race history
(precedence list in 2, drain release, onset gate), so it needs 3 framing-disjoint reviews (CLAUDE.md standing policy) for a cosmetic gain.

### Option A: Keep all three, fix names and help text (recommended)
- Change: rename and rewrite helper text only; add a status attribute `last_gate` (which gate held/started the car) so the dashboard shows which one acted.
- Pros: zero behavior change; removes the main confusion (finding 1); no migration. Entity_ids stay (registry keeps ids on a name change; standard HA behavior, not re-verified here).
- Cons: three sliders remain.
- Migration: none (`strings.json`/`translations/en.json`, `number.py` `_attr_name`; update tests that assert the friendly names, e.g. the v4.7.6.1 name tests).
- Label proposals (<=3 words, plain):
  - `Pause EV Until Battery SOC` -> **Battery First Level** ("EVs wait until the battery reaches this level, while sun is still forecast.")
  - `EV Drain-Protection SOC Floor` -> **EV Battery Floor** ("Below this level the car may not draw from a draining battery.")
  - `Resume EV at Battery SOC` -> **Full Battery Level** ("At this level with sun left, EVs charge even in a paused period. Never in peak hours.")
  - switch `Battery-Aware EV Charging`: keep.

### Option B: Merge Fill + Resume into one setting with a derived upper value
- Change: single `Battery First Level` (85); excess-solar start = derived (e.g. level + 10 = 95, or 100).
- Pros: two sliders instead of three; invariant #4 (`fill <= excess`) disappears; the false "pair" cannot be mis-set.
- Cons: removes independent control of the summer mid-peak start (the only season where Resume 95 acts); the derived +10 is a new hidden number (Numbers Get Knobs requires a name); touches an operator setting that lives in entry.options and the validator (`energy_const.py:2095-2160`).
- Migration: keep `energy_excess_solar_soc` option read-only as legacy for one release, drop the Number entity (entity-registry removal, dashboards/cards referencing `number.ura_energy_coordinator_resume_ev_at_battery_soc`), update ladder validator + tests + docs. Tier: 2-DB or 3 (shared primitive, precedence).
- Marginal benefit: one fewer slider; the dormant-in-winter finding argues for it, the summer proxy (5-19 EV-draw hours/month) argues against.

### Option C: Remove the Drain slider (make it a constant or derive it)
- Change: drain threshold becomes a module constant or `= Battery First Level - 5`.
- Pros: two sliders; kills the hidden +5 coupling.
- Cons: changes overnight behavior (how much battery the car may use before drain arms). Last-week data cannot prove it safe: EV draw at SOC 50-79 had 0 samples, and no summer/shoulder overnight data is retained. It is also the only gate that acts on *measured* battery discharge at night; the v5.15.0 "car starved overnight" class lives here (`project_ev_drain_precedence_cycle.md`).
- Migration: remove Number + config-flow field + `safely_ordered_ladder` clamp #5; seed constant from the old live value (80). Tier 3 (cost + comfort seam).
- Not recommended without a measured overnight SOC 50-85 sample.

### Option D: Keep as is (no change)
- Pros: nothing to break. Cons: the mislabel and the 95 dormancy stay; operator keeps asking.

## 7. Recommendation

**Option A now** (Tier 1: strings, names, one status attribute, plus a "Resume 95 never fired in N days" counter or NM zero-fire trip-wire per the fire-check rule). Park B and C with explicit revival triggers:
- B: revisit if a summer fire count (once the counter exists) shows Resume 95 fires < ~2 days/month, or if the operator wants one fewer slider.
- C: revisit only after a measured overnight sample of EV charging at SOC 50-85 shows the drain pause never arms in that band across two seasons.

Config-first check: no knob turn removes the confusion, because the confusion is in the text. Operator-side knob facts: with live 80/85/95 the only band where the three values change behavior is 80-84 (night: car may run on battery) and >= 95 (mid-peak override).

## 8. Not verified / limits

- Per-fire history for drain and excess-solar older than 7 days: not recoverable (recorder purge, no decision_log rows). Fill (31 days) and DP (61 days) are fully measured.
- Summer behavior of Resume 95 is inferred from a proxy only. Solcast remaining is not in long-term statistics.
- Entity-id retention on rename is standard HA registry behavior; not checked against a live rename in this session.
- Did not read PLANNING_evse_drain_precedence.md end to end; DP independence from the three numbers is verified from code (`energy.py:5590-5596`, `energy_battery.py:7789`) and from `decision_log` context, not from the plan.
- Memory `project_ev_drain_precedence_cycle.md` (67 days old) was used for intent only; its claims were re-verified against the code above.
