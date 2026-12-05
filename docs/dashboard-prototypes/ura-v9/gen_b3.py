# ura-v9 final mockup round (2026-12-05 afternoon): all pages + Health, car sheet, music sheet, simplification board.
import os, sys, json
sys.path.insert(0, os.path.dirname(__file__))
import gen_b as G
import gen_b2 as G2
from gen_b import ic, hd, tile, sw, TEAL, GOLD, GREEN, ORANGE, RED
chip = G2.chip
G.I['heart'] = '<path d="M12 20s-7-4.4-9-9a5 5 0 0 1 9-3 5 5 0 0 1 9 3c-2 4.6-9 9-9 9z"/>'
G.I['check'] = '<path d="M5 12l4 4 10-10"/>'
G.NAV[:] = [('Home3.dc.html', 'Home', 'home'), ('Actions3.dc.html', 'Quick actions', 'power'), ('Rooms3.dc.html', 'Rooms', 'door'),
            ('Climate3.dc.html', 'Climate', 'thermo'), ('Energy3.dc.html', 'Energy', 'bolt'), ('Security3.dc.html', 'Security', 'shield'),
            ('People3.dc.html', 'People', 'users'), ('Health3.dc.html', 'House health (owner only)', 'heart')]
REMAP = {'Home.dc.html': 'Home3.dc.html', 'Actions.dc.html': 'Actions3.dc.html', 'Rooms2.dc.html': 'Rooms3.dc.html',
         'Rooms2Sheet.dc.html': 'Rooms3Sheet.dc.html', 'RoomGuest1.dc.html': 'Room3.dc.html', 'Climate2.dc.html': 'Climate3.dc.html',
         'Energy2.dc.html': 'Energy3.dc.html', 'People2.dc.html': 'People3.dc.html', 'Rooms.dc.html': 'Rooms3.dc.html'}
PATCH = {}
BODIES = {}
orig_page = G.page

def page3(fname, title, active, body, main_style='', height=720):
    nf = REMAP.get(fname, fname)
    if nf == 'Energy3.dc.html': height = 2540
    for o, n in PATCH.get(nf, []):
        assert o in body, (nf, o[:80])
        body = body.replace(o, n)
    for a, b in REMAP.items():
        body = body.replace(f'href="{a}"', f'href="{b}"')
    BODIES[nf] = (body, main_style, height)
    orig_page(nf, title.replace('B2 ·', 'Final ·').replace('B ·', 'Final ·'), REMAP.get(active, active), body, main_style, height)
G.page = page3; G2.page = page3

def overlay(base, newname, title, sheet_html):
    body, ms, h = BODIES[base]
    orig_page(newname, title, base, body + '<div style="position:absolute;inset:0;background:rgba(8,9,10,.6);z-index:10"></div>' + sheet_html, 'position:relative', h)

def sheet(label, inner, w=470):
    return (f'<section aria-label="{label}" role="dialog" style="z-index:11;position:absolute;right:16px;top:16px;bottom:16px;width:{w}px;border-radius:22px;background:#1d2022;'
            f'border:1px solid rgba(255,255,255,.07);box-shadow:0 20px 60px rgba(0,0,0,.5);padding:20px;box-sizing:border-box;display:flex;flex-direction:column;gap:12px">{inner}</section>')

# ---------- Home: "Needs you" + Next up; cars checks chip ----------
need = [('red', 'Alert repeating', 'Critical “person outside” since 2:30'), ('orange', '2 locks silent', 'garage hall offline'),
        ('orange', '10 devices offline', 'Kitchen 4 · Living Room 3')]
need_html = ''.join(f'<div class="row" style="justify-content:flex-start;gap:8px;padding:5px 0"><span style="width:8px;height:8px;border-radius:50%;background:{RED if c == "red" else ORANGE};flex-shrink:0"></span><span class="xs" style="font-weight:600;white-space:nowrap">{a}</span><span class="xs dim" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{b}</span></div>' for c, a, b in need)
PATCH['Home3.dc.html'] = [
    ("""<div class="cap">Next up · what URA will do</div><div class="xs dim">Guest mode holds until ended</div>""",
     """<div class="cap">Next up · what URA will do</div><div class="xs dim">tap a chip for why</div>"""),
    ("""'grid-column:2/5;padding:14px', 'Next up')""", "x"),  # placeholder never present in body; removed below
]
PATCH['Home3.dc.html'] = PATCH['Home3.dc.html'][:1]

