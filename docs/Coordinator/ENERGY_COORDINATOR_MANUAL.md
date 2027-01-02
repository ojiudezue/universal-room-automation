# Energy Coordinator — Operator Manual

**Audience:** the homeowner running URA.
**Scope:** what the Energy Coordinator (EC) does day to day, the knobs
you can turn (and where they live), the surfaces you can watch, and how
to intervene safely.
**Current through:** URA v5.18.0 (deploying 2026-07-16); money and forecast maths (§4.3) current
through v5.103.98 + Build 2 in flight (2026-11-02).

This is NOT a code walkthrough. For architecture, see
`ENERGY_COORDINATOR_DESIGN_v2.3.md` (historical design spec).

---

## 1. What the EC actually does

The EC is the whole-house energy brain. It decides, minute by minute:

1. **What the Enphase battery should do** — how much of its capacity to
   reserve, whether to allow the grid to charge it, whether to allow
   grid export, and which storage mode (`self_consumption` /
   `savings` / `backup`) to sit in.
2. **When to charge the EVs** — pause during peak/mid-peak when
   arbitrage says so, resume off-peak, divert excess solar to the L2
   EVSEs before it exports.
3. **When to run the pool** — reduce VSF pump speed during expensive
   hours; restore off-peak.
4. **How to inform the HVAC Coordinator** — via constraints (pre-cool,
   coast, shed) rather than direct thermostat writes.

Everything downstream of the EC is either an **actuator write** (with
verification — see §5) or a **published constraint** the HVAC
Coordinator honors.

---

## 2. How it decides (in plain language)

### 2.1 The TOU-driven rhythm of the day

PEC has three periods (summer, illustrative): OFF_PEAK cheap /
MID_PEAK moderate / PEAK expensive (4–8pm). The EC's default posture:

- **Off-peak:** allow drain to a *drain target* set by the class of
  **the target day of the next high-rate transition** (peak-anchored —
  TOMORROW's forecast when the next peak is tomorrow, TODAY's forecast
  when the next peak is later today; see §2.2). If arbitrage says
  today is worth grid-charging
  the battery, do so in the pre-peak window.
- **Mid-peak (summer):** freeze battery at whatever SOC it's at when
  the boundary hits — this locks in solar gains earned during off-peak
  so they survive to peak. (Confirmed operator understanding 2026-07-16.)
- **Peak:** discharge the battery to cover home load (the peak branch lowers
  the reserve in self_consumption). With **Summer Peak Export** OFF (the
  default) only solar surplus exports; the battery covers the house and
  nothing more.
