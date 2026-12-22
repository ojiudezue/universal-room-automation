"""V9-WIGTON-ENERGY-TAB-1: charger-house Energy page (energy on, no home battery, EVSE slot A configured)."""
from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import generate  # noqa: E402
import pages  # noqa: E402

KEYS = ("entities", "entries", "states", "users", "opts", "devices", "areas")
DEV = "chargerdev0000000000000000000001"
CM_EVSE = {"energy_coordinator_enabled": True,
           "energy_evse_a_entity": "sensor.evipower_dfk9_power",
           "energy_evse_a_switch_entity": "switch.evipower_dfk9_charging",
           "energy_evse_a_current_limit_entity": "number.evipower_dfk9_current_limit",
           "energy_evse_a_energy_today_entity": "sensor.evipower_dfk9_wigton_charger_energy_today",
           "energy_evse_a_energy_month_entity": "sensor.evipower_dfk9_wigton_charger_energy_month"}
# registry shape seen live at Wigton 12-21 (mqtt Eviqo bridge; utility meters on the same device)
CHARGER_ENTS = [("sensor.evipower_dfk9_status", "mqtt", None, "unplugged"), ("sensor.evipower_dfk9_voltage", "mqtt", "voltage", "248"),
                ("sensor.evipower_dfk9_power", "mqtt", "power", "0"), ("number.evipower_dfk9_current_limit", "mqtt", "current", "48"),
                ("sensor.evipower_dfk9_session_duration", "mqtt", None, "03:11:42"), ("sensor.evipower_dfk9_session_power", "mqtt", "energy", "22.38"),
                ("binary_sensor.evipower_dfk9_connectivity", "mqtt", "connectivity", "on"), ("switch.evipower_dfk9_charging", "mqtt", None, "off"),
                ("sensor.evipower_dfk9_wigton_charger_energy_today", "utility_meter", "energy", "0"),
                ("sensor.evipower_dfk9_wigton_charger_energy_month", "utility_meter", "energy", "unknown")]


def _raw(name):
    return json.loads((HERE / "fixtures" / f"{name}_inputs.json").read_text())


def _wigton_energy(cm_extra=None, drop=()):
    d = copy.deepcopy(_raw("wigton"))
    for o in d["opts"].values():
        if o.get("entry_type") == "coordinator_manager":
            o.update(CM_EVSE)
            o.update(cm_extra or {})
    for eid, plat, dc, st in CHARGER_ENTS:
        if eid in drop:
            continue
        d["entities"].append({"entity_id": eid, "platform": plat, "unique_id": eid, "device_id": DEV, "disabled_by": None,
                              "device_class": None, "original_device_class": dc, "translation_key": None})
        d["states"].append({"entity_id": eid, "state": st, "attributes": {}})
    return tuple(d.get(k, []) for k in KEYS)


def _view(cfg, path):
    return next((v for v in cfg["views"] if v["path"] == path), None)


def _tile_E(view, area):
    def walk(o):
        if isinstance(o, dict):
            if (o.get("view_layout") or {}).get("grid-area") == area and "variables" in o:
                return o["variables"]["E"]
            for v in o.values():
                r = walk(v)
                if r is not None:
                    return r
        elif isinstance(o, list):
            for v in o:
                r = walk(v)
                if r is not None:
                    return r
    return walk(view)


def test_wigton_with_charger_gets_energy_page():
    cfg, R = generate.build_v9(_wigton_energy(), "wigton")
    assert "energy" in R.house.pages()
    v = _view(cfg, "energy")
    assert v is not None and _view(cfg, "energy-draws") is None
    assert not R.missing()


def test_wigton_fixture_as_is_has_no_energy_page():
    ins = tuple(_raw("wigton").get(k, []) for k in KEYS)   # energy off in the fixture
    cfg, R = generate.build_v9(ins, "wigton")
    assert "energy" not in R.house.pages() and _view(cfg, "energy") is None


def test_no_charger_switch_no_page():
    cfg, R = generate.build_v9(_wigton_energy({"energy_evse_a_switch_entity": None}), "wigton")
    assert R.house.charger is None and "energy" not in R.house.pages()


