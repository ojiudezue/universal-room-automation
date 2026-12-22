"""EC-SWITCH-RESTORE-ON-RELOAD-1 option B: rebind CM entities after a parent reload.

A parent (integration) entry reload builds NEW domain coordinators while the
Coordinator Manager (CM) entry's switch/number/select/time entities stay alive.
Each entity pushed its value onto the OLD coordinator when it was added; nothing
pushes it onto the new one, which runs its constructor default.

Fix (PLANNING_cm_entity_restore_on_parent_reload.md §5): the parent unload sets
a flag whenever a CM entry exists; the end of the next parent setup pops it and,
when coordinators actually started, schedules ONE reload of the CM entry. Every
CM entity is then re-added and re-applies its value through its own existing
restore path, onto the new coordinators.

HA core facts this relies on (homeassistant 2026.2.3 in the repo venv,
``homeassistant/config_entries.py``):
- ``ConfigEntries.async_reload`` holds ``entry.setup_lock`` across unload and
  setup (:2314-2320), so two reloads of the CM entry serialize. A rebind queued
  while a CM reload is in flight runs after it, against the coordinators that
  exist then. So the hook never skips because a CM reload is in flight.
- After ``async_setup_entry`` returns, ``ConfigEntry.async_setup`` does not
  yield before setting LOADED (:870-885). The rebind task is created with
  ``eager_start=False``, so it starts only after the parent is LOADED.
- HA's restore cache saves ``hass.states`` at entity removal
  (``helpers/restore_state.py:251-266``). Between the parent unload and the
  rebind, polls (``should_poll`` defaults True, ``helpers/entity.py:552``) and
  coordinator signals write ``unavailable`` or the NEW coordinators' defaults.
  So the parent unload SNAPSHOTS every CM entity's state, and the CM unload
  re-asserts it right before its platforms unload (no await in between), so
  removal saves the operator value whatever wrote in the window.
- On HA stop, ``_async_shutdown`` (:2176-2180) calls ``entry.async_shutdown()``
  and never ``async_unload_entry``, so a stop never sets the flag. The setup
  end still refuses to schedule while ``hass.is_stopping``.
"""
from __future__ import annotations

import logging
import time
from typing import Any

from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Event, HassJob, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later

from .const import CONF_ENTRY_TYPE, DOMAIN, ENTRY_TYPE_COORDINATOR_MANAGER

_LOGGER = logging.getLogger(__name__)

# Rung 1 (module constant, change needs review). False = behaviour before this
# fix exactly: no flag, no snapshot, no CM reload.
CM_REBIND_ON_PARENT_RELOAD_ENABLED: bool = True

# Rung 1. Trip-wire bound only, drives no behaviour: seconds after scheduling
# by which the CM rebind must have completed, else a miss is counted and NM
# is told.
CM_REBIND_DEADLINE_S: float = 30.0

CM_REBIND_PENDING_KEY = "cm_rebind_pending"
CM_REBIND_STATS_KEY = "cm_rebind_stats"
CM_REBIND_SNAPSHOT_KEY = "cm_rebind_snapshot"
_DEADLINE_UNSUB_KEY = "_cm_rebind_deadline_unsub"
_TOUCH_UNSUB_KEY = "_cm_rebind_touch_unsub"
_SKIP_STATES = ("unavailable", "unknown")


def _cm_entry(hass: HomeAssistant) -> Any | None:
    for ce in hass.config_entries.async_entries(DOMAIN):
        if ce.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_COORDINATOR_MANAGER:
            return ce
    return None


def cm_rebind_stats(hass: HomeAssistant) -> dict[str, Any]:
    """Counters in ``hass.data`` so a CM reload never resets what it counts.

    They reset only on an HA restart (``hass.data`` is rebuilt).
    parent_setups_after_unload == rebinds_scheduled + every skip counter.
    """
    data = hass.data.setdefault(DOMAIN, {})
    stats = data.get(CM_REBIND_STATS_KEY)
    if stats is None:
        stats = {
            "parent_setups_after_unload": 0,
            "rebinds_scheduled": 0,
            "rebinds_completed": 0,
            "last_completed_seq": 0,
            "rebinds_skipped_no_coordinators": 0,
            "rebinds_skipped_cm_unavailable": 0,
            "rebinds_skipped_stopping": 0,
            "rebinds_skipped_disabled": 0,
            "rebind_misses": 0,
            "snapshot_entities": 0,
            "snapshot_reasserted": 0,
            "last_parent_setup_after_unload_ts": None,
            "last_rebind_scheduled_ts": None,
            "last_rebind_completed_ts": None,
            "last_rebind_miss_ts": None,
        }
        data[CM_REBIND_STATS_KEY] = stats
    return stats


