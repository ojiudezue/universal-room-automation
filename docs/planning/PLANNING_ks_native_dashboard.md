# PLANNING: KS native wall-panel dashboard (v9 port via file-only plugin)

Card: KIOSK-NATIVE-DASH-PORT-1 (parent URA-V9-DASHBOARD-1). Planner: ura-planner, 2026-12-08. Plan review: `docs/reviews/plan-review/PLAN_REVIEW_ks_native_dashboard.md`; this doc carries its fixes.
Scope: dashboard generator + a file-only Kiosk Satellite plugin. The only change outside the native generator is one rail button added to v9 (`views.rail`).

## 0. Decisions

- **Build it.** Measured on Master on 12-08 (5-minute windows, 02:18 to 02:44):
  - Native as the start dashboard costs about 1.5 CPU points over the KS floor.
  - v9 rooms costs about 10 points, v8 rooms about 20.
  - Memory drops from 50% to 39%.
- **The start screen is native (operator, 12-08).** Master boots into native through `setDefaultNativeDashboard`, which sets `browser.start_url` to `ks://dashboard/ura-wall`. v9 is one tap away, and the v9 rail gets a button back to native. Nothing keeps v9 loaded under native.
- **No automatic fallback (operator, 12-08).** If D0 shows the dock cannot open v9 inside the kiosk, the build **stops and reports to the operator**. Compass is not planned.
- **Plugin first. This reverses your assumption that vendor cards won't help.** KS shipped new built-in cards in every release from 12.4 to 12.6: Gauge, Stack, Swipe, Tabs, Separator, Pill, Popup, Map. Popup, Pill and Mini graph do help us: they replace things we would otherwise draw. They do not carry URA meaning (timeout rings, inferred L1, auto/paused, offline chips), so the plugin stays the spine. Nothing in the 12.3 to 12.6 notes, the plugin docs or the repo discussions mentions list sort, filter or map, or custom chart cards. No reason to wait.
- **The generator is a second target of `scripts/ura_v9`.** It pushes one full document per panel with `dashboardPut`, using literal entity IDs. The plugin carries cards and a skin only.
- **Four targets, one release (operator, 12-08: "we would live with v9 limitations on the kiosk native version. We will need to evolve them together anyway because we now have 4 targets - kiosk native, desktop, tablet and phone. Make sure your plan allows for that release matrix").** Kiosk native is a deliberately smaller surface than v9, and the plan accepts that. Every change ships through the release matrix in §16, never to one target alone.
- **The v9 look, 1:1 (operator, 12-08: "I appreciate tradeoff but only after our look will not take 1:1. Be intentional. We also spent a lot of time making sure the sizes and adjustments worked for many form factors. In this case we just need the 2 sizes of the wall panel form factors (we have 2 sizes). I want to make sure that iterative work is done by visual inspection until its perfect.").** Every native surface reproduces the v9 surface it replaces: layout, type sizes, spacing, colours, icons, states. A stock KS card is used only where a plugin card cannot draw the v9 element. Every such deviation is written in the deviation ledger (§5a) with the SDK fact that forces it, and shown to the operator. "Less work" or "the stock card already does it" is not a reason. "Live with v9 limitations" (the four-target decision below) is about capability gaps, never about the look.
- **Two form factors (Homelab adb, 12-08).** 15.6" SMT156 (Master, Study A, Kitchen, Entry): 1600x900 physical at DPR 1.25 = **1280x720 logical**. 10.1" SMT101 (Study B, Up Hallway, Media Room): **1280x800 logical** at DPR 1.0. Both are checked; nothing else is.
- **One shared document for the whole fleet (Homelab, 12-08).** The KS fleet shares native dashboards from the leader (Master): Study B's `dashboardEditable` returns `{"leader":"Master Panel"}`, and KS docs say shared dashboards "are saved on the leader". So a `dashboardPut` on Master changes the copy all 7 panels read. Two consequences:
  1. Both form factors must live in **one** `ura-wall` document. Per-height page cards (696 px and 760 px) are chosen on the panel by KS screen-size visibility, not by pushing a different document per panel. The "one generated document per panel" idea in §7 is withdrawn.
  2. Every push to Master is a fleet-wide content change. It's harmless while no follower boots into native, but once D4 makes any panel start on native, a push becomes a release to every panel that starts there. Until then, check once on Study B that a Master push renders there live.
