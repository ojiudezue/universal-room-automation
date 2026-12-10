"""HVAC-HEALTH-ANOMALY D5/D6 — equipment health checks (observe only).

Plan: ``docs/planning/PLANNING_hvac_health_indicators_and_anomaly_metrics.md``
(D5 evaluator, D6 airflow references, D7 entities, D8 knobs). Reviews:
``plan_review_...`` and ``plan_rereview_...`` in docs/reviews/code-review.

INV-OBS: nothing here writes a thermostat or feeds a decision. The outputs
are (1) the health sensor's state/attributes, (2) one ``anomaly_log`` row per
raised episode through ``AnomalyDetector.store_event`` and (3) one HIGH NM per
episode (H1 grouped; daily cap; kill switch).

Inputs come from the thermostat adapter's read verb ``health_entities``
(registry, exact unique_id suffix on the climate entity's own device). Every
reading is kept in a per-entity ring of DISTINCT values with its
``last_changed`` / ``last_reported``. ha_carrier writes an entity only when
its value changes (plan §2.6), so freshness is judged per SYSTEM: the system
is live when ``online`` reads ``on`` AND its ``websocket_last_updated``
timestamp is no older than ``HVAC_HEALTH_SYSTEM_FRESH_S``. While it is live an
unchanged value is current.

Checks (H1-H10) return one verdict per evaluation: TRUE (with the
data-derived time the condition started), FALSE, or HOLD (an input is
unreadable/stale, the system is not live, or there is not enough evidence).
HOLD freezes both clocks of the episode (R-M3): a not-yet-raised check
neither advances nor resets, a raised one stays raised and its clear clock
does not run. So a thermostat-cloud outage never clears and re-pages a
standing problem.

No entity id, serial or registry id of any install appears in this module
(INV-PORT); the references for H5 are captured at runtime (D6).
"""

from __future__ import annotations

import logging
import statistics
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from homeassistant.core import callback

from .hvac_const import (
    HVAC_DECISION_TICK,
    HVAC_HEALTH_BLOWER_MIN_RPM,
    HVAC_HEALTH_BLOWER_STOP_S,
    HVAC_HEALTH_BOOT_GRACE_S,
    HVAC_HEALTH_CLEAR_S,
    HVAC_HEALTH_COMFORT_MARGIN_F,
    HVAC_HEALTH_COMFORT_MAX_PROGRESS_F_PER_H,
    HVAC_HEALTH_COMFORT_S,
    HVAC_HEALTH_FILTER_LOW_PCT,
    HVAC_HEALTH_HEAT_NO_FIRE_S,
    HVAC_HEALTH_LONG_HEAT_RUN_S,
    HVAC_HEALTH_MAX_NM_PER_DAY,
    HVAC_HEALTH_OFFLINE_S,
    HVAC_HEALTH_RAPID_CYCLES,
    HVAC_HEALTH_RAPID_WINDOW_S,
    HVAC_HEALTH_RING_MAX,
    HVAC_HEALTH_STATIC_MARGIN,
    HVAC_HEALTH_STATIC_MIN_READINGS,
    HVAC_HEALTH_STATIC_REF_MIN_RUN_S,
    HVAC_HEALTH_STATIC_REF_RUNS,
    HVAC_HEALTH_STATIC_WINDOW_S,
    HVAC_HEALTH_STORE_KEY_SUFFIX,
    HVAC_HEALTH_SYSTEM_FRESH_S,
    HVAC_HEALTH_VOLTAGE_MAX_V,
    HVAC_HEALTH_VOLTAGE_MIN_V,
    HVAC_HEALTH_VOLTAGE_RANGE_A_MAX_V,
    HVAC_HEALTH_VOLTAGE_RANGE_A_MIN_V,
    HVAC_HEALTH_VOLTAGE_S,
    SHORT_CYCLE_THRESHOLD_HEAT_S,
    SHORT_CYCLE_THRESHOLD_S,
)

_LOGGER = logging.getLogger(__name__)

UNREADABLE = ("unavailable", "unknown", "", None)
CHECKS = ("H1", "H2", "H3", "H4", "H5", "H6", "H7", "H8", "H9", "H10")
ZONE_CHECKS = ("H7", "H9", "H10")
# H10 is display-only (re-review R-H2): never a row, never an NM.
DISPLAY_ONLY = frozenset({"H10"})
STORE_VERSION = 1

_SYSTEM_SUFFIXES = (
    "online", "websocket_last_updated", "odu_status", "idu_status",
    "static_pressure", "blower_speed", "filter_remaining",
    "indoor_unit_lockout", "outdoor_unit_lockout", "line_voltage",
)
_NUMERIC = frozenset({
    "static_pressure", "blower_speed", "filter_remaining", "line_voltage",
    "outdoor_temperature",
})
_INPUTS = {
    "H1": ("online",),
    "H2": ("indoor_unit_lockout", "outdoor_unit_lockout"),
    "H3": ("idu_status",),
    "H4": ("idu_status", "odu_status", "blower_speed"),
    "H5": ("idu_status", "odu_status", "static_pressure"),
    "H6": ("filter_remaining",),
    "H8": ("line_voltage",),
}
_NAMES = {
    "H1": "HVAC data offline", "H2": "locked out", "H3": "furnace not firing",
    "H4": "blower stopped", "H5": "airflow restricted", "H6": "filter low",
    "H7": "can't hold temperature", "H8": "line voltage out of range",
    "H9": "rapid cycling", "H10": "running far too long",
}
PSI_TO_IN_WC = 27.68


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _num(v: Any) -> Optional[float]:
    try:
        if v is None or isinstance(v, bool):
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _p95(values: list[float]) -> Optional[float]:
    """Linear-interpolated 95th percentile (the D0 probe's `pct`)."""
    xs = sorted(values)
    if not xs:
        return None
    k = (len(xs) - 1) * 0.95
    f = int(k)
    c = min(f + 1, len(xs) - 1)
    return xs[f] + (xs[c] - xs[f]) * (k - f)


def _dur(seconds: float) -> str:
    m = int(round(max(0.0, seconds) / 60.0))
    h, m = divmod(m, 60)
    if h:
        return f"{h} h {m} min" if m else f"{h} h"
    return f"{m} min"


def _join(names: list[str]) -> str:
    names = [n for n in names if n]
    if len(names) <= 1:
        return names[0] if names else "HVAC"
    return ", ".join(names[:-1]) + " and " + names[-1]


def stage_of(idu: Any, odu: Any, heating: bool = False) -> Optional[str]:
    """IDU `low`/`high` → heat_low / heat_high, else ODU `Stage N` →
    cool_N, or heat_odu_N while the zone calls for heat (a heat pump heats
    on the outdoor unit; review A-M1: never mix heating readings into a
    cooling reference), else None (idle or unreadable)."""
    if isinstance(idu, str) and idu in ("low", "high"):
        return f"heat_{idu}"
    if isinstance(odu, str) and odu.startswith("Stage "):
        parts = odu.split()
        if len(parts) >= 2:
            return f"{'heat_odu' if heating else 'cool'}_{parts[1]}"
    return None


@dataclass
class Reading:
    value: Any
    changed: float
    reported: float


