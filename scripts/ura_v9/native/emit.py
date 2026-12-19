"""KS native emitter: one dashboard document per panel, from the shared model (scripts/ura_v9/model.py).

Layout (measured on Master 12-08 with dashboardPreview, 1280x720): left dock 76 px flat, view margins 8/12/16/12,
max_columns 3 -> sections ~388 px, a 12-column card ~364 px, a 6-column card ~178 px; a grid row is 56 px with 8 px
gaps, so N rows = 64N - 8 px. Home is sized to 8 rows per column (504 px) so it never scrolls at 720 px.
"""
from __future__ import annotations

from . import cards as C
from .caps import has

DASH_ID = "ura-wall"
HA_BASE = "http://192.168.12.13:8123"      # §10 rung 1
MAX_COLUMNS_WALL = 3                        # §10 rung 1
DOCK_SIZE = 76
MARGINS = {"top": 8, "left": 12, "bottom": 16, "right": 12}
P = f"plugin:{C.PLUGIN_ID}/"


def g(cols, rows):
    return {"grid_options": {"columns": cols, "rows": rows}}


def url(path):
    return {"action": "url", "url_path": HA_BASE + path}


def more(eid):
    return {"action": "more-info", "entity": eid}


def nav(path):
    return {"action": "navigate", "navigation_path": path}


def drop_none(d):
    return {k: v for k, v in d.items() if v not in (None, [], "")}


# ------------------------------------------------------------------ cards
def room_card(e, detail=False, ver=None):
    c = drop_none({"type": P + "room", "entity": e["occ"], "name": e["name"], "temp": e["t"], "hum": e["h"],
                   "timeout_override": e["tov"], "timeout": int(e["timeout"] or 300), "auto": e["auto"], "offline": e["off"],
                   "egress": e["egress"] if e.get("egress_cfg") else None, "lights": [{"entity": x} for x in e["lights"]][:12]})
    if detail:
        c.update(drop_none({"detail": True, "motion": e["motion"], "presence": e["presence"], "cam": e["cam"], "next": e["nxt"],
                            "tmin": e["tmin"], "tmax": e["tmax"]}))
        c.update(g(12, 3))
        c["tap_action"] = more(e["occ"])
        c["hold_action"] = url(e["v9_path"])
        return c
    c.update(g(6, 2))
    # tap = the room popup when KS has popups, else the v9 room page; hold = always the v9 room page (§6.3)
    c["tap_action"] = nav(e["popup"]) if has("popup", ver) else url(e["v9_path"])
    c["hold_action"] = url(e["v9_path"])
    return c


def tile(eid, name=None, cols=6, rows=1, tap=None, icon=None):
    c = drop_none({"type": "tile", "entity": eid, "name": name, "icon": icon})
    c.update(g(cols, rows))
    if tap:
        c["tap_action"] = tap
    return c


def heading(text):
    return {"type": "heading", "heading": text}


POPUP_CLOSE_S = 60   # a popup left open on a wall panel closes itself after a minute without a touch (rung 1)


def control(eid, name, cols=6, kind="switch", icon=None, ver=None):
    """A room control: a Pill (switch fills while on; slider for covers) where KS has it, else a Tile."""
    if has("pill", ver):
        c = drop_none({"type": "pill", "entity": eid, "name": name, "icon": icon, "button_type": kind, "pill_show": ["name", "icon", "state"]})
        c.update(g(cols, 1))
        return c
    return tile(eid, name, cols, 1, {"action": "toggle"} if kind == "switch" else None, icon)


def light_control(eid, name, kind, ver):
    """A light by capability: dimmable/colour = brightness slider Pill (colour: hold = more-info picker); on/off = switch."""
    if kind == "onoff" or not has("pill", ver):
        return control(eid, name, ver=ver)
    c = control(eid, name, kind="slider", ver=ver)
    if kind == "colour":
        c["hold_action"] = more(eid)
    return c


