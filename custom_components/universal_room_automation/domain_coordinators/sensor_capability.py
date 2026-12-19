"""Sensor CAPABILITY layer (SENSOR-CAPABILITY-1, D1).

Plan: ``docs/planning/PLANNING_sensor_capability_vs_role.md``.

The three CONF sensor lists (``CONF_MOTION_SENSORS`` / ``CONF_MMWAVE_SENSORS``
/ ``CONF_OCCUPANCY_SENSORS``) remain the WIRING declaration: they tell URA
what to subscribe to, and their kind labels stay ``TIER1_KINDS``-valued for
the substrate dispatch channel (I3 — see
``presence._audit_provenance_invariants``).

CAPABILITY sits above the wiring. It answers "what IS this hardware?"
(bed / mmwave / camera-presence / …) — a superset of ``TIER1_KINDS``.
Operator declares only the ambiguous cases via
``CONF_SENSOR_CAPABILITIES``; for every other entity, capability derives
1:1 from CONF-list membership so that with NO declarations, behaviour is
byte-identical to today (invariant I1).

This module is PURE: no HA imports, no I/O, no listeners. It reads a
room_config dict (as produced by ``{**entry.data, **entry.options}``) and
an entity_id and returns a ``SensorCapability`` (or ``None`` when the
entity is not wired into the room's Tier-1 sensor set).

Consumed by :mod:`sensor_role` — that module runs the role-query matrix
against a capability, per query.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Callable, Dict, Mapping, Optional

from ..const import (
    CAPABILITY_KIND_BED,
    CAPABILITY_KIND_BLE_PRESENCE,
    CAPABILITY_KIND_CAMERA_PRESENCE,
    CAPABILITY_KIND_MMWAVE,
    CAPABILITY_KIND_MOTION,
    CAPABILITY_KIND_OCCUPANCY,
    CAPABILITY_KIND_PIR,
    CAPABILITY_KIND_PIR_SPLIT,
    CONF_MMWAVE_SENSORS,
    CONF_MOTION_SENSORS,
    CONF_OCCUPANCY_SENSORS,
    CONF_SENSOR_CAPABILITIES,
    FAILURE_MODE_CORRELATED_BRIDGE,
    FAILURE_MODE_CORRELATED_WIRELESS,
    FAILURE_MODE_PHYSICAL_INDEPENDENT,
    FAILURE_MODE_UNKNOWN,
    FAILURE_MODES,
    TIER1_CAPABILITIES,
    TRUST_CLASS_STRONG_EVIDENCE,
    TRUST_CLASS_WEAK_WITNESS,
    TRUST_CLASS_WITNESS,
    TRUST_CLASSES,
)

_LOGGER = logging.getLogger(__name__)

# D-MEDIUM-1 (2026-08-09): kinds that would leave a motion-wired entity
# invisible to D2. The candidate loop iterates the mmwave+occupancy CONF
# lists only; the corroborator loop requires CORROBORATOR_FOR_ROOM. An
# override that maps a motion-wired entity to mmwave/occupancy is neither
# scored nor corroborates — it silently disappears. The validator rejects
# such an override.
_NON_CORROBORATOR_KINDS: frozenset = frozenset({
    CAPABILITY_KIND_MMWAVE,
    CAPABILITY_KIND_OCCUPANCY,
})

# ----------------------------------------------------------------------
# CONF-list -> default (kind, trust_class, failure_mode)
# ----------------------------------------------------------------------
#
# These are the byte-identical defaults for entities appearing ONLY in a
# CONF list with no ``CONF_SENSOR_CAPABILITIES`` entry. They are the
# encoding of today's implicit rule: "the CONF list IS the kind".
#
# Trust class defaults are conservative: motion (PIR) is a "witness"
# (transitions carry corroboration weight but a stuck PIR is not
# unspoofable), mmwave/occupancy are "weak_witness" (they are the very
# sensors D2 watches for stuck behaviour).
_DEFAULT_TRUST_BY_CONF_KIND: Dict[str, str] = {
    CAPABILITY_KIND_MOTION: TRUST_CLASS_WITNESS,
    CAPABILITY_KIND_MMWAVE: TRUST_CLASS_WEAK_WITNESS,
    CAPABILITY_KIND_OCCUPANCY: TRUST_CLASS_WEAK_WITNESS,
}
_DEFAULT_FAILURE_MODE_BY_CONF_KIND: Dict[str, str] = {
    CAPABILITY_KIND_MOTION: FAILURE_MODE_UNKNOWN,
    CAPABILITY_KIND_MMWAVE: FAILURE_MODE_UNKNOWN,
    CAPABILITY_KIND_OCCUPANCY: FAILURE_MODE_UNKNOWN,
}

# Extended vocabulary defaults for operator-declared capabilities (used
# when the operator declares "kind" but omits trust_class / failure_mode).
DEFAULT_TRUST_BY_KIND: Dict[str, str] = {
    CAPABILITY_KIND_MOTION: TRUST_CLASS_WITNESS,
    CAPABILITY_KIND_MMWAVE: TRUST_CLASS_WEAK_WITNESS,
    CAPABILITY_KIND_OCCUPANCY: TRUST_CLASS_WEAK_WITNESS,
    CAPABILITY_KIND_PIR: TRUST_CLASS_WITNESS,
    CAPABILITY_KIND_PIR_SPLIT: TRUST_CLASS_WITNESS,
    CAPABILITY_KIND_BED: TRUST_CLASS_STRONG_EVIDENCE,
    CAPABILITY_KIND_CAMERA_PRESENCE: TRUST_CLASS_WITNESS,
    CAPABILITY_KIND_BLE_PRESENCE: TRUST_CLASS_WITNESS,
}
DEFAULT_FAILURE_MODE_BY_KIND: Dict[str, str] = {
    CAPABILITY_KIND_MOTION: FAILURE_MODE_UNKNOWN,
    CAPABILITY_KIND_MMWAVE: FAILURE_MODE_UNKNOWN,
    CAPABILITY_KIND_OCCUPANCY: FAILURE_MODE_UNKNOWN,
    CAPABILITY_KIND_PIR: FAILURE_MODE_UNKNOWN,
    CAPABILITY_KIND_PIR_SPLIT: FAILURE_MODE_UNKNOWN,
    CAPABILITY_KIND_BED: FAILURE_MODE_PHYSICAL_INDEPENDENT,
    CAPABILITY_KIND_CAMERA_PRESENCE: FAILURE_MODE_CORRELATED_BRIDGE,
    CAPABILITY_KIND_BLE_PRESENCE: FAILURE_MODE_CORRELATED_WIRELESS,
}

# Precedence order for CONF-list membership. Matches
# ``occupancy_substrate._KIND_PRECEDENCE`` byte-for-byte (motion → mmwave
# → occupancy). An entity appearing in multiple CONF lists resolves to
# the FIRST match in this tuple — the same precedence the substrate uses
# at ``occupancy_substrate.py:79``. See P15 in
# ``docs/planning/CATALOG_cross_correlation_primitives.md``.
_CONF_PRECEDENCE: tuple = (
    (CAPABILITY_KIND_MOTION, CONF_MOTION_SENSORS),
    (CAPABILITY_KIND_MMWAVE, CONF_MMWAVE_SENSORS),
    (CAPABILITY_KIND_OCCUPANCY, CONF_OCCUPANCY_SENSORS),
)


@dataclass(frozen=True)
class SensorCapability:
    """Immutable per-entity capability descriptor.

    Attributes:
        kind: capability vocabulary; ∈ ``TIER1_CAPABILITIES``.
        trust_class: ∈ ``TRUST_CLASSES``.
        failure_mode: ∈ ``FAILURE_MODES``.
        source: ``"conf_list"`` (derived from CONF membership) or
            ``"override"`` (operator-declared via
            ``CONF_SENSOR_CAPABILITIES``).
    """

    kind: str
    trust_class: str
    failure_mode: str
    source: str  # "conf_list" | "override"


def _conf_list_kind(
    room_config: Mapping[str, object], entity_id: str,
) -> Optional[str]:
    """Return the CONF-list-derived kind for ``entity_id`` in this room,
    or None if the entity is not in any of the three Tier-1 CONF lists.

    Precedence matches ``occupancy_substrate._KIND_PRECEDENCE``.
    """
    for kind, conf_key in _CONF_PRECEDENCE:
        try:
            entities = room_config.get(conf_key, []) or []  # type: ignore[union-attr]
        except (AttributeError, TypeError):
            # A-LOW-4 (2026-08-10): narrowed from `except Exception` so a
            # genuine misuse (non-mapping room_config, non-iterable slot)
            # propagates loudly in tests; keep the fail-open shape on the
            # narrowed catch — the two error types cover both the missing-
            # `.get` case and a slot that is not a container.
            entities = []
        if entity_id in entities:
            return kind
    return None


def derive_capability(
    room_config: Mapping[str, object], entity_id: str,
) -> Optional[SensorCapability]:
    """Return the resolved capability for ``entity_id`` in ``room_config``.

    Precedence:

    1. If an operator declaration exists in
       ``room_config[CONF_SENSOR_CAPABILITIES][entity_id]``, it wins.
       Only ``"kind"`` is required — trust_class/failure_mode default per
       kind. Unknown kind / trust_class / failure_mode falls THROUGH to
       the CONF-list derivation (the override is treated as absent) so a
       malformed operator entry cannot silently take effect.
    2. Otherwise, CONF-list membership determines the kind and the
       byte-identical default trust/failure values.
    3. Otherwise, ``None`` (the entity is not part of this room's
       Tier-1 wiring — the substrate would not have subscribed to it).

    Pure: no side effects, no HA calls. Safe to call per-tick.
    """
    if not entity_id:
        return None
    overrides = {}
    try:
        raw = room_config.get(CONF_SENSOR_CAPABILITIES) or {}  # type: ignore[union-attr]
        if isinstance(raw, dict):
            overrides = raw
    except (AttributeError, TypeError):
        # A-LOW-4 (2026-08-10): narrowed from `except Exception` — see
        # `_conf_list_kind` for the rationale. A genuine misuse should
        # surface in tests, not be silently swallowed.
        overrides = {}

    override = overrides.get(entity_id) if overrides else None
    if isinstance(override, dict):
        kind = override.get("kind")
        if kind in TIER1_CAPABILITIES:
            trust = override.get("trust_class") or DEFAULT_TRUST_BY_KIND.get(
                kind, TRUST_CLASS_WITNESS,
            )
            if trust not in TRUST_CLASSES:
                trust = DEFAULT_TRUST_BY_KIND.get(kind, TRUST_CLASS_WITNESS)
            failure = (
                override.get("failure_mode")
                or DEFAULT_FAILURE_MODE_BY_KIND.get(kind, FAILURE_MODE_UNKNOWN)
            )
            return SensorCapability(
                kind=kind,
                trust_class=trust,
                failure_mode=failure,
                source="override",
            )
        # Malformed override — fall through to CONF-list derivation.
        # D-LOW-2 (2026-08-09): the config/options flow validator rejects
        # unknown/missing kinds, but a hand-edited .storage payload
        # bypasses that guardrail. Log a WARN so the operator can see
        # WHY their bed override "isn't taking effect".
        _LOGGER.warning(
            "sensor_capability: override for entity '%s' has invalid or "
            "missing 'kind' (%r) — falling back to CONF-list derivation. "
            "Valid kinds: %s",
            entity_id, kind, sorted(TIER1_CAPABILITIES),
        )

    conf_kind = _conf_list_kind(room_config, entity_id)
    if conf_kind is None:
        return None
    return SensorCapability(
        kind=conf_kind,
        trust_class=_DEFAULT_TRUST_BY_CONF_KIND[conf_kind],
        failure_mode=_DEFAULT_FAILURE_MODE_BY_CONF_KIND[conf_kind],
        source="conf_list",
    )


def validate_capabilities_payload(
    room_config: Mapping[str, object],
    payload: Mapping[str, Mapping[str, str]],
) -> list[str]:
    """Return a list of human-readable validation errors; empty = valid.

    Used by the config/options flow save handler. Enforces:

    * every entity_id is present in one of the room's three CONF lists;
    * ``"kind"`` is REQUIRED and MUST be in ``TIER1_CAPABILITIES``
      (HIGH-A1 2026-08-09 fix-up: a missing ``kind`` used to slip past,
      then silently fall through to CONF-list derivation — no-op'ing the
      operator's declaration);
    * ``"trust_class"`` (if present) is in ``TRUST_CLASSES``;
    * ``"failure_mode"`` (if present) is in ``FAILURE_MODES``
      (MED-A2 2026-08-09 fix-up: typos would flow verbatim onto the
      dataclass and downstream corroboration logic);
    * an override MUST NOT make a ``motion``-wired entity invisible to
      D2 by mapping it to an mmwave/occupancy kind (D-MEDIUM-1
      2026-08-09 fix-up — the entity would be scored by neither loop).
    * every entry is a dict.
    """
    errors: list[str] = []
    if not isinstance(payload, dict):
        return ["sensor_capabilities must be a mapping"]
    known: set = set()
    motion_wired: set = set()
    try:
        motion_wired = set(
            room_config.get(CONF_MOTION_SENSORS, []) or [],  # type: ignore[union-attr]
        )
    except Exception:  # pragma: no cover — defensive
        motion_wired = set()
    for _kind, conf_key in _CONF_PRECEDENCE:
        try:
            known.update(room_config.get(conf_key, []) or [])  # type: ignore[union-attr]
        except Exception:  # pragma: no cover — defensive
            pass
    for entity_id, decl in payload.items():
        if not isinstance(decl, dict):
            errors.append(
                f"capability for '{entity_id}' must be a dict, got "
                f"{type(decl).__name__}"
            )
            continue
        if entity_id not in known:
            errors.append(
                f"entity '{entity_id}' is not in this room's motion / "
                f"mmwave / occupancy CONF lists — add it to the "
                f"appropriate list before declaring a capability"
            )
        kind = decl.get("kind")
        if kind is None:
            errors.append(
                f"entity '{entity_id}': 'kind' is required "
                f"(allowed: {sorted(TIER1_CAPABILITIES)})"
            )
        elif kind not in TIER1_CAPABILITIES:
            errors.append(
                f"entity '{entity_id}': unknown capability kind "
                f"'{kind}' (allowed: {sorted(TIER1_CAPABILITIES)})"
            )
        elif (
            entity_id in motion_wired
            and kind in _NON_CORROBORATOR_KINDS
        ):
            # D-MEDIUM-1: motion-wired entity flipped to a non-
            # corroborator kind would be invisible to BOTH D2 loops.
            errors.append(
                f"entity '{entity_id}' is wired via "
                f"CONF_MOTION_SENSORS; declaring kind='{kind}' would "
                f"remove it from the D2 corroborator set AND leave it "
                f"outside the candidate loop (which iterates only the "
                f"mmwave / occupancy CONF lists) — the entity would "
                f"contribute nothing. Move it to the appropriate CONF "
                f"list first, or declare a corroborator-capable kind."
            )
        trust = decl.get("trust_class")
        if trust is not None and trust not in TRUST_CLASSES:
            errors.append(
                f"entity '{entity_id}': unknown trust_class '{trust}' "
                f"(allowed: {sorted(TRUST_CLASSES)})"
            )
        failure = decl.get("failure_mode")
        if failure is not None and failure not in FAILURE_MODES:
            errors.append(
                f"entity '{entity_id}': unknown failure_mode "
                f"'{failure}' (allowed: {sorted(FAILURE_MODES)})"
            )
    return errors


# ----------------------------------------------------------------------
# Fan-noise running rejection (PLANNING_fan_noise_running_rejection.md
# Rev 2, C2 + C4). Pure — the HA device-registry read lives with its
# callers (``fan_veto.resolve_sensor_family``).
# ----------------------------------------------------------------------

# C2: capability kinds that a running fan cannot fake. ZV (filed under
# CONF_MOTION_SENSORS -> kind "motion") is fan-immune in steady state
# (SENSOR_FLEET_CLASSES.md Rule 3); the ~5-min post-fan-on transient is
# NOT gated here (deferred: FAN-ZV-POWERON-TRANSIENT-GATE-1).
_FAN_IMMUNE_WITNESS_KINDS: frozenset = frozenset({
    CAPABILITY_KIND_MOTION,
    CAPABILITY_KIND_PIR,
    CAPABILITY_KIND_PIR_SPLIT,
    CAPABILITY_KIND_BED,
    CAPABILITY_KIND_CAMERA_PRESENCE,
    CAPABILITY_KIND_BLE_PRESENCE,
})


def is_fan_immune_witness(
    room_config: Mapping[str, object], entity_id: str,
) -> bool:
    """True iff ``entity_id``'s capability in this room is fan-immune.

    Classifies by capability (CONF-list membership + operator override via
    ``CONF_SENSOR_CAPABILITIES``), never by entity name. Callers that also
    need the model-id radar safety net consult
    ``fan_veto.resolve_sensor_family`` separately.
    """
    cap = derive_capability(room_config, entity_id)
    return cap is not None and cap.kind in _FAN_IMMUNE_WITNESS_KINDS


# C4: sensor family by device-registry model id (rung 1 — empirical,
# review-only). Key = ``device.model_id``, or ``device.model`` when the
# integration leaves model_id unset (ESPHome devices: LD2410 / Screek /
# Seeed carry model_id None — measured 2026-10-11 pre-ship audit,
# docs/planning/AUDIT_motion_sensors_live_models.md).
SENSOR_FAMILY_ZIGBEE_ZK_ZX: str = "zigbee_zk_zx"
SENSOR_FAMILY_LD24XX: str = "ld24xx"
SENSOR_FAMILY_GENERIC_RADAR: str = "generic_radar"
SENSOR_FAMILY_ZIGBEE_ZV: str = "zigbee_zv"
SENSOR_FAMILY_PIR: str = "pir"
# BED-SENSOR-P22-STILL-HOLDER-1: pressure bed sensor (holds a still person).
SENSOR_FAMILY_BED_PRESSURE: str = "bed_pressure"
SENSOR_FAMILY_UNKNOWN: str = "unknown"

FAMILY_BY_MODEL_ID: Dict[str, str] = {
    "ZG-204ZK": SENSOR_FAMILY_ZIGBEE_ZK_ZX,
    "ZG-204ZX": SENSOR_FAMILY_ZIGBEE_ZK_ZX,
    "HLK-LD2410": SENSOR_FAMILY_LD24XX,
    "HLK-LD2412": SENSOR_FAMILY_LD24XX,
    "LD2410": SENSOR_FAMILY_LD24XX,
    "LD2412": SENSOR_FAMILY_LD24XX,
    "Human_Presence_Sensor": SENSOR_FAMILY_GENERIC_RADAR,  # Screek
    "mmwave_kit": SENSOR_FAMILY_GENERIC_RADAR,  # Seeed
    "mr60bha2_kit": SENSOR_FAMILY_GENERIC_RADAR,  # Seeed
    "mr60fda2_kit": SENSOR_FAMILY_GENERIC_RADAR,  # Seeed
    "VZM32-SN": SENSOR_FAMILY_GENERIC_RADAR,  # Inovelli mmWave dimmer
    # Meross MS600 mmWave (Meross-cloud entity: model_id None, model
    # carries the firmware). Exact string — a firmware bump changes the
    # key; re-run scripts/fan_noise/audit_motion_sensors_models.py.
    "ms600 9.0.0": SENSOR_FAMILY_GENERIC_RADAR,
    # S3b (2026-11-15): the meross_lan device record that OWNS the
    # `..._sensor_presence_motion` bit carries model "ms600-un" (model_id
    # None); each room also has an "ms600 9.0.0" record (same meross_lan
    # identifier). Verified in the live core.device_registry.
    "ms600-un": SENSOR_FAMILY_GENERIC_RADAR,
    "16897": SENSOR_FAMILY_GENERIC_RADAR,  # Meross Smart Presence (Matter)
    "ZG-204ZV": SENSOR_FAMILY_ZIGBEE_ZV,
    "ZG-204Z": SENSOR_FAMILY_PIR,
    "SNZB-03P": SENSOR_FAMILY_PIR,
    # BED-SENSOR-P22-STILL-HOLDER-1 (2026-12-19): ElevatedSensors bed
    # pressure sensor (ESPHome). Live core.device_registry: manufacturer
    # ElevatedSensors, model "BedPresenceMk1", model_id None (the entities
    # resolve to that record). Keyed on the product model, never on the
    # board string "esp32-c3-devkitm-1", which many ESPHome devices share.
    "BedPresenceMk1": SENSOR_FAMILY_BED_PRESSURE,
}

# Families that are radars a fan can drive (C2 model-id safety net).
RADAR_SENSOR_FAMILIES: frozenset = frozenset({
    SENSOR_FAMILY_ZIGBEE_ZK_ZX,
    SENSOR_FAMILY_LD24XX,
    SENSOR_FAMILY_GENERIC_RADAR,
})

# BED-SENSOR-P22-STILL-HOLDER-1: bed families (still holders, P22 bed
# exemption candidates). Not radar families (no fan / recheck effect).
BED_SENSOR_FAMILIES: frozenset = frozenset({SENSOR_FAMILY_BED_PRESSURE})

# C4 recheck-window multiplier per family (rung 1). ZK/ZX measured p90
# clear 345 s; LD24xx NOT measured in the 7-day window — 3.0 is an
# explicit assumption checked in week 1; generic radar measured p90 600 s.
# A family absent here (unknown / non-radar) -> 1.0 (byte-identical v1).
SENSOR_FAMILY_RECHECK_FACTOR: Dict[str, float] = {
    SENSOR_FAMILY_ZIGBEE_ZK_ZX: 2.0,
    SENSOR_FAMILY_LD24XX: 3.0,
    SENSOR_FAMILY_GENERIC_RADAR: 1.5,
}
DEFAULT_SENSOR_FAMILY_RECHECK_FACTOR: float = 1.0


# Review A-M1: firmware-suffixed model strings ("ms600 9.0.0") — match on
# the first whitespace token, case-insensitive, so a firmware bump does
# not re-admit the radar.
FAMILY_BY_MODEL_TOKEN: Dict[str, str] = {
    "ms600": SENSOR_FAMILY_GENERIC_RADAR,  # Meross MS600 mmWave
}


def family_for_model(
    model_id: Optional[str], model: Optional[str] = None,
) -> str:
    """Map a device's model_id (fallback: model) to a sensor family.
    Exact key first, then the first token of either string (lower-case)
    against ``FAMILY_BY_MODEL_TOKEN``."""
    for key in (model_id, model):
        if key and key in FAMILY_BY_MODEL_ID:
            return FAMILY_BY_MODEL_ID[key]
    for key in (model_id, model):
        token = _first_model_token(key)
        if token:
            fam = FAMILY_BY_MODEL_TOKEN.get(token)
            if fam is not None:
                return fam
    return SENSOR_FAMILY_UNKNOWN


# S3b (2026-11-15): first token split on whitespace, hyphen or underscore,
# so a regional / firmware suffix ("ms600-un", "ms600_eu", "ms600 9.0.0")
# resolves the same family as the bare model.
_MODEL_TOKEN_SPLIT = re.compile(r"[\s\-_]+")


def _first_model_token(key: object) -> str:
    if not isinstance(key, str):
        return ""
    parts = [p for p in _MODEL_TOKEN_SPLIT.split(key.strip()) if p]
    return parts[0].lower() if parts else ""


# ----------------------------------------------------------------------
# OCCUPANCY-SOURCE-FOLLOWS-CAPABILITY-1
# (docs/planning/PLANNING_occupancy_source_follows_capability.md Rev 2)
# ----------------------------------------------------------------------

# D6 kill switch (rung 1 — module constant, review-only to flip). True:
# the six fan-noise trust sites (D2 gate, D2 latch clear + suppression,
# presence fan-interference gate, recheck eligibility history,
# _still_armed_eligible live tick, recheck VACATED gate) and the recheck
# family factor read the per-tick CAPABILITY radar-sole value. False:
# every site falls back to its pre-cycle CONF-list predicate
# (``occupancy_source == "mmwave"`` / ``presence_detected`` / provenance
# kind labels / CONF_MMWAVE_SENSORS-only families) — byte-identical old
# behaviour.
OCCUPANCY_SOURCE_CAPABILITY_ROUTING_ENABLED: bool = True


def capability_routing_enabled() -> bool:
    """Read the D6 kill switch at call time (so a flip needs no reload of
    the consumer modules)."""
    return bool(OCCUPANCY_SOURCE_CAPABILITY_ROUTING_ENABLED)


def is_radar_capability(
    room_config: Mapping[str, object],
    entity_id: str,
    family_of: Callable[[], str],
) -> bool:
    """D1a: positive-evidence radar classification (pure).

    Order: operator override wins both ways (``kind: mmwave`` -> True; any
    other valid override kind -> False, even when the device family is a
    radar); else CONF-list kind ``mmwave`` -> True; else the device family
    (``family_of()``, called lazily) in :data:`RADAR_SENSOR_FAMILIES`.
    Anything else (bed, PIR, occupancy-kind, unknown family) -> False.
    """
    cap = derive_capability(room_config, entity_id)
    if cap is not None and cap.source == "override":
        return cap.kind == CAPABILITY_KIND_MMWAVE
    if cap is not None and cap.kind == CAPABILITY_KIND_MMWAVE:
        return True
    return family_of() in RADAR_SENSOR_FAMILIES


# ----------------------------------------------------------------------
# S1 (stuck-sensor truth, PLANNING_stuck_sensor_truth.md rev 2) — the P22
# off-gap class gate. Two properties, named separately (SENSOR_FLEET_CLASSES
# rule 3): `is_fan_immune_witness` is NOT this predicate (it is True for
# bed / camera / BLE, which hold a still person).
# ----------------------------------------------------------------------

# Kinds that hold a still person (a long `on` may be a sleeper).
_STILL_HOLDER_KINDS: frozenset = frozenset({
    CAPABILITY_KIND_MMWAVE,
    CAPABILITY_KIND_BED,
    CAPABILITY_KIND_CAMERA_PRESENCE,
    CAPABILITY_KIND_BLE_PRESENCE,
})

# Device families measured motion-class (cannot hold a still person).
P22_MOTION_CLASS_FAMILIES: frozenset = frozenset({
    SENSOR_FAMILY_ZIGBEE_ZV,
    SENSOR_FAMILY_PIR,
})


def is_still_holder(
    cap: Optional[SensorCapability], family: str,
) -> bool:
    """True iff the input can hold a still person (pure).

    An operator override (``CONF_SENSOR_CAPABILITIES``) decides both ways;
    else the CONF-list kind ``mmwave`` (the presence_sensors list) or a
    radar device family (``RADAR_SENSOR_FAMILIES``, incl. the MS600 bit by
    registry model) makes it a still holder.
    """
    if cap is not None and cap.source == "override":
        return cap.kind in _STILL_HOLDER_KINDS
    if cap is not None and cap.kind in _STILL_HOLDER_KINDS:
        return True
    return family in RADAR_SENSOR_FAMILIES or family in BED_SENSOR_FAMILIES


# Registry device class a bed-family entity must carry to be bed-class (the
# bed device also exposes a connectivity `_status` sensor and raw / either /
# both bits; review LOW-1).
P22_BED_DEVICE_CLASS: str = "occupancy"


def is_p22_bed_class(
    cap: Optional[SensorCapability], family: str,
    device_class: Optional[str],
) -> bool:
    """BED-SENSOR-P22-STILL-HOLDER-1: True iff the input gets the P22 bed
    exemption + cap (pure).

    An operator override decides (``kind: bed`` only); else the registry
    device family is a bed family AND the registry device class is
    ``occupancy``. Never an entity-id test. Radars cannot satisfy it (their
    kind is mmwave / their family is a radar family). ``cap`` None -> False.
    """
    if cap is None:
        return False
    if cap.source == "override":
        return cap.kind == CAPABILITY_KIND_BED
    return (
        family in BED_SENSOR_FAMILIES
        and device_class == P22_BED_DEVICE_CLASS
    )


def is_p22_motion_class(
    cap: Optional[SensorCapability], family: str,
) -> bool:
    """True iff the P22 off-gap tolerance applies: a room input that is
    not a still holder AND whose device family is a known motion-class
    family (ZG-204ZV mmWave-motion, PIR). Unknown family -> False."""
    if cap is None:
        return False
    if is_still_holder(cap, family):
        return False
    return family in P22_MOTION_CLASS_FAMILIES


def family_recheck_factor(family: str) -> float:
    """C4 window multiplier for a resolved family (unknown -> 1.0)."""
    return float(
        SENSOR_FAMILY_RECHECK_FACTOR.get(
            family, DEFAULT_SENSOR_FAMILY_RECHECK_FACTOR,
        )
    )
