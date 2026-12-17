"""Plugin `ura-cards`: card templates for the KS native wall dashboard.

Template language: kiosk-satellite-plugins docs/dashboard-cards.md (blocks, expressions, actions).
Rules kept here (tested in scripts/ura_v9/tests/test_native.py):
  * every `text` block has `max_lines` and a size taken from the dashboard's `size.*` tokens (scaled), never fixed px;
  * no Jinja: every value is a KS expression, so nothing depends on HA rendering templates (plan T9);
  * colours are the v9 palette, literal, so a card reads the same under the Default skin and under `ura-dark`.
"""
from __future__ import annotations

PLUGIN_ID = "ura-cards"
VERSION = "0.4.0"  # base when out/native/plugin.lock.json is absent; plugin.py bumps it from the content hash

# v9 palette (views.py TEAL/GOLD/..., js.py CSS)
TEXT, MUTED, DIM = "#eceff1", "#8a9299", "#6b737a"
TEAL, TEAL_BG = "#5fc4cf", "#1f3033"
AMBER, AMBER_BG, AMBER_TINT = "#eac578", "rgba(234,197,120,.22)", "rgba(234,197,120,.13)"
ORANGE, ORANGE_BG = "#f0a35a", "rgba(200,116,12,.22)"
RED, RED_BG = "#e5645a", "rgba(217,58,58,.85)"
GREEN = "#7cc68d"
BOX, TRACK, CHIP = "#16181a", "rgba(255,255,255,.12)", "rgba(255,255,255,.07)"

# Type scale, all from the dashboard's own sizes (they follow UI scale; text scale applies on top).
# URA_KS_TEXT_SCALE_SIM: previews only. dashboardPreview has no text-scale parameter, so the I2 check at text scale
# 1.15 builds a throwaway plugin whose text is 15% larger (built-in cards are not affected; they are KS's to fit).
import os as _os
_K = float(_os.environ.get("URA_KS_TEXT_SCALE_SIM", "1"))


def _f(token, k=1.0):
    k = round(k * _K, 3)
    return f"=size.{token}" if k == 1 else f"=size.{token} * {k:g}"


F_XS = _f("state", 0.92)
F_SM = _f("state")
F_MD = _f("name")
F_LG = _f("title")
F_XL = _f("title", 1.45)
F_HUGE = _f("title", 2.3)


# ------------------------------------------------------------------ block helpers
def T(text, size=F_SM, color=TEXT, weight=None, lines=1, **kw):
    b = {"type": "text", "text": text, "size": size, "color": color, "max_lines": lines}
    if weight:
        b["weight"] = weight
    b.update(kw)
    return b


def row(*children, gap=8, align="center", **kw):
    return {"type": "row", "gap": gap, "align": align, "children": list(children), **kw}


def col(*children, gap=4, align="stretch", **kw):
    return {"type": "column", "gap": gap, "align": align, "children": list(children), **kw}


def icon(name, size=18, color=MUTED, **kw):
    return {"type": "icon", "icon": name, "size": size, "color": color, **kw}


def chip(text, fill=CHIP, color=TEXT, ic=None, visible=None, size=F_XS):
    kids = ([icon(ic, 13, color)] if ic else []) + [T(text, size, color, "semibold")]
    b = {"type": "box", "padding": [3, 8], "radius": 8, "fill": fill, "child": row(*kids, gap=4)}
    if visible:
        b["visible"] = visible
    return b


def spacer(size=None):
    return {"type": "spacer", **({"size": size} if size else {})}


def backdrop(fill, content, radius=0, pad=(12, 14)):
    """A stack: a tint that fills the whole card behind padded content (cards keep the skin's material)."""
    return {"type": "stack", "children": [
        {"type": "box", "position": {"left": 0, "top": 0, "right": 0, "bottom": 0}, "fill": fill, "radius": radius},
        {"type": "box", "position": {"left": 0, "top": 0, "right": 0, "bottom": 0}, "padding": list(pad), "child": content},
    ]}


def cap_label(text, color=MUTED):
    return T(text, F_XS, color, "bold", spacing=0.6)


def fmt_temp(expr):
    """Whole degrees or an em dash (the spike printed 68.72°)."""
    return f"(num({expr}) != null ? round(num({expr})) + '°' : '—')"


def hm(t):
    """A clock time as v9 writes it (2:30 PM), whatever the kiosk's locale."""
    return f"date({t}, 'h:mm a')"


def lookup(expr, table, default):
    """A literal table lookup as a chain of ternaries (KS expressions have no maps)."""
    out = default
    for k, v in reversed(list(table.items())):
        out = f"({expr} == '{k}' ? '{v}' : {out})"
    return out


# ------------------------------------------------------------------ expressions shared by cards
MINUTE = "now.minute * 0"   # read `now` so the card redraws each minute (see above)
LEFT = f"max((minutes_until(entity.attributes.timeout_at) ?? 0) + {MINUTE}, 0)"
TOT = "max((((num(state(config.timeout_override)) ?? 0) > 0 ? num(state(config.timeout_override)) : config.timeout) / 60), 1)"
COUNTING = f"entity.active && entity.attributes.timeout_at != null && (minutes_until(entity.attributes.timeout_at) ?? 0) + {MINUTE} > 0"
# minutes since a past time, compact ("2h ago"); minutes_until is negative for the past
AGO_M = "abs(min((minutes_until({t}) ?? 0) + now.minute * 0, 0))"


def ago(t):
    m = AGO_M.format(t=t)
    return f"({m} < 1 ? 'just now' : ({m} < 60 ? {m} + 'm ago' : ({m} < 1440 ? floor({m} / 60) + 'h ago' : floor({m} / 1440) + 'd ago')))"


ROOM_TEMP = fmt_temp("state(config.temp)")