def door_control(eid, name, cols=6, ver=None):
    """A cover that is a way into the house: shows its state, a tap opens more-info (the dialog is the control)."""
    c = control(eid, name, cols, kind="state", icon="mdi:garage", ver=ver) if has("pill", ver) else tile(eid, name, cols, 1, more(eid), "mdi:garage")
    c["tap_action"] = more(eid)
    c["hold_action"] = more(eid)
    return c


def separator(name, ver):
    if has("separator", ver):
        return {"type": "separator", "name": name, "separator_style": "line", "spacing": 6, **g(12, 1)}
    return heading(name)


def popup(name, link, entity, icon, cards):
    return {"type": "popup", "name": name, "hash": link, "entity": entity, "icon": icon, "auto_close": POPUP_CLOSE_S, "cards": cards}


def room_popup(e, ver):
    """The room detail: expanded room card + the room's controls (built-ins). T5: hold the card for the v9 page."""
    cards = [room_card(e, detail=True, ver=ver)]
    kinds = e.get("light_kinds") or ["onoff"] * len(e["lights"])
    ctl = [light_control(l, n, k, ver) for l, n, k in zip(e["lights"][:8], e["light_names"], kinds)]
    ctl += [light_control(x["entity"], x["label"], x.get("kind", "onoff"), ver) for x in e.get("extras") or []]
    ctl += [control(f, n, ver=ver) for f, n in zip(e["fans"][:2], e["fan_names"])]
    # A1: a garage door, door or gate (registry/state device_class, never the id) is a state Pill that opens its dialog:
    # never a slider and never one tap. Blinds and shades keep the slider.
    for cv, n, door in list(zip(e["covers"], e["cover_names"], e["cover_is_door"]))[:4]:
        ctl.append(door_control(cv, n, ver=ver) if door else control(cv, n, kind="slider", ver=ver))
    tilt = e.get("tilt_blinds") or []
    if tilt and has("plugin_cards", ver):
        # Tilt blinds (PowerView cells): cells are URA's own command in a tilt room; up/down alongside (operator 12-19)
        T_ = {"entity_id": tilt}
        cells_row = {"type": P + "qa-row", "tap_action": {"action": "none"}, "hold_action": {"action": "none"}, **g(12, 1), "actions": [
            {"icon": "mdi:blinds-open", "label": "Open cells", "tap": {"action": "perform-action", "perform_action": "cover.open_cover_tilt", "target": T_}, "hold": {"action": "none"}},
            {"icon": "mdi:blinds", "label": "Close cells", "tap": {"action": "perform-action", "perform_action": "cover.close_cover_tilt", "target": T_}, "hold": {"action": "none"}},
            {"icon": "mdi:arrow-up", "label": "Up", "tap": {"action": "perform-action", "perform_action": "cover.open_cover", "target": T_}, "hold": {"action": "none"}},
            {"icon": "mdi:arrow-down", "label": "Down", "tap": {"action": "perform-action", "perform_action": "cover.close_cover", "target": T_}, "hold": {"action": "none"}},
        ]}
    else:
        cells_row = None
    if ctl:
        if len(ctl) % 2:
            ctl[-1]["grid_options"]["columns"] = 12
        cards += [separator("In this room", ver)] + ctl
        if cells_row:
            cards.append(cells_row)
    holds = [(e["auto"], "URA", "mdi:robot"), (e["hold_occ"], "Hold in use", "mdi:account-lock"), (e["hold_vac"], "Hold empty", "mdi:account-off"),
             (e["manual"], "Manual", "mdi:hand-back-right")]
    holds = [h for h in holds if h[0]]
    if holds:
        cards.append(separator("Automation", ver))
        cards += [control(eid, n, 6 if len(holds) > 1 else 12, icon=ic, ver=ver) for eid, n, ic in holds]  # 3-wide pills ellipsized "Hold in use"
    return popup(e["name"], e["popup"], e["occ"], "mdi:door", cards)


def zone_header(z, name=None, note=None):
    if z is None:  # rooms in no zone (the garages): same header look, no counts
        return {"type": P + "zone", "name": name, "note": note, "tap_action": {"action": "none"}, "hold_action": {"action": "none"}, **g(12, 1)}
    c = drop_none({"type": P + "zone", "entity": z["occ"], "name": z["name"], "temp": z["t"]})
    c.update(g(12, 1))
    c["tap_action"] = nav("zones")
    c["hold_action"] = url(z["v9_path"])
    return c


