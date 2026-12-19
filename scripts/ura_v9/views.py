"""ura-v9 views. Each tile is a custom:button-card whose single custom field renders HTML from `states`.

button-card 7.1.1 tracks every entity a template reads (plan D0), so tiles stay live without triggers_update.
Visual target: the FINAL boards (docs/dashboard-prototypes/ura-v9/genF.py).
"""
from __future__ import annotations

import re

import json

import js  # noqa: E402  (shared JS/CSS prelude)

TEAL, GOLD, GREEN, ORANGE, RED, DIM = "#5fc4cf", "#eac578", "#7cc68d", "#f0a35a", "#e5645a", "#8a9299"
BG = ("radial-gradient(620px 420px at 0% 0%,rgba(46,120,126,.30),transparent 70%),"
      "radial-gradient(560px 380px at 100% 100%,rgba(150,96,40,.20),transparent 70%),#121415")
TILE_CSS = [
    {"border-radius": "18px"}, {"background": "linear-gradient(165deg,#272a2d 0%,#1d1f21 100%)"},
    {"border": "1px solid rgba(255,255,255,.04)"}, {"box-shadow": "none"}, {"padding": "18px"},
    {"height": "100%"}, {"box-sizing": "border-box"}, {"color": "#eceff1"}, {"overflow": "hidden"},
    {"font-family": "'Open Sans',system-ui,sans-serif"}, {"cursor": "pointer"},
]
NAV_ITEMS = {"home": ("home", "Home"), "actions": ("power", "Quick actions"), "rooms": ("door", "Rooms"), "climate": ("thermo", "Climate"),
             "energy": ("bolt", "Energy"), "security": ("shield", "Security"), "car": ("car", "Car"), "cameras": ("eye", "Cameras"),
             "people": ("users", "People"), "health": ("heart", "House health")}
# The rail for the house being built: house.House.pages() order (set by build()). Default = Madrone's full set.
NAV = [(p, *NAV_ITEMS[p]) for p in ("home", "actions", "rooms", "climate", "energy", "security", "people", "health")]


TEMPLATES: dict = {}
# Three tiers. Wall panels are 1280 px and keep the designed grid. Tablets get two columns,
# phones one. COMPACT (phone + tablet) gets the top nav bar and content-sized tiles.
PHONE = "(max-width: 700px)"
TABLET = "(min-width: 701px) and (max-width: 1200px)"
COMPACT = "(max-width: 1200px)"
WALL = "(min-width: 1201px)"
# Compact: content defines tile height and absolutely placed blocks (buttons, switch rows, nested cards)
# flow below the tile body instead of overlapping it. Wall panels (1280 px) never match.
PHONE_TILE_CSS = ("@media " + COMPACT + " { ha-card { height: auto !important; min-height: 96px; } "
                  "#container { display: flex !important; flex-direction: column !important; align-items: stretch !important; } "
                  "#container > div { width: auto !important; } #container > #b { height: auto !important; } "
                  "#container > div:not(#b):not(#name):not(#state):not(#label):not(#icon) { position: static !important; "
                  "left: auto !important; right: auto !important; top: auto !important; bottom: auto !important; margin-top: 12px; "
                  "justify-self: stretch !important; width: auto !important; min-width: 0; } }")


def _tmpl(body_js):
    import hashlib
    name = "v9_" + hashlib.md5(body_js.encode()).hexdigest()[:10]
    if name not in TEMPLATES:
        TEMPLATES[name] = {"custom_fields": {"b": "[[[ const E=(variables&&variables.E)||{};const OWNER=(variables&&variables.OWNER)||''; " + js.PRE + body_js + " ]]]"}}
    return name


def _slim(E, body_js):
    import re as _re
    if not E:
        return {}
    keys = set(_re.findall(r"E\.(\w+)", body_js))
    return {k: v for k, v in E.items() if k in keys}


