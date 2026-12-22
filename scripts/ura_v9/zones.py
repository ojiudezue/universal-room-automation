"""ura-v9 zone overview (Rooms pills) and one zone page per house zone.

Inventory: docs/planning/AUDIT_v9_zone_detail_inventory.md. Zone entities resolve by unique_id only (entity ids are
doubled/crossed for Entertainment and the HVAC zone_N set). House zone -> HVAC zone_N via the zone manager's
zone_thermostat matched against zone_N_status.climate_entity (one HVAC zone can serve two house zones).
"""
from __future__ import annotations

import re

from views import tile, view, small_btn, back_btn

ZONE_SUFFIX = dict(occ="occupied", anyone="anyone", active="active_rooms", t="avg_temp", h="avg_humidity", dt="temp_delta",
                   safety="safety_alert", pw="total_power", kwh="energy_today", cost="energy_cost_today", cph="cost_per_hour",
                   who="zone_identified_persons", last="last_identified_person", guests="zone_guest_count")


def zslug(z):
    return re.sub(r"[^a-z0-9]+", "-", z.lower()).strip("-")


def zone_ents(R, zone, cfg, rooms):
    zu = zone.lower().replace(" ", "_")
    E = {k: R.ura(f"universal_room_automation_zone_{zone}_{s}", required=False) for k, s in ZONE_SUFFIX.items()}
    E["ps"] = R.ura(f"universal_room_automation_zone_{zu}_presence_status", required=False)
    E["mode"] = R.ura(f"universal_room_automation_{zu}_presence_mode", required=False)
    E["name"] = zone
    E["slug"] = zslug(zone)
    E["outdoor"] = bool(cfg.get("zone_is_outdoor"))
    # HVAC zone by thermostat (registry unique ids, then the status attribute names the thermostat)
    E["hz"] = E["hst"] = E["hpre"] = None
    E["stat"] = R.ext(cfg["zone_thermostat"], required=False) if cfg.get("zone_thermostat") else None
    # E.hz is a display number (1-based position): Madrone zone_1..3 -> 1..3, Wigton zone_0..2 -> 1..3 (0 would read as none)
    for i, (zid, _st, _pre) in enumerate(R.hvac_zones(), 1):
        st = R.ura(f"universal_room_automation_hvac_coordinator_{zid}_status", required=False)
        if st and E["stat"] and (R.state(st) or {}).get("attributes", {}).get("climate_entity") == E["stat"]:
            E["hz"], E["hst"] = i, st
            E["hpre"] = R.ura(f"universal_room_automation_hvac_zone_preset_{zid}", required=False)
            break
    E["cams"] = [c for c in (cfg.get("zone_cameras") or []) if R.ext(c, required=False)]
    E["ac"] = R.ext(cfg["hvac_ac_load_sensor"], required=False) if cfg.get("hvac_ac_load_sensor") else None
    E["rooms"] = [dict(title=r["title"], name=e["name"], slug=e["slug"], occ=e["occ"], tmo=e["tmo"], tov=e["tov"], t=e["t"], nxt=e["nxt"], off=e["off"],
                       lights=e["lights"], fans=e["fans"], covers=e["covers"], media=e["media"], auto=e["auto"]) for r, e in rooms]
    return E


# ------------------------------------------------------------------ Rooms-view overview pill
ZONE_PILL = r"""
const R=E.rooms;const n=R.filter(r=>V(r.occ)==='on').length;const t=N(V(E.t));const al=V(E.safety)==='on';
return `<div style="height:52px;display:flex;flex-direction:column;justify-content:center;line-height:1.25;text-align:left;width:100%">
<div style="font-weight:600;font-size:13px;white-space:nowrap" class="ell">${E.name}${al?' <span class="orange">●</span>':''}</div>
<div style="font-size:12px;white-space:nowrap" class="ell"><span class="${n?'gold':'dim'}">${n} of ${R.length} in use</span><span class="dim">${t!==null?' · '+t+'°':''}</span></div></div>`;
"""


