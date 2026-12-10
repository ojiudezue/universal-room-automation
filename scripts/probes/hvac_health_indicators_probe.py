#!/usr/bin/env python3
"""HVAC health indicators probe (D0 of PLANNING_hvac_health_indicators_and_anomaly_metrics.md).

READ-ONLY. Opens the HA recorder DB and the URA DB with `mode=ro` URIs and
prints to stdout; it writes nothing. Reproduces the plan's §2.1-§2.3
measurements (run lengths by mode, short-run daily counts, static pressure /
blower / airflow / filter ranges per stage, telemetry-offline episodes,
call-vs-unit-off minutes, cannot-hold-setpoint hours) and §2.2 fire counts.

Run on the HA host:
    ssh ha "python3 -" < scripts/probes/hvac_health_indicators_probe.py
Optional: pass section names to run a subset, e.g. `- section_runs_and_signals`.

Entity ids below are this install's ha_carrier systems (zone_1 Office B,
zone_2 upstairs, zone_3 backhallway), written by hand for a one-shot
measurement; URA runtime code resolves them through the registry instead.
The JSON replay fixture named in the plan (D0, for D4) is NOT generated here.
"""


def section_runs_and_signals():
    """§2.1 run lengths by mode + §2.3 static pressure / blower / airflow / filter / online / update gaps."""
    # READ-ONLY probe (mode=ro). HVAC health indicators baseline + run lengths by mode.
    import sqlite3, json, statistics as S, collections, datetime
    c=sqlite3.connect('file:/config/home-assistant_v2.db?mode=ro',uri=True); cur=c.cursor()
    def series(eid, attr=None):
        q="""select s.last_updated_ts, s.state, a.shared_attrs from states s join states_meta m on s.metadata_id=m.metadata_id left join state_attributes a on s.attributes_id=a.attributes_id where m.entity_id=? order by s.last_updated_ts"""
        out=[]
        for ts,st,at in cur.execute(q,(eid,)).fetchall():
            if attr:
                try: v=json.loads(at or '{}').get(attr)
                except: v=None
                out.append((ts,v,st))
            else: out.append((ts,st))
        return out
    def at(ser,t):
        v=None
        for ts,st in ser:
            if ts<=t: v=st
            else: break
        return v
    def pct(xs,p):
        xs=sorted(xs); 
        if not xs: return None
        k=(len(xs)-1)*p/100; f=int(k); return round(xs[f]+(xs[min(f+1,len(xs)-1)]-xs[f])*(k-f),4)
    print("window start", datetime.datetime.utcfromtimestamp(cur.execute("select min(last_updated_ts) from states").fetchone()[0]))
    SYS={'zone_1':('office_b','study_b_thermostat_bryant_wifi_studyb','climate.thermostat_bryant_wifi_studyb_zone_1'),
         'zone_2':('thermostat_bryant_wifi_upstairs','upstairs_hallway_thermostat_bryant_wifi_upstairs','climate.up_hallway_zone_2'),
         'zone_3':('thermostat_bryant_wifi_backhallway','garage_hallway_thermostat_bryant_wifi_backhallway','climate.back_hallway_zone_3')}
    for z,(p,bp,clim) in SYS.items():
        print("=====",z,p)
        odu=series(f'sensor.{p}_odu_status'); idu=series(f'sensor.{p}_idu_status')
        def mode_at(t):
            i=at(idu,t); o=at(odu,t)
            if i in ('low','high'): return 'heat_'+i
            if o and o.startswith('Stage'): return 'cool_'+o.split()[1]
            if i=='off' and o=='off': return 'off'
            return 'unk'
        for name in [f'sensor.{p}_airflow',f'sensor.{p}_static_pressure',f'sensor.{bp}_blower_speed']:
            ser=series(name); b=collections.defaultdict(list)
            gaps=[ser[i+1][0]-ser[i][0] for i in range(len(ser)-1)]
            for ts,st in ser:
                try: v=float(st)
                except: continue
                b[mode_at(ts)].append(v)
            print(name, "n",len(ser),"gap p50/p95 min",pct([g/60 for g in gaps],50),pct([g/60 for g in gaps],95))
            for k in sorted(b): print("   ",k,"n",len(b[k]),"min",min(b[k]),"p5",pct(b[k],5),"p50",pct(b[k],50),"p95",pct(b[k],95),"max",max(b[k]))
        for name in [f'sensor.{p}_filter_remaining',f'binary_sensor.{p}_online',f'select.{p}_heat_source']:
            ser=series(name); print(name, collections.Counter(s for _,s in ser).most_common(8))
        # online off episodes / unavailable
        # run lengths by mode from climate hvac_action
        cs=series(clim,'hvac_action'); runs=collections.defaultdict(list); on=None; act=None
        for ts,v,st in cs:
            if st in('unavailable','unknown'): on=None; act=None; continue
            if v in('heating','cooling'):
                if on is None or v!=act: on=ts; act=v
            else:
                if on is not None: runs[act].append((ts-on)/60)
                on=None; act=None
        for k,r in runs.items():
            print(" runs",k,"n",len(r),"p10",pct(r,10),"p50",pct(r,50),"p90",pct(r,90),"<5m",sum(x<5 for x in r),"<10m",sum(x<10 for x in r),"<7m",sum(x<7 for x in r),"<8m",sum(x<8 for x in r))
        # idu-derived heating runs (off->low/high->off)
        hr=[];on=None
        for ts,st in idu:
            if st in('low','high'):
                if on is None: on=ts
            elif st=='off' and on is not None: hr.append((ts-on)/60); on=None
            elif st not in('low','high','off'): on=None
        print(" idu heat runs n",len(hr),"p10",pct(hr,10),"p50",pct(hr,50),"p90",pct(hr,90),"<5",sum(x<5 for x in hr),"<8",sum(x<8 for x in hr))
        # updated_all_data_at / websocket staleness: count values
        for name in [f'sensor.{p}_updated_websocket_at',f'sensor.{p}_updated_all_data_at']:
            ser=series(name); 
            gaps=[ser[i+1][0]-ser[i][0] for i in range(len(ser)-1)]
            print(name,"n",len(ser),"change gap p50/p95/max min",pct([g/60 for g in gaps],50),pct([g/60 for g in gaps],95),round(max(gaps)/60,1) if gaps else None)


