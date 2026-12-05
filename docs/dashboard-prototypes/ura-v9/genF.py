# ura-v9 CLEAN FINAL (operator final feedback 2026-12-05 ~15:20). Every value traces to an existing HA entity.
import os, sys, json
sys.path.insert(0, os.path.dirname(__file__))
import gen_b as G
import gen_b2 as G2
import gen_b3 as G3
from gen_b import ic, hd, tile, sw, TEAL, GOLD, GREEN, ORANGE, RED
chip = G2.chip
OUT = G.OUT
# ---- type scale up (operator: "bump text size up where it can be born") ----
for a, b in [('.s{font-size:12px', '.s{font-size:13.5px'), ('.why{font-size:12.5px', '.why{font-size:14px'), ('.t{font-size:15px', '.t{font-size:16.5px'),
             ('.sm{font-size:12px}.xs{font-size:11px}', '.sm{font-size:14px}.xs{font-size:12.5px}'), ('.cap{font-size:11px', '.cap{font-size:12px'),
             ('.li{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:9px 12px;border-radius:12px;background:#16181a;font-size:13px}',
              '.li{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:9px 12px;border-radius:12px;background:#16181a;font-size:14px}')]:
    assert a in G.CSS, a; G.CSS = G.CSS.replace(a, b)

G.NAV[:] = [('HomeF.dc.html', 'Home', 'home'), ('ActionsF.dc.html', 'Quick actions', 'power'), ('RoomsF.dc.html', 'Rooms', 'door'),
            ('ClimateF.dc.html', 'Climate', 'thermo'), ('EnergyF.dc.html', 'Energy', 'bolt'), ('SecurityF.dc.html', 'Security', 'shield'),
            ('PeopleF.dc.html', 'People', 'users'), ('HealthF.dc.html', 'House health (owner only)', 'heart')]
R3 = {'Home3.dc.html': 'HomeF.dc.html', 'Actions3.dc.html': 'ActionsF.dc.html', 'Rooms3.dc.html': 'RoomsF.dc.html', 'Room3.dc.html': 'RoomF.dc.html',
      'Climate3.dc.html': 'ClimateF.dc.html', 'Energy3.dc.html': 'EnergyF.dc.html', 'Security3.dc.html': 'SecurityF.dc.html', 'People3.dc.html': 'PeopleF.dc.html',
      'Health3.dc.html': 'HealthF.dc.html', 'Rooms3Sheet.dc.html': 'RoomsFSheet.dc.html'}
AUDIT = [  # data audit: only what HA/URA entities say
    ("{hd('car', 'Cars', '2 cars | 1 connected')}", "x"), ('2 cars | 1 connected', '1 of 2 linked'), ('Guest mode | 1 inside', 'Guest · 1 inside'),
    ('1 guest home · 4 residents out', '1 guest · 4 out'), ('Feels 84° | humid 71%', 'Feels 84°'),
    ('21% · fuel 49% · <span class="green">all checks OK</span>', '21% · fuel 49% · <span class="green">OK</span>'),
    ("('orange', '10 devices offline', 'Kitchen 4 · Living Room 3')", "x"),
    ('Kitchen 4 · Living Room 3 · Master 1 · Game Room 1 · Pantry 1 · garage-hall lock', '9 devices: Kitchen, Kitchen Hallway and Garage A sensors, Living Room fan + dimmer, +4 more'),
    ('10 devices offline', '9 devices offline'), ('Kitchen 4 · Living Room 3', 'Kitchen sensor · Living Room fan'),
    ('Generac: overload fault, service required (Nomic Tue 2 PM)', 'Generac: overload fault, service required'),
    ('Stopped · overload fault: service required · Nomic Tue 2 PM', 'Stopped · overload fault: service required'),
    (' · 6 channels OK', ' · all channels OK'), ('7 panels · CPU 34–39% after today’s fix · hottest Kitchen 140 °F', 'CPU 34–39% where measured · hottest Kitchen 140 °F'),
    ('>Plan</button>', '>Open</button>'), ('Online · 5.6 kW · streaming', 'Online · 5.6 kW'),
    ('<span class="xs dim">kWh moved off-peak</span>', '<span class="xs dim">kWh avoided</span>'),
    ('the front door locked itself at 2:37', 'the front door locked at 2:37'),
    ('22 via the old alarm panel', '22 window sensors'), ('not reporting · ignored', 'no signal'),
    ('<span class="xs dim">off · Guest mode</span>', '<span class="xs dim">off</span>'), ('<span class="xs dim">off · residents home</span>', '<span class="xs dim">off</span>'),
    ('URA closes patio covers for solar heat only in summer.', 'Solar cover control is on.'),
    ('URA leaves the lights off: 100 lx is enough and it’s midday. Temperature and humidity sensors are offline, so the room reads “—”.',
     'Lights off at 100 lx. Temperature and humidity sensors are offline.'),
    ('Motion now · 100 lx · next use ~2 PM · 26% of the week', 'No live motion · next use ~2 PM · in use 26% of the week'),
    ('Held by motion (no phone here: the guest isn’t tracked). Bright daylight, so URA leaves the lights off.', 'No tracked phone here · 822 lx, so the lights stay off.'),
    ('In use · motion now · 76°', 'In use · 77°'), ('Not needed: 76° and 57% humidity are in range.', 'URA’s fan check says not needed.'),
    ('Charges after the 9 PM peak ends.', 'Charges off-peak.'),
    ('<span>Bath fan on humidity</span><span class="sw on" role="switch" aria-checked="true"></span>', '<span>Bath fan on humidity</span><span class="sw" role="switch" aria-checked="false"></span>'),
]
orig_page = G3.orig_page
BOD = {}
def pageF(fname, title, active, body, main_style='', height=720):
    nf = G3.REMAP.get(fname, fname); nf = R3.get(nf, nf)
    if nf == 'EnergyF.dc.html': height = 2540
    for o, n in G3.PATCH.get(G3.REMAP.get(fname, fname), []):
        if o in body: body = body.replace(o, n)
    for o, n in AUDIT: body = body.replace(o, n)
    body = body.replace("Energy history {ic('arrow', 14)}", 'Energy history →')
    if nf == 'HomeF.dc.html':
        import re as _re
        body = _re.sub(r'<div class="xs dim" style="margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">.*?</div>', '', body)
        body = _re.sub(r'<span class="xs dim" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis">.*?</span>', '', body)
    for a, b in list(G3.REMAP.items()) + list(R3.items()):
        body = body.replace(f'href="{a}"', f'href="{b}"')
    BOD[nf] = (body, main_style, height)
    act = R3.get(G3.REMAP.get(active, active), G3.REMAP.get(active, active))
    orig_page(nf, 'Final · ' + title.split('·', 1)[-1].strip(), act, body, main_style, height)
G.page = pageF; G2.page = pageF; G3.page3 = pageF

def overlay(base, newname, title, sheet_html):
    body, ms, h = BOD[base]
    orig_page(newname, title, base, body + '<div style="position:absolute;inset:0;background:rgba(8,9,10,.6);z-index:10"></div>' + sheet_html, 'position:relative', h)
