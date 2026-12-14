# Review B: CAMERA-STREAM-RECOVERY-LOW-MISSING-1 (camera S2 hold-page latch persistence)

Framing B (async / lifecycle / restart / Store cadence / cross-coordinator). Commit b8290d8c3, base develop (merge-base 4f787f889, verified).
Tests: `test_camera_hold_page_persist.py` + `test_camera_stream_health.py`: 56 passed.

## Findings

| # | Sev | Class | Site | Finding |
|---|---|---|---|---|
| B-M1 | MEDIUM | Stale global state / orphaned persisted latch | camera_stream_health.py HoldPagedStore keyed by `room_name` (coordinator.py:751); seed in `async_ensure_loaded`; prune only in `_prune_unwatched_restored` (runs only for an existing room tracker) | Room deleted or renamed while its S2 page is unrecovered: its store entry is never pruned or removed. Every boot re-seeds `_STUCK_SIGNAL_NOTIFIED` for that page key. Next outage of that camera: `fire_stuck_signal_ex` returns ALREADY_SENT, so no HIGH; the other room latches (send_page_and_mark accepts ALREADY_SENT) and later sends a LOW with no HIGH. The orphan persists, so this repeats after each restart. Fix: prune store rooms with no live room entry (e.g. at first tick, after setup settles) or key by entry_id. |
| B-M2 | MEDIUM (ordering, conditional) | Boot-ordering race, cross-coordinator | Seed in room first refresh (coordinator.py:2001-2004) vs the twin owner's one-shot adoption sweep (camera_twin_health.py:791-798), owner set up in the CM entry (__init__.py:5463) | Seeds are created when the first ROOM refreshes. If the owner's first map-ready tick runs its adoption sweep before any room loaded the store, the sweep does not see the seeded S2 key. If the device is owner-mapped (room policy SUPPRESS at coordinator.py:3382) and the camera came back across the restart, the room drops its latch and skips the LOW; the owner has no episode, so no LOW is sent, and the notified key stays seeded. On the next outage, `_start_episode` treats it as an already-sent HIGH (camera_twin_health.py:763-766), so the HIGH is muted. Before this commit the LOW was lost and the HIGH was not muted. Whether the owner can tick before the rooms depends on setup ordering, which I did not prove. Fix: set the owner's `_adoption_sweep_due` when the store finishes loading, or load the store in CM setup before `async_setup_camera_twin_health`. |
| B-L1 | LOW | Write durability | `_schedule_save` (async_delay_save 1 s) | A recovery's remove() is buffered for 1 s. HA flushes delayed saves at FINAL_WRITE, so this is safe on a clean shutdown. A hard crash inside that 1 s re-seeds a latch that has already recovered, and the next live reading sends a duplicate LOW. Accepted (window is tiny). |
| B-L2 | LOW | Fail-open overwrite | `async_ensure_loaded` sets `_loaded=True` before load; an unreadable file starts empty | The next set()/remove() overwrites the corrupt file with RAM state. This is intended fail-open behaviour; noted only. |

## Cleared (holds because)

- **Concurrent async_load from about 40 rooms:** a single shared object in `hass.data[DOMAIN]`. The lazy `asyncio.Lock` creation has no await between the check and the assignment, so it is atomic on the loop. `_loaded` is checked under the lock, so there is one load and one seed.
- **Room reload / options change / integration reload:** nothing pops `hass.data[DOMAIN]` (grep), so the same store object and the same module set survive. remove() updates `_rooms` synchronously at recovery, so a re-attach never re-seeds a latch that has already recovered. The notified set is seeded only on the first load per process. No duplicate LOW.
- **Loaded before first tick:** the attach is awaited before `super().async_config_entry_first_refresh()` (coordinator.py:2004). A failure falls back to RAM-only (the old behaviour).
- **Write amplification:** set() short-circuits on an identical value. remove() is a no-op when the key is absent. Writes happen only on mark_paged, recovery and prune, never per tick, and the 1 s delay coalesces multi-room ticks.
- **Daily latch:** the seed touches only `_STUCK_SIGNAL_NOTIFIED`. `fire_stuck_signal_ex` returns ALREADY_SENT on the notified set whatever the date (_stuck_signal_nm.py:363-373). `_LATCHES` age-pruning cannot release a seeded key.
- **Restored latch during the grace window:** a restored latch recovers only on a LIVE `key_state` reading, not on "not dead yet". This is correct because the restart re-stamps `_unavail_since`.
- **pop_adopted_group_s1 (S1 path):** untouched by this commit. Only the S2 kind is persisted.

## Verdict

**SHIP-with-follow-up.** Neither MEDIUM is a regression on the common path. Both need a specific lifecycle event (room delete/rename mid-outage, or owner-first boot ordering with an owner-mapped camera). Both mute one future HIGH rather than lose data. Recommended fix-up before deploy if cheap: prune orphan rooms from the store, and re-arm the owner adoption sweep after the store loads.

| Sev | Found | Fixed |
|---|---|---|
| MEDIUM | 2 | 0 (reviewer does not fix) |
| LOW | 2 | 0 |
