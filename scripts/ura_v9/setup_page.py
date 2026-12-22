"""ura-v9 Setup page (DECISION-TRAINING-MODE-1 D5; prototype A, branch proto/training-v9 eb226c317).

Organised by scope, operator 2026-12-21: Rooms, Zones, House, then one section per coordinator. A section shows only
when one of its items needs setup or training, or is learning; items that need no training fold into a
"No training needed · n" line inside their section. Progress = done items / all items.

Live data (registry unique_ids, never entity-id strings):
  * sensor `universal_room_automation_decision_training`, attribute `decisions` (the calibrator snapshot; per
    decision: state, basis, point_t, health, setup_steps, setup_complete, refit_moves),
  * sensor `universal_room_automation_security_armed_state`, attribute `garage_auto_open_setup` (per allowlisted
    person: status ready / asks first / cannot / pending, and a plain line),
  * switch `universal_room_automation_show_setup_page` (visibility; the page and its nav button exist only when it
    is in the registry).
Candidate verdicts with no entity are the static STATIC list below, each with its source audit.
"""
from __future__ import annotations

from views import tile, view, small_btn, TEMPLATES

SWITCH_UID = "universal_room_automation_show_setup_page"        # switch.py ShowSetupPageSwitch
TRAINING_UID = "universal_room_automation_decision_training"     # sensor.py DecisionTrainingSensor
ARMED_UID = "universal_room_automation_security_armed_state"     # sensor.py SecurityArmedStateSensor (garage setup rows)
UNDO_UID = "universal_room_automation_training_garage_open_undo"  # button.py training Undo (verb undo)
HIDE_AT_PCT = 75          # operator 2026-12-21: the hide control appears at >= 75 %
CONFIG_PATH = "/config/integrations/integration/universal_room_automation"

# Section order: scopes, then coordinators (prototype A icons/colours).
SECTIONS = [
    {"key": "rooms", "name": "Rooms", "icon": "door", "cls": "", "sub": "Room lights and room settings"},
    {"key": "zones", "name": "Zones", "icon": "home", "cls": "", "sub": "Zone settings"},
    {"key": "house", "name": "House", "icon": "home", "cls": "w", "sub": "Whole-house modes"},
    {"key": "security", "name": "Security", "icon": "shield", "cls": "o", "sub": "Garage auto-open and alerts"},
    {"key": "presence", "name": "Presence", "icon": "eye", "cls": "", "sub": "Who comes through the doors"},
]

# Verdicts with no entity, measured at one house: `house` = the generator's --house profile they were measured at;
# `room` = the URA room (config entry title, registry) the row is about. A row shows only at its house and, for a room
# row, only when that room exists. kind: quiet = no training needed (counts done), done = a fix applied (counts done).
MEASURED_AT = "madrone"
STATIC = [
    # docs/planning/AUDIT_lights_on_darkness_s0.md (S0, 12-21): NO-GO on calibration; strict wrong-on 2 of 273 (0.7%),
    # settings suffice; follow-ups were two room settings (Study A pucks, Master Closet), see the residuals audit.
    {"sec": "rooms", "house": MEASURED_AT, "title": "Lights on when dark", "kind": "quiet",
     "text": "Checked: no training needed. 2 of 273 turn-ons were undone by someone who stayed (99.3% right). The misses were two room settings."},
    # docs/planning/AUDIT_training_residuals_and_perimeter.md §1 (Study A pucks: config-only fix, applied 12-21)
    {"sec": "rooms", "house": MEASURED_AT, "room": "Study A", "title": "Study A entry lights", "kind": "done", "text": "Settings fix applied Dec 21."},
    # docs/planning/AUDIT_training_residuals_and_perimeter.md §2 (Master Closet: not a bug, no change needed)
    {"sec": "rooms", "house": MEASURED_AT, "room": "Master Closet", "title": "Master Closet light level", "kind": "quiet",
     "text": "Checked. The sensor sees the closet's own light. No change needed."},
    # docs/planning/AUDIT_training_candidates.md R2 (9 of 1353 URA offs turned back on within 2 min)
    {"sec": "rooms", "house": MEASURED_AT, "title": "Lights off when empty", "kind": "quiet",
     "text": "Settings are enough. 0.7% turned back on within 2 minutes (99.3% right)."},
    # docs/planning/AUDIT_training_candidates.md P1 (Away mode: no score to learn from yet)
    {"sec": "house", "house": MEASURED_AT, "title": "Away mode", "kind": "quiet", "text": "Nothing to learn yet."},
    # docs/planning/AUDIT_training_candidates.md S1 + AUDIT_training_residuals_and_perimeter.md (needs a label button)
    {"sec": "security", "house": MEASURED_AT, "title": "Perimeter alerts", "kind": "quiet", "text": "Waiting on a Real / False alarm button. Nothing to do now."},
    # docs/planning/AUDIT_training_candidates.md P5 (FITS-SLOW, ~10 days)
    {"sec": "presence", "house": MEASURED_AT, "title": "Egress identity floors", "kind": "quiet", "text": "Slow to learn. Not worth training now."},
]