sheet = G3.sheet

# ================= HOME =================
def homeF():
    G3.orig_page = lambda nf, t, a, b, ms='', h=720: pageF('Home3.dc.html', t, 'Home3.dc.html', b, ms, h)
    G3.BODIES.clear()
    G.page = lambda f, t, a, b, ms='', h=720: G3.BODIES.__setitem__('Home3.dc.html', (b, ms, h))
    G3.home3()  # builds via BODIES then calls G3.orig_page -> pageF
    G.page = pageF; G3.orig_page = orig_page
    car = G3.sheet('CX-90', f"""<div class="row"><div><div style="font-size:26px;font-weight:300">CX-90</div><div class="sm dim">Garage A · not plugged in · updated 10:54</div></div><button class="rb" style="width:40px;height:40px">✕</button></div>
      <img src="/_blob/d32d17fc6b61e15a48c57a7288c0caab" alt="" style="width:100%;margin:-6px 0">
      <div class="row"><div><div class="mid">180 mi</div><div class="sm dim">battery 21% · fuel 49%</div></div><div style="text-align:right"><div class="sm green">{ic('check', 14)} All checks OK</div><div class="sm dim">oil life 40%</div></div></div>
      <div class="cap">Tyres</div><div style="display:grid;grid-template-columns:1fr 1fr;gap:6px">{''.join(f'<div class="li" style="margin:0"><span>{a}</span><b>{b} psi</b></div>' for a, b in [('Front left', 36), ('Front right', 36), ('Rear left', 35), ('Rear right', 35)])}</div>
      <div class="sm dim">Doors, trunk, fuel lid closed · locked · 0 of 7 warnings</div><div class="sm orange">Service was due 20 Oct</div>
      <div class="grow"></div><div style="display:flex;gap:8px"><button class="btn" style="flex:1">Refresh</button><button class="btn" style="flex:1">Flash lights</button><button class="btn t" style="flex:1">Warm cabin</button></div>""")
    overlay('HomeF.dc.html', 'HomeFCar.dc.html', 'Final · Home · car sheet', car)
    why = G3.sheet('Why: charge to 60% at 2:30', f"""<div class="row"><div><div style="font-size:26px;font-weight:300">Charge to 60% at 2:30 PM</div><div class="sm dim">Battery plan · from the energy coordinator</div></div><button class="rb" style="width:40px;height:40px">✕</button></div>
      <div class="li" style="margin:0"><span>Battery now</span><b>20% · reserve 20%</b></div><div class="li" style="margin:0"><span>Evening need (peak buffer)</span><b>60%</b></div>
      <div class="li" style="margin:0"><span>Charge window opens</span><b>2:30 PM</b></div><div class="li" style="margin:0"><span>Peak</span><b>5–9 PM · 8.6¢</b></div>
      <div class="why" style="font-size:15px">Off-peak power now costs 4.3¢; the battery covers the 5–9 PM peak instead of the grid.</div>
      <div class="grow"></div><a class="btn" href="EnergyF.dc.html">Open Energy {ic('arrow', 14)}</a>""")
    overlay('HomeF.dc.html', 'HomeFWhy.dc.html', 'Final · Home · Next-up “why” sheet', why)

# ================= QUICK ACTIONS (no redundant row) =================
def actionsF():
    G.page = lambda f, t, a, b, ms='', h=720: BOD.__setitem__('_act', (b, ms, h))
    G.actions(); G.page = pageF
    b, ms, h = BOD['_act']
    i = b.index('<div style="display:grid;grid-template-columns:repeat(5,1fr);gap:12px;height:132px">'); j = b.index('<div style="display:grid;grid-template-columns:repeat(4,1fr);gap:12px;flex-grow:1">')
    b = b[:i] + b[j:]
    b = b.replace('grid-row:2', 'grid-row:1')
    b = b.replace('<div class="xs">Front</div><div class="xs dim">No report</div>', '<div class="xs">Front</div><div class="xs green">Locked 2:37</div>')
    b = b.replace('Everything v8 put on its first page, one tap each', 'Garage, patio, doors, lights and blinds · one tap each')
    pageF('Actions.dc.html', 'Quick actions', 'Actions.dc.html', b, ms, h)

# ================= ROOMS (occupancy + sensor agreement + egress + ranges) =================
RM = [  # name, occ, motion, radar, camera, egress, temp, hum, chips, next, offline
 ('Living Room', True, False, None, True, None, None, 66, [('blinds', '3 open')], '', 3),
 ('Kitchen', True, False, False, False, None, None, None, [], 'back ~2 PM', 4),
 ('Guest Bedroom 1', True, False, False, False, False, 77.5, 54, [], '', 0),
 ('Master Bedroom', False, False, None, False, None, 73, 57, [], '~5 PM', 1),
 ('Breakfast Nook', False, False, False, False, None, 74.5, 67, [('blinds', 'open')], '~5 PM', 0),
 ('Dining Room', False, False, None, False, None, 75.6, 60, [], '', 0),
 ('Receiving Room', False, False, False, False, None, 75.4, 55, [], '~5 PM', 0),
 ('Study A', False, False, None, None, None, 78, None, [], '~5 PM', 0),
 ('Study B', False, False, None, False, False, 76, 48, [], '~9 PM', 0),
 ('Game Room', False, False, False, False, None, 77.9, 56, [], '~4 PM', 1),
 ('Media Room', False, False, False, False, None, 78.6, 61, [], '', 0),
 ('Jaya Bedroom', False, False, False, False, False, 79.8, 54, [('blinds', '2 open')], '~4 PM', 0),
 ('Ziri Bedroom', False, False, False, False, False, 75.6, 59, [], '~7 PM', 0),
 ('Laundry', False, False, False, False, False, 77.4, 59, [], '~2 PM', 0),
 ('Garage Hallway', False, False, False, False, False, 77, 51, [('lock', 'lock offline', 'warn')], '~2 PM', 0),
 ('Kitchen Pantry', False, False, False, False, None, 78, 57, [], '~2 PM', 1),
]
ST = {'Living Room': (0, 3, 1, 3, 7, True), 'Kitchen': (0, 4, 1, 0, 0, True), 'Guest Bedroom 1': (0, 1, 1, 1, 4, False), 'Master Bedroom': (0, 2, 2, 0, 1, True),
      'Breakfast Nook': (0, 3, 1, 1, 1, True), 'Dining Room': (0, 2, 0, 0, 3, True), 'Receiving Room': (0, 3, 0, 0, 3, True), 'Study A': (0, 7, 1, 0, 1, True),
      'Study B': (0, 3, 0, 0, 1, True), 'Game Room': (0, 3, 1, 0, 1, True), 'Media Room': (0, 5, 1, 0, 3, None), 'Jaya Bedroom': (0, 1, 1, 2, 2, None),
      'Ziri Bedroom': (0, 1, 1, 0, 0, True), 'Laundry': (0, 5, 1, 0, 1, True), 'Garage Hallway': (0, 2, 0, 0, 1, True), 'Kitchen Pantry': (0, 3, 0, 0, 0, True)}