def home3():
    G.home()
    body, ms, h = BODIES['Home3.dc.html']
    # shrink next-up to cols 3-4 and insert Needs-you at col 2
    nb = body.replace('aria-label="Next up" style="grid-column:2/5;padding:14px"', 'aria-label="Next up" style="grid-column:3/5;padding:14px"', 1)
    # keep 3 chips: drop the 4th ("2 zones set back")
    parts = nb.split('<div style="flex:1;min-width:0;padding:10px 12px;border-radius:14px;background:#16181a">')
    tail = parts[4].split('</div></div>', 1)[1] if len(parts) > 4 else ''
    nb = parts[0] + ''.join('<div style="flex:1;min-width:0;padding:10px 12px;border-radius:14px;background:#16181a">' + p for p in parts[1:4]) + tail
    needs = tile(f'<div class="row"><div class="cap" style="color:{ORANGE}">Needs you · 4</div><a class="xs" href="Health3.dc.html">+1 · Health →</a></div><div style="margin-top:4px">{need_html}</div>',
                 'grid-column:2;grid-row:1;padding:12px 14px;background:linear-gradient(165deg,#33261b,#221d19);border-color:#5a3d22', 'Needs you')
    nb = nb.replace('<section class="tile" aria-label="Next up"', needs + '<section class="tile" aria-label="Next up"', 1)
    nb = nb.replace("21% · fuel 49%</div>", "21% · fuel 49% · <span class=\"green\">all checks OK</span></div>", 1)
    nb = nb.replace('aria-label="Music" style="grid-column:5;grid-row:2/4"', 'aria-label="Music: Jaya’s Dot paused" style="grid-column:5;grid-row:2/4"')
    BODIES['Home3.dc.html'] = (nb, ms, h)
    orig_page('Home3.dc.html', 'Final · Home', 'Home3.dc.html', nb, ms, h)

# ---------- Climate: watch tile with HVAC anomaly ----------
PATCH['Climate3.dc.html'] = [(
    """<div class="mid">2</div><div class="xs dim" style="margin-top:4px">today, both Upstairs · none fought back</div>""",
    """<div class="li" style="margin:0 0 6px"><span class="xs">Manual changes today</span><b>2</b></div>
       <div class="li" style="margin:0 0 6px;background:rgba(200,116,12,.15)"><span class="xs orange">HVAC anomaly · advisory</span><b class="orange">1</b></div>
       <div class="xs dim">4 more suppressed · learning 3 of 4 measures</div>""")]

# ---------- Energy: night-drain targets + history link ----------
PATCH['Energy3.dc.html'] = [(
    """<div class="li" style="margin:0"><span class="xs dim">Pre-peak cap 90% · margin 1.4</span></div></div>""",
    """<div class="li" style="margin:0"><span class="xs dim">Pre-peak cap 90% · margin 1.4</span></div></div>
      <div class="row" style="margin-top:10px;gap:8px">
        <div class="li" style="margin:0;flex:2"><span class="xs">Night drain by tomorrow’s sun</span><span class="xs">excellent <b>10%</b> · good <b>15%</b> · moderate <b>20%</b> · poor <b>30%</b></span></div>
        <div class="li" style="margin:0;flex:1"><span class="xs">EV waits until battery</span><b class="xs">85% · resumes 95%</b></div>
        <a class="btn" href="#" style="flex-shrink:0">Energy history {ic('arrow', 14)}</a></div>""")]

# ---------- People: phone + next-room guess ----------
PATCH['People3.dc.html'] = [
    ("""<div class="xs dim" style="margin-top:10px">Left 6:05 AM (house went to Guest)</div>""",
     """<div class="xs dim" style="margin-top:10px">Left 6:05 AM (house went to Guest)</div><div class="xs green">Phone is with him</div><div class="xs dim">Back home, usually starts in: Receiving Room (low confidence)</div>"""),
    ("""<div class="xs dim" style="margin-top:10px">Away since 6:05 AM</div><div class="xs dim">Last room: Guest Bedroom 2</div>""",
     """<div class="xs dim" style="margin-top:10px">Away since 6:05 AM</div><div class="xs dim">Last room: Guest Bedroom 2</div><div class="xs green">Phone is with her</div><div class="xs dim">Back home, usually starts in: Kitchen (low confidence)</div>"""),
    ("""<div class="xs dim" style="margin-top:10px">Away since 6:05 AM</div><div class="xs dim">Last room: Jaya Bedroom</div>""",
     """<div class="xs dim" style="margin-top:10px">Away since 6:05 AM</div><div class="xs dim">Last room: Jaya Bedroom</div><div class="xs green">Phone is with him</div>"""),
]