def zone_card(z, M, ver):
    c = drop_none({"type": P + "zone", "detail": True, "entity": z["occ"], "name": z["name"], "temp": z["t"], "hum": z["h"],
                   "mode": z["mode"], "presence": z["ps"], "hvac": z["hst"], "hz": z["hz"], "hpre": z["hpre"]})
    c.update(g(12, 4))
    c["tap_action"] = nav(z["popup"]) if has("popup", ver) else url(z["v9_path"])
    c["hold_action"] = url(z["v9_path"])
    return c


def zone_popup(z, M, ver):
    rooms = [e for e in M["rooms"] if e["slug"] in z["room_slugs"]]
    cards = []
    if z["mode"]:
        cards.append(tile(z["mode"], "Zone mode", 12, 1, more(z["mode"]), "mdi:map-marker-radius"))
    cards.append(separator("Rooms", ver))
    for e in rooms:
        rc = room_card(e, ver=ver)
        rc["tap_action"] = url(e["v9_path"])  # a popup cannot open another popup (KS): rooms here go to the v9 room page
        cards.append(rc)
    return popup(z["name"], z["popup"], z["occ"], "mdi:home-group", cards)


def kpi(title, icon, entity, tap=None, attribute=None, unit=None, digits=None, scale=None, prefix=None, labels=None,
        sub_entity=None, sub_attribute=None, sub_prefix=None, sub_unit=None, sub_digits=None, sub_labels=None, cols=6, rows=2):
    c = drop_none({"type": P + "kpi", "title": title, "icon": icon, "entity": entity, "attribute": attribute, "unit": unit,
                   "digits": digits, "entity_scale": scale, "prefix": prefix, "labels": labels, "sub_entity": sub_entity,
                   "sub_attribute": sub_attribute, "sub_prefix": sub_prefix, "sub_unit": sub_unit, "sub_digits": sub_digits, "sub_labels": sub_labels})
    c.update(g(cols, rows))
    if tap:
        c["tap_action"] = tap
    return c


STRATEGY_WORDS = {"self_consumption": "Self-use", "arbitrage": "Arbitrage", "backup": "Backup", "charge": "Charging", "hold": "Holding",
                  "off_peak_drain": "Off-peak drain", "inclement_hold": "Storm hold"}
TOU_WORDS = {"off_peak": "Off-peak", "mid_peak": "Mid-peak", "peak": "Peak", "super_off_peak": "Super off-peak"}
ARM_WORDS = {"disarmed": "Disarmed", "armed_home": "Armed home", "armed_away": "Armed away", "armed_night": "Armed night", "triggered": "Triggered"}
SITUATION_WORDS = {"normal": "Normal", "optimizing": "Optimizing", "constrained": "Constrained", "critical": "Critical", "outage": "Outage",
                   "storm": "Storm", "peak": "Peak"}
HVAC_MODE_WORDS = {"pre_heat": "Pre-heat", "pre_cool": "Pre-cool", "normal": "Normal", "shed": "Shedding", "coast": "Coasting"}


def section(cards, column=None):
    s = {"cards": cards}
    if column is not None:
        s["column"] = column
    return s


