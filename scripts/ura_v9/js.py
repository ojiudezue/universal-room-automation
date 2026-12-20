"""Shared JS prelude + per-tile template bodies for ura-v9 (button-card custom_fields).

Every template body runs inside button-card's template function (args: states, entity, user, hass, variables,
html, helpers) and returns an HTML string. Values come only from `states` (plan I1).
"""

ICON_PATHS = {
    "flame": '<path d="M12 3c1 4 5 5.5 5 10a5 5 0 0 1-10 0c0-2.5 1.5-4 2.5-5 .3 1.5 1 2.5 2 3 0-3 0-5.5.5-8z"/>',
    "snow": '<path d="M12 2v20"/><path d="M4 7l16 10"/><path d="M20 7L4 17"/>',
    "ban": '<circle cx="12" cy="12" r="9"/><path d="M5.6 5.6l12.8 12.8"/>',
    "bell": '<path d="M6 16V11a6 6 0 0 1 12 0v5l2 2H4z"/><path d="M10 21h4"/>',
    "chart": '<path d="M3 3v18h18"/><path d="M7 15l4-5 3 3 5-7"/>',
    "sofa": '<path d="M4 11V8a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v3"/><path d="M2 13a2 2 0 0 1 4 0v2h12v-2a2 2 0 0 1 4 0v5H2z"/><path d="M5 18v2M19 18v2"/>',
    "home": '<path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
    "power": '<path d="M12 3v8"/><path d="M6.3 6.6a8 8 0 1 0 11.4 0"/>',
    "door": '<path d="M5 21V4a1 1 0 0 1 1-1h12a1 1 0 0 1 1 1v17"/><path d="M3 21h18"/><circle cx="15" cy="12" r=".8"/>',
    "thermo": '<path d="M14 14.8V5a2 2 0 0 0-4 0v9.8a4 4 0 1 0 4 0z"/>',
    "bolt": '<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>',
    "shield": '<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/>',
    "users": '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20v-1a5 5 0 0 1 5-5h3a5 5 0 0 1 5 5v1"/><path d="M16 4.6a3.5 3.5 0 0 1 0 6.8"/><path d="M18.5 14.2A5 5 0 0 1 21.5 19v1"/>',
    "heart": '<path d="M12 20s-7-4.4-9-9a5 5 0 0 1 9-3 5 5 0 0 1 9 3c-2 4.6-9 9-9 9z"/>',
    "lock": '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
    "garage": '<path d="M3 21V9l9-6 9 6v12"/><path d="M7 21v-9h10v9"/><path d="M7 15h10"/><path d="M7 18h10"/>',
    "blinds": '<rect x="4" y="3" width="16" height="18" rx="1"/><path d="M4 8h16"/><path d="M4 13h16"/><path d="M12 13v4"/>',
    "bulb": '<path d="M9 18h6"/><path d="M10 21h4"/><path d="M12 3a6 6 0 0 0-4 10.5V16h8v-2.5A6 6 0 0 0 12 3z"/>',
    "fan": '<circle cx="12" cy="12" r="2"/><path d="M12 10c0-4 1-7 4-7s3 4-2 7"/><path d="M14 12c4 0 7 1 7 4s-4 3-7-2"/><path d="M12 14c0 4-1 7-4 7s-3-4 2-7"/><path d="M10 12c-4 0-7-1-7-4s4-3 7 2"/>',
    "moon": '<path d="M20 14A8 8 0 1 1 10 4a6 6 0 0 0 10 10z"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
    "cloud": '<path d="M7 18a4.5 4.5 0 0 1-.4-9A6 6 0 0 1 18 8.5a4.5 4.5 0 0 1-.5 9.5z"/>',
    "car": '<path d="M5 17h14v-5l-2-5H7l-2 5z"/><circle cx="8" cy="17" r="1.8"/><circle cx="16" cy="17" r="1.8"/><path d="M5 12h14"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "user": '<circle cx="12" cy="8" r="4"/><path d="M4 21v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v1"/>',
    "music": '<path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/>',
    "check": '<path d="M5 12l4 4 10-10"/>',
    "pulse": '<path d="M3 12h4l3-7 4 14 3-7h4"/>',
    "eye": '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    "window": '<rect x="4" y="3" width="16" height="18" rx="1"/><path d="M12 3v18M4 12h16"/>',
    "exit": '<path d="M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3"/><path d="M10 17l-5-5 5-5"/><path d="M5 12h11"/>',
    "auto": '<path d="M12 3l2.2 5.3L20 9l-4.4 3.8L17 18.5 12 15.6 7 18.5l1.4-5.7L4 9l5.8-.7z"/>',
    "wifi_off": '<path d="M2 8.8a15 15 0 0 1 4.2-2.7"/><path d="M10.7 5.1A15 15 0 0 1 22 8.8"/><path d="M5 12.5a10 10 0 0 1 5.2-2.4"/><path d="M8.5 16a5 5 0 0 1 7 0"/><circle cx="12" cy="20" r=".8"/><path d="M2 2l20 20"/>',
}
ICONS = "const I=" + __import__("json").dumps(ICON_PATHS) + ";" + r"""
const ic=(n,s=20,c='currentColor',w=1.8)=>`<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="${c}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round" style="display:block">${I[n]||''}</svg>`;
"""

CSS = r"""<style>.pt{display:none}@media (max-width:1200px){.pw{flex-wrap:wrap!important;row-gap:6px}.pt{display:block!important}}@media (max-width:700px){.mg{grid-template-columns:repeat(2,minmax(0,1fr))!important}.wo{display:none!important}.po{display:block!important}.ph{font-size:19px!important}}.po{display:none}
.t{font-size:16.5px;font-weight:600;line-height:1.2}.s{font-size:13.5px;color:#8a9299;margin-top:2px;line-height:1.3}
.hd{display:flex;gap:12px;align-items:center}.chip{width:40px;height:40px;border-radius:12px;background:#16181a;display:flex;align-items:center;justify-content:center;color:#5fc4cf;flex-shrink:0}
.chip.w{color:#eac578}.chip.g{color:#7cc68d}.chip.o{color:#f0a35a}
.big{font-size:40px;font-weight:300;line-height:1}.big sup,.mid sup{font-size:.4em;color:#8a9299;font-weight:400;margin-left:2px;vertical-align:.9em}
.mid{font-size:28px;font-weight:300;line-height:1.05}.u{font-size:15px;color:#8a9299;font-weight:400;margin-left:3px}
.why{font-size:14px;color:#5fc4cf;line-height:1.45}.dim{color:#8a9299}.gold{color:#eac578}.green{color:#7cc68d}.orange{color:#f0a35a}.red{color:#e5645a}.teal{color:#5fc4cf}
.sm{font-size:14px}.xs{font-size:12.5px}.grow{flex-grow:1}.row{display:flex;align-items:center;justify-content:space-between;gap:8px}
.cap{font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:#7c858c;font-weight:600}
.btn{border:0;border-radius:12px;padding:10px 14px;min-height:40px;font-weight:600;font-size:13px;background:#16181a;color:#eceff1;display:inline-flex;gap:8px;align-items:center}.btn.t{background:#1f3033;color:#5fc4cf}.li{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:9px 12px;border-radius:12px;background:#16181a;font-size:14px}
.pchip{display:inline-flex;align-items:center;gap:3px;height:22px;padding:0 7px;border-radius:11px;font-size:11px;font-weight:600;white-space:nowrap}
.ell{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
</style>"""