MUS = {'Living Room': 'on', 'Kitchen': 'idle', 'Guest Bedroom 1': 'idle', 'Master Bedroom': 'offline', 'Study A': 'idle', 'Study B': 'idle',
       'Jaya Bedroom': 'idle', 'Ziri Bedroom': 'idle', 'Laundry': 'idle'}
def status_icons(n):
    lo, lt, ft, co, ct, au = ST[n]
    def ico(icon, on, tip, txt=''):
        return (f'<span title="{tip}" style="display:inline-flex;align-items:center;gap:3px;height:26px;padding:0 {"7px" if txt else "0"};min-width:26px;justify-content:center;border-radius:8px;'
                f'background:{"#3a3222" if on else "#16181a"};color:{GOLD if on else "#6b737a"};font-size:12px;font-weight:600">{ic(icon, 14)}{txt}</span>')
    out = ico('bulb', lo > 0, 'lights on', f'{lo}/{lt}') if lt else ''
    out += ico('fan', False, 'fan') if ft else ''
    out += ico('blinds', co > 0, 'blinds open', f'{co}/{ct}' if co else '') if ct else ''
    m = MUS.get(n)
    if m:
        out += ico('music', m == 'playing', f'music {m}') if m != 'offline' else f'<span title="speaker offline" style="display:inline-flex;align-items:center;justify-content:center;width:26px;height:26px;border-radius:8px;background:rgba(217,58,58,.18);color:#e5645a">{ic("music", 14)}</span>'
    if au is not None:
        out += (f'<span title="URA automation" style="display:inline-flex;align-items:center;height:26px;padding:0 8px;border-radius:8px;font-size:12px;font-weight:700;background:{"#1f3033" if au else "rgba(200,116,12,.2)"};color:{TEAL if au else ORANGE}">{"Auto" if au else "Paused"}</span>')
    return out
def rng(v, lo, hi, band, unit):
    if v is None: return f'<div style="flex:1"><div class="xs dim">— {unit}</div><div style="height:5px;border-radius:3px;background:#2b2f33;margin-top:3px"></div></div>'
    x = max(0, min(100, (v - lo) / (hi - lo) * 100)); b0 = (band[0] - lo) / (hi - lo) * 100; b1 = (band[1] - lo) / (hi - lo) * 100
    ok = band[0] <= v <= band[1]
    return (f'<div style="flex:1"><div class="xs {"" if ok else "orange"}" style="font-weight:600">{round(v)}{unit}</div><div style="position:relative;height:5px;border-radius:3px;background:#2b2f33;margin-top:3px">'
            f'<div style="position:absolute;left:{b0}%;width:{b1 - b0}%;top:0;bottom:0;background:#2c4a3a;border-radius:3px"></div>'
            f'<div style="position:absolute;left:calc({x}% - 2px);top:-3px;width:4px;height:11px;border-radius:2px;background:{"#eceff1" if ok else ORANGE}"></div></div></div>')
def sig(icon, v, label):
    if v is None: return ''
    return f'<span title="{label}" style="display:inline-flex;width:26px;height:26px;border-radius:8px;align-items:center;justify-content:center;background:{"#3a3222" if v else "#16181a"};color:{GOLD if v else "#5b6166"}">{ic(icon, 15)}</span>'
def room_cardF(n, occ, mo, ra, ca, eg, t, h, chips, nxt, off, sel=False):
    eg_chip = '' if eg is None else chip('window', 'window open' if eg else 'window shut', 'warn' if eg else 'n')
    ch = (chip('wifi_off', str(off), 'alert') if off else '') + ''.join(chip(c[0], c[1], c[2] if len(c) > 2 else 'n') for c in chips if c[0] not in ('blinds',)) + eg_chip
    bg = 'background:linear-gradient(165deg,#3a3122,#2a241a);border-color:#6a5630;' if occ else ''
    ring = 'outline:2px solid #5fc4cf;outline-offset:2px;' if sel else ''
    tt = '—' if t is None else f'{round(t)}°'; hh = '—' if h is None else f'{round(h)}%'
    pill = f'<span style="display:inline-flex;height:24px;align-items:center;padding:0 9px;border-radius:8px;background:{"rgba(234,197,120,.25)" if occ else "rgba(255,255,255,.07)"};color:{GOLD if occ else "#c4cbd0"};font-size:13px;font-weight:600;white-space:nowrap">{tt} · {hh}</span>'
    return f"""<button type="button" class="tile" aria-label="{n} quick controls" style="padding:12px 14px;text-align:left;font:inherit;color:inherit;cursor:pointer;gap:7px;{bg}{ring}">
      <div class="row"><span style="font-size:15px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{n}</span>{pill}</div>
      <div class="row" style="justify-content:flex-start;gap:8px"><span style="width:12px;height:12px;border-radius:50%;flex-shrink:0;{'background:' + GOLD if occ else 'border:2px solid #5b6166;box-sizing:border-box'}"></span><span class="sm {'gold' if occ else 'dim'}" style="font-weight:600">{'In use' if occ else ('Empty' + (' · back ' + nxt.replace('back ', '') if nxt else ''))}</span></div>
      <div style="display:flex;gap:4px;overflow:hidden;min-height:22px;margin-top:auto">{ch}</div>
      <div style="display:flex;gap:5px">{status_icons(n)}</div></button>"""