# ------------------------------------------------------------------ room (compact + detail)
def _room_compact():
    status = T(f"=entity.active ? 'In use' : "
               f"('Empty' + (entity.attributes.last_occupied_at != null ? ' · ' + {ago('entity.attributes.last_occupied_at')} : ''))",
               F_SM, f"=entity.active ? '{AMBER}' : '{MUTED}'", "semibold", flex=1)
    mins = T(f"={LEFT} + 'm'", F_SM, AMBER, "semibold", visible=f"={COUNTING}")
    dot = {"type": "box", "width": 9, "height": 9, "radius": 5, "fill": f"=entity.active ? '{AMBER}' : 'rgba(255,255,255,.18)'"}
    ring = {"type": "arc", "visible": f"={COUNTING}", "size": 14, "width": 3, "start": 270, "sweep": 360, "color": AMBER, "track": TRACK,
            "value": f"=clamp({LEFT} / {TOT}, 0, 1)"}
    lights = {"type": "repeat", "items": "=config.lights ?? []", "direction": "row", "gap": 3,
              "template": {"type": "box", "width": 6, "height": 6, "radius": 3, "fill": f"=active(item.entity) ? '{AMBER}' : 'rgba(255,255,255,.16)'"}}
    paused = chip("Paused", ORANGE_BG, ORANGE, visible="=config.auto != null && state(config.auto) == 'off'")
    offline = chip("=state(config.offline)", RED_BG, "#ffffff", "mdi:wifi-off", visible="=(num(state(config.offline)) ?? 0) > 0")
    window = chip("open", "#c8740c", "#ffffff", "mdi:window-open-variant", visible="=config.egress != null && state(config.egress) == 'on'")
    body = col(
        T("=config.name ?? entity.name ?? ''", F_MD, TEXT, "semibold", lines=2, line_height=1.15),
        spacer(),
        row(dot, status, ring, mins, gap=5),
        row(T(f"={ROOM_TEMP}", F_SM, f"=entity.active ? '{AMBER}' : '#c4cbd0'", "semibold"), lights, spacer(), window, offline, paused, gap=6),
        gap=5, fill=True)
    return backdrop(f"=entity.active ? '{AMBER_TINT}' : 'rgba(0,0,0,0)'", body, radius=0, pad=(10, 12))


def _sig(label, key):
    on = f"state(config.{key}) == 'on'"
    return {"type": "box", "visible": f"=config.{key} != null", "padding": [4, 9], "radius": 9,
            "fill": f"={on} ? '{AMBER_BG}' : '{CHIP}'",
            "child": row(icon("mdi:circle", 8, f"={on} ? '{AMBER}' : '{DIM}'"),
                         T(f"='{label}' + ({on} ? ' · now' : '')", F_XS, f"={on} ? '{AMBER}' : '#c4cbd0'", "semibold"), gap=5)}


def _room_detail():
    since = (f"=entity.active ? ('In use since ' + {hm('entity.last_changed')} + ({COUNTING} ? ' · lets go in ' + {LEFT} + ' min' : ' · held')) : "
             f"('Empty since ' + {hm('entity.last_changed')} + (state(config.next) != null && (minutes_until(state(config.next)) ?? -1) > 0 ? ' · usually back ' + {hm('state(config.next)')} : ''))")
    tmin, tmax = "num(state(config.tmin))", "num(state(config.tmax))"
    comfort = T(f"=({tmin} != null && {tmax} != null) ? 'Comfort ' + round({tmin}) + '–' + round({tmax}) + '°' : ''", F_SM, MUTED)
    body = col(
        row(T("=config.name ?? entity.name ?? ''", F_LG, TEXT, "semibold", flex=1),
            chip("=entity.active ? 'In use' : 'Empty'", f"=entity.active ? '{AMBER_BG}' : '{CHIP}'", f"=entity.active ? '{AMBER}' : '#c4cbd0'", size=F_SM)),
        T(since, F_SM, f"=entity.active ? '{AMBER}' : '{MUTED}'", lines=2),
        spacer(4),
        row(_sig("Motion", "motion"), _sig("Radar", "presence"), _sig("Camera", "cam"), gap=6),
        spacer(),
        row(T(f"={ROOM_TEMP}", F_XL, TEXT, "light"),
            col(T("=(num(state(config.hum)) != null ? round(num(state(config.hum))) + '% humidity' : '')", F_SM, MUTED), comfort, gap=1, flex=1),
            col(chip("=state(config.auto) == 'off' ? 'URA paused' : 'URA on'", f"=state(config.auto) == 'off' ? '{ORANGE_BG}' : '{TEAL_BG}'",
                     f"=state(config.auto) == 'off' ? '{ORANGE}' : '{TEAL}'", visible="=config.auto != null"),
                chip("=state(config.offline) + ' offline'", RED_BG, "#ffffff", "mdi:wifi-off", visible="=(num(state(config.offline)) ?? 0) > 0"),
                gap=4, align="end"),
            gap=12, align="end"),
        gap=4, fill=True)
    return backdrop(f"=entity.active ? '{AMBER_TINT}' : 'rgba(0,0,0,0)'", body, pad=(14, 16))


ROOM = {"type": "stack", "children": [
    dict(_room_compact(), visible="=!config.detail", position={"left": 0, "top": 0, "right": 0, "bottom": 0}),
    dict(_room_detail(), visible="=config.detail == true", position={"left": 0, "top": 0, "right": 0, "bottom": 0}),
]}


