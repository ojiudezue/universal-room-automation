"""Optimization Coordinator — Phase 1 (agentic skeleton).

Phase 1 ships the end-to-end agentic loop running at L1 (Shadow / dry-run)
by default with two dimensions live (Comfort, Sensor Health), the autonomy
matrix gate + kill switch, the handshake broker, and the findings DB store.

No real actuation by default — L1 logs the action it WOULD take + a
predicted effect, scored against the actual subsequent outcome. The
actuation path is fully wired but inert until the operator dials L2+.

Anchors:
- BaseCoordinator contract: domain_coordinators/base.py:154
- TTL handshake: domain_coordinators/hvac_override.py:79, 499, 510
- Activity logger: activity_logger.py:49
- NotificationManager.async_notify: domain_coordinators/notification_manager.py:652

Bug-class guardrails:
- #50: signal unsubs stored on ``self._unsub_listeners`` (BaseCoordinator).
- #9: DB tables only via ``_create_table_safe`` (see database.py).
- #46: per-room comfort sliders write back via established sole-source
  options pattern (see number.py D6 changes).
- #5: sensors register with placeholder state; populate as the first cycle
  finishes.
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from collections import deque
import dataclasses
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
)
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

from ..const import (
    CONF_COMFORT_HUMIDITY_MAX,
    CONF_COMFORT_TEMP_MAX,
    CONF_COMFORT_TEMP_MIN,
    CONF_ENTRY_TYPE,
    CONF_OPTIMIZER_AUTONOMY_LEVEL,
    CONF_OPTIMIZER_CONFIDENCE_GATE,
    CONF_OPTIMIZER_DIMENSION_AUTONOMY,
    CONF_OPTIMIZER_KILL_SWITCH,
    CONF_OPTIMIZER_QUIET_HOURS_SOURCE,
    CONF_OPTIMIZER_RATE_CAP_PER_HOUR,
    # v4.7.35 fix-up (B-B2) — safety/security deny-list CM-options key.
    CONF_OPTIMIZER_SAFETY_DENY_ENTITIES,
    CONF_OCCUPANCY_SENSORS,
    CONF_MOTION_SENSORS,
    CONF_MMWAVE_SENSORS,
    CONF_TEMPERATURE_SENSOR,
    CONF_HUMIDITY_SENSOR,
    COMFORT_HUMIDITY_MAX,
    COMFORT_TEMP_MAX,
    COMFORT_TEMP_MIN,
    DEFAULT_OPTIMIZER_AUTONOMY_LEVEL,
    DEFAULT_OPTIMIZER_CONFIDENCE_GATE,
    DEFAULT_OPTIMIZER_PRIORITY,
    DEFAULT_OPTIMIZER_QUIET_HOURS_SOURCE,
    DEFAULT_OPTIMIZER_RATE_CAP_PER_HOUR,
    DEFAULT_OPTIMIZER_KILL_SWITCH,
    DOMAIN,
    ENTRY_TYPE_COORDINATOR_MANAGER,
    ENTRY_TYPE_ROOM,
    OPTIMIZER_ALLOWED_DOMAINS_CONFIG,
    OPTIMIZER_ALLOWED_DOMAINS_DEVICE,
    OPTIMIZER_AUTONOMY_LEVELS,
    OPTIMIZER_CONFIG_CLAMP_FRACTION,
    OPTIMIZER_DIMENSION_COMFORT,
    OPTIMIZER_CREATED_BY_TIER2_LLM,
    OPTIMIZER_DIMENSION_META,
    OPTIMIZER_DIMENSION_SENSOR_HEALTH,
    # v4.7.36 Phase 3 — additional dimensions.
    OPTIMIZER_DIMENSION_OCCUPANCY_ACCURACY,
    OPTIMIZER_DIMENSION_AUTOMATION_RESPONSIVENESS,
    OPTIMIZER_DIMENSION_CONFIG_BEHAVIOR,
    OPTIMIZER_DIMENSION_ENERGY_EFFICIENCY,
    OPTIMIZER_DIMENSION_SETPOINT_COMPLIANCE,
    OPTIMIZER_DIMENSION_VACANCY_MANAGEMENT,
    OPTIMIZER_DIMENSION_OVERRIDE_FREQUENCY,
    OPTIMIZER_DIMENSION_STATE_MACHINE_ACCURACY,
    OPTIMIZER_DIMENSION_SECURITY_POSTURE,
    # v5.3.0 Phase 4 — Prediction-Validation pillar.
    OPTIMIZER_DIMENSION_PREDICTION_ACCURACY,
    OPTIMIZER_PREDICTION_ACCURACY_MIN_SKILL_PCT,
    OPTIMIZER_PREDICTION_ACCURACY_BRIER_CEILING,
    OPTIMIZER_PREDICTION_ACCURACY_MIN_SAMPLES,
    OPTIMIZER_PREDICTION_ACCURACY_DATA_QUALITY_FLOOR_PCT,
    OPTIMIZER_PREDICTION_ACCURACY_WINDOW_DAYS,
    OPTIMIZER_DIGEST_RETENTION_DAYS,
    OPTIMIZER_DIGEST_TOP_N,
    OPTIMIZER_NOTIFY_DEDUP_CYCLES,
    OPTIMIZER_SENSOR_HEALTH_REPERSIST_INTERVAL_S,
    OPTIMIZER_PERSIST_ON_CHANGE_DIMENSIONS,
    CAMERA_STUCK_ON_THRESHOLD_S,
    CAMERA_STUCK_ON_OVERRIDES_S,
    SENSOR_NEVER_FIRES_HORIZON_S,
    SENSOR_NEVER_FIRES_MIN_AVAILABILITY_FRACTION,
    SENSOR_NEVER_FIRES_PERSIST_DEBOUNCE_S,
    SENSOR_NEVER_FIRES_OVERRIDES_S,
    CAMERA_INPUT_DEGRADED_FIRE_THRESHOLD,
    CAMERA_INPUT_DEGRADED_CLEAR_THRESHOLD,
    CAMERA_INPUT_DEGRADED_DWELL_S,
    BOOT_SETTLE_S,
    CAMERA_DETECTOR_FROZEN_S,
    CAMERA_DETECTOR_QUIET_DEFER_MAX_S,
    CAMERA_DETECTOR_FPS_UNIQUE_ID_SUFFIX,
    OPTIMIZER_OCCUPANCY_ACCURACY_GATE_SECONDS,
    OPTIMIZER_LEVEL_ADVISORY,
    OPTIMIZER_LEVEL_IMMEDIATE_CONFIG,
    OPTIMIZER_LEVEL_PROPOSE_CONFIG,
    OPTIMIZER_LEVEL_RANK,
    OPTIMIZER_LEVEL_REVERSIBLE_DEVICE,
    OPTIMIZER_LEVEL_SHADOW,
    OPTIMIZER_LEVEL_UNBOUNDED,
    # v5.2.2 — post-mortem write-queue saturation guardrails.
    OPTIMIZER_MAX_FINDINGS_PER_CYCLE,
    OPTIMIZER_BOOT_SETTLE_CYCLES,
    OPTIMIZER_BOOT_STORM_ROOM_FRACTION,
    # v5.11.0 — OC hardening: tripwire + stub filter + shadow persistence.
    OPTIMIZER_WRITE_VOLUME_WINDOW_SECONDS,
    OPTIMIZER_WRITE_VOLUME_THRESHOLD,
    OPTIMIZER_STUB_DIMENSIONS,
    OPTIMIZER_BOOT_STORM_CACHE_CYCLES,
    OPTIMIZER_SHADOW_SAMPLE_MAX_ROWS,
    OPTIMIZER_PROMOTION_READINESS_MIN_SAMPLES,
    OPTIMIZER_PROMOTION_READINESS_ACCURACY_FLOOR,
    OPTIMIZER_SHADOW_ACCURACY_MIN_SAMPLES,
    OPTIMIZER_SHADOW_ACCURACY_WINDOW_DAYS,
    OPTIMIZER_OUTCOME_ADVISORY_ONLY,
    OPTIMIZER_OUTCOME_APPLIED,
    OPTIMIZER_OUTCOME_BELOW_GATE,
    OPTIMIZER_OUTCOME_DISALLOWED,
    OPTIMIZER_OUTCOME_DOMAIN_BLOCKED,
    OPTIMIZER_OUTCOME_FAILED,
    OPTIMIZER_OUTCOME_KILL_SWITCH,
    OPTIMIZER_OUTCOME_QUIET_CLAMPED,
    OPTIMIZER_OUTCOME_RATE_CAPPED,
    OPTIMIZER_OUTCOME_SHADOW,
    OPTIMIZER_OUTCOME_VETOED,
    OPTIMIZER_QUIET_HOURS_SOURCE_REUSE_NM,
    SCAN_INTERVAL_OPTIMIZATION,
)
from .base import (
    BaseCoordinator,
    CoordinatorAction,
    Intent,
    ServiceCallAction,
    Severity,
)
from .signals import (
    SIGNAL_OPTIMIZER_FINDING_EMITTED,
    SIGNAL_OPTIMIZER_INTENT,
    SIGNAL_OPTIMIZER_INTENT_VETO,
)

_LOGGER = logging.getLogger(__name__)

# Fleet-scope one-shot finding kinds (dedup_key[0]). Both are exempt from the
# per-cycle findings cap AND from the HIGH->digest defer gate, because each is
# a once-per-episode operator wake-up that is latched on emit (Bug Class #53:
# a dropped or deferred row would leave the latch set and never page).
_FLEET_ONESHOT_KINDS: tuple[str, ...] = (
    "camera_input_dark",
    "camera_detector_hung",
)


def _ura_ctx_kwargs(domain: str) -> dict:
    """Room lighting Slice C (v5.103.28): mark an optimizer light write as URA's.

    Only ``light`` / ``switch`` writes carry the mark (see ``ura_context``);
    every other domain is byte-identical.
    """
    try:
        from ..ura_context import ura_ctx_kwargs  # noqa: PLC0415
        return ura_ctx_kwargs(domain)
    except Exception:  # noqa: BLE001
        return {}


# ============================================================================
# Dimension enum (kept as a plain Enum / str so duck-typed callers continue
# to work; behaves like a StrEnum for serialization).
# ============================================================================


class OptimizationDimension(str, Enum):
    """Optimization dimensions emitted by the Phase-1/Phase-3 rule engine."""

    SENSOR_HEALTH = OPTIMIZER_DIMENSION_SENSOR_HEALTH
    COMFORT = OPTIMIZER_DIMENSION_COMFORT
    META = OPTIMIZER_DIMENSION_META
    # v4.7.36 Phase 3 — room-level
    OCCUPANCY_ACCURACY = OPTIMIZER_DIMENSION_OCCUPANCY_ACCURACY
    AUTOMATION_RESPONSIVENESS = OPTIMIZER_DIMENSION_AUTOMATION_RESPONSIVENESS
    CONFIG_BEHAVIOR = OPTIMIZER_DIMENSION_CONFIG_BEHAVIOR
    ENERGY_EFFICIENCY = OPTIMIZER_DIMENSION_ENERGY_EFFICIENCY
    # v4.7.36 Phase 3 — zone-level
    SETPOINT_COMPLIANCE = OPTIMIZER_DIMENSION_SETPOINT_COMPLIANCE
    VACANCY_MANAGEMENT = OPTIMIZER_DIMENSION_VACANCY_MANAGEMENT
    OVERRIDE_FREQUENCY = OPTIMIZER_DIMENSION_OVERRIDE_FREQUENCY
    # v4.7.36 Phase 3 — house-level
    STATE_MACHINE_ACCURACY = OPTIMIZER_DIMENSION_STATE_MACHINE_ACCURACY
    SECURITY_POSTURE = OPTIMIZER_DIMENSION_SECURITY_POSTURE
    # v5.3.0 Phase 4 — Prediction-Validation pillar (house-level advisory).
    PREDICTION_ACCURACY = OPTIMIZER_DIMENSION_PREDICTION_ACCURACY

    def __str__(self) -> str:  # noqa: D401
        return self.value


# Severity → string mapping used in DB rows and NM routing.
_SEVERITY_NAME = {
    "low": "low",
    "medium": "medium",
    "high": "high",
    "critical": "critical",
}


# ============================================================================
# OptimizationFinding dataclass
# ============================================================================


@dataclass
class OptimizationFinding:
    """A single optimization finding emitted by the Phase-1 rule engine."""

    timestamp: str
    level: str  # room | zone | house
    target_id: str | None
    dimension: OptimizationDimension | str
    severity: str  # low | medium | high | critical
    confidence: float
    score: float
    description: str
    proposed_action: dict | None = None
    action_class: str | None = None  # reversible_device | config_write
    applied_action_id: str | None = None
    applied_outcome: str | None = None
    predicted_effect: dict | None = None
    observed_effect: dict | None = None
    payload: dict | None = None
    created_by: str = "tier1"
    # Dedup key: (level, target_id, dimension, sub_entity_id_or_none)
    dedup_key: tuple | None = None
    # v5.4 D2c — optional LLM reasoning prose (additive). Populated by
    # OptimizationLLMTier when the LLM response includes a `reasoning`
    # field; empty for Tier-1 findings or LLM responses without it.
    # Hard-capped to 512 chars at parse time.
    reasoning: str = ""


# ============================================================================
# OptimizerIntentBroker
# ============================================================================


class OptimizerIntentBroker:
    """Handshake broker — emits intent signal, awaits sibling veto, suppresses HVAC.

    Two responsibilities:
    1. Before an L2+ actuation: dispatch ``SIGNAL_OPTIMIZER_INTENT`` and
       (for L3 propose-config) wait ``veto_window_s`` for any sibling to
       fire ``SIGNAL_OPTIMIZER_INTENT_VETO`` matching ``action_id``.
    2. At dispatch time: if the target is a ``climate.*`` entity owned by a
       Zone, call ``OverrideArrester.suppress(entity)`` to open the TTL
       window; always pair with ``unsuppress()`` on error paths.

    At L1 (Shadow), the broker emits the intent payload as a
    ``shadow_dry_run`` event so siblings + the future LLM Tier-2 can learn
    against a real signal stream, but no service call is ever dispatched.
    """

    # A-HIGH-2/A-HIGH-3: pending veto eviction policy. Each entry is
    # ``action_id → (deadline_utc, vetoed_by)``. Stale entries are evicted
    # whenever a new veto arrives or a veto is awaited.
    _VETO_TTL_SECONDS = 300  # 5 min
    _VETO_MAX_PENDING = 256

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize the broker."""
        self.hass = hass
        # A-HIGH-2: store (received_at, vetoed_by) per action_id so we can
        # age out entries that never got reaped (no _apply_action ran).
        self._pending_vetoes: dict[str, tuple[datetime, str]] = {}
        self._veto_unsub = None

    def async_start(self) -> None:
        """Subscribe to the veto signal once at coordinator setup."""
        if self._veto_unsub is None:
            self._veto_unsub = async_dispatcher_connect(
                self.hass,
                SIGNAL_OPTIMIZER_INTENT_VETO,
                self._on_veto,
            )

    def async_stop(self) -> None:
        """Unsubscribe at coordinator teardown."""
        if self._veto_unsub is not None:
            try:
                self._veto_unsub()
            except Exception:  # noqa: BLE001 — defensive teardown
                _LOGGER.debug("Veto unsub raised", exc_info=True)
            self._veto_unsub = None

    @property
    def veto_unsub(self):
        """Expose the unsub handle so the coordinator can register it on
        ``self._unsub_listeners`` (Bug Class #50 guardrail)."""
        return self._veto_unsub

    def _evict_stale_vetoes(self) -> None:
        """A-HIGH-2: drop pending vetoes older than the TTL so a never-reaped
        veto doesn't sit in the dict forever (memory leak)."""
        now = dt_util.utcnow()
        cutoff = now - timedelta(seconds=self._VETO_TTL_SECONDS)

        def _cmp_ts(ts):
            # Naive/aware tolerance: a naive stamp (legacy writer or test
            # seed) is treated as UTC rather than raising TypeError on
            # comparison — this week's recurring bug class. cutoff side
            # mirrors so naive-mocked clocks (test envs) also compare.
            if ts.tzinfo is None and cutoff.tzinfo is not None:
                return ts.replace(tzinfo=cutoff.tzinfo)
            if ts.tzinfo is not None and cutoff.tzinfo is None:
                return ts.replace(tzinfo=None)
            return ts

        stale = [
            aid for aid, (ts, _by) in self._pending_vetoes.items()
            if _cmp_ts(ts) < cutoff
        ]
        for aid in stale:
            self._pending_vetoes.pop(aid, None)
        # Hard cap as a belt-and-suspenders bound.
        if len(self._pending_vetoes) > self._VETO_MAX_PENDING:
            # Drop oldest until under cap.
            items = sorted(
                self._pending_vetoes.items(), key=lambda kv: _cmp_ts(kv[1][0])
            )
            overflow = len(items) - self._VETO_MAX_PENDING
            for aid, _ in items[:overflow]:
                self._pending_vetoes.pop(aid, None)

    @callback
    def _on_veto(self, payload: dict) -> None:
        action_id = payload.get("action_id") if isinstance(payload, dict) else None
        if not action_id:
            return
        vetoed_by = (
            payload.get("vetoed_by", "unknown")
            if isinstance(payload, dict)
            else "unknown"
        )
        # C-C6 fix-up: keep the FIRST veto per action_id so ``vetoed_by``
        # attribution is deterministic when two siblings veto the same
        # intent in the same event-loop turn. A later sibling's veto
        # would otherwise clobber the first responder's name.
        if action_id not in self._pending_vetoes:
            self._pending_vetoes[action_id] = (dt_util.utcnow(), vetoed_by)
        # Opportunistically evict stale entries on each new veto arrival.
        self._evict_stale_vetoes()

    def discard_pending(self, action_id: str) -> None:
        """A-HIGH-3: explicitly forget a queued veto once an action ran.

        Callers invoke this on the successful-actuation path so a late
        veto for the *same* action_id can't influence a *future* action.
        """
        self._pending_vetoes.pop(action_id, None)

    def _get_hvac_coordinator(self):
        """Resolve the HVAC coordinator via the coordinator manager.

        A4 fix-up: CM is authoritative. The legacy
        ``hass.data[DOMAIN]["hvac_coordinator"]`` slot is gated behind the
        ``_optimizer_test_mode`` flag so production cannot read a stale
        injection that would win over the CM-managed coordinator. Tests
        that need the legacy injection set the flag explicitly.
        """
        try:
            domain_data = self.hass.data.get(DOMAIN, {}) or {}
            cm = domain_data.get("coordinator_manager")
            if cm is not None:
                coords = getattr(cm, "coordinators", None) or {}
                hvac = coords.get("hvac")
                if hvac is not None:
                    return hvac
            # Test-only back-compat: opt-in via the explicit test flag.
            if domain_data.get("_optimizer_test_mode"):
                return domain_data.get("hvac_coordinator")
            return None
        except Exception:  # noqa: BLE001 — never crash dispatch
            return None

    def _get_arrester(self):
        """Return the HVAC OverrideArrester if present, else None."""
        try:
            hvac = self._get_hvac_coordinator()
            if hvac is None:
                return None
            return getattr(hvac, "override_arrester", None)
        except Exception:  # noqa: BLE001 — never crash dispatch
            return None

    def suppress_climate(self, target_entity: str) -> bool:
        """Open the TTL handshake window for a climate target; safe no-op
        for non-climate entities or when no arrester is present.

        Renamed from ``_maybe_suppress`` per C-MED — broker is a public
        collaborator; the coordinator and tests call this directly. The
        old private name is kept as an alias for back-compat (test seam).
        """
        if not target_entity or not target_entity.startswith("climate."):
            return False
        arrester = self._get_arrester()
        if arrester is None:
            return False
        try:
            arrester.suppress(target_entity)
            return True
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "OverrideArrester.suppress(%s) raised", target_entity,
                exc_info=True,
            )
            return False

    def unsuppress_climate(self, target_entity: str) -> None:
        """Close the TTL window — used on error paths so a failed write
        doesn't sit suppressed for the rest of the TTL.

        Renamed from ``_maybe_unsuppress`` per C-MED.
        """
        if not target_entity or not target_entity.startswith("climate."):
            return
        arrester = self._get_arrester()
        if arrester is None:
            return
        try:
            arrester.unsuppress(target_entity)
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "OverrideArrester.unsuppress(%s) raised", target_entity,
                exc_info=True,
            )

    # Back-compat aliases — tests may have patched these names.
    _maybe_suppress = suppress_climate
    _maybe_unsuppress = unsuppress_climate

    def fire_intent(
        self,
        action_id: str,
        target_entity: str,
        service: str,
        service_data: dict,
        source_dimension: str,
        veto_window_s: int,
        action_class: str,
        effective_level: str,
    ) -> bool:
        """Dispatch SIGNAL_OPTIMIZER_INTENT with the full payload.

        A-HIGH-1: returns True on a clean dispatch, False if the dispatch
        raised. Callers MUST treat False as "intent broker is broken — do
        not actuate" — siblings never saw the intent and can't veto, so a
        silent fallback to ``services.async_call`` would skip the handshake.
        """
        payload = {
            "action_id": action_id,
            "target_entity": target_entity,
            "service": service,
            "service_data": dict(service_data) if service_data else {},
            "source_dimension": source_dimension,
            "proposed_at_iso": dt_util.utcnow().isoformat(),
            "veto_window_s": int(veto_window_s),
            "action_class": action_class,
            "effective_level": effective_level,
        }
        try:
            async_dispatcher_send(self.hass, SIGNAL_OPTIMIZER_INTENT, payload)
            return True
        except Exception:  # noqa: BLE001
            _LOGGER.warning(
                "SIGNAL_OPTIMIZER_INTENT dispatch failed — siblings did not "
                "see this intent, skipping actuation",
                exc_info=True,
            )
            return False

    async def await_veto(
        self, action_id: str, veto_window_s: int,
    ) -> str | None:
        """Wait up to ``veto_window_s`` seconds for a matching veto.

        Returns the ``vetoed_by`` string if vetoed, else None.
        """
        # Opportunistic eviction so a long-running optimizer doesn't grow
        # the pending dict unboundedly.
        self._evict_stale_vetoes()

        def _take(aid: str) -> str | None:
            tup = self._pending_vetoes.pop(aid, None)
            if tup is None:
                return None
            # Tuple shape: (received_at, vetoed_by). Accept legacy raw
            # str entries defensively (existing tests inject the dict
            # directly with a plain string value).
            if isinstance(tup, tuple) and len(tup) == 2:
                return str(tup[1])
            return str(tup)

        if veto_window_s <= 0:
            return _take(action_id)
        # Poll at small intervals so siblings can veto inside the window.
        deadline = dt_util.utcnow() + timedelta(seconds=veto_window_s)
        while dt_util.utcnow() < deadline:
            if action_id in self._pending_vetoes:
                return _take(action_id)
            await asyncio.sleep(0.1)
        return _take(action_id)


# ============================================================================
# OptimizationCoordinator
# ============================================================================