def static_rows(R):
    """STATIC rows that apply to this house: its own measurements, and room rows only for rooms it has."""
    titles = {r["title"] for r in R.rooms()}
    return [{k: v for k, v in x.items() if k not in ("house", "room")} for x in STATIC
            if x["house"] == R.house.name and (not x.get("room") or x["room"] in titles)]


# Shared model: E.dt (decisions sensor), E.sa (garage setup rows), E.st (static list), E.sec (sections), E.hide.
# Returns {secs:[{...S, items:[{title,kind,text,bar}]}], all:[items], pct, hero}. Kinds: done, skip, quiet (done);
# you, off, later (needs setup); learn (learning).
MODEL = r"""
const SM=(()=>{const st=(e)=>e&&states[e]?states[e]:null;const live=e=>{const x=st(e);return x&&!['unavailable','unknown'].includes(x.state)?x:null};
const dtS=live(E.dt),saS=live(E.sa);const dtOk=!!(dtS&&dtS.attributes&&dtS.attributes.decisions);
const ds=dtOk?dtS.attributes.decisions:{};const saOk=!!(saS&&saS.attributes&&saS.attributes.garage_auto_open_setup);const rows=saOk?saS.attributes.garage_auto_open_setup:{};
const items=E.st.map(x=>({sec:x.sec,title:x.title,kind:x.kind,text:x.text}));
const g=ds.garage_open;
const unavail=!dtOk||(!!g&&!saOk);
if(g&&saOk){const nm=p=>{const l=(rows[p]||{}).line||p;return String(l).split(':')[0]||p};
 const ppl=Object.keys(rows);const steps=((g.setup_steps||{}).drive_in)||{};
 if(!ppl.length)items.push({sec:'security',title:'Drivers',kind:'you',text:'No one is on the garage list yet. Add drivers in the Security settings.'});
 ppl.forEach(p=>{const r=rows[p]||{};const s=r.status;const k=s==='ready'?'done':(s==='pending'?'later':'you');
  items.push({sec:'security',title:nm(p)+': phone and car',kind:k,text:s==='ready'?'Linked.':(r.line?String(r.line).split(': ').slice(1).join(': ')||r.line:'Not linked yet.')})});
 const ready=ppl.some(p=>(rows[p]||{}).status==='ready');
 const acting=g.point_t!=null&&!isNaN(Number(g.point_t))&&g.health!=='off'&&g.health!=='not_opted_in';
 const pt=g.point_t!=null&&!isNaN(Number(g.point_t))?Number(g.point_t).toFixed(2):'its default';
 items.push(g.health==='off'?{sec:'security',title:'Garage auto-open',kind:'off',text:'Turned off. Turn it back on in the Security settings.'}
  :acting?{sec:'security',title:'Garage auto-open',kind:'done',text:`On. Opens above ${pt}.`}
  :{sec:'security',title:'Garage auto-open',kind:ready?'you':'off',text:ready?'Ready. Starts at the cautious default. Turn on in the Security settings.':'Off. Link the drivers first.'});
 const subs=Object.keys(steps);const dn=subs.filter(s=>(steps[s]||{}).done).length;
 const gdone=!!g.setup_complete;
 items.push(gdone?{sec:'security',title:'Guided fit',kind:'done',text:`${subs.length?dn+' of '+subs.length+' arrivals confirmed. ':''}Set for this house at ${pt}.`}
  :acting?{sec:'security',title:'Guided fit',kind:'you',text:`${dn} of ${subs.length} arrivals confirmed. Drive in once each so URA can set the number.`,bar:subs.length?Math.round(dn/subs.length*100):0}
  :{sec:'security',title:'Guided fit',kind:'later',text:'Starts once auto-open is on.'});
 const mv=(g.refit_moves||[]).length;
 items.push(!gdone?{sec:'security',title:'House fit',kind:'later',text:'Starts after the guided fit.'}
  :(['drifting','watch','silent'].includes(g.health)?{sec:'security',title:'House fit',kind:'learn',text:`Fine-tuning${mv?' after '+mv+' move'+(mv>1?'s':''):''}. Now ${pt}. Every move can be undone.`}
  :{sec:'security',title:'House fit',kind:'done',text:`Keeps itself tuned at ${pt}.`}));
}
Object.keys(ds).filter(k=>k!=='garage_open').forEach(k=>{const d=ds[k]||{};const on=d.point_t!=null&&d.health!=='off';
 items.push({sec:'other',title:k.replace(/_/g,' '),kind:on?(d.setup_complete===false?'learn':'done'):'off',text:on?(isNaN(Number(d.point_t))?'Acting.':'Acting at '+Number(d.point_t).toFixed(2)+'.'):'Not turned on.'})});
const DONE=['done','skip','quiet'];const nd=items.filter(i=>DONE.includes(i.kind)).length;
const empty=!unavail&&!items.length;
const pct=unavail||empty?null:Math.floor(nd/items.length*100);
const secs=E.sec.concat(items.some(i=>i.sec==='other')?[{key:'other',name:'Other decisions',icon:'check',cls:'',sub:'Registered with training'}]:[])
 .map(S=>Object.assign({},S,{items:items.filter(i=>i.sec===S.key)}))
 .filter(S=>S.items.some(i=>!DONE.includes(i.kind)));
const has=k=>items.some(i=>i.kind===k);
const gi=t=>items.find(i=>i.title===t)||{};
let hero;
if(unavail)hero={h:'Setup data unavailable.',sub:'URA has not published its setup state yet (starting up, or the Coordinator Manager is not running). Check again in a minute.',btn:null,na:1};
else if(empty)hero={h:'Nothing to set up at this house yet.',sub:'No decision here is registered for training, and no checks have been run at this house.',btn:null,na:1};
else if(pct>=100)hero={h:'URA is set up.',sub:'Nothing hard is left to learn. URA keeps itself tuned and tells you if anything moves.',btn:null,done:1};
else if(g&&(!Object.keys(rows).length||items.some(i=>/: phone and car$/.test(i.title)&&i.kind==='you')))hero={h:'Start with who drives.',sub:'Link each driver\'s phone to their car so the garage can open for them.',btn:'Link the first driver'};
else if(g&&['you','off'].includes(gi('Garage auto-open').kind)&&g.health!=='off')hero={h:'Drivers are linked. Turn on garage auto-open next.',sub:'URA checked your history: most decisions need no training.',btn:'Turn on garage auto-open'};
else if(g&&gi('Guided fit').kind==='you')hero={h:'Garage auto-open is on. Confirm a few arrivals.',sub:'Each drive-in moves it closer to your house\'s own number.',btn:'Open Security settings'};
else if(has('learn'))hero={h:'Nearly done. The garage is fine-tuning itself.',sub:'It moves one small step at a time, and every move can be undone. Nothing else needs you.',btn:'Review the last move'};
else hero={h:`${items.filter(i=>!DONE.includes(i.kind)).length} item${items.filter(i=>!DONE.includes(i.kind)).length===1?'':'s'} still need you.`,sub:'Everything else is checked.',btn:'Open settings'};
return {secs,all:items,pct,hero,DONE,unavail,empty};})();
"""