# ------------------------------------------------------------------ zone (Rooms-view header and Zones-view card)
ZN = "(num(state(config.entity)) ?? 0)"
ZR = "(attr(config.entity, 'rooms') ?? [])"
ZTOT = "(attr(config.entity, 'total_rooms') ?? 0)"
# "In use: Kitchen, Den" with a hard length bound so the line never ellipsizes (at most two names, else one + "+N").
ZL = f"len({ZR})"
ZNAMES = (f"({ZL} == 0 ? 'Nobody here' : ({ZL} == 1 ? 'In use: ' + {ZR}[0] : "
          f"(len({ZR}[0]) + len({ZR}[1]) <= 28 && {ZL} == 2 ? 'In use: ' + {ZR}[0] + ', ' + {ZR}[1] : 'In use: ' + {ZR}[0] + ' +' + ({ZL} - 1))))")


def _zone_header():
    body = col(
        row(T("=config.name ?? ''", F_MD, TEXT, "bold", flex=1),
            T(f"={ZN} + ' of ' + {ZTOT}", F_XS, f"={ZN} > 0 ? '{AMBER}' : '{MUTED}'", "semibold", visible="=config.entity != null"),
            T(f"='· ' + {fmt_temp('state(config.temp)')}", F_XS, MUTED, "semibold", visible="=config.temp != null"), gap=6),
        T(f"=config.entity == null ? (config.note ?? '') : {ZNAMES}", F_XS, f"={ZN} > 0 ? '{AMBER}' : '{MUTED}'"),
        gap=3, fill=True, justify="center")
    return backdrop("rgba(0,0,0,0)", body, pad=(8, 12))


def _zone_card():
    mode = "state(config.mode)"
    body = col(
        row(T("=config.name ?? ''", F_LG, TEXT, "semibold", flex=1),
            chip(f"=(attr(config.presence, 'is_overridden') ? 'Set to ' : 'Mode ') + ({lookup(mode, {'auto': 'auto', 'occupied': 'in use', 'away': 'away', 'sleep': 'sleep'}, mode)})",
                 f"=attr(config.presence, 'is_overridden') ? '{AMBER_BG}' : '{TEAL_BG}'", f"=attr(config.presence, 'is_overridden') ? '{AMBER}' : '{TEAL}'",
                 visible="=config.mode != null")),
        T(f"={ZN} > 0 ? {ZN} + ' of ' + {ZTOT} + ' rooms in use' : 'Nobody here · ' + {ZTOT} + ({ZTOT} == 1 ? ' room' : ' rooms')", F_SM, f"={ZN} > 0 ? '{AMBER}' : '{MUTED}'", "semibold"),
        T(f"={ZN} > 0 ? {ZNAMES} : ''", F_SM, "#c4cbd0", visible=f"={ZN} > 0"),
        spacer(),
        row(T(f"={fmt_temp('state(config.temp)')}", F_XL, TEXT, "light"),
            col(T("=(num(state(config.hum)) != null ? round(num(state(config.hum))) + '% humidity' : '')", F_SM, MUTED),
                T("=config.hz != null ? 'Thermostat zone ' + config.hz + (state(config.hpre) != null ? ' · ' + state(config.hpre) : '') : 'No thermostat'", F_SM, MUTED), gap=1, flex=1),
            gap=12, align="end"),
        T("=attr(config.hvac, 'decision_summary') ?? ''", F_SM, TEAL, lines=2, visible="=config.hvac != null && attr(config.hvac, 'decision_summary') != null"),
        gap=4, fill=True)
    return backdrop("rgba(0,0,0,0)", body, pad=(14, 16))


ZONE = {"type": "stack", "children": [
    dict(_zone_header(), visible="=!config.detail", position={"left": 0, "top": 0, "right": 0, "bottom": 0}),
    dict(_zone_card(), visible="=config.detail == true", position={"left": 0, "top": 0, "right": 0, "bottom": 0}),
]}


# ------------------------------------------------------------------ now-hero (Home)
HOUSE_PHRASE = {"home_day": "Home for the day.", "home_evening": "Home for the evening.", "home_night": "Home for the night.",
                "sleep": "The house is asleep.", "waking": "The house is waking up.", "away": "Nobody is home.",
                "arriving": "Someone is arriving.", "guest": "Guest mode.", "vacation": "Vacation mode."}
HOUSE_LABEL = {"home_day": "Home · day", "home_evening": "Home · evening", "home_night": "Home · night", "sleep": "Asleep",
               "waking": "Waking", "away": "Away", "arriving": "Arriving", "guest": "Guest", "vacation": "Vacation"}
WX_WORDS = {"clear-night": "clear", "partlycloudy": "partly cloudy", "lightning-rainy": "storms", "snowy-rainy": "sleet",
            "windy-variant": "windy", "exceptional": "unusual"}


def _mode_btn(i):
    opt = f"config.modes[{i}]"
    cur = f"state(config.select) == {opt}.value"
    act = {"action": "perform-action", "perform_action": "select.select_option", "target": {"entity_id": "=config.select"},
           "data": {"option": f"={opt}.value"}}
    b = {"type": "box", "flex": 1, "padding": [10, 4], "radius": 12, "align": "center",
         "fill": f"={cur} ? '{TEAL}' : '{BOX}'",
         "child": T(f"={opt}.label", F_SM, f"={cur} ? '#121415' : '{TEXT}'", "semibold", align="center")}
    if i == 3:  # Away: a hold, with confirmation, as v9 (views.py:298-303)
        b["hold"] = dict(act, confirmation={"text": "Set the whole house to Away?"})
        b["tap"] = {"action": "none"}
    else:
        b["tap"] = act
    return b


