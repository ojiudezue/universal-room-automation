"""EV-L1-CHARGING-STATUS-1: L1 charging/power from the circuit sensor.

Drives the real SmartPlugController / EVChargerController merge with MockHass
states. Oracles are hand-derived (circuit - base), literals not constants.
"""
import test_energy_pool_drain  # noqa: F401  # side-effect: HA stubs + modules

from conftest import MockHass  # noqa: E402

from custom_components.universal_room_automation.domain_coordinators.energy_pool import (  # noqa: E402
    EVChargerController,
    SmartPlugController,
)

S1 = "switch.l1_socket_1"
S2 = "switch.l1_socket_2"
CIRC = "sensor.garage_plugs_power_minute_average"


def _make(s1="on", s2="on", circuit="210", configured=True, threshold=1000, base=200):
    hass = MockHass()
    hass.set_state(S1, s1)
    hass.set_state(S2, s2)
    if circuit is not None:
        hass.set_state(CIRC, circuit)
    kw = {}
    if configured:
        kw = dict(l1_circuit_entity=CIRC, l1_draw_threshold_w=threshold, l1_circuit_base_w=base)
    return SmartPlugController(hass, plug_entities=[S1, S2], **kw), hass


def _total(st):
    return sum(e["power"] for e in st["plug_entries"].values())


def _charging(st):
    return [k for k, e in st["plug_entries"].items() if e["charging"]]


def test_l1_circuit_below_threshold_not_charging():
    st = _make(circuit="210")[0].get_status()
    assert _charging(st) == []
    assert _total(st) == 0
    assert {e["energy_status"] for e in st["plug_entries"].values()} == {"idle"}
    assert st["l1_circuit"]["drawing"] is False


def test_l1_circuit_drawing_attributed_once():
    st = _make(circuit="1550")[0].get_status()
    assert _charging(st) == [S1]
    assert st["plug_entries"][S1]["power"] == 1350
    assert st["plug_entries"][S2]["power"] == 0
    assert _total(st) == 1350
    assert st["plug_entries"][S1]["power_source"] == "circuit"
    assert st["l1_circuit"]["attributed_to"] == S1
    assert st["l1_circuit"]["drawing"] is True


def test_l1_circuit_drawing_sockets_off_not_charging():
    st = _make(s1="off", s2="off", circuit="1550")[0].get_status()
    assert _charging(st) == []
    assert _total(st) == 0
    assert st["l1_circuit"]["attributed_to"] is None


def test_l1_circuit_unavailable_no_fallback_1440():
    for bad in ("unavailable", "unknown", "abc", "nan", "inf", None):
        st = _make(circuit=bad)[0].get_status()
        assert _charging(st) == [], bad
        assert _total(st) == 0, bad
        assert {e["power_source"] for e in st["plug_entries"].values()} == {"circuit_unavailable"}, bad


def test_l1_circuit_paused_socket_skipped_for_attribution():
    sp, _ = _make(circuit="1500")
    sp._paused_by_fill_priority.add(S1)
    st = sp.get_status()
    assert _charging(st) == [S2]
    assert st["plug_entries"][S2]["power"] == 1300
    assert st["plug_entries"][S1]["power"] == 0


def test_l1_circuit_exact_threshold_draws():
    st = _make(circuit="1000")[0].get_status()
    assert _charging(st) == [S1]
    assert _total(st) == 800


def test_l1_base_above_threshold_clamps_not_charging():
    st = _make(circuit="1100", threshold=1000, base=1200)[0].get_status()
    assert _charging(st) == []
    assert _total(st) == 0


def test_l1_circuit_unset_byte_identical():
    # Legacy oracle (pre-cycle behaviour): 1440 W per on socket, charging from switch.
    st = _make(circuit="210", configured=False)[0].get_status()
    assert "l1_circuit" not in st
    for eid in (S1, S2):
        assert st["plug_entries"][eid] == {
            "is_on": True, "power": 1440, "status": "on", "charging": True,
            "power_source": "switch_status", "energy_status": "charging",
        }


def test_l1_status_reads_do_not_mutate_state():
    sp, _ = _make(circuit="1550")
    a = sp.get_status()
    b = sp.get_status()
    assert a["plug_entries"] == b["plug_entries"]
    assert a["l1_circuit"] == b["l1_circuit"]


def test_ev_charging_status_sensor_exposes_l1_circuit():
    sp, hass = _make(circuit="1550")
    ev = EVChargerController(hass, evse_config={})
    merged = ev.get_status(plug_status=sp.get_status())
    assert merged["l1_circuit"]["attributed_to"] == S1
    assert merged[S1]["charging"] is True and merged[S1]["power"] == 1350


