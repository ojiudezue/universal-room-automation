"""ura-v9 Rooms grid, All rooms, and one generated room page per URA room (plan D3.3)."""
from __future__ import annotations

import json
import re

import js
import zones as zmod
from resolve import DOOR_CLASSES
from views import tile, view, small_btn, TEAL, PHONE_TILE_CSS, back_bar, back_btn

PRIMARY_TYPES = {"bedroom", "common_area", "generic", "media_room", "utility"}
ZONE_ORDER = ["Back Hallway", "Master Suite", "Entertainment", "Upstairs", "Outside", None, ""]


# Dashboard-only extra controls per room (operator 2026-12-19), NOT URA room config: room name -> [(entity_id, label)].
# They show as light controls on the v9 room page and in the native room popup, never in the room's `lights`.
ROOM_EXTRAS = {
    "Master Bedroom": [("light.polyfan_508s_rgb_light", "Fan LEDs")],
}
ROOM_ROWS_MAX = 7   # "In this room" row cap on the v9 room page (Master Bedroom: 2 lights + Fan LEDs + 2 fans + blinds + URA)
COLOUR_MODES = {"hs", "xy", "rgb", "rgbw", "rgbww"}
DIM_MODES = {"brightness", "color_temp", "white"} | COLOUR_MODES


def light_kind(R, eid):
    """'colour' | 'dim' | 'onoff' from the light's own supported_color_modes (state attributes, never the id)."""
    if not eid or not eid.startswith("light."):
        return "onoff"
    modes = set(((R.state(eid) or {}).get("attributes", {}) or {}).get("supported_color_modes") or [])
    if modes & COLOUR_MODES:
        return "colour"
    return "dim" if modes & DIM_MODES else "onoff"


def slug(title):
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


def short(title):
    return re.sub(r"\s*\((Bedroom \d)\)", "", title).replace("Media", "Media Room") if title == "Media" else re.sub(r"\s*\(Bedroom \d\)", "", title)


def room_ents(R, r):
    eid, cfg = r["entry_id"], r["cfg"]
    def ext_list(key):
        return [R.ext(x, required=False) for x in (cfg.get(key) or []) if R.ext(x, required=False)]
    return dict(
        name=short(r["title"]), type=r["type"] or "", zone=r["zone"] or "",
        occ=R.room(eid, "occupied", True), tmo=R.room(eid, "timeout_remaining"), tov=R.room(eid, "timeout_override"),
        hocc=R.room(eid, "hvac_occupied"), tsm=R.room(eid, "time_since_motion"), who=R.room(eid, "identified_people"), t=R.room(eid, "temperature"), h=R.room(eid, "humidity"),
        off=R.room(eid, "unavailable_entities"), auto=R.room(eid, "automation"), egress=R.room(eid, "egress_window_open"),
        nxt=R.room(eid, "next_occupancy_time"), occ7=R.room(eid, "occupancy_percentage_7d"), today=R.room(eid, "time_occupied_today"),
        comfort=R.room(eid, "comfort_score"), trig=R.room(eid, "last_automation_trigger"),
        tmin=R.room(eid, "comfort_temp_min"), tmax=R.room(eid, "comfort_temp_max"), hmax=R.room(eid, "comfort_humidity_max"),
        hold_occ=R.room(eid, "override_occupied"), hold_vac=R.room(eid, "override_vacant"), manual=R.room(eid, "manual_mode"),
        motion=R.room(eid, "motion"), presence=R.room(eid, "presence"), cam=R.room(eid, "camera_person_detected"),
        lights=ext_list("lights") + ext_list("night_lights"), fans=ext_list("fans") + ext_list("humidity_fans"), covers=ext_list("covers"),
        msens=ext_list("motion_sensors"), psens=ext_list("presence_sensors"),
        media=R.ext(cfg.get("room_media_player"), required=False) if cfg.get("room_media_player") else None,
        follow=bool(cfg.get("music_following_enabled")), guest=bool(cfg.get("room_is_guest_room")),
        scanner=bool(cfg.get("scanner_areas")), climate=R.ext(cfg.get("climate_entity"), required=False) if cfg.get("climate_entity") else None,
        sleep=[cfg.get("sleep_start_hour"), cfg.get("sleep_end_hour")], timeout=cfg.get("occupancy_timeout"),
        heat=cfg.get("target_temp_heat"), cool=cfg.get("target_temp_cool"), hfan=cfg.get("humidity_fan_threshold"),
        fan_t=cfg.get("fan_temp_threshold"), adj=cfg.get("adjacent_rooms") or [], egress_cfg=bool(cfg.get("is_egress_window")),
        cover_type=cfg.get("cover_type") or "shade",
        slug=slug(short(r["title"])),
        # dashboard-only extra controls (ROOM_EXTRAS): kept OUT of `lights`, which feeds the room/zone light counts
        extras=[dict(entity=R.ext(x, required=False), label=lab) for x, lab in ROOM_EXTRAS.get(short(r["title"]), []) if R.ext(x, required=False)],
    )