# ---------- Security (rebuilt) ----------
def security3():
    hero = tile(f"""<div><div style="font-size:28px;font-weight:300">Security</div><div class="s" style="font-size:14px">Disarmed · Guest mode</div></div>
      <div class="grow"></div>
      <div style="font-size:38px;font-weight:300;line-height:1.15">Nothing open<br>but Patio 5.</div>
      <div class="sm orange" style="margin-top:10px">A “person outside” alert has repeated since 2:30.</div>
      <div class="why" style="margin-top:10px">No one unidentified is outside now. The garage-hall lock is offline; the front door locked itself at 2:37.</div>
      <div class="li" style="margin-top:12px"><span class="xs">Auto garage lockout</span><span class="xs dim">off · Guest mode</span></div>
      <div class="li"><span class="xs">Away lock (bedroom)</span><span class="xs dim">off · residents home</span></div>
      <div role="group" aria-label="Arm" class="pill" style="margin-top:14px;width:fit-content"><button aria-pressed="true">Disarmed</button><button aria-pressed="false">Arm home</button><button aria-pressed="false" aria-label="Arm away, hold to confirm">Arm away</button></div>""",
                'grid-row:1/4;background:linear-gradient(165deg,#1f2c26,#1b1e1d);padding:22px', 'Status')
    def row(icn, a, b, c='dim', t=''):
        return f'<div class="row" style="padding:6px 0;border-top:1px solid rgba(255,255,255,.05)"><span class="row xs" style="gap:8px;justify-content:flex-start"><span class="{c}">{ic(icn, 15)}</span>{a}</span><span class="xs {c}">{b}{(" · " + t) if t else ""}</span></div>'
    openings = tile(f"""{hd('door', 'Openings', 'Doors, covers, windows | 1 open', 'o')}
      <div style="margin-top:8px">
        <div class="cap" style="margin:4px 0">Doors</div>
        {row('lock', 'Front door', 'locked', 'green', '2:37 PM')}{row('lock', 'Master (passage)', 'unlocked', 'orange')}{row('lock', 'Garage hallway', 'offline', 'orange')}
        {row('garage', 'Garage A · Garage B', 'closed', 'green')}{row('door', 'Study B patio · Balcony 2', 'closed', 'green')}
        <div class="cap" style="margin:8px 0 4px">Covers</div>{row('blinds', 'Patio 5', 'open', 'orange', 'since 12:05')}{row('blinds', 'Patio 1–4', 'closed', 'green')}
        <div class="cap" style="margin:8px 0 4px">Windows</div>{row('window', '13 reporting', 'all closed', 'green')}{row('window', '22 via the old alarm panel', 'not reporting · ignored', 'dim')}
      </div>""", 'grid-row:1/4', 'Openings')
    tl = [('14:30', 'Person outside', 'perimeter · alert repeating', 'red'), ('12:31', 'Came in · unidentified', 'Garage A doorbell', 'orange'),
          ('12:28', 'Went out · “Oji”?', 'Garage A camera (phone in Kenya)', 'dim'), ('11:28', 'Came in · “Oji”?', 'Garage A camera', 'dim'), ('10:50', 'Came in · Jaya', 'front door camera', 'teal')]
    timeline = tile(f"""{hd('eye', 'Today at the doors', 'Perimeter + crossings | 6 events')}
      <div style="margin-top:8px">{''.join(f'<div class="row" style="padding:6px 0;border-top:1px solid rgba(255,255,255,.05);justify-content:flex-start;gap:10px"><span class="xs" style="width:38px;font-weight:600">{t}</span><span style="width:8px;height:8px;border-radius:50%;background:{ {"red": RED, "orange": ORANGE, "teal": TEAL}.get(c, "#5b6166")}"></span><span class="xs" style="flex:1">{a}<br><span class="dim">{b}</span></span></div>' for t, a, b, c in tl)}</div>
      <div class="grow"></div><div class="xs dim">Water: dry · Safety: normal · Arrivals expected: none</div>""", 'grid-row:1/3', 'Timeline')
    cams = ['Entry', 'Package', 'Foyer', 'Garage A', 'Garage B', 'Doorbell', 'Front aerial', 'Front PTZ', 'Back yard', 'Rear PTZ', 'G5 bullet', 'Hot tub', 'Pool equip.', 'Utilities', 'Balcony', 'Study B porch']
    camstrip = ''.join(f'<div style="border-radius:10px;overflow:hidden;position:relative;background:linear-gradient(160deg,#4a5562,#1d2226);height:74px"><span class="xs" style="position:absolute;left:6px;bottom:4px">{n}</span></div>' for n in cams[:8])
    cameras = tile(f"""<div class="row">{hd('camera', 'Cameras', '6 doors + 10 outside | stills, tap for live')}<span class="xs dim">+8 more →</span></div>
      <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin-top:10px">{camstrip}</div>
      <div class="xs dim" style="margin-top:6px">Interior cameras: owner account only</div>""", 'grid-column:3/5;grid-row:3', 'Cameras')
    locks = tile(f"""{hd('garage', 'Garage remotes', 'Lockout | remotes work', 'o')}
      <div class="li" style="margin-top:10px"><span class="xs">Garage A remotes</span><span class="xs orange">work</span></div><div class="li"><span class="xs">Garage B remotes</span><span class="xs orange">work</span></div>
      <div class="grow"></div><div style="display:flex;gap:6px"><button class="btn" style="flex:1">Close both</button><button class="btn t" style="flex:1">{ic('lock', 14)} Lock all</button></div>""", 'grid-column:4;grid-row:1/3', 'Garage')
    body = f"""<div style="display:grid;grid-template-columns:330px 1fr 1fr 1fr;grid-template-rows:1fr 1fr 1fr;gap:12px;height:100%">
      {hero}{openings.replace('grid-row:1/4', 'grid-column:2;grid-row:1/4')}{timeline.replace('grid-row:1/3', 'grid-column:3;grid-row:1/3')}{locks}{cameras}</div>"""
    orig_page('Security3.dc.html', 'Final · Security', 'Security3.dc.html', body)