HERO = MODEL + r"""
const H=SM.hero,P=SM.pct,C=326.7;const cnt=t=>SM.all.filter(i=>t.includes(i.kind)).length;
const ring=`<div style="width:150px;height:150px;position:relative;flex-shrink:0"><svg viewBox="0 0 120 120" width="100%" height="100%"><circle cx="60" cy="60" r="52" fill="none" stroke="#16181a" stroke-width="11"/>${P&&!H.na?`<circle cx="60" cy="60" r="52" fill="none" stroke="${H.done?'#7cc68d':'#5fc4cf'}" stroke-width="11" stroke-linecap="round" stroke-dasharray="${C}" stroke-dashoffset="${(C*(1-P/100)).toFixed(1)}" transform="rotate(-90 60 60)"/>`:''}</svg><div style="position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center">${H.na?`<div class="big dim">—</div>`:H.done?`<div class="green" style="transform:scale(2.2)">${ic('check')}</div><div class="cap" style="margin-top:14px">set up</div>`:`<div class="big">${P}<span style="font-size:.45em;color:#8a9299">%</span></div><div class="cap" style="margin-top:4px">set up</div>`}</div></div>`;
const stat=(v,c,s)=>`<div style="background:#16181a;border-radius:12px;padding:10px 12px"><div class="mid ${c}">${v}</div><div class="s">${s}</div></div>`;
const stats=`<div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin-top:14px">${stat(cnt(SM.DONE),'green','done')}${stat(cnt(['you','off','later']),'orange','need you')}${stat(cnt(['learn']),'teal','learning')}</div>`;
return CSS+`<style>.sh{display:flex;gap:22px;align-items:center}@media (max-width:700px){.sh{flex-direction:column;text-align:center}}</style><div class="sh">${ring}<div style="flex:1;min-width:0"><div class="t" style="font-size:19px">${H.h}</div><div class="s">${H.sub}</div>${H.na?'':stats}${H.btn?`<div style="margin-top:12px"><span class="btn t">${H.btn}</span></div>`:''}</div></div>`;
"""