def _hero():
    hs = "state(config.entity)"
    wx = "state(config.weather)"
    sunset = hm("attr(config.sun, 'next_setting')")
    date_line = (f"=date(now.iso, 'EEEE d MMMM') + ({wx} != null ? ' · ' + {lookup(wx, WX_WORDS, wx)} : '') + "
                 f"(attr(config.sun, 'next_setting') != null ? ' · sunset ' + {sunset} : '')")
    rl = "(attr(config.rooms, 'rooms') ?? [])"
    rooms = f"len({rl})"  # A7: count and names from the same list
    rooms_s = (f"({rooms} == 0 ? 'No rooms in use.' : ({rooms} == 1 ? {rl}[0] + ' is the only room in use.' : "
               f"({rooms} == 2 ? {rl}[0] + ' and ' + {rl}[1] + ' are in use.' : {rooms} + ' rooms in use.')))")
    res = "attr(config.entity, 'residents_home')"
    who = f"({res} == 0 ? ' The family is out.' : ({res} != null ? ' ' + {res} + ' resident' + ({res} == 1 ? '' : 's') + ' home.' : ''))"
    sentence = f"={lookup(hs, HOUSE_PHRASE, hs + ' + \".\"')} + {who} + ' ' + {rooms_s}"
    body = col(
        T("=date(now.iso, 'h:mm')", F_HUGE, TEXT, "light", line_height=1.0),
        T(date_line, F_SM, "#dfe3e6", lines=2),
        spacer(14),
        row(col(cap_label("INSIDE"), T("=" + fmt_temp("state(config.inside)"), F_XL, TEXT, "light"), gap=0, align="start"),
            col(cap_label("OUTSIDE"), T("=" + fmt_temp("attr(config.weather, 'temperature')"), F_XL, TEXT, "light"), gap=0, align="start"),
            gap=28, align="start"),
        spacer(),
        T(f"=upper({lookup(hs, HOUSE_LABEL, hs)}) + (attr(config.entity, 'state_since') != null ? ' · SINCE ' + upper(date(attr(config.entity, 'state_since'), 'h:mm a')) : '')",
          F_XS, AMBER, "bold", spacing=0.6),
        T(sentence, F_LG, TEXT, "light", lines=4, line_height=1.25),
        spacer(10),
        {"type": "box", "padding": 4, "radius": 15, "fill": "rgba(14,15,16,.7)",
         "child": row(*[_mode_btn(i) for i in range(4)], gap=4)},
        gap=6, fill=True)
    return backdrop("rgba(0,0,0,0)", body, pad=(18, 18))


NOW_HERO = _hero()


# ------------------------------------------------------------------ quick actions row
def _qa(i):
    a = f"config.actions[{i}]"
    return {"type": "box", "flex": 1, "padding": [6, 2], "radius": 12, "fill": BOX, "visible": f"={a} != null",
            "tap": f"={a}.tap", "hold": f"={a}.hold",
            "child": col(icon(f"={a}.icon", 20, TEXT), T(f"={a}.label", F_XS, MUTED, "semibold", align="center"), gap=2, align="center")}


QA_ROW = backdrop("rgba(0,0,0,0)", row(*[_qa(i) for i in range(5)], gap=6, fill=True, align="stretch"), pad=(6, 6))


# ------------------------------------------------------------------ needs
def _need_row(visible, text, color):
    return {"type": "box", "visible": visible, "padding": [3, 0, 3, 0],
            "child": row({"type": "box", "width": 8, "height": 8, "radius": 4, "fill": color}, T(text, F_SM, TEXT, "semibold", flex=1), gap=8)}


NM_ON = "state(config.nm) != null && !contains(['idle', 'clear', 'none', 'ok', 'unknown', 'unavailable'], state(config.nm))"
# silent = configured but null/unknown/unavailable/None, as v9 !ok() (js.py:68,134)
LOCKS_SILENT = " + ".join(f"(config.locks[{i}] != null && (state(config.locks[{i}].entity) == null || contains(['unknown', 'unavailable', 'None'], state(config.locks[{i}].entity))) ? 1 : 0)" for i in range(3))
OFFLINE = "(num(state(config.offline)) ?? 0)"
GEN_ON = "state(config.gen) != null && !contains(['off', 'standby', 'ready', 'unknown', 'unavailable'], state(config.gen))"
ANOM_ON = "state(config.anom) != null && !contains(['normal', 'nominal', 'ok', 'unknown', 'unavailable'], state(config.anom))"
NEEDS_N = f"(({NM_ON}) ? 1 : 0) + (({LOCKS_SILENT}) > 0 ? 1 : 0) + ({OFFLINE} > 0 ? 1 : 0) + (({GEN_ON}) ? 1 : 0) + (({ANOM_ON}) ? 1 : 0)"
NEEDS = backdrop(f"=({NEEDS_N}) > 0 ? 'rgba(90,61,34,.35)' : 'rgba(0,0,0,0)'", col(
    {"type": "box", "padding": [0, 0, 6, 0], "child": cap_label(f"=({NEEDS_N}) > 0 ? 'NEEDS YOU · ' + ({NEEDS_N}) : 'ALL CLEAR'", f"=({NEEDS_N}) > 0 ? '{ORANGE}' : '{GREEN}'")},
    T("Nothing needs you", F_SM, GREEN, visible=f"=({NEEDS_N}) == 0"),
    _need_row(f"={NM_ON}", "='Alert ' + state(config.nm)", RED),
    _need_row(f"=({LOCKS_SILENT}) > 0", f"=({LOCKS_SILENT}) + ' lock' + (({LOCKS_SILENT}) > 1 ? 's' : '') + ' not reporting'", ORANGE),
    _need_row(f"={OFFLINE} > 0", f"={OFFLINE} + ' devices offline'", ORANGE),
    _need_row(f"={GEN_ON}", "='Generator ' + state(config.gen)", ORANGE),
    _need_row(f"={ANOM_ON}", "='HVAC anomaly · ' + state(config.anom)", ORANGE),
    gap=0, fill=True), pad=(12, 14))


# ------------------------------------------------------------------ next
def _next_row(visible, ic, when, what):
    return row(icon(ic, 16, TEAL), T(when, F_SM, TEAL, "bold"), T(what, F_SM, TEXT, "semibold", flex=1), gap=8, visible=visible)