# ---------- Health (owner only) ----------
def health3():
    rows = [('red', 'bell', 'Notifications', 'Critical “person outside” alert repeating since 2:30 · 54 sent today · 100% delivered · 6 channels OK', 'Acknowledge'),
            ('orange', 'auto', 'URA coordinators', '8 of 8 running · HVAC advisory: 1 anomaly (4 suppressed) · 5 decisions today', 'Open'),
            ('orange', 'pulse', 'Home Assistant', 'Health monitor: core, integrations and radio layers warn; drift OK', 'Open'),
            ('orange', 'wifi_off', 'Devices offline', 'Kitchen 4 · Living Room 3 · Master 1 · Game Room 1 · Pantry 1 · garage-hall lock', 'List'),
            ('orange', 'gen', 'Backup power', 'Generac: overload fault, service required (Nomic Tue 2 PM) · AV UPS online 100% · network UPS not reporting', 'Plan'),
            ('orange', 'bolt', 'Energy anomalies', 'Double oven circuit unusual (z 13.4) at 2:46', 'Open'),
            ('green', 'shield', 'Safety', '94 sensors · no hazards', ''),
            ('green', 'panel', 'Wall panels', '7 panels · CPU 34–39% after today’s fix · hottest Kitchen 140 °F', ''),
            ('green', 'chart', 'Database + memory', 'URA write queue 0 (peak 26) · 19.5k writes today', '')]
    col = {'red': RED, 'orange': ORANGE, 'green': GREEN}
    rws = ''.join(f"""<div class="row" style="padding:10px 14px;border-radius:12px;background:#16181a;margin-top:6px;gap:12px">
        <span style="width:10px;height:10px;border-radius:50%;background:{col[c]};flex-shrink:0"></span><span style="color:{col[c]};flex-shrink:0">{ic(i, 18)}</span>
        <span class="sm" style="font-weight:600;width:160px;flex-shrink:0">{a}</span><span class="xs dim" style="flex:1">{b}</span>{f'<button class="btn" style="padding:6px 12px;min-height:34px">{d}</button>' if d else ''}</div>""" for c, i, a, b, d in rows)
    left = tile(f"""<div class="row"><div><div style="font-size:28px;font-weight:300">House health</div><div class="s" style="font-size:14px">1 urgent · 5 to look at · 3 fine</div></div>
      <span class="xs gold">{ic('lock', 14)} Oji’s account only · not on wall panels</span></div><div style="margin-top:8px">{rws}</div>""", 'grid-column:1/3;grid-row:1/3', 'Health')
    ctl = tile(f"""{hd('auto', 'Owner controls', 'URA systems')}
      <div style="margin-top:10px">{''.join(f'<div class="li"><span class="xs">{a}</span>{sw(b)}</div>' for a, b in [('Security system', True), ('Notifications on', True), ('Mute all messaging', False), ('Notification dry run', False)])}</div>
      <div class="grow"></div><a class="btn" href="#">Full console (v8 Health) {ic('arrow', 14)}</a>""", 'grid-column:3;grid-row:1/3', 'Controls')
    body = f"""<div style="display:grid;grid-template-columns:1fr 1fr 300px;grid-template-rows:1fr 1fr;gap:12px;height:100%">{left}{ctl}</div>"""
    orig_page('Health3.dc.html', 'Final · House health (owner)', 'Health3.dc.html', body)