def roomsF(fname, sheet_open=False):
    filt = ''.join(f'<button type="button" class="btn" style="{"background:#1f3033;color:#5fc4cf" if i == 0 else ""}">{t}</button>' for i, t in enumerate(['In use first', 'Back Hallway', 'Master Suite', 'Entertainment', 'Upstairs', 'Needs attention · 6']))
    cards = ''.join(room_cardF(*r, sel=(sheet_open and r[0] == 'Kitchen')) for r in RM)
    body = f"""<div style="display:flex;flex-direction:column;height:100%;gap:10px">
      <div class="row" style="padding:2px 4px 0"><div><div style="font-size:28px;font-weight:300">Rooms</div><div class="s" style="font-size:14px">3 of 47 in use · tap for controls · hold for the room page · 3:20 PM</div></div><div style="display:flex;gap:6px">{filt}</div></div>
      <div style="display:grid;grid-template-columns:repeat(4,1fr);grid-template-rows:repeat(4,1fr);gap:9px;flex-grow:1;min-height:0">{cards}</div>
      <div class="row" style="padding:0 4px"><span class="xs dim">● in use · ○ empty (URA’s call) · status: lights on/total · fan · blinds open · music (gold playing, red speaker offline) · Auto = URA runs this room, Paused = you turned it off</span><a class="btn" href="AllRoomsF.dc.html">All 47 rooms ↓ {ic('arrow', 14)}</a></div>
    </div>"""
    if sheet_open:
        DIM = '<span style="width:90px;height:8px;border-radius:4px;background:#2b2f33"></span>'
        light = lambda n, b: f'<div class="li" style="margin:0"><span class="row" style="gap:8px;justify-content:flex-start"><span style="color:#5b6166">{ic("bulb", 18)}</span>{n}</span><span class="row" style="gap:10px">{DIM if b else ""}{sw(False)}</span></div>'
        body += '<div style="position:absolute;inset:0;background:rgba(8,9,10,.6);z-index:10"></div>' + sheet('Kitchen quick controls', f"""
        <div class="row"><div><div style="font-size:26px;font-weight:300">Kitchen</div><div class="sm gold">In use · empties in 4:58 without a new signal</div></div><button class="rb" style="width:40px;height:40px">✕</button></div>
        <div style="display:flex;gap:5px">{chip('wifi_off', 'sensor offline', 'alert')}{chip('bulb', '0 of 3 on')}<span style="display:inline-flex;align-items:center;height:22px;padding:0 8px;border-radius:11px;background:#1f3033;color:#5fc4cf;font-size:11px;font-weight:700">Auto</span>{chip('music', 'speaker idle · follows people')}</div>
        <div class="why" style="font-size:15px">Lights off at 100 lx. Temperature and humidity sensors are offline.</div>
        <div class="cap">Lights</div><div style="display:flex;flex-direction:column;gap:6px">{light('Globes', False)}{light('Overhead', True)}{light('Range', False)}</div>
        <div class="cap">Fan</div><div class="li" style="margin:0"><span>Fan (Pelonis)</span><span class="row" style="gap:6px">{''.join(f'<span class="sq" style="width:34px;height:34px">{k}</span>' for k in range(4))}</span></div>
        <div class="cap">URA in this room</div><div style="display:grid;grid-template-columns:1fr 1fr;gap:6px">{''.join(f'<div class="li" style="margin:0"><span>{a}</span>{sw(b)}</div>' for a, b in [('Automation', True), ('Manual', False), ('Hold occupied', False), ('Hold empty', False)])}</div>
        <div class="grow"></div><div class="row"><span class="sm dim">Next use ~2 PM · in use 26% of the week</span><a class="btn t" href="RoomF.dc.html">Room page {ic('arrow', 14)}</a></div>""")
    orig_page(fname, 'Final · Rooms' + (' · quick sheet' if sheet_open else ''), 'RoomsF.dc.html', body, 'position:relative')

def allroomsF():
    L = [l.split('|') for l in open(os.path.join(os.path.dirname(__file__), '..', 'rooms47.txt')).read().strip().split('\n')]
    live = {}
    for l in open(os.path.join(os.path.dirname(__file__), '..', 'rooms47_live.txt')).read().strip().split('\n'):
        p = l.split(); live[p[0]] = p[1:]
    zones = {}
    for z, n, e in L: zones.setdefault(z.strip(), []).append((n.strip(), e.strip()))
    fnum = lambda s: None if s in ('None', 'unavailable', 'unknown') else float(s)
    html = ''
    for z, rooms in zones.items():
        cards = ''
        for n, e in rooms:
            occ, t, h, mo, eg, off = live.get(e, ['off', 'None', 'None', 'off', 'None', 'None'])
            o = occ == 'on'; offn = int(off) if off not in ('None', 'unavailable') else 0
            egv = None if eg in ('None', 'unavailable') else (eg == 'on')
            ch = (chip('wifi_off', str(offn), 'alert') if offn else '') + ('' if egv is None else chip('window', 'open' if egv else 'shut', 'warn' if egv else 'n'))
            cards += f"""<div class="tile" style="padding:10px 12px;gap:5px;{'background:linear-gradient(165deg,#3a3122,#2a241a);border-color:#6a5630;' if o else ''}">
              <div class="row"><span style="font-size:14px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{n}</span><span class="xs {'gold' if o else 'dim'}">{'In use' if o else 'Empty'}</span></div>
              <div class="row"><span class="sm dim">{'—' if fnum(t) is None else str(round(fnum(t))) + '°'} · {'—' if fnum(h) is None else str(round(fnum(h))) + '%'}</span><div style="display:flex;gap:4px">{ch}</div></div></div>"""
        html += f'<div class="cap" style="padding:10px 4px 6px">{z} · {len(rooms)} rooms</div><div style="display:grid;grid-template-columns:repeat(5,1fr);gap:8px">{cards}</div>'
    body = f"""<div style="display:flex;flex-direction:column">
      <div class="row" style="padding:2px 4px 6px"><div><div style="font-size:28px;font-weight:300">All 47 rooms</div><div class="s" style="font-size:14px">Scrolls down by zone · tap any room for its controls</div></div><a class="btn" href="RoomsF.dc.html">← Rooms</a></div>{html}</div>"""
    orig_page('AllRoomsF.dc.html', 'Final · All rooms (scroll)', 'RoomsF.dc.html', body, '', 1640)

