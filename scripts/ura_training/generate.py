#!/usr/bin/env python3
"""URA Training dashboard (card TRAINING-DASHBOARD-1): a small, separate Lovelace dashboard in the v9 look.

Shows every decision registered with the Coordinator Manager's calibrator (sensor.ura_decision_training,
attribute `decisions`), rendered client-side so a newly registered decision appears without regenerating:
  * the three fit checks (a score to threshold, a checkable outcome, enough outcomes to graduate in ~1 week),
  * the score against its target (false actions per month, share of real events caught),
  * graduation speed: day N of the 7-day floor, outcomes so far vs the minimum, projected graduation date,
    and what is blocking it, in plain words,
plus a candidates panel of decisions that could register next (from AUDIT_training_candidates.md).

  python3 scripts/ura_training/generate.py --dry-run     # write scripts/ura_training/out/ura_training.json
  python3 scripts/ura_training/generate.py --save        # create/save the ura-training dashboard (Madrone)

Reuses the v9 websocket helper (token from URA_V9_HA_TOKEN or .mcp.json, never committed).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "ura_v9"))
import generate as v9  # noqa: E402

URL_PATH, TITLE = "ura-training", "URA Training"
SENSOR = "sensor.ura_decision_training"

# Plain-language names + the target each decision was registered with. Mirrors the calibrator constants:
# TRAINING_MIN_POSITIVES 30, TRAINING_MIN_DAYS 7, TRAINING_MAX_DAYS 21, TRAINING_MIN_RECALL 0.5 (const.py:4638-4645).
META = {
    "garage_open": {"name": "Open the garage on arrival", "coord": "Security", "target": 1.0,
                    "unit": "false opens", "outcome": "Someone comes in within minutes (or a hand-close reverses it)"},
}
RULES = {"min_pos": 30, "min_days": 7, "max_days": 21, "min_recall": 0.5}

# Candidates panel. Filled from docs/planning/AUDIT_training_candidates.md once the audit lands.
CANDIDATES: list[dict] = [  # ranked by livable impact (operator 12-20); counts Madrone, last 7 days
    {"name": "Perimeter person alerts: stop the flood", "coord": "Security", "per_week": 740,
     "outcome": "a 'Real / False alarm' reply", "fit": "1 week; 740 of 889 phone alerts this week"},
    {"name": "House goes Away while people are home", "coord": "Presence", "per_week": 30,
     "outcome": "Away that ends within 10 min", "fit": "needs a score first; 36 of 61 Away spells < 10 min"},
    {"name": "Lights on at entry: how dark is dark", "coord": "Rooms", "per_week": 1317,
     "outcome": "turned off by hand soon after", "fit": "1 week; 8% switched off within 10 min"},
    {"name": "Garage opens as you arrive", "coord": "Security", "per_week": 21,
     "outcome": "someone comes in", "fit": "training now"},
    {"name": "House warm or cool before you arrive", "coord": "HVAC", "per_week": 8,
     "outcome": "arrival happens / manual change after", "fit": "slow; low volume"},
    {"name": "Name on a door crossing", "coord": "Census", "per_week": 29,
     "outcome": "matches a resident arriving or leaving", "fit": "about 10 days; mostly behind the scenes"},
    {"name": "Lights off when the room empties", "coord": "Rooms", "per_week": 1353,
     "outcome": "turned back on within 2 min", "fit": "already 99% right"},
]

CSS = """const CSS=`<style>.r{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px 10px}.r>*{min-width:0}
.k{color:#8a9299;font-size:13px;overflow-wrap:anywhere}.v{font-size:15px;font-weight:600}.chip{border-radius:10px;padding:2px 10px;font-size:12px;font-weight:600}
.bar{height:8px;border-radius:4px;background:#2a2e32;position:relative;overflow:hidden}.bar>i{position:absolute;left:0;top:0;bottom:0;border-radius:4px}
.ok{color:#5fc4cf}.warn{color:#eac578}.bad{color:#e07a5f}.g{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(140px,100%),1fr));gap:8px;margin-top:10px}
.cell{background:#1d2023;border-radius:10px;padding:8px 10px}</style>`;"""

DECISIONS_JS = CSS + r"""
const M=variables.meta, R=variables.rules;
const ds=(entity&&entity.attributes&&entity.attributes.decisions)||{};
const ids=Object.keys(ds);
if(!ids.length) return CSS+`<div class="k" style="padding:6px">No decision is registered with training on this house yet.</div>`;
const BL={days_below_min:'still inside the first week',positives_below_min:'not enough real events yet',
 local_below_min:'not enough of this house\'s own data yet',recall_below_min:'would miss too many real events',
 subject_recall_below_min:'would miss too many for one person',target_not_met:'false actions above target'};