def section_online_and_daily_counts():
    """§2.3 telemetry-offline episodes + §2.1 daily heating/cooling short-run counts at 300/420/600 s."""
    import sqlite3, datetime, collections
    c=sqlite3.connect('file:/config/home-assistant_v2.db?mode=ro',uri=True); cur=c.cursor()
    q="""select s.last_updated_ts, s.state from states s join states_meta m on s.metadata_id=m.metadata_id where m.entity_id=? order by s.last_updated_ts"""
    for p in ['office_b','thermostat_bryant_wifi_upstairs','thermostat_bryant_wifi_backhallway']:
        r=cur.execute(q,(f'binary_sensor.{p}_online',)).fetchall()
        eps=[]
        for i,(ts,st) in enumerate(r):
            if st!='on':
                end=r[i+1][0] if i+1<len(r) else None
                eps.append((datetime.datetime.fromtimestamp(ts).strftime('%m-%d %H:%M'),st,round((end-ts)/60,1) if end else 'open'))
        print(p,eps)
    # daily heating short-run counts by threshold, zones
    clims={'zone_1':'climate.thermostat_bryant_wifi_studyb_zone_1','zone_2':'climate.up_hallway_zone_2','zone_3':'climate.back_hallway_zone_3'}
    import json
    for z,e in clims.items():
        rows=cur.execute("""select s.last_updated_ts, s.state, a.shared_attrs from states s join states_meta m on s.metadata_id=m.metadata_id left join state_attributes a on s.attributes_id=a.attributes_id where m.entity_id=? order by s.last_updated_ts""",(e,)).fetchall()
        on=None;act=None;d=collections.defaultdict(lambda: collections.Counter())
        for ts,st,at in rows:
            try: v=json.loads(at or '{}').get('hvac_action')
            except: v=None
            if st in('unavailable','unknown'): on=None;continue
            if v in('heating','cooling'):
                if on is None or v!=act: on=ts;act=v
            else:
                if on is not None:
                    dur=ts-on; day=datetime.datetime.fromtimestamp(ts).strftime('%m-%d')
                    for th in (300,420,600):
                        if dur<th: d[day][f'{act[0]}<{th}']+=1
                on=None
        print(z,{k:dict(v) for k,v in sorted(d.items())})


