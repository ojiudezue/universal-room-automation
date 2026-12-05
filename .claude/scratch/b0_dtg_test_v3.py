# B0 v3 (completes operator 2026-12-03 "run the test"): tests the one link v2 did not, the mid-window OFF.
# Arms DTG for today with limit = SOC - 3 and a window that stays open ~40 min. When the limit is reached (or at an
# 18-min cap), waits 2 min so the post-limit hold is visible, then turns the switch OFF while the window is still open
# and measures how long until export stops and the battery serves the house again.
# Fixes from v2: real day-switch ids (_monday...), every write is try/except and verified by state (the integration
# returns 400 on writes that still land), the finally block always forces OFF and verifies the cloud schedule is
# disabled. Waits on its own until 17:03 local, runs only 17:03-17:15 starts.
import json, time, urllib.request, datetime as dt
from zoneinfo import ZoneInfo
TZ = ZoneInfo("America/Chicago")
TOK = open('/run/s6/container_environment/SUPERVISOR_TOKEN').read().strip()
H = {'Authorization': 'Bearer ' + TOK, 'Content-Type': 'application/json'}
SW = "switch.battery_wall_iq_battery_hacs_discharge_to_grid_schedule"
SEL = "select.iq_battery_hacs_battery_schedule_type"
LIM = "number.iq_battery_hacs_battery_schedule_limit"
TS, TE = "time.iq_battery_hacs_battery_schedule_start_time", "time.iq_battery_hacs_battery_schedule_end_time"
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
DAYSW = {d: f"switch.iq_battery_hacs_battery_schedule_{d}" for d in DAYS}
SAVE, REFRESH = "button.iq_battery_hacs_battery_schedule_save", "button.iq_battery_hacs_battery_schedule_refresh"
SCHED = "sensor.iq_battery_hacs_battery_dtg_schedules"
E = "sensor.envoy_482543015950_"
LOG = []
OUT = "/home/okosisi/b0_dtg_test_v3_log.json"

def req(p, data=None):
    r = urllib.request.Request('http://supervisor/core/api' + p, headers=H,
                               data=None if data is None else json.dumps(data).encode())
    return json.load(urllib.request.urlopen(r, timeout=90))
def full(e):
    try: return req('/states/' + e)
    except Exception as x: return {"state": f"err:{x}", "attributes": {}}
def st(e): return full(e)["state"]
def svc(d, s, data):
    try: req(f'/services/{d}/{s}', data); return "ok"
    except Exception as x: return f"err:{x}"
def f(e):
    try: return float(st(e))
    except Exception: return None
def now(): return dt.datetime.now(TZ)
def note(**k):
    k["t"] = now().strftime("%H:%M:%S"); LOG.append(k); print(json.dumps(k, default=str), flush=True)
def snap(tag):
    a = full(SW)["attributes"]
    note(tag=tag, soc=f(E + "battery"), net_kw=f(E + "current_net_power_consumption"),
         batt_dis_kw=f(E + "current_battery_discharge"), pv_kw=f(E + "current_power_production"),
         load_w=f(E + "load_power"), reserve=f(E + "reserve_battery_level"), dtg=st(SW),
         sched_enabled=a.get("schedule_enabled"), limit=st(LIM))
    return LOG[-1]
def dump(): json.dump(LOG, open(OUT, "w"), default=str)
def cloud_disabled():
    svc("button", "press", {"entity_id": REFRESH}); time.sleep(15)
    s = full(SCHED)["attributes"].get("schedules") or []
    return bool(s) and all(x.get("enabled") is False for x in s), s
def force_off(why):
    note(event="force_off", why=why)
    for i in range(5):
        note(event="turn_off_call", result=svc("switch", "turn_off", {"entity_id": SW}))
        time.sleep(20)
        ok, s = cloud_disabled()
        note(event="off_verify", switch=st(SW), cloud_disabled=ok, schedules=s)
        if st(SW) == "off" and ok: return True
    return False

# wait until 17:03
while now() < now().replace(hour=17, minute=3, second=0, microsecond=0):
    time.sleep(20)
