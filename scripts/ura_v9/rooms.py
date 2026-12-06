"""ura-v9 Rooms grid, All rooms, and one generated room page per URA room (plan D3.3)."""
from __future__ import annotations

import json
import re

import js
from views import tile, view, small_btn, TEAL

PRIMARY_TYPES = {"bedroom", "common_area", "generic", "media_room", "utility"}
ZONE_ORDER = ["Back Hallway", "Master Suite", "Entertainment", "Upstairs", "Outside", None, ""]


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
        occ=R.room(eid, "occupied", True), t=R.room(eid, "temperature"), h=R.room(eid, "humidity"),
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
        slug=slug(short(r["title"])),
    )


ROOM_CARD = r"""
const occ=V(E.occ)==='on';const t=N(V(E.t));const h=N(V(E.h));const off=parseInt(V(E.off)||0)||0;
const au=E.auto?V(E.auto):null;const eg=E.egress?V(E.egress):null;
let nx='';if(!occ&&ok(V(E.nxt))){const d=new Date(V(E.nxt));if(d>new Date())nx=' · back ~'+T12(d).replace(':00','');}
const lo=E.lights.filter(l=>V(l)==='on').length;const co=E.covers.filter(c=>V(c)==='open').length;const fo=E.fans.filter(f=>V(f)==='on').length;
const ms=E.media?V(E.media):null;
const icon=(n,on,txt='')=>`<span style="display:inline-flex;align-items:center;gap:3px;height:26px;padding:0 ${txt?'7px':'0'};min-width:26px;justify-content:center;border-radius:8px;background:${on?'#3a3222':'#16181a'};color:${on?'#eac578':'#6b737a'};font-size:12px;font-weight:600">${ic(n,14)}${txt}</span>`;
let st='';if(E.lights.length)st+=icon('bulb',lo>0,`${lo}/${E.lights.length}`);if(E.fans.length)st+=icon('fan',fo>0);
if(E.covers.length)st+=icon('blinds',co>0,co?`${co}/${E.covers.length}`:'');
if(E.media)st+=(ms===null||!ok(ms))?`<span style="display:inline-flex;align-items:center;justify-content:center;width:26px;height:26px;border-radius:8px;background:rgba(217,58,58,.18);color:#e5645a">${ic('music',14)}</span>`:icon('music',ms==='playing');
if(au!==null&&ok(au))st+=`<span style="display:inline-flex;align-items:center;height:26px;padding:0 8px;border-radius:8px;font-size:12px;font-weight:700;background:${au==='on'?'#1f3033':'rgba(200,116,12,.2)'};color:${au==='on'?'#5fc4cf':'#f0a35a'}">${au==='on'?'Auto':'Paused'}</span>`;
let al='';if(off)al+=chip('wifi_off',String(off),'alert');if(eg==='on'||eg==='off')al+=chip('window',eg==='on'?'window open':'window shut',eg==='on'?'warn':'n');
const pill=`<span style="display:inline-flex;height:24px;align-items:center;padding:0 9px;border-radius:8px;background:${occ?'rgba(234,197,120,.25)':'rgba(255,255,255,.07)'};color:${occ?'#eac578':'#c4cbd0'};font-size:13px;font-weight:600;white-space:nowrap">${t??'—'}° · ${h??'—'}%</span>`;
return CSS+`<div class="row"><span class="ell" style="font-size:15px;font-weight:600">${E.name}</span>${pill}</div>
<div class="row" style="justify-content:flex-start;gap:8px;margin-top:7px"><span style="width:12px;height:12px;border-radius:50%;flex-shrink:0;${occ?'background:#eac578':'border:2px solid #5b6166;box-sizing:border-box'}"></span><span class="sm ${occ?'gold':'dim'}" style="font-weight:600">${occ?'In use':'Empty'+nx}</span></div>
<div style="display:flex;gap:4px;overflow:hidden;min-height:22px;margin-top:7px">${al}</div>
<div class="grow"></div><div class="pw" style="display:flex;gap:5px">${st}</div>`;
"""