- **The 10.1" panel reflows; it does not shrink (operator, 12-09).** Operator after seeing the Study B room grid: "we have to reduce the number of the rooms in the grid vis a vis the larger tablet. ie dont' squeeze the grid down, flow it so the scroll grows. ie fewer rooms in view vs the larger tablets", then "The principle goes though, like responsive design". Both panels are 1280 px wide in logical pixels, but the 10.1" draws them at DPR 1.0 against the 15.6"'s 1.25, so the same layout is about 0.63x the physical size. Rule for every page: on the 10.1", content is drawn at 1.25x (matching the 15.6"'s physical size), grids drop columns, and the page scrolls down instead of clipping. The reference is v9's own TABLET layout (`views.py:31`, 701-1200 px: grids capped at 3 columns, rows `minmax(150px, auto)`, `views.py:359-361`), captured by refshot at 1024x640 and drawn on the panel at 1.25x. This is v9's responsive design, not a new look, so it is not a ledger deviation. On the 15.6" nothing changes. Open fact for Homelab: whether KS has a per-device page zoom. If it does, 125% on the three 10.1" panels gives v9 itself the same reflow with no code.
- **Done means visual inspection, iterated (§7b).** No surface is done because tests pass or a card renders. It is done when a side-by-side against v9 at both sizes shows no difference outside the ledger, and the operator has seen the pairs.
- **Tier 2.** This is a web/dashboard build that changes a live wall panel's start surface shared with Homelab.

## 1. Institutional context verified

| Piece | Verdict | Evidence |
|---|---|---|
| Entity resolution (registry, not names) | REUSE the `resolve.py` resolver (`R.ura_entity`, `R.ext`, `R.owner_id`) | `scripts/ura_v9/resolve.py`; used at `views.py:260-293` |
| Room data model | REUSE `rooms.room_ents`, `ZONE_ORDER`, `PRIMARY_TYPES`, `slug`, `short` | `rooms.py:11-23` |
| Zone data model | REUSE `zones.zone_ents`, `ZONE_SUFFIX`, `zslug` | `zones.py:13-22` |
| Home entity set | REUSE the `E` dict in `views.home`, including the CX-90 range, SOC and fuel | `views.py:262-293` (CX-90 at 284-286) |
| v9 paths (for the hold and back maps) | REUSE `/ura-v9/<nav>`, `/ura-v9/room-<slug>` (`rooms.py:74`), `/ura-v9/rooms-z-<zslug>` (`zones.py:56`) | as cited |
| v9 exit to the HA sidebar | REUSE: the `?disable_km` full reload (commit 237f8da25) | `views.py:148-156` |
| Live config read | REUSE `ws_run` | `generate.py`, `ks.py:113` |
| Native generator | EXTEND `ks.py` (plugin `ura-cards` 0.1.0, card `room`, template `ura-rooms`) | `ks.py:1-148` |
| Room card expressions | REUSE (the spike proved them on device) | `ks.py:27-66` |
| Server-side summary sensors | NONE. A grep of `custom_components/universal_room_automation` for summary, headline, top_draw and room_list found none. The v9 synthesis is client JS (`js.py:131-160`). Phase 1 adds no URA sensors | grep 12-08 |
| Zone `decision_summary` | REUSE (already computed server-side) | read at `js.py:151` |
| Plugin SDK (limits, blocks, expressions, actions) | 16 cards x 64 KB, 8 templates x 128 KB, 8 skins x 64 KB; `visible` is a block property; actions toggle/more-info/navigate/url/perform-action | SDK checkout `kssdk/kiosk-satellite-plugins/docs/dashboard-cards.md:100-200`, `dashboard-templates.md:40-145`, `dashboard-skins.md` |
| ks:// links, built-in Navigate scope, Popup, card-level Visibility, UI/text scale | From the **KS app repo** (not the SDK): `github.com/jxlarrea/kiosk-satellite` `docs/dashboard-links.md:16-50`, `docs/native-dashboards.md:35, 150-215, 240-250`, read via `gh api` on 12-08 at release 2026.12.6. Rated **documented, not device-verified**. D0 verifies each one we depend on | gh 12-08 |
| Built-in card catalogue | Comes from release notes and app docs only. No read-only command lists card types (`dashboardTemplates` lists only templates). D0 renders each phase-1 built-in | review M2 |

Prior docs consulted:
- `PLANNING_ura_v9_dashboard_build.md`
- `AUDIT_v9_energy_page_facts.md`
- `AUDIT_v9_zone_detail_inventory.md`
- `ARCHIVE_ura_v9_dashboard_design_history.md` (skim)
- `AUDIT_ura_v8_dashboard_2026_09_28.md` (skim)
- Card fields findings_2026_12_07, plugin_sdk_2026_12_07, spike_2026_12_07, bench_2026_12_08