# ================= CLIMATE =================
def climateF():
    zones = [('Main + Master', 'Away', 68, 80, 77, 'Away · empty since 11:40', 51),
             ('Upstairs', 'Away', 68, 80, 78, 'Away · empty since 10:40 · a pre-arrival borrow returned', 52),
             ('Back Hall', 'Home', 70, 77, 76, 'Home · Guest Bedroom 1 is in use', 54)]
    zt = ''
    for n, pre, lo, hi, cur, why, hum in zones:
        x0 = (lo - 60) / 25 * 100; x1 = (hi - 60) / 25 * 100; xc = (cur - 60) / 25 * 100; col = GOLD if pre == 'Home' else TEAL
        pills = ''.join(f'<button type="button" aria-pressed="{"true" if p == pre else "false"}" style="border:0;border-radius:10px;padding:9px 0;flex:1;font:600 14px \'Open Sans\';background:{("#3a3222" if p == "Home" else "#1f3033") if p == pre else "#16181a"};color:{col if p == pre else "#aab2b8"}">{p}</button>' for p in ['Home', 'Away', 'Sleep', 'Wake'])
        zt += tile(f"""<div class="row">{hd('thermo', n, f'{cur}° · {hum}% · idle', 'w' if pre == 'Home' else '')}<span class="{'gold' if pre == 'Home' else 'teal'}" style="font-size:24px;font-weight:300">{pre}</span></div>
          <div style="display:flex;gap:5px;margin-top:12px">{pills}</div>
          <div style="position:relative;height:34px;margin:10px 6px 0"><div style="position:absolute;left:0;right:0;top:13px;height:8px;border-radius:4px;background:#16181a"></div>
            <div style="position:absolute;left:{x0}%;width:{x1 - x0}%;top:13px;height:8px;border-radius:4px;background:{col}"></div>
            <div style="position:absolute;left:calc({x0}% - 11px);top:6px;width:22px;height:22px;border-radius:50%;background:#fff"></div><div style="position:absolute;left:calc({x1}% - 11px);top:6px;width:22px;height:22px;border-radius:50%;background:#fff"></div>
            <div style="position:absolute;left:calc({xc}% - 1px);top:0;width:2px;height:34px;background:#eceff1;opacity:.6"></div></div>
          <div class="row sm dim" style="margin:2px 6px 0"><span>heat {lo}°</span><span>now {cur}°</span><span>cool {hi}°</span></div>
          <div class="grow"></div><div class="why" style="margin-top:8px">{why}</div>""", '', n)
    feats = [('Quick room response', True, '8 fast entries · 5 quick returns'), ('Presets follow the house', True, 'guest presets on'), ('Empty-zone setback', True, '1 sweep today'),
             ('Pre-arrival', True, '1 borrow, returned'), ('Pre-cool (energy)', True, '40% likely · off-season'), ('AC nudge', True, '0 today · 0 resets'),
             ('AC ease-off at peak', True, '1.5 kWh avoided this cycle'), ('Keep my changes', False, '2 manual changes today'), ('Fan assist', True, 'idle'), ('Solar covers', True, 'on')]
    fgrid = ''.join(f'<div style="padding:12px 14px;border-radius:14px;background:#16181a;display:flex;flex-direction:column;gap:6px"><div class="row"><span style="font-size:15px;font-weight:600">{a}</span>{sw(b)}</div><div class="sm teal">{c}</div></div>' for a, b, c in feats)
    features = tile(f"""{hd('auto', 'What URA does for comfort', '10 behaviours | 9 on')}<div style="display:grid;grid-template-columns:repeat(5,1fr);grid-template-rows:1fr 1fr;gap:8px;margin-top:12px" class="grow">{fgrid}</div>""", 'grid-column:1/4', 'Behaviours')
    saved = tile(f"""{hd('leaf', 'Saved by climate', 'AC ease-off | estimate', 'g')}<div style="display:flex;gap:18px;margin-top:14px"><div><div class="mid green">$0.13</div><div class="sm dim">this cycle</div></div><div><div class="mid">$0.65</div><div class="sm dim">lifetime</div></div></div>
      <div class="sm dim" style="margin-top:10px">1.5 kWh avoided this cycle</div>""", '', 'Saved')
    watch = tile(f"""{hd('hand', 'Watch', 'Manual changes + anomalies', 'o')}<div class="grow"></div>
      <div class="li" style="margin:0 0 6px"><span>Manual changes today</span><b>2</b></div><div class="li" style="margin:0 0 6px;background:rgba(200,116,12,.15)"><span class="orange">HVAC anomaly · advisory</span><b class="orange">1</b></div>
      <div class="li" style="margin:0"><span>Keep my changes</span>{sw(False)}</div>""", '', 'Watch')
    body = f"""<div style="display:flex;flex-direction:column;height:100%;gap:12px">
      <div class="row" style="padding:2px 4px 0"><div><div style="font-size:28px;font-weight:300">Climate</div><div class="s" style="font-size:14px">Winter · heat-cool ranges · rooms holding HVAC: Guest Bedroom 1 · 12:00</div></div>
        <div class="li" style="margin:0;gap:14px;padding:10px 16px"><span style="font-weight:600">Vacation · all zones</span>{sw(False)}</div></div>
      <div style="display:grid;grid-template-columns:1fr 1fr 1fr 280px;grid-template-rows:262px 1fr;gap:12px;flex-grow:1;min-height:0">{zt}{saved}{features}{watch}</div></div>"""
    orig_page('ClimateF.dc.html', 'Final · Climate', 'ClimateF.dc.html', body)

# ================= PEOPLE (owner) + kiosk view =================
def peopleF(kiosk=False):
    census = tile(f"""<div class="row"><div class="row" style="gap:28px;justify-content:flex-start">
        <div><div class="cap">In the house</div><div class="big" style="font-size:44px">1</div></div>
        <div><div class="cap">Residents home</div><div class="big" style="font-size:44px">0<span class="u">of 4</span></div></div>
        <div><div class="cap">Guests</div><div class="big gold" style="font-size:44px">1</div></div>
        <div><div class="cap">Outside</div><div class="big" style="font-size:44px">0</div></div>
        <div><div class="cap">Mode</div><div class="mid gold" style="margin-top:6px">Guest</div><div class="sm dim">since 6:05 AM</div></div></div>
        <button class="btn t" style="white-space:nowrap">{ic('user', 16)} Guest left</button></div>""",
        'grid-column:1/-1;background:linear-gradient(135deg,#2e2a20,#1e1f1f 70%)', 'Census')
    P = [('Oji', 'Amboseli Serena Safari Lodge', 'Kenya · 8,957 mi', 'GPS · 92%', 'Receiving Room', 'Camera tagged “Oji” at Garage A 12:28 · not trusted'),
         ('Ezinne', 'Amboseli Serena Safari Lodge', 'Kenya · 8,957 mi', 'GPS · 92%', 'Guest Bedroom 2', None),
         ('Jaya', 'St. Stephen’s Episcopal School', 'Austin · 11.9 mi', 'Wi-Fi · 90%', 'Patio', 'Camera tagged “Jaya” in the Living Room 12:21 · not trusted'),
         ('Ziri', 'Carothers Dormitory', 'Austin · 16.6 mi', 'Wi-Fi · 90%', 'Jaya Bedroom', None)]
    cards = ''
    for i, (n, place, where, src, last, flag) in enumerate(P):
        nm = n
        av = n[0]
        if kiosk:
            inner = f'<div class="mid dim" style="margin-top:14px">Away</div>'
        else:
            inner = (f'<div class="row" style="margin-top:14px;justify-content:flex-start;gap:8px"><span style="color:{TEAL}">{ic("pin", 20)}</span><div><div style="font-size:16px;font-weight:600">{place}</div><div class="sm dim">{where}</div></div></div>'
                     f'<div class="sm" style="margin-top:12px">Phone with them · {src}</div><div class="sm dim">Last room: {last}</div>'
                     + (f'<div class="sm orange" style="margin-top:8px">{flag}</div>' if flag else ''))
        cards += tile(f"""<div class="row" style="justify-content:flex-start;gap:12px"><div style="width:48px;height:48px;border-radius:50%;background:#1f2225;display:flex;align-items:center;justify-content:center;color:#aab2b8;font-weight:600;font-size:18px">{av or ic('user', 22)}</div><div class="t" style="font-size:19px">{nm}</div></div>{inner}""", '', nm)
    cross = [('in', '12:31', 'unidentified', 'Garage A doorbell'), ('out', '12:28', '“Oji”?', 'Garage A camera'), ('in', '11:28', '“Oji”?', 'Garage A camera')]
    know = tile(f"""{hd('pulse', 'How URA knows', 'Signals | today')}
      <div style="display:grid;grid-template-columns:repeat(4,1fr) 2.2fr;gap:8px;margin-top:12px">
        {''.join(f'<div class="li" style="margin:0;flex-direction:column;align-items:flex-start;gap:2px"><span class="sm dim">{a}</span><span style="font-size:16px;font-weight:600" class="{c}">{b}</span></div>' for a, b, c in [('Phones', '4 of 4 away', ''), ('Bluetooth', '57 of 62 up', ''), ('Cameras', '19 of 19 up', 'green'), ('Headcount', 'low confidence', 'orange')])}
        <div class="li" style="margin:0;flex-direction:column;align-items:stretch;gap:4px"><span class="sm dim">Last 3 door crossings</span>{''.join(f'<span class="sm"><b>{t}</b> {d} · {w} <span class="dim">· {s}</span></span>' for d, t, w, s in cross)}</div>
      </div>""", 'grid-column:1/-1', 'How URA knows')
    where = tile(f"""{hd('door', 'Rooms in use', 'Now | 1 room', 'w')}<div class="li" style="margin-top:12px"><span style="font-size:16px">Guest Bedroom 1</span><span class="sm gold">1 person · motion</span></div><div class="sm dim" style="margin-top:8px">All other rooms are empty.</div>""", 'grid-column:1/-1', 'Rooms in use')
    note = '<div class="sm gold" style="padding:0 4px">Wall panel / other accounts: names shown · no places, distances or camera matches.</div>' if kiosk else '<div class="sm gold" style="padding:0 4px">Places and distances: Oji’s account only. Other accounts and wall panels see “Away”.</div>'
    body = f"""<div style="display:flex;flex-direction:column;height:100%;gap:10px">
      <div class="row" style="padding:2px 4px 0"><div style="font-size:28px;font-weight:300">People</div>{note}</div>
      <div style="display:grid;grid-template-columns:repeat(4,1fr);grid-template-rows:auto {'auto 1fr' if kiosk else '1fr auto'};gap:12px;flex-grow:1;min-height:0">{census}{cards}{know if not kiosk else where}</div></div>"""
    orig_page('PeopleFKiosk.dc.html' if kiosk else 'PeopleF.dc.html', 'Final · People' + (' · wall panel view' if kiosk else ''), 'PeopleF.dc.html', body)

