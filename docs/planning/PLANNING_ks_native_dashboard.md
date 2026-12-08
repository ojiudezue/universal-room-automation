# PLANNING: KS native wall-panel dashboard (v9 port via file-only plugin)

Card: KIOSK-NATIVE-DASH-PORT-1 (parent URA-V9-DASHBOARD-1). Planner: ura-planner, 2026-12-08.
Scope: dashboard generator + a file-only Kiosk Satellite plugin. No change to `custom_components/` in phase 1.

## 0. Decision summary

- **Build it.** On Master the native start dashboard costs about 1.5 CPU points over the KS floor; v9 rooms costs about 10 and v8 rooms about 20 (5-minute windows, 02:18 to 02:44 on 12-08). Memory falls from 50% to 39%.
- **The plugin bet holds, with one correction.** KS has shipped new built-in cards every day since 12-07: 12.4 added Gauge and Stack, 12.5 added Swipe, Tabs, Separator, Pill and Popup, and 12.6 added Map and see-through colors. The operator said vendor cards would not help. They do help in one place: **Popup**, **Pill**, **Tabs** and **Mini graph** replace things we would otherwise draw ourselves. They do not replace URA's own cards, because built-ins cannot show URA meaning (timeout rings, inferred L1, auto/paused, offline chips). So: plugin cards carry URA meaning, built-in cards handle generic controls and layout. Nothing in the 12.3 to 12.6 release notes, the plugin docs or the repo discussions mentions list sort, filter or map in expressions, or custom chart cards. No reason to wait.
- **The generator is a second target of `scripts/ura_v9`.** It pushes one full dashboard document per panel with `dashboardPut` and literal entity IDs. The plugin carries cards and a skin only. Slot templates are kept only so the dashboard can be reinstalled by hand.
- **Tier 2** (web/dashboard build; Tier 1 or 2 only by policy). It is Tier 2 because it changes the start surface of a live wall panel shared with Homelab.

## 1. Institutional context verified

| Piece | Verdict | Evidence |
|---|---|---|
| Entity resolution (registry, not names) | REUSE `resolve.py` resolver (`R.ura_entity`, `R.ext`, `R.owner_id`) | `scripts/ura_v9/resolve.py` (85 lines); used by `views.home` at `views.py:260-290` |
| Room data model | REUSE `rooms.room_ents`, `ZONE_ORDER`, `PRIMARY_TYPES` | `rooms.py:11-12, 23` |
| Zone data model | REUSE `zones.zone_ents`, `ZONE_SUFFIX` | `zones.py:13, 22` |
| Home tile entity set | REUSE the `E` dict in `views.home` (house state, mode select, battery strategy, TOU, cost, HVAC zones and presets, locks, covers, census, NM, generator, EV, inclement, SOC, grid) | `views.py:262-293` |
| Live config read | REUSE `ws_run` | `generate.py` (used by `ks.py:113`) |
| Native generator | EXTEND `ks.py` (plugin `ura-cards` 0.1.0: card `room`, template `ura-rooms`) into a package-level target, not a new repo | `scripts/ura_v9/ks.py:1-148` |
| Room card expressions (timeout ring, ago, offline chip) | REUSE as is; spike proved them on device | `ks.py:27-66` |
| v9 navigation set | REUSE the `NAV` list as the native nav order | `views.py:23-24` |
| v9 exit (way out to full HA) | REUSE: `?disable_km` full reload, commit 237f8da25 | `views.py:148-156` |
| Server-side summary sensors | NONE found. Greps of `custom_components/universal_room_automation` for summary, headline, top_draw, room_list and sorted-room attributes returned nothing. The v9 synthesis is client JS (`js.py:131-160` HOME_NEEDS, HOME_NEXT). Phase 1 does NOT add URA sensors (§4, item T2) | grep, 12-08 |
| Zone `decision_summary` attribute | REUSE (already server-side) | read by `js.py:151` |
| Plugin SDK limits and schema | 16 cards x 64 KB, 8 templates x 128 KB, 8 skins x 64 KB + 4 fonts; blocks, expressions, actions | `kssdk/.../docs/dashboard-cards.md:100-200`, `dashboard-templates.md:40-145`, `dashboard-skins.md` |
| ks:// links | `ks://dashboard/<path>[/<view>]` opens a native dashboard from any dashboard button or HA link. There is no ks:// link that opens the HA page. Exit, restart and settings are deliberately not offered | KS `docs/dashboard-links.md:16-50` |
| Built-in card actions | Navigate = another view of the same dashboard only; KS action; perform-action; more-info. Plugin cards also have `url` | KS `docs/native-dashboards.md:178-190`; `dashboard-cards.md:154` |