Read-only KS calls made: `dashboardList`, `nativeDashboardUsage`, `dashboardPreview {ura-rooms, 1280x720}`. The preview explains the spike's clipping: `max_columns: 4` gives sections 299 px wide, so a room card is **133.5 px** wide.

Config-first check: skin, UI scale and text scale are device settings. They fix the light look but not the 133 px cards, which come from section width set in the dashboard document. The generator has to change.

## 2. Falsifiable invariants

**I1 (navigation).** From any start state, a person can reach full HA (v9 with sidebar) from native, and native from v9, each in at most 2 taps. No reachable path ends on a kiosk-mode page with no exit, on `about:blank`, or off-origin. Start states:
1. Cold boot into native.
2. After `restartApp`.
3. After an HA restart.
4. v9 opened from native, then the panel sleeps and wakes.

Known strands the design must survive: `haNavigate` from `about:blank` goes off-origin, and the HA page needs one reload after `restartApp`.

**I2 (fit).** At 1280x720 and 1280x800, UI scale 1.0 and text scale **1.0 and 1.15**, no text in a phase-1 view is truncated. Text scale above 1.15 is outside the guarantee.

**I3 (cost).** With native as the start surface on Master, daytime CPU stays within **+3 points of the floor** measured in the same session by the method in D4.

## 3. Producer and consumer checks

The port moves no URA value; every native card is a new **consumer**. All of them are display or user-initiated actions (toggle, mode select, lock). None makes a trust decision. They carry v9's confirmations (Away hold-confirm, lock all, close blinds, end guest).

Producer questions, each settled in D0:
1. **Jinja `text` blocks.** Are they subscribed or rendered once? **Discriminator:** a block with `{{ states('sensor.ura_presence_coordinator_presence_house_state') }}` follows a mode change within 5 s → subscribed. Stays put → rendered once, and every Jinja mitigation in §5 must move to URA sensors under its own card (the build pauses that line, not the whole build).
2. **Hidden-card subscriptions.** Does a card whose root block is `visible: false`, or a card hidden by card-level Visibility, still subscribe to its entities? This decides the T1 design. Measure with `nativeDashboardUsage` / the stats on a two-card test.

## 4. v9 to native inventory

Key: **B** = built-in card, **P** = plugin card, **J** = HA Jinja in a plugin `text` block, **V9** = left in v9 behind the dock button.

| Value | v9 page / widget | Native | Phase |
|---|---|---|---|
| 1 | **Home** hero: house state, inside/outside temperature, mode pill, quick actions | P `now-hero` + B Pill x4 (Away on hold with confirm) + P `qa-row` (garage, lock all, lights off, blinds, guest left) | 1 |
| 1 | Home: Needs you (NM alert, silent locks, offline, generator, HVAC anomaly) | P `needs`: 5 fixed rows, each with `visible`; count by expression sum | 1 |
| 1 | Home: Next (charge window, next TOU start, zone decision summary) | P `next`. Next TOU start: first try a `repeat` over `attr(tou,'schedule_today')` with a first-future `visible` guard (L1); else J | 1 |
| 1 | Home tiles: Energy, Climate, Security, People, Cars | P `kpi` (generic: icon, value expression, sub expression, tap) x4 + P `ev` (CX-90 range, charge %, fuel %, `views.py:284-286`, + EV charging status) | 1 |
| 1 | Home: weather | B Clock and weather | 1 |
| 3 | Home: music | B Mini media player | 2 |
| 1 | **Rooms**: zone headers, room cards, in use first | P `zone` + P `room` (spike card, resized); in-use grouping per §5 T1 | 1 |
| 1 | **Room detail** (hero, sensors, comfort, lights, blinds, automation modes) | **B Popup per room** (the container only), opened by the room card's tap. Body = plugin cards drawn as the v9 room page (`pages.py` room page): P `room` in detail mode + P `room-controls` (lights/fans/blinds groups in v9 style, brightness, the automation modes as v9 draws them). No stock Pill/Separator/Heading in the body. Garage/door/gate covers: P control with confirmation if D0.l passes, else the stock control is a ledger entry. Hold = v9 room page (§6) | **1** |
| 1 | **Zones** cards | P `zone` in a Zones view; tap = zone Popup (rooms of the zone + zone climate kpi); hold = `/ura-v9/rooms-z-<zslug>` | 1 |
| 1 | **Climate**: per-HVAC-zone status, preset, decision summary | P `hvac-zone` x3; tap = B Thermostat in a Popup | 1 |
| 2 | Climate: behaviour, saved, watch | V9 | 2 |
| 1 | **Energy**: posture, flow, strategy, rates, saved, EV | P `energy-flow` (solar/house/battery/grid arcs) + P `kpi` (strategy, TOU, cost, saved) + P `ev` | 1 |
| 3 | Energy charts | B Mini graph for the SOC and solar lines; the TOU-banded chart stays V9 | 2 |
| 3 | Energy top draws (`pages.py:448`) | V9 (needs sorting; J top-N in phase 2) | 2 |
| 1 | **Security**: armed state, open entries, locks, garages, patio covers | P `security` + B Tile per lock and garage (unlock via perform-action with confirm) | 1 |
| 3 | Cameras (`pages.py:578`) | B Camera / `ks://camera/<view>` | 2 |
| 2 | **People** | P `person` x4 + `kpi` census | 2 |
| 3 | **Health** incl. devices-offline (`pages.py:680-719`, owner-only) | V9 | never |
| 2 | **Quick actions** page | Folded into `qa-row`; the rest stays V9 | 1 |