# ================= cameras, live view, devices offline, navigation =================
CAMS = [('Doors', ['Entry', 'Entry package', 'Foyer', 'Garage A', 'Garage B', 'Garage doorbell']),
        ('Outside', ['Front aerial', 'Front side PTZ', 'Back yard', 'Rear PTZ', 'G5 bullet', 'Hot tub', 'Pool equipment', 'Utilities PTZ', 'Balcony', 'Study B porch PTZ'])]
def camerasF():
    html = ''
    for g, cs in CAMS:
        html += f'<div class="cap" style="padding:6px 4px">{g} · {len(cs)}</div><div style="display:grid;grid-template-columns:repeat(4,1fr);gap:10px">' + ''.join(
            f'<a href="CameraLiveF.dc.html" style="color:inherit;border-radius:14px;overflow:hidden;position:relative;background:linear-gradient(160deg,#4a5562,#1d2226);aspect-ratio:16/9;display:block"><span class="sm" style="position:absolute;left:10px;bottom:8px;font-weight:600">{c}</span><span class="xs dim" style="position:absolute;right:10px;top:8px">still · tap for live</span></a>' for c in cs) + '</div>'
    body = f"""<div style="display:flex;flex-direction:column;gap:8px"><div class="row" style="padding:2px 4px"><div><div style="font-size:28px;font-weight:300">Cameras</div><div class="s" style="font-size:14px">Stills refresh every minute · scroll down · interior cameras on Oji’s account only</div></div><a class="btn" href="SecurityF.dc.html">← Security</a></div>{html}</div>"""
    orig_page('CamerasF.dc.html', 'Final · All cameras (scroll)', 'SecurityF.dc.html', body, '', 1180)
    live = f"""<div style="display:flex;flex-direction:column;height:100%;gap:10px"><div class="row"><div><div style="font-size:28px;font-weight:300">Garage A · live</div><div class="s" style="font-size:14px">Closes after 2 minutes on wall panels</div></div><div style="display:flex;gap:8px"><a class="btn" href="CamerasF.dc.html">← All cameras</a><button class="btn">Garage A door</button><button class="btn t">Talk</button></div></div>
      <div style="flex-grow:1;border-radius:18px;background:linear-gradient(160deg,#55606b,#1a1e22);position:relative"><span class="sm" style="position:absolute;left:16px;bottom:14px">Live stream</span></div>
      <div class="row"><span class="sm dim">Last person here: 12:28 · “Oji”? (not trusted)</span><span class="sm dim">Next: Garage B →</span></div></div>"""
    orig_page('CameraLiveF.dc.html', 'Final · Camera live view', 'SecurityF.dc.html', live)
    devs = [('Kitchen', 'mmWave lux/temperature/humidity sensor', 4), ('Kitchen Hallway', 'occupancy multisensor', 4), ('Garage A', 'occupancy multisensor', 4),
            ('Master Bath', 'outlet multisensor', 3), ('Living Room', 'Dreo tower fan · string-light dimmer', 3), ('Master Bedroom', 'Sonos speaker', 1),
            ('Game Room', 'Leviton dimmer', 1), ('Kitchen Pantry', 'Inovelli overhead dimmer', 1), ('Media Room Closet', 'PIR occupancy sensor', 1)]
    rows = ''.join(f'<div class="li"><span><b>{r}</b> <span class="dim">· {d}</span></span><span class="sm red">{c} reading{"s" if c > 1 else ""} offline</span></div>' for r, d, c in devs)
    body = f"""<div style="display:flex;flex-direction:column;height:100%;gap:10px"><div class="row"><div><div style="font-size:28px;font-weight:300">Devices offline</div><div class="s" style="font-size:14px">9 devices in 9 rooms · from each room’s offline list · 3:25 PM</div></div><a class="btn" href="HealthF.dc.html">← House health</a></div>
      <div class="tile grow">{rows}</div></div>"""
    orig_page('DevicesOfflineF.dc.html', 'Final · Devices offline', 'HealthF.dc.html', body)

def navF():
    rows = [('Rail', '8 destinations on Oji’s account (House health last); 7 on other accounts and wall panels.'),
            ('Home', 'Fits one screen. Swipe left: Music and any extra tiles slide in (the peek on the right edge).'),
            ('Tap vs hold', 'Tap = the quick sheet (room, car, music, “why”). Hold = the full page where one exists.'),
            ('Rooms', 'Filters across the top. “All 47 rooms” scrolls down, zone by zone.'),
            ('Energy', 'One long page, scrolls down. Graphs draw on open, not live.'),
            ('Security', 'One screen. Cameras → all cameras (scrolls down) → tap a still for live (closes after 2 min on walls).'),
            ('Health', 'Oji’s account only. Rows open their detail: devices offline is a page here; coordinators and HA health open v8.'),
            ('Sheets', 'Slide in from the right, dim the page behind, close with ✕ or a tap outside.'),
            ('Wall panels', 'Guest mode hides names; places never show; Away is hold-to-confirm and hidden on guest-facing panels.'),
            ('Data rule', 'Every value comes from an entity URA or HA already has. No new data sources.')]
    body = tile(f"""<div style="font-size:28px;font-weight:300">How it moves</div><div class="s" style="font-size:14px">States, scroll directions and next screens</div>
      <div style="margin-top:12px">{''.join(f'<div style="display:grid;grid-template-columns:150px 1fr;gap:12px;padding:10px 14px;border-radius:12px;background:#16181a;margin-top:6px"><span style="font-weight:600">{a}</span><span class="sm">{b}</span></div>' for a, b in rows)}</div>""", 'height:100%', 'Navigation')
    orig_page('NavF.dc.html', 'Final · How it moves', 'HomeF.dc.html', body)