def tile(area, body_js, tap=None, hold=None, entity=None, css=None, timer=None, vis=None, extra=None, E=None, OWNER=None):
    TEMPLATES.setdefault("v9_tile", {
        "extra_styles": PHONE_TILE_CSS,
        "show_name": False, "show_icon": False, "show_state": False, "show_label": False,
        "styles": {"card": TILE_CSS,
                   "grid": [{"grid-template-areas": '"b"'}, {"grid-template-columns": "1fr"}, {"grid-template-rows": "1fr"}],
                   "custom_fields": {"b": [{"height": "100%"}, {"width": "100%"}, {"display": "flex"}, {"flex-direction": "column"},
                                           {"text-align": "left"}, {"justify-self": "stretch"}, {"align-self": "stretch"}, {"position": "relative"},
                                           {"white-space": "normal"}, {"line-height": "normal"}, {"font-size": "14px"}]}}})
    c = {
        "template": ["v9_tile", _tmpl(body_js)],
        "variables": {"E": _slim(E, body_js), "OWNER": OWNER or ""},
        "type": "custom:button-card",
        "tap_action": tap or {"action": "none"},
        "hold_action": hold or {"action": "none"},
        "styles": {"card": css or [], "custom_fields": {}},
        "custom_fields": {},
        "view_layout": {"grid-area": area},
    }
    if extra:
        for k, (card, style) in extra.items():
            c["custom_fields"][k] = {"card": card}
            c["styles"]["custom_fields"][k] = style
    if entity:
        c["entity"] = entity
    if timer:
        c["update_timer"] = timer
    if vis:
        area_ = c.pop("view_layout", None)
        c = {"type": "conditional", "conditions": vis, "card": c}
        if area_:
            c["view_layout"] = area_
    return c


V9_BTN_TMPL = {"custom_fields": {"b": "[[[ " + js.ICONS + " return variables.icon ? ic(variables.icon,22) : (variables.glyph ? `<span style=\"display:flex;align-items:center;gap:8px\">${ic(variables.glyph,17)}${variables.label}</span>` : variables.label); ]]]"}}


def small_btn(label, tap, hold=None, pressed_js="false", w="auto", h="40px", radius="999px", icon=None, pad="0 14px", glyph=None, wrap=False):
    """icon = icon-only button; glyph = leading icon + label."""
    TEMPLATES.setdefault("v9_btn", V9_BTN_TMPL)
    return {"type": "custom:button-card", "template": "v9_btn", "variables": {"icon": icon or "", "label": label, **({"glyph": glyph} if glyph else {})},
            "show_name": False, "show_icon": False, "show_state": False, "show_label": False,
            "tap_action": tap, "hold_action": hold or {"action": "none"},
            "styles": {"card": [{"height": h}, {"width": w}, {"min-width": h if icon else "0"}, {"border-radius": radius}, {"padding": pad if not icon else "0"},
                                {"box-shadow": "none"}, {"border": "none"},
                                {"background": "[[[ return (" + pressed_js + ") ? '#5fc4cf' : 'rgba(14,15,16,.78)' ]]]"},
                                {"color": "[[[ return (" + pressed_js + ") ? '#121415' : '#eceff1' ]]]"},
                                {"font-family": "'Open Sans',sans-serif"}, {"font-weight": "600"}, {"font-size": "13px"}],
                       "grid": [{"grid-template-areas": '"b"'}],
                       "custom_fields": {"b": [{"display": "flex"}, {"align-items": "center"}, {"justify-content": "center"}] + ([{"white-space": "normal"}, {"line-height": "1.15"}, {"text-align": "center"}] if wrap else [])}},
            "custom_fields": {}, **({"extra_styles": ":host{max-width:none !important;width:100%}"} if w == "100%" else ({"extra_styles": f":host{{max-width:none !important;width:{w};flex-shrink:0}}"} if w.endswith("px") else {}))}


