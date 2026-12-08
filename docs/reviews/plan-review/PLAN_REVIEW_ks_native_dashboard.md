# Plan review: PLANNING_ks_native_dashboard.md (Tier 2, one adversarial pass)

Reviewer: ura-planner (Mode 2), 2026-12-08. Framings: G goal fidelity, claim verification, build prediction, safety/ops.
Evidence: plan text, local KS plugin SDK docs (`scratchpad/kssdk/kiosk-satellite-plugins/docs/`), read-only `dashboardTemplates`, `scripts/ura_v9/views.py`, `pages.py`.
Not an HVAC or presence change; the HVAC/presence state-of-play docs were not needed.

**Verdict: FIX-PLAN.** Scope FOCUSED. The decision to build and the plugin/built-in split are sound. The recommended start/exit design contradicts the plan's own CPU acceptance and its own §15 recommendation, and the "in use first" trick depends on a card-level visibility behaviour the SDK docs do not describe.

## CRITICAL

**C1. The recommended §6 design keeps v9 loaded under native, which is exactly what D4 says must fail.** §6 step 1 keeps `browser.start_url` = `/ura-v9/home` and opens native over it. D4's discriminator says "v9 rooms loaded underneath would show about +10". The bench (§0) measured native *as the start surface*, not native over a live v9 WebView. Whether a covered WebView keeps painting (and its button-card JS timers keep running) is unmeasured. The CPU win is the reason to build, so this decides the design. Fix: add a D0 measurement of native-over-v9-home (5-minute window, same method as the bench) and make the §6 choice depend on it. If covered v9 costs more than the +3 budget, the design has to be native-as-start with a `url` card out, and the invariant has to be re-proved for that shape.

## HIGH