def section_call_vs_unit_off():
    """§2.3 heat call while furnace IDU off / cool call while ODU off (minutes)."""
    import sqlite3,json
    c=sqlite3.connect('file:/config/home-assistant_v2.db?mode=ro',uri=True); cur=c.cursor()
    def ser(e,attr=None):
        out=[]
        for ts,st,at in cur.execute("""select s.last_updated_ts, s.state, a.shared_attrs from states s join states_meta m on s.metadata_id=m.metadata_id left join state_attributes a on s.attributes_id=a.attributes_id where m.entity_id=? order by s.last_updated_ts""",(e,)):
            out.append((ts, (json.loads(at or '{}').get(attr) if attr else st), st))
        return out
    pairs={'zone_1':('climate.thermostat_bryant_wifi_studyb_zone_1','office_b'),'zone_2':('climate.up_hallway_zone_2','thermostat_bryant_wifi_upstairs'),'zone_3':('climate.back_hallway_zone_3','thermostat_bryant_wifi_backhallway')}
    import bisect
    for z,(cl,p) in pairs.items():
        a=ser(cl,'hvac_action'); i=ser(f'sensor.{p}_idu_status'); o=ser(f'sensor.{p}_odu_status')
        allts=sorted(set([x[0] for x in a+i+o]))
        def val(s,t):
            k=bisect.bisect_right([x[0] for x in s],t)-1
            return s[k][1] if k>=0 else None
        hc_idu_off=0; cc_odu_off=0; idu_run_noheat=0; maxep=0; ep=0
        for k in range(len(allts)-1):
            t=allts[k]; dt=allts[k+1]-t
            act=val(a,t); iv=val(i,t); ov=val(o,t)
            if act=='heating' and iv=='off': hc_idu_off+=dt; ep+=dt; maxep=max(maxep,ep)
            else: ep=0
            if act=='cooling' and ov=='off': cc_odu_off+=dt
        print(z,'heat-call & IDU off min',round(hc_idu_off/60,1),'longest',round(maxep/60,1),'cool-call & ODU off min',round(cc_odu_off/60,1))


def section_anomaly_log():
    """§2.2 URA DB: hvac anomaly_log rows by metric + metric_baselines."""
    import sqlite3
    c=sqlite3.connect('file:/config/universal_room_automation/data/universal_room_automation.db?mode=ro',uri=True)
    cols=[r[1] for r in c.execute("pragma table_info(anomaly_log)")]
    print(cols)
    for r in c.execute("select metric_name, scope, severity, count(*), min(timestamp), max(timestamp) from anomaly_log where coordinator_id='hvac' and timestamp>=date('now','-120 day') group by metric_name,scope,severity"): print(r)
    for r in c.execute("select metric_name, scope, sample_count, mean, variance, last_updated from metric_baselines where coordinator_id='hvac'"): print(r)


def section_short_cycle_rows():
    """§2.2 URA DB: every hvac.short_cycle_rate anomaly_log row."""
    import sqlite3
    c=sqlite3.connect('file:/config/universal_room_automation/data/universal_room_automation.db?mode=ro',uri=True)
    for r in c.execute("select timestamp, severity, observed_value, round(z_score,1), substr(context_json,1,60) from anomaly_log where coordinator_id='hvac' and metric_name='hvac.short_cycle_rate' order by timestamp"): print(r)


