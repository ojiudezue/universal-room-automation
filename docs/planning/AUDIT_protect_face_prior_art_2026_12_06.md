# AUDIT: Protect face recognition + smart detections, prior art and readiness (read-only)

Run: Sun 2026-12-06 16:36-16:40 CST (`date`). Read-only: repo greps/reads, `ssh ha sqlite3 -readonly` on the HA recorder, `ls` on HA `/addons`. No HA state changes, no Protect/Frigate login, no service calls.

Docs read completely: `RESEARCH_protect_face_to_ha.md`, `AUDIT_protect_face_name_interfaces_2026_11_13.md`, `AUDIT_frigate_face_name_latency_2026_11_13.md`, `PLANNING_frigate_face_name_bridge_2026_09.md`, memory `reference_protect_face_latency_async.md`. Read in part (Protect/face sections only, by grep + section reads): `IDENTITY_FUSION_CAMERAS_MANUAL.md` (§1 table, §1.1, §2.2, §2.3, §3, §5.1-5.3), `PLANNING_person_sighting_layer.md` §2A, `PLANNING_egress_face_identity.md` D2, `AUDIT_egress_face_identity_prior_art.md` (B3), `PROBE_protect_face_egress.md` header, `AUDIT_protect_clip_witness_probe_2026_11_13.md` header, `AUDIT_identity_arc_gates_2026_11_26.md` (rows 5/8/9), memory `reference_egress_face_coverage_7pct_not_a_ceiling.md` (top). NOT read in full: the 1174-line manual end to end, PRESENCE/HVAC state-of-play (not relevant to a Protect-face prior-art sweep, no behaviour claim made), `PLANNING_crossing_vision.md`, the other ~280 docs that merely contain the word "protect" (most are "sleep protection"/"surge protect" etc.).

## Answer first

1. URA has NEVER had a live Protect face-NAME path. The HA `unifiprotect` event entity exposes only `event_type: face` (no name). Every Protect-name design was parked or killed. Verified in code: no poller, no consumer of `ura_kp_face_probe_received`, no `matched_name` read in `custom_components` (grep, section D).
2. The "middleware" the operator remembers is `D1-PROTECT-FACE-BRIDGE-ADDON-1` (kanban.data.yaml:27860). A scaffold HA add-on exists (`~/Code/ura-protect-face-bridge`, one commit 2026-08-29; copied to HA `/addons/ura_protect_face_bridge`). It was never run: D0 was blocked on a LOCAL Protect user the operator never provisioned. It was parked on 2026-08-29 by marginal-benefit call (Protect = 2 cameras, 60-80 s latency; Frigate = all cameras, seconds). Its parked card carries a 12-03 note saying "possible revival trigger".
3. The latency constraint is real and permanent in the Protect architecture: the websocket never carries the name; the name back-fills onto the same event id server-side after about 40-80 s (measured 2026-08-29: no name at 26 s, name at about 82 s). It back-fills at the ORIGINAL detection timestamp.
4. NEW FACT FROM MY MEASUREMENT (recorder, section E): as of 2026-12-06 16:38 CST, HA still shows Protect `event_type: face` on ONLY two cameras (Family Room, G6 Entry), 7 days. The 12-03 Keystone AI Key/Port change is not yet visible as face events on other cameras through the HA integration. Either tuning is still in progress or HA is not surfacing them. UNVERIFIED which.
5. The live card for this work is `PROTECT-FACE-ALL-CAMERAS-FUSION-1` (parked, created 2026-12-06), revival trigger = "Operator says Protect face tuning is done (enrollment incl. Jaya + Ezinne, cluster merges)". That trigger has NOT fired (operator said "still being tuned").

---

## A. Timeline: what was tried and why