# ------------------------------------------------------------------ views
def v_home(M, ver):
    H, EN, S = M["house"], M["energy"], M["security"]
    hero = {"type": P + "now-hero", "entity": H["hs"], "select": H["sel"], "rooms": H["rooms"], "inside": H["inside"], "weather": H["wx"], "sun": H["sun"],
            "modes": [{"value": v, "label": l} for v, l in H["modes"]], "tap_action": {"action": "none"}, "hold_action": more(H["hs"]), **g(12, 7)}
    qa = {"type": P + "qa-row", "tap_action": {"action": "none"}, "hold_action": {"action": "none"}, **g(12, 1), "actions": [
        {"icon": "mdi:garage", "label": "Garage", "tap": nav("security"), "hold": {"action": "none"}},
        {"icon": "mdi:lock", "label": "Lock", "tap": {"action": "perform-action", "perform_action": "lock.lock", "target": {"entity_id": S["lock_all"]},
                                                       "confirmation": {"text": "Lock the doors?"}}, "hold": {"action": "none"}},
        {"icon": "mdi:lightbulb-off", "label": "Lights", "tap": {"action": "perform-action", "perform_action": H["script_lights_off"]}, "hold": {"action": "none"}},
        {"icon": "mdi:blinds", "label": "Blinds", "tap": {"action": "none"},
         "hold": {"action": "perform-action", "perform_action": H["script_blinds_close"], "confirmation": {"text": "Close every blind in the house?"}}},
        {"icon": "mdi:account-arrow-right", "label": "Guests", "tap": {"action": "none"},
         "hold": {"action": "perform-action", "perform_action": "button.press", "target": {"entity_id": H["guest_left"]}, "confirmation": {"text": "End guest mode now?"}}},
    ]}
    needs = {"type": P + "needs", "nm": H["nm"], "offline": H["offline"], "gen": H["gen"], "anom": H["anom"],
             "locks": [{"entity": l} for l, _ in S["locks"]], "tap_action": url("/ura-v9/health"), **g(12, 3)}
    nxt = {"type": P + "next", "strategy": EN["bs"], "tou": EN["tou"], "zones": [{"entity": z["status"]} for z in M["hvac"]],
           "tap_action": nav("energy"), **g(12, 3)}
    energy = kpi("Energy", "mdi:lightning-bolt", EN["tou"], nav("energy"), attribute="import_rate", unit="¢", digits=1, scale=100,
                 sub_entity=EN["soc"], sub_prefix="Battery ", sub_unit="%")
    climate = kpi("Climate", "mdi:thermostat", H["inside"], nav("climate"), unit="°", sub_entity=M["hvac"][0]["preset"],
                  sub_prefix="Zone 1 · ", sub_labels={"home": "home", "away": "away", "sleep": "sleep"})
    sec = kpi("Security", "mdi:shield-home", S["arm"], nav("security"), labels=ARM_WORDS, sub_entity=S["opn"], sub_unit=" open")
    people = kpi("People", "mdi:account-group", H["census"], url("/ura-v9/people"), attribute="inside_count", unit=" inside",
                 sub_entity=H["guests"], sub_unit=" guests")
    wx = {"type": "clock-weather", "entity": H["wx"], "hide_clock": True, "show_current": False, "forecast_rows": 3, **g(12, 4)}
    ev = {"type": P + "ev", "name": "CX-90 · Garage A", "range": EN["cx_range"], "charge": EN["cx_soc"], "fuel": EN["cx_fuel"], "status": EN["evs"],
          "tap_action": more(EN["cx_range"]), **g(12, 2)}
    return {"path": "home", "title": "Home", "icon": "mdi:home", "max_columns": MAX_COLUMNS_WALL, "margins": MARGINS,
            "sections": [section([hero, qa], 0), section([needs, nxt, energy, climate], 1), section([wx, sec, people, ev], 2)]}


def _balance(groups):
    """Greedy: each group goes to the shortest column, in order (rows = header 1 + 2 per pair of rooms)."""
    hcol = [0] * MAX_COLUMNS_WALL
    out = []
    for g_ in groups:
        c = hcol.index(min(hcol))
        out.append(c)
        hcol[c] += g_
    return out


