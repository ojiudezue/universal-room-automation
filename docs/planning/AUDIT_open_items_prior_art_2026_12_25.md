# AUDIT: prior art for five open items (read-only)

Run 2026-12-25 ~18:00 CST (`date` = Fri Dec 25 18:01 CST 2026). Read-only. Surfaces searched: code, `kanban.data.yaml` + `kanban.history.yaml` (python yaml load) + `docs/planning/KANBAN.md`, `docs/planning/AUDIT_*/PLANNING_*/RUNBOOK_*`, memory bodies, `.vibememo/users/ojiudezue/entries`. One live read-only query (item B, `ssh ha`, sqlite `mode=ro`) and one live grep of `/config/configuration.yaml` (item C). Card ids below are as in `docs/planning/kanban.data.yaml`.

Bottom line: all five items already have a card, most with measurements. None is "new". Only C (operator decision pending) and B (one pending option turn) are cheap config actions; A is already solved by config; D is real but investigation-gated; E is fixed apart from one preview check.

---

## A. Empty hallway camera "person" holds Madrone at home

**Existing card:** `CENSUS-STATIONARY-CAMERA-PHANTOM-1` (presence thread, status `waiting_me`, created 2026-12-20, updated 2026-12-25 02:20, due 2027-01-02 09:00). Same item, not a neighbour.

**Prior art found**
- Code guard already exists: Stuck-Signal D1 (v5.35.0, never-zero rule v5.36.1), `camera_census.py:3035-3221`, discount applied at `camera_census.py:2170`, window `DEFAULT_STUCK_CAMERA_HOURS=3.0` at `const.py:6862`. `CONF_STUCK_CAMERA_HOURS` is read from options but not in the options flow (card `prior_art_2026_12_20`). Design doc: `docs/planning/PLANNING_stuck_signal_watchdog.md`.
- Audit: `docs/planning/AUDIT_camera_held_false_home_2026_12_20.md` (ura-prober, 2026-12-20 18:00-18:25). Verdict NO-GO on a new D1 fast path (would remove ~33% of the hold, none of the flips).
- Frigate ghost history: memory `reference_frigate_ghost_evidence_chain.md`, `FRIGATE-RETIRE-1` (done), `CENSUS-GHOST-DEDUP-1` (done), `CAMERA-STUCK-SENSOR-TRIPWIRE-1` (done), `CAMERA-ZERO-FIRE-DETECTORS-1` (done), `PERIMETER-PHANTOM-XCORR-1` (done).
- Config fix already applied: operator ruling 12-20 (no permanent mask, interior masks cut face/name production; temporary doorway mask allowed if the ghost is new). Frigate2 mask `temp_doorway_away_2026_12` on `master_hallway` applied 12-20, backup `~/config/config.yaml.bak-2026-12-20-pre-hallway-mask` on 192.168.13.18. REMOVE ON RETURN (due 01-02).

**Measured**
- 12-20: Master Hallway only all-away hold in the window; 14 away->arriving flips that day, median 7.7 min, max 78 min, same box every time (x 0.545, y 0.065), score 0.71-0.77, first seen 09:24 daylight.
- 12-21: same class on Game Room (HVAC zone_1 went home for 2 min) and Foyer (60 s arriving). Corrects the audit's "only camera" line.
- Re-counts 12-23 and 12-25 (card `recount_*`): one HVAC-relevant flip in about 3 days, under the card's "about once a day" bar. The 12-24 14:33 CST flip was camera-only, 61 s, HVAC untouched. The 12-23 13:53-14:24 home_day was NOT a camera ghost: an exterior face label (Oji) put him inside the house while all trackers were away. That is a different producer, noted on the card, not yet carded separately as far as the card text shows (unknown whether a card exists).
- Revival trigger for a code fix (card `revival_trigger_d1`): a second interior camera all-away hold >=30 min with no corroboration, or Master Hallway on >=3 days, or a false arriving edge shown to cost something.

**Genuinely missing:** nothing for the hallway case. Open residual: the 12-23 identity-from-exterior-face home_day (different producer, F4->F2 path); the card flags it but I did not find a separate card id.