PRE = ICONS + "const CSS=" + __import__("json").dumps(CSS) + ";" + r"""const EW=(r)=>{if(!r)return '';let m;const pc=x=>Math.round(parseFloat(x));
if((m=r.match(/^Off-peak drain — SOC ([\d.]+)% > (?:target|pre-peak preserve) (\d+)%[^(]*\((?:target )?([^)]*?)\)/)))return `Battery ${pc(m[1])}%, running the house down to ${m[2]}% before the off-peak refill (tomorrow’s sun: ${m[3].split(',').pop().trim()}).`;
if((m=r.match(/^Off-peak hold — SOC ([\d.]+)% <= (?:target|pre-peak preserve) (\d+)%/)))return `Battery ${pc(m[1])}% is at tonight’s floor of ${m[2]}%, so it holds until the refill.`;
if((m=r.match(/^Inclement \(([^)]*)\) — pre-charging \(SOC ([\d.]+)%/)))return `Storm watch (${m[1]}): charging the battery, now ${pc(m[2])}%.`;
if((m=r.match(/^Inclement \(([^)]*)\) — holding charge \(SOC ([\d.]+)%/)))return `Storm watch (${m[1]}): holding the battery at ${pc(m[2])}%.`;
return r.replace(/SOC ([\d.]+)%/g,(a,b)=>`battery ${pc(b)}%`).replace(/ — /g,': ').replace(/_/g,' ');};

const S=(e)=>e?states[e]:undefined;const V=(e)=>{const s=S(e);return s?s.state:null};const A=(e,a)=>{const s=S(e);return s?s.attributes[a]:undefined};
const ok=(x)=>x!==null&&x!==undefined&&x!=='unknown'&&x!=='unavailable'&&x!=='None';
const N=(x,d=0)=>{const n=parseFloat(x);return isNaN(n)?null:n.toFixed(d)};
const TD=(d)=>(typeof d==='string'&&/T\d\d:\d\d(:\d\d(\.\d+)?)?$/.test(d))?new Date(d+'Z'):new Date(d);
const TZ=(hass&&hass.config&&hass.config.time_zone)||undefined;
const HD=(d)=>{const t=d instanceof Date?d:TD(d);if(isNaN(t))return t;const k='__v9F_'+TZ;const F=window[k]||(window[k]=new Intl.DateTimeFormat('en-US',{timeZone:TZ,hourCycle:'h23',year:'numeric',month:'numeric',day:'numeric',hour:'numeric',minute:'numeric',second:'numeric'}));const p={};F.formatToParts(t).forEach(x=>p[x.type]=x.value);return new Date(+p.year,p.month-1,+p.day,(+p.hour)%24,+p.minute,+p.second)};
const T12=(d)=>{if(!d)return '';const t=HD(TD(d));if(isNaN(t))return '';let h=t.getHours(),m=t.getMinutes();const ap=h>=12?'PM':'AM';h=h%12||12;return m?`${h}:${String(m).padStart(2,'0')} ${ap}`:`${h} ${ap}`};
const hd=(i,t,s,c='')=>`<div class="hd"><div class="chip ${c}">${ic(i)}</div><div style="min-width:0"><div class="t">${t}</div><div class="s" style="display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden">${s}</div></div></div>`;
const CH={alert:['#d93a3a','#fff'],warn:['#c8740c','#fff'],n:['rgba(255,255,255,.08)','#cfd5da'],teal:['#1f3033','#5fc4cf'],gold:['rgba(234,197,120,.18)','#eac578']};
const chip=(i,t='',k='n')=>`<span class="pchip" style="background:${CH[k][0]};color:${CH[k][1]}">${ic(i,13)}${t}</span>`;
const cap=(s)=>s?String(s).replace(/_/g,' ').replace(/^./,c=>c.toUpperCase()):'';
const CD=(o,t)=>{const ta=A(o,'timeout_at');let r=NaN;if(ok(ta)){r=(TD(ta)-Date.now())/1000}else if(t&&S(t)){const x=parseInt(V(t));if(x>0)r=x-(Date.now()-new Date(S(t).last_updated))/1000}return r>0?r:null};
const RING=(r,tot,sz=16,c='#eac578')=>{const C=50.27,f=Math.max(0,Math.min(1,r/(tot||r)));return `<svg width="${sz}" height="${sz}" viewBox="0 0 20 20" style="flex-shrink:0"><style>@keyframes v9cd{to{stroke-dashoffset:${C}}}</style><circle cx="10" cy="10" r="8" fill="none" stroke="rgba(255,255,255,.12)" stroke-width="3"/><circle cx="10" cy="10" r="8" fill="none" stroke="${c}" stroke-width="3" stroke-linecap="round" stroke-dasharray="${C}" transform="rotate(-90 10 10)" style="stroke-dashoffset:${(C*(1-f)).toFixed(2)};animation:v9cd ${Math.round(r)}s linear forwards"/></svg>`};
const MM=(r)=>r<60?'<1m':Math.ceil(r/60)+'m';
"""