| Date | Event | Source |
|---|---|---|
| 2026-05-30 | Camera signal durability, Protect vs Frigate for PERSON/motion (not faces) investigated. | `INVESTIGATION_camera_signal_context_sensitivity_protect_vs_frigate.md` |
| 2026-08-14/15 | `KP-ANNOTATION-1` (annotate exterior alerts with identity) D0 probe: PARK v1: 0.0% of 1,532 perimeter person events had identity at t=0; only Family Room produced Protect faces (28 events/24h, foyer fisheye zero). | kanban KP-ANNOTATION-1 `d0_verdict_2026_08_15`, `crosscheck_2026_08_15` |
| 2026-08-15 | Research on getting Protect face names into HA: core `unifiprotect` has no face name entity; data exists in `uiprotect` (`detected_thumbnails[].group.matched_name`). Ranked: (1) Alarm Manager webhook, (2) HACS `Hovborg/unifi-protect-bridge`, (3) URA calls uiprotect directly, (4) upstream PR. | `RESEARCH_protect_face_to_ha.md:14-123` |
| 2026-08-15 | Local webhook listener `automation.ura_kp_face_webhook_probe` (webhook id `ura_kp_face_probe`) built; operator made "Madrone Face Alarm" in Alarm Manager (Family Room + G6 Entry, the ONLY two Face-ID-capable Protect cams). Test payload carried trigger key (`face_known`/`face_unknown`), MAC, eventId, timestamp; NO name/confidence/thumbnail. | kanban KP-ANNOTATION-1 `probe_result_2026_08_15` |
| 2026-08-18 | `PROBE_protect_face_egress.md` measured Protect on the WRONG camera (front door). Later struck as superseded (header lines 3-11); "~7% / NO-GO" is not a ceiling. Plan `PLANNING_egress_face_identity.md`: D1 (Frigate stamp) ships v5.81.0; D2 (Protect corroboration, `PROTECT_CORROBORATION_ENABLED` default OFF) hard-gated on a real payload. | PROBE header; PLAN `:327-360`; kanban EXTERIOR-GUEST-FACE-FASTFOLLOW-1 `l1_validated_2026_08_18` |
| 2026-08-28 | Alarm Manager webhook declared a dead end: fired on a real crossing 07:27:28 but POSTed `{}`. Instead use the Protect API (via the `unifi-protect` MCP). Protect names Oji/Ziri; Jaya + Ezinne NOT enrolled; about 90 unnamed auto-clusters. | Manual §2.3 `:232-268` |
| 2026-08-28 | `D1-PROTECT-FACE-BRIDGE-ADDON-1` research: add-on with a LOCAL Protect user; phases D0 probe, P1 REST poller, P2 websocket, P3 hardening. | kanban D1 `research_2026_08_28` |
| 2026-08-29 | Latency measured: websocket "no name yet" at 26 s, REST re-query at about 82 s has `matchedName: "Oji"`. Add-on scaffold committed. Same day the card was PARKED (marginal-benefit): Frigate 0.17 recognizes all 4 residents on all 23 cameras near-real-time; Protect only 2 cameras. | memory `reference_protect_face_latency_async.md`; `~/Code/ura-protect-face-bridge` commit `7a9ed44`; kanban D1 `parked_2026_08_29` |
| 2026-09-03 | Real gate carded as the Frigate side: `FRIGATE-SUBLABEL-FACE-BRIDGE-1` (done). Consume `tracked_object_update` via MQTT latch rather than a Protect add-on. | kanban FRIGATE-SUBLABEL-FACE-BRIDGE-1; `PLANNING_frigate_face_name_bridge_2026_09.md` |
| 2026-09-15 | `EXTERIOR-GUEST-FACE-FASTFOLLOW-1` closed: D1 shipped v5.81.0; D2 (webhook) "dead by measurement"; 5 real POSTs seen in recorder, all `{}`. Surviving Protect work = D1-PROTECT-FACE-BRIDGE-ADDON-1. | kanban EXTERIOR-GUEST-FACE-FASTFOLLOW-1 `D2_GATE_2026_09_15`, `next` |
| 2026-09-21 | Supervisor-log work lists `ura_protect_face_bridge` among 11 installed local add-ons, "exonerated" (it was inspected, but it requires credentials per `bridge.py:332,340`). | kanban `narrowed_2026_09_21` (line about 30606) |
| 2026-11-13 | `AUDIT_protect_face_name_interfaces`: "URA has NO live Protect face-name path"; dead ends: uiprotect 25.0.2 websocket (no name), public Integration API (no name field; uiprotect #914/#1154), HA core face entity (request open). Untried: re-capture Alarm Manager raw body; HA `event.*_smart_detection` `event_id` + REST `api.get_event` via HA's authenticated client. Frigate first-name latency measured: p50 about 5 s, p99 about 50 s (`AUDIT_frigate_face_name_latency_2026_11_13.md`). Operator suspicion about "Protect labels slowly": P2-D0(viii) split the delay. | AUDIT lines 6-11, 62-73; kanban VISION-CROSSING-ANALYSIS-1 `operator_2026_11_13_protect_face_latency` |
| 2026-11-13 | Protect as 2nd clip witness for door crossings probed; `NVR-WITNESS-CONSOLIDATION-1` parked. | `AUDIT_protect_clip_witness_probe_2026_11_13.md` |
| 2026-11-11 | `FACE-SOURCE-REGISTRY-DISCOVERY-1` done: "Protect discovery dropped; dead `_face_recognized` lookups KEEP+DOCUMENT". | kanban FACE-SOURCE-REGISTRY-DISCOVERY-1 |
| 2026-12-03 | Homelab (operator-relayed): Keystone v0.1.5 (CT 103, 192.168.15.20) emulates AI Key + AI Port on NVR (Protect 7.4.114); Protect face match against named groups (Oji 93, Jaya 10, Ezinne 3, Ade, Shola) on legacy-enhanced cams; ONVIF cams via AI Port: Patio Reolink RLC-1224A, Reolink TrackMix, Amcrest pool overhead, Sonoff window. Asks: how URA uses Protect+Frigate agreement; inventory of what URA consumes. Next recorded: measure first. | kanban D1 `INSTANCE_2026_12_03_keystone` |
| 2026-12-06 | Operator: Protect faces on every camera, still tuning. Card `PROTECT-FACE-ALL-CAMERAS-FUSION-1` created, parked (16:20). | kanban PROTECT-FACE-ALL-CAMERAS-FUSION-1 |

Note on PT Ultra (operator: battery PT Ultra left out): no repo doc mentions "PT Ultra" in the cards I swept; UNVERIFIED which camera entity that is.

---

## B. Card table (kanban.data.yaml; kanban.history.yaml has only an archive key `archived_2026_08_14`, 331 lines, nothing on Protect face)

| Card | Status | Gist | Parked revival trigger and fired? |
|---|---|---|---|
| PROTECT-FACE-ALL-CAMERAS-FUSION-1 | parked (2026-12-06) | Fold Protect faces on every camera into identity beside Frigate. `next`: measure first (per-camera named-hit rate, Protect-vs-Frigate agreement/disagreement on same crossings, name latency), then Tier 2+ plan on F1-F5; Protect API (not the dead webhook) as second engine; same camera + both agree = 0.75, different cameras = 0.9; disagreement lowers confidence; one deconfliction function; feeds F3 back-fill, F4, F5; interior cameras owner-only. | Trigger: "Operator says Protect face tuning is done (enrollment incl. Jaya + Ezinne, cluster merges)". NOT fired (operator: still tuning). |
| D1-PROTECT-FACE-BRIDGE-ADDON-1 (line 27860) | parked 2026-08-29 | Add-on that publishes `sensor.<cam>_face_recognized` from Protect REST/websocket via a LOCAL Protect user. | Original: "REVIVE only if same-camera Protect+Frigate corroboration boost is wanted". 12-03 note: "possible revival trigger (Protect face now on most cameras)". Partially fired by the new facts, but still blocked on operator-provisioned LOCAL Protect user and NVR host/port (`blocked_on_2026_08_29`). Its stale `next` still says WAITING on that user. |
| EXTERIOR-GUEST-FACE-FASTFOLLOW-1 | done 2026-09-15 | Alarm Manager webhook arm. D1 shipped v5.81.0; D2 webhook dead (5 real POSTs, all `{}`). | None; closed. Recheck item (raw body capture) listed in 11-13 audit, not re-run. |
| KP-ANNOTATION-1 | parked | Known-person annotation of exterior alerts ("likely Oji") + stranger leg. D0 verdict: PARK v1. | `revival_preconditions`: fix Frigate-2 face on 6 dead cameras, enroll Ziri/Oji, expose a confidence score, add doorbells to `perimeter_cameras`; then re-run probe. Several arguably changed since (Frigate face recovered, Protect widened); NOT re-evaluated. |
| KP-ESCALATE-1 | done (declined; no URA successor) | Known-person/face-alert path. | n/a |
| FRIGATE-SUBLABEL-FACE-BRIDGE-1 | done 2026-09-03 | Frigate MQTT name latch feeding `_resolve_face_legs`. The "real gate" that let Protect be parked. | n/a |
| FACE-SOURCE-REGISTRY-DISCOVERY-1 | done 2026-11-11 | Registry-based Frigate face discovery; Protect discovery dropped; `_face_recognized` KEEP+DOCUMENT. | n/a |
| EGRESS-IDENTITY-JOIN-GAP-1 | done (v5.91.4) | Egress person_id producer; consumer cluster was coverage-gated on D1. | n/a |
| FACE-ARRIVAL-REBUILD-1 | done | Person sightings (F4) layer; Protect has no face-name source today (`PLANNING_person_sighting_layer.md:953-956,1433`). | n/a |
| NVR-WITNESS-CONSOLIDATION-1 | parked 2026-11-19 | One Frigate-vs-Protect witness layer; policy per consumer. Three separate Frigate-vs-Protect rules exist (`camera_census.py:2330` `_cross_validate_platforms`, `transit_validator.py:2689` `_count_platforms_fired`, `perimeter_alert.py:4780`). | "interior D4 census flip is scheduled (W2 before it)". Not fired by the new facts. |
| FRIGATE-DOOR-FACE-TUNING-1 | parked 2026-11-16 | Door cameras recognize few Frigate faces (garage 36, doorbell 33, entry 16, aerial 7 since 11-05; 9 cameras zero). | Homelab reports Frigate training counts (FRIG-TASKD-1) or a read-only Frigate API credential appears. Not fired. Protect faces on doors would partly substitute. |
| FRIGATE-FACE-MISLABEL-OJI-1 | waiting_operator | Frigate labels another resident (likely Jaya) as Oji (75 indoor 'Oji' hits on 10-24). | Relevant: a second engine is a disagreement detector. |
| EGRESS-ANCHOR-COVERAGE-1 | waiting_operator (2026-12-03) | Door notices rarely name person; phone-confirmed naming path fired 2/516 crossings in 10 days; 144 blocked because only face evidence was from the second Frigate's relayed result. | Option menu from the 11-26 audit; a Protect leg is a candidate extra face source. |
| GUEST-GATE-DOOR-IDENTITY-1 | parked 2026-09-15 | Guest gate consuming door identity. | Producer names residents only, so unnamed residents misread as guests. |
| EXTERIOR-GUEST-EGRESS-1, EGRESS-INTERIOR-COUNT-REINFORCE-1 | parked / planned (blocked) | Egress identity into guest/interior count. | Blocked on identity-at-egress proof; not Protect-specific. |
| PERIMETER-ALERT-NAME-PERSON-1, ARRIVAL-DEPARTURE-NOTIFY-1, HVAC-CAMERA-FACE-ARRIVAL-SOURCE-1, CENSUS-FACE-RESOLVER-MIGRATE-1, EGRESS-IDENTITY-DASHBOARD-TILE-1 | done | Consumers of the face/egress identity (all read through the Frigate producer). | Were `blocks` entries of D1 (kanban `links.blocks`); all later done without Protect. |
| VISION-CROSSING-ANALYSIS-1 | in_progress | Crossing vision; the plan's "late Protect name wait" (`CROSSING_VISION_NAME_SETTLE_S`) was re-based on Frigate latency (settle 90 s recommended). | Protect-name latency split probe P2-D0(viii) never reported. |
| VISION-INTERIOR-SIGHTINGS-1 | planned | Unnamed interior sightings from interior cameras fused with NVR face. | Would consume Protect faces if available. |
| CENSUS-FACE-READS-STREAM-HEALTH-1, PERIMETER-ZONE-AGREEMENT-FIX-OR-REMOVE-1, DUAL-LENS-PACKAGE-CHANNEL-MEMBERSHIP-1, HA-FOYER-CAMERA-AREA-ALIGN-1, ZONE-CAMERA-DISCOVERY-DEVICE-AREA-1 | parked | Adjacent camera hygiene (Protect-only alert visibility, dual-lens, foyer). | Not Protect-face triggers. |
| EGRESS-TRACKER-DIRECTION-1 | planned | Direction wrong about a third of readable crossings; the 11-26 audit shows direction_ambiguous 107 of attach outcomes. | Limits what a second face engine can attach. |
| URA-V9-DASHBOARD-1 | (related link on the new card) | Dashboard card link. | n/a |

---

## C. The middleware / bridge history specifically

Designed (three generations):
1. Alarm Manager webhook to an HA webhook automation (`RESEARCH_protect_face_to_ha.md:90-104`, rank 1). Built receiving side (`automation.ura_kp_face_webhook_probe`, `ura_kp_face_probe`; `automations.yaml:8421-8443` per the plan). Result: Protect-side posts reached HA (5 events 09-10..09-12) but `event_data` was `{}`; the 08-15 test payload had trigger key, MAC, eventId but no name (kanban EXTERIOR-GUEST-FACE-FASTFOLLOW-1 `D2_GATE_2026_09_15`, KP-ANNOTATION-1 `probe_result_2026_08_15`). A design consequence was recorded: eventId is the join key; push + one event fetch could enrich. Never built. Manual §2.3 calls it "a dead end".
2. HACS `Hovborg/unifi-protect-bridge` (same webhook mechanism, per-camera `last_recognized_face_<name>` sensors; young, single maintainer). Evaluated, never adopted (`RESEARCH_protect_face_to_ha.md:60-72`, 11-13 audit item 4).
3. The URA-owned HA add-on `D1-PROTECT-FACE-BRIDGE-ADDON-1`: Phase 1 REST poller (default `poll_interval_seconds` 15) publishing `sensor.<cam>_face_recognized` plus health `sensor.ura_protect_face_bridge_status`, TTL 30 s to `unknown`; Phase 2 websocket stub (`TODO(phase2)`); `d0_probe.py` standalone. Mapped cameras only Family Room and G6 Entry. Needs a LOCAL Protect user (SSO unsupported; public API-key path cannot return names). Repo `~/Code/ura-protect-face-bridge`, single commit `7a9ed44` 2026-08-29 15:59; CHANGELOG: "D0 probe not run", Phase 2 blocked on D0. Source also sits at HA `/addons/ura_protect_face_bridge` (listed 2026-12-06 via ssh; files dated Aug 29). Whether it is installed/running: UNKNOWN (`ha addons info` returned unauthorized). The 2026-09-21 supervisor-log note lists it as an installed local add-on and calls it exonerated for a log flood (kanban ~line 30606). It cannot be producing names without credentials (`bridge.py:332,340` hard-errors without the Supervisor token, and the config needs a Protect user), and no `*_face_recognized` sensor exists in the recorder (query 2026-12-06: zero rows).

Why parked (2026-08-29, operator marginal-benefit call): Frigate 0.17 recognized all 4 residents on all 23 cameras near-real-time vs Protect on 2 cameras at 60-80 s async latency; the add-on would buy only a discounted same-camera corroboration leg (0.75) (kanban D1 `parked_2026_08_29`). Later reinforced: Frigate first-name latency is p50 about 5 s, p99 about 50 s (`AUDIT_frigate_face_name_latency_2026_11_13.md` table) and Frigate names about 22% of door person events (100/447).

The latency issue in detail: Protect is two-stage. The raw `face` smart-detect event fires instantly with no identity; the NVR AI processor matches asynchronously (queue-based, about 1000 detections/hr ceiling on an AI Key per UniFi FAQ, taken from memory, not re-verified) and back-fills `metadata.detectedThumbnails[].group.matchedName` onto the SAME event id at the ORIGINAL detection timestamp. The websocket never pushes the name (uiprotect discussion #442). Measured 2026-08-29 (memory): no name at 26 s, name at about 82 s. The operator's 11-13 suspicion that this is a "pseudo-known limitation" led to P2-D0(viii) (Protect event start -> name in Protect -> name on HA entity), which was never reported (kanban VISION-CROSSING-ANALYSIS-1 `operator_2026_11_13_protect_face_latency`; AUDIT_protect_face_name_interfaces lead item 2). So the 40-80 s figure is one manual measurement on 2 cameras in August, with the old AI hardware; it has NOT been re-measured since the AI Key/Port.

Design consequences banked (memory `reference_protect_face_latency_async`): poll with a 2-3 min lookback and back-fill to `event_start`; the producer must back-fill (re-sweep to stamp `person_id` on recent unstamped crossings). URA already tolerates lag via the 300 s entry window `FACE_MATCH_ENTRY_WINDOW_AFTER_S` (`const.py:3425`) and the exit window `[-180 s before, +30 s after]` constants `:3422-3423`. The 11-13 audit's untried alternative (3): trigger on HA `event.*_smart_detection` (carries `event_id` within about 1 s), then re-fetch with HA's already-authenticated client (`entry.runtime_data.api.get_event(event_id)`); no URA credentials, event-id-exact, but reaches into another integration's runtime_data and needs the install to be private/hybrid-auth (unchecked).

---

## D. Current code surfaces (custom_components/universal_room_automation)

Grep terms: `unifiprotect`, `face_recognized`, `recognized_person`, `kp_face`, `matched_name`, `matchedName`, `detected_thumbnails`, `webhook`.

| Surface | file:line | Status |
|---|---|---|
| Protect name-bearing sensor suffix `_face_recognized` (and detection-only `_face_detected`, `_smart_detect_face`, `_ai_face`) | `camera_resolver.py:294-308` (comment: KEEP + DOCUMENT, dead until D1) | DEAD / KEEP+DOCUMENT. No live producer (zero `*_face_recognized` states in recorder). |
| Protect face leg candidates `sensor.<base>_face_recognized[_2]` appended to `_resolve_face_legs` | `camera_census.py:3582,3612-3619` (comment "dead until D1-PROTECT-FACE-BRIDGE-ADDON-1 revives") | DEAD producer, live consumer shape (the leg would flow if a sensor existed). |
| Engine tag: platform to family map `"unifiprotect": "protect"`; `_engine_tag` returns `protect`/`protect2` by `_2` suffix | `camera_resolver.py:314-318, 1623-1639` | LIVE for person detection resolution; `_2` suffix inference is name-based, a registry-not-names smell if revived for faces. |
| `FACE_MATCH_CORRELATED_BOOST` 0.75 (same physical camera, two engines agree); `CONFIDENCE_HIGH` 0.9, `CONFIDENCE_MEDIUM` 0.6 | `const.py:3432, 315-316` | LIVE; Protect leg would use it. Independence predicate is `base_stem` (`transit_validator.py:165, 2424`). |
| Frigate name latch from MQTT `<prefix>/tracked_object_update` (type=face) | `camera_census.py:5616-5700, 5830+`; `frigate_ingress.py:19,51`; `const.py:4043`, `FACE_NAME_LATCH_TTL_S` (`camera_census.py:92, 3715-3719`) | LIVE: the only live face-NAME feed. Synthetic leg from the latch carries the same engine tag as the camera's Frigate entity leg so engines dedupe (`PLANNING_frigate_face_name_bridge_2026_09.md:172`). |
| Census face union and veto (Frigate only today) | `camera_census.py:2387, 4022, 4066, 6695-6950`; `presence.py:1269-1294` | LIVE; Frigate-only. `_get_face_recognized_persons*` are frozen/fenced against widening (`camera_census.py:3437`, `PLANNING_frigate_face_name_bridge_2026_09.md:169`). |
| Protect appears as a person-detection witness | `camera_census.py:334, 1217, 1262` (`platform` "unifiprotect"), `_cross_validate_platforms :2330`; `transit_validator.py:450, 2689`; `perimeter_alert.py:378, 3927, 4780`; `domain_coordinators/security.py:445-450` (`unifiprotect.set_recording_mode`) | LIVE (counts/person-detection, not names). |
| `ura_kp_face_probe_received` event / webhook `ura_kp_face_probe` | NOT in `custom_components` (grep empty). Lives in HA `automations.yaml` (`automations.yaml:8421-8443` per `PLANNING_egress_face_identity.md:49`; not re-read here, UNVERIFIED). | Receiving-side only; zero URA consumers (`AUDIT_egress_face_identity_prior_art.md` B3). Only webhooks in code are Pushover and BlueBubbles replies (`notification_manager.py:270, 1535-1550`). |
| `PROTECT_CORROBORATION_ENABLED` / `PROTECT_CORROBORATION_CONFIDENCE_BUMP` | Not in code (only referenced at `const.py:3940` comment). | Planned D2, never built. |
| `matched_name`, `matchedName`, `detected_thumbnails`, `recognized_person` | zero hits in `custom_components` | No Protect-name reader exists. |
| External add-on scaffold | `~/Code/ura-protect-face-bridge/ura_protect_face_bridge/bridge.py` (21 KB), HA `/addons/ura_protect_face_bridge` | Scaffold, D0 never run. |

Live recorder facts (HA recorder, `ssh ha sqlite3 -readonly /config/home-assistant_v2.db`, 2026-12-06 16:38 CST):
- 23 `event.*_smart_detection` entities exist (people/vehicle/animal/package events). Seven-day counts include ONVIF ones: `event.reolink_rlc_1224a_smart_detection` 68, `event.onvif_sonoff_window_smart_detection` 127, `event.balcony_amcrest_ip5m_t1277eb_ai_smart_detection` 42, `event.patio_ptzcam_reolinktrackmix_poe_pstudybporch_smart_detection` 42. (Whether those counts pre-date Keystone's 12-03 AI Port: UNKNOWN.)
- Rows with `"event_type":"face"` in the last 7 days: `event.living_room_family_room_smart_detection` 101 (first 11-29 16:51, last 12-06 14:46), `event.front_porch_madrone_g6_entry_smart_detection` 5 (first 12-01, last 12-06 14:41). No other camera. Daily face rows across all cameras: 11-29 9, 11-30 14, 12-01 5, 12-02 10, 12-03 9, 12-04 31, 12-05 15, 12-06 21 (partial). Caveat: the HA event entity states are per-event updates, so a row count is not a unique-event count.
- The event attributes carry only `event_type`, `event_source`, `friendly_name` (and `event_id`, `smart_detect_types` per earlier audit); no name.

---

## E. What the new facts change

| Prior constraint | Status after new facts |
|---|---|
| "Protect face is enabled on exactly two cameras; any fusion bounded to those two" (manual §2.3 Scope; KP-ANNOTATION-1; AUDIT 11-13 finding 3) | Operator says now broader; AI Key/Port added. My recorder measurement (7 days to 12-06 16:38) shows `face` events still only on two cameras in HA. Coverage claim is UNVERIFIED in URA's data. Manual §2.3 and the 11-13 audit cannot be cited for the new state, but the HA data has not changed yet either. |
| Protect face = foyer fisheye "zero, face not running on that camera class" (KP-ANNOTATION-1 `crosscheck_2026_08_15`) | Foyer fisheye `event.entry_way_foyer_fisheye_smart_detection` has 213 events/7d but no face rows. Operator's new AI Key is meant to change this. Not yet visible. |
| ONVIF cameras had no Protect smart detections at all | Per 12-03 relay, 4 ONVIF cams get person/vehicle/animal/package/face via AI Port. HA already has smart_detection entities for Reolink/Amcrest/Sonoff/TrackMix; no face rows there yet. |
| D1 add-on marginal-benefit: "Protect covers only 2 cameras, 60-80 s" | Coverage premise weakens when verified; latency premise is unchanged and unmeasured on the AI Key. Frigate's coverage problem (door cameras named 10-30%, 9 cameras zero per FRIGATE-DOOR-FACE-TUNING-1) is now the stronger argument for a second engine. |
| "Webhook is dead" | Still unresolved: the 11-13 "re-capture raw body" probe was never done. Keystone mentions webhook/MQ payloads in its README ("Identities ... included in webhook/MQ...", `~/Code/keystone/README.md`, truncated at 300 chars in my read, UNVERIFIED) but those are Keystone's own identity labels, not Protect Alarm Manager. |

Parked items that become READY or closer (my judgement; each needs the stated measurement first):
- `PROTECT-FACE-ALL-CAMERAS-FUSION-1`: its stated trigger (tuning done) has not fired; do not plan until it does. Its `next` already prescribes measure-first.
- `D1-PROTECT-FACE-BRIDGE-ADDON-1`: the revival condition ("Protect corroboration boost wanted") is arguably met by the new card, but it is hard-blocked on the operator provisioning a LOCAL Protect user + NVR host. Also its design (poller) is no longer the only path: HA already has the unifiprotect entry's authenticated client (11-13 audit item 3). Treat as READY-TO-RE-SCOPE, not ready to build.
- `FRIGATE-DOOR-FACE-TUNING-1`, `EGRESS-ANCHOR-COVERAGE-1`, `FRIGATE-FACE-MISLABEL-OJI-1`: all gain a second-engine option; no trigger text mentions Protect, so no automatic revival.
- `KP-ANNOTATION-1`: revival preconditions were about Frigate/enrollment; re-run D0 probe now would measure a different world than 08-15.
- `NVR-WITNESS-CONSOLIDATION-1`: its trigger (interior D4 census flip) is independent of these facts; not fired.

Governance constraints that already bind any plan (do not re-litigate): F1-F5 model and consumer classes (security de-escalate only at 0.9+, notification naming at 0.75+, display none); sightings may feed the census only through ONE dedup function (`PLANNING_person_sighting_layer.md:437-460`, ARC map §3); registry not name guessing (CLAUDE.md); face USABLE is sticky, face never auto-enabled (manual §3).

---

## F. Open questions to measure before planning

1. Which Protect cameras actually emit face events now? Measure from the Protect API (not just HA), per camera: face events/day, named-hit rate (`matchedName` non-null), unnamed cluster share. HA shows 2 cameras only (D). Is HA's `event.*` entity filtering "face" for cameras whose Protect settings are still being tuned? UNKNOWN.
2. Name latency on the new AI Key/Port, split per the operator's 11-13 request: event start -> name in Protect -> name visible via HA event/REST. The only prior number (about 82 s, one event, Aug) predates Keystone.
3. Protect-vs-Frigate agreement on the same crossing/camera over the last 7-14 days: both named, same name; both named, different name (the disagreement rate decides whether disagreement should lower confidence); one named; neither. Join by camera + time (Frigate `tracked_object_update` carries event `id`; the HA sensor drops it, `AUDIT_frigate_face_name_latency` caveats).
4. Enrollment state in Protect: named groups (12-03 relay: Oji 93, Jaya 10, Ezinne 3, Ade, Shola) vs unnamed clusters; Ziri absent from the relay list (previously Protect named Ziri 40-46 dets). Jaya/Ezinne counts are low. Also the "Ojini" ghost (11-13 audit: purged from Frigate, not Protect).
5. Auth path for any Protect read: is the HA `unifiprotect` entry private/hybrid (user/pass) or API-key-only? Unchecked; determines whether alternative (3) works without a new local user.
6. Does the Alarm Manager webhook now carry a payload (re-capture raw body once)? Never re-tested since 2026-09-12.
7. Is the add-on `ura_protect_face_bridge` installed/running on HA? Source present in `/addons` (ls), install state unknown (`ha addons info` unauthorized). If running, why no status sensor exists.
8. Per-door and per-person: of the 516 crossings in 10 days (EGRESS-ANCHOR-COVERAGE-1), how many would gain a named Protect leg within `FACE_MATCH_ENTRY_WINDOW_AFTER_S` (300 s) and exit window `[-180,+30]` s given the Protect latency?
9. Keystone: its own face matching (SCRFD + ArcFace on its own gallery, README) is a THIRD name source distinct from Protect's native face recognition. Which engine produces the "Protect face" names that the operator expects in Protect smart detections is not settled in the repo: UNVERIFIED. Also `~/Code/unifi-facegraph` is a homelab fork for face cluster management in Protect (README, UNVERIFIED role relative to enrollment).
10. PT Ultra: which camera/entity (excluded battery camera).

## Falsifiers for my main claims
- "URA has no live Protect name path": would be disproved by any `*_face_recognized` state in the recorder or an HA automation writing one. Checked: recorder returned zero `sensor.%face_recognized%` (excluding last_recognized_face). `automations.yaml` itself not re-read (UNVERIFIED).
- "Protect face still on 2 cameras in HA": disproved by a face-type row on another `event.*_smart_detection` entity after 16:38 CST today, or by event rows that HA drops because they are not in `event_types`.

## Key paths
- Report: `/Users/okosisi/Code/universal-room-automation/docs/planning/AUDIT_protect_face_prior_art_2026_12_06.md`
- Cards: `/Users/okosisi/Code/universal-room-automation/docs/planning/kanban.data.yaml` (D1 at line 27860; PROTECT-FACE-ALL-CAMERAS-FUSION-1 near file end)
- Prior docs: `docs/planning/RESEARCH_protect_face_to_ha.md`, `AUDIT_protect_face_name_interfaces_2026_11_13.md`, `AUDIT_frigate_face_name_latency_2026_11_13.md`, `PLANNING_frigate_face_name_bridge_2026_09.md`, `PLANNING_egress_face_identity.md`, `PLANNING_person_sighting_layer.md`, `docs/Coordinator/IDENTITY_FUSION_CAMERAS_MANUAL.md`
- Memory: `/Users/okosisi/.claude/projects/-Users-okosisi-Code-universal-room-automation/memory/reference_protect_face_latency_async.md`
- Sibling repos: `~/Code/ura-protect-face-bridge` (scaffold, 1 commit), `~/Code/keystone` (virtual AI Key/Port), `~/Code/unifi-facegraph` (face gallery tool)