def zone_pill(E):
    c = tile("x", ZONE_PILL, E=E, tap={"action": "navigate", "navigation_path": f"/ura-v9/rooms-z-{E['slug']}"},
             css=[{"height": "52px"}, {"min-height": "0"}, {"padding": "0 12px"}, {"border-radius": "12px"}, {"background": "#16181a"},
                  {"border": "none"}, {"justify-content": "center"}])
    c.pop("view_layout", None)
    return c


# ------------------------------------------------------------------ zone page
NAV = r"""const go=p=>`onclick="history.pushState(null,'','${p}');window.dispatchEvent(new CustomEvent('location-changed',{detail:{replace:false}}));event.stopPropagation()"`;"""

ZONE_HERO_BODY = r"""
const R=E.rooms;const inuse=R.filter(r=>V(r.occ)==='on');const n=inuse.length;
const mode=V(E.mode);const ps=E.ps?S(E.ps):null;const pa=ps?ps.attributes:{};
const der=pa.derived_mode;const held=pa.is_overridden;
const off=R.reduce((a,r)=>a+(parseInt(V(r.off)||0)||0),0);
const who=(A(E.who,'persons')||[]).map(p=>cap(String(p).split('_')[0]));
const lo=V(E.last);const ls=A(E.last,'last_seen');const lr=A(E.last,'room');
const ago=d=>{const m=Math.round((Date.now()-TD(d))/60000);return m<60?m+'m ago':m<1440?Math.round(m/60)+'h ago':Math.round(m/1440)+'d ago'};
const al=V(E.safety)==='on';const trip=A(E.safety,'tripping_rooms')||[];
const chips=[ok(mode)?chip('home',cap(mode)+(held?' · set by hand':''),held?'gold':'teal'):'',
 held&&der&&der!==mode?chip('eye','sensors say '+der):'',
 E.hz?chip('thermo','Thermostat zone '+E.hz+(E.shared?' (shared)':'')):(E.outdoor?chip('sun','Outdoor'):''),
 al?chip('bell','Safety: '+(trip.join(', ')||'alert'),'alert'):'',
 off?chip('wifi_off',off+' offline','alert'):chip('check','0 offline')].join('');
const why=E.hst&&ok(A(E.hst,'decision_summary'))?A(E.hst,'decision_summary'):'';
return CSS+`<div style="position:absolute;inset:0;background:linear-gradient(180deg,#22262c 0%,#16191c 100%)"></div>
<div style="position:relative;z-index:1;display:flex;flex-direction:column;height:100%;padding:24px;box-sizing:border-box">
<div style="height:52px"></div><div style="font-size:30px;font-weight:300;margin-top:12px">${E.name}</div>
<div class="sm ${n?'gold':'dim'}" style="margin-top:4px">${n?`${n} of ${R.length} rooms in use`:`Nobody here · ${R.length} rooms`}</div>
<div style="display:flex;flex-wrap:wrap;gap:5px;margin-top:10px">${chips}</div>
<div class="sm" style="margin-top:14px">${who.length?`<b>${who.join(', ')}</b> <span class="dim">here now</span>`:'<span class="dim">Nobody identified here</span>'}</div>
${ok(lo)&&ls?`<div class="xs dim" style="margin-top:4px">Last seen: ${lo} · ${ago(ls)}${lr?' · '+lr:''}</div>`:''}
<div style="margin-top:12px">${THINGS()}</div><div class="grow"></div>
${why?`<div class="why" style="font-size:15px">${why}</div>`:''}
<div class="xs dim" style="margin:${why?10:0}px 0 ${E.mode?58:0}px">Zone presence</div></div>`;
"""

