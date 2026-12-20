# Session handoff 2026-12-20: Wigton light-up (URA at the second home)

Written before the operator's Mac upgrade and session restart. Read this, then the board card
**WIGTON-URA-REENABLE-1** (`docs/planning/kanban.data.yaml`, `due: 2026-12-21 18:00`), then
`docs/planning/PLANNING_wigton_lightup.md`.

## Where things live

| What | Where |
|---|---|
| Card (decisions, operator quotes, stage logs) | `kanban.data.yaml` → WIGTON-URA-REENABLE-1 (fields `operator_2026_12_19_*`, `stage1_2026_12_19`, `dashboard_saved_2026_12_19`, `next`) |
| Plan (gates G*, actions A*, climate) | `docs/planning/PLANNING_wigton_lightup.md` |
| Re-enable runbook | `docs/planning/RUNBOOK_wigton_ura_reenable.md` |
| Household docs (sent) | `docs/planning/wigton_switch_walk.md`, `docs/planning/wigton_household_questions.md`; Claude Doc https://claude.ai/artifact/WETavE8fcVX3jN83cQ3awz (rev 4) |
| v9 dashboard generator | `scripts/ura_v9/` (`generate.py --house wigton|madrone`, `house.py`, `resolve.py`, tests in `scripts/ura_v9/tests/`) |
| Live config backups (Wigton core.config_entries) | `.claude/scratch/wigton.core.config_entries.bak-20261219-zones`, `...bak-20261219-prestage1` |
| NM digest bug card | NM-DIGEST-TIME-HHMMSS-1 (overnight 12-20 pass already built it to review, commit 44f69903c) |

## Access to Wigton
- REST: `ssh wigton 'T=$(cat /run/s6/container_environment/SUPERVISOR_TOKEN); curl -s -H "Authorization: Bearer $T" http://supervisor/core/api/...'`. Never print the token.
- Websocket: `ssh -N -L 18123:supervisor:80 wigton`, then `ws://127.0.0.1:18123/core/websocket`; generator uses `URA_V9_HA_URL=http://127.0.0.1:18123/core`.
- Options flows over REST: `/tmp/wflow.py` on Wigton (recreate with `ssh wigton "cat > /tmp/wflow.py" < local.py` if a reboot cleared it; scp fails).
- Recorder: `/config/home-assistant_v2.db?mode=ro`. The ssh user cannot read `/config/.storage/auth`.
- Entry ids: Home `01M1XYWYYCC2W63V5Q0B0Q1QDG`, ZM `01M1XYWYYD8Q2KQ72QW3FRR9FX`, CM `01M1XYWZAJZ4R0S0B07TFB31XD`.
- This Mac's Chrome cannot load http://192.168.17.243:8123 (no screenshots possible from here).

## Live state at Wigton (as of 12-19 evening, re-verified after operator reboot 23:02 UTC)
- Stage 0 done: anti-interference ON on 4 radars; Master Bath range 2.5 m, motion 4; ZM zones fixed (Kitchen only in Entertainment, Gym in Back hallway).
- Stage 1 done: all 22 URA entries enabled; all 16 rooms' auto_switches moved to manual_switches (off-only); **all 38 `switch.*_automation` / `*_ai_automation` OFF**. Zero actuations, zero URA errors after reboot.
- person.oji created; NM enabled (companion at HIGH), digest to person.oji daily 08:00 via `notify.mobile_app_phalanxiphone15promax`.
- person.omonele trackers = omonele_android + master_closet_omonele only (operator iPhone tracker removed).
- Dashboard `/ura-wigton-v9` saved, NOT default (views 33, entities 639).
- Nothing deployed or restarted by me.

## ON HOLD (operator 12-20 ~04:00 CST: "Hold off and update the handoff")
Do NOT do the Wigton reload (Presence/Safety enable, camera config), do NOT save any dashboard to Wigton, and do not
make the new Home the default, until the operator says go in a new session. The 12-21 radar check is read-only and
may still be run and reported. If the home-port build branch exists, review it but leave it unmerged and unsaved.

## Update 03:45 CST 12-20 (after the first handoff)
- **Finding, my miss:** Presence, Safety and Security were never enabled at Wigton (CM options False before and
  after Stage 1; the plan said ON). House state reads `away` with 3 people home. Outside count is 0 because the Home
  (integration) entry has no `perimeter_cameras` / `egress_cameras` (camera_census.py:2430-2431); the 9 Protect cameras
  are not configured in URA. Details on card WIGTON-URA-REENABLE-1 field `operator_2026_12_20_presence`.