**Recommendation: already solved by config (Frigate temp mask) + measured no-build. Do not build a new guard. Remove the mask 01-02.**

---

## B. ~2 s Home Assistant freezes about once a minute (garbage collection)

**Existing card:** `HA-GC-GEN2-PAUSES-1` (health_monitor thread, `waiting_me`, approval explicit, WSJF 6.5, created 2026-10-14, last updated 2026-12-10). Same item; the title is nearly the operator's phrase.

**Prior art found**
- Code in this repo: none. `grep gc.collect/freeze/set_threshold` over URA finds nothing; the card's `research_2026_10_14` says nothing on the house calls the collector explicitly. The fix lives in the separate Health Monitor repo `~/Code/ha-health-monitor` (v2.2 `gc_freeze` knob + `gc_refreeze_h` option, v2.3 freeze-pause excluded from 1 h GC stats). Related cards: `HM-V22-NEXT-SLICE-1` (done), `HM-V21-LIVE-VALIDATION-1`, `AUDIT_ha_health_monitor.md`.
- URA-side stalls already removed: HVAC `_high_draw_time_s_7d` (v5.103.56, vibememo 205), `_devices.py` boot stall (v5.103.58, vibememo 207), v5.103.59 boot stalls (vibememo 208). Those were URA; the residual GC stall is "not URA".
- Cause analysis: ~5M tracked objects heap (1.47M dict, 591k list, 432k function, 188k YAML nodes, 30.7k DeletedRegistryEntry, HACS repo objects), Python 3.14.6 (3.14.5 reverted the incremental GC; card marks this as context only, never compared on this house). No leak (growth a few hundred objects/min).
- Applied: `gc_freeze` on 10-14 06:58 (gen-2 max 1.8 s -> 197 ms, stalls 46/h -> 0-3/h at first); `gc_refreeze_h` 0 -> 4 h on 10-24 ~22:05Z. Freeze effect decays with uptime.
- Incident to remember: 11-24 ~22:40 CST, `profiler.start_log_object_sources` OOM-killed Core (7.9 GB). Memory `feedback_no_profiler_object_sources_live.md`; card `incident_2026_11_24_profiler_oom` (KANBAN.md:5748). Do not use profiler object-sources on live HA. Wigton note: leftover `/tmp/hawatch.sh` + profiler asyncio debug cleanup is queued (KANBAN.md:860); `WIGTON-HA-UNRESPONSIVE-1` closed 10-20 (176k probes, max 1.1 s, cause was Wigton UDM IPS), unrelated to GC. Beszel is the per-container memory source (memory MEMORY.md line on profiler).

