# AUDIT: ura-v9 inspiration feasibility ("install what they did?")

Card: URA-V9-DASHBOARD-1 · Read-only audit, 2026-12-05 · No HA state, dashboard or resource changed.
Plan under test: `docs/planning/ARCHIVE_ura_v9_dashboard_design_history.md (design record; build spec PLANNING_ura_v9_dashboard_build.md)` (§0, §4.4, §6.3a D1-D14, §7, §7.5).
Spin evidence: `docs/planning/AUDIT_ura_v8_panel_render_spin_2026_10_26.md` + card `URA-V8-PANEL-RENDER-SPIN-1`
(`docs/planning/kanban.data.yaml:34715-34733`). Prototype source: `docs/dashboard-prototypes/ura-v9/gen_b.py`.

## 0. Sources and limits

| Source | How read |
|---|---|
| `github.com/ruudmens/home-assistant-dashboard` @ `deb1e159` (2026-12-04), MIT | `git clone --depth 1` into `/private/tmp/claude-501/ruud/repo`; read only, no code executed. Paths below marked `ruud:` are relative to that clone |
| Live `/config/.storage/lovelace_resources`, `/config/www/**`, `/config/www/community/*/*.js`, `core.entity_registry`, `lovelace.ura_v8` | `ssh ha` read-only (the Samba mount `/Users/okosisi/ha-config` was **not mounted** at audit time) |
| URA source | `custom_components/universal_room_automation/sensor.py`, `domain_coordinators/energy_const.py` |
| HA docs | statistics-graph (https://www.home-assistant.io/dashboards/statistics-graph/), views/subviews (https://www.home-assistant.io/dashboards/views/), 2025.2 release notes |
| Card docs | browser_mod popups (https://github.com/thomasloven/hass-browser_mod/blob/master/documentation/popups.md), Bubble-Card README (https://github.com/Clooos/Bubble-Card) |

Not verified (stated where used): whether Lovelace instantiates off-screen cards on a long view (I believe it does, no
virtualisation, but did not read frontend source); whether `statistics-graph` refetches on an interval; whether
browser_mod builds popup content only on open; whether Bubble-Card 3.2.0 still instantiates hidden pop-up bodies at
view load (the 10-26 audit observed it on v8, version not recorded); apexcharts-card's installed version (bundle string
`2.30.1` is ambiguous); Fire HD 8 viewport. No panel was measured: every "safe" below is a prediction the CPU gate (§D4)
must confirm.

---

## A. Reference repo inventory

### A1. Dependencies (ruud:`README.md` "Quick start", ruud:`demo/config/configuration.yaml:15-25`, ruud:`docs/CARDS.md:3`)
The repo pins **no versions**: "Latest releases from their GitHub repos work" (ruud:`demo/README.md`), button-card
"≥ 7.0.0" (ruud:`docs/CARDS.md:3`). Tested on "Home Assistant 2026.x".

| Requirement | Kind | Used for |
|---|---|---|
| button-card (≥7.0.0) | HACS module | every tile and hero (all of `card_templates/*.yaml`) |
| layout-card | HACS module | wall grid 52 px rail + scroll track (ruud:`dashboards/home_dashboard.yaml:21-35`) |
| card-mod | HACS module | per-card transparency, and the theme's `card-mod-root` font `@import` (ruud:`themes/luxury_dashboard.yaml` last 3 lines) |
| stack-in-card | HACS module | price tile header + chart (ruud:`home_dashboard.yaml:209`) |
| kiosk-mode | HACS module | hide header/sidebar for user `walldisplay` (ruud:`home_dashboard.yaml:5-14`) |
| price-timeline-card (optional) | HACS module | price bar. The repo does not name the GitHub repo; the HACS match is `Neisi/ha-price-timeline-card`, latest v1.3.0 (2025-10-29). It needs a sensor whose `data` attribute is a list of `{start_time, price_per_kwh}` (spot-price shape; its README "tibber"/"nordpool" sections) |
| 3 local JS cards | `/local/dashboards/*.js` modules | see A2 |
| Theme `luxury_dashboard` | theme | colours, Poppins via `card-mod-root` `@import url(fonts.googleapis…)` |
| Poppins TTF (18 files, 2.9 MB in `assets/fonts`) | font | shipped but the theme loads Poppins from Google Fonts, not the TTFs |
| Packages `weather_card.yaml`, `garage_frost.yaml` | HA config | weather curve data; frost planner |
| Phosphor "light" SVG icons (`assets/icons/*.svg`, 240 KB incl. PNG nav icons) | assets | tile glyphs via CSS `mask` |

README links `docs/AUTOMATIONS.md` and `docs/ENTITIES.md`; neither exists in the clone (only `docs/CARDS.md`).

### A2. Local custom JS cards (ruud:`dashboards/`)
| File | Size | What it does | Render behaviour (read from source) |
|---|---|---|---|
| `scroll-track-card.js` | 5.5 KB, 145 lines | wraps a card in an `overflow-x:auto` strip; rubber-band bounce on touch, WAAPI fling at the ends | listeners are touch/scroll only; `will-change: transform` on the content layer permanently (:43); no timers. Idle cost ≈ one promoted layer |
| `light-dimmer-card.js` | 11.1 KB, 265 lines | tall light tile with vertical brightness slider, tap header toggles, hold = more-info, drag dims | `set hass` → `_update()` → `_paint()` on **every** hass update, no "my entity changed?" guard (:38-41, :245-252); CSS transitions 0.15-0.4 s (:72-134); no deps |
| `garage-climate-card.js` | 23.7 KB, 680 lines | heat-pump card: vertical setpoint slider (blue→amber), power/fan/swing buttons, in-card modals | `set hass` → `updateCard()` on **every** hass update, re-sets `bgImage.src` each time (:21-31, :703-715); `@import` of Google Fonts DM Mono + Syne inside the shadow root (:40); `filter: blur(40px)` ambient (:78); `backdrop-filter: blur(4px)` modal (:371); `transition: all` (:326) |

### A3. How the signature visuals are built
| Visual | Mechanism | Evidence |
|---|---|---|
| Room hero photo | button-card `room_images` template computes a CSS `background: url(...)` from light / cozy tracker / `sun.sun` / Christmas date; `img_pattern` variant picks one file per light×TV combo | ruud:`card_templates/tiles.yaml:311-350` |
| Hero clock | `sensor.time` if present, else `new Date()` at render time | ruud:`tiles.yaml:379-390` |
| Tile header chip | button-card `entity_picture` cell `#141414` 36 px rounded, glyph drawn as a white `mask` of a Phosphor SVG | ruud:`home_dashboard.yaml:252-269`, `tiles.yaml:50-59` |
| Lamp / curtain / TV / vacuum art | **static image swap**: card background `url(image_on|image_off)` chosen by state | ruud:`tiles.yaml:60-66`, `:96-115` |
| Car | car photo from a car-integration attribute; cable PNG overlay when plugged; while charging **infinite `@keyframes chargingPulse`** (3 staggered 6 s pulses) on the summary tile and **infinite `@keyframes carGlow` + `filter: blur(10px)`** on the car hero | ruud:`card_templates/car.yaml:125-141`, `:300-321` |
| Price bar | third-party `price-timeline-card` restyled with card-mod | ruud:`home_dashboard.yaml:284-311` |
| Weather curve | button-card JS returns an inline SVG path (24 points, gradient fill, now-dot, rain ticks) from a template sensor's `hours` attribute. The sensor is a **trigger template** that calls `weather.get_forecasts` server-side every 30 min / on change, "keeps the wall display light" | ruud:`card_templates/weather.yaml:74-136`, ruud:`config/packages/weather_card.yaml:1-15` |
| Vertical sliders | only in the two local JS cards (A2) | ruud:`light-dimmer-card.js`, `garage-climate-card.js` |
| Rail | 3 button-cards with PNG `entity_picture`, `navigate` to **separate dashboards** (one wall dashboard per room) | ruud:`home_dashboard.yaml:50-140` |
| Peek / horizontal scroll | `scroll-track-card` around a 7-column layout-card wider than the screen | ruud:`home_dashboard.yaml:147-160` |
| Phone nav | fixed button-card with `backdrop-filter: blur(24px)` | ruud:`card_templates/mobile.yaml:85-105` |

**Pop-ups: none.** The repo has zero pop-ups (no bubble-card, no browser_mod); drill-down is `navigate`
(grep of `dashboards/`). **Charts: none** on wall views except the price-timeline card; the README states "The wall
views avoid charts and other render-heavy cards".

### A4. Fonts
Poppins 300-700 via Google Fonts `@import` inside `card-mod-root` (theme); DM Mono + Syne via `@import` inside
`garage-climate-card`'s shadow root. Hard-coded `font-family: 'Poppins'` in many templates (e.g. `tiles.yaml:245`).

### A5. Per-state image swaps
Yes, central to the look. 28 raster assets (`assets/`, 27 MB). Many are **1.3-1.8 MB PNGs at 500-ish px**
(`bedroom_lights_on.png` 1,826 KB, `tv-on.png` 1,512 KB, `curtains-open.png` 1,522 KB; `livingroom-2.png` is 500x500).
A swap means a fresh decode of that image on state change. The images are ChatGPT-generated for the author's rooms
(README "Customizing"), so they are not reusable for our rooms.

---

## B. What we already have (live, read-only)

Resources: 46 entries in `/config/.storage/lovelace_resources` (all load on every dashboard, including v9). Versions read
from the bundles in `/config/www/community/` and `custom_components/browser_mod/manifest.json`.

| Reference requirement | We have | Version (evidence) | Note |
|---|---|---|---|
| button-card | yes | **7.1.1** (bundle banner) | see B1 |
| layout-card | yes | **2.4.7** (bundle banner) | |
| card-mod | yes | **4.2.1** (bundle `version:`) | per-card only (§7.2); never `card-mod-root` |
| stack-in-card | yes | **0.2.0** (bundle banner) | |
| kiosk-mode | yes | **16.0.0** (bundle + resource `?v=…-v16.0.0`) | |
| price-timeline-card | **missing** | — | and our data is TOU, not spot prices; see C (D6) |
| scroll-track-card / light-dimmer-card / garage-climate-card | **missing** | — | alternatives in C |
| Poppins | **missing** | — | Open Sans already a `css` resource (Google Fonts) — same loading pattern, so Poppins would be one more `css` resource, not `card-mod-root` |
| Theme | no `ura-v9` theme | — | v8 uses `Material-Clean` with `card-mod-root` (spin suspect #2) |
| Phosphor icons | no | — | MDI built in; prototype already uses inline SVG strokes (`gen_b.py:46-48`) |
| Room photos | **none** | — | `/config/www/wallpanel/moods/{dawn,day,evening,golden-hour,morning,night,rain,snow}` = 126 images (manifest: 48 nature, 40 abstract, 38 art), 60-660 KB each (`day/nature_05.jpg` 660 KB > the 120 KB hero cap §7.5.7). Mood art, not rooms |
| Car art | partial | `/config/www/ura_vehicles/cx90_{1..5}.png`, 100-111 KB each | no plugged / charging variants |
| Pop-up engines (for ask 1) | bubble-card **3.2.0**, browser_mod **3.4.2** | bundle banner; manifest | browser_mod JS loads in every browser already (card `WALLPANEL-BROWSER-MOD-POPUPS-1`) |
| Charts (for ask 3) | apexcharts-card (version unverified), mini-graph-card **0.13.0**, plotly, Helios; native `statistics-graph` / `history-graph` | bundles | |
| Phone nav | navbar-card **1.8.0** | bundle `version =` | replaces the reference's backdrop-blur bar |
| `sensor.time` / `sensor.date` | **no** | entity registry | matters for the clock (D2) |

### B1. Verified: button-card 7.1.1 tracks every entity a template reads
The installed bundle wraps `states` in a Proxy (`_createStateProxy`): any `states['x.y']` read inside a JS template
pushes `x.y` into `_monitoredEntities`, and `_hasAnEntityChanged` re-renders the card when any monitored entity's state
object changes. There is no `triggers_update` string in the bundle (0 hits), but it is not needed. `update_timer`
exists (4 hits). Consequences:
- **Corrects** plan §7.3 ("builder confirms whether v7 auto-tracks…") and spin audit suspect 6 ("chips can go stale"):
  on 7.1.1 they do not go stale.
- The real cost of a multi-entity tile is **its re-render rate = the sum of the change rates of every entity it reads**.
  So the §7.3 rule should become "count the entities each tile reads and their churn", not "own entity only".

### B2. Side finding for URA-V8-PANEL-RENDER-SPIN-1
The card's `done_2026_10_26` says three resources were removed (duplicate `prism-dashboard.js`, `/local/plotly-graph-card.js`,
`template-entity-row.js`). All three are **present again** in today's `lovelace_resources`. Either the removal was
reverted or it never persisted. Not fixed here (read-only); worth recording on that card.

---

## C. Per-trait and per-ask feasibility

Cost classes: **static** (renders once) · **state** (re-renders when a read entity changes) · **tick** (timer-driven) ·
**animated** (continuous frames). "Wall safe" is judged against the spin evidence: the spin is a global renderer state
on wake (HA frontend cost, wildcard auto-entities disabling Kiosk Satellite filtering ~50%, and a screen-off spin since
10-25; card lines 34721-34725). No CSS animation was found in v8, so **v9 must add none** or the gate loses its meaning.

### C1. DNA traits D1-D14 (plan §6.3a)
| # | Lightest implementation | Cost | Wall safe? |
|---|---|---|---|
| D1 photo hero | button-card `background: url()` picked by `sun.sun` + room `_lights_on` (copy the `room_images` logic, ruud:`tiles.yaml:329-350`). New assets: 960x540 JPEG ≤120 KB (the reference's 1.8 MB PNGs fail §7.5.7). Home hero can use mood art only if `nature_*` is re-encoded or excluded | state (light + sun) + one decode per swap | **yes**, if `_lights_on` churn is measured first (§6.3 step 0) |
| D2 clock | `sensor.time` does not exist, so either add the Time & Date integration (UI, a config change, no URA code) and read it, or button-card `update_timer: 60s` on the hero only. The reference fallback (`new Date()` at render) would freeze between renders here | tick, 1/min | yes (§7.5.6) |
| D3 icon-chip header | button-card grid area + MDI icon or inline SVG in a 40 px `#16181a` chip (prototype `gen_b.py:61, 127-128`); no mask-image files needed | static | yes |
| D4 object shows state | inline SVG returned by a custom_field (port `pendant`, `car_svg`, `garage_svg`, `lock_svg` from `gen_b.py:136-166` to JS). Charging = static green port glow. **Do not copy** `chargingPulse` / `carGlow` keyframes or `filter: blur` (ruud:`car.yaml:139-141, 300-321`) | state | yes without animation; **no** with the reference's car tile as-is |
| D5 big number | CSS in button-card styles | static/state | yes |
| D6 micro-viz | button-card JS → inline SVG from **attributes already on one entity** (the reference weather pattern). Price bar: URA has the schedule (`domain_coordinators/energy_const.py:20-60` `hours` tuples) but `TOUPeriodSensor` exposes only now/next (`sensor.py:9853-9877`) → needs GAP-2 attribute (e.g. today's periods). price-timeline-card is the wrong fit (spot-price `data` array). Weather curve: needs an hourly list on an entity; the reference uses a trigger template sensor calling `weather.get_forecasts` every 30 min (HA config, not URA code). Use a stable SVG gradient id, not `Math.random()` (ruud:`weather.yaml:102`) | state (source entity; 30-min template = ~2/h) | yes |
| D7 vertical pill slider | see ask 4 | — | display yes; drag = new JS |
| D8 colour rationing | theme tokens (§6.1) | static | yes |
| D9 glyph rail | 7 button-cards with `navigate`, no `entity` (monitor nothing → no re-render after first). **Budget conflict:** 7 rail cards + hero parts exceed §7.5.5's "≤12 button-cards per wall view". Propose counting only entity-bearing cards, or one rail card with 7 nested buttons | static | yes |
| D10 peek | layout-card wider than the screen inside a per-card `card_mod` `overflow-x: auto; scroll-snap-type: x` (no new JS). scroll-track-card only adds the bounce | static | yes |
| D11 ambient glow | view `background:` with two static `radial-gradient`s; no `filter: blur` | static | yes |
| D12 round hero buttons | nested button-cards in hero `custom_fields` (ruud `scene_button`, `tiles.yaml:263-296`) | state (tracker) | yes; each counts toward the card budget |
| D13 one teal sentence | button-card text from a URA attribute (`optimization_summary`, GAP-1 `decision_summary`) | state | yes |
| D14 phone | navbar-card 1.8.0 (have) instead of the reference's `backdrop-filter` bar (ruud:`mobile.yaml:98-99`) | static | n/a (phone) |

### C2. Ask 1 — per-room quick-control pop-ups (v8: 53 bubble-card pop-ups, `lovelace.ura_v8` rooms view)
| Option | How | Cost | Wall verdict |
|---|---|---|---|
| bubble-card hash pop-ups (v8 way) | 1 pop-up card per room on the view | v8 instantiated all 53 bodies at view load (10-26 audit); backdrop blur unless `bg_opacity: 100` / `performance_mode: performance` (Bubble README) | **no** (best GPU suspect on `rooms`) |
| browser_mod popup | room card `tap_action: fire-dom-event` → `browser_mod.popup` with the room's cards inline (documented "Browser call", popups.md) | nothing on the view until tapped (on-demand creation **unverified**); JS already loaded globally | **conditional**: allowed only if gate step G6 passes |
| subview | room card `navigate` → `subview: true` room page with `back_path` (HA views doc) | one page at a time; the reference's own pattern | **yes (default)** |

Recommendation: **one generated room template, two shells.** The generator emits each room's 3-6 quick tiles once and
wraps them (a) as a subview for the wall and (b) as a browser_mod popup body for the phone (and later the wall if G6
passes). "Full room page optional" then holds on both. This also matches the pushback already on
`WALLPANEL-BROWSER-MOD-POPUPS-1` (browser_mod.popup over Bubble hash pop-ups). No bubble-card on v9.

### C3. Ask 2 — state chips on every room card
Mechanism: room-card custom_field rendering 3-5 chips from the room's own URA entities (prototype `gen_b.py:366-367`).
Per B1 each chip entity becomes a re-render trigger, so cost = state, rate = Σ chip-entity churn. v8's 47 cards × ~10
reads = ~470 monitored entities on one view; §7.5.5 caps a view at 40 entities.
Proposal: (1) **wall room index paged by house zone** (≤12 room cards per page) with 3-4 chips from low-churn
binaries (occupied, lights on, fan/URA-wants, HVAC holding); measure 24 h churn of each candidate before choosing (same
step as §6.3); never temperature or power on wall chips. (2) Phone shows all rooms and more chips. (3) If chips still blow
the entity budget, the clean fix is one per-room summary entity (one trigger per card); that is a URA change and needs its
own prior-art scan and card, not part of this build.

### C4. Ask 3 — Energy graphs (v8: `custom:apexcharts-card` ×3, `lovelace.ura_v8` `views[3].sections[8,9,11]`)
| Graph | Data reality (verified) | Wall proposal | Phone |
|---|---|---|---|
| Solar vs house draw 24 h | `sensor.envoy_482543015950_production_ct_power`, `sensor.span_panel_current_power{,_2}`: `state_class: measurement` (registry) → long-term stats exist | **not live on the wall.** Tile shows now-values + text; tap → subview with native `statistics-graph` (`period: 5minute`, `days_to_show: 1`, `chart_type: line`). Refetch cadence unverified → G7 measures it | same subview, or keep apexcharts |
| Battery SOC + reserve floor | `sensor.envoy_482543015950_battery`, `…_reserve_battery_level`: measurement | wall tile = static vertical bar: SOC fill + floor tick (D7 SVG) from current values; history on tap → subview `statistics-graph` (2 series) | same |
| Solar forecast vs actual | forecast lives in an **attribute** (`sensor.solcast_pv_forecast_forecast_today.detailedForecast`, v8 `data_generator`), not in statistics | wall: forecast-only curve as button-card SVG from that attribute (D6 pattern, no history fetch; Solcast refresh rate unmeasured). Actual overlay needs history → tap-only | apexcharts (only card that overlays attribute + history) |

Rule proposal for §7.5.4: "no chart **on a wall view**; charts allowed on tap-only subviews, ≤2 per subview, native
`statistics-graph` preferred, apexcharts phone-only". HA replaced its frontend charting library in 2025.2 (release notes:
"entirely replaced the software library that renders these graphs"); its idle cost on our WebView is unmeasured, hence G7.

### C5. Ask 4 — long scrolling Energy page + vertical sliders
- **Scroll** is not a CPU cost by itself; card count is. Assume Lovelace instantiates every card on the view, scrolled or
  not (unverified), so the §7.5.5 budget applies to the whole page. Proposal: Energy wall = one screen (decision, price
  bar, battery bar, solar curve, EV, savings ≤12 cards) + "More" → 1-2 subviews (Battery & arbitrage, EV & solar
  detail). Phone Energy may scroll freely.
- **Vertical sliders, display:** SVG pill in button-card (prototype `vslider`, `gen_b.py:168-173`) = state cost, safe.
- **Vertical sliders, control:** lightest = tap upper/lower half (or two round ± buttons) → `climate.set_temperature` ±1°;
  no drag, no new JS. Drag = a repo-owned module copied from `light-dimmer-card.js` (no deps, 11 KB) **with a guard**
  so it repaints only when its entity object changes; phone first, wall only after G8. Do not adopt
  `garage-climate-card.js` (Google-font import, blur, backdrop-filter, `transition: all`).
- **HVAC write risk (not verified here):** a dashboard setpoint/preset write lands on thermostats URA's HVAC coordinator
  manages (presets, arrester, manual-change detection). `HVAC_ARCHITECTURE_STATE_OF_PLAY.md` must be read completely
  before wiring any writer (CLAUDE.md 5b); this audit did not. The URA preset entities named in the plan
  (`sensor.ura_hvac_coordinator_hvac_zone_preset_zone_N`) are sensors, so the writable target for "presets" is open.

---

## D. Verdict

### D1. Is "install what they did" realistic?
**Partly, and mostly already installed.** The reference's core stack is the five cards we already run at current
versions (B). What makes it look good is button-card templates + photography + discipline, not dependencies. Copying it
wholesale is **not** realistic: its images are of someone else's rooms and 10x over our size cap; its price card expects
spot prices; its car tile animates forever while charging; two of its three local JS cards repaint on every hass update;
its theme loads fonts through `card-mod-root` (our spin suspect #2).

**Adopt (as patterns, rewritten as v9 templates):** room_images photo-swap logic; hero layout (clock + scene row);
icon-chip header; JS-built SVG micro-viz from one entity's attributes; server-side trigger-template data shaping
(weather); `navigate` drill-down; peek grid; per-dashboard kiosk settings.
**Skip:** price-timeline-card, garage-climate-card, card-mod-root theme fonts, car keyframes/blur, mobile backdrop-blur
nav, scroll-track-card (CSS overflow suffices), their image assets, Phosphor files (MDI/inline SVG instead).
**Defer:** light-dimmer-style drag slider (phone first, after the gate).

### D2. Minimal new-dependency list
HACS/resources: **none required.** Optional: Poppins as one Google Fonts `css` resource (Q5). Config (HA, not URA):
Time & Date integration for `sensor.time` (or `update_timer`), a weather trigger-template sensor with an hourly list.
URA attributes (own cards, own tiers): GAP-2 TOU day schedule, GAP-1 HVAC `decision_summary`. Assets: 21-27 room
JPEGs ≤120 KB, re-encoded mood heroes.

### D3. Build size (rough)
- Templates ≈ 24: `v9_entities`, `v9_base`, `v9_tile`, chip header, hero, hero_room, scene_button, rail; tiles: decision
  (energy), people, zones, status (security), vehicle, weather, media, attention, room card (chips), light, cover, fan,
  room_climate; viz: price bar, curve, vslider; popup body.
- Card instances (generated): wall ≈ 7 pages × ≤12 = ~85 + room subviews 8 rooms × ~8 = ~64 + 2-3 energy subviews;
  phone ≈ 100 sharing the same templates. All emitted by `scripts/ura_v9_generate.py` (§7.1).
- SVG art functions: 5-6 ports from `gen_b.py`.

### D4. Risks
1. Spin is global and unresolved (HA frontend cost + Kiosk Satellite filtering + screen-off spin since 10-25). v9 may
   spin for reasons outside it; the gate's controls decide attribution.
2. Card budget vs DNA: the 7-glyph rail and hero buttons consume most of §7.5.5's 12; needs the counting rule fixed.
3. Chip and photo triggers' churn unmeasured; a churny `_lights_on` or chip entity turns a static view into a
   per-second re-render.
4. Asset pipeline: 21-27 new room images is the long pole and the thing that delivers D1.
5. HVAC sliders write to URA-governed thermostats (C5); Tier 2 framing B must cover it.
6. browser_mod/statistics-graph behaviour assumed, not read in source; G6/G7 test them.
7. GAP-2 and GAP-1 are URA code; the price bar and Next-up HVAC line wait on them.
8. 46 global resources (incl. material-you-utilities, suspect #1) load on v9 regardless; v9 cannot opt out.

### D5. CPU-gate test protocol (extends plan §7.5 item 8)
Panel: Media Room (192.168.12.154). Probe: `adb shell top -b -n 1` every 15 s and HomeLab
`scripts/wallpanel/ks-spin-logger.sh`; metric = `CrRendererMain` + raster renderer %. Pass = < 20% mean for 5 min after
wake; fail = > 80% within 15 s (the 10-26 repro). Fresh renderer per step (navigate away and back is itself diagnostic,
spin audit bisect step 5). Same session, house awake, backups per ura-v8-backups convention.

| Step | Load | Purpose |
|---|---|---|
| G0 | screen off, 5 min | baseline (10-26: 12.9%; since 10-25 screen-off can spin, record it) |
| G1 | trivial default-theme one-card dashboard, wake | global control; if it spins, v9 is not judged, result → URA-V8-PANEL-RENDER-SPIN-1 |
| G2 | v8 `/now`, wake | positive control (expected > 80%) |
| G3 | v9 Home, wake, idle 5 min | the §7.5.8 gate |
| G4 | v9 rooms index (one zone page, chips on), idle 5 min | ask 2 |
| G5 | v9 room subview, tap 10 toggles, idle 5 min | ask 1 default |
| G6 | room card → browser_mod popup: open/close 10x, idle 5 min with it closed, 5 min open | ask 1 popup on wall; pass required before any wall popup |
| G7 | Energy chart subview open 5 min, then back to Home 5 min | ask 3; confirms chart cost ends on leave |
| G8 | Climate vslider: 20 taps (and drag build if any) then idle 5 min | ask 4 |
| G9 | v9 Energy page scrolled to end, idle 5 min | ask 4 scroll |
Also record per step the wall_kiosk `system_log.write` count from the recorder (card note: cheap discriminator) and the
A3 grep (0 `auto-entities`, `bubble-card`, `markdown`, chart cards, `backdrop`, `keyframes` on wall views). A step that
fails is removed from the wall and kept on the phone dashboard; it does not block the rest of v9.

---

## CPU gate run, 2026-12-05 13:15–13:51 CST (measured, three panels)

Operator approved the run on the Master, Study A (KS with the camera on) and Media Room panels. Harness:
`/home/okosisi/cpu_gate.py` on the HA host. It restarts KS once per panel so a temporary storage dashboard `ura-v9-lab`
appears in `select.<panel>_dashboard_view`, then runs these steps on each panel in parallel:
1. Screen-off baseline.
2. `ura-v8/now`.
3. Lab views:
   - `trivial`: 1 button-card;
   - `lite`: 9 button-card tiles, a photo hero and a static SVG TOU bar;
   - `full`: lite plus 16 v8 `room_card`s with chips;
   - `rooms`: 16 v8 `room_card`s;
   - `graphs`: 2 native statistics-graph cards;
   - `apex`: v8's two apexcharts cards.

Before each view the screen goes off for 20 s and back on (a wake). The harness then samples `sensor.<panel>_cpu_usage`
and `_cpu_temperature` every 10 s for 240 s. ks-watchdog was paused from 13:20:42, by the Homelab session with operator
approval, so the first ~5 min may include its reaction to the deliberate KS restarts.

Afterwards, each panel was restored to `ura-v8/now` with its screen off, and the lab dashboard was deleted.

CPU %, whole device. `late` is the mean of the second half of the dwell. `max °F` is the peak CPU temperature.

| Step | Master late / max | Study A late / max | Media late / max | max °F (M / SA / MR) |
|---|---|---|---|---|
| screen off | 31 / 76 | 51 / 94 | 32 / 92 | 118 / 135 / 144 |
| **v8 /now** | **75 / 75** | **83 / 85** | **80 / 84** | **136 / 156 / 154** |
| trivial | 34 / 66 | 41 / 85 | 39 / 76 | — |
| lite | 34 / 35 | 38 / 46 | 36 / 36 | 120 / 142 / 138 |
| full (lite + 16 chip cards) | 35 / 43 | 39 / 39 | 37 / 40 | 124 / 138 / 138 |
| rooms (16 v8 chip cards) | 34 / 35 | 42 / 45 | 51 / 65 | 120 / 142 / 142 |
| graphs (statistics-graph) | 36 / 52 | 38 / 91 | 36 / 86 | 127 / 149 / 147 |
| apex (apexcharts) | **62 / 63** | **57 / 87** | **54 / 82** | 129 / 151 / 147 |

**Reading:**
- **v8 /now spun on all three panels for the whole dwell** (75–83%, Study A and Media at 154–156 °F).
- **Every v9-style lab view settled at the baseline** (34–42%):
  - the button-card tiles plus 16 v8 chip cards cost about 0–5 points over the trivial page;
  - native statistics-graph spikes on load, then settles to baseline;
  - apexcharts holds +15 to +25 points for as long as it is on screen.
- Study A's screen-off baseline is about 20 points higher than the others (KS camera on), as the operator said.

**Verdicts:**
- Wall full tier is safe on all three panels for tiles, chips and statistics-graph.
- apexcharts is phone-only (or tap-in, tap-out).
- No panel needed lite, so §7.5a's dynamic switch is replaced by a trip-wire: panel CPU above 70% for 10 min with the screen on raises an NM alert.

Caveat: `lite` and `full` are proxies, not the built v9. The gate re-runs on the real build before fleet rollout.

**Spin finding (for URA-V8-PANEL-RENDER-SPIN-1).** The global resources, including material-you-utilities and the
three re-added resources, load on every dashboard, the lab included. The lab did not spin, so a global resource alone is
not the cause. One difference remains: every v8 view sets `theme: Material-Clean`, and the lab views set no theme. Leading
hypothesis: v8 content, or the Material-Clean theme interacting with material-you-utilities' wake handler (spin audit
suspect 1). Cheapest discriminator: the trivial lab view with `theme: Material-Clean`.