**Phase 1:** Home, Rooms (with the room Popup), Zones, Climate, Energy, Security summary.

## 5. Tradeoffs against v9

| # | Tradeoff | Impact | Mitigation |
|---|---|---|---|
| T1 | **No list sort**, so no "in use first" | Medium | Chosen by D0 (H3) from the cheapest working one: **(a)** each room emitted twice ("In use" section, "Rest" section), using **card-level** Visibility on the occupancy entity (app docs `native-dashboards.md:190-201`). Valid only if D0 shows a hidden card gives back its grid cell AND does not subscribe (94 cards x about 4 entities). **(b)** If hidden cards keep their cells or subscribe: one card per room in fixed order, with the in-use state as the card's colour and ring (amber fill), plus a zone header line "3 in use: Kitchen, Den, Office" by J. The build does not ship blank holes |
| T2 | **The JS synthesis lines** (home sentence, next TOU start, inferred L1, "back ~3 PM", top draws) | High for Home | Expression-only where possible (L1 `repeat`). Else J if D0 shows Jinja is subscribed. Else a URA sensor attribute under a separate Tier-2 card; the line shows its raw fallback until that ships |
| T3 | **No custom HTML charts** | Medium (Energy) | Mini graph for plain lines in phase 2; the banded chart stays V9 |
| T4 | **No per-HA-user conditionals** | Low | Health stays V9 |
| T5 | **Room detail is a popup, not a page** | Medium: the room tap is the most frequent wall action | The Popup is in phase 1; its body is plugin cards drawn as the v9 room page (§4); hold goes to the full v9 room page |
| T6 | **v9's fixed rail CSS** | None | Left dock with B Navigation |
| T7 | **Two generators drift** | Medium | D5 drift test over all three ID forms |
| T8 | **Plugin install is developer-only** | Low on one panel | Remote API install on Master. Fleet needs Homelab's OK plus a public release or KS fleet-shared dashboards |
| T9 | **Jinja depends on HA being up** | Low | Each J line has an expression fallback beside it |

## 5a. Deviation ledger (look)

One row per place the native surface does not match v9. Each row: surface, v9 element, what native shows, the SDK or device fact that forces it (cite), and the operator's sight of it. Empty rows are not allowed; a row with no forcing fact is a defect to fix, not a deviation.

| # | Surface | v9 element | Native | Forced by | Shown to operator |
|---|---|---|---|---|---|
| L1 | Room card | countdown in minutes and seconds | whole minutes | expression language has `minutes_until` only (SDK `dashboard-cards.md`) | 12-07 (spike) |
| L2 | All views | v9 rail | KS Navigation dock | dock is the only persistent nav surface in a native dashboard | pending |

## 6. Navigation and exit

Facts:
- Built-in Navigate only moves between views of the same dashboard.
- Plugin cards have a `url` action. Whether it loads inside the kiosk WebView is **unverified** (D0).
- HA links to `ks://dashboard/<path>/<view>` open a native dashboard (app docs).
- `setDefaultNativeDashboard` rewrites only `browser.start_url`.

Design:
1. **Start.** `setDefaultNativeDashboard ura-wall`, so `browser.start_url` = `ks://dashboard/ura-wall`. Homelab is told before and after.
2. **Native to v9 (1 tap).** The dock's plugin card `ha-exit` taps `url` = the full v9 URL for the current view, using `http://192.168.12.13:8123`, never `haNavigate`. Views map to `/ura-v9/<nav>`: home→home, rooms→rooms, zones→rooms, climate→climate, energy→energy, security→security.
3. **Hold maps.** A room card held opens `/ura-v9/room-<slug>`. A zone card held opens `/ura-v9/rooms-z-<zslug>`. The slugs come from the same `rooms.slug`/`zones.zslug` the v9 generator uses, so they cannot diverge.
4. **v9 to full HA (1 more tap).** The existing v9 exit (`?disable_km`).
5. **v9 to native (1 tap).** A new v9 rail button navigates to `ks://dashboard/ura-wall/<view>`. v9 page→view map: home/actions→home, rooms and every `room-*`, `rooms-*`→rooms, climate→climate, energy and energy-draws→energy, security and camera subviews→security, people/health→home. Any unmapped path goes to the view root `home`.
6. **If D0 shows the `url` card does not open v9 inside the kiosk** (hands off to a browser, or fails): **stop and report to the operator.** No automatic fallback.