# ----------------------------------------------------------------- HOME
HOME_HERO = r"""
const now=HD(new Date());let h=now.getHours()%12||12;const mm=String(now.getMinutes()).padStart(2,'0');
const days=['Sunday','Monday','Tuesday','Wednesday','Thursday','Friday','Saturday'],mons=['January','February','March','April','May','June','July','August','September','October','November','December'];
const t=N(A(E.wx,'temperature'));const cond=V(E.wx);const set=T12(A(E.sun,'next_setting'));
const el=parseFloat(A(E.sun,'elevation'));const rising=A(E.sun,'rising');
let mood=el<-6?'night':el<0?(rising?'dawn':'evening'):el<10?(rising?'morning':'golden-hour'):'day';
if(['rainy','pouring','lightning-rainy'].includes(cond))mood='rain';if(['snowy','snowy-rainy'].includes(cond))mood='snow';
const doy=Math.floor((now-new Date(now.getFullYear(),0,0))/864e5);const img=`/local/wallpanel/moods/${mood}/nature_0${(doy%6)+1}.jpg`;
const hs=V(E.hs)||'';const since=T12(A(E.hs,'state_since'));const res=A(E.hs,'residents_home');const cen=A(E.census,'inside_count');
const inuse=A(E.rooms,'rooms')||[];const g=parseInt(V(E.guests)||0);
const PH={home_day:'Home for the day.',home_evening:'Home for the evening.',home_night:'Home for the night.',sleep:'The house is asleep.',waking:'The house is waking up.',away:'Nobody is home.',arriving:'Someone is arriving.',guest:'Guest mode.',vacation:'Vacation mode.'};
let s1=PH[hs]||cap(hs)+'.';
let s2=inuse.length?(inuse.length===1?`${inuse[0]} is the only room in use.`:(inuse.length===2?`${inuse[0]} and ${inuse[1]} are in use.`:`${inuse.length} rooms in use.`)):'No rooms in use.';
let who=(res===0||res==='0')?' The family is out.':(res?` ${res} resident${res==1?'':'s'} home.`:'');
// Synthesis policy: energy, presence, security and health each say something ONLY when it matters.
// Priority 3 = act now (red), 2 = worth knowing now (orange); priority 1 context is elided. Max 3 lines, highest first.
const IT=[];const quiet=['sleep','away','vacation'].includes(hs)||el<-6;const mins=e=>S(e)?(Date.now()-new Date(S(e).last_changed))/60000:0;
// Garage: night (sun below the horizon or house asleep) -> severe after 5 min; away -> warning after 5 min; day -> warning after 15 min.
const night=el<-6||hs==='sleep';E.garages.forEach(([g,n])=>{if(V(g)==='open'){const m=mins(g);const p=night?(m>=5?3:0):(['away','vacation'].includes(hs)?(m>=5?2:0):(m>=15?2:0));if(p)IT.push([p,`${n} has been open ${Math.round(m)} min.`]);}});
[[E.lk1,'Front door'],[E.lk2,'Garage hallway door']].forEach(([l,n])=>{if(V(l)==='unlocked'&&quiet)IT.push([3,`${n} is unlocked.`]);});
const oe=parseInt(V(E.opn))||0;if(oe)IT.push([quiet?3:2,`${oe} door${oe>1?'s or windows':' or window'} open${(A(E.opn,'entries')||[]).length?': '+(A(E.opn,'entries')||[]).slice(0,2).map(x=>{const id=x&&x.entity_id;const s=id&&S(id);return x&&x.name||(s&&s.attributes.friendly_name)||id||String(x)}).join(', '):''}.`]);
const arm=V(E.arm);if(A(E.arm,'active_alert')||['triggered','alarm','pending'].includes(arm))IT.push([3,`Security alert: ${cap(arm)}.`]);
const nm=V(E.nm);const hz=A(E.nm,'active_alert_hazard_type');const sev=A(E.nm,'active_alert_severity');
if(nm&&['alerting','active','repeating'].includes(nm))IT.push([3,`${cap(hz||'alert')} alert${sev?' ('+String(sev).toLowerCase()+')':''}.`]);
else if(nm==='cooldown'&&hz)IT.push([2,`${cap(hz)} alert sent a few minutes ago.`]);
if(g>0)IT.push([2,`${g} guest${g>1?'s':''} on the property.`]);
if(hs==='arriving')IT.push([2,'Someone is arriving.']);
const soc=parseFloat(V(E.soc));
if(E.grid&&V(E.grid)==='off')IT.push([3,`Off grid: running on the battery${isNaN(soc)?'':' at '+Math.round(soc)+'%'}.`]);
const gs=V(E.gen);if(gs&&!['off','standby','ready','unknown','unavailable'].includes(gs))IT.push([3,`Generator ${gs}.`]);
const inc=V(E.inc);if(inc&&!['none','unknown','unavailable'].includes(inc))IT.push([2,`Storm watch: holding the battery${isNaN(soc)?'':' at '+Math.round(soc)+'%'}.`]);
if(V(E.tou)==='peak'&&!isNaN(soc)&&soc<25)IT.push([2,`Peak rates and the battery is down to ${Math.round(soc)}%.`]);
IT.sort((a,b)=>b[0]-a[0]);
const lines=IT.slice(0,3).map(([p,t])=>`<div style="display:flex;gap:10px;align-items:baseline;margin-top:6px"><span style="width:10px;height:10px;border-radius:50%;flex-shrink:0;background:${p>=3?'#e5645a':'#f0a35a'};transform:translateY(-2px)"></span><span style="font-size:20px;line-height:1.3;color:${p>=3?'#ff8a80':'#f5c08a'}">${t}</span></div>`).join('');
return CSS+`<div style="position:absolute;left:0;top:0;right:0;height:62%;background:url('${img}') center/cover no-repeat"></div>
<div style="position:absolute;inset:0;background:linear-gradient(180deg,rgba(18,20,21,.35) 0%,rgba(18,20,21,0) 25%,rgba(18,20,21,0) 40%,rgba(29,31,33,1) 62%,rgba(29,31,33,1) 100%)"></div>
<div style="position:relative;z-index:1;display:flex;flex-direction:column;height:100%;padding:26px;box-sizing:border-box">
 <div style="font-size:60px;font-weight:300;line-height:1">${h}:${mm}</div>
 <div class="s" style="font-size:14px;margin-top:6px;color:#dfe3e6">${days[now.getDay()]} ${now.getDate()} ${mons[now.getMonth()]}${t?` · ${t}° ${cond?cond.replace('partlycloudy','partly cloudy').replace('clear-night','clear'):''}`:''}${set?` · sunset ${set}`:''}</div>
 <div class="pt" style="height:170px"></div><div class="grow"></div>
 <div class="cap" style="color:#eac578">${cap(hs)}${since?` · since ${since}`:''}</div>
 <div class="ph" style="font-size:28px;font-weight:300;line-height:1.3;margin-top:10px">${s1}${who} ${s2}</div>
 <div style="margin-top:8px">${lines||`<div style="font-size:18px;color:#7cc68d;margin-top:4px">Nothing needs you.</div>`}</div>
 <div style="height:126px"></div>
</div>`;
"""

