"""Energy-today strip on the battery house's Energy page: 'House used' = grid in - grid out + solar + battery out - battery in.

Operator 12-27 (phone in Lagos, house in Chicago): House used 59.8 kWh with Battery out 32.2 when the Envoy said 8.2.
Three defects, all checked here by running the tile's real button-card JS in node:
  1. 'today' for the battery recorder fetch started at the PHONE's midnight, not the house's;
  2. Battery in came from URA's sun/grid split counters, which undercount charging; it now uses the Envoy lifetime
     charged counter (same source as Battery out), with the split as fallback;
  3. the recorder 'change' fetch only covers completed hours (9.65 vs 13.27 kWh charged at 11:25): today is now the
     live counter minus its statistic value at the house's midnight.

  .venv-ha/bin/python -m pytest scripts/ura_v9/tests/test_v9_energy_today.py -q
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import generate  # noqa: E402

KEYS = ("entities", "entries", "states", "users", "opts", "devices", "areas")
DIS = "sensor.envoy_482543015950_lifetime_battery_energy_discharged"
CHG = "sensor.envoy_482543015950_lifetime_battery_energy_charged"


def _cfg():
    d = json.loads((HERE / "fixtures" / "madrone_inputs.json").read_text())
    have = {e["entity_id"] for e in d["entities"]}
    for eid, uid in ((DIS, "dis"), (CHG, "chg")):
        if eid not in have:
            d["entities"].append({"entity_id": eid, "platform": "enphase_envoy", "unique_id": uid, "device_id": None,
                                  "disabled_by": None, "device_class": "energy", "original_device_class": "energy",
                                  "translation_key": None})
    cfg, _ = generate.build_v9(tuple(d.get(k, []) for k in KEYS), "madrone")
    return cfg


def _tile(cfg):
    view = next(v for v in cfg["views"] if v["path"] == "energy")
    found = []

    def walk(o):
        if isinstance(o, dict):
            if "bdis" in ((o.get("variables") or {}).get("E") or {}):
                found.append(o)
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(view)
    assert len(found) == 1
    card = found[0]
    return card, cfg["button_card_templates"][card["template"][1]]["custom_fields"]["b"].strip()[3:-3]


def _run(phone_tz, house_tz, dis_mid=7596.192, dis_now=7.604428, chg_mid=9448.046, chg_now=9.461317, split=(0.37, 13.19),
         chg=True):
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    card, body = _tile(_cfg())
    E = card["variables"]["E"]
    assert E.get("bchg") == CHG
    st = {
        E["exp_imp"]: {"state": "14.91", "attributes": {"import_kwh": 14.91}},
        E["exp"]: {"state": "0", "attributes": {}},
        E["solt"]: {"state": "26.9", "attributes": {}},
        E["bcg"]: {"state": str(split[0]), "attributes": {}},
        E["bcs"]: {"state": str(split[1]), "attributes": {}},
        DIS: {"state": str(dis_now), "attributes": {"unit_of_measurement": "MWh"}},
        CHG: {"state": str(chg_now), "attributes": {"unit_of_measurement": "MWh"}},
    }
    js = ("const window={};const sent=[];const hass={config:{time_zone:" + json.dumps(house_tz) + "},callService(){},"
          "connection:{sendMessagePromise(m){sent.push(m);const r={};r[" + json.dumps(DIS) + "]=[{start:0,state:" + str(dis_mid) + "}];"
          + ("r[" + json.dumps(CHG) + "]=[{start:0,state:" + str(chg_mid) + "}];" if chg else "")
          + "return Promise.resolve(r)}}};"
          "const variables=" + json.dumps({"E": E, "OWNER": ""}) + ";const states=" + json.dumps(st) + ";const entity=null;"
          "const f=function(){" + body + "};const first=String(f());"
          "setTimeout(()=>{process.stdout.write(JSON.stringify({sent,first,html:String(f())}))},0);")
    out = subprocess.run([node], input=js, capture_output=True, text=True, check=True,
                         env=dict(os.environ, TZ=phone_tz)).stdout
    return json.loads(out)


def _kwh(html, label):
    m = re.search(re.escape(label) + r"</div><div[^>]*>([0-9.\u2014-]+)", html)
    assert m, label
    return m.group(1)


def test_today_starts_at_the_house_midnight_for_a_phone_abroad():
    r = _run("Africa/Lagos", "America/Chicago")
    q = r["sent"][0]
    end = dt.datetime.fromisoformat(q["end_time"].replace("Z", "+00:00")).astimezone(ZoneInfo("America/Chicago"))
    assert (end.hour, end.minute, end.second) == (0, 0, 0)
    assert end.date() == dt.datetime.now(ZoneInfo("America/Chicago")).date()
    assert q["period"] == "hour" and q["types"] == ["state"]


def test_battery_in_and_out_from_envoy_and_house_used_balances():
    r = _run("Africa/Lagos", "America/Chicago")
    assert r["sent"][0]["statistic_ids"] == [DIS, CHG]
    assert len(r["sent"]) == 1                        # midnight value fetched once, not per render
    html = r["html"]
    assert _kwh(html, "Battery out") == "8.2"          # 7604.428 - 7596.192
    assert _kwh(html, "Battery in") == "13.3"          # 9461.317 - 9448.046 (Envoy), not the split (13.56)
    assert _kwh(html, "House used") == "36.8"          # 14.91 - 0 + 26.9 + 8.236 - 13.271


def test_battery_today_follows_the_live_counter():
    """No hourly lag: a later live state moves Battery in at once (charging 8.8 kW at 11:25, 12-27)."""
    a = _run("America/Chicago", "America/Chicago", chg_now=9.461317)
    b = _run("America/Chicago", "America/Chicago", chg_now=9.463363)
    assert _kwh(a["html"], "Battery in") == "13.3" and _kwh(b["html"], "Battery in") == "15.3"


def test_split_counters_are_the_fallback_without_the_envoy_charged_series():
    r = _run("America/Chicago", "America/Chicago", chg=False)
    assert _kwh(r["html"], "Battery in") == "13.6"     # 0.37 + 13.19


def test_no_battery_figure_before_the_midnight_value_arrives():
    r = _run("America/Chicago", "America/Chicago")
    assert _kwh(r["first"], "Battery out") == "\u2014"