**H1. §6 and §15 recommend opposite start surfaces.** §6: "keep the HA page as the start URL and open native over it". §15 Q1: "should Master boot into native ... (recommended)". A builder and the operator get two different recommendations. Pick one (C1's measurement should decide) and rewrite the other.

**H2. §6 step 1 rests on a setting the bench already says does not exist separately.** The plan's own bench note: `setDefaultNativeDashboard` = `start_url`. Step 1 says "if that turns out to be the same setting, use the fallback below", but the fallback below (step 4, Compass) is the fallback for step 2 (`url` card fails), not step 1. With the known bench fact, the recommended design has no defined mechanism for "native shows on boot while HA is the start URL". Specify it: either D0 finds a separate Classic default-dashboard setting (name the KS command or setting key), or the design is native-as-start.

**H3. T1 "each room emitted twice with opposite visibility" is unverified against the SDK.** `dashboard-cards.md:129` documents `visible` as a *block* property inside a card template ("Drawn only while true"). Nothing in `dashboard-cards.md` or `dashboard-templates.md` describes card-level visibility in a dashboard document, or says that a card whose root block is hidden gives its grid cell back. If the cell stays, every zone shows 47 blank 6x2 holes, which is worse clipping than today. Also unmeasured: whether hidden cards still subscribe (94 room cards each reading about 4 entities). Fix: add both to D0. (a) A section with two cards, one hidden: does the cell collapse (`dashboardPreview`)? (b) `nativeDashboardUsage` or CPU with 47 and with 94 cards. Fallback if (a) fails: drop "in use first" and show occupancy by colour only, listed as a tradeoff.

**H4. The restore path is incomplete.** §10's kill switch is "set Default dashboard back to the HA page (or `closeNativeDashboard`)". The known restore (bench_2026_12_08) is PATCH `/api/settings` start URL + `loadStartUrl` + `closeNativeDashboard`, and the HA page needs one reload after `restartApp`. The plan never records Master's current start URL value. It must not be read with GET `/api/settings`, so it has to be captured from the board or a prior bench note before D4. Fix: add a numbered restore runbook to §10/D4, with the literal prior start URL, and walk it once during D0.

## MEDIUM

**M1. Two cited KS docs are not in the SDK checkout.** `docs/dashboard-links.md:16-50` and `docs/native-dashboards.md:178-190` (§1, ks:// links and built-in Navigate scope) do not exist under `kssdk/kiosk-satellite-plugins/docs/`. The `url` action is only documented as "work as on built-in cards" (`dashboard-cards.md:154`). Nothing says whether it loads in the kiosk WebView or hands off to a browser. D0 does test this, which is correct. Cite where those docs live (KS app repo, version) or mark the claims as unverified.

**M2. The built-in card list is unverified.** Popup, Pill, Tabs, Mini graph, Thermostat, Mini media player, Camera, Navigation and Clock-and-weather come from release notes. No read-only KS command returned a card-type catalogue (`dashboardTemplates` lists only templates: tablet, small, extra-small, `plugin:ura-cards/ura-rooms`). Add one D0 line: put each phase-1 built-in (Pill, Navigation, Tile, Clock and weather) on the throwaway dashboard and confirm that `dashboardPreview` renders it instead of an unknown-card placeholder.

**M3. Goal fidelity: the room detail downgrade is understated.** v9 has a full room detail page. Phase 1 tap = more-info on the main light (T5, rated "Low"). The operator said rough is "not something we live with", and the room tap is the most frequent wall interaction. Popup already exists (12.5). Either move the room Popup into phase 1 (B Popup + built-ins, without the `room-detail` plugin card) or rate T5 Medium and ask the operator. The "hold = v9 room page through the exit" also needs its URL mapping specified (`/ura-v9/<room path>`), which §6 only defines per nav view.

**M4. D5 drift test will miss most entity references.** Native entities live in `entity` fields, expression strings (`state("...")`, `attr(...)`) and Jinja `{{ states('...') }}` text. A builder will most likely walk `entity` keys only. The test spec must say to extract IDs from all three forms. Add a negative test: a typo'd ID inside a Jinja block makes it fail.

**M5. The secondary invariant is only pinned at text scale 1.0, but text scale is an operator knob (rung 3).** Room cards are about 187 px against `MIN_CARD_W = 180`, so there is no headroom. Either add a preview at text scale 1.15 to D2, or say that any text scale above 1.0 is out of the guarantee.

**M6. The CPU floor is under-specified.** D4 re-measures the floor "in the same daytime session" but does not say what the floor surface is (blank page? the `about:blank` state was a known strand). Name it: the same blank-view method as the `h2_blank` bench, plus the window length and sample count, so +3 is reproducible.

## LOW

**L1.** The SDK has `repeat` with `item`/`index` (`dashboard-cards.md`, Names table). A `repeat` over `attr(tou,'schedule_today')` with a `visible` first-future guard might do "next TOU start" without Jinja. Worth one D0 try, since it removes an HA-render dependency (T9).
**L2.** v9 inventory check: NAV (`views.py:23-24`) = home, actions, rooms, climate, energy, security, people, health, which matches §4. Subviews energy-draws (`pages.py:469`), cameras (`pages.py:578`) and devices-offline (`pages.py:719`) are covered (draws and cameras as V9, devices-offline under Health as V9). No missing page. The Home "Weather" tile is mapped to the built-in Clock and weather; v9's EV/CX-90 fuel and range (`views.py:284-286`) should be named in `ev`'s spec.
**L3.** §0 says the operator thought vendor cards would not help, then the plan uses them. That is a fair correction, but surface it to the operator explicitly as a reversal of their assumption (goal-fidelity hygiene).
**L4.** The invariant's "two taps": native → v9 (HA card) → sidebar (`?disable_km` exit, `views.py:148-156`) is exactly 2. Fine. But the v9 → native return button (`ks://dashboard/ura-wall/<view>`) needs a v9 path → native view map for subviews (rooms detail, energy-draws). Specify a default (view root).

## Safety/ops: verified OK
Master-only, no fleet commands, Homelab told before and after the default/start change (§8), plugin install Master-only (T8). No GET `/api/settings` in the plan.

## Summary
| Severity | Count |
|---|---|
| CRITICAL | 1 |
| HIGH | 4 |
| MEDIUM | 6 |
| LOW | 4 |
Fix C1, H1-H4 in the plan (most collapse into an expanded D0) before build dispatch.