def room_card(R, e, area=None):
    occ_css = [{"background": "[[[ return states['%s']&&states['%s'].state==='on' ? 'linear-gradient(165deg,#3a3122,#2a241a)' : 'linear-gradient(165deg,#272a2d 0%%,#1d1f21 100%%)' ]]]" % (e["occ"], e["occ"])},
               {"border": "[[[ return states['%s']&&states['%s'].state==='on' ? '1px solid #6a5630' : '1px solid rgba(255,255,255,.04)' ]]]" % (e["occ"], e["occ"])},
               {"padding": "12px 14px"}]
    c = tile(area or "auto", ROOM_CARD, E=e, tap={"action": "navigate", "navigation_path": f"/ura-v9/room-{e['slug']}"},
             hold={"action": "more-info", "entity": e["occ"]}, entity=e["occ"], css=occ_css)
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
    prim = sorted(prim, key=occ7, reverse=True)[:16]
    prim = sorted(prim, key=lambda r: (ZONE_ORDER.index(r["zone"]) if r["zone"] in ZONE_ORDER else 9, r["title"]))
    hdr = tile("hdr", r"""return CSS+`<div class="row"><div><div style="font-size:28px;font-weight:300">Rooms</div><div class="s" style="font-size:14px">${V(E.n)} of 47 in use · tap for the room · hold for details</div></div><div class="xs dim">● in use · ○ empty · Auto / Paused = URA automation</div></div>`;""".replace("V(E.n)", "V('%s')" % R.ura_entity("sensor.universal_room_automation_rooms_occupied")),
               css=[{"background": "none"}, {"border": "none"}, {"padding": "2px 4px"}, {"cursor": "default"}])
    grid = {"type": "custom:layout-card", "layout_type": "custom:grid-layout",
            "layout": {"grid-template-columns": "repeat(4, 1fr)", "grid-auto-rows": "1fr", "grid-gap": "9px", "height": "100%", "margin": "0"},
            "cards": [room_card(R, ents[r["entry_id"]]) for r in prim], "view_layout": {"grid-area": "grid"}}
    allbtn = small_btn("All 47 rooms ↓", {"action": "navigate", "navigation_path": "/ura-v9/rooms-all"}, h="44px", radius="12px")
    allbtn["view_layout"] = {"grid-area": "foot"}
    v_rooms = view("rooms", "Rooms", ["hdr", "grid", "foot"], "1fr", "70px 1fr 44px", [hdr, grid, allbtn], owner)

    # all rooms (scroll)
    zones = {}
    for r in allr:
        zones.setdefault(r["zone"] or "Unzoned", []).append(r)
    cards = [tile("auto", "return CSS+`<div style=\"font-size:28px;font-weight:300\">All 47 rooms</div><div class=\"s\" style=\"font-size:14px\">Scrolls down by zone · tap a room for its page</div>`;",
                  css=[{"background": "none"}, {"border": "none"}, {"padding": "2px 4px"}, {"height": "70px"}])]
    for z in sorted(zones, key=lambda z: ZONE_ORDER.index(z) if z in ZONE_ORDER else 9):
        cards.append(tile("auto", f"return CSS+`<div class=\"cap\">{z} · {len(zones[z])} rooms</div>`;", css=[{"background": "none"}, {"border": "none"}, {"padding": "8px 4px 0"}, {"height": "34px"}]))
        g = {"type": "custom:layout-card", "layout_type": "custom:grid-layout",
             "layout": {"grid-template-columns": "repeat(5, 1fr)", "grid-auto-rows": "150px", "grid-gap": "8px", "margin": "0"},
             "cards": [room_card(R, ents[r["entry_id"]]) for r in zones[z]]}
        cards.append(g)
    for c in cards:
        c.pop("view_layout", None)
    allv = {"title": "All rooms", "path": "rooms-all", "subview": True, "type": "panel", "background": view("x", "x", ["a"], "1fr", "1fr", [], owner)["background"],
            "cards": [{"type": "vertical-stack", "cards": cards, "card_mod": {"style": "#root { gap: 6px; padding: 16px; }"}}]}

    pages = [room_page(R, ents[r["entry_id"]], owner) for r in allr]
    return [v_rooms, allv] + pages