**Measured**
- 10-14: 59 gen-2 collections in ~50 min, mean 1,804 ms, 44 of 50 stall samples gen-2 GC.
- 10-27, 11-02, 12-10: discriminator (`sensor.hahm_loop_stalls` under 5/h) NOT MET each time; 11-02 13-46/h most hours; 12-10 18 stalls in the last hour, 78% python_gc (but `gc_overlap` attribute says 0 of 18, so the GC share is internally inconsistent, an HM-repo question).
- Today (my one read-only query, recorder `statistics` for `sensor.hahm_loop_stalls`, hours in the ssh host's clock): 12-24 hourly mean 2-25/h (daytime 8-25/h, overnight 2-9/h); 12-25 07:00-12:00 pinned at the 50/h sensor cap, then 13:00 0.9/h, 17:00 15.4 (max 50). So the claim "still above 5/h most daytime hours" is still true on 2026-12-25. The 12-25 pinned block (likely a restart or other event) is unexplained; I did not investigate it.

**Genuinely missing:** the card's own next step was never taken in 6 weeks: lower `gc_refreeze_h` 4 -> 2 (options-flow change on the HM entry, attended). Beyond that, secondary heap trims (deleted registry entries, templates, HACS) are parked behind it; no code is needed in URA. `gc_overlap` vs `by_class` disagreement is an HM bug question.

**Recommendation: config-only. Turn `gc_refreeze_h` 4 -> 2 attended, re-read hourly stalls for a day; if still failing, card the HM-repo heap trim. No URA build.**

---

## C. Recorder writes: trim the noisiest writers

**Existing cards:** `RECORDER-WRITE-RATE-ATTENUATION-1` (platform, `waiting_me`, tier 1, rank v6 t5 e2, created 2026-10-20, updated 2026-12-10); related done cards `RECORDER-BLOAT-LOGFLOOD-1` (done 10-14, three log floods), `RECORDER-CHURN-SWEEP-URASENSORS-1` (done 10-22, v5.103.78, URA sensors 55.5/h vs 923/h), `HA-CPU-LOAD-REVIEW-1` (done 09-29), `DB-SIZE-GROWTH-1` (URA DB thread), `FRONT-SIDE-PTZ-CHATTER-1` (done). Memory `reference_recorder_excludes_runbook.md`, `project_optimizer_db_write_flood_incident_2026_06_09.md`.

**Prior art found**
- Ledger and undo steps: `docs/planning/RUNBOOK_recorder_excludes.md` (rows from 2026-04-28 to 2026-10-20; last row `sensor.hahm_loop_lag_p95`). Grep this BEFORE adding any exclude.
- Audit: `docs/planning/AUDIT_recorder_write_rate_2026_10_20.md` (ESPectre 5.0k/h, UDM 1.8k+2.0k/h, jaya_3 distance 886/h) plus a 2026-11-11 re-measure with families table and staged YAML for batch 2a.
- 10-20 batch applied and verified: excluded set 9,448 rows/h -> 0 after the 09:59 CDT restart (audit "Measured after restart").

**Measured**
- 2026-11-11 02:00 CST (24 h, read-only): 3.35M state rows/day (~140k/h, rising from 2.92M on 11-06), DB 10.9 GB (was 15.3 GB). No single entity above 1.9k/h. Families: SPAN 42k/h (571 entities, 30%), Beszel 16.4k/h (502, 12%), wall-kiosk `system_log.write` 101k events/day (74% of event rows, ~3% of all rows; websocket "Connection lost" loop; belongs to `URA-V8-PANEL-RENDER-SPIN-1`).
- I did NOT re-measure today. The card has had no action since 12-10 ("not re-measured").
- Live check (read-only grep of `/config/configuration.yaml` over ssh): no match for `span_panel_*_produced`, `ura_wall`, or `beszel`. So batch 2a (SPAN produced-energy globs, ~9k rows/h, 84 of 92 never change, zero consumers) is still NOT applied; the `sensor.ura_wall_*` exclude promised by KIOSK-NATIVE-DASH-PORT-1 (`ha_config_2026_12_08_aggregates`) is also not applied. (If recorder config also lives in a `packages/` file I did not search it; unknown.)

**Genuinely missing:** (1) apply batch 2a exclude globs (YAML already written in the audit; takes effect at next restart, do not restart for it; add ledger row); (2) `sensor.ura_wall_*` exclude; (3) operator picks on 2b Beszel (-16k/h, but 195 mini-graph cards on `lab_servers`/`lab_uptime` lose history) and 2c SPAN poll 15 s -> 30 s (not recommended without an energy review, URA reads SPAN live); (4) fresh re-measure since the 11-11 numbers are 6 weeks old and a new writer may have appeared (v9 wall-panel work added aggregate sensors since).

**Recommendation: config-only (reuse RUNBOOK + audit 2a YAML). Fresh read-only top-writers measure first (30 min), then apply 2a + ura_wall exclude at the next planned restart; ask the operator only about Beszel. No code.**

---

## D. Wall panels: v9 sometimes fails to load after a cold start; native port unfinished

**Existing cards:** two.
- `V9-PANEL-LOAD-FLAKE-1` (dashboard, `waiting_me`, created 2026-12-10 18:30, updated 2026-12-17 02:06, WSJF 2.0, tier 1). The load failure.
- `KIOSK-NATIVE-DASH-PORT-1` (dashboard, `in_progress`, created 2026-12-07, updated 2026-12-22, due 2026-12-29 09:00 weekly KS gap watch). The native port. Plan: `docs/planning/PLANNING_ks_native_dashboard.md` (last touched 12-09). Parent `URA-V9-DASHBOARD-1` (in_progress, v5.108.51; D4 CPU gate and build reviews A+B still open). Related: `URA-V8-PANEL-RENDER-SPIN-1`, `WALLPANEL-URA-NOTIFY-1`, `TABLET-FLEET-1`, `WALLPANEL-TOUCH-WITNESS-1` (parked), `PAUSED-ROOM-FLEET-ALERT-1` (done). Audits: `AUDIT_ura_v8_panel_render_spin_2026_10_26.md`, `AUDIT_wall_panel_fit_in_ura_2026_10_20.md`. Memory: `reference_panel_cpu_gate_harness.md`, `feedback_wall_panel_push_quiet_window.md`, `feedback_port_look_1to1_visual_iteration.md`. Vibememo 405, 407, 409.

**Prior art / measured (load flake)**
- 12-10 17:00-18:25, Study B, 9 KS cold starts: v9 loaded about half the time, plugin on or off made no difference. This cleared the 0.5.71 plugin that had been blamed for a "hang" on 12-09.
- 12-11: duplicate Prism-Dashboard global resource and material-you-utilities removed (operator option A, via websocket `lovelace/resources/delete`); did NOT fix it. After that: good loads take 2-3 min, ~half stick at 240 s; HA API answered in ms, no panel errors in HA log.
- 12-12: v9 payload is 3.11 MB compact (7.4 MB file); 40-odd single-room views = 1.51 MB (half); 2109 button-card instances, 256 KB inline JS. Size is a candidate cause, not proven.
- 12-13: ks-watchdog render check (KS-WD-RENDER-1) scored 4 organic cold starts: Master 1/1, Study B 1/1, Study A 0/2 (Reload UI score). Not Study-B-specific. No new cold starts 12-12 to 12-17, so passive data stopped accruing. Watchdog retry already covers panels.
- Native-vs-v9 bench 12-08 (Master, house asleep): CPU mean v8 rooms 45.5%, v9 rooms 36.1%, native only 27.4% (floor 25.8%). The native dashboard bypasses the WebView load path entirely, so finishing it is also the structural fix for the flake.

**Prior art / measured (native port)**
- Built and live on Master/Study B: ura-cards plugin (0.4.4 pushed to Master 12-19), `ura-wall` document, 2 panel sizes (15.6in 1280x720, 10.1in 1280x800 with 1.25x reflow). HA-side aggregates package `packages/ura_wall_aggregates.yaml` and `ura_wall_forecast.yaml`.
- Gap tally 12-15: 37 features = 13 full / 13 summary / 7 link / 4 none (24 non-full; blocked_on design 14, html_card 2, chart_card 2, list_sort 2, popup_page_depth 2, per_user_condition 2). 12-22 gap watch: 23 newer KS releases (to 2026.12.29), candidates for chart cards, popups, per-user roles; none verified on a panel, nothing flipped. Release matrix: `scripts/ura_v9/release_matrix.yaml`.
- Open items from card: `next` (Task 3 device shots, 15.6in check on Master daytime, merge `ks-native-fidelity` to develop, Tier 2 reviews A+B, D0/D3/D4/D5). My read of the card's merge status is unverified; the energy card's resolution says "merged 6a810a114" and "Combined release from main 13:2x" on 12-22, so at least part of it merged.
- Leftover on Master: throwaway probe plugin `ura-probe 0.0.1` still installed (no allowed uninstall command).

**Genuinely missing:** (1) the attended stuck-vs-loaded cold-start compare with a Homelab hold (owed since 12-10, still the card's `next`); (2) decision between a smaller per-panel v9 (drop per-room views, ~half payload) and a KS-side fix, or simply making native the start page on the panels (the bench numbers favour it); (3) verifying which of the 24 non-full native rows the new KS releases unblock; (4) Master 15.6in on-device check, v9 D4 CPU gate on the real build, reviews, README Validated table.

**Recommendation: real remaining work but already planned and measured; reuse KIOSK-NATIVE-DASH-PORT-1 plan + KS gap watch. Treat "native as the panel start page" as the likely fix for the flake instead of more WebView debugging, and ask the operator whether to do the attended compare at all. Small gap, not new work.**

---

## E. v9 energy page: controls header hidden behind controls; grid export missing at top

**Existing card:** `V9-ENERGY-CONTROLS-HEADER-AND-EXPORT-1` (dashboard, `waiting_me`, tier 1, created 2026-12-16, updated 2026-12-22 13:01). Same item. Related: `V9-EV-ONSET-AND-HISTORY-1` (done), `V9-WIGTON-ENERGY-TAB-1` (shipped_organic), `AUDIT_v9_energy_page_facts.md`, `PLANNING_ura_v9_dashboard_build.md`, vibememo 404 (energy charts inline SVG).

**Prior art found / status**
- Header fix DONE 12-16: `pages.py` controls tile now flows header-then-controls (button-card centred `#container` with `height:auto`; controls were absolute at 74 px). Verified live in Chrome at 1899 px (card `done_2026_12_16`).
- Grid export DONE 12-16b: after the operator asked for an import/export lockup like the SPAN flow, the "Sent to grid" column was replaced with an "Energy today" strip: grid in, grid out, net, solar, battery out (recorder change of Envoy lifetime discharged since midnight), battery in, house used, plus this-cycle in/out. Generator row omitted (no generator energy source).
- Native ura-wall equivalent DONE: `energy-today` card in ura-cards 0.4.2 under Power now. Native has no controls tile, so the header fix does not apply there.
- 12-22 regression on the panel (every `kpi` card drew as a placeholder, values as dashes) FIXED (merged 6a810a114): panel's card-type registry had dropped `kpi`; a probe plugin reinstall restored it; `push()` now refuses to save when a declared card type is missing and skips reinstall when the sha matches. Cause of the drop unknown.
- Also done on this page: EV "why paused" line, coloured status pill, plan text hidden while resting, L1 base load remeasure (180 W; L1 adds ~1.40 kW).

**Residual (card `residual`):** no all-time export figure shown because Envoy `lifetime_net_energy_production` (3.5 MWh) and Enphase cloud `site_grid_export` (8,153 kWh) disagree and are unreconciled. Open check: the native Why-paused line renders only when `sensor.ura_energy_coordinator_ev_charging_status == paused`; the card says preview Energy the first time it reads paused. Family is away until the new year so no car charges before then. I did not verify the live state of that sensor today.

**Genuinely missing:** only that one preview, and the unreconciled all-time export source (a separate energy-data question, carded as residual, no id).

**Recommendation: already solved (shipped 12-16, regression fixed 12-22). Close on the one paused-state preview when a car next pauses; do not rebuild.**

---

## Summary table

| Item | Card (status) | Verdict |
|---|---|---|
| A hallway ghost | CENSUS-STATIONARY-CAMERA-PHANTOM-1 (waiting_me, due 01-02) | Already solved by config (temp Frigate mask); no new code |
| B GC freezes | HA-GC-GEN2-PAUSES-1 (waiting_me) | Config-only: `gc_refreeze_h` 4 -> 2 |
| C recorder writes | RECORDER-WRITE-RATE-ATTENUATION-1 (waiting_me) | Config-only: apply staged excludes after a fresh measure |
| D panel load + native port | V9-PANEL-LOAD-FLAKE-1 (waiting_me), KIOSK-NATIVE-DASH-PORT-1 (in_progress) | Small gap; planned work, native start page is the structural fix |
| E energy page | V9-ENERGY-CONTROLS-HEADER-AND-EXPORT-1 (waiting_me) | Already solved; one preview left |

Unknowns: whether the 12-23 exterior-face home_day has its own card; recorder config outside `configuration.yaml`; current KIOSK-NATIVE-DASH-PORT-1 merge state; the cause of the 12-25 07:00-12:00 stall-sensor cap block.