## 7. Layout

- **Screens:** `[1280, 720]` logical (15.6") and `[1280, 800]` logical (10.1"). Left dock 72 px. Same width, so the column grid is shared. The 80 px of extra height on the 10.1" is used the way v9 uses it at that viewport, not left as a band at the bottom.
- **Sizes come from v9, not from guesses.** v9 scales type and fixed px with viewport width (`generate.py:78` font clamp, `views.py:217` px scale, design size at 1280). At 1280 wide both panels get v9's design sizes, so native type sizes, paddings, radii and icon sizes are read from the v9 CSS at 1280 and mapped to plugin `size.*`/px values in one table in the generator. No size is chosen by eye.
- **Columns:** `max_columns: 3` gives sections of about 390 px, so a room card at `columns: 6, rows: 2` is about 187 px wide. Home uses `max_columns: 3` with explicit `grid_options`.
- **Text:** every `text` block has `max_lines` and uses `size.*`, never fixed px. Room names use `rooms.short()` with `max_lines: 1`. Temperature and humidity get their own line.
- **Skin:** plugin skin `ura-dark` with the v9 palette:
  - background `#121415`, card `#1b1e20`, text `#eceff1`, muted `#8a9299`
  - primary teal, amber for in use
  - flat material, **no blur, no blurred text shadow** (the skins doc warns both cost every frame; Glass ruled out on the rk3566)
  - `tapSound: "tock"`
- **Other panels:** they share Master's document (fleet leader); see §0. Per-height variants inside it use screen-size visibility.
- **Acceptance:**
  - The §7b loop closed for every surface: empty diff list outside §5a, operator yes, on-device screenshot.
  - `dashboardPreview` at 1280x720 and 1280x800 for every phase-1 view and the room popup.
  - Plugin card rects `w ≥ 180`.
  - No ellipsis or clipped glyph on the image at text scale 1.0 and 1.15 (I2).
  - One on-device screenshot.

## 7b. Visual iteration loop (how a surface gets to done)

Surfaces: Home, Rooms, Zones, Climate, Energy, Security, the room popup (three rooms: a big one, a bathroom, a garage), the zone popup. Each at 1280x720 and 1280x800.

1. **v9 reference.** Screenshot the v9 page at the same logical viewport: headless Chromium (the ms-playwright cache) with HA auth and kiosk_mode active, at 1280x720 and 1280x800. Same minute as the native capture, so states match.
2. **Native capture.** `dashboardPreview` at the same size. The preview is edit mode, so compare **card by card**: crop each card using the returned `cards` rects and set it beside the matching v9 widget crop. Edit-mode scaffolding is ignored, not judged.
3. **Diff list.** Look at every pair and write every visible difference: position, size, type size and weight, colour, spacing, icon, wording, clipping, alignment. Write it down; "looks close" is not a diff list.
4. **Fix and repeat** until the diff list for a surface is empty except ledger rows (§5a). No cap on rounds.
5. **Operator check.** Send the operator the final side-by-side pairs per surface, both sizes, with the ledger rows that apply. The operator's yes closes the surface.
6. **On device.** After the operator's yes, one on-device screenshot per surface on Master (1280x720) through the KS `screenshot` command, compared with the preview pair. Edit mode can hide differences, so the device screenshot is the last check. 10.1" on-device runs on **Study B** (operator 12-08: "I can change the limit. We can pick another tablet. Use the Study B Panel"), once Homelab has it on KS 12.5+ with the Remote API on; same rules as Master.

Who: the builder runs the loop and writes the diff lists; the orchestrator inspects every pair independently before anything goes to the operator.

## 8. Cards, templates, push path

Plugin cards (limit 16), 11 in phase 1:
- `room` (with detail mode)
- `zone`, `now-hero`, `needs`, `next`
- `kpi`, `energy-flow`, `ev`
- `hvac-zone`, `security`, `qa-row`

Plus `ha-exit` and `room-controls` (the room popup body, §4), for 13. Phase 2 adds `person` (14). Two spare.

