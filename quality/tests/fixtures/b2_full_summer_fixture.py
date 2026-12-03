"""Generator for quality/tests/fixtures/b2_full_summer.json (EC strategy B2
full-summer replay, REV 6 rubric authority).

Source = HA recorder hourly Envoy long-term statistics, Jun 1 - Sep 30 2026
(statistics 5659 net, 5647 solar, 5661
battery; exported to hourly.csv as metadata_id, start_ts, value). True load =
net + solar + battery (clamped >= 0); solar clamped >= 0. 170 gap hours were
filled from the previous day's same hour. Same derivation as the committed
7-day fixture (ec_strategy_b1_replay_weeks.json). Not run by the suite; kept
so the fixture can be regenerated from a fresh recorder export.
"""
import collections
import csv
import datetime as dt
import json
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Chicago")
S = collections.defaultdict(dict)
for r in csv.reader(open("hourly.csv")):
    if len(r) < 3 or r[2] == "":
        continue
    t = dt.datetime.fromtimestamp(float(r[1]), TZ)
    S[int(r[0])][(t.date(), t.hour)] = float(r[2])

days = []
prev = None
d = dt.date(2026, 6, 1)
missing = 0
while d <= dt.date(2026, 9, 30):
    hrs = []
    for h in range(24):
        k = (d, h)
        if k in S[5659] and k in S[5647] and k in S[5661]:
            v = [round(max(S[5659][k] + S[5647][k] + S[5661][k], 0.0), 3),
                 round(max(S[5647][k], 0.0), 3)]
        else:
            missing += 1
            v = prev[h] if prev else [1.0, 0.0]
        hrs.append(v)
    days.append({"date": d.isoformat(), "hours": hrs})
    prev = hrs
    d += dt.timedelta(days=1)
json.dump({"summer_full": days}, open("b2_full_summer.json", "w"))
print(len(days), "days; filled hours", missing)