class OptimizationCoordinator(BaseCoordinator):
    """Phase-1 agentic optimizer coordinator.

    Implements the matrix gate at the SINGLE chokepoint ``_apply_action``.
    No path bypasses the gate — every dispatched action goes through it.
    """

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize the optimization coordinator."""
        super().__init__(
            hass,
            coordinator_id="optimization",
            name="Optimization Coordinator",
            priority=DEFAULT_OPTIMIZER_PRIORITY,
        )

        # Broker — lazily started in ``async_setup`` so the unsub lands on
        # ``self._unsub_listeners`` per Bug Class #50.
        self.broker = OptimizerIntentBroker(hass)

        # Rolling-hour action history for the rate cap.
        self._action_dispatch_history: deque[datetime] = deque()

        # Dedup of findings within a cycle so the same `(room, dimension,
        # entity_id)` triple only emits once per cycle.
        self._cycle_dedup: set[tuple] = set()

        # v5.2.2 fix-up — per-cycle activity-log buffers. The Phase-1
        # ``_consider_apply`` shadow + below-gate branches USED to call
        # ``_log_activity`` for every finding, which produced an O(N)
        # INSERT into ``ura_activity_log`` and an O(N) per-row
        # ``SIGNAL_ACTIVITY_LOGGED`` dispatch (the SECOND write-flood
        # channel the v5.2.2 batching missed — confirmed by adversarial
        # review after the live house went down). The fix: buffer per
        # cycle, emit AT MOST ONE summary row per buffer at the end of
        # ``run_cycle``. Cleared at the start of every cycle.
        self._cycle_shadow_log_buffer: list[dict] = []
        self._cycle_clamp_log_buffer: list[dict] = []

        # Most recent house-level summary for sensor consumption.
        self._last_findings: list[OptimizationFinding] = []
        # OPT-META-BOOT-TRANSIENT-1 (2026-08-15): post-boot fallback for the
        # LLM meta-pass corpus assembly. `_last_findings` is RAM-only and
        # empty after restart, but the meta pass compares against the
        # durable `_open_findings_count` — the mismatch produced a false
        # HIGH "LLM cannot see problems" on every restart.
        # `_boot_findings_seed` is a list of dict rows read from the DB
        # during async_setup (piggybacks on the rate-cap seed read at
        # H2 below — one DB round-trip does double duty). The LLM tier's
        # SYNC corpus assembly (optimization_llm.py _assemble_corpus)
        # falls back to this seed when `_last_findings` is empty, without
        # changing corpus assembly's sync contract (card adjudication:
        # "pick the shape that does NOT change corpus assembly's sync
        # contract").
        #
        # Review-A M-1 fix-up (2026-08-15): EXPLICITLY cleared at the end
        # of the FIRST completed cycle (see `run_cycle` sentinel
        # `_boot_findings_seed_cleared` below). Prior comment claimed
        # "cleared implicitly once the first post-boot cycle populates
        # `_last_findings`" — this was FALSE: `_last_findings` is
        # unconditionally reassigned every cycle (line ~1029), and a
        # healthy cycle produces `[]`, so `if ram_cache:` in
        # `_assemble_corpus` would keep falling back to a permanently-
        # cached snapshot of pre-restart findings — many of which are
        # resolved. Clearing after the first cycle bounds staleness to
        # ~one cycle regardless of whether the cycle produced findings.
        self._boot_findings_seed: list[dict] = []
        self._boot_findings_seed_cleared: bool = False
        self._last_evaluation_iso: str | None = None
        self._house_score: float = 100.0
        self._room_scores: dict[str, float] = {}
        self._open_findings_count: int = 0

        # Per-room sustained-comfort tracking (out-of-range timestamps).
        self._comfort_out_since: dict[tuple, datetime] = {}
        # Per-room sustained-sensor-stuck tracking.
        self._sensor_stuck_since: dict[tuple, datetime] = {}
        # CAMERA-STUCK-SENSOR-TRIPWIRE-1: first time each exterior camera
        # person-detector was seen continuously ON, keyed by camera key.
        # RAM-only: a restart re-arms, which is correct — we cannot know
        # from a cold start how long a sensor was already stuck.
        self._camera_on_since: dict[str, datetime] = {}
        self._camera_stuck_fired: set[str] = set()
        # FRIGATE-FLEET-DARK (PLANNING_frigate_down_tripwire.md Rev 2 D1):
        # fleet-scope (singleton) latch for the camera_input_dark one-shot
        # NM. Discharges on hysteresis clear (fraction < CLEAR AND
        # frigate_status_2 nominal for one tick). RAM-only by design — a
        # restart re-arms once per episode after boot settle + dwell
        # (accepted per plan §5; the fleet-dark N-restart cardinality is
        # bounded at one bark per restart during an ongoing outage).
        self._camera_input_dark_fired: bool = False
        # First tick each eval has to see the fleet degraded continuously
        # to count against the dwell; cleared on recovery below CLEAR.
        self._camera_input_dark_since: datetime | None = None
        # Diagnostics for the D3 binary_sensor attribute payload — set
        # every eval tick so operators can read the latest fraction /
        # count even when the latch hasn't fired yet.
        self._camera_input_dark_last_fraction: float = 0.0
        self._camera_input_dark_last_unavailable: int = 0
        self._camera_input_dark_last_denominator: int = 0
        self._camera_input_dark_last_affected: list[str] = []
        self._camera_input_dark_last_status2_state: str | None = None
        # One-time inert log (zero-denominator / Protect-only house) so
        # we don't spam. Mirrors camera_census.py:3832's "inert_no_frigate"
        # paragraph.
        self._camera_input_dark_inert_logged: bool = False
        # Boot-settle reference: `BOOT_SETTLE_S` is measured from
        # coordinator construction (an acceptable proxy for ha_started
        # per plan §5 — the optimizer is set up during the integration
        # bring-up alongside the rest of URA, so the delta is sub-second).
        self._camera_input_dark_boot_ref: datetime = dt_util.utcnow()
        # CAMERA-SILENT-PRODUCER-TRIPWIRE-1: frozen detection_fps tracking.
        # RAM-only by design (plan I1): the value and our OWN first-seen
        # timestamp; HA last_changed is never read. A restart re-arms.
        self._detector_last_value: float | None = None
        self._detector_value_since: datetime | None = None
        self._detector_hung_fired: bool = False
        self._detector_frozen_s: int = 0
        self._detector_entity_id: str | None = None
        self._detector_unresolved_logged: bool = False
        # Review A-HIGH-1: previous tick's HA last_changed, used ONLY to
        # notice that a change happened between 5-min samples (aliasing).
        # Never the dwell anchor (plan I1); last_reported never read.
        self._detector_last_changed: Any = None
        # Review B-MED-1: emit deferred because NM quiet hours are active.
        self._detector_hung_deferred_quiet: bool = False
        # When the quiet-hours defer began (capped by
        # CAMERA_DETECTOR_QUIET_DEFER_MAX_S).
        self._detector_hung_deferred_since: datetime | None = None
        # Review A-L2: resolved entity with no numeric state, since when.
        self._detector_noread_since: datetime | None = None
        self._detector_noread_warned: bool = False
        # OPTIMIZER-PAGING-PRIMITIVE-1 B2 — last time an UNCHANGED
        # sensor_health row was PERSISTED, keyed (dedup_key, stuck_state).
        # RAM-only for room sensor_health (a restart re-persists once per
        # stuck sensor). EXCEPTION (OC-REEMIT-DEDUP, vision rev 6 D1): the
        # never_fires keys are mirrored into the never-fires Store record
        # (`last_persisted`) and re-seeded on load, because those 7d
        # findings re-reported 4x in 10h across restarts.
        self._sensor_health_last_persisted: dict[tuple, datetime] = {}
        # OC-REEMIT-DEDUP — last persisted description per
        # (dimension, dedup_key) for `_filter_unchanged_repeats`.
        # Value = (description, last successful write ts); an unchanged
        # row re-persists once older than
        # OPTIMIZER_SENSOR_HEALTH_REPERSIST_INTERVAL_S (fix-up A1/B2).
        self._persist_on_change_last: dict[tuple, tuple[str, datetime]] = {}
        # OC-STUCK-SENSOR-GENERALIZE-1 Rev 3 (review A fix-up) — sensor_never_fires:
        #   persistent dict (via HA Store) `_never_fires_state[eid]` =
        #     {first_seen, last_on_seen, unavailable_s}
        # The Store load MUST complete before the OC cycle timer starts
        # (see async_setup); the evaluator returns [] while unloaded.
        #
        # Review A HIGH #1: NO per-day latch and NO `last_fired_at`. The
        # evaluator emits every cycle while the condition holds (same
        # shape as `_evaluate_sensor_health_dimension`); the shared
        # `_filter_repeat_sensor_health` 24h cover caps DB persistence
        # to ≤1 row/entity/24h. Without this the daily digest
        # (`_last_findings`, 5-min cycle) almost never contains the
        # finding and the operator never sees it (Bug Class #53).
        self._never_fires_store = None
        self._never_fires_state: dict[str, dict] = {}
        self._never_fires_loaded: bool = False
        self._never_fires_listener_unsub = None
        self._never_fires_subscribed: set[str] = set()
        # Review B B3 — dirty flag + per-cycle flush. The listener only
        # marks dirty; the evaluator (every 5 min) calls
        # `_never_fires_schedule_save()` when dirty. Without this, in a
        # ~150-sensor house the trailing 120s `async_delay_save`
        # debounce can be pushed out indefinitely by a steady drizzle
        # of state events and a crash loses hours of accrual.
        self._never_fires_dirty: bool = False
        # In-memory only: timestamp of the most recent transition INTO
        # unavailable/unknown, so a transition BACK OUT can accrue the
        # delta into `unavailable_s`. Not persisted — a crash during an
        # unavailable spell under-counts by at most that spell.
        self._never_fires_last_unavail_at: dict[str, datetime] = {}
        # A6 fix-up: per-room sustained occupancy/motion disagreement tracking.
        # Disagreement must persist >= OPTIMIZER_OCCUPANCY_ACCURACY_GATE_SECONDS
        # before emitting (motion-on/occupancy-off is transient at wake).
        self._occ_accuracy_disagreement_since: dict[str, datetime] = {}
        # Phase 3 — per-zone scoreboard (populated post-cycle).
        self._zone_scores: dict[str, float] = {}

        # v5.4 D2b — per-dimension verdicts derived from the last cycle's
        # findings. Key = dimension token, value ∈ {ok, advisory, degraded,
        # critical, not_run}. Populated at the end of every cycle.
        self._last_dimension_verdicts: dict[str, str] = {}
        # v5.4 D2a — last-cycle reasoning text + summary so the new
        # OptimizerReasoningSensor can render plain-English commentary.
        self._last_cycle_summary: str = ""
        self._last_cycle_actions_proposed: list[dict] = []
        # v5.4 D2d — rolling shadow-accuracy validator state. The
        # `OPTIMIZER_SHADOW_ACCURACY_*` constants gate warm-up.
        # Stored as a list of (observed_at_utc_iso, match_bool) tuples;
        # consumers compute the % over the trailing window.
        # v5.11.0 D2 — samples upgraded from (ts, matched) to
        # (ts, dimension, target_id, matched) to enable per-dimension
        # accuracy for D6 promotion_readiness. Legacy shape still
        # accepted at read time for restore-from-DB compat.
        self._shadow_accuracy_samples: list[tuple] = []
        self._last_shadow_accuracy_pct: float | None = None
        self._last_shadow_accuracy_status: str = "warming_up"

        # Cycle handle.
        self._cycle_unsub = None

        # v5.2.2 — boot-settle counter. The first
        # ``OPTIMIZER_BOOT_SETTLE_CYCLES`` cycles after coordinator start
        # SKIP persistence + signal dispatch (META sentinel still emits)
        # so the cold-boot unavailable-sensor sweep can't flood the
        # write queue. Real-time integration tests can monkey-patch
        # this to 0 if they need first-cycle persistence.
        self._cycles_since_start: int = 0

        # Phase 2 — LLM Tier-2 wrapper. Lazily constructed so importing
        # the optimizer module doesn't trigger the LLM import chain when
        # only Phase-1 is being used.
        self._llm_tier = None

        # Pillar B (Phase 5) fix-up B-H1: reentrancy guard for run_cycle.
        # Protects against manual-press-vs-interval overlap (the
        # OptimizerRunCycleNowButton calls run_cycle directly while the
        # 5-min tick may also be in flight) AND tick-vs-tick races during
        # boot. Set/cleared in the run_cycle try/finally.
        self._cycle_running: bool = False

        # v5.11.0 D9 — runtime write-volume tripwire. Counts OC-attributed
        # DB writes in a rolling window. If it exceeds threshold, OC
        # self-suspends its PERSISTENCE path (evaluation still runs), fires
        # ONE NM anomaly, and sets ``_write_volume_alarmed_at``. This is
        # the code-level trip-wire the v5.0.0-v5.2.1 incident postmortem
        # demanded. The counter itself never touches the DB — it's a
        # cheap in-memory deque of timestamps.
        self._db_write_timestamps: deque[datetime] = deque()
        self._write_volume_alarmed_at: str | None = None
        self._persistence_suspended: bool = False

        # v5.11.0 D4 — boot-storm gate cache. Once the gate returns
        # "no boot-storm", cache the negative verdict for
        # OPTIMIZER_BOOT_STORM_CACHE_CYCLES cycles so the ~150 state
        # reads per steady-state cycle stop.
        self._boot_storm_cache_cycles_remaining: int = 0
        self._boot_storm_cache_expires_iso: str | None = None

        # v5.11.0 D1 — notify-dedup TTL state (fix MED-3: decrement is
        # now per-cycle, not per-finding). Eagerly initialized here so
        # ``hasattr(self, "_notify_dedup_state")`` warts in the old code
        # are gone.
        self._notify_dedup_state: dict[str, int] = {}
        # v5.11.0 F-MED (A-MED-1 fix-up): keys recorded THIS cycle in
        # ``_notify_if_severe`` are stashed here so ``_decrement_notify
        # _dedup_ttls`` can skip them exactly once (avoids collapsing
        # the intended 12-cycle window to 11 via a same-cycle
        # decrement). Cleared at end-of-cycle by the decrement helper.
        self._notify_dedup_just_set: set[str] = set()

        # v5.11.0 D2 — pending shadow-accuracy samples for this cycle.
        # Batched write on cycle end (never per-sample). Drained by
        # ``_persist_shadow_samples_batch``.
        self._pending_shadow_samples: list[tuple[str, str, str, bool]] = []

    # ------------------------------------------------------------------
    # BaseCoordinator contract
    # ------------------------------------------------------------------

    async def async_setup(self) -> None:
        """Start the broker + schedule the 5-min cycle."""
        self.broker.async_start()
        # Register broker veto unsub on the bug-class-#50-safe listener
        # list (BaseCoordinator clears this on teardown only).
        if self.broker.veto_unsub is not None:
            self._unsub_listeners.append(self.broker.veto_unsub)

        # H2 fix-up: seed rate-cap history from the DB so a restart can't
        # bypass the per-hour cap. Count rows applied within the last
        # rolling hour and pre-fill the deque with proxy timestamps so the
        # post-restart cycle sees the same "you already spent X actions
        # this hour" as the pre-restart cycle would have. Best-effort —
        # falls back to a cold deque if the DB isn't ready.
        try:
            db = self.hass.data.get(DOMAIN, {}).get("database")
            if db is not None and hasattr(db, "get_recent_optimization_findings"):
                rows = await db.get_recent_optimization_findings(limit=200)
                # OPT-META-BOOT-TRANSIENT-1 (2026-08-15): cache the raw
                # rows for the LLM meta-pass corpus fallback. Same DB
                # read; no extra round-trip. Discarded implicitly once
                # the first post-boot cycle populates `_last_findings`
                # (assembly prefers RAM cache).
                try:
                    self._boot_findings_seed = [
                        r for r in (rows or []) if isinstance(r, dict)
                    ]
                    if self._boot_findings_seed:
                        _LOGGER.info(
                            "Optimizer: seeded LLM-meta boot cache with "
                            "%d rows from optimization_findings",
                            len(self._boot_findings_seed),
                        )
                    else:
                        # Review-B B-MED-2 fix-up (2026-08-15): distinct
                        # WARNING for the meta-corpus seed path so an
                        # operator triaging a post-restart false HIGH
                        # from the meta pass has a discoverable signal.
                        # The rate-cap seed WARNs on its own exception
                        # branch below; this one covers the empty-return
                        # case (fresh DB, DB unavailable at boot, or DB
                        # returned no rows) which is silent to the
                        # rate-cap path.
                        _LOGGER.warning(
                            "Optimizer: LLM meta-pass boot seed empty "
                            "(no rows from get_recent_optimization_findings) "
                            "— first meta pass may false-flag "
                            "'cannot see problems' until the first "
                            "post-boot cycle populates the RAM cache",
                        )
                except Exception:  # noqa: BLE001 — best-effort seed
                    self._boot_findings_seed = []
                    _LOGGER.warning(
                        "Optimizer: LLM meta-pass boot seed failed "
                        "(exception during row projection); first meta "
                        "pass may false-flag until the RAM cache is "
                        "populated",
                        exc_info=True,
                    )
                cutoff = dt_util.utcnow() - timedelta(hours=1)
                seeded = 0
                for r in rows or []:
                    outcome = r.get("applied_outcome") if isinstance(r, dict) else None
                    if outcome != "applied":
                        continue
                    ts_raw = r.get("timestamp") if isinstance(r, dict) else None
                    if not ts_raw:
                        continue
                    try:
                        # Stored ISO timestamps may or may not carry tz; be
                        # forgiving — fall back to "now" so the cap is
                        # over-conservative rather than under-counted.
                        ts = datetime.fromisoformat(str(ts_raw))
                    except (TypeError, ValueError):
                        ts = dt_util.utcnow()
                    # Strip tz if our utcnow is naive so the deque eviction
                    # comparison doesn't blow up (mixed naive/aware).
                    if cutoff.tzinfo is None and ts.tzinfo is not None:
                        ts = ts.replace(tzinfo=None)
                    elif cutoff.tzinfo is not None and ts.tzinfo is None:
                        ts = ts.replace(tzinfo=cutoff.tzinfo)
                    if ts >= cutoff:
                        self._action_dispatch_history.append(ts)
                        seeded += 1
                if seeded:
                    _LOGGER.info(
                        "Optimizer: seeded rate-cap window with %d "
                        "applied-action rows from the last hour",
                        seeded,
                    )
                else:
                    _LOGGER.info(
                        "Optimizer: rate-cap deque cold-started "
                        "(no applied rows in last hour)",
                    )
        except Exception:  # noqa: BLE001
            # v5.11.0 D8 (LOW-2 fix): elevate to WARNING so a persistent
            # DB seed error is visible to the operator — silent DEBUG
            # would mask silent invariant loss (rate-cap disabled).
            _LOGGER.warning(
                "Optimizer: rate-cap seed from DB failed (non-fatal); "
                "the per-hour cap will cold-start (may over-issue actions "
                "until the deque fills organically)",
                exc_info=True,
            )

        # v5.11.0 D2 — restore shadow-accuracy samples from the DB so the
        # rolling accuracy % survives HA restarts (MED-2 fix). Without
        # this the `warming_up` gate never closes (blocks L1→L2). Best-
        # effort: falls back to a cold list if DB read fails.
        try:
            db = self.hass.data.get(DOMAIN, {}).get("database")
            if db is not None and hasattr(db, "get_recent_shadow_samples"):
                rows = await db.get_recent_shadow_samples(
                    window_days=OPTIMIZER_SHADOW_ACCURACY_WINDOW_DAYS,
                    limit=OPTIMIZER_SHADOW_SAMPLE_MAX_ROWS,
                )
                restored = 0
                for r in rows or []:
                    try:
                        ts = str(r.get("observed_at"))
                        dim = str(r.get("dimension"))
                        target = r.get("target_id")
                        matched = bool(r.get("matched"))
                        self._shadow_accuracy_samples.append(
                            (ts, dim,
                             target if isinstance(target, str) else "",
                             matched)
                        )
                        restored += 1
                    except Exception:  # noqa: BLE001
                        continue
                if restored:
                    _LOGGER.info(
                        "Optimizer: restored %d shadow-accuracy samples "
                        "from the last %d days",
                        restored, OPTIMIZER_SHADOW_ACCURACY_WINDOW_DAYS,
                    )
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "Optimizer: shadow-sample restore from DB failed",
                exc_info=True,
            )

        # OC-STUCK-SENSOR-GENERALIZE-1 Rev 3 F5 — restore the never-fires
        # Store blob BEFORE the first cycle tick, so the evaluator sees
        # persisted first_seen / last_on_seen / unavailable_s on tick #1
        # instead of cold state. The evaluator guards on
        # `_never_fires_loaded` so a slow load returns [] rather than
        # firing against a half-restored dict.
        await self._never_fires_async_load()
        # Rev 3 F7 + review A HIGH #3 + review B B5 — subscribe to state
        # changes for the configured D1 universe. `_cancel_listeners`
        # (BaseCoordinator teardown) clears `_unsub_listeners` but NOT
        # these two private fields, so on a second `async_setup` on the
        # same instance the stale `_never_fires_subscribed` would equal
        # the configured set and resubscribe would skip. Clear both
        # before resubscribe so the second setup actually re-wires.
        self._never_fires_subscribed = set()
        self._never_fires_listener_unsub = None
        self._never_fires_resubscribe()

        # 5-min cycle (matches plan D1). Scheduled via HA's tracker so the
        # unsub goes on the BaseCoordinator listener list.
        self._cycle_unsub = async_track_time_interval(
            self.hass,
            self._on_cycle_tick,
            SCAN_INTERVAL_OPTIMIZATION,
        )
        self._unsub_listeners.append(self._cycle_unsub)

        _LOGGER.info("Coordinator optimization started (priority=%d, cycle=%ds)",
                     self.priority,
                     int(SCAN_INTERVAL_OPTIMIZATION.total_seconds()))
        # A5 fix-up: once-per-startup record of which Phase 3 dimensions are
        # deferred stubs (substrate not cleanly available). Helps the operator
        # tell "rule ran, no issues" from "rule isn't really online yet"
        # without spamming each 5-min cycle.
        _LOGGER.debug(
            "Optimizer: deferred-stub dimensions (return [] until Phase 3.x): "
            "automation_responsiveness, energy_efficiency, setpoint_compliance"
        )

    async def evaluate(
        self,
        intents: list[Intent],
        context: dict[str, Any],
    ) -> list[CoordinatorAction]:
        """Optimizer does not participate in the per-intent dispatch flow.

        Returns an empty list — the optimizer's actuation path is the
        5-min cycle running through ``_apply_action``, not the BaseCoord
        intent->action loop.
        """
        return []

    async def async_teardown(self) -> None:
        """Cancel timers + unsubscribe from signals.

        Review B B4 — flush the never-fires Store synchronously when
        dirty before cancelling listeners. HA's `async_delay_save`
        FINAL_WRITE on clean stop would otherwise race a new instance
        that constructed its own Store on the same key, which could
        overwrite freshly-restored state with the OLD snapshot (the
        pre-reload snapshot that the OLD instance still holds in RAM).
        A direct `async_save` guarantees the latest state wins.
        """
        try:
            store = self._never_fires_store
            # Review B B7 — always flush when the store exists, not
            # just when the in-memory dirty flag is set. The evaluator
            # clears `_never_fires_dirty` at the moment it SCHEDULES a
            # delay-save (see `_evaluate_sensor_never_fires_dimension`),
            # so a reload within the 120s debounce window would see
            # dirty=False and skip the flush, letting the OLD Store's
            # pending write land AFTER the new instance has loaded.
            # Unconditionally saving on teardown is cheap and
            # idempotent and makes the latest state win.
            if store is not None:
                try:
                    await store.async_save(
                        self._never_fires_payload_provider()
                    )
                    self._never_fires_dirty = False
                except Exception:  # noqa: BLE001
                    _LOGGER.warning(
                        "never-fires: teardown flush failed; "
                        "pending state changes may be lost",
                        exc_info=True,
                    )
        except Exception:  # noqa: BLE001
            _LOGGER.warning(
                "never-fires: teardown flush outer failed", exc_info=True,
            )
        self.broker.async_stop()
        self._cancel_listeners()

    # ------------------------------------------------------------------
    # Cycle entrypoint
    # ------------------------------------------------------------------

    async def _on_cycle_tick(self, _now=None) -> None:
        """Single 5-min cycle: read substrate → run rules → apply."""
        try:
            await self.run_cycle()
        except Exception as exc:  # noqa: BLE001 — defensive
            _LOGGER.warning("Optimization cycle failed: %s", exc, exc_info=True)

    async def run_cycle(self) -> list[OptimizationFinding]:
        """Public test entry point — run one optimizer cycle.

        Returns the list of findings emitted this cycle (for tests).

        A1 fix-up: each evaluator runs inside its own try/except so one
        buggy dimension can't blackhole the cycle's META sentinel or any
        later dimension. Failures log a WARNING with the evaluator name and
        cycle proceeds; the META sentinel ALWAYS emits so Review-D's
        sentinels-only diagnostic stays trustworthy.

        Pillar B (Phase 5) fix-up B-H1: reentrancy guard. The
        OptimizerRunCycleNowButton calls run_cycle directly and the 5-min
        interval tick can also fire concurrently. If a cycle is already in
        flight, log debug + return an empty list rather than running two
        cycles in parallel.
        """
        if self._cycle_running:
            _LOGGER.debug(
                "Optimization run_cycle re-entry suppressed "
                "(cycle already in flight)",
            )
            return []
        self._cycle_running = True
        try:
            return await self._run_cycle_body()
        finally:
            self._cycle_running = False

    async def _run_cycle_body(self) -> list[OptimizationFinding]:
        """Run the cycle body (no reentrancy guard — caller holds it)."""
        self._cycle_dedup.clear()
        # v5.2.2 fix-up — reset per-cycle activity-log buffers. The
        # ``_consider_apply`` shadow + below-gate branches buffer here
        # instead of doing one INSERT per finding; the cycle drains
        # them at the end as AT MOST one summary row per buffer.
        self._cycle_shadow_log_buffer.clear()
        self._cycle_clamp_log_buffer.clear()
        findings: list[OptimizationFinding] = []
        # Each entry: (name-for-logging, callable-returning-list)
        evaluators: tuple[tuple[str, Any], ...] = (
            # Phase 1 dimensions.
            ("sensor_health", self._evaluate_sensor_health_dimension),
            ("camera_stuck", self._evaluate_camera_stuck_dimension),
            # OC-STUCK-SENSOR-GENERALIZE-1 Rev 3 — never-fires detector.
            # Companion to camera_stuck (stuck-ON) and room-level P22
            # (coordinator.py); covers the "pinned OFF for a long window"
            # shape neither of those sees. Shares the SENSOR_HEALTH
            # dimension so `_filter_repeat_sensor_health` and the NM
            # allowlist cover it with no new wiring.
            ("sensor_never_fires",
             self._evaluate_sensor_never_fires_dimension),
            # FRIGATE-FLEET-DARK (Rev 2 D1): fleet-scope camera-input
            # tripwire. Sibling of camera_stuck (stuck-ON vs. gone-dark
            # — disjoint failure modes). Emits via OptimizationFinding
            # with dedup_key=("camera_input_dark", "fleet") so the
            # existing finding → NM pipeline handles the one-shot
            # delivery.
            ("camera_input_dark",
             self._evaluate_camera_input_dark_dimension),
            # CAMERA-SILENT-PRODUCER-TRIPWIRE-1: detector hang (fps frozen
            # while every person sensor stays available). Disjoint from
            # camera_input_dark, which owns the unavailable case.
            ("camera_detector_hung",
             self._evaluate_camera_detector_hung_dimension),
            ("comfort", self._evaluate_comfort_dimension),
            # Phase 3 — room-level.
            ("occupancy_accuracy", self._evaluate_occupancy_accuracy_dimension),
            ("automation_responsiveness",
             self._evaluate_automation_responsiveness_dimension),
            ("config_behavior", self._evaluate_config_behavior_dimension),
            ("energy_efficiency", self._evaluate_energy_efficiency_dimension),
            # Phase 3 — zone-level.
            ("setpoint_compliance",
             self._evaluate_setpoint_compliance_dimension),
            ("vacancy_management",
             self._evaluate_vacancy_management_dimension),
            ("override_frequency",
             self._evaluate_override_frequency_dimension),
            # Phase 3 — house-level.
            ("state_machine_accuracy",
             self._evaluate_state_machine_accuracy_dimension),
            ("security_posture", self._evaluate_security_posture_dimension),
            # v5.3.0 Phase 4 — Prediction-Validation pillar. House-level
            # READ-ONLY reader of existing Bayesian accuracy surfaces; emits
            # advisory (proposed_action=None) findings that flow through the
            # SAME shared batched persist path (no new DB write channel).
            ("prediction_accuracy",
             self._evaluate_prediction_accuracy_dimension),
        )
        # v5.4 D2b — per-evaluator finding tally so we can derive
        # `dimension_verdicts` without re-walking findings. Maps
        # dimension token → list[finding] emitted by THIS evaluator.
        # Failed evaluators go into `_raised_dims` so the verdict is
        # `not_run` (distinguishable from `ok`).
        per_dim_findings: dict[str, list[OptimizationFinding]] = {}
        raised_dims: set[str] = set()
        for name, fn in evaluators:
            # Pre-seed the bucket so dimensions that emit nothing get an
            # explicit `ok` verdict rather than missing from the dict.
            per_dim_findings.setdefault(name, [])
            try:
                # v5.3.0 Phase 4 — evaluators may be sync or async (the
                # Prediction-Accuracy reader awaits a DB-backed predictor
                # method). Detect coroutine returns and await them so all
                # other Phase-1/3 evaluators keep their sync contract.
                result = fn()
                if asyncio.iscoroutine(result):
                    result = await result
                emitted = list(result or [])
                findings.extend(emitted)
                per_dim_findings[name].extend(emitted)
            except Exception as exc:  # noqa: BLE001 — never let one dim kill the cycle
                _LOGGER.warning(
                    "Optimizer evaluator '%s' raised; skipping this dim "
                    "(cycle continues): %s", name, exc, exc_info=True,
                )
                raised_dims.add(name)

        # D5 sentinel — emit one `meta` finding per cycle so silent-failure
        # (no rule ever fires) is distinguishable from "rule ran, no
        # issues". Review D's anti-sentinel-only check expects this row
        # plus real rows; sentinels-only means upstream is broken.
        findings.append(
            OptimizationFinding(
                timestamp=dt_util.utcnow().isoformat(),
                level="house",
                target_id="house",
                dimension=OptimizationDimension.META,
                severity="low",
                confidence=1.0,
                score=100.0,
                description="cycle_ok",
                created_by="tier1",
            )
        )

        # v5.2.2 — bound per-cycle cost. If a pathological dimension
        # emits more rows than the sane cap, truncate (highest-severity
        # first) before persistence so the write queue can't be flooded.
        findings = self._cap_findings(findings)
        # OC-REEMIT-DEDUP fix-up A2 — an on-change finding that CLEARED
        # this cycle drops its cache entry so an identical recurrence
        # re-persists. Run on the full evaluated list (not a persist
        # batch: the skip-path / LLM batches are partial by design).
        self._prune_persist_on_change(findings)

        # Score + (optionally) gate-and-apply each finding. Persistence
        # + signal dispatch are batched to ONE write + ONE signal per
        # cycle (v5.2.2 post-mortem fix for DB write-queue saturation).
        self._update_scoreboard(findings)

        # Boot-storm gate: during the first few cycles or while the
        # house's configured sensors are mostly `unavailable` (cold-boot
        # signature), SKIP persistence + dispatch to keep the write
        # queue free for core URA writes. The META sentinel is still
        # persisted so Review-D's "did the cycle run" diagnostic stays
        # truthful.
        skip_persist, skip_reason = self._should_skip_for_boot_storm(findings)
        self._cycles_since_start += 1

        for finding in findings:
            # CPU-only at L1 Shadow: ``_consider_apply``'s shadow +
            # below-gate branches APPEND to per-cycle buffers (no DB
            # write per finding). v5.2.2 fix-up — previous comment
            # claimed "no DB write inside _consider_apply" but
            # ``_log_activity`` was called per finding, hitting
            # ura_activity_log O(N) times (the SECOND write-flood
            # channel adversarial review caught). Now buffered and
            # drained as AT MOST one summary row per buffer below.
            await self._consider_apply(finding)
            await self._notify_if_severe(finding)

        if skip_persist:
            _LOGGER.info(
                "Optimizer cycle: persistence skipped — %s "
                "(findings=%d held back; META sentinel offered for persist)",
                skip_reason, len(findings),
            )
            # Offer the META sentinel(s) for persistence. Since
            # OC-REEMIT-DEDUP the sentinel is persist-on-change: it lands
            # on the first successful write of a boot and then at most
            # once per OPTIMIZER_SENSOR_HEALTH_REPERSIST_INTERVAL_S, NOT
            # every cycle (`_filter_unchanged_repeats` drops repeats).
            meta_only = [f for f in findings
                         if f.dimension == OptimizationDimension.META]
            await self._persist_findings_batch(meta_only)
            llm_findings: list[OptimizationFinding] = []
            # v5.2.2 fix-up — the skip path must NOT do O(N) activity
            # writes either. Drop the buffered shadow/clamp records
            # (the gate said "skip persistence"); no summary row
            # emitted. This locks in that boot-storm-skip is truly
            # write-quiet on ura_activity_log too.
            self._cycle_shadow_log_buffer.clear()
            self._cycle_clamp_log_buffer.clear()
        else:
            await self._persist_findings_batch(findings)
            # Phase 2 — LLM Tier-2 pass. Runs AFTER Tier-1 so the LLM
            # sees the just-emitted Tier-1 findings in its corpus. The
            # tier internally enforces: configured-entity guard, delta
            # gate, daily premium cap, optional cheap-triage routing.
            # Every LLM finding flows through the SAME ``_consider_apply``
            # chokepoint (no bypass path).
            llm_findings = await self._maybe_run_llm_tier(findings)
            llm_findings = self._cap_findings(llm_findings)
            for finding in llm_findings:
                # `_consider_apply` already ran inside the LLM tier;
                # only notify here. Persistence batched below.
                await self._notify_if_severe(finding)
            await self._persist_findings_batch(llm_findings)
            # v5.2.2 fix-up — drain the per-cycle activity buffers as
            # AT MOST one summary row each (shadow + clamp). Preserves
            # operator observability ("the optimizer advised N shadow
            # findings this cycle") at O(1) DB cost regardless of N.
            await self._flush_cycle_activity_summaries()

        # ONE signal dispatch per cycle (replaces the per-finding
        # SIGNAL_OPTIMIZER_FINDING_EMITTED fan-out that triggered
        # websocket backpressure in the v5.2.1 incident). The ~35
        # per-room / optimizer sensors that subscribe re-read coordinator
        # state on any payload (they ignore payload contents — verified
        # at sensor.py:13637, 13858), so a single fire is sufficient.
        self._dispatch_findings_updated_signal()

        # v5.11.0 D3 — apply cap ONCE MORE on the merged list. Tier-1 and
        # LLM tiers each cap independently; the merged list can peak at
        # 2×cap = 200 in pathological cycles. Cap-of-caps enforces the
        # single global bound on ``_last_findings``.
        all_findings = self._cap_findings(list(findings) + list(llm_findings))
        self._last_findings = all_findings
        # OPT-META-BOOT-TRANSIENT-1 Review-A M-1 fix-up (2026-08-15):
        # drop the boot-seed snapshot as soon as the first real cycle
        # has completed — regardless of whether it produced findings.
        # `_last_findings` is (re)assigned unconditionally above, so a
        # healthy zero-finding cycle would otherwise let a fresh RAM
        # cache of `[]` fall through to the (now stale) seed in
        # `_assemble_corpus`. One-shot clear bounds staleness to at
        # most the pre-first-cycle window.
        if not self._boot_findings_seed_cleared:
            self._boot_findings_seed = []
            self._boot_findings_seed_cleared = True
        # v5.11.0 D1 — decrement notify-dedup TTLs ONCE per cycle.
        # Previously (v4.7.36 A2) the decrement ran INSIDE
        # ``_notify_if_severe`` — per-finding — which collapsed the
        # intended 12-cycle window to 1.2 cycles in high-severity cycles.
        # Now it decrements exactly once per cycle regardless of finding
        # count. See MED-3 in PLANNING_audit_optimization_coordinator.md.
        # v5.11.0 F1 (MED-1 fix-up): also skip the decrement for dedup
        # keys we set THIS cycle (see ``_notify_if_severe``). Otherwise a
        # freshly-set key gets one free cycle burned off the intended
        # 12-cycle window on the very cycle it was recorded.
        self._decrement_notify_dedup_ttls()
        self._last_evaluation_iso = dt_util.utcnow().isoformat()
        # v5.4 D2b — compute per-dimension verdicts from this cycle's
        # findings. Result keyed by dimension token; value derived from
        # highest-severity finding produced (no findings → ok; raised
        # evaluator → not_run).
        self._last_dimension_verdicts = self._compute_dimension_verdicts(
            per_dim_findings, raised_dims,
        )
        # v5.4 D2a — render the cycle reasoning text + proposed-actions
        # snapshot for the OptimizerReasoningSensor. Cycle-bounded:
        # truncated/capped so the recorder doesn't bloat.
        (
            self._last_cycle_summary,
            self._last_cycle_actions_proposed,
        ) = self._render_cycle_reasoning(all_findings)
        # v5.4 D2d — run the shadow-accuracy validator: walk findings
        # whose predicted_effect was set ≥ OBSERVE_DELAY ago and populate
        # observed_effect. Best-effort: a single match-check raising must
        # not blackhole the cycle (mirrors A1 evaluator pattern).
        # v5.11.0 F2 (fix-up): validator MUST run BEFORE the sample
        # persist so the samples it buffers this cycle land in the same
        # DAO call. Previously the persist ran first, adding a one-cycle
        # lag between validator output and DB row.
        try:
            self._run_shadow_accuracy_validator()
        except Exception:  # noqa: BLE001 — defensive
            _LOGGER.debug(
                "Optimizer shadow-accuracy validator raised; ignoring",
                exc_info=True,
            )
        # v5.11.0 D2 — batched persistence of shadow-accuracy samples.
        # Gated by the D9 tripwire; single DAO call per cycle.
        # v5.11.0 F2 (fix-up): boot-storm-skip cycles MUST be write-quiet
        # on this channel too — mirror the activity-buffer treatment.
        # Drop-and-clear so the buffer can't accumulate across skips
        # and then over-write on the first non-skip cycle.
        if skip_persist:
            self._pending_shadow_samples.clear()
        else:
            try:
                await self._persist_shadow_samples_batch()
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "Optimizer: shadow-sample batch persist raised",
                    exc_info=True,
                )
        return all_findings

    # ------------------------------------------------------------------
    # v5.4 D2 — observability helpers (verdicts, reasoning, shadow accuracy)
    # ------------------------------------------------------------------

    # Severity → verdict token mapping (D2b).
    _SEVERITY_VERDICT_MAP = {
        "low": "advisory",
        "medium": "degraded",
        "high": "critical",
        "critical": "critical",
    }

    @property
    def dry_run_veto_count(self) -> int:
        """Public read-only view for the OC reasoning sensor (D2a).

        Returns the current count of pending vetoes recorded on the
        intent broker. The broker ages out stale entries on each
        await/evict pass, so this is a near-realtime gauge.
        """
        try:
            return len(self.broker._pending_vetoes)
        except Exception:  # noqa: BLE001
            return 0

    def _compute_dimension_verdicts(
        self,
        per_dim_findings: dict[str, list[OptimizationFinding]],
        raised_dims: set[str],
    ) -> dict[str, str]:
        """Derive `dimension_verdicts` for D2b.

        For each dimension that ran this cycle:
          - evaluator raised → `not_run`
          - no findings emitted → `ok`
          - highest severity ∈ severity-verdict map → `advisory` /
            `degraded` / `critical`

        Unknown severity is mapped to `advisory` (conservative).
        """
        verdicts: dict[str, str] = {}
        severity_rank = {"low": 1, "medium": 2, "high": 3, "critical": 4}
        for dim, dim_findings in per_dim_findings.items():
            # v5.11.0 D5 — mark stub dimensions with an explicit `stub`
            # verdict so operators inspecting `dimension_verdicts` don't
            # see silent `ok` on dims that were never actually built.
            # Kept in the map so the presence of stubs stays visible;
            # display filtering happens on the reasoning sensor.
            if dim in OPTIMIZER_STUB_DIMENSIONS:
                verdicts[dim] = "stub"
                continue
            if dim in raised_dims:
                verdicts[dim] = "not_run"
                continue
            if not dim_findings:
                verdicts[dim] = "ok"
                continue
            top_sev = None
            top_rank = -1
            for f in dim_findings:
                sev = getattr(f, "severity", None)
                if not isinstance(sev, str):
                    continue
                rank = severity_rank.get(sev.lower(), 0)
                if rank > top_rank:
                    top_rank = rank
                    top_sev = sev.lower()
            if top_sev is None:
                verdicts[dim] = "ok"
                continue
            verdicts[dim] = self._SEVERITY_VERDICT_MAP.get(
                top_sev, "advisory",
            )
        return verdicts

    def _render_cycle_reasoning(
        self,
        all_findings: list[OptimizationFinding],
    ) -> tuple[str, list[dict]]:
        """Build the plain-English `cycle_summary` + `cycle_actions_proposed`.

        Returns (summary_text, actions_list). Summary is truncated to
        1024 chars; actions list capped at 20 entries (matches the
        existing findings-cap on OptimizerFindingsSensor).
        """
        # Skip the META sentinel — it's bookkeeping noise.
        non_meta = [
            f for f in all_findings
            if str(f.dimension) != "meta"
        ]
        if not non_meta:
            return "cycle_ok — no findings", []
        # Count by severity for the headline.
        sev_counts: dict[str, int] = {}
        for f in non_meta:
            sev = (getattr(f, "severity", "low") or "low").lower()
            sev_counts[sev] = sev_counts.get(sev, 0) + 1
        # Per-dimension one-liner: "<dim>: <count> finding(s), highest=<sev>".
        by_dim: dict[str, list[OptimizationFinding]] = {}
        for f in non_meta:
            by_dim.setdefault(str(f.dimension), []).append(f)
        lines: list[str] = []
        # Headline.
        total = len(non_meta)
        headline_parts = [f"cycle ok — {total} finding(s)"]
        for sev in ("critical", "high", "medium", "low"):
            if sev in sev_counts:
                headline_parts.append(f"{sev_counts[sev]} {sev}")
        lines.append(", ".join(headline_parts))
        # B-LOW-1: reuse the same severity_rank map _compute_dimension_verdicts
        # uses (single source of truth for severity ordering).
        severity_rank = {"low": 1, "medium": 2, "high": 3, "critical": 4}
        for dim, dim_findings in sorted(by_dim.items()):
            severities = [
                (getattr(f, "severity", "low") or "low").lower()
                for f in dim_findings
            ]
            highest = max(severities, key=lambda s: severity_rank.get(s, 0))
            lines.append(
                f"{dim}: {len(dim_findings)} finding(s), highest={highest}",
            )
        summary = "\n".join(lines)[:1024]
        # Cycle-actions snapshot — only entries with a proposed_action.
        actions: list[dict] = []
        for f in non_meta:
            if not f.proposed_action:
                continue
            entry = {
                "dimension": str(f.dimension),
                "severity": f.severity,
                "target_id": f.target_id,
                "target_entity": (
                    f.proposed_action.get("target_entity")
                    or f.proposed_action.get("entity_id")
                ),
                "action": (
                    f.proposed_action.get("service")
                    or f.proposed_action.get("action")
                ),
                "outcome": f.applied_outcome,
                "predicted_effect": f.predicted_effect,
            }
            actions.append(entry)
            if len(actions) >= 20:
                break
        return summary, actions

    def _run_shadow_accuracy_validator(self) -> None:
        """v5.4 D2d — walk `_last_findings` and populate observed_effect.

        Scope: SHADOW-outcome findings only (filter on applied_outcome ==
        OPTIMIZER_OUTCOME_SHADOW). Targets COMFORT + OCCUPANCY_ACCURACY
        dimensions for v1 (clean oracles); other dimensions emit
        observed_effect={"match": None, "evidence": "unscorable"} so
        the Pillar-4 prediction_accuracy reader does NOT collide with
        this one (filtered out from the % calc).

        Match policy (v1):
          - COMFORT: predicted_effect.predicted_direction == "toward_target";
            observed iff room temperature has moved toward target since the
            predicted_effect was recorded. Read-only check; tolerant of
            missing surfaces (→ match=None).
          - OCCUPANCY_ACCURACY: predicted_effect.predicted_recovery is
            scored "did the flagged occupancy sensor change state at least
            once since the prediction was recorded" — also tolerant.

        Population rule: only operate on findings whose timestamp is at
        least `OPTIMIZER_SHADOW_OBSERVE_DELAY_S` in the past, so the
        observation window is meaningful. Updates `_shadow_accuracy_samples`
        and recomputes the rolling pct + status.
        """
        from ..const import (
            OPTIMIZER_OUTCOME_SHADOW,
            OPTIMIZER_SHADOW_OBSERVE_DELAY_S,
            OPTIMIZER_SHADOW_ACCURACY_MIN_SAMPLES,
            OPTIMIZER_SHADOW_ACCURACY_WINDOW_DAYS,
        )
        now = dt_util.utcnow()
        # Normalize to aware UTC: dt_util.utcnow() returns aware in
        # production but some test harnesses substitute datetime.utcnow
        # (naive). Coercing here once means EVERY downstream comparison
        # against parsed `ts` is naive-safe.
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        cutoff = now - timedelta(seconds=OPTIMIZER_SHADOW_OBSERVE_DELAY_S)
        # v1 scorable dimensions.
        scorable = {"comfort", "occupancy_accuracy"}
        # B-MED-1: distinguish "no samples yet" (warming_up) from
        # "oracle wired but reading nothing" (no_observable_data). The
        # latter means the oracle was invoked against scorable findings
        # but every result was inconclusive (match=None) — typically the
        # phantom-surface failure mode B-HIGH-1 was about. We count
        # scorable findings actually evaluated and the subset whose
        # oracle returned match=None.
        scorable_evaluated = 0
        scorable_inconclusive = 0
        for finding in self._last_findings:
            if finding.applied_outcome != OPTIMIZER_OUTCOME_SHADOW:
                continue
            if finding.predicted_effect is None:
                continue
            if finding.observed_effect is not None:
                continue
            try:
                ts = datetime.fromisoformat(finding.timestamp)
                if ts.tzinfo is None:
                    # Normalize naive → aware UTC so cutoff comparison
                    # (always aware via dt_util.utcnow()) never mixes
                    # offset-naive and offset-aware datetimes. Matches
                    # the rest of the optimizer's timestamp discipline.
                    ts = ts.replace(tzinfo=timezone.utc)
            except (ValueError, TypeError):
                continue
            if ts > cutoff:
                # Too recent to score; wait another cycle.
                continue
            dim_str = str(finding.dimension)
            if dim_str not in scorable:
                # Unscorable in v1 — record explicitly so the rolling %
                # calc can skip; this also avoids colliding with the
                # Pillar-4 reader on the same observed_effect slot.
                finding.observed_effect = {
                    "match": None,
                    "evidence": "unscorable",
                    "observed_at": now.isoformat(),
                }
                continue
            try:
                match, evidence = self._score_shadow_finding(finding)
            except Exception:  # noqa: BLE001 — best-effort
                _LOGGER.debug(
                    "Shadow-accuracy match check raised on %s",
                    finding.dedup_key, exc_info=True,
                )
                continue
            finding.observed_effect = {
                "match": match,
                "evidence": evidence,
                "observed_at": now.isoformat(),
            }
            scorable_evaluated += 1
            if match is None:
                scorable_inconclusive += 1
            else:
                # v5.11.0 D2 — upgrade sample shape to 4-tuple:
                # (ts_iso, dimension, target_id, matched). Enables per-
                # dimension accuracy for promotion_readiness (D6).
                _tgt = finding.target_id or ""
                sample = (
                    now.isoformat(), dim_str, _tgt, bool(match),
                )
                self._shadow_accuracy_samples.append(sample)
                # v5.11.0 D2 — also buffer for batched DB persistence.
                # Defensive: test harnesses may instantiate the coord
                # without going through ``__init__`` (mocked instance),
                # in which case _pending_shadow_samples is absent —
                # skip persistence buffering rather than crash.
                if hasattr(self, "_pending_shadow_samples"):
                    self._pending_shadow_samples.append(sample)
        # Prune samples older than the window.
        window_cutoff = now - timedelta(
            days=OPTIMIZER_SHADOW_ACCURACY_WINDOW_DAYS,
        )
        kept: list = []
        for sample in self._shadow_accuracy_samples:
            # v5.11.0 D2 — supports both legacy (ts, matched) and new
            # (ts, dim, target, matched) shape after restore-from-DB
            # migrates old rows on first cycle.
            if isinstance(sample, tuple) and len(sample) == 4:
                ts_iso = sample[0]
            elif isinstance(sample, tuple) and len(sample) == 2:
                ts_iso = sample[0]
            else:
                continue
            try:
                ts = datetime.fromisoformat(ts_iso)
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                if ts >= window_cutoff:
                    kept.append(sample)
            except (ValueError, TypeError):
                continue
        # v5.11.0 D2 — hard cap on in-memory sample list.
        if len(kept) > OPTIMIZER_SHADOW_SAMPLE_MAX_ROWS:
            kept = kept[-OPTIMIZER_SHADOW_SAMPLE_MAX_ROWS:]
        self._shadow_accuracy_samples = kept
        total = len(self._shadow_accuracy_samples)
        if total < OPTIMIZER_SHADOW_ACCURACY_MIN_SAMPLES:
            self._last_shadow_accuracy_pct = None
            # B-MED-1: surface oracle-wired-but-inert via a distinct
            # token so a future regression of the B-HIGH-1 "phantom
            # surface" class is observable (sentinel-only is not
            # "warming up"). Heuristic: if every scorable finding this
            # cycle returned inconclusive AND we have at least one such
            # finding, the oracle is wired but reading nothing.
            if (
                scorable_evaluated > 0
                and scorable_inconclusive == scorable_evaluated
            ):
                self._last_shadow_accuracy_status = "no_observable_data"
            else:
                self._last_shadow_accuracy_status = "warming_up"
            return
        # v5.11.0 D2 — support both legacy 2-tuple and new 4-tuple shapes.
        matches = 0
        for s in self._shadow_accuracy_samples:
            if len(s) == 4 and s[3]:
                matches += 1
            elif len(s) == 2 and s[1]:
                matches += 1
        self._last_shadow_accuracy_pct = round(100.0 * matches / total, 1)
        self._last_shadow_accuracy_status = "ready"

    def _score_shadow_finding(
        self,
        finding: OptimizationFinding,
    ) -> tuple[bool | None, str]:
        """Per-dimension oracle for the shadow validator (D2d v1).

        Returns (match, evidence). `match=None` indicates an inconclusive
        observation (missing data); the caller still records
        observed_effect but does NOT count it toward the rolling %.
        """
        dim_str = str(finding.dimension)
        target_id = finding.target_id or ""
        # COMFORT: scored against room temperature movement toward target.
        # We have no historical-temp series here without a DB call, so
        # the v1 oracle is conservative: scored True iff a current
        # in-room temp sensor reads inside the comfort band, else False.
        # `match=None` when no sensor surface is readable.
        if dim_str == "comfort":
            return self._score_comfort_shadow(finding, target_id)
        if dim_str == "occupancy_accuracy":
            return self._score_occupancy_shadow(finding, target_id)
        return None, "unscorable"

    def _find_room_entry_by_target(self, target_id: str):
        """Resolve a finding's ``target_id`` back to the room ConfigEntry.

        Findings emitted by the Comfort / Occupancy evaluators set
        ``target_id = self._room_name(entry)`` (see ``_evaluate_comfort_dimension``
        / ``_evaluate_occupancy_accuracy_dimension``). Re-using the same
        ``_iter_room_entries`` + ``_room_name`` pair as the producers keeps
        the shadow oracle wired to the SAME production surface, not a
        fabricated room-coordinator dict.
        """
        if not target_id:
            return None
        try:
            for entry in self._iter_room_entries():
                if self._room_name(entry) == target_id:
                    return entry
        except Exception:  # noqa: BLE001
            return None
        return None

    def _score_comfort_shadow(
        self,
        finding: OptimizationFinding,
        target_id: str,
    ) -> tuple[bool | None, str]:
        """v1 COMFORT oracle: did the flagged out-of-band condition resolve?

        Coherent shadow semantics (P2-HIGH-1 fix-up pass 2):

        - The COMFORT producer fires the finding ONLY when the room temp
          left its PER-ROOM band ``_read_per_room_comfort(entry)`` (default
          [68,76] from const.py:888-889) and carries that band on the
          finding as ``payload["bounds"] = [min, max]``
          (see ``_evaluate_comfort_dimension`` ~:1602).
        - The oracle re-reads the room temperature later and reports:
            * ``True``  — temperature is back INSIDE the finding's own band
              (the flagged condition RESOLVED).
            * ``False`` — temperature is still OUTSIDE the finding's own
              band (the flagged condition PERSISTED).
            * ``None``  — inconclusive: missing/malformed bounds payload,
              missing/unreadable temp sensor, or no room entry. We do
              NOT fall back to a wider default band, because the previous
              hardcoded ``[65, 80]`` band strictly contained the producer
              band and turned every out-of-band finding into a "match"
              (degenerate near-always-True oracle).

        Drives the SAME reader the Comfort evaluator uses to emit the
        finding in the first place — ``_iter_room_entries`` → curated
        ``CONF_TEMPERATURE_SENSOR`` → ``_state_value``.
        """
        try:
            entry = self._find_room_entry_by_target(target_id)
            if entry is None:
                return None, "room_entry_missing"
            # Pull the producer's own band off the finding payload —
            # NOT a hardcoded fallback (would degenerate again).
            bounds = None
            try:
                payload = finding.payload or {}
                if isinstance(payload, dict):
                    bounds = payload.get("bounds")
            except Exception:  # noqa: BLE001
                bounds = None
            if (
                not isinstance(bounds, (list, tuple))
                or len(bounds) != 2
            ):
                return None, "no_bounds_in_payload"
            try:
                band_min = float(bounds[0])
                band_max = float(bounds[1])
            except (TypeError, ValueError):
                return None, "malformed_bounds_in_payload"
            if band_max <= band_min:
                return None, "malformed_bounds_in_payload"
            merged = {**(entry.data or {}), **(entry.options or {})}
            temp_eid = merged.get(CONF_TEMPERATURE_SENSOR)
            if not temp_eid:
                return None, "no_temperature_sensor_configured"
            st = self._state_value(temp_eid)
            if st is None:
                return None, "no_temperature_reading"
            try:
                temp = float(st.state)
            except (TypeError, ValueError):
                return None, "no_temperature_reading"
            in_band = band_min <= temp <= band_max
            if in_band:
                return True, (
                    f"temp={temp}_resolved_within_"
                    f"[{band_min},{band_max}]"
                )
            return False, (
                f"temp={temp}_persisted_outside_"
                f"[{band_min},{band_max}]"
            )
        except Exception:  # noqa: BLE001
            return None, "exception"

    def _score_occupancy_shadow(
        self,
        finding: OptimizationFinding,
        target_id: str,
    ) -> tuple[bool | None, str]:
        """v1 OCCUPANCY_ACCURACY oracle: did the flagged provenance
        disagreement resolve?

        Coherent shadow semantics (P2-MED-1 fix-up pass 2):

        - The OCCUPANCY_ACCURACY producer fires when motion/mmwave is ON
          but ALL curated occupancy sensors report OFF (a provenance
          disagreement claiming "someone is there but occupancy sensors
          don't see them"). It carries
          ``payload = {"occupancy_ids": [...], "signal_ids": [...]}``
          (see ``_evaluate_occupancy_accuracy_dimension`` ~:1796).
        - The oracle re-reads the SAME ids later and reports:
            * ``True``  — at least one occupancy sensor now reports ON
              (the claim matches reality / disagreement RESOLVED), OR
              the motion/mmwave signal has cleared (the trigger that
              raised the disagreement no longer holds).
            * ``False`` — motion/mmwave still ON AND every occupancy
              sensor still OFF (the same disagreement PERSISTED).
            * ``None``  — inconclusive: no payload ids, no room entry,
              or all sensors unavailable. The previous implementation
              returned True on ANY live read, which measured "sensors
              alive," not "claim resolved" — making False unreachable.

        Drives the SAME reader the occupancy-accuracy evaluator uses
        (``CONF_OCCUPANCY_SENSORS`` / ``CONF_MOTION_SENSORS`` /
        ``CONF_MMWAVE_SENSORS`` via ``_iter_room_entries`` +
        ``_state_value``).
        """
        try:
            # Prefer the ids the producer captured on the finding —
            # this scores the SAME claim that was raised, not whatever
            # the room is configured with now.
            payload = finding.payload if isinstance(
                finding.payload, dict
            ) else {}
            occ_ids: list[str] = []
            sig_ids: list[str] = []
            p_occ = payload.get("occupancy_ids")
            p_sig = payload.get("signal_ids")
            if isinstance(p_occ, list):
                occ_ids = [v for v in p_occ if isinstance(v, str)]
            if isinstance(p_sig, list):
                sig_ids = [v for v in p_sig if isinstance(v, str)]
            # Fall back to current room config when payload was thin
            # (older findings without the producer ids). Still drives
            # the production reader path.
            if not occ_ids or not sig_ids:
                entry = self._find_room_entry_by_target(target_id)
                if entry is None:
                    return None, "room_entry_missing"
                merged = {**(entry.data or {}), **(entry.options or {})}
                if not occ_ids:
                    val_occ = merged.get(CONF_OCCUPANCY_SENSORS)
                    if isinstance(val_occ, list):
                        occ_ids = [
                            v for v in val_occ if isinstance(v, str)
                        ]
                    elif isinstance(val_occ, str) and val_occ:
                        occ_ids = [val_occ]
                if not sig_ids:
                    for key in (CONF_MOTION_SENSORS, CONF_MMWAVE_SENSORS):
                        val = merged.get(key)
                        if isinstance(val, list):
                            sig_ids.extend(
                                [v for v in val if isinstance(v, str)]
                            )
                        elif isinstance(val, str) and val:
                            sig_ids.append(val)
            if not occ_ids:
                return None, "no_occupancy_sensors_configured"

            # Did occupancy now agree (any ON) → disagreement resolved.
            occ_any_on = False
            occ_any_reading = False
            for eid in occ_ids:
                st = self._state_value(eid)
                if st is None:
                    continue
                state_str = str(st.state).lower()
                if state_str in ("unavailable", "unknown", ""):
                    continue
                occ_any_reading = True
                if state_str in ("on", "true", "occupied"):
                    occ_any_on = True
                    break
            if not occ_any_reading:
                return None, "occupancy_unavailable"
            if occ_any_on:
                return True, "occupancy_now_on_disagreement_resolved"

            # Occupancy still all off — check whether the motion/mmwave
            # trigger that raised the finding is still firing.
            sig_any_on = False
            sig_any_reading = False
            for eid in sig_ids:
                st = self._state_value(eid)
                if st is None:
                    continue
                state_str = str(st.state).lower()
                if state_str in ("unavailable", "unknown", ""):
                    continue
                sig_any_reading = True
                if state_str in ("on", "true", "occupied"):
                    sig_any_on = True
                    break
            if not sig_any_reading:
                # Motion/mmwave gone → the trigger condition no longer
                # holds; treat as resolved (the disagreement is moot).
                return True, "signal_cleared_disagreement_moot"
            if not sig_any_on:
                return True, "signal_now_off_disagreement_moot"
            # Motion still on, occ still all off — disagreement persisted.
            return False, "motion_on_occupancy_off_persisted"
        except Exception:  # noqa: BLE001
            return None, "exception"

    async def _maybe_run_llm_tier(
        self, tier1_findings: list[OptimizationFinding],
    ) -> list[OptimizationFinding]:
        """Run the Phase-2 LLM tier when configured.

        Returns the list of LLM-emitted findings (already routed through
        the chokepoint). Empty list when no LLM task entity is
        configured / delta gate skips / daily cap reached / response
        malformed.
        """
        try:
            if self._llm_tier is None:
                from .optimization_llm import OptimizationLLMTier
                self._llm_tier = OptimizationLLMTier(self.hass, self)
            return await self._llm_tier.run_cycle(tier1_findings) or []
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning(
                "OptimizationLLMTier cycle failed: %s", exc, exc_info=True,
            )
            return []

    # ------------------------------------------------------------------
    # Substrate readers
    # ------------------------------------------------------------------

    def _iter_room_entries(self):
        """Yield ConfigEntry objects for ENTRY_TYPE_ROOM, guarded for tests."""
        try:
            entries = self.hass.config_entries.async_entries(DOMAIN)
        except Exception:  # noqa: BLE001
            return
        for entry in entries or []:
            try:
                if entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ROOM:
                    yield entry
            except Exception:  # noqa: BLE001
                continue

    def _read_per_room_comfort(self, entry) -> dict:
        """Return ``{min, max, hum_max}`` for a room — D6 helper.

        Precedence: ``entry.options[key]`` → ``entry.data[key]`` → module
        constant fallback. The Comfort rule calls this exclusively; it
        never reads the module constants directly.
        """
        opts = getattr(entry, "options", {}) or {}
        data = getattr(entry, "data", {}) or {}

        def _pick(key, fallback):
            if key in opts and opts[key] is not None:
                return opts[key]
            if key in data and data[key] is not None:
                return data[key]
            return fallback

        return {
            "min": float(_pick(CONF_COMFORT_TEMP_MIN, COMFORT_TEMP_MIN)),
            "max": float(_pick(CONF_COMFORT_TEMP_MAX, COMFORT_TEMP_MAX)),
            "hum_max": float(_pick(
                CONF_COMFORT_HUMIDITY_MAX, COMFORT_HUMIDITY_MAX,
            )),
        }

    def _room_name(self, entry) -> str:
        try:
            return (
                entry.data.get("room_name")
                or entry.data.get("name")
                or entry.entry_id
            )
        except Exception:  # noqa: BLE001
            return getattr(entry, "entry_id", "unknown")

    def _state_value(self, entity_id: str):
        if not entity_id:
            return None
        try:
            st = self.hass.states.get(entity_id)
            if st is None:
                return None
            return st
        except Exception:  # noqa: BLE001
            return None

    # ------------------------------------------------------------------
    # HVAC sibling lookups (A-CRIT-1 / A-CRIT-2)
    # ------------------------------------------------------------------

    def _get_hvac_coordinator(self):
        """Resolve the HVAC coordinator via the coordinator manager.

        A4 fix-up: CM is authoritative. The legacy
        ``hass.data[DOMAIN]["hvac_coordinator"]`` slot is gated behind the
        ``_optimizer_test_mode`` flag so production cannot read a stale
        injection that would win over the CM-managed coordinator.
        """
        try:
            domain_data = self.hass.data.get(DOMAIN, {}) or {}
            cm = domain_data.get("coordinator_manager")
            if cm is not None:
                coords = getattr(cm, "coordinators", None) or {}
                hvac = coords.get("hvac")
                if hvac is not None:
                    return hvac
            if domain_data.get("_optimizer_test_mode"):
                return domain_data.get("hvac_coordinator")
            return None
        except Exception:  # noqa: BLE001
            return None

    def _get_egress_manager(self):
        """Return the HVAC EgressManager if present, else None (A-CRIT-2)."""
        try:
            hvac = self._get_hvac_coordinator()
            if hvac is None:
                return None
            return getattr(hvac, "egress_manager", None)
        except Exception:  # noqa: BLE001
            return None

    def _zone_id_for_climate_entity(self, climate_entity: str) -> str | None:
        """Best-effort: walk HVAC ZoneManager to find the zone owning this
        climate entity, so A-CRIT-2 can ask the EgressManager if it's paused."""
        if not climate_entity:
            return None
        try:
            hvac = self._get_hvac_coordinator()
            if hvac is None:
                return None
            zm = getattr(hvac, "zone_manager", None)
            if zm is None:
                return None
            for zone_id, zone in (getattr(zm, "zones", {}) or {}).items():
                if getattr(zone, "climate_entity", None) == climate_entity:
                    return zone_id
        except Exception:  # noqa: BLE001
            return None
        return None

    def _is_room_occupied(self, entry) -> bool:
        """Best-effort: any configured occupancy/motion/mmwave sensor is `on`."""
        merged = {**(entry.data or {}), **(entry.options or {})}
        ids: list[str] = []
        for key in (CONF_OCCUPANCY_SENSORS, CONF_MOTION_SENSORS,
                    CONF_MMWAVE_SENSORS):
            val = merged.get(key)
            if isinstance(val, list):
                ids.extend(val)
            elif isinstance(val, str) and val:
                ids.append(val)
        for eid in ids:
            st = self._state_value(eid)
            if st is None:
                continue
            if str(st.state).lower() in ("on", "true", "occupied", "home"):
                return True
        return False

    # ------------------------------------------------------------------
    # Rule engine — Phase 1 dimensions
    # ------------------------------------------------------------------

    def _evaluate_camera_stuck_dimension(self) -> list[OptimizationFinding]:
        """Exterior camera person-detectors pinned ON far past normal.

        CAMERA-STUCK-SENSOR-TRIPWIRE-1. sensor_health cannot catch this —
        it is ROOM-keyed (every one of its 7,970 findings in a month
        targeted a room), so a perimeter camera binary_sensor stuck ON is
        outside its target universe. That is how a 29.5h stuck sensor went
        unnoticed.

        Threshold is derived from a measured distribution (see
        CAMERA_STUCK_ON_THRESHOLD_S), with per-camera overrides so one
        pathological camera cannot set the fleet bound.

        Emits at most ONE finding per camera per stuck episode — the
        `_camera_stuck_fired` latch — so this cannot re-create the
        per-cycle row flood that B2 just removed. The latch clears when
        the sensor goes OFF, so a genuine re-stick alerts again.
        """
        findings: list[OptimizationFinding] = []
        if CAMERA_STUCK_ON_THRESHOLD_S <= 0:
            return findings  # kill switch
        now = dt_util.utcnow()
        try:
            cams = self._exterior_person_sensors()
        except Exception:  # noqa: BLE001
            return findings
        for cam_key, entity_id in cams.items():
            st = self._state_value(entity_id)
            is_on = st is not None and str(st.state).lower() == "on"
            if not is_on:
                self._camera_on_since.pop(cam_key, None)
                self._camera_stuck_fired.discard(cam_key)
                continue
            first = self._camera_on_since.get(cam_key)
            if first is None:
                self._camera_on_since[cam_key] = now
                continue
            if cam_key in self._camera_stuck_fired:
                continue
            threshold = int(
                CAMERA_STUCK_ON_OVERRIDES_S.get(
                    cam_key, CAMERA_STUCK_ON_THRESHOLD_S
                )
            )
            elapsed = (now - first).total_seconds()
            if elapsed < threshold:
                continue
            self._camera_stuck_fired.add(cam_key)
            findings.append(OptimizationFinding(
                timestamp=now.isoformat(),
                level="house",
                target_id=cam_key,
                dimension=OptimizationDimension.SENSOR_HEALTH,
                severity="high",
                confidence=0.95,
                score=0.0,
                description=(
                    f"Exterior camera {cam_key} person detector "
                    f"({entity_id}) has been continuously ON for "
                    f"{elapsed / 3600.0:.1f}h — far past its normal "
                    f"maximum ({threshold}s threshold). Likely a stuck "
                    f"sensor or a frozen detector feed."
                ),
                proposed_action=None,
                payload={
                    "entity_id": entity_id,
                    "camera_key": cam_key,
                    "stuck_seconds": int(elapsed),
                    "threshold_s": threshold,
                },
                dedup_key=("camera_stuck", cam_key),
            ))
        return findings

    # ------------------------------------------------------------------
    # OC-STUCK-SENSOR-GENERALIZE-1 Rev 3 — never-fires evaluator
    # ------------------------------------------------------------------

    def _never_fires_store_key(self) -> str:
        """Rev 3 F5 — single OC-scope Store key for the never-fires blob."""
        return "optimization.sensor_never_fires_last_on_seen"

    async def _never_fires_async_load(self) -> None:
        """Rev 3 F5. Restore the per-entity `{first_seen, last_on_seen,
        unavailable_s}` blob and prune eids no longer in D1 (F3 at load).

        Fail-open on corrupt / missing blob: keep an empty dict and mark
        loaded so the evaluator is not permanently dormant on a bad file.
        Mirrors the `_async_load_stuck_state` posture at coordinator.py.
        """
        try:
            from homeassistant.helpers.storage import Store  # noqa: PLC0415
            self._never_fires_store = Store(
                self.hass,
                version=1,
                key=self._never_fires_store_key(),
            )
            data = await self._never_fires_store.async_load()
        except Exception:  # noqa: BLE001
            _LOGGER.warning(
                "never-fires: Store load failed; continuing with empty "
                "state (fail-open)",
                exc_info=True,
            )
            self._never_fires_state = {}
            self._never_fires_loaded = True
            return
        state: dict[str, dict] = {}
        if isinstance(data, dict):
            for eid, rec in data.items():
                if not isinstance(eid, str) or not isinstance(rec, dict):
                    continue
                state[eid] = {
                    "first_seen": rec.get("first_seen"),
                    "last_on_seen": rec.get("last_on_seen"),
                    "unavailable_s": int(rec.get("unavailable_s") or 0),
                    "unavail_since": rec.get("unavail_since"),
                    "last_persisted": rec.get("last_persisted"),
                }
                # OC-REEMIT-DEDUP (vision rev 6 D1 fix 1) — re-seed the
                # 24h repeat-suppressor key so a restart does NOT
                # re-persist an unchanged never_fires row.
                self._never_fires_seed_persisted_key(
                    eid, rec.get("last_persisted"),
                )
                # Review B B2-R — restore the open-outage stamp into
                # the in-memory map so a sensor that was unavailable
                # when HA stopped keeps its outage clock. HA-down time
                # is DELIBERATELY counted as unavailable (conservative:
                # the never-fires detector is an advisory alarm and we
                # prefer not to raise a false HIGH finding after a
                # multi-day outage spanning restarts — the alternative,
                # re-stamping to now on load, charges only the segment
                # after the restart and emits a false finding).
                stamp_iso = rec.get("unavail_since")
                if isinstance(stamp_iso, str) and stamp_iso:
                    try:
                        parsed = dt_util.parse_datetime(stamp_iso)
                    except Exception:  # noqa: BLE001
                        parsed = None
                    if parsed is not None:
                        self._never_fires_last_unavail_at[eid] = parsed
        # Rev 3 F3 + review B B1 — prune by CONFIGURED membership, not
        # by current state presence. At OC setup time (very early in
        # URA entry setup, before Frigate/Protect have published their
        # entities) `_watched_raw_sensors` returns a camera-free dict,
        # so a camera record restored from the Store would be pruned
        # here and rebuilt with `first_seen=now` after Frigate loads.
        # With ~16 restarts/week the 7d horizon would never elapse for
        # cameras and the plan's motivating case
        # (CAMERA-ZERO-FIRE-DETECTORS-1) could never fire. Use the
        # config-only resolver for prune.
        try:
            configured = self._configured_watched_eids()
        except Exception:  # noqa: BLE001
            configured = set()
        if configured:
            for eid in list(state):
                if eid not in configured:
                    state.pop(eid, None)
        self._never_fires_state = state
        self._never_fires_loaded = True
        _LOGGER.info(
            "never-fires: restored %d entries from Store", len(state),
        )

    def _never_fires_payload_provider(self) -> dict:
        """Rev 3 F4 — callable passed to `Store.async_delay_save`; HA
        invokes it at flush time so the persisted snapshot is the
        freshest state at that moment (not schedule time)."""
        return {
            eid: {
                "first_seen": rec.get("first_seen"),
                "last_on_seen": rec.get("last_on_seen"),
                "unavailable_s": int(rec.get("unavailable_s") or 0),
                # Review B B2-R — persist the open-outage stamp so a
                # restart mid-outage doesn't lose the pre-restart time.
                "unavail_since": rec.get("unavail_since"),
                # OC-REEMIT-DEDUP — restart-safe 24h repeat-suppressor.
                "last_persisted": rec.get("last_persisted"),
            }
            for eid, rec in self._never_fires_state.items()
        }

    @staticmethod
    def _never_fires_persisted_key(eid: str) -> tuple:
        """The `_sensor_health_last_persisted` key for a never_fires row
        (must match `_filter_repeat_sensor_health`'s keying)."""
        return (str(("sensor_never_fires", eid)), "never_fires")

    def _never_fires_seed_persisted_key(self, eid: str, iso) -> None:
        """OC-REEMIT-DEDUP — restore a persisted last-row stamp into the
        RAM repeat-suppressor. Bad/missing stamp = no seed (fail-open:
        the row re-persists once, the pre-fix behaviour)."""
        if not isinstance(iso, str) or not iso:
            return
        try:
            parsed = dt_util.parse_datetime(iso)
        except Exception:  # noqa: BLE001
            parsed = None
        if parsed is None:
            return
        self._sensor_health_last_persisted[
            self._never_fires_persisted_key(eid)
        ] = parsed

    def _never_fires_schedule_save(self) -> None:
        """Rev 3 F4 — whole-blob `async_delay_save`, 120s debounce.

        Called from the listener on every observed transition and from
        the evaluator when `first_seen` is first written for a brand-
        new eid. HA coalesces concurrent calls into one scheduled flush;
        a clean HA stop forces the pending save.
        """
        store = self._never_fires_store
        if store is None:
            return
        try:
            store.async_delay_save(
                self._never_fires_payload_provider,
                SENSOR_NEVER_FIRES_PERSIST_DEBOUNCE_S,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "never-fires: schedule save failed", exc_info=True,
            )

    @callback
    def _on_never_fires_state_change(self, event) -> None:
        """Rev 3 F7 listener (review A HIGH #2 + SHOULD #8) — maintain
        `last_on_seen` and `unavailable_s`.

        Semantics:
          - A GENUINE off->on transition (old_state == "off") resets the
            horizon clock: ``last_on_seen = now`` AND ``unavailable_s = 0``
            (review A HIGH #2 — the fraction gate is "unavailable time
            SINCE the clock last reset", not cumulative lifetime).
            A rejoin (unavailable->on) does NOT count (review A SHOULD
            #8); the eid just came back online, it hasn't fired yet.
          - unavailable->available transitions accrue the delta into
            `unavailable_s`.
          - Also pops any matching `_sensor_health_last_persisted` key
            on a genuine ON so a re-silence within 24h of recovery
            persists a row (Rev 2 M2).
        """
        try:
            data = getattr(event, "data", None) or {}
            eid = data.get("entity_id")
            if not isinstance(eid, str) or not eid:
                return
            new = data.get("new_state")
            old = data.get("old_state")
            new_state = (
                str(new.state).lower()
                if new is not None and getattr(new, "state", None) is not None
                else "unknown"
            )
            old_state = (
                str(old.state).lower()
                if old is not None and getattr(old, "state", None) is not None
                else None
            )
            # Review B B6 — membership check against the subscribed
            # set is O(1) and avoids calling `_watched_raw_sensors()`
            # on every spurious event (which would re-run the full
            # config enumeration + registry lookups per event). Events
            # for eids we don't subscribe to can't legally fire this
            # callback, but defensive-return handles racy edge cases.
            if eid not in self._never_fires_subscribed:
                return
            rec = self._never_fires_state.get(eid)
            if rec is None:
                rec = {
                    "first_seen": dt_util.utcnow().isoformat(),
                    "last_on_seen": None,
                    "unavailable_s": 0,
                }
                self._never_fires_state[eid] = rec
            now = dt_util.utcnow()
            unavail = {"unavailable", "unknown"}
            # INTO unavailable: stamp.
            if new_state in unavail and (
                old_state is None or old_state not in unavail
            ):
                self._never_fires_last_unavail_at[eid] = now
                # Review B B2-R — mirror the stamp onto the Store
                # record so a restart mid-outage can restore it.
                rec["unavail_since"] = now.isoformat()
            # OUT OF unavailable (rejoin): accrue delta. This does NOT
            # count as the sensor firing (SHOULD #8).
            if new_state not in unavail and old_state in unavail:
                stamp = self._never_fires_last_unavail_at.pop(eid, None)
                if stamp is not None:
                    delta = max(0, int((now - stamp).total_seconds()))
                    rec["unavailable_s"] = int(
                        rec.get("unavailable_s") or 0
                    ) + delta
                # Review B B2-R — clear the persisted open-outage stamp.
                rec["unavail_since"] = None
            # Genuine off->on firing event: reset clock and discharge.
            # Review A SHOULD #8 — only off->on; a rejoin
            # (unavailable->on) is NOT a firing.
            if new_state == "on" and old_state == "off":
                rec["last_on_seen"] = now.isoformat()
                # Review A HIGH #2 — reset the availability counter so
                # the fraction gate measures time SINCE this clock reset.
                rec["unavailable_s"] = 0
                self._never_fires_last_unavail_at.pop(eid, None)
                # Review B B2-R — clear any lingering open-outage stamp
                # so the Store doesn't carry it past a genuine firing.
                rec["unavail_since"] = None
                # Rev 2 M2 — clear the shared 24h-repeat key so a
                # re-silence within 24h of recovery persists a row
                # rather than being suppressed as a repeat.
                prefix = str(("sensor_never_fires", eid))
                for pk in [
                    k for k in self._sensor_health_last_persisted
                    if isinstance(k, tuple) and k and k[0] == prefix
                ]:
                    self._sensor_health_last_persisted.pop(pk, None)
                # OC-REEMIT-DEDUP — and the restart-safe copy.
                rec["last_persisted"] = None
            # Review B B3 — mark dirty; the evaluator (every 5 min)
            # schedules the delay-save. Previously each listener
            # transition scheduled a 120s trailing debounce, so under
            # steady event load the save kept getting pushed out and a
            # crash lost hours of accrual.
            self._never_fires_dirty = True
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "never-fires: state-change listener failed", exc_info=True,
            )

    def _never_fires_resubscribe(self) -> None:
        """Review A HIGH #3 + review B B1/B2/B5 — reconcile the
        state-change subscription with the CONFIGURED D1 universe.

        Called from `async_setup` AND from every evaluator tick so a
        sensor added after setup (options-flow edit, camera whose
        binary_sensor only materialises after Frigate loads — which is
        after OC `async_setup` returns) is subscribed before being
        evaluated.

        Review B B1 — uses the CONFIG-only resolver so camera eids are
        subscribed even before their binary_sensors exist. The
        evaluation path still uses the state-dependent resolver for
        the available-now gate, but the subscription + prune are
        config-based so a 7d horizon can actually elapse for a camera
        across the measured ~16 restarts/week cadence.

        Review B B2 — bootstraps `_never_fires_last_unavail_at` for
        any configured eid currently in `unavailable`/`unknown` with
        no existing mark. Without this, a sensor that was already
        unavailable at subscribe time (e.g. still unavailable after a
        restart during a multi-day outage) never gets stamped, so the
        downtime after subscribe is uncharged and the never-fires
        finding fires falsely once availability returns.

        Keeps `_unsub_listeners` correct across the swap (Bug Class #50).
        """
        try:
            watched = set(self._configured_watched_eids())
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "never-fires: resubscribe configured-set failed",
                exc_info=True,
            )
            return
        if watched == self._never_fires_subscribed:
            # No membership change — still bootstrap the unavail clock
            # for any already-unavailable eid without a mark (handles
            # the first evaluator tick AFTER async_setup, where the
            # subscription may already be present but the eid was
            # unavailable from the start).
            self._never_fires_bootstrap_unavail_clock(watched)
            return
        # Tear down the stale subscription (if any) and drop it from
        # `_unsub_listeners`.
        old = self._never_fires_listener_unsub
        if old is not None:
            try:
                old()
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "never-fires: previous unsub raised", exc_info=True,
                )
            try:
                self._unsub_listeners.remove(old)
            except ValueError:
                pass
            self._never_fires_listener_unsub = None
        if not watched:
            self._never_fires_subscribed = set()
            return
        try:
            unsub = async_track_state_change_event(
                self.hass,
                sorted(watched),  # deterministic for test introspection
                self._on_never_fires_state_change,
            )
            self._never_fires_listener_unsub = unsub
            self._unsub_listeners.append(unsub)
            self._never_fires_subscribed = watched
            _LOGGER.debug(
                "never-fires: subscribed to %d configured eid(s)",
                len(watched),
            )
            # Review B B2 — bootstrap unavailable clock for any newly-
            # subscribed eid that is already unavailable/unknown.
            self._never_fires_bootstrap_unavail_clock(watched)
        except Exception:  # noqa: BLE001
            # Review B LOW — a failed subscription means the detector
            # is silently dead. Warn once so the log carries evidence
            # (per-event noise stays at DEBUG below).
            if not getattr(self, "_never_fires_subscribe_warned", False):
                _LOGGER.warning(
                    "never-fires: resubscribe setup failed; detector "
                    "will not observe sensor transitions",
                    exc_info=True,
                )
                self._never_fires_subscribe_warned = True
            else:
                _LOGGER.debug(
                    "never-fires: resubscribe setup failed (repeat)",
                    exc_info=True,
                )

    def _never_fires_bootstrap_unavail_clock(self, eids) -> None:
        """Review B B2 — if a watched eid is CURRENTLY unavailable /
        unknown and has no `_never_fires_last_unavail_at` stamp, stamp
        now so the eventual rejoin accrues post-subscribe downtime.
        Downtime BEFORE this bootstrap stays uncharged (per spec F1
        HA-down-is-neither); we deliberately do NOT backfill.
        """
        unavail = {"unavailable", "unknown"}
        now = dt_util.utcnow()
        for eid in eids:
            if eid in self._never_fires_last_unavail_at:
                continue
            try:
                st = self._state_value(eid)
            except Exception:  # noqa: BLE001
                continue
            if st is None:
                continue
            state_str = str(getattr(st, "state", "")).lower()
            if state_str in unavail:
                self._never_fires_last_unavail_at[eid] = now
                # Review B B2-R — mirror the stamp onto the Store
                # record so it persists across restarts. The record
                # may not exist yet (first_seen is written by the
                # evaluator on first appearance); seed a minimal one.
                rec = self._never_fires_state.get(eid)
                if rec is None:
                    rec = {
                        "first_seen": now.isoformat(),
                        "last_on_seen": None,
                        "unavailable_s": 0,
                        "unavail_since": now.isoformat(),
                    }
                    self._never_fires_state[eid] = rec
                else:
                    rec["unavail_since"] = now.isoformat()
                self._never_fires_dirty = True

    def _watched_raw_sensors(self) -> dict[str, dict]:
        """Rev 2/3 D1 resolver — raw motion/occupancy sensors URA watches.

        Returns ``{entity_id: {device_class, source, room}}`` across:
          - room configs via ``_iter_room_entries`` (CONF_OCCUPANCY_SENSORS,
            CONF_MOTION_SENSORS, CONF_MMWAVE_SENSORS)
          - perimeter + egress camera person-detectors via
            ``_exterior_person_sensors``

        Rev 2 M1 — URA-aggregate occupancy sensors are filtered via the
        entity registry (``platform == DOMAIN``). Rev 3 F6 — eids with
        no registry entry are INCLUDED with a DEBUG log (not WARN; the
        resolver runs every 5-min tick and WARN would spam config
        noise outside URA's control).

        v1 class scope is ``{motion, occupancy}``: for room inputs the
        class is implicit in the CONF_* key; for cameras the person-
        detector is treated as ``occupancy``. Duplicates across rooms
        keep the first room, logged at DEBUG.
        """
        out: dict[str, dict] = {}
        reg = None
        try:
            from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
            reg = er.async_get(self.hass)
        except Exception:  # noqa: BLE001
            reg = None

        def _consider(eid, source: str, room, device_class: str) -> None:
            if not isinstance(eid, str) or not eid:
                return
            if eid in out:
                _LOGGER.debug(
                    "watched_raw_sensors: duplicate %s already resolved; "
                    "keeping first room",
                    eid,
                )
                return
            # Rev 2 M1 — URA-aggregate filter via entity-registry platform.
            if reg is not None:
                try:
                    entry = reg.async_get(eid)
                except Exception:  # noqa: BLE001
                    entry = None
                if entry is not None and getattr(
                    entry, "platform", None,
                ) == DOMAIN:
                    return
                if entry is None:
                    # Rev 3 F6: unregistered -> include + DEBUG log,
                    # carrying the reason so an operator triaging a
                    # spurious finding can reconstruct the decision.
                    _LOGGER.debug(
                        "watched_raw_sensors: no registry entry for %s; "
                        "including as external",
                        eid,
                    )
            out[eid] = {
                "device_class": device_class,
                "source": source,
                "room": room,
            }

        try:
            for entry in self._iter_room_entries():
                merged = {**(entry.data or {}), **(entry.options or {})}
                room = self._room_name(entry)
                for key, implicit in (
                    (CONF_OCCUPANCY_SENSORS, "occupancy"),
                    (CONF_MOTION_SENSORS, "motion"),
                    (CONF_MMWAVE_SENSORS, "occupancy"),
                ):
                    val = merged.get(key)
                    if isinstance(val, list):
                        for v in val:
                            _consider(v, "room_input", room, implicit)
                    elif isinstance(val, str) and val:
                        _consider(val, "room_input", room, implicit)
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "watched_raw_sensors: room enumeration failed",
                exc_info=True,
            )

        try:
            for _cam_key, eid in self._exterior_person_sensors().items():
                _consider(eid, "perimeter_camera", None, "occupancy")
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "watched_raw_sensors: camera enumeration failed",
                exc_info=True,
            )
        return out

    def _configured_exterior_person_sensor_eids(self) -> set[str]:
        """Review B B1 — enumerate camera person-detector candidate eids
        PURELY from config, without any `_state_value is not None`
        check. Returns BOTH candidate suffixes per configured camera
        so the subscription + prune include eids whose
        `binary_sensor.*` entity has not been published yet (Frigate /
        Protect come up AFTER URA sets up the OC, per
        __init__.py:~4311 / manager.py:~492).
        """
        out: set[str] = set()
        try:
            from ..const import CONF_EGRESS_CAMERAS, CONF_PERIMETER_CAMERAS  # noqa: PLC0415
            for entry in self.hass.config_entries.async_entries(DOMAIN):
                merged = {**(entry.data or {}), **(entry.options or {})}
                cams = list(merged.get(CONF_PERIMETER_CAMERAS) or [])
                cams += list(merged.get(CONF_EGRESS_CAMERAS) or [])
                for cam in cams:
                    if not isinstance(cam, str) or "." not in cam:
                        continue
                    key = cam.split(".", 1)[1]
                    for suffix in ("_person_occupancy_2", "_person_occupancy"):
                        out.add(f"binary_sensor.{key}{suffix}")
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "configured_exterior_person_sensor_eids failed",
                exc_info=True,
            )
        return out

    def _configured_watched_eids(self) -> set[str]:
        """Review B B1 — the CONFIGURED D1 universe (eids only, no meta,
        no state check). Used by prune at load, prune at evaluator
        entry, AND the listener subscription so a camera eid is
        preserved across restart windows where Frigate hasn't published
        its binary_sensor yet. The evaluation loop still uses
        `_watched_raw_sensors` (which filters cameras by state
        presence) for the available-now gate.
        """
        eids: set[str] = set()
        try:
            for entry in self._iter_room_entries():
                merged = {**(entry.data or {}), **(entry.options or {})}
                for key in (
                    CONF_OCCUPANCY_SENSORS,
                    CONF_MOTION_SENSORS,
                    CONF_MMWAVE_SENSORS,
                ):
                    val = merged.get(key)
                    if isinstance(val, list):
                        for v in val:
                            if isinstance(v, str) and v:
                                eids.add(v)
                    elif isinstance(val, str) and val:
                        eids.add(val)
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "configured_watched_eids rooms failed", exc_info=True,
            )
        # URA-aggregate filter via entity registry — same shape as
        # `_watched_raw_sensors`. We want the SAME filtered universe
        # on both sides so prune and evaluate agree on what is "ours".
        reg = None
        try:
            from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
            reg = er.async_get(self.hass)
        except Exception:  # noqa: BLE001
            reg = None
        if reg is not None:
            for eid in list(eids):
                try:
                    entry = reg.async_get(eid)
                except Exception:  # noqa: BLE001
                    entry = None
                if entry is not None and getattr(
                    entry, "platform", None,
                ) == DOMAIN:
                    eids.discard(eid)
        # Cameras — ALWAYS from config, no state check.
        eids |= self._configured_exterior_person_sensor_eids()
        return eids

    def _evaluate_sensor_never_fires_dimension(
        self,
    ) -> list[OptimizationFinding]:
        """Rev 3 D3 evaluator (review A fix-up pass) — raw motion /
        occupancy sensors that have produced ZERO ON transitions over
        their horizon.

        Review A HIGH #1: emit EVERY cycle while the condition holds
        (same shape as `_evaluate_sensor_health_dimension`). The shared
        `_filter_repeat_sensor_health` 24h repeat suppressor caps DB
        persistence to ≤1 row/eid/24h; without emitting every cycle
        the finding almost never reaches the daily digest built from
        `_last_findings` (built from the latest 5-min cycle only).

        Review A HIGH #3: `_never_fires_resubscribe()` runs at the top
        so sensors added after setup are listened to before they are
        evaluated.

        Review A SHOULD #5: per-entity horizon via
        `SENSOR_NEVER_FIRES_OVERRIDES_S` (0 = never alert for that
        sensor; mirrors `CAMERA_STUCK_ON_OVERRIDES_S`).

        Guards:
          - Kill switch: SENSOR_NEVER_FIRES_HORIZON_S <= 0 -> [].
          - Returns [] while `_never_fires_loaded is False`.
          - Prunes eids no longer in D1 at entry.
          - HA-down time does NOT consume the fraction window
            (`unavailable_s` only accrues from listener-observed
            transitions).
          - Available-now gate: the eid must not currently be
            unavailable/unknown.
          - Fraction gate: `unavailable_s` since the clock last reset
            must be ≤ (1 - min_fraction) × horizon.

        Emits HIGH `SENSOR_HEALTH` findings with
        ``dedup_key=("sensor_never_fires", eid)`` and
        ``payload["stuck_state"] = "never_fires"``.
        """
        findings: list[OptimizationFinding] = []
        default_horizon = int(SENSOR_NEVER_FIRES_HORIZON_S)
        if default_horizon <= 0:
            return findings  # kill switch
        if not self._never_fires_loaded:
            return findings  # Rev 3 F5 guard
        # Review A HIGH #3 — reconcile the listener subscription before
        # we evaluate, so a late-added sensor is subscribed first.
        self._never_fires_resubscribe()
        now = dt_util.utcnow()
        try:
            frac = float(SENSOR_NEVER_FIRES_MIN_AVAILABILITY_FRACTION)
        except Exception:  # noqa: BLE001
            frac = 0.8
        frac = max(0.0, min(1.0, frac))

        try:
            watched = self._watched_raw_sensors()
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "never-fires: _watched_raw_sensors failed", exc_info=True,
            )
            return findings

        # Review B B1 — prune by CONFIGURED membership (NOT the state-
        # dependent watched map). A camera eid whose binary_sensor
        # hasn't published yet is still "ours" and must survive the
        # tick.
        try:
            configured = self._configured_watched_eids()
        except Exception:  # noqa: BLE001
            configured = set(watched.keys())
        for eid in list(self._never_fires_state):
            if eid not in configured:
                self._never_fires_state.pop(eid, None)
                self._never_fires_last_unavail_at.pop(eid, None)

        # Review B B3 — if the listener marked us dirty since the last
        # cycle, schedule the save now so it actually gets flushed at
        # cycle cadence rather than being pushed out by the trailing
        # debounce under steady event load.
        if self._never_fires_dirty:
            self._never_fires_schedule_save()
            self._never_fires_dirty = False

        for eid, meta in watched.items():
            # Review A SHOULD #5 — per-entity horizon override.
            try:
                horizon = int(
                    SENSOR_NEVER_FIRES_OVERRIDES_S.get(eid, default_horizon)
                )
            except Exception:  # noqa: BLE001
                horizon = default_horizon
            if horizon <= 0:
                # 0 for this sensor = never alert.
                continue
            max_unavail_s = int((1.0 - frac) * horizon)

            rec = self._never_fires_state.get(eid)
            if rec is None:
                # first_seen write-once at first appearance. Review B
                # B3 — mark dirty, don't call `async_delay_save` here;
                # the next tick (or teardown) flushes.
                self._never_fires_state[eid] = {
                    "first_seen": now.isoformat(),
                    "last_on_seen": None,
                    "unavailable_s": 0,
                }
                self._never_fires_dirty = True
                continue

            first_seen_iso = rec.get("first_seen")
            last_on_iso = rec.get("last_on_seen")
            candidates = [
                x for x in (first_seen_iso, last_on_iso) if x
            ]
            if not candidates:
                # Should not happen (first_seen is write-once), but
                # heal defensively rather than crash.
                rec["first_seen"] = now.isoformat()
                self._never_fires_dirty = True
                continue
            anchor_iso = max(candidates)
            try:
                anchor = dt_util.parse_datetime(anchor_iso)
            except Exception:  # noqa: BLE001
                anchor = None
            if anchor is None:
                continue
            # Match tz of `now` so arithmetic doesn't blow up on mixed
            # naive/aware (restored ISO might be either).
            if anchor.tzinfo is None and now.tzinfo is not None:
                anchor = anchor.replace(tzinfo=now.tzinfo)
            elif anchor.tzinfo is not None and now.tzinfo is None:
                anchor = anchor.replace(tzinfo=None)
            elapsed = (now - anchor).total_seconds()
            if elapsed < horizon:
                continue

            # Available-now gate.
            st = self._state_value(eid)
            state_str = (
                "" if st is None else str(getattr(st, "state", "")).lower()
            )
            if st is None or state_str in ("unavailable", "unknown"):
                continue

            # Fraction gate (review A HIGH #2) — unavailable time SINCE
            # the clock last reset, not cumulative lifetime. The ON
            # listener resets `unavailable_s` to 0 when the clock
            # resets, so this measures only the window ending now.
            unavail_s = int(rec.get("unavailable_s") or 0)
            if unavail_s > max_unavail_s:
                continue

            # Review A HIGH #1 — emit every cycle; `_filter_repeat_sensor_health`
            # bounds DB persistence to ≤1 row/24h. No in-evaluator
            # latch, no `last_fired_at`.
            dedup_key = ("sensor_never_fires", eid)
            findings.append(OptimizationFinding(
                timestamp=now.isoformat(),
                level="house",
                target_id=eid,
                dimension=OptimizationDimension.SENSOR_HEALTH,
                severity="high",
                confidence=0.9,
                score=0.0,
                description=(
                    f"Sensor {eid} ({meta.get('source')}) has produced "
                    f"no ON transitions in {int(elapsed / 3600)}h "
                    f"(horizon {horizon // 3600}h; "
                    f"unavailable {unavail_s}s of window)."
                ),
                proposed_action=None,
                payload={
                    "entity_id": eid,
                    "device_class": meta.get("device_class"),
                    "source": meta.get("source"),
                    "room": meta.get("room"),
                    "first_seen": first_seen_iso,
                    "last_on_seen": last_on_iso,
                    "unavailable_s": unavail_s,
                    # Keyed into `_filter_repeat_sensor_health` via
                    # payload.stuck_state so the shared 24h repeat
                    # suppressor also covers never_fires rows.
                    "stuck_state": "never_fires",
                },
                dedup_key=dedup_key,
            ))
        return findings

    def _evaluate_camera_input_dark_dimension(
        self,
    ) -> list[OptimizationFinding]:
        """Fleet-wide camera-input tripwire — FRIGATE-FLEET-DARK Rev 2 D1.

        Fires exactly ONE finding per fleet-dark episode when either:
          * fraction of configured ``sensor.*_person_count`` entities in
            ``{unavailable, unknown}`` >= CAMERA_INPUT_DEGRADED_FIRE_THRESHOLD
          * OR ``sensor.frigate_status_2`` state is ``unavailable`` /
            ``unknown``
        AND dwell >= CAMERA_INPUT_DEGRADED_DWELL_S AND we are past the
        BOOT_SETTLE_S grace window since coordinator construction.

        Zero-denominator (Protect-only / 2nd-home rollout) is inert —
        one-time setup log, zero findings. Mirrors ``inert_no_frigate``
        at ``camera_census.py:3832``.

        The finding carries ``dedup_key = ("camera_input_dark", "fleet")``;
        the existing optimizer finding → NM pipeline
        (``_notify_if_severe``) handles cross-cycle NM dedup. A fleet
        latch ``_camera_input_dark_fired`` discharges once the fraction
        drops below CLEAR AND ``frigate_status_2`` is nominal for one
        tick (hysteresis — plan finding #5).

        Separately, ``_camera_input_dark_last_*`` attributes are set
        every tick so the D3 binary_sensor can surface the fraction /
        count / status attributes even before the latch fires.

        Kill switch: ``CAMERA_INPUT_DEGRADED_FIRE_THRESHOLD > 1.0``
        disables the fire path. ``BOOT_SETTLE_S = 0`` disables boot
        suppression.
        """
        findings: list[OptimizationFinding] = []
        kill_switch = CAMERA_INPUT_DEGRADED_FIRE_THRESHOLD > 1.0
        now = dt_util.utcnow()

        # 1) Compute the frame via the SHARED helper that camera_census
        #    also calls — fix-up A-MED-1/B2 one-definition-of-dark.
        from ..camera_census import compute_camera_input_dark_frame
        cm = self.hass.data.get(DOMAIN, {}).get("camera_manager")
        try:
            frame = compute_camera_input_dark_frame(self.hass, cm)
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "camera_input_dark frame compute failed", exc_info=True,
            )
            return findings
        denominator = frame.denominator
        unavailable_now = frame.unavailable_count
        affected = list(frame.affected)
        fraction = frame.fraction
        status2_state = frame.status2_state
        status2_bad = frame.status2_bad

        # 2) Zero-denominator inert branch. Mirrors census's
        #    `inert_no_frigate` reason — no Frigate cameras configured
        #    (e.g. a Protect-only 2nd-home rollout).
        if denominator == 0:
            if not self._camera_input_dark_inert_logged:
                _LOGGER.info(
                    "camera_input_dark_inert_no_frigate — no Frigate "
                    "person_count sensors enumerated; tripwire inert "
                    "for this deployment"
                )
                self._camera_input_dark_inert_logged = True
            # Keep diagnostic attributes zeroed so the binary_sensor
            # payload reads cleanly.
            self._camera_input_dark_last_fraction = 0.0
            self._camera_input_dark_last_unavailable = 0
            self._camera_input_dark_last_denominator = 0
            self._camera_input_dark_last_affected = []
            self._camera_input_dark_last_status2_state = None
            return findings

        status2_not_bad = not status2_bad

        # Diagnostics — set every tick regardless of latch state.
        self._camera_input_dark_last_fraction = fraction
        self._camera_input_dark_last_unavailable = unavailable_now
        self._camera_input_dark_last_denominator = denominator
        self._camera_input_dark_last_affected = list(affected)
        self._camera_input_dark_last_status2_state = status2_state

        # 3) Hysteresis clear — the latch discharges when fraction
        #    drops below CLEAR AND status_2 is nominal for this tick.
        #    Also reset the dwell `_since` anchor so a subsequent
        #    re-flap starts counting from scratch.
        if (
            fraction < CAMERA_INPUT_DEGRADED_CLEAR_THRESHOLD
            and status2_not_bad
        ):
            if self._camera_input_dark_fired:
                _LOGGER.info(
                    "camera_input_dark cleared: fraction=%.3f (clear<%.3f) "
                    "status2=%s",
                    fraction,
                    CAMERA_INPUT_DEGRADED_CLEAR_THRESHOLD,
                    status2_state,
                )
            self._camera_input_dark_fired = False
            self._camera_input_dark_since = None

        if kill_switch:
            return findings

        # 4) Does the condition hold right now? NARROW: dark_now from
        #    the shared helper requires denominator > 0 — already
        #    guarded by the inert branch above.
        degraded_now = bool(frame.dark_now)

        if not degraded_now:
            # fix-up LOW-1: reset `_since` whenever not degraded_now
            # so an above-CLEAR flap doesn't accumulate false dwell.
            self._camera_input_dark_since = None
            return findings

        # 7) Boot-settle gate — suppress during the first BOOT_SETTLE_S
        #    after coordinator construction (plan §5). The dwell anchor
        #    starts at discharge, not retroactively.
        boot_elapsed = (
            now - self._camera_input_dark_boot_ref
        ).total_seconds()
        if boot_elapsed < BOOT_SETTLE_S:
            # Keep `_since` unset so dwell cannot complete during
            # suppression. Resets to current tick once past settle.
            self._camera_input_dark_since = None
            _LOGGER.debug(
                "camera_input_dark boot-settle suppressed "
                "(elapsed=%.1fs < %ds)",
                boot_elapsed, BOOT_SETTLE_S,
            )
            return findings

        # 8) Dwell accumulation.
        if self._camera_input_dark_since is None:
            self._camera_input_dark_since = now
            return findings
        dwell = (now - self._camera_input_dark_since).total_seconds()
        if dwell < CAMERA_INPUT_DEGRADED_DWELL_S:
            return findings
        if self._camera_input_dark_fired:
            # Latched — do not re-emit.
            return findings

        # 9) Fire.
        self._camera_input_dark_fired = True
        trigger_reason = (
            "frigate_status_2_down"
            if status2_bad and fraction < CAMERA_INPUT_DEGRADED_FIRE_THRESHOLD
            else "fleet_unavailable"
        )
        description = (
            f"Camera input dark: {unavailable_now}/{denominator} Frigate "
            f"person_count sensors unavailable ({fraction * 100:.0f}%), "
            f"sensor.frigate_status_2={status2_state!r}, dwell={int(dwell)}s. "
            f"Reload the Frigate integration if the server is back online."
        )
        _LOGGER.warning(
            "camera_input_dark FIRE: fraction=%.3f (threshold=%.3f) "
            "unavailable=%d/%d status2=%s trigger=%s",
            fraction, CAMERA_INPUT_DEGRADED_FIRE_THRESHOLD,
            unavailable_now, denominator, status2_state, trigger_reason,
        )
        findings.append(OptimizationFinding(
            timestamp=now.isoformat(),
            level="house",
            target_id="house",
            dimension=OptimizationDimension.SENSOR_HEALTH,
            severity="high",
            confidence=0.95,
            score=0.0,
            description=description,
            proposed_action=None,
            payload={
                "kind": "camera_input_dark",
                "fraction": round(fraction, 4),
                "unavailable_count": unavailable_now,
                "denominator": denominator,
                "frigate_status_2_state": status2_state,
                "affected_entities": list(affected),
                "dwell_s": int(dwell),
                "trigger_reason": trigger_reason,
            },
            dedup_key=("camera_input_dark", "fleet"),
        ))
        return findings

    def _resolve_detector_fps_entity(self) -> str | None:
        """Resolve the Frigate fleet detection_fps entity via the registry.

        Matches platform ``frigate``, domain ``sensor`` and a unique_id
        ending in CAMERA_DETECTOR_FPS_UNIQUE_ID_SUFFIX. Never a literal
        entity_id (IDENTITY_FUSION_CAMERAS_MANUAL ``_2`` rules). Returns
        None when zero or more than one entity matches.
        """
        try:
            from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
            reg = er.async_get(self.hass)
            entities = list(reg.entities.values())
        except Exception:  # noqa: BLE001
            return None
        matches = [
            e.entity_id for e in entities
            if getattr(e, "platform", None) == "frigate"
            and getattr(e, "domain", None) == "sensor"
            and str(getattr(e, "unique_id", "") or "").endswith(
                CAMERA_DETECTOR_FPS_UNIQUE_ID_SUFFIX
            )
        ]
        if len(matches) != 1:
            return None
        return matches[0]

    def _reset_detector_dwell(self) -> None:
        self._detector_last_value = None
        self._detector_value_since = None
        self._detector_frozen_s = 0
        self._detector_last_changed = None
        self._detector_hung_deferred_quiet = False
        self._detector_hung_deferred_since = None

    def _evaluate_camera_detector_hung_dimension(
        self,
    ) -> list[OptimizationFinding]:
        """Frozen-stat trip-wire for a hung Frigate detector.

        PLANNING_camera_detector_hung_tripwire.md Rev 2 D1. Fires ONE
        finding per process lifetime per episode when the fleet
        detection_fps value has not changed for CAMERA_DETECTOR_FROZEN_S
        of observed time past boot settle. Any non-numeric read resets
        the dwell (camera_input_dark owns unavailable). Unresolved
        entity (e.g. Protect-only install) is inert with one INFO log.
        """
        # 1) Kill switch — before anything else (elapsed >= 0 is always true).
        if CAMERA_DETECTOR_FROZEN_S <= 0:
            return []
        # 2) Resolve through the entity registry.
        entity_id = self._resolve_detector_fps_entity()
        self._detector_entity_id = entity_id
        if entity_id is None:
            self._reset_detector_dwell()
            if not self._detector_unresolved_logged:
                _LOGGER.info(
                    "camera_detector_hung_inert_unresolved — no single "
                    "Frigate sensor with unique_id suffix %r; detector-hang "
                    "tripwire inert", CAMERA_DETECTOR_FPS_UNIQUE_ID_SUFFIX,
                )
                self._detector_unresolved_logged = True
            return []
        # Review A-L3: a later inert state logs again.
        self._detector_unresolved_logged = False
        # 3) Read; non-numeric resets the dwell.
        st = self.hass.states.get(entity_id)
        raw = getattr(st, "state", None) if st is not None else None
        try:
            value = float(raw)
        except (TypeError, ValueError):
            value = None
        now = dt_util.utcnow()
        if value is None or value != value:  # None or NaN
            self._reset_detector_dwell()
            # Review A-L2: surface the silent-inert case once.
            if self._detector_noread_since is None:
                self._detector_noread_since = now
            elif (
                not self._detector_noread_warned
                and (now - self._detector_noread_since).total_seconds()
                > CAMERA_DETECTOR_FROZEN_S
            ):
                _LOGGER.warning(
                    "camera_detector_hung inert: %s has had no numeric "
                    "state for > %ss (state=%r); detector-hang tripwire "
                    "cannot evaluate", entity_id, CAMERA_DETECTOR_FROZEN_S,
                    raw,
                )
                self._detector_noread_warned = True
            return []
        self._detector_noread_since = None
        self._detector_noread_warned = False
        # Review A-HIGH-1: HA advancing last_changed between our samples
        # means the value changed (and possibly changed back) - not frozen.
        last_changed = getattr(st, "last_changed", None)
        lc_advanced = (
            last_changed is not None
            and self._detector_last_changed is not None
            and last_changed != self._detector_last_changed
        )
        self._detector_last_changed = last_changed
        # 4) Value change (or first numeric read) re-anchors and clears latch.
        if (
            self._detector_last_value is None
            or value != self._detector_last_value
            or lc_advanced
        ):
            if self._detector_hung_fired:
                _LOGGER.info(
                    "camera_detector_hung cleared: %s changed to %s",
                    entity_id, value,
                )
            self._detector_last_value = value
            self._detector_value_since = now
            self._detector_hung_fired = False
        since = self._detector_value_since or now
        self._detector_frozen_s = int((now - since).total_seconds())
        # 5) Dwell anchored at max(first-seen, boot settle end).
        settle_end = self._camera_input_dark_boot_ref + timedelta(
            seconds=BOOT_SETTLE_S,
        )
        anchor = since if since > settle_end else settle_end
        elapsed = (now - anchor).total_seconds()
        if elapsed < CAMERA_DETECTOR_FROZEN_S:
            return []
        if self._detector_hung_fired:
            return []
        # Review B-MED-1: NM drops HIGH during quiet hours with no
        # discharge, so defer (no emit, no latch, dwell kept). Discharge:
        # the first tick after quiet hours end emits. NM absent -> emit.
        nm = self.hass.data.get(DOMAIN, {}).get("notification_manager")
        quiet = False
        if nm is not None:
            try:
                quiet = bool(nm.is_quiet_hours_active())
            except Exception:  # noqa: BLE001
                quiet = False
        if quiet:
            if self._detector_hung_deferred_since is None:
                self._detector_hung_deferred_since = now
            deferred_s = (
                now - self._detector_hung_deferred_since
            ).total_seconds()
            if (
                CAMERA_DETECTOR_QUIET_DEFER_MAX_S > 0
                and deferred_s >= CAMERA_DETECTOR_QUIET_DEFER_MAX_S
            ):
                _LOGGER.info(
                    "camera_detector_hung defer cap reached (%ds >= %ds): "
                    "sending despite NM quiet hours (%s)",
                    int(deferred_s), CAMERA_DETECTOR_QUIET_DEFER_MAX_S,
                    entity_id,
                )
                quiet = False
        if quiet:
            if not self._detector_hung_deferred_quiet:
                _LOGGER.info(
                    "camera_detector_hung page deferred: NM quiet hours "
                    "active (%s frozen %ds)", entity_id,
                    self._detector_frozen_s,
                )
            self._detector_hung_deferred_quiet = True
            return []
        self._detector_hung_deferred_quiet = False
        self._detector_hung_deferred_since = None
        self._detector_hung_fired = True
        frozen_s = self._detector_frozen_s
        description = (
            f"Frigate detector appears hung: {entity_id} has held "
            f"{value:g} for {frozen_s}s while cameras stay available. "
            f"Run `docker restart frigate`."
        )
        _LOGGER.warning(
            "camera_detector_hung FIRE: %s frozen at %s for %ds",
            entity_id, value, frozen_s,
        )
        return [OptimizationFinding(
            timestamp=now.isoformat(),
            level="house",
            target_id="house",
            dimension=OptimizationDimension.SENSOR_HEALTH,
            severity="high",
            confidence=0.9,
            score=0.0,
            description=description,
            proposed_action=None,
            payload={
                "kind": "camera_detector_hung",
                "entity_id": entity_id,
                "frozen_value": value,
                "frozen_s": frozen_s,
            },
            dedup_key=("camera_detector_hung", "fleet"),
        )]

    def _exterior_person_sensors(self) -> dict[str, str]:
        """Map camera_key -> its person-detection binary_sensor entity_id.

        Resolved from the integration entry's configured perimeter + egress
        camera lists so the check follows operator config rather than a
        hardcoded list that would silently rot when a camera is added.
        """
        out: dict[str, str] = {}
        try:
            from ..const import CONF_EGRESS_CAMERAS, CONF_PERIMETER_CAMERAS
            for entry in self.hass.config_entries.async_entries(DOMAIN):
                merged = {**(entry.data or {}), **(entry.options or {})}
                cams = list(merged.get(CONF_PERIMETER_CAMERAS) or [])
                cams += list(merged.get(CONF_EGRESS_CAMERAS) or [])
                for cam in cams:
                    if not isinstance(cam, str) or "." not in cam:
                        continue
                    key = cam.split(".", 1)[1]
                    for suffix in ("_person_occupancy_2", "_person_occupancy"):
                        cand = f"binary_sensor.{key}{suffix}"
                        if self._state_value(cand) is not None:
                            out[key] = cand
                            break
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "_exterior_person_sensors resolution failed", exc_info=True,
            )
        return out

    def _evaluate_sensor_health_dimension(self) -> list[OptimizationFinding]:
        """Per room: configured sensors stuck unavailable/unknown >60s → high."""
        findings: list[OptimizationFinding] = []
        now = dt_util.utcnow()
        for entry in self._iter_room_entries():
            merged = {**(entry.data or {}), **(entry.options or {})}
            room = self._room_name(entry)
            tracked: list[str] = []
            for key in (CONF_TEMPERATURE_SENSOR, CONF_HUMIDITY_SENSOR,
                        CONF_OCCUPANCY_SENSORS, CONF_MOTION_SENSORS,
                        CONF_MMWAVE_SENSORS):
                val = merged.get(key)
                if isinstance(val, list):
                    tracked.extend([v for v in val if isinstance(v, str)])
                elif isinstance(val, str) and val:
                    tracked.append(val)
            for eid in tracked:
                st = self._state_value(eid)
                state_str = "" if st is None else str(st.state).lower()
                stuck = (st is None) or state_str in ("unavailable", "unknown")
                key = ("sensor_health", room, eid)
                if stuck:
                    first_seen = self._sensor_stuck_since.get(key)
                    if first_seen is None:
                        self._sensor_stuck_since[key] = now
                        continue  # need >60s sustained
                    if (now - first_seen).total_seconds() < 60:
                        continue
                    dedup_key = ("sensor_health", room, eid)
                    if dedup_key in self._cycle_dedup:
                        continue
                    self._cycle_dedup.add(dedup_key)
                    findings.append(OptimizationFinding(
                        timestamp=now.isoformat(),
                        level="room",
                        target_id=room,
                        dimension=OptimizationDimension.SENSOR_HEALTH,
                        severity="high",
                        confidence=0.95,
                        score=0.0,
                        description=(
                            f"Sensor {eid} stuck "
                            f"{state_str or 'missing'} >60s"
                        ),
                        proposed_action=None,  # advisory in Phase 1
                        payload={"entity_id": eid, "stuck_state": state_str},
                        dedup_key=dedup_key,
                    ))
                else:
                    self._sensor_stuck_since.pop(key, None)
                    # B2: recovery RE-ARMS persistence — clear every
                    # stuck_state variant for this (dimension, room, eid)
                    # so a re-break is recorded immediately rather than
                    # waiting out the re-persist interval.
                    dk = str(("sensor_health", room, eid))
                    for pk in [
                        k for k in self._sensor_health_last_persisted
                        if k[0] == dk
                    ]:
                        self._sensor_health_last_persisted.pop(pk, None)
        return findings

    def _evaluate_comfort_dimension(self) -> list[OptimizationFinding]:
        """Per room: per-room slider vs room temp/humidity when occupied;
        out-of-range ≥10min sustained → medium."""
        findings: list[OptimizationFinding] = []
        now = dt_util.utcnow()
        for entry in self._iter_room_entries():
            merged = {**(entry.data or {}), **(entry.options or {})}
            room = self._room_name(entry)
            if not self._is_room_occupied(entry):
                # Clear any sustained-trackers for this room.
                for k in list(self._comfort_out_since):
                    if len(k) >= 2 and k[1] == room:
                        self._comfort_out_since.pop(k, None)
                continue

            comfort = self._read_per_room_comfort(entry)
            temp_eid = merged.get(CONF_TEMPERATURE_SENSOR)
            hum_eid = merged.get(CONF_HUMIDITY_SENSOR)

            def _float_or_none(st):
                if st is None:
                    return None
                try:
                    return float(st.state)
                except (TypeError, ValueError):
                    return None

            temp_val = _float_or_none(self._state_value(temp_eid))
            hum_val = _float_or_none(self._state_value(hum_eid))

            # Temperature check — out of [min, max].
            if temp_val is not None and temp_eid:
                out = temp_val < comfort["min"] or temp_val > comfort["max"]
                key = ("comfort_temp", room, temp_eid)
                if out:
                    since = self._comfort_out_since.get(key)
                    if since is None:
                        self._comfort_out_since[key] = now
                    elif (now - since).total_seconds() >= 600:
                        dedup_key = (
                            "comfort", room, temp_eid,
                        )
                        if dedup_key not in self._cycle_dedup:
                            self._cycle_dedup.add(dedup_key)
                            findings.append(OptimizationFinding(
                                timestamp=now.isoformat(),
                                level="room",
                                target_id=room,
                                dimension=OptimizationDimension.COMFORT,
                                severity="medium",
                                confidence=0.8,
                                score=0.0,
                                description=(
                                    f"{room} temp {temp_val}°F out of "
                                    f"[{comfort['min']}, {comfort['max']}] "
                                    f"sustained"
                                ),
                                proposed_action=None,
                                payload={
                                    "entity_id": temp_eid,
                                    "value": temp_val,
                                    "bounds": [comfort["min"], comfort["max"]],
                                },
                                dedup_key=dedup_key,
                            ))
                else:
                    self._comfort_out_since.pop(key, None)

            # Humidity check — only upper bound.
            if hum_val is not None and hum_eid:
                out = hum_val > comfort["hum_max"]
                key = ("comfort_hum", room, hum_eid)
                if out:
                    since = self._comfort_out_since.get(key)
                    if since is None:
                        self._comfort_out_since[key] = now
                    elif (now - since).total_seconds() >= 600:
                        dedup_key = ("comfort_hum", room, hum_eid)
                        if dedup_key not in self._cycle_dedup:
                            self._cycle_dedup.add(dedup_key)
                            findings.append(OptimizationFinding(
                                timestamp=now.isoformat(),
                                level="room",
                                target_id=room,
                                dimension=OptimizationDimension.COMFORT,
                                severity="medium",
                                confidence=0.7,
                                score=0.0,
                                description=(
                                    f"{room} humidity {hum_val}% > "
                                    f"{comfort['hum_max']}% sustained"
                                ),
                                proposed_action=None,
                                payload={
                                    "entity_id": hum_eid,
                                    "value": hum_val,
                                    "upper_bound": comfort["hum_max"],
                                },
                                dedup_key=dedup_key,
                            ))
                else:
                    self._comfort_out_since.pop(key, None)

        return findings

    # ------------------------------------------------------------------
    # Phase 3 — additional dimension evaluators.
    #
    # Discipline: each evaluator reads substrate that DEMONSTRABLY exists
    # in the running coordinator graph. Substrate-not-available dimensions
    # return [] with a TODO marker (no fabrication — see CLAUDE.md
    # "No Fabrication — CRITICAL" rule).
    # ------------------------------------------------------------------

    def _iter_hvac_zones(self):
        """Yield (zone_id, ZoneState) for HVAC zones, guarded for tests.

        Substrate: HVAC coordinator's ZoneManager — domain_coordinators/
        hvac_zones.py:179 (class ZoneManager) + hvac.py:677 ZoneManager
        attached as ``hvac.zone_manager``.
        """
        try:
            hvac = self._get_hvac_coordinator()
            if hvac is None:
                return
            zm = getattr(hvac, "zone_manager", None)
            if zm is None:
                return
            for zone_id, zone in (getattr(zm, "zones", {}) or {}).items():
                yield zone_id, zone
        except Exception:  # noqa: BLE001
            return

    def _get_house_state_machine(self):
        """Return the HouseStateMachine via the coordinator manager.

        Substrate: CoordinatorManager.house_state_machine — manager.py:197.
        """
        try:
            domain_data = self.hass.data.get(DOMAIN, {}) or {}
            cm = domain_data.get("coordinator_manager")
            if cm is None:
                return None
            return getattr(cm, "house_state_machine", None)
        except Exception:  # noqa: BLE001
            return None

    def _get_security_coordinator(self):
        """Return the SecurityCoordinator via the coordinator manager.

        Substrate: CoordinatorManager.coordinators["security"] —
        SecurityCoordinator at security.py:456.
        """
        try:
            domain_data = self.hass.data.get(DOMAIN, {}) or {}
            cm = domain_data.get("coordinator_manager")
            if cm is None:
                return None
            coords = getattr(cm, "coordinators", None) or {}
            return coords.get("security")
        except Exception:  # noqa: BLE001
            return None

    def _evaluate_occupancy_accuracy_dimension(
        self,
    ) -> list[OptimizationFinding]:
        """Per room: configured occupancy sensors split — none reporting `on`
        for >30min when a recent motion/mmwave signal IS firing → low confidence
        sensor staleness signal.

        Substrate: per-room CONF_OCCUPANCY_SENSORS + CONF_MOTION_SENSORS +
        CONF_MMWAVE_SENSORS — read fresh from entry.options/data via the
        existing ``_iter_room_entries`` helper (optimization.py:669).
        Read each sensor's state via ``hass.states.get`` (the same path the
        Phase-1 sensor-health rule uses).

        Heuristic: when a motion OR mmwave sensor is ON but NO occupancy
        sensor reports ON, flag low-severity occupancy_accuracy degradation.
        Advisory only — never proposes an action. Calibrated low confidence
        (0.55) because mixed sensor models can legitimately disagree for
        short windows.
        """
        findings: list[OptimizationFinding] = []
        now = dt_util.utcnow()
        for entry in self._iter_room_entries():
            merged = {**(entry.data or {}), **(entry.options or {})}
            room = self._room_name(entry)
            occ_ids: list[str] = []
            sig_ids: list[str] = []
            val_occ = merged.get(CONF_OCCUPANCY_SENSORS)
            if isinstance(val_occ, list):
                occ_ids.extend([v for v in val_occ if isinstance(v, str)])
            elif isinstance(val_occ, str) and val_occ:
                occ_ids.append(val_occ)
            for key in (CONF_MOTION_SENSORS, CONF_MMWAVE_SENSORS):
                val = merged.get(key)
                if isinstance(val, list):
                    sig_ids.extend([v for v in val if isinstance(v, str)])
                elif isinstance(val, str) and val:
                    sig_ids.append(val)
            if not occ_ids or not sig_ids:
                continue
            motion_on = False
            for eid in sig_ids:
                st = self._state_value(eid)
                if st is None:
                    continue
                if str(st.state).lower() in ("on", "true", "occupied"):
                    motion_on = True
                    break
            if not motion_on:
                continue
            occ_on = False
            for eid in occ_ids:
                st = self._state_value(eid)
                if st is None:
                    continue
                if str(st.state).lower() in ("on", "true", "occupied"):
                    occ_on = True
                    break
            if occ_on:
                # Disagreement cleared — drop the sustained-since stamp.
                self._occ_accuracy_disagreement_since.pop(room, None)
                continue
            # A6 fix-up: motion-on/occupancy-off is transient at sensor wake.
            # Require the disagreement to persist for at least
            # OPTIMIZER_OCCUPANCY_ACCURACY_GATE_SECONDS before emitting.
            since = self._occ_accuracy_disagreement_since.get(room)
            if since is None:
                self._occ_accuracy_disagreement_since[room] = now
                continue
            try:
                if (now - since).total_seconds() < (
                    OPTIMIZER_OCCUPANCY_ACCURACY_GATE_SECONDS
                ):
                    continue
            except Exception:  # noqa: BLE001
                continue
            dedup_key = ("occupancy_accuracy", room)
            if dedup_key in self._cycle_dedup:
                continue
            self._cycle_dedup.add(dedup_key)
            findings.append(OptimizationFinding(
                timestamp=now.isoformat(),
                level="room",
                target_id=room,
                dimension=OptimizationDimension.OCCUPANCY_ACCURACY,
                severity="low",
                confidence=0.55,
                score=0.0,
                description=(
                    f"{room}: motion/mmwave active but occupancy sensors "
                    f"report clear (provenance disagreement)"
                ),
                proposed_action=None,
                payload={"occupancy_ids": occ_ids, "signal_ids": sig_ids},
                dedup_key=dedup_key,
            ))
        return findings

    def _evaluate_automation_responsiveness_dimension(
        self,
    ) -> list[OptimizationFinding]:
        """Substrate not cleanly available — DEFERRED.

        # TODO Phase 3.x: needs per-room "command-fired → state-change
        # observed" latency telemetry. Today only HVAC's ComplianceTracker
        # (coordinator_diagnostics.py:333) captures a similar signal at
        # the device level (commanded vs actual setpoint), and it is
        # device-typed (climate/light/cover) not per-room. A clean room-
        # tier responsiveness reader would need either a new
        # ResponsivenessRing in BaseCoordinator or a join over
        # decision_log + activity_log timestamps.
        """
        return []

    def _evaluate_config_behavior_dimension(
        self,
    ) -> list[OptimizationFinding]:
        """Per room: comfort upper bound below or equal to the comfort lower
        bound → operator-config bug; emit medium-severity advisory.

        Substrate: per-room comfort options via ``_read_per_room_comfort``
        (optimization.py:682) which already merges entry.options →
        entry.data → module constant fallback. Pure config-validation rule
        — no live state read needed.
        """
        findings: list[OptimizationFinding] = []
        now = dt_util.utcnow()
        for entry in self._iter_room_entries():
            room = self._room_name(entry)
            comfort = self._read_per_room_comfort(entry)
            issues = []
            if comfort["max"] <= comfort["min"]:
                issues.append(
                    f"comfort_temp_max ({comfort['max']}) <= "
                    f"comfort_temp_min ({comfort['min']})"
                )
            if comfort["hum_max"] <= 0 or comfort["hum_max"] > 100:
                issues.append(
                    f"comfort_humidity_max ({comfort['hum_max']}) outside "
                    f"sane bounds (0,100]"
                )
            if not issues:
                continue
            dedup_key = ("config_behavior", room)
            if dedup_key in self._cycle_dedup:
                continue
            self._cycle_dedup.add(dedup_key)
            findings.append(OptimizationFinding(
                timestamp=now.isoformat(),
                level="room",
                target_id=room,
                dimension=OptimizationDimension.CONFIG_BEHAVIOR,
                severity="medium",
                confidence=0.95,
                score=0.0,
                description=(
                    f"{room}: comfort config issues: {'; '.join(issues)}"
                ),
                proposed_action=None,
                payload={"issues": issues, "comfort": comfort},
                dedup_key=dedup_key,
            ))
        return findings

    def _evaluate_energy_efficiency_dimension(
        self,
    ) -> list[OptimizationFinding]:
        """Substrate not cleanly available at room tier — DEFERRED.

        # TODO Phase 3.x: needs per-room energy attribution (kWh by
        # room/zone over a window). Today the energy substrate aggregates
        # at the house tier (energy_pool.py) and per-circuit (energy_circuits.py)
        # — neither maps cleanly to URA rooms. A clean reader would need
        # the planned zone-circuit binding (see Optimization Coordinator
        # v2 plan Phase 4) before this dimension can fire honestly.
        """
        return []

    def _evaluate_setpoint_compliance_dimension(
        self,
    ) -> list[OptimizationFinding]:
        """Per zone: read HVAC ComplianceTracker's compliance summary; high
        deviation rate → medium-severity advisory.

        Substrate: HVAC's compliance_tracker (ComplianceTracker class at
        coordinator_diagnostics.py:333; attached to hvac coordinator via
        hvac.py:677 ``self._compliance = ComplianceTracker(...)``). The
        in-memory tracker emits anomaly events on violations; a clean
        per-zone aggregate is NOT available in-process today, so we
        approximate via SecurityCoordinator's compliance summary shape
        — DEFERRED to a real reader.

        # TODO Phase 3.x: needs ComplianceTracker.get_zone_compliance_rate
        # — today only schedule_check + _check_compliance + anomaly emit
        # exist (coordinator_diagnostics.py:352, 373, 414). A read-side
        # zone roll-up over ``compliance_log`` is needed.
        """
        return []

    def _evaluate_vacancy_management_dimension(
        self,
    ) -> list[OptimizationFinding]:
        """Per zone: a zone whose state machine has not retired to vacant
        despite ``continuous_occupied_since`` > 12h with vacancy_sweep_done
        False → low-severity advisory (likely stuck-sensor).

        Substrate: ZoneState fields (hvac_zones.py:104-106):
          - ``continuous_occupied_since`` (datetime|None)
          - ``vacancy_sweep_done`` (bool)
          - ``vacancy_sweep_enabled`` (bool)
        Iterated via ``_iter_hvac_zones`` (this file) which walks
        ZoneManager.zones (hvac_zones.py:189).
        """
        findings: list[OptimizationFinding] = []
        now = dt_util.utcnow()
        for zone_id, zone in self._iter_hvac_zones():
            try:
                cont_since = getattr(zone, "continuous_occupied_since", None)
                sweep_done = bool(
                    getattr(zone, "vacancy_sweep_done", False)
                )
                sweep_enabled = bool(
                    getattr(zone, "vacancy_sweep_enabled", True)
                )
                zone_name = getattr(zone, "zone_name", zone_id)
            except Exception:  # noqa: BLE001
                continue
            if not sweep_enabled or cont_since is None or sweep_done:
                continue
            try:
                # A3 fix-up: normalize TZ for comparison. A naive
                # ``continuous_occupied_since`` is from HA's local clock —
                # promote it via ``as_local`` → ``as_utc`` instead of
                # mislabelling a naive value as UTC (which would shift the
                # hours-since computation by the local UTC offset).
                cs = cont_since
                if cs.tzinfo is None:
                    cs = dt_util.as_utc(dt_util.as_local(cs))
                if now.tzinfo is None:
                    # Defensive: dt_util.utcnow() is aware; only strip when
                    # both sides are naive to keep arithmetic well-defined.
                    cs = cs.replace(tzinfo=None)
                hours = (now - cs).total_seconds() / 3600.0
            except Exception:  # noqa: BLE001
                continue
            if hours < 12:
                continue
            dedup_key = ("vacancy_management", zone_id)
            if dedup_key in self._cycle_dedup:
                continue
            self._cycle_dedup.add(dedup_key)
            findings.append(OptimizationFinding(
                timestamp=now.isoformat(),
                level="zone",
                target_id=zone_id,
                dimension=OptimizationDimension.VACANCY_MANAGEMENT,
                severity="low",
                confidence=0.7,
                score=0.0,
                description=(
                    f"Zone {zone_name}: continuous occupancy for "
                    f"{hours:.1f}h with vacancy sweep not fired — "
                    f"possible stuck occupancy signal"
                ),
                proposed_action=None,
                payload={
                    "zone_id": zone_id,
                    "hours_continuous": round(hours, 1),
                },
                dedup_key=dedup_key,
            ))
        return findings

    def _evaluate_override_frequency_dimension(
        self,
    ) -> list[OptimizationFinding]:
        """Per zone: zone.override_count_today ≥ 10 → medium-severity advisory
        (sustained manual fighting suggests setpoint baseline misaligned).

        Substrate: ZoneState.override_count_today (hvac_zones.py:82) — int
        counter incremented by OverrideArrester paths and reset at midnight
        via ``reset_daily_counters`` (hvac_zones.py:708).
        """
        findings: list[OptimizationFinding] = []
        now = dt_util.utcnow()
        for zone_id, zone in self._iter_hvac_zones():
            try:
                count = int(getattr(zone, "override_count_today", 0) or 0)
                zone_name = getattr(zone, "zone_name", zone_id)
            except Exception:  # noqa: BLE001
                continue
            if count < 10:
                continue
            dedup_key = ("override_frequency", zone_id)
            if dedup_key in self._cycle_dedup:
                continue
            self._cycle_dedup.add(dedup_key)
            severity = "high" if count >= 20 else "medium"
            findings.append(OptimizationFinding(
                timestamp=now.isoformat(),
                level="zone",
                target_id=zone_id,
                dimension=OptimizationDimension.OVERRIDE_FREQUENCY,
                severity=severity,
                confidence=0.85,
                score=0.0,
                description=(
                    f"Zone {zone_name}: {count} overrides today — sustained "
                    f"manual fighting; baseline may be misaligned"
                ),
                proposed_action=None,
                payload={
                    "zone_id": zone_id,
                    "override_count_today": count,
                },
                dedup_key=dedup_key,
            ))
        return findings

    def _evaluate_state_machine_accuracy_dimension(
        self,
    ) -> list[OptimizationFinding]:
        """House: state-machine override held >2h → medium advisory (manual
        override outlives operator's typical attention window).

        Substrate: HouseStateMachine — manager.py:197 (cm.house_state_machine).
        Reads ``is_overridden`` + ``_override_since`` (house_state.py:139).
        """
        findings: list[OptimizationFinding] = []
        now = dt_util.utcnow()
        hsm = self._get_house_state_machine()
        if hsm is None:
            return findings
        try:
            overridden = bool(getattr(hsm, "is_overridden", False))
        except Exception:  # noqa: BLE001
            return findings
        if not overridden:
            return findings
        override_since_ts = getattr(hsm, "_override_since", None)
        if override_since_ts is None:
            return findings
        try:
            hours = (now.timestamp() - float(override_since_ts)) / 3600.0
        except (TypeError, ValueError):
            return findings
        if hours < 2:
            return findings
        dedup_key = ("state_machine_accuracy", "house")
        if dedup_key in self._cycle_dedup:
            return findings
        self._cycle_dedup.add(dedup_key)
        findings.append(OptimizationFinding(
            timestamp=now.isoformat(),
            level="house",
            target_id="house",
            dimension=OptimizationDimension.STATE_MACHINE_ACCURACY,
            severity="medium",
            confidence=0.8,
            score=0.0,
            description=(
                f"House state override held {hours:.1f}h — consider clearing"
            ),
            proposed_action=None,
            payload={"hours_overridden": round(hours, 1)},
            dedup_key=dedup_key,
        ))
        return findings

    def _evaluate_security_posture_dimension(
        self,
    ) -> list[OptimizationFinding]:
        """House: security aggregator reports locks_unlocked > 0 during
        AWAY/NIGHT/SLEEP states → high-severity advisory.

        Substrate: SecurityCoordinator.get_security_aggregator_state
        (security.py:1725) returns counts incl. locks_locked/locks_unlocked;
        HouseStateMachine.state for the gating context (manager.py:202).
        """
        findings: list[OptimizationFinding] = []
        now = dt_util.utcnow()
        sec = self._get_security_coordinator()
        if sec is None:
            return findings
        try:
            agg = sec.get_security_aggregator_state() or {}
        except Exception:  # noqa: BLE001
            return findings
        unlocked = int(agg.get("locks_unlocked", 0) or 0)
        if unlocked <= 0:
            return findings
        # Read house state context (best-effort).
        hsm = self._get_house_state_machine()
        house_state = ""
        try:
            if hsm is not None:
                house_state = str(getattr(hsm, "state", "") or "")
        except Exception:  # noqa: BLE001
            house_state = ""
        # Only flag when house is in a gated context. Lowercase compare so
        # both StrEnum value ("away") and plain string match.
        # v5.37.0 (House-State Rung 1): "night" was a literal that never
        # matched the canonical HouseState enum value "home_night" — the
        # gate was silently dead for the home_night context. Use the enum
        # value so home_night is actually included.
        gated = house_state.lower() in ("away", "home_night", "sleep")
        if not gated:
            return findings
        dedup_key = ("security_posture", "house")
        if dedup_key in self._cycle_dedup:
            return findings
        self._cycle_dedup.add(dedup_key)
        findings.append(OptimizationFinding(
            timestamp=now.isoformat(),
            level="house",
            target_id="house",
            dimension=OptimizationDimension.SECURITY_POSTURE,
            severity="high",
            confidence=0.9,
            score=0.0,
            description=(
                f"{unlocked} lock(s) unlocked while house state is "
                f"{house_state} — review security posture"
            ),
            proposed_action=None,
            payload={
                "locks_unlocked": unlocked,
                "house_state": house_state,
            },
            dedup_key=dedup_key,
        ))
        return findings

    # ------------------------------------------------------------------
    # v5.3.0 Phase 4 — Prediction-Validation pillar (READ-ONLY).
    # ------------------------------------------------------------------

    def _get_bayesian_predictor(self):
        """Return the shared BayesianPredictor instance, or None.

        Substrate: ``hass.data[DOMAIN]["bayesian_predictor"]`` — wired in
        ``__init__.py:1199`` after CM setup; consumed by the next-room +
        bayesian-accuracy sensors (e.g. sensor.py:10994).
        """
        try:
            return self.hass.data.get(DOMAIN, {}).get("bayesian_predictor")
        except Exception:  # noqa: BLE001
            return None

    async def _read_next_room_accuracy(
        self, days: int,
    ) -> dict | None:
        """Read aggregate next-room top-1 hit-rate + Brier over the window.

        Mirrors HouseNextRoomAccuracySensor (sensor.py:11278) but reads the
        same ``prediction_results`` table directly via the shared
        ``UniversalRoomDatabase`` so we do NOT depend on the sensor entity
        being loaded (avoid circular entity reads). Read-only: a single
        SELECT, no writes.

        Returns ``{top1_hit_rate, brier_score, total_predictions}`` or None
        when the DB is unavailable / table empty.
        """
        try:
            database = self.hass.data.get(DOMAIN, {}).get("database")
            if database is None:
                return None
            cutoff = (
                dt_util.utcnow() - timedelta(days=days)
            ).strftime("%Y-%m-%d %H:%M:%S")
            import json as _json
            try:
                import aiosqlite as _aiosqlite
            except Exception:  # noqa: BLE001 — tests stub aiosqlite
                _aiosqlite = None
            async with database._db_read() as db:
                if _aiosqlite is not None:
                    try:
                        db.row_factory = _aiosqlite.Row
                    except Exception:  # noqa: BLE001
                        pass
                cursor = await db.execute(
                    """SELECT predicted_value, actual_value, error_value,
                              person_id
                       FROM prediction_results
                       WHERE prediction_type = 'next_room'
                         AND prediction_timestamp >= ?""",
                    (cutoff,),
                )
                rows = await cursor.fetchall()
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug(
                "prediction_accuracy: next-room read failed (%s); "
                "treating as no data", exc,
            )
            return None
        if not rows:
            return {
                "top1_hit_rate": None,
                "brier_score": None,
                "total_predictions": 0,
                "baseline_top1_hit_rate": None,
                "skill_pct": None,
            }
        total = 0
        hits = 0
        brier_sum = 0.0
        brier_n = 0
        skill_rows: list[tuple] = []
        for r in rows:
            total += 1
            # Row may be aiosqlite.Row (mapping) or a plain tuple under
            # the test stub — handle both.
            pid = None
            try:
                pv = r["predicted_value"]
                av = r["actual_value"]
                ev = r["error_value"]
                try:
                    pid = r["person_id"]
                except (KeyError, IndexError):
                    pid = None
            except (TypeError, KeyError, IndexError):
                try:
                    pv, av, ev = r[0], r[1], r[2]
                    pid = r[3] if len(r) > 3 else None
                except Exception:  # noqa: BLE001
                    continue
            try:
                pred = _json.loads(pv) if isinstance(pv, str) else (pv or {})
                top = pred.get("top") if isinstance(pred, dict) else None
            except (TypeError, ValueError):
                top = None
            skill_rows.append((pid, top, av, None))
            if top is not None and top == av:
                hits += 1
            if ev is not None:
                try:
                    brier_sum += float(ev)
                    brier_n += 1
                except (TypeError, ValueError):
                    pass
        # D7 (PREDICT-MODEL-DWELL-MIGRATION-1, operator Q5): the always-the-
        # usual-room baseline on the SAME rows, via the one shared helper
        # (PREDICT-SCORER-BASELINE-SKILL-1); never a second baseline.
        from ..prediction_skill import next_room_skill

        skill = next_room_skill(skill_rows)
        return {
            "top1_hit_rate": (
                round(hits / total * 100, 1) if total else None
            ),
            "brier_score": (
                round(brier_sum / brier_n, 4) if brier_n else None
            ),
            "total_predictions": total,
            "baseline_top1_hit_rate": skill["baseline_top1_pct"],
            "skill_pct": skill["skill_pct"],
        }

    async def _evaluate_prediction_accuracy_dimension(
        self,
    ) -> list[OptimizationFinding]:
        """House: READ-ONLY accuracy reader; flag DEGRADED prediction quality.

        Phase 4 of the Optimization Coordinator. Strictly reads existing
        Bayesian accuracy surfaces — no new learner, no reimplemented math:

        - ``BayesianPredictor.get_accuracy_stats(days)`` —
          bayesian_predictor.py:901. Returns brier_score / hit_rate /
          total_predictions for the ``bayesian_occupancy`` surface. May be
          empty/None (provisional surface per audit) — handled gracefully.
        - ``BayesianPredictor.is_learning_suppressed`` —
          bayesian_predictor.py:783. When True, do NOT flag drift
          (guest-mode suppression intentionally pauses learning).
        - ``BayesianPredictor.quality_report`` — bayesian_predictor.py:763.
          ``DataQualityReport.passed / total_rows`` is the data-quality %.
        - ``prediction_results`` table (read directly via the shared DB) —
          mirrors HouseNextRoomAccuracySensor (sensor.py:11278) for the
          next-room top1/Brier aggregate.

        Findings are HOUSE-level only (not per-room) — the accuracy data
        is house/person-level by construction; emitting per-room here
        would inflate the cycle's row count for no signal.

        Confidence is discounted by data volume + a learning-suppressed
        guard, so under-learned or paused-learner cells produce at most
        low-confidence advisories — never a drift alarm.

        # DailyEnergyPredictor deferred: there is no clean in-process
        # accuracy surface for it today (the energy_forecast coordinator
        # tracks point forecasts but does NOT expose hit-rate / Brier of
        # the kind this dimension reads). Re-evaluate when an accuracy
        # ring is added there. Do NOT fabricate one here.
        """
        findings: list[OptimizationFinding] = []
        now = dt_util.utcnow()
        predictor = self._get_bayesian_predictor()
        # When the predictor isn't initialized, there is nothing to read.
        # Stay silent — no fabrication.
        if predictor is None:
            return findings

        # Suppressed-learning gate. Guest mode (or any explicit suppression)
        # intentionally pauses belief updates; flagging "accuracy drift"
        # there would be a false alarm.
        suppressed = False
        try:
            suppressed = bool(predictor.is_learning_suppressed)
        except Exception:  # noqa: BLE001
            suppressed = False
        if suppressed:
            return findings

        # --- Surface 1: next-room top-1 hit-rate + Brier (the SAFE,
        # primary substrate per the audit). House-aggregate readout
        # mirrors HouseNextRoomAccuracySensor.
        next_room: dict | None = None
        try:
            next_room = await self._read_next_room_accuracy(
                days=OPTIMIZER_PREDICTION_ACCURACY_WINDOW_DAYS,
            )
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug(
                "prediction_accuracy: next-room surface unavailable (%s)",
                exc,
            )

        # --- Surface 2: BayesianPredictor.get_accuracy_stats — the
        # PROVISIONAL bayesian-occupancy surface per the audit. Treat
        # as possibly-empty (None/0 predictions); never flag drift off
        # missing data.
        occ_stats: dict | None = None
        try:
            occ_stats = await predictor.get_accuracy_stats(
                days=OPTIMIZER_PREDICTION_ACCURACY_WINDOW_DAYS,
            ) or None
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug(
                "prediction_accuracy: get_accuracy_stats failed (%s)", exc,
            )

        # --- Surface 3: DataQualityReport via predictor.quality_report.
        data_quality_pct: float | None = None
        try:
            report = predictor.quality_report
            if report is not None and getattr(report, "total_rows", 0):
                data_quality_pct = round(
                    report.passed / report.total_rows * 100.0, 1
                )
        except Exception:  # noqa: BLE001
            data_quality_pct = None

        issues: list[str] = []
        payload: dict[str, Any] = {}

        # Determine total sample volume for confidence/staleness gating.
        # The bigger of (next-room total, occupancy total) is what backs
        # the dimension's confidence below.
        next_total = int(
            (next_room or {}).get("total_predictions") or 0
        )
        occ_total = int(
            (occ_stats or {}).get("total_predictions") or 0
        )
        max_total = max(next_total, occ_total)

        # Under-learned gate: if NEITHER surface has hit the min-sample
        # threshold, treat the prediction system as still warming up —
        # do NOT emit a degradation finding. (The audit flagged this
        # exact false-alarm risk during the boot warm-up window.)
        under_learned = max_total < OPTIMIZER_PREDICTION_ACCURACY_MIN_SAMPLES

        # Next-room skill degradation (D7, PREDICT-MODEL-DWELL-MIGRATION-1,
        # operator Q5): fire when the pooled top-1 is no better than always
        # guessing each person's usual room on the same rows. The old
        # absolute 35% floor rewarded a household with one dominant room and
        # would flap once the current-room source lifted the pooled rate
        # near it (plan review H1).
        nr_top1 = (
            (next_room or {}).get("top1_hit_rate") if next_room else None
        )
        nr_base = (next_room or {}).get("baseline_top1_hit_rate")
        nr_skill = (next_room or {}).get("skill_pct")
        if (
            not under_learned
            and next_total >= OPTIMIZER_PREDICTION_ACCURACY_MIN_SAMPLES
            and nr_skill is not None
            and nr_skill <= OPTIMIZER_PREDICTION_ACCURACY_MIN_SKILL_PCT
        ):
            issues.append(
                f"next-room top-1 {nr_top1:.1f}% is no better than always "
                f"guessing the usual room ({nr_base:.1f}%): skill "
                f"{nr_skill:+.1f} pts <= "
                f"{OPTIMIZER_PREDICTION_ACCURACY_MIN_SKILL_PCT:+.1f}"
            )
            payload["next_room_top1_hit_rate"] = nr_top1
            payload["next_room_baseline_top1_hit_rate"] = nr_base
            payload["next_room_skill_pct"] = nr_skill
            payload["next_room_total_predictions"] = next_total

        # Bayesian-occupancy Brier degradation (provisional surface).
        occ_brier = (
            (occ_stats or {}).get("brier_score") if occ_stats else None
        )
        if (
            not under_learned
            and occ_total >= OPTIMIZER_PREDICTION_ACCURACY_MIN_SAMPLES
            and occ_brier is not None
            and occ_brier > OPTIMIZER_PREDICTION_ACCURACY_BRIER_CEILING
        ):
            issues.append(
                f"bayesian-occupancy Brier {occ_brier:.3f} > ceiling "
                f"{OPTIMIZER_PREDICTION_ACCURACY_BRIER_CEILING:.3f}"
            )
            payload["bayesian_occupancy_brier"] = occ_brier
            payload["bayesian_occupancy_total_predictions"] = occ_total

        # Data-quality degradation (independent of sample volume — the
        # quality report is computed at initialize() time).
        if (
            data_quality_pct is not None
            and data_quality_pct
            < OPTIMIZER_PREDICTION_ACCURACY_DATA_QUALITY_FLOOR_PCT
        ):
            issues.append(
                f"data_quality_pct {data_quality_pct:.1f}% < floor "
                f"{OPTIMIZER_PREDICTION_ACCURACY_DATA_QUALITY_FLOOR_PCT:.1f}%"
            )
            payload["data_quality_pct"] = data_quality_pct

        if not issues:
            return findings

        # Confidence derived from sample volume: hit min-samples = 0.6;
        # 4x min-samples = 0.85 (cap). Discount further when we're
        # leaning on the provisional occupancy surface only.
        if max_total >= OPTIMIZER_PREDICTION_ACCURACY_MIN_SAMPLES * 4:
            confidence = 0.85
        elif max_total >= OPTIMIZER_PREDICTION_ACCURACY_MIN_SAMPLES * 2:
            confidence = 0.75
        elif max_total >= OPTIMIZER_PREDICTION_ACCURACY_MIN_SAMPLES:
            confidence = 0.6
        else:
            # Only the data-quality issue fired (volume-independent). The
            # signal IS real but we have low evidence about prediction
            # behavior itself — keep the advisory low-confidence.
            confidence = 0.5

        dedup_key = ("prediction_accuracy", "house")
        if dedup_key in self._cycle_dedup:
            return findings
        self._cycle_dedup.add(dedup_key)
        findings.append(OptimizationFinding(
            timestamp=now.isoformat(),
            level="house",
            target_id="house",
            dimension=OptimizationDimension.PREDICTION_ACCURACY,
            severity="low",
            confidence=confidence,
            score=0.0,
            description=(
                "Prediction quality degraded: " + "; ".join(issues)
            ),
            # Phase 4 is READ-ONLY: advisory finding, no proposed action.
            proposed_action=None,
            payload=payload,
            dedup_key=dedup_key,
        ))
        return findings

    # ------------------------------------------------------------------
    # Matrix gate + dispatch chokepoint
    # ------------------------------------------------------------------

    def _read_cm_config(self) -> dict:
        """Read the CM entry's effective config (data merged with options)."""
        try:
            for entry in self.hass.config_entries.async_entries(DOMAIN):
                if entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_COORDINATOR_MANAGER:
                    return {**(entry.data or {}), **(entry.options or {})}
        except Exception:  # noqa: BLE001
            pass
        return {}

    def _read_cm_entry(self):
        try:
            for entry in self.hass.config_entries.async_entries(DOMAIN):
                if entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_COORDINATOR_MANAGER:
                    return entry
        except Exception:  # noqa: BLE001
            return None
        return None

    def _is_quiet_hours_active(self) -> bool:
        """Read NM's `is quiet now?` predicate. REUSES NM's single source of truth.

        M1 fix-up: prefer the public ``is_quiet_hours_active()`` shim
        when it's been explicitly defined on the NM CLASS (so MagicMock
        auto-attribute synthesis can't mask a test's `_is_quiet_hours`
        configuration). Fall back to the legacy private method otherwise.
        """
        try:
            nm = self.hass.data.get(DOMAIN, {}).get("notification_manager")
            if nm is None:
                return False
            # Only use the public shim when the class genuinely defines
            # it. ``vars(type(nm))`` and walking ``__mro__`` ignores
            # MagicMock's __getattr__ shim.
            for klass in type(nm).__mro__:
                if "is_quiet_hours_active" in vars(klass):
                    return bool(nm.is_quiet_hours_active())
            return bool(nm._is_quiet_hours())
        except Exception:  # noqa: BLE001
            return False

    def _rate_cap_window_count(self) -> int:
        """Count dispatches in the rolling 1h window (also evicts stale)."""
        cutoff = dt_util.utcnow() - timedelta(hours=1)
        while self._action_dispatch_history and self._action_dispatch_history[0] < cutoff:
            self._action_dispatch_history.popleft()
        return len(self._action_dispatch_history)

    def _resolve_effective_level(self) -> tuple[str, str | None]:
        """Return (effective_level, clamp_reason) — H3/M3 fix-up.

        ``clamp_reason`` is one of:
          - ``"kill_switch"``: kill switch engaged
          - ``"rate_capped"``: per-hour cap exceeded
          - ``"quiet_hours"``: quiet-hours active and source=reuse_nm
          - ``None``: configured level applies unchanged

        The chokepoint inspects ``clamp_reason`` to emit the right
        outcome (RATE_CAPPED / QUIET_CLAMPED / KILL_SWITCH) on shadowed
        actions, instead of the generic ``OPTIMIZER_OUTCOME_SHADOW``.
        """
        config = self._read_cm_config()
        configured = config.get(
            CONF_OPTIMIZER_AUTONOMY_LEVEL, DEFAULT_OPTIMIZER_AUTONOMY_LEVEL,
        )
        if configured not in OPTIMIZER_AUTONOMY_LEVELS:
            configured = DEFAULT_OPTIMIZER_AUTONOMY_LEVEL

        # Kill switch — synchronous clamp to L0.
        if bool(config.get(
            CONF_OPTIMIZER_KILL_SWITCH, DEFAULT_OPTIMIZER_KILL_SWITCH,
        )):
            return OPTIMIZER_LEVEL_ADVISORY, "kill_switch"

        clamp_reason: str | None = None

        # Quiet hours — clamp to min(configured, L1).
        qh_source = config.get(
            CONF_OPTIMIZER_QUIET_HOURS_SOURCE,
            DEFAULT_OPTIMIZER_QUIET_HOURS_SOURCE,
        )
        if (qh_source == OPTIMIZER_QUIET_HOURS_SOURCE_REUSE_NM
                and self._is_quiet_hours_active()):
            new_level = self._min_level(configured, OPTIMIZER_LEVEL_SHADOW)
            if new_level != configured:
                clamp_reason = "quiet_hours"
            configured = new_level

        # Rate cap — when cap hit, clamp L2+ to L1.
        cap = int(config.get(
            CONF_OPTIMIZER_RATE_CAP_PER_HOUR,
            DEFAULT_OPTIMIZER_RATE_CAP_PER_HOUR,
        ))
        if self._rate_cap_window_count() >= cap:
            new_level = self._min_level(configured, OPTIMIZER_LEVEL_SHADOW)
            if new_level != configured:
                # Rate-cap clamp is the more "louder" reason — it indicates
                # the optimizer is throttling itself, which is operationally
                # noisier than quiet-hours. Prefer it over quiet_hours when
                # both fire on the same level.
                clamp_reason = "rate_capped"
            configured = new_level

        return configured, clamp_reason

    @property
    def effective_level(self) -> str:
        """Compute effective level (post-kill-switch, post-quiet, post-rate-cap)."""
        level, _reason = self._resolve_effective_level()
        return level

    @staticmethod
    def _min_level(a: str, b: str) -> str:
        ra = OPTIMIZER_LEVEL_RANK.get(a, 0)
        rb = OPTIMIZER_LEVEL_RANK.get(b, 0)
        if ra <= rb:
            return a
        return b

    @staticmethod
    def _level_at_least(level: str, threshold: str) -> bool:
        return OPTIMIZER_LEVEL_RANK.get(level, 0) >= OPTIMIZER_LEVEL_RANK.get(threshold, 0)

    def _per_dimension_cap(self, dimension: str) -> str | None:
        """Read the per-dimension cap dict from CM options.

        B-C1: this dict is a CEILING, never a floor — a per-dimension
        entry can only LOWER the effective rung for that dimension below
        the configured CM-wide level; it can never raise it.
        Returns None when no cap is configured for the dimension.
        """
        config = self._read_cm_config()
        dim_map = config.get(CONF_OPTIMIZER_DIMENSION_AUTONOMY) or {}
        if not isinstance(dim_map, dict):
            return None
        cap = dim_map.get(str(dimension))
        if cap not in OPTIMIZER_AUTONOMY_LEVELS:
            return None
        return cap

    def _confidence_gate(self) -> float:
        config = self._read_cm_config()
        try:
            return float(config.get(
                CONF_OPTIMIZER_CONFIDENCE_GATE,
                DEFAULT_OPTIMIZER_CONFIDENCE_GATE,
            ))
        except (TypeError, ValueError):
            return DEFAULT_OPTIMIZER_CONFIDENCE_GATE

    def _clamp_numeric_to_band(
        self, target_entity: str, proposed_value: float,
    ) -> tuple[float, str | None]:
        """L3+ ±20% clamp around the current value.

        H5 fix-up: returns ``(clamped_value, reject_reason)``. A non-None
        reason means the caller MUST NOT dispatch — the proposed value can
        not be safely clamped against the current state.

        Reject conditions:
          - current value is None / entity unavailable / unknown
            → ``current_value_unavailable``
          - current value is exactly 0.0 (clamp band would collapse to a
            single point, silently forcing the proposed to 0)
            → ``cannot_clamp_zero``

        Otherwise the proposed value is clamped to ``[current ± 20%]`` and
        further intersected with the target entity's reported ``min`` /
        ``max`` attributes when present.
        """
        st = self._state_value(target_entity)
        current = None
        attrs: dict = {}
        if st is None:
            return proposed_value, "current_value_unavailable"
        try:
            state_str = str(st.state).lower()
        except Exception:  # noqa: BLE001
            state_str = ""
        if state_str in ("unavailable", "unknown", "none", ""):
            return proposed_value, "current_value_unavailable"
        try:
            current = float(st.state)
        except (TypeError, ValueError):
            return proposed_value, "current_value_unavailable"
        try:
            attrs = dict(getattr(st, "attributes", {}) or {})
        except Exception:  # noqa: BLE001
            attrs = {}

        if current == 0.0:
            return proposed_value, "cannot_clamp_zero"

        band = abs(current) * OPTIMIZER_CONFIG_CLAMP_FRACTION
        lo = current - band
        hi = current + band

        # Intersect with the entity's reported min/max bounds when present.
        ent_min = attrs.get("min")
        ent_max = attrs.get("max")
        try:
            if ent_min is not None:
                lo = max(lo, float(ent_min))
            if ent_max is not None:
                hi = min(hi, float(ent_max))
        except (TypeError, ValueError):
            pass

        # If the intersection is empty/inverted, the entity's bounds
        # disallow ANY change from current — reject.
        if hi < lo:
            return proposed_value, "entity_bounds_exclude_band"

        if proposed_value < lo:
            return lo, None
        if proposed_value > hi:
            return hi, None
        return proposed_value, None

    async def _check_safety_denylist(
        self,
        finding: OptimizationFinding,
        action_id: str,
        level: str,
        target_entity: str,
        service: str,
        cm_config: dict,
    ) -> str | None:
        """B-B2 fix-up: refuse to actuate any entity in the safety
        deny-list. Returns the outcome string when blocked, else None.

        Applies to ALL findings (Tier-1 + Tier-2 LLM); Tier-2 LLM is the
        primary concern but a deterministic rule-bug could also propose
        a forbidden entity, so the guard is unconditional.

        Source of truth: CM-options key
        ``CONF_OPTIMIZER_SAFETY_DENY_ENTITIES`` (a list of entity_ids).
        Coordinator-enumerated safety/security entities are a planned
        extension (see Phase-3 backlog) — today the operator seeds the
        list explicitly.
        """
        if not target_entity:
            return None
        deny_raw = cm_config.get(CONF_OPTIMIZER_SAFETY_DENY_ENTITIES) or []
        if isinstance(deny_raw, str):
            deny_list = [deny_raw]
        elif isinstance(deny_raw, (list, tuple, set)):
            deny_list = [str(x) for x in deny_raw if isinstance(x, str)]
        else:
            deny_list = []
        if target_entity in deny_list:
            finding.applied_outcome = OPTIMIZER_OUTCOME_DISALLOWED
            await self._log_activity(
                action="clamped", importance="notable",
                description=(
                    f"safety_denylist: {target_entity} blocked from "
                    f"actuation ({service})"
                ),
                details={
                    "action_id": action_id, "level": level,
                    "reason": "safety_denylist",
                    "target_entity": target_entity,
                    "service": service,
                    "created_by": getattr(finding, "created_by", "tier1"),
                },
                finding=finding,
            )
            _LOGGER.info(
                "Optimizer: safety_denylist blocked %s (service=%s, "
                "created_by=%s)",
                target_entity, service,
                getattr(finding, "created_by", "tier1"),
            )
            return OPTIMIZER_OUTCOME_DISALLOWED
        # GARAGE-REMOTE-LOCKOUT-SCHEDULE-1 D4b Layer 1 (plan rev 5 M-3):
        # SC-owned covers are disallowed here, at every level, whether or
        # not Security is running. Configured garage list first; any raise
        # in the predicate fails CLOSED.
        # D-L6: any entity on the opener's DEVICE (switch / button), too.
        if target_entity.split(".", 1)[0] in ("cover", "switch", "button"):
            from ..const import CONF_SECURITY_GARAGE_ENTITIES  # noqa: PLC0415

            try:
                from ..cover_ownership import (  # noqa: PLC0415
                    is_on_security_garage_device,
                )

                owned = is_on_security_garage_device(
                    self.hass, target_entity,
                    cm_config.get(CONF_SECURITY_GARAGE_ENTITIES) or [],
                )
            except Exception:  # noqa: BLE001
                owned = True
            if owned:
                finding.applied_outcome = OPTIMIZER_OUTCOME_DISALLOWED
                await self._log_activity(
                    action="clamped", importance="notable",
                    description=(
                        f"security_owned_cover: {target_entity} blocked from "
                        f"actuation ({service})"
                    ),
                    details={
                        "action_id": action_id, "level": level,
                        "reason": "security_owned_cover",
                        "target_entity": target_entity,
                        "service": service,
                        "created_by": getattr(finding, "created_by", "tier1"),
                    },
                    finding=finding,
                )
                _LOGGER.info(
                    "Optimizer: security_owned_cover blocked %s (service=%s)",
                    target_entity, service,
                )
                return OPTIMIZER_OUTCOME_DISALLOWED
        return None

    # ------------------------------------------------------------------
    # Single chokepoint
    # ------------------------------------------------------------------

    async def _apply_action(
        self,
        finding: OptimizationFinding,
        action: dict,
    ) -> str:
        """The single chokepoint — every dispatched action goes through here.

        ``action`` shape: ``{service, service_data, target_entity,
        action_class}`` where ``action_class`` ∈ {``reversible_device``,
        ``config_write``}.

        Returns the ``applied_outcome`` string (one of the
        OPTIMIZER_OUTCOME_* enum values) and updates the finding in-place.
        """
        action_id = uuid.uuid4().hex
        finding.applied_action_id = action_id
        finding.proposed_action = dict(action)

        target_entity = action.get("target_entity") or ""
        service = action.get("service") or ""
        service_data = dict(action.get("service_data") or {})
        action_class = action.get("action_class") or "reversible_device"
        finding.action_class = action_class

        domain = service.split(".", 1)[0] if "." in service else ""

        # Compute effective level + clamp reason (post-kill, post-quiet,
        # post-rate-cap). H3/M3: track WHY the level was clamped so the
        # outcome row reflects rate_capped / quiet_hours instead of a
        # generic shadow row.
        level, clamp_reason = self._resolve_effective_level()
        # Per-dimension cap further reduces it.
        per_dim_cap = self._per_dimension_cap(str(finding.dimension))
        if per_dim_cap is not None:
            new_level = self._min_level(level, per_dim_cap)
            if new_level != level and clamp_reason is None:
                clamp_reason = "per_dimension_cap"
            level = new_level

        # Kill switch already clamps `effective_level` to advisory.
        cm_config = self._read_cm_config()
        if bool(cm_config.get(
            CONF_OPTIMIZER_KILL_SWITCH, DEFAULT_OPTIMIZER_KILL_SWITCH,
        )):
            outcome = OPTIMIZER_OUTCOME_KILL_SWITCH
            finding.applied_outcome = outcome
            await self._log_activity(
                action="advisory_only", importance="info",
                description=f"kill_switch_engaged: {finding.description}",
                details={"action_id": action_id, "reason": outcome,
                         "level": level},
                finding=finding,
            )
            return outcome

        # Confidence gate.
        gate = self._confidence_gate()
        if finding.confidence < gate:
            outcome = OPTIMIZER_OUTCOME_ADVISORY_ONLY
            finding.applied_outcome = outcome
            await self._log_activity(
                action="clamped", importance="info",
                description=finding.description,
                details={"action_id": action_id,
                         "reason": OPTIMIZER_OUTCOME_BELOW_GATE,
                         "confidence": finding.confidence,
                         "gate": gate,
                         "level": level},
                finding=finding,
            )
            return outcome

        # L0 advisory — log only, no dispatch.
        if level == OPTIMIZER_LEVEL_ADVISORY:
            finding.applied_outcome = OPTIMIZER_OUTCOME_ADVISORY_ONLY
            await self._log_activity(
                action="advisory_only", importance="info",
                description=finding.description,
                details={"action_id": action_id,
                         "target_entity": target_entity, "service": service,
                         "level": level},
                finding=finding,
            )
            return OPTIMIZER_OUTCOME_ADVISORY_ONLY

        # Domain allowlist enforcement — L2/L3 split is load-bearing.
        if action_class == "reversible_device":
            if domain not in OPTIMIZER_ALLOWED_DOMAINS_DEVICE:
                finding.applied_outcome = OPTIMIZER_OUTCOME_DOMAIN_BLOCKED
                await self._log_activity(
                    action="clamped", importance="info",
                    description=f"domain blocked: {service}",
                    details={"action_id": action_id, "level": level,
                             "reason": OPTIMIZER_OUTCOME_DOMAIN_BLOCKED},
                    finding=finding,
                )
                return OPTIMIZER_OUTCOME_DOMAIN_BLOCKED
            # B-B2 fix-up: safety / security deny-list check.
            deny_outcome = await self._check_safety_denylist(
                finding, action_id, level, target_entity, service, cm_config,
            )
            if deny_outcome is not None:
                return deny_outcome
            # L2 entry requirement.
            if not self._level_at_least(level, OPTIMIZER_LEVEL_REVERSIBLE_DEVICE):
                # We are at L1 shadow — emit intent dry-run + log.
                self.broker.fire_intent(
                    action_id, target_entity, service, service_data,
                    source_dimension=str(finding.dimension),
                    veto_window_s=0, action_class=action_class,
                    effective_level=level,
                )
                # H3/M3: if the level was clamped (rate-cap or quiet
                # hours), record the precise outcome so the DB column
                # distinguishes "configured at L1" from "L2+ clamped".
                if clamp_reason == "rate_capped":
                    finding.applied_outcome = OPTIMIZER_OUTCOME_RATE_CAPPED
                    outcome_str = OPTIMIZER_OUTCOME_RATE_CAPPED
                    activity_action = "clamped"
                    activity_reason = "rate_capped"
                elif clamp_reason == "quiet_hours":
                    finding.applied_outcome = OPTIMIZER_OUTCOME_QUIET_CLAMPED
                    outcome_str = OPTIMIZER_OUTCOME_QUIET_CLAMPED
                    activity_action = "clamped"
                    activity_reason = "quiet_hours"
                else:
                    finding.applied_outcome = OPTIMIZER_OUTCOME_SHADOW
                    outcome_str = OPTIMIZER_OUTCOME_SHADOW
                    activity_action = "shadow_dry_run"
                    activity_reason = None
                finding.predicted_effect = {
                    "service": service,
                    "service_data": service_data,
                    "note": "shadow_dry_run — no dispatch",
                    "clamp_reason": clamp_reason,
                }
                _details = {
                    "action_id": action_id, "level": level,
                    "target_entity": target_entity,
                    "service": service,
                    "predicted_effect": finding.predicted_effect,
                    "dimension": str(finding.dimension),
                }
                if activity_reason is not None:
                    _details["reason"] = activity_reason
                await self._log_activity(
                    action=activity_action, importance="info",
                    description=finding.description,
                    details=_details,
                    finding=finding,
                )
                return outcome_str
            # L2+ device dispatch path.
            return await self._dispatch_device_action(
                finding, action_id, target_entity, service, service_data,
                level,
            )

        elif action_class == "config_write":
            if domain not in OPTIMIZER_ALLOWED_DOMAINS_CONFIG:
                finding.applied_outcome = OPTIMIZER_OUTCOME_DOMAIN_BLOCKED
                await self._log_activity(
                    action="clamped", importance="info",
                    description=f"config domain blocked: {service}",
                    details={"action_id": action_id, "level": level,
                             "reason": OPTIMIZER_OUTCOME_DOMAIN_BLOCKED},
                    finding=finding,
                )
                return OPTIMIZER_OUTCOME_DOMAIN_BLOCKED
            # B-B2 fix-up: safety / security deny-list check (applies to
            # config-write writes as much as device actuation).
            deny_outcome = await self._check_safety_denylist(
                finding, action_id, level, target_entity, service, cm_config,
            )
            if deny_outcome is not None:
                return deny_outcome
            # CRITICAL: L2 must REJECT config writes with explicit reason.
            if not self._level_at_least(level, OPTIMIZER_LEVEL_PROPOSE_CONFIG):
                outcome = OPTIMIZER_OUTCOME_DISALLOWED
                finding.applied_outcome = outcome
                await self._log_activity(
                    action="clamped", importance="info",
                    description=f"config_write blocked at {level}",
                    details={"action_id": action_id, "level": level,
                             "reason": outcome,
                             "target_entity": target_entity,
                             "service": service},
                    finding=finding,
                )
                return outcome
            return await self._dispatch_config_action(
                finding, action_id, target_entity, service, service_data,
                level,
            )

        else:
            finding.applied_outcome = OPTIMIZER_OUTCOME_FAILED
            await self._log_activity(
                action="clamped", importance="info",
                description=f"unknown action_class={action_class}",
                details={"action_id": action_id, "level": level},
                finding=finding,
            )
            return OPTIMIZER_OUTCOME_FAILED

    # ------------------------------------------------------------------
    # EC-RESERVE-WRITE-GOVERNOR-1 Review D D-2 — reserve-role HARD deny
    # ------------------------------------------------------------------
    def _reserve_role_entities(self, cm_config: dict | None = None) -> frozenset[str]:
        """Every configured battery-reserve role entity (local witness AND
        cloud write leg), read from the CM options. The battery reserve is
        written ONLY by the Energy Coordinator's governed slice
        (`energy.py` C1/C2/C3 + `RESERVE_SET_VALUE_WRITERS`); the optimizer
        is a variable-domain writer the AST lint cannot see, so it is
        denied here by role, independent of the operator deny list."""
        try:
            from .energy_const import (  # noqa: PLC0415
                CONF_ENERGY_CLOUD_RESERVE_ORACLE_ENTITY,
                CONF_ENERGY_RESERVE_SOC_ENTITY,
            )
            cfg = cm_config if cm_config is not None else self._read_cm_config()
            out = set()
            for key in (CONF_ENERGY_RESERVE_SOC_ENTITY,
                        CONF_ENERGY_CLOUD_RESERVE_ORACLE_ENTITY):
                v = cfg.get(key)
                if isinstance(v, str) and v:
                    out.add(v)
            return frozenset(out)
        except Exception:  # noqa: BLE001 — never crash dispatch
            _LOGGER.debug("reserve role resolution failed", exc_info=True)
            return frozenset()

    async def _check_reserve_role_hard_deny(
        self,
        finding: OptimizationFinding,
        action_id: str,
        level: str,
        target_entity: str,
        service: str,
    ) -> str | None:
        """Refuse ANY optimizer actuation (device or config class, Tier-1 or
        LLM) whose target is a battery-reserve role entity. Returns the
        outcome when refused, else None. Not operator-configurable (rung 1):
        the reserve has exactly one writer, the energy governed slice."""
        if not target_entity:
            return None
        if target_entity not in self._reserve_role_entities():
            return None
        finding.applied_outcome = OPTIMIZER_OUTCOME_DISALLOWED
        await self._log_activity(
            action="clamped", importance="notable",
            description=(
                f"reserve_role_hard_deny: {target_entity} is the battery "
                f"reserve — only the energy coordinator writes it ({service})"
            ),
            details={
                "action_id": action_id, "level": level,
                "reason": "reserve_role_hard_deny",
                "target_entity": target_entity, "service": service,
                "created_by": getattr(finding, "created_by", "tier1"),
            },
            finding=finding,
        )
        _LOGGER.warning(
            "Optimizer: REFUSED write to battery reserve %s (service=%s, "
            "created_by=%s) — reserve writes belong to the energy coordinator",
            target_entity, service, getattr(finding, "created_by", "tier1"),
        )
        return OPTIMIZER_OUTCOME_DISALLOWED

    async def _dispatch_device_action(
        self,
        finding: OptimizationFinding,
        action_id: str,
        target_entity: str,
        service: str,
        service_data: dict,
        level: str,
    ) -> str:
        """L2+ device dispatch — fires intent, awaits veto (L3 only), calls service."""
        # D-2: battery reserve is never an optimizer target (any class).
        _deny = await self._check_reserve_role_hard_deny(
            finding, action_id, level, target_entity, service,
        )
        if _deny is not None:
            return _deny
        # A-CRIT-2: never dispatch a climate action into an egress-paused
        # zone — that defeats the EgressManager's pause and could leave
        # heating/cooling running with a window open.
        if target_entity and target_entity.startswith("climate."):
            em = self._get_egress_manager()
            if em is not None:
                zone_id = self._zone_id_for_climate_entity(target_entity)
                try:
                    if zone_id and em.is_paused(zone_id):
                        finding.applied_outcome = OPTIMIZER_OUTCOME_DISALLOWED
                        await self._log_activity(
                            action="clamped", importance="notable",
                            description=(
                                f"egress-paused: {target_entity} (zone={zone_id})"
                            ),
                            details={
                                "action_id": action_id, "level": level,
                                "reason": "egress_paused",
                                "target_entity": target_entity,
                                "zone_id": zone_id,
                            },
                            finding=finding,
                        )
                        return OPTIMIZER_OUTCOME_DISALLOWED
                except Exception:  # noqa: BLE001 — never crash dispatch
                    _LOGGER.debug(
                        "egress_manager.is_paused raised", exc_info=True,
                    )

        veto_window = 0
        if level == OPTIMIZER_LEVEL_PROPOSE_CONFIG:
            from ..const import OPTIMIZER_VETO_WINDOW_SECONDS_L3
            veto_window = OPTIMIZER_VETO_WINDOW_SECONDS_L3

        # A-HIGH-1: if the intent never reached siblings, do NOT proceed.
        intent_ok = self.broker.fire_intent(
            action_id, target_entity, service, service_data,
            source_dimension=str(finding.dimension),
            veto_window_s=veto_window, action_class="reversible_device",
            effective_level=level,
        )
        if not intent_ok:
            finding.applied_outcome = OPTIMIZER_OUTCOME_FAILED
            await self._log_activity(
                action="clamped", importance="notable",
                description=f"intent dispatch failed: {service}",
                details={"action_id": action_id, "level": level,
                         "reason": "intent_dispatch_failure",
                         "target_entity": target_entity, "service": service},
                finding=finding,
            )
            return OPTIMIZER_OUTCOME_FAILED

        await self._log_activity(
            action="proposed", importance="notable",
            description=finding.description,
            details={"action_id": action_id, "level": level,
                     "target_entity": target_entity, "service": service,
                     "dimension": str(finding.dimension)},
            finding=finding,
        )

        # A-C1 / C-C1 fix-up: ALWAYS call await_veto so synchronously-
        # delivered sibling vetoes (broker dispatched the intent on this
        # event-loop turn — siblings ran their callback and pushed into
        # _pending_vetoes before the dispatch returned) are observed.
        # The zero-window branch of await_veto is a synchronous _take()
        # against _pending_vetoes — no sleep, no I/O — so the L2
        # propose_config==False path keeps its no-delay character.
        vetoed_by = await self.broker.await_veto(action_id, veto_window)
        if vetoed_by is not None:
            finding.applied_outcome = OPTIMIZER_OUTCOME_VETOED
            await self._log_activity(
                action="proposed_vetoed", importance="notable",
                description=finding.description,
                details={"action_id": action_id, "level": level,
                         "vetoed_by": vetoed_by},
                finding=finding,
            )
            return OPTIMIZER_OUTCOME_VETOED

        # B-C3: kill switch may have been engaged DURING the up-to-30s veto
        # window. Re-read LIVE state (never the snapshot) and abort if so.
        cm_config_live = self._read_cm_config()
        if bool(cm_config_live.get(
            CONF_OPTIMIZER_KILL_SWITCH, DEFAULT_OPTIMIZER_KILL_SWITCH,
        )):
            finding.applied_outcome = OPTIMIZER_OUTCOME_KILL_SWITCH
            await self._log_activity(
                action="clamped", importance="notable",
                description=(
                    f"kill_switch engaged during veto window: "
                    f"{finding.description}"
                ),
                details={"action_id": action_id, "level": level,
                         "reason": OPTIMIZER_OUTCOME_KILL_SWITCH,
                         "target_entity": target_entity, "service": service},
                finding=finding,
            )
            return OPTIMIZER_OUTCOME_KILL_SWITCH

        # Open HVAC TTL window (no-op for non-climate).
        self.broker.suppress_climate(target_entity)
        domain = service.split(".", 1)[0]
        action_name = service.split(".", 1)[1] if "." in service else ""
        try:
            data = dict(service_data)
            if target_entity and "entity_id" not in data:
                data["entity_id"] = target_entity
            await self.hass.services.async_call(
                domain, action_name, data, blocking=False,
                **_ura_ctx_kwargs(domain),
            )
            finding.applied_outcome = OPTIMIZER_OUTCOME_APPLIED
            self._action_dispatch_history.append(dt_util.utcnow())
            # A-HIGH-3: action ran; forget any queued veto for THIS id so
            # a late-arriving veto can't bleed into a future action.
            self.broker.discard_pending(action_id)
            await self._log_activity(
                action="actuated", importance="notable",
                description=finding.description,
                details={"action_id": action_id, "level": level,
                         "target_entity": target_entity, "service": service},
                finding=finding,
            )
            return OPTIMIZER_OUTCOME_APPLIED
        except Exception as exc:  # noqa: BLE001
            self.broker.unsuppress_climate(target_entity)
            finding.applied_outcome = OPTIMIZER_OUTCOME_FAILED
            _LOGGER.warning("Optimizer dispatch failed %s: %s", service, exc)
            await self._log_activity(
                action="clamped", importance="notable",
                description=f"dispatch failed: {exc}",
                details={"action_id": action_id, "level": level,
                         "reason": "dispatch_failure"},
                finding=finding,
            )
            return OPTIMIZER_OUTCOME_FAILED

    async def _dispatch_config_action(
        self,
        finding: OptimizationFinding,
        action_id: str,
        target_entity: str,
        service: str,
        service_data: dict,
        level: str,
    ) -> str:
        """L3+ config-write dispatch — ±20% clamp + veto window for L3."""
        # D-2: battery reserve is never an optimizer target (any class).
        _deny = await self._check_reserve_role_hard_deny(
            finding, action_id, level, target_entity, service,
        )
        if _deny is not None:
            return _deny
        # H5: clamp helper now reports a reject reason for None/zero/unknown.
        clamped_data = dict(service_data)
        clamped = False
        if "value" in clamped_data:
            try:
                proposed = float(clamped_data["value"])
                new_value, reason = self._clamp_numeric_to_band(
                    target_entity, proposed,
                )
                if reason is not None:
                    finding.applied_outcome = OPTIMIZER_OUTCOME_FAILED
                    await self._log_activity(
                        action="clamped", importance="notable",
                        description=(
                            f"config_write clamp rejected ({reason}): "
                            f"{target_entity}"
                        ),
                        details={"action_id": action_id, "level": level,
                                 "reason": reason,
                                 "target_entity": target_entity,
                                 "proposed": proposed},
                        finding=finding,
                    )
                    return OPTIMIZER_OUTCOME_FAILED
                if new_value != proposed:
                    clamped = True
                clamped_data["value"] = new_value
            except (TypeError, ValueError):
                pass

        veto_window = 0
        if level == OPTIMIZER_LEVEL_PROPOSE_CONFIG:
            from ..const import OPTIMIZER_VETO_WINDOW_SECONDS_L3
            veto_window = OPTIMIZER_VETO_WINDOW_SECONDS_L3

        intent_ok = self.broker.fire_intent(
            action_id, target_entity, service, clamped_data,
            source_dimension=str(finding.dimension),
            veto_window_s=veto_window, action_class="config_write",
            effective_level=level,
        )
        if not intent_ok:
            finding.applied_outcome = OPTIMIZER_OUTCOME_FAILED
            await self._log_activity(
                action="clamped", importance="notable",
                description=f"intent dispatch failed: {service}",
                details={"action_id": action_id, "level": level,
                         "reason": "intent_dispatch_failure",
                         "target_entity": target_entity, "service": service},
                finding=finding,
            )
            return OPTIMIZER_OUTCOME_FAILED

        await self._log_activity(
            action="proposed", importance="notable",
            description=finding.description,
            details={"action_id": action_id, "level": level,
                     "target_entity": target_entity, "service": service,
                     "clamped": clamped, "service_data": clamped_data,
                     "dimension": str(finding.dimension)},
            finding=finding,
        )

        # A-C1 / C-C1 fix-up: ALWAYS call await_veto so synchronously-
        # delivered sibling vetoes are observed (see _dispatch_device_action
        # for the full rationale). Zero-window path is a synchronous _take.
        vetoed_by = await self.broker.await_veto(action_id, veto_window)
        if vetoed_by is not None:
            finding.applied_outcome = OPTIMIZER_OUTCOME_VETOED
            await self._log_activity(
                action="proposed_vetoed", importance="notable",
                description=finding.description,
                details={"action_id": action_id, "level": level,
                         "vetoed_by": vetoed_by},
                finding=finding,
            )
            return OPTIMIZER_OUTCOME_VETOED

        # B-C3: re-check live kill switch after veto wait.
        cm_config_live = self._read_cm_config()
        if bool(cm_config_live.get(
            CONF_OPTIMIZER_KILL_SWITCH, DEFAULT_OPTIMIZER_KILL_SWITCH,
        )):
            finding.applied_outcome = OPTIMIZER_OUTCOME_KILL_SWITCH
            await self._log_activity(
                action="clamped", importance="notable",
                description=(
                    f"kill_switch engaged during veto window: "
                    f"{finding.description}"
                ),
                details={"action_id": action_id, "level": level,
                         "reason": OPTIMIZER_OUTCOME_KILL_SWITCH,
                         "target_entity": target_entity, "service": service},
                finding=finding,
            )
            return OPTIMIZER_OUTCOME_KILL_SWITCH

        domain = service.split(".", 1)[0]
        action_name = service.split(".", 1)[1] if "." in service else ""
        try:
            data = dict(clamped_data)
            if target_entity and "entity_id" not in data:
                data["entity_id"] = target_entity
            await self.hass.services.async_call(
                domain, action_name, data, blocking=False,
                **_ura_ctx_kwargs(domain),
            )
            finding.applied_outcome = OPTIMIZER_OUTCOME_APPLIED
            self._action_dispatch_history.append(dt_util.utcnow())
            self.broker.discard_pending(action_id)
            await self._log_activity(
                action="actuated", importance="notable",
                description=finding.description,
                details={"action_id": action_id, "level": level,
                         "target_entity": target_entity, "service": service,
                         "clamped": clamped},
                finding=finding,
            )
            return OPTIMIZER_OUTCOME_APPLIED
        except Exception as exc:  # noqa: BLE001
            finding.applied_outcome = OPTIMIZER_OUTCOME_FAILED
            await self._log_activity(
                action="clamped", importance="notable",
                description=f"config_write dispatch failed: {exc}",
                details={"action_id": action_id, "level": level,
                         "reason": "dispatch_failure"},
                finding=finding,
            )
            return OPTIMIZER_OUTCOME_FAILED

    async def _consider_apply(self, finding: OptimizationFinding) -> None:
        """Apply gating uniformly, then dispatch if a proposed_action exists.

        H1 fix-up: the confidence gate now runs BEFORE the proposed_action
        branch so a below-gate finding is marked
        ``OPTIMIZER_OUTCOME_BELOW_GATE`` regardless of whether it carries
        a proposed action. Phase-1 dimensions emit only advisory rows; the
        path is wired so Phase-2 LLM-proposed actions flow through the
        same chokepoint without bypassing the gate.
        """
        # META sentinel rows are always advisory and never gated.
        if finding.dimension == OptimizationDimension.META:
            finding.applied_outcome = OPTIMIZER_OUTCOME_ADVISORY_ONLY
            return

        # H1: confidence gate first — applies to all non-META findings.
        gate = self._confidence_gate()
        try:
            conf = float(finding.confidence)
        except (TypeError, ValueError):
            conf = 0.0
        if conf < gate:
            finding.applied_outcome = OPTIMIZER_OUTCOME_BELOW_GATE
            # v5.2.2 fix-up — buffer instead of per-finding write. With
            # 35 Sensor-Health findings in a boot-storm cycle, the OLD
            # ``_log_activity`` call here flooded ura_activity_log with
            # 35 INSERTs + 35 SIGNAL_ACTIVITY_LOGGED dispatches per
            # cycle (the SECOND write-flood channel adversarial review
            # caught). The end-of-cycle summary row preserves
            # observability at O(1) cost.
            self._cycle_clamp_log_buffer.append({
                "description": finding.description,
                "dimension": str(finding.dimension),
                "target_id": finding.target_id,
                "level_kind": finding.level,
                "confidence": conf,
                "gate": gate,
            })
            return

        if not finding.proposed_action:
            level = self.effective_level
            if level == OPTIMIZER_LEVEL_SHADOW:
                finding.applied_outcome = OPTIMIZER_OUTCOME_SHADOW
                finding.predicted_effect = {
                    "note": "shadow_dry_run — no proposed action emitted",
                }
                # v5.2.2 fix-up — buffer instead of per-finding write
                # (see comment in below-gate branch above).
                self._cycle_shadow_log_buffer.append({
                    "description": finding.description,
                    "dimension": str(finding.dimension),
                    "target_id": finding.target_id,
                    "level_kind": finding.level,
                    "level": level,
                })
            else:
                finding.applied_outcome = OPTIMIZER_OUTCOME_ADVISORY_ONLY
            return
        await self._apply_action(finding, finding.proposed_action)

    # ------------------------------------------------------------------
    # Persistence + signals + NM
    # ------------------------------------------------------------------

    async def _persist_finding(self, finding: OptimizationFinding) -> None:
        """Legacy per-finding persist — kept for back-compat callers.

        v5.2.2: the cycle path no longer calls this. The cycle uses
        ``_persist_findings_batch`` to bound per-cycle DB writes to 1
        per tier (post-mortem fix for the write-queue saturation
        incident). New callers should prefer the batch variant.

        v5.11.0 F1 (fix-up): even though there is no live caller (Review
        D confirmed), gate on the D9 tripwire defensively so a future
        caller cannot silently reintroduce the write-flood pattern.
        """
        if self._check_write_volume_tripwire():
            return
        database = self.hass.data.get(DOMAIN, {}).get("database")
        if database is None:
            return
        try:
            await database.log_finding(finding)
            # v5.11.0 F1: count this OC-attributed write.
            self._record_db_write()
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug("log_finding failed: %s", exc, exc_info=True)

    # ------------------------------------------------------------------
    # v5.11.0 D1 — Notify-dedup TTL per-cycle decrement (MED-3 fix)
    # ------------------------------------------------------------------

    def _decrement_notify_dedup_ttls(self) -> None:
        """v5.11.0 D1 — decrement all notify-dedup TTLs exactly once
        per cycle. Called at the end of ``_run_cycle_body``.

        Fixes MED-3: previously the decrement ran per-finding inside
        ``_notify_if_severe``, so a cycle with 10 HIGH findings
        decremented ALL keys 10x — collapsing the intended 12-cycle
        (1h) dedup window to ~1.2 cycles.

        v5.11.0 F-MED (A-MED-1 fix-up): keys set DURING the current
        cycle must NOT be decremented that same cycle — otherwise a
        freshly-recorded key burns 1 of its 12 cycles on the very
        cycle it was recorded, delivering an effective 11-cycle window
        instead of the intended 12. The set is populated by
        ``_notify_if_severe`` when it records a new dedup entry and
        cleared at the end of this helper.
        """
        just_set = getattr(self, "_notify_dedup_just_set", None) or set()
        if self._notify_dedup_state:
            stale: list[str] = []
            for k in list(self._notify_dedup_state.keys()):
                if k in just_set:
                    # Recorded this cycle → do not decrement yet.
                    continue
                self._notify_dedup_state[k] -= 1
                if self._notify_dedup_state[k] <= 0:
                    stale.append(k)
            for k in stale:
                self._notify_dedup_state.pop(k, None)
        # Clear the just-set marker at end-of-cycle so the NEXT cycle's
        # decrement covers these keys normally.
        if just_set:
            just_set.clear()

    # ------------------------------------------------------------------
    # v5.11.0 D9 — Write-volume tripwire
    # ------------------------------------------------------------------

    def _record_db_write(self) -> None:
        """v5.11.0 D9 — record one OC-attributed DB write.

        Cheap: append current time, evict entries older than the rolling
        window. No DB writes of its own — pure in-memory bookkeeping.
        """
        now = dt_util.utcnow()
        self._db_write_timestamps.append(now)
        cutoff = now - timedelta(seconds=OPTIMIZER_WRITE_VOLUME_WINDOW_SECONDS)
        while (self._db_write_timestamps
               and self._db_write_timestamps[0] < cutoff):
            self._db_write_timestamps.popleft()

    def _check_write_volume_tripwire(self) -> bool:
        """v5.11.0 D9 — check + maybe trip.

        Returns True iff the tripwire is currently tripped (persistence
        should be suspended). First trip fires ONE NM anomaly + sets
        ``_write_volume_alarmed_at``. Idempotent: subsequent checks
        while tripped do NOT re-page.
        """
        count = len(self._db_write_timestamps)
        if count <= OPTIMIZER_WRITE_VOLUME_THRESHOLD:
            return False
        if self._persistence_suspended:
            return True
        # First trip: page once, then latch.
        # v5.11.0 F-LOW (A-LOW-2 fix-up): recovery is HA RESTART. There
        # is intentionally NO auto-unlatch (a rolling-window auto-clear
        # would silently mask the very regression this trip-wire exists
        # to surface) and NO kill-switch clear helper (the operator's
        # explicit restart doubles as the postmortem trigger).
        self._persistence_suspended = True
        self._write_volume_alarmed_at = dt_util.utcnow().isoformat()
        _LOGGER.error(
            "Optimizer write-volume tripwire FIRED: %d OC-attributed DB "
            "writes in the last %ds (threshold=%d). Persistence "
            "SUSPENDED; evaluation continues.",
            count, OPTIMIZER_WRITE_VOLUME_WINDOW_SECONDS,
            OPTIMIZER_WRITE_VOLUME_THRESHOLD,
        )
        # Fire single NM anomaly if NM present.
        nm = self.hass.data.get(DOMAIN, {}).get("notification_manager")
        if nm is not None:
            try:
                # Fire-and-forget so tripwire never blocks the cycle.
                self.hass.async_create_task(nm.async_notify(
                    coordinator_id="optimization",
                    severity=Severity.CRITICAL,
                    title="URA Optimizer — write-volume tripwire",
                    message=(
                        f"OC persistence suspended: {count} DB writes in "
                        f"{OPTIMIZER_WRITE_VOLUME_WINDOW_SECONDS}s "
                        f"(threshold={OPTIMIZER_WRITE_VOLUME_THRESHOLD}). "
                        "Regression suspected — see logs."
                    ),
                    hazard_type=None,
                    location="house",
                ))
            except Exception:  # noqa: BLE001
                _LOGGER.debug("tripwire NM fire failed", exc_info=True)
        return True

    def _filter_repeat_sensor_health(
        self, findings: list[OptimizationFinding],
        stamps: list | None = None,
    ) -> list[OptimizationFinding]:
        """Drop sensor_health rows that repeat an UNCHANGED stuck state.

        OPTIMIZER-PAGING-PRIMITIVE-1 B2. `_evaluate_sensor_health_dimension`
        dedups only within a cycle, so a sensor that stays unavailable
        re-emits an identical row every ~5 min forever (measured: 1550 rows
        in 7 days for ONE offline entity). This suppresses the repeats to
        at most one per
        ``OPTIMIZER_SENSOR_HEALTH_REPERSIST_INTERVAL_S``.

        WHY AT THE PERSISTENCE LAYER, NOT THE EVALUATOR — this is the
        load-bearing design decision, do not "simplify" it by moving the
        check into `_evaluate_sensor_health_dimension`:
        ``_update_scoreboard`` runs EARLIER in the cycle (see the call at
        the top of `_run_cycle_body`) and derives `_open_findings_count`,
        `_room_scores` and `_house_score` from the FULL findings list. If
        the finding were suppressed at evaluation time, a room whose sensor
        is still broken would silently score 100 and the house score would
        rise — i.e. hiding a fault would look like fixing it. Suppressing
        only the DB row keeps every in-cycle consumer byte-identical:
          - `_update_scoreboard` / open_findings_count  -> unaffected
          - `_notify_if_severe`                          -> unaffected
          - `_last_findings` (LLM corpus)                -> unaffected
          - DB readers / digest / analytics              -> see the fix
        Only the persisted row-rate changes, which is exactly the defect.

        Keying: (dedup_key, stuck_state). A state CHANGE re-emits
        immediately. RECOVERY clears the key in the evaluator, so a
        re-break also alerts immediately.
        """
        interval = OPTIMIZER_SENSOR_HEALTH_REPERSIST_INTERVAL_S
        if interval <= 0:
            return findings  # kill switch: restore per-cycle persistence
        now = dt_util.utcnow()
        kept: list[OptimizationFinding] = []
        suppressed = 0
        for f in findings:
            if f.dimension != OptimizationDimension.SENSOR_HEALTH:
                kept.append(f)
                continue
            # OPTIMIZER-META-NEVER-PAGES-1 residual (2026-12-27): this
            # suppressor is for the deterministic stuck-sensor evaluator
            # (keyed on payload.stuck_state). LLM findings carry no
            # stuck_state and a description-free dedup_key, so one LLM
            # sensor_health row silenced EVERY later LLM sensor_health row
            # for that target for 24h (whatever its severity) while
            # `_notify_if_severe` (1h dedup) still paged it — the 12-24
            # page with no matching critical row. LLM volume is already
            # bounded by `_cap_findings` + the tier's own gates.
            if getattr(f, "created_by", None) == OPTIMIZER_CREATED_BY_TIER2_LLM:
                kept.append(f)
                continue
            payload = getattr(f, "payload", None) or {}
            key = (
                str(getattr(f, "dedup_key", None)),
                str(payload.get("stuck_state", "")),
            )
            last = self._sensor_health_last_persisted.get(key)
            if last is not None and (now - last).total_seconds() < interval:
                suppressed += 1
                continue
            nf_eid = (payload.get("entity_id")
                      if payload.get("stuck_state") == "never_fires" else None)
            stamp = ("sensor_health", key, now, nf_eid)
            if stamps is None:
                self._commit_persist_stamps([stamp])  # direct (non-DB) use
            else:
                stamps.append(stamp)  # committed after a successful write
            kept.append(f)
        if suppressed:
            _LOGGER.debug(
                "Optimizer: suppressed %d unchanged repeat sensor_health "
                "row(s) from persistence (re-persist interval %ds); "
                "in-cycle scoreboard/notify/corpus are unaffected",
                suppressed, interval,
            )
        return kept

    def _filter_unchanged_repeats(
        self, findings: list[OptimizationFinding],
        stamps: list | None = None,
    ) -> list[OptimizationFinding]:
        """OC-REEMIT-DEDUP (vision rev 6 D1 fix 2) — drop rows of the
        dimensions in ``OPTIMIZER_PERSIST_ON_CHANGE_DIMENSIONS`` whose
        description is identical to the last row PERSISTED for the same
        (dimension, dedup_key). Measured: the `cycle_ok` META sentinel
        (41%) and the unchanged prediction_accuracy fact (37%) were ~78%
        of all optimization_findings rows.

        Persistence layer only, same rationale as
        `_filter_repeat_sensor_health`: scoreboard / notify / LLM corpus /
        `_last_findings` still see every cycle's finding. RAM-only: the
        first cycle after a restart persists one META row (boot liveness)
        and one prediction row if still degraded. Empty tuple = kill
        switch (per-cycle persistence restored).

        Fix-up (reviews A1/B2): an UNCHANGED row still re-persists once
        its last write is older than
        ``OPTIMIZER_SENSOR_HEALTH_REPERSIST_INTERVAL_S`` (24h, reused — same
        semantics: re-assert an unchanged fact well inside the 7d
        low/medium prune horizon, database.py prune). Interval <= 0 =
        per-cycle persistence. Stamps are committed only after a
        successful batch write (A3/B1) via ``stamps``.
        """
        dims = OPTIMIZER_PERSIST_ON_CHANGE_DIMENSIONS
        if not dims:
            return findings
        last = getattr(self, "_persist_on_change_last", None)
        if last is None:
            last = self._persist_on_change_last = {}
        interval = OPTIMIZER_SENSOR_HEALTH_REPERSIST_INTERVAL_S
        now = dt_util.utcnow()
        kept: list[OptimizationFinding] = []
        for f in findings:
            dim = str(getattr(f, "dimension", ""))
            if dim not in dims:
                kept.append(f)
                continue
            key = (dim, str(getattr(f, "dedup_key", None)))
            fp = str(getattr(f, "description", ""))
            prev = last.get(key)
            if (prev is not None and prev[0] == fp
                    and (now - prev[1]).total_seconds() < interval):
                continue
            stamp = ("on_change", key, now, fp)
            if stamps is None:
                self._commit_persist_stamps([stamp])  # direct (non-DB) use
            else:
                stamps.append(stamp)
            kept.append(f)
        return kept

    def _prune_persist_on_change(
        self, findings: list[OptimizationFinding],
    ) -> None:
        """Fix-up A2 — drop cached on-change entries whose
        (dimension, dedup_key) is absent from this cycle's FULL evaluated
        findings, so a cleared-then-recurring fact with identical text
        re-persists. Fail-open: a spurious drop costs one extra row."""
        last = getattr(self, "_persist_on_change_last", None)
        if not last:
            return
        present = {
            (str(getattr(f, "dimension", "")),
             str(getattr(f, "dedup_key", None)))
            for f in findings
        }
        for key in [k for k in last if k not in present]:
            last.pop(key, None)

    def _commit_persist_stamps(self, stamps: list) -> None:
        """Fix-up A3/B1 — apply the repeat-suppressor stamps for rows that
        were ACTUALLY written. Called by `_persist_findings_batch` only
        after `log_findings_batch` returned; a tripwire drop, missing DB
        or write exception leaves no stamp, so the next cycle retries.
        The never_fires mirror into the Store record lives here too: it
        survives restart, so a false stamp would outlive the process."""
        for kind, key, ts, extra in stamps:
            if kind == "sensor_health":
                self._sensor_health_last_persisted[key] = ts
                if extra is not None:
                    rec = self._never_fires_state.get(extra)
                    if rec is not None:
                        rec["last_persisted"] = ts.isoformat()
                        self._never_fires_dirty = True
            elif kind == "on_change":
                last = getattr(self, "_persist_on_change_last", None)
                if last is None:
                    last = self._persist_on_change_last = {}
                last[key] = (extra, ts)

    async def _persist_findings_batch(
        self, findings: list[OptimizationFinding],
    ) -> None:
        """v5.2.2 — single-write-queue-roundtrip persist for the cycle.

        Wraps ``database.log_findings_batch`` with the same defensive
        try/except shape as ``_persist_finding``. An empty list is a
        no-op (no DB acquisition). One ``_db()`` round-trip regardless
        of finding count — this is the core fix for the v5.2.1 write
        queue saturation that took the live house down.

        v5.11.0 D9: gated by the write-volume tripwire. If persistence
        has been suspended, the call is a no-op (evaluation still runs).
        """
        if not findings:
            return
        # OPTIMIZER-PAGING-PRIMITIVE-1 B2 (2026-09-13): drop unchanged
        # repeat sensor_health rows. Applied HERE (persistence) and not in
        # the evaluator ON PURPOSE — see `_filter_repeat_sensor_health`.
        # Stamps are collected, NOT applied, until the write succeeds
        # (OC-REEMIT-DEDUP fix-up A3/B1 — stamp-after-commit).
        stamps: list = []
        findings = self._filter_repeat_sensor_health(findings, stamps)
        # OC-REEMIT-DEDUP (vision rev 6 D1 fix 2) — cycle_ok sentinel and
        # the prediction_accuracy fact persist on CHANGE only.
        findings = self._filter_unchanged_repeats(findings, stamps)
        if not findings:
            return
        if self._check_write_volume_tripwire():
            _LOGGER.info(
                "Optimizer: persistence suspended by tripwire; "
                "dropping batch of %d findings (evaluation continues)",
                len(findings),
            )
            return
        database = self.hass.data.get(DOMAIN, {}).get("database")
        if database is None:
            return
        try:
            written = await database.log_findings_batch(findings)
            # The DAO swallows insert failures and returns 0, so a falsy
            # count (not only an exception) means "not written": no stamp.
            if written:
                self._commit_persist_stamps(stamps)
            # v5.11.0 D9 — one DAO call = one OC-attributed DB write.
            self._record_db_write()
            if written:
                _LOGGER.debug(
                    "Optimizer: batched %d findings into one DB write",
                    written,
                )
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug("log_findings_batch failed: %s", exc, exc_info=True)

    async def _persist_shadow_samples_batch(self) -> None:
        """v5.11.0 D2 — persist buffered shadow-accuracy samples.

        Batched: one DAO call per cycle regardless of sample count.
        Never per-sample (that would recreate the write-flood pattern).
        Gated by the D9 tripwire.
        """
        if not self._pending_shadow_samples:
            return
        if self._check_write_volume_tripwire():
            self._pending_shadow_samples.clear()
            return
        database = self.hass.data.get(DOMAIN, {}).get("database")
        if database is None or not hasattr(database, "log_shadow_samples_batch"):
            self._pending_shadow_samples.clear()
            return
        rows = list(self._pending_shadow_samples)
        self._pending_shadow_samples.clear()
        try:
            await database.log_shadow_samples_batch(rows)
            # v5.11.0 D9 — one DAO call = one OC-attributed DB write.
            self._record_db_write()
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug(
                "log_shadow_samples_batch failed: %s", exc, exc_info=True,
            )

    def _compute_promotion_readiness(self) -> dict[str, dict]:
        """v5.11.0 D6 — per-dimension L1→L2 promotion readiness.

        Returns ``{dimension: {ready: bool, blocked_by: [reasons],
        evidence: {samples: int, accuracy: float|None}}}``.

        Blocker reasons (canonical, per critique spec):
          - samples_below_min
          - accuracy_below_threshold
          - stub_oracle
          - kill_switch_engaged
          - dimension_autonomy_below_L2
          - shadow_accuracy_not_ready

        Only computed for the two scorable dimensions (comfort +
        occupancy_accuracy) plus surfaces `not_run` for stub dims.
        Rides on D2's persisted samples and D5's stub filter.
        """
        result: dict[str, dict] = {}
        try:
            cfg = self._read_cm_config()
        except Exception:  # noqa: BLE001
            cfg = {}
        kill_switch = bool(cfg.get(CONF_OPTIMIZER_KILL_SWITCH, False))
        # Effective per-dimension cap
        dim_map = cfg.get(CONF_OPTIMIZER_DIMENSION_AUTONOMY) or {}
        # Only scorable v1 dimensions have promotion readiness.
        scorable_dims = (
            OPTIMIZER_DIMENSION_COMFORT,
            OPTIMIZER_DIMENSION_OCCUPANCY_ACCURACY,
        )
        # Bucket samples by dimension. Supports both new 4-tuple shape
        # (ts, dim, target, matched) and legacy 2-tuple (ts, matched).
        # Legacy samples are unattributed → they do NOT contribute to any
        # dimension's count (conservative: forces re-warm-up post-upgrade).
        by_dim_total: dict[str, int] = {}
        by_dim_matches: dict[str, int] = {}
        # v5.11.0 F-MED (D-clause-4 fix-up): also track sample-time span
        # per dimension so a burst of 20+ samples in a single hour
        # cannot clear the ``shadow_accuracy_not_ready`` blocker — the
        # critique-spec requires the window itself (7 days) to have
        # elapsed, not just the sample count to be met.
        by_dim_min_ts: dict[str, datetime | None] = {}
        by_dim_max_ts: dict[str, datetime | None] = {}
        for s in self._shadow_accuracy_samples:
            if isinstance(s, tuple) and len(s) == 4:
                _ts, dim, _tgt, matched = s
                by_dim_total[dim] = by_dim_total.get(dim, 0) + 1
                if matched:
                    by_dim_matches[dim] = by_dim_matches.get(dim, 0) + 1
                # Parse timestamp defensively.
                try:
                    _parsed = datetime.fromisoformat(str(_ts))
                    cur_min = by_dim_min_ts.get(dim)
                    cur_max = by_dim_max_ts.get(dim)
                    if cur_min is None or _parsed < cur_min:
                        by_dim_min_ts[dim] = _parsed
                    if cur_max is None or _parsed > cur_max:
                        by_dim_max_ts[dim] = _parsed
                except (ValueError, TypeError):
                    continue
        for dim in scorable_dims:
            blockers: list[str] = []
            total = by_dim_total.get(dim, 0)
            matches = by_dim_matches.get(dim, 0)
            accuracy = (matches / total) if total > 0 else None
            # v5.11.0 F-LOW (C-LOW-1 fix-up): defensive only — the two
            # scorable_dims (COMFORT, OCCUPANCY_ACCURACY) are disjoint
            # from OPTIMIZER_STUB_DIMENSIONS in v5.11.0, so this branch
            # is unreachable at present. Kept so that if a future
            # dimension is BOTH declared scorable AND marked stub during
            # a transition, promotion is blocked correctly.
            if dim in OPTIMIZER_STUB_DIMENSIONS:
                blockers.append("stub_oracle")
            if kill_switch:
                blockers.append("kill_switch_engaged")
            # Dimension autonomy cap: strings.
            per_dim_cap = dim_map.get(dim)
            if per_dim_cap is not None:
                cap_rank = OPTIMIZER_LEVEL_RANK.get(per_dim_cap, 0)
                if cap_rank < OPTIMIZER_LEVEL_RANK.get(
                    OPTIMIZER_LEVEL_REVERSIBLE_DEVICE, 2
                ):
                    blockers.append("dimension_autonomy_below_L2")
            if total < OPTIMIZER_PROMOTION_READINESS_MIN_SAMPLES:
                blockers.append("samples_below_min")
            elif accuracy is not None and (
                accuracy < OPTIMIZER_PROMOTION_READINESS_ACCURACY_FLOOR
            ):
                blockers.append("accuracy_below_threshold")
            # v5.11.0 F-MED (D-clause-4 fix-up): critique-spec'd
            # ``window_incomplete`` blocker. Require the sample-time
            # SPAN to cover OPTIMIZER_SHADOW_ACCURACY_WINDOW_DAYS —
            # 20 samples in a single hour must NOT clear
            # ``shadow_accuracy_not_ready``. Only enforced when we
            # have both endpoints (else samples_below_min already
            # covers the empty case).
            _min_ts = by_dim_min_ts.get(dim)
            _max_ts = by_dim_max_ts.get(dim)
            if _min_ts is not None and _max_ts is not None:
                _span = _max_ts - _min_ts
                if _span < timedelta(
                    days=OPTIMIZER_SHADOW_ACCURACY_WINDOW_DAYS,
                ):
                    blockers.append("window_incomplete")
            if self._last_shadow_accuracy_status != "ready":
                blockers.append("shadow_accuracy_not_ready")
            result[dim] = {
                "ready": not blockers,
                "blocked_by": blockers,
                "evidence": {
                    "samples": total,
                    "accuracy": (
                        round(accuracy, 3) if accuracy is not None else None
                    ),
                },
            }
        return result

    def _dispatch_finding_signal(self, finding: OptimizationFinding) -> None:
        """Legacy per-finding signal dispatch — kept for back-compat.

        v5.2.2: the cycle path no longer calls this. Per-finding
        dispatch caused websocket "4096 pending messages" backpressure
        when Sensor-Health emitted 35+ rows during the boot storm.
        The cycle now fires ``_dispatch_findings_updated_signal`` ONCE
        after persistence — the per-room / optimizer sensors all
        re-read coordinator state, ignoring payload (sensor.py:13637,
        13858). New callers should prefer the once-per-cycle variant.
        """
        try:
            async_dispatcher_send(
                self.hass,
                SIGNAL_OPTIMIZER_FINDING_EMITTED,
                {
                    "level": finding.level,
                    "target_id": finding.target_id,
                    "dimension": str(finding.dimension),
                    "severity": finding.severity,
                    "description": finding.description,
                    "timestamp": finding.timestamp,
                },
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("finding signal dispatch failed", exc_info=True)

    def _dispatch_findings_updated_signal(self) -> None:
        """v5.2.2 — ONE per-cycle dispatch after persistence completes.

        The signal name is preserved so existing
        SIGNAL_OPTIMIZER_FINDING_EMITTED subscriptions in sensor.py
        still fire. Payload is a tiny "cycle complete" marker — all
        sensor subscribers (sensor.py:13637, 13858) discard the
        payload and re-read coordinator state via
        ``async_write_ha_state()``, so one fire refreshes them all.
        """
        try:
            async_dispatcher_send(
                self.hass,
                SIGNAL_OPTIMIZER_FINDING_EMITTED,
                {"cycle_complete": True,
                 "timestamp": dt_util.utcnow().isoformat()},
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "findings-updated signal dispatch failed", exc_info=True,
            )

    def _cap_findings(
        self, findings: list[OptimizationFinding],
    ) -> list[OptimizationFinding]:
        """v5.2.2 — belt-and-suspenders cap on per-cycle findings.

        Defends against a pathological dimension flooding the write
        queue. When the list exceeds ``OPTIMIZER_MAX_FINDINGS_PER_CYCLE``,
        keep the highest-severity rows and truncate the rest with a
        WARNING. The META sentinel is always preserved so the cycle's
        liveness diagnostic stays trustworthy.
        """
        if len(findings) <= OPTIMIZER_MAX_FINDINGS_PER_CYCLE:
            return findings
        sev_rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}

        def _is_fleet_oneshot(f) -> bool:
            # A-MED-2 LOW-2: exempt the fleet-dark one-shot from the
            # per-cycle cap, same posture as META. The latch is set
            # when the finding is emitted; if the cap dropped it the
            # NM would never deliver, defeating the whole tripwire.
            dkey = getattr(f, "dedup_key", None)
            return (
                isinstance(dkey, tuple)
                and len(dkey) >= 1
                and dkey[0] in _FLEET_ONESHOT_KINDS
            )

        # Preserve META rows AND the fleet one-shot kinds
        # (_FLEET_ONESHOT_KINDS) separately — both bypass the cap.
        exempt = [f for f in findings
                  if f.dimension == OptimizationDimension.META
                  or _is_fleet_oneshot(f)]
        non_exempt = [f for f in findings
                      if f.dimension != OptimizationDimension.META
                      and not _is_fleet_oneshot(f)]
        non_exempt.sort(key=lambda f: sev_rank.get(str(f.severity), 99))
        meta = exempt  # alias kept for the log line below
        # Reserve space for the exempt rows so the total stays under the cap.
        keep = OPTIMIZER_MAX_FINDINGS_PER_CYCLE - len(exempt)
        if keep < 0:
            keep = 0
        non_meta = non_exempt  # alias for the log line
        capped = non_exempt[:keep] + exempt
        _LOGGER.warning(
            "Optimizer cycle produced %d findings (cap=%d) — truncated "
            "to %d highest-severity rows + %d META; %d rows dropped to "
            "protect the DB write queue",
            len(findings), OPTIMIZER_MAX_FINDINGS_PER_CYCLE,
            len(capped) - len(meta), len(meta),
            len(non_meta) - keep,
        )
        return capped

    def _should_skip_for_boot_storm(
        self, findings: list[OptimizationFinding],
    ) -> tuple[bool, str]:
        """v5.2.2 — boot-storm settle gate.

        Returns ``(skip, reason)``. When True, the cycle persists ONLY
        the META sentinel and skips signal dispatch — protecting the
        DB write queue from the cold-boot unavailable-sensor sweep
        that triggered the v5.2.1 incident.

        Triggers:
        1. ``self._cycles_since_start < OPTIMIZER_BOOT_SETTLE_CYCLES``
           (uptime grace — first N cycles).
        2. The fraction of rooms with at least one currently
           ``unavailable`` / ``unknown`` configured sensor exceeds
           ``OPTIMIZER_BOOT_STORM_ROOM_FRACTION`` (boot-storm
           signature).
        """
        if self._cycles_since_start < OPTIMIZER_BOOT_SETTLE_CYCLES:
            return (True, f"uptime_grace "
                    f"(cycle {self._cycles_since_start + 1}/"
                    f"{OPTIMIZER_BOOT_SETTLE_CYCLES})")
        # v5.11.0 D4 (MED-1 fix): boot-storm cache — once we've verified
        # "no boot-storm" once, cache the negative verdict for K cycles
        # so the ~150 state reads per steady-state 30-room cycle stop.
        if self._boot_storm_cache_cycles_remaining > 0:
            self._boot_storm_cache_cycles_remaining -= 1
            return (False, "")
        try:
            total_rooms = 0
            rooms_with_unavailable = 0
            for entry in self._iter_room_entries():
                total_rooms += 1
                merged = {**(entry.data or {}), **(entry.options or {})}
                tracked: list[str] = []
                for key in (CONF_TEMPERATURE_SENSOR, CONF_HUMIDITY_SENSOR,
                            CONF_OCCUPANCY_SENSORS, CONF_MOTION_SENSORS,
                            CONF_MMWAVE_SENSORS):
                    val = merged.get(key)
                    if isinstance(val, list):
                        tracked.extend([v for v in val if isinstance(v, str)])
                    elif isinstance(val, str) and val:
                        tracked.append(val)
                room_has_unavail = False
                for eid in tracked:
                    st = self._state_value(eid)
                    state_str = "" if st is None else str(st.state).lower()
                    if st is None or state_str in ("unavailable", "unknown"):
                        room_has_unavail = True
                        break
                if room_has_unavail:
                    rooms_with_unavailable += 1
                # v5.11.0 F3 (fix-up): the previous in-loop fraction test
                # (running_partial_count / running_partial_total) was
                # broken — one flaky room sorting first produced 1/1 >
                # 0.5, tripping the gate every cycle AND preventing the
                # negative cache from arming. Full-fleet fraction test
                # runs ONCE below after the walk completes. The cache
                # (F3 rider on MED-1) delivers the perf win the
                # short-circuit was meant to; the D9 write-volume
                # tripwire (see F1) is the designated backstop for
                # non-boot mass-unavailability inside the cache TTL.
            # Post-loop full-fleet fraction test.
            if total_rooms > 0:
                _frac = rooms_with_unavailable / total_rooms
                if _frac > OPTIMIZER_BOOT_STORM_ROOM_FRACTION:
                    return (True, (
                        f"boot_storm_signature "
                        f"({rooms_with_unavailable}/{total_rooms} rooms "
                        f"have unavailable sensors, "
                        f"frac={_frac:.2f} > "
                        f"{OPTIMIZER_BOOT_STORM_ROOM_FRACTION:.2f})"
                    ))
            # v5.11.0 D4 — cache the negative verdict for K cycles.
            # NOTE (F3): while the cache is warm the gate is BLIND to a
            # non-boot mass-unavailability spike for up to
            # OPTIMIZER_BOOT_STORM_CACHE_CYCLES cycles. The D9 write-
            # volume tripwire (now complete per F1 — activity_log +
            # digest counted) is the designated backstop for that shape.
            self._boot_storm_cache_cycles_remaining = (
                OPTIMIZER_BOOT_STORM_CACHE_CYCLES
            )
            self._boot_storm_cache_expires_iso = (
                dt_util.utcnow()
                + SCAN_INTERVAL_OPTIMIZATION * OPTIMIZER_BOOT_STORM_CACHE_CYCLES
            ).isoformat()
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug(
                "boot-storm gate check failed; proceeding with cycle: %s",
                exc, exc_info=True,
            )
        return (False, "")

    async def _notify_if_severe(self, finding: OptimizationFinding) -> None:
        if finding.severity not in ("critical", "high"):
            return
        # OPTIMIZER-META-NEVER-PAGES-1 residual (operator 2026-12-27, "Cap AI
        # findings at HIGH"): an LLM-tier finding is capped at HIGH FOR
        # PAGING ONLY, so it takes the normal HIGH route (digest unless
        # allowlisted). Policy lives here in the consumer: the finding
        # object (persisted row, dashboard, digest) keeps its original
        # severity. Deterministic (tier1) CRITICALs are untouched. 12-24:
        # the LLM labelled a corpus-truncation complaint sensor_health, so
        # the META guard below missed it and CRITICAL paged all channels.
        if (finding.severity == "critical"
                and getattr(finding, "created_by", None)
                == OPTIMIZER_CREATED_BY_TIER2_LLM):
            finding = dataclasses.replace(finding, severity="high")
        # OPTIMIZER-META-NEVER-PAGES-1 (2026-11-04): META findings are about
        # the optimizer itself (the only deterministic META producer is the
        # low-severity cycle_ok sentinel, so any critical/high META comes
        # from the LLM tier) — never a house hazard. Measured: 9/9 CRITICAL
        # "URA Optimizer — meta" pages in 30d were the LLM complaining about
        # corpus truncation, some at 01:00-02:30. Persisted + digested as
        # usual; only the NM page is suppressed. Normalise Enum/str/case.
        _dim = getattr(finding.dimension, "value", finding.dimension)
        if str(_dim).lower() == OPTIMIZER_DIMENSION_META:
            _LOGGER.debug(
                "Optimizer META finding not paged (severity=%s): %s",
                finding.severity, finding.description,
            )
            return
        # NM Cycle A (2026-07-20) A2: HIGH findings route to the daily
        # digest by default; only allowlisted dimensions still page NM.
        # CRITICAL always pages. Digest wiring already lives in NM via
        # `_build_optimizer_digest_section` → `opt.format_digest_section()`.
        # NM Cycle A-2 fix-up (C-HIGH-2 / C-HIGH-3, 2026-07-20): defer
        # gate extracted into ``_nm_cycle_a.should_defer_high_to_digest``
        # for mutation-anchored behavioral testing. Semantics are
        # byte-identical: HIGH findings whose dimension isn't in the
        # CM-options allowlist defer to digest; CRITICAL always pages.
        # Read-side normalization (case + Enum-value unwrap) also lives
        # in the helper so a persisted lowercase allowlist matches an
        # Enum-valued finding.dimension. See CONF_OPTIMIZER_NM_HIGH_ALLOWLIST_DIMENSIONS.
        from ._nm_cycle_a import should_defer_high_to_digest
        # FRIGATE-FLEET-DARK fix-up A-HIGH-1 / B1: exempt the
        # camera_input_dark fleet-dark one-shot from the HIGH→digest
        # defer gate. The fleet-dark finding is a once-per-episode
        # operator wake-up — if it gets rolled into the daily digest it
        # defeats the entire tripwire. Keyed on dedup_key[0] rather
        # than on dimension (SENSOR_HEALTH) so the sensor_health
        # dimension's room-level findings keep deferring to digest by
        # default (we are NOT allowlisting all of sensor_health). The
        # bypass wraps the original `if should_defer_high_to_digest(...)`
        # line verbatim so the test_nm_cycle_a2 mutation anchor stays
        # intact (bypass is an outer guard, not a conjunction inside
        # the existing predicate).
        _dkey = getattr(finding, "dedup_key", None)
        _is_fleet_oneshot_finding = (
            isinstance(_dkey, tuple)
            and len(_dkey) >= 1
            and _dkey[0] in _FLEET_ONESHOT_KINDS
        )
        if not _is_fleet_oneshot_finding:
            if should_defer_high_to_digest(self.hass, finding):
                _LOGGER.info(
                    "Optimizer: HIGH finding (dimension=%s) deferred to "
                    "daily digest (not in NM allowlist)",
                    getattr(finding, "dimension", None),
                )
                return
        nm = self.hass.data.get(DOMAIN, {}).get("notification_manager")
        if nm is None:
            return
        # A2 fix-up: cross-cycle dedup so an unchanged high finding
        # (e.g. away+unlocked SECURITY_POSTURE / sustained OVERRIDE_FREQUENCY)
        # doesn't page every 5-min cycle. Suppress re-notify for the same
        # dedup_key for OPTIMIZER_NOTIFY_DEDUP_CYCLES (~12 cycles ≈ 1h).
        try:
            dkey = finding.dedup_key
        except Exception:  # noqa: BLE001
            dkey = None
        if dkey is not None:
            # v5.11.0 D1 (MED-3 fix): TTL decrement moved to per-cycle
            # helper ``_decrement_notify_dedup_ttls`` (called once at
            # end of ``_run_cycle_body``). Previously decremented here
            # per-finding, collapsing the 12-cycle window to ~1.2 cycles
            # in high-severity cycles.
            dkey_str = str(dkey)
            if dkey_str in self._notify_dedup_state:
                _LOGGER.debug(
                    "Optimizer: suppressed re-notify for dedup_key=%s "
                    "(cycles_remaining=%d)",
                    dkey_str, self._notify_dedup_state[dkey_str],
                )
                return
            # Mark this dedup_key as suppressed for the next N cycles.
            self._notify_dedup_state[dkey_str] = (
                OPTIMIZER_NOTIFY_DEDUP_CYCLES
            )
            # v5.11.0 F-MED (A-MED-1 fix-up): record the key as
            # freshly-set THIS cycle so the end-of-cycle decrement
            # skips it exactly once. Otherwise the intended 12-cycle
            # window is collapsed to 11 by the same-cycle decrement.
            if getattr(self, "_notify_dedup_just_set", None) is None:
                self._notify_dedup_just_set = set()
            self._notify_dedup_just_set.add(dkey_str)
        sev_map = {"critical": Severity.CRITICAL, "high": Severity.HIGH}
        # NM-SIGNATURE (2026-10-20): NM.async_notify has never accepted the
        # event_class / dedup_key kwargs; the old first call always raised
        # TypeError and fell back to this exact call. Dedup is enforced
        # above via _notify_dedup_state.
        try:
            await nm.async_notify(
                coordinator_id="optimization",
                severity=sev_map[finding.severity],
                title=f"URA Optimizer — {finding.dimension}",
                message=finding.description,
                hazard_type=None,
                location=finding.target_id or "house",
            )
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug("NM notify failed: %s", exc, exc_info=True)

    async def _flush_cycle_activity_summaries(self) -> None:
        """v5.2.2 fix-up — emit AT MOST ONE activity row per buffer.

        The shadow + below-gate branches of ``_consider_apply`` now
        APPEND to per-cycle buffers instead of calling
        ``_log_activity`` per finding (which previously caused an
        O(N) INSERT into ura_activity_log and O(N) per-row
        ``SIGNAL_ACTIVITY_LOGGED`` dispatches — the SECOND write-flood
        channel found post-v5.2.2 by adversarial review). This method
        drains the buffers as exactly one summary row per non-empty
        buffer (so worst-case 2 activity writes per cycle), preserving
        observability ("the optimizer advised N shadow findings this
        cycle") at O(1) DB cost.

        Sample caps in the summary payload keep the row small so
        ``ura_activity_log`` doesn't bloat under a flood.
        """
        SAMPLE_CAP = 10  # max distinct target ids included in summary
        for action_name, buf in (
            ("shadow_cycle_summary", self._cycle_shadow_log_buffer),
            ("clamped_cycle_summary", self._cycle_clamp_log_buffer),
        ):
            if not buf:
                continue
            count = len(buf)
            try:
                distinct_dims = sorted(
                    {str(r.get("dimension")) for r in buf
                     if r.get("dimension") is not None}
                )
                targets = [
                    str(r.get("target_id")) for r in buf
                    if r.get("target_id")
                ]
                # Stable distinct sample (preserve first-seen order).
                seen: set[str] = set()
                sampled: list[str] = []
                for t in targets:
                    if t in seen:
                        continue
                    seen.add(t)
                    sampled.append(t)
                    if len(sampled) >= SAMPLE_CAP:
                        break
            except Exception:  # noqa: BLE001 — never let summary crash cycle
                distinct_dims = []
                sampled = []
            details = {
                "count": count,
                "dimensions": distinct_dims,
                "rooms_or_targets": sampled,
                "sample_capped_at": SAMPLE_CAP,
            }
            description = (
                f"Optimizer cycle: {count} findings advised as "
                f"{action_name.replace('_cycle_summary', '')} "
                f"across {len(distinct_dims)} dimensions"
            )
            try:
                await self._log_activity(
                    action=action_name, importance="info",
                    description=description, details=details,
                )
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "cycle activity summary flush failed (%s)",
                    action_name, exc_info=True,
                )
        # Always clear buffers after a flush attempt so a partial
        # failure can't bleed into the next cycle's summary.
        self._cycle_shadow_log_buffer.clear()
        self._cycle_clamp_log_buffer.clear()

    async def _log_activity(
        self,
        action: str,
        importance: str,
        description: str,
        details: dict,
        finding: OptimizationFinding | None = None,
    ) -> None:
        """v5.11.0 F1 (fix-up): SINGLE DAO chokepoint for the
        ``ura_activity_log`` OC-attributed write channel.

        Every OC-side activity write flows through this method — the
        22 ``_log_activity`` sites inside ``_apply_action`` (kill-switch,
        clamp, advisory, domain-block, safety-denylist, shadow, ...)
        + ``_flush_cycle_activity_summaries`` all land here. This is
        the SECOND write-flood channel the v5.0-v5.2 postmortem missed
        (per-cycle activity writes could hit ~100/cycle when the LLM
        tier emits ``proposed_action`` findings, entering ``_apply_action``
        for every one). Gating here catches all of it in ONE place.
        """
        # v5.11.0 F1: tripwire gate BEFORE any DAO call. Drop-and-log
        # (do NOT queue) — a latch means we're in regression territory.
        if self._check_write_volume_tripwire():
            return
        logger = self.hass.data.get(DOMAIN, {}).get("activity_logger")
        if logger is None:
            return
        room = None
        zone = None
        if finding is not None and finding.level == "room":
            room = finding.target_id
        if finding is not None and finding.level == "zone":
            zone = finding.target_id
        try:
            await logger.log(
                coordinator="optimization",
                action=action,
                description=description,
                room=room,
                zone=zone,
                importance=importance,
                details=details,
            )
            # v5.11.0 F1: one DAO call = one OC-attributed DB write.
            self._record_db_write()
        except Exception:  # noqa: BLE001
            _LOGGER.debug("activity_logger.log failed", exc_info=True)

    # ------------------------------------------------------------------
    # Scoreboard / sensor exposure
    # ------------------------------------------------------------------

    def _update_scoreboard(self, findings: list[OptimizationFinding]) -> None:
        room_findings: dict[str, list[OptimizationFinding]] = {}
        zone_findings: dict[str, list[OptimizationFinding]] = {}
        open_count = 0
        worst_sev_rank = 99
        _sev_rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        for f in findings:
            if f.dimension == OptimizationDimension.META:
                continue
            open_count += 1
            worst_sev_rank = min(
                worst_sev_rank, _sev_rank.get(f.severity, 99)
            )
            if f.level == "room" and f.target_id:
                room_findings.setdefault(f.target_id, []).append(f)
            elif f.level == "zone" and f.target_id:
                zone_findings.setdefault(f.target_id, []).append(f)
        # 100 if no findings, else 100 - (15 per finding) bounded at 0.
        self._room_scores = {}
        for room, room_fs in room_findings.items():
            self._room_scores[room] = max(0.0, 100.0 - 15.0 * len(room_fs))
        # Phase 3 — per-zone scoreboard (populated when a zone dimension fires).
        self._zone_scores = {}
        for zone_id, zone_fs in zone_findings.items():
            self._zone_scores[zone_id] = max(
                0.0, 100.0 - 15.0 * len(zone_fs)
            )
        if room_findings or zone_findings:
            worst = []
            if room_findings:
                worst.append(min(self._room_scores.values()))
            if zone_findings:
                worst.append(min(self._zone_scores.values()))
            self._house_score = min(worst) if worst else 100.0
        else:
            self._house_score = 100.0
        self._open_findings_count = open_count
        self._worst_open_severity_rank = worst_sev_rank

    @property
    def status(self) -> str:
        """Operator-recalibrated 2026-06-10: "critical" is reserved for an
        actual critical-severity open finding — a pile of HIGHs (e.g. dead
        sensors) reads "degraded", not "critical", so the word keeps
        meaning. Vocabulary unchanged: {healthy, degraded, critical}.
        """
        if getattr(self, "_worst_open_severity_rank", 99) == 0:
            return "critical"
        if self._house_score >= 90:
            return "healthy"
        return "degraded"

    def get_room_score(self, room: str) -> float:
        return self._room_scores.get(room, 100.0)

    def get_zone_score(self, zone_id: str) -> float:
        """Return the current per-zone score (Phase 3).

        100.0 when no zone-level finding fired this cycle; otherwise
        100 - 15 * <count of open zone-level findings for that zone>,
        bounded at 0. Mirrors ``get_room_score``.
        """
        return self._zone_scores.get(zone_id, 100.0)

    def get_open_findings_summary(self) -> dict:
        by_sev = {"critical": 0, "high": 0, "medium": 0, "low": 0}
        by_lvl = {"room": 0, "zone": 0, "house": 0}
        for f in self._last_findings:
            if f.dimension == OptimizationDimension.META:
                continue
            if f.severity in by_sev:
                by_sev[f.severity] += 1
            if f.level in by_lvl:
                by_lvl[f.level] += 1
        return {"by_severity": by_sev, "by_level": by_lvl}

    # ------------------------------------------------------------------
    # Phase 3 — Daily digest builder
    # ------------------------------------------------------------------

    def build_daily_digest_payload(
        self, findings: list[OptimizationFinding] | None = None,
    ) -> dict:
        """Build the digest payload from a list of findings (in-memory).

        Returns a dict with:
          - ``date``: today's local-date ISO string
          - ``generated_at``: UTC ISO timestamp
          - ``findings_count``: int (excludes META sentinel)
          - ``by_severity``: dict[str, int]
          - ``by_dimension``: dict[str, int]
          - ``top``: list of up-to-OPTIMIZER_DIGEST_TOP_N abbreviated finding
            dicts (severity-sorted: critical → high → medium → low)
          - ``house_score``: float (final scoreboard score for the cycle)
        """
        src = findings if findings is not None else list(self._last_findings)
        by_sev: dict[str, int] = {
            "critical": 0, "high": 0, "medium": 0, "low": 0,
        }
        by_dim: dict[str, int] = {}
        real: list[OptimizationFinding] = []
        for f in src:
            if f.dimension == OptimizationDimension.META:
                continue
            if f.severity in by_sev:
                by_sev[f.severity] += 1
            dim = str(f.dimension)
            by_dim[dim] = by_dim.get(dim, 0) + 1
            real.append(f)
        sev_rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        real.sort(key=lambda f: sev_rank.get(f.severity, 99))
        top = []
        for f in real[:OPTIMIZER_DIGEST_TOP_N]:
            top.append({
                "level": f.level,
                "target_id": f.target_id,
                "dimension": str(f.dimension),
                "severity": f.severity,
                "description": f.description,
            })
        now = dt_util.utcnow()
        # B4 fix-up: ``date`` is the user-facing day of coverage — use the
        # local calendar date, not the UTC date (which rolls late-evening
        # local time into the NEXT day). ``generated_at`` stays UTC ISO
        # for stable global ordering.
        return {
            "date": dt_util.now().date().isoformat(),
            "generated_at": now.isoformat(),
            "findings_count": len(real),
            "by_severity": by_sev,
            "by_dimension": by_dim,
            "top": top,
            "house_score": float(self._house_score),
        }

    async def persist_daily_digest(
        self, findings: list[OptimizationFinding] | None = None,
    ) -> int | None:
        """Build + persist a digest row. Returns the new id or None.

        B2 fix-up: NM fires the digest hook once per person per day, so a
        2-person house would persist 2 identical rows. Two layers of dedup:

        1. In-memory ``_last_persisted_digest_date`` short-circuits the
           DB round-trip on the 2nd+ fire of the same calendar day.
        2. The DB-level UNIQUE(date) + ON CONFLICT DO UPDATE in
           ``log_daily_digest`` is the durable safety net (covers cross-
           restart and timing races).
        """
        database = self.hass.data.get(DOMAIN, {}).get("database")
        if database is None or not hasattr(database, "log_daily_digest"):
            return None
        payload = self.build_daily_digest_payload(findings=findings)
        today = payload["date"]
        last = getattr(self, "_last_persisted_digest_date", None)
        if last == today:
            _LOGGER.debug(
                "Optimizer: digest already persisted for %s; skipping "
                "duplicate write (in-memory once-per-day guard)", today,
            )
            return None
        # v5.11.0 F1: tripwire gate — a latched persistence-suspend
        # must also suppress the once-a-day digest write, otherwise a
        # regressed OC could still hit the DB via the digest DAO.
        if self._check_write_volume_tripwire():
            _LOGGER.info(
                "Optimizer: persistence suspended by tripwire; "
                "dropping daily digest write for %s", today,
            )
            return None
        try:
            row_id = await database.log_daily_digest(
                date=today,
                generated_at=payload["generated_at"],
                findings_count=payload["findings_count"],
                by_severity=payload["by_severity"],
                by_dimension=payload["by_dimension"],
                summary=payload,
            )
            # Only mark as persisted on a successful write; a None return
            # means the DAO rejected the row (e.g. None date) and we want
            # the next call to retry.
            if row_id is not None:
                self._last_persisted_digest_date = today
                # v5.11.0 F1: one DAO call = one OC-attributed DB write.
                self._record_db_write()
            return row_id
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("persist_daily_digest failed: %s", exc)
            return None

    def format_digest_section(
        self, findings: list[OptimizationFinding] | None = None,
    ) -> str:
        """Render a short text section for the NM person digest.

        Lines:
          ``Optimizer (N findings, house score X):``
          ``  ! 2x high - <description>``
        Returns an empty string when there are zero non-META findings, so
        the NM hook can skip appending entirely on a clean day.
        """
        payload = self.build_daily_digest_payload(findings=findings)
        count = payload["findings_count"]
        if count == 0:
            return ""
        lines = [
            f"Optimizer ({count} findings, house score "
            f"{payload['house_score']:.0f}):",
        ]
        for entry in payload["top"]:
            sev = str(entry.get("severity", "")).lower()
            icon = "!!" if sev in ("critical", "high") else "!"
            desc = entry.get("description", "")
            lines.append(f"  {icon} {sev} - {desc}")
        return "\n".join(lines)