def v_rooms(M, ver, in_use_first=False):
    secs = []
    groups = []
    for name, z in M["groups"]:
        rooms = [e for e in M["rooms"] if (e["zone"] == name if z else not e["zone"])]
        if not rooms:
            continue
        rooms.sort(key=lambda e: (not e["primary"], e["name"]))
        head = zone_header(z) if z else zone_header(None, name, "Not in a house zone")
        groups.append((head, rooms))
    cols = _balance([1 + 2 * ((len(r) + 1) // 2) for _, r in groups])
    pop = has("popup", ver)
    if in_use_first:  # T1 option (a): needs hidden cards to collapse AND not subscribe (D0.e); flag only
        live = [dict(room_card(e, ver=ver), visibility=[{"condition": "state", "entity": e["occ"], "state": "on"}]) for _, rs in groups for e in rs]
        secs.append({"cards": [heading("In use")] + live, "column_span": MAX_COLUMNS_WALL})
    for (head, rooms), c in zip(groups, cols):
        cards = [head]
        for e in rooms:
            rc = room_card(e, ver=ver)
            if in_use_first:
                rc["visibility"] = [{"condition": "state", "entity": e["occ"], "state": "off"}]
            cards.append(rc)
        if pop:
            cards += [room_popup(e, ver) for e in rooms]
        secs.append(section(cards, c))
    return {"path": "rooms", "title": "Rooms", "icon": "mdi:floor-plan", "max_columns": MAX_COLUMNS_WALL, "margins": MARGINS, "sections": secs}


def v_zones(M, ver):
    secs = []
    for i, z in enumerate(M["zones"]):
        cards = [zone_card(z, M, ver)]
        if has("popup", ver):
            cards.append(zone_popup(z, M, ver))
        secs.append(section(cards, i % MAX_COLUMNS_WALL))
    return {"path": "zones", "title": "Zones", "icon": "mdi:home-group", "max_columns": MAX_COLUMNS_WALL, "margins": MARGINS, "sections": secs}


def v_climate(M, ver):
    secs = []
    for i, z in enumerate(M["hvac"]):
        c = {"type": P + "hvac-zone", "entity": z["status"], "preset": z["preset"], "name": z["short"], **g(12, 3)}
        cards = [c]
        if z["climate"] and has("popup", ver):
            link = f"#hvac-{z['n']}"
            c["tap_action"] = nav(link)
            cards.append(popup(z["name"], link, z["climate"], "mdi:thermostat", [{"type": "thermostat", "entity": z["climate"], **g(12, 6)}]))
        elif z["climate"]:
            c["tap_action"] = more(z["climate"])
        c["hold_action"] = url("/ura-v9/climate")
        secs.append(section(cards, i))
    return {"path": "climate", "title": "Climate", "icon": "mdi:thermostat", "max_columns": MAX_COLUMNS_WALL, "margins": MARGINS, "sections": secs}


def v_energy(M, ver):
    EN = M["energy"]
    flow = {"type": P + "energy-flow", "pv": EN["pv"], "l1": EN["l1"], "l2": EN["l2"], "soc": EN["soc"], "battery": EN["bd"], "net": EN["net"],
            "grid": EN["grid"], "tap_action": url("/ura-v9/energy"), **g(12, 5)}  # 4 rows clipped at text scale 1.15
    today = {"type": P + "energy-today", "imp": EN["imp"], "exp": EN["exp"], "cyc": EN["cyc"], "solt": EN["solt"], "bcg": EN["bcg"],
             "bcs": EN["bcs"], "tap_action": url("/ura-v9/energy"), **g(12, 3)}
    strat = kpi("Battery plan", "mdi:battery-sync", EN["bs"], more(EN["bs"]), labels=STRATEGY_WORDS, sub_entity=EN["bs"], sub_attribute="soc",
                sub_prefix="Battery ", sub_unit="%")
    rate = kpi("Rate now", "mdi:cash-clock", EN["tou"], more(EN["tou"]), attribute="import_rate", unit="¢", digits=1, scale=100,
               sub_entity=EN["tou"], sub_labels=TOU_WORDS)
    cost = kpi("Spent today", "mdi:cash", EN["cost"], more(EN["cost"]), prefix="$", digits=2, sub_entity=EN["cost"], sub_attribute="import_kwh",
               sub_unit=" kWh bought", sub_digits=1)
    saved = kpi("Saved today", "mdi:cash-plus", EN["saved"], more(EN["saved"]), prefix="$", digits=2)
    ev = {"type": P + "ev", "name": "CX-90 · Garage A", "range": EN["cx_range"], "charge": EN["cx_soc"], "fuel": EN["cx_fuel"], "status": EN["evs"],
          "tap_action": more(EN["evs"]), **g(12, 2)}
    sit = kpi("Situation", "mdi:weather-lightning", EN["sit"], more(EN["inc"]), labels=SITUATION_WORDS, sub_entity=EN["inc"], sub_prefix="Storm watch: ", sub_labels={"none": "clear", "unknown": "clear", "unavailable": "clear"}, cols=12)
    return {"path": "energy", "title": "Energy", "icon": "mdi:lightning-bolt", "max_columns": MAX_COLUMNS_WALL, "margins": MARGINS,
            "sections": [section([flow, today], 0), section([strat, rate, cost, saved], 1), section([ev, sit], 2)]}


def v_security(M, ver):
    S = M["security"]
    sec = {"type": P + "security", "entity": S["arm"], "open": S["opn"], "locks": [{"entity": e, "name": n} for e, n in S["locks"]],
           "garages": [{"entity": e, "name": n} for e, n in S["garages"]], "patio": [{"entity": e, "name": n} for e, n in S["patio"]],
           "tap_action": url("/ura-v9/security"), **g(12, 6)}  # 5 rows left no margin at 1.15
    # locks and garage doors open their dialog first: an unlock or an open is never one stray tap (v9 confirms these)
    def st(e, n):
        c = control(e, n, 12, kind="state", ver=ver) if has("pill", ver) else tile(e, n, 12, 1, more(e))
        c["tap_action"] = more(e)
        return c
    locks = [heading("Locks")] + [st(e, n) for e, n in S["locks"]]
    garages = [heading("Garage doors")] + [st(e, n) for e, n in S["garages"]]
    patio = [heading("Patio covers")] + [st(e, n) for e, n in S["patio"]]
    return {"path": "security", "title": "Security", "icon": "mdi:shield-home", "max_columns": MAX_COLUMNS_WALL, "margins": MARGINS,
            "sections": [section([sec], 0), section(locks + garages, 1), section(patio, 2)]}


def probe_document(M, ver, room_slugs=("guest-bedroom-1-bathroom", "kitchen", "garage-a"), zone_slug="back-hallway"):
    """`ura-wall-probe`: popup contents laid out as plain sections, because dashboardPreview draws the view, not an open
    popup sheet. Two columns approximate the sheet's width. Preview only; never a start surface."""
    views = []
    for s in room_slugs:
        e = next((x for x in M["rooms"] if x["slug"] == s), None)
        if e is None:  # B5: a renamed room must not break the build
            print(f"WARNING: probe room {s!r} not found; skipped")
            continue
        views.append({"path": f"popup-{s}", "title": e["name"], "max_columns": 2, "margins": MARGINS,
                      "sections": [{"cards": [heading(e["name"])] + room_popup(e, ver)["cards"], "column_span": 1}]})
    z = next((x for x in M["zones"] if x["slug"] == zone_slug), None)
    if z is None:
        print(f"WARNING: probe zone {zone_slug!r} not found; skipped")
    else:
        views.append({"path": f"popup-zone-{zone_slug}", "title": z["name"], "max_columns": 2, "margins": MARGINS,
                      "sections": [{"cards": [heading(z["name"])] + zone_popup(z, M, ver)["cards"]}]})
    return {"schema": 1, "id": "ura-wall-probe", "path": "ura-wall-probe", "title": "URA wall probe", "icon": "mdi:test-tube", "views": views,
            "docks": [{"id": "rail", "edge": "left", "size": DOCK_SIZE, "style": "flat", "cards": [{"type": "navigation"}]}]}


def document(M, ver, in_use_first=False, dash_id=DASH_ID, title="URA wall"):
    views = [v_home(M, ver), v_rooms(M, ver, in_use_first), v_zones(M, ver), v_climate(M, ver), v_energy(M, ver), v_security(M, ver)]
    dock = {"id": "rail", "edge": "left", "size": DOCK_SIZE, "style": "flat",
            "cards": [{"type": "navigation"}, {"type": P + "ha-exit", **g(12, 1)}]}
    return {"schema": 1, "id": dash_id, "path": dash_id, "title": title, "icon": "mdi:home-heart", "views": views, "docks": [dock]}