ROOM_RANGES = ('<div style="padding-bottom:6px;width:150px"><div class="big">77<sup>°</sup></div><div class="sm dim">zone range 70–77°</div>'
               '<div style="display:flex;flex-direction:column;gap:12px;margin-top:14px">' + rng(77.5, 60, 90, (68, 78), '° room') + rng(54, 20, 80, (30, 60), '% humidity') + '</div></div>')
AUDIT.append(('<div style="padding-bottom:6px"><div class="big">76<sup>°</sup></div><div class="sm dim">range 70–77°</div><div class="sm dim" style="margin-top:8px">Humidity 57%</div></div>', ROOM_RANGES))
def roomF():
    hero = f"""<section class="tile" aria-label="Guest Bedroom 1" style="grid-row:1/3;padding:24px;justify-content:space-between">
      {G.room_scene('bed', 380, 688)}
      <div style="position:absolute;inset:0;background:linear-gradient(180deg,rgba(18,20,21,.1) 0%,rgba(18,20,21,0) 40%,rgba(18,20,21,.88) 82%)"></div>
      <div style="position:relative"><a href="RoomsF.dc.html" class="sm dim">← Rooms</a><div style="font-size:30px;font-weight:300;margin-top:8px">Guest Bedroom 1</div>
        <div class="sm gold" style="margin-top:4px">In use since 4:25 PM · 77° · 53%</div>
        <div style="display:flex;flex-wrap:wrap;gap:5px;margin-top:10px">{chip('door', 'Bedroom')}{chip('user', 'Guest room', 'gold')}{chip('window', 'Egress shut')}{chip('thermo', 'Back Hall HVAC')}{chip('door', 'Next to: none set')}{chip('check', '0 offline')}</div></div>
      <div style="position:relative;display:flex;flex-direction:column;gap:12px">
        <div class="why" style="font-size:15px">mmWave, motion and radar agree someone is here. No tracked phone.</div>
        <div style="display:flex;gap:10px"><button class="rb" aria-label="Light">{ic('bulb', 22)}</button><button class="rb" aria-label="Night light">{ic('moon', 22)}</button><button class="rb" aria-label="Fan">{ic('fan', 22)}</button><button class="rb" aria-label="Blinds">{ic('blinds', 22)}</button></div>
      </div></section>"""
    def srow(icon, name, kind, on, t):
        return (f'<div class="row" style="padding:5px 0;border-top:1px solid rgba(255,255,255,.05)"><span class="row" style="gap:8px;justify-content:flex-start;min-width:0">'
                f'<span style="width:24px;height:24px;border-radius:7px;flex-shrink:0;display:inline-flex;align-items:center;justify-content:center;background:{"#3a3222" if on else "#16181a"};color:{GOLD if on else "#5b6166"}">{ic(icon, 14)}</span>'
                f'<span class="sm" style="font-weight:600;white-space:nowrap">{kind}</span><span class="xs dim" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{name}</span></span><span class="sm {"gold" if on else "dim"}" style="white-space:nowrap">{t}</span></div>')
    sensors = tile(f"""{hd('eye', 'Sensors', '3 of 4 see someone', 'w')}
      <div style="margin-top:8px">{srow('pulse', 'Matter', 'mmWave', True, 'on')}{srow('pulse', 'Hobeian', 'Motion', True, 'on')}
        {srow('eye', 'presence radar', 'Radar', True, 'on')}{srow('camera', '', 'Camera', False, 'off')}
        {srow('bt', 'no scanner', 'Bluetooth', False, '—')}</div>
      <div class="row" style="margin-top:auto;gap:6px"><span class="btn" style="flex:1;padding:5px 6px;min-height:32px;font-size:12px;justify-content:center">Hold in use</span><span class="btn" style="flex:1;padding:5px 6px;min-height:32px;font-size:12px;justify-content:center">Hold empty</span><span class="btn" style="flex:1;padding:5px 6px;min-height:32px;font-size:12px;justify-content:center">Manual</span></div>
      <div class="xs dim" style="margin-top:6px">Empties 5 min after the last signal</div>""", '', 'Sensors')
    def rr(label, v, lo, hi, band, unit, setting):
        return f'<div><div class="row"><span class="sm" style="font-weight:600">{label}</span><span class="sm dim">{setting}</span></div><div style="margin-top:6px">{rng(v, lo, hi, band, unit)}</div></div>'
    clim = tile(f"""{hd('thermo', 'Comfort', 'Back Hall zone | Home')}
      <div style="display:flex;align-items:flex-end;gap:16px;margin-top:10px"><div class="big">77<sup>°</sup></div><div class="sm dim" style="padding-bottom:6px">53% humidity</div></div>
      <div style="display:flex;flex-direction:column;gap:16px;margin-top:16px">
        {rr('Temperature', 77.2, 60, 90, (68, 76), '°', 'room comfort 68–76°')}
        {rr('Humidity', 53, 20, 80, (30, 60), '%', 'fan above 60%')}
      </div>
      <div class="li" style="margin-top:16px"><span>Ceiling fan</span><span class="sm dim">runs above 80° · speeds 69–75°</span></div>
      <div class="grow"></div><div class="sm orange">1° over the room’s comfort range</div>
      <div style="display:flex;gap:6px;margin-top:10px"><span class="sq on" title="Heat-cool" style="width:auto;padding:0 10px;font-size:12px;font-weight:700">Heat-cool</span><span class="sq" title="Heat">{ic('flame', 18)}</span><span class="sq" title="Cool">{ic('snow', 18)}</span><span class="sq" title="Off">{ic('off', 18)}</span><span class="grow"></span><span class="btn" style="padding:8px 12px">Thermostat</span></div>""", 'grid-row:1/3', 'Comfort')
    mem = tile(f"""{hd('clock', 'Room memory', 'Last 7 days')}
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-top:10px">
        {''.join(f'<div class="li" style="margin:0;flex-direction:column;align-items:flex-start;gap:2px"><span class="xs dim">{a}</span><span style="font-size:17px;font-weight:600" class="{c}">{b}</span></div>' for a, b, c in [('In use this week', '79%', ''), ('Today so far', '14.7 h', ''), ('Usually back', '~8 PM', 'teal'), ('Comfort score', '90', '')])}
      </div><div class="sm dim" style="margin-top:8px">Last trigger: motion · sleep hours 9 PM–7 AM</div>""", '', 'Memory')
    def crow(icon, name, state, ctrl, on=False):
        return (f'<div class="row" style="padding:7px 0;border-top:1px solid rgba(255,255,255,.05)"><span class="row" style="gap:8px;justify-content:flex-start">'
                f'<span style="color:{GOLD if on else "#6b737a"}">{ic(icon, 18)}</span><span><span style="font-weight:600">{name}</span> <span class="sm dim">{state}</span></span></span>{ctrl}</div>')
    blinds_ctl = '<span class="btn" style="padding:6px 12px;min-height:32px">Close</span>'
    fan_ctl = sw(False)
    here = tile(f"""{hd('bulb', 'In this room', 'URA paused', 'o')}
      <div style="margin-top:6px">{crow('bulb', 'Light', 'off', sw(False))}{crow('fan', 'Fan', 'off', fan_ctl)}{crow('blinds', 'Blinds', '2/4 open', blinds_ctl, True)}
        <div class="row" style="padding:7px 0;border-top:1px solid rgba(255,255,255,.05)"><span class="row" style="gap:8px;justify-content:flex-start"><span style="display:inline-flex;align-items:center;height:22px;padding:0 7px;border-radius:7px;font-size:12px;font-weight:700;background:rgba(200,116,12,.2);color:#f0a35a">Paused</span><span style="font-weight:600">URA automation</span></span>{sw(False)}</div></div>
      <div class="xs dim" style="margin-top:auto">Tap a row for brightness, speed or position</div>""", '', 'In this room')
    music = tile(f"""{hd('music', 'Music', 'Guest Room · idle')}
      <div style="margin-top:10px;height:92px;border-radius:14px;background:radial-gradient(90px 90px at 30% 40%,rgba(231,163,90,.45),transparent 70%),radial-gradient(110px 110px at 80% 70%,rgba(79,179,184,.45),transparent 70%),#22303a;display:flex;align-items:center;justify-content:center">
        <button class="rb" style="border-radius:50%;width:52px;height:52px;background:#fff;color:#121415">▶</button></div>
      <div class="sm" style="margin-top:8px"><b>Nothing playing</b></div>
      <div class="row" style="margin-top:6px"><span class="sm dim">Volume 24%</span><span style="flex:1;margin-left:10px;height:6px;border-radius:3px;background:#2b2f33;position:relative"><span style="position:absolute;left:0;top:0;bottom:0;width:24%;border-radius:3px;background:#5fc4cf"></span></span></div>
      <div class="xs teal" style="margin-top:auto">Music follows people into this room.</div>""", '', 'Music')
    body = f"""<div style="display:grid;grid-template-columns:380px 1fr 1fr 300px;grid-template-rows:1fr 1fr;gap:12px;height:100%">
      {hero}{sensors.replace('style=""', 'style="grid-column:2;grid-row:1"')}{mem.replace('style=""', 'style="grid-column:3;grid-row:1"')}{here.replace('style=""', 'style="grid-column:2;grid-row:2"')}{music.replace('style=""', 'style="grid-column:3;grid-row:2"')}{clim.replace('grid-row:1/3', 'grid-column:4;grid-row:1/3')}</div>"""
    orig_page('RoomF.dc.html', 'Final · Room page (4:40 PM)', 'RoomsF.dc.html', body)