- **Proposed to the operator, awaiting yes + time (~09:00 CST):** one parent-entry reload doing (1) CM add Presence +
  Safety, (2) Home entry: egress = front doorbell, perimeter = other 8 (ask whether back_gym watches a door). Security
  stays OFF until the household answers Q18 (perimeter alerts would page). Each save reloads the integration entry
  (config_flow.py `_cm_save_and_reload`), so not while the house sleeps.
- **Build in flight (may be killed by the restart):** V9-WIGTON-HOME-FULL-1, a general-purpose agent in a worktree
  under `.claude/worktrees/` porting Madrone's full Home to Wigton (house-adaptive tiles, unique_id resolution,
  Madrone hashes unchanged, fixture regenerated via make_fixture.py, no live save). If it died: check
  `git worktree list` / `git branch` for its branch and commits; otherwise re-dispatch from the card. After it lands:
  one adversarial review, then `generate.py --house wigton --save` (still non-default) and tell the operator.
- The three leftover files (Madrone snapshot, scratch wigton_raw/, wigton_full.json) were deleted with the
  operator's permission. The old worktree `agent-a2dbfe2aeb209f064` still holds uncommitted live-built out/wigton files.

## In flight / waiting
**Operator:**
1. Enable login for person Oji at Wigton and re-log the companion app as Oji (root cause of the iPhone tracker re-attaching to Omonele: the app is logged in as Omonele). Then I re-point NM's companion service if its name changes and remove any leftover iPhone tracker from Omonele.
2. Look at `/ura-wigton-v9` on a tablet + phone, send screenshots; I make it default only after that.
3. Delete (my deletes were permission-denied): worktree `.claude/worktrees/agent-a2dbfe2aeb209f064` (or at least its `scripts/ura_v9/out/snapshots/ha_inputs_20261219_161839.json`, a Madrone live snapshot incl. user list), and the scratchpad `wigton_raw/` + `wigton_full.json` (session scratchpad; may already be gone after restart).

**Household:** switch walk (17 Shelly 2PM units have no names/areas; match presses from the recorder, 34 input binary_sensors recorded) and questionnaire answers (zone temp ranges Q13-16).

**Me, 12-21 (card due 18:00):**
- Grandma radar: retune only if still > 4 re-triggers/day with the filter back on (operator: "Do these now even if Grandma doesn't pass. We take it in stride").
- Master Bath: confirm flapping stopped; lights stay manual until it does.

**Stage 2 (after household answers):** rooms on one at a time with off-only lights (Master Bath excluded); Group A relays (hallways, laundry, closets, baths) to on/off when dark after the switch walk, first verify dark-only gating works on switch entities; climate once ranges are in (operator: "we will actuate but we will find the customers preferences").

## Uncommitted changes
- Main checkout: only `.vibememo/counseling.jsonl` (other sessions' append; left alone) and many untracked `.claude/scratch` files (not mine to commit; include personal config backups, do not commit).
- Worktree `agent-a2dbfe2aeb209f064` (branch `v9-house-from-ura-settings`, already merged as 80949741a): modified `out/wigton/entity_map.json`, `out/wigton/ura_v9.json`, untracked `.last_saved_hash`. These are live-built outputs; **do not commit**. Discard with `git checkout -- scripts/ura_v9/out/wigton/` or delete the worktree.

## Gotchas
- NM digest time must be saved as `"08:00"`; `"08:00:00"` breaks the parse (notification_manager.py ~6257/6278) until NM-DIGEST-TIME-HHMMSS-1 ships.
- Wigton uses HA's native Marketplace, not HACS ws commands (`marketplace/repositories/list`, `marketplace/repository/install`).
- Room AutomationSwitch defaults ON and restores only on/off last_state; enabling entries before the switches are off actuates. Cover automation entities are registry-disabled by default.
- The anti-interference entities existed since 10-05; the units were just silent in the recorder until 12-16 (do not repeat my earlier "fresh entities" claim).
- v9 tests: `MADRONE_V9_SHA` must stay `f42e5131...`; `MADRONE_MAP_SHA` was legitimately changed (provenance strings only). Fixtures must stay scrubbed (`make_fixture.py` scrub_where); a test guards e-mail/coords.
- Still Madrone-only in v9: Energy, Security, Quick-actions pages and HVAC-on climate page. Turning those coordinators on at Wigton makes the build stop with missing entities (by design) until reworked.
- Standing rules: no HA restart/deploy without the operator; none while the house sleeps; no Bermuda diagnostics on live HA; registry, never name guessing; no personal data or coordinates in pushed files; no Claude co-author trailer (memory rule).

## Other due items on the board (not Wigton)
- V9-ENERGY-CONTROLS-HEADER-AND-EXPORT-1: overdue since 12-19 13:00 (attended Master wall-panel push).
- MASTER-BEDROOM-NIGHT-LIGHT-BED-DRIVEN-1: due 12-20 09:00.
