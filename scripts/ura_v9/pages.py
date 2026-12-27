"""ura-v9 Climate, Energy, Security, People, House health, Quick actions, Cameras, Devices offline (plan D3)."""
from __future__ import annotations

import re

from views import tile, view, small_btn, TEMPLATES, vscale, back_bar
import js
import setup_page


def sw_row(entity, label, tap=None, conf=None, icon=None, txt=None):
    """Row with a switch drawn from the entity state; tap toggles (optional confirmation). icon = optional leading glyph."""
    TEMPLATES.setdefault("v9_swrow", {"custom_fields": {"b": "[[[ " + js.ICONS + r""" const s=entity?entity.state:'unavailable';const on=['on','open','unlocked','opening'].includes(s);
const lab=variables.label;const sub=variables.sub||'';const tx=variables.txt||null;
const g=variables.icon?`<span style="flex-shrink:0;width:30px;height:30px;border-radius:9px;display:flex;align-items:center;justify-content:center;background:${on?'rgba(95,196,207,.16)':'rgba(255,255,255,.05)'};color:${on?'#5fc4cf':'#aab2b8'}">${ic(variables.icon,18)}</span>`:'';
return `<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;width:100%">${g}<span style="flex:1;text-align:left;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0">${lab} <span style="color:#8a9299;font-weight:400">${tx?'':(sub?sub:(['on','off'].includes(s)?'':s))}</span></span>${tx?`<span style="flex-shrink:0;font-size:13px;color:${(tx[s]||[s,'#8a9299'])[1]}">${(tx[s]||[s])[0]}</span>`:`<span style="flex-shrink:0;width:38px;height:22px;border-radius:11px;background:${on?'#2c6268':'#3a3f44'};position:relative"><span style="position:absolute;top:3px;left:${on?19:3}px;width:16px;height:16px;border-radius:50%;background:${on?'#5fc4cf':'#8a9299'}"></span></span>`}</div>` ]]]"""}})
    t = tap or {"action": "toggle"}
    if conf:
        t = dict(t, confirmation={"text": conf})
    return {"type": "custom:button-card", "template": "v9_swrow", "entity": entity, "variables": {"label": label, "icon": icon or "", **({"txt": txt} if txt else {})},
            "show_name": False, "show_icon": False, "show_state": False, "tap_action": t, "hold_action": {"action": "more-info"},
            "styles": {"card": [{"background": "#16181a"}, {"border-radius": "12px"}, {"padding": "9px 12px"}, {"box-shadow": "none"}, {"border": "none"},
                                {"color": "#eceff1"}, {"font-family": "'Open Sans',sans-serif"}, {"font-size": "14px"}],
                       "grid": [{"grid-template-areas": '"b"'}], "custom_fields": {"b": [{"width": "100%"}]}}}


def stack(cards, gap=6, cols=None):
    if cols:
        return {"type": "custom:layout-card", "layout_type": "custom:grid-layout",
                "layout": {"grid-template-columns": f"repeat({cols}, 1fr)", "grid-gap": f"{gap}px", "margin": "0"}, "cards": cards}
    return {"type": "vertical-stack", "cards": cards, "card_mod": {"style": f"#root {{ gap: {gap}px; }}"}}


def at(top, left="18px", right="18px", bottom=None):
    s = [{"position": "absolute"}, {"left": left}, {"right": right}, {"z-index": "2"}]
    s.append({"top": vscale(top)} if top else {"bottom": bottom})
    return s


HDR = r"""return CSS+`<div class="row" style="align-items:flex-start"><div><div style="font-size:28px;font-weight:300;line-height:1.2">${E.title}</div>${E.sub?`<div class="s" style="font-size:14px;margin-top:4px">${E.sub}</div>`:''}</div>${E.note?`<div class="sm gold" style="text-align:right;padding-top:8px">${E.note}</div>`:''}</div>`;"""


def header(area, title, sub, note=""):
    return tile(area, HDR, E={"title": title, "sub": sub, "note": note}, css=[{"background": "none"}, {"border": "none"}, {"padding": "2px 4px"}, {"cursor": "default"}, {"overflow": "visible"}, {"height": "auto"}])


# ======================================================================= CLIMATE
CL_ZONE = r"""
const t=N(A(E.z,'current_temperature'));const hum=N(A(E.z,'current_humidity'));const pr=V(E.p);const act=A(E.z,'hvac_action')||'';
const lo=parseFloat(A(E.z,'target_temp_low')),hi=parseFloat(A(E.z,'target_temp_high'));const name=(A(E.p,'zone_name')||'Zone').replace('Entertainment + Master Suite','Main + Master').replace('Back Hallway','Back Hall');
const col=pr==='home'?'#eac578':'#5fc4cf';
const pills=['home','away','sleep','wake'].map(p=>`<span style="flex:1;text-align:center;border-radius:10px;padding:9px 0;font-weight:600;font-size:14px;background:${p===pr?(p==='home'?'#3a3222':'#1f3033'):'#16181a'};color:${p===pr?col:'#aab2b8'}">${cap(p)}</span>`).join('');
const X=(v)=>Math.max(0,Math.min(100,(v-60)/25*100));const tc=parseFloat(t);
let why=A(E.z,'decision_summary');if(!why){const rr=A(E.p,'retreat_reason');const es=A(E.z,'hvac_empty_since');const occ=A(E.z,'occupied_rooms')||[];
 why=pr==='home'&&occ.length?`${cap(pr)} · ${occ.slice(0,2).join(', ')} in use`:(es?`${cap(pr)} · empty since ${T12(es)}`:cap(pr));}
return CSS+`<div class="row">${hd('thermo',name,`${t??'—'}° · ${hum??'—'}% · ${act||'idle'}`,pr==='home'?'w':'')}<span style="font-size:24px;font-weight:300;color:${col}">${cap(pr)}</span></div>

${isNaN(lo)||isNaN(hi)?'':`<div style="position:relative;height:34px;margin:10px 6px 0"><div style="position:absolute;left:0;right:0;top:13px;height:8px;border-radius:4px;background:#16181a"></div>
<div style="position:absolute;left:${X(lo)}%;width:${X(hi)-X(lo)}%;top:13px;height:8px;border-radius:4px;background:${col}"></div>
<div style="position:absolute;left:calc(${X(lo)}% - 11px);top:6px;width:22px;height:22px;border-radius:50%;background:#fff"></div><div style="position:absolute;left:calc(${X(hi)}% - 11px);top:6px;width:22px;height:22px;border-radius:50%;background:#fff"></div>
${isNaN(tc)?'':`<div style="position:absolute;left:calc(${X(tc)}% - 1px);top:0;width:2px;height:34px;background:#eceff1;opacity:.6"></div>`}</div>
<div class="row sm dim" style="margin:2px 6px 0"><span>heat ${lo}°</span><span>now ${t}°</span><span>cool ${hi}°</span></div>`}
${HV()}<div class="grow"></div><div class="why" style="margin-top:8px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;flex-shrink:0">${why}</div>`;
"""

# HVAC occupancy (its own machinery, not presence): zone rollup + per-room hvac_occupied (v8 Climate parity)
CL_HVOCC = r"""
const HV=()=>{const z=S(E.z)?S(E.z).attributes:{};const pend=z.pending_arm_rooms||[];const ho=z.any_room_hvac_occupied;const rel=z.hvac_release_at,es=z.hvac_empty_since,ad=z.away_due_at;
 const R=E.hr.filter(r=>V(r[1])==='on');
 let st=pend.length?`<span class="orange">Confirming ${pend.join(', ')}</span>`:ho&&!rel?'<span class="gold">In use</span>':ho&&rel?`<span class="gold">Frees ${T12(rel)}</span>`:es?`<span class="dim">Empty since ${T12(es)}</span>`:'<span class="dim">Empty</span>';
 if(ad){const m=Math.max(0,Math.round((TD(ad)-Date.now())/60000));st+=` <span class="orange">· away ${T12(ad)} (${m} min)</span>`;}
 const KN={nudge:'AC nudge',compromise:'Halfway hold',banking:'Pre-cool',preheat:'Pre-heat',egress_pause:'Window pause'};
 const bw=(A(E.bw,'active_borrows')||[]).filter(x=>x.zone===z.zone_id).map(x=>`<span class="teal"> · ${KN[x.kind]||cap(x.kind)} to ${T12(x.expires_at)}</span>`).join('');
 const ch=R.map(r=>{const a=S(r[1]).attributes;const h=a.hold_expires_at;const ev=a.source==='evidence'||a.evidence_active;return `<span class="gold">${r[2]}${!ev&&ok(h)?' <span class="dim">to '+T12(h)+'</span>':''}</span>`}).join('<span class="dim"> · </span>');
 return `<div class="sm" style="margin-top:8px"><b>Heating & cooling sees</b> ${st}</div>${ch||bw?`<div class="xs ell" style="margin-top:3px;flex-shrink:0">${ch}${bw}</div>`:''}`};
"""

CL_BEHAV = r"""
const on=V(E.sw)==='on';const H=E.hvac;const k=E.kind;let st='';
const qr=A(H,'quick_returns_today');const qrs=qr&&typeof qr==='object'?Object.values(qr).reduce((a,b)=>a+b,0):(qr||0);
if(k==='fast')st=`${A(H,'fast_entry_runs_today')??0} fast entries · ${qrs} quick returns`;
if(k==='presets')st=`${V(E.s1)??0} preset overrides active`;
if(k==='sweep')st=`${A(H,'vacancy_sweeps_today')??0} sweeps today`;
if(k==='prearr')st=`${A(H,'pre_arrival_triggers_today')??0} triggers today`;
if(k==='precool')st=`${A(H,'pre_cool_likelihood')??'—'}% likely${A(H,'pre_cool_skip_reason')?' · '+cap(A(H,'pre_cool_skip_reason')):''}`;
if(k==='nudge')st=`${V(E.s1)??0} nudges · ${V(E.s2)??0} resets today`;
if(k==='ease')st=`${N(V(E.s1),1)??0} kWh avoided this cycle`;
if(k==='keep')st=`${V(E.s1)??0} manual changes today`;
if(k==='fans')st=`${(A(H,'active_fans')||0)} fans running`;
if(k==='covers')st=A(H,'covers_closed')?'covers closed':'covers open';
return CSS+`<div class="row"><span style="font-size:15px;font-weight:600">${E.name}</span><span style="flex-shrink:0;width:38px;height:22px;border-radius:11px;background:${on?'#2c6268':'#3a3f44'};position:relative"><span style="position:absolute;top:3px;left:${on?19:3}px;width:16px;height:16px;border-radius:50%;background:${on?'#5fc4cf':'#8a9299'}"></span></span></div><div class="sm teal" style="margin-top:6px">${st}</div>`;
"""

CL_SAVED = r"""
return CSS+`${hd('check','Saved by climate','AC ease-off | estimate','g')}<div style="display:flex;gap:18px;margin-top:14px"><div><div class="mid green">$${N(V(E.cyc),2)??'—'}</div><div class="sm dim">this cycle</div></div><div><div class="mid">$${N(V(E.day),2)??'—'}</div><div class="sm dim">today</div></div></div>
<div class="sm dim" style="margin-top:10px">${N(V(E.kwh),1)??'—'} kWh avoided in 30 days</div>`;
"""

CL_WATCH = r"""
const an=V(E.anom);const n=A(E.anom,'active_anomalies')||0;const bad=!['normal','nominal','ok'].includes(an);
return CSS+`${hd('pulse','Watch','Manual changes + anomalies','o')}<div class="grow"></div>
<div class="li" style="margin:0 0 6px"><span>Manual changes today</span><b>${V(E.comp)??0}</b></div>
<div class="li" style="margin:0 0 6px;${bad?'background:rgba(200,116,12,.15)':''}"><span class="${bad?'orange':''}">HVAC anomaly · ${cap(an)}</span><b class="${bad?'orange':''}">${n}</b></div><div style="height:44px"></div>`;
"""


# Behaviour rows by registry unique_id (entity ids differ per house). (key, label, switch uid, stat 1 uid, stat 2 uid)
HVAC_BEHAVIOURS = [
    ("fast", "Quick room response", "hvac_fast_room_response", None, None),
    ("presets", "Presets follow the house", "energy_dynamic_preset_enabled", "hvac_coordinator_active_preset_overrides", None),
    ("sweep", "Empty-zone setback", "hvac_zone_sweep", None, None),
    ("prearr", "Pre-arrival", "hvac_pre_arrival", None, None),
    ("precool", "Pre-cool (energy)", "hvac_pre_conditioning_enabled", None, None),
    ("nudge", "AC nudge", "hvac_ac_nudge", "hvac_ac_nudges_today", "hvac_ac_resets_today"),
    ("ease", "AC ease-off at peak", "hvac_ac_ramp_master", "hvac_ac_kwh_avoided_billing_cycle", None),
    ("keep", "Keep my changes", "hvac_temp_arrester_override", "hvac_coordinator_compliance", None),
    ("fans", "Fan assist", "hvac_fan_control", None, None),
    ("covers", "Solar covers", "hvac_solar_cover", None, None)]
# battery-house behaviours (AC ease-off at peak + the AC savings tile price kWh against a battery TOU strategy; solar
# covers bank solar for the battery): shown only where a home battery is configured
HVAC_BATTERY_ONLY = ("ease", "covers")

# Zone tile extra for thermostats without presets (ecobee over HomeKit): the held range is read from the thermostat
# itself, since the zone status sensor carries no legs there; URA's preset sensor still names the preset.
CL_ZONE_HELD = CL_ZONE.replace(
    "const lo=parseFloat(A(E.z,'target_temp_low')),hi=parseFloat(A(E.z,'target_temp_high'));",
    "const lo=parseFloat(A(E.z,'target_temp_low')??A(E.c,'target_temp_low')),hi=parseFloat(A(E.z,'target_temp_high')??A(E.c,'target_temp_high'));"
    "const one=parseFloat(A(E.c,'temperature'));const held=!isNaN(lo)&&!isNaN(hi)?`${lo}–${hi}°`:(!isNaN(one)?`${one}°`:'');").replace(
    "${HV()}<div class=\"grow\"></div>",
    "${held?`<div class=\"sm\" style=\"margin:6px 6px 0\"><b>Holding</b> ${held}</div>`:''}${HV()}<div class=\"grow\"></div>")
assert CL_ZONE_HELD.count("Holding") == 1 and "E.c," in CL_ZONE_HELD


def _has_presets(R, climate_entity):
    """The thermostat takes presets (HA ClimateEntityFeature.PRESET_MODE = 16, or it lists preset_modes)."""
    a = (R.state(climate_entity) or {}).get("attributes", {}) if climate_entity else {}
    return bool(a.get("preset_modes")) or bool(int(a.get("supported_features") or 0) & 16)


def climate(R):
    H = R.house
    owner = R.owner_id()
    def U(uid, required=True):
        e = R.hvac_uid("universal_room_automation_" + uid)
        return R.ura_entity(e) if e else R.ura("universal_room_automation_" + uid, required=required)
    hv = U("hvac_coordinator_mode")
    sel = R.ura("universal_room_automation_presence_house_state_override", required=False)
    sel = R.ura_entity(sel) if sel and H.enabled("presence") else None
    zones = []
    import rooms as _rooms
    # room -> HVAC zone by config (room zone -> zone manager zone_thermostat -> zone status climate_entity), never by name
    zcfg = next((o for o in R.entry_opts.values() if isinstance(o.get("zones"), dict)), {}).get("zones", {})
    HR = [[r["title"], R.room(r["entry_id"], "hvac_occupied"), _rooms.short(r["title"]), (zcfg.get(r["zone"] or "", {}) or {}).get("zone_thermostat")]
          for r in R.rooms() if R.room(r["entry_id"], "hvac_occupied")]
    BW = U("hvac_coordinator_thermostat_borrows", required=False)
    hz = R.hvac_zones()
    for i, (zid, st, pre) in enumerate(hz, 1):
        z = R.ura_entity(st)
        p = R.ura_entity(pre) if pre else None
        clim = (R.state(z) or {}).get("attributes", {}).get("climate_entity")
        E = {"z": z, "p": p, "hr": [h[:3] for h in HR if clim and h[3] == clim], "bw": BW}
        body = CL_HVOCC + CL_ZONE
        if clim and not _has_presets(R, clim):
            E["c"] = R.ext(clim)
            body = CL_HVOCC + CL_ZONE_HELD
        zones.append(tile(f"z{i}", body, E=E, tap={"action": "more-info", "entity": R.ext(clim) if clim else z}))
    battery = H.has_battery
    bcards = []
    for k, name, swu, s1, s2 in HVAC_BEHAVIOURS:
        if k in HVAC_BATTERY_ONLY and not battery:
            continue
        sw = U(swu, required=battery)
        if not sw:
            continue
        e = {"kind": k, "name": name, "sw": sw, "hvac": hv, "s1": U(s1, required=battery) if s1 else None, "s2": U(s2, required=battery) if s2 else None}
        c = tile("auto", CL_BEHAV, E=e, tap={"action": "toggle", "entity": e["sw"]}, entity=e["sw"],
                 css=[{"background": "#16181a"}, {"border": "none"}, {"padding": "10px 12px"}, {"border-radius": "14px"}])
        c.pop("view_layout")
        bcards.append(c)
    feats = tile("feat", r"""return CSS+`${hd('auto','What URA does for comfort','""" + f"{len(bcards)} behaviours" + r"""')}`;""",
                 extra={"g": (stack(bcards, 6, 5), at("68px", bottom=None))}, css=[{"cursor": "default"}])
    saved = None
    if battery:
        saved = tile("saved", CL_SAVED, E={"cyc": U("hvac_ac_ramp_savings_billing_cycle"), "day": U("hvac_ac_ramp_savings_today"),
                                           "kwh": U("hvac_ac_kwh_avoided_total")})
    keep = sw_row(U("hvac_temp_arrester_override"), "Keep my changes")
    watch = tile("watch", CL_WATCH, E={"comp": U("hvac_coordinator_compliance"), "anom": U("hvac_coordinator_anomaly")},
                 extra={"k": (keep, at(None, bottom="18px"))})
    cards = []
    if sel:
        vac = small_btn("Vacation · whole house (hold)", {"action": "none"},
                        hold={"action": "perform-action", "perform_action": "select.select_option", "target": {"entity_id": sel}, "data": {"option": "vacation"},
                              "confirmation": {"text": "Put the whole house in Vacation? This also locks out the garage remotes."}},
                        pressed_js=f"states['{sel}'].state==='vacation'", h="44px", radius="12px")
        cards.append({"type": "conditional", "conditions": [{"condition": "user", "users": [owner]}], "card": vac, "view_layout": {"grid-area": "vac"}})
    hdr = header("hdr", "Climate", "Zones run on presets and ranges · tap a zone for its thermostat")
    zn = [f"z{i}" for i in range(1, len(hz) + 1)]
    areas = [" ".join(["hdr"] * len(zn) + ["vac" if sel else "hdr"]), " ".join(zn + ["saved" if saved else "watch"]), " ".join(["feat"] * len(zn) + ["watch"])]
    return view("climate", "Climate", areas, " ".join(["1fr"] * len(zn) + ["280px"]), "64px minmax(252px, auto) 1fr",
                [hdr] + cards + zones + ([saved] if saved else []) + [feats, watch], owner, tablet_full=("vac",) if sel else ())


def climate_stats(R):
    """Climate for a house without the HVAC coordinator page: one tile per Zone Manager thermostat (a thermostat that
    serves two zones shows once, naming both), plus outside conditions from the Home entry."""
    H = R.house
    owner = R.owner_id()
    from views import _stat_name
    stats = [t for t in H.thermostats if R.ext(t["entity"], required=False)]
    cards, names = [], []
    for i, t in enumerate(stats):
        names.append(f"s{i}")
        cards.append(tile(f"s{i}", js.CL_STAT, E={"c": t["entity"], "name": _stat_name(R, t), "zones": " and ".join(t["zones"])},
                          tap={"action": "more-info", "entity": t["entity"]}))
    out_t = R.ext(H.outside_temp, required=False) if H.outside_temp else None
    out_h = R.ext(H.outside_humidity, required=False) if H.outside_humidity else None
    wx = R.ext(H.weather, required=False) if H.weather else None
    if out_t or wx:
        names.append("out")
        cards.append(tile("out", js.CL_OUTSIDE, E={"t": out_t, "h": out_h, "wx": wx}, tap={"action": "more-info", "entity": out_t or wx}))
    sub = ("URA is not controlling the thermostats yet: they run on their own settings · tap one to change it" if not H.enabled("hvac")
           else "Thermostats by zone · tap one to change it")
    hdr = header("hdr", "Climate", sub)
    n = max(len(names), 1)
    return view("climate", "Climate", [" ".join(["hdr"] * n), " ".join(names) if names else "hdr"], " ".join(["1fr"] * n), "64px minmax(252px, auto)",
                [hdr] + cards, owner)


CAR_ROLES_SHOWN = ("range", "fuel", "fuel_range", "battery", "battery_range", "charging", "odometer", "locked", "state", "location", "service", "updated")


def car(R):
    """Car page: each vehicle device of a known vehicle integration (house.CAR_PLATFORMS), roles by translation_key;
    warnings = the device's problem binary sensors, openings = its door/window binary sensors (registry device class)."""
    H = R.house
    owner = R.owner_id()
    cards, areas = [], []
    for i, c in enumerate(H.cars):
        E = {k: R.ext(c["roles"][k]) if c["roles"].get(k) else None for k in CAR_ROLES_SHOWN}
        E["name"] = c["name"]
        bins = [x for x in c["entities"] if x.startswith("binary_sensor.")]
        E2 = dict(name=c["name"], problems=[R.ext(x) for x in bins if R.device_class(x) == "problem"],
                  openings=[R.ext(x) for x in bins if R.device_class(x) in ("door", "window")])
        cards.append(tile(f"c{i}", js.CAR_HERO, E=E, tap={"action": "more-info", "entity": E["range"] or c["entities"][0]}))
        cards.append(tile(f"k{i}", js.CAR_CHECKS, E=E2))
        areas.append(f"c{i} c{i} k{i}")
    hdr = header("hdr", "Car", f"{len(H.cars)} linked · from the car’s own integration")
    return view("car", "Car", ["hdr hdr hdr"] + areas, "1fr 1fr 1fr", "64px " + " ".join(["minmax(300px, auto)"] * len(H.cars)), [hdr] + cards, owner)