class Ring:
    """Distinct consecutive readings of one entity (bounded)."""

    def __init__(self, maxlen: int = HVAC_HEALTH_RING_MAX) -> None:
        self.d: deque[Reading] = deque(maxlen=maxlen)

    def add(self, value: Any, changed: float, reported: float) -> bool:
        if self.d and self.d[-1].value == value:
            if reported > self.d[-1].reported:
                self.d[-1].reported = reported
            return False
        self.d.append(Reading(value, changed, max(reported, changed)))
        return True

    def last(self) -> Optional[Reading]:
        return self.d[-1] if self.d else None

    def at(self, t: float) -> Optional[Reading]:
        out = None
        for r in self.d:
            if r.changed <= t:
                out = r
            else:
                break
        return out

    def run_since(self, pred: Callable[[Any], bool]) -> Optional[float]:
        """`changed` of the earliest reading in the trailing run whose values
        all satisfy ``pred``; None when the last reading does not."""
        since = None
        for r in reversed(self.d):
            if not pred(r.value):
                break
            since = r.changed
        return since


@dataclass(frozen=True)
class ClimateSample:
    state: Any
    action: Any
    temp: Optional[float]
    low: Optional[float]
    high: Optional[float]
    setpoint: Optional[float]
    preset: Any

    def band(self) -> Optional[tuple[float, float]]:
        mode = self.state
        if mode == "heat_cool":
            if self.low is None or self.high is None:
                return None
            return (self.low, self.high)
        if mode == "heat":
            return None if self.setpoint is None else (self.setpoint, float("inf"))
        if mode == "cool":
            return None if self.setpoint is None else (float("-inf"), self.setpoint)
        return None

    def band_key(self) -> tuple:
        return (self.state, self.low, self.high, self.setpoint)


@dataclass
class Verdict:
    kind: str  # "true" | "false" | "hold"
    since: float = 0.0
    observed: float = 0.0
    limit: float = 0.0
    entity_id: Optional[str] = None
    stage: Optional[str] = None
    unit: Optional[str] = None
    samples: int = 0
    text: str = ""


_FALSE = Verdict("false")
_HOLD = Verdict("hold")


@dataclass
class Episode:
    raised: bool = False
    raised_at: Optional[float] = None
    anchor: Optional[float] = None       # raise clock start (data time)
    clear_anchor: Optional[float] = None  # clear clock start
    paused_s: float = 0.0                # frozen time on the running clock
    pause_started: Optional[float] = None
    observed: float = 0.0
    text: str = ""      # full sentence (NM + unrecorded details)
    summary: str = ""   # stable line for the RECORDED `problems` (B-L3)

    def to_dict(self) -> dict[str, Any]:
        return {"raised_at": self.raised_at, "observed": self.observed,
                "text": self.text, "summary": self.summary}


@dataclass
class System:
    serial: str
    device_id: str
    config_entry_id: str
    entities: dict[str, str]
    disabled: tuple[str, ...]
    zone_ids: list[str] = field(default_factory=list)
    stage: Optional[str] = None
    stage_since: Optional[float] = None
    heat_pump: Optional[bool] = None


# ---------------------------------------------------------------------------
# The monitor
# ---------------------------------------------------------------------------