HOME_NEEDS = r"""
const L=[];const nm=V(E.nm);
if(nm&&!['idle','clear','none','ok'].includes(nm))L.push(['#e5645a',`Alert ${nm}`]);
const locks=[E.lk1,E.lk2,E.lk3].filter(l=>!ok(V(l))).length;if(locks)L.push(['#f0a35a',`${locks} lock${locks>1?'s':''} silent`]);
if(E.offline&&parseInt(V(E.offline))>0)L.push(['#f0a35a',`${V(E.offline)} devices offline`]);
const gs=V(E.gen);if(gs&&!['off','standby','ready'].includes(gs))L.push(['#f0a35a',`Generator ${gs}`]);
const an=V(E.anom);if(an&&!['normal','nominal','ok'].includes(an))L.push(['#f0a35a',`HVAC ${an}`]);
if(E.hh&&V(E.hh)==='problem'){const hp=A(E.hh,'problems')||[];L.push(['#e5645a',hp.length?`HVAC: ${String(hp[0]).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'})[c])}`:'HVAC equipment problem'])}
if(!L.length)return CSS+`<div class="cap" style="color:#7cc68d">All clear</div><div class="sm dim" style="margin-top:8px">Nothing needs you</div>`;
return CSS+`<div class="row"><div class="cap" style="color:#f0a35a">Needs you · ${L.length}</div><span class="teal" style="font-weight:600">→</span></div>
<div style="margin-top:2px;line-height:1.2">${L.slice(0,3).map(x=>`<div class="row" style="justify-content:flex-start;gap:8px;padding:1px 0"><span style="width:8px;height:8px;border-radius:50%;background:${x[0]};flex-shrink:0"></span><span class="xs ell" style="font-weight:600">${x[1]}</span></div>`).join('')}${L.length>3?`<div class="xs dim">+${L.length-3} more</div>`:''}</div>`;
"""

HOME_NEXT = r"""
const nb=A(E.bs,'next_decision_boundary')||{};const cw=A(E.bs,'charge_window_opens_at');
const chips=[];
if(cw){const d=new Date(cw);if(d>new Date())chips.push(['clock','#5fc4cf',T12(cw),'Battery charges']);}
const sch=E.tou?A(E.tou,'schedule_today'):null;const now=HD(new Date());const hm=now.getHours()*60+now.getMinutes();
const nx=sch?sch.find(r=>{const [h,m]=r.start.split(':').map(Number);return h*60+m>hm;}):null;
if(nx){const [h,m]=nx.start.split(':').map(Number);const hh=h%12||12;chips.push(['bolt','#5fc4cf',m?`${hh}:${String(m).padStart(2,'0')} ${h>=12?'PM':'AM'}`:`${hh} ${h>=12?'PM':'AM'}`,cap(nx.period)+' starts']);}
else if(nb.event&&nb.at){chips.push(['bolt','#5fc4cf',T12(nb.at),cap(nb.event)]);}
const zs=[E.z1,E.z2,E.z3].map(z=>A(z,'decision_summary')).filter(Boolean);
if(zs.length)chips.push(['thermo','#5fc4cf','Now',zs[0]]);
else{const away=[E.p1,E.p2,E.p3].filter(p=>V(p)==='away').length;if(away)chips.push(['thermo','#5fc4cf','Now',`${away} zone${away>1?'s':''} set back`]);}
return CSS+`<div class="row" style="margin-bottom:6px"><div class="cap">Next up · what URA will do</div></div>
<div style="display:flex;gap:8px">${chips.slice(0,3).map(c=>`<div style="flex:1;min-width:0;padding:8px 12px;border-radius:14px;background:#16181a"><div class="row" style="justify-content:flex-start;gap:6px;color:${c[1]}">${ic(c[0],15)}<span class="xs" style="font-weight:700">${c[2]}</span></div><div class="sm ell" style="font-weight:600;margin-top:3px;line-height:1.25">${c[3]}</div></div>`).join('')}</div>`;
"""

HOME_ENERGY = r"""
const per=V(E.tou)||'';const rate=parseFloat(A(E.tou,'import_rate'));const nxt=A(E.tou,'next_period');const hrs=A(E.tou,'hours_until_transition');
const sch=A(E.tou,'schedule_today');
let bar='';const W=196;
if(Array.isArray(sch)&&sch.length){const now=HD(new Date());const nh=now.getHours()+now.getMinutes()/60;
 bar=`<svg width="100%" viewBox="0 0 ${W} 54" style="display:block;max-height:80px">`+sch.map(p=>{const a=parseFloat(String(p.start).split(':')[0])+parseFloat(String(p.start).split(':')[1]||0)/60,b=parseFloat(String(p.end).split(':')[0]||24)+parseFloat(String(p.end).split(':')[1]||0)/60||24;return `<rect x="${(W*a/24+1).toFixed(1)}" y="10" width="${(W*((b||24)-a)/24-2).toFixed(1)}" height="8" rx="4" fill="${p.period==='off_peak'?'#3a6b52':'#b9853f'}"/>`}).join('')+`<rect x="${(W*nh/24-2).toFixed(1)}" y="2" width="4" height="24" rx="2" fill="#eceff1"/>`+[0,6,12,18,24].map(i=>`<text x="${Math.min(Math.max(W*i/24,8),W-8)}" y="48" fill="#8a9299" font-size="11" text-anchor="middle" font-family="Open Sans">${String(i).padStart(2,'0')}</text>`).join('')+`</svg>`;}
const cost=N(V(E.cost),2),sv=N(V(E.saved),2),soc=N(A(E.bs,'soc'));
return CSS+`${hd('bolt','Energy',`${cap(per)}`)}
<div style="margin-top:8px;display:flex;align-items:flex-end;gap:12px"><div class="big">${isNaN(rate)?'—':(rate*100).toFixed(1)}<sup>¢</sup></div><div class="sm dim" style="padding-bottom:4px">${nxt?`→ ${cap(nxt)} in ${hrs}h`:''}</div></div>
<div style="margin-top:10px">${bar}</div><div class="grow"></div>
<div class="row" style="flex-wrap:wrap;row-gap:0"><span class="sm">Spent <b>$${cost??'—'}</b></span><span class="sm green">saved $${sv??'—'}</span></div><div class="xs dim">Battery ${soc??'—'}%</div>`;
"""

HOME_CLIMATE = r"""
const Z=[[E.z1,E.p1],[E.z2,E.p2],[E.z3,E.p3]];
const rows=Z.map(([z,p])=>{const n=A(p,'zone_name')||'Zone';const t=N(A(z,'current_temperature'));const pr=V(p);return `<div class="row" style="padding:7px 0;border-top:1px solid rgba(255,255,255,.05)"><span class="sm ell">${n.replace('Entertainment + Master Suite','Main + Master').replace('Back Hallway','Back Hall')}</span><span class="sm" style="white-space:nowrap"><b>${t??'—'}°</b> <span class="${pr==='home'?'gold':'dim'}">${cap(pr)}</span></span></div>`}).join('');
const ds=Z.map(([z])=>A(z,'decision_summary')).filter(Boolean)[0];
return CSS+`${hd('thermo','Climate',`${cap(V(E.z1)).replace('Heat cool','Heat-cool')}`)}<div style="margin-top:12px">${rows}</div><div class="grow"></div>${ds?`<div class="why" style="display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden">${ds}</div>`:''}`;
"""