ROOM_CARD = r"""
const occ=V(E.occ)==='on';const t=N(V(E.t));const h=N(V(E.h));const off=parseInt(V(E.off)||0)||0;
const au=E.auto?V(E.auto):null;const eg=E.egress?V(E.egress):null;
let nx='';if(!occ&&ok(V(E.nxt))){const d=new Date(V(E.nxt));if(d>new Date())nx=' · back ~'+T12(d).replace(':00','');}
const rem=occ?CD(E.occ,E.tmo):null;const tot=parseFloat(V(E.tov))||E.timeout||300;
const ot=rem?`<span style="display:inline-flex;align-items:center;gap:4px;margin-left:7px;font-size:.9em">${RING(rem,tot,12)}${MM(rem)}</span>`:'';
const lo=E.lights.filter(l=>V(l)==='on').length;const co=E.covers.filter(c=>V(c)==='open').length;const fo=E.fans.filter(f=>V(f)==='on').length;
const ms=E.media?V(E.media):null;
const icon=(n,on,txt='')=>`<span style="display:inline-flex;align-items:center;gap:3px;height:26px;padding:0 ${txt?'7px':'0'};min-width:26px;justify-content:center;border-radius:8px;background:${on?'#3a3222':'#16181a'};color:${on?'#eac578':'#6b737a'};font-size:12px;font-weight:600">${ic(n,14)}${txt}</span>`;
let st='';if(E.lights.length)st+=icon('bulb',lo>0,`${lo}/${E.lights.length}`);if(E.fans.length)st+=icon('fan',fo>0);
if(E.covers.length)st+=icon('blinds',co>0,co?`${co}/${E.covers.length}`:'');
if(E.media)st+=(ms===null||!ok(ms))?`<span style="display:inline-flex;align-items:center;justify-content:center;width:26px;height:26px;border-radius:8px;background:rgba(217,58,58,.18);color:#e5645a">${ic('music',14)}</span>`:icon('music',ms==='playing');
if(au!==null&&ok(au))st+=`<span style="display:inline-flex;align-items:center;height:26px;padding:0 8px;border-radius:8px;font-size:12px;font-weight:700;background:${au==='on'?'#1f3033':'rgba(200,116,12,.2)'};color:${au==='on'?'#5fc4cf':'#f0a35a'}">${au==='on'?'Auto':'Paused'}</span>`;
let al='';if(off)al+=`<span style="display:inline-flex;align-items:center;gap:3px;height:26px;padding:0 7px;border-radius:8px;background:rgba(217,58,58,.85);color:#fff;font-size:12px;font-weight:700">${ic('wifi_off',13)}${off}</span>`;if(eg==='on')al+=`<span style="display:inline-flex;align-items:center;gap:3px;height:26px;padding:0 7px;border-radius:8px;background:#c8740c;color:#fff;font-size:12px;font-weight:700">${ic('window',13)}open</span>`;
const pill=`<span style="display:inline-flex;height:24px;align-items:center;padding:0 9px;border-radius:8px;background:${occ?'rgba(234,197,120,.25)':'rgba(255,255,255,.07)'};color:${occ?'#eac578':'#c4cbd0'};font-size:13px;font-weight:600;white-space:nowrap">${t??'—'}° · ${h??'—'}%</span>`;
return CSS+`<div class="row" style="flex-wrap:wrap;row-gap:4px;align-items:flex-start"><span style="font-size:15px;font-weight:600;flex:1 1 auto;min-width:0;line-height:1.3">${E.name}</span>${pill}</div>
<div class="row" style="justify-content:flex-start;align-items:flex-start;gap:8px;margin-top:7px"><span style="width:12px;height:12px;margin-top:4px;border-radius:50%;flex-shrink:0;${occ?'background:#eac578':'border:2px solid #5b6166;box-sizing:border-box'}"></span><span class="sm ${occ?'gold':'dim'}" style="font-weight:600;display:inline-flex;align-items:center;flex-wrap:wrap">${occ?'In use'+ot:'Empty'+nx}</span></div>
<div class="grow"></div><div class="pw" style="display:flex;gap:5px;${E.wrap?'flex-wrap:wrap':'overflow:hidden'}">${al}${st}</div>`;
"""


def room_card(R, e, area=None, wrap=False):
    if wrap:
        e = dict(e, wrap=1)
    occ_css = [{"background": "[[[ return states['%s']&&states['%s'].state==='on' ? 'linear-gradient(165deg,#3a3122,#2a241a)' : 'linear-gradient(165deg,#272a2d 0%%,#1d1f21 100%%)' ]]]" % (e["occ"], e["occ"])},
               {"border": "[[[ return states['%s']&&states['%s'].state==='on' ? '1px solid #6a5630' : '1px solid rgba(255,255,255,.04)' ]]]" % (e["occ"], e["occ"])},
               {"padding": "10px 14px"}]
    c = tile(area or "auto", ROOM_CARD, E=e, tap={"action": "navigate", "navigation_path": f"/ura-v9/room-{e['slug']}"},
             hold={"action": "more-info", "entity": e["occ"]}, entity=e["occ"], css=occ_css, timer=ROOM_TILE_TIMER_S)
    # Rooms past the 16 grid cells sit in 0px auto rows; their content overflowed and layout-card's #root (overflow-y auto
    # whenever a layout height is set) showed a scrollbar. Clip the card host on the wall layout.
    c["extra_styles"] = PHONE_TILE_CSS + " @media (min-width: 1201px) { :host { height: 100%; overflow: hidden; } }"
    if area is None:
        c.pop("view_layout")
    return c


