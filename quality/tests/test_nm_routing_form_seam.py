"""NM-ROUTING-FORM-UNREAD-1 (PERIMETER-ALERT-STORM-AWAY-1 D4): the router
reads what the routing form saves.

Seam test: drive the REAL options-flow step
(`async_step_coordinator_notifications_routing`), take the options it saves,
feed them as the Coordinator Manager entry's options to a REAL
NotificationManager, `_refresh_config()`, and read the router. Before D4 the
form wrote `{person_id: ...}` at the top level of the options and the router
only read the copy nested in `nm_persons`, so a saved override did nothing.

Oracle for "unset" = the live global floors (2026-12-22): pushover CRITICAL,
companion HIGH, whatsapp CRITICAL, imessage CRITICAL; tts/lights off.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from test_notification_manager import _make_config, _make_hass
import test_cycle_b_config_flow as _cbcf  # noqa: F401  (stubs before flow import)

from custom_components.universal_room_automation.const import (
    CONF_ENTRY_TYPE,
    CONF_NM_COMPANION_ENABLED,
    CONF_NM_COMPANION_SEVERITY,
    CONF_NM_IMESSAGE_ENABLED,
    CONF_NM_IMESSAGE_SEVERITY,
    CONF_NM_PERSON_COMPANION_SERVICE,
    CONF_NM_PERSON_DELIVERY_PREF,
    CONF_NM_PERSON_DND_BYPASS_SEVERITIES,
    CONF_NM_PERSON_ENTITY,
    CONF_NM_PERSON_HAZARD_OVERRIDES,
    CONF_NM_PERSON_IMESSAGE_HANDLE,
    CONF_NM_PERSON_PUSHOVER_KEY,
    CONF_NM_PERSON_ROUTING_MATRIX,
    CONF_NM_PERSON_WHATSAPP_PHONE,
    CONF_NM_PERSONS,
    CONF_NM_PUSHOVER_SEVERITY,
    CONF_NM_WHATSAPP_ENABLED,
    CONF_NM_WHATSAPP_SEVERITY,
    DOMAIN,
    ENTRY_TYPE_COORDINATOR_MANAGER,
    NM_DELIVERY_IMMEDIATE,
)
from custom_components.universal_room_automation.domain_coordinators.notification_manager import (
    NotificationManager,
)
from custom_components.universal_room_automation.domain_coordinators.base import Severity

P = "person.x"
ALL4 = {"pushover", "companion", "whatsapp", "imessage"}


def _base_options() -> dict:
    return _make_config(**{
        CONF_NM_PUSHOVER_SEVERITY: "CRITICAL",
        CONF_NM_COMPANION_ENABLED: True,
        CONF_NM_COMPANION_SEVERITY: "HIGH",
        CONF_NM_WHATSAPP_ENABLED: True,
        CONF_NM_WHATSAPP_SEVERITY: "CRITICAL",
        CONF_NM_IMESSAGE_ENABLED: True,
        CONF_NM_IMESSAGE_SEVERITY: "CRITICAL",
        CONF_NM_PERSONS: [{
            CONF_NM_PERSON_ENTITY: P,
            CONF_NM_PERSON_PUSHOVER_KEY: "pk",
            CONF_NM_PERSON_COMPANION_SERVICE: "notify.mobile_app_x",
            CONF_NM_PERSON_WHATSAPP_PHONE: "+15550000",
            CONF_NM_PERSON_IMESSAGE_HANDLE: "x@example.com",
            CONF_NM_PERSON_DELIVERY_PREF: NM_DELIVERY_IMMEDIATE,
        }],
    })


@pytest.fixture(scope="module")
def make_flow():
    from test_cycle_b_config_flow import _cf as _cf_mod, _make_options_flow
    if not hasattr(_cf_mod.selector, "ObjectSelector"):
        _cf_mod.selector.ObjectSelector = lambda *a, **kw: MagicMock()
    return _make_options_flow


async def _save(make_flow, options: dict, user_input: dict) -> dict:
    flow = make_flow(
        data={CONF_ENTRY_TYPE: ENTRY_TYPE_COORDINATOR_MANAGER}, options=options,
    )
    result = await flow.async_step_coordinator_notifications_routing(
        user_input=user_input,
    )
    assert result["type"] == "create_entry", result.get("errors")
    return result["data"]


def _nm(options: dict) -> tuple[NotificationManager, SimpleNamespace]:
    hass = _make_hass()
    entry = SimpleNamespace(
        data={CONF_ENTRY_TYPE: ENTRY_TYPE_COORDINATOR_MANAGER}, options=options,
    )
    hass.config_entries = MagicMock()
    hass.config_entries.async_entries = MagicMock(return_value=[entry])
    hass.data = {DOMAIN: {}}
    nm = NotificationManager(hass, _base_options())
    nm._refresh_config()
    return nm, entry


OVERRIDE = {P: {"exterior_person": {"CRITICAL": {
    "companion": True, "whatsapp": True, "pushover": False, "imessage": False,
}}}}


@pytest.mark.asyncio
async def test_override_saved_by_form_is_routed(make_flow):
    opts = await _save(make_flow, _base_options(),
                       {CONF_NM_PERSON_HAZARD_OVERRIDES: OVERRIDE})
    assert opts[CONF_NM_PERSON_HAZARD_OVERRIDES] == OVERRIDE  # top level
    nm, _ = _nm(opts)
    assert nm._route_for_recipient(P, "exterior_person", Severity.CRITICAL) == {
        "companion", "whatsapp",
    }
    # the audit label follows the same accessor
    assert nm._route_branch_label(
        nm._get_person_cfg(P), "exterior_person", Severity.CRITICAL,
    ) == "hazard_override"
    # other hazards keep the floors
    assert nm._route_for_recipient(P, "intruder", Severity.CRITICAL) == ALL4


@pytest.mark.asyncio
async def test_matrix_saved_by_form_is_routed(make_flow):
    matrix = {P: {"CRITICAL": {"companion": True, "pushover": False,
                               "whatsapp": False, "imessage": False}}}
    opts = await _save(make_flow, _base_options(),
                       {CONF_NM_PERSON_ROUTING_MATRIX: matrix})
    nm, _ = _nm(opts)
    assert nm._route_for_recipient(P, "intruder", Severity.CRITICAL) == {"companion"}
    assert nm._route_branch_label(
        nm._get_person_cfg(P), "intruder", Severity.CRITICAL,
    ) == "matrix_default"


@pytest.mark.asyncio
async def test_dnd_saved_by_form_is_read(make_flow):
    opts0 = await _save(make_flow, _base_options(), {})
    nm0, _ = _nm(opts0)
    assert nm0._recipient_bypasses_dnd(P, "exterior_person", Severity.MEDIUM) is False
    opts = await _save(make_flow, _base_options(),
                       {CONF_NM_PERSON_DND_BYPASS_SEVERITIES: {P: ["MEDIUM"]}})
    nm, _ = _nm(opts)
    assert nm._recipient_bypasses_dnd(P, "exterior_person", Severity.MEDIUM) is True
    assert nm._recipient_bypasses_dnd(P, "exterior_person", Severity.CRITICAL) is False


@pytest.mark.asyncio
async def test_unset_is_byte_identical(make_flow):
    opts = await _save(make_flow, _base_options(), {})
    assert CONF_NM_PERSON_HAZARD_OVERRIDES not in opts  # default-drop
    nm, _ = _nm(opts)
    expected = {
        Severity.CRITICAL: ALL4,
        Severity.HIGH: {"companion"},
        Severity.MEDIUM: set(),
        Severity.LOW: set(),
    }
    for hazard in ("exterior_person", "intruder", "exterior_vehicle", None):
        for sev, chans in expected.items():
            assert nm._route_for_recipient(P, hazard, sev) == chans, (hazard, sev)
            assert nm._route_branch_label(
                nm._get_person_cfg(P), hazard, sev,
            ) == "legacy_fallback"


@pytest.mark.asyncio
async def test_materialize_skips_person_with_form_matrix(make_flow):
    nm0, _ = _nm(await _save(make_flow, _base_options(), {}))
    assert P in nm0._materialized_matrix
    matrix = {P: {"HIGH": {"companion": True}}}
    nm, _ = _nm(await _save(make_flow, _base_options(),
                            {CONF_NM_PERSON_ROUTING_MATRIX: matrix}))
    assert P not in nm._materialized_matrix


@pytest.mark.asyncio
async def test_legacy_key_changes_on_form_save(make_flow):
    """A live form save (no reload: the keys are reload-suppressed) must
    re-materialize on the next refresh."""
    opts0 = await _save(make_flow, _base_options(), {})
    nm, entry = _nm(opts0)
    assert P in nm._materialized_matrix
    key0 = nm._legacy_matrix_key()
    entry.options = await _save(
        make_flow, opts0,
        {CONF_NM_PERSON_ROUTING_MATRIX: {P: {"HIGH": {"companion": True}}}},
    )
    nm._refresh_config()
    assert nm._legacy_matrix_key() != key0
    assert P not in nm._materialized_matrix


@pytest.mark.asyncio
async def test_person_cfg_is_copy(make_flow):
    opts = await _save(make_flow, _base_options(),
                       {CONF_NM_PERSON_HAZARD_OVERRIDES: OVERRIDE})
    nm, entry = _nm(opts)
    cfg = nm._get_person_cfg(P)
    cfg[CONF_NM_PERSON_HAZARD_OVERRIDES] = {}
    cfg["junk"] = 1
    assert "junk" not in entry.options[CONF_NM_PERSONS][0]
    assert CONF_NM_PERSON_HAZARD_OVERRIDES not in entry.options[CONF_NM_PERSONS][0]
    assert entry.options[CONF_NM_PERSON_HAZARD_OVERRIDES] == OVERRIDE
    assert nm._route_for_recipient(P, "exterior_person", Severity.CRITICAL) == {
        "companion", "whatsapp",
    }


@pytest.mark.asyncio
async def test_notify_summary_row_shows_override_branch(make_flow):
    """Wire-in anchor for the async_notify call site (audit label): the
    summary row of a real exterior_person CRITICAL carries
    matrix_branch=hazard_override and fires companion + whatsapp only."""
    from unittest.mock import AsyncMock
    opts = await _save(make_flow, _base_options(),
                       {CONF_NM_PERSON_HAZARD_OVERRIDES: OVERRIDE})
    nm, _ = _nm(opts)
    from test_nm_repeat_home_cap import _FakeDB
    nm.hass.data[DOMAIN]["database"] = _FakeDB()
    for ch in ("pushover", "companion", "whatsapp", "imessage", "tts"):
        setattr(nm, f"_send_{ch}", AsyncMock(return_value=True))
    nm._emit_audit_row = AsyncMock()
    nm._is_quiet_hours = lambda *a, **k: False
    await nm.async_notify(
        "perimeter_alert", Severity.CRITICAL, "Perimeter Alert",
        "Person", hazard_type="exterior_person", location="cam",
    )
    rows = [c.kwargs for c in nm._emit_audit_row.await_args_list
            if c.kwargs.get("recipient_id") == P]
    assert rows, "no per-recipient summary row"
    assert rows[0]["matrix_branch"] == "hazard_override"
    assert set((rows[0]["channel"] or "").split(",")) == {"companion", "whatsapp"}
    nm._send_pushover.assert_not_awaited()
    nm._send_imessage.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("key,value", [
    (CONF_NM_PERSON_HAZARD_OVERRIDES, OVERRIDE),
    (CONF_NM_PERSON_DND_BYPASS_SEVERITIES, {P: ["MEDIUM"]}),
])
async def test_legacy_key_changes_on_override_and_dnd_save(make_flow, key, value):
    opts0 = await _save(make_flow, _base_options(), {})
    nm, entry = _nm(opts0)
    key0 = nm._legacy_matrix_key()
    entry.options = await _save(make_flow, opts0, {key: value})
    nm._refresh_config()
    assert nm._legacy_matrix_key() != key0


def test_non_dict_top_level_value_ignored():
    """A malformed top-level value (list) is ignored, not indexed."""
    opts = dict(_base_options())
    opts[CONF_NM_PERSON_HAZARD_OVERRIDES] = [P]
    nm, _ = _nm(opts)
    cfg = nm._get_person_cfg(P)
    assert CONF_NM_PERSON_HAZARD_OVERRIDES not in cfg
    assert nm._route_for_recipient(P, "exterior_person", Severity.CRITICAL) == ALL4