def test_charger_roles_resolve_from_config_and_registry():
    _, R = generate.build_v9(_wigton_energy(), "wigton")
    ch = R.house.charger
    assert ch["switch"] == "switch.evipower_dfk9_charging"
    assert ch["limit"] == "number.evipower_dfk9_current_limit"
    assert ch["today"] == "sensor.evipower_dfk9_wigton_charger_energy_today"
    assert ch["month"] == "sensor.evipower_dfk9_wigton_charger_energy_month"
    assert ch["online"] == "binary_sensor.evipower_dfk9_connectivity"
    assert ch["voltage"] == "sensor.evipower_dfk9_voltage"
    assert ch["session"] == "sensor.evipower_dfk9_session_power"   # mqtt energy, not the utility meters
    assert ch["status"] == "sensor.evipower_dfk9_status"
    assert ch["duration"] == "sensor.evipower_dfk9_session_duration"


def test_profile_status_not_on_charger_device_is_dropped():
    ins = _wigton_energy()
    for e in ins[0]:
        if e["entity_id"] == "sensor.evipower_dfk9_status":
            e["device_id"] = "someotherdevice"
    _, R = generate.build_v9(ins, "wigton")
    assert R.house.charger["status"] is None


def test_charge_button_state_map():
    assert pages.CHARGE_BUTTON == {"unplugged": "plug", "unavailable": "offline", "unknown": "offline", "charging": "stop"}
    for s in ("plugged", "stopped"):
        assert pages.CHARGE_BUTTON.get(s, "start") == "start"
    cfg, _ = generate.build_v9(_wigton_energy(), "wigton")
    E = _tile_E(_view(cfg, "energy"), "chg")
    assert E["cb"] == pages.CHARGE_BUTTON and E["st"] == "sensor.evipower_dfk9_status" and E["sw"] == "switch.evipower_dfk9_charging"
    assert E["lim"] == "number.evipower_dfk9_current_limit"