def cameras(R):
    """Cameras page (houses without the security coordinator): every enabled camera of the camera NVR integrations
    (house.CAMERA_PLATFORMS, registry), one per device. Wall accounts leave the live view after V9_LIVE_VIEW_CLOSE_S."""
    H = R.house
    owner = R.owner_id()
    cams = [[R.ext(c), n] for c, n in H.cameras]
    cards = [{"type": "picture-entity", "entity": c, "name": n, "show_state": False, "camera_view": "auto",
              "card_mod": {"style": "ha-card { border-radius: 14px !important; overflow: hidden; }"}} for c, n in cams]
    others = [u["id"] for u in R.users if u["id"] != owner and not u.get("system_generated")]
    closer = {"type": "custom:button-card", "show_name": False, "show_icon": False, "show_state": False, "show_label": False,
              "variables": {"close": V9_LIVE_VIEW_CLOSE_S, "back": "/ura-v9/home"}, "update_timer": 10,
              "tap_action": {"action": "none"}, "hold_action": {"action": "none"}, "custom_fields": {"b": CAM_CLOSE_JS},
              "styles": {"card": [{"height": "0"}, {"padding": "0"}, {"margin": "0"}, {"background": "transparent"}, {"box-shadow": "none"}, {"border": "none"}]},
              "visibility": [{"condition": "user", "users": others}]}
    grid = {"type": "custom:layout-card", "layout_type": "custom:grid-layout",
            "layout": {"grid-template-columns": "repeat(3,1fr)", "grid-gap": "10px", "margin": "0"}, "cards": cards}
    body = {"type": "vertical-stack", "cards": [closer, grid], "view_layout": {"grid-area": "grid"}, "card_mod": {"style": "#root { gap: 0; }"}}
    hdr = header("hdr", "Cameras", f"{len(cams)} cameras · tap one for live")
    return view("cameras", "Cameras", ["hdr", "grid"], "1fr", "64px auto", [hdr, body], owner, scroll=True)


# ======================================================================= ENERGY
EN_POSTURE = r"""
const rate=parseFloat(A(E.tou,'import_rate'));const nxt=A(E.tou,'next_period');const hrs=A(E.tou,'hours_until_transition');
const sit=V(E.sit);const grid=V(E.grid)==='on';const inc=V(E.inc);
const chipT=(t,w)=>`<span class="pchip" style="background:${w?'rgba(200,116,12,.25)':'#1f3033'};color:${w?'#f0a35a':'#5fc4cf'}">${t}</span>`;
const $=e=>{const x=parseFloat(V(e));return isNaN(x)?'—':'$'+x.toFixed(2)};
const li=(a,b,c='')=>`<div class="row" style="padding:5px 0;border-top:1px solid rgba(255,255,255,.06)"><span class="sm dim">${a}</span><span class="${c}" style="font-size:19px;font-weight:600">${b}</span></div>`;
const col=(t,body)=>`<div style="min-width:0"><div class="xs dim" style="text-transform:uppercase;letter-spacing:.06em;font-weight:600;margin-bottom:4px">${t}</div>${body}</div>`;
const H=(parseFloat(V(E.l1))||0)+(parseFloat(V(E.l2))||0);const net=parseFloat(V(E.net));const pv=parseFloat(V(E.pv));const bp=parseFloat(A(E.bs,'battery_power'));const soc=parseFloat(V(E.soc));
const kw=x=>isNaN(x)?'—':Math.abs(x).toFixed(1);
const src=[!isNaN(pv)&&pv>0.05?`solar ${kw(pv)}`:'',!isNaN(bp)&&bp>0.1?`battery ${kw(bp)}`:'',!isNaN(net)&&net>0.05?`grid ${kw(net)}`:''].filter(Boolean);
// One glanceable line: what the battery is doing and until when (structured attributes, not the engineering reason string)
const b=S(E.bs)?S(E.bs).attributes:{};const nt=b.next_high_rate_transition,np=b.next_high_rate_transition_period;const cw=b.charge_window_opens_at;const fut=t=>t&&TD(t)>Date.now();
let syn='';const sc=isNaN(soc)?'':Math.round(soc)+'%';
if(inc&&inc!=='none')syn=`Storm watch: holding the battery at ${sc}.`;
else if(!grid)syn=`Off grid: the battery (${sc}) is running the house.`;
else if(b.attain_state==='holding'||/HOLD|hold/.test(b.reason||''))syn=`Holding the battery at ${sc}${fut(nt)?` for the ${T12(nt)} ${cap(np||'peak').toLowerCase()}`:''}.`;
else if(!isNaN(bp)&&bp<-0.2)syn=`Charging the battery (${sc})${fut(cw)?'':''}.`;
else if(!isNaN(bp)&&bp>0.2)syn=`The battery (${sc}) is covering the house.`;
else syn=EW(b.reason||'').split(/[.;]/)[0];
const fk=parseFloat(V(E.fc));const sol=b.solar_day_class;
if(!isNaN(fk))syn+=` Solar today: ${Math.round(fk)} kWh${sol?' ('+sol+')':''}.`;
return CSS+`<div class="row" style="flex-wrap:wrap;row-gap:6px"><div class="cap">Energy</div><div class="pw" style="display:flex;gap:6px;flex-wrap:wrap">${chipT(grid?'Grid connected':'Off grid',!grid)}${chipT('Situation '+(sit||'—'),sit&&sit!=='normal')}${chipT(inc&&inc!=='none'?'Storm: '+inc:'No storm hold',inc&&inc!=='none')}</div></div>
<div class="ph" style="font-size:20px;font-weight:300;line-height:1.35;margin-top:10px">${syn}</div>
<div class="mg" style="display:grid;grid-template-columns:1fr 0.9fr 1.1fr 1.2fr;gap:24px;margin-top:12px">
${col('House now',`<div class="big">${kw(H/1000)}<span class="u">kW</span></div><div class="sm" style="margin-top:6px">${src.length?'from '+src.join(' · ')+' kW':''}</div>`)}
${col('Rate now',`<div class="big">${isNaN(rate)?'—':(rate*100).toFixed(1)}<span class="u">¢</span></div><div class="sm" style="margin-top:6px">${cap(V(E.tou))}</div><div class="sm dim">${nxt?cap(nxt)+(hrs?' in '+hrs+' h':''):''}</div>`)}
${col('Spent',li('Today',$(E.cost))+li('This cycle',$(E.cyc_cost))+li('Bill forecast',$(E.bill)))}
${col('Saved vs grid prices',li('Today',$(E.saved),'green')+li('This cycle',$(E.cyc_saved),'green')+li('All time',$(E.life),'green'))}</div>
${(()=>{
// Energy today, one compact strip (operator 2026-12-16). The battery has only lifetime counters (Envoy discharged /
// charged), so today = live counter - its value at the HOUSE's midnight. The midnight value is the recorder's hourly
// statistic 'state' for the hour ending at midnight, fetched once per house day; the live part comes from the state
// itself, so it never lags. (12-27: the earlier 'change since midnight' fetch lagged up to an hour, and it began at the
// PHONE's midnight: a Lagos phone on the Chicago house showed Battery out 32.2 vs 8.2 kWh.)
const Q=window.__v9etd=window.__v9etd||{els:new Set(),b:null,at:0,busy:false};try{if(this&&this.setConfig)Q.els.add(this)}catch(e){}
const _n=new Date(),_w=HD(_n),_w0=new Date(_w);_w0.setHours(0,0,0,0);const m=new Date(_w0.getTime()-(_w.getTime()-_n.getTime()));const dkey=_w0.toDateString();
if(Q.day!==dkey){Q.b=null;Q.at=0;Q.day=dkey}
const bids=[E.bdis,E.bchg].filter(Boolean);
if(bids.length&&!Q.b&&hass&&hass.connection&&!Q.busy&&Date.now()-Q.at>60000){Q.busy=true;Q.at=Date.now();
 hass.connection.sendMessagePromise({type:'recorder/statistics_during_period',start_time:new Date(m.getTime()-3600000).toISOString(),end_time:m.toISOString(),period:'hour',statistic_ids:bids,types:['state'],units:{energy:'kWh'}})
 .then(r=>{Q.busy=false;if(Q.day!==dkey)return;const b={};bids.forEach(id=>{const q=((r||{})[id]||[]).slice(-1)[0];const v=q?parseFloat(q.state):NaN;if(!isNaN(v))b[id]=v});Q.b=b;Q.els.forEach(el=>{if(el.isConnected){try{el.setConfig(el._config)}catch(e){}}else Q.els.delete(el)})})
 .catch(()=>{Q.busy=false});}
const kwhNow=id=>{const s=id&&states[id];if(!s)return NaN;const v=parseFloat(s.state);const u=(s.attributes||{}).unit_of_measurement;return isNaN(v)?NaN:v*(u==='MWh'?1000:(u==='Wh'?0.001:1))};
const today=id=>{const b=Q.b&&Q.b[id];const v=kwhNow(id);return b==null||isNaN(v)?NaN:Math.max(0,v-b)};
const n=x=>{const v=parseFloat(x);return isNaN(v)?NaN:v};const f=v=>isNaN(v)?'—':v.toFixed(1);
const gin=n(A(E.exp_imp,'import_kwh')),gout=n(V(E.exp)),sol=n(V(E.solt)),bout=today(E.bdis),
// Battery in from the same Envoy lifetime counter as Battery out: URA's sun/grid split counters undercount charging
// (5.0 / 2.0 / 1.8 kWh short on 12-21/22/23), and every missed kWh read as extra House used. Split kept as a fallback.
bin=(v=>isNaN(v)?n(V(E.bcg))+n(V(E.bcs)):v)(today(E.bchg));
const used=gin-gout+sol+bout-bin;const net=gin-gout;
const it=(l,v,c='')=>`<div style="min-width:0"><div class="xs dim" style="white-space:nowrap">${l}</div><div class="${c}" style="font-size:19px;font-weight:600;white-space:nowrap">${f(v)}<span class="xs dim" style="font-weight:400"> kWh</span></div></div>`;
const ci=n(A(E.cyc_cost,'import_kwh_cycle')),co=n(A(E.cyc_cost,'export_kwh_cycle'));
return `<div style="margin-top:14px;padding-top:10px;border-top:1px solid rgba(255,255,255,.08)"><div class="row" style="margin-bottom:6px"><span class="xs dim" style="text-transform:uppercase;letter-spacing:.06em;font-weight:600">Energy today</span><span class="xs dim">This cycle: ${f(ci)} in · ${f(co)} out kWh</span></div>
<div class="mg" style="display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:12px">${it('Grid in',gin)}${it('Grid out',gout,'green')}${it(isNaN(net)||net>=0?'Net import':'Net export',Math.abs(net))}${it('Solar',sol,'gold')}${it('Battery out',bout)}${it('Battery in',bin)}${it('House used',used)}</div></div>`})()}`;
"""

EN_FLOW = r"""
const L1=()=>{const gp=parseFloat(V(E.gp));if(!isNaN(gp)&&gp>=1000)return 'drawing';return (E.l1s||[]).some(x=>V(x)==='on')?'ready':'off'};const L1KW=()=>{const gp=parseFloat(V(E.gp));return isNaN(gp)?'—':Math.max(0,(gp-180)/1000).toFixed(1)};
const pv=parseFloat(V(E.pv));const bd=parseFloat(V(E.bd));const soc=N(V(E.soc));const L=(parseFloat(V(E.l1))||0)+(parseFloat(V(E.l2))||0);
const net=parseFloat(V(E.net));const evs=V(E.evs);
const box=(x,t,v,c)=>`<g><rect x="${x}" y="50" width="150" height="70" rx="16" fill="#16181a" stroke="${c}" stroke-opacity=".5"/><text x="${x+75}" y="78" fill="#eceff1" font-size="14" font-weight="600" text-anchor="middle" font-family="Open Sans">${t}</text><text x="${x+75}" y="100" fill="${c}" font-size="13" text-anchor="middle" font-family="Open Sans">${v}</text></g>`;
const prow=(a,v,c)=>`<div class="row" style="padding:7px 0;border-top:1px solid rgba(255,255,255,.05)"><span class="sm" style="font-weight:600;color:${c}">${a}</span><span class="sm">${v}</span></div>`;
const plist=`<div class="po" style="margin-top:8px">${prow('House',(L/1000).toFixed(1)+' kW','#eceff1')}${prow('Solar',isNaN(pv)?'—':pv.toFixed(1)+' kW','#e9b85c')}${prow('Battery',`${soc??'—'}% · ${isNaN(bd)?'—':(bd>=0?'discharging ':'charging ')+Math.abs(bd).toFixed(1)+' kW'}`,'#7cc68d')}${prow('Grid',isNaN(net)?'—':(net>=0?net.toFixed(1)+' kW import':(-net).toFixed(1)+' kW export'),'#5fc4cf')}${prow('EV',(L1()==='drawing'?'L1 '+L1KW()+' kW':(evs==='charging'&&L1()==='ready'?'Idle':cap(evs||'—'))),'#8a9299')}</div>`;
// Arrows follow live power (operator 2026-12-16): drawn solid only while that flow is happening, faded otherwise.
// Signs: bd > 0 battery discharging, < 0 charging; net > 0 importing, < 0 exporting. The solar -> house curve is the
// draft-2 design (docs/dashboard-prototypes/ura-v9/gen_b2.py:229) the first build dropped.
const TH=0.05;const sOn=!isNaN(pv)&&pv>TH;const bChg=!isNaN(bd)&&bd<-TH;const bDis=!isNaN(bd)&&bd>TH;
const gIn=!isNaN(net)&&net>TH;const gOut=!isNaN(net)&&net<-TH;const evOn=L1()==='drawing'||evs==='charging';
const mk=(id,c)=>`<marker id="${id}" markerWidth="8" markerHeight="8" refX="6" refY="4" orient="auto"><path d="M0 0L8 4L0 8z" fill="${c}"/></marker>`;
const ln=(d,on,c,w=3,dash='')=>on?`<path d="${d}" stroke="${c}" stroke-width="${w}" fill="none"${dash?` stroke-dasharray="${dash}"`:''} marker-end="url(#${c==='#e9b85c'?'as':c==='#7cc68d'?'ab':c==='#5fc4cf'?'ag':'ax'})"/>`:`<path d="${d}" stroke="#3a3f44" stroke-width="2" fill="none" stroke-dasharray="2 6" opacity=".7"/>`;
return CSS+`${hd('bolt','Power right now','Envoy + SPAN | live')}${plist}<svg class="wo" width="100%" height="128" viewBox="0 0 1150 128" preserveAspectRatio="xMidYMid meet" style="margin-top:4px">
<defs>${mk('as','#e9b85c')}${mk('ab','#7cc68d')}${mk('ag','#5fc4cf')}${mk('ax','#8a9299')}</defs>
${ln('M655 85 H995',evOn,'#8a9299',2)}${ln('M75 50 Q 300 0 570 48',sOn,'#e9b85c')}${sOn?'<text x="320" y="16" fill="#8a9299" font-size="11" font-family="Open Sans">solar → house direct</text>':''}
${box(0,'Solar',isNaN(pv)?'—':pv.toFixed(1)+' kW','#e9b85c')}${box(250,'Battery',`${soc??'—'}% · ${isNaN(bd)?'—':(bd>=0?'−':'+')+Math.abs(bd).toFixed(1)} kW`,'#7cc68d')}${box(500,'House',(L/1000).toFixed(1)+' kW','#eceff1')}
${box(750,'Grid',isNaN(net)?'—':(net>=0?'+'+net.toFixed(1)+' kW import':net.toFixed(1)+' kW export'),'#5fc4cf')}${box(1000,'EV',(L1()==='drawing'?'L1 '+L1KW()+' kW':(evs==='charging'&&L1()==='ready'?'Idle':cap(evs||'—'))),'#8a9299')}
${ln('M150 85 H245',sOn&&bChg,'#e9b85c')}${ln('M400 85 H495',bDis,'#7cc68d')}
${gOut?ln('M655 85 H745',true,'#5fc4cf',2,'4 4'):ln('M745 85 H655',gIn,'#5fc4cf',2,'4 4')}</svg>`;
"""

EN_STRAT = r"""
const b=E.bs;const ct=A(b,'command_trail')||{};const rs=(ct.reserve_soc)||{};
const cell=(a,v)=>`<div class="li" style="margin:0;flex-direction:column;align-items:flex-start;gap:2px"><span class="xs dim">${a}</span><span style="font-weight:600">${v}</span></div>`;
const cw=A(b,'charge_window_opens_at');
const agree=rs.commanded&&rs.hardware_enforced?`Reserve check: URA ${rs.commanded.value} · battery ${Math.round(rs.hardware_enforced.value)}${rs.cloud_oracle?' · Enphase cloud '+Math.round(parseFloat(rs.cloud_oracle.value)):''}`:'';
return CSS+`${hd('bolt','Battery strategy',`${cap(V(b))}${(()=>{const p=A(b,'arbitrage_phase');return p&&!['n/a','none','idle'].includes(String(p).toLowerCase())?' | arbitrage '+cap(p):''})()}`,'g')}
<div class="mg" style="display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin-top:12px">
${cell('Reserve now',(A(b,'current_commanded_reserve')??'—')+'%')}${cell('Peak buffer',(A(b,'buffer_need_pct')??A(b,'peak_buffer_target')??'—')+'%')}${cell('Charge window',cw?T12(cw):'—')}
${cell('Tonight’s drain',(A(b,'current_offpeak_drain_target')??'—')+'%')}${cell('Battery',(N(A(b,'soc'))??'—')+'%')}${cell('Arbitrage','$'+(N(V(E.arb),2)??'—')+' today · $'+(N(V(E.arbc),2)??'—')+' cycle')}
${cell('Efficiency',(N(parseFloat(V(E.eff))*100,1)??'—')+'% measured')}${cell('Hardware',(A(b,'hardware_noncompliance_state')||{}).reserve_soc&&(A(b,'hardware_noncompliance_state')).reserve_soc.active?'not obeying':'obeying commands')}${cell('Grid charge',A(b,'grid_charge_withheld_untrusted')?'withheld':'allowed')}</div>
<div class="why" style="margin-top:10px">${agree}</div>`;
"""

EN_STORM = r"""
const s=V(E.inc);const clear=!s||s==='none';
return CSS+`${hd('cloud','Inclement weather',`NWS + forecast | ${clear?'clear':s}`,clear?'g':'o')}<div class="mid ${clear?'green':'orange'}" style="margin-top:12px">${clear?'No hold':cap(s)}</div>
<div class="sm dim" style="margin-top:6px">${cap(A(E.inc,'inclement_reason')||'')}</div><div class="grow"></div><div class="xs dim">Storm reserve floor ${A(E.inc,'inclement_reserve_floor')??'—'}%</div>`;
"""

# Tonight's EV charging window, shared by the EV tile (onset stepper) and the Rates tile (window on the TOU bar).
# Onset = time.ura_energy_coordinator_ev_charge_onset_time; finish = onset + typical kWh needed / measured L2 rate
# (the charging plan's last evaluation). No rate measured -> no finish shown (never a made-up number).
EV_WIN = r"""
const _sch=A(E.tou,'schedule_today')||[];const _hh=x=>{const q=String(x).split(':');return parseFloat(q[0])*60+(parseFloat(q[1])||0)};
const OT=String(V(E.on)||'');const om=(()=>{const q=OT.split(':');const h=parseInt(q[0]),m=parseInt(q[1]);return isNaN(h)?null:h*60+(m||0)})();
const ovn=V(E.ovn)==='on';const _in=(E.plan&&(A(E.plan,'last_eval_snapshot')||{}).inputs)||{};const _kw=parseFloat(_in.charger_rate_kw);const _need=parseFloat(V(E.need));
const _fm=om!=null&&_kw>0.5&&_need>0?Math.round((om+_need/_kw*60)/15)*15:null;const fm=_fm!=null&&_fm-om<1440?_fm:null;const flong=_fm!=null&&fm==null;
const perAt=m=>{const x=((m%1440)+1440)%1440;const r=_sch.find(q=>_hh(q.start)<=x&&x<(_hh(q.end)||1440));return r?r.period:''};
const hm12=m=>{const x=((Math.round(m)%1440)+1440)%1440;let h=Math.floor(x/60);const mm=x%60;const ap=h>=12?'PM':'AM';h=h%12||12;return [h+':'+String(mm).padStart(2,'0'),ap]};
const PL={off_peak:'Off-peak',mid_peak:'Mid-peak',peak:'Peak'};
"""