CW = "attr(config.strategy, 'charge_window_opens_at')"
NEXT_TOU = "attr(config.tou, 'next_period')"
TOU_WORDS = {"off_peak": "Off-peak", "mid_peak": "Mid-peak", "peak": "Peak", "super_off_peak": "Super off-peak"}
ZDS = "(attr(config.zones[0].entity, 'decision_summary') ?? attr(config.zones[1].entity, 'decision_summary') ?? attr(config.zones[2].entity, 'decision_summary'))"
NEXT = backdrop("rgba(0,0,0,0)", col(
    cap_label("NEXT UP · WHAT URA WILL DO"),
    spacer(2),
    _next_row(f"={CW} != null && (minutes_until({CW}) ?? -1) > 0", "mdi:battery-charging", f"={hm(CW)}", "Battery charges"),
    _next_row(f"={NEXT_TOU} != null", "mdi:flash", f"='in ' + attr(config.tou, 'hours_until_transition') + ' h'",
              f"={lookup(NEXT_TOU, TOU_WORDS, NEXT_TOU)} + ' starts'"),
    row(icon("mdi:thermostat", 16, TEAL), T(f"={ZDS}", F_SM, TEXT, "semibold", lines=3, flex=1), gap=8, align="start", visible=f"={ZDS} != null"),
    gap=6, fill=True), pad=(12, 14))


# ------------------------------------------------------------------ kpi (generic two-line stat)
def _val(ent, attr_, digits, unit, labels):
    raw = f"(config.{attr_} != null && config.{attr_} != '' ? attr(config.{ent}, config.{attr_}) : state(config.{ent}))"
    num = f"num({raw})"
    return (f"({num} != null ? fixed({num} * (config.{ent}_scale ?? 1), config.{digits} ?? 0) + (config.{unit} ?? '') : "
            f"(config.{labels} != null && config.{labels}[{raw}] != null ? config.{labels}[{raw}] : ({raw} ?? '—')))")


KPI = backdrop("rgba(0,0,0,0)", col(
    row({"type": "box", "width": 30, "height": 30, "radius": 9, "fill": BOX, "align": "center",
         "child": icon("=config.icon ?? 'mdi:information-outline'", 17, "=config.accent ?? '" + TEAL + "'")},
        T("=config.title", F_SM, TEXT, "semibold", flex=1), gap=8),
    spacer(),
    T("=(config.prefix ?? '') + " + _val("entity", "attribute", "digits", "unit", "labels"), F_XL, TEXT, "light", line_height=1.05),
    T("=(config.sub_prefix ?? '') + " + _val("sub_entity", "sub_attribute", "sub_digits", "sub_unit", "sub_labels"), F_XS, MUTED,
      visible="=config.sub_entity != null"),
    gap=3, fill=True), pad=(12, 14))


# ------------------------------------------------------------------ ev
# Why the chargers are paused: URA's per-charger reason (pause_reason_human on the EV status sensor), A and B merged
# when they match, plus the L1 smart plugs when battery-drain protection holds them.
_PRA = "attr(config.status, 'pause_reason_human').garage_a"
_PRB = "attr(config.status, 'pause_reason_human').garage_b"
EV_WHY = (f"(({_PRA} != null && {_PRA} == {_PRB}) ? 'Garage A + B ' + {_PRA} : "
          f"(({_PRA} != null ? 'Garage A ' + {_PRA} : '') + ({_PRB} != null ? ({_PRA} != null ? ' · ' : '') + 'Garage B ' + {_PRB} : ''))) + "
          f"(len(attr(config.status, 'paused_by_battery_drain') ?? []) > 0 ? ' · L1 battery drain protection' : '')")
EV = backdrop("rgba(0,0,0,0)", col(
    row(icon("mdi:car-electric", 18, TEAL), T("=config.name ?? 'Car'", F_SM, TEXT, "semibold", flex=1),
        chip("=state(config.status) == 'charging' ? 'Charging' : (state(config.status) == 'paused' ? 'Paused' : 'Not charging')",
             f"=state(config.status) == 'charging' ? '{TEAL_BG}' : (state(config.status) == 'paused' ? '{ORANGE_BG}' : '{CHIP}')",
             f"=state(config.status) == 'charging' ? '{TEAL}' : (state(config.status) == 'paused' ? '{ORANGE}' : '#c4cbd0')", visible="=config.status != null"), gap=8),
    T("='Why paused: ' + " + EV_WHY, F_XS, ORANGE, visible="=config.status != null && state(config.status) == 'paused'"),
    spacer(),
    row(T("=(num(state(config.range)) != null ? round(num(state(config.range))) : '—') + ' mi'", F_XL, TEXT, "light"),
        T("='Charge ' + (num(state(config.charge)) != null ? round(num(state(config.charge))) + '%' : '—') + ' · fuel ' + (num(state(config.fuel)) != null ? round(num(state(config.fuel))) + '%' : '—')",
          F_SM, MUTED, flex=1, align="end"), gap=10, align="end"),
    gap=4, fill=True), pad=(12, 14))


# ------------------------------------------------------------------ energy flow
def _kw(expr):
    return f"(num({expr}) != null ? fixed(abs(num({expr})), 1) + ' kW' : '—')"


HOUSE_KW = "((num(state(config.l1)) ?? 0) + (num(state(config.l2)) ?? 0)) / 1000"


def _node(ic, color, label, value, sub, visible=None):
    b = {"type": "box", "flex": 1, "padding": [10, 12], "radius": 14, "fill": BOX,
         "child": col(row(icon(ic, 18, color), T(label, F_SM, MUTED, "semibold", flex=1), gap=6),
                      T(value, F_XL, TEXT, "light"), T(sub, F_XS, MUTED, lines=1), gap=3)}
    if visible:
        b["visible"] = visible
    return b