Built-ins (each rendered in D0 before use): Pill, Navigation, Tile, Light, Cover, Thermostat, Popup, Clock and weather.

Template: one, `ura-wall` (slots), kept only for reinstalling by hand.

Production push (Master only, no fleet commands):
1. Generate.
2. Build the plugin ZIP.
3. `installPlugin`, only when the plugin version changed.
4. `dashboardPut ura-wall`.
5. `dashboardPreview` checks.
6. On-device screenshot.

The spike's `ura-rooms` is deleted once `ura-wall` is live.

Per panel: the generator takes `--panel master`. Master Suite comes first in Rooms, and `needs` includes the master lock (`ZONE_ORDER` reordered per panel).

## 9. Deliverables

### D0: On-device probe (gate). Attended, Master only, Homelab told.
On a throwaway dashboard `ura-probe`:
- **a. Dock exit:** a plugin `url` card to `http://192.168.12.13:8123/ura-v9/home`. **Verify:** it opens v9 inside the kiosk WebView. If not → **stop, report to the operator.**
- **b. Return:** a v9 link to `ks://dashboard/ura-probe` opens native.
- **c. I1 matrix:** walk the 4 start states with a temporary `setDefaultNativeDashboard ura-probe`, then restore by the §10 runbook. This also rehearses the runbook once.
- **d. Jinja:** the §3.1 discriminator.
- **e. Hidden cards (H3):** a section of two room cards, one hidden by card-level Visibility, one whose root block is `visible: false`.
  - `dashboardPreview`: does each hidden card's cell collapse?
  - `nativeDashboardUsage` / the stats: do hidden cards subscribe?
  - Decides T1 (a) or (b).
- **f. Built-ins (M2):** one each of Pill, Navigation, Tile, Light, Cover, Thermostat, Popup, Clock and weather. `dashboardPreview` renders each, with no unknown-card placeholder.
- **g. L1:** the `repeat` next-TOU expression renders the right time.
- **i. Round-trip residue (operator 2026-12-08: "Why would we need the v9 web under the native?"):** after native -> v9 -> back to native, is the v9 WebView page still loaded behind native? Measure CPU for 5 min after the return. If v9 stays alive, pick the unload path: KS idle "return to home" (does it reload the native start and drop the page?) or a return link that first leaves v9. Native must end every round trip with no HA page loaded.
- **h. Informational only:** CPU of native opened over a loaded v9 home (5-minute window, D4 method). Not a design input; recorded to explain the v9 stack cost.
- **j. Closed popups (review B3, 12-08):** the Rooms view carries 47 room popups and the document references 855 entities on that view, 485 of them only inside popups (Zones: 376, 345 popup-only). Compare `nativeDashboardUsage` and the stats with Rooms on screen against those counts: do closed popups subscribe? If they do, emit popups only for the view on screen or move their contents to a secondary document, before D4 signs off.
- **k. Minute redraw (review B3):** the SDK redraws a card each minute only when it reads `now` (`dashboard-cards.md`, Names table). The room countdown and "2h ago" read `now.minute * 0` for that reason (build fix-up 12-08). Verify on device that a counting room's minutes step down once a minute, and that the ring has no animation running.
- **l. Plugin actions (review A4):** tap by hand on Master, record each in the README: (a) `confirmation` inside a plugin block action shows a dialog for Away (hold), Lock, Blinds (hold) and Guests (hold); (b) a whole action given as one expression (`"tap": "=config.actions[i].tap"`, the quick-actions row) runs. If (a) fails, those four move to built-in buttons with confirmation; if (b) fails, the row is generated with literal actions per button.
- **Live:** each answer recorded on the card. `ura-probe` deleted afterwards.

### D1: Generator package `scripts/ura_v9/native/` (grows out of `ks.py`)
Same resolver and `E` dicts. Emits the plugin ZIP (cards + skin + template) and one document per panel. Structured for the §16 matrix: a shared, target-neutral layer (`scripts/ura_v9/model.py` or equivalent: per-feature data and per-page feature lists, built once from the Resolver) feeds two emitters, v9 Lovelace (desktop, tablet and phone through its existing breakpoints) and KS native. The native emitter never re-derives what the shared layer already has.
- **Test:** `test_card_json_under_64kb`, `test_plugin_card_count_le_16`, `test_every_text_block_has_max_lines`, `test_hold_urls_match_v9_paths` (every room/zone hold URL is a path in the generated v9 doc), `test_release_matrix_complete` (every feature in the matrix file has a status for all four targets, and every v9 page and native view maps to a matrix row).

### D2: Cards + skin + room Popup
- **Verify:** the §7 acceptance at text scale 1.0 and 1.15.
- **Live:** on-device screenshots of Home, Rooms and one room Popup, reviewed by the operator.