def test_ev_status_no_l1_circuit_when_unset():
    sp, hass = _make(configured=False)
    ev = EVChargerController(hass, evse_config={})
    assert "l1_circuit" not in ev.get_status(plug_status=sp.get_status())


def test_l1_circuit_kw_sensor_is_normalised():
    sp, hass = _make(circuit="210")
    hass.set_state(CIRC, "1.55", {"unit_of_measurement": "kW"})
    st = sp.get_status()
    assert _charging(st) == [S1]
    assert _total(st) == 1350


# --- D3: self-check stamps -------------------------------------------------

def _st(value):
    from conftest import MockState
    return None if value is None else MockState(CIRC, value, {})


def _t(h, m=0, day=10):
    from datetime import datetime, timezone
    return datetime(2026, 12, day, h, m, tzinfo=timezone.utc)


def test_l1_circuit_unavailable_since_set_and_cleared():
    sp, _ = _make()
    sp.note_l1_circuit_state(_st("unavailable"), _t(1))
    sp.note_l1_circuit_state(_st(None), _t(2))
    assert sp.get_status()["l1_circuit"]["unavailable_since"] == _t(1).isoformat()
    sp.note_l1_circuit_state(_st("210"), _t(3))
    assert sp.get_status()["l1_circuit"]["unavailable_since"] is None


def test_l1_draw_transitions_counter_midnight_reset(monkeypatch):
    # Patch the globals the class really uses: sibling files can re-import the
    # module, so a fresh import may be a different copy.
    clock = SmartPlugController.get_status.__globals__
    sp, _ = _make()
    sp.note_l1_circuit_state(_st("210"), _t(1))
    sp.note_l1_circuit_state(_st("1500"), _t(2))
    sp.note_l1_circuit_state(_st("1520"), _t(3))  # still drawing: no change
    sp.note_l1_circuit_state(_st("210"), _t(4))
    monkeypatch.setitem(clock, "_dt_util_now_or_none", lambda: _t(5))
    block = sp.get_status()["l1_circuit"]
    assert block["draw_transitions_today"] == 2
    assert block["last_drawing_at"] == _t(4).isoformat()
    monkeypatch.setitem(clock, "_dt_util_now_or_none", lambda: _t(5, day=11))
    assert sp.get_status()["l1_circuit"]["draw_transitions_today"] == 0
    sp.note_l1_circuit_state(_st("1500"), _t(6, day=11))
    assert sp.get_status()["l1_circuit"]["draw_transitions_today"] == 1


def test_l1_circuit_high_with_sockets_off_is_not_a_transition():
    sp, _ = _make(s1="off", s2="off")
    sp.note_l1_circuit_state(_st("210"), _t(1))
    sp.note_l1_circuit_state(_st("1500"), _t(2))
    assert sp.get_status()["l1_circuit"]["last_drawing_at"] is None


def test_l1_circuit_unavailable_page_once_per_episode():
    sp, hass = _make()
    sp.note_l1_circuit_state(_st("unavailable"), _t(1))
    assert sp.take_l1_unavailable_page(_t(1, 59)) is False
    hass.set_state(S1, "off")
    hass.set_state(S2, "off")
    assert sp.take_l1_unavailable_page(_t(2)) is False  # nobody could be charging
    hass.set_state(S1, "on")
    assert sp.take_l1_unavailable_page(_t(2, 1)) is True
    assert sp.take_l1_unavailable_page(_t(4)) is False
    sp.note_l1_circuit_state(_st("210"), _t(5))
    sp.note_l1_circuit_state(_st("unknown"), _t(6))
    assert sp.take_l1_unavailable_page(_t(7)) is True


def _ec_stub(sp, hass):
    import types
    from custom_components.universal_room_automation.domain_coordinators import energy as e
    sent = []

    async def _send(title, message, **kw):
        sent.append((title, kw))

    stub = types.SimpleNamespace(
        hass=hass, _smart_plugs=sp, _unsub_listeners=[], _send_nm_alert=_send,
    )
    for name in ("_register_l1_circuit_listener", "_check_l1_circuit_unavailable"):
        setattr(stub, name, getattr(e.EnergyCoordinator, name).__get__(stub))
    return stub, sent


def test_l1_circuit_listener_seeds_follows_and_unsubscribes(monkeypatch):
    import types
    import homeassistant.helpers.event as ev
    seen = {}

    def _track(hass, ids, cb):
        seen.update(ids=ids, cb=cb)
        return "unsub"

    monkeypatch.setattr(ev, "async_track_state_change_event", _track, raising=False)
    sp, hass = _make(circuit=None)
    stub, _ = _ec_stub(sp, hass)
    stub._register_l1_circuit_listener()
    assert seen["ids"] == [CIRC]
    assert stub._unsub_listeners == ["unsub"]
    assert sp._l1_unavailable_since is not None  # seeded: sensor missing at boot
    seen["cb"](types.SimpleNamespace(data={"new_state": _st("210")}))
    assert sp._l1_unavailable_since is None

    bare, hass2 = _make(configured=False)
    stub2, _ = _ec_stub(bare, hass2)
    stub2._register_l1_circuit_listener()
    assert stub2._unsub_listeners == []