# ------------------------------------------------------------------ room page
ROOM_HERO = r"""
const occ=V(E.occ)==='on';const t=N(V(E.t));const h=N(V(E.h));const off=parseInt(V(E.off)||0)||0;
let since='';if(occ){const lc=S(E.occ).last_changed;since=' since '+T12(lc);}
const eg=E.egress?V(E.egress):null;
const chips=[chip('door',cap(E.type)), E.guest?chip('user','Guest room','gold'):'', (eg==='on'||eg==='off')?chip('window',eg==='on'?'Egress open':'Egress shut',eg==='on'?'warn':'n'):'',
 E.zone?chip('thermo',E.zone+' zone'):'', chip('door','Next to: '+(E.adj.length?E.adj.length+' rooms':'none set')), off?chip('wifi_off',off+' offline','alert'):chip('check','0 offline')].join('');
const act=[E.motion&&V(E.motion)==='on'?'motion':'',E.presence&&V(E.presence)==='on'?'presence':'',E.cam&&V(E.cam)==='on'?'camera':''].filter(Boolean);
const why=occ?(act.length?`${act.join(', ')} ${act.length>1?'agree':'sees'} someone here.`:'Held: no live signal, empties after the timeout.'):'Nobody here now.';
return CSS+`<div style="position:absolute;inset:0;background:linear-gradient(180deg,#22262c 0%,#16191c 100%)"></div>
<div style="position:relative;z-index:1;display:flex;flex-direction:column;height:100%;padding:24px;box-sizing:border-box">
<div class="sm dim">← Rooms</div><div style="font-size:30px;font-weight:300;margin-top:8px">${E.name}</div>
<div class="sm ${occ?'gold':'dim'}" style="margin-top:4px">${occ?'In use'+since:'Empty'} · ${t??'—'}° · ${h??'—'}%</div>
<div style="display:flex;flex-wrap:wrap;gap:5px;margin-top:10px">${chips}</div><div class="grow"></div>
<div class="why" style="font-size:15px;margin-bottom:84px">${why}</div></div>`;
"""

ROOM_SENSORS = r"""
const row=(icon,kind,name,on,t)=>`<div class="row" style="padding:5px 0;border-top:1px solid rgba(255,255,255,.05)"><span class="row" style="gap:8px;justify-content:flex-start;min-width:0"><span style="width:24px;height:24px;border-radius:7px;flex-shrink:0;display:inline-flex;align-items:center;justify-content:center;background:${on?'#3a3222':'#16181a'};color:${on?'#eac578':'#6b737a'}">${ic(icon,14)}</span><span class="sm" style="font-weight:600;white-space:nowrap">${kind}</span><span class="xs dim ell">${name}</span></span><span class="sm ${on?'gold':'dim'}">${t}</span></div>`;
const L=[];
E.msens.forEach(s=>{const on=V(s)==='on';L.push(row('pulse','Motion',(A(s,'friendly_name')||s).slice(0,22),on,ok(V(s))?(on?'on':'off'):'offline'))});
E.psens.forEach(s=>{const on=V(s)==='on';L.push(row('eye','Presence',(A(s,'friendly_name')||s).slice(0,22),on,ok(V(s))?(on?'on':'off'):'offline'))});
if(E.cam){const on=V(E.cam)==='on';L.push(row('eye','Camera','',on,on?'on':'off'))}
L.push(row('pulse','Bluetooth',E.scanner?'scanner here':'no scanner',false,E.scanner?'—':'—'));
const n=L.length-1;const on=[...E.msens,...E.psens,E.cam].filter(s=>s&&V(s)==='on').length;
return CSS+`${hd('eye','Sensors',`${on} of ${n} see someone`,on?'w':'')}<div style="margin-top:8px">${L.join('')}</div>
<div class="grow"></div><div class="xs dim">Empties ${E.timeout?Math.round(E.timeout/60)+' min':''} after the last signal</div><div class="cap" style="margin:8px 0 44px">Hold the room</div>`;
"""