### D3: Navigation (dock, `ha-exit`, hold maps, v9 rail button in `views.rail`)
- **Verify:** the I1 matrix, at most 2 taps each way.
- **Test:** `test_v9_to_native_map_total` (every generated v9 path maps to a native view, defaulting to home).
- **Live:** walk the matrix on Master after `restartApp`.

### D4: Start-surface switch on Master
1. Tell Homelab.
2. Record the old start URL (§10).
3. `setDefaultNativeDashboard ura-wall`, then `restartApp`.
4. **CPU method (I3).** In one daytime session, measure two `getStatsHistory` windows, each 5 minutes at 15 s samples, dropping the first 30 s (about 18 samples):
   - **(1) Floor:** the same blank-view state as the `h2_blank` bench, reached via `loadStartUrl` on a blank start, never `haNavigate`.
   - **(2) Live:** native `ura-wall` as the start dashboard.
   - **(3) Rooms on screen** (review B3): the same 5-minute window with the Rooms view shown (47 room cards, each redrawing once a minute).
   - **(4) A room popup open** for 5 minutes.
   - With (3), read `nativeDashboardUsage` and the stats to settle D0.j (closed-popup subscriptions).
- **Pass:** mean(2) − mean(1) ≤ 3 points and memory ≤ 43%; (3) and (4) are recorded and each stays within the same +3 points, or the popup layout changes per D0.j before D4 signs off.
- **Discriminates:** a WebView still painting v9 underneath would show about +10.
- **Live:** the numbers go in the card and the validation write-back.

### D5: Drift guard
`test_native_entities_subset_of_v9` extracts entity IDs from three places:
- `entity` / `entities` fields
- expression strings (`state("…")`, `attr("…",`, `entity("…")`, `active("…")`)
- Jinja (`states('…')`, `state_attr('…'`, `is_state('…'`)

All must be in the v9 doc's entity set or the resolver's registry. **Negative test:** a typo'd ID inside a Jinja block makes it fail. Runs inside the normal generator run.

## 10. Knobs and restore runbook

Generator module constants (rung 1, changed only by reviewed edit): `MAX_COLUMNS_WALL = 3`, `MIN_CARD_W = 180`, `CPU_BUDGET_OVER_FLOOR = 3`, `TEXT_SCALES_CHECKED = (1.0, 1.15)`, `HA_BASE = "http://192.168.12.13:8123"`.

Device settings (rung 3, on the kiosk): skin, UI scale, text scale, haptics, tap sound.

**Restore runbook (kill switch).** Master's start URL today is `http://192.168.12.13:8123/ura-v8/now`.
1. Before any change, confirm the value from the board or Homelab's CONFIGS. Never read it with GET `/api/settings`.
2. PATCH `/api/settings` `{"browser.start_url": "http://192.168.12.13:8123/ura-v8/now"}`.
3. `loadStartUrl`.
4. `closeNativeDashboard`.
5. Reload the HA page once, which is needed after `restartApp`.
6. Tell Homelab.

D0.c walks this runbook once. The plugin may stay installed.

## 11. Improvements over v9

| Improvement | Verdict | Why |
|---|---|---|
| On-screen-only entity updates | Yes (free) | Part of why CPU sits near the floor |
| Haptics + tap sound | Yes | Feedback on a wall panel |
| Native more-info dialogs | Yes | Faster, and themed by the skin |
| Room detail as Popup | Yes, phase 1 | The most frequent tap. Faster than a page; swipe or Back closes it |
| Left dock rail | Yes | Replaces v9's fixed-position CSS |
| Master Suite first on Master | Yes | Generator ordering only |
| Night view (house state = sleep: large clock + needs) | Phase 2 | Cheap and easy to read at a glance |
| Camera card / `ks://camera` | Phase 2 | The native camera path is cheap |
| Person-at-kiosk visibility | No | Couples identity into a display surface |
| Glass skin | No | Blur costs every frame on the rk3566 |
| Auto-advancing swipe tiles | No | Motion pulls the eye for nothing |

## 12. Non-goals

- No change to `custom_components/` and no new URA sensors in phase 1 (T2 promotion is its own card).
- No fleet rollout, no other panel, no public plugin release.
- Health, draws, cameras, people, music and the actions page are not ported in phase 1.
- v9 stays: it is the full surface and the phone/tablet dashboard.
- No v8 port. No Compass.

## 13. Tier and review