if not (now().hour == 17 and now().minute < 15): raise SystemExit(f"outside start window {now()}")
r0 = snap("preflight")
soc, res = r0["soc"], r0["reserve"]
if soc is None or soc < 40: note(abort=f"SOC {soc} < 40"); dump(); raise SystemExit
if res is None or res > soc - 8: note(abort=f"reserve {res} too close to SOC {soc}"); dump(); raise SystemExit
if r0["dtg"] != "off": note(abort="DTG already on"); dump(); raise SystemExit
orig = {"lim": st(LIM), "ts": st(TS), "te": st(TE), "days": {d: st(DAYSW[d]) for d in DAYS}}
note(orig=orig)
if any(v not in ("on", "off") for v in orig["days"].values()):
    note(abort="day switches unreadable"); dump(); raise SystemExit
limit = int(soc) - 3
today = DAYS[now().weekday()]
start = now().replace(second=0, microsecond=0) + dt.timedelta(minutes=1)
end = start + dt.timedelta(minutes=40)
t_on = t_limit = t_off = None
try:
    note(event="arm_writes", sel=svc("select", "select_option", {"entity_id": SEL, "option": "Discharge To Grid Schedule"}),
         lim=svc("number", "set_value", {"entity_id": LIM, "value": limit}),
         days={d: svc("switch", "turn_on" if d == today else "turn_off", {"entity_id": DAYSW[d]}) for d in DAYS},
         ts=svc("time", "set_value", {"entity_id": TS, "time": start.strftime("%H:%M:00")}),
         te=svc("time", "set_value", {"entity_id": TE, "time": end.strftime("%H:%M:00")}),
         save=svc("button", "press", {"entity_id": SAVE}))
    time.sleep(20)
    svc("button", "press", {"entity_id": REFRESH}); time.sleep(15)
    note(event="armed_schedule", schedules=full(SCHED)["attributes"].get("schedules"), limit=limit,
         start=str(start), end=str(end))
    note(event="turn_on_call", result=svc("switch", "turn_on", {"entity_id": SW}))
    t_arm = time.time()
    while time.time() - t_arm < 18 * 60:
        r = snap("run")
        if t_on is None and r["net_kw"] is not None and r["net_kw"] < -1.0: t_on = time.time(); note(event="export_seen")
        if r["soc"] is not None and r["soc"] < 30: force_off("soc<30 guard"); break
        if r["soc"] is not None and r["soc"] <= limit: t_limit = time.time(); note(event="limit_reached"); break
        time.sleep(20)
    hold_end = time.time() + 120
    while time.time() < hold_end:
        snap("hold"); time.sleep(20)
    # the link under test: OFF while the vendor window is still open
    t_off = time.time()
    note(event="mid_window_off_call", result=svc("switch", "turn_off", {"entity_id": SW}),
         window_open_until=str(end))
    resumed = None
    while time.time() - t_off < 12 * 60:
        r = snap("after_off")
        if (resumed is None and r["batt_dis_kw"] is not None and r["batt_dis_kw"] > 0.5
                and r["net_kw"] is not None and abs(r["net_kw"]) < 0.6):
            resumed = round(time.time() - t_off); note(event="self_consumption_resumed", seconds_after_off=resumed)
            for _ in range(6): snap("post_resume"); time.sleep(20)
            break
        time.sleep(20)
    note(event="summary", export_latency_s=None if t_on is None else round(t_on - t_arm),
         limit_reached=t_limit is not None, off_to_resume_s=resumed)
finally:
    force_off("finally")
    try:
        note(event="restore", lim=svc("number", "set_value", {"entity_id": LIM, "value": float(orig["lim"])}),
             days={d: svc("switch", "turn_" + orig["days"][d], {"entity_id": DAYSW[d]}) for d in DAYS},
             ts=svc("time", "set_value", {"entity_id": TS, "time": orig["ts"]}) if ":" in orig["ts"] else None,
             te=svc("time", "set_value", {"entity_id": TE, "time": orig["te"]}) if ":" in orig["te"] else None,
             save=svc("button", "press", {"entity_id": SAVE}))
        time.sleep(20)
    except Exception as x:
        note(event="restore_err", err=str(x))
    ok, s = cloud_disabled()
    if not ok: force_off("post-restore re-check")
    snap("final"); dump()