Prior docs consulted: `PLANNING_ura_v9_dashboard_build.md` (v9 page set and design intent), `AUDIT_v9_energy_page_facts.md` and `AUDIT_v9_zone_detail_inventory.md` (which facts each page carries), `ARCHIVE_ura_v9_dashboard_design_history.md` (skim), `AUDIT_ura_v8_dashboard_2026_09_28.md` (skim). Board card fields findings_2026_12_07, plugin_sdk_2026_12_07, spike_2026_12_07, bench_2026_12_08.

Read-only KS calls made for this plan: `dashboardList` (one dashboard, `ura-rooms`, theme default), `nativeDashboardUsage` (51 cards, types heading + `plugin:ura-cards/room`), `dashboardPreview {ura-rooms, 1280x720}`. The preview explains the clipping. `max_columns: 4` gives 299 px sections, and a room card at `columns: 6` is **133.5 px wide**. Names and temperatures cannot fit in that.

Config-first check: skin, UI scale and text scale are device settings. They fix the light look but not the 133 px cards, which come from section width. Card sizing is set in the dashboard document, so the generator has to change.

## 2. Falsifiable invariant

**On a panel whose start surface is the native dashboard, a person can always reach full Home Assistant (v9 with sidebar) and get back to the native dashboard. Each direction takes at most two taps, and no reachable path ends somewhere with no way out (a kiosk-mode page with no exit, or `about:blank`).**

To break it: name a start state (native start, native opened over HA, v9 opened from native, after `restartApp`, after an HA restart) and a tap sequence that strands the person. Two strands are already known: `haNavigate` from `about:blank` goes off-origin, and the HA page needs one reload after `restartApp` (bench_2026_12_08). The design in §6 has to survive both.

Secondary invariant: **no text in a phase-1 view is truncated at 1280x720, UI scale 1.0, text scale 1.0.** To break it: show a `dashboardPreview` image with an ellipsis or a clipped glyph.

## 3. Producer and consumer checks

The port moves no URA value. Each value it shows gets a new **consumer** (a native card). Two producer questions matter:

1. **Fire and freshness of what the home hero reads.** `minutes_until(timeout_at)`, `last_occupied_at` and `offline` were proven on device in the spike. Phase 0 must also confirm that a `text` block with `{{ }}` re-renders when its inputs change. The docs say HA renders it "as on the Markdown card". That is not verified on device. **Discriminator:** with a test text block `{{ now().strftime('%H:%M:%S') }} {{ states('sensor.ura_presence_coordinator_presence_house_state') }}`, the house-state part follows a select change within 5 s. If it is static, Jinja is evaluated once, not subscribed, and every T2 mitigation in §4 has to move to URA sensors.
2. **On-screen-only reads (12.4).** A card that is off screen stops subscribing. Nothing on the native side uses the panel to produce data, so this costs nothing. Trip-wire: none needed, since the panel is display only.

Consumer classes: every native card is **display** or a **user-initiated action** (toggle, select mode, lock). None of them makes a trust decision. The actions carry the same confirmations v9 has (Away hold-confirm, lock-all, close blinds, end guest).

## 4. v9 to native inventory

v9 has 64 views. They fall into 8 nav pages, 47 room subviews, zone subviews, and the attn/all-rooms/draws/camera subviews.