ZONE_ROOMS = NAV + r"""
const ps=E.ps?S(E.ps):null;const prov=ps?(ps.attributes.rooms_provenance||{}):{};
const KI={motion:'pulse',mmwave:'eye',presence:'eye',ble:'user',camera:'eye',face:'user'};
const dur=ms=>{const m=Math.max(1,Math.round(ms/60000));return m<60?m+'m':Math.floor(m/60)+'h'+(m%60?' '+(m%60)+'m':'')};
const R=[...E.rooms].sort((a,b)=>(V(b.occ)==='on')-(V(a.occ)==='on')||a.name.localeCompare(b.name));
const row=r=>{const occ=V(r.occ)==='on';const t=N(V(r.t));const lo=r.lights.filter(l=>V(l)==='on').length;const off=parseInt(V(r.off)||0)||0;
 let tm='';if(occ){const x=CD(r.occ,r.tmo);tm=x?`<span style="display:inline-flex;align-items:center;gap:4px">${RING(x,parseFloat(V(r.tov))||300,12)}${MM(x)}</span>`:'in use';}
 else if(ok(V(r.nxt))){const d=new Date(V(r.nxt));if(d>new Date())tm='back ~'+T12(d).replace(':00','');}
 const p=prov[r.title]||{};const sig=Object.keys(p).filter(k=>p[k]).map(k=>`<span title="${k}" style="color:#eac578;display:inline-flex">${ic(KI[k]||'pulse',13)}</span>`).join('');
 return `<div ${go('/ura-v9/room-'+r.slug)} style="cursor:pointer;pointer-events:auto;display:flex;align-items:center;gap:8px;padding:0 10px;min-height:0;height:100%;border-radius:10px;background:${occ?'rgba(234,197,120,.12)':'#16181a'}">
<span style="width:10px;height:10px;border-radius:50%;flex-shrink:0;${occ?'background:#eac578':'border:2px solid #5b6166;box-sizing:border-box'}"></span>
<span style="flex:1 1 auto;min-width:0;line-height:1.25"><span class="sm ell" style="font-weight:600;display:block">${r.name}</span><span class="xs ell ${occ?'gold':'dim'}" style="display:block">${tm||(occ?'in use':'empty')}</span></span>${sig}
${off?`<span class="xs red" style="display:inline-flex;align-items:center;gap:2px">${ic('wifi_off',12)}${off}</span>`:''}
${r.lights.length?`<span class="xs ${lo?'gold':'dim'}" style="display:inline-flex;align-items:center;gap:2px">${ic('bulb',12)}${lo}/${r.lights.length}</span>`:''}
<span class="xs dim" style="width:30px;text-align:right">${t!==null?t+'°':'—'}</span></div>`};
const half=Math.ceil(R.length/2);const rows=Math.max(half,1);
return CSS+`<style>@media (max-width:700px){.zr{grid-template-columns:minmax(0,1fr)!important;grid-template-rows:none!important;grid-auto-flow:row!important;grid-auto-rows:52px!important}}</style>${hd('door','Rooms',`${R.filter(r=>V(r.occ)==='on').length} in use · in use first · tap a room`)}
<div class="zr" style="flex:1 1 auto;min-height:0;display:grid;grid-template-columns:${R.length>6?'minmax(0,1fr) minmax(0,1fr)':'minmax(0,1fr)'};grid-template-rows:repeat(${R.length>6?rows:R.length},minmax(0,58px));align-content:start;grid-auto-flow:column;gap:6px;margin-top:12px">${R.map(row).join('')}</div>
<div class="xs dim" style="margin-top:8px;display:flex;flex-wrap:wrap;gap:4px 12px;align-items:center">${[['pulse','motion'],['eye','radar or camera'],['user','phone or face']].map(([i,t])=>`<span style="display:inline-flex;align-items:center;gap:4px">${ic(i,12)}${t}</span>`).join('')}<span>Ring = time until URA lets the room go</span></div>`;
"""