def rooms_views(R):
    owner = R.owner_id()
    allr = [r for r in R.rooms()]
    ents = {r["entry_id"]: room_ents(R, r) for r in allr}
    prim = [r for r in allr if (r["type"] in PRIMARY_TYPES) and (r["zone"] or "") != "Outside"]
    def occ7(r):
        s = R.state(ents[r["entry_id"]]["occ7"] or "")
        try:
            return float(s["state"]) if s else 0
        except ValueError:
            return 0
    prim = sorted(prim, key=occ7, reverse=True)
    top16 = prim[:16]
    all_e = [ents[r["entry_id"]] for r in allr]
    # In use first: every room is drawn twice with complementary visibility, so occupied rooms float to the top
    # (pure Lovelace, no helper entity). The grid shows 4 rows; anything past 16 visible cards is cut off.
    def vis_card(e, occ_state):
        c = room_card(R, e)
        c.pop("view_layout", None)
        # row gap 0 on this grid so the hidden overflow rows cost nothing; the card leaves its own 8px gap
        c["extra_styles"] = c["extra_styles"].replace(":host { height: 100%;", ":host { height: calc(100% - 8px);")
        return {"type": "conditional", "conditions": [{"condition": "state", "entity": e["occ"], "state": occ_state}], "card": c}
    cards = [vis_card(ents[r["entry_id"]], "on") for r in prim] + [vis_card(ents[r["entry_id"]], "off") for r in top16]
    attn_js = r"""const rooms=E.rooms;let n=0;for(const r of rooms){const off=parseInt(V(r[0])||0)||0;const au=r[1]?V(r[1]):'on';const mm=r[2]?V(r[2]):'off';if(off>0||au==='off'||mm==='on')n++;}"""
    pills = [("In use first", "/ura-v9/rooms", True)] + [(z, f"/ura-v9/rooms-z-{slug(z)}", False) for z in ZONE_ORDER if z and any((r["zone"] or "") == z for r in allr) and z != "Outside"]
    ZE = zmod.zones(R, [(r, ents[r["entry_id"]]) for r in allr], ZONE_ORDER)
    pills_html = "".join(f'<span class="btn{" t" if on else ""}" style="pointer-events:none">{t}</span>' for t, _, on in pills)
    hdr = tile("hdr", attn_js + r"""const now=new Date();return CSS+`<div class="row" style="align-items:flex-start"><div><div style="font-size:28px;font-weight:300">Rooms</div><div class="s" style="font-size:14px">${V(E.n)} of 47 in use · ${T12(now)}</div></div></div>`;""",
               E={"n": R.ura_entity("sensor.universal_room_automation_rooms_occupied"),
                  "rooms": [[e["off"], e["auto"], e["manual"]] for e in all_e]},
               css=[{"background": "none"}, {"border": "none"}, {"padding": "2px 4px"}, {"cursor": "default"}, {"height": "auto"}, {"min-height": "68px"}, {"overflow": "visible"}])
    def pill(label, path, on=False, js_label=None):
        b = small_btn(label, {"action": "navigate", "navigation_path": path}, h="52px", radius="12px", pressed_js="false", w="100%")
        st = b["styles"]["card"]
        b["styles"]["card"] = [x for x in st if "background" not in x and "color" not in x] + [{"background": "#1f3033" if on else "#16181a"}, {"color": "#5fc4cf" if on else "#eceff1"}]
        return b
    attn_btn = tile("x", attn_js + r"""return `<div style="height:52px;display:flex;align-items:center;font-weight:600;font-size:13px;white-space:nowrap;color:${n?'#f0a35a':'#eceff1'}">Needs attention · ${n}</div>`;""",
                    E={"rooms": [[e["off"], e["auto"], e["manual"]] for e in all_e]}, tap={"action": "navigate", "navigation_path": "/ura-v9/rooms-attn"},
                    css=[{"height": "52px"}, {"min-height": "0"}, {"padding": "0 12px"}, {"border-radius": "12px"}, {"background": "#16181a"}, {"border": "none"}, {"justify-content": "center"}])
    attn_btn.pop("view_layout", None)
    pill_row = {"type": "custom:layout-card", "layout_type": "custom:grid-layout", "view_layout": {"grid-area": "pills"},
                "layout": {"grid-template-columns": " ".join(["auto"] * (len(pills) + 1)), "grid-gap": "8px", "justify-content": "end", "align-content": "start", "margin": "0",
                           "mediaquery": {"(max-width: 700px)": {"grid-template-columns": "repeat(2, minmax(0, 1fr))", "justify-content": "stretch"},
                                          "(min-width: 701px) and (max-width: 1200px)": {"grid-template-columns": "repeat(3, minmax(0, 1fr))", "justify-content": "stretch"}}},
                "cards": [pill(t, p, on) if on else zmod.zone_pill(ZE[t]) for t, p, on in pills] + [attn_btn], "v9_keep_cols": True}
    grid = {"type": "custom:layout-card", "layout_type": "custom:grid-layout",
            "layout": {"grid-template-columns": "repeat(4, 1fr)", "grid-template-rows": "repeat(4, minmax(0, 1fr))", "grid-auto-rows": "0", "grid-column-gap": "8px", "grid-row-gap": "0",
                       "height": "100%", "margin": "0", "padding": "0",
                       # phone/tablet: rows size to the cards, no inner scroll, every visible card shown
                       "mediaquery": {"(max-width: 700px)": {"grid-template-columns": "repeat(2, minmax(0, 1fr))", "grid-template-rows": "none", "grid-auto-rows": "auto", "grid-row-gap": "8px", "height": "auto"},
                                      "(min-width: 701px) and (max-width: 1200px)": {"grid-template-columns": "repeat(3, minmax(0, 1fr))", "grid-template-rows": "none", "grid-auto-rows": "auto", "grid-row-gap": "8px", "height": "auto"}}},
            "v9_keep_cols": True,
            "cards": cards, "view_layout": {"grid-area": "grid"}}
    legend = tile("x", r"""return CSS+`<div class="xs dim" style="padding-top:6px">● in use · ○ empty (URA’s call) · red = devices offline · orange = window open · lights on/total · fan · blinds · music · Paused = URA off</div>`;""",
                  css=[{"background": "none"}, {"border": "none"}, {"padding": "0 4px"}, {"cursor": "default"}, {"height": "auto"}, {"min-height": "0"}])
    legend.pop("view_layout", None)
    allbtn = small_btn("All 47 rooms ↓", {"action": "navigate", "navigation_path": "/ura-v9/rooms-all"}, h="44px", radius="12px")
    foot = {"type": "custom:layout-card", "layout_type": "custom:grid-layout", "view_layout": {"grid-area": "foot"},
            "layout": {"grid-template-columns": "1fr auto", "grid-gap": "12px", "margin": "0", "align-items": "center"}, "cards": [legend, allbtn]}
    v_rooms = view("rooms", "Rooms", ["hdr pills", "grid grid", "foot foot"], "1fr auto", "auto minmax(0, 1fr) auto", [hdr, pill_row, grid, foot], owner)

    # zone + needs-attention subviews
    def sub_grid(title, sub, cards_):
        for c in cards_:
            c.pop("view_layout", None)
        head = tile("auto", "return CSS+`<div class=\"row\"><div><div style=\"font-size:28px;font-weight:300\">" + title + "</div><div class=\"s\" style=\"font-size:14px\">" + sub + "</div></div></div>`;",
                    css=[{"background": "none"}, {"border": "none"}, {"padding": "2px 4px"}, {"height": "auto"}, {"min-height": "70px"}])
        head.pop("view_layout", None)
        g = {"type": "custom:layout-card", "layout_type": "custom:grid-layout",
             "layout": {"grid-template-columns": "repeat(4, 1fr)", "grid-auto-rows": "minmax(150px, auto)", "grid-gap": "9px", "margin": "0"}, "cards": cards_}
        return [back_bar("Rooms", "/ura-v9/rooms", head), g]
    subs = []
    for t, p, on in pills[1:]:
        subs.append(zmod.zone_page(R, ZE[t], owner))
    attn_cards = []
    for e in all_e:
        c = room_card(R, e, wrap=True)
        c.pop("view_layout", None)
        conds = [{"condition": "numeric_state", "entity": e["off"], "above": 0}]
        if e.get("auto"):
            conds.append({"condition": "state", "entity": e["auto"], "state": "off"})
        if e.get("manual"):
            conds.append({"condition": "state", "entity": e["manual"], "state": "on"})
        attn_cards.append({"type": "conditional", "conditions": [{"condition": "or", "conditions": conds}], "card": c})
    subs.append({"title": "Needs attention", "path": "rooms-attn", "subview": True, "back_path": "/ura-v9/rooms", "type": "panel",
                 "background": view("x", "x", ["a"], "1fr", "1fr", [], owner)["background"],
                 "cards": [{"type": "vertical-stack", "cards": sub_grid("Needs attention", "Devices offline, automation paused or manual mode", attn_cards), "card_mod": {"style": "#root { gap: 8px; padding: 16px; }"}}]})

    # all rooms (scroll)
    zones = {}
    for r in allr:
        zones.setdefault(r["zone"] or "Unzoned", []).append(r)
    cards = [tile("auto", "return CSS+`<div style=\"font-size:28px;font-weight:300\">All 47 rooms</div><div class=\"s\" style=\"font-size:14px\">Scrolls down by zone · tap a room for its page</div>`;",
                  css=[{"background": "none"}, {"border": "none"}, {"padding": "2px 4px"}, {"height": "auto"}, {"min-height": "70px"}])]
    for z in sorted(zones, key=lambda z: ZONE_ORDER.index(z) if z in ZONE_ORDER else 9):
        cards.append(tile("auto", f"return CSS+`<div class=\"cap\">{z} · {len(zones[z])} rooms</div>`;", css=[{"background": "none"}, {"border": "none"}, {"padding": "8px 4px 0"}, {"height": "34px"}]))
        g = {"type": "custom:layout-card", "layout_type": "custom:grid-layout",
             "layout": {"grid-template-columns": "repeat(5, 1fr)", "grid-auto-rows": "minmax(150px, auto)", "grid-gap": "8px", "margin": "0"},
             "cards": [room_card(R, ents[r["entry_id"]], wrap=True) for r in zones[z]]}
        cards.append(g)
    for c in cards:
        c.pop("view_layout", None)
    allv = {"title": "All rooms", "path": "rooms-all", "subview": True, "back_path": "/ura-v9/rooms", "type": "panel", "background": view("x", "x", ["a"], "1fr", "1fr", [], owner)["background"],
            "cards": [{"type": "vertical-stack", "cards": [back_bar("Rooms", "/ura-v9/rooms")] + cards, "card_mod": {"style": "#root { gap: 6px; padding: 16px; }"}}]}

    pages = [room_page(R, ents[r["entry_id"]], owner) for r in allr]
    return [v_rooms, allv] + subs + pages