NET = "num(state(config.net))"
# Where solar is going now (operator 2026-12-16, same live logic as the v9 flow arrows): house always while producing,
# plus battery while it charges and grid while exporting.
SOLAR_TO = ("=(num(state(config.pv)) ?? 0) > 0.05 ? 'To house' + ((num(state(config.battery)) ?? 0) < -0.05 ? ' + battery' : '')"
            " + ((" + NET + " ?? 0) < -0.05 ? ' + grid' : '') : 'Not producing'")
ENERGY_FLOW = backdrop("rgba(0,0,0,0)", col(
    row(cap_label("POWER NOW"), spacer(), T(f"=state(config.grid) == 'off' ? 'Off grid' : 'On grid'", F_XS, f"=state(config.grid) == 'off' ? '{ORANGE}' : '{MUTED}'", "semibold")),
    row(_node("mdi:solar-power-variant", AMBER, "Solar", f"={_kw('state(config.pv)')}", SOLAR_TO),
        _node("mdi:home-lightning-bolt", TEXT, "House", f"=fixed({HOUSE_KW}, 1) + ' kW'", "='Using now'"), gap=8),
    row(_node("mdi:home-battery", GREEN, "Battery", "=(num(state(config.soc)) != null ? round(num(state(config.soc))) + '%' : '—')",
              f"=(num(state(config.battery)) ?? 0) > 0.05 ? 'Giving ' + {_kw('state(config.battery)')} : ((num(state(config.battery)) ?? 0) < -0.05 ? 'Charging ' + {_kw('state(config.battery)')} : 'Idle')"),
        _node("mdi:transmission-tower", "#c4cbd0", "Grid", f"={_kw('state(config.net)')}",
              f"=({NET} ?? 0) > 0.05 ? 'Buying' : (({NET} ?? 0) < -0.05 ? 'Selling' : 'Balanced')"), gap=8),
    gap=8, fill=True), pad=(12, 14))


# ------------------------------------------------------------------ energy today
# Native twin of the v9 "Energy today" strip (operator 2026-12-16). The v9 strip gets "battery out" from a recorder
# query; native expressions cannot query the recorder, so battery out and house used show only when a daily
# battery-discharge sensor is configured (config.bout).
def _kwh(expr):
    return f"(({expr}) != null ? fixed({expr}, 1) + ' kWh' : '—')"


_GIN = "num(attr(config.imp, 'import_kwh'))"
_GOUT = "num(state(config.exp))"
_NETT = f"(({_GIN}) != null && ({_GOUT}) != null ? ({_GIN}) - ({_GOUT}) : null)"
_BIN = "((num(state(config.bcg)) != null || num(state(config.bcs)) != null) ? (num(state(config.bcg)) ?? 0) + (num(state(config.bcs)) ?? 0) : null)"
_BOUT = "(config.bout != null ? num(state(config.bout)) : null)"
_USED = f"(({_NETT}) != null && num(state(config.solt)) != null && ({_BIN}) != null && ({_BOUT}) != null ? ({_NETT}) + num(state(config.solt)) + ({_BOUT}) - ({_BIN}) : null)"


def _cell(label, value, color=TEXT, visible=None):
    c = col(T(label, F_XS, MUTED), T(value, F_LG, color, "semibold"), gap=1, flex=1)
    if visible:
        c["visible"] = visible
    return c


ENERGY_TODAY = backdrop("rgba(0,0,0,0)", col(
    row(cap_label("ENERGY TODAY"), spacer(),
        T("='This cycle: ' + " + _kwh("num(attr(config.cyc, 'import_kwh_cycle'))") + " + ' in · ' + "
          + _kwh("num(attr(config.cyc, 'export_kwh_cycle'))") + " + ' out'", F_XS, MUTED)),
    row(_cell("Grid in", f"={_kwh(_GIN)}"), _cell("Grid out", f"={_kwh(_GOUT)}", GREEN),
        _cell(f"=({_NETT} ?? 0) < 0 ? 'Net export' : 'Net import'", f"=({_NETT}) != null ? fixed(abs({_NETT}), 1) + ' kWh' : '—'"), gap=10),
    row(_cell("Solar", f"={_kwh('num(state(config.solt))')}", AMBER), _cell("Battery in", f"={_kwh(_BIN)}"),
        col(_cell("Battery out", f"={_kwh(_BOUT)}", visible="=config.bout != null"), flex=1), gap=10),
    row(_cell("House used", f"={_kwh(_USED)}"), col(flex=1), col(flex=1), gap=10, visible="=config.bout != null"),
    gap=8, fill=True), pad=(12, 14))


# ------------------------------------------------------------------ hvac zone
PRESET_WORDS = {"home": "Home", "away": "Away", "sleep": "Sleep", "eco": "Eco", "none": "No preset"}
HVAC_ZONE = backdrop("rgba(0,0,0,0)", col(
    row(T("=config.name ?? ''", F_MD, TEXT, "semibold", flex=1),
        chip(f"={lookup('state(config.preset)', PRESET_WORDS, 'state(config.preset)')}",
             f"=state(config.preset) == 'home' ? '{AMBER_BG}' : '{CHIP}'", f"=state(config.preset) == 'home' ? '{AMBER}' : '#c4cbd0'")),
    row(T("=" + fmt_temp("attr(config.entity, 'current_temperature')"), F_HUGE, TEXT, "light", line_height=1.0),
        col(T("=attr(config.entity, 'target_temp_low') != null ? 'Holds ' + round(attr(config.entity, 'target_temp_low')) + '–' + round(attr(config.entity, 'target_temp_high')) + '°' : ''", F_SM, TEXT, "semibold"),
            T("=(attr(config.entity, 'hvac_action') ?? 'idle') == 'idle' ? 'Idle' : (attr(config.entity, 'hvac_action') == 'heating' ? 'Heating' : (attr(config.entity, 'hvac_action') == 'cooling' ? 'Cooling' : attr(config.entity, 'hvac_action')))",
              F_SM, "=(attr(config.entity, 'hvac_action') ?? 'idle') == 'idle' ? '" + MUTED + "' : '" + ORANGE + "'"), gap=1, flex=1),
        gap=12, align="center"),
    spacer(),
    T("=attr(config.entity, 'decision_summary') ?? (attr(config.entity, 'any_room_occupied') ? 'Rooms in use in this zone.' : 'No rooms in use in this zone.')", F_SM, TEAL, lines=3),
    gap=6, fill=True), pad=(14, 16))