ZONE_CLIMATE = r"""
const t=N(V(E.t));const h=N(V(E.h));const rt=A(E.t,'room_temperatures')||{};const ks=Object.keys(rt);
let span='';if(ks.length>1){ks.sort((a,b)=>rt[a]-rt[b]);const lo=ks[0],hi=ks[ks.length-1];span=`<div class="li" style="margin-top:8px"><span class="xs dim">Coolest</span><span class="xs">${lo} ${Math.round(rt[lo])}°</span></div><div class="li" style="margin-top:4px"><span class="xs dim">Warmest</span><span class="xs">${hi} ${Math.round(rt[hi])}°</span></div>`;}
let th='';if(E.stat&&S(E.stat)){const a=S(E.stat).attributes;const act=a.hvac_action;const lo=a.target_temp_low,hi=a.target_temp_high;
 th=`<div class="sm" style="margin-top:10px"><b>Thermostat</b> <span class="dim">${N(a.current_temperature)??'—'}° · ${lo!=null&&hi!=null?Math.round(lo)+'–'+Math.round(hi)+'°':(a.temperature!=null?Math.round(a.temperature)+'°':'')} · ${cap(a.preset_mode||V(E.stat))}${act?' · '+(act==='idle'?'idle':act):''}</span></div>`;}
let ex='';if(E.hst){const a=S(E.hst)?S(E.hst).attributes:{};const bits=[];
 if(a.away_due_at)bits.push('eco at '+T12(a.away_due_at));if(a.runtime_duty_cycle_pct!=null)bits.push(Math.round(a.runtime_duty_cycle_pct)+'% run time');
 if(a.override_count_today)bits.push(a.override_count_today+' hand changes today');if(E.shared)bits.push('also serves '+E.shared);ex=bits.length?`<div class="xs dim" style="margin-top:6px">${bits.join(' · ')}</div>`:'';}
const sub=E.hz?'Zone '+E.hz+(E.hpre&&ok(V(E.hpre))?' · '+cap(V(E.hpre)):''):(E.outdoor?'Outdoor':'No thermostat');
return CSS+`${hd('thermo','Climate',sub)}<div style="display:flex;align-items:flex-end;gap:14px;margin-top:10px"><div class="big">${t??'—'}<sup>°</sup></div><div class="sm dim" style="padding-bottom:5px">avg · ${h??'—'}% humidity${ok(V(E.dt))?` · ${N(V(E.dt),1)}° spread`:''}</div></div>${th}${ex}${span}`;
"""

ZONE_ENERGY = r"""
const pw=N(V(E.pw));const a=S(E.pw)?S(E.pw).attributes:{};const r=a.rooms_power_w,z=a.zone_level_power_w;
const kwh=N(V(E.kwh),1);const c=parseFloat(V(E.cost));const cph=parseFloat(V(E.cph));
const money=x=>isNaN(x)?'—':(x<1?Math.round(x*100)+'¢':'$'+x.toFixed(2));
return CSS+`${hd('bolt','Energy',r!=null&&z!=null?`rooms ${Math.round(r)} W · AC ${Math.round(z)} W`:'Power now')}
<div style="display:flex;align-items:flex-end;gap:14px;margin-top:10px"><div class="big">${pw??'—'}<span class="u">W</span></div><div class="sm dim" style="padding-bottom:5px">${money(cph)} an hour</div></div>
<div class="sm dim" style="margin-top:8px">Today ${kwh??'—'} kWh · ${money(c)}</div>`;
"""

ZONE_THINGS = r"""
const THINGS=()=>{const R=E.rooms;const L=R.flatMap(r=>r.lights),F=R.flatMap(r=>r.fans),C=R.flatMap(r=>r.covers),M=R.map(r=>r.media).filter(Boolean);
const on=(a,s=['on'])=>a.filter(x=>s.includes(V(x))).length;const dead=a=>a.filter(x=>!ok(V(x))).length;
const cam=E.cams.filter(c=>V(c)==='on').length;const ps=E.ps?S(E.ps):null;const pa=ps?ps.attributes:{};
const paused=R.filter(r=>r.auto&&V(r.auto)==='off').length;
const li=(i,a,b,c='')=>`<div class="row" style="padding:4px 0;border-top:1px solid rgba(255,255,255,.05)"><span class="row" style="gap:7px;justify-content:flex-start">${ic(i,14)}<span class="sm">${a}</span></span><span class="sm ${c}">${b}</span></div>`;
let rows='';
if(L.length)rows+=li('bulb','Lights',`${on(L)}/${L.length} on${dead(L)?` · ${dead(L)} off-line`:''}`,on(L)?'gold':'dim');
if(F.length)rows+=li('fan','Fans',`${on(F)} of ${F.length} on`,on(F)?'gold':'dim');
if(C.length)rows+=li('blinds','Blinds',`${on(C,['open','opening'])} of ${C.length} open`,on(C,['open','opening'])?'gold':'dim');
if(M.length)rows+=li('music','Speakers',`${on(M,['playing'])} playing${dead(M)?` · ${dead(M)} offline`:''}`,on(M,['playing'])?'teal':'dim');
if(E.cams.length)rows+=li('eye','Cameras',cam?`${cam} see someone`:`${E.cams.length} · nobody seen`,cam?'gold':'dim');
if(pa.last_face_recognized)rows+=li('user','Last face',`${cap(String(pa.last_face_recognized).split('_')[0])} · ${T12(pa.last_face_time)}`,'');
if(paused)rows+=li('auto','URA paused',`${paused} room${paused>1?'s':''}`,'orange');
return rows+(pa.last_activity?`<div class="xs dim" style="margin-top:6px">Last activity ${T12(pa.last_activity)}</div>`:'');};
"""