def back_btn(label, path):
    """The one back control for every subpage: top-left, 52 px tall, teal, label = where it goes."""
    b = small_btn("←  " + label, {"action": "navigate", "navigation_path": path}, h="52px", radius="14px", pad="0 22px", w="fit-content")
    st = b["styles"]["card"]
    b["styles"]["card"] = [x for x in st if not ({"background", "color", "font-size"} & set(x))] + [{"background": "#1f3033"}, {"color": "#5fc4cf"}, {"font-size": "16px"}]
    b["extra_styles"] = ":host{max-width:none !important;width:fit-content}"
    return b


def back_bar(label, path, extra=None):
    """Back button row placed above a subpage's content."""
    return {"type": "custom:layout-card", "layout_type": "custom:grid-layout", "v9_keep_cols": True,
            "layout": {"grid-template-columns": "auto 1fr", "grid-gap": "12px", "margin": "0", "align-items": "center"},
            "cards": [back_btn(label, path)] + ([extra] if extra else [])}


def rail(active, owner):
    cards = []
    for path, icon, label in NAV:
        on = path == active
        TEMPLATES.setdefault("v9_btn", V9_BTN_TMPL)
        b = {
            "type": "custom:button-card", "template": "v9_btn", "variables": {"icon": icon, "label": ""}, "show_name": False, "show_state": False, "show_label": False, "show_icon": False,
            "tap_action": {"action": "navigate", "navigation_path": f"/ura-v9/{path}"},
            "styles": {"card": [{"width": "44px"}, {"height": "44px"}, {"border-radius": "12px"}, {"padding": "0"}, {"box-shadow": "none"},
                                {"background": TEAL if on else "transparent"}, {"border": "none"}, {"margin": "0 auto"}],
                       "grid": [{"grid-template-areas": '"b"'}],
                       "custom_fields": {"b": [{"display": "flex"}, {"align-items": "center"}, {"justify-content": "center"},
                                               {"color": "#121415" if on else "#7c858c"}]}},
            "custom_fields": {},
        }
        if path == "health":
            b = {"type": "conditional", "conditions": [{"condition": "user", "users": [owner]}], "card": b}
        cards.append(b)
    # Way out of the kiosk: the same page with kiosk_mode switched off (?disable_km shows HA's header + sidebar).
    # Not "/": once v9 is the default dashboard, "/" lands back on v9 with the sidebar hidden, a loop with no way out.
    ex = json.loads(json.dumps(cards[0]))
    ex["variables"]["icon"] = "exit"
    # A full page load: kiosk_mode reads ?disable_km at load, an in-app navigate leaves the sidebar hidden (tested 12-08).
    ex["tap_action"] = {"action": "javascript", "javascript": f"[[[ window.location.assign('/ura-v9/{active}?disable_km') ]]]"}
    ex["styles"]["card"] = [x for x in ex["styles"]["card"] if "background" not in x] + [{"background": "transparent"}]
    ex["styles"]["custom_fields"]["b"] = [x for x in ex["styles"]["custom_fields"]["b"] if "color" not in x] + [{"color": "#7c858c"}]
    cards.append(ex)
    # layout-card root carries the CSS: sticky keeps the rail on screen on long (scrolling) views
    wall = {"type": "custom:layout-card", "layout_type": "custom:grid-layout", "cards": cards,
            "layout": {"grid-template-columns": "1fr", "grid-gap": "10px", "align-content": "start", "margin": "0", "padding-top": "6px",
                       "position": "sticky", "top": "16px", "z-index": "5"},
            "view_layout": {"grid-area": "rail", "show": {"mediaquery": WALL}}, "v9_keep_cols": True}
    pcards = json.loads(json.dumps(cards))
    for b in pcards:
        bb = b.get("card", b)
        bb["styles"]["card"] = [x for x in bb["styles"]["card"] if "width" not in x and "height" not in x] + [{"width": "100%"}, {"min-width": "0"}, {"height": "38px"}]
    # Phone/tablet: a fixed bottom tab bar, so navigation stays reachable on long scrolling views.
    n = len(pcards)
    for i, b in enumerate(pcards):
        bb = b.get("card", b)
        bb.pop("extra_styles", None)
        bb["styles"]["card"] = [x for x in bb["styles"]["card"] if "border-radius" not in x and "height" not in x and not ("background" in x and x["background"] == "transparent")] + [{"border-radius": "0"}, {"height": "58px"}] + ([] if any(x.get("background") == TEAL for x in bb["styles"]["card"]) else [{"background": "rgba(18,20,21,.97)"}])
        bb["extra_styles"] = (f":host{{position:fixed !important;bottom:0 !important;left:calc({i} * 100vw / {n}) !important;width:calc(100vw / {n}) !important;"
                              f"height:58px !important;max-width:none !important;z-index:6 !important;background:rgba(18,20,21,.97);display:block !important;"
                              f"border-top:1px solid rgba(255,255,255,.06)}}")
    # Wall rail stays put while long views (Energy, All rooms, Cameras, room pages) scroll: each button is pinned to
    # the viewport at its own slot; the grid's 64 px rail column keeps the space.
    for i, b in enumerate(cards):
        bb = b.get("card", b)
        bb["extra_styles"] = f":host{{position:fixed !important;top:{22 + i * 54}px !important;left:10px !important;width:44px !important;z-index:6 !important}}"
    phone = {"type": "horizontal-stack", "cards": pcards, "view_layout": {"grid-area": "rail", "show": {"mediaquery": COMPACT}},
             "card_mod": {"style": "#root { gap: 2px !important; justify-content: space-between; }"}}
    return [wall, phone]