# ------------------------------------------------------------------ room page
ROOM_HERO = r"""
const occ=V(E.occ)==='on';const t=N(V(E.t));const h=N(V(E.h));const off=parseInt(V(E.off)||0)||0;
let since='';if(occ){const lc=S(E.occ).last_changed;since=' since '+T12(lc);}const cd='';
const eg=E.egress?V(E.egress):null;
const chips=[chip('door',cap(E.type)), E.guest?chip('user','Guest room','gold'):'', (eg==='on'||eg==='off')?chip('window',eg==='on'?'Egress open':'Egress shut',eg==='on'?'warn':'n'):'',
 E.zone?chip('thermo',E.zone+' zone'):'', chip('door','Next to: '+(E.adj.length?E.adj.length+' rooms':'none set')), off?chip('wifi_off',off+' offline','alert'):chip('check','0 offline')].join('');
const act=[E.motion&&V(E.motion)==='on'?'motion':'',E.presence&&V(E.presence)==='on'?'presence':'',E.cam&&V(E.cam)==='on'?'camera':''].filter(Boolean);
const why=occ?(act.length?`${act.join(', ')} ${act.length>1?'agree':'sees'} someone here.`:'Held: no live signal, empties after the timeout.'):'Nobody here now.';
return CSS+`<div style="position:absolute;inset:0;background:linear-gradient(180deg,#22262c 0%,#16191c 100%)"></div>
<div style="position:relative;z-index:1;display:flex;flex-direction:column;height:100%;padding:24px;box-sizing:border-box">
<div style="height:52px"></div><div style="font-size:30px;font-weight:300;margin-top:12px">${E.name}</div>
<div class="sm ${occ?'gold':'dim'}" style="margin-top:4px">${occ?'In use'+since+cd:'Empty'} · ${t??'—'}° · ${h??'—'}%</div>
<div style="display:flex;flex-wrap:wrap;gap:5px;margin-top:10px">${chips}</div><div class="grow"></div>
<div class="why" style="font-size:15px;margin-bottom:84px">${why}</div></div>`;
"""