**Tier 2.**
- **Review A:** document and expression correctness: entity IDs, null handling, confirmations on destructive actions, hold/back maps.
- **Review B:** runtime and ops: the I1 matrix across restarts, the D4 CPU method, push idempotence, restore runbook.
- Plus live validation (D3, D4). If the v9 rail edit ships as a release, the README gets the validation write-back.

## 14. Phases

- **Phase 0:** D0. Stop-and-report on a dock-exit failure.
- **Phase 1:** D1 to D5. Home, Rooms + room Popup, Zones, Climate, Energy, Security. Master only.
- **Phase 2:** Mini graph energy lines, people, cameras, night view, top draws.
- **Phase 3:** other panels, only with Homelab's OK.

## 15. Open questions for the operator

None blocking. Q1 (native start) and Q2 (no automatic Compass, ask first) were answered 12-08. D0.a is the one gate that comes back to you.

## 16. Release matrix (four targets)

**Targets.**

| Target | Emitter | Surface | Verified by |
|---|---|---|---|
| Kiosk native | native emitter (`dashboardPut` per panel, plugin ZIP) | wall panels, 1280x720 now, other sizes per panel | `dashboardPreview` PNGs + one on-device screenshot |
| Desktop | v9 Lovelace, `WALL` breakpoint (min-width 1201px, `views.py:33`) | browser | browser screenshot at 1440x900 |
| Tablet | v9 Lovelace, `TABLET` breakpoint (701-1200px, `views.py:31`) | browser / HA app | browser screenshot at 1024x768 |
| Phone | v9 Lovelace, `PHONE` breakpoint (max 700px, `views.py:30`) | HA companion app | browser screenshot at 390x844 |

**The matrix file.** `scripts/ura_v9/release_matrix.yaml`, one row per feature (the §4 inventory rows, by stable key such as `home.hero`, `rooms.card`, `room.detail`, `energy.top_draws`). Each row gives a status per target:
- `full`: the feature is there in its complete form.
- `summary`: a reduced form (e.g. native room popup vs the v9 room page). The row says what is missing.
- `link`: reached by a link into another target (e.g. native hold -> v9 room page).
- `none`: deliberately absent, with a one-line reason.

**Rules.**
1. One command builds every target: `generate.py --save` writes v9 (desktop, tablet, phone share one Lovelace document) and the native emitter writes the plugin and each panel document. A target cannot be released alone by the normal path; `--only native` exists for D0/debugging and prints a warning.
2. A feature change edits the shared layer, then each target's emitter, and updates its matrix row in the same commit. The matrix test fails if a feature exists in an emitter but not in the matrix, or vice versa.
3. Acceptance per release runs per target: native previews (no clipping at text scale 1.0 and 1.15), and the three v9 widths in the browser. A change that touches one target's layout still re-checks the others it can reach (shared cards).
4. Release record: each release of the dashboards gets a short entry in `docs/dashboards/RELEASES.md` with the commit, the plugin version, the panels pushed and the per-target check results. Plugin version bumps on any card or skin change; panels get `dashboardPut` only after the previews pass.
5. Panel rollout: Master first. Other panels only with Homelab's OK (fleet constraints in §8).
6. Native-specific limits are recorded once, in the matrix, not re-argued per feature: no list sort, no custom charts, no per-user conditionals (§5).
7. **The matrix is built to converge (operator, 12-08: "Kiosk limitations will shrink over time and the matrix will converge. KS ships at a blistering pace").** Every native row that is not `full` carries a `blocked_on:` tag naming the KS capability it waits for, from a short fixed list (`list_sort`, `list_filter`, `chart_card`, `history_access`, `per_user_condition`, `html_card`, `popup_page_depth`, ...), or `design` when the gap is our choice rather than a KS limit. The native emitter decides by capability flags (`KS_CAPS` with the minimum KS version for each), not by hard-coded workarounds, so a fix is a flag flip plus the emitter branch, not a rewrite.
8. **KS release watch.** `scripts/ura_v9/ks_release_watch.py` reads the KS GitHub releases newer than the last version recorded in the matrix file, matches the notes against the `blocked_on` tags' keywords, and prints the rows a release may unblock. It runs at each dashboard release and whenever a KS update reaches Master. A hit becomes a card (or an `INSTANCE_` on KIOSK-NATIVE-DASH-PORT-1) to upgrade those rows; the matrix test reports the count of non-`full` native rows so convergence is visible release to release.

**Phase 1 matrix (initial):** Home, Rooms, Zones, Climate, Energy, Security are `full` or `summary` on all four targets. Room detail is `summary` on native (popup) with `link` to the v9 page. Energy charts and top draws are `link` on native. Health is `none` on native (owner-only, v9). People, cameras and music are `none` on native in phase 1 and `summary` in phase 2.