def _render_charger(status, switch="off"):
    """Run the charger tile's real button-card JS in node with these charger states; returns the HTML."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    cfg, _ = generate.build_v9(_wigton_energy(), "wigton")
    E = _tile_E(_view(cfg, "energy"), "chg")
    card = None

    def walk(o):
        nonlocal card
        if isinstance(o, dict):
            if (o.get("view_layout") or {}).get("grid-area") == "chg" and "template" in o:
                card = o
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(_view(cfg, "energy"))
    body = cfg["button_card_templates"][card["template"][1]]["custom_fields"]["b"].strip()[3:-3]
    states = {e: {"state": "0", "attributes": {}} for e in E.values() if isinstance(e, str) and "." in e}
    states[E["st"]] = {"state": status, "attributes": {}}
    states[E["sw"]] = {"state": switch, "attributes": {}}
    states[E["lim"]] = {"state": "48", "attributes": {"min": 6, "max": 48, "step": 1}}
    js = ("const window={};const hass={config:{time_zone:'UTC'},callService(){}};const variables=" + json.dumps({"E": E, "OWNER": ""})
          + ";const states=" + json.dumps(states) + ";const entity=null;process.stdout.write((function(){" + body + "})());")
    return subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout


@pytest.mark.parametrize("status,label,action", [("unplugged", "Plug in to charge", None), ("plugged", "Start charging", "turn_on"),
                                                 ("stopped", "Start charging", "turn_on"), ("charging", "Stop charging", "turn_off"),
                                                 ("unavailable", "Charger offline", None)])
def test_charge_button_follows_status(status, label, action):
    html = _render_charger(status)
    btn = re.search(r'<button type="button"(?: disabled)?[^>]*>(?:Plug in to charge|Charger offline|Start charging|Stop charging)</button>', html).group(0)
    assert btn.endswith(label + "</button>")
    if action:
        assert f"'switch.evipower_dfk9_charging','{action}'" in btn and "disabled" not in btn
    else:
        assert "disabled" in btn and "onclick" not in btn and "dashed" in btn


def test_current_limit_steps_clamp_to_max():
    html = _render_charger("plugged")
    assert "'number.evipower_dfk9_current_limit',47)" in html   # minus: 48 -> 47
    assert "'number.evipower_dfk9_current_limit',48)" in html   # plus: held at max 48


def test_no_battery_only_entities_on_charger_page():
    cfg, R = generate.build_v9(_wigton_energy(), "wigton")
    s = json.dumps(_view(cfg, "energy"))
    for bad in ("battery_strategy", "envoy", "enpower", "inclement", "arbitrage", "reserve", "span_panel", "solcast", "battery_efficiency"):
        assert bad not in s, bad


def test_madrone_energy_unchanged():
    ins = tuple(_raw("madrone").get(k, []) for k in KEYS)
    cfg, R = generate.build_v9(ins, "madrone")
    assert R.house.has_battery and R.house.charger is None
    assert _view(cfg, "energy-draws") is not None


# ---- V9-WIGTON-CAR-MERGE-1: the Car page folds into the charger-house Energy page (deduped)
def _render(cfg, path, area, states_over):
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    card = None

    def walk(o):
        nonlocal card
        if isinstance(o, dict):
            if (o.get("view_layout") or {}).get("grid-area") == area and "template" in o:
                card = o
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(_view(cfg, path))
    E = card["variables"]["E"]
    body = cfg["button_card_templates"][card["template"][1]]["custom_fields"]["b"].strip()[3:-3]
    js = ("const window={};const hass={config:{time_zone:'UTC'},callService(){}};const variables=" + json.dumps({"E": E, "OWNER": ""})
          + ";const states=" + json.dumps(states_over) + ";const entity=null;process.stdout.write((function(){" + body + "})());")
    return subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout


def test_charger_house_has_no_car_page_or_nav():
    cfg, R = generate.build_v9(_wigton_energy(), "wigton")
    assert R.house.cars and R.house.charger_energy
    assert "car" not in R.house.pages() and _view(cfg, "car") is None
    s = json.dumps(cfg)
    links = [m for m in ('"/ura-v9/car"', '"/ura-wigton-v9/car"') if m in s]   # list, so a failure prints short
    assert links == []


def test_home_car_tile_goes_to_energy_on_charger_house():
    cfg, _ = generate.build_v9(_wigton_energy(), "wigton")
    paths = []

    def walk(o):
        if isinstance(o, dict):
            if (o.get("view_layout") or {}).get("grid-area") == "cars":
                paths.append((o.get("tap_action") or {}).get("navigation_path"))
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(_view(cfg, "home"))
    assert paths and all(p and p.endswith("/energy") for p in paths), paths


def test_wigton_without_charger_keeps_car_page():
    ins = tuple(_raw("wigton").get(k, []) for k in KEYS)
    cfg, R = generate.build_v9(ins, "wigton")
    if not R.house.cars:
        pytest.skip("fixture has no car")
    assert not R.house.charger_energy and "car" in R.house.pages() and _view(cfg, "car") is not None


def test_energy_car_tile_carries_only_facts_the_charger_card_lacks():
    cfg, R = generate.build_v9(_wigton_energy(), "wigton")
    car = R.house.cars[0]
    E = _tile_E(_view(cfg, "energy"), "car")
    assert E is not None
    assert set(k for k in E if k not in ("name", "problems", "openings")) == {"fuel", "fuel_range", "odometer", "locked", "state", "location", "service", "updated"}
    for k in ("fuel", "odometer", "locked"):
        if car["roles"].get(k):
            assert E[k] == car["roles"][k]
    areas = re.findall(r'"grid-template-areas": "((?:[^"\\]|\\.)*)"', json.dumps(_view(cfg, "energy")))
    assert any('\\"rail car chg chg\\"' in a for a in areas), areas   # desktop: left column under the price
    assert any('\\"chg\\"\\n\\"car\\"' in a for a in areas), areas   # phone: right after the charger
    C = _tile_E(_view(cfg, "energy"), "chg")   # battery %, electric + total range stay on the charger card only
    assert C["bat"] == car["roles"].get("battery") and C["tr"] == car["roles"].get("range")


def test_price_source_shows_supplier_text_only():
    cfg, _ = generate.build_v9(_wigton_energy(), "wigton")
    E = _tile_E(_view(cfg, "energy"), "price")
    src = "universal_room_automation/tou_rates.json (Energy Texas (REP) + CenterPoint (TDU), effective 2026-07-16)"
    html = _render(cfg, "energy", "price", {E["tou"]: {"state": "off_peak", "attributes": {"rate_source": src, "effective_import_rate": 0.138, "import_rate": 0.073}}})
    assert "Energy Texas · CenterPoint, effective 2026-07-16" in html
    assert "tou_rates.json" not in html and "(REP)" not in html