ROOM_SENSORS = r"""
const occ=V(E.occ)==='on';const oa=S(E.occ)?S(E.occ).attributes:{};
const ago=d=>{if(!d)return '';const m=Math.round((Date.now()-new Date(d))/60000);return m<1?'now':m<60?m+'m ago':m<1440?Math.floor(m/60)+'h ago':Math.floor(m/1440)+'d ago'};
const pn=n=>String(n||'').replace(/_/g,' ').replace(/\s+/g,' ').trim();
const row=(icon,kind,name,on,t)=>`<div class="row" style="padding:4px 0;border-top:1px solid rgba(255,255,255,.05)"><span class="row" style="gap:8px;justify-content:flex-start;min-width:0"><span style="width:24px;height:24px;border-radius:7px;flex-shrink:0;display:inline-flex;align-items:center;justify-content:center;background:${on?'#3a3222':'#16181a'};color:${on?'#eac578':'#6b737a'}">${ic(icon,14)}</span><span class="sm" style="font-weight:600;white-space:nowrap">${kind}</span><span class="xs dim ell">${name}</span></span><span class="xs ${on?'gold':'dim'}" style="white-space:nowrap">${t}</span></div>`;
const st=s=>{const v=V(s);return ok(v)?(v==='on'?'on':'off · '+ago(S(s).last_changed)):'offline'};
const L=[];
E.msens.forEach(s=>L.push(row('pulse','Motion',pn(A(s,'friendly_name')||s),V(s)==='on',st(s))));
E.psens.forEach(s=>L.push(row('eye','Radar',pn(A(s,'friendly_name')||s),V(s)==='on',st(s))));
if(E.cam)L.push(row('eye','Camera','',V(E.cam)==='on',st(E.cam)));
const bp=[...(oa.ble_persons||[]),...(oa.current_persons||[])].map(p=>cap(String(p).replace(/^person\./,'').split('_')[0]));const bpu=[...new Set(bp)];
L.push(row('user','Phones',E.scanner?(bpu.length?bpu.join(', '):'scanner here'):'no scanner',bpu.length>0,bpu.length?'here':'—'));
let hv='';if(E.hocc&&S(E.hocc)){const ha=S(E.hocc).attributes;const on=V(E.hocc)==='on';const src=ha.source;const he=ha.hold_expires_at;
 const t=ha.exempt_reason||src==='hallway_excluded'?'not counted':on?(ok(he)&&src!=='evidence'?'holds to '+T12(he):'in use'):src==='pending'?'confirming':'empty';
 hv=row('thermo','Climate','HVAC occupancy',on,t+(on&&ha.rule==='night'?' · night':''));}
const rem=occ?CD(E.occ,E.tmo):null;const tot=parseFloat(V(E.tov))||E.timeout||300;
const live=[...E.msens,...E.psens,E.cam].filter(s=>s&&V(s)==='on').length;
const lk=oa.last_kind_to_fire;
const big=occ?(rem?`<span style="display:inline-flex;align-items:center;gap:6px">${RING(rem,tot,14)}<b>${MM(rem)}</b> <span class="dim">to let go</span></span>`
 :(live?`Sensing now <span class="dim">· ${live} signal${live>1?'s':''}</span>`:`Held <span class="dim">· no live signal</span>`))
 :`<span class="dim">Empty since ${T12(S(E.occ)&&S(E.occ).last_changed)}</span>`;
return CSS+`${hd('eye','Occupancy',occ?'In use'+(oa.became_occupied_time?' since '+T12(oa.became_occupied_time):''):'Nobody here',occ?'w':'')}
<div class="sm gold" style="margin-top:10px">${big}</div><div style="margin-top:8px">${L.join('')}${hv}</div>
<div class="grow"></div><div style="height:${E.hold?54:0}px"></div><div class="xs dim ell">${lk?'Last signal: '+cap(lk)+' · ':''}lets go ${Math.round(tot/60)} min after the last signal</div>`;
"""

ROOM_TILE_TIMER_S = 60  # countdown minutes refresh; the ring drains by CSS. Was 30 s: ~1.1 renders/s on Rooms (review B H1)

ROOM_MEMORY = r"""
const nx=ok(V(E.nxt))?T12(V(E.nxt)):'—';const hh=h=>{h=((+h)%24+24)%24;return `${h%12||12} ${h<12?'AM':'PM'}`};const sl=E.sleep[0]!=null?` · sleep ${hh(E.sleep[0])}–${hh(E.sleep[1])}`:'';
const cell=(a,b,c='')=>`<div class="li" style="margin:0;flex-direction:column;align-items:flex-start;gap:2px"><span class="xs dim">${a}</span><span style="font-size:17px;font-weight:600" class="${c}">${b}</span></div>`;
return CSS+`${hd('clock','Room memory','Last 7 days')}<div class="mg" style="display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-top:10px">
${cell('In use this week',(N(V(E.occ7))??'—')+'%')}${cell('Today so far',(N(V(E.today),1)??'—')+' h')}${cell('Usually back','~'+nx,'teal')}${cell('Comfort score',N(V(E.comfort))??'—')}</div>
<div class="sm dim" style="margin-top:8px">Last trigger: ${cap(V(E.trig)||'—')}${sl}</div>`;
"""

ROOM_COMFORT = r"""
const t=parseFloat(V(E.t));const h=parseFloat(V(E.h));
const lo=parseFloat(V(E.tmin))||E.heat||68,hi=parseFloat(V(E.tmax))||E.cool||76,hm=parseFloat(V(E.hmax))||E.hfan||60;
const rng=(v,a,b,b0,b1,unit,label,set)=>{if(isNaN(v))return `<div><div class="row"><span class="sm" style="font-weight:600">${label}</span><span class="sm dim">${set}</span></div><div class="xs orange" style="margin-top:4px">not reporting</div></div>`;
 const x=Math.max(0,Math.min(100,(v-a)/(b-a)*100)),l=(b0-a)/(b-a)*100,r=(b1-a)/(b-a)*100,okv=v>=b0&&v<=b1;
 return `<div><div class="row"><span class="sm" style="font-weight:600">${label}</span><span class="sm dim">${set}</span></div><div class="xs ${okv?'':'orange'}" style="font-weight:600;margin-top:6px">${Math.round(v)}${unit}</div><div style="position:relative;height:6px;border-radius:3px;background:#2b2f33;margin-top:4px"><div style="position:absolute;left:${l}%;width:${r-l}%;top:0;bottom:0;background:#2c4a3a;border-radius:3px"></div><div style="position:absolute;left:calc(${x}% - 2px);top:-4px;width:4px;height:14px;border-radius:2px;background:${okv?'#eceff1':'#f0a35a'}"></div></div></div>`};
const tr=Math.round(t);const over=!isNaN(t)&&(tr>hi?`${tr-hi}° over the room’s comfort range`:tr<lo?`${lo-tr}° under the room’s comfort range`:'Within the room’s comfort range');
const zn=E.zone?E.zone+' zone':'';
return CSS+`${hd('thermo','Comfort',zn?zn:'No zone thermostat')}<div style="display:flex;align-items:flex-end;gap:16px;margin-top:10px"><div class="${isNaN(t)?'sm orange':'big'}" style="${isNaN(t)?'font-weight:600;padding-bottom:6px':''}">${isNaN(t)?'No temperature reading':Math.round(t)+'<sup>°</sup>'}</div><div class="sm dim" style="padding-bottom:6px">${isNaN(h)?'—':Math.round(h)}% humidity</div></div>
<div style="display:flex;flex-direction:column;gap:10px;margin-top:10px">${rng(t,60,90,lo,hi,'°','Temperature',`${lo}–${hi}°`)}${rng(h,20,80,30,hm,'%','Humidity',`below ${hm}%`)}</div>
${E.fan_t&&!E.media?`<div class="li" style="margin-top:16px"><span>Fans</span><span class="sm dim">run above ${E.fan_t}°</span></div>`:''}
<div class="grow"></div><div class="sm ${over&&over.startsWith('Within')?'green':'orange'}" style="margin-bottom:56px">${E.media?'':(over||'')}</div>`;
"""

