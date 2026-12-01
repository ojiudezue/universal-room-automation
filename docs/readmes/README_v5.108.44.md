# v5.108.44: fan-check knobs without CM reload, storm-floor narration, music following skips AirPlay, NM ignores Kuma echoes

Released 2026-11-30. PATCH bump. Cards: PRESENCE-FAN-RECHECK-RELOAD-SUPPRESS-1, EC-PREONSET-REASON-NARRATION-1, MF-MA-PATH-NON-MA-SOURCE-1, NM-INBOUND-IGNORE-AGENT-PREFIX-1 (Kuma residual).

Each fix was built and Tier-1 reviewed (SHIP) in the 11-25/11-26 overnight passes; the 11-30 overnight merge check found the combo clean on develop. Re-verified 11-30 that none was already on develop (develop..branch non-empty, no matching commits on develop).

## PRESENCE-FAN-RECHECK-RELOAD-SUPPRESS-1

## What changed

Changing a fan-check timing on the Presence options screen no longer reloads the Coordinator Manager. Before this, saving any of the eight timings (wait before a check, fan stop time, listening time, time between checks, checks per hour, keep HVAC off the fan, radar-only readings needed, longer wait for slow radars) restarted the Coordinator Manager and every house coordinator under it. Restarting that entry is a known watchdog risk in this house.

The fan-check state machine already reads these eight values fresh from the saved options every time it uses them (`FanRecheckManager._timing_config`). So the reload did nothing useful: a saved value takes effect at the next fan check with or without one.

The per-room "Check without Bluetooth" option is not in this set. It lives on each room's own settings, not on the Coordinator Manager.

## Tests

`quality/tests/test_fan_recheck_reload_suppress.py`: for each of the eight keys, a save goes through the real options listener, no reload is scheduled, the saved snapshot moves forward, and `_timing_config` returns the new value. A key outside the set still causes a reload.

## Live acceptance

- Open Presence options, change one fan-check timing (for example "Time between checks"), save.
- Log shows `CM options changed ... in-place apply, suppressing reload` with that key, and no `Setting up` / `Unloading` line for the Coordinator Manager entry.
- The next fan check uses the new value (e.g. a changed "Time between checks" sets the length of the next cooldown).

## EC-PREONSET-REASON-NARRATION-1 (narration only)

When a storm floor (pre-onset or partial-hold) raises the off-peak target above the solar-class drain target, the battery strategy reason now names both values: `Off-peak hold — SOC 21.0% <= storm floor 50% (drain target 10%, excellent; floor holds reserve)`. The old text read `<= target 50% (target excellent)`. The `+ pre-onset floor N` suffix is no longer added when the off-peak leg already names the floor. Without a floor, or with a floor at or below the drain target, the text is byte-identical to before. Decision values do not change.

**Acceptance (live):** under the next pre-onset floor at off-peak, `sensor.ura_energy_coordinator_battery_strategy` reason reads `... storm floor <F>% (drain target <D>%, <class>; floor holds reserve)` with no `+ pre-onset floor` suffix, and reserve_level equals F.

## Music following no longer tries to move AirPlay (MF-MA-PATH-NON-MA-SOURCE-1)

**What changed.** When someone plays music to a WiiM speaker over AirPlay and walks to another room, music following now skips the move with the named outcome `source_not_transferable` (reason `input=AirPlay`, or `content=wiimu_airplay`). It does this before touching any speaker: no volume duck, no Music Assistant call, no play_media.

**Why.** AirPlay is pushed from the phone. Music Assistant has no queue for it, so every Music Assistant transfer failed (`ma:HomeAssistantError`, MA log "Resume queue requested but queue ... is empty"). From 11-21 to 11-24 there were 30 failed/ma decisions and no successes. At those failures the source speaker read `source: "AirPlay"` and its Music Assistant twin read `app_id: airplay`, `media_content_id: wiimu_airplay`, `active_queue: null`. No server-side path can move a phone's AirPlay stream.

**How.** `"airplay"` was added to `MF_NON_TRANSFERABLE_SOURCES` and `"wiimu_airplay"` to `MF_NON_TRANSFERABLE_CONTENT_PREFIXES` in `const.py`. These feed the existing pre-move gate (`_non_transferable`), which already skips TV and line-in. The check reads the speaker's attributes only, never entity names. Real Music Assistant queues still move over the MA path.

**Not done.** Moving AirPlay by joining WiiM speakers (linkplay join) is left out. It needs an attended live test first.

**Live acceptance (after deploy).**
- An AirPlay walk writes a `music_follow_decision` row with outcome `source_not_transferable` and reason `input=AirPlay`.
- The count of `failed` / path `ma` / `ma:HomeAssistantError` rows stops growing (30 as of 11-24).
- A walk with a real Music Assistant queue still produces path `ma`.

## NM ignores Uptime Kuma echoes (NM-INBOUND-IGNORE-AGENT-PREFIX-1 residual)

Uptime Kuma monitor alerts sent over BlueBubbles ("🏠 Kuma: ...") echoed back as inbound iMessage and each drew an
"Unknown command" auto-reply (notification_inbound rows 209941-209945 on 11-30). `"🏠 Kuma"` added to
`NM_INBOUND_IGNORE_PREFIXES`; test mutation-red.

## Review

Fixes: Tier 1 each (one review, SHIP). Full-suite name-diff on the merged develop before deploy.

## Validated 2026-11-30 (restart ~15:05 CST, house empty)

| Criterion | Result | Evidence |
|---|---|---|
| New code installed and loaded | PASS | `/config/custom_components/universal_room_automation/manifest.json` v5.108.44; `"🏠 Kuma"` present in installed `notification_manager.py`; restart after install. Marketplace `update.*` entity still reads v5.108.43 (install helper died on a non-JSON frame; bookkeeping only) |
| URA loads cleanly | PASS | NM channel status `ok`; safety diagnostics 94 sensors / 81 available; no URA error lines after restart |
| Fan knob saves without CM reload | in-suite | needs an operator timing save; `test_fan_recheck_reload_suppress.py` |
| Storm-floor narration | in-suite | needs a pre-onset floor at off-peak |
| AirPlay walk skipped | in-suite | needs an AirPlay walk; disposition via `--revisit` |
| Kuma echoes ignored | in-suite | 17 tests, mutation-red; next Kuma alert should show `by_command.agent_prefix` |

Seen live, not part of this release: NM's own perimeter CRITICAL text echoed back at 20:49Z and 20:54Z and was answered "Unknown command"
(the echo rail matches only exact text and the BlueBubbles echo differs). Carded as a residual.
