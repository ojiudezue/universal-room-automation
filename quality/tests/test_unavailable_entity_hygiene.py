"""URA-UNAVAILABLE-ENTITY-HYGIENE-1: input-gated room entities.

Drives the REAL room-entry ``async_setup_entry`` of sensor.py and
binary_sensor.py against a real HA entity registry. Guards Bug Class #53
(gate computed but the append site not gated) and the dead-sensor rule:
the gate is CONFIGURED, never AVAILABLE.
"""
from __future__ import annotations

import importlib
from unittest.mock import MagicMock

import pytest
import pytest_asyncio

import _sighting_rig as R

DOMAIN = "universal_room_automation"
PKG = "custom_components.universal_room_automation"

# (platform module, platform domain, entity_type, input key) — literals, not
# imported constants, so a mutation of a const cannot move the oracle.
CASES = [
    ("sensor", "sensor", "temperature", "temperature_sensor"),
    ("sensor", "sensor", "humidity", "humidity_sensor"),
    ("binary_sensor", "binary_sensor", "egress_window_open", "window_sensor"),
]


@pytest.fixture(scope="module")
def mods():
    """Real modules in a scoped, restored sys.modules (order-robust)."""
    with R.import_real_modules():
        ns = {p: importlib.import_module(f"{PKG}.{p}")
              for p in ("sensor", "binary_sensor")}
        ns["er"] = importlib.import_module("homeassistant.helpers.entity_registry")
        ns["MockConfigEntry"] = importlib.import_module(
            "pytest_homeassistant_custom_component.common").MockConfigEntry
        yield ns


@pytest_asyncio.fixture
async def hass(mods):
    from pytest_homeassistant_custom_component.common import async_test_home_assistant

    async with async_test_home_assistant() as real_hass:
        real_hass._mods = mods
        yield real_hass
        await real_hass.async_block_till_done()
        await real_hass.async_stop(force=True)


def _er(hass):
    return hass._mods["er"].async_get(hass)


def _entry(hass, data=None, options=None):
    base = {"entry_type": "room", "room_name": "Test Room"}
    base.update(data or {})
    entry = hass._mods["MockConfigEntry"](domain=DOMAIN, data=base, options=options or {})
    entry.add_to_hass(hass)
    return entry


async def _setup(hass, entry, platform):
    mod = hass._mods[platform]
    coord = MagicMock()
    coord.entry = entry
    coord.hass = hass
    coord.data = {}
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coord
    added: list = []
    await mod.async_setup_entry(hass, entry, lambda ents, *a, **k: added.extend(ents))
    return {getattr(e, "_attr_unique_id", None) for e in added}


@pytest.mark.asyncio
@pytest.mark.parametrize("platform,domain,etype,key", CASES)
async def test_created_when_input_configured(hass, platform, domain, etype, key):
    entry = _entry(hass, data={key: f"{domain}.src_{etype}"})
    uids = await _setup(hass, entry, platform)
    assert f"{entry.entry_id}_{etype}" in uids


@pytest.mark.asyncio
@pytest.mark.parametrize("platform,domain,etype,key", CASES)
async def test_configured_in_options_only_is_created(hass, platform, domain, etype, key):
    """Merged config (data + options), same as the coordinator."""
    entry = _entry(hass, options={key: f"{domain}.src_{etype}"})
    uids = await _setup(hass, entry, platform)
    assert f"{entry.entry_id}_{etype}" in uids


@pytest.mark.asyncio
@pytest.mark.parametrize("platform,domain,etype,key", CASES)
async def test_not_created_when_input_unset(hass, platform, domain, etype, key):
    entry = _entry(hass)
    uids = await _setup(hass, entry, platform)
    assert f"{entry.entry_id}_{etype}" not in uids
    # Unrelated always-on entities still come up (setup ran to completion).
    assert f"{entry.entry_id}_occupied" in uids or f"{entry.entry_id}_illuminance" in uids


@pytest.mark.asyncio
@pytest.mark.parametrize("platform,domain,etype,key", CASES)
async def test_stale_registry_row_removed_when_unset(hass, platform, domain, etype, key):
    entry = _entry(hass)
    reg = _er(hass)
    uid = f"{entry.entry_id}_{etype}"
    row = reg.async_get_or_create(domain, DOMAIN, uid, config_entry=entry)
    # A sibling row of this room must survive (removal is by exact unique_id).
    keep = reg.async_get_or_create(
        domain, DOMAIN, f"{entry.entry_id}_keepme", config_entry=entry,
    )
    await _setup(hass, entry, platform)
    assert reg.async_get(row.entity_id) is None
    assert reg.async_get_entity_id(domain, DOMAIN, uid) is None
    assert reg.async_get(keep.entity_id) is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("platform,domain,etype,key", CASES)
async def test_registry_row_kept_when_configured(hass, platform, domain, etype, key):
    entry = _entry(hass, data={key: f"{domain}.src_{etype}"})
    reg = _er(hass)
    uid = f"{entry.entry_id}_{etype}"
    row = reg.async_get_or_create(domain, DOMAIN, uid, config_entry=entry)
    await _setup(hass, entry, platform)
    assert reg.async_get(row.entity_id) is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("platform,domain,etype,key", CASES)
async def test_configured_but_dead_source_still_created(hass, platform, domain, etype, key):
    """Dead sensor = faulty equipment: the entity stays."""
    src = f"{domain}.dead_src_{etype}"
    hass.states.async_set(src, "unavailable")
    entry = _entry(hass, data={key: src})
    reg = _er(hass)
    uid = f"{entry.entry_id}_{etype}"
    row = reg.async_get_or_create(domain, DOMAIN, uid, config_entry=entry)
    uids = await _setup(hass, entry, platform)
    assert uid in uids
    assert reg.async_get(row.entity_id) is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("platform,domain,etype,key", CASES)
async def test_other_rooms_row_untouched(hass, platform, domain, etype, key):
    """Cleanup is scoped to THIS room's unique_id."""
    other = _entry(hass, data={key: f"{domain}.x"})
    reg = _er(hass)
    other_row = reg.async_get_or_create(
        domain, DOMAIN, f"{other.entry_id}_{etype}", config_entry=other,
    )
    entry = _entry(hass)
    await _setup(hass, entry, platform)
    assert reg.async_get(other_row.entity_id) is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("empty", ["", []], ids=["empty_str", "empty_list"])
@pytest.mark.parametrize("platform,domain,etype,key", CASES)
async def test_empty_value_counts_as_unconfigured(hass, platform, domain, etype, key, empty):
    entry = _entry(hass, data={key: empty})
    reg = _er(hass)
    uid = f"{entry.entry_id}_{etype}"
    row = reg.async_get_or_create(domain, DOMAIN, uid, config_entry=entry)
    uids = await _setup(hass, entry, platform)
    assert uid not in uids
    assert reg.async_get(row.entity_id) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("platform,domain,etype,key", CASES)
async def test_options_empty_overrides_data_value(hass, platform, domain, etype, key):
    """Options win: options {key: ""} over a data value = unconfigured."""
    entry = _entry(hass, data={key: f"{domain}.src_{etype}"}, options={key: ""})
    reg = _er(hass)
    uid = f"{entry.entry_id}_{etype}"
    row = reg.async_get_or_create(domain, DOMAIN, uid, config_entry=entry)
    uids = await _setup(hass, entry, platform)
    assert uid not in uids
    assert reg.async_get(row.entity_id) is None