# ---------- Car + Music sheets ----------
def sheets():
    tyres = '<div style="display:grid;grid-template-columns:1fr 1fr;gap:6px">' + ''.join(f'<div class="li" style="margin:0"><span class="xs">{a}</span><b class="xs">{b} psi</b></div>' for a, b in [('Front left', 36), ('Front right', 36), ('Rear left', 35), ('Rear right', 35)]) + '</div>'
    car = sheet('CX-90', f"""<div class="row"><div><div style="font-size:24px;font-weight:300">CX-90</div><div class="sm dim">Garage A · not plugged in · updated 10:54</div></div><button class="rb" style="width:40px;height:40px">✕</button></div>
      <img src="/_blob/d32d17fc6b61e15a48c57a7288c0caab" alt="" style="width:100%;margin:-6px 0">
      <div class="row"><div><div class="mid">180 mi</div><div class="xs dim">battery 21% · fuel 49% · 4 mi electric</div></div><div style="text-align:right"><div class="sm green">{ic('check', 14)} All checks OK</div><div class="xs dim">oil life 40% · 12 V 75%</div></div></div>
      <div class="cap">Tyres</div>{tyres}
      <div class="cap">Doors + warnings</div><div class="xs dim">All 4 doors, trunk and fuel lid closed · locked · 0 of 7 warnings</div>
      <div class="xs orange">Service was due 20 Oct</div>
      <div class="grow"></div><div style="display:flex;gap:8px"><button class="btn" style="flex:1">Refresh</button><button class="btn" style="flex:1">Flash lights</button><button class="btn t" style="flex:1">Warm cabin</button></div>""")
    overlay('Home3.dc.html', 'Home3Car.dc.html', 'Final · Home · car sheet', car)
    rooms = ['Living Room', 'Kitchen', 'Master Bedroom', 'Study A', 'Study B', 'Jaya Bedroom', 'Ziri Bedroom', 'Guest Bedroom 1', 'Guest Bedroom 2', 'Laundry', 'Master Bath', 'Garage B']
    music = sheet('Music', f"""<div class="row"><div><div style="font-size:24px;font-weight:300">Music</div><div class="sm dim">Follows people room to room</div></div><button class="rb" style="width:40px;height:40px">✕</button></div>
      <div style="height:150px;border-radius:16px;background:radial-gradient(140px 140px at 30% 40%,#e7a35a,transparent 70%),radial-gradient(160px 160px at 80% 70%,#4fb3b8,transparent 70%),#22303a;display:flex;align-items:center;justify-content:center">
        <button class="rb" style="border-radius:50%;width:64px;height:64px;background:#fff;color:#121415">▶</button></div>
      <div><div class="sm" style="font-weight:600">“Spell” · paused</div><div class="xs dim">Jaya’s Dot · Living Room speaker on</div></div>
      <div class="cap">Follow me in</div><div style="display:flex;flex-wrap:wrap;gap:6px">{''.join(f'<span class="btn" style="padding:6px 10px;min-height:32px;font-size:12px">{r}</span>' for r in rooms)}</div>
      <div class="grow"></div><div class="xs teal">When a family member moves rooms, URA hands the music to the next speaker.</div>""")
    overlay('Home3.dc.html', 'Home3Music.dc.html', 'Final · Home · music sheet', music)