def section_cannot_hold_setpoint():
    """§2.3 daily hours outside [low-M, high+M] at M = 1/2/3 °F."""
    import sqlite3,json,datetime,collections
    c=sqlite3.connect('file:/config/home-assistant_v2.db?mode=ro',uri=True); cur=c.cursor()
    for z,e in {'zone_1':'climate.thermostat_bryant_wifi_studyb_zone_1','zone_2':'climate.up_hallway_zone_2','zone_3':'climate.back_hallway_zone_3'}.items():
        rows=cur.execute("""select s.last_updated_ts, s.state, a.shared_attrs from states s join states_meta m on s.metadata_id=m.metadata_id left join state_attributes a on s.attributes_id=a.attributes_id where m.entity_id=? order by s.last_updated_ts""",(e,)).fetchall()
        out={1.0:collections.Counter(),2.0:collections.Counter(),3.0:collections.Counter()}
        for k in range(len(rows)-1):
            ts,st,at=rows[k]; dt=min(rows[k+1][0]-ts,900)
            if st not in('heat_cool','heat','cool'): continue
            a=json.loads(at or '{}'); T=a.get('current_temperature'); lo=a.get('target_temp_low'); hi=a.get('target_temp_high'); p=a.get('preset_mode')
            if T is None or lo is None or hi is None or p in('away','vacation'): continue
            day=datetime.datetime.fromtimestamp(ts).strftime('%m-%d')
            for M in out:
                if T<lo-M or T>hi+M: out[M][day]+=dt/3600
        for M,v in out.items(): print(z,'M',M,{d:round(h,2) for d,h in sorted(v.items())})


def section_odu_idu_attribute_keys():
    """§1.4 attribute keys on *_odu_status / *_idu_status (ha_carrier 3.3.2: none)."""
    import sqlite3, json, collections
    c=sqlite3.connect('file:/config/home-assistant_v2.db?mode=ro',uri=True)
    cur=c.cursor()
    for sysn in ['office_b','thermostat_bryant_wifi_upstairs','thermostat_bryant_wifi_backhallway']:
      for kind in ['odu_status','idu_status']:
        eid=f'sensor.{sysn}_{kind}'
        rows=cur.execute("""select s.state, a.shared_attrs from states s join states_meta m on s.metadata_id=m.metadata_id left join state_attributes a on s.attributes_id=a.attributes_id where m.entity_id=?""",(eid,)).fetchall()
        st=collections.Counter(r[0] for r in rows)
        keys=collections.Counter()
        for r in rows:
            try: keys.update(k for k in json.loads(r[1] or '{}') if k!='friendly_name')
            except: pass
        print(eid, dict(st), dict(keys))



# ---------------------------------------------------------------------------
# §2.4 / §2.4b / §2.5 (summer long-term statistics) and the D0 fixture
# ---------------------------------------------------------------------------
# Hand-written for this install: zone -> (Carrier system entity prefix, SPAN
# AC load sensor). URA runtime code resolves both through the registry and
# the zone config instead.
_SUMMER = {
    'zone_1': ('office_b', 'sensor.span_panel_ac1_power'),
    'zone_2': ('thermostat_bryant_wifi_upstairs', 'sensor.span_panel_ac_2_power'),
    'zone_3': ('thermostat_bryant_wifi_backhallway', 'sensor.span_panel_ac_3_power'),
}
_SUMMER_START = (2026, 6, 1)
_SUMMER_END = (2026, 9, 15)
_TZ = 'America/Chicago'


def _summer_hours():
    """{zone: {"kw": {hour_start_ts: kW mean}, "of": {hour_start_ts: °F}, "tf": {...}}}.

    Long-term statistics (`statistics`, hourly). The SPAN sensor's unit is
    read from `statistics_meta` and converted to kW here (W -> /1000).
    """
    import sqlite3, datetime
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(_TZ)
    c = sqlite3.connect('file:/config/home-assistant_v2.db?mode=ro', uri=True)
    s0 = datetime.datetime(*_SUMMER_START, tzinfo=tz).timestamp()
    s1 = datetime.datetime(*_SUMMER_END, tzinfo=tz).timestamp()
    out = {}
    for z, (p, ac) in _SUMMER.items():
        res = {}
        for key, sid in (('kw', ac), ('of', f'sensor.{p}_outdoor_temperature'),
                         ('tf', None)):
            if sid is None:
                continue
            meta = c.execute("select id, unit_of_measurement from statistics_meta where statistic_id=?", (sid,)).fetchone()
            if meta is None:
                res[key] = {}
                continue
            scale = 0.001 if (key == 'kw' and meta[1] == 'W') else 1.0
            rows = c.execute("select start_ts, mean from statistics where metadata_id=? and start_ts>=? and start_ts<? and mean is not null order by start_ts", (meta[0], s0, s1)).fetchall()
            res[key] = {int(ts): m * scale for ts, m in rows}
        out[z] = res
    return out