EN_EV = r"""
const rng=N(V(E.cx_range));const soc=N(V(E.cx_soc));const plan=V(E.plan);const evs=V(E.evs);const L1=()=>{const gp=parseFloat(V(E.gp));if(!isNaN(gp)&&gp>=1000)return 'drawing';return (E.l1s||[]).some(x=>V(x)==='on')?'ready':'off'};const L1KW=()=>{const gp=parseFloat(V(E.gp));return isNaN(gp)?'—':Math.max(0,(gp-180)/1000).toFixed(1)};const l1=L1();const l2kw=(parseFloat(V(E.ra))||0)+(parseFloat(V(E.rb))||0);const evst=l2kw>0.1||l1==='drawing'?'Charging':(evs==='charging'?'Idle':cap(evs));
const W9=window.__v9ev=window.__v9ev||{};W9.h=hass;W9.id=E.on;if(W9.pend==null||om===W9.pend||Date.now()-(W9.pendAt||0)>5000){W9.pend=null;W9.m=om;}
if(!W9.step)W9.step=d=>{const w=window.__v9ev;if(w.m==null||!w.h||!w.id)return;const n=((w.m+d)%1440+1440)%1440;w.m=n;w.pend=n;w.pendAt=Date.now();w.h.callService('time','set_value',{entity_id:w.id,time:String(Math.floor(n/60)).padStart(2,'0')+':'+String(n%60).padStart(2,'0')+':00'})};
const sb=(d,l,a)=>`<button type="button" aria-label="${a}" onclick="window.__v9ev.step(${d});event.stopPropagation()" style="pointer-events:auto;cursor:pointer;border:0;border-radius:12px;min-width:48px;min-height:46px;background:#22262a;color:#eceff1;font:600 20px 'Open Sans',sans-serif;flex-shrink:0">${l}</button>`;
let note='';if(!ovn)note='<span class="dim">Overnight start is off: cars start charging when they plug in.</span>';
else if(om!=null){const pr=perAt(om);const fp=fm!=null?perAt(fm):'';const ms=A(E.plan,'must_start_by_dt');const msf=ms&&TD(ms)>Date.now();
 note=`${PL[pr]||cap(pr)}.${fm!=null?` ${Math.round(_need)} kWh done ≈${hm12(fm).join(' ')}.`:(flong?` ${Math.round(_need)} kWh takes over a day at the measured rate.`:'')}${fp&&fp!==pr?` <span class="orange">Runs into ${(PL[fp]||fp).toLowerCase()} rates.</span>`:''}${msf?` URA starts it by ${T12(ms)} regardless.`:''}`;}
const tv=om!=null?hm12(om):['—',''];
const ONS=`<style>@media (max-width:700px){.ons{flex-wrap:wrap}.ons .onn{flex-basis:100%!important}.ons .onl{width:100%!important}}</style><div class="ons" style="margin-top:12px;padding:10px 12px;border-radius:12px;background:#16181a;display:flex;align-items:center;gap:14px;row-gap:8px;${ovn?'':'opacity:.7'}">
<span class="onl" style="font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:#7c858c;font-weight:600;width:104px;flex-shrink:0;line-height:1.3">Overnight start</span>
${sb(-30,'−','Start 30 minutes earlier')}<span style="font-size:30px;font-weight:300;line-height:1;white-space:nowrap;min-width:84px;text-align:center">${tv[0]}<span style="font-size:14px;color:#8a9299;margin-left:4px">${tv[1]}</span></span>${sb(30,'+','Start 30 minutes later')}
<span class="onn teal" style="font-size:13.5px;line-height:1.4;flex:1 1 0;min-width:0">${note}</span></div>`;
const cell=(a,b,c)=>`<div class="li" style="margin:0;flex-direction:column;align-items:flex-start;gap:4px;position:relative;overflow:hidden">${a}${b}${c}</div>`;
const _PR=A(E.evs,'pause_reason_human')||{};const _lab=k=>k==='garage_a'?'Garage A':k==='garage_b'?'Garage B':(E.l1s||[]).includes(k)?'L1':((S(k)||{}).attributes||{}).friendly_name||k;const _g={};Object.entries(_PR).forEach(([k,r])=>{if(!r)return;const l=_lab(k);(_g[r]=_g[r]||[]);if(!_g[r].includes(l))_g[r].push(l)});const why=evs==='paused'?Object.entries(_g).map(([r,ls])=>`<b>${ls.join(' + ')}</b> ${r}`).join('<span class="dim"> · </span>'):'';
const _sc=evst==='Charging'?['#5fc4cf','rgba(95,196,207,.18)']:evst==='Paused'?['#f0a35a','rgba(240,163,90,.18)']:['#c4cbd0','rgba(255,255,255,.08)'];const _ms=A(E.plan,'must_start_by_dt');const PLANW={hold_pre_eval:'checking shortly whether to pause for the battery',eval_transition:'deciding whether to pause for the battery',transitioned:'cars paused so the battery drains first',must_start_forced:'starting now'+(_ms?' (due by '+T12(_ms)+')':'')+' so the car finishes'};const planw=PLANW[plan]?` <span class="dim">· Plan: ${PLANW[plan]}</span>`:'';
const evpill=`<span style="display:inline-block;margin-top:4px;padding:2px 10px;border-radius:999px;font-weight:700;line-height:1.35;color:${_sc[0]};background:${_sc[1]};border:1px solid ${_sc[0]}55">${evst}</span>`;
return CSS+`${hd('car','EV charging',`${evpill}${planw}`)}
${why?`<div class="sm" style="margin-top:14px;padding:8px 12px;line-height:1.45;border-radius:10px;background:rgba(240,163,90,.10);border-left:3px solid #f0a35a"><span class="orange" style="font-weight:600">Why paused: </span>${why}</div>`:''}
<div class="mg" style="display:grid;grid-template-columns:1fr 1fr 1fr 1.2fr;gap:12px;margin-top:12px">
${cell(`<span class="xs dim">CX-90 · Garage A</span>`,`<span class="mid">${soc??'—'}%</span>`,`<span class="xs dim">${rng??'—'} mi range</span><img src="/local/ura_vehicles/cx90_3.png" style="position:absolute;right:-40px;bottom:-4px;width:110px;opacity:.9">`)}
${cell(`<span class="xs dim">BMW X5 · not connected</span>`,`<span class="mid dim">—</span>`,`<span class="xs dim">placeholder until it’s linked</span>`)}
${cell(`<span class="xs dim">Chargers</span>`,`<span class="sm">L2 · A <b>${N(V(E.ra),1)??0}</b> · B <b>${N(V(E.rb),1)??0}</b> kW</span>`,`<span class="sm ${l1==='drawing'?'gold':''}">L1 · Garage A <b>${l1==='drawing'?L1KW()+' kW':l1==='ready'?'on, not drawing':'off'}</b></span><span class="xs dim">${l1==='drawing'?'measured on the garage plugs circuit':l1==='ready'?'plugs on, nothing charging':'wall plugs'}</span>`)}
${cell(`<span class="xs dim">Rules</span>`,`<span class="sm">EV waits until battery ${N(V(E.fill))??'—'}%</span>`,`<span class="xs dim">resumes at ${N(V(E.resume))??'—'}%</span>`)}</div>${ONS}`;
"""

EN_RATES = r"""
const sch=_sch;const PC={off_peak:'#3a6b52',mid_peak:'#b9853f',peak:'#c8641e'};let bar='<div class="sm dim">Schedule appears after the next URA release.</div>';let lg='';
if(Array.isArray(sch)&&sch.length){const now=HD(new Date());const nm=now.getHours()*60+now.getMinutes();const P=m=>(100*m/1440).toFixed(2)+'%';
 let win='',wl='';if(ovn&&om!=null){const a=om,b=fm!=null?fm:om+30;const seg=(x0,x1)=>`<div style="position:absolute;top:21px;height:18px;left:${P(x0)};width:max(4px,${P(x1-x0)});border-radius:6px;background:rgba(95,196,207,.35);border:1px solid #5fc4cf;box-sizing:border-box"></div>`;
  win=b<=1440?seg(a,b):seg(a,1440)+seg(0,b-1440);wl=`<div class="teal" style="position:absolute;top:0;left:min(${P(a)},calc(100% - 120px));font-size:12px;font-weight:600;white-space:nowrap">EV ${hm12(a)[0]}${fm!=null?' → ≈'+hm12(fm)[0]:''}</div>`;}
 bar=`<div style="position:relative;height:66px">`+sch.map(p=>{const a=_hh(p.start),b=_hh(p.end)||1440;return `<div style="position:absolute;top:26px;height:8px;left:calc(${P(a)} + 1px);width:calc(${P(b-a)} - 2px);border-radius:4px;background:${PC[p.period]||'#b9853f'}"></div>`}).join('')+win+wl
 +`<div style="position:absolute;top:18px;height:24px;width:4px;border-radius:2px;background:#eceff1;left:calc(${P(nm)} - 2px)"></div>`
 +`<div class="xs dim" style="position:absolute;left:0;right:0;top:46px;display:flex;justify-content:space-between"><span>12a</span><span>6a</span><span>12p</span><span>6p</span><span>12a</span></div></div>`;
 const seen={};sch.forEach(p=>{if(!(p.period in seen))seen[p.period]=p.rate});
 const sw=(bg,t,bd='')=>`<span style="display:inline-flex;align-items:center;gap:5px"><span style="width:14px;height:6px;border-radius:3px;background:${bg};${bd}"></span>${t}</span>`;
 lg=`<div class="xs dim" style="display:flex;flex-wrap:wrap;gap:6px 12px;margin-top:6px">${['off_peak','mid_peak','peak'].filter(k=>k in seen).map(k=>sw(PC[k],`${PL[k]}${seen[k]!=null?' '+(seen[k]*100).toFixed(1)+'¢':''}`)).join('')}${win?sw('rgba(95,196,207,.35)','EV charging tonight','border:1px solid #5fc4cf;box-sizing:border-box'):''}</div>`;}
return CSS+`${hd('bolt','Rates today',cap(A(E.tou,'season')||'')+' TOU')}<div style="margin-top:10px">${bar}</div>${lg}
<div class="sm dim" style="margin-top:8px">Now ${(parseFloat(A(E.tou,'import_rate'))*100).toFixed(1)}¢ · with delivery ${(parseFloat(A(E.tou,'effective_import_rate'))*100).toFixed(1)}¢</div><div class="xs dim">${parseInt(V(E.mo))>0?`Meter feed down ${V(E.mo)} days: billing from URA counters`:''}</div>`;
"""

# EV charge history (V9-EV-ONSET-AND-HISTORY-1): daily energy per charger from recorder long-term statistics, one fetch
# of ~400 days shared by every open copy (refreshed every 30 min). Chargers, not cars: cars move between chargers.
# L2 chargers read their own Emporia EVSE circuits. The Garage A L1 is a smart plug with no meter, so its energy is
# estimated from the garage plugs circuit: the day's use above that circuit's usual level (25th percentile of the
# surrounding 31 days), counted only when it is over 2 kWh so ordinary fridge/freezer swings do not read as charging.
# Today is a part day, so its base is scaled by the share of the day gone (it subtracted a whole day's base before).
# Measured 12-17 over 7 days of minute data: circuit base ~180 W (median, L1 off), L1 charging adds ~1.40 kW (p10-p90 1.29-1.46).
EN_EVH = r"""
const H=window.__v9evh=window.__v9evh||{els:new Set(),r:null,at:0,busy:false,mode:'d'};
try{if(this&&this.setConfig)H.els.add(this)}catch(e){}
const rr=()=>H.els.forEach(el=>{if(el.isConnected){try{el.setConfig(el._config)}catch(e){}}else H.els.delete(el)});
H.rr=rr;const ids=[E.a,E.b,E.p].filter(Boolean);
if(hass&&hass.connection&&ids.length&&!H.busy&&Date.now()-H.at>1800000){H.busy=true;
 hass.connection.sendMessagePromise({type:'recorder/statistics_during_period',start_time:new Date(Date.now()-400*864e5).toISOString(),period:'day',statistic_ids:ids,types:['change'],units:{energy:'kWh'}})
 .then(r=>{H.r=r||{};H.at=Date.now();H.busy=false;rr()}).catch(()=>{H.busy=false;H.at=Date.now()-1500000});}
const dk=d=>d.getFullYear()+'-'+(d.getMonth()+1)+'-'+d.getDate();const mk=d=>d.getFullYear()+'-'+(d.getMonth()+1);
const MO=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
const day=id=>{const o={};((H.r||{})[id]||[]).forEach(q=>{const c=parseFloat(q.change);if(!isNaN(c))o[dk(HD(new Date(q.start)))]=c});return o};
const A2=day(E.a),B2=day(E.b),PG=day(E.p);
const today=HD(new Date());const D=[];for(let i=399;i>=0;i--){const d=new Date(today.getFullYear(),today.getMonth(),today.getDate()-i);D.push(d)}
const cl=v=>Math.max(0,Math.min(80,v||0));const pv=D.map(d=>PG[dk(d)]);
const l1=D.map((d,i)=>{const v=pv[i];if(v==null)return 0;const w=pv.slice(Math.max(0,i-15),i+16).filter(x=>x!=null).sort((a,b)=>a-b);if(w.length<7)return 0;const fr=i===D.length-1?Math.max(0.05,(today.getHours()*60+today.getMinutes())/1440):1;const base=w[Math.floor(w.length*0.25)]*fr;const x=v-base;return x>2?x:0});
const rows=D.map((d,i)=>({d,a:cl(A2[dk(d)]),b:cl(B2[dk(d)]),l:cl(l1[i])}));
const mode=H.mode==='m'?'m':'d';let bars;
if(mode==='d')bars=rows.slice(-30).map(x=>({k:`${MO[x.d.getMonth()]} ${x.d.getDate()}`,a:x.a,b:x.b,l:x.l,n:+(x.a>3)+ +(x.b>3)}));
else{const m={};rows.forEach(x=>{const k=mk(x.d);const o=m[k]=m[k]||{k:MO[x.d.getMonth()]+(x.d.getMonth()===0?' ’'+String(x.d.getFullYear()).slice(2):''),a:0,b:0,l:0,n:0};o.a+=x.a;o.b+=x.b;o.l+=x.l;o.n+=(x.a>3)+(x.b>3)});
 const ks=[];for(let i=11;i>=0;i--)ks.push(mk(new Date(today.getFullYear(),today.getMonth()-i,1)));bars=ks.map(k=>m[k]||{k:MO[Number(k.split('-')[1])-1],a:0,b:0,l:0,n:0});}
const sum=f=>bars.reduce((s,x)=>s+f(x),0);const ta=sum(x=>x.a),tb=sum(x=>x.b),tl=sum(x=>x.l),tot=ta+tb+tl;
const k12=new Set();for(let i=11;i>=0;i--)k12.add(mk(new Date(today.getFullYear(),today.getMonth()-i,1)));const inW=mode==='d'?rows.slice(-30):rows.filter(x=>k12.has(mk(x.d)));const sa=inW.filter(x=>x.a>3).length,sb2=inW.filter(x=>x.b>3).length;
const rate=Math.min(...(A(E.tou,'schedule_today')||[]).map(q=>parseFloat(q.rate)).filter(x=>!isNaN(x)));
const mx0=Math.max(1,...bars.map(x=>x.a+x.b+x.l));const step=mode==='d'?10:50;const MX=Math.ceil(mx0/step)*step;
const loading=!H.r;
const tg=(m,t)=>`<button type="button" onclick="window.__v9evh.mode='${m}';window.__v9evh.rr();event.stopPropagation()" style="pointer-events:auto;cursor:pointer;border:0;border-radius:12px;padding:0 14px;height:40px;font:600 13px 'Open Sans',sans-serif;background:${mode===m?'#1f3033':'#16181a'};color:${mode===m?'#5fc4cf':'#eceff1'}">${t}</button>`;
const C=[['#5fc4cf','Garage A · L2',sa?`${sa} ${mode==='d'?'session':'charging day'}${sa>1?'s':''}`:'no sessions',ta,''],['#eac578','Garage A · L1 plug','estimated',tl,'≈'],['#7cc68d','Garage B · L2',sb2?`${sb2} ${mode==='d'?'session':'charging day'}${sb2>1?'s':''}`:'no sessions',tb,'']];
const list=C.map(([c,n,sub,v,pre])=>`<div style="padding:7px 12px;border-radius:12px;background:#16181a;display:flex;align-items:center;gap:10px"><span style="width:12px;height:12px;border-radius:3px;background:${c};flex-shrink:0"></span><span style="flex:1;min-width:0;font-size:14px;line-height:1.3;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${n}<br><span class="xs dim">${sub}</span></span><span style="flex-shrink:0;white-space:nowrap;font-size:20px;font-weight:300;${v>=0.5?'':'color:#8a9299'}">${v>=0.5?pre+Math.round(v):0}<span class="xs dim" style="margin-left:3px">kWh</span></span></div>`).join('');
const pct=v=>(100*v/MX).toFixed(2);
const col=x=>`<div title="${x.k}: ${Math.round(x.a+x.b+x.l)} kWh" style="flex:1;min-width:0;display:flex;flex-direction:column;justify-content:flex-end;height:100%">${x.l>0.05?`<div style="height:${pct(x.l)}%;background:#eac578;border-radius:3px 3px 0 0"></div>`:''}${x.b>0.05?`<div style="height:${pct(x.b)}%;background:#7cc68d;${x.l>0.05?'':'border-radius:3px 3px 0 0'}"></div>`:''}${x.a>0.05?`<div style="height:${pct(x.a)}%;background:#5fc4cf;${x.l>0.05||x.b>0.05?'':'border-radius:3px 3px 0 0'}"></div>`:''}</div>`;
const xl=mode==='d'?[0,7,14,21,29].map(i=>bars[i]?bars[i].k:''):bars.filter((x,i)=>i%2===0||i===bars.length-1).map(x=>x.k);
const chart=`<div class="evc" style="padding:10px 14px 8px;border-radius:12px;background:#16181a;display:flex;gap:8px;height:190px;box-sizing:border-box">
<div class="xs dim" style="display:flex;flex-direction:column;justify-content:space-between;text-align:right;width:24px;padding-bottom:18px"><span>${MX}</span><span>${MX/2}</span><span>0</span></div>
<div style="flex:1;display:flex;flex-direction:column;min-width:0"><div style="position:relative;flex:1;display:flex;gap:${mode==='d'?3:6}px;align-items:flex-end;border-bottom:1px solid #2c3034">
<div style="position:absolute;left:0;right:0;top:0;border-top:1px dashed #24282b"></div><div style="position:absolute;left:0;right:0;top:50%;border-top:1px dashed #24282b"></div>${bars.map(col).join('')}</div>
<div class="xs dim" style="display:flex;justify-content:space-between;height:18px;padding-top:4px;white-space:nowrap">${xl.map(t=>`<span>${t}</span>`).join('')}</div></div></div>`;
const sub=loading?'Loading from the recorder…':`${mode==='d'?'Last 30 days':'Last 12 months'} · ${Math.round(tot)} kWh${isFinite(rate)&&tot>0?` · about $${Math.round(tot*rate)} at off-peak`:''}`;
return CSS+`<style>.evh{display:grid;grid-template-columns:290px minmax(0,1fr);gap:12px;align-items:start;margin-top:12px}@media (max-width:700px){.evh{grid-template-columns:minmax(0,1fr)}.evh .evc{order:-1}}</style>
<div class="row pw" style="gap:12px"><div style="flex:1 1 auto;min-width:0">${hd('chart','EV charge history',sub)}</div><div style="display:flex;gap:8px;flex-shrink:0">${tg('d','30 days')}${tg('m','12 months')}</div></div>
<div class="evh"><div style="display:flex;flex-direction:column;gap:8px">${list}<div class="xs dim" style="padding:0 4px">L1 has no meter: estimated from the garage plugs circuit above its usual use.</div></div>${loading?'<div class="evc sm dim" style="padding:40px 14px">Loading…</div>':chart}</div>`;
"""

EN_INFRA = r"""
const units=E.units.map(u=>({s:N(V(u[0])),h:N(V(u[1])),c:V(u[2])}));
const bank=units.map(u=>`<div style="flex:1;padding:10px 6px;border-radius:12px;background:#16181a;text-align:center"><div style="height:56px;width:24px;margin:0 auto;border-radius:6px;background:#22262a;position:relative;overflow:hidden"><div style="position:absolute;left:0;right:0;bottom:0;height:${u.s||0}%;background:#7cc68d"></div></div><div class="sm" style="margin-top:6px;font-weight:600">${u.s??'—'}%</div><div class="xs dim">health ${u.h??'—'}%</div><div class="xs dim">${u.c??'—'} cycles</div></div>`).join('');
const row=(i,a,b,c)=>`<div class="li" style="margin-top:6px"><span class="row" style="gap:8px;justify-content:flex-start"><span class="${c}">${ic(i,18)}</span>${a}</span><span class="xs ${c==='green'?'dim':c}">${b}</span></div>`;
const gs=V(E.gen),gt=V(E.gentext);const ups1=V(E.ups1),ups2=V(E.ups2);
return CSS+`${hd('bolt','Microgrid health','Every box between the street and the outlets')}<div class="bank" style="display:flex;gap:8px;margin-top:12px">${bank}</div><style>@media (max-width:700px){.bank{flex-wrap:wrap}.bank>div{flex:1 0 calc(33% - 8px)!important}}</style>
${row('bolt','Utility grid',V(E.grid)==='on'?'Connected':'Not connected',V(E.grid)==='on'?'green':'orange')}
${row('home','SPAN panels',`main relay ${V(E.relay)||'—'}`,V(E.relay)==='closed'?'green':'orange')}
${row('sun','Envoy + microinverters',V(E.envoy)==='on'?`Online · ${N(V(E.pv),1)} kW`:'Offline',V(E.envoy)==='on'?'green':'orange')}
${row('pulse','Emporia mains (cross-check)',`${N(V(E.emp),1)??'—'} kWh from grid today`,'green')}
${row('bolt','Generac',`${gs||'—'}${gt&&gs!=='Ready to run'?' · '+gt.split('.')[0]:''}`,gs&&gs.toLowerCase().includes('ready')?'green':'orange')}
${row('power','AV closet UPS',`${ups1||'—'} · ${N(V(E.ups1c))??'—'}%`,ups1==='Online'?'green':'orange')}
${(()=>{const okk=ok(ups2);const rt=parseFloat(V(E.ups2r));return row('power','Study A closet UPS',okk?`${ups2} · ${N(V(E.ups2b))??'—'}% · ${N(V(E.ups2l))??'—'}% load${isNaN(rt)?'':' · '+Math.round(rt/60)+' min'}`:'Not reporting',ups2==='Online'?'green':'orange')})()}`;
"""

EN_SAVED = r"""
const $=e=>{const x=parseFloat(V(e));return isNaN(x)?'—':'$'+x.toFixed(2)};
const hdr=`<div class="row xs dim" style="padding:4px 0"><span style="flex:1"></span><span style="width:52px;text-align:right">Today</span><span style="width:62px;text-align:right">Cycle</span><span style="width:72px;text-align:right">All time</span></div>`;
const r=(n,sub,a,b,c,cl='')=>`<div class="row" style="padding:8px 0;border-top:1px solid rgba(255,255,255,.06);align-items:flex-start"><span style="flex:1;min-width:0"><span class="sm" style="font-weight:600">${n}</span><div class="xs dim">${sub}</div></span><span class="sm ${cl}" style="width:52px;text-align:right">${a}</span><span class="sm ${cl}" style="width:62px;text-align:right">${b}</span><span class="sm ${cl}" style="width:72px;text-align:right">${c}</span></div>`;
return CSS+`${hd('check','Where the savings come from','Compared with buying every kWh from the grid at the rate of the moment','g')}<div style="margin-top:10px">${hdr}
${r('Battery timing','URA’s own work',$(E.arb_d),$(E.arb_c),$(E.arb_l),'green')}
${r('Solar used at home','would happen without URA',$(E.pa_d),$(E.pa_c),$(E.pa_l),'teal')}
${r('Total','',$(E.today),$(E.cyc),$(E.life))}</div>
<div class="xs dim" style="margin-top:10px">Battery timing: URA charges cheap and discharges at peak. Solar: panels serve the house instead of the grid. All time = since ${E.since}.</div>
<div class="xs dim" style="margin-top:6px">${N(V(E.kwh))??'—'} kWh avoided this cycle · tomorrow’s cost forecast ${$(E.tom)}</div>`;
"""

SECTION = r"""return CSS+`<div style="font-size:22px;font-weight:300">${E.t}</div><div class="xs dim">${E.s}</div>`;"""


def section(t, s=""):
    c = tile("auto", SECTION, E={"t": t, "s": s}, css=[{"background": "none"}, {"border": "none"}, {"padding": "14px 4px 2px"}, {"height": "auto"}, {"cursor": "default"}])
    c.pop("view_layout")
    return c


def grid2(cards, cols="2fr 1fr", h="auto", tablet_stack=False):
    """tablet_stack: one column on tablets too (phoneify reads and removes the marker)."""
    for c in cards:
        c.pop("view_layout", None)
    lay = {"grid-template-columns": cols, "grid-gap": "12px", "margin": "0", "grid-auto-rows": h}
    if tablet_stack:
        lay["v9_tablet_cols"] = "minmax(0, 1fr)"
    return {"type": "custom:layout-card", "layout_type": "custom:grid-layout", "layout": lay, "cards": cards}


