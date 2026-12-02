# Review A (local correctness) — CAMERA-STREAM-RECOVERY-LOW-MISSING-1

Commit b8290d8c3 on fix/overnight-1202-camera-latch; base develop 4f787f889 (merge-base verified).
Tests: test_camera_hold_page_persist.py + test_camera_stream_health.py — 56 passed.

## Verdict: SHIP (no CRITICAL/HIGH)

## Cleared
- Key format: seed `(NM_KIND_HOLD_RELEASED, (page_key,))` (camera_stream_health.py HoldPagedStore.async_ensure_loaded) matches the send `key=(_cam,)` with `page_key=_cam` (coordinator.py _fire_camera_hold_pages) and the recovery `key=(_cam,)`. Saved room key = frozen pid from mark_paged; restored into `_hold_paged` under the same key.
- No foreign keys: seeding touches only NM_KIND_HOLD_RELEASED page keys from the parsed store; `_parse_hold_paged` rejects non-str/empty values. Seeding does not touch `_LATCHES`, so it cannot suppress any HIGH (fire_stuck_signal gates on `_LATCHES` only).
- Multi-room: one shared Store per run in hass.data, loaded once under asyncio.Lock; per-room dicts in one in-memory map; `async_delay_save` serializes the whole payload, so no inter-room clobber.
- Dead at boot: restored key is in `_hold_paged` so `_evaluate_hold_pages` skips it (no duplicate HIGH); while reading unavailable/unknown/None it waits (no false LOW); once seen dead past grace it reverts to ordinary recovery.
- Recovers: LIVE reading pops latch, persists removal, emits recovery; first room discards notified, other rooms' recovered calls no-op (one LOW).
- Prune: own entry removed before `page_key_referenced`, so a sibling room's latch keeps the notified entry; skipped on registry_error.
- Corrupt/missing/unreadable store loads empty.

## Findings
- MEDIUM (pre-existing, newly exercised at boot) — _stuck_signal_nm.py fire_stuck_signal_recovered (~:411-433): the notified latch is discarded BEFORE the kill-switch / NM-present check and the `async_notify` result is ignored. If the camera is already live on the first tick (recovered during downtime) and the NotificationManager is not yet in hass.data, or NM boot-settle collapses it (second stuck_signal LOW in the settle window, location=kind), the LOW is lost and the persisted entry is already removed. Bug class: suppression needs a discharge. Suggest: card it; not a regression of this commit.
- LOW — camera_stream_health.py tracker store keyed by `room_name` (coordinator.py:751 default "unknown"): duplicate/renamed rooms share or orphan entries; orphaned entries are never pruned and their page keys stay seeded in `_STUCK_SIGNAL_NOTIFIED` for the run (harmless: no HIGH suppression, only a stale notified entry). Prefer entry_id as the room key.
- LOW — with CAMERA_INPUT_STREAM_HEALTH_ENABLED off, a restored latch never resolves (dead never computed; it waits for LIVE, which does recover). Acceptable.
- LOW (test gap) — no test covers two rooms sharing one camera key (one prunes, other still references; single LOW across rooms).

| Sev | Found | Fixed |
|---|---|---|
| CRITICAL | 0 | - |
| HIGH | 0 | - |
| MEDIUM | 1 | no (pre-existing) |
| LOW | 3 | no |