def section_summer_stats():
    """§2.5: daily AC kWh, CDH (base 65 °F), kWh per CDH on days CDH >= 40 (>= 22 h of both series)."""
    import datetime, statistics as S, collections
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(_TZ)
    hours = _summer_hours()
    for z, res in hours.items():
        days = collections.defaultdict(lambda: {'kwh': 0.0, 'cdh': 0.0, 'nk': 0, 'nt': 0})
        for ts, kw in res['kw'].items():
            d = datetime.datetime.fromtimestamp(ts, tz).date()
            days[d]['kwh'] += kw; days[d]['nk'] += 1
        for ts, f in res['of'].items():
            d = datetime.datetime.fromtimestamp(ts, tz).date()
            days[d]['cdh'] += max(0.0, f - 65.0); days[d]['nt'] += 1
        full = [v for v in days.values() if v['nk'] >= 22 and v['nt'] >= 22]
        kwh = [v['kwh'] for v in full]
        per = [v['kwh'] / v['cdh'] for v in full if v['cdh'] >= 40]
        if len(per) > 1:
            m = S.mean(per); sd = S.pstdev(per)
            print(z, 'days', len(full), 'kWh mean/std', round(S.mean(kwh), 1), round(S.pstdev(kwh), 1),
                  'per-CDH n', len(per), 'mean/std/CV', round(m, 4), round(sd, 4), round(sd / m, 2),
                  'abs z>3', sum(abs(x - m) / sd > 3 for x in per), 'abs z>2', sum(abs(x - m) / sd > 2 for x in per))