LIST = MODEL + r"""
const PILL={done:['#7cc68d','rgba(124,198,141,.15)','Done','&#10003;'],you:['#fff','#c8740c','Needs you','!'],learn:['#5fc4cf','#1f3033','Learning','&middot;'],
 skip:['#cfd5da','rgba(255,255,255,.08)','Not needed','&middot;'],off:['#cfd5da','rgba(255,255,255,.08)','Off','&middot;'],later:['#cfd5da','rgba(255,255,255,.08)','Not started','&middot;']};
const pc=(k)=>{const p=PILL[k]||PILL.skip;return `background:${p[1]};color:${p[0]}`};
const row=i=>{const p=PILL[i.kind]||PILL.skip;return `<div style="display:flex;align-items:center;gap:12px;padding:11px 12px;border-radius:12px;margin-top:6px;background:${i.kind==='you'?'rgba(200,116,12,.13)':'#16181a'}"><div style="width:26px;height:26px;border-radius:50%;flex-shrink:0;display:flex;align-items:center;justify-content:center;${pc(i.kind)}">${p[3]}</div><div style="flex:1;min-width:0"><b>${i.title}</b><div class="xs ${i.kind==='you'?'':'dim'}" style="margin-top:3px;line-height:1.4">${i.text}</div>${i.bar!=null?`<div style="height:6px;border-radius:3px;background:#272a2d;overflow:hidden;margin-top:6px"><i style="display:block;height:100%;width:${i.bar}%;background:#5fc4cf"></i></div>`:''}</div><span class="pchip" style="${pc(i.kind)}">${p[2]}</span></div>`};
const qrow=i=>`<div style="display:flex;gap:8px;font-size:13px;padding:7px 0;border-top:1px solid rgba(255,255,255,.04);line-height:1.4"><span class="green">${ic('check',15)}</span><span style="flex:1"><b>${i.title}</b> <span class="dim">${i.text}</span></span></div>`;
const badge=S=>{const y=S.items.filter(i=>['you','off','later'].includes(i.kind)).length,l=S.items.filter(i=>i.kind==='learn').length;
 return y?`<span class="pchip" style="${pc('you')}">${y} need${y>1?'':'s'} you</span>`:`<span class="pchip" style="${pc('learn')}">${l} learning</span>`};
if(SM.unavail||SM.empty)return CSS+'';
if(!SM.secs.length)return CSS+`<details><summary style="cursor:pointer;list-style:none" class="hd"><span class="chip g">${ic('check')}</span><span style="flex:1"><span class="t">What URA learned and checked</span><span class="s" style="display:block">${SM.all.length} items. Nothing needs you.</span></span><span class="xs dim">Show</span></summary>${SM.all.map(qrow).join('')}</details>`;
return CSS+`<style>.sg{display:grid;gap:14px;grid-template-columns:repeat(2,minmax(0,1fr));align-items:start}@media (max-width:700px){.sg{grid-template-columns:minmax(0,1fr)}}.sg details summary::-webkit-details-marker{display:none}</style><div class="sg">`+SM.secs.map((S,si,AS)=>{const act=S.items.filter(i=>i.kind!=='quiet'),qq=S.items.filter(i=>i.kind==='quiet');
 const full=si===AS.length-1&&AS.length%2===1;
 return `<section data-sec="${S.key}" style="${full?'grid-column:1/-1;':''}border-radius:18px;background:linear-gradient(165deg,#272a2d 0%,#1d1f21 100%);border:1px solid rgba(255,255,255,.04);padding:18px"><div class="hd"><div class="chip ${S.cls}">${ic(S.icon)}</div><div style="flex:1;min-width:0"><div class="t">${S.name} <span class="dim" style="font-weight:400">· ${S.items.filter(i=>!SM.DONE.includes(i.kind)).length}</span></div><div class="s">${S.sub}</div></div>${badge(S)}</div><div style="margin-top:8px">${act.map(row).join('')}</div>${qq.length?`<details style="margin-top:10px;padding:9px 12px;border-radius:12px;background:rgba(22,24,26,.6)"><summary style="list-style:none;display:flex;gap:8px;font-size:13px;cursor:pointer"><span class="green">${ic('check',15)}</span><span style="flex:1" class="dim">No training needed · ${qq.length}</span><span class="dim xs">Show</span></summary>${qq.map(qrow).join('')}</details>`:''}</section>`}).join('')+`</div>`;
"""