EN_CHART = r"""
// Recorder statistics for today (5-minute means), fetched once per page every 5 min and shared by both charts.
const ST=window.__v9st=window.__v9st||{els:new Set(),data:{},at:0,busy:false,day:''};
try{if(this&&this.setConfig)ST.els.add(this)}catch(e){}
const _n=new Date(),_w=HD(_n),_off=_w.getTime()-_n.getTime();const _w0=new Date(_w);_w0.setHours(0,0,0,0);const d0=new Date(_w0.getTime()-_off);const dk=_w0.toDateString();
if(hass&&hass.connection&&!ST.busy&&(ST.day!==dk||Date.now()-ST.at>300000)){ST.busy=true;
 hass.connection.sendMessagePromise({type:'recorder/statistics_during_period',start_time:d0.toISOString(),period:'5minute',statistic_ids:E.all,types:['mean']})
 .then(r=>{ST.data=r||{};ST.at=Date.now();ST.day=dk;ST.busy=false;ST.els.forEach(el=>{if(el.isConnected){try{el.setConfig(el._config)}catch(e){}}else ST.els.delete(el)})})
 .catch(()=>{ST.busy=false;ST.at=Date.now()-240000});}
const hrs=ms=>(ms-d0.getTime())/3600e3;
const ser=(id,k=1)=>{const b={};(ST.data[id]||[]).forEach(p=>{if(p.mean==null)return;const h=hrs(p.start);const s=Math.floor(h*2)/2;(b[s]=b[s]||[]).push(p.mean*k)});return Object.keys(b).map(Number).sort((a,c)=>a-c).map(h=>[h+0.25,b[h].reduce((a,c)=>a+c,0)/b[h].length])};
const W=E.w,H=170,PL=46,PR=8,PT=8,PB=20;const X=t=>PL+(W-PL-PR)*Math.max(0,Math.min(24,t))/24;
let MAX=1;const Y=v=>PT+(H-PT-PB)*(1-Math.max(0,v)/MAX);
const line=(pts,col,dash='',wd=2,op=1)=>pts.length?`<path d="${pts.map((p,i)=>(i?'L':'M')+X(p[0]).toFixed(1)+' '+Y(p[1]).toFixed(1)).join(' ')}" fill="none" stroke="${col}" stroke-width="${wd}" stroke-dasharray="${dash}" stroke-linejoin="round" opacity="${op}"/>`:'';
const area=(pts,col,op)=>pts.length?`<path d="M${X(pts[0][0]).toFixed(1)} ${Y(0)} ${pts.map(p=>'L'+X(p[0]).toFixed(1)+' '+Y(p[1]).toFixed(1)).join(' ')} L${X(pts[pts.length-1][0]).toFixed(1)} ${Y(0)} Z" fill="${col}" opacity="${op}"/>`:'';
const step=(pts,col,dash)=>{if(!pts.length)return '';let d='M'+X(pts[0][0]-0.25).toFixed(1)+' '+Y(pts[0][1]).toFixed(1);pts.forEach(p=>{d+=' H'+X(p[0]-0.25).toFixed(1)+' V'+Y(p[1]).toFixed(1)+' H'+X(p[0]+0.25).toFixed(1)});return `<path d="${d}" fill="none" stroke="${col}" stroke-width="2" stroke-dasharray="${dash}"/>`};
const sch=A(E.tou,'schedule_today')||[];const hm=s=>{const [h,m]=String(s).split(':').map(Number);return h+(m||0)/60};
const bands=()=>sch.filter(r=>r.period&&r.period!=='off_peak').map(r=>{const a=hm(r.start),b=hm(r.end)||24;const e=b>a?b:24;const pk=r.period==='peak';return `<rect x="${X(a)}" y="${PT}" width="${X(e)-X(a)}" height="${H-PT-PB}" fill="${pk?'rgba(216,140,60,.16)':'rgba(216,140,60,.08)'}"/><text x="${(X(a)+X(e))/2}" y="${PT+11}" fill="#b98a55" font-size="10" text-anchor="middle">${pk?'Peak':'Mid-peak'}</text>`}).join('');
const nowH=hrs(Date.now());
const axis=(ticks,fmt)=>[0,6,12,18,24].map(i=>`<text x="${X(i)}" y="${H-5}" fill="#8a9299" font-size="11" text-anchor="${i===0?'start':i===24?'end':'middle'}">${String(i).padStart(2,'0')}</text>`).join('')+ticks.map(v=>`<line x1="${PL}" x2="${W-PR}" y1="${Y(v)}" y2="${Y(v)}" stroke="rgba(255,255,255,.06)"/><text x="${PL-4}" y="${Y(v)+4}" fill="#6b737a" font-size="10" text-anchor="end">${fmt(v)}</text>`).join('')+`<line x1="${X(nowH)}" x2="${X(nowH)}" y1="${PT}" y2="${H-PB}" stroke="#eceff1" stroke-dasharray="2 3" opacity=".35"/>`;
const leg=(items)=>`<div class="pw" style="display:flex;gap:12px;flex-wrap:wrap;justify-content:flex-end">${items.map(([c,t,d])=>`<span class="xs dim" style="display:inline-flex;align-items:center;gap:5px">${d==='band'?`<span style="width:12px;height:12px;border-radius:3px;background:rgba(216,140,60,.35)"></span>`:`<span style="width:14px;height:0;border-top:2px ${d?'dashed':'solid'} ${c}"></span>`}${t}</span>`).join('')}</div>`;
let body='',capn='',lg='';
if(E.kind==='solar'){
 const sol=ser(E.sol),house=ser(E.house,0.001);const fc=(A(E.fc,'detailedForecast')||[]).map(p=>[hrs(new Date(p.period_start).getTime())+0.25,p.pv_estimate]);
 MAX=Math.max(2.5,...sol.map(p=>p[1]),...house.map(p=>p[1]),...fc.map(p=>p[1]))*1.08;MAX=Math.ceil(MAX/2.5)*2.5;
 const tk=[MAX/3,2*MAX/3].map(v=>Math.round(v*2)/2);
 body=bands()+axis(tk,v=>v+' kW')+area(sol,'#e3b45f',.22)+line(sol,'#e3b45f','',2.2)+line(fc,'#c9a25a','5 4',1.6,.9)+line(house,'#eceff1','',1.6,.8);
 const sofar=sol.reduce((a,p)=>a+p[1]*0.5,0),fsofar=fc.filter(p=>p[0]<=nowH).reduce((a,p)=>a+p[1]*0.5,0);
 const tot=N(A(E.cls,'forecast_today_kwh')),tm=N(V(E.tmr));
 const ftot=fc.reduce((a,p)=>a+p[1]*0.5,0),fleft=fc.filter(p=>p[0]>nowH).reduce((a,p)=>a+p[1]*0.5,0);
 const fk=parseFloat(V(E.fc));const FT=isNaN(fk)?ftot:fk;
 if(fc.length){const pk=fc.reduce((a,p)=>p[1]>a[1]?p:a);body+=`<text x="${X(pk[0])}" y="${Math.max(PT+22,Y(pk[1])-8)}" fill="#e3c27e" font-size="13" font-weight="700" text-anchor="middle">${Math.round(FT)} kWh forecast</text>`;}
 capn=`<b style="color:#e3c27e">${Math.round(FT)} kWh forecast today</b>`+(sol.length&&fsofar>0.5?` · ${sofar.toFixed(1)} made so far (${sofar>=fsofar?'ahead of':'behind'} the ${fsofar.toFixed(1)} expected) · ${fleft.toFixed(0)} still to come`:fleft>0.5?` · ${fleft.toFixed(0)} kWh still to come`:'')+(tm!=null?` · tomorrow ${tm} kWh`:'')+'.';
 lg=leg([['#e3b45f','Solar'],['#c9a25a','Forecast',1],['#eceff1','House'],['','Peak rates','band']]);
}else{
 const soc=ser(E.soc),res=ser(E.res);MAX=100;
 body=bands()+axis([25,50,75],v=>v+'%')+area(soc,'#5fc4cf',.16)+line(soc,'#5fc4cf','',2.2)+step(res,'#7cc68d','4 3');
 if(soc.length){const lo=soc.reduce((a,p)=>p[1]<a[1]?p:a),hi=soc.reduce((a,p)=>p[1]>a[1]?p:a);const t=h=>{const d=new Date(d0.getTime()+h*3600e3);return T12(d)};
  capn=`Low ${Math.round(lo[1])}% at ${t(lo[0]-0.25)}, high ${Math.round(hi[1])}%; reserve ${Math.round(res.length?res[res.length-1][1]:0)}% now.`;}
 lg=leg([['#5fc4cf','Battery'],['#7cc68d','Reserve',1],['','Peak rates','band']]);
}
const loading=!Object.keys(ST.data).length;
return CSS+`<div class="row" style="align-items:flex-start;flex-wrap:wrap;row-gap:8px"><div style="flex:1 0 auto">${hd(E.kind==='solar'?'sun':'bolt',E.title,E.sub)}</div>${lg}</div>
<div style="margin-top:8px">${loading?'<div class="sm dim" style="padding:40px 0">Loading today’s statistics…</div>':`<svg viewBox="0 0 ${W} ${H}" width="100%" style="display:block;font-family:'Open Sans',sans-serif">${body}</svg>`}</div>
<div class="grow"></div><div class="why" style="margin-top:6px">${capn}</div>`;
"""




def energy(R):
    owner = R.owner_id()
    U = R.ura_entity
    bs, tou = U("sensor.ura_energy_coordinator_battery_strategy"), U("sensor.ura_energy_coordinator_tou_period")
    # L1 chargers (Garage A wall plugs, unmetered): the sockets URA is configured to drive (CM option energy_l1_charger_entities)
    l1s = [R.ext(x, required=False) for x in next((o.get("energy_l1_charger_entities") for o in R.entry_opts.values() if o.get("energy_l1_charger_entities")), [])]
    l1s = [x for x in l1s if x]
    post = tile("auto", EN_POSTURE, E=dict(tou=tou, bs=bs, cost=U("sensor.ura_energy_coordinator_energy_cost_today"), exp=U("sensor.ura_energy_coordinator_energy_export_today"), exp_imp=U("sensor.ura_energy_coordinator_energy_import_today"), solt=R.ext("sensor.solar_production_today", required=False), bcg=U("sensor.ura_energy_coordinator_battery_charged_from_grid_today"), bcs=U("sensor.ura_energy_coordinator_battery_charged_from_sun_today"), bdis=R.ext("sensor.envoy_482543015950_lifetime_battery_energy_discharged", required=False), bchg=R.ext("sensor.envoy_482543015950_lifetime_battery_energy_charged", required=False), saved=U("sensor.ura_energy_coordinator_energy_savings_total_today"),
                                           sit=U("sensor.ura_energy_coordinator_energy_situation"), grid=R.ext("binary_sensor.enpower_482348004678_grid_status"),
                                           inc=U("sensor.ura_energy_coordinator_inclement_state"), cyc_saved=U("sensor.ura_energy_coordinator_energy_savings_total_this_cycle"),
                                           cyc_cost=U("sensor.ura_energy_coordinator_energy_cost_this_cycle"), bill=U("sensor.ura_energy_coordinator_predicted_bill"),
                                           life=U("sensor.ura_energy_coordinator_energy_savings_total_lifetime"),
                                           l1=R.ext("sensor.span_panel_current_power"), l2=R.ext("sensor.span_panel_current_power_2"), net=U("sensor.ura_energy_coordinator_net_consumption"),
                                           pv=R.ext("sensor.envoy_482543015950_current_power_production"), soc=R.ext("sensor.envoy_482543015950_battery"),
                                           fc=R.ext("sensor.solcast_pv_forecast_forecast_today", required=False)),
                css=[{"background": "linear-gradient(135deg,#1d3a3d 0%,#1f2224 65%)"}, {"padding": "22px"}, {"height": "auto"}])
    flow = tile("auto", EN_FLOW, E=dict(pv=R.ext("sensor.envoy_482543015950_current_power_production"), bd=R.ext("sensor.envoy_482543015950_current_battery_discharge"),
                                        soc=R.ext("sensor.envoy_482543015950_battery"), l1=R.ext("sensor.span_panel_current_power"), l2=R.ext("sensor.span_panel_current_power_2"),
                                        net=U("sensor.ura_energy_coordinator_net_consumption"), evs=U("sensor.ura_energy_coordinator_ev_charging_status"), l1s=l1s, gp=R.ext("sensor.garage_plugs_power_minute_average", required=False)),
                css=[{"height": "200px"}], extra={"td": (small_btn("Top draws →", {"action": "navigate", "navigation_path": "/ura-v9/energy-draws"}, h="40px", radius="12px"),
                                                         [{"position": "absolute"}, {"right": "18px"}, {"top": "18px"}, {"z-index": "2"}])})
    gcard = lambda title, ents: {"type": "statistics-graph", "title": title, "entities": ents, "days_to_show": 1, "period": "5minute", "chart_type": "line",
                                 "stat_types": ["mean"], "card_mod": {"style": "ha-card { background: linear-gradient(165deg,#272a2d 0%,#1d1f21 100%) !important; border-radius: 18px !important; border: 1px solid rgba(255,255,255,.04) !important; box-shadow:none !important; height: 100%; } .card-header { font-family: 'Open Sans'; font-size: 16.5px; font-weight: 600; color: #eceff1; }"}}
    ids = dict(sol=R.ext("sensor.envoy_482543015950_production_ct_power"), house=R.ext("sensor.span_panel_current_power"),
               soc=R.ext("sensor.envoy_482543015950_battery"), res=R.ext("sensor.envoy_482543015950_reserve_battery_level"))
    allids = [v for v in ids.values() if v]
    # V9-ENERGY-GRAPHS-SVG-1 option A: static SVG from recorder statistics + Solcast forecast + TOU bands (no chart library)
    g1 = tile("auto", EN_CHART, E=dict(kind="solar", title="Solar vs house · today", sub="kW | 30-min", w=600, all=allids, tou=tou, sol=ids["sol"], house=ids["house"],
                                      fc=R.ext("sensor.solcast_pv_forecast_forecast_today", required=False), tmr=R.ext("sensor.solcast_pv_forecast_forecast_tomorrow", required=False),
                                      cls=U("sensor.ura_energy_coordinator_solar_day_class", required=False)),
              timer=60, css=[{"height": "100%"}, {"min-height": "320px"}], tap={"action": "more-info", "entity": ids["sol"]})
    g2 = tile("auto", EN_CHART, E=dict(kind="batt", title="Battery today", sub="% | reserve floor", w=380, all=allids, tou=tou, soc=ids["soc"], res=ids["res"]),
              timer=60, css=[{"height": "100%"}, {"min-height": "320px"}], tap={"action": "more-info", "entity": ids["soc"]})
    strat = tile("auto", EN_STRAT, E=dict(bs=bs, arb=U("sensor.ura_energy_coordinator_arbitrage_savings_today"), arbc=U("sensor.ura_energy_coordinator_arbitrage_savings_this_cycle"),
                                          eff=U("sensor.ura_energy_coordinator_battery_efficiency_measured")), css=[{"height": "100%"}, {"min-height": "300px"}])
    storm = tile("auto", EN_STORM, E=dict(inc=U("sensor.ura_energy_coordinator_inclement_state")), css=[{"height": "100%"}, {"min-height": "300px"}])
    evw = dict(on=U("time.ura_energy_coordinator_ev_charge_onset_time", required=False), ovn=U("switch.ura_energy_coordinator_ev_charge_onset_overnight", required=False),
               need=U("number.ura_energy_coordinator_dp_needed_kwh_garage_a", required=False), plan=U("sensor.ura_energy_coordinator_ev_charging_plan"), tou=tou)
    ev = tile("auto", EV_WIN + EN_EV, E=dict(evw, cx_range=R.ext("sensor.garage_a_2025_cx_90_phev_preferred_fuel_distance_remaining"), cx_soc=R.ext("sensor.garage_a_2025_cx_90_phev_preferred_charge_level"),
                                    plan=U("sensor.ura_energy_coordinator_ev_charging_plan"), evs=U("sensor.ura_energy_coordinator_ev_charging_status"), l1s=l1s, gp=R.ext("sensor.garage_plugs_power_minute_average", required=False),
                                    ra=U("sensor.ura_energy_coordinator_ev_charge_rate_garage_a"), rb=U("sensor.ura_energy_coordinator_ev_charge_rate_garage_b"),
                                    fill=U("number.ura_energy_coordinator_fill_priority_soc"), resume=U("number.ura_energy_coordinator_resume_ev_at_battery_soc")),
              css=[{"height": "100%"}, {"min-height": "230px"}], extra={"cn": (small_btn("Charge now 30 min", {"action": "perform-action", "perform_action": "button.press", "target": {"entity_id": U("button.ura_energy_coordinator_evse_force_charge_30_min")}},
                                                                 h="40px", radius="12px"), [{"position": "absolute"}, {"right": "18px"}, {"top": "18px"}, {"z-index": "2"}])})
    rates = tile("auto", EV_WIN + EN_RATES, E=dict(evw, mo=U("sensor.ura_energy_coordinator_meter_outage_days")), css=[{"height": "100%"}, {"min-height": "230px"}])
    # Chargers, not cars (operator 2026-12-10: cars move between chargers). Emporia per-EVSE circuits; L1 inferred from garage plugs.
    evh = tile("auto", EN_EVH, E=dict(a=R.ext("sensor.garage_a_energy_today", required=False), b=R.ext("sensor.garage_b_energy_today", required=False),
                                      p=R.ext("sensor.garage_plugs_energy_today", required=False), tou=tou), css=[{"height": "auto"}])
    ids = ["492432007622", "492432020546", "492432021078", "492432021081", "492451005488", "492451005492", "492451006223", "492451006228"]
    units = [[R.ext(f"sensor.encharge_{i}_battery"), R.ext(f"sensor.iq_battery_hacs_{i}_health"), R.ext(f"sensor.iq_battery_hacs_{i}_cycle_count")] for i in ids]
    infra = tile("auto", EN_INFRA, E=dict(units=units, grid=R.ext("binary_sensor.enpower_482348004678_grid_status"), relay=R.ext("sensor.span_panel_main_relay_state"),
                                          envoy=U("binary_sensor.ura_energy_coordinator_energy_envoy_available"), pv=R.ext("sensor.envoy_482543015950_current_power_production"),
                                          emp=R.ext("sensor.mains_vue_3_mainsfromgrid_energy_today"), gen=R.ext("sensor.generac_2325624_status_2"), gentext=R.ext("sensor.generac_2325624_status_text_2"),
                                          ups1=R.ext("sensor.av_closet_madrone_av_ups_status"), ups1c=R.ext("sensor.av_closet_madrone_av_ups_battery_charge"),
                                          ups2=R.ext("sensor.study_a_closet_cabinet_status"), ups2b=R.ext("sensor.study_a_closet_cabinet_battery_charge", required=False),
                                          ups2l=R.ext("sensor.study_a_closet_cabinet_load", required=False), ups2r=R.ext("sensor.cabinet_battery_runtime", required=False)), css=[{"height": "auto"}, {"min-height": "520px"}])
    pal = U("sensor.ura_energy_coordinator_energy_savings_peak_avoidance_lifetime", required=False)
    since = ((R.state(pal) or {}).get("attributes", {}).get("baseline_since") or "2026-07-26")[:10] if pal else "2026-07-26"
    import datetime as _dt
    since = _dt.date.fromisoformat(since).strftime("%-d %B %Y")
    saved = tile("auto", EN_SAVED, E=dict(arb_d=U("sensor.ura_energy_coordinator_arbitrage_savings_today", required=False), arb_c=U("sensor.ura_energy_coordinator_arbitrage_savings_this_cycle", required=False),
                                          arb_l=U("sensor.ura_energy_coordinator_arbitrage_savings_total", required=False), pa_d=U("sensor.ura_energy_coordinator_energy_savings_peak_avoidance_today", required=False),
                                          pa_c=U("sensor.ura_energy_coordinator_energy_savings_peak_avoidance_this_cycle", required=False), pa_l=pal, since=since,
                                          life=U("sensor.ura_energy_coordinator_energy_savings_total_lifetime"), cyc=U("sensor.ura_energy_coordinator_energy_savings_total_this_cycle"),
                                          today=U("sensor.ura_energy_coordinator_energy_savings_total_today"), cost=U("sensor.ura_energy_coordinator_energy_cost_today"),
                                          kwh=U("sensor.ura_energy_coordinator_energy_kwh_avoided_this_cycle"), tom=U("sensor.universal_room_automation_predicted_cost_tomorrow")),
                  css=[{"height": "520px"}])
    ctl = [("Smart battery fill", "switch.ura_energy_coordinator_size_overnight_grid_fill"), ("Grid arbitrage", "switch.ura_energy_coordinator_grid_arbitrage"),
           ("EV rate timing", "switch.ura_energy_coordinator_ev_tou_management"), ("Pre-cool", "switch.ura_energy_coordinator_energy_saver_pre_cool"),
           ("Load shedding", "switch.ura_energy_coordinator_load_shedding"), ("Grid cap", "switch.ura_energy_coordinator_grid_import_cap"),
           ("Summer export", "switch.ura_energy_coordinator_summer_peak_export"), ("EV on solar", "switch.ura_energy_coordinator_evse_solar_aware_charging"),
           ("Battery-aware EV", "switch.ura_energy_coordinator_battery_aware_ev_charging")]
    rows = [sw_row(U(e), n) for n, e in ctl]
    nums = [("Night drain · excellent sun", "number.ura_energy_coordinator_off_peak_drain_excellent"), ("Night drain · good", "number.ura_energy_coordinator_off_peak_drain_good"),
            ("Night drain · moderate", "number.ura_energy_coordinator_off_peak_drain_moderate"), ("Night drain · poor", "number.ura_energy_coordinator_off_peak_drain_poor"),
            ("Pre-peak fill cap", "number.ura_energy_coordinator_peak_buffer_target"), ("Fill margin", "number.ura_energy_coordinator_overnight_fill_margin")]
    TEMPLATES.setdefault("v9_numrow", {"custom_fields": {"b": r"""[[[ const s=entity?entity.state:'—';const u=entity&&entity.attributes.unit_of_measurement||'';return `<div style="display:flex;justify-content:space-between;width:100%;gap:8px"><span style="color:#cfd5da;min-width:0">${variables.label}</span><b style="white-space:nowrap">${s}${u}</b></div>` ]]]"""}})
    for n, e in nums:
        rows.append({"type": "custom:button-card", "template": "v9_numrow", "entity": U(e), "variables": {"label": n}, "show_name": False, "show_icon": False, "show_state": False,
                     "tap_action": {"action": "more-info"},
                     "styles": {"card": [{"background": "#16181a"}, {"border-radius": "12px"}, {"padding": "9px 12px"}, {"box-shadow": "none"}, {"border": "none"},
                                         {"color": "#eceff1"}, {"font-family": "'Open Sans',sans-serif"}, {"font-size": "14px"}],
                                "grid": [{"grid-template-areas": '"b"'}], "custom_fields": {"b": [{"width": "100%"}]}}})
    controls = tile("auto", r"""return CSS+`${hd('auto','What URA may do','Energy controls · tap a number to change it')}`;""",
                    extra={"g": (stack(rows, 8, 5), [{"margin-top": "14px"}])}, css=[{"height": "auto"}, {"cursor": "default"}])
    # Header + controls flow top-down. With height:auto, button-card centres #container in the card and the
    # absolute-positioned controls covered the header (operator 2026-12-16). Same flow the phone CSS already uses.
    controls["extra_styles"] = ("ha-card { height: auto !important; min-height: 0 !important; justify-content: flex-start !important; } "
                                "#container { display: flex !important; flex-direction: column !important; align-items: stretch !important; "
                                "height: auto !important; margin: 0 !important; } #container > #b { height: auto !important; } "
                                "#container > #g { position: static !important; width: auto !important; }")
    for c in (post, flow):
        c.pop("view_layout")
    cards = [post, flow, section("Graphs", "Today, 30-minute buckets from the recorder · shaded bands = mid-peak and peak rate windows"), grid2([g1, g2], "2fr 1fr"),
             section("Battery strategy", "What the battery is doing and why"), grid2([strat, storm]),
             section("EV charging + rates"), grid2([ev, rates], tablet_stack=True), grid2([evh], "minmax(0, 1fr)"),
             section("Grid + microgrid", "Hardware health, top to bottom"), grid2([infra, saved], tablet_stack=True),
             section("Controls"), controls]
    for c in cards:
        c.pop("view_layout", None)
    v = view("energy", "Energy", ["main"], "1fr", "auto", [{"type": "vertical-stack", "cards": cards, "view_layout": {"grid-area": "main"},
                                                            "card_mod": {"style": "#root { gap: 12px; }"}}], owner, scroll=True)
    return v