def section_fixture():
    """D0 acceptance fixture (JSON on stdout). NOT in the default run.

    ssh ha "python3 - section_fixture" < scripts/probes/hvac_health_indicators_probe.py \
        > quality/tests/fixtures/hvac_health_probe_2026_12.json

    Systems and zones are pseudonymised (sys_a/b/c; zone_1/2/3); entity ids,
    serials and device ids are NOT written. `house_id_hashes` holds sha256 of
    each so the INV-PORT test can look for them in runtime code without
    containing them. Times are epoch seconds (UTC).
    """
    import sqlite3, json, hashlib, sys as _sys
    reg = json.load(open('/config/.storage/core.entity_registry'))['data']['entities']
    c = sqlite3.connect('file:/config/home-assistant_v2.db?mode=ro', uri=True)
    cur = c.cursor()
    suffixes = ['online', 'websocket_last_updated', 'odu_status', 'idu_status',
                'static_pressure', 'blower_speed', 'filter_remaining',
                'indoor_unit_lockout', 'outdoor_unit_lockout', 'line_voltage',
                'outdoor_temperature']
    zone_of = {'climate.thermostat_bryant_wifi_studyb_zone_1': 'zone_1',
               'climate.up_hallway_zone_2': 'zone_2',
               'climate.back_hallway_zone_3': 'zone_3'}
    hashes = set()

    def h(s):
        hashes.add(hashlib.sha256(s.encode()).hexdigest())

    def rows(eid):
        return cur.execute(
            """select s.last_updated_ts, s.last_changed_ts, s.last_reported_ts, s.state, a.shared_attrs
               from states s join states_meta m on s.metadata_id=m.metadata_id
               left join state_attributes a on s.attributes_id=a.attributes_id
               where m.entity_id=? order by s.last_updated_ts""", (eid,)).fetchall()

    def num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return v

    systems = {}; zones = {}
    for i, (clim, zid) in enumerate(sorted(zone_of.items(), key=lambda kv: kv[1])):
        ce = next(e for e in reg if e['entity_id'] == clim)
        serial = ce['unique_id'].split('_')[0]
        sk = 'sys_' + 'abc'[i]
        h(serial); h(ce['device_id']); h(clim); h(ce['unique_id'])
        ser = {}
        for suf in suffixes:
            ent = next((e for e in reg if e['device_id'] == ce['device_id'] and e['unique_id'] == f'{serial}_{suf}'), None)
            if ent is None:
                continue
            h(ent['entity_id'])
            out = []; last_kept = None
            raw = rows(ent['entity_id'])
            for k, (lu, lc, lr, st, _a) in enumerate(raw):
                lc = lc or lu; lr = lr or lu
                if suf == 'websocket_last_updated':
                    # Downsample: keep one row per 60 s, plus both ends of any gap > 60 s.
                    nxt = raw[k + 1][0] if k + 1 < len(raw) else None
                    if not (last_kept is None or lu - last_kept >= 60 or nxt is None or nxt - lu > 60
                            or st in ('unavailable', 'unknown')):
                        continue
                    last_kept = lu
                    try:
                        import datetime as _d
                        st = _d.datetime.fromisoformat(st).timestamp()
                    except Exception:
                        pass
                out.append([round(lc, 3), round(lu, 3), round(lr, 3), num(st)])
            ser[suf] = out
        systems[sk] = {'zone_ids': [zid], 'series': ser}
        cl = []; prev = None
        for lu, lc, lr, st, at in rows(clim):
            a = json.loads(at or '{}')
            rec = [st, a.get('hvac_action'), a.get('current_temperature'), a.get('target_temp_low'),
                   a.get('target_temp_high'), a.get('temperature'), a.get('preset_mode')]
            if rec == prev:
                continue
            prev = rec
            cl.append([round(lc or lu, 3), round(lu, 3), round(lr or lu, 3)] + rec)
        zones[zid] = {'system': sk, 'climate_fields': ['last_changed', 'last_updated', 'last_reported', 'state',
                      'hvac_action', 'current_temperature', 'target_temp_low', 'target_temp_high',
                      'temperature', 'preset_mode'], 'climate': cl}
    summer = {}
    for z, res in _summer_hours().items():
        summer[z] = {k: sorted([[ts, round(v, 4)] for ts, v in d.items()]) for k, d in res.items()}
    for z, (p, ac) in _SUMMER.items():
        h(ac)
    win = cur.execute("select min(last_updated_ts), max(last_updated_ts) from states").fetchone()
    json.dump({
        'meta': {'built': '2026-12-10', 'tz': _TZ, 'window_start': win[0], 'window_end': win[1],
                 'summer': [list(_SUMMER_START), list(_SUMMER_END)],
                 'units': {'ac_kw': 'kW', 'outdoor': '°F', 'static_pressure': 'psi'},
                 'note': 'HVAC health plan D0 acceptance fixture for this house only; no runtime code reads it.'},
        'house_id_hashes': sorted(hashes),
        'systems': systems, 'zones': zones, 'summer_hourly': summer,
    }, _sys.stdout, separators=(',', ':'))


SECTIONS = [section_runs_and_signals, section_online_and_daily_counts, section_call_vs_unit_off, section_anomaly_log, section_short_cycle_rows, section_cannot_hold_setpoint, section_odu_idu_attribute_keys, section_summer_stats]
EXPLICIT_ONLY = [section_fixture]

if __name__ == "__main__":
    import sys
    wanted = [a for a in sys.argv[1:] if a.startswith("section_")]
    for f in SECTIONS + EXPLICIT_ONLY:
        if wanted and f.__name__ not in wanted:
            continue
        if not wanted and f in EXPLICIT_ONLY:
            continue
        if f not in EXPLICIT_ONLY:
            print("\n########", f.__name__)
        f()