class HVACHealthMonitor:
    """Per-install health evaluator. One instance per HVAC coordinator.

    Everything HA-specific goes through injected callables so the evaluator
    is driven by tests (and the D0 replay) with real code paths:

    * ``resolve_fn(climate_entity) -> HealthEntities`` (the adapter verb)
    * ``notify_fn(title, message, hazard_type)`` — one HIGH NM
    * ``store_event_fn(event)`` — async, the AnomalyDetector writer
    * ``alerts_enabled_fn()`` — the "HVAC Health Alerts" switch
    * ``reload_ineffective_today_fn()`` — the Carrier reload path paged today
    * ``borrow_live_fn(zone_id)`` — a live borrow (``live_token_for``)
    * ``climate_stale_fn(zone_id)`` — the Carrier freshness snapshot
    * ``zone_name_fn(zone_id)`` / ``local_day_fn(ts)`` / ``preset_fn``
    """

    def __init__(
        self,
        hass: Any,
        *,
        resolve_fn: Callable[[str], Any],
        notify_fn: Callable[[str, str, str], None],
        store_event_fn: Optional[Callable[[Any], Any]] = None,
        alerts_enabled_fn: Callable[[], bool] = lambda: True,
        reload_ineffective_today_fn: Callable[[], bool] = lambda: False,
        borrow_live_fn: Callable[[str], bool] = lambda _z: False,
        climate_stale_fn: Callable[[str], bool] = lambda _z: False,
        zone_name_fn: Callable[[str], str] = lambda z: z,
        local_day_fn: Optional[Callable[[float], str]] = None,
        preset_fn: Optional[Callable[[str, Any], Any]] = None,
        now_fn: Optional[Callable[[], float]] = None,
        store: Any = None,
        heat_pump_fn: Callable[[Any], Optional[bool]] = (
            lambda he: getattr(he, "heat_pump", None)),
    ) -> None:
        self.hass = hass
        self._resolve_fn = resolve_fn
        self._notify_fn = notify_fn
        self._store_event_fn = store_event_fn
        self._alerts_enabled_fn = alerts_enabled_fn
        self._reload_ineffective_today_fn = reload_ineffective_today_fn
        self._borrow_live_fn = borrow_live_fn
        self._climate_stale_fn = climate_stale_fn
        self._zone_name_fn = zone_name_fn
        self._local_day_fn = local_day_fn or _default_local_day
        self._preset_fn = preset_fn
        self._now_fn = now_fn or _wall_now
        self._store = store
        self._heat_pump_fn = heat_pump_fn
        self._zones: dict[str, str] = {}           # zone_id -> climate entity
        self.systems: dict[str, System] = {}       # serial -> System
        self._entity_index: dict[str, tuple[str, str]] = {}  # eid -> (serial, suffix)
        self._climate_index: dict[str, str] = {}   # climate eid -> zone_id
        self.rings: dict[str, Ring] = {}           # entity_id -> Ring
        self.climate_rings: dict[str, Ring] = {}   # zone_id -> Ring[ClimateSample]
        self.short_runs: dict[str, deque] = {}     # zone_id -> deque[(end_ts, mode)]
        self.episodes: dict[str, Episode] = {}     # "serial|check[|zone]"
        self.references: dict[str, dict[str, float]] = {}
        self.capture: dict[str, dict[str, dict[str, Any]]] = {}
        self.nm_day: str = ""
        self.nm_count: int = 0
        self.last_raised: Optional[float] = None
        self._h1_last_nm: dict[str, float] = {}    # config entry -> ts
        self._setup_at: Optional[float] = None
        self._unsubs: list[Callable[[], None]] = []
        self._state_unsub: Optional[Callable[[], None]] = None
        self._display: dict[str, tuple[str, str]] = {}  # H10 (summary, text)
        self.cdh_coverage: dict[str, str] = {}     # zone -> D3 reason
        self._dirty = False

    # ---- setup / resolution -------------------------------------------
    def set_zones(self, zones: dict[str, str]) -> None:
        self._zones = {z: e for z, e in zones.items() if e}

    def resolve(self) -> bool:
        """(Re)resolve every zone's system through the adapter. Returns True
        when the entity set changed."""
        before = (set(self._entity_index), set(self._climate_index))
        systems: dict[str, System] = {}
        for zone_id, climate in sorted(self._zones.items()):
            try:
                he = self._resolve_fn(climate)
            except Exception:  # noqa: BLE001
                _LOGGER.debug("health: resolve failed for %s", zone_id, exc_info=True)
                he = None
            if he is None or getattr(he, "empty", True):
                continue
            sys_ = systems.get(he.system_serial)
            if sys_ is None:
                old = self.systems.get(he.system_serial)
                sys_ = System(
                    serial=he.system_serial, device_id=he.device_id,
                    config_entry_id=he.config_entry_id,
                    entities=dict(he.entities), disabled=tuple(he.disabled),
                    stage=getattr(old, "stage", None),
                    stage_since=getattr(old, "stage_since", None),
                )
                systems[he.system_serial] = sys_
            if zone_id not in sys_.zone_ids:
                sys_.zone_ids.append(zone_id)
            try:
                sys_.heat_pump = self._heat_pump_fn(he)
            except Exception:  # noqa: BLE001
                sys_.heat_pump = None
        self.systems = systems
        self._entity_index = {
            eid: (s.serial, suf)
            for s in systems.values() for suf, eid in s.entities.items()
        }
        # A-L1: watch only the climates of zones that belong to a resolved
        # system (an ecobee/Generic zone is never evaluated, so its stateful
        # adapter read is never called from here).
        resolved = {z for s in systems.values() for z in s.zone_ids}
        self._climate_index = {e: z for z, e in self._zones.items() if z in resolved}
        return before != (set(self._entity_index), set(self._climate_index))

    def watched_entities(self) -> list[str]:
        return sorted(set(self._entity_index) | set(self._climate_index))

    def device_ids(self) -> set[str]:
        return {s.device_id for s in self.systems.values()}

    def any_disabled(self) -> bool:
        """Re-resolve each tick while an entry is disabled or the equipment
        type is still unknown (cheap in-memory registry reads)."""
        return any(s.disabled or s.heat_pump is None for s in self.systems.values())

    def outdoor_temperature_entity(self, zone_id: str) -> Optional[str]:
        """D3: the system outdoor-temperature entity of a zone (or None)."""
        for s in self.systems.values():
            if zone_id in s.zone_ids:
                return s.entities.get("outdoor_temperature")
        return None

    async def async_setup(self, zones: dict[str, str]) -> None:
        """Resolve, restore the Store, subscribe. Never raises."""
        self._setup_at = self._now_fn()
        self.set_zones(zones)
        self.resolve()
        await self.async_load()
        self._subscribe_states()
        self._subscribe_registry()

    def refresh(self) -> None:
        """Zones-updated / registry-updated / per-tick disabled re-check."""
        changed = self.resolve()
        if changed:
            self._subscribe_states()

    def set_zones_and_refresh(self, zones: dict[str, str]) -> None:
        self.set_zones(zones)
        self.refresh()

    def _subscribe_states(self) -> None:
        if self._state_unsub is not None:
            try:
                self._state_unsub()
            except Exception:  # noqa: BLE001
                pass
            self._state_unsub = None
        ids = self.watched_entities()
        if self.hass is None or not ids:
            return
        try:
            from homeassistant.helpers.event import (  # noqa: PLC0415
                async_track_state_change_event,
            )
            self._state_unsub = async_track_state_change_event(
                self.hass, ids, self._on_state_event,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.warning("health: state listener install failed", exc_info=True)
        # Seed the rings from the current states.
        for eid in ids:
            try:
                st = self.hass.states.get(eid)
            except Exception:  # noqa: BLE001
                st = None
            if st is not None:
                self.ingest_state(eid, st)

    def _subscribe_registry(self) -> None:
        if self.hass is None:
            return
        try:
            from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
            unsub = self.hass.bus.async_listen(
                er.EVENT_ENTITY_REGISTRY_UPDATED, self._on_registry_event,
            )
            self._unsubs.append(unsub)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("health: registry listener install failed", exc_info=True)

    @callback
    def _on_registry_event(self, event: Any) -> None:
        """M-5: an entity on a watched device changed (enable/disable/
        rename/remove) → re-resolve and re-subscribe."""
        try:
            data = getattr(event, "data", None) or {}
            eid = data.get("entity_id")
            relevant = eid in self._entity_index or eid in self._climate_index
            if not relevant and eid:
                from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
                entry = er.async_get(self.hass).async_get(eid)
                relevant = (
                    entry is not None
                    and getattr(entry, "device_id", None) in self.device_ids()
                )
            if not relevant:
                old = data.get("old_entity_id")
                relevant = old in self._entity_index or old in self._climate_index
            if relevant:
                self.refresh()
        except Exception:  # noqa: BLE001
            _LOGGER.debug("health: registry event failed", exc_info=True)

    async def async_teardown(self) -> None:
        """R-L2: drop every listener, then flush the Store."""
        if self._state_unsub is not None:
            try:
                self._state_unsub()
            except Exception:  # noqa: BLE001
                pass
            self._state_unsub = None
        while self._unsubs:
            u = self._unsubs.pop()
            try:
                u()
            except Exception:  # noqa: BLE001
                pass
        await self.async_save()

    # ---- ingest -------------------------------------------------------
    @callback
    def _on_state_event(self, event: Any) -> None:
        try:
            data = event.data
            eid = data.get("entity_id")
            st = data.get("new_state")
            if eid and st is not None:
                self.ingest_state(eid, st)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("health: state event failed", exc_info=True)

    def ingest_state(self, entity_id: str, st: Any) -> None:
        """Convert an HA State into a reading."""
        changed = _ts(getattr(st, "last_changed", None))
        updated = _ts(getattr(st, "last_updated", None)) or changed
        reported = _ts(getattr(st, "last_reported", None)) or updated
        if entity_id in self._climate_index:
            attrs = getattr(st, "attributes", {}) or {}
            preset = (
                self._preset_fn(entity_id, st) if self._preset_fn is not None
                else None
            )
            sample = ClimateSample(
                state=st.state,
                action=attrs.get("hvac_action"),
                temp=_num(attrs.get("current_temperature")),
                low=_num(attrs.get("target_temp_low")),
                high=_num(attrs.get("target_temp_high")),
                setpoint=_num(attrs.get("temperature")),
                preset=preset,
            )
            self.ingest_climate(self._climate_index[entity_id], sample, updated, reported)
            return
        self.ingest(entity_id, st.state, changed, reported)

    def ingest(self, entity_id: str, value: Any, changed: float, reported: float) -> None:
        """One reading of a system entity (raw state value)."""
        idx = self._entity_index.get(entity_id)
        if idx is None:
            return
        serial, suffix = idx
        if suffix in _NUMERIC and value not in UNREADABLE:
            n = _num(value)
            value = n if n is not None else value
        elif suffix == "websocket_last_updated" and value not in UNREADABLE:
            value = _parse_ts(value)
        ring = self.rings.setdefault(entity_id, Ring())
        ring.add(value, changed, reported)
        sys_ = self.systems.get(serial)
        if sys_ is None:
            return
        if suffix in ("idu_status", "odu_status"):
            self._track_stage(sys_, changed)

    def ingest_climate(self, zone_id: str, sample: ClimateSample,
                       changed: float, reported: float) -> None:
        ring = self.climate_rings.setdefault(zone_id, Ring())
        ring.add(sample, changed, reported)
        for sys_ in self.systems.values():
            if zone_id in sys_.zone_ids:
                self._track_stage(sys_, changed)

    def note_short_run(self, zone_id: str, end_ts: float, mode: str) -> None:
        """H9 feed: appended by the D1 short-cycle producer's short-run
        branch (``hvac.py`` ``_on_zone_climate_state_change``)."""
        dq = self.short_runs.setdefault(zone_id, deque(maxlen=HVAC_HEALTH_RING_MAX))
        dq.append((float(end_ts), str(mode)))

    # ---- stages + D6 reference capture ----------------------------------
    def _value(self, sys_: System, suffix: str, at: Optional[float] = None) -> Any:
        eid = sys_.entities.get(suffix)
        if not eid:
            return None
        ring = self.rings.get(eid)
        if ring is None:
            return None
        r = ring.last() if at is None else ring.at(at)
        return r.value if r is not None else None

    def _reading(self, sys_: System, suffix: str) -> Optional[Reading]:
        eid = sys_.entities.get(suffix)
        ring = self.rings.get(eid) if eid else None
        return ring.last() if ring is not None else None

    def _heating(self, sys_: System, at: Optional[float] = None) -> bool:
        for z in sys_.zone_ids:
            ring = self.climate_rings.get(z)
            r = (ring.last() if at is None else ring.at(at)) if ring is not None else None
            if r is not None and r.value.action == "heating":
                return True
        return False

    def _stage(self, sys_: System, at: Optional[float] = None) -> Optional[str]:
        return stage_of(self._value(sys_, "idu_status", at),
                        self._value(sys_, "odu_status", at), self._heating(sys_, at))

    def _track_stage(self, sys_: System, t: float) -> None:
        new = self._stage(sys_)
        if new == sys_.stage:
            return
        if sys_.stage is not None and sys_.stage_since is not None:
            self._close_run(sys_, sys_.stage, sys_.stage_since, t)
        sys_.stage = new
        sys_.stage_since = t

    def stage_at(self, sys_: System, t: float) -> Optional[str]:
        return self._stage(sys_, t)

    def _close_run(self, sys_: System, stage: str, start: float, end: float) -> None:
        """D6: capture the per-(system, stage) static reference from the
        first ``HVAC_HEALTH_STATIC_REF_RUNS`` qualifying runs, then FREEZE."""
        if stage in self.references.get(sys_.serial, {}):
            return
        if end - start < HVAC_HEALTH_STATIC_REF_MIN_RUN_S:
            return
        eid = sys_.entities.get("static_pressure")
        ring = self.rings.get(eid) if eid else None
        if ring is None:
            return
        vals = [r.value for r in ring.d
                if start <= r.changed <= end and isinstance(r.value, float)]
        if len(vals) < HVAC_HEALTH_STATIC_MIN_READINGS:
            return
        cap = self.capture.setdefault(sys_.serial, {}).setdefault(
            stage, {"runs": 0, "readings": []},
        )
        cap["runs"] += 1
        cap["readings"].extend(vals)
        if cap["runs"] >= HVAC_HEALTH_STATIC_REF_RUNS:
            ref = _p95(cap["readings"])
            if ref is not None:
                self.references.setdefault(sys_.serial, {})[stage] = round(ref, 6)
                self.capture[sys_.serial].pop(stage, None)
                _LOGGER.info(
                    "HVAC health: airflow reference captured for %s %s = %.4f psi",
                    self._system_name(sys_), stage, ref,
                )
        self._dirty = True

    def rebaseline(self) -> None:
        """D6 button: clear every reference and restart capture."""
        self.references = {}
        self.capture = {}
        self._dirty = True
        self._schedule_save()

    # ---- liveness ------------------------------------------------------
    def system_live(self, sys_: System, now: float) -> Optional[bool]:
        """True/False, or None when liveness cannot be judged (an input is
        not resolved)."""
        if "online" not in sys_.entities or "websocket_last_updated" not in sys_.entities:
            return None
        if self._value(sys_, "online") != "on":
            return False
        ws = self._value(sys_, "websocket_last_updated")
        if not isinstance(ws, float):
            return False
        return (now - ws) <= HVAC_HEALTH_SYSTEM_FRESH_S

    # ---- checks ---------------------------------------------------------
    def _h1(self, sys_: System, now: float) -> Verdict:
        eid = sys_.entities.get("online")
        ring = self.rings.get(eid) if eid else None
        if ring is None or ring.last() is None:
            return _HOLD
        since = ring.run_since(lambda v: v != "on")
        if since is None:
            return Verdict("false", since=ring.run_since(lambda v: v == "on") or 0.0)
        return Verdict("true", since=since, observed=now - since,
                       limit=HVAC_HEALTH_OFFLINE_S, entity_id=eid, samples=1)

    def _h2(self, sys_: System, now: float) -> Verdict:
        hold = False
        for suffix, unit in (("outdoor_unit_lockout", "outdoor"),
                             ("indoor_unit_lockout", "indoor")):
            r = self._reading(sys_, suffix)
            if r is None or r.value in UNREADABLE:
                hold = True
                continue
            if r.value == "on":
                return Verdict("true", since=r.changed, observed=1.0, limit=0.0,
                               entity_id=sys_.entities.get(suffix), unit=unit, samples=1)
        return _HOLD if hold else _FALSE

    def _zone_action_since(self, zone_id: str, action: str) -> Optional[float]:
        ring = self.climate_rings.get(zone_id)
        if ring is None or ring.last() is None:
            return None
        return ring.run_since(lambda s: s.action == action)

    def _h3(self, sys_: System, now: float) -> Verdict:
        # A-M1: "furnace not firing" means the indoor unit should fire. On a
        # heat pump (or when the equipment type is unknown) heating runs on
        # the outdoor unit with the IDU off, so H3 does not apply.
        if sys_.heat_pump is not False:
            return _HOLD
        idu = self._reading(sys_, "idu_status")
        if idu is None or idu.value in UNREADABLE:
            return _HOLD
        if idu.value != "off":
            return _FALSE
        idu_since = self.rings[sys_.entities["idu_status"]].run_since(lambda v: v == "off")
        for zone_id in sys_.zone_ids:
            heat_since = self._zone_action_since(zone_id, "heating")
            if heat_since is None:
                continue
            since = max(heat_since, idu_since or heat_since)
            cur = self.climate_rings[zone_id].last().value
            setting = cur.low if cur.state == "heat_cool" else cur.setpoint
            extra = ""
            if cur.temp is not None and setting is not None:
                extra = f" Zone {cur.temp:.0f} °F, set to {setting:.0f} °F."
            return Verdict("true", since=since, observed=now - since,
                           limit=HVAC_HEALTH_HEAT_NO_FIRE_S,
                           entity_id=sys_.entities.get("idu_status"),
                           stage="heat", samples=1, text=extra)
        return _FALSE

    def _h4(self, sys_: System, now: float) -> Verdict:
        stage = self._stage(sys_)
        if stage is None:
            if self._value(sys_, "idu_status") in UNREADABLE or self._value(sys_, "odu_status") in UNREADABLE:
                return _HOLD
            return _FALSE
        blower = self._reading(sys_, "blower_speed")
        if blower is None or not isinstance(blower.value, float):
            return _HOLD
        start = sys_.stage_since
        if start is None or blower.changed <= start:
            # A reading older than the stage start is not evidence (M-4).
            return _HOLD
        if blower.value >= HVAC_HEALTH_BLOWER_MIN_RPM:
            return _FALSE
        ring = self.rings[sys_.entities["blower_speed"]]
        run = ring.run_since(lambda v: isinstance(v, float) and v < HVAC_HEALTH_BLOWER_MIN_RPM)
        since = max(start, run if run is not None else blower.changed)
        # The first sub-limit reading taken after the stage began.
        after = [r.changed for r in ring.d if r.changed > start and r.changed >= since]
        if after:
            since = min(after)
        return Verdict("true", since=since, observed=blower.value,
                       limit=HVAC_HEALTH_BLOWER_MIN_RPM,
                       entity_id=sys_.entities.get("blower_speed"), stage=stage, samples=1)

    def _h5(self, sys_: System, now: float) -> Verdict:
        stage = self._stage(sys_)
        if stage is None:
            return _HOLD  # idle: airflow cannot be judged
        ref = self.references.get(sys_.serial, {}).get(stage)
        if ref is None:
            return _HOLD  # capturing
        eid = sys_.entities.get("static_pressure")
        ring = self.rings.get(eid) if eid else None
        if ring is None:
            return _HOLD
        vals = [r.value for r in ring.d
                if r.changed >= now - HVAC_HEALTH_STATIC_WINDOW_S
                and isinstance(r.value, float)
                and self.stage_at(sys_, r.changed) == stage]
        if len(vals) < HVAC_HEALTH_STATIC_MIN_READINGS:
            return _HOLD
        med = statistics.median(vals)
        limit = ref * HVAC_HEALTH_STATIC_MARGIN
        if med > limit:
            return Verdict("true", since=now, observed=med, limit=limit,
                           entity_id=eid, stage=stage, samples=len(vals))
        return _FALSE

    def _h6(self, sys_: System, now: float) -> Verdict:
        """One alert per downward crossing: the raised episode is persisted
        and clears only after the value reads above the limit for
        ``HVAC_HEALTH_CLEAR_S`` (a filter change), so a separate crossing
        latch would add nothing."""
        if HVAC_HEALTH_FILTER_LOW_PCT <= 0:
            return _FALSE
        r = self._reading(sys_, "filter_remaining")
        if r is None or not isinstance(r.value, float):
            return _HOLD
        if r.value <= HVAC_HEALTH_FILTER_LOW_PCT:
            return Verdict("true", since=r.changed, observed=r.value,
                           limit=HVAC_HEALTH_FILTER_LOW_PCT,
                           entity_id=sys_.entities.get("filter_remaining"), samples=1)
        return Verdict("false", since=r.changed)

    def _h7(self, zone_id: str, now: float) -> Verdict:
        ring = self.climate_rings.get(zone_id)
        cur = ring.last() if ring is not None else None
        if cur is None:
            return _HOLD
        s: ClimateSample = cur.value
        if s.state in UNREADABLE or self._climate_stale_fn(zone_id):
            return _HOLD
        if s.state not in ("heat", "cool", "heat_cool"):
            return _FALSE
        if s.preset in ("away", "vacation"):
            return _FALSE
        if self._borrow_live_fn(zone_id):
            return _FALSE
        band = s.band()
        if band is None or s.temp is None:
            return _HOLD
        m = HVAC_HEALTH_COMFORT_MARGIN_F
        lo, hi = band
        if s.temp < lo - m:
            side, need, edge = "below", "heating", lo - m
        elif s.temp > hi + m:
            side, need, edge = "above", "cooling", hi + m
        else:
            return _FALSE

        def outside(v: ClimateSample) -> bool:
            if v.temp is None:
                return False
            return v.temp < lo - m if side == "below" else v.temp > hi + m

        key = s.band_key()
        out_since = ring.run_since(outside)
        band_since = ring.run_since(lambda v: v.band_key() == key)
        start = max(out_since or now, band_since or now)
        if now - start < HVAC_HEALTH_COMFORT_S:
            return _FALSE
        w0 = now - HVAC_HEALTH_COMFORT_S
        then = ring.at(w0)
        if then is None:
            return _FALSE
        window = [then] + [r for r in ring.d if w0 < r.changed <= now]
        if any(r.value.action != need for r in window):
            return _FALSE  # the unit was not running toward the band all hour
        if then.value.temp is None:
            return _FALSE
        toward = (s.temp - then.value.temp) if side == "below" else (then.value.temp - s.temp)
        if toward > HVAC_HEALTH_COMFORT_MAX_PROGRESS_F_PER_H:
            return _FALSE
        setting = lo if side == "below" else hi
        return Verdict(
            "true", since=now, observed=s.temp, limit=edge,
            entity_id=self._zones.get(zone_id), samples=len(window),
            text=(f"{abs(s.temp - setting):.0f} °F {side} its "
                  f"{'heat' if side == 'below' else 'cool'} setting "
                  f"({setting:.0f} °F) for {_dur(now - start)} with the "
                  f"{'furnace' if side == 'below' else 'AC'} running the whole "
                  f"time, and the temperature is not "
                  f"{'rising' if side == 'below' else 'falling'}"),
        )

    def _h8(self, sys_: System, now: float) -> Verdict:
        eid = sys_.entities.get("line_voltage")
        ring = self.rings.get(eid) if eid else None
        r = ring.last() if ring is not None else None
        if r is None or not isinstance(r.value, float):
            return _HOLD

        def out(v: Any) -> bool:
            return isinstance(v, float) and (
                v < HVAC_HEALTH_VOLTAGE_MIN_V or v > HVAC_HEALTH_VOLTAGE_MAX_V)

        if not out(r.value):
            return Verdict("false", since=ring.run_since(lambda v: not out(v)) or r.changed)
        since = ring.run_since(out)
        limit = HVAC_HEALTH_VOLTAGE_MIN_V if r.value < HVAC_HEALTH_VOLTAGE_MIN_V else HVAC_HEALTH_VOLTAGE_MAX_V
        return Verdict("true", since=since or r.changed, observed=r.value, limit=limit,
                       entity_id=eid, unit="outdoor", samples=1)

    def _h9(self, zone_id: str, now: float) -> Verdict:
        dq = self.short_runs.get(zone_id) or ()
        recent = [m for t, m in dq if now - HVAC_HEALTH_RAPID_WINDOW_S <= t <= now]
        if len(recent) >= HVAC_HEALTH_RAPID_CYCLES:
            mode = "heating" if recent.count("heating") >= len(recent) / 2 else "cooling"
            return Verdict("true", since=now, observed=float(len(recent)),
                           limit=float(HVAC_HEALTH_RAPID_CYCLES),
                           entity_id=self._zones.get(zone_id), samples=len(recent),
                           stage=mode)
        return _FALSE

    def _h10(self, zone_id: str, now: float) -> Verdict:
        since = self._zone_action_since(zone_id, "heating")
        if since is not None and now - since > HVAC_HEALTH_LONG_HEAT_RUN_S:
            return Verdict("true", since=since, observed=now - since,
                           limit=HVAC_HEALTH_LONG_HEAT_RUN_S,
                           entity_id=self._zones.get(zone_id))
        return _FALSE

    _HOLD_S = {
        "H1": HVAC_HEALTH_OFFLINE_S, "H2": 0, "H3": HVAC_HEALTH_HEAT_NO_FIRE_S,
        "H4": HVAC_HEALTH_BLOWER_STOP_S, "H5": 0, "H6": 0, "H7": 0,
        "H8": HVAC_HEALTH_VOLTAGE_S, "H9": 0, "H10": 0,
    }

    # ---- evaluation ------------------------------------------------------
    def evaluate(self, now: Optional[float] = None) -> list[dict[str, Any]]:
        """One evaluation pass. Returns the raise emissions (rows/NM intents)
        so the async wrapper can dispatch them; never raises."""
        now = self._now_fn() if now is None else float(now)
        raised: list[dict[str, Any]] = []
        self._display = {}
        if self.any_disabled():
            self.refresh()
        for sys_ in list(self.systems.values()):
            try:
                live = self.system_live(sys_, now)
                h1 = self._h1(sys_, now)
                self._step(f"{sys_.serial}|H1", "H1", h1, now, sys_, None, raised)
                # INV-GATE: H2-H10 run only while the system is live
                # (`online` on AND a fresh websocket stamp), which is never
                # the case while H1's condition (`online` != on) holds.
                gate_open = live is True
                per_system = (
                    ("H2", self._h2), ("H3", self._h3), ("H4", self._h4),
                    ("H5", self._h5), ("H6", self._h6), ("H8", self._h8),
                )
                for cid, fn in per_system:
                    v = fn(sys_, now) if gate_open else _HOLD
                    self._step(f"{sys_.serial}|{cid}", cid, v, now, sys_, None, raised)
                for zone_id in sys_.zone_ids:
                    for cid, fn in (("H7", self._h7), ("H9", self._h9), ("H10", self._h10)):
                        v = fn(zone_id, now) if gate_open else _HOLD
                        self._step(f"{sys_.serial}|{cid}|{zone_id}", cid, v, now,
                                   sys_, zone_id, raised)
            except Exception:  # noqa: BLE001
                _LOGGER.debug("health: evaluation failed for a system", exc_info=True)
        return raised

    def _step(self, key: str, cid: str, v: Verdict, now: float, sys_: System,
              zone_id: Optional[str], raised: list) -> None:
        if cid in DISPLAY_ONLY:
            if v.kind == "true" and zone_id is not None:
                name = self._zone_name_fn(zone_id)
                self._display[key] = (
                    f"{name}: {_NAMES[cid]}",
                    f"{name} has been heating for {_dur(v.observed)} without stopping.",
                )
            return
        ep = self.episodes.get(key)
        if v.kind == "hold":
            if ep is not None and ep.pause_started is None:
                ep.pause_started = now
            return
        if ep is not None and ep.pause_started is not None:
            ep.paused_s += max(0.0, now - ep.pause_started)
            ep.pause_started = None
        if v.kind == "false":
            if ep is None:
                return
            if not ep.raised:
                del self.episodes[key]
                return
            if ep.clear_anchor is None:
                ep.clear_anchor = now
                ep.paused_s = 0.0
            if v.since and v.since > ep.clear_anchor:
                # Review A LOW: the condition came back and went away again
                # between two ticks; the clear clock restarts at that time.
                ep.clear_anchor = v.since
                ep.paused_s = 0.0
            if now - ep.clear_anchor - ep.paused_s >= HVAC_HEALTH_CLEAR_S:
                del self.episodes[key]
                self._dirty = True
                _LOGGER.info("HVAC health: %s cleared (%s)", cid, self._system_name(sys_))
            return
        # TRUE
        if ep is None:
            ep = Episode(anchor=v.since)
            self.episodes[key] = ep
        if ep.raised:
            if ep.clear_anchor is not None:
                ep.clear_anchor = None
                ep.paused_s = 0.0
            ep.observed = v.observed
            ep.text = self._sentence(cid, sys_, zone_id, v, now)
            ep.summary = self._summary(cid, sys_, zone_id)
            return
        if ep.anchor is None or v.since > ep.anchor:
            # A-H1: "continuously >= N s". When the data says the run
            # restarted (a sub-tick flap), the raise clock restarts with it.
            ep.anchor = v.since
            ep.paused_s = 0.0
        if now - ep.anchor - ep.paused_s < self._HOLD_S[cid]:
            return
        if self._in_boot_grace(now):
            return
        ep.raised = True
        ep.raised_at = now
        ep.clear_anchor = None
        ep.paused_s = 0.0
        ep.observed = v.observed
        ep.text = self._sentence(cid, sys_, zone_id, v, now)
        ep.summary = self._summary(cid, sys_, zone_id)
        self.last_raised = now
        self._dirty = True
        raised.append({"key": key, "check": cid, "system": sys_, "zone_id": zone_id,
                       "verdict": v, "now": now, "text": ep.text})

    def _in_boot_grace(self, now: float) -> bool:
        return self._setup_at is not None and now - self._setup_at < HVAC_HEALTH_BOOT_GRACE_S

    # ---- emission ---------------------------------------------------------
    def build_event(self, item: dict[str, Any]) -> Any:
        """The anomaly_log row (review M-2 contract): values in the metric
        fields, the payload categorical only."""
        from .anomaly_event import (  # noqa: PLC0415
            AnomalyEvent, AnomalySeverity, AnomalyType,
        )
        from datetime import datetime, timezone  # noqa: PLC0415
        v: Verdict = item["verdict"]
        sys_: System = item["system"]
        cid = item["check"]
        zones = [item["zone_id"]] if item["zone_id"] else list(sys_.zone_ids)
        return AnomalyEvent(
            coordinator="hvac",
            type=f"hvac.health.{cid.lower()}",
            severity=AnomalySeverity.ALERT,
            anomaly_type=(AnomalyType.POINT_IN_TIME if cid in ("H6", "H9")
                          else AnomalyType.REGIME_SHIFT),
            detected_at=datetime.fromtimestamp(item["now"], tz=timezone.utc).isoformat(),
            payload={"system_serial": sys_.serial, "zone_ids": zones,
                     "stage": v.stage, "unit": v.unit, "check": cid},
            observed_value=float(v.observed),
            expected_mean=float(v.limit),
            expected_std=0.0,
            z_score=0.0,
            sample_size=int(v.samples),
            entity_id=v.entity_id,
        )

    def plan_notifications(self, raised: list[dict[str, Any]], now: float) -> list[tuple[str, str, str]]:
        """Decide which raises page (H1 grouping, reload-ineffective skip,
        kill switch, daily cap). Returns (title, message, hazard_type)."""
        out: list[tuple[str, str, str]] = []
        day = self._local_day_fn(now)
        if day != self.nm_day:
            self.nm_day = day
            self.nm_count = 0
            self._dirty = True
        h1_groups: dict[str, list[dict[str, Any]]] = {}
        for item in raised:
            if item["check"] == "H1":
                h1_groups.setdefault(item["system"].config_entry_id, []).append(item)
                continue
            out.append(self._message(item))
        group_s = HVAC_DECISION_TICK.total_seconds()
        batch = {i["key"] for i in raised}
        for entry_id, items in h1_groups.items():
            last = self._h1_last_nm.get(entry_id)
            if last is not None and now - last <= group_s:
                continue  # joins the NM sent within one tick (L-4)
            if self._h1_open_on_entry(entry_id, exclude=batch):
                # L-4 (aggregate per integration entry): another system of
                # the same integration is already reported offline; this
                # one joins that episode's page. On 12-08 the systems of
                # one account crossed the hour 55 min apart (an on-blip
                # restarted two clocks) — one outage, one NM (INV-QUIET).
                continue
            if self._reload_ineffective_today_fn():
                continue  # M-8: the Carrier reload path already paged today
            self._h1_last_nm[entry_id] = now
            names = [self._system_name(i["system"]) for i in items]
            secs = max(i["verdict"].observed for i in items)
            out.insert(0, (
                "HVAC data offline",
                f"No data from the {_join(names)} system{'s' if len(names) > 1 else ''} "
                f"for {_dur(secs)} (the thermostat integration reports "
                f"{'them' if len(names) > 1 else 'it'} offline). Health checks are "
                f"paused until it returns.",
                "hvac_health_h1",
            ))
        if not self._alerts_enabled_fn():
            return []
        sendable = []
        for msg in out:
            if self.nm_count >= HVAC_HEALTH_MAX_NM_PER_DAY:
                break
            self.nm_count += 1
            self._dirty = True
            sendable.append(msg)
        return sendable

    def _h1_open_on_entry(self, entry_id: str, *, exclude: set[str]) -> bool:
        for key, ep in self.episodes.items():
            if not ep.raised or key in exclude:
                continue
            parts = key.split("|")
            if len(parts) != 2 or parts[1] != "H1":
                continue
            sys_ = self.systems.get(parts[0])
            if sys_ is not None and sys_.config_entry_id == entry_id:
                return True
        return False

    def _message(self, item: dict[str, Any]) -> tuple[str, str, str]:
        cid = item["check"]
        name = self._system_name(item["system"])
        if item["zone_id"]:
            name = self._zone_name_fn(item["zone_id"])
        return (f"{name} {_NAMES[cid]}", item["text"], f"hvac_health_{cid.lower()}")

    def _sentence(self, cid: str, sys_: System, zone_id: Optional[str],
                  v: Verdict, now: float) -> str:
        name = self._zone_name_fn(zone_id) if zone_id else self._system_name(sys_)
        if cid == "H1":
            return (f"No data from the {name} system for {_dur(now - v.since)} "
                    f"(the thermostat integration reports it offline).")
        if cid == "H2":
            return (f"The {name} {v.unit} unit reports a lockout. It will not "
                    f"heat or cool until the lockout clears. Check the "
                    f"thermostat's service screen.")
        if cid == "H3":
            return (f"{name} has called for heat for {_dur(now - v.since)} but "
                    f"the furnace has not started.{v.text}")
        if cid == "H4":
            return (f"{name} is running ({(v.stage or '').replace('_', ' ')}) but "
                    f"the blower has read {v.observed:.0f} rpm for "
                    f"{_dur(now - v.since)}.")
        if cid == "H5":
            return (f"Static pressure on {(v.stage or '').replace('_', ' ')} is "
                    f"{v.observed * PSI_TO_IN_WC:.2f} in WC; this system's normal "
                    f"is up to {v.limit / HVAC_HEALTH_STATIC_MARGIN * PSI_TO_IN_WC:.2f}. "
                    f"Usually a clogged filter or a closed register or damper. "
                    f"After changing the filter, press Re-baseline HVAC Airflow.")
        if cid == "H6":
            return f"Filter life is at {v.observed:.0f} %. Replace the filter."
        if cid == "H7":
            return f"{name} has been {v.text}."
        if cid == "H8":
            return (f"The {name} outdoor unit reads {v.observed:.0f} V for "
                    f"{_dur(now - v.since)} (normal "
                    f"{HVAC_HEALTH_VOLTAGE_MIN_V:.0f}-{HVAC_HEALTH_VOLTAGE_MAX_V:.0f} V). "
                    f"Low or high voltage strains the compressor.")
        if cid == "H9":
            verb = "heating" if v.stage == "heating" else "cooling"
            lim = SHORT_CYCLE_THRESHOLD_HEAT_S if v.stage == "heating" else SHORT_CYCLE_THRESHOLD_S
            return (f"{name} started and stopped {verb} {v.observed:.0f} times "
                    f"in the last hour, each run under {lim // 60} min.")
        return ""

    def _summary(self, cid: str, sys_: System, zone_id: Optional[str]) -> str:
        name = self._zone_name_fn(zone_id) if zone_id else self._system_name(sys_)
        return f"{name}: {_NAMES[cid]}"

    def _system_name(self, sys_: System) -> str:
        return _join([self._zone_name_fn(z) for z in sys_.zone_ids]) or "HVAC"

    async def async_evaluate(self, now: Optional[float] = None) -> None:
        """Evaluate, write one row per raise, send the planned NMs, save."""
        now = self._now_fn() if now is None else float(now)
        raised = self.evaluate(now)
        for item in raised:
            if self._store_event_fn is None:
                continue
            try:
                await self._store_event_fn(self.build_event(item))
            except Exception:  # noqa: BLE001
                _LOGGER.debug("health: anomaly row write failed", exc_info=True)
        if raised:
            for title, message, hazard in self.plan_notifications(raised, now):
                try:
                    self._notify_fn(title, message, hazard)
                except Exception:  # noqa: BLE001
                    _LOGGER.debug("health: NM failed", exc_info=True)
            for item in raised:
                _LOGGER.warning("HVAC health: %s raised — %s", item["check"], item["text"])
        if self._dirty:
            self._schedule_save()

    # ---- display ------------------------------------------------------------
    def problems(self) -> list[str]:
        """Stable one-liners (RECORDED attribute; no live numbers, B-L3)."""
        out = [ep.summary or ep.text for ep in self.episodes.values()
               if ep.raised and (ep.summary or ep.text)]
        out.extend(s for s, _t in self._display.values())
        return out

    def problem_details(self) -> list[str]:
        """Full current sentences (UNRECORDED attribute)."""
        out = [ep.text for ep in self.episodes.values() if ep.raised and ep.text]
        out.extend(t for _s, t in self._display.values())
        return out

    def state(self) -> str:
        return "problem" if self.problems() else "ok"

    def coverage(self, now: Optional[float] = None) -> dict[str, Any]:
        now = self._now_fn() if now is None else float(now)
        out: dict[str, Any] = {}
        for sys_ in self.systems.values():
            name = self._system_name(sys_)
            c: dict[str, Any] = {}
            for cid, inputs in _INPUTS.items():
                missing = [s for s in inputs if s not in sys_.entities]
                if any(s in sys_.disabled for s in missing):
                    c[cid] = "entity_disabled"
                elif cid == "H2" and len(missing) < len(inputs):
                    c[cid] = "ok"
                elif missing:
                    c[cid] = "missing"
                else:
                    c[cid] = "ok"
            if HVAC_HEALTH_FILTER_LOW_PCT <= 0:
                c["H6"] = "off"
            if sys_.heat_pump is True:
                c["H3"] = "not_applicable_heat_pump"
            elif sys_.heat_pump is None:
                c["H3"] = "equipment_unknown"
            refs = self.references.get(sys_.serial, {})
            seen = set(refs) | set(self.capture.get(sys_.serial, {}))
            c["H5_stages"] = {st: ("ok" if st in refs else "capturing") for st in sorted(seen)}
            for cid in ("H7", "H9"):
                c[cid] = "ok" if sys_.zone_ids else "missing"
            c["H10"] = "display_only"
            live = self.system_live(sys_, now)
            c["live"] = "unknown" if live is None else ("yes" if live else "no")
            out[name] = c
        if self.cdh_coverage:
            out["cooling_wh_per_cdh"] = dict(self.cdh_coverage)
        return out

    def systems_attr(self, now: Optional[float] = None) -> list[dict[str, Any]]:
        now = self._now_fn() if now is None else float(now)
        out = []
        for sys_ in self.systems.values():
            lv = self._value(sys_, "line_voltage")
            out.append({
                "name": self._system_name(sys_),
                "zones": list(sys_.zone_ids),
                "stage": sys_.stage,
                "entities": len(sys_.entities),
                "disabled": list(sys_.disabled),
                "line_voltage_range_a": (
                    None if not isinstance(lv, float) else (
                        "inside" if HVAC_HEALTH_VOLTAGE_RANGE_A_MIN_V <= lv
                        <= HVAC_HEALTH_VOLTAGE_RANGE_A_MAX_V else "outside")),
            })
        return out

    def references_attr(self) -> dict[str, Any]:
        return {
            self._system_name(s): dict(self.references.get(s.serial, {}))
            for s in self.systems.values()
        }

    # ---- persistence ----------------------------------------------------------
    def export(self) -> dict[str, Any]:
        return {
            "version": STORE_VERSION,
            "episodes": {k: ep.to_dict() for k, ep in self.episodes.items() if ep.raised},
            "nm_day": self.nm_day,
            "nm_count": self.nm_count,
            "references": self.references,
            "capture": self.capture,
        }

    def restore(self, blob: Any) -> None:
        """Restore a Store blob; prune serials that no longer resolve (R-L5).
        A raised episode comes back raised: if its condition still holds no
        new row or NM is produced (INV-RESTART)."""
        if not isinstance(blob, dict):
            return
        live_serials = set(self.systems)
        prune = bool(live_serials)

        def keep(serial: str) -> bool:
            return (not prune) or serial in live_serials

        for k, d in (blob.get("episodes") or {}).items():
            if not isinstance(d, dict) or not keep(str(k).split("|", 1)[0]):
                continue
            self.episodes[str(k)] = Episode(
                raised=True, raised_at=_num(d.get("raised_at")),
                observed=_num(d.get("observed")) or 0.0, text=str(d.get("text") or ""),
                summary=str(d.get("summary") or ""),
            )
        self.nm_day = str(blob.get("nm_day") or "")
        try:
            self.nm_count = int(blob.get("nm_count") or 0)
        except (TypeError, ValueError):
            self.nm_count = 0
        self.references = {
            str(k): {str(st): float(v) for st, v in (d or {}).items() if _num(v) is not None}
            for k, d in (blob.get("references") or {}).items() if keep(str(k))
        }
        cap = blob.get("capture") or {}
        self.capture = {
            str(k): {
                str(st): {"runs": int(c.get("runs", 0)),
                          "readings": [float(x) for x in c.get("readings", []) if _num(x) is not None]}
                for st, c in (d or {}).items() if isinstance(c, dict)
            }
            for k, d in cap.items() if keep(str(k)) and isinstance(d, dict)
        }

    def _get_store(self) -> Any:
        if self._store is None and self.hass is not None:
            try:
                from homeassistant.helpers.storage import Store  # noqa: PLC0415
                from ..const import DOMAIN  # noqa: PLC0415
                self._store = Store(self.hass, 1, f"{DOMAIN}.{HVAC_HEALTH_STORE_KEY_SUFFIX}")
            except Exception:  # noqa: BLE001
                self._store = None
        return self._store

    async def async_load(self) -> None:
        store = self._get_store()
        if store is None:
            return
        try:
            blob = await store.async_load()
        except Exception as e:  # noqa: BLE001
            _LOGGER.warning(
                "HVAC health: stored state unreadable (%s); starting empty — "
                "a standing problem may page once more", e,
            )
            return
        if blob is not None and not isinstance(blob, dict):
            _LOGGER.warning("HVAC health: stored state malformed; starting empty")
            return
        try:
            self.restore(blob)
        except Exception as e:  # noqa: BLE001
            _LOGGER.warning("HVAC health: stored state unusable (%s); starting empty", e)
            self.episodes = {}
            self.references = {}
            self.capture = {}

    def _schedule_save(self) -> None:
        store = self._get_store()
        if store is None:
            return
        try:
            store.async_delay_save(self.export, 10)
            self._dirty = False
        except Exception:  # noqa: BLE001
            _LOGGER.debug("health: delayed save failed", exc_info=True)

    async def async_save(self) -> None:
        store = self._get_store()
        if store is None:
            return
        try:
            await store.async_save(self.export())
            self._dirty = False
        except Exception:  # noqa: BLE001
            _LOGGER.debug("health: save failed", exc_info=True)


# ---------------------------------------------------------------------------
# D3 — cooling energy per CDH arithmetic (pure)
# ---------------------------------------------------------------------------

# Units requested from statistics_during_period (re-review R-M2a): HA converts
# a W sensor to kW, a Wh sensor to kWh and a °C sensor to °F, so no hand
# conversion happens here and a metric install gives the same value.
CDH_STAT_UNITS: dict[str, str] = {"temperature": "°F", "power": "kW", "energy": "kWh"}
CDH_STAT_TYPES: frozenset = frozenset({"mean", "change"})
LOAD_CLASS_POWER = "power"
LOAD_CLASS_ENERGY = "energy"


def row_start(row: Any) -> Optional[float]:
    v = row.get("start") if isinstance(row, dict) else None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(v.timestamp())
    except Exception:  # noqa: BLE001
        return None


def daily_wh_per_cdh(
    load_rows: list, temp_rows: list, day_start: float, day_end: float,
    load_class: str, *, base_f: float, min_cdh: float, min_hours: int,
) -> tuple[Optional[float], str]:
    """(Wh per CDH, reason) for one local day [day_start, day_end).

    power  → kWh = Σ hourly ``mean`` kW (× 1 h);
    energy → kWh = Σ hourly ``change`` kWh (the day's change in ``sum``);
    CDH    = Σ max(0, hourly mean °F − base). Recorded only when both series
    have >= ``min_hours`` hours and CDH >= ``min_cdh``.
    """
    key = "mean" if load_class == LOAD_CLASS_POWER else "change"
    kwh = 0.0
    nk = 0
    for r in load_rows or ():
        t = row_start(r)
        v = r.get(key) if isinstance(r, dict) else None
        if t is None or v is None or not (day_start <= t < day_end):
            continue
        kwh += float(v)
        nk += 1
    cdh = 0.0
    nt = 0
    for r in temp_rows or ():
        t = row_start(r)
        v = r.get("mean") if isinstance(r, dict) else None
        if t is None or v is None or not (day_start <= t < day_end):
            continue
        cdh += max(0.0, float(v) - base_f)
        nt += 1
    if nk < min_hours or nt < min_hours:
        return None, "partial_day"
    if cdh < min_cdh:
        return None, "low_cdh"
    return kwh * 1000.0 / cdh, "ok"


# ---------------------------------------------------------------------------
# Time helpers (lazy HA imports so the module loads without HA)
# ---------------------------------------------------------------------------

def _wall_now() -> float:
    import time  # noqa: PLC0415
    return time.time()


def _default_local_day(ts: float) -> str:
    try:
        from datetime import datetime  # noqa: PLC0415
        from homeassistant.util import dt as dt_util  # noqa: PLC0415
        return dt_util.as_local(datetime.fromtimestamp(ts, tz=dt_util.UTC)).date().isoformat()
    except Exception:  # noqa: BLE001
        from datetime import datetime  # noqa: PLC0415
        return datetime.fromtimestamp(ts).date().isoformat()


def _ts(v: Any) -> float:
    if v is None:
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(v.timestamp())
    except Exception:  # noqa: BLE001
        return 0.0


def _parse_ts(v: Any) -> Any:
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            from datetime import datetime  # noqa: PLC0415
            return datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return v
    return v