HOME_SECURITY = r"""
const arm=V(E.arm);const n=parseInt(V(E.opn)||0);const ents=(A(E.opn,'entries')||[]).map(x=>{const id=x&&x.entity_id;const s=id&&S(id);return x&&x.name||(s&&s.attributes.friendly_name)||id||String(x)});
const silent=[E.lk1,E.lk2,E.lk3].filter(l=>!ok(V(l))).length;
const ex=[...(E.garages||[]),...(E.covers||[])].filter(([e])=>e&&['open','opening'].includes(V(e))).map(([e,nm])=>nm);
const exs=ex.length>2?`${ex.slice(0,2).join(', ')} +${ex.length-2}`:ex.join(' and ');
return CSS+`${hd('shield','Security',`${cap(arm)}`,(n||ex.length)?'o':'g')}
<div style="margin-top:16px" class="mid">${n?`${n} open`:'Nothing open'}</div>${n?`<div class="sm orange" style="margin-top:4px">${ents.slice(0,2).join(', ')}${ex.length?' · '+exs:''}</div>`:(ex.length?`<div class="sm orange" style="margin-top:4px;font-size:18px">but ${exs}</div>`:'')}
<div class="grow"></div>${silent?`<div class="sm orange">${silent} lock${silent>1?'s':''} not reporting</div>`:'<div class="sm green">All locks reporting</div>'}`;
"""

HOME_PEOPLE = r"""
const inside=A(E.census,'inside_count')||0;const res=A(E.hs,'residents_home')||0;const g=parseInt(V(E.guests)||0);const own=user&&user.id===OWNER;
const P=E.persons.map(p=>({n:(A(p,'friendly_name')||'').split(' ')[0],home:V(p)==='home'}));
const av=(on,gold)=>`<div style="width:28px;height:28px;flex-shrink:0;box-sizing:border-box;border-radius:50%;background:${on?(gold?'#3a3222':'#2a2e31'):'#1f2225'};border:2px solid ${on?(gold?'#eac578':'#5fc4cf'):'transparent'};display:flex;align-items:center;justify-content:center;color:${on?(gold?'#eac578':'#5fc4cf'):'#6b737a'}">${ic('user',16)}</div>`;
const row=[...Array(Math.min(g,3)).fill(0).map(()=>av(true,true)),...P.map(p=>av(p.home,false))].join('');
const out=P.filter(p=>!p.home).length;const guestMode=(V(E.hs)||'').startsWith('guest');
return CSS+`${hd('users','People',`${cap(V(E.hs))} · ${inside} inside`,'w')}<div style="margin-top:14px;display:flex;gap:4px">${row}</div><div class="grow"></div>
<div class="sm">${g?`${g} guest${g>1?'s':''} · `:''}${res} home · ${out} out</div><div class="xs dim" style="margin-top:2px">${!own&&guestMode?'Names hidden on wall panels in Guest mode':(P.filter(p=>p.home).map(p=>p.n).join(', ')||'Everyone is out')}</div>`;
"""

HOME_CARS = r"""
const rng=N(V(E.cx_range));const soc=N(V(E.cx_soc));const fuel=N(V(E.cx_fuel));
const panel=(name,where,val,unit,sub,img)=>`<div style="flex:1;min-width:0;position:relative;overflow:hidden;border-radius:14px;background:#16181a;padding:10px;display:flex;flex-direction:column;gap:2px">
<div class="xs dim">${name} · ${where}</div><div class="mid ${img?'':'dim'}">${val}<span class="u">${unit}</span></div><div class="xs dim" style="position:relative;z-index:1">${sub}</div>
${img?`<img src="${img}" style="position:absolute;right:-22px;bottom:4px;width:110px">`:`<svg style="position:absolute;right:-6px;bottom:6px;opacity:.75" width="110" height="40" viewBox="0 0 230 86"><path d="M20 70 L26 42 Q32 26 58 22 L140 16 Q176 16 192 32 L210 54 L212 70 Z" fill="none" stroke="#5b6166" stroke-width="2.5" stroke-dasharray="6 5"/><circle cx="62" cy="72" r="13" fill="none" stroke="#5b6166" stroke-width="2.5" stroke-dasharray="4 4"/><circle cx="172" cy="72" r="13" fill="none" stroke="#5b6166" stroke-width="2.5" stroke-dasharray="4 4"/></svg>`}</div>`;
return CSS+`${hd('car','Cars','1 of 2 linked')}<div style="display:flex;flex-direction:column;gap:8px;margin-top:12px" class="grow">
${panel('CX-90','Garage A',rng??'—','mi',`${soc??'—'}% · fuel ${fuel??'—'}%`,'/local/ura_vehicles/cx90_1.png')}
<div class="xs dim" style="padding:8px 10px;border-radius:12px;background:#16181a;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;flex-shrink:0">BMW X5 · not linked yet</div></div>`;
"""

HOME_WEATHER = r"""
const t=N(A(E.wx,'temperature'));const f=N(A(E.wx,'apparent_temperature'));const hum=N(A(E.wx,'humidity'));const ws=N(A(E.wx,'wind_speed'));
const ins=N(V(E.inside),1);const inc=V(E.inc);
// Forecasts come from HA's own weather/subscribe_forecast feed for this entity (one subscription per page, shared);
// the tile re-renders on its update timer.
const WX=window.__v9wx=window.__v9wx||{};const key=E.wx;
WX.els=WX.els||new Set();try{if(this&&this.setConfig)WX.els.add(this)}catch(e){}
if(hass&&hass.connection&&!WX[key]){WX[key]={};['hourly','daily'].forEach(ty=>hass.connection.subscribeMessage(m=>{WX[key][ty]=m.forecast||[];WX.els.forEach(el=>{if(el.isConnected){try{el.setConfig(el._config)}catch(e){}}else WX.els.delete(el)})},{type:'weather/subscribe_forecast',forecast_type:ty,entity_id:key}).catch(()=>{}));}
const H=((WX[key]||{}).hourly||[]).filter(x=>new Date(x.datetime)>Date.now()-3600e3).slice(0,5);
const today=HD(new Date()).toDateString();const D=((WX[key]||{}).daily||[]).filter(x=>HD(new Date(x.datetime)).toDateString()!==today).slice(0,2);
const hl=d=>{const h=HD(new Date(d)).getHours();return (h%12||12)+(h<12?'a':'p')};const dn=['Sun','Mon','Tue','Wed','Thu','Fri','Sat'];
const cond=c=>cap(String(c||'').replace('partlycloudy','partly cloudy').replace('clear-night','clear').replace('lightning-rainy','storms').replace(/-/g,' '));
const hrs=H.length?`<div style="display:grid;grid-template-columns:repeat(${H.length},1fr);gap:2px;margin-top:8px;text-align:center">${H.map(x=>`<div><div class="xs dim">${hl(x.datetime)}</div><div class="sm" style="font-weight:600">${Math.round(x.temperature)}°</div>${(x.precipitation_probability||0)>=20?`<div class="xs teal">${Math.round(x.precipitation_probability)}%</div>`:''}</div>`).join('')}</div>`:'';
const days=D.map(x=>{const r=(x.precipitation_probability||0)>=30;return `<div class="row" style="padding:2px 0;border-top:1px solid rgba(255,255,255,.06);flex-wrap:nowrap"><span class="sm" style="width:36px;flex-shrink:0">${dn[HD(new Date(x.datetime)).getDay()]}</span><span class="sm ell ${r?'teal':'dim'}" style="flex:1;min-width:0">${r?`<span style="display:inline-flex;align-items:center;gap:3px">${ic('cloud',14)}${Math.round(x.precipitation_probability)}%</span>`:cond(x.condition)}</span><span class="sm" style="flex-shrink:0;white-space:nowrap"><b>${Math.round(x.temperature)}°</b> <span class="dim">${x.templow!=null?Math.round(x.templow)+'°':''}</span></span></div>`}).join('');
return CSS+`${hd('cloud','Weather',`Feels ${f??'—'}° · ${hum??'—'}%`)}
<div class="row" style="margin-top:4px;align-items:flex-end"><div class="big" style="font-size:36px">${t??'—'}<sup>°</sup></div><div class="xs dim" style="text-align:right;line-height:1.5">Inside ${ins??'—'}°<br>Wind ${ws??'—'} mph</div></div>
${hrs}<div style="margin-top:4px">${days}</div>
<div class="grow"></div>${inc&&inc!=='none'?`<div class="why" style="font-size:12.5px">Storm watch: ${cap(inc)}</div>`:''}`;
"""