EN_DRAWS = r"""
const house=(parseFloat(V(E.l1))||0)+(parseFloat(V(E.l2))||0);
let C=E.c.map(([e,n])=>[e,n,parseFloat(V(e))]).filter(x=>!isNaN(x[2])&&x[2]>=1);
const L1=()=>{const gp=parseFloat(V(E.gp));if(!isNaN(gp)&&gp>=1000)return 'drawing';return (E.l1s||[]).some(x=>V(x)==='on')?'ready':'off'};const L1KW=()=>{const gp=parseFloat(V(E.gp));return isNaN(gp)?'—':Math.max(0,(gp-180)/1000).toFixed(1)};const l1=L1();
// L1 charger = the Garage A smart outlet (one meter-less device, one charger). Its draw is inferred from the Emporia
// garage plugs circuit (minus ~180 W base, measured 12-17) and lives inside SPAN Subpanel: show it as its own row and take it out of Subpanel.
if(l1==='drawing'){const lw=parseFloat(L1KW())*1000;C=C.map(x=>x[0]===E.sub?[x[0],'Subpanel (other loads)',Math.max(0,x[2]-lw)]:x);C.push([E.gp,'Garage A L1 charger (inferred)',lw,1]);}
// Garage B EVSE: SPAN meters it together with Garage B lights and plugs; the Emporia EVSE sensor isolates it.
const gb=parseFloat(V(E.gbe));if(!isNaN(gb)&&gb>=50){C=C.map(x=>x[0]===E.gbs?[x[0],'Garage B lights + plugs',Math.max(0,x[2]-gb)]:x);C.push([E.gbe,'Garage B EVSE',gb]);}
C=C.map(x=>x[0]===E.gae?[x[0],'Garage A EVSE',x[2]]:x);
C.sort((a,b)=>b[2]-a[2]);const top=C.slice(0,16);const mx=Math.max(1,...top.map(x=>x[2]));const shown=top.reduce((a,x)=>a+x[2],0);
const kw=w=>w>=1000?(w/1000).toFixed(2)+' kW':Math.round(w)+' W';
const rows=top.map(([e,n,w,est])=>`<div onclick="this.dispatchEvent(new CustomEvent('hass-more-info',{bubbles:true,composed:true,detail:{entityId:'${e}'}}));event.stopPropagation()" style="pointer-events:auto;cursor:pointer;display:grid;grid-template-columns:minmax(0,1fr) 90px;gap:4px 12px;align-items:center;padding:7px 0;border-top:1px solid rgba(255,255,255,.06)">
<span class="sm ell" style="font-weight:600">${n}</span><span class="sm" style="text-align:right;font-weight:600">${est?'~':''}${kw(w)}</span>
<div style="grid-column:1/3;height:6px;border-radius:3px;background:#16181a;overflow:hidden"><div style="height:100%;width:${(w/mx*100).toFixed(1)}%;border-radius:3px;background:${est?'repeating-linear-gradient(90deg,#e3b45f 0 6px,rgba(227,180,95,.35) 6px 10px)':w>1500?'#e3b45f':'#5fc4cf'}"></div></div>
</div>`).join('');
return CSS+`<div class="row" style="align-items:flex-start"><div><div style="font-size:28px;font-weight:300">Top draws now</div><div class="s" style="font-size:14px">House ${kw(house)} · the ${top.length} biggest circuits make up ${kw(shown)} · tap one for its history</div></div></div>
<div style="margin-top:12px">${rows||'<div class="sm dim">Nothing drawing power</div>'}</div><div class="xs dim" style="margin-top:10px">SPAN circuit meters, live. Panel totals left out. Garage B EVSE is isolated from SPAN’s shared Garage B circuit by its Emporia meter. Garage A L1 charger: ${l1==='drawing'?'drawing '+L1KW()+' kW, inferred from the Emporia garage plugs circuit and taken out of Subpanel':l1==='ready'?'on, not drawing':'off'}.</div>`;
"""


def draws_view(R):
    """Top house draws (v8 'Top draws now', fixed: circuit meters only, chosen by registry, not by name filters)."""
    owner = R.owner_id()
    circ = []
    for e in R.ent.values():
        uid = str(e.get("unique_id", ""))
        if e["platform"] != "span_panel" or not e["entity_id"].startswith("sensor.") or e.get("disabled_by") or not uid.endswith("_power"):
            continue
        if not re.match(r"^span_[^_]+_[0-9a-f]{32}_power$", uid):  # circuit meters carry the 32-hex circuit id; panel meters (site, grid, PV, battery) do not
            continue
        n = ((R.state(e["entity_id"]) or {}).get("attributes", {}).get("friendly_name") or e["entity_id"])
        n = n[:-6] if n.endswith(" Power") else n
        if any(k in n.lower() for k in ("metering kit", "when off grid", "mains emporia", "span left none")):  # meters of meters, not loads
            continue
        circ.append([R.ext(e["entity_id"]), n])
    l1s = [R.ext(x, required=False) for x in next((o.get("energy_l1_charger_entities") for o in R.entry_opts.values() if o.get("energy_l1_charger_entities")), [])]
    t = tile("auto", EN_DRAWS, E=dict(c=circ, l1s=[x for x in l1s if x], sub=R.ext("sensor.span_panel_subpanel_power", required=False),
                                              gbe=R.ext("sensor.garage_b_power_minute_average", required=False), gbs=R.ext("sensor.span_panel_garage_b_evse_power", required=False),
                                              gae=R.ext("sensor.span_panel_garage_a_evse_power", required=False), gp=R.ext("sensor.garage_plugs_power_minute_average", required=False), l1=R.ext("sensor.span_panel_current_power"), l2=R.ext("sensor.span_panel_current_power_2")), timer=30,
             css=[{"height": "auto"}, {"cursor": "default"}])
    t.pop("view_layout", None)
    return {"title": "Top draws", "path": "energy-draws", "subview": True, "back_path": "/ura-v9/energy", "type": "panel",
            "background": __import__("views").BG,
            "cards": [{"type": "vertical-stack", "cards": [back_bar("Energy", "/ura-v9/energy"), t],
                       "card_mod": {"style": "#root { padding: 16px; gap: 12px; max-width: 900px; }"}}]}


# ======================================================================= SECURITY
SEC_HERO = r"""
const arm=V(E.arm);const n=parseInt(V(E.opn)||0);const ents=(A(E.opn,'entries')||[]).map(x=>{const id=x&&x.entity_id;const s=id&&S(id);return x&&x.name||(s&&s.attributes.friendly_name)||id||String(x)});const nm=V(E.nm);
const silent=E.locks.filter(l=>!ok(V(l))).length;const lp=V(E.peri);
const ex=[...(E.gar||[]),...(E.cov||[])].filter(([e])=>e&&['open','opening'].includes(V(e))).map(([e,nm])=>nm);const exs=ex.length>2?`${ex.slice(0,2).join(', ')} +${ex.length-2}`:ex.join(' and ');
return CSS+`<div><div style="font-size:28px;font-weight:300">Security</div><div class="s" style="font-size:14px">${cap(arm)} · ${cap(V(E.hs))}</div></div><div class="grow"></div>
<div style="font-size:38px;font-weight:300;line-height:1.15">${n?`${n} open`:(ex.length?`Nothing open but ${exs}.`:'Nothing open.')}</div>${n?`<div class="sm orange" style="margin-top:6px">${ents.slice(0,3).join(', ')}</div>`:''}
${nm&&!['idle','clear','none','ok'].includes(nm)?`<div class="sm orange" style="margin-top:10px">Alert ${nm}${A(E.nm,'active_alert_hazard_type')?' · '+cap(A(E.nm,'active_alert_hazard_type')):''}</div>`:''}
<div class="why" style="margin-top:10px">${silent?`${silent} lock${silent>1?'s':''} not reporting. `:''}${ok(lp)?`Last perimeter alert ${T12(lp)}.`:''}</div>
<div style="height:150px"></div>`;
"""

SEC_OPEN = r"""
const row=(icon,a,b,c,t='')=>`<div class="row" style="padding:6px 0;border-top:1px solid rgba(255,255,255,.05)"><span class="row sm" style="gap:8px;justify-content:flex-start"><span class="${c}">${ic(icon,15)}</span>${a}</span><span class="xs ${c}">${b}${t?' · '+t:''}</span></div>`;
const L=E.locks.map(([e,n])=>{const s=V(e);const c=s==='locked'?'green':ok(s)?'orange':'orange';return row('lock',n,ok(s)?s:'offline',c,s==='locked'?T12(S(e).last_changed):'')}).join('');
const G=E.garages.map(([e,n])=>{const s=V(e);return row('garage',n,ok(s)?s:'offline',s==='closed'?'green':'orange')}).join('');
const cv=E.covers.map(e=>V(e));const open=E.covers.filter(e=>V(e)==='open');
const W=E.windows.map(e=>V(e));const wr=W.filter(s=>s==='on'||s==='off');const wo=W.filter(s=>s==='on').length;const wn=W.length-wr.length;
return CSS+`${hd('door','Openings',`Doors, covers, windows | ${open.length+wo} open`,open.length+wo?'o':'g')}<div style="margin-top:8px">
<div class="cap" style="margin:4px 0">Doors</div>${L}${G}
<div class="cap" style="margin:8px 0 4px">Covers</div>${open.map(e=>row('blinds','Patio '+(E.covers.indexOf(e)+1),'open','orange',T12(S(e).last_changed))).join('')}${(()=>{const sh=E.covers.map((e,i)=>V(e)!=='open'?i+1:0).filter(Boolean);return sh.length?row('blinds',open.length?`Patio ${sh.length===E.covers.length-1&&sh[sh.length-1]-sh[0]===sh.length-1?sh[0]+'–'+sh[sh.length-1]:sh.join(', ')}`:'All patio covers','closed','green'):''})()}
<div class="cap" style="margin:8px 0 4px">Windows</div>${row('window',`${wr.length} reporting`,wo?`${wo} open`:'all closed',wo?'orange':'green')}${wn?row('window',`${wn} window sensors`,'no signal','dim'):''}</div>`;
"""

SEC_TL = r"""
const camn=c=>{const k=(c||'').split('.').pop().replace(/_person.*$/,'');return (E.cn||{})[k]||cap(k.replace(/_/g,' '))};
const ev=[];const en=A(E.inn,'entries')||[],ex=A(E.out,'entries')||[];
en.forEach(x=>ev.push({t:x.time,a:'Came in · '+(x.person_id==='unidentified'?'unidentified':cap(x.person_id).split(' ')[0]),s:camn(x.egress_camera),c:x.person_id==='unidentified'?'#f0a35a':'#5fc4cf'}));
ex.forEach(x=>ev.push({t:x.time,a:'Went out · '+(x.person_id==='unidentified'?'unidentified':cap(x.person_id).split(' ')[0]),s:camn(x.egress_camera),c:'#5b6166'}));
if(ok(V(E.peri)))ev.push({t:V(E.peri),a:'Person outside',s:'perimeter alert',c:'#e5645a'});
ev.sort((a,b)=>TD(b.t)-TD(a.t));
return CSS+`${hd('eye','Today at the doors',`Perimeter + crossings | ${ev.length} events`)}<div style="margin-top:8px">${ev.slice(0,5).map(x=>`<div class="row" style="padding:6px 0;border-top:1px solid rgba(255,255,255,.05);justify-content:flex-start;gap:10px"><span class="xs" style="width:58px;font-weight:600">${T12(x.t)}</span><span style="width:8px;height:8px;border-radius:50%;background:${x.c};flex-shrink:0"></span><span class="xs" style="flex:1">${x.a}<br><span class="dim">${x.s}</span></span></div>`).join('')}</div>
<div class="grow"></div><div class="xs dim">Water: ${V(E.leak)==='on'?'LEAK':'dry'} · Arrivals expected: ${V(E.arr)??0}</div>`;
"""

V9_STILL_REFRESH_S = 60    # plan knob v9_still_refresh_s: Security camera strip still refresh
V9_LIVE_VIEW_CLOSE_S = 120 # plan knob v9_live_view_close_s: wall accounts leave the Cameras subview after this (0 = never)

# Cameras subview auto-close for wall accounts: a 10 s ticker; a gap over 15 s means the view was left and re-entered.
CAM_CLOSE_JS = r"""[[[ const C=variables.close;if(!C)return '';const k='__v9CamT',n=Date.now();const t=window[k];
if(!t||n-t.last>15000)window[k]={start:n,last:n};else t.last=n;
if(n-window[k].start>C*1000&&location.pathname.endsWith('/cameras')){window[k]=null;history.replaceState(null,'',variables.back);window.dispatchEvent(new CustomEvent('location-changed',{detail:{replace:true}}));}
return ''; ]]]"""

CAM_STRIP = r"""
const tiles=E.cams.slice(0,E.n||8).map(([c,n])=>{const p0=A(c,'entity_picture');const p=p0?`${p0}${p0.includes('?')?'&':'?'}v9=${Math.floor(Date.now()/(E.still*1000))}`:p0;return `<div style="border-radius:10px;overflow:hidden;position:relative;background:#1d2226 ${p?`url('${p}') center/cover`:''};height:${E.h||74}px"><span style="position:absolute;left:0;right:0;bottom:0;height:60%;background:linear-gradient(180deg,transparent,rgba(0,0,0,.78))"></span><span class="sm" style="position:absolute;left:8px;bottom:5px;font-weight:600;text-shadow:0 1px 3px #000">${n}</span></div>`}).join('');
return CSS+`<div class="row">${hd('eye','Cameras',`${E.cams.length} doors + outside | stills, tap for live`)}<span class="btn" style="flex-shrink:0;white-space:nowrap">All ${E.cams.length} cameras ↓</span></div><div class="mg" style="display:grid;grid-template-columns:repeat(${E.cols||4},1fr);gap:6px;margin-top:10px">${tiles}</div>`;
"""

CAMS = [("camera.madrone_g6_entry_high_resolution_channel", "Entry"), ("camera.madrone_g6_entry_package_camera", "Entry package"),
        ("camera.foyer_fisheye_high_resolution_channel", "Foyer"), ("camera.garage_a_high_resolution_channel", "Garage A"),
        ("camera.garage_b_high_resolution_channel", "Garage B"), ("camera.garage_doorbell_lite_low_resolution_channel", "Garage doorbell"),
        ("camera.front_door_aerial_high_resolution_channel", "Front aerial"), ("camera.front_side_ptz_high_resolution_channel", "Front side PTZ"),
        ("camera.back_yard_high_resolution_channel", "Back yard"), ("camera.rear_ptz_high_resolution_channel", "Rear PTZ"),
        ("camera.g5_bullet_high_resolution_channel", "G5 bullet"), ("camera.hot_tub_high_resolution_channel", "Hot tub"),
        ("camera.pool_equipment_high_resolution_channel", "Pool equipment"), ("camera.utilities_ptz_high_resolution_channel", "Utilities PTZ"),
        ("camera.balcony_amcrest_ip5m_t1277eb_ai_high_resolution_channel", "Balcony"), ("camera.patio_ptzcam_reolinktrackmix_poe_pstudybporch_high_resolution_channel", "Study B porch")]
WINDOWS = ["binary_sensor.breakfast_nook_egress_window_open", "binary_sensor.dining_room_egress_window_open", "binary_sensor.down_guest_bathroom_egress_window_open",
           "binary_sensor.exercise_room_egress_window_open", "binary_sensor.game_room_egress_window_open", "binary_sensor.garage_a_egress_window_open",
           "binary_sensor.garage_b_egress_window_open", "binary_sensor.guest_bedroom_1_egress_window_open", "binary_sensor.guest_bedroom_2_bathroom_egress_window_open",
           "binary_sensor.guest_bedroom_2_egress_window_open", "binary_sensor.jaya_bathroom_egress_window_open", "binary_sensor.jaya_bedroom_bedroom_4_egress_window_open",
           "binary_sensor.kitchen_egress_window_open", "binary_sensor.laundry_egress_window_open", "binary_sensor.living_room_egress_window_open",
           "binary_sensor.master_bathroom_egress_window_open", "binary_sensor.master_bedroom_egress_window_open", "binary_sensor.master_toilet_master_toilet_egress_window_open",
           "binary_sensor.media_room_egress_window_open", "binary_sensor.oji_vanity_egress_window_open", "binary_sensor.patio_egress_window_open",
           "binary_sensor.receiving_room_egress_window_open", "binary_sensor.study_a_egress_window_open", "binary_sensor.study_b_egress_window_open",
           "binary_sensor.ziri_bathroom_egress_window_open", "binary_sensor.ziri_bedroom_bedroom_5_egress_window_open"]


def security(R):
    owner = R.owner_id()
    U = R.ura_entity
    locks = [[R.ext("lock.doorlock_kwikset_zwave_frontentry"), "Front door"], [R.ext("lock.master_bedroom_lock"), "Master (passage)"],
             [R.ext("lock.garage_hallway_doorlock_kwikset916_zwave_garagehallway"), "Garage hallway"]]
    garages = [[R.ext("cover.konnected_f0f5bd523b00_garage_door"), "Garage A"], [R.ext("cover.ratgdov25i_dbfe2a_door"), "Garage B"]]
    covers = [R.ext(f"cover.patio_{i}") for i in range(1, 6)]
    wins = [R.ura_entity(w, required=False) for w in WINDOWS]
    wins = [w for w in wins if w]
    E0 = dict(arm=U("sensor.ura_security_coordinator_security_armed_state"), opn=U("sensor.ura_security_coordinator_security_open_entries"),
              nm=U("sensor.ura_notification_manager_nm_alert_state"), hs=U("sensor.ura_presence_coordinator_presence_house_state"),
              peri=U("sensor.universal_room_automation_last_perimeter_alert"), locks=[l[0] for l in locks],
              gar=garages, cov=[[c, f"Patio {i}"] for i, c in enumerate(covers, 1)])
    lockout = U("switch.ura_security_coordinator_garage_lockout")
    awayl = U("switch.ura_security_coordinator_away_lock")
    arm_sel = None
    hero = tile("hero", SEC_HERO, E=E0, css=[{"background": "linear-gradient(165deg,#1f2c26,#1b1e1d)"}, {"padding": "22px"}],
                extra={"r": (stack([sw_row(lockout, "Auto garage lockout", conf="Turn the automatic garage remote lockout on or off?"),
                                    sw_row(awayl, "Away lock (bedroom)", conf="Turn Away Lock on or off?")], 6), at(None, left="22px", right="22px", bottom="22px"))})
    opn = tile("open", SEC_OPEN, E=dict(locks=locks, garages=garages, covers=covers, windows=wins))
    cam_names = {}
    for c, n in CAMS:
        cam_names.setdefault(re.sub(r"_(high|low)_resolution_channel$|_package_camera$", "", c.split(".", 1)[1]), n)
    tl = tile("tl", SEC_TL, E=dict(cn=cam_names, inn=U("sensor.universal_room_automation_persons_entered_today"), out=U("sensor.universal_room_automation_persons_exited_today"),
                                   peri=U("sensor.universal_room_automation_last_perimeter_alert"), leak=U("binary_sensor.ura_safety_coordinator_safety_water_leak"),
                                   arr=U("sensor.ura_security_coordinator_security_expected_arrivals")))
    rlocks = [R.ext("lock.konnected_f0f5bd523b00_lock"), R.ext("lock.ratgdov25i_dbfe2a_lock_remotes")]
    rem = stack([sw_row(rlocks[0], "Garage A remotes", conf="Toggle the Garage A remote lockout?", txt=REMOTE_TXT),
                 sw_row(rlocks[1], "Garage B remotes", conf="Toggle the Garage B remote lockout?", txt=REMOTE_TXT)], 6)
    rem_bot = stack([act_btn("Close both", {"action": "perform-action", "perform_action": "script.ura_qa_garage_doors_close", "confirmation": {"text": "Close both garage doors?"}}),
                     act_btn("Lock all", {"action": "perform-action", "perform_action": "lock.lock", "target": {"entity_id": [l[0] for l in locks if l[0]]}, "confirmation": {"text": "Lock the doors?"}}, "lock", teal=True)], 8, cols=2)
    remotes = tile("rem", r"""const w=E.r.filter(e=>V(e)==='unlocked').length;return CSS+`${hd('garage','Garage remotes',`Lockout | ${w?'remotes work':'remotes locked out'}`,w?'o':'g')}`;""",
                   E={"r": rlocks}, extra={"s": (rem, at("74px")), "z": (rem_bot, at(None, bottom="18px"))})
    cams = [[R.ext(c), n] for c, n in CAMS]
    strip = tile("cams", CAM_STRIP, E=dict(cams=cams, n=4, h=86, cols=4, still=V9_STILL_REFRESH_S), tap={"action": "navigate", "navigation_path": "/ura-v9/cameras"},
                 timer=V9_STILL_REFRESH_S)
    v = view("security", "Security", ["hero open tl rem", "hero open tl rem", "hero open cams cams"], "330px 1fr 1fr 1fr", "1fr 1fr 1fr",
             [hero, opn, tl, remotes, strip], owner)
    # all cameras subview
    cards = []
    for c, n in cams:
        if not c:
            continue
        cards.append({"type": "picture-entity", "entity": c, "name": n, "show_state": False, "camera_view": "auto",
                      "card_mod": {"style": "ha-card { border-radius: 14px !important; overflow: hidden; }"}})
    others = [u["id"] for u in R.users if u["id"] != owner and not u.get("system_generated")]
    closer = {"type": "custom:button-card", "show_name": False, "show_icon": False, "show_state": False, "show_label": False,
              "variables": {"close": V9_LIVE_VIEW_CLOSE_S, "back": "/ura-v9/security"}, "update_timer": 10,
              "tap_action": {"action": "none"}, "hold_action": {"action": "none"}, "custom_fields": {"b": CAM_CLOSE_JS},
              "styles": {"card": [{"height": "0"}, {"padding": "0"}, {"margin": "0"}, {"background": "transparent"}, {"box-shadow": "none"}, {"border": "none"}]},
              "visibility": [{"condition": "user", "users": others}]}
    allc = {"title": "Cameras", "path": "cameras", "subview": True, "back_path": "/ura-v9/security", "type": "panel", "background": v["background"],
            "cards": [{"type": "vertical-stack", "card_mod": {"style": "#root { gap: 10px; padding: 16px; }"}, "cards": [back_bar("Security", "/ura-v9/security"), closer,
                header("x", "Cameras", "Tap a still for live · interior cameras on the owner account only"),
                {"type": "custom:layout-card", "layout_type": "custom:grid-layout", "layout": {"grid-template-columns": "repeat(4,1fr)", "grid-gap": "10px", "margin": "0"}, "cards": cards}]}]}
    for c in allc["cards"][0]["cards"]:
        c.pop("view_layout", None)
    return [v, allc]