const ST={training:['Training','#eac578','rgba(234,197,120,.14)'],graduated:['Acting','#5fc4cf','rgba(95,196,207,.16)'],
 offered:['Ready: needs your OK','#5fc4cf','rgba(95,196,207,.16)'],off:['Off','#8a9299','rgba(255,255,255,.06)']};
const pct=x=>x==null?'—':Math.round(x*100)+'%';
const day=d=>d.toLocaleDateString(undefined,{weekday:'short',month:'short',day:'numeric'});
return CSS+ids.map(id=>{const d=ds[id];const m=M[id]||{name:id,coord:'',target:1,unit:'false actions',outcome:'—'};
 const st=ST[d.state]||[d.state,'#aab2b8','rgba(255,255,255,.06)'];
 const pos=d.hits||0, n=(d.hits||0)+(d.falses||0)+(d.misses||0), days=d.days||0;
 const rate=days>0.25?pos/days:null;
 const needPos=Math.max(0,R.min_pos-pos);
 const etaDays=Math.max(R.min_days-days, rate&&rate>0?needPos/rate:Infinity);
 const eta=isFinite(etaDays)?day(new Date(Date.now()+etaDays*864e5)):'—';
 const overWeek=isFinite(etaDays)&&days+etaDays>R.min_days+0.5;
 const fpm=d.false_per_month_ucb95, rec=d.recall_at_threshold;
 const fOk=fpm!=null&&fpm<=m.target, rOk=rec!=null&&rec>=R.min_recall;
 const lab=n>0, unl=(d.unconfirmed||0)+(d.unlabelable||0), labShare=n+unl>0?n/(n+unl):null;
 const vol=rate!=null?rate*7:null;
 const c1=`<div class="cell"><div class="k">Score to act on</div><div class="v ${d.threshold!=null?'ok':'warn'}">${d.threshold!=null?'threshold '+Number(d.threshold).toFixed(2):'learning'}</div><div class="k">confidence ${pct(d.p_meets_target)} it meets target</div></div>`;
 const c2=`<div class="cell"><div class="k">Checkable outcome</div><div class="v ${lab?'ok':'warn'}">${lab?n+' labelled':'none yet'}</div><div class="k">${labShare==null?m.outcome:pct(labShare)+' of episodes got a clear answer'}</div></div>`;
 const c3=`<div class="cell"><div class="k">Enough in a week</div><div class="v ${vol==null?'warn':vol>=R.min_pos?'ok':'bad'}">${vol==null?'measuring':Math.round(vol)+' / week'}</div><div class="k">needs ${R.min_pos} real events</div></div>`;
 const fBar=fpm==null?0:Math.min(100,fpm/(m.target*3)*100), rBar=rec==null?0:Math.min(100,rec*100);
 const prog=Math.min(100,Math.min(days/R.min_days,pos/R.min_pos)*100);
 const blk=(d.blocked_by||[]).map(b=>BL[b]||b).join(' · ');
 return `<div style="background:#16181a;border-radius:14px;padding:14px 16px;margin-bottom:10px">
 <div class="r"><div><div style="font-size:18px;font-weight:600">${m.name}</div><div class="k">${m.coord} · day ${days.toFixed(1)} · ${pos} real events · ${d.falses||0} false · ${d.misses||0} missed</div></div>
 <span class="chip" style="color:${st[1]};background:${st[2]}">${st[0]}</span></div>
 <div class="g">${c1}${c2}${c3}</div>
 <div style="margin-top:12px" class="r"><span class="k">Score vs target</span><span class="k">${m.unit} ≤ ${m.target}/month, catch ≥ ${pct(R.min_recall)}</span></div>
 <div class="r" style="margin-top:6px"><span class="k" style="width:110px">${m.unit}</span><div class="bar" style="flex:1"><i style="width:${fBar}%;background:${fOk?'#5fc4cf':'#e07a5f'}"></i><i style="left:${100/3}%;width:2px;background:#eceff1"></i></div><span class="v ${fOk?'ok':'bad'}" style="width:70px;text-align:right">${fpm==null?'—':fpm.toFixed(1)+'/mo'}</span></div>
 <div class="r" style="margin-top:6px"><span class="k" style="width:110px">caught</span><div class="bar" style="flex:1"><i style="width:${rBar}%;background:${rOk?'#5fc4cf':'#e07a5f'}"></i><i style="left:${R.min_recall*100}%;width:2px;background:#eceff1"></i></div><span class="v ${rOk?'ok':'bad'}" style="width:70px;text-align:right">${pct(rec)}</span></div>
 <div style="margin-top:12px" class="r"><span class="k">Graduation</span><span class="v ${overWeek?'warn':'ok'}">${d.state==='graduated'?'graduated':'projected '+eta}${overWeek&&d.state!=='graduated'?' · over a week':''}</span></div>
 <div class="bar" style="margin-top:6px"><i style="width:${prog}%;background:#eac578"></i></div>
 ${blk?`<div class="k" style="margin-top:8px">Waiting on: ${blk}</div>`:''}
 </div>`;}).join('');
