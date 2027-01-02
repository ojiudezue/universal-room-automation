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
