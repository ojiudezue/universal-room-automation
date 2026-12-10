# ura-v9 generator: build reviews A and B (2026-12-09)

Plan: `docs/planning/PLANNING_ura_v9_dashboard_build.md` (Tier 2, "Reviews" section). Scope: `scripts/ura_v9/` excluding
`native/`, at develop a18f564a1, plus the v5.108.51 D1 attributes. Both passes read-only (ura-reviewer); fixes by the
orchestrator in the commit that adds this file.

- Review A (correctness, privacy truth table, entity resolution, D1 composer): FIX-REQUIRED (1 CRITICAL, 2 HIGH).
- Review B (render cost, save safety, storage writes, D1 restart and recorder): FIX-REQUIRED (2 HIGH, 4 MEDIUM, 4 LOW).

## Findings

| ID | Sev | Bug class | Finding | Disposition |
|---|---|---|---|---|
| A-C1 | CRITICAL | Privacy gate on display only (action ungated) | People tiles opened `person.*` more-info for every account incl. wall kiosks (zone, map, history). Template text was gated; the card action was not (pages.py dead overwrite lines). | FIXED: owner copy (more-info) and non-owner copy (no action) in owner / others `user` conditionals. Test `test_v9_people_privacy.py` (RED on old code, GREEN on fix). Live: people view renders, 0 template errors. |
| A-H1 | HIGH | Output written before validation | `out/ura_v9.json` written before the UNRESOLVED exit, so null entity refs could be committed or reused. | FIXED: unresolved check runs before any write. |
| A-H2 | HIGH | Silent degradation | `required=False` misses (Places sensors, phone_left_behind, devices_offline) vanish without a log. | DEFERRED (card V9-GENERATOR-REVIEW-RESIDUALS-1): report optional misses in stdout and entity_map. |
| A-M1 | MEDIUM | Name guessing | Places sensors, `cover.patio_{i}`, battery sensor ids built from strings. | DEFERRED (same card): registry-derived or explicit verified id table. |
| A-M2 | MEDIUM | Contract drift | `ura_entity` resolves URA entities by entity_id, not unique_id (fails loud on rename). | DEFERRED (same card). |
| A-M3 | MEDIUM | Viewer time zone | Room memory sleep window built with `new Date(2000,0,1,h)` in viewer time. | FIXED: hour formatted directly, no Date. |
| A-L1 | LOW | Null deref in template | `status_per_coordinator` entry null throws. | FIXED: `v&&v.status`. |
| A-L2, A-L3 | LOW | Unreachable / cosmetic | `CH[k]` unknown key; blank name for an entry without person_id. | Not fixed (not reachable from live data / cosmetic). |
| B-H1 | HIGH | Render budget | Room tiles `update_timer` 30 s: ~68 renders/min on Rooms, ~94 on rooms-all/attn vs plan budget ~6/min. | FIXED (partly): `ROOM_TILE_TIMER_S = 60` (ring drains by CSS; the timer only refreshes the minutes). Halves the rate; D4 CPU gate decides if more is needed. |
| B-H2 | HIGH (downgraded) | Missing knobs | `v9_still_refresh_s` / `v9_live_view_close_s` not implemented. The "16 live streams" part is WRONG: HA `hui-image` shows refreshed stills (10 s) unless `camera_view: live` (frontend src/panels/lovelace/components/hui-image.ts, UPDATE_INTERVAL 10000, `cameraView !== "live"`). | FIXED: strip refreshes every `V9_STILL_REFRESH_S` (60) with a cache-bust; non-owner accounts leave the Cameras subview after `V9_LIVE_VIEW_CLOSE_S` (120; 0 = never). |
| B-M1 | MEDIUM | Wholesale `states` scan | Lights-on count (pendant tile, QA lights header) tracks every `light.*`. | DEFERRED (residuals card): one aggregate entity or `triggers_update` list. |
| B-M2 | MEDIUM | Fail open on error | Failed save still stamped the hash and exited 0. | FIXED: exit 6 on failed create/save, before the hash write. |
| B-M3 | MEDIUM | Fail open guard | Missing hash file skipped the edit guard. | FIXED: refuse without `--force` when live config exists and no hash file. (Single-connection TOCTOU left, LOW.) |
| B-M4 | MEDIUM | Per-checkout lock | Lock under `out/` per worktree. | FIXED: `~/.cache/ura_v9/generate.lock`. |
| B-L1..L4 | LOW | Size, `--only native` UNRESOLVED, other timers, D1 push | 5 MB config; other 60 s timers fine; D1 attrs unrecorded. | Not fixed; L3 folded into D4 gate. |

D1 composer (A) and D1 recorder/restart (B): PASS. Privacy truth table other surfaces: PASS.

## Summary

| Severity | Found | Fixed | Deferred / not fixed |
|---|---|---|---|
| CRITICAL | 1 | 1 | 0 |
| HIGH | 4 | 3 (B-H1 partial) | 1 (A-H2) |
| MEDIUM | 7 | 4 | 3 (A-M1, A-M2, B-M1) |
| LOW | 7 | 1 | 6 |

## Bug classes seen

- Privacy gate on display only, action ungated (new for dashboards): a template can hide text while the card action
  still opens the raw entity. Candidate for QUALITY_CONTEXT under dashboard work.
- Fail open on error/missing state (B-M2, B-M3): same shape as existing classes.
- Template helper scoping (a18f564a1, found live before these reviews): standalone templates calling prelude helpers.