def _phone_areas(areas):
    seen = []
    for row in areas:
        for a in row.split():
            if a not in seen and a != ".":
                seen.append(a)
    return seen


def _tablet_areas(areas, order, full):
    """Two columns: an area spans both if it is in `full` or covers at least half of its first desktop row."""
    width = {}
    for row in areas:
        cells = row.split()
        for a in set(cells):
            width.setdefault(a, cells.count(a) / len(cells))
    rows, pending = [], None
    for a in order:
        if a in full or width.get(a, 0) >= 0.5:
            if pending:
                rows.append(f'"{pending} ."'); pending = None
            rows.append(f'"{a} {a}"')
        elif pending:
            rows.append(f'"{pending} {a}"'); pending = None
        else:
            pending = a
    if pending:
        rows.append(f'"{pending} {pending}"')
    return rows


VSCALE_MAX = 1.5   # = generate.FONT_MAX_SCALE: rows must grow as far as the text in them (1.35 clipped text at >=1728 wide, 12-10)


def vscale(v):
    """Scale fixed px sizes with viewport width like fonts (design size at 1280, up to VSCALE_MAX)."""
    return re.sub(r"(?<![\w.])(\d+(?:\.\d+)?)px", lambda m: f"clamp({m.group(1)}px, {float(m.group(1)) / 12.8:.3f}vw, {round(float(m.group(1)) * VSCALE_MAX, 1)}px)", v)