# ======================================================================= PEOPLE
PE_CENSUS = r"""
const inside=A(E.census,'inside_count')??'—',outside=A(E.census,'outside_count')??'—';const res=A(E.hs,'residents_home')??0;const g=V(E.guests)??0;const hs=V(E.hs);
const c=(a,b,cl='')=>`<div><div class="cap">${a}</div><div class="big ${cl}" style="font-size:44px">${b}</div></div>`;
return CSS+`<div class="row pw" style="justify-content:flex-start;gap:28px">${c('In the house',inside)}${c('Residents home',`${res}<span class="u">of ${E.persons.length}</span>`)}${c('Guests',g,'gold')}${c('Outside',outside)}
<div><div class="cap">Mode</div><div class="mid gold" style="margin-top:6px">${cap(hs)}</div><div class="sm dim">since ${T12(A(E.hs,'state_since'))}</div></div></div>`;
"""

PE_PERSON = r"""
const own=user&&user.id===OWNER;const st=V(E.p);const home=st==='home';const n=(A(E.p,'friendly_name')||'').split(' ')[0];
const loc=V(E.loc);const conf=A(E.loc,'confidence');const src=A(E.loc,'tracker_sources')||{};const sig=Object.entries(src).filter(([k,v])=>v&&v!=='MISSING'&&v!=='indeterminate').map(([k])=>k.toUpperCase()).join(' + ');
const last=V(E.prev);const left=E.left?V(E.left)==='on':false;
let place='';if(own&&!home){const pn=V(E.pname),pc=V(E.pcity),pd=parseFloat(V(E.pdist));place=`<div class="row" style="margin-top:14px;justify-content:flex-start;gap:8px"><span class="teal">${ic('home',20)}</span><div style="min-width:0"><div class="ell" style="font-size:16px;font-weight:600">${ok(pn)?pn.trim():'Away'}</div><div class="sm dim">${ok(pc)?pc.trim():''}${isNaN(pd)?'':` · ${Math.round(pd/5280).toLocaleString()} mi`}</div></div></div>`;}
const cam=own?A(E.nxt,'camera_last_room'):null;const camT=own?A(E.nxt,'camera_last_seen'):null;
const camNote=own&&!home&&cam&&camT&&(Date.now()-new Date(camT))<6*3600e3?`<div class="sm orange" style="margin-top:8px">Camera tagged “${n}” in ${cam} ${T12(camT)} · not trusted</div>`:'';
return CSS+`<div class="row" style="justify-content:flex-start;gap:12px"><div style="width:48px;height:48px;border-radius:50%;background:${home?'#3a3222':'#1f2225'};border:2px solid ${home?'#eac578':'transparent'};display:flex;align-items:center;justify-content:center;color:${home?'#eac578':'#aab2b8'};font-weight:600;font-size:18px">${n[0]||''}</div><div class="t" style="font-size:19px">${n}</div></div>
${home?`<div class="mid gold" style="margin-top:14px">${ok(loc)&&loc!=='Away'?loc:'Home'}</div>`:(own?place:`<div class="mid dim" style="margin-top:14px">Away</div>`)}
${own?`<div class="sm" style="margin-top:12px">${left?'<span class="orange">Phone left at home</span>':'Phone with them'}${sig?' · '+sig:''}${conf?` · ${Math.round(conf*100)}%`:''}</div><div class="sm dim">Last room: ${ok(last)?last:'—'}</div>`:''}${camNote}`;
"""

PE_KNOW = r"""
const own=user&&user.id===OWNER;
const cell=(a,b,c='')=>`<div class="li" style="margin:0;flex-direction:column;align-items:flex-start;gap:2px"><span class="sm dim">${a}</span><span style="font-size:16px;font-weight:600" class="${c}">${b}</span></div>`;
const pr=V(E.trk)||'—';const ba=V(E.bta),bt=V(E.btt);const dark=S(E.cam);const den=dark?dark.attributes.denominator:null,un=dark?dark.attributes.unavailable_count:null;const conf=V(E.conf);
if(!own){const rooms=A(E.rooms,'rooms')||[];return CSS+`${hd('door','Rooms in use',`Now | ${rooms.length} room${rooms.length===1?'':'s'}`,'w')}<div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:12px">${rooms.map(r=>`<span class="li" style="margin:0">${r}</span>`).join('')||'<span class="sm dim">All rooms are empty.</span>'}</div>`;}
const ev=[];(A(E.inn,'entries')||[]).forEach(x=>ev.push([x.time,'in',x.person_id]));(A(E.out,'entries')||[]).forEach(x=>ev.push([x.time,'out',x.person_id]));ev.sort((a,b)=>TD(b[0])-TD(a[0]));
return CSS+`${hd('pulse','How URA knows','Signals | today')}<div class="mg" style="display:grid;grid-template-columns:repeat(4,1fr) 2.2fr;gap:8px;margin-top:12px">
${cell('Phones',pr)}${cell('Bluetooth',`${ba??'—'} of ${bt??'—'} up`)}${cell('Cameras',den!=null?`${den-(un||0)} of ${den} up`:'—',un?'orange':'green')}${cell('Headcount',ok(conf)&&conf!=='none'?cap(conf)+' confidence':'Not sure yet',conf==='high'?'green':'orange')}
<div class="li" style="margin:0;flex-direction:column;align-items:stretch;gap:4px"><span class="sm dim">Last 3 door crossings</span>${ev.slice(0,3).map(x=>`<span class="sm"><b>${T12(x[0])}</b> ${x[1]} · ${x[2]==='unidentified'?'unidentified':cap(x[2]).split(' ')[0]}</span>`).join('')}</div></div>`;
"""

PE_HOMECOUNT = r"""
const P=E.persons.map(p=>V(p)==='home');const h=P.filter(Boolean).length;
const c=(a,b,cl='')=>`<div><div class="cap">${a}</div><div class="big ${cl}" style="font-size:44px">${b}</div></div>`;
return CSS+`<div class="row pw" style="justify-content:flex-start;gap:28px">${c('Home',`${h}<span class="u">of ${P.length}</span>`)}${c('Out',P.length-h)}
<div><div class="cap">House presence</div><div class="sm dim" style="margin-top:10px">From each person’s phone · URA presence is off</div></div></div>`;
"""


def people(R):
    """People page: persons = Home entry tracked_persons (house.py). The census, mode and 'how URA knows' tiles need the
    presence coordinator; without it the page shows who is home from the person entities alone."""
    H = R.house
    owner = H.places_user()   # the one account that sees where people are (the owner unless the house names one)
    U = R.ura_entity
    pres = H.enabled("presence")
    persons = [(p, H.person_key(p)) for p in H.persons]
    if pres:
        hs = U("sensor.ura_presence_coordinator_presence_house_state")
        census = tile("census", PE_CENSUS, E=dict(census=U("sensor.universal_room_automation_total_persons_on_property"), hs=hs, guests=U("sensor.ura_census_guests_around"),
                                                  persons=[p[0] for p in persons]),
                      css=[{"background": "linear-gradient(135deg,#2e2a20,#1e1f1f 70%)"}],
                      extra={"g": (small_btn("Guest left", {"action": "perform-action", "perform_action": "button.press", "target": {"entity_id": U("button.ura_presence_coordinator_guest_left")},
                                                            "confirmation": {"text": "End guest mode now?"}}, h="44px", radius="12px"),
                                   [{"position": "absolute"}, {"right": "18px"}, {"top": "28px"}, {"z-index": "2"}])})
    else:
        census = tile("census", PE_HOMECOUNT, E=dict(persons=[R.ext(p[0]) for p in persons]), css=[{"background": "linear-gradient(135deg,#2e2a20,#1e1f1f 70%)"}])
    others = [u["id"] for u in R.users if u["id"] != owner and not u.get("system_generated")]
    cards = []
    for i, (p, k) in enumerate(persons):
        pl = {r: H.place(p, r) for r in ("place_name", "city", "distance_from_home")}
        # URA person sensors exist only with presence on (registry by unique_id via R.ura_person; optional without presence)
        e = dict(p=R.ext(p), loc=R.ura_person(k, "location", required=pres), prev=R.ura_person(k, "previous_location", required=pres),
                 nxt=R.ura_person(k, "likely_next_room", required=pres),
                 left=R.ura_person(k, "phone_left_behind", required=False) if pres else None,
                 pname=R.ext(pl["place_name"], required=False) if pl["place_name"] else None,
                 pcity=R.ext(pl["city"], required=False) if pl["city"] else None,
                 pdist=R.ext(pl["distance_from_home"], required=False) if pl["distance_from_home"] else None)
        # Privacy (plan 5.2): the person more-info dialog shows zone, map and history, so only the owner's copy of the
        # tile opens it; every other account (wall kiosks included) gets the same tile with no tap or hold action.
        cards.append(tile(f"p{i}", PE_PERSON, E=e, OWNER=owner, tap={"action": "more-info", "entity": e["p"]},
                          vis=[{"condition": "user", "users": [owner]}]))
        cards.append(tile(f"p{i}", PE_PERSON, E=e, OWNER=owner, vis=[{"condition": "user", "users": others}]))
    n = len(persons)
    pa = " ".join(f"p{i}" for i in range(n))
    first = R.user_first_name(owner)
    if not pres:
        hdr = header("hdr", "People", "", f"Where people are: {first}’s account only. Other accounts and wall panels see “Away”.")
        return view("people", "People", [" ".join(["hdr"] * n), " ".join(["census"] * n), pa], " ".join(["1fr"] * n), "44px 128px 1fr",
                    [hdr, census] + cards, R.owner_id())   # owner tools (Health rail) stay with the real owner
    know = tile("know", PE_KNOW, OWNER=R.owner_id(), E=dict(trk=U("sensor.universal_room_automation_person_tracking_status"), bta=R.ext("sensor.bermuda_global_active_proxy_count"),
                                                     btt=R.ext("sensor.bermuda_global_total_proxy_count"), cam=U("binary_sensor.ura_coordinator_manager_camera_input_dark"),
                                                     conf=U("sensor.universal_room_automation_census_confidence"), inn=U("sensor.universal_room_automation_persons_entered_today"),
                                                     out=U("sensor.universal_room_automation_persons_exited_today"), rooms=U("sensor.universal_room_automation_rooms_occupied")))
    hdr = header("hdr", "People", "", f"Places and distances: {first}’s account only. Other accounts and wall panels see “Away”.")
    return view("people", "People", [" ".join(["hdr"] * n), " ".join(["census"] * n), pa, " ".join(["know"] * n)],
                " ".join(["1fr"] * n), "44px 128px 1fr 212px", [hdr, census] + cards + [know], R.owner_id())


# ======================================================================= HEALTH (owner)
HE_CALC = r"""
const R=[];const bad0=s=>s&&!['idle','clear','none','ok'].includes(s);
const nm=V(E.nm);R.push({k:'nm',c:bad0(nm)?'red':'green',i:'bell',t:'Notifications',d:`${bad0(nm)?`Alert ${nm}${A(E.nm,'active_alert_hazard_type')?' · '+cap(A(E.nm,'active_alert_hazard_type')):''} · `:''}${V(E.nmc)??0} sent today · ${N(V(E.nmd))??'—'}% delivered`,a:bad0(nm)?'Acknowledge':''});
const cs=A(E.coord,'status_per_coordinator')||{};const adv=Object.entries(cs).filter(([k,v])=>v&&v.status!=='nominal').map(([k,v])=>`${cap(k)} ${v.status}`);
R.push({k:'coord',c:adv.length?'orange':'green',i:'auto',t:'URA coordinators',d:`${A(E.coord,'coordinators_active')??'—'} of ${A(E.coord,'coordinators_registered')??'—'} running${adv.length?' · '+adv.join(', '):''} · ${A(E.coord,'decisions_today')??0} decisions today`,a:'Open'});
const ly=A(E.hahm,'layers')||[];const lw=ly.filter(l=>l.status!=='ok');R.push({k:'ha',c:V(E.hahm)==='ok'?'green':'orange',i:'pulse',t:'Home Assistant',d:lw.length?`${lw.map(l=>l.name).join(', ')} warn · ${ly.length-lw.length} layers ok`:(ly.length?'All layers ok':cap(V(E.hahm))),a:'Open'});
if(E.off){const n=parseInt(V(E.off)||0);const rm=A(E.off,'rooms')||[];R.push({k:'off',c:n?'orange':'green',i:'wifi_off',t:'Devices offline',d:n?`${A(E.off,'device_count')??n} devices: ${rm.slice(0,3).map(r=>r.room).join(', ')}${rm.length>3?` +${rm.length-3} more`:''}`:'none',a:n?'List':''});}
const gs=V(E.gen);const u2=V(E.ups2);R.push({k:'gen',c:(gs&&!gs.toLowerCase().includes('ready'))||u2==='COMMLOST'?'orange':'green',i:'bolt',t:'Backup power',d:`Generac ${gs||'—'} · AV UPS ${V(E.ups1)||'—'} · network UPS ${ok(u2)&&u2!=='COMMLOST'?u2:'not reporting'}`,a:'Open'});
if(E.hh){const hs=V(E.hh);const esc=x=>String(x).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'})[c]);const hp=(A(E.hh,'problems')||[]).map(esc);const sy=A(E.hh,'systems')||[];const cv=A(E.hh,'coverage')||{};const dn=sy.filter(x=>(cv[x.name]||{}).live!=='yes').map(x=>x.name);
 R.push({k:'hvac',c:hs==='problem'?'red':(dn.length||!ok(hs)?'orange':'green'),i:'thermo',t:'HVAC equipment',d:hs==='problem'?hp.join(' · '):(!ok(hs)?cap(hs):`${sy.length-dn.length} of ${sy.length} systems reporting${dn.length?' · no data from '+dn.join(', '):''} · all checks ok`),a:'Open'});}
R.push({k:'saf',c:V(E.safety)==='normal'?'green':'red',i:'shield',t:'Safety',d:`${A(E.safety,'sensors_monitored')??'—'} sensors · ${A(E.safety,'active_hazards')??0} hazards`,a:''});
const la=V(E.last);R.push({k:'last',c:'green',i:'clock',t:'Last URA activity',d:ok(la)?la:'—',a:''});
R.push({k:'db',c:'green',i:'chart',t:'Database + memory',d:`write queue ${A(E.mem,'db_queue_current')??'—'} (peak ${A(E.mem,'db_queue_peak')??'—'}) · ${A(E.mem,'db_writes_total')??'—'} writes`,a:''});
const col={red:'#e5645a',orange:'#f0a35a',green:'#7cc68d'};
"""
HE_HEAD = HE_CALC + r"""const nr=R.filter(r=>r.c==='red').length,no=R.filter(r=>r.c==='orange').length;
return CSS+`<div class="row"><div><div style="font-size:28px;font-weight:300">House health</div><div class="s" style="font-size:14px">${nr?nr+' urgent · ':''}${no} to look at · ${R.length-nr-no} fine</div></div><span class="xs gold">${ic('lock',14)} Oji’s account only · not on wall panels</span></div>`;"""
HE_ROW = HE_CALC + r"""const r=R.find(x=>x.k===E.k);if(!r)return '';
return CSS+`<div class="row pw" style="gap:12px;justify-content:flex-start;min-height:30px"><span style="width:10px;height:10px;border-radius:50%;background:${col[r.c]};flex-shrink:0"></span><span style="color:${col[r.c]};flex-shrink:0">${ic(r.i,18)}</span>
<span class="sm" style="font-weight:600;width:160px;flex-shrink:0">${r.t}</span><span class="xs dim" style="flex:1 1 200px;min-width:0">${r.d}</span>${r.a?`<span class="btn" style="padding:6px 12px;min-height:32px;flex-shrink:0">${r.a}</span>`:''}</div>`;"""

OFF_LIST = r"""
const rm=(A(E.off,'rooms')||[]).slice().sort((a,b)=>(b.count||0)-(a.count||0));const nd=rm.reduce((a,r)=>a+(r.devices||[]).length,0);
const pretty=n=>(n||'').replace(/_/g,' ').replace(/\s+/g,' ').trim();
return CSS+`<div class="row"><div><div style="font-size:28px;font-weight:300">Devices offline</div><div class="s" style="font-size:14px">${nd} devices in ${rm.length} rooms · from each room’s offline list · ${T12(new Date())}</div></div></div>
<div style="margin-top:14px;display:flex;flex-direction:column;gap:6px">${rm.map(r=>{const ne=(r.devices||[]).reduce((a,d)=>a+(d.entities||[]).length,0);return `<div class="row" style="padding:10px 14px;border-radius:12px;background:#16181a;gap:12px"><span class="sm" style="min-width:0"><b>${r.room}</b> <span class="dim">· ${(r.devices||[]).map(d=>pretty(d.name)||pretty(((d.entities||[])[0]||'').split('.').pop())).join(' · ')}</span></span><span class="sm red" style="flex-shrink:0">${ne} reading${ne===1?'':'s'} offline</span></div>`}).join('')||'<div class="sm dim">Nothing offline.</div>'}</div>`;
"""