ROOM_HERE = r"""
const au=E.auto?V(E.auto):null;
return CSS+`${hd('bulb','In this room',au==='off'?'URA paused':'URA running',au==='off'?'o':'')}`;
"""

ROOM_MUSIC = r"""
const m=E.media;const s=V(m);const title=A(m,'media_title'),artist=A(m,'media_artist'),art=A(m,'entity_picture'),vol=A(m,'volume_level');
const name=A(m,'friendly_name')||'Speaker';const playing=s==='playing';
return CSS+`${hd('music','Music',`${name} · ${ok(s)?s:'offline'}`,playing?'w':'')}
<div style="margin-top:10px;height:92px;border-radius:14px;background:${art?`url('${art}') center/cover`:'radial-gradient(90px 90px at 30% 40%,rgba(231,163,90,.45),transparent 70%),radial-gradient(110px 110px at 80% 70%,rgba(79,179,184,.45),transparent 70%),#22303a'}"></div>
<div class="sm" style="margin-top:8px"><b>${playing||s==='paused'?(title||'Playing'):'Nothing playing'}</b>${artist?` <span class="dim">· ${artist}</span>`:''}</div>
${vol!=null?`<div class="row" style="margin-top:6px"><span class="sm dim">Volume ${Math.round(vol*100)}%</span><span style="flex:1;margin-left:10px;height:6px;border-radius:3px;background:#2b2f33;position:relative"><span style="position:absolute;left:0;top:0;bottom:0;width:${Math.round(vol*100)}%;border-radius:3px;background:#5fc4cf"></span></span></div>`:''}
<div class="grow"></div><div class="xs teal">${E.follow?'Music follows people into this room.':''}</div>`;
"""


def ctl_row(entity, label, kind):
    """A full-width row button: label + state, tap = toggle, hold = more-info. kind 'dim' shows 'on · 40%' while on."""
    dim_js = ("s==='on'?('on · '+Math.round(Number(((states['%s']||{}).attributes||{}).brightness||0)/2.55)+'%%'):'off'") % entity
    state_js = {"light": "s==='on'?'on':'off'", "dim": dim_js, "fan": "s==='on'?'on':'off'", "cover": "s", "switch": "s==='on'?'on':'off'"}[kind]
    body = ("[[[ const s=states['%s']?states['%s'].state:'unavailable';const on=['on','open','opening','playing'].includes(s);"
            "return `<div style=\"display:flex;align-items:center;justify-content:space-between;gap:8px;width:100%%\"><span style=\"font-weight:600;white-space:normal;text-align:left;line-height:1.25;min-width:0\">%s <span style=\"color:#8a9299;font-weight:400\">${%s}</span></span>"
            "<span style=\"flex-shrink:0;width:38px;height:22px;border-radius:11px;background:${on?'#2c6268':'#3a3f44'};position:relative\"><span style=\"position:absolute;top:3px;left:${on?19:3}px;width:16px;height:16px;border-radius:50%%;background:${on?'#5fc4cf':'#8a9299'}\"></span></span></div>` ]]]"
            ) % (entity, entity, label.replace("`", ""), state_js)
    return {"type": "custom:button-card", "entity": entity, "show_name": False, "show_icon": False, "show_state": False,
            "tap_action": {"action": "toggle"}, "hold_action": {"action": "more-info"},
            "styles": {"card": [{"background": "#16181a"}, {"border-radius": "12px"}, {"padding": "8px 12px"}, {"box-shadow": "none"}, {"border": "none"},
                                {"color": "#eceff1"}, {"font-family": "'Open Sans',sans-serif"}, {"font-size": "14px"}],
                       "grid": [{"grid-template-areas": '"b"'}], "custom_fields": {"b": [{"width": "100%"}]}},
            "custom_fields": {"b": body}}


def colour_swatch(entity):
    """A small round swatch of the light's current rgb_color; tap/hold open more-info (HA's own colour picker)."""
    bg = ("[[[ const a=(states['%s']||{}).attributes||{};const c=a.rgb_color;"
          "return (states['%s']||{}).state==='on'&&c?`rgb(${c[0]},${c[1]},${c[2]})`:'#3a3f44' ]]]") % (entity, entity)
    return {"type": "custom:button-card", "entity": entity, "show_name": False, "show_icon": False, "show_state": False,
            "tap_action": {"action": "more-info", "entity": entity}, "hold_action": {"action": "more-info", "entity": entity},
            "styles": {"card": [{"width": "26px"}, {"height": "26px"}, {"border-radius": "50%"}, {"padding": "0"}, {"box-shadow": "none"},
                                {"border": "2px solid #2b2f33"}, {"background": bg}]},
            "extra_styles": ":host{max-width:none !important;width:26px;flex-shrink:0}"}


def brightness_slider(entity):
    """Core HA tile card with the light-brightness feature (calls light.turn_on brightness_pct); no new HACS card."""
    return {"type": "tile", "entity": entity, "name": "Brightness", "icon": "mdi:brightness-6", "hide_state": True,
            "tap_action": {"action": "none"}, "icon_tap_action": {"action": "none"}, "features": [{"type": "light-brightness"}],
            "card_mod": {"style": "ha-card { background:#16181a; border:none; box-shadow:none; border-radius:12px; }"}}


def light_row(entity, label, kind):
    """A light row by capability: onoff = the plain row; dim = row with % + a brightness slider; colour = + a swatch."""
    if kind == "onoff":
        return ctl_row(entity, label, "light")
    row = ctl_row(entity, label, "dim")
    if kind == "colour":
        row = {"type": "custom:layout-card", "layout_type": "custom:grid-layout", "v9_keep_cols": True, "cards": [row, colour_swatch(entity)],
               "layout": {"grid-template-columns": "1fr auto", "grid-gap": "8px", "align-items": "center", "margin": "0"}}
    return {"type": "vertical-stack", "cards": [row, brightness_slider(entity)], "card_mod": {"style": "#root { gap: 4px; }"}}


