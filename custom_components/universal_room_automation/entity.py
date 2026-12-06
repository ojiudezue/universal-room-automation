"""Base entity for Universal Room Automation."""
#
# Universal Room Automation vv5.108.52
# Build: 2026-01-02
# File: entity.py
#

import logging

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER, MODEL, VERSION
from .coordinator import UniversalRoomCoordinator

_LOGGER = logging.getLogger(__name__)


def room_input_configured(entry, key: str) -> bool:
    """URA-UNAVAILABLE-ENTITY-HYGIENE-1: is the room's ``key`` input set?

    Same merge as ``UniversalRoomCoordinator._get_config`` (options win over
    data). Answers CONFIGURED, never AVAILABLE: a configured-but-dead source
    keeps its entity (a dead sensor is faulty equipment, not "no input").
    """
    merged = {**entry.data, **entry.options}
    return bool(merged.get(key))


def gate_room_input_entity(
    hass, entry, platform_domain: str, entity_type: str, input_key: str,
) -> bool:
    """Return True when the room entity should be created.

    When the input is unset, removes any stale registry row for this room's
    entity, looked up by unique_id (``<entry_id>_<entity_type>``, the
    UniversalRoomEntity rule) — never by entity_id string. Adding the input
    later goes through the options-flow update listener, which reloads the
    ROOM entry (these keys are not in ``_ROOM_SUPPRESS_KEYS``), so the entity
    is created on that reload.
    """
    if room_input_configured(entry, input_key):
        return True
    try:
        from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
        reg = er.async_get(hass)
        stale = reg.async_get_entity_id(
            platform_domain, DOMAIN, f"{entry.entry_id}_{entity_type}",
        )
        if stale is not None:
            reg.async_remove(stale)
            _LOGGER.info(
                "Removed %s: room %s has no %s configured",
                stale, entry.entry_id, input_key,
            )
    except Exception:  # noqa: BLE001 — cleanup must never break setup
        _LOGGER.warning(
            "Stale %s cleanup failed for room %s", entity_type, entry.entry_id,
            exc_info=True,
        )
    return False


class UniversalRoomEntity(CoordinatorEntity[UniversalRoomCoordinator]):
    """Base entity for Universal Room Automation."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: UniversalRoomCoordinator,
        entity_type: str,
        name: str,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        
        room_name = coordinator.entry.data.get("room_name", "Unknown Room")
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{entity_type}"
        self._attr_name = name
        
        # Device info - all entities belong to the room device
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.entry.entry_id)},
            name=room_name,
            manufacturer=MANUFACTURER,
            model=MODEL,
            sw_version=VERSION,
        )

    # D3-AREA-INHERIT (2026-08-12): after the first entity registers, the
    # shared room device exists in the device registry. Stamp its area_id
    # from the room's CONF_AREA_ID via the supported (non-deprecated)
    # dr.async_update_device(device_id, area_id=...) call.
    #
    # HA source refs (verified 2026-08-12):
    #   - DeviceInfo.suggested_area (and DeviceEntry.suggested_area) are
    #     deprecated with breaks_in_ha_version="2026.9" — see
    #     homeassistant/helpers/device_registry.py:446-452 and:348-349,
    #     :1342-1357 (passing suggested_area to async_update_device logs a
    #     ReportBehavior break warning for 2026.9.0). We do NOT use it.
    #   - async_update_device(device_id, area_id=...) is the durable write
    #     (device_registry.py:1317-1346, area_id is a supported kwarg,
    #     no deprecation).
    #
    # Only-when-unset guard preserves ALL operator manual choices:
    #   - Existing device with area_id set by operator: skipped.
    #   - Existing entity with per-entity area_id set by operator in
    #     entity_registry: entity_registry.area_id wins over device.area_id
    #     for entity resolution, so a device write here cannot override it.
    #
    # Kill switch: leave CONF_AREA_ID unset (or empty) on the room config
    # and this whole method is a no-op.
    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        try:
            configured_area = self.coordinator._get_room_area()
        except Exception:  # noqa: BLE001 — never break entity add
            configured_area = None
        if not configured_area:
            return
        # Once per room, not once per entity: every entity of a room shares
        # this device, and on HA 2026.10 async_get_device runs report_usage (a
        # call-stack walk) on every call. Per-entity calls cost a 9 s boot stall
        # (HA Health Monitor, 2026-10-14 09:07, entity.py:80, ~50 entities/room).
        if getattr(self.coordinator, "_ura_area_inherit_done", False):
            return
        from homeassistant.helpers import device_registry as dr  # noqa: PLC0415
        dev_reg = dr.async_get(self.hass)
        entry_id = self.coordinator.entry.entry_id
        device = dev_reg.async_get_device(identifiers={(DOMAIN, entry_id)})
        if device is None:
            # Device not yet present (shouldn't happen: async_added_to_hass
            # runs after platform-managed device registration). Silent
            # skip — next sibling's add will retry (flag stays unset).
            return
        try:
            self.coordinator._ura_area_inherit_done = True
        except Exception:  # noqa: BLE001 — a frozen/slotted coordinator just re-checks
            pass
        if device.area_id is not None:
            return  # Operator-set or previously-inherited; do not clobber.
        try:
            dev_reg.async_update_device(device.id, area_id=configured_area)
            _LOGGER.info(
                "URA room device %s inherited area_id=%s from CONF_AREA_ID",
                entry_id, configured_area,
            )
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning(
                "URA room device %s: async_update_device(area_id=%s) failed: %s",
                entry_id, configured_area, exc,
            )