- **Summer peak battery export (R3b, Build 2, ships OFF).** Switch
  "Summer Peak Export" (default OFF, kill switch). When ON, the Enphase cloud
  Discharge-To-Grid (DTG) entities are configured and the leg is healthy, a
  summer peak hour is left today, there is no inclement hold/watch, SOC is
  trusted and the wear gate passes (peak EXPORT credit minus the off-peak
  refill cost / RTE > wear cost), the day is an export day:
  - the summer off-peak fill targets 100 % from solar; any GRID buy still
    stops at Max Pre-Peak Fill, one decision tick of max-rate charge early
    so the next tick's stand-down cannot overshoot the cap;
  - in 16:00-20:00 the ONE DTG reconciler arms the schedule down to the
    **stop level** = max(Export floor, inclement floor, reserve, reserve +
    need %), need % = remaining-window 14-day forecast × Export safety
    margin over the usable battery (√RTE × capacity). The stop is computed
    once per day at the first peak tick and **held** (floors raised during
    the window still raise it); the limit is written before arming, rounded
    up to the limit entity's step, and re-read live every tick (rewritten
    if it reads below the stop). Once SOC reaches the stop the day is done:
    no re-arm. A restart recomputes from the remaining window.
  - Margin default **2.0** (operator 2026-12-02; Advanced option, 1.0-2.0).
    Acceptance is the REV 6 rubric (cost not worse at 100 % and 75 % export
    credit, evening SOC, worst-day peak import), not a peak-import cap.
  - Reconciler rules: ON only with this tick's desire AND a summer peak AND
    live mode; every other tick, cycle exception, observation mode, HA stop
    and unload drive it OFF. Health = "not failing" (3 consecutive
    unconfirmed ticks, incl. timeouts, latch the leg unhealthy for the day,
    one NM; the HIGH "not responding" NM for an OFF that did not land is held
    while the switch reads unavailable/unknown, its last real reading was OFF
    and URA did not arm it today (DTG-UNREACHABLE-FALSE-PAGE-1; a later ON
    reading pages the same day, writes and the latch are unchanged,
    `last_outcome.page_held`). Each reconcile is bounded (`DTG_RECONCILE_TIMEOUT_S`). With the
    switch OFF, URA leaves an operator's own DTG arming alone unless URA
    armed it today. Trip-wires: switch ON outside a summer peak hour (high
    NM, once/day; not on the expected post-window OFF); load shedding on
    an export day (one low NM per rolling 7 days).
- **Overnight (Smart Battery Fill = R1 + R2, one switch since Build 2):**
  - **"Smart Battery Fill"** (switch, default ON; replaces "Keep Charge for
    Planned Refill" + "Size Overnight Grid Fill"; either-off migrates OFF).
  - **R1 part:** while a grid refill is scheduled before the next high-rate
    window, off-peak does not drain energy the refill would replace. Floor
    `min(SOC at latch, target)`, latched once per night.
  - **R2 part** ("Fill Safety Margin" Number, default **1.4**): for the
    **winter pre-dawn (05-09) AND evening (17-21)** windows the grid fill
    target is `reserve + margin × forecast window net load / (√RTE ×
    capacity)`, clamped to [drain floor, Max Pre-Peak Fill]. Other windows
    keep the cap. The forecast is the 14-day same-window mean of true net
    load; missing, stale or < 3 days → the cap (fail closed).
  - **R2 trip-wires:** forecast unavailable at the last evaluation before a
    window (one low NM per night), and a shortfall watch (SOC at the reserve
    floor with grid import inside a sized window → `buffer_need_last_shortfall`
    + one low NM).
- **Battery Efficiency** (Number "Battery Efficiency", default 0.85, range
  0.70-0.98): the one RTE every consumer reads (R2 need, export stop, wear
  gate, savings). Sensor **"Battery Efficiency Measured"** (diagnostic)
  shows the monthly measured value from the Envoy counters (standby
  excluded) with status ok / watch (> 0.02) / drifted (> 0.03); a drift
  sends one low NM a month. It never sets the Number.
- Status attributes culled in Build 2 (stale/duplicate):
  `effective_peak_buffer_target`, `prepeak_preserve_enabled`,
  `battery_rte_*`, and the `very_poor` key in the drain-target maps.

### 2.2 Solar day classification (drives everything else)

Every morning the EC classifies today's expected solar production into
one of `excellent / good / moderate / poor / very_poor`, using
**monthly P25/P50/P75 thresholds** (`SOLAR_MONTHLY_THRESHOLDS`,
`energy_const.py:81`) — not one fixed threshold year-round. This class
drives:

- The **drain target** (how low to allow battery to fall off-peak — if
  solar will refill the target day (day of the next high-rate transition),
  drain deeper; if not, protect reserve).
- The **arbitrage gate** (grid-charge to peak buffer only makes sense
  on `poor / very_poor` days when solar won't refill on its own).

On poor/very_poor target days with arbitrage on, the battery holds the
poor drain floor overnight while waiting for the charge window. This lets
solar fill faster, or attain catch up faster (operator ruling 2026-10-03;
before this, arbitrage WAIT let the battery fall to `reserve_soc`, so the
poor/very_poor drain sliders had no effect while the gate was open).
If SOC is already below the floor, the battery parks where it is (never
below `reserve_soc`). WAIT only parks: it never grid-charges toward the
floor; any refill decision belongs to attain.

You see today's class in `sensor.ura_energy_coordinator_battery_strategy`
as the `target_day_class` attribute.

**Important nuance (operator-validated 2026-07-16):** the *reserve* is a
discharge FLOOR, not a charge CEILING. Setting reserve = 60% doesn't
make the battery target 60%; it means "don't discharge below 60%". The
battery still charges toward 100% from solar.

### 2.3 Arbitrage (grid-charge into peak, then hold)

On days where forecast says peak-hour need > solar refill, the EC will:

0. **Wait (WAIT phase)** until the charge window opens, holding the
   drain floor for the target day's class (`current_offpeak_drain_target`,
   e.g. poor = 30%) while SOC is above it, and parking at
   `max(reserve_soc, SOC)` once SOC is at or below it. No grid charge in
   WAIT. The reason reads "Arbitrage WAIT — holding drain floor N%".
1. **Grid-charge** the battery in an off-peak/mid-peak window sized by
   `arbitrage_charge_lead_time_min` (see §3), aiming at the
   `peak_buffer_target`.
2. **Once a grid-charge chunk completes**, reserve **locks at that
   target until the TOU boundary** — this is the "completed-chunk HOLD"
   contract shipped in v5.17.1 (Tier-3, invariant I-AH1). The lock is
   what stops a "we bought expensive electrons then leaked them" leak.
3. **At the TOU boundary**, an at-boundary tick (v5.17.3, +5s past the
   boundary) re-evaluates and releases the lock as the peak begins.

### 2.4 EV charging

- **Off-peak:** ensure-on (v4.7.28); paused EVs resume automatically.
- **Peak / mid-peak arbitrage windows:** paused (URA tracks who it
  paused, so it only un-pauses its own pauses; won't clobber a manual
  start).
- **v5.15.0 charge-start dead-band fix:** when the drain-pause is
  released the EC now reads the emitter's *live commanded floor*,
  off_peak-gated, so an EV parked at (say) 40% doesn't get vetoed
  overnight against a static 10% floor. L1 and L2 EVSEs are on parity.
- **Excess-solar diversion:** when battery SOC ≥ **`excess_solar_soc`**
  (default 95%; number entity — see §3), surplus solar routes to the L2
  EVSEs before it exports. Verified firing 2026-07-16 14:00.

#### Chargers on this house — the physical ground truth (operator 2026-12-07)

| Charger | Device | How its draw is known |
|---|---|---|
| Garage A L2 | Emporia EVSE (`switch.garage_a`) | Measured by its own Emporia sensor `sensor.garage_a_power_minute_average`; the house also has a dedicated SPAN circuit `sensor.span_panel_garage_a_evse_power` (EVSE only) |
| Garage B L2 | Emporia EVSE (`switch.garage_b`) | Measured by its own Emporia sensor `sensor.garage_b_power_minute_average`. SPAN does NOT isolate it: `sensor.span_panel_garage_b_evse_power` is the Garage B subpanel feed (lights + plugs + EVSE). Garage B lights + plugs = that SPAN circuit − the Emporia EVSE reading |
| Garage A L1 | ONE Tuya Moes smart wall outlet (`switch.smartplug_moes_wifi_garagealeftfront_socket_1..4`): 2 AC plugs + 2 USB ports, one device, NO power meter. Only one car charges on it at a time; sockets 3 and 4 are the USB ports (almost never used, not chargers) | Inferred: the outlet sits on the Emporia **Garage Plugs** circuit (`sensor.garage_plugs_power_minute_average`), base load 120-250 W (brief spikes to ~550 W). Charging = circuit >= 1000 W; L1 draw ≈ circuit − 200 W. Measured 11-29..12-07: every L1 charge ran the circuit at 1400-1670 W (car draw ≈ 1.4 kW) |

Rules that follow:
- The L1 is **one charger**, whichever socket is used. A socket being on means the charge window is open, not that a car is drawing (car full, unplugged, or nothing there all give 0 W). Drawing is judged from the circuit power alone.
- Chargers and cars are **loosely coupled**: chargers are represented from their own power; cars from their own integrations. Neither is derived from the other.
- **How URA reads it (EV-L1-CHARGING-STATUS-1):** set "L1 circuit power sensor" in the Energy options (`CONF_ENERGY_L1_CIRCUIT_POWER_ENTITY`, with `CONF_ENERGY_L1_DRAW_THRESHOLD_W` 1000 and `CONF_ENERGY_L1_CIRCUIT_BASE_W` 200, `energy_const.py`). `SmartPlugController.get_status` then reports charging only while the circuit is at or above the threshold, gives circuit minus base to the first socket that is on and not paused, and 0 W to the rest. An unreadable sensor means not charging and 0 W, with one low-priority notice after an hour. kW and W sensors both work. With no sensor set, the old estimate stands: 1440 W and "charging" for every socket that is on. Saving any of the three settings reloads the whole integration, because they are read when the energy coordinator is built. Only status, dashboards and the activity log read these values; pausing and scheduling act on the socket switch. Self-check attributes sit under `l1_circuit` on the EV charging status sensor. Probe: `docs/planning/AUDIT_l1_charger_circuit_and_draw.md`.

### 2.4a Battery-Aware EV Charging (v5.20.0/v5.21.0, ACTIVATED 2026-07-17)

The hold-then-eval night transition. When a car is plugged in at off-peak
with the home battery still high, the EC no longer just holds the battery
for the car — it *decides*:

1. **Hold** (state `hold_only`): battery holds; after the **Decision
   delay** (default 10 min) it evaluates.
2. **Evaluate**: does "let the battery drain to its target, THEN charge
   the car" fit before **Latest charge start** (default 03:00), given
   the overnight house load estimate, charger rate (L1 auto-holds — a
   16 h charge never fits), and **Typical charge needed** per plugged
   car? A **Charging time buffer** (default 60 min) pads the estimate.
3. **Transition** (`transitioned`): pause the EVSE(s) (owner `dp`), pin
   the composed reserve floor at the drain target (max()-composition —
   can only raise), let the battery serve the house.
4. **Release**: at floor (sticky, peer/TOU-aware — a deferred release
   keeps the claim and retries) or unconditionally at Latest charge
   start (liveness INV-DP2). Kill-switch OFF mid-flight reverts cleanly.
   Restart mid-transition drops to `hold_only` and orphan-cleans.

**Shadow mode:** while the switch is OFF, the eval still runs and
publishes `shadow_decision` / `shadow_reason` / `shadow_last_eval_snapshot`
on the EV Charging Plan sensor — what it *would* have done, zero
actuation (mutation-enforced invariant). Use this to build confidence
before enabling; it's how the feature earned activation on 2026-07-17.

### 2.4b EVSE precedence — who can start/stop a charger, in enforced order

Ratified 2026-07-20 by the tri-mechanism reconciliation audit
(excess-solar x TOU x BAEC) run before the DP-yield ship. This is the
code-enforced order, not aspiration; sites cited from that audit.
Unified objective each row serves: **grid** = avoid expensive grid
energy, **solar** = use excess solar, **battery** = don't
unnecessarily drain house storage.

| # | Owner / claim | Serves | Where enforced |
|---|---|---|---|
| 1 | Manual URA kill-switch re-pause (`_paused_by_us`, peak/mid-peak) | grid | energy_pool.py ~:540-568 |
| 2 | Force-Charge admin override (`_force_charge_until`) | operator escape | energy_pool.py ~:551-556, :703-724 |
| 2.5 | Blind-window guard (`_paused_by_blind_window`) — pauses/defers while `blind_hold_active AND NOT reserve_write_verifiable()` (raw entry predicate). Debounced by `CONF_BLIND_WINDOW_ENTRY_DEBOUNCE_S` so sub-2-min Envoy blips do not flap. Two sanctioned INV-BW1 escapes: (a) row 2 force-charge (B3 drains membership BEFORE the 2a peer-guard so ensure-on reaches dispatch); (b) TWO liveness paths — max-defer expiry (past `CONF_BLIND_WINDOW_MAX_DEFER_MIN`) AND DP must-start-by fire — both route through `EnergyCoordinator.blind_window_liveness_release(evse_id, reason, has_pressure)` which consults the SOC envelope + drain target and writes a `decision_log` row (`decision_type='blind_window_liveness_release'`) for BOTH outcomes so no release is silent. Excess-solar (`determine_excess_solar_actions`) uses CONTINUE-permission semantics: guard engaged + D4 mains-export witness True + envelope lower ≥ drain → already-active EVSEs may CONTINUE; new claims while blind are always refused; any other combination = fail-safe DROP. Ownership honesty (D-LOW-2): a riding EVSE is NOT added to `_paused_by_blind_window`. Each fail-safe defer emits ONE `blind_window_defer` decision_log row per (evse_id, epoch) via dedup on the coord. See PLANNING_ec_blind_window_evse_guard.md and energy_pool.py `_blind_window_guard_engaged` / row 2.5 site. |
| 3 | Breaker safety (grid-charge-on pause) | hardware + battery | energy_pool.py ~:627-646 |
| 4 | Grid-import cap (`_paused_by_grid_cap`) | grid | peer group A |
| 5 | Load shed (`_paused_by_load_shed`) | grid | peer group A |
| 6 | Arbitrage (`_paused_by_arbitrage`) | battery | peer group A |
| 7 | EV battery-drain guard (`_paused_by_battery_drain`) | battery | peer group A |
| 8 | Fill priority (`_paused_by_fill_priority`, SOC < 80) | battery | peer group A |
| 9 | BAEC drain-precedence (`_paused_by_dp`) | battery (deliberate transition) | energy.py `_apply_dp_transition` / `_apply_dp_reversion` |
| 10 | Excess-solar claim (`_excess_solar_active`, SOC>=95 + forecast>=5kWh, never peak) | solar | energy_pool.py `determine_excess_solar_actions` |
| 11 | Off-peak ensure-on (`_proactive_offpeak_holds`) | grid (cheap window) | energy_pool.py ~:569-681 |
| 12 | Peak/mid-peak idempotent OFF | grid | energy_pool.py ~:557-568 |

**BAEC is two-tier:** an ACTIVE carrier state (`transitioned`,
`must_start_forced`, `hold_pre_eval`, `eval_transition`) is a full
peer — nothing below it may claim the EVSE, including excess-solar (a
mid-drain solar spike must not collapse the reserve the drain is
building). A `hold_only` **sticky orphan** (deferred reversion) is
yieldable to excess-solar only — the DP-yield cycle. This yield is
the *only lawful mid-peak escape* for a sticky orphan: the orphan
retry driver calls reversion each tick, but reversion TOU-defers on
anything that isn't off_peak, so on a high-solar mid-peak afternoon
with a full battery, without the yield the car would sit paused all
day (the observed Garage B incident).

**Audit conclusions of record:**
- No reachable state refuses cheap solar while permitting expensive
  grid charging.
- No path drains the home battery into a car outside BAEC's
  deliberate transition window (the captured-SOC hold pins reserve
  under every owner, excess-solar included).
- Owner sets stay SEPARATE by design — collapsing them into one
  priority function was evaluated and rejected (separable ownership
  is what lets framing-disjoint reviews catch distinct leaks;
  v5.5.3 D-HIGH-1 precedent).
- Known accepted follow-ups: force-charge does not release a live
  `transitioned` carrier (MED); SOC-ladder runtime enforcement:
  #1 drain targets clamped (>= reserve, monotone) at
  `_get_offpeak_drain_target` (status attr `drain_targets_effective`
  beside raw `drain_targets`), #4/#5 via `safely_ordered_ladder`,
  #6 inclement floor via `_partial_floor_value` (emission + recoverability);
  #2 peak-buffer > top-drain stays DETECT-ONLY (parked design,
  PLANNING_ec_soc_ladder_full_wiring.md §D2; revival trigger = a #2
  `threshold_ladder_violation`); anomaly reads raw values; must-start-by does not defer
  on `_paused_by_battery_drain` (corner); excess-solar lacks a
  release-only path when its toggle is off (backlog).

### 2.5a EMERGENCY BACKOUT KNOB — `CONF_RESERVE_VERIFIABLE_MAX_AGE_S` (v5.28.0)

**⚠️ FIRE AXE BEHIND GLASS — read this before ever touching the value.**

The blind-window EVSE guard's entry predicate asks "can we prove a battery
reserve write would take RIGHT NOW?" via `is_reserve_verifiable()`
(`energy_write_verify.py`). Verifiable requires ALL THREE:
(a) record status OK (STALE never counts),
(b) the verified outcome fresher than **`CONF_RESERVE_VERIFIABLE_MAX_AGE_S`
    (default 600 s, rung-1 constant in `energy_const.py`)**, and
(c) the reserve oracle readable at this instant.

**Setting the constant to 0 disables ONLY gate (b).** It exists solely as an
emergency backout: if the freshness gate ever false-positives in production
(guard engaging constantly on healthy telemetry, chargers deferring on good
days), zero it to retreat from the one sub-check without reverting the
cycle. Sequence: zero as stopgap → file the fix-forward cycle → restore 600.

**The documented price at 0 (bounded by the Tier-3 D re-pass):** gates (a)
and (c) survive, so FULL outages (Envoy dark, oracle unreachable — the
2026-07-21 incident shape) remain protected even at 0. The hole reopens
ONLY for PARTIAL outages: SOC feed blind while the reserve oracle still
answers and a resting-OK record exists → predicate reports verifiable →
guard does not arm → pre-v5.28.0 behavior for that window. Full outages
protected; partial outages exposed. This asymmetry is intentional and is
NOT a bug — do not "rediscover" it (review record:
`docs/reviews/code-review/v5.28.0_ec_blind_window_guard.md`).

**For future agents:** never promote this to an options/Number knob; never
zero it as a tuning move; any change to its value or semantics is
Tier 2-DB minimum with the guard test file as the regression harness.
Sibling kill-switch with DIFFERENT semantics: `CONF_BLIND_WINDOW_MAX_DEFER_MIN
<= 0` disables the whole guard (releases pauses, no helper, no rows).

### 2.5 Blind-hold contract (v5.17.5)

Battery telemetry can degrade — local Envoy API stops answering, or
SOC readings go stale. The EC now behaves this way when telemetry is
degraded:

- **True blind (no SOC resolver tier is fresh):** hold in place, do
  nothing risky, log-flag it.
- **Degraded but usable (cloud-fallback tier is fresh):** decide
  normally; state includes a `(degraded telemetry)` suffix so you can
  see the mode from the sensor.
- **Peak blind de-escalation:** during peak with no fresh SOC, revert
  to a safe static reserve and disable charge-from-grid rather than
  guess.
- **Sweep stand-down:** the recovery sweep won't self-heal against
  operator manual changes while stale — so if you turned charge-from-
  grid off yourself, the EC won't turn it back on until it has fresh
  data proving your setting isn't just a stale echo.
- **Breaker guard fails closed:** if the storm-precharge breaker guard
  can't read state, it treats that as "don't precharge".

**v5.17.6 exception:** storm precharge is exempt from the blind freeze
(you want to precharge INTO a storm even if telemetry's shaky), but
bounded by a 30-min SOC-freshness window.

### 2.6 Write model — cloud-first, local as witness (v5.16.x)

Every battery command (`storage_mode`, `reserve_battery_level`,
`grid_enabled`, `charge_from_grid`) is sent via the **Enphase cloud
integration**. The local Envoy API is a **witness** only — it can
observe divergence and log it, but it does NOT write. Rationale: on
Envoy firmware 8.3.x, local writes are accepted-then-ignored (a
discovery post-v5.16.0). Local settings sync is frozen at this
firmware level.

**Write-verify tripwire.** Each command is followed by a verification
read. Three consecutive missed verifies for the same surface
(N=3 self-heal alarm) raises the write-verify anomaly. State
`STATUS_STALE` was retired in v5.17.2 — a stale record now freezes its
`verified_at` timestamp so you can see how old the last good verify was.

### 2.6b Write resilience: battery witness, one episode, backoff (v5.109.19)

Card EC-ENPHASE-CONNECTIVITY-RESILIENCE-1; plan `docs/planning/PLANNING_ec_enphase_write_resilience.md`.

- **Did charge-from-grid land? Ask the battery, not the cloud.** Each verify sweep takes one Envoy sample
  (battery B, net N, solar S; N older than 180 s = missing). Grid-charging if max(0, B - S) >= 3 kW; not
  grid-charging if max(0, min(B, N)) < 1 kW; otherwise undecided. Outcomes on `cfg_outcome`: `landed` (ON within
  480 s, OFF within 240 s of the latest send), `landed_late` (by 1800 s), `never_landed` (every sample valid and
  decided, none passed), `rolled_back` (the cloud switch flipped after the landing with no URA send, confirmed by
  two battery samples), `cloud_disagrees` (cloud flipped, battery kept doing what URA asked: anomaly row only),
  `undecided_*` / `abstain_*` (physics cannot speak; the cloud verifier decides). The reserve headroom rule is
  applied when the verdict is due, not at the send.
- **One episode per write, one page.** A write opens an episode (`write_episode` attribute, `write_episode_open` /
  `write_episode_close` anomaly rows, the id is on every row and page). Pages: never landed / rolled back page
  CRITICAL when costly now (peak OFF stuck, storm pre-charge), HIGH for an ON top-up more than 10 points short, nothing
  otherwise; landed late is a summary line. At most one escalation (HIGH to CRITICAL) and one quiet close notice
  ("resolved") per episode. The cloud verifier's mismatch / reverted / persistent / pending-ladder signals on the CFG
  and reserve surfaces feed the episode instead of paging. CRITICAL episode pages do not repeat
  (`WRITE_EPISODE_S1_REPEAT_UNTIL_ACK`).
- **CFG re-send backoff.** The same value is re-sent at +5, +15, +35, +75 min, then hourly (capped exponential, no
  jitter), restarted when the write lands. Never sent while the Enphase integration is backing off or unreachable.
  A value change always sends at once; a rollback re-sends once at once; a rise in stakes sends once at once.
  `battery_settings_update_debounced` is a wait, not a failure.
- **Kill knobs (all `energy_const.py`):** `DEFAULT_CFG_RESEND_BASE_S <= 0` (every-tick re-send),
  `WRITE_EPISODE_PAGING_ENABLED = False` (per-signal paging), `DEFAULT_CFG_OUTCOME_CHARGE_W <= 0` (no battery
  witness). All three at kill = the pre-v5.109.19 behaviour.
- **Review fix-ups (same version, before ship):**
  - *URA's own change is never a rollback.* A CFG episode closes "superseded" whenever the last CFG value URA
    commanded (`_last_charge_from_grid_command`, stamped by the tick tap AND by the CoordinatorManager path that
    runs on TOU transitions) or the strategy's fresh desire (`_last_charge_from_grid_desired`) differs from the
    episode's value. Checked on every sweep, on every routed verifier signal and at the top of the re-send gate. The
    manager path still does not pass through the gate; it does not need to.
  - *Reserve nudge.* The plain/nudge alternation (50 / 51) of one reserve desire is the same desire everywhere the
    episode compares values (supersede, S1 floor match, headroom).
  - *Page after the write.* Close notices raised by a value change go out after the service call, as tracked tasks.
  - *never_landed timing.* Judged 1800 s after the episode opened (or after a rollback), not after the latest
    backoff re-send: a stuck OFF at peak start pages about 30 min in.
  - *Slot tolerance.* A slot opens 30 s early (`DEFAULT_CFG_RESEND_SLOT_TOLERANCE_S`), so tick jitter does not
    slip a re-send by a whole tick.
  - *Cloud-only evidence.* While the battery witness has no verdict the outcome is pending. If the witness window
    passes with no verdict (Envoy dropped), the cloud verifier decides but the page is at most HIGH.
  - *Page memory (continuity only; round 2).* A paged episode that closes UNRESOLVED (6 h expiry, superseded, or
    open at a restart) is remembered. A new episode for the same value inherits it (no fresh first page, still a
    "resolved" notice when it lands) only if it opens within 30 min of that close
    (`DEFAULT_WRITE_EPISODE_INHERIT_GAP_S`). A resolved close clears the memory, so a new failure after a
    "resolved" notice always pages again. The memory is also dropped when the command or a fresh desire flips to the
    other value (reserve: outside URA's own nudge). It never carries to the next night.
  - *Restart (round 3).* Page state open at a restart is persisted with the verifier records ({value, severity,
    escalated, closed, reserve nudge pair}). Every restored, unclosed page goes through ONE settle point,
    `_settle_restored_page`, called at the top of `_open_episode` (gate, evidence and sweep opens all pass through
    it) and by the first sweep: same desire → the opening episode adopts it (no new first page, owes the close; the
    30-min inherit gap never applies to a restored page); desire moved or a different value is opening → the old
    page's "no longer needed" close first (queued after the write on the gate path), then a fresh episode. The sweep
    sends "resolved" at restart only for the reserve, on the LOCAL Envoy witness; a charge-from-grid page is always
    adopted and closed later by the live battery-power verdict (the cloud switch is never proof).
  - *In-flight.* A ledger or desire stamp older than the episode's own last send cannot supersede it (an alert in the
    middle of the value-change call, or a blind de-escalation `turn_off`, keeps its episode).
  - *Reserve nudge (round 2).* Only the nudge URA itself applied (`_reserve_last_nudge_pair`) is the same desire; a
    1-point slider move is a new desire.
    When comparing against restored page memory, the pair stored with the page is used if the live pair is unset;
    with no pair known at all, a value and its nudge neighbour are one desire (round 3), so a nudge alternation
    never gets "no longer needed".
  - *Expiry notice.* "still not applied after 6 hours; URA keeps re-sending it on a backoff (next in about 5 min,
    then up to hourly)": the reopened episode restarts the schedule, so "hourly" is said only when that is true.
  - *Page queue.* Close notices queued by a value change are sent by that same call (a concurrent service call
    cannot flush them), and none is spawned after teardown.
  - *Second failure.* After a "resolved" notice, a second rollback in the same CFG episode pages again (once per
    episode), and the 6 h expiry notice is sent.

### 2.6a Which "charge from grid" switch is real (operator-confirmed 2026-10-06)

There are three entities with "charge from grid" in the name. Only one tells you what URA commanded.

| Entity | Source | What it means | Does URA use it? |
|---|---|---|---|
| `switch.iq_battery_hacs_charge_battery_from_grid` | Enphase **cloud** (`enphase_ev`) | **The real setting.** ON only while URA is grid-charging (arbitrage/attain). | **Yes — the write leg and the truth.** Every EV/plug start gate and the breaker read this one. |
| `switch.enpower_482348004678_charge_from_grid` | **Local** Envoy (core `enphase_envoy`) | The Envoy's local view of the charge-from-grid setting. It read ON for 7+ days (never OFF in history) while the cloud setting was OFF. **Correction 2026-10-06:** a local `turn_off` from HA DID take effect (state OFF at 11:44, ~2 min after the command) — so this local switch is writable on this firmware, contrary to the earlier assumption. Treat it as a second view of the setting that can drift from the cloud one; URA does not read it for any gate. | **No.** Never treat ON here as "the battery is charging from the grid". |
| `switch.charge_from_grid_schedule` | Enphase cloud | Whether the Enphase grid-charge schedule feature is enabled. | No. |

**If you see "charge from grid = ON" on a dashboard:** check the cloud switch above and `sensor.ura_energy_coordinator_battery_strategy` (`mode`, `arbitrage_active`, `last_verified_write_charge_from_grid`). If the cloud switch is OFF and the battery is discharging, nothing is grid-charging.

**Don't toggle "Charge battery from grid" in the Enphase app.** That app setting is the cloud switch URA owns: URA turns it on only for planned arbitrage/attain charges and off afterwards. Turning it OFF in the app is harmless (URA re-commands when it needs it); turning it ON can grid-charge outside URA's plan until URA notices and turns it off.

EC-HOUSE-ENTITY-DEFAULTS-1: no entity id is a code default any more. The local switch is the `energy_charge_from_grid_entity` option ("Charge-from-grid switch"), pinned into this house's options by the one-shot migration; the role-aware lookup still routes writes and gates to the cloud entity.

---

## 3. Knobs and where they live

Placement follows the "Numbers Get Knobs" ladder
(see CLAUDE.md 2026-07-16): module constant → options flow → Number
entity, based on how often it should legitimately be turned and whether
turning it should require code review.

### 3.1 Number entities (live-tunable from dashboard)

| Number entity | Default | What it does |
|---|---|---|
| `number.ura_energy_coordinator_arbitrage_charge_lead_time_min` | 180 min | How many minutes before peak the grid-charge chunk starts. Recently tuned 360 → 180 organically (v5.17.1 planning notes). Pure knob turn, zero code. |
| `number.ura_energy_coordinator_excess_solar_soc` | 95% | SOC at which surplus solar routes to L2 EVSEs before exporting. |
| `number.ura_energy_coordinator_fill_priority_soc` | (< excess) | Companion pause-until threshold; must be below `excess_solar_soc`. |
| Battery drain targets per solar class | (per-class) | Per-class Numbers set how low the EC will allow the battery to drift off-peak on `excellent / good / moderate / poor` days. The `very_poor` Number is retired (Build 2): very-poor nights use the Poor value. |
| `switch.ura_energy_coordinator_battery_aware_ev_charging` | ON (since 2026-07-17) | BAEC master switch. OFF = shadow mode (observability only). Mirrors the options-flow toggle live, both directions. |
| `number.ura_energy_coordinator_dp_must_start_by_min_past_midnight` ("Latest charge start") | 180 (03:00) | Car charging always begins by this time regardless of battery drain progress. The only BAEC number left on the device page — the 4 advanced ones (Decision delay, Charging time buffer, Typical charge needed A/B) plus Overnight house load estimate are registry-disabled (re-enable in UI) and live in the options flow instead. |

### 3.2 Options flow (per-deployment structure — infrequent changes)

- TOU schedule bindings (`sensor.pec_current_tou_period` and season
  windows).
- **Every energy entity is a role-worded option with NO code default
  (EC-HOUSE-ENTITY-DEFAULTS-1).** Battery mode / reserve / grid connection /
  charge-from-grid controls, cloud read-backs + last-update stamp, solar
  forecasts, weather, per-charger switch / power / energy today / energy
  this month / breaker / current limit (Garage A and B), L1 plugs, mains
  power readings 1/2 (battery-aware EV house load), pool pump speed / power,
  generator status, solar-follow grid sensors. On this house a one-shot
  setup migration copied the former code defaults into options (only for
  keys that were unset AND whose entity is in the registry; flag
  `_ec_defaults_pinned`); the migration's own write does not reload the CM.
  A second install starts with these blank. Editing any of them reloads
  the CM so the new entity takes effect. A configured entity that is
  missing or unavailable on two consecutive hourly scans (first scan after
  HA start) raises a Repairs issue `ec_role_entity_<key>`; it clears when
  the entity recovers or the option is removed. Unconfigured battery /
  pool roles emit no writes.
- **Battery-Aware EV Charging section (v5.21.0):** enable toggle +
  Latest charge start, with a collapsed "Advanced (rarely change)"
  apron for Decision delay, Charging time buffer, Typical charge
  needed — Garage A/B, and Overnight house load estimate. Saves apply
  LIVE (no reload); the enable toggle and the device switch stay in
  sync both directions.
- **Cloud-verification section — D2 detection knobs (v5.21.0,
  promoted from constants):** Battery level disagreement alert
  (pp, default 10, **0 = detection off**), Disagreement confirmation
  time (min, default 5), Cloud update delay alert (s, **0 = alert
  off**, delay still shown on the sensor).

### 3.3 Reviewed constants (change requires code review)

Live in `energy_const.py`. Do NOT expose these as dashboard knobs —
changing them silently would invite untracked drift.

- `SOLAR_MONTHLY_THRESHOLDS` (line 81) — P25/P50/P75 per month.
- `CONSUMPTION_REGRESSION_V1` (line 141) — the v1 fitted regression
  coefficients (temp / season / EV term). Reproducible from a fit;
  making it a knob would defeat that. Currently in SHADOW mode
  (v5.18.0 R1): the estimator computes predictions but legacy
  day-of-week still drives decisions during a 14-day observation.
- `TOU_BOUNDARY_TICK_DELAY_S = 5` (line 196) — the at-boundary tick
  delay past a TOU boundary. **Kill switch:** set `< 0` to disable the
  at-boundary tick and fall back to the pre-v5.17.3 5-minute-aligned
  cadence.
- `R7_USE_UNIFIED_PROJECTOR = True` (line 1144) — v5.18.0 unifies all
  rung/attain projections behind a single `EnergyProjector` primitive
  with no behavior change. Kill switch: set to `False` to fall back to
  per-site projection code paths.

---

## 4. What to watch (sensors and attributes)

The primary dashboard sensor is:

**`sensor.ura_energy_coordinator_battery_strategy`** — state is the
current battery mode (`self_consumption` / `savings` / `backup`); a
`(degraded telemetry)` suffix indicates cloud-fallback tier is
driving decisions. Attributes to watch:

| Attribute | Meaning |
|---|---|
| `arbitrage_phase` | `inactive` / `charging` / `attain` / `solar_attain` — which arbitrage state machine leg is running. `attain` = peak-buffer top-off; `solar_attain` = riding solar toward the target. |
| `peak_buffer_target` | The SOC target the arbitrage chunk is charging toward. |
| `drain_targets` / `drain_targets_effective` | Operator drain values (raw) vs what the strategy acts on (floored at reserve, monotone across classes). Equal on a valid ladder; a difference means an inverted ladder (the `threshold_ladder_violation` anomaly also fires). |
| `target_day_class` | Today's solar classification (excellent / good / moderate / poor / very_poor). |
| `arbitrage_chunk_completed` | `True` once the completed-chunk HOLD (v5.17.1) has locked reserve until the TOU boundary. |
| `arbitrage_charge_lead_time_min` | Currently effective lead-time knob value. |
| `next_high_rate_transition` | ISO timestamp of the next TOU boundary the EC is planning around. |
| `charge_window_opens_at` | When the arbitrage grid-charge window will open. |
| `forecast_outlook` | Plain-English one-liner ("expect ~28 kWh solar; peak buffer target 60%"). |
| `optimization_summary` | One-sentence "why the battery is doing what it's doing right now" (v4.7.x D4). |
| `current_grid_cost_per_hour` | Live $/hr = net import kW × the EFFECTIVE import rate (base + delivery adders) from the TOU engine; 0 when exporting. Before v5.103.98 it used the base rate (~33% low). |
| `next_decision_boundary` | Next TOU transition + expected action. |
| `current_holds_active` | Any active holds: `evse_battery_hold`, `arbitrage_compound_load`, `grid_import_cap`, inclement `partial_hold`, blind-hold, etc. |
| `evse_paused_by_arbitrage` | Which EVSE switches are currently paused by EC. |
| `evse_force_charge_until_iso` | If you invoked a force-charge override, when it expires. |
| `control_grid_enabled` / `control_reserve` / `control_mode` | v5.17.0 — the current *commanded* value the EC last wrote (write-verify comparison target). Diverges from the sensor's actual reading = write drift. |
| **Rung / gate attrs (v5.17.2)** | `rung`, `rung_reason`, `attain_projected_soc`, `attain_solar_term_pct` — visibility into the arbitrage_solar_attainability_ladder (rung 0 = short-circuit closed, rung 1 = solar-refill projection, rung 2 = full charge). Projections are now clamped to `[0, 100]` for display (v5.17.4 fix for the 836% artifact). **Solar horizon:** rung projections extrapolate the observed charge rate only while it is daylight (sunrise to sunset from `sun.sun`, fallback 07:00-19:00). Before sunrise and after sunset only the forecast solar term counts, so `arb_projection_rung1` equals `arb_projection_rung0` and the EV-pause rung (rung 1) cannot start at night. **Redirect credit (EV-ARBITRAGE-RUNG1-WAIT-OSCILLATION-1):** rung 1 credits only the EV draw *not* covered by grid import, `clamp(ev_kW − (net_power − battery_charge), 0, ev_kW)`, and needs a fresh `net_power` (≤ `DEFAULT_NET_POWER_MAX_AGE_S`, 180 s); a grid-fed EV earns 0 and cannot start rung 1. The credit is shown as `arb_rung1_redirectable_kw` (a float on ticks that evaluated rung-1 entry, `None` otherwise). Once rung 1 has paused the EVs, its "solar collapsed, escalate" exit is held until the charge-rate window holds only post-pause samples (about one 5-min tick on the live path), so the pre-pause rate cannot flip it straight back. Night release, solar-collapse and the counterfactual exit are not held. |
| `current_park_floor` / `park_floor_source` / `effective_release_floor` | The floor the battery is parking at and the EV drain-release floor built from it. On arbitrage WAIT ticks these now match what is commanded (the drain floor), so the EV drain rule releases at that floor (about 30% on a poor night) instead of `reserve_soc`. |

Other sensors:

- `sensor.ura_energy_coordinator_energy_battery_decision` — last
  battery decision as a discrete record (arbitrage phase transitions,
  reserve moves, mode changes).
- `sensor.ura_energy_coordinator_arbitrage_savings_today` /
  `_cycle` / `_total` — dollars saved by battery discharge at mid-peak/peak
  (v5.103.98 maths: see §4.3).
- `sensor.ura_energy_coordinator_energy_battery_full_time` —
  projected time-to-full at current charge rate.
- `sensor.ura_energy_daily` — daily energy totals; carries the
  `predicted_consumption_source` marker so you can see whether the
  v1 estimator or the legacy day-of-week baseline drove today (v5.18.0
  SHADOW mode marker).

**`sensor.ura_energy_coordinator_ev_charging_plan`** (v5.20.0) — the
BAEC state machine: `hold_only` → `hold_pre_eval` → `eval_transition` →
`transitioned` → (`must_start_forced`). Attributes: `since`,
`must_start_by_dt`, `last_eval_at`, `last_eval_snapshot` (the arithmetic
behind the latest decision — first place to look when asking "why
did/didn't it transition"), and in shadow mode the `shadow_*` mirrors.
The sibling EVSE status sensor reports `dp_paused` as a distinct pause
reason.

**`soc_resolution`** (attr on battery_strategy, v5.20.0) — which SOC
source is driving (`primary_envoy` / `cloud_fallback` / lkg), per-source
values + ages, `divergence_pp`/`divergence_active`, and
`cloud_settings_lag_s`/`_active`. Both detection legs validated live
2026-07-17 (Envoy dropout → cloud_fallback; cloud lag 2777s → lag
alert active).

### 4.3 Money and forecast maths — ground truth (updated 2026-11-02)

Card EC-COST-AND-FORECAST-MATH-1. Audit `docs/planning/AUDIT_ec_savings_and_cost_forecast_math.md`;
plan `docs/planning/PLANNING_ec_savings_and_tomorrow_forecast.md` rev 5. Code at the cited
file:line wins over this section; fix the section in the same commit when they disagree.

**Rule INV-RATE-1:** every rate is read live from the TOU engine on each tick
(`energy_tou.py:546` export, `:554` effective import, `:559` off-peak effective import). Nothing
caches a rate, so a tariff edit applies on the next tick.

**Saved today (v5.103.98, live after restart).**
- Accrues at DISCHARGE, in mid-peak and peak only. Off-peak discharge earns $0.
- Per tick: `served_kWh × (effective import rate now − basis / RTE)`, RTE = the "Battery Efficiency" Number (default 0.85; was a fixed 0.90 before Build 2). Rows store the RTE at write time. Battery-to-grid export at peak books its own row (`basis_source` ending `:export`), only on ticks where the DTG was desired ON and only when positive
  (`energy.py:4136`, `discharge_savings_usd` in `energy_billing.py`). `served_kWh` = battery
  discharge that served house load (not export).
- **Basis = B2 cost inventory** (`ArbitrageInventory`, `energy_billing.py:888`; applied in
  `_apply_arbitrage_tick`, `energy.py:4574`). Each charge tick adds kWh at its own price:
  - the grid share (min(charge, grid import)) at the effective import rate of THAT tick. Normal
    overnight charge is off-peak; an attain grid buy at mid-peak/peak is costed at that rate;
  - the solar share at the export credit forgone;
  - unsplit charge at the off-peak effective rate.

  **Daily charge-source sensors (v5.108.10, EC-BATTERY-CHARGE-SOURCE-DAY-1).** The same
  per-tick split is summed per day inside `PeakAvoidanceTracker.accumulate`
  (`energy_billing.py`) and shown as `sensor.ura_energy_coordinator_battery_charged_from_grid_today` and
  `sensor.ura_energy_coordinator_battery_charged_from_sun_today` (kWh). Both carry `unsplit_kwh_today`
  (charge while grid net was unknown) and the latest tick's `grid_charge_kw` / `solar_charge_kw`
  (None when net was unknown). The totals reset at local midnight with the tracker's other
  "today" values (`_maybe_reset`, keyed on the `dt_util.now()` date the EC passes, not the
  Envoy `*_today` counters) and ride in the existing `peak_avoidance_snapshot`, so a same-day
  restart keeps them and a snapshot from an earlier date is discarded. Split maths unchanged.

  Discharge removes kWh at the running average, so it never moves the basis. The inventory is
  capped at SOC × capacity (cost scaled with it), persisted (saved every 3 changed ticks and at
  unload), and restored at boot. If the restore fails or SOC is unknown it retries. It is seeded
  from SOC at the off-peak rate on first run. Below 0.1 kWh the basis falls back to the off-peak
  effective rate (`basis_source=empty_fallback`).
- Knobs (reviewed constants, `energy_const.py:218-230`): `ARBITRAGE_DISCHARGE_ACCRUAL_ENABLED`
  (kill switch), `ARBITRAGE_COST_BASIS_MODE` (`inventory` | off-peak), `ARBITRAGE_INVENTORY_MIN_KWH`,
  `ARBITRAGE_INVENTORY_SAVE_EVERY_TICKS`.
- Rows: `arbitrage_cycles` discharge rows (`kwh_discharged`, `off_peak_rate`=basis,
  `displaced_rate`, `savings`, `basis_source`). Today/cycle totals read discharge rows only.
  `cycles_*` = distinct local days with savings; raw tick counts are `discharge_ticks_*`.
- Peak avoidance gives the battery zero credit, so energy is never counted twice with arbitrage.
- Known limits: on the cutover night the lifetime total counts pre-deploy charge once at charge
  time and again at discharge. Discharge to export is not removed from the inventory; the SOC
  cap corrects it.
- **Savings are SIGNED (Build 2, operator 2026-11-02).** `discharge_savings_usd`
  (`energy_billing.py:951`) has no clamp: a mid-peak/peak discharge whose basis / RTE exceeds
  the effective rate (e.g. an attain mid-peak grid buy plus RTE loss) books a NEGATIVE row
  (`energy.py:4632` writes any non-zero amount). Today/cycle/lifetime sums carry losses
  (`SUM(savings)`). The predicted-bill counterfactual takes a negative pace
  (`sensor.py:11326`, bill without arbitrage < predicted). Lifetime = the live table sum; the
  seeded baseline is only the fallback when the table reads empty (`_arb_lifetime`,
  `sensor.py:11810`; the old `max(baseline, live)` hid net losses). Off-peak discharge still
  books nothing. The legacy charge-time path (kill switch False) keeps its own `< 0` guard.

**Forecasted import today** (`predicted_import_kwh`, `energy.py:13000`): `max(consumption −
production, 0)`. No battery subtraction: over a whole day the battery can't cancel a deficit
unless it ends the day lower, and the solar that refills it is already counted in production.

**Energy cost today** was audited CORRECT and is unchanged.

**Consumption forecast / Net tomorrow / predicted cost — Build 2 (built 2026-11-02, branch
`fix/ec-forecast-build2`, NOT yet live).** All display/log only; INV-SHADOW-1 holds (the consumed
`predicted_consumption_kwh`, `_prediction_temperature`, DP house load and battery_full_time are
unchanged while `CONF_R1_ESTIMATOR_SHADOW_ONLY=True`).
- **D0 (gate, measured):** inputs `data/energy_fit/ec_forecast_daily_inputs.csv` from
  `scripts/probes/ec_forecast_daily_extract.py` (energy_daily + recorder hourly stats; Solcast
  "tomorrow" state at the end of the previous evening's 20:00 hour). Backtest
  `scripts/probes/ec_tomorrow_forecast_backtest.py`, 44 target days 09-17..10-31, temp = ACTUAL
  (high+low)/2 (no forecast history; upper bound): Option A net MAE **35.84** (v1 arm) vs
  Option B (same-weekday history) **41.62** → A ships. Per-arm A net MAE: v2 35.37, hvac_zone 28.02,
  trailing-14 33.13, weekly persistence 43.10. All arms biased high in October.
- **D8:** `select_forecast_for_date` (`energy_forecast_tomorrow.py:39`) picks the daily entry whose
  datetime is the LOCAL target date; feature = (temperature + templow)/2; missing → None, never
  `forecast[0]` or the current temp. EC `async_forecast_temps_for_date` (`energy.py:8866`) fetches
  the full list (TTL `FORECAST_DATE_CACHE_TTL_S` 900 s). Today's value feeds ONLY the predictor's
  shadow arm (`set_shadow_temp` / `_compute_shadow_arm`, `energy_forecast.py:360/368`).
- **D9:** pure `compute_consumption_regression(target_date, temp, consts)`
  (`energy_forecast.py:90`; `_compute_v1` is a wrapper). v2 refit (`fit_consumption_regression.py
  --version v2`): window 2026-03-21..09-30 (energy_daily starts 03-06, no winter data), Oct holdout.
  **v2 FAILED its gate**: holdout MAE E1 47.40 / E2 41.67 vs v1 27.33 (fall dummy learned from a hot
  September; a v1-shape refit with hourly-mean temp scores 34.91, so the window drives it).
  `CONSUMPTION_REGRESSION_ACTIVE = "v1"` (`energy_const.py:211`); `CONSUMPTION_REGRESSION_V2`
  (`:184`, E1 coefficients, logged only). Contradiction: the earlier "2026 refit, October holdout
  14.1" note in this section is not reproduced by the committed script and data; code wins.
  **hvac_zone arm PASSED** (`HVAC_ZONE_REGRESSION_V1`, `energy_const.py:225`): zone kWh = a +
  b·max(out − in, 0) (no heating slope fit), in = zone thermostat trailing 7-day mean, + trailing
  14-day (consumption − ΣAC). Coefs a/b: Z1 10.4088/1.8013, Z2 8.1831/1.4297, Z3 3.7732/1.0803.
  Holdout 20.75 (n=27); caveat: plain trailing-14 consumption scores 22.19. Recorder inputs come
  from a tracked background task (`FORECAST_DAILY_INPUTS_REFRESH_S` 3600 s), cancelled at teardown.
- **D3:** `_async_refresh_tomorrow_forecast` (`energy.py:9088`, every `FORECAST_TOMORROW_REFRESH_S`
  900 s, called from `_forecast_tick`, `energy.py:7223/8834`): target = LOCAL today + 1; net =
  consumption(ACTIVE arm, D8 temp) − Solcast tomorrow + bias, bias = mean of the newest
  `FORECAST_NET_BIAS_DAYS` (14) energy_daily (import − export) − (consumption − solar). No fallback
  (`missing_input`). `sensor.*_predicted_energy_tomorrow` reads it (`aggregation.py:2498`);
  `NET_TOMORROW_MODEL = "v1_solcast"` (`energy_const.py:247`) = Option A, the consumption-minus-Solcast
  model above (D0 gate passed 2026-11-02, net MAE 35.84 vs 41.62); `"historical"` selects D3b
  (local-weekday history). (Corrected 2026-12-01: this line used to say `"historical"`.)
- **D4:** cost = Σ_p share_p · net · rate_p(t_p) (`price_net_kwh`, `energy_forecast_tomorrow.py:195`):
  shares from the last `FORECAST_PERIOD_MIX_DAYS` (14) whole local days of energy_history
  (kW × dt_h, bucketed by local time + `_period_at`), t_p = first hour-midpoint of period p on the
  priced day, import at the effective rate, export at the engine export rate. < 3 days of mix →
  the day's hour-weighted rate. Never an instant rate; `CONF_EXPORT_REIMBURSEMENT_RATE` is no
  longer read by aggregation. Predicted energy/cost TODAY = −(EC `predicted_net_kwh`) (sign: the
  sensor is import − export). Week/month kWh keep the history model with LOCAL boundaries.
- **D5:** table `energy_forecast_log` (PK target_date, arm; `database.py:81`), one batch per day at
  ≥ `FORECAST_LOG_LOCAL_HOUR` (21) local: arms v1, v2, hvac_zone, dow_legacy, weekly_persistence;
  `consumed=1` on dow_legacy while shadow is on. Accuracy (`forecast_accuracy`,
  `energy_forecast_tomorrow.py:263`) → tomorrow sensor attr `accuracy` (per arm mae_7d/30d,
  bias_30d; the D3 arm adds net_mae_30d, cost_mae_30d, log_rows).

The D10 shadow flip and R2 are later Tier-3 cycles.

**AC inputs (SPAN panel integration, wiring operator-confirmed 2026-11-02):**
| Unit | Power | HVAC zone thermostat |
|---|---|---|
| AC 1 | `sensor.span_panel_ac1_power` / `_ac1_consumed_energy` | zone 1 (`climate.thermostat_bryant_wifi_studyb_zone_1`) |
| AC 2 | `sensor.span_panel_ac_2_power` / `_ac_2_consumed_energy` | zone 2 (`climate.up_hallway_zone_2`) |
| AC 3 | `sensor.span_panel_ac_3_power` / `_ac_3_consumed_energy` | zone 3 (`climate.back_hallway_zone_3`) |

- Hourly statistics run from 2025-03 (Wh, converted to kWh).
- The furnace is on its own circuit (`sensor.span_panel_furnace_power`).
- Use thermostat temperatures, not house-zone averages, because house zones ≠ HVAC zones.
- EV source series: `span_panel_car_charger_consumed_energy`, then `garage_a_evse`.
  `garage_b_evse` is junk.

### 4.1 Observability WebSocket (v5.17.0)

Read-only HA WebSocket API (`docs/websocket_api.md`) surfaces anomaly
rows and control_* series into the URA PWA without polling. Zero
writes; server-side clamped `limit`; hard-coded column allowlist. Feed
the PWA M4 alerts + activity feed.

### 4.2 Utility bill check (SmartHub hourly statistics, v5.103.76)

Card EC-BILL-UTILITY-DIVERGENCE-FROM-STATS-1. Plan:
`docs/planning/PLANNING_ec_bill_divergence_from_smarthub_stats.md`.

- **Source.** Two EC options fields, *Utility import statistic* and *Utility export
  statistic* (`energy_utility_import_statistic_id` / `..._export_...`), hold the utility
  integration's hourly long-term statistic ids (e.g. `smarthub:smarthub_energy_sensor_...`).
  Blank import id = feature off; the old `energy_utility_meter_entity` branch then runs unchanged.
  When the ids are set, statistics take precedence and are the only publisher.
- **How it runs.** Every decision cycle *schedules* (never awaits) a background refresh at most
  once per `UTILITY_STATS_REFRESH_MIN` (60 min), single-flight, cancelled on EC teardown
  (`energy.py` `_maybe_schedule_utility_refresh` / `_cancel_utility_refresh`). The query is
  `statistics_during_period(..., "hour", types={"change"})` on the recorder executor, starting
  at local midnight of the previous cycle start. `recorder` is not a manifest dependency; the
  refresh skips when the recorder is not loaded.
- **Pricing.** Each hour is priced at its local hour-start through the same TOU engine calls as
  counter-mode billing (`get_effective_import_rate` / `get_export_rate`): usage priced with URA's
  price book, not the PEC invoice (no taxes, riders, PCRF). The fixed $32.50 service charge appears
  only in `utility_last_cycle.utility_bill_estimate`.
- **Lag.** SmartHub imports once a day (~16-17 UTC) carrying the previous local day, so the newest
  hour is 13-38 h old. `utility_stale` turns true past `UTILITY_STATS_STALE_H` (48 h).
- **Same-window rule.** A local date counts only when its 23:00 row exists (DST-safe). The current
  window is `[cycle_start, min(day after newest complete day, today))`; EC's side is
  `energy_daily` over exactly those dates (`ec_days` may be lower if EC rows are missing). An
  empty window publishes `None`, never 0 or 100. The last completed cycle appears as
  `utility_last_cycle` once the utility covers it completely.
- **Attributes** on `sensor.ura_energy_coordinator_predicted_bill`: legacy `utility_kwh` (utility
  import), `envoy_kwh` (EC billed import, name kept), `utility_divergence_pct` (kWh), plus
  `utility_source: statistics`, `utility_cost`, `ec_cost`, `utility_divergence_cost(_pct)`,
  `utility_window`, `utility_days`, `ec_days`, `ec_underpriced_days`, `utility_data_age_h`,
  `utility_stale`, `utility_last_cycle`, `utility_stats_refreshed_at`, `utility_stats_error`.
  Sign: utility minus EC (positive = EC under-counts).
- **Bill prediction (EC-BILL-PREDICTION-FORECAST-1).** State = utility cost to date
  (`utility_cost`) + forecast of the remaining days + the rate-file service charge once. Remaining
  days run from the utility window end (not today) to the next cycle start; each is priced at the
  same-weekday mean of the last 4 weeks (`BILL_FORECAST_DOW_WEEKS`), else the trailing 7-day mean.
  Attributes: `prediction_source` (`utility`; `unavailable` when stats are stale or missing or the
  cache is from another cycle window; `learning` before day `BILL_FORECAST_MIN_DAYS`=3;
  `ec_uncorrected` when no utility statistic id is set: the old EC straight line, which reads
  20-34% low), `actual_to_date`, `remainder_cost`, `remainder_days`, `fixed_charge`,
  `actual_window_end`, `cycle_end`, `days_remaining`. Accuracy ledger (`energy_state` key
  `bill_forecast_ledger`, one snapshot per day, scored at cycle close from
  `utility_last_cycle.utility_bill_estimate`, unscored 7 days after close without coverage,
  `no_horizons` when no day-7/14/21 snapshot exists): `accuracy_mape_by_horizon` (days 7/14/21),
  `accuracy_cycles_scored`, `last_cycle_actual`, `last_cycle_error_by_horizon`,
  `ledger_days_this_cycle`. Display only; no decision reads it.
- **Reading it (F1 caveat).** EC's `energy_daily` before 2026-10-09 is priced below the lowest
  possible effective rate on many days. `ec_underpriced_days` counts window days whose EC average
  import rate is below the TOU engine's floor for that date; while it is above 0, a large positive
  cost divergence is mostly EC history, not the utility.

---

## 5. How to intervene safely

**Rule of thumb:** if a Number/Switch entity exists for it, turn that.
Don't reach past URA to the Enphase app / Envoy directly unless you're
diagnosing degraded telemetry — the EC will detect the divergence and
may sweep it back (with the v5.17.5 stand-down protecting you if
telemetry is stale).

### 5.1 "The car didn't charge overnight"

1. Check `sensor.ura_energy_coordinator_battery_strategy` attributes:
   is `current_holds_active` empty? Was there an
   `evse_battery_hold` all night?
2. Confirm the drain-pause release ran at off-peak boundary — v5.15.0
   fixed the dead-band where a static floor (10) vetoed against the
   live commanded floor (15–40). If it didn't, capture the log and
   file a regression.
3. Check the EVSE switch entity states directly.

### 5.2 "The battery held at X% all peak and didn't discharge"

- Read `current_holds_active`. Inclement `partial_hold` or
  arbitrage-completed HOLD will legitimately pin reserve high.
- Check `arbitrage_chunk_completed` — if `True`, the v5.17.1 lock is
  in effect until the TOU boundary (this is by design, invariant
  I-AH1).
- Check for `(degraded telemetry)` suffix — blind-hold total contract
  (v5.17.5) will freeze at reserve floor when SOC is truly unknown.

### 5.3 "It grid-charged when the day looked good"

- Check `target_day_class` — the EC may have classified the day
  `moderate` or worse against the monthly P25/P50/P75 threshold. The
  monthly thresholds mean an "80°F sunny day" that's great in December
  is only P50 in June.
- Check `forecast_outlook`.

### 5.4 Tuning arbitrage timing

`number.ura_energy_coordinator_arbitrage_charge_lead_time_min` is the
right knob. 180 min is the current default (down from 360 organically).
Lower = tighter/riskier (may not finish the chunk before peak); higher
= safer margin but you may charge during more expensive minutes.

### 5.5 Excess-solar diversion threshold

`number.ura_energy_coordinator_excess_solar_soc` (default 95). Lower
this to be more aggressive about diverting to EVSEs before export;
raise it to prioritize battery top-off.

### 5.5a EV SOC-threshold jurisdiction — who governs which window

The EVSE SOC knobs are TWO owners' engage points, not one hysteresis
loop. Their non-overlapping shifts across a summer day:

| Window | Governing owner | Behaviour |
|---|---|---|
| Sunrise → 14:00, **SOC < 80** (off-peak daylight) | **Fill priority** (row 8, `fill_priority_soc`=80) | HOLD the car — battery fills first. Releases at SOC 80 → ensure-on charges on cheap off-peak while solar pushes battery toward 95. Fired live 2026-07-23 07:59:55. **Not the only owner here:** while attain/arbitrage is grid-charging the battery, the arbitrage breaker hold (row 3/6, `_paused_by_arbitrage` label `breaker`) also holds the car. Fill-priority only claims a charger that is ON, so it never claims a car the breaker hold already turned off; when grid charging ends with SOC still below the fill target, the arbitrage release hands the car to fill-priority instead of turning it on (v5.103.21, EV-ARBITRAGE-RELEASE-IGNORES-FILL-PRIORITY-1). At or above the fill target the release turns the car on as before. |
| 80–95 band, daytime | **Plain TOU** | Hands-off; no solar-aware interference either way. |
| **SOC ≥ 95** + forecast ≥ 5 kWh, never peak | **Excess-solar** (row 10, `excess_solar_soc`=95) | Turn ON (overriding TOU pause). Cut off the instant SOC dips **below 95** OR forecast < 5 kWh OR peak starts — NOT at 80. Worst-case battery give-back through this path ≈ 5 SOC points. |
| Peak | TOU pause (row 12) | Battery needed; EV off. |
| Night off-peak | Ensure-on | Cars charge (v5.5.5 deadlock fix; fill-priority inert at night). |

The 80–95 dead band is asymmetric by design: **pause-until 80, resume-at
95** — two owners' thresholds, not a single loop.

**Fill-priority re-pause band (EV-FILL-PRIORITY-SOC-CHATTER-1).** Fill
priority itself is now hysteretic: it resumes at `fill_priority_soc` (80)
but, after a resume *on the SOC-reached edge*, does not re-pause that
charger until SOC drops **below** `fill_priority_soc −
DEFAULT_FILL_PRIORITY_REPAUSE_HYSTERESIS_PCT` (module constant, rung 1,
default 3 → floor 77; SOC exactly 77.0 is inside the band and does NOT
pause, 76.9 does). Fixes the 79↔80 chatter the ~11.6 kW EV draw caused at
the single threshold. Mechanics (`energy_pool.py`, EV + plug mirror):
- Per-pool RAM-only latch `_recently_released_by_fill_priority` (dict id →
  monotonic). Set ONLY at the terminal FP resume when `resume_soc_met`
  (forecast-decay resumes do not latch — the forecast side has its own
  `DEFAULT_FILL_PRIORITY_SAFETY_MARGIN_KWH` band). Not persisted, not an
  owner declaration (never a peer hold / classifier entry).
- Consumer: the FP pause gate only — a latched id is not re-paused. The
  excess-solar deferral and the `_fill_priority_would_hold` publish keep the
  global verdict. The arbitrage hand-off adds one per-id term (`evse_id not
  in latch`) so a latched charger is not handed to FP while an unlatched
  sibling still is.
- Discharges: D1 inert window (daily), D2 peer-owner steal at loop top (EV:
  grid_cap, battery_drain, TOU, arbitrage, load_shed, blind_window, dp;
  plug: TOU, battery_drain, load_shed — `_proactive_offpeak_holds` is
  deliberately NOT a steal: it is off-peak ensure-on's own claim, re-made
  every off_peak tick, and counting it wiped the latch every tick in the
  off_peak-daylight window, review A-HIGH-1), threshold change (the latch
  stores the `fill_priority_soc` it was set under; a different threshold
  pops it, review D-L1), D3 force-charge (unconditional), D4
  `release_all_fill_priority` (plug: before the grid-charge early return),
  D5 below-floor sweep (sole floor authority, every non-inert tick, ON or
  OFF chargers; SOC `None` leaves it), D6 observation mode (`energy.py`
  else-branch of `if not self._observation_mode:` clears both), and prune on
  EVSE/plug removal.
- The band is read at call time (`energy_const.` attribute); `0` = legacy
  single threshold (kill switch). The FIRST pause (no latch) is unchanged.
  After a restart the latch is cold → at most one extra first-pause toggle.
  A latch survives a car-session gap (cost ≤ band SOC) — intended.
- Accepted residuals (reviews B/D): a different car replugged inside the
  band is not paused until SOC < floor (≤ band SOC of battery; B-LOW-1); a
  restart/reload/observation exit inside the band costs one extra
  first-pause off/on cycle because the latch is RAM-only (B-LOW-2); the
  arbitrage hand-off latch term is effectively unreachable (D2 pops the
  latch once arbitrage owns the id) and is kept as harmless
  defence-in-depth (D-L2).

**⚠️ Two knobs share the value 80 — do not conflate.**
`fill_priority_soc` (when morning cars wait for the battery) and
`energy_ev_battery_drain_soc` (the blind-window envelope's ride-cut bar,
§2.5a) both default to 80 in this deployment but are INDEPENDENT knobs.
Tuning one does not move the other.

### 5.6 Kill switches

- **Battery-Aware EV Charging:** flip
  `switch.ura_energy_coordinator_battery_aware_ev_charging` OFF (or the
  options-flow toggle — both apply live). Mid-transition OFF reverts
  cleanly: sticky release un-pauses the car once TOU/peers permit, the
  reserve floor collapses when the pause set drains. Feature falls back
  to shadow mode, not silence.
- **D2 divergence detection:** set "Battery level disagreement alert"
  to 0 in the cloud-verification section (detection off, attr cleared);
  "Cloud update delay alert" 0 = alert off, delay still displayed.
- **Poor-night WAIT floor:** set the poor drain slider
  (`number.ura_energy_coordinator_off_peak_drain_poor`; very-poor nights use
  it too since Build 2) equal to `reserve_soc`. Arbitrage WAIT then parks exactly as before the
  2026-10-03 change (at `reserve_soc`, never below it).
- Disable the at-boundary tick: set `TOU_BOUNDARY_TICK_DELAY_S < 0`
  in `energy_const.py`.
- Disable the unified projector: set `R7_USE_UNIFIED_PROJECTOR = False`
  in `energy_const.py`.
- The last two require code change + reload; they exist for
  revert-if-broken, not for routine tuning.

---

## 6. Recent version history (for context)

| Version | What changed (operator-visible) |
|---|---|
| v5.15.0 | EV charge-start dead-band fix (drain-pause reads live commanded floor, off_peak-gated, L1/L2 parity). |
| v5.16.x | All battery writes cloud-first; local Envoy demoted to witness (accepted-then-ignored on fw 8.3.x). Write-verify N=3 self-heal alarm. |
| v5.17.0 | Observability WebSocket API + `control_*` attributes on battery_strategy. |
| v5.17.1 | Tier-3 arbitrage completed-chunk HOLD (invariant I-AH1). `arbitrage_charge_lead_time` Number. |
| v5.17.2 | Rung / gate observability attrs; solar_attain phase; STATUS_STALE retirement. |
| v5.17.3 | At-boundary TOU tick (+5s past the boundary). Kill switch `TOU_BOUNDARY_TICK_DELAY_S < 0`. |
| v5.17.4 | Rung projection solar-horizon bound; [0,100] display clamp (836% artifact fix). |
| v5.17.5 | Blind-hold total contract: true blind = freeze, degraded = decide normally with suffix, peak blind de-escalation, sweep stand-down, breaker guard fails closed. |
| v5.17.6 | Storm precharge exempted from blind freeze (bounded by 30-min SOC freshness). |
| v5.18.0 | R1 consumption-estimator shadow; R7 unified projector; storm-precharge bound. |
| v5.19.0 | Behavioral write-verify: conduct check + pending watchdog + command_trail (caught a real wedge day one). |
| v5.20.0 | Cloud-reliance D2 (soc_resolution tiers, divergence + cloud-lag detection) + Battery-Aware EV Charging shipped dormant (Tier-3: 2 CRIT + 7 HIGH found/fixed pre-deploy). Dead-accumulator recorder exclusion. |
| v5.21.0 | BAEC control surface: options-flow section (live-apply both directions), cognitive-simplicity renames, device slim-down, shadow eval, D2 detection knobs promoted to options. **BAEC ACTIVATED by operator 2026-07-17 ~20:47.** |
| v5.18.0 | R1 consumption estimator v1 in SHADOW (regression + EV term; 14-day observation; `predicted_consumption_source` marker). R7 projection unification (single `EnergyProjector`; kill switch; no behavior change). |
| (EV-ARBITRAGE-RUNG1-WAIT-OSCILLATION-1, pending ship) | Rung-1 redirect credit capped to EV draw not covered by grid import (fresh `net_power` required; grid-fed EV → no rung 1); rung-1 escalation held until the rate window is all post-pause (~1 tick live); new attr `arb_rung1_redirectable_kw`. Closes the 11-08 daylight EV off→on→off loop and the daylight-horizon plan's F6 sunrise residual. |
| v5.103.98 | Saved today accrues at mid-peak/peak discharge against a B2 cost inventory; cost/hr on the effective rate; forecasted import = max(consumption − production, 0). See §4.3. |
| v5.103.x (Build 2, pending ship) | Signed arbitrage savings (losses book negative); tomorrow forecast Option A (local date, Solcast, bias), date-keyed forecast temp, per-period pricing on live TOU rates, per-arm prediction log; v2 refit failed its gate (v1 stays), hvac_zone arm logged. See §4.3. |
| (unreleased — EC daylight horizon + poor-night floor) | Rung projections extrapolate the observed rate only in daylight (no night rung-1 EV pause/resume loop, 10-01 incident). Arbitrage WAIT holds the poor/very_poor drain floor (park only, no grid charge); drain sliders = `reserve_soc` restore the old WAIT. Plan: `PLANNING_ec_daylight_horizon_and_poor_night_floor.md`. |
| v5.108.45 | EC strategy revision build 1: R1 "Keep Charge for Planned Refill" (no off-peak drain of energy a grid refill replaces, per-night latch) and R2 "Size Overnight Grid Fill" (winter pre-dawn need-sized fill, fail closed to the cap) behind one effective-buffer-target seam; HVAC pre-heat gate tracks the effective target. See §2.1. |
| (build 2 part A, unreleased) | R2 zero-fire trip-wire (one NM per winter night the fill could not be sized) + fire-check attrs `buffer_need_sized_evaluations_tonight` / `buffer_need_last_night`; manual §2.1 corrected (no battery export today) and `NET_TOMORROW_MODEL` line corrected. |
| v5.108.46 (EC strategy Build 2) | Summer Peak Export (R3b, ships OFF): DTG reconciler + fixed daily stop, margin 2.0, REV 6 acceptance rubric. Smart Battery Fill (R1+R2 one switch), R2 evening window, Fill Safety Margin 1.4, R2 shortfall trip-wire. Battery Efficiency Number (0.85) + Measured sensor. very_poor drain tier retired. TCOS 0.020688 (PEC tariff 2026-10-01). See §2.1. |
| v5.109.19 | Enphase write resilience: battery-physics witness for charge-from-grid (`cfg_outcome`), one write episode with one page + one resolved notice, capped-exponential CFG re-send backoff that respects the Enphase integration's own backoff. See §2.6b. |

## Charge-onset & the turn-on surface (v3 funnel — SHIP DORMANT)

Card: **EVSE-CHARGE-ONSET-TIME-1**. Plan: `docs/planning/PLANNING_evse_charge_onset_time_v3_funnel.md`. Ships with `DEFAULT_ENERGY_EVSE_CHARGE_ONSET_ENABLED = False`; operator flips it on via `switch.ura_ev_charge_onset_enabled` after live checkpoint.

### The turn-on surface — canonical map (~15 sites, none singular)

| # | Site | Class | v3 |
|---|---|---|---|
| 1 | `energy_pool.py` EVSE off-peak ensure-on (~1508) | START grid — LIVE | **P0 funnel-routed** |
| 2 | `energy_pool.py` Plug off-peak ensure-on (~3488) | START grid — LIVE | **P0 funnel-routed** |
| 3 | `energy.py` DP reversion (`_apply_dp_reversion` ~5234) | START grid — latent (0 fires in 21 nights) | **P0 inline guard** (in-suite test only) |
| 4 | `energy_pool.py` EVSE drain-release (`determine_battery_drain_actions`) | START grid | **P0** inline gate + funnel-routed |
| 5 | `energy_pool.py` Plug drain-release (mirror) | START grid | **P0** inline gate + funnel-routed |
| 6 | `energy_pool.py:2454` Arbitrage release | START grid (off-peak-gated) | **GATED** via `_proactive_offpeak_holds` peer (v3 fix-up D-HIGH-1) |
| 7 | `energy.py:7568/7663` Load-shed release | START grid (rare) | P1 — LEFT UN-GATED (v3) |
| 10 | `energy_pool.py:2604` EVSE FP resume (incl. `forecast_decayed` dusk-grid leg) | START grid | **GATED** via funnel (v3 fix-up D-HIGH-2) |
| 10b | `energy_pool.py:4021` Plug FP resume | START grid | **GATED** via funnel + threaded `must_start_by_min` (v3 fix-up D-HIGH-2) |
| 11 | `energy_pool.py:1767` Grid-cap resume | situational | P1 — LEFT UN-GATED (v3) |
| 12 | `release_all_*` toggle-OFF paths | config/edge | P1 — LEFT UN-GATED (v3) |
| 8 | `energy.py:5332` DP must-start-by | ESCAPE (03:00) | BYPASS |
| 9 | `energy_pool.py:1655` Excess-solar | SOLAR (true) | BYPASS |
| — | force-charge (`_force_charge_until`) | admin override | BYPASS |

### The funnel

`_charge_on_or_defer(self, evse_id, switch_entity, now, enabled, onset_str, must_start_by_min, *, bypass_onset=False, proactive_log=False)` on both `EVChargerController` and `SmartPlugController` (`energy_pool.py`). Returns `[turn_on]` or `[]`; refuses turn-on inside the onset hold window. `_evaluate_onset_gate` (shared free helper) evaluates gate + clamped must-start-by. Deferrals recorded per-controller in `_onset_deferred` (union published as `binary_sensor.ura_ev_charge_onset_active`).

### P1 rationale (LEFT UN-GATED in v3)

Each P1 site was reviewed and left un-gated in v3 to keep the ship surgical: fill-priority (#10/#10b) resume includes multi-leg forecast logic, arbitrage (#6) has TOU gating semantics, load-shed (#7) is rare and fires from `energy.py` with a distinct emission shape, `release_all_tou` (#12) is a bulk drain path. Follow-up cards should route each through the funnel once the surface stabilizes; per operator directive, an un-gated charger that starts early is left running (INV-NO-INTERRUPT).


### v3 fix-up notes (post-review)

- **B-CRIT-A**: `ECEVChargeOnsetEnabledSwitch` is a bespoke subclass that overrides `async_turn_on/off`, `_retry_restore`, `_handle_ec_ready`, and `async_added_to_hass` to route through `EnergyCoordinator.set_ev_charge_onset_enabled` (fan-out to both controllers). Never revert to a bare factory — the drain gate reads controller attrs, so the mirror-only setattr shipped by the factory leaves the gate inert.
- **D-HIGH-1** (arbitrage): peer check on `_proactive_offpeak_holds` at the arbitrage release site blocks the exit-CHARGE turn-on when the charger is onset-deferred.
- **D-HIGH-2** (fill-priority): both tiers' FP resume paths now route the turn-on through `_charge_on_or_defer`. Plug FP gains a `must_start_by_min` kwarg threaded from `_dp_must_start_by_min` (mirrors the drain kwarg).
- **D-MED-2** (drain-site sensor): drain-site inline gate marks `_onset_deferred` when held (`battery_out_of_capacity and not overnight_release and not daytime_release`) so `binary_sensor.ura_ev_charge_onset_active` reflects drain-site holds. Daytime `soc_recovered` leg remains INTENTIONALLY ungated (baseline preservation).
- **C-MEDIUM-1 future-edit hazard**: #4/#5 (drain-release) gate via an INLINE boolean (`overnight_release = battery_out_of_capacity and (onset_permits or dp_forcing or must_start_by_reached)`), NOT via a funnel call. A future edit to the funnel WILL NOT reach them. Tests `test_wirein_ev_drain_release_held_via_determine_actions` / plug companion anchor this.
- **`release_all_*` (#12)** — `release_all_grid_cap` (both tiers) and `release_all_fill_priority` (both tiers) remain un-gated in v3 (rare edge paths; follow-up card recommended).


### Billing meters for other installs (PLANNING_ec_billing_emporia_counters, REV 4)

The two existing options-flow fields point the billing path at per-install meters — no entity ids are hard-coded in code:

- `CONF_ENERGY_GRID_IMPORT_ENTITY` — a POWER sensor (W or kW) OR an energy daily counter (kWh or Wh, `total` / `total_increasing`). PEC install today uses the Emporia `sensor.mains_vue_3_mainsfromgrid_energy_today` counter.
- `CONF_ENERGY_GRID_EXPORT_ENTITY` — same, for export. PEC install uses `sensor.main_panels_mains_vue_3_mainstogrid_energy_today`.
- `CONF_ENERGY_BILLING_SOURCE` — "Bill from" named select: **Auto** (default — detect counter vs power by `unit_of_measurement`), **Meter totals** (force counter accrual), **Power readings** (force the legacy power-integration path).

Counter detection: `_is_counter_mode()` in `energy_billing.py` checks the import slot's uom (`kWh` / `Wh`) when source is Auto; Meter totals force counter mode unconditionally. The counter path pro-rates deltas across TOU boundaries by calling the shared `TOURateEngine.get_next_period_change_dt(t)` and `get_effective_import_rate(t)` / `get_export_rate(t)` **by reference at each slice time** — no rate tables cached across ticks or slices.

Flat-rate installs are supported: a single-period rate file labelled `off_peak` covering `[0,24]` passes `_validate_parsed_data` (loader at `energy_tou.py:320` requires an `off_peak` period but imposes no minimum period count). The accrual loop handles `get_next_period_change_dt` returning None by pricing the whole delta at the current rate — no infinite loop, no dropped delta.

## Charger-only house (WIGTON-EVSE-EVIQO-1)

A house can run the Energy Coordinator with only an EV charger: no Envoy, no
battery, no solar, no time-of-use plan. Two config-derived predicates decide what
the EC does there. Both are computed once at EC construction
(`EnergyCoordinator._apply_charger_only_profile`, energy.py) and pushed to every
owner; a change takes the parent reload (`energy_rate_plan_source` is in
`EC_CONSTRUCTION_ENTITY_KEYS`). Neither reads live entity health, so an Envoy
outage at a battery house never silences its pages.

**`battery_configured`** (`energy_const.battery_configured_from`): True when any
battery read or write key is set (`BATTERY_PRESENCE_KEYS`): `energy_envoy_entity`,
`energy_battery_soc_entity`, `energy_stream_battery_soc_entity`,
`energy_cloud_battery_soc_fallback_entity`, `energy_reserve_soc_entity`,
`energy_storage_mode_entity`, `energy_charge_from_grid_entity`,
`energy_grid_enabled_entity`, `energy_battery_power_entity`,
`energy_battery_capacity_entity`, `energy_cloud_reserve_oracle_entity`,
`energy_cloud_charge_from_grid_oracle_entity`,
`energy_cloud_storage_mode_oracle_entity`. False turns off: the "Envoy Offline", the
cloud settings-lag page, "Battery
level unknown before rate change", grid-charge-switch, Storm Guard, overnight fill
(not sized / fell short), storm grid-charge, summer export zero-fire, export
load-shed and EVSE-paused-for-fill pages; the DTG reconcile and the monthly RTE
measurement; the blind-window guard (`blind_hold_active` and its snapshot read
False); the battery owners of the EVSE / plug controllers (drain, fill priority,
arbitrage); drain precedence; `force_redispatch`; and any battery write reaching
`_execute_service_action`.

**Rate plan source** (`energy_rate_plan_source`, Energy options step, "Rate plan"):

| Value | Engine | Rate-driven actuation |
|---|---|---|
| `legacy` | rate file if the toggle is on and the file loads, else built-in PEC | on (unchanged) |
| `rate_file` | rate file is required | on only when the file loaded (`tou_file_status: ok`); a missing or rejected file fails closed |
| `builtin_pec` | built-in PEC, file never read | on |
| `none` | built-in PEC (cost arithmetic unchanged) | **off** |

`none` is not valid when a battery is configured: the options form rejects it ("A
home battery needs a rate plan. Choose your rate file or the built-in plan."), and
a stored `none` that meets a battery resolves to `legacy` at runtime with one
WARNING per EC construction (`rate_plan_none_overridden_by_battery`).

"Off" means: no EVSE / smart plug / pool command from the TOU, excess-solar,
grid-cap, drain, fill-priority or arbitrage owners (each returns no actions and
books no pause); no solar-follow current-limit write (`_write_amps`); no drain
precedence command; no import-driven load shedding at a battery-absent house
(`_update_load_shedding` releases any active tier through the normal restore path,
then returns; a critical safety-hazard shed is still applied and held for
`HAZARD_SHED_HOLD_NO_RATE_PLAN_S` = 30 min, then released the same way, or at the
first tick after a restart); and a backstop in
`_execute_service_action` drops any command whose target is a configured EVSE
switch, EVSE current limit or smart plug. In plain words: under "No rate plan" URA
never starts, stops or throttles the charger on its own, including the grid import
cap and solar charging, and never sheds loads for grid import (safety-hazard sheds
still apply).

Discharge on entry: a hold URA itself placed before the switch to `none` (an EVSE
or plug it paused, restored from the DB, or a solar-follow current limit it lowered)
is handed back once, at a battery-absent house only. A battery house whose
`rate_file` failed closed (`_rate_plan_none` True while the battery strategy runs)
releases nothing: a restored arbitrage / drain / fill / blind-window hold released
raw mid grid-charge is the breaker case, and that house also keeps the pre-cycle
load-shed path (its EVSE / plug commands are still dropped by the backstop).
`_release_own_holds_for_no_rate_plan` (first step of the
decision tick, skipped in observation mode) sends one `switch.turn_on` per held
EVSE / plug that is off, clears that hold only after the call succeeded (a failed
call is retried next tick), and asks
`SolarFollowController.release_own_limits_no_rate_plan` to write the saved
pre-throttle amps (or 48 A for a touched bay left below the sanity floor). These go
through `_dispatch_own_release`, the one narrow bypass of the backstop: release
services only (`switch.turn_on`, `number.set_value`), never a battery entity. A hold
the load shed also owns is left to the load-shed release. The SOC-trust refusal does
not apply to these releases (there is no SOC at a charger-only house). Never fires
at a rate-plan house: both helpers return at once when actuation is permitted.
HVAC energy constraint is published neutral (mode `normal`, offset 0, reason "no
rate plan configured"), so HVAC never coasts or sheds on a peak the house does not
have. The EC still reports charger power, state and energy.

Key absent: one rule, `energy_const.rate_plan_source_for_absent_key`, used by both
the runtime and the form default: `legacy` if a battery is configured or the legacy
rate-file toggle (`energy_tou_rate_file_enabled`, default on) is on, else `none`. An
unknown stored value is treated as absent. The form default is always what the
runtime resolves, so the form never shows a value the runtime is not running. On an
install with no stored key, saving the form with that default untouched writes
nothing and changes nothing. A charger-only house with the toggle on (the default)
resolves `legacy`; picking `none` there differs from the default and is written.

Watch: `sensor.ura_tou_period` attributes `rate_plan_source`,
`evse_control_permitted`, `battery_configured`.

What protects Madrone (rate file, key absent = `legacy`): the golden-day replay
`test_ec_charger_only_profile.py::test_madrone_golden_day_byte_identical` covers
one recorded day of the TOU / ensure-on / onset / reserve / HVAC-constraint path. It
does NOT exercise excess solar, the grid import cap, load shedding, solar-follow,
L1 smart plugs, EVSE slot B or the pool. Those hold by inspection: every new gate
requires `_battery_configured is False` or `_rate_plan_none is True`, and both are
fixed at Madrone (battery configured, source `legacy`).

Known residuals: cost sensors under `none` still price on PEC
(EC-COST-DISPLAY-NO-RATE-PLAN). HVAC winter pre-heat (`hvac_predict.py`
`_check_pre_conditioning`, ~823-845) runs on a fixed 05:00-06:00 window
(`OFF_PEAK_END_HOUR - PREHEAT_LEAD_HOURS`) and ignores the rate plan; it only matters
where an HVAC coordinator runs, and is left unchanged.