def zone_page(R, E, owner):
    back = {"action": "navigate", "navigation_path": "/ura-v9/rooms"}
    mode_ctl = None
    if E["mode"]:
        opts = (R.state(E["mode"]) or {}).get("attributes", {}).get("options") or ["auto", "away", "occupied", "sleep"]
        mode_ctl = {"type": "custom:layout-card", "layout_type": "custom:grid-layout", "v9_keep_cols": True,
                    "layout": {"grid-template-columns": f"repeat({len(opts)}, minmax(0, 1fr))", "grid-gap": "6px", "margin": "0"},
                    "cards": [small_btn({"occupied": "In use"}.get(o, o.capitalize()), {"action": "perform-action", "perform_action": "select.select_option",
                                                         "target": {"entity_id": E["mode"]}, "data": {"option": o}},
                                        pressed_js=f"states['{E['mode']}']&&states['{E['mode']}'].state==='{o}'", h="44px", radius="12px",
                                        pad="0 4px", w="100%", wrap=True) for o in opts]}
    hx = {"bk": (back_btn("Rooms", "/ura-v9/rooms"), [{"position": "absolute"}, {"left": "18px"}, {"top": "18px"}, {"z-index": "3"}])}
    if mode_ctl:
        hx["mc"] = (mode_ctl, [{"position": "absolute"}, {"left": "24px"}, {"right": "24px"}, {"bottom": "24px"}, {"z-index": "2"}])
    hero = tile("hero", ZONE_THINGS + ZONE_HERO_BODY, E=E, css=[{"padding": "0"}], extra=hx)
    rooms = tile("rooms", ZONE_ROOMS, E=E, timer=60)
    clim = tile("climate", ZONE_CLIMATE, E=E, tap={"action": "more-info", "entity": E["stat"]} if E["stat"] else None)
    en = tile("energy", ZONE_ENERGY, E=E, tap={"action": "more-info", "entity": E["pw"]} if E["pw"] else None)
    v = view(f"rooms-z-{E['slug']}", E["name"], ["hero rooms rooms climate", "hero rooms rooms energy"],
             "320px 1fr 1fr 300px", "1.45fr 1fr", [hero, rooms, clim, en], owner)
    v["subview"] = True
    v["back_path"] = "/ura-v9/rooms"
    return v


def zones(R, room_pairs, order):
    """room_pairs: [(room_record, room_ents)]. Returns {zone: E} in display order."""
    zm = next((o for o in R.entry_opts.values() if isinstance(o.get("zones"), dict)), {})
    cfgs = zm.get("zones", {})
    out = {}
    for z in [z for z in order if z] + sorted(set(cfgs) - set(order)):
        rs = [(r, e) for r, e in room_pairs if (r["zone"] or "") == z]
        if not rs:
            continue
        out[z] = zone_ents(R, z, cfgs.get(z, {}), rs)
    # HVAC zones that serve two house zones
    for z, E in out.items():
        others = [o for o, F in out.items() if o != z and E["hz"] and F["hz"] == E["hz"]]
        E["shared"] = ", ".join(others)
    return out
