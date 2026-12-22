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


# Entities whose value the operator sets and that come back through HA's
# restore cache: only these are snapshotted and re-asserted. Sensors and
# binary_sensors are coordinator OUTPUTS; writing a stale value back over them
# would fire phantom state_changed events and stale recorder rows.
_SNAPSHOT_DOMAINS = frozenset({"switch", "number", "select", "time"})

# Rung 1. A snapshot older than this is never re-asserted: a parent reload
# plus its CM rebind takes seconds; anything older is from a reload that
# never completed and no longer reflects the operator.
CM_REBIND_SNAPSHOT_MAX_AGE_S: float = 600.0

_CLEANUPS_KEY = "_cm_rebind_snapshot_cleanups"


@callback
def _drop_snapshot(hass: HomeAssistant) -> None:
    data = hass.data.get(DOMAIN)
    if data is None:
        return
    data.pop(CM_REBIND_SNAPSHOT_KEY, None)
    for unsub in data.pop(_CLEANUPS_KEY, {}).values():
        try:
            unsub()
        except Exception:  # noqa: BLE001
            _LOGGER.debug("cm rebind: snapshot cleanup raised", exc_info=True)


@callback
def _drop_pending(hass: HomeAssistant) -> None:
    """Parent setup failed: no rebind will follow, drop flag + snapshot."""
    data = hass.data.get(DOMAIN)
    if data is not None:
        data.pop(CM_REBIND_PENDING_KEY, None)
    _drop_snapshot(hass)


def _restorable_entity(hass: HomeAssistant, domain: str, entity_id: str) -> bool:
    from homeassistant.helpers.restore_state import RestoreEntity  # noqa: PLC0415

    comp = hass.data.get(domain)
    get = getattr(comp, "get_entity", None)
    ent = get(entity_id) if get is not None else None
    return isinstance(ent, RestoreEntity)