HOME_MUSIC = r"""
return CSS+`<div style="position:absolute;inset:0;background:radial-gradient(120px 120px at 30% 40%,#e7a35a,transparent 70%),radial-gradient(140px 140px at 80% 70%,#4fb3b8,transparent 70%),#22303a"></div>`;
"""

# ----------------------------------------------------------------- house-adaptive HOME (views.home_house)
# Houses without Madrone's energy + security + HVAC coordinators get Madrone's Home layout and look: HOME_HERO,
# HOME_NEEDS, HOME_PEOPLE and HOME_WEATHER are reused through checked text edits (views._edit), and the slots whose
# Madrone source is absent get the tiles below, in the same visual language.

# Presence off: the hero's first sentence counts tracked persons at home instead of the house state.
HERO_S1_PERSONS = ("let s1=PH[hs]||cap(hs)+'.';",
                   "const P0=(E.persons||[]).map(p=>V(p)==='home');const ph=P0.filter(Boolean).length;"
                   "let s1=ok(hs)?(PH[hs]||cap(hs)+'.'):(P0.length?(ph?`${ph} of ${P0.length} home.`:'Nobody is home.'):'');")
# Safety coordinator: an active hazard is an act-now line in the hero and a Needs row.
HERO_SAFETY = ("IT.sort((a,b)=>b[0]-a[0]);",
               "if(E.safety){const sf=V(E.safety);if(ok(sf)&&sf!=='normal')IT.push([3,`Safety: ${cap(sf)}.`]);}IT.sort((a,b)=>b[0]-a[0]);")
# The mood photos live in the house's /config/www/wallpanel/moods; until they are copied there the hero shows the
# teal gradient under where the photo would be.
HERO_IMG_FALLBACK = ("background:url('${img}') center/cover no-repeat\"",
                     "background:url('${img}') center/cover no-repeat,linear-gradient(165deg,#1d3a3d 0%,#1d1f21 100%)\"")

NEEDS_LOCKS = "const locks=[E.lk1,E.lk2,E.lk3].filter(l=>!ok(V(l))).length;if(locks)L.push(['#f0a35a',`${locks} lock${locks>1?'s':''} silent`]);"
NEEDS_HOUSE = ("const st=(E.stats||[]).filter(s=>!ok(V(s[0]))).length;if(st)L.push(['#f0a35a',`${st} thermostat${st>1?'s':''} not reporting`]);"
               "if(E.safety){const sf=V(E.safety);if(ok(sf)&&sf!=='normal')L.push(['#e5645a',`Safety ${sf}`]);}")
NEEDS_GEN = "const gs=V(E.gen);if(gs&&!['off','standby','ready'].includes(gs))L.push(['#f0a35a',`Generator ${gs}`]);"
NEEDS_ANOM = "const an=V(E.anom);if(an&&!['normal','nominal','ok'].includes(an))L.push(['#f0a35a',`HVAC ${an}`]);"
NEEDS_HH = HOME_NEEDS[HOME_NEEDS.index("if(E.hh&&"):HOME_NEEDS.index("\nif(!L.length)")]

# Weather entities without a daily forecast (NWS: hourly + twice_daily) fold day/night periods into days.
WX_TWICE_SUB = ("['hourly','daily'].forEach(", "['hourly','twice_daily'].forEach(")
WX_TWICE_DAYS = ("const D=((WX[key]||{}).daily||[]).filter(x=>HD(new Date(x.datetime)).toDateString()!==today).slice(0,2);",
                 "const DM={};((WX[key]||{}).twice_daily||[]).forEach(x=>{const k=HD(new Date(x.datetime)).toDateString();"
                 "const o=DM[k]=DM[k]||{datetime:x.datetime,temperature:null,templow:null,condition:null,precipitation_probability:0};"
                 "if(x.is_daytime===false){o.templow=x.temperature}else{o.temperature=x.temperature;o.condition=x.condition;o.datetime=x.datetime}"
                 "o.precipitation_probability=Math.max(o.precipitation_probability,x.precipitation_probability||0)});"
                 "const D=Object.keys(DM).filter(k=>k!==today&&DM[k].temperature!=null).map(k=>DM[k]).slice(0,2);")
WX_INSIDE = "Inside ${ins??'—'}°<br>"

