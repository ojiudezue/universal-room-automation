"""GARAGE-ARRIVE-DEPART-AUTO-1 car-count build (PLANNING_garage_car_count.md rev 2 §5a).

Pure derivation of a garage door's CAR cameras and their Frigate object-count
sensors, through the entity / device registries only (never an entity-id
string, rule REGISTRY-NOT-NAMES). No Home Assistant imports: every registry
read is an injected callable, so the module is testable on fake registries.

Frigate identity (verified on the host, plan §1): an object count's
``unique_id`` is ``"<entry_id>:sensor_object_count:<name>_<obj>"`` (total) or
``"<entry_id>:sensor_active_object_count:<name>_<obj>"`` (moving). A camera's
own ``unique_id`` is ``"<entry_id>:camera:<name>"``. A Frigate ZONE carries the
same count scheme on its OWN device, so requiring the count to sit on the
camera's device excludes every zone.

Rule (§5a): a door's car cameras = every enabled Frigate ``camera`` entity whose
registry device carries ``sensor_object_count:<name>_car`` and whose area
(entity, else device) is the door's area, MINUS the door's approach cameras by
PHYSICAL device (the caller passes the sibling-matched device set, build
correction R-MEDIUM-1). A non-empty explicit override is used verbatim. More
than one camera left with no approach designation = no car signal + a health
item (never guessed by name).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

FRIGATE_PLATFORM = "frigate"
COUNT_TOTAL = "sensor_object_count"
COUNT_ACTIVE = "sensor_active_object_count"
OBJ_CAR = "car"
OBJ_PERSON = "person"

SOURCE_EXPLICIT = "explicit"
SOURCE_DERIVED = "derived"
SOURCE_NONE = "none"


@dataclass
class CameraCounts:
    """The Frigate object-count sensors on ONE camera's registry device."""

    camera: str
    device_id: str | None = None
    car_total: list[str] = field(default_factory=list)
    car_active: list[str] = field(default_factory=list)
    person_total: list[str] = field(default_factory=list)


@dataclass
class CarSources:
    """One door's car-signal sources (snapshot ``garage_auto_car_sources``)."""

    cameras: list[str] = field(default_factory=list)
    source: str = SOURCE_NONE
    health: list[str] = field(default_factory=list)
    counts: dict[str, CameraCounts] = field(default_factory=dict)
    devices: set[str] = field(default_factory=set)

    @property
    def car_total(self) -> list[str]:
        return [e for c in self.cameras if c in self.counts for e in self.counts[c].car_total]

    @property
    def car_active(self) -> list[str]:
        return [e for c in self.cameras if c in self.counts for e in self.counts[c].car_active]

    @property
    def person_total(self) -> list[str]:
        return [e for c in self.cameras if c in self.counts for e in self.counts[c].person_total]


def _uid_parts(ent: Any) -> list[str]:
    uid = getattr(ent, "unique_id", None)
    if not isinstance(uid, str):
        return []
    return uid.split(":")


def _domain(ent: Any) -> str:
    eid = getattr(ent, "entity_id", "") or ""
    return str(getattr(ent, "domain", None) or eid.split(".", 1)[0])


def frigate_camera_name(ent: Any) -> str | None:
    """``<name>`` from a Frigate camera's ``unique_id`` ``<entry>:camera:<name>``;
    None for any other entity."""
    if ent is None or getattr(ent, "platform", None) != FRIGATE_PLATFORM:
        return None
    if _domain(ent) != "camera":
        return None
    parts = _uid_parts(ent)
    if len(parts) < 3 or parts[1] != "camera" or not parts[2]:
        return None
    return ":".join(parts[2:])


def camera_counts(
    camera: str,
    *,
    entity: Callable[[str], Any],
    device_entities: Callable[[str], Iterable[Any]],
) -> CameraCounts:
    """The car / person count sensors on ``camera``'s own registry device.

    ``entity(eid)`` = the registry entry; ``device_entities(device_id)`` = the
    ENABLED registry entries on that device. A non-Frigate camera, or one with
    no device, has no counts."""
    out = CameraCounts(camera=camera)
    ent = entity(camera)
    name = frigate_camera_name(ent)
    did = getattr(ent, "device_id", None) if ent is not None else None
    out.device_id = did
    if name is None or not did:
        return out
    for sib in device_entities(did) or []:
        if getattr(sib, "platform", None) != FRIGATE_PLATFORM or _domain(sib) != "sensor":
            continue
        parts = _uid_parts(sib)
        if len(parts) < 3:
            continue
        kind, obj_name = parts[1], ":".join(parts[2:])
        eid = getattr(sib, "entity_id", None)
        if not eid:
            continue
        if obj_name == f"{name}_{OBJ_CAR}":
            if kind == COUNT_TOTAL:
                out.car_total.append(eid)
            elif kind == COUNT_ACTIVE:
                out.car_active.append(eid)
        elif obj_name == f"{name}_{OBJ_PERSON}" and kind == COUNT_TOTAL:
            out.person_total.append(eid)
    out.car_total.sort()
    out.car_active.sort()
    out.person_total.sort()
    return out


def derive_car_cameras(
    *,
    door_area: str | None,
    override: list[str] | None,
    approach_designated: bool,
    approach_devices: set[str],
    all_entities: Iterable[Any],
    entity: Callable[[str], Any],
    device_entities: Callable[[str], Iterable[Any]],
    area_of: Callable[[str], str | None],
) -> CarSources:
    """§5a: the door's car cameras (override verbatim, else derived)."""
    res = CarSources()
    if override:
        res.source = SOURCE_EXPLICIT
        for cam in override:
            counts = camera_counts(cam, entity=entity, device_entities=device_entities)
            if not counts.car_total:
                res.health.append(f"no Frigate car count on {cam}")
                continue
            if not counts.person_total:
                # Review A-2: fail closed. With no person count the camera
                # cannot say "no person", so it gives no car path.
                res.health.append(f"no Frigate person count on {cam}: car path off")
                continue
            res.cameras.append(cam)
            res.counts[cam] = counts
            if counts.device_id:
                res.devices.add(counts.device_id)
        if not res.cameras:
            res.source = SOURCE_NONE
        return res
    if not door_area:
        res.health.append("door has no area")
        return res
    found: list[CameraCounts] = []
    for ent in all_entities or []:
        if _domain(ent) != "camera" or getattr(ent, "disabled_by", None) is not None:
            continue
        cam = getattr(ent, "entity_id", None)
        if not cam or frigate_camera_name(ent) is None:
            continue
        counts = camera_counts(cam, entity=entity, device_entities=device_entities)
        if not counts.car_total:
            continue
        if area_of(cam) != door_area:
            continue
        if counts.device_id and counts.device_id in approach_devices:
            continue  # the outside (approach) camera, by physical device
        found.append(counts)
    found.sort(key=lambda c: c.camera)
    if not found:
        res.health.append(f"no camera with a Frigate car count in {door_area}")
        return res
    if len(found) > 1 and not approach_designated:
        res.health.append(
            f"several cameras in {door_area}: mark the outside one as an approach camera"
        )
        return res
    blind = [c for c in found if not c.person_total]
    if blind:
        # Review A-2: fail closed, never treat "no sensor" as "no person".
        res.health.extend(f"no Frigate person count on {c.camera}: car path off" for c in blind)
        return res
    res.source = SOURCE_DERIVED
    for counts in found:
        res.cameras.append(counts.camera)
        res.counts[counts.camera] = counts
        if counts.device_id:
            res.devices.add(counts.device_id)
    return res