# ------------------------------------------------------------------ security
def _sec_line(list_key, i, safe_state):
    it = f"config.{list_key}[{i}]"
    st = f"state({it}.entity)"
    silent = f"({st} == null || contains(['unknown', 'unavailable', 'None'], {st}))"
    safe = f"{st} == '{safe_state}'"
    return row(T(f"={it}.name ?? 'Unnamed'", F_SM, TEXT, flex=1),
               T(f"={silent} ? 'not reporting' : {st}", F_SM, f"={safe} ? '{GREEN}' : '{ORANGE}'", "semibold"), gap=8, visible=f"={it} != null")


PATIO_OPEN = " + ".join(f"(config.patio[{i}] != null && contains(['open', 'opening'], state(config.patio[{i}].entity)) ? 1 : 0)" for i in range(5))
OPEN_N = "(num(state(config.open)) ?? 0)"
OPEN_L = "(attr(config.open, 'entries') ?? [])"
SECURITY = backdrop("rgba(0,0,0,0)", col(
    row(icon("mdi:shield-home", 20, f"={OPEN_N} > 0 ? '{ORANGE}' : '{GREEN}'"), T("Security", F_MD, TEXT, "semibold", flex=1),
        chip("=upper(state(config.entity) ?? '—')", CHIP, "#c4cbd0")),
    T(f"={OPEN_N} > 0 ? {OPEN_N} + ' open' : 'Nothing open'", F_XL, f"={OPEN_N} > 0 ? '{ORANGE}' : '{TEXT}'", "light"),
    T(f"={OPEN_N} > 0 ? ({OPEN_L}[0].name ?? {OPEN_L}[0]) + ({OPEN_N} > 1 ? ' +' + ({OPEN_N} - 1) : '') : ''", F_SM, ORANGE, visible=f"={OPEN_N} > 0"),
    spacer(4),
    cap_label("LOCKS"),
    *[_sec_line("locks", i, "locked") for i in range(3)],
    spacer(4),
    cap_label("GARAGES"),
    *[_sec_line("garages", i, "closed") for i in range(2)],
    row(T("Patio covers", F_SM, TEXT, flex=1), T(f"=({PATIO_OPEN}) > 0 ? ({PATIO_OPEN}) + ' open' : 'all closed'", F_SM, f"=({PATIO_OPEN}) > 0 ? '{ORANGE}' : '{GREEN}'", "semibold"), gap=8),
    gap=4, fill=True), pad=(14, 16))


# ------------------------------------------------------------------ ha-exit (dock): to the same page in v9
def ha_exit(native_to_v9, base):
    url = "'" + base + "/ura-v9/home'"
    for nat, v9 in reversed(list(native_to_v9.items())):
        url = f"(view.path == '{nat}' ? '{base}/ura-v9/{v9}' : {url})"
    return {"type": "box", "shell": False, "padding": [8, 4], "align": "center",
            "tap": {"action": "url", "url_path": "=" + url},
            "child": col(icon("mdi:open-in-app", 22, MUTED), T("Full", F_XS, MUTED, "semibold", align="center"), gap=2, align="center")}


# ------------------------------------------------------------------ manifest
def E(key, name, domains=None):
    s = {"key": key, "type": "entity", "name": name}
    if domains:
        s["domains"] = domains
    return s


def TX(key, name):
    return {"key": key, "type": "text", "name": name}


def SW(key, name, default=False):
    return {"key": key, "type": "switch", "name": name, "default": default}