def health(R):
    owner = R.owner_id()
    H = R.house
    U = R.ura_entity
    vis = [{"condition": "user", "users": [owner]}]
    first = R.owner_first_name()
    nm_on, saf_on, hv_on, sec_on = H.enabled("notification_manager"), H.enabled("safety"), H.enabled("hvac"), H.enabled("security")
    # Rows follow the house: a coordinator's row only when it runs; the HA-health and backup-power rows only where their
    # sensors exist (Madrone's hahm + Generac/UPS today: explicit ids, see the report on remaining Madrone assumptions).
    # the backup-power hardware rows sit with the energy system, and only where that hardware is in the registry
    # (review M2: a non-Madrone house turning energy on must not fail UNRESOLVED on Madrone's Generac/UPS ids)
    madrone_hw = H.enabled("energy") and all(x in R.ent for x in ("sensor.hahm_layers", "sensor.generac_2325624_status_2",
                                                                    "sensor.av_closet_madrone_av_ups_status", "sensor.study_a_closet_cabinet_status"))
    E = dict(nm=U("sensor.ura_notification_manager_nm_alert_state", required=nm_on) if nm_on else None,
             nmc=U("sensor.ura_notification_manager_notifications_today", required=nm_on) if nm_on else None,
             nmd=U("sensor.ura_notification_manager_notification_delivery_rate", required=nm_on) if nm_on else None, coord=U("sensor.ura_coordinator_manager_coordinator_summary"),
             hahm=R.ext("sensor.hahm_layers", required=madrone_hw), off=U("sensor.ura_coordinator_manager_devices_offline", required=False),
             gen=R.ext("sensor.generac_2325624_status_2", required=madrone_hw), ups1=R.ext("sensor.av_closet_madrone_av_ups_status", required=madrone_hw),
             ups2=R.ext("sensor.study_a_closet_cabinet_status", required=madrone_hw), ups2b=R.ext("sensor.study_a_closet_cabinet_battery_charge", required=False),
                                          ups2l=R.ext("sensor.study_a_closet_cabinet_load", required=False), ups2r=R.ext("sensor.cabinet_battery_runtime", required=False),
             last=U("sensor.ura_coordinator_manager_last_activity"), safety=U("sensor.ura_safety_coordinator_safety_status") if saf_on else None,
             mem=U("sensor.ura_coordinator_manager_memory_usage"), hh=U("sensor.ura_hvac_coordinator_hvac_health", required=False) if hv_on else None)
    if not madrone_hw:
        for k in ("gen", "ups1", "ups2", "ups2b", "ups2l", "ups2r"):
            E[k] = E[k] if E["gen"] else None
    taps = {
        "nm": {"action": "perform-action", "perform_action": "button.press", "target": {"entity_id": U("button.ura_notification_manager_acknowledge_alert")},
               "confirmation": {"text": "Acknowledge the active alert?"}},
        "coord": {"action": "more-info", "entity": E["coord"]}, "ha": {"action": "more-info", "entity": E["hahm"]},
        "off": {"action": "navigate", "navigation_path": "/ura-v9/devices-offline"}, "gen": {"action": "more-info", "entity": E["gen"]},
        "saf": {"action": "more-info", "entity": E["safety"]}, "hvac": {"action": "more-info", "entity": E["hh"]}, "last": {"action": "more-info", "entity": E["last"]}, "db": {"action": "more-info", "entity": E["mem"]},
    }
    he_row, he_head = HE_ROW, HE_HEAD
    # Rows whose source this house lacks are dropped from the JS row list too (so the header counts stay true).
    # Madrone has every source, so its template text is unchanged.
    guards = [(E["nm"], "const nm=V(E.nm);R.push(", "const nm=V(E.nm);if(E.nm)R.push("),
              (E["hahm"], "const lw=ly.filter(l=>l.status!=='ok');R.push(", "const lw=ly.filter(l=>l.status!=='ok');if(E.hahm)R.push("),
              (E["gen"], "const u2=V(E.ups2);R.push(", "const u2=V(E.ups2);if(E.gen)R.push("),
              (E["safety"], "R.push({k:'saf'", "if(E.safety)R.push({k:'saf'")]
    for present, a, b in guards:
        if not present:
            he_row, he_head = he_row.replace(a, b), he_head.replace(a, b)
    he_head = he_head.replace("Oji’s account only", f"{first}’s account only")
    row_cards = []
    for k in ["nm", "coord", "ha", "off", "gen", "hvac", "saf", "last", "db"]:
        if (k == "off" and not E["off"]) or (k == "hvac" and not E["hh"]):
            continue
        if (k == "nm" and not E["nm"]) or (k == "ha" and not E["hahm"]) or (k == "gen" and not E["gen"]) or (k == "saf" and not E["safety"]):
            continue
        c = tile("x", he_row, E=dict(E, k=k), tap=taps[k], hold={"action": "more-info", "entity": E["nm"] if k == "nm" else taps[k].get("entity", E["off"])},
                 css=[{"background": "#16181a"}, {"border": "none"}, {"border-radius": "12px"}, {"padding": "8px 14px"}, {"height": "auto"}, {"min-height": "0"}])
        c.pop("view_layout", None)
        row_cards.append(c)
    rows = tile("rows", he_head, E=E, vis=vis, extra={"r": (stack(row_cards, 6), at("80px"))},
                css=[{"cursor": "default"}, {"height": "calc(100vh - 32px)"}])
    sw = stack(([sw_row(U("switch.ura_security_coordinator_enabled"), "Security system", conf="Turn the security system on or off?")] if sec_on else [])
               + ([sw_row(U("switch.ura_notification_manager_enabled"), "Notifications on", conf="Turn notifications on or off?"),
                   sw_row(U("switch.ura_notification_manager_messaging_suppressed"), "Mute all messaging", conf="Mute or unmute all messaging?"),
                   sw_row(U("switch.ura_notification_manager_dry_run"), "Notification dry run", conf="Toggle notification dry run?")] if nm_on else [])
               + ([sw_row(U("switch.ura_hvac_coordinator_hvac_health_alerts", required=False), "HVAC health alerts", conf="Turn HVAC equipment-health alerts on or off?")]
                  if hv_on and U("switch.ura_hvac_coordinator_hvac_health_alerts", required=False) else [])
               + ([small_btn("Re-baseline HVAC airflow", {"action": "perform-action", "perform_action": "button.press",
                                                          "target": {"entity_id": U("button.ura_hvac_coordinator_rebaseline_airflow", required=False)},
                                                          "confirmation": {"text": "Re-baseline airflow? Use only after a filter change or duct work: the airflow check re-learns its normal static pressure from the next runs."}},
                                  w="100%", h="44px", radius="12px")]
                  if hv_on and U("button.ura_hvac_coordinator_rebaseline_airflow", required=False) else [])
               + [c for c in [setup_page.health_show(R, sw_row)] if c], 6)
    ctl = tile("ctl", r"""return CSS+`${hd('heart','Owner controls','URA systems')}`;""", vis=vis, extra={"s": (sw, at("74px"))}, css=[{"cursor": "default"}, {"height": "calc(100vh - 32px)"}])
    deny = tile("rows", r"""return CSS+`<div class="mid dim">House health is on Oji’s account only.</div>`;""".replace("Oji’s", f"{first}’s"),
                vis=[{"condition": "user", "users": [u["id"] for u in R.users if u["id"] != owner and not u.get("system_generated")]}])
    v = view("health", "House health", ["rows ctl"], "1fr 300px", "1fr", [rows, ctl, deny], owner)
    # Devices offline subview (owner)
    lst = tile("x", OFF_LIST, E={"off": E["off"]}, vis=vis, css=[{"cursor": "default"}, {"height": "calc(100vh - 92px)"}, {"overflow-y": "auto"}])
    lst.pop("view_layout", None)
    off_v = {"title": "Devices offline", "path": "devices-offline", "subview": True, "back_path": "/ura-v9/health", "type": "panel",
             "background": v["background"], "cards": [{"type": "vertical-stack", "cards": [back_bar("House health", "/ura-v9/health"), lst],
                                  "card_mod": {"style": "#root { padding: 16px; gap: 8px; }"}}]}
    return [v, off_v] if E["off"] else v


# ======================================================================= QUICK ACTIONS
PICT_JS = r"""[[[ const s=entity?entity.state:'unavailable';const k=variables.kind;const G='#7cc68d',O='#f0a35a',D='#8a9299';
const cap=x=>x?x.charAt(0).toUpperCase()+x.slice(1):'';let svg='',lab=cap(s),col=D;
if(k==='garage'){const f=s==='open'?1:(['opening','closing'].includes(s)?0.5:0);let sl='';for(let i=0;i<5;i++){const y=20+i*13;if(y>20+f*65)sl+=`<rect x="12" y="${y}" width="72" height="10" rx="2" fill="#3a3f44"/>`;}
 svg=`<svg width="96" height="78" viewBox="0 0 96 78" style="display:block;margin:0 auto"><path d="M4 76 V18 L48 4 L92 18 V76" fill="none" stroke="#4b5157" stroke-width="3"/><rect x="12" y="20" width="72" height="54" fill="#121416"/>${sl}</svg>`;
 col=s==='closed'?G:(s==='open'?O:D);}
else if(k==='cover'){const op=s!=='closed';let inner='';if(!op){for(let i=0;i<8;i++)inner+=`<div style="height:5px;margin:4px 5px 0;border-radius:2px;background:#4b5157"></div>`;}else{inner=`<div style="position:absolute;inset:0;background:linear-gradient(180deg,#556779,#2e3a44)"></div><div style="height:6px;margin:3px 5px;border-radius:2px;background:#4b5157;position:relative"></div>`;}
 svg=`<div style="width:44px;height:58px;border-radius:6px;background:#16181a;margin:0 auto;position:relative;overflow:hidden">${inner}</div>`;col=s==='open'?O:D;lab=s==='closed'?'Shut':lab;}
else if(k==='lock'){const c=s==='locked'?G:(s==='unlocked'?O:D);const sh=s==='locked'?'M17 26V17a10 10 0 0 1 20 0v9':'M17 26V17a10 10 0 0 1 19-4';
 svg=`<svg width="54" height="54" viewBox="0 0 54 54" style="display:block;margin:0 auto"><path d="${sh}" fill="none" stroke="${c}" stroke-width="4" stroke-linecap="round"/><rect x="10" y="25" width="34" height="24" rx="6" fill="#2b2f33" stroke="${c}" stroke-width="2"/><circle cx="27" cy="37" r="3.5" fill="${c}"/></svg>`;
 col=c;const tz=(hass&&hass.config&&hass.config.time_zone)||undefined;const tm=entity&&entity.last_changed?new Date(entity.last_changed).toLocaleTimeString('en-US',{timeZone:tz,hour:'numeric',minute:'2-digit'}).replace(/\s?[AP]M$/,''):'';
 lab=s==='unavailable'?'Offline':(s==='unknown'?'No report':(s==='locked'&&tm?`Locked<br>${tm}`:cap(s)));}
else if(k==='pendant'){const n=Object.keys(states).filter(e=>e.startsWith('light.')&&states[e].state==='on').length;const on=n>0;
 svg=`<svg width="160" height="100" viewBox="0 0 160 100" style="display:block;margin:0 auto">${on?`<defs><linearGradient id="pcg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff3d6" stop-opacity=".55"/><stop offset="1" stop-color="#fff3d6" stop-opacity="0"/></linearGradient></defs><path d="M52 47 L10 100 L150 100 L108 47 Z" fill="url(#pcg)"/>`:''}<line x1="80" y1="0" x2="80" y2="24" stroke="#555b61" stroke-width="1.5"/><path d="M74 24 h12 l22 22 h-56 z" fill="${on?'#c9ccce':'#5b6166'}"/><ellipse cx="80" cy="47" rx="26" ry="4" fill="${on?'#fff6df':'#3a3f44'}"/></svg>`;
 lab=`${n} light${n===1?'':'s'} on`;col=on?'#eac578':D;}
return k==='pendant'?`<div style="width:100%">${svg}</div>`:`<div style="text-align:center;width:100%">${svg}<div style="font-size:calc(14px);font-weight:500;margin-top:6px;line-height:1.2;white-space:normal;overflow-wrap:anywhere">${variables.label}</div><div style="font-size:calc(13px);line-height:1.2;color:${col}">${lab}</div></div>` ]]]"""


def act_btn(label, a, glyph=None, teal=False, center=False):
    """Full-width action button (design .btn / .btn.t)."""
    b = small_btn(label, a, h="42px", radius="12px", glyph=glyph, w="100%")
    st = b["styles"]
    if teal:
        st["card"] = [x for x in st["card"] if "background" not in x and "color" not in x] + [{"background": "#1d3a3d"}, {"color": "#5fc4cf"}]
    st["custom_fields"]["b"] = [{"display": "flex"}, {"align-items": "center"}, {"justify-content": "center" if center else "flex-start"}, {"width": "100%"}]
    return b


REMOTE_TXT = {"unlocked": ["work", "#f0a35a"], "locked": ["locked out", "#7cc68d"], "unavailable": ["offline", "#8a9299"]}


def pict(entity, label, kind, conf=None, bg=True):
    """Live illustration (garage door / patio cover / padlock / pendant); tap toggles, hold = more-info."""
    TEMPLATES.setdefault("v9_pict", {"custom_fields": {"b": PICT_JS}})
    t = {"action": "toggle"} if entity else {"action": "none"}
    if conf and entity:
        t = dict(t, confirmation={"text": conf})
    c = {"type": "custom:button-card", "template": "v9_pict", "variables": {"label": label, "kind": kind},
         "show_name": False, "show_icon": False, "show_state": False, "show_label": False,
         "tap_action": t, "hold_action": {"action": "more-info"} if entity else {"action": "none"},
         "styles": {"card": [{"background": "#16181a" if bg else "transparent"}, {"border-radius": "14px"}, {"padding": "12px 6px" if bg else "4px 0"}, {"overflow": "visible"},
                             {"box-shadow": "none"}, {"border": "none"}, {"color": "#eceff1"}, {"font-family": "'Open Sans',sans-serif"}],
                    "grid": [{"grid-template-areas": '"b"'}], "custom_fields": {"b": [{"width": "100%"}]}}}
    if entity:
        c["entity"] = entity
    return c


def note(text):
    return {"type": "custom:button-card", "show_name": False, "show_icon": False, "show_state": False, "show_label": False,
            "tap_action": {"action": "none"}, "custom_fields": {"b": text},
            "styles": {"card": [{"background": "rgba(95,196,207,.08)"}, {"border-radius": "10px"}, {"padding": "8px 12px"}, {"box-shadow": "none"},
                                {"border": "none"}, {"color": "#aab2b8"}, {"font-family": "'Open Sans',sans-serif"}, {"font-size": "12px"}],
                       "grid": [{"grid-template-areas": '"b"'}], "custom_fields": {"b": [{"text-align": "left"}, {"white-space": "normal"}, {"justify-self": "start"}]}}}


QA_HDR = r"""
let sub=E.s,c='';
if(E.k==='garage'){const o=E.ids.filter(e=>!['closed'].includes(V(e))).length;sub=`A + B | ${o?o+' open':'Closed'}`;c=o?'o':'';}
else if(E.k==='patio'){const o=E.ids.filter(e=>V(e)==='open').length;sub=`Patio | ${o?o+' open':'All closed'}`;c=o?'o':'';}
else if(E.k==='doors'){const u=E.ids.filter(e=>V(e)==='unlocked').length,x=E.ids.filter(e=>!['locked','unlocked'].includes(V(e))).length;sub=`Locks | ${u?u+' unlocked':'All locked'}${x?` · ${x} offline`:''}`;c=u?'o':'';}
else if(E.k==='lights'){const n=Object.keys(states).filter(e=>e.startsWith('light.')&&states[e].state==='on').length;sub=`House | ${n} light${n===1?'':'s'} on`;c='w';}
return CSS+`${hd(E.i,E.t,sub,c)}`;"""


def actions(R):
    owner = R.owner_id()
    U = R.ura_entity
    def grp(area, icon, title, kind, ids, rows, bottom):
        extra = {"r": (stack(rows, 8), at("74px"))}
        if bottom:
            extra["z"] = (bottom, at(None, bottom="18px"))
        return tile(area, QA_HDR, E={"i": icon, "t": title, "s": "", "k": kind, "ids": [e for e in ids if e]}, extra=extra, css=[{"cursor": "default"}])
    act = lambda svc, conf=None, target=None: dict({"action": "perform-action", "perform_action": svc}, **({"confirmation": {"text": conf}} if conf else {}), **({"target": target} if target else {}))
    btn = act_btn
    pair = lambda a, b: stack([a, b], 8, cols=2)
    gA, gB = R.ext("cover.konnected_f0f5bd523b00_garage_door"), R.ext("cover.ratgdov25i_dbfe2a_door")
    remote_txt = {"unlocked": ["Remotes work", "#f0a35a"], "locked": ["Remotes locked", "#7cc68d"], "unavailable": ["Offline", "#8a9299"]}  # noqa
    garage = grp("g1", "garage", "Garage", "garage", [gA, gB], [
        stack([pict(gA, "Garage A", "garage", conf="Move Garage A?"), pict(gB, "Garage B", "garage", conf="Move Garage B?")], 10, cols=2),
        sw_row(R.ext("lock.konnected_f0f5bd523b00_lock"), "Garage A", conf="Toggle the Garage A remote lockout?", txt=remote_txt),
        sw_row(R.ext("lock.ratgdov25i_dbfe2a_lock_remotes"), "Garage B", conf="Toggle the Garage B remote lockout?", txt=remote_txt),
        sw_row(U("switch.ura_security_coordinator_garage_lockout"), "Auto lockout at night", conf="Turn the automatic garage remote lockout on or off?")],
        pair(btn("Open both", act("script.ura_qa_garage_doors_open", "Open both garage doors?")),
             btn("Close both", act("script.ura_qa_garage_doors_close", "Close both garage doors?"))))
    covers = [R.ext(f"cover.patio_{i}") for i in range(1, 6)]
    solar = U("switch.ura_hvac_coordinator_solar_cover_management", required=False)
    solar_line = {"type": "custom:button-card", "entity": solar, "show_name": False, "show_icon": False, "show_state": False, "show_label": False,
                  "tap_action": {"action": "more-info"}, "hold_action": {"action": "more-info"},
                  "custom_fields": {"b": "[[[ const on=entity&&entity.state==='on';return `<span style=\"color:${on?'#5fc4cf':'#8a9299'}\">Solar cover control is ${on?'on':'off'}.</span>` ]]]"},
                  "styles": {"card": [{"background": "transparent"}, {"padding": "2px 0"}, {"box-shadow": "none"}, {"border": "none"}, {"font-family": "'Open Sans',sans-serif"}, {"font-size": "13px"}],
                             "grid": [{"grid-template-areas": '"b"'}], "custom_fields": {"b": [{"justify-self": "start"}, {"text-align": "left"}]}}}
    patio = grp("g2", "blinds", "Patio covers", "patio", covers, [
        dict(stack([pict(c, str(i), "cover", bg=False) for i, c in enumerate(covers, 1)], 4, cols=5), v9_keep_cols=True)] + ([solar_line] if solar else []),
        pair(btn("Open all", act("script.ura_qa_patio_covers_open")), btn("Close all", act("script.ura_qa_patio_covers_close"))))
    locks = [R.ext("lock.doorlock_kwikset_zwave_frontentry"), R.ext("lock.garage_hallway_doorlock_kwikset916_zwave_garagehallway"), R.ext("lock.master_bedroom_lock")]
    doors = grp("g3", "lock", "Doors", "doors", locks, [
        stack([pict(locks[0], "Front", "lock", conf="Lock or unlock the front door?", bg=False),
               pict(locks[1], "Garage hall", "lock", conf="Lock or unlock the garage hallway door?", bg=False),
               pict(locks[2], "Master", "lock", conf="Lock or unlock the master bedroom door?", bg=False)], 6, cols=3),
        sw_row(U("switch.ura_security_coordinator_away_lock"), "Away lock (bedroom)", conf="Turn Away Lock on or off?")],
        btn("Lock all", act("lock.lock", "Lock the doors?", {"entity_id": locks}), "lock", teal=True, center=True))
    lights = grp("g4", "bulb", "Lights, fans, blinds", "lights", [], [
        pict(None, "", "pendant", bg=False),
        btn("Common areas off", act("script.ura_qa_common_areas_off"), "sofa"),
        btn("Whole house off", act("script.ura_qa_house_off", "Turn off every light and fan in the house?"), "power"),
        btn("Close common blinds", act("script.ura_qa_common_blinds_close"), "blinds"),
        btn("Close all blinds", act("script.ura_qa_all_blinds_close", "Close every blind in the house?"), "blinds"),
        btn("Guest left", act("button.press", "End guest mode now?", {"entity_id": U("button.ura_presence_coordinator_guest_left")}), "exit")], None)
    hdr = header("hdr", "Quick actions", "Garage, patio, doors, lights and blinds · one tap each")
    return view("actions", "Quick actions", ["hdr hdr hdr hdr", "g1 g2 g3 g4"], "1fr 1fr 1fr 1fr", "72px 1fr", [hdr, garage, patio, doors, lights], owner)


# ----------------------------------------------------------------------- QUICK ACTIONS (house-driven, no Security)
QA_HOUSE_HDR = r"""
let sub=E.s,c='';
if(E.k==='blinds'){const o=E.ids.filter(e=>['open','opening'].includes(V(e))).length;sub=`${E.ids.length} blinds | ${o?o+' open':'All closed'}`;c=o?'o':'';}
else if(E.k==='lights'){const n=E.ids.filter(e=>V(e)==='on').length;sub=`${E.ids.length} circuits | ${n} on`;c=n?'w':'';}
else if(E.k==='climate'){const n=E.ids.filter(e=>!['off','unavailable','unknown'].includes(V(e))).length;sub=`${E.ids.length} thermostats | ${n} running`;}
return CSS+`${hd(E.i,E.t,sub,c)}`;"""

AREA_HDR = r"""return CSS+`<div class="cap" style="padding:2px 2px 0">${E.t}</div>`;"""

SHELLY_PREFIX = re.compile(r"(?i)^shelly\s*(1\s*pm|2\s*pm|dimmer)?\s*(mini)?\s*(g4|gen\s*4)\s*")


def _qa_label(R, eid):
    """Display label (never used to classify): the friendly name without a leading Shelly model string."""
    n = ((R.state(eid) or {}).get("attributes") or {}).get("friendly_name") or eid.split(".", 1)[1]
    n = SHELLY_PREFIX.sub("", n).strip() or n
    return n[0].upper() + n[1:]


def _qa_caption(text):
    c = tile("x", AREA_HDR, E={"t": text}, css=[{"background": "none"}, {"border": "none"}, {"padding": "10px 4px 0"}, {"height": "auto"}, {"min-height": "0"}])
    c.pop("view_layout", None)
    return c


def _qa_grid(cards, cols=4):
    return {"type": "custom:layout-card", "layout_type": "custom:grid-layout",
            "layout": {"grid-template-columns": f"repeat({cols}, minmax(0, 1fr))", "grid-gap": "9px", "margin": "0", "align-items": "start",
                       "mediaquery": {"(max-width: 700px)": {"grid-template-columns": "minmax(0, 1fr)"},
                                      "(min-width: 701px) and (max-width: 1200px)": {"grid-template-columns": "repeat(2, minmax(0, 1fr))"}}},
            "v9_keep_cols": True, "cards": cards}


def _qa_sub(R, path, title, sub, cards, owner):
    head = tile("x", HDR, E={"title": title, "sub": sub, "note": ""},
                css=[{"background": "none"}, {"border": "none"}, {"padding": "2px 4px"}, {"height": "auto"}, {"min-height": "64px"}])
    head.pop("view_layout", None)
    return {"title": title, "path": path, "subview": True, "back_path": "/ura-v9/actions", "type": "panel",
            "background": view("x", "x", ["a"], "1fr", "1fr", [], owner)["background"],
            "cards": [{"type": "vertical-stack", "cards": [back_bar("Quick actions", "/ura-v9/actions", head)] + cards,
                       "card_mod": {"style": "#root { gap: 8px; padding: 16px; }"}}]}