@callback
def _drop_snapshot(hass: HomeAssistant) -> None:
    data = hass.data.get(DOMAIN)
    if data is None:
        return
    data.pop(CM_REBIND_SNAPSHOT_KEY, None)
    unsub = data.pop(_TOUCH_UNSUB_KEY, None)
    if unsub is not None:
        unsub()


@callback
def _take_snapshot(hass: HomeAssistant, cm_entry_id: str) -> None:
    """Snapshot every CM entity's shown state, BEFORE anything goes unavailable.

    Kept if one already exists: a second parent unload inside the window sees
    states the window may already have polluted.
    """
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415

    data = hass.data.setdefault(DOMAIN, {})
    if CM_REBIND_SNAPSHOT_KEY in data:
        return
    snap: dict[str, tuple[str, dict]] = {}
    for ent in er.async_entries_for_config_entry(er.async_get(hass), cm_entry_id):
        st = hass.states.get(ent.entity_id)
        if st is None or st.state in _SKIP_STATES:
            continue
        snap[ent.entity_id] = (st.state, dict(st.attributes))
    data[CM_REBIND_SNAPSHOT_KEY] = snap
    cm_rebind_stats(hass)["snapshot_entities"] = len(snap)

    @callback
    def _operator_touch(event: Event) -> None:
        # An operator service call on a CM entity inside the window is a new
        # operator value: never re-assert the old snapshot over it.
        ids = (event.data.get("service_data") or {}).get("entity_id")
        if isinstance(ids, str):
            ids = [ids]
        for eid in ids or ():
            snap.pop(eid, None)

    data[_TOUCH_UNSUB_KEY] = hass.bus.async_listen(EVENT_CALL_SERVICE, _operator_touch)


@callback
def reassert_cm_snapshot(hass: HomeAssistant) -> int:
    """CM unload start: write the snapshot back so removal saves it.

    Not while a parent reload is still pending (a CM reload racing ahead of
    the parent setup); the rebind that follows consumes it. Returns the count.
    """
    data = hass.data.get(DOMAIN)
    if data is None or data.get(CM_REBIND_PENDING_KEY):
        return 0
    snap = data.get(CM_REBIND_SNAPSHOT_KEY)
    if snap is None:
        return 0
    for eid, (state, attrs) in snap.items():
        hass.states.async_set(eid, state, attrs)
    n = len(snap)
    _drop_snapshot(hass)
    cm_rebind_stats(hass)["snapshot_reasserted"] += n
    return n


@callback
def mark_cm_rebind_pending(hass: HomeAssistant) -> None:
    """Parent unload: remember that the CM entities must rebind.

    Set whenever a CM entry exists and is not disabled, whatever its state
    (loaded, mid-setup, mid-reload). LOADED is deliberately not tested.
    With the kill switch off nothing is set (pre-fix behaviour exactly).
    """
    if not CM_REBIND_ON_PARENT_RELOAD_ENABLED:
        return
    cm = _cm_entry(hass)
    if cm is None or cm.disabled_by is not None:
        return
    hass.data.setdefault(DOMAIN, {})[CM_REBIND_PENDING_KEY] = True
    _take_snapshot(hass, cm.entry_id)


@callback
def maybe_schedule_cm_rebind(hass: HomeAssistant, *, coordinators_started: bool) -> bool:
    """Parent setup end: pop the flag and schedule the CM reload if due.

    Returns True when a rebind was scheduled. A cold boot has no flag, so it
    never schedules. ``coordinators_started`` is True only when
    ``coordinator_manager.async_start()`` returned in this setup. (The plan's
    gate read ``hass.data["coordinator_manager"]``, but that key is assigned
    BEFORE ``async_start()``, so it stays set when start raises.)
    """
    data = hass.data.setdefault(DOMAIN, {})
    if not data.pop(CM_REBIND_PENDING_KEY, False):
        return False
    if not _schedule_after_pop(hass, coordinators_started):
        # No rebind will remove the entities: the snapshot must not be
        # re-asserted by some later, unrelated CM unload.
        _drop_snapshot(hass)
        return False
    return True