Mapping key: **B** = built-in card, **P** = plugin card, **J** = HA Jinja in a plugin `text` block, **S** = URA sensor (none in phase 1), **V9** = left in v9, reached through the exit.

| Wall value | v9 page / widget | Native | Phase |
|---|---|---|---|
| 1 | **Home**: hero (house state, inside/outside temp, mode pill Auto/Sleep/Guest/Away, quick actions) | P `now-hero` (state, temps, sun) + B Pill x4 for mode (Away on hold with confirm) + P `qa-row` (garage, lock all, lights off, blinds, guest left) | 1 |
| 1 | Home: Needs you (NM alert, silent locks, offline, generator, HVAC anomaly) | P `needs`. Conditional rows via `visible`, count via an expression sum. No list building needed; at most 5 fixed rows | 1 |
| 1 | Home: Next (charge window, next TOU boundary, zone decision summary) | P `next`. Charge window = `attr(bs,'charge_window_opens_at')`. **Next TOU start** needs a find-first over `schedule_today`, which expressions cannot do, so use J | 1 |
| 1 | Home: Energy / Climate / Security / People / Cars / Weather tiles | P `kpi` (one generic card, config-driven: icon, value expr, sub expr, tap navigate) x5 + B Clock and weather | 1 |
| 3 | Home: Music | B Mini media player | 2 |
| 1 | **Rooms**: zone pills, needs-attention chip, room cards, "in use first" | P `zone` header + P `room` (spike card, resized) | 1 |
| 2 | Room detail subview (hero, sensors, comfort, memory, lights/blinds rows, music) | B **Popup** per room (12.5), opened from the room card, holding B Light/Tile/Cover/Pill + P `room-detail` (sensor strip, timeout ring) | 2 (phase 1 = more-info on the room's main light) |
| 2 | **Zones** detail (hero, rooms, climate, energy, things) | P `zone` card in a Zones view; zone detail = Popup | 1 (card), 2 (popup) |
| 1 | **Climate**: per-HVAC-zone status, preset, occupancy, behaviour, saved, watch | P `hvac-zone` x3 (status, preset, `decision_summary`, setpoint) + B Thermostat in the popup | 1 |
| 2 | Climate: behaviour/saved/watch panels | V9 | 2 (re-evaluate) |
| 1 | **Energy**: posture, flow, strategy, storm, EV, rates, infra, saved | P `energy-flow` (solar/house/battery/grid with arcs) + P `kpi` (strategy, TOU, cost, saved) + P `ev` | 1 |
| 3 | Energy: solar vs house chart, battery-today chart | B Mini graph (history from HA) for the battery-SOC and solar lines. The 30-minute TOU-banded chart stays V9 | 2 |
| 3 | Energy: top draws view (`draws_view`) | V9. Needs sort; J could list the top N, revisit in phase 2 | 2 |
| 1 | **Security**: armed state, open entries, locks, garages, patio covers | P `security` summary + B Tile per lock and garage (hold-confirm on unlock via perform-action) | 1 |
| 3 | Security: camera subviews | B Camera card (native, low CPU per the vendor) or `ks://camera/<view>` | 2 |
| 2 | **People**: persons, census, guests | P `person` chip x4 + `kpi` census | 2 |
| 3 | **House health** (owner-only) | V9 (owner conditional stays in HA user model; native has no per-HA-user visibility) | never in native |
| 2 | **Quick actions** page | Folded into Home `qa-row`; rest V9 | 1 |

**Phase 1 scope:** Home (now), Rooms (by zone), Zones, Climate, Energy, Security summary. Everything else stays in v9 behind the exit.

## 5. Tradeoffs against v9

| # | Tradeoff | Impact | Mitigation (recommended) |
|---|---|---|---|
| T1 | **No list sort**, so no "in use first" ordering | Medium. Occupied rooms are what you look for | Two sections per zone: **In use** (each room card `visible` when occupied) and **Rest** (visible when not). Each room is emitted twice with opposite visibility. Gives grouping with no sort. Zone order stays fixed (generator order) |
| T2 | **JS synthesis has no home** (home sentence, next TOU boundary, top draws, inferred L1, "back ~3 PM") | High for Home. These lines are what makes v9 smart | Phase 1: HA Jinja in `text` blocks (J), zero URA code, if the §3 discriminator passes. If Jinja is static, or a line is needed on more than 2 surfaces, promote it to a URA sensor attribute in a separate card (Tier 2, has its own plan). Inferred L1 and "back ~3 PM" are J first |
| T3 | **No custom HTML charts** (TOU-banded solar/battery chart) | Medium on Energy | Mini graph for plain lines (phase 2). The banded chart stays V9 |
| T4 | **No per-HA-user conditionals** (Health is owner-only) | Low on a wall panel | Health stays V9 (the HA login decides). Native visibility can key on the **person at the kiosk** (Vision Match), but phase 1 does not use it |
| T5 | **Room detail is a popup, not a page**, and there is no deep scroll | Low. Popups are faster | Phase 1 tap = more-info on the main light, hold = navigate to v9 room page through the exit (§6). Phase 2 = Popup |
| T6 | **Fixed rail/back-bar CSS goes away** | None. The native dock does it | B Navigation in a left dock (§7) |
| T7 | **Two generators drift** (v9 and native read the same resolver but render separately) | Medium over time | One `pages` model per page; both renderers take the same `E` dicts. Test: every entity in the native doc is in the v9 doc's entity set (§9, D5) |
| T8 | **Plugin install is developer-only** (`installPlugin` or ZIP; public release needs their GitHub Actions) | Low with one panel; matters for fleet | Keep Remote API install for Master. A fleet needs Homelab's OK plus either a public GitHub release of `ura-cards` or KS fleet-shared dashboards (12.5 fleet note) |
| T9 | **Jinja text depends on HA** (no cached value while HA is down; entity cards keep last state) | Low | Jinja lines carry an expression fallback next to them (e.g. raw house state) |

## 6. Navigation and exit design

Facts: built-in Navigate stays inside the dashboard. `ks://` has no "open HA page". Back closes a native dashboard **opened over** an HA page. `setDefaultNativeDashboard` only rewrites `browser.start_url` to `ks://dashboard/<path>`. Plugin card actions include `url`.

**Recommended design: keep the HA page as the start URL and open native over it.** Reason: with this shape every exit is "Back", and the invariant holds by construction.

1. **Start:** leave `browser.start_url` = the v9 URL (`/ura-v9/home`). Set KS Classic **Default dashboard** to the native `ura-wall`. If that turns out to be the same setting as `start_url` (bench says `setDefaultNativeDashboard` = `start_url`), use the fallback below.
2. **Native to full HA:** the dock carries an **HA** button. It is a plugin card with tap `url` = the v9 URL of the current page, mapped from the view path (home→`/ura-v9/home`, rooms→`/ura-v9/rooms`, …). Phase 0 verifies that `url` loads in the kiosk WebView and does not hand off to a browser app. From v9, the existing exit (`?disable_km`) reaches the sidebar.
3. **HA/v9 to native:** v9's rail gets a **native** button: tap navigate to `ks://dashboard/ura-wall/<view>`. Links from HA to ks:// are documented to work. This is one small edit in `views.rail`.
4. **Fallback if (2) fails:** KS **Compass**, with center = native and right = HA v9. Swipe is the exit. This changes the navigation style, so it is a Homelab conversation.

The phase-0 on-device probe (D0) must walk this tap matrix: native start → HA → native; after `restartApp`; after an HA restart; native opened over a not-yet-loaded HA page. The `about:blank` off-origin gotcha means the HA button must use a full URL, not `haNavigate`.

## 7. Layout spec

Measured cause of clipping: 4 sections of 299 px, room card 6/12 = 133.5 px.

- **Screen:** generate for `[1280, 720]` logical (Master). The dock takes the left 72 px.
- **Columns:** `max_columns: 3` for Rooms and Zones, which gives sections of about 390 px. Room card `columns: 6, rows: 2` comes to about 187 px wide, 2 per row. Home uses `max_columns: 3` with explicit `grid_options` (hero 12 cols in section 1).
- **Text:** every `text` block has `max_lines` and sizes from `size.*` (they follow UI and text scale), never hard px. Room name `max_lines: 1` with a short name from `rooms.short()`. Temp/humidity on its own line.
- **Skin:** plugin skin `ura-dark` in the same `ura-cards` plugin. Colors come from the v9 palette (background `#121415`, card `#1b1e20`, text `#eceff1`, muted `#8a9299`, primary teal, amber for in-use). Flat material, **no blur, no blurred text shadow** (the docs warn this costs every frame on slow kiosks; Glass is ruled out on the rk3566 for the same reason). `tapSound: "tock"`.
- **Other panels:** phase 1 is Master only. Smaller panels later get `max_columns: "auto"` and `fit: true` on Home. Each panel gets its own generated document; no shared responsive document.
- **Acceptance:** `dashboardPreview {1280x720}` for every phase-1 view. Every plugin card rect has `w ≥ 180` and nothing has an ellipsis, judged on the image. Then one on-device screenshot.

## 8. Card budget, templates, push path

Plugin cards (limit 16): `room`, `zone`, `now-hero`, `needs`, `next`, `kpi`, `energy-flow`, `ev`, `hvac-zone`, `security`, `qa-row`, `ha-exit`. Phase 2 adds `room-detail` and `person`. That makes 14, leaving 2 spare. Built-ins: Pill, Navigation (dock), Clock and weather, Tile, Thermostat, Mini media player, Popup, Mini graph, Camera.

Templates: one, `ura-wall`, with slots, kept for reinstall by hand. Production push = `dashboardPut` of the generated document (literal IDs), Master only. Steps: generate → build plugin ZIP → `installPlugin` (only when the plugin version changed) → `dashboardPut ura-wall` → `dashboardPreview` checks → on-device screenshot. **No fleet commands; tell Homelab before any default-dashboard or start-URL change and after it.** The spike's `ura-rooms` dashboard is deleted once `ura-wall` is live.

**Per-panel ordering:** the generator takes `--panel master`. For Master, the Rooms view puts Master Suite first and Home's `needs` includes the master lock. This is pure generator ordering through the existing `ZONE_ORDER`.

## 9. Deliverables

### D0: On-device navigation and Jinja probe (gate)
Attended, Master only, Homelab told. Build a two-card throwaway dashboard: a `url` card pointing at `/ura-v9/home`, and a Jinja `text` block.
- **Verify:** the §6 tap matrix passes in all four start states. Record each state's landing page.
- **Verify:** the §3 Jinja discriminator. The house state follows a select change within 5 s, which means subscribed. If it stays static, it is evaluated once.
- **Live:** answers recorded on the card. D3's exit path and T2's mitigation are chosen from them.

### D1: Generator target `ks.py` → `scripts/ura_v9/native/` (package in the same dir)
Reads the same resolver and `E` dicts. Emits plugin ZIP (cards + skin + template) and one dashboard JSON per panel.
- **Test:** `test_native_doc_entities_subset_of_v9` (every entity ID in the native doc is in the v9 doc); `test_card_json_under_64kb`; `test_plugin_card_count_le_16`; `test_every_text_block_has_max_lines`.

### D2: Cards + skin
The 12 phase-1 cards and the `ura-dark` skin.
- **Verify:** `dashboardPreview` of each view at 1280x720: plugin card rects `w ≥ 180`, no truncation on the image.
- **Live:** on-device screenshot of Home and Rooms, reviewed by the operator.

### D3: Navigation, exit, return
Left dock with Navigation + `ha-exit`; v9 rail gains a native button (`views.rail`).
- **Verify:** the §2 invariant tap matrix, every path at most 2 taps, in both directions.
- **Live:** walk it on Master after `restartApp`.

### D4: Start-surface switch on Master
Per D0's answer: either Default dashboard = native with start URL unchanged, or Compass.
- **Live:** `getStatsHistory`, 5-minute window, daytime: CPU mean within **+3 points of the measured floor** (25.8% night; re-measure the floor in the same daytime session) and memory ≤ 43%. Discriminates: v9 rooms loaded underneath would show about +10.

### D5: Drift guard
The D1 subset test runs in the v9 generator's normal run (not CI-only).

## 10. Numbers and knobs

Generator constants in `native/` (module constants, rung 1; changing them is a reviewed generator edit): `MAX_COLUMNS_WALL = 3`, `MIN_CARD_W = 180` (preview acceptance), `CPU_BUDGET_OVER_FLOOR = 3`. Device settings (rung 3, operator-tunable on the kiosk): skin, UI scale, text scale, haptics, tap sound. Kill switch: set Default dashboard back to the HA page (or `closeNativeDashboard`). The plugin can stay installed.

## 11. Improvements over v9

| Improvement | Verdict | Why |
|---|---|---|
| On-screen-only entity updates | Yes (free) | Comes with the platform. Part of why CPU sits near the floor |
| Haptics + tap sound | Yes | A wall panel without feedback feels dead. Skin `tapSound` plus the device setting |
| Native more-info dialogs | Yes | Faster than HA's, and themed by the skin |
| Left dock rail | Yes | Replaces v9's fixed-position CSS hacks |
| Master-suite-first ordering on the Master panel | Yes | Pure generator ordering, zero runtime cost |
| Room detail as Popup | Yes (phase 2) | Faster than a page load; Back/swipe closes it |
| Camera card / `ks://camera` for door cams | Phase 2 | The native camera path is cheap; v9 cameras are WebView-heavy |
| Night mode (dim Home view keyed on house state = sleep) | Yes, phase 2 | A view `visible` on house state sleep with large clock + needs only; cheap and glanceable |
| Person-at-kiosk visibility (Vision Match) | No | Adds identity coupling to a display surface. Revisit when F1-F5 consumers need it |
| Glass skin | No | Blur costs every frame on rk3566 |
| Swipe auto-advance tiles | No | Motion on a wall panel pulls the eye for nothing |

## 12. Non-goals

- No change to `custom_components/` in phase 1. No new URA sensors; T2 promotion is its own card.
- No fleet rollout, no non-Master panel, no public plugin release.
- Health, draws, cameras, people, music and the actions page are not ported in phase 1.
- v9 is not retired. It stays the full surface and the phone/tablet dashboard.
- No v8 port.

## 13. Tier and review

**Tier 2.** It is a web/dashboard build, and it changes a live wall panel's start surface shared with Homelab. Review A covers correctness of the doc/expressions (entity IDs, null handling in expressions, confirmations on destructive actions). Review B covers the runtime: the §6 navigation matrix across restarts, CPU measurement method, push idempotence. Plus live validation (D3, D4) and the README validation write-back if it ships as a release. The generator lives outside the integration, so there is no `deploy.sh` release unless the `views.rail` edit rides a v9 regen.

## 14. Phases

- **Phase 0:** D0 probe (needs operator OK + Homelab told).
- **Phase 1:** D1 to D5 for Home, Rooms, Zones, Climate, Energy, Security. Master only.
- **Phase 2:** popups (room, zone), Mini graph energy lines, people, cameras, night view, top-draws via Jinja.
- **Phase 3:** other panels (per-panel docs), only with Homelab's OK.

## 15. Questions only the operator can answer

1. **Start surface:** should Master boot into native, with v9 one tap away (recommended)? Or stay on v9 and open native over it?
2. If D0 shows a `url` card cannot load the HA page in the kiosk WebView, is **Compass** (swipe between native and v9) acceptable on Master? It changes how the panel navigates for everyone.