HIDE = MODEL + r"""return CSS+`<div class="row" style="width:100%"><span style="display:flex;align-items:center;gap:10px"><span style="width:20px;height:20px;border-radius:5px;border:2px solid #5fc4cf"></span><b>Hide setup</b></span><span class="xs dim">${SM.pct}% set up. Show it again from House health.</span></div>`;"""
# The hide control's visibility: the same model, gated at HIDE_AT_PCT.
HIDE_DISPLAY = "[[[ const E=(variables&&variables.E)||{}; " + MODEL + " return SM.pct!=null&&SM.pct>=" + str(HIDE_AT_PCT) + "?'block':'none'; ]]]"


def setup(R):
    """The Setup view, or None when the Show-setup switch is not in the registry (integration older than D5)."""
    sw = R.ura(SWITCH_UID, required=False)
    if not sw:
        return None
    owner = R.owner_id()
    E = {"dt": R.ura(TRAINING_UID, required=False), "sa": R.ura(ARMED_UID, required=False), "st": static_rows(R), "sec": SECTIONS}
    undo = R.ura(UNDO_UID, required=False)
    head_extra = None
    if undo:
        head_extra = owner_only(owner, small_btn("Undo the last garage move", {"action": "perform-action", "perform_action": "button.press", "target": {"entity_id": undo},
                                                              "confirmation": {"text": "Undo the last automatic garage move?"}}, h="40px", radius="12px"))
    head = tile("head", r"""return CSS+`<div><div style="font-size:28px;font-weight:300;line-height:1.2">Setup</div><div class="s" style="font-size:14px;margin-top:4px">Get the house numbers right, then get out of the way.</div></div>`;""",
                css=[{"background": "none"}, {"border": "none"}, {"padding": "2px 4px"}, {"cursor": "default"}, {"height": "auto"}],
                extra={"u": (head_extra, [{"position": "absolute"}, {"right": "4px"}, {"top": "6px"}])} if head_extra else None)
    hero = tile("hero", HERO, E=E, tap={"action": "navigate", "navigation_path": CONFIG_PATH}, css=[{"height": "auto"}])
    hide = tile("hide", HIDE, E=E, tap={"action": "perform-action", "perform_action": "switch.turn_off", "target": {"entity_id": sw},
                                         "confirmation": {"text": "Hide the Setup page? Show it again from House health."}},
                css=[{"height": "auto"}, {"padding": "12px 18px"}, {"display": HIDE_DISPLAY}], vis=[{"condition": "user", "users": [owner]}])
    lst = tile("secs", LIST, E=E, css=[{"background": "none"}, {"border": "none"}, {"padding": "0"}, {"height": "auto"}, {"cursor": "default"}])
    return view("setup", "Setup", ["head", "hero", "hide", "secs"], "minmax(0, 1fr)", "auto auto auto auto", [head, hero, hide, lst], owner, scroll=True)


def owner_only(owner, card):
    return {"type": "conditional", "conditions": [{"condition": "user", "users": [owner]}], "card": card}


def health_show(R, sw_row):
    """House health: a 'Show setup page' row while the switch is off (None when the switch is not in the registry)."""
    sw = R.ura(SWITCH_UID, required=False)
    if not sw:
        return None
    return {"type": "conditional", "conditions": [{"condition": "state", "entity": sw, "state": "off"}],
            "card": sw_row(sw, "Show setup page", icon="check")}