def view(path, title, areas, cols, rows, cards, owner, scroll=False, height="100vh", phone_hide=(), tablet_full=()):
    order = [a for a in _phone_areas(areas) if a not in phone_hide]
    for c in cards:
        if c.get("view_layout", {}).get("grid-area") in phone_hide:
            c["view_layout"]["show"] = {"mediaquery": WALL}
    grid = {
        "type": "custom:layout-card",
        "layout_type": "custom:grid-layout",
        "layout": {
            "grid-template-columns": "64px " + cols,
            "grid-template-rows": re.sub(r"(?<!, )(?<![\w.])(\d+(?:\.\d+)?fr)\b", r"minmax(0, \1)", vscale(rows)) if not scroll else vscale(rows),
            "grid-template-areas": "\n".join(f'"rail {a}"' for a in areas),
            "grid-gap": "12px",
            "padding": "16px 16px 16px 0",
            "height": (f"calc({height} - 32px)" if height == "100vh" else height) if not scroll else "auto",
            "box-sizing": "border-box",
            "margin": "0",
            "mediaquery": {PHONE: {
                "grid-template-columns": "minmax(0, 1fr)",
                "grid-template-rows": "auto",
                "grid-auto-rows": "auto",
                "grid-template-areas": "\n".join(f'"{a}"' for a in ["rail"] + order),
                "padding": "10px 10px 76px",
                "height": "auto",
            }, TABLET: {
                "grid-template-columns": "minmax(0, 1fr) minmax(0, 1fr)",
                "grid-template-rows": "auto",
                "grid-auto-rows": "auto",
                "grid-template-areas": "\n".join(['"rail rail"'] + _tablet_areas(areas, order, set(tablet_full))),
                "padding": "12px 14px 80px",
                "height": "auto",
            }},
        },
        "cards": rail(path, owner) + cards,
    }
    return {"title": title, "path": path, "type": "panel", "background": BG, "cards": [grid]}