COVER_OPEN_TILT, COVER_CLOSE_TILT = 16, 32   # CoverEntityFeature bits (HA cover/const.py)
TILT_CLOSED_MAX = 5   # matches URA's _cover_at_target: tilt <= 5 reads as closed (automation.py)


def tilt_blinds(R, e, blinds):
    """URA drives this room's blinds by tilt (room cover_type 'tilt', automation.py) and every blind supports tilt."""
    if (e.get("cover_type") or "shade") != "tilt" or not blinds:
        return False
    for c in blinds:
        f = ((R.state(c) or {}).get("attributes", {}) or {}).get("supported_features") or 0
        if not (int(f) & COVER_OPEN_TILT and int(f) & COVER_CLOSE_TILT):
            return False
    return True


def tilt_blinds_row(covers):
    """Tilt blinds (e.g. PowerView cells): label + 'Open/Close cells' (tilt, URA's own command) + 'Up/Down' (raise/lower)."""
    ids = json.dumps(covers)
    cells_open = "%s.some(c=>states[c]&&Number((states[c].attributes||{}).current_tilt_position||0)>%d)" % (ids, TILT_CLOSED_MAX)
    raised = "%s.some(c=>states[c]&&['open','opening'].includes(states[c].state))" % ids
    label = {"type": "custom:button-card", "show_name": False, "show_icon": False, "show_state": False,
             "tap_action": {"action": "more-info", "entity": covers[0]}, "hold_action": {"action": "more-info", "entity": covers[0]},
             "styles": {"card": [{"background": "none"}, {"box-shadow": "none"}, {"border": "none"}, {"padding": "0"},
                                 {"color": "#eceff1"}, {"font-family": "'Open Sans',sans-serif"}, {"font-size": "14px"}],
                        "grid": [{"grid-template-areas": '"b"'}], "custom_fields": {"b": [{"width": "100%"}, {"text-align": "left"}]}},
             "custom_fields": {"b": ("[[[ const co=%s;const up=%s;return `<span style=\"font-weight:600\">Blinds <span style=\"color:#8a9299;font-weight:400\">"
                                    "cells ${co?'open':'closed'}${up?', raised':''}</span></span>` ]]]") % (cells_open, raised)}}
    cells = small_btn("Cells",
                      {"action": "perform-action", "perform_action": "[[[ return (%s) ? 'cover.close_cover_tilt' : 'cover.open_cover_tilt' ]]]" % cells_open,
                       "target": {"entity_id": covers}}, pressed_js=cells_open, h="34px", radius="10px", pad="0 12px")
    updown = small_btn("Up/Down",
                       {"action": "perform-action", "perform_action": "[[[ return (%s) ? 'cover.close_cover' : 'cover.open_cover' ]]]" % raised,
                        "target": {"entity_id": covers}}, pressed_js=raised, h="34px", radius="10px", pad="0 12px")
    cells["custom_fields"] = {"b": "[[[ return (%s) ? 'Close cells' : 'Open cells' ]]]" % cells_open}
    updown["custom_fields"] = {"b": "[[[ return (%s) ? 'Down' : 'Up' ]]]" % raised}
    return {"type": "custom:layout-card", "layout_type": "custom:grid-layout", "v9_keep_cols": True, "cards": [label, cells, updown],
            "layout": {"grid-template-columns": "1fr auto auto", "grid-gap": "6px", "align-items": "center", "margin": "0"},
            "card_mod": {"style": "#root { background:#16181a; border-radius:12px; padding:6px 8px 6px 12px; }"}}


def blinds_row(covers):
    """All of a room's covers in one row: 'Blinds 2/4 open' with a Close/Open pill; tap closes if any are open, else opens."""
    ids = json.dumps(covers)
    body = ("[[[ const C=%s;const o=C.filter(c=>states[c]&&['open','opening'].includes(states[c].state)).length;"
            "return `<div style=\"display:flex;align-items:center;justify-content:space-between;gap:8px;width:100%%\"><span style=\"font-weight:600;text-align:left\">Blinds <span style=\"color:#8a9299;font-weight:400\">${o}/${C.length} open</span></span>"
            "<span style=\"flex-shrink:0;padding:6px 12px;border-radius:10px;background:#0e0f10;font-size:13px;font-weight:600\">${o?'Close':'Open'}</span></div>` ]]]") % ids
    svc = "[[[ return %s.some(c=>states[c]&&['open','opening'].includes(states[c].state)) ? 'cover.close_cover' : 'cover.open_cover' ]]]" % ids
    return {"type": "custom:button-card", "show_name": False, "show_icon": False, "show_state": False,
            "tap_action": {"action": "perform-action", "perform_action": svc, "target": {"entity_id": covers}},
            "hold_action": {"action": "more-info", "entity": covers[0]},
            "styles": {"card": [{"background": "#16181a"}, {"border-radius": "12px"}, {"padding": "8px 12px"}, {"box-shadow": "none"}, {"border": "none"},
                                {"color": "#eceff1"}, {"font-family": "'Open Sans',sans-serif"}, {"font-size": "14px"}],
                       "grid": [{"grid-template-areas": '"b"'}], "custom_fields": {"b": [{"width": "100%"}]}},
            "custom_fields": {"b": body}}



def nice(R, eid, fallback, room=""):
    """A short display label from the entity's friendly name (display only, never used to classify)."""
    s = R.state(eid)
    n = (s or {}).get("attributes", {}).get("friendly_name") or fallback
    n = re.sub(r"(?i)^(switch|dimmer|light|fan|cover)_[a-z0-9]+_(wifi|zigbee|zwave|matter|thread)_", "", n)
    n = re.sub(r"(?i)_(wifi|zigbee|zwave|matter|thread)_[A-Za-z0-9]+$", "", n)   # PolyFan_508S_Wifi_MasterBedroom -> PolyFan_508S
    n = n.replace("_", " ").strip()
    first = (room or "").split(" ")[0]
    if first and n.lower().startswith(first.lower() + " ") and len(n) > len(first) + 1:
        n = n[len(first) + 1:]                                  # Master Ceiling fan 2 -> Ceiling fan 2
        n = n[0].upper() + n[1:]
    return (n or fallback)[:24]