@callback
def _take_snapshot(hass: HomeAssistant, cm_entry_id: str, parent_entry: Any | None) -> None:
    """Snapshot the operator-set, restorable CM entities BEFORE anything goes
    unavailable.

    Kept if one already exists: a second parent unload inside the window sees
    states the window may already have polluted. An entity that is currently
    unavailable/restored (e.g. mid CM setup) falls back to the restore cache.
    """
    from homeassistant.const import ATTR_RESTORED  # noqa: PLC0415
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
    from homeassistant.helpers import restore_state as rs  # noqa: PLC0415

    data = hass.data.setdefault(DOMAIN, {})
    if CM_REBIND_SNAPSHOT_KEY in data:
        return
    cache = rs.async_get(hass).last_states
    states: dict[str, tuple[str, dict]] = {}
    for ent in er.async_entries_for_config_entry(er.async_get(hass), cm_entry_id):
        if ent.domain not in _SNAPSHOT_DOMAINS:
            continue
        st = hass.states.get(ent.entity_id)
        live = st is not None and st.state not in _SKIP_STATES and not st.attributes.get(ATTR_RESTORED)
        if live:
            if not _restorable_entity(hass, ent.domain, ent.entity_id):
                continue
            states[ent.entity_id] = (st.state, dict(st.attributes))
            continue
        stored = cache.get(ent.entity_id)
        if stored is not None and stored.state.state not in _SKIP_STATES:
            states[ent.entity_id] = (stored.state.state, dict(stored.state.attributes))
    data[CM_REBIND_SNAPSHOT_KEY] = {"ts": time.monotonic(), "states": states}
    cm_rebind_stats(hass)["snapshot_entities"] = len(states)
    cleanups: dict[str, Any] = {}
    data[_CLEANUPS_KEY] = cleanups

    @callback
    def _operator_touch(event: Event) -> None:
        # An operator service call on a CM entity inside the window is a new
        # operator value: never re-assert the old snapshot over it. Targets by
        # entity/device/area/label are resolved by HA's own helper.
        from homeassistant.core import ServiceCall  # noqa: PLC0415
        from homeassistant.helpers.service import (  # noqa: PLC0415
            async_extract_referenced_entity_ids,
        )

        sdata = dict(event.data.get("service_data") or {})
        dom = event.data.get("domain")
        if sdata.get("entity_id") == "all":
            for eid in [e for e in states if e.split(".", 1)[0] == dom]:
                states.pop(eid, None)
            return
        try:
            sel = async_extract_referenced_entity_ids(
                hass, ServiceCall(hass, dom, event.data.get("service"), sdata),
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("cm rebind: could not resolve service target", exc_info=True)
            return
        for eid in sel.referenced | sel.indirectly_referenced:
            states.pop(eid, None)

    cleanups["touch"] = hass.bus.async_listen(EVENT_CALL_SERVICE, _operator_touch)

    async def _at_stop(_event: Event) -> None:
        # HA stop inside the window: restore_state's own stop listener was
        # registered first and dumps synchronously before this runs, so
        # re-assert and dump AGAIN (HA waits for stop-listener tasks).
        cleanups.pop("stop", None)
        if _reassert(hass, ignore_pending=True):
            await rs.async_get(hass).async_dump_states()

    from homeassistant.const import EVENT_HOMEASSISTANT_STOP  # noqa: PLC0415

    cleanups["stop"] = hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _at_stop)

    if parent_entry is not None and hasattr(parent_entry, "async_on_state_change"):
        from homeassistant.config_entries import ConfigEntryState  # noqa: PLC0415

        @callback
        def _parent_state() -> None:
            # Parent setup raised -> SETUP_ERROR: no setup end will consume
            # the flag, so drop flag, snapshot and listeners. (Plays the role
            # of a try/finally around the 2600-line setup branch.)
            if parent_entry.state is ConfigEntryState.SETUP_ERROR:
                _drop_pending(hass)
            elif parent_entry.state is ConfigEntryState.LOADED:
                hass.loop.call_soon(_unsub_state)

        remove = parent_entry.async_on_state_change(_parent_state)
        done = []

        @callback
        def _unsub_state() -> None:
            if not done:
                done.append(1)
                remove()

        # Deferred: the callback list is being iterated when the state changes.
        cleanups["state"] = lambda: hass.loop.call_soon(_unsub_state)


@callback
def _reassert(hass: HomeAssistant, *, ignore_pending: bool) -> int:
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415

    data = hass.data.get(DOMAIN)
    if data is None:
        return 0
    if not ignore_pending and data.get(CM_REBIND_PENDING_KEY):
        return 0
    snap = data.get(CM_REBIND_SNAPSHOT_KEY)
    if snap is None:
        return 0
    if time.monotonic() - snap["ts"] > CM_REBIND_SNAPSHOT_MAX_AGE_S:
        _LOGGER.info("cm rebind: snapshot older than %ss dropped", CM_REBIND_SNAPSHOT_MAX_AGE_S)
        _drop_snapshot(hass)
        return 0
    reg = er.async_get(hass)
    n = 0
    for eid, (state, attrs) in snap["states"].items():
        if reg.async_get(eid) is None:
            continue  # entity gone: never leave an orphan state behind
        hass.states.async_set(eid, state, attrs)
        n += 1
    _drop_snapshot(hass)
    cm_rebind_stats(hass)["snapshot_reasserted"] += n
    return n


@callback
def reassert_cm_snapshot(hass: HomeAssistant) -> int:
    """CM unload start: write the snapshot back so removal saves it.

    Not while a parent reload is still pending (a CM reload racing ahead of
    the parent setup); the rebind that follows consumes it. Returns the count.
    """
    return _reassert(hass, ignore_pending=False)


@callback
def mark_cm_rebind_pending(hass: HomeAssistant, parent_entry: Any | None = None) -> None:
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
    _take_snapshot(hass, cm.entry_id, parent_entry)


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