ROOM_MEMORY = r"""
const nx=ok(V(E.nxt))?T12(V(E.nxt)):'—';const sl=E.sleep[0]!=null?` · sleep ${T12(new Date(2000,0,1,E.sleep[0]))}–${T12(new Date(2000,0,1,E.sleep[1]))}`:'';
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
const over=!isNaN(t)&&(t>hi?`${Math.round(t-hi)}° over the room’s comfort range`:t<lo?`${Math.round(lo-t)}° under the room’s comfort range`:'Within the room’s comfort range');
const zn=E.zone?E.zone+' zone':'';
return CSS+`${hd('thermo','Comfort',zn?zn:'No zone thermostat')}<div style="display:flex;align-items:flex-end;gap:16px;margin-top:10px"><div class="${isNaN(t)?'mid orange':'big'}">${isNaN(t)?'Temperature not reporting':Math.round(t)+'<sup>°</sup>'}</div><div class="sm dim" style="padding-bottom:6px">${isNaN(h)?'—':Math.round(h)}% humidity</div></div>
<div style="display:flex;flex-direction:column;gap:16px;margin-top:16px">${rng(t,60,90,lo,hi,'°','Temperature',`room comfort ${lo}–${hi}°`)}${rng(h,20,80,30,hm,'%','Humidity',`comfort below ${hm}%`)}</div>
${E.fan_t?`<div class="li" style="margin-top:16px"><span>Fans</span><span class="sm dim">run above ${E.fan_t}°</span></div>`:''}
<div class="grow"></div><div class="sm ${over&&over.startsWith('Within')?'green':'orange'}" style="margin-bottom:56px">${over||''}</div>`;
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
    """A full-width row button: label + state, tap = toggle, hold = more-info."""
    state_js = {"light": "s==='on'?'on':'off'", "fan": "s==='on'?'on':'off'", "cover": "s", "switch": "s==='on'?'on':'off'"}[kind]
    body = ("[[[ const s=states['%s']?states['%s'].state:'unavailable';const on=['on','open','opening','playing'].includes(s);"
            "return `<div style=\"display:flex;align-items:center;justify-content:space-between;gap:8px;width:100%%\"><span style=\"font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0\">%s <span style=\"color:#8a9299;font-weight:400\">${%s}</span></span>"
            "<span style=\"flex-shrink:0;width:38px;height:22px;border-radius:11px;background:${on?'#2c6268':'#3a3f44'};position:relative\"><span style=\"position:absolute;top:3px;left:${on?19:3}px;width:16px;height:16px;border-radius:50%%;background:${on?'#5fc4cf':'#8a9299'}\"></span></span></div>` ]]]"
            ) % (entity, entity, label.replace("`", ""), state_js)
    return {"type": "custom:button-card", "entity": entity, "show_name": False, "show_icon": False, "show_state": False,
            "tap_action": {"action": "toggle"}, "hold_action": {"action": "more-info"},
            "styles": {"card": [{"background": "#16181a"}, {"border-radius": "12px"}, {"padding": "8px 12px"}, {"box-shadow": "none"}, {"border": "none"},
                                {"color": "#eceff1"}, {"font-family": "'Open Sans',sans-serif"}, {"font-size": "14px"}],
                       "grid": [{"grid-template-areas": '"b"'}], "custom_fields": {"b": [{"width": "100%"}]}},
            "custom_fields": {"b": body}}


def nice(R, eid, fallback):
    s = R.state(eid)
    n = (s or {}).get("attributes", {}).get("friendly_name") or fallback
    n = re.sub(r"(?i)^(switch|dimmer|light|fan|cover)_[a-z0-9]+_(wifi|zigbee|zwave|matter|thread)_", "", n)
    return n.replace("_", " ")[:24]


def room_page(R, e, owner):
    back = {"action": "navigate", "navigation_path": "/ura-v9/rooms"}
    scenes = {"type": "horizontal-stack", "cards": [], "card_mod": {"style": "#root { gap: 10px; width: fit-content; }"}}
    for i, l in enumerate(e["lights"][:1]):
        scenes["cards"].append(small_btn("", {"action": "toggle", "entity": l}, icon="bulb", w="52px", h="52px", radius="15px"))
    for f in e["fans"][:1]:
        scenes["cards"].append(small_btn("", {"action": "toggle", "entity": f}, icon="fan", w="52px", h="52px", radius="15px"))
    for c in e["covers"][:1]:
        scenes["cards"].append(small_btn("", {"action": "perform-action", "perform_action": "cover.close_cover", "target": {"entity_id": e["covers"]}}, icon="blinds", w="52px", h="52px", radius="15px"))
    hero = tile("hero", ROOM_HERO, E=e, tap=back, css=[{"padding": "0"}], entity=e["occ"],
                extra={"sc": (scenes, [{"position": "absolute"}, {"left": "24px"}, {"bottom": "24px"}, {"z-index": "2"}])} if scenes["cards"] else None)
    holds = {"type": "horizontal-stack", "cards": [
        small_btn("In use", {"action": "toggle", "entity": e["hold_occ"]}, pressed_js=f"states['{e['hold_occ']}']&&states['{e['hold_occ']}'].state==='on'", h="32px", radius="10px", pad="0 4px"),
        small_btn("Empty", {"action": "toggle", "entity": e["hold_vac"]}, pressed_js=f"states['{e['hold_vac']}']&&states['{e['hold_vac']}'].state==='on'", h="32px", radius="10px", pad="0 4px"),
    ] + ([small_btn("Manual", {"action": "toggle", "entity": e["manual"]}, pressed_js=f"states['{e['manual']}']&&states['{e['manual']}'].state==='on'", h="32px", radius="10px", pad="0 4px")] if e["manual"] else []),
        "card_mod": {"style": "#root { gap: 6px; }"}}
    sensors = tile("sensors", ROOM_SENSORS, E=e, extra={"holds": (holds, [{"position": "absolute"}, {"left": "18px"}, {"right": "18px"}, {"bottom": "16px"}, {"z-index": "2"}])} if e["hold_occ"] and e["hold_vac"] else None)
    memory = tile("memory", ROOM_MEMORY, E=e)
    rows = []
    for i, l in enumerate(e["lights"][:3]):
        rows.append(ctl_row(l, "Light" if len(e["lights"]) == 1 else f"Light {i + 1}", "light"))
    for f in e["fans"][:1]:
        rows.append(ctl_row(f, "Fan", "fan"))
    if e["covers"]:
        rows.append(ctl_row(e["covers"][0], "Blinds", "cover"))
    if e["auto"]:
        rows.append(ctl_row(e["auto"], "URA automation", "switch"))
    here = tile("here", ROOM_HERE, E=e, extra={"rows": ({"type": "vertical-stack", "cards": rows[:5], "card_mod": {"style": "#root { gap: 6px; }"}},
                                                    [{"position": "absolute"}, {"left": "18px"}, {"right": "18px"}, {"top": "74px"}, {"z-index": "2"}])} if rows else None)
    music = tile("music", ROOM_MUSIC, E=e, tap={"action": "more-info", "entity": e["media"]}) if e["media"] else tile("music", "return CSS+`" + "${hd('music','Music','No speaker in this room')}`;")
    comfort_mode = {"type": "horizontal-stack", "cards": [small_btn("Thermostat", {"action": "more-info", "entity": e["climate"]}, h="40px", radius="12px")]} if e["climate"] else None
    comfort = tile("comfort", ROOM_COMFORT, E=e, extra={"cm": (comfort_mode, [{"position": "absolute"}, {"right": "18px"}, {"bottom": "18px"}, {"z-index": "2"}])} if comfort_mode else None)
    v = view(f"room-{e['slug']}", e["name"], ["hero sensors memory comfort", "hero here music comfort"], "380px 1fr 1fr 300px", "1fr 1fr",
             [hero, sensors, memory, here, music, comfort], owner)
    v["subview"] = True
    v["back_path"] = "/ura-v9/rooms"
    return v