# ------------------------------------------------------------------ HOME
def home(R):
    H = R.house
    if not H.full_home:
        return home_compact(R)
    owner = R.owner_id()
    E = dict(
        hs=R.ura_entity("sensor.ura_presence_coordinator_presence_house_state"),
        sel=R.ura_entity("select.ura_presence_coordinator_house_state_override"),
        bs=R.ura_entity("sensor.ura_energy_coordinator_battery_strategy"),
        tou=R.ura_entity("sensor.ura_energy_coordinator_tou_period"),
        cost=R.ura_entity("sensor.ura_energy_coordinator_energy_cost_today"),
        saved=R.ura_entity("sensor.ura_energy_coordinator_energy_savings_total_today"),
        wx=R.ext(H.weather), sun=R.ext("sun.sun"),
        inside=R.ura_entity("sensor.universal_room_automation_house_avg_temperature"),
        hvac=R.ura_entity("sensor.ura_hvac_coordinator_mode"),
        z1=R.ura_entity("sensor.ura_hvac_coordinator_zone_1_status"), z2=R.ura_entity("sensor.ura_hvac_coordinator_zone_2_status"),
        z3=R.ura_entity("sensor.ura_hvac_coordinator_zone_3_status"),
        p1=R.ura_entity("sensor.ura_hvac_coordinator_hvac_zone_preset_zone_1"), p2=R.ura_entity("sensor.ura_hvac_coordinator_hvac_zone_preset_zone_2"),
        p3=R.ura_entity("sensor.ura_hvac_coordinator_hvac_zone_preset_zone_3"),
        arm=R.ura_entity("sensor.ura_security_coordinator_security_armed_state"),
        opn=R.ura_entity("sensor.ura_security_coordinator_security_open_entries"),
        lk1=R.ext("lock.doorlock_kwikset_zwave_frontentry"), lk2=R.ext("lock.garage_hallway_doorlock_kwikset916_zwave_garagehallway"),
        lk3=R.ext("lock.master_bedroom_lock"),
        covers=[[R.ext(f"cover.patio_{i}"), f"Patio {i}"] for i in range(1, 6)],
        garages=[[R.ext("cover.konnected_f0f5bd523b00_garage_door"), "Garage A"], [R.ext("cover.ratgdov25i_dbfe2a_door"), "Garage B"]],
        census=R.ura_entity("sensor.universal_room_automation_total_persons_on_property"),
        guests=R.ura_entity("sensor.ura_census_guests_around"),
        rooms=R.ura_entity("sensor.universal_room_automation_rooms_occupied"),
        nm=R.ura_entity("sensor.ura_notification_manager_nm_alert_state"),
        gen=R.ura_entity("sensor.ura_energy_coordinator_generator_status"),
        anom=R.ura_entity("sensor.ura_hvac_coordinator_hvac_anomaly"),
        hh=R.ura_entity("sensor.ura_hvac_coordinator_hvac_health", required=False),
        evs=R.ura_entity("sensor.ura_energy_coordinator_ev_charging_status"),
        cx_range=R.ext("sensor.garage_a_2025_cx_90_phev_preferred_fuel_distance_remaining"),
        cx_soc=R.ext("sensor.garage_a_2025_cx_90_phev_preferred_charge_level"),
        cx_fuel=R.ext("sensor.garage_a_2025_cx_90_phev_preferred_fuel_remaining_percentage"),
        inc=R.ura_entity("sensor.ura_energy_coordinator_inclement_state"),
        soc=R.ext("sensor.envoy_482543015950_battery"), grid=R.ext("binary_sensor.enpower_482348004678_grid_status"),
        persons=[R.ext(p) for p in H.persons],
    )
    E["offline"] = R.ura_entity("sensor.ura_coordinator_manager_devices_offline", required=False)
    sel = E["sel"]
    def mode(lbl, opt, hold=False):
        act = {"action": "perform-action", "perform_action": "select.select_option", "target": {"entity_id": sel}, "data": {"option": opt}}
        if hold:
            act["confirmation"] = {"text": "Set the whole house to Away?"}
            return small_btn(lbl, {"action": "none"}, hold=act, pressed_js=f"states['{sel}'].state==='{opt}'")
        return small_btn(lbl, act, pressed_js=f"states['{sel}'].state==='{opt}'")
    pill = {"type": "horizontal-stack", "cards": [mode("Auto", "auto"), mode("Sleep", "sleep"), mode("Guest", "guest"), mode("Away", "away", hold=True)],
            "card_mod": {"style": "#root { gap: 4px; background: rgba(14,15,16,.7); border-radius: 999px; padding: 4px; width: fit-content; }"}}
    def qa(icon, tap):
        return small_btn("", tap, icon=icon, w="52px", h="52px", radius="15px")
    lock_all = {"action": "perform-action", "perform_action": "lock.lock", "target": {"entity_id": [E["lk1"], E["lk2"]]}, "confirmation": {"text": "Lock the doors?"}}
    qas = {"type": "horizontal-stack", "cards": [
        qa("garage", {"action": "navigate", "navigation_path": "/ura-v9/actions"}),
        qa("lock", lock_all),
        qa("bulb", {"action": "perform-action", "perform_action": "script.ura_qa_common_areas_off"}),
        qa("blinds", {"action": "perform-action", "perform_action": "script.ura_qa_all_blinds_close", "confirmation": {"text": "Close every blind in the house?"}}),
        qa("user", {"action": "perform-action", "perform_action": "button.press", "target": {"entity_id": R.ura_entity("button.ura_presence_coordinator_guest_left")}, "confirmation": {"text": "End guest mode now?"}}),
    ], "card_mod": {"style": "#root { gap: 10px; width: fit-content; }"}}
    hero = tile("hero", js.HOME_HERO, E=E, OWNER=owner, css=[{"padding": "0"}], timer=60, entity=E["hs"],
                extra={"pill": (pill, [{"position": "absolute"}, {"left": "26px"}, {"bottom": "92px"}, {"z-index": "2"}]),
                       "qa": (qas, [{"position": "absolute"}, {"left": "26px"}, {"bottom": "26px"}, {"z-index": "2"}])})
    needs = tile("needs", js.HOME_NEEDS, E=E, OWNER=owner, tap={"action": "navigate", "navigation_path": "/ura-v9/health"},
                 css=[{"padding": "12px 14px"}, {"background": "linear-gradient(165deg,#33261b,#221d19)"}, {"border": "1px solid #5a3d22"}])
    nxt = tile("next", js.HOME_NEXT, E=E, OWNER=owner, css=[{"padding": "12px 14px"}])
    energy = tile("energy", js.HOME_ENERGY, E=E, OWNER=owner, tap={"action": "navigate", "navigation_path": "/ura-v9/energy"})
    climate = tile("climate", js.HOME_CLIMATE, E=E, OWNER=owner, tap={"action": "navigate", "navigation_path": "/ura-v9/climate"})
    security = tile("security", js.HOME_SECURITY, E=E, OWNER=owner, tap={"action": "navigate", "navigation_path": "/ura-v9/security"})
    people = tile("people", js.HOME_PEOPLE, E=E, OWNER=owner, tap={"action": "navigate", "navigation_path": "/ura-v9/people"})
    cars = tile("cars", js.HOME_CARS, E=E, OWNER=owner, tap={"action": "more-info", "entity": E["cx_range"]})
    fc = {"type": "weather-forecast", "entity": E["wx"], "show_current": False, "show_forecast": True, "forecast_type": "hourly", "forecast_slots": 3,
          "card_mod": {"style": "ha-card { background: none !important; box-shadow: none !important; border: none !important; padding: 0 !important; --primary-text-color:#eceff1; --secondary-text-color:#8a9299; } .forecast { padding: 0 !important; }"}}
    weather = tile("weather", js.HOME_WEATHER, E=E, OWNER=owner, tap={"action": "more-info", "entity": E["wx"]}, timer=60)
    music = tile("music", js.HOME_MUSIC, E=E, OWNER=owner, css=[{"padding": "0"}])
    return view("home", "Home", ['hero needs next next music', 'hero energy climate security music', 'hero people cars weather music'],
                "452px 1fr 1fr 1fr 44px", "122px 1.15fr 1fr",
                [hero, needs, nxt, energy, climate, security, people, cars, weather, music], owner, phone_hide=("music",),
                tablet_full=("hero",))