HOME_NEXT_H = r"""
const chips=[];const sr=A(E.sun,'next_rising'),ss=A(E.sun,'next_setting');
if(sr&&ss){const up=TD(ss)<TD(sr);chips.push(['sun','#eac578',T12(up?ss:sr),up?'Sunset':'Sunrise']);}
const HF=(((window.__v9wx||{})[E.wx]||{}).hourly||[]).filter(x=>{const d=new Date(x.datetime)-Date.now();return d>0&&d<12*3600e3});
const rn=HF.find(x=>(x.precipitation_probability||0)>=40);if(rn)chips.push(['cloud','#5fc4cf',T12(rn.datetime),`Rain ${Math.round(rn.precipitation_probability)}%`]);
const st=E.stats||[];const act=st.map(s=>A(s[0],'hvac_action')).filter(a=>['heating','cooling'].includes(a));
if(st.length)chips.push(['thermo','#5fc4cf','Now',act.length?`${act.length} of ${st.length} ${act[0]}`:'Thermostats idle']);
return CSS+`<div class="row" style="margin-bottom:6px"><div class="cap">Next up</div></div>
<div style="display:flex;gap:8px">${chips.slice(0,3).map(c=>`<div style="flex:1;min-width:0;padding:8px 12px;border-radius:14px;background:#16181a"><div class="row" style="justify-content:flex-start;gap:6px;color:${c[1]}">${ic(c[0],15)}<span class="xs" style="font-weight:700">${c[2]}</span></div><div class="sm ell" style="font-weight:600;margin-top:3px;line-height:1.25">${c[3]}</div></div>`).join('')}</div>`;
"""

HOME_ROOMS = r"""
const rs=A(E.rooms,'rooms')||[];const pz=A(E.rooms,'per_zone_breakdown')||{};const n=ok(V(E.rooms))?parseInt(V(E.rooms)):rs.length;
const rows=(E.zones||[]).map(z=>{const k=pz[z]||0;return `<div class="row" style="padding:7px 0;border-top:1px solid rgba(255,255,255,.05)"><span class="sm ell">${z}</span><span class="sm" style="white-space:nowrap"><b>${k}</b> <span class="${k?'gold':'dim'}">in use</span></span></div>`}).join('');
const cv=E.covers||[];const op=cv.filter(c=>['open','opening'].includes(V(c))).length;
return CSS+`${hd('door','Rooms',`${n} of ${E.total} in use`)}<div style="margin-top:12px">${rows}</div><div class="grow"></div>
${cv.length?(op?`<div class="sm orange">${op} of ${cv.length} blinds open</div>`:`<div class="sm green">All ${cv.length} blinds shut</div>`):''}`;
"""

HOME_CAMS = r"""
const C=E.cams||[];const now=C.filter(c=>c[2]&&V(c[2])==='on').map(c=>c[1]);
const dn=['Sun','Mon','Tue','Wed','Thu','Fri','Sat'];
const when=t=>{const m=Math.round((Date.now()-t)/60000);return m<1?'just now':(m<60?`${m} min ago`:(m<1440?T12(t):`${dn[HD(t).getDay()]} ${T12(t)}`))};
let lp=null;C.forEach(c=>{if(!c[3])return;const s=S(c[3]);if(!s||!ok(s.state)||A(c[3],'event_type')!=='person')return;const t=TD(s.state);if(!isNaN(t)&&(!lp||t>lp[0]))lp=[t,c[1]]});
const bell=(E.bells||[]).map(b=>S(b[0])&&ok(V(b[0]))?[TD(V(b[0])),b[1]]:null).filter(x=>x&&!isNaN(x[0])).sort((a,b)=>b[0]-a[0])[0];
return CSS+`${hd('eye','Cameras',`${C.length} camera${C.length===1?'':'s'}`,now.length?'o':'g')}
<div style="margin-top:16px" class="mid">${now.length?`Person at ${now.slice(0,2).join(', ')}${now.length>2?` +${now.length-2}`:''}`:'No one in view'}</div>
${lp?`<div class="sm dim" style="margin-top:4px">Last person: ${lp[1]} · ${when(lp[0])}</div>`:''}
<div class="grow"></div>${bell?`<div class="sm teal">${bell[1]} rang ${when(bell[0])}</div>`:''}`;
"""

HOME_CAR_P = r"""
const rng=N(V(E.range));const fuel=N(V(E.fuel));const bat=N(V(E.battery));const lk=E.locked?V(E.locked):null;const st=E.state?V(E.state):null;
const sub=[bat!=null?`${bat}%`:'',fuel!=null?`fuel ${fuel}%`:''].filter(Boolean).join(' · ');
const where=lk==='off'?'locked':(lk==='on'?'unlocked':'');
return CSS+`${hd('car','Car',ok(st)?cap(String(st).toLowerCase()):'1 linked',lk==='on'?'o':'')}<div style="display:flex;flex-direction:column;gap:8px;margin-top:12px" class="grow">
<div style="flex:1;min-width:0;position:relative;overflow:hidden;border-radius:14px;background:#16181a;padding:10px;display:flex;flex-direction:column;gap:2px">
<div class="xs ${lk==='on'?'orange':'dim'}">${E.name}${where?' · '+where:''}</div><div class="mid">${rng??'—'}<span class="u">${A(E.range,'unit_of_measurement')||'mi'}</span></div><div class="xs dim" style="position:relative;z-index:1">${sub}</div>
<svg style="position:absolute;right:-6px;bottom:6px;opacity:.75" width="110" height="40" viewBox="0 0 230 86"><path d="M20 70 L26 42 Q32 26 58 22 L140 16 Q176 16 192 32 L210 54 L212 70 Z" fill="none" stroke="#5b6166" stroke-width="2.5"/><circle cx="62" cy="72" r="13" fill="none" stroke="#5b6166" stroke-width="2.5"/><circle cx="172" cy="72" r="13" fill="none" stroke="#5b6166" stroke-width="2.5"/></svg></div></div>`;
"""

HOME_STATS = r"""
const rows=(E.stats||[]).map(([c,n,z])=>{const a=S(c)?S(c).attributes:{};const t=N(a.current_temperature);const act=a.hvac_action||V(c)||'';
 return `<div class="row" style="padding:7px 0;border-top:1px solid rgba(255,255,255,.05)"><span style="min-width:0"><span class="sm ell" style="display:block;font-weight:600">${n}</span><span class="xs dim ell" style="display:block">${z}</span></span><span class="sm" style="white-space:nowrap"><b>${t??'—'}°</b> <span class="${['heating','cooling'].includes(act)?'gold':'dim'}">${cap(act)}</span></span></div>`}).join('');
return CSS+`${hd('thermo','Climate',`${(E.stats||[]).length} thermostats`)}<div style="margin-top:10px">${rows}</div>`;
"""

HOME_PEOPLE_C = r"""
const own=user&&user.id===OWNER;const P=(E.persons||[]).map(p=>({n:(A(p,'friendly_name')||'').split(' ')[0],home:V(p)==='home'}));
const av=on=>`<div style="width:28px;height:28px;flex-shrink:0;box-sizing:border-box;border-radius:50%;background:${on?'#2a2e31':'#1f2225'};border:2px solid ${on?'#5fc4cf':'transparent'};display:flex;align-items:center;justify-content:center;color:${on?'#5fc4cf':'#6b737a'}">${ic('user',16)}</div>`;
const home=P.filter(p=>p.home);
return CSS+`${hd('users','People',`${home.length} of ${P.length} home`,'w')}<div style="margin-top:14px;display:flex;gap:4px">${P.map(p=>av(p.home)).join('')}</div><div class="grow"></div>
<div class="sm">${home.length} home · ${P.length-home.length} out</div><div class="xs dim" style="margin-top:2px">${home.map(p=>p.n).join(', ')||'Everyone is out'}</div>`;
"""