def test_l1_unavailable_page_goes_through_nm_low():
    import asyncio
    from datetime import datetime, timezone
    sp, hass = _make()
    stub, sent = _ec_stub(sp, hass)
    sp._l1_unavailable_since = datetime(2020, 1, 1, tzinfo=timezone.utc)

    async def _go():
        await stub._check_l1_circuit_unavailable()
        await stub._check_l1_circuit_unavailable()

    asyncio.run(_go())
    assert len(sent) == 1
    assert sent[0][1]["severity"] == "low"


def test_l1_self_check_is_wired_into_setup_and_cycle():
    """The two call sites exist inside the production methods (AST, not grep)."""
    import ast
    from pathlib import Path
    src = (Path(__file__).resolve().parents[2] / "custom_components"
           / "universal_room_automation" / "domain_coordinators" / "energy.py")
    calls = {}
    for node in ast.walk(ast.parse(src.read_text())):
        if isinstance(node, ast.AsyncFunctionDef):
            calls[node.name] = {
                c.func.attr for c in ast.walk(node)
                if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
            }
    assert "_register_l1_circuit_listener" in calls["async_setup"]
    assert "_check_l1_circuit_unavailable" in calls["_async_decision_cycle"]


# --- D2: config surface ----------------------------------------------------

L1_KEYS = ("energy_l1_circuit_power_entity", "energy_l1_draw_threshold_w",
           "energy_l1_circuit_base_w")


def test_l1_circuit_keys_trigger_the_parent_reload():
    """Read only at construction: without this a saved change does nothing."""
    from custom_components.universal_room_automation.domain_coordinators.energy_const import (
        EC_CONSTRUCTION_ENTITY_KEYS,
    )
    assert set(L1_KEYS) <= EC_CONSTRUCTION_ENTITY_KEYS


def test_options_flow_l1_circuit_fields_round_trip_and_clear():
    from test_ec_options_clear_field_noop import (
        _ha_mocks_injected, _make_options_flow, _run,
    )
    values = dict(zip(L1_KEYS, (CIRC, 900, 150)))
    flow = _make_options_flow(options={})
    with _ha_mocks_injected():
        saved = _run(flow.async_step_coordinator_energy(user_input=dict(values)))["data"]
    assert {k: saved[k] for k in L1_KEYS} == values
    flow = _make_options_flow(options=dict(values))
    with _ha_mocks_injected():
        cleared = _run(flow.async_step_coordinator_energy(user_input={
            **values, "clear_grid_fields": ["l1_circuit_power"]}))["data"]
    assert L1_KEYS[0] not in cleared


def test_charger_actuation_log_reads_l1_circuit_power():
    import asyncio
    from test_energy_pool_actuation_activity_log import (
        DOMAIN, _make_energy_coord_stub_for_actuation,
    )
    holder = _make_energy_coord_stub_for_actuation()
    sp, source = _make(circuit="1550")
    holder._smart_plugs = sp
    real = holder.hass.states
    holder.hass.states = source.states
    sp.hass = holder.hass
    asyncio.run(holder._execute_service_action(
        {"service": "switch.turn_off", "target": S1, "data": {}}))
    rows = [c for c in holder.hass.data[DOMAIN]["activity_logger"].calls
            if c.get("action") == "charger_off"]
    assert len(rows) == 1
    assert "power=1350W" in str(rows[0])
    holder.hass.states = real


def test_untouched_l1_numbers_are_not_written_on_an_unrelated_save():
    """Writing unchanged defaults would reload the whole integration."""
    from test_ec_options_clear_field_noop import (
        _ha_mocks_injected, _make_options_flow, _run,
    )
    flow = _make_options_flow(options={})
    with _ha_mocks_injected():
        saved = _run(flow.async_step_coordinator_energy(user_input={
            L1_KEYS[1]: 1000, L1_KEYS[2]: 200}))["data"]
    assert L1_KEYS[1] not in saved and L1_KEYS[2] not in saved
    flow = _make_options_flow(options={L1_KEYS[1]: 900})
    with _ha_mocks_injected():
        saved = _run(flow.async_step_coordinator_energy(user_input={
            L1_KEYS[1]: 1000, L1_KEYS[2]: 150}))["data"]
    assert saved[L1_KEYS[1]] == 1000 and saved[L1_KEYS[2]] == 150