def _phone_cols(cols):
    import re as _re
    m = _re.match(r"repeat\((\d+),", cols.replace(" ", ""))
    if m:
        return "repeat(2, minmax(0, 1fr))" if int(m.group(1)) >= 2 else cols
    return "minmax(0, 1fr)"


def phoneify(node, top=True):
    """Add a phone breakpoint to every nested grid (top-level view grids carry their own)."""
    if isinstance(node, dict):
        if node.pop("v9_keep_cols", False):
            for v in node.values():
                phoneify(v, False)
            return
        if node.get("layout_type") == "custom:grid-layout" and "grid-template-areas" not in node.get("layout", {}):
            lay = node["layout"]
            mq = {"grid-template-columns": _phone_cols(lay.get("grid-template-columns", "1fr")), "height": "auto"}
            tq = {"height": "auto"}
            tcols = lay.pop("v9_tablet_cols", None)
            import re as _re
            m = _re.match(r"repeat\((\d+),", lay.get("grid-template-columns", "").replace(" ", ""))
            if m:
                tq["grid-template-columns"] = f"repeat({min(int(m.group(1)), 3)}, minmax(0, 1fr))"
            if lay.get("grid-auto-rows") in ("1fr", "150px"):
                mq["grid-auto-rows"] = tq["grid-auto-rows"] = "minmax(150px, auto)"
            if tcols:
                tq["grid-template-columns"] = tcols
            lay.setdefault("mediaquery", {})[PHONE] = mq
            lay["mediaquery"][TABLET] = tq
        for v in node.values():
            phoneify(v, False)
    elif isinstance(node, list):
        for v in node:
            phoneify(v, False)