"""

CAND_JS = CSS + r"""
const C=variables.cands;
if(!C.length) return CSS+`<div class="k" style="padding:6px 2px">Candidate decisions for the other coordinators are being audited; they will list here with their weekly event counts.</div>`;
return CSS+C.map(c=>`<div style="background:#16181a;border-radius:12px;padding:10px 14px;margin-bottom:8px" class="r">
<div><div style="font-weight:600">${c.name}</div><div class="k">${c.coord} · outcome: ${c.outcome}</div></div>
<div style="text-align:right"><div class="v ${c.per_week>=30?'ok':'warn'}">${c.per_week} / week</div><div class="k">${c.fit}</div></div></div>`).join('');
"""


def html_card(js_body: str, entity: str | None = None, variables: dict | None = None) -> dict:
    card = {"type": "custom:button-card", "show_name": False, "show_icon": False, "show_state": False,
            "tap_action": {"action": "none"}, "variables": variables or {},
            "custom_fields": {"b": "[[[ " + js_body + " ]]]"},
            "styles": {"card": [{"background": "none"}, {"border": "none"}, {"box-shadow": "none"}, {"padding": "0"},
                                {"color": "#eceff1"}, {"font-family": "'Open Sans',sans-serif"}, {"font-size": "14px"},
                                {"text-align": "left"}, {"cursor": "default"}],
                       "grid": [{"grid-template-areas": '"b"'}], "custom_fields": {"b": [{"width": "100%"}]}}}
    if entity:
        card["entity"] = entity
    return card


def heading(title: str, sub: str) -> dict:
    return {"type": "markdown", "content": f"## {title}\n{sub}",
            "card_mod": {"style": "ha-card{background:none;border:none;box-shadow:none;color:#eceff1}"}}


def build() -> dict:
    return {"title": TITLE, "views": [{
        "title": "Training", "path": "training", "icon": "mdi:school-outline", "type": "masonry",
        "max_columns": 1,
        "background": "#0f1113",
        "cards": [
            heading("Training", "Decisions learning this house's own threshold before they act on their own. "
                    "Each one trains for about a week, then starts acting or asks you."),
            html_card(DECISIONS_JS, SENSOR, {"meta": META, "rules": RULES}),
            heading("Candidates", "Decisions in other coordinators that could learn the same way."),
            html_card(CAND_JS, None, {"cands": CANDIDATES}),
        ]}]}


async def save(cfg: dict) -> None:
    r = await v9.ws_run([{"type": "lovelace/dashboards/list"}])
    if URL_PATH not in [d["url_path"] for d in r[0]["result"]]:
        r = await v9.ws_run([{"type": "lovelace/dashboards/create", "url_path": URL_PATH, "title": TITLE,
                              "mode": "storage", "icon": "mdi:school-outline", "show_in_sidebar": True,
                              "require_admin": False}])
        if not r[0].get("success"):
            sys.exit(f"create failed: {r[0]}")
    r = await v9.ws_run([{"type": "lovelace/config/save", "url_path": URL_PATH, "config": cfg}])
    if not r[0].get("success"):
        sys.exit(f"save failed: {r[0]}")
    print(f"saved /{URL_PATH}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--save", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    cfg = build()
    out = HERE / "out"
    out.mkdir(exist_ok=True)
    (out / "ura_training.json").write_text(json.dumps(cfg, indent=1))
    print(f"wrote {out / 'ura_training.json'}")
    if a.save:
        asyncio.run(save(cfg))


if __name__ == "__main__":
    main()