@callback
def _schedule_after_pop(hass: HomeAssistant, coordinators_started: bool) -> bool:
    stats = cm_rebind_stats(hass)
    stats["parent_setups_after_unload"] += 1
    stats["last_parent_setup_after_unload_ts"] = time.time()

    if not coordinators_started:
        stats["rebinds_skipped_no_coordinators"] += 1
        _LOGGER.info("cm rebind skipped: no coordinators")
        return False
    cm = _cm_entry(hass)
    if cm is None or cm.disabled_by is not None:
        stats["rebinds_skipped_cm_unavailable"] += 1
        _LOGGER.info("cm rebind skipped: no enabled Coordinator Manager entry")
        return False
    if hass.is_stopping:
        stats["rebinds_skipped_stopping"] += 1
        _LOGGER.info("cm rebind skipped: Home Assistant is stopping")
        return False
    if not CM_REBIND_ON_PARENT_RELOAD_ENABLED:
        stats["rebinds_skipped_disabled"] += 1
        return False

    stats["rebinds_scheduled"] += 1
    seq = stats["rebinds_scheduled"]
    stats["last_rebind_scheduled_ts"] = time.time()
    # Untracked on purpose (same rationale as _schedule_parent_reload): the
    # CM reload must outlive this parent setup. eager_start=False: start only
    # after the parent entry is LOADED.
    hass.async_create_task(  # noqa: untracked-ok — CM rebind must outlive the parent setup that schedules it
        _async_run_rebind(hass, cm.entry_id, seq),
        name="ura_cm_rebind_after_parent_reload",
        eager_start=False,
    )
    _arm_deadline(hass, seq)
    _LOGGER.info("cm rebind scheduled (CM entry %s, seq %s)", cm.entry_id, seq)
    return True


async def _async_run_rebind(hass: HomeAssistant, cm_entry_id: str, seq: int) -> None:
    try:
        ok = await hass.config_entries.async_reload(cm_entry_id)
    except Exception:  # noqa: BLE001 — a failed rebind is counted by the trip-wire
        _LOGGER.warning("cm rebind: CM entry reload raised", exc_info=True)
        return
    if ok:
        stats = cm_rebind_stats(hass)
        stats["rebinds_completed"] += 1
        stats["last_completed_seq"] = max(stats["last_completed_seq"], seq)
        stats["last_rebind_completed_ts"] = time.time()
    else:
        _LOGGER.warning("cm rebind: CM entry reload returned False")


@callback
def _arm_deadline(hass: HomeAssistant, seq: int) -> None:
    data = hass.data.setdefault(DOMAIN, {})
    old = data.pop(_DEADLINE_UNSUB_KEY, None)
    if old is not None:
        old()

    @callback
    def _check(_now: Any) -> None:
        data.pop(_DEADLINE_UNSUB_KEY, None)
        if hass.is_stopping:
            return
        stats = cm_rebind_stats(hass)
        # Keyed to THIS schedule's sequence number: an earlier rebind
        # completing late cannot satisfy it.
        if stats["last_completed_seq"] >= seq:
            return
        stats["rebind_misses"] += 1
        stats["last_rebind_miss_ts"] = time.time()
        _LOGGER.warning(
            "cm rebind trip-wire: no completed CM rebind within %ss of the "
            "parent reload; CM switches/numbers may be running coordinator "
            "defaults", CM_REBIND_DEADLINE_S,
        )
        _notify_miss(hass)

    data[_DEADLINE_UNSUB_KEY] = async_call_later(
        hass, CM_REBIND_DEADLINE_S, HassJob(_check, cancel_on_shutdown=True),
    )


@callback
def _notify_miss(hass: HomeAssistant) -> None:
    nm = hass.data.get(DOMAIN, {}).get("notification_manager")
    if nm is None:
        return
    try:
        from .domain_coordinators.base import Severity  # noqa: PLC0415

        hass.async_create_task(  # noqa: untracked-ok — one-shot trip-wire notification
            nm.async_notify(
                coordinator_id="coordinator_manager",
                severity=Severity.MEDIUM,
                title="URA settings may not have re-applied",
                message=(
                    "After an integration reload the Coordinator Manager did not "
                    f"reload within {int(CM_REBIND_DEADLINE_S)} s, so its switches "
                    "and numbers may be running defaults. Reload the Coordinator "
                    "Manager entry."
                ),
                hazard_type="cm_rebind_missed",
            ),
        )
    except Exception:  # noqa: BLE001
        _LOGGER.debug("cm rebind trip-wire notify failed", exc_info=True)