if __name__ == '__main__':
    homeF(); actionsF(); roomsF('RoomsF.dc.html'); roomsF('RoomsFSheet.dc.html', True); allroomsF()
    G.page = pageF; roomF(); climateF(); G2.energy(); G3.security3_orig = None
    # security + health come from gen_b3 builders, routed through pageF for the audit
    G3.orig_page = lambda nf, t, a, b, ms='', h=720: pageF(nf.replace('3.dc', '3.dc'), t, a, b, ms, h)
    G3.security3(); G3.health3(); G3.orig_page = orig_page
    # health "List" → devices offline page
    b, ms, h = BOD['HealthF.dc.html']; b = b.replace('>List</button>', ' onclick="location.href=\'DevicesOfflineF.dc.html\'">List</button>'); orig_page('HealthF.dc.html', 'Final · House health (owner only)', 'HealthF.dc.html', b, ms, h)
    b, ms, h = BOD['SecurityF.dc.html']; b = b.replace('<span class="xs dim">+8 more →</span>', '<a class="btn" href="CamerasF.dc.html">All 16 cameras ↓</a>'); orig_page('SecurityF.dc.html', 'Final · Security', 'SecurityF.dc.html', b, ms, h)
    peopleF(); peopleF(kiosk=True); camerasF(); navF()
    cv = json.load(open(os.path.join(OUT, 'canvas.json')))
    if 'HomeF.dc.html' not in cv['boards']:
        for bb in cv['boards'].values(): bb['y'] += 4700
        for n in cv['notes'].values(): n['y'] += 4700
    F = [('HomeF.dc.html', 'Home', 0, 0, 720), ('HomeFWhy.dc.html', 'Home · Next-up why', 1360, 0, 720), ('HomeFCar.dc.html', 'Home · car sheet', 2720, 0, 720),
         ('ActionsF.dc.html', 'Quick actions', 0, 860, 720), ('RoomsF.dc.html', 'Rooms', 1360, 860, 720), ('RoomsFSheet.dc.html', 'Rooms · quick sheet', 2720, 860, 720),
         ('RoomF.dc.html', 'Room page', 0, 1720, 720), ('ClimateF.dc.html', 'Climate', 1360, 1720, 720), ('SecurityF.dc.html', 'Security', 2720, 1720, 720),
         ('PeopleF.dc.html', 'People (Oji’s account)', 0, 2580, 720), ('PeopleFKiosk.dc.html', 'People (wall panel / other accounts)', 1360, 2580, 720), ('HealthF.dc.html', 'House health (owner)', 2720, 2580, 720),
         ('CameraLiveF.dc.html', 'Camera live view', 0, 3440, 720), ('DevicesOfflineF.dc.html', 'Devices offline', 1360, 3440, 720), ('NavF.dc.html', 'How it moves', 2720, 3440, 720),
         ('EnergyF.dc.html', 'Energy (scrolls down)', 4080, 0, 2540), ('AllRoomsF.dc.html', 'All 47 rooms (scrolls down)', 5440, 0, 1640), ('CamerasF.dc.html', 'All cameras (scrolls down)', 6800, 0, 1180)]
    for f, t, x, y, h in F:
        cv['boards'][f] = {'x': x, 'y': y, 'w': 1280, 'h': h, 'title': 'FINAL · ' + t}
    cv['order'] = [f[0] for f in F] + [o for o in cv['order'] if o not in [f[0] for f in F]]
    cv['notes']['t5'] = {'x': 0, 'y': -300, 'text': 'FINAL · clean set with all feedback (Home3/…/Simplify3 and older drafts below)', 'kind': 'title1', 'maxW': 8000}
    json.dump(cv, open(os.path.join(OUT, 'canvas.json'), 'w'))
    print('ok')