# ---------- Simplification proposal board ----------
def simplify():
    P = [('Home', 'Weather hourly row → 4 hours; People avatars → counts only', 'Cars tile becomes one line each when both are idle'),
         ('Quick actions', 'Drop the “Right now” row (it repeats the groups below)', 'Patio covers: one open/close pair, singles on long-press'),
         ('Rooms', 'Legend → a “?” button; show 12 rooms, not 16', 'Climate pill shows temp only; humidity on the sheet'),
         ('Climate', 'Show 6 behaviours, “+4 more” for the rest', 'Settings footnote moves to v8'),
         ('Energy', 'Rates tile folds into the posture strip', 'Storm card shrinks to a chip while clear; battery bank + infra rows collapse to “all healthy” unless one is not'),
         ('Security', 'Outside counts fold into the timeline', 'Cameras: 4 stills on the wall, 16 on phone'),
         ('People', 'Door crossings: last 3, not 5', 'Signal tiles collapse to one “how sure” line unless low'),
         ('Health', 'Green rows collapse to one “3 fine” line', 'Owner controls move behind a confirm')]
    rows = ''.join(f'<div style="display:grid;grid-template-columns:160px 1fr 1fr;gap:12px;padding:12px 14px;border-radius:12px;background:#16181a;margin-top:8px"><span class="sm" style="font-weight:600">{a}</span><span class="xs">{b}</span><span class="xs dim">{c}</span></div>' for a, b, c in P)
    body = tile(f"""<div class="row"><div><div style="font-size:28px;font-weight:300">Simplification proposal</div><div class="s" style="font-size:14px">Nothing here is cut yet. Approve, strike or change each line; cut items stay on v8.</div></div><span class="xs gold">Needs your OK</span></div>
      <div style="display:grid;grid-template-columns:160px 1fr 1fr;gap:12px;margin-top:14px;padding:0 14px"><span class="cap">Page</span><span class="cap">Proposed cut</span><span class="cap">Also</span></div>{rows}""", 'height:100%', 'Simplify')
    orig_page('Simplify3.dc.html', 'Final · Simplification proposal', 'Home3.dc.html', body)

if __name__ == '__main__':
    home3(); G.actions(); G2.rooms_page('Rooms2.dc.html'); G2.rooms_page('Rooms2Sheet.dc.html', sheet=True); G.room_guest1()
    G2.climate(); G2.energy(); G2.people(); security3(); health3(); sheets(); simplify()
    cv = json.load(open(os.path.join(G.OUT, 'canvas.json')))
    if 'Home3.dc.html' not in cv['boards']:
        for b in cv['boards'].values(): b['y'] += 3600
        for n in cv['notes'].values(): n['y'] += 3600
    F = [('Home3.dc.html', 'Home', 0, 0, 720), ('Home3Car.dc.html', 'Home · car sheet', 1360, 0, 720), ('Home3Music.dc.html', 'Home · music sheet', 2720, 0, 720),
         ('Actions3.dc.html', 'Quick actions', 0, 860, 720), ('Rooms3.dc.html', 'Rooms (chips)', 1360, 860, 720), ('Rooms3Sheet.dc.html', 'Rooms · quick sheet', 2720, 860, 720),
         ('Room3.dc.html', 'Room page', 0, 1720, 720), ('Climate3.dc.html', 'Climate', 1360, 1720, 720), ('Security3.dc.html', 'Security', 2720, 1720, 720),
         ('People3.dc.html', 'People', 0, 2580, 720), ('Health3.dc.html', 'House health (owner only)', 1360, 2580, 720), ('Simplify3.dc.html', 'Simplification proposal', 2720, 2580, 720),
         ('Energy3.dc.html', 'Energy (scroll)', 4080, 0, 2540)]
    for f, t, x, y, h in F:
        cv['boards'][f] = {'x': x, 'y': y, 'w': 1280, 'h': h, 'title': 'Final · ' + t}
    cv['order'] = [f[0] for f in F] + [o for o in cv['order'] if o not in [f[0] for f in F]]
    cv['notes']['t4'] = {'x': 0, 'y': -300, 'text': 'Final round · all pages + House health, car and music sheets, simplification proposal', 'kind': 'title1', 'maxW': 5400}
    json.dump(cv, open(os.path.join(G.OUT, 'canvas.json'), 'w'))
    print('ok')