def home_compact(R):
    """Home for a house without the energy + security + HVAC coordinators the designed (Madrone) Home reads:
    clock + house summary, what needs you, the Zone Manager thermostats, people, the car (if any) and weather."""
    H = R.house
    owner = R.owner_id()
    pres = H.enabled("presence")
    E = dict(wx=R.ext(H.weather, required=False) if H.weather else None, sun=R.ext("sun.sun", required=False),
             hs=R.ura_entity("sensor.ura_presence_coordinator_presence_house_state", required=False) if pres else None,
             rooms=R.ura("universal_room_automation_rooms_occupied", required=False),
             persons=[R.ext(p) for p in H.persons],
             nm=R.ura("universal_room_automation_nm_alert_state", required=False) if H.enabled("notification_manager") else None,
             offline=R.ura("universal_room_automation_devices_offline", required=False),
             stats=[[R.ext(t["entity"], required=False), _stat_name(R, t), " · ".join(t["zones"])] for t in H.thermostats if R.ext(t["entity"], required=False)])
    hero = tile("hero", js.HOME_HERO_C, E=E, OWNER=owner, css=[{"padding": "0"}], timer=60)
    needs = tile("needs", js.HOME_NEEDS_C, E=E, OWNER=owner, tap={"action": "navigate", "navigation_path": "/ura-v9/health"},
                 css=[{"padding": "12px 14px"}, {"background": "linear-gradient(165deg,#33261b,#221d19)"}, {"border": "1px solid #5a3d22"}])
    climate = tile("climate", js.HOME_STATS, E=E, OWNER=owner, tap={"action": "navigate", "navigation_path": "/ura-v9/climate"})
    people = tile("people", js.HOME_PEOPLE_C, E=E, OWNER=owner, tap={"action": "navigate", "navigation_path": "/ura-v9/people"})
    wjs = js.HOME_WEATHER.replace("Inside ${ins??'—'}°<br>", "")  # no house-average temperature sensor here
    weather = tile("weather", wjs, E=dict(wx=E["wx"], inside=None, inc=None), OWNER=owner,
                   tap={"action": "more-info", "entity": E["wx"]} if E["wx"] else None, timer=60)
    cards = [hero, needs, climate, people, weather]
    if H.cars:
        c = H.cars[0]
        CE = dict(name=c["name"], **{k: c["roles"].get(k) for k in ("range", "fuel", "battery", "locked", "state", "charging")})
        cards.append(tile("cars", js.HOME_CAR_C, E=CE, OWNER=owner, tap={"action": "navigate", "navigation_path": "/ura-v9/car"}))
        areas = ["hero needs needs weather", "hero climate people weather", "hero climate cars weather"]
    else:
        areas = ["hero needs needs weather", "hero climate people weather", "hero climate people weather"]
    return view("home", "Home", areas, "452px 1fr 1fr 1fr", "122px 1fr 1fr", cards, owner, tablet_full=("hero",))


def _stat_name(R, t):
    """A thermostat's display name: its own friendly name (state), else the zones it serves."""
    return ((R.state(t["entity"]) or {}).get("attributes", {}) or {}).get("friendly_name") or " · ".join(t["zones"])


def build(R):
    import rooms
    import pages
    global NAV
    H = R.house
    P = H.pages()
    NAV = [(p, *NAV_ITEMS[p]) for p in P]
    vs = [home(R)]
    if "actions" in P:
        vs.append(pages.actions(R))
    vs += rooms.rooms_views(R)
    if "climate" in P:
        vs.append(pages.climate(R) if H.climate_style == "hvac" else pages.climate_stats(R))
    if "energy" in P:
        vs += [pages.energy(R), pages.draws_view(R)]
    if "security" in P:
        vs += pages.security(R)
    if "car" in P:
        vs.append(pages.car(R))
    if "cameras" in P:
        vs.append(pages.cameras(R))
    if "people" in P:
        vs.append(pages.people(R))
    vs += (lambda h: h if isinstance(h, list) else [h])(pages.health(R))
    phoneify(vs)
    return {"kiosk_mode": {"hide_header": True, "hide_sidebar": True}, "button_card_templates": TEMPLATES, "views": vs}


def rebase(cfg, url_path):
    """Point every generated /ura-v9/ link at this house's dashboard path (identity for Madrone's ura-v9)."""
    if url_path == "ura-v9":
        return cfg
    s = json.dumps(cfg).replace('/ura-v9/', f'/{url_path}/')
    return json.loads(s)