def room_page(R, e, owner):
    back = {"action": "navigate", "navigation_path": "/ura-v9/rooms"}
    # Garage doors, doors and gates (device_class from the registry or state, never the id) are not blinds: they never sit
    # in the one-tap open/close-all row or the close button; each gets a row whose tap opens its dialog (review A1).
    doors = [c for c in e["covers"] if R.device_class(c) in DOOR_CLASSES]
    blinds = [c for c in e["covers"] if c not in doors]
    scenes = {"type": "horizontal-stack", "cards": [], "card_mod": {"style": "#root { gap: 10px; width: fit-content; }"}}
    for i, l in enumerate(e["lights"][:1]):
        scenes["cards"].append(small_btn("", {"action": "toggle", "entity": l}, icon="bulb", w="52px", h="52px", radius="15px"))
    tilt = tilt_blinds(R, e, blinds)
    for f in e["fans"][:2]:
        scenes["cards"].append(small_btn("", {"action": "toggle", "entity": f}, icon="fan", w="52px", h="52px", radius="15px"))
    for c in blinds[:1]:
        scenes["cards"].append(small_btn("", {"action": "perform-action", "perform_action": "cover.close_cover_tilt" if tilt else "cover.close_cover", "target": {"entity_id": blinds}}, icon="blinds", w="52px", h="52px", radius="15px"))
    hx = {"bk": (back_btn("Rooms", "/ura-v9/rooms"), [{"position": "absolute"}, {"left": "18px"}, {"top": "18px"}, {"z-index": "3"}])}
    if scenes["cards"]:
        hx["sc"] = (scenes, [{"position": "absolute"}, {"left": "24px"}, {"bottom": "24px"}, {"z-index": "2"}])
    hero = tile("hero", ROOM_HERO, E=e, css=[{"padding": "0"}], entity=e["occ"], extra=hx)
    holds = {"type": "custom:layout-card", "layout_type": "custom:grid-layout", "v9_keep_cols": True, "cards": [
        small_btn("Hold in use", {"action": "toggle", "entity": e["hold_occ"]}, pressed_js=f"states['{e['hold_occ']}']&&states['{e['hold_occ']}'].state==='on'", h="44px", radius="12px", pad="0 6px", w="100%", wrap=True),
        small_btn("Hold empty", {"action": "toggle", "entity": e["hold_vac"]}, pressed_js=f"states['{e['hold_vac']}']&&states['{e['hold_vac']}'].state==='on'", h="44px", radius="12px", pad="0 6px", w="100%", wrap=True),
    ] + ([small_btn("Manual", {"action": "toggle", "entity": e["manual"]}, pressed_js=f"states['{e['manual']}']&&states['{e['manual']}'].state==='on'", h="44px", radius="12px", pad="0 6px", w="100%", wrap=True)] if e["manual"] else []),
        "layout": {"grid-template-columns": "repeat(auto-fit, minmax(0, 1fr))", "grid-gap": "6px", "margin": "0"}}
    sensors = tile("sensors", ROOM_SENSORS, E=dict(e, hold=bool(e["hold_occ"] and e["hold_vac"])), extra={"holds": (holds, [{"position": "absolute"}, {"left": "18px"}, {"right": "18px"}, {"bottom": "40px"}, {"z-index": "2"}])} if e["hold_occ"] and e["hold_vac"] else None)
    memory = tile("memory", ROOM_MEMORY, E=e)
    rows = []
    for i, l in enumerate(e["lights"][:3]):
        rows.append(light_row(l, "Light" if len(e["lights"]) == 1 else f"Light {i + 1}", light_kind(R, l)))
    for x in e.get("extras") or []:
        rows.append(light_row(x["entity"], x["label"], light_kind(R, x["entity"])))
    fans = e["fans"][:2]
    for i, f in enumerate(fans):
        rows.append(ctl_row(f, "Fan" if len(fans) == 1 else nice(R, f, f"Fan {i + 1}", e.get("name", "")), "fan"))
    if blinds:
        rows.append(tilt_blinds_row(blinds) if tilt else blinds_row(blinds))
    for d in doors[:2]:
        r_ = ctl_row(d, "Garage door" if R.device_class(d) == "garage" else "Door", "cover")
        r_["tap_action"] = r_["hold_action"] = {"action": "more-info", "entity": d}
        rows.append(r_)
    if e["auto"]:
        rows.append(ctl_row(e["auto"], "URA automation", "switch"))
    here = tile("here", ROOM_HERE, E=e, extra={"rows": ({"type": "vertical-stack", "cards": rows[:ROOM_ROWS_MAX], "card_mod": {"style": "#root { gap: 6px; }"}},
                                                    [{"position": "absolute"}, {"left": "18px"}, {"right": "18px"}, {"top": "74px"}, {"z-index": "2"}])} if rows else None)
    music = tile("music", ROOM_MUSIC, E=e, tap={"action": "more-info", "entity": e["media"]}) if e["media"] else tile("music", "return CSS+`" + "${hd('music','Music','No speaker in this room')}`;")
    # Plan default P1 (URA-V9-DASHBOARD-1, HVAC-ZONE-PRESET-CONTROL-1 parked): no direct mode/preset writes from v9;
    # a raw thermostat write is reclaimed by S1 or booked by the arrester. The thermostat's own dialog is the control.
    comfort_mode = {"type": "custom:layout-card", "layout_type": "custom:grid-layout", "v9_keep_cols": True,
                    "cards": [small_btn("Thermostat", {"action": "more-info", "entity": e["climate"]}, h="40px", radius="12px", pad="0 16px")],
                    "layout": {"grid-template-columns": "auto", "justify-content": "end", "margin": "0"}} if e["climate"] else None
    comfort = tile("comfort", ROOM_COMFORT, E=e, tap={"action": "more-info", "entity": e["climate"]} if e["climate"] else None, extra={"cm": (comfort_mode, [{"position": "absolute"}, {"left": "18px"}, {"right": "18px"}, {"bottom": "18px"}, {"z-index": "2"}])} if comfort_mode else None)
    areas = ["hero sensors memory comfort", "hero sensors here music"] if e["media"] else ["hero sensors memory comfort", "hero sensors here comfort"]
    v = view(f"room-{e['slug']}", e["name"], areas, "300px 1fr 1fr 280px", "1fr 1fr",
             [hero, sensors, memory, here] + ([music] if e["media"] else []) + [comfort], owner)
    v["subview"] = True
    v["back_path"] = "/ura-v9/rooms"
    return v