def actions_house(R):
    """Quick actions for a house without the Security coordinator (house.quick_actions): whole-house scripts, blinds by
    room, lights by zone and room, thermostats. Every entity comes from the registry; a missing one is dropped. Anything
    that moves blinds or switches off many lights asks first. Returns [page, blinds subview?, lights subview?]."""
    H = R.house
    owner = R.owner_id()
    qa = H.quick_actions()
    S = {k: R.ext(v) for k, v in qa["scripts"].items()}
    act = lambda svc, conf=None, target=None: dict({"action": "perform-action", "perform_action": svc}, **({"confirmation": {"text": conf}} if conf else {}), **({"target": target} if target else {}))
    script = lambda role, conf: act(S[role], conf) if role in S else None
    nav = lambda p: {"action": "navigate", "navigation_path": f"/ura-v9/{p}"}
    btn = act_btn
    pair = lambda a, b: stack([a, b], 8, cols=2)

    def grp(area, icon, title, kind, ids, rows, bottom):
        extra = {"r": (stack(rows, 8), at("74px"))}
        if bottom:
            extra["z"] = (bottom, at(None, bottom="18px"))
        return tile(area, QA_HOUSE_HDR, E={"i": icon, "t": title, "s": "", "k": kind, "ids": ids}, extra=extra, css=[{"cursor": "default"}])

    blinds = [(a, [R.ext(c) for c in cs]) for a, cs in qa["blinds"]]
    lights = [(a, [R.ext(e) for e in es]) for a, es in qa["lights"]]
    all_covers = [c for _, cs in blinds for c in cs]
    all_lights = [e for _, es in lights for e in es]
    cards, cols = [], []

    # g1 whole house
    rows = [pict(None, "", "pendant", bg=False)]
    for role, label, glyph, conf in (("common_lights_off", "Common lights off", "sofa", "Turn off the common-area lights?"),
                                     ("all_lights_off", "All lights off", "power", "Turn off every light in the house?"),
                                     ("media_off", "Media off", "music", "Turn off the media players?")):
        if role in S:
            rows.append(btn(label, script(role, conf), glyph))
    rows += [sw_row(R.ext(m), _qa_label(R, m), icon="music") for m in qa["media"]]
    if len(rows) > 1:
        cols.append("g1")
        cards.append(grp("g1", "home", "Whole house", "", [], rows, None))

    # g2 blinds
    if all_covers or "blinds_open" in S or "blinds_close" in S:
        ob = btn("Open all", script("blinds_open", "Open every blind in the house?") or act("cover.open_cover", "Open every blind in the house?", {"entity_id": all_covers}), "blinds")
        cb = btn("Close all", script("blinds_close", "Close every blind in the house?") or act("cover.close_cover", "Close every blind in the house?", {"entity_id": all_covers}), "blinds")
        rows = [btn(f"Blinds by room · {len(blinds)}", nav("actions-blinds"), "window")] if blinds else []
        cols.append("g2")
        cards.append(grp("g2", "blinds", "Blinds", "blinds", all_covers, rows, pair(ob, cb)))

    # g3 lights by zone
    zone_of = {a: H.area_zone(a) for a, _ in lights}
    zones = [z for z in H.zone_order if z and any(zone_of[a] == z for a, _ in lights)]
    if lights:
        rows = []
        for z in zones:
            ids = [e for a, es in lights if zone_of[a] == z for e in es]
            rows.append(btn(f"{z} off", act("homeassistant.turn_off", f"Turn off all {len(ids)} lights and switches in {z}?", {"entity_id": ids}), "power"))
        rows.append(btn(f"Lights by room · {len(lights)}", nav("actions-lights"), "bulb"))
        cols.append("g3")
        cards.append(grp("g3", "bulb", "Lights", "lights", all_lights, rows, None))

    # g4 thermostats: the house's own presets, behind a confirmation (URA climate control is not on here yet)
    from views import _stat_name
    stats = [t for t in H.thermostats if R.ext(t["entity"], required=False)]
    presets = [(r, l, c) for r, l, c in (("cool_72", "Cool 72", "Set every thermostat to cool at 72°?"), ("eco_78", "Eco 78", "Set every thermostat to eco at 78°?"),
                                         ("thermostats_off", "All off", "Turn every thermostat off?")) if r in S]
    if stats or presets:
        rows = [sw_row(t["entity"], _stat_name(R, t), tap={"action": "more-info"}, icon="thermo",
                       txt={"heat": ["Heat", "#f0a35a"], "cool": ["Cool", "#5fc4cf"], "heat_cool": ["Auto", "#eac578"], "auto": ["Auto", "#eac578"],
                            "off": ["Off", "#8a9299"], "unavailable": ["Offline", "#8a9299"]}) for t in stats]
        if presets:
            rows.append(note("Thermostat presets: these run the house’s own scripts until URA climate control is switched on here."))
        bottom = stack([btn(l, script(r, c), center=True) for r, l, c in presets], 8, cols=len(presets)) if presets else None
        cols.append("g4")
        cards.append(grp("g4", "thermo", "Thermostats", "climate", [t["entity"] for t in stats], rows, bottom))

    n = max(len(cols), 1)
    hdr = header("hdr", "Quick actions", "Whole house, blinds, lights and thermostats · anything that moves blinds or switches off many lights asks first")
    page = view("actions", "Quick actions", [" ".join(["hdr"] * n), " ".join(cols) if cols else "hdr"], " ".join(["1fr"] * n), "72px 1fr", [hdr] + cards, owner)
    out = [page]

    if blinds:
        tiles = []
        for a, cs in blinds:
            name = R.area_name(a)
            body = [dict(stack([pict(c, _qa_label(R, c), "cover", conf=f"Move {_qa_label(R, c)}?", bg=False) for c in cs], 4, cols=min(len(cs), 4)), v9_keep_cols=True),
                    pair(btn("Open", act("cover.open_cover", f"Open the {name} blinds?", {"entity_id": cs}), center=True),
                         btn("Close", act("cover.close_cover", f"Close the {name} blinds?", {"entity_id": cs}), center=True))]
            t = tile("x", AREA_HDR, E={"t": f"{name} · {len(cs)}"}, extra={"r": (stack(body, 8), at("46px")), }, css=[{"cursor": "default"}, {"min-height": "236px"}])
            t.pop("view_layout", None)
            tiles.append(t)
        out.append(_qa_sub(R, "actions-blinds", "Blinds by room", f"{len(all_covers)} blinds in {len(blinds)} rooms · tap a blind to move it", [_qa_grid(tiles)], owner))

    if lights:
        secs = []
        for z in zones + [None]:
            group = [(a, es) for a, es in lights if zone_of[a] == z]
            if not group:
                continue
            secs.append(_qa_caption(f"{z or 'Other rooms'} · {sum(len(es) for _, es in group)}"))
            tiles = []
            for a, es in group:
                rows = [_qa_caption_inline(R.area_name(a))] + [sw_row(e, _qa_label(R, e)) for e in es]
                tiles.append(stack(rows, 6))
            secs.append(_qa_grid(tiles))
        sub = f"{len(all_lights)} light and switch circuits by zone and room · tap to switch"
        if qa["unplaced"]:
            sub += f" · {len(qa['unplaced'])} with no room in HA are not listed"
        out.append(_qa_sub(R, "actions-lights", "Lights by room", sub, secs, owner))
    return out


def _qa_caption_inline(text):
    c = tile("x", AREA_HDR, E={"t": text}, css=[{"background": "none"}, {"border": "none"}, {"padding": "4px 2px 0"}, {"height": "auto"}, {"min-height": "0"}])
    c.pop("view_layout", None)
    return c


# ===================================================================== ENERGY (charger house: no home battery)
# V9-WIGTON-ENERGY-TAB-1. The house's charger card follows the charger's own status sensor (house.House.charger).
# Charge button by status state (Eviqo states seen 12-21: unplugged, plugged, charging, stopped). Any other state =
# "start". No status sensor -> the charger switch decides (on = stop, off = start).
CHARGE_BUTTON = {"unplugged": "plug", "unavailable": "offline", "unknown": "offline", "charging": "stop"}

ENC_PRICE = r"""
const eff=parseFloat(A(E.tou,'effective_import_rate')),imp=parseFloat(A(E.tou,'import_rate'));const c=x=>(x*100).toFixed(1)+'¢';
const per=V(E.tou);const sch=A(E.tou,'schedule_today')||[];const nx=A(E.tou,'next_period');const hrs=parseFloat(A(E.tou,'hours_until_transition'));
const multi=new Set(sch.map(r=>r.period)).size>1||(ok(nx)&&nx!==per);const PL={off_peak:'Off-peak',mid_peak:'Mid-peak',peak:'Peak'};
const pill=multi?`${PL[per]||cap(per)} now`:'Same all day';
const nxt=multi&&ok(nx)?`${PL[nx]||cap(nx)}${isNaN(hrs)?'':' in '+(hrs<1?Math.round(hrs*60)+' min':Math.round(hrs)+' h')}`:'Same price all day';
const parts=!isNaN(imp)&&!isNaN(eff)?`${c(imp)} energy + ${c(eff-imp)} delivery`:'';const src=String(A(E.tou,'rate_source')||'').replace(/^[^(]*\.json\s*\((.*)\)\s*$/,'$1').replace(/\s*\([A-Z]{2,5}\)/g,'').replace(/\s\+\s/g,' · ');
return CSS+`<div class="row" style="align-items:flex-start"><div style="min-width:0"><div class="xs dim" style="text-transform:uppercase;letter-spacing:.05em">Electricity now</div>
<div style="font-size:24px;font-weight:700;color:#5fc4cf;margin-top:4px">${isNaN(eff)?'—':c(eff)+' per kWh'}</div>${parts?`<div class="sm" style="color:#aab2b8;margin-top:2px">${parts}</div>`:''}</div>
<span style="background:#1f3033;color:#5fc4cf;border-radius:999px;padding:6px 10px;font-size:12px;font-weight:600;white-space:nowrap">${pill}</span></div>
<div class="sm" style="margin-top:10px">${nxt}</div><div class="grow"></div>${src?`<div class="xs dim" style="margin-top:8px;line-height:1.4">${src}</div>`:''}`;
"""

ENC_CHARGER = r"""
const st=E.st?V(E.st):null;const swon=V(E.sw)==='on';const mode=E.st?(E.cb[st]||'start'):(swon?'stop':'start');
const on=V(E.on)==='on';const b=parseFloat(V(E.bat));const er=N(V(E.er)),tr=N(V(E.tr));
const W9=window.__v9chg=window.__v9chg||{};W9.h=hass;
const lim=parseFloat(V(E.lim)),lmin=parseFloat(A(E.lim,'min')),lmax=parseFloat(A(E.lim,'max')),lst=parseFloat(A(E.lim,'step'))||1;
if(!W9.go)W9.go=(id,v)=>{window.__v9chg.h.callService('number','set_value',{entity_id:id,value:v})};
if(!W9.sw)W9.sw=(id,s)=>{window.__v9chg.h.callService('switch',s,{entity_id:id})};
const nv=d=>{let v=lim+d*lst;if(!isNaN(lmin))v=Math.max(lmin,v);if(!isNaN(lmax))v=Math.min(lmax,v);return v};
const R0=44,C=2*Math.PI*R0,f=isNaN(b)?0:Math.max(0,Math.min(1,b/100));const rc=b<30?'#f0a35a':'#7cc68d';
const ring=`<svg width="104" height="104" viewBox="0 0 104 104" style="flex-shrink:0"><circle cx="52" cy="52" r="44" fill="none" stroke="#3a3f44" stroke-width="10"/><circle cx="52" cy="52" r="44" fill="none" stroke="${rc}" stroke-width="10" stroke-linecap="round" stroke-dasharray="${(C*f).toFixed(1)} ${C.toFixed(1)}" transform="rotate(-90 52 52)"/><text x="52" y="56" text-anchor="middle" fill="#eceff1" font-size="22" font-weight="700" font-family="Open Sans,sans-serif">${isNaN(b)?'—':Math.round(b)+'%'}</text><text x="52" y="74" text-anchor="middle" fill="#8a9299" font-size="11" font-family="Open Sans,sans-serif">battery</text></svg>`;
const SL={unplugged:'Not plugged in',plugged:'Plugged in',stopped:'Plugged in, stopped',charging:'Charging'};const head=ok(st)?(SL[st]||cap(st)):(swon?'Charging':'Idle');
const bs='height:48px;border-radius:12px;font:600 14px Open Sans,sans-serif;display:flex;align-items:center;justify-content:center;width:100%;';
const btn=mode==='plug'||mode==='offline'?`<button type="button" disabled style="${bs}border:1px dashed #5b6166;background:transparent;color:#aab2b8;cursor:default">${mode==='plug'?'Plug in to charge':'Charger offline'}</button>`
 :`<button type="button" onclick="window.__v9chg.sw('${E.sw}','${mode==='stop'?'turn_off':'turn_on'}');event.stopPropagation()" style="${bs}pointer-events:auto;cursor:pointer;border:0;background:${mode==='stop'?'#3a2a1c':'#1f3033'};color:${mode==='stop'?'#f0a35a':'#5fc4cf'}">${mode==='stop'?'Stop charging':'Start charging'}</button>`;
const pm=(d,l,a)=>`<button type="button" aria-label="${a}" onclick="window.__v9chg.go('${E.lim}',${nv(d)});event.stopPropagation()" style="pointer-events:auto;cursor:pointer;width:44px;height:40px;border:0;border-radius:10px;background:transparent;color:#eceff1;font-size:20px">${l}</button>`;
const step=E.lim?`<div style="height:48px;border-radius:12px;background:rgba(255,255,255,.05);display:flex;align-items:center;justify-content:space-between;padding:0 4px">${pm(-1,'−','Lower current limit')}<span style="font-size:15px;font-weight:600">${isNaN(lim)?'—':lim+' A'}</span>${pm(1,'+','Raise current limit')}</div>`:'';
const du=String(V(E.du)||'').split(':').map(Number);const dur=du.length===3&&!du.some(isNaN)?`${du[0]?du[0]+' h ':''}${Math.round(du[1]+du[2]/60)} m`:'';
const se=N(V(E.se),1);const pw=parseFloat(V(E.pw));const pu=A(E.pw,'unit_of_measurement');const kw=isNaN(pw)?'—':(pu==='kW'?pw:pw/1000).toFixed(1);const vo=N(V(E.vo));
const li=(a,b)=>`<div class="row sm" style="padding-top:8px"><span class="dim">${a}</span><span>${b}</span></div>`;
return CSS+`<div class="row"><span class="xs dim" style="text-transform:uppercase;letter-spacing:.05em">Car charger</span>${E.on?`<span class="xs" style="display:flex;align-items:center;gap:6px;color:${on?'#7cc68d':'#e5645a'}"><span style="width:8px;height:8px;border-radius:50%;background:${on?'#7cc68d':'#e5645a'}"></span>${on?'Online':'Offline'}</span>`:''}</div>
${E.ph?`<picture style="display:block;margin-top:12px"><source media="(min-width:701px)" srcset="${E.ph[1]||E.ph[0]}"><img src="${E.ph[0]}" alt="${E.name||'Car'}" style="width:100%;aspect-ratio:16/9;object-fit:cover;border-radius:14px;display:block"></picture>`:''}
<div style="display:flex;align-items:center;gap:16px;margin-top:12px">${E.bat?ring:''}<div style="display:flex;flex-direction:column;gap:6px;min-width:0"><span style="font-size:20px;font-weight:700">${head}</span>
<span class="sm" style="color:#aab2b8">${er??'—'} mi electric · ${tr??'—'} mi total</span></div></div>
<div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-top:14px">${btn}${step}</div>
<div style="margin-top:12px;border-top:1px solid rgba(255,255,255,.06)">${E.se?li('Last session',`${se??'—'} kWh${dur?' · '+dur:''}`):''}${li('Supply',`${E.vo?(vo??'—')+' V · ':''}${kw} kW now`)}</div>`;
"""

# The car's own facts the charger card does not show (the charger card already has battery %, electric and total
# range, and plug/charge state, so those are left out here). Was the separate Car page; merged 12-21.
ENC_CAR = r"""
const v=e=>e?V(e):null;const n=(e,d=0)=>e?N(V(e),d):null;const u=e=>A(e,'unit_of_measurement')||'';
const cell=(a,b,c='')=>`<div style="border-radius:12px;background:#16181a;padding:10px 12px;display:flex;flex-direction:column;gap:2px;min-width:0"><span class="xs dim">${a}</span><span style="font-size:17px;font-weight:600" class="${c}">${b}</span></div>`;
const lk=v(E.locked);const st=v(E.state);const loc=v(E.location);const fr=n(E.fuel_range);
const pr=E.problems.filter(e=>V(e)==='on');const op=E.openings.filter(e=>V(e)==='on');const fn=e=>(A(e,'friendly_name')||e).replace(E.name,'').trim();
const row=(c,t,s)=>`<div class="row sm" style="padding-top:8px"><span class="dim">${t}</span><span class="${c}">${s}</span></div>`;
const cells=[E.fuel?cell('Fuel',(n(E.fuel)??'—')+'%'+(E.fuel_range?` · ${fr??'—'} ${u(E.fuel_range)}`:'')):'',
 E.locked?cell('Doors',lk==='off'?'Locked':(lk==='on'?'Unlocked':'—'),lk==='on'?'orange':'green'):'',
 E.location?cell('Where',loc==='home'?'Home':(ok(loc)?cap(loc.replace('not_home','away')):'—')):'',
 E.odometer?cell('Odometer',(Number(v(E.odometer))||0).toLocaleString()+' '+u(E.odometer)):'',
 E.service?cell('Service in',(ok(v(E.service))?Math.round(Number(v(E.service))).toLocaleString():'—')+' '+u(E.service)):''].filter(Boolean).join('');
return CSS+`<div class="row"><span class="xs dim" style="text-transform:uppercase;letter-spacing:.05em">${E.name||'Car'}</span>${ok(st)?`<span class="xs dim">${cap(String(st).toLowerCase())}</span>`:''}</div>
<div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-top:12px">${cells}</div>
<div style="margin-top:10px;border-top:1px solid rgba(255,255,255,.06)">${pr.map(e=>row('orange',fn(e),'warning')).join('')}${op.map(e=>row('orange',fn(e),'open')).join('')}
${row(pr.length?'orange':'green','Warnings',pr.length?pr.length+' on':`${E.problems.length} checks clear`)}${row(op.length?'orange':'green','Doors + windows',op.length?op.length+' open':'all shut')}</div>
<div class="grow"></div>${E.updated&&ok(v(E.updated))?`<div class="xs dim" style="margin-top:8px">Car reported ${T12(v(E.updated))}</div>`:''}`;
"""

# Shown on the charger-house Energy page's car tile (the rest of CAR_ROLES_SHOWN is on the charger card).
ENC_CAR_ROLES = ("fuel", "fuel_range", "odometer", "locked", "state", "location", "service", "updated")

ENC_TILES = r"""
const st=(t,v,u,s)=>`<div style="border-radius:14px;background:#16181a;padding:12px;display:flex;flex-direction:column;gap:4px;min-width:0"><span class="xs dim" style="text-transform:uppercase;letter-spacing:.05em">${t}</span><span style="font-size:20px;font-weight:700">${v}${u}</span><span class="xs dim">${s}</span></div>`;
const kwh=e=>{const n=N(V(e),1);return n??'—'};const eff=parseFloat(A(E.tou,'effective_import_rate'));const tk=parseFloat(V(E.td));const co=tk*eff;const mo=HD(new Date()).toLocaleString('en-US',{month:'long'});
return CSS+`<div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px">${st('Today',kwh(E.td),' kWh','charged')}${st(mo,kwh(E.mo),' kWh','charged')}${st('Cost',isNaN(co)?'—':'$'+co.toFixed(2),'','car today')}</div>`;
"""

ENC_DEC = r"""
const d=(A(E.rd,'decisions')||[]).slice().sort((a,b)=>String(b.timestamp_iso).localeCompare(String(a.timestamp_iso))).slice(0,3);
const rows=d.map(x=>`<div style="display:flex;gap:10px;font-size:14px;padding-top:8px"><span class="dim" style="width:72px;flex-shrink:0">${T12(x.timestamp_iso)}</span><span>${cap(x.reason||String(x.action||'').replace(/_/g,' '))}</span></div>`).join('');
return CSS+`<div class="xs dim" style="text-transform:uppercase;letter-spacing:.05em">What the house did</div>${rows||'<div class="sm dim" style="padding-top:8px">Nothing yet today</div>'}`;
"""


def energy_charger(R):
    """Energy page for a house whose energy coordinator runs a car charger and no home battery (house.House.charger)."""
    H, owner, U = R.house, R.owner_id(), R.ura_entity
    ch = H.charger
    car = H.cars[0] if H.cars else {"roles": {}, "name": ""}
    ro = lambda k: R.ext(car["roles"][k]) if car["roles"].get(k) else None
    x = lambda e: R.ext(e) if e else None
    tou = U("sensor.ura_energy_coordinator_tou_period")
    price = tile("price", ENC_PRICE, E=dict(tou=tou), css=[{"height": "auto"}, {"min-height": "200px"}], tap={"action": "more-info", "entity": tou})
    chg = tile("chg", ENC_CHARGER, E=dict(st=x(ch["status"]), sw=x(ch["switch"]), cb=CHARGE_BUTTON, on=x(ch["online"]), lim=x(ch["limit"]),
                                         se=x(ch["session"]), du=x(ch["duration"]), pw=x(ch["power"]), vo=x(ch["voltage"]),
                                         bat=ro("battery"), er=ro("battery_range"), tr=ro("range"), name=car.get("name") or "", ph=ch["photos"] or None),
               css=[{"height": "auto"}])
    tiles = tile("tiles", ENC_TILES, E=dict(td=x(ch["today"]), mo=x(ch["month"]), tou=tou),
                 css=[{"height": "auto"}, {"cursor": "default"}])
    notes = [("Charge by rate", "switch.ura_energy_coordinator_evse_tou_management", "Times charging to the cheapest rate; nothing to time when the price is the same all day."),
             ("Pre-cool before peak", "switch.ura_energy_coordinator_energy_saver_pre_cool", "Cools the house ahead of peak rates; idle when the plan has no peak."),
             ("Battery fill", "switch.ura_energy_coordinator_smart_battery_fill", "Sizes the overnight home-battery fill; no home battery here, so it does nothing.")]
    rows = []
    for n, e, note in notes:
        nt = tile("auto", r"""return `<div style="font-size:12.5px;color:#8a9299;line-height:1.35;padding:0 12px 6px">${E.t}</div>`;""", E={"t": note},
                  css=[{"background": "none"}, {"border": "none"}, {"padding": "0"}, {"height": "auto"}, {"min-height": "0"}, {"cursor": "default"}])
        nt.pop("view_layout")
        nt["extra_styles"] = "ha-card { min-height: 0 !important; height: auto !important; }"
        rows += [sw_row(U(e), n), nt]
    sw = tile("sw", r"""return CSS+`<div class="xs dim" style="text-transform:uppercase;letter-spacing:.05em">What URA may do</div>`;""",
              extra={"g": (stack(rows, 8), [{"margin-top": "12px"}])}, css=[{"height": "auto"}, {"cursor": "default"}])
    dec = tile("dec", ENC_DEC, E=dict(rd=U("sensor.ura_energy_coordinator_recent_decisions")), css=[{"height": "auto"}, {"cursor": "default"}])
    ctile = None
    if H.cars:
        bins = [e for e in car["entities"] if e.startswith("binary_sensor.")]
        CE = {k: ro(k) for k in ENC_CAR_ROLES}
        CE.update(name=car["name"], problems=[R.ext(e) for e in bins if R.device_class(e) == "problem"],
                  openings=[R.ext(e) for e in bins if R.device_class(e) in ("door", "window")])
        ctile = tile("car", ENC_CAR, E=CE, css=[{"height": "auto"}], tap={"action": "more-info", "entity": ro("range") or car["entities"][0]})
    hdr = header("hdr", "Energy", "Car charger · car · electricity price" if ctile else "Car charger · electricity price")
    areas = ["hdr hdr hdr", "price chg chg"] + (["car chg chg"] if ctile else []) + ["tiles chg chg", "sw sw dec"]
    return view("energy", "Energy", areas, "1fr 1fr 1fr", "64px" + " auto" * (len(areas) - 1),
                [hdr, price, chg] + ([ctile] if ctile else []) + [tiles, sw, dec], owner, scroll=True)