def card_specs(native_to_v9, ha_base):
    """[(key, manifest entry, template)]. Order = Add card order."""
    return [
        ("room", dict(name="URA room", icon="mdi:door", group="information", size={"columns": 6, "rows": 2},
                      description="Occupancy with its countdown, temperature, lights and URA state. Detail mode for the room popup.",
                      settings=[E("entity", "Occupied sensor", ["binary_sensor"]), TX("name", "Name"), E("temp", "Temperature", ["sensor"]),
                                E("hum", "Humidity", ["sensor"]), E("timeout_override", "Timeout knob", ["number"]),
                                {"key": "timeout", "type": "number", "name": "Timeout (s)", "min": 30, "max": 7200, "step": 30, "default": 300},
                                E("auto", "Automation switch", ["switch"]), E("offline", "Offline count", ["sensor"]), E("egress", "Egress window", ["binary_sensor"]),
                                {"key": "lights", "type": "entities", "name": "Lights"}, E("motion", "Motion", ["binary_sensor"]),
                                E("presence", "Presence", ["binary_sensor"]), E("cam", "Camera", ["binary_sensor"]), E("next", "Next occupancy", ["sensor"]),
                                E("tmin", "Comfort min", ["sensor"]), E("tmax", "Comfort max", ["sensor"]), SW("detail", "Detail (popup) layout")]), ROOM),
        ("zone", dict(name="URA zone", icon="mdi:home-group", group="information", size={"columns": 12, "rows": 1},
                      description="A house zone: rooms in use, names, temperature. Detail mode adds mode and climate.",
                      settings=[E("entity", "Rooms occupied sensor", ["sensor"]), TX("name", "Name"), E("temp", "Average temperature", ["sensor"]),
                                E("hum", "Average humidity", ["sensor"]), E("mode", "Presence mode", ["select"]), E("presence", "Presence status", ["sensor"]),
                                E("hvac", "HVAC zone status", ["sensor"]), SW("detail", "Detail layout")]), ZONE),
        ("now-hero", dict(name="URA now", icon="mdi:home-heart", group="information", size={"columns": 12, "rows": 7},
                          description="Clock, house state in a sentence and the house mode buttons.",
                          settings=[E("entity", "House state", ["sensor"]), E("select", "House mode select", ["select"]), E("rooms", "Rooms occupied", ["sensor"]),
                                    E("inside", "Inside temperature", ["sensor"]), E("weather", "Weather", ["weather"]), E("sun", "Sun", ["sun"])]), NOW_HERO),
        ("qa-row", dict(name="URA quick actions", icon="mdi:gesture-tap-button", group="controls", size={"columns": 12, "rows": 1},
                        description="Up to five quick actions with icons and labels.", settings=[]), QA_ROW),
        ("needs", dict(name="URA needs you", icon="mdi:alert-circle-outline", group="information", size={"columns": 12, "rows": 3},
                       description="Alerts, silent locks, offline devices, generator and HVAC anomalies.",
                       settings=[E("nm", "Alert state", ["sensor"]), E("offline", "Devices offline", ["sensor"]), E("gen", "Generator", ["sensor"]),
                                 E("anom", "HVAC anomaly", ["sensor"]), {"key": "locks", "type": "entities", "name": "Locks"}]), NEEDS),
        ("next", dict(name="URA next up", icon="mdi:clock-fast", group="information", size={"columns": 12, "rows": 2},
                      description="Battery charge window, next rate period and the HVAC decision.",
                      settings=[E("strategy", "Battery strategy", ["sensor"]), E("tou", "TOU period", ["sensor"]),
                                {"key": "zones", "type": "entities", "name": "HVAC zone status"}]), NEXT),
        ("kpi", dict(name="URA stat", icon="mdi:numeric", group="information", size={"columns": 6, "rows": 2},
                     description="One value with a title, an icon and a second line.",
                     settings=[TX("title", "Title"), {"key": "icon", "type": "icon", "name": "Icon"}, E("entity", "Entity"), TX("attribute", "Attribute"),
                               TX("unit", "Unit"), {"key": "digits", "type": "number", "name": "Digits", "min": 0, "max": 3, "step": 1, "default": 0},
                               E("sub_entity", "Second line entity"), TX("sub_attribute", "Second line attribute"), TX("sub_prefix", "Second line prefix"),
                               TX("sub_unit", "Second line unit"), {"key": "accent", "type": "color", "name": "Accent"}]), KPI),
        ("ev", dict(name="URA car", icon="mdi:car-electric", group="information", size={"columns": 12, "rows": 2},
                    description="Range, charge and fuel of a plug-in car, and URA's EV charging state.",
                    settings=[TX("name", "Name"), E("range", "Range", ["sensor"]), E("charge", "Charge level", ["sensor"]), E("fuel", "Fuel level", ["sensor"]),
                              E("status", "EV charging status", ["sensor"])]), EV),
        ("energy-flow", dict(name="URA power now", icon="mdi:transmission-tower", group="information", size={"columns": 12, "rows": 4},
                             description="Solar, house, battery and grid power now.",
                             settings=[E("pv", "Solar power", ["sensor"]), E("l1", "House leg 1 (W)", ["sensor"]), E("l2", "House leg 2 (W)", ["sensor"]),
                                       E("soc", "Battery level", ["sensor"]), E("battery", "Battery discharge (kW)", ["sensor"]), E("net", "Net grid (kW)", ["sensor"]),
                                       E("grid", "Grid status", ["binary_sensor"])]), ENERGY_FLOW),
        ("energy-today", dict(name="URA energy today", icon="mdi:counter", group="information", size={"columns": 12, "rows": 3},
                              description="Grid in and out, net, solar and battery energy for today, plus this billing cycle.",
                              settings=[E("imp", "Grid today", ["sensor"]), E("exp", "Export today", ["sensor"]),
                                        E("cyc", "Cost this cycle", ["sensor"]), E("solt", "Solar today", ["sensor"]),
                                        E("bcg", "Battery charged from grid today", ["sensor"]), E("bcs", "Battery charged from sun today", ["sensor"]),
                                        E("bout", "Battery discharged today", ["sensor"])]), ENERGY_TODAY),
        ("hvac-zone", dict(name="URA HVAC zone", icon="mdi:thermostat", group="information", size={"columns": 12, "rows": 3},
                           description="A thermostat zone: temperature, setpoints, preset and URA's decision.",
                           settings=[E("entity", "Zone status", ["sensor"]), E("preset", "Zone preset", ["sensor"]), TX("name", "Name")]), HVAC_ZONE),
        ("security", dict(name="URA security", icon="mdi:shield-home", group="information", size={"columns": 12, "rows": 6},
                          description="Armed state, open entries, locks, garages and patio covers.",
                          settings=[E("entity", "Armed state", ["sensor"]), E("open", "Open entries", ["sensor"]), {"key": "locks", "type": "entities", "name": "Locks"},
                                    {"key": "garages", "type": "entities", "name": "Garage doors"}, {"key": "patio", "type": "entities", "name": "Patio covers"}]), SECURITY),
        ("ha-exit", dict(name="URA full dashboard", icon="mdi:open-in-app", group="layout", size={"columns": 12, "rows": 1},
                         description="Opens the same page of the full URA dashboard.", settings=[]), ha_exit(native_to_v9, ha_base)),
    ]