# ----------------------------------------------------------------- Climate: one tile per Zone Manager thermostat
CL_STAT = r"""
const a=S(E.c)?S(E.c).attributes:{};const t=N(a.current_temperature);const hum=N(a.current_humidity);const act=a.hvac_action||'';const mode=V(E.c);
const lo=parseFloat(a.target_temp_low),hi=parseFloat(a.target_temp_high),sp=parseFloat(a.temperature);
const X=(v)=>Math.max(0,Math.min(100,(v-60)/25*100));const tc=parseFloat(t);const col=['heating','cooling'].includes(act)?'#eac578':'#5fc4cf';
return CSS+`<div class="row">${hd('thermo',E.name,`${t??'—'}° · ${hum??'—'}% · ${act||'idle'}`,['heating','cooling'].includes(act)?'w':'')}<span style="font-size:24px;font-weight:300;color:${col}">${ok(mode)?cap(mode).replace('Heat cool','Heat-cool'):'Offline'}</span></div>
<div class="sm dim" style="margin-top:6px">Serves ${E.zones}</div>
${isNaN(lo)||isNaN(hi)?(isNaN(sp)?'':`<div class="mid" style="margin-top:12px">${Math.round(sp)}°<span class="u">set</span></div>`):`<div style="position:relative;height:34px;margin:10px 6px 0"><div style="position:absolute;left:0;right:0;top:13px;height:8px;border-radius:4px;background:#16181a"></div>
<div style="position:absolute;left:${X(lo)}%;width:${X(hi)-X(lo)}%;top:13px;height:8px;border-radius:4px;background:${col}"></div>
<div style="position:absolute;left:calc(${X(lo)}% - 11px);top:6px;width:22px;height:22px;border-radius:50%;background:#fff"></div><div style="position:absolute;left:calc(${X(hi)}% - 11px);top:6px;width:22px;height:22px;border-radius:50%;background:#fff"></div>
${isNaN(tc)?'':`<div style="position:absolute;left:calc(${X(tc)}% - 1px);top:0;width:2px;height:34px;background:#eceff1;opacity:.6"></div>`}</div>
<div class="row sm dim" style="margin:2px 6px 0"><span>heat ${lo}°</span><span>now ${t}°</span><span>cool ${hi}°</span></div>`}
<div class="grow"></div><div class="sm dim" style="margin-top:8px">${a.preset_mode?'Preset '+cap(a.preset_mode):''}${a.fan_mode?' · fan '+a.fan_mode:''}</div>`;
"""

CL_OUTSIDE = r"""
const t=N(V(E.t));const h=N(V(E.h));const wt=N(A(E.wx,'temperature'));
return CSS+`${hd('cloud','Outside',E.wx?cap(String(V(E.wx)||'').replace('partlycloudy','partly cloudy')):'')}<div class="big" style="margin-top:12px">${t??wt??'—'}<sup>°</sup></div><div class="sm dim">${h??N(A(E.wx,'humidity'))??'—'}% humidity</div>`;
"""

# ----------------------------------------------------------------- Car (vehicle integration device, registry roles)
CAR_HERO = r"""
const RK={range:E.range,fuel:E.fuel,fuel_range:E.fuel_range,battery:E.battery,battery_range:E.battery_range,charging:E.charging,odometer:E.odometer,locked:E.locked,state:E.state,location:E.location,service:E.service,updated:E.updated};
const v=k=>RK[k]?V(RK[k]):null;const n=(k,d=0)=>N(v(k),d);const u=k=>A(RK[k],'unit_of_measurement')||'';
const cell=(a,b,c='')=>`<div class="li" style="margin:0;flex-direction:column;align-items:flex-start;gap:2px"><span class="xs dim">${a}</span><span style="font-size:19px;font-weight:600" class="${c}">${b}</span></div>`;
const lk=v('locked');const st=v('state');const loc=v('location');
return CSS+`${hd('car',E.name,ok(st)?cap(String(st).toLowerCase()):'')}<div style="display:flex;align-items:flex-end;gap:14px;margin-top:12px"><div class="big">${n('range')??'—'}<span class="u">${u('range')||'mi'}</span></div><div class="sm dim" style="padding-bottom:6px">total range</div></div>
<div class="mg" style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px;margin-top:12px">
${E.fuel?cell('Fuel',(n('fuel')??'—')+'%'):''}${E.fuel_range?cell('Fuel range',(n('fuel_range')??'—')+' '+u('fuel_range')):''}${E.battery?cell('Battery',(n('battery')??'—')+'%'):''}
${E.battery_range?cell('Battery range',(n('battery_range')??'—')+' '+u('battery_range')):''}${E.charging?cell('Charging',cap(v('charging')||'—')):''}${E.odometer?cell('Odometer',(Number(v('odometer'))||0).toLocaleString()+' '+u('odometer')):''}
${E.locked?cell('Doors',lk==='off'?'Locked':(lk==='on'?'Unlocked':'—'),lk==='on'?'orange':'green'):''}${E.location?cell('Where',loc==='home'?'Home':(ok(loc)?cap(loc.replace('not_home','away')):'—')):''}${E.service?cell('Service in',(n('service')??'—')+' '+u('service')):''}</div>
<div class="grow"></div><div class="xs dim" style="margin-top:8px">${E.updated&&ok(v('updated'))?'Car reported '+T12(v('updated')):''}</div>`;
"""

CAR_CHECKS = r"""
const pr=E.problems.filter(e=>V(e)==='on');const op=E.openings.filter(e=>V(e)==='on');const fn=e=>(A(e,'friendly_name')||e).replace(E.name,'').trim();
const row=(c,t,s)=>`<div class="row" style="padding:6px 0;border-top:1px solid rgba(255,255,255,.05)"><span class="sm">${t}</span><span class="xs ${c}">${s}</span></div>`;
return CSS+`${hd('check','Checks',`${pr.length+op.length?pr.length+op.length+' to look at':'all fine'}`,pr.length?'o':'g')}<div style="margin-top:8px">
${pr.map(e=>row('orange',fn(e),'warning')).join('')}${op.map(e=>row('orange',fn(e),'open')).join('')}
${row(pr.length?'orange':'green','Warnings',pr.length?pr.length+' on':`${E.problems.length} checks clear`)}${row(op.length?'orange':'green','Doors + windows',op.length?op.length+' open':'all shut')}</div>`;
"""
