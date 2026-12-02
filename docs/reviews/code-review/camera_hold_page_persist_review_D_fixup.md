# Review D (fix-up a1f40c876): camera hold-page persist, CAMERA-STREAM-RECOVERY-LOW-MISSING-1

Framing D: adversarial invariant plus runtime cost. Diff base b8290d8c3..a1f40c876, with pre-existing code re-enumerated.
Scoped suite (`-k "camera or stuck_signal or twin"`): 984 passed, 1 skipped.

**Invariant:** a persisted latch can delay or drop a LOW, but can never suppress a HIGH page for a fresh outage.

## Findings

### D-HIGH-1: a restart wipes `_hold_low_pending`, so the fresh outage after it is treated as the old one and its HIGH is muted (bug class: state not persisted with its latch; introduced by the fix-up)
- `camera_stream_health.py:427` adds the pending mark in RAM only, but `:428` `_persist_hold(key, val)` writes the latch to the store.
- After a restart, `attach_hold_store` (`:363-365`) reloads that latch as *restored*. A restored latch on a dead camera stays latched (`:798-806`, "wait for a LIVE reading"; `:789-793`, "dead past the grace = ordinary"). The HIGH candidate loop then skips it (`:763`, `if key in self._hold_paged: continue`).
- Repro: camera X outage. HIGH sent, latch persisted. At 23:00 X streams again. It is quiet hours and the LOW is a sub-HIGH alert with all recipients set to immediate, so NM `async_notify` returns False (`notification_manager.py` quiet-hours early-return). The latch is re-latched and persisted each tick, with pending set. HA restarts (deploy, crash, or restart storm). At 02:00 X dies again, past the grace and past the hold cap. **No HIGH is sent.** The latch survives until X comes back live.
- Before the fix-up this was not reachable: the LOW was discard-first and the latch was removed from the store at recovery.
- Fix (choose one):
  - (a) persist the pending bit with the entry, and at load drop pending entries unseeded (losing the LOW is allowed); or
  - (b) keep the latch in place during a retry instead of popping and re-persisting it, and persist pending.
- Needs a test: pending + simulated restart + dead past the grace → HIGH candidate emitted.

### D-MED-1: a declined LOW costs one Store file write per tick per room (runtime cost)
- The room tick runs about every 30 s (`coordinator.py:723`, 30 s + jitter).
- On each retry tick, `_evaluate_hold_pages` pops the latch and calls `_persist_hold(None)` → `store.remove` → `async_delay_save` (`:180-187`). The send is declined, then `finish_hold_recovery` calls `store.set` → `async_delay_save` (`:173-178`).
- The 1.0 s delay (`:85`) coalesces those two into roughly **1 atomic `.storage` JSON rewrite per room-tick**, with identical content each time. A 9 h quiet window is 1,080 ticks, so about 1,080 writes per affected room per night. With 3 cameras across N rooms, ticks are staggered by jitter, so it is about N × 1,080 writes. One latch dict per room shares the one file.
- **No DB rows:** the quiet-hours path returns before any `notification_log` write. The panel channel is not involved, because `stuck_signal` is not in `NM_PANEL_COORDINATORS` (`const.py:4852`).
- **No warnings:** quiet-hours and kill-switch suppressions log at debug only. The success-path INFO line is skipped.
- Other per-tick costs are one `async_create_task` and one NM `_refresh_config`.
- This is not a DB write flood. It is avoidable flash and disk churn on a Samba-visible `/config`.
- Fix: the same change as D-HIGH-1 (b) removes it. Alternatively, skip the remove/set pair when the value round-trips unchanged, or retry only on a NM state change or a backoff.
- Severity is MEDIUM, not HIGH, because there are no DB rows or log volume.

## Cleared (holds because…)
- **NM not ready, or kill switch off:** `fire_stuck_signal_recovered` returns before the discard (`_stuck_signal_nm.py:422-423`). `finish_hold_recovery` re-latches only while the notified entry is still set (`:420`). Delays the LOW only.
- **NM returns False, or raises:** re-adds the notified entry (`_stuck_signal_nm.py:444-456`). Within one run, a dead-past-grace on a pending key drops the latch and clears the notified entry (`camera_stream_health.py:777-788`), so the HIGH fires on the next tick.
- **Flap inside the grace while pending:** the key is not in `dead_keys`, so a "streams again" LOW is retried. If it is accepted, the notified entry is cleared and a later past-grace outage pages. If it is declined and the camera crosses the grace, the drop at `:777` applies. Wrong-moment LOW wording only (LOW).
- **Room delete or rename:** the store is keyed by `entry_id` (`coordinator.py:3324`), and orphans are dropped unseeded at load (`:132-140`).
  - Residual (pre-existing, not this diff): a room deleted mid-run leaves its in-RAM notified entry until restart. Same as before the cycle.
- **`_current_room_entry_ids` error:** returns None, which drops everything (loses the LOW only).
- **Twin owner SUPPRESS:** the room's `finish(…, True)` drops its latch. The owner adopts through `_any_latched` (same `NM_KIND_S2 == NM_KIND_HOLD_RELEASED`, `camera_twin_health.py:45`). The sweep is re-armed by map rebuild (`:377`), by sets-ready (`:497`), and by store seed (`camera_stream_health.py:149-160`). The owner's `_recover` uses discard-first, so a declined LOW clears the entry and cannot mute a HIGH.
- **Multi-room on one page key:** `finish` skips the re-latch once another room's send cleared the entry. `page_key_referenced` guards the prune clear.

## Invariant checklist
| Path | Verdict |
|---|---|
| boot, NM not ready | PASS |
| NM False, or quiet hours (within one run) | PASS |
| NM False + restart + fresh outage | **LEAK (D-HIGH-1)** |
| kill switch | PASS |
| room rename/delete | PASS (mid-run delete residual is pre-existing) |
| twin adoption | PASS |
| flap around the grace | PASS (LOW wording only) |

## Verdict: FIX-REQUIRED
Must fix: D-HIGH-1. Should fix in the same pass: D-MED-1, which shares the root cause (pop/re-persist on retry).
