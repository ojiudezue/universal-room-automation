# ura-v9 direction B, draft 2 (operator feedback 2026-12-05 12:40). Live values ~12:37 CST.
import os, json, sys
sys.path.insert(0, os.path.dirname(__file__))
import gen_b as G
from gen_b import ic, hd, tile, sw, page, curve, tou_bar, car_svg, garage_svg, lock_svg, vslider, pendant, room_scene, TEAL, GOLD, GREEN, ORANGE, RED, DIM

G.NAV[:] = [('Home.dc.html', 'Home', 'home'), ('Actions.dc.html', 'Quick actions', 'power'), ('Rooms2.dc.html', 'Rooms', 'door'),
            ('Climate2.dc.html', 'Climate', 'thermo'), ('Energy2.dc.html', 'Energy', 'bolt'), ('Security.dc.html', 'Security', 'shield'),
            ('People2.dc.html', 'People', 'users')]
G.I.update({
 'wifi_off': '<path d="M2 8.8a15 15 0 0 1 4.2-2.7"/><path d="M10.7 5.1A15 15 0 0 1 22 8.8"/><path d="M5 12.5a10 10 0 0 1 5.2-2.4"/><path d="M16.8 10.7A10 10 0 0 1 19 12.5"/><path d="M8.5 16a5 5 0 0 1 7 0"/><circle cx="12" cy="20" r=".8"/><path d="M2 2l20 20"/>',
 'pause': '<circle cx="12" cy="12" r="9"/><path d="M10 9v6M14 9v6"/>',
 'hand': '<path d="M8 13V5a1.5 1.5 0 0 1 3 0v6"/><path d="M11 11V3.5a1.5 1.5 0 0 1 3 0V11"/><path d="M14 11V5a1.5 1.5 0 0 1 3 0v8"/><path d="M8 13l-1.5-2a1.6 1.6 0 0 0-2.6 1.8L7 18a6 6 0 0 0 5 3h1a6 6 0 0 0 6-6v-2"/>',
 'window': '<rect x="4" y="3" width="16" height="18" rx="1"/><path d="M12 3v18M4 12h16"/>',
 'pin': '<path d="M12 22s7-6.5 7-12a7 7 0 0 0-14 0c0 5.5 7 12 7 12z"/><circle cx="12" cy="10" r="2.5"/>',
 'grid': '<path d="M12 2v4M12 18v4M4 12H2M22 12h-2"/><circle cx="12" cy="12" r="5"/>',
 'chart': '<path d="M3 3v18h18"/><path d="M7 15l4-5 3 3 5-7"/>',
 'gen': '<rect x="3" y="7" width="18" height="12" rx="2"/><path d="M7 7V4h10v3"/><path d="M12 10l-2 4h4l-2 4"/>',
 'ups': '<rect x="6" y="3" width="12" height="18" rx="2"/><path d="M10 7h4"/><path d="M12 11l-2 3h4l-2 3"/>',
 'panel': '<rect x="4" y="3" width="16" height="18" rx="1.5"/><path d="M8 7h3M13 7h3M8 11h3M13 11h3M8 15h3M13 15h3"/>',
 'swap': '<path d="M7 7h13l-3-3"/><path d="M17 17H4l3 3"/>',
 'face': '<circle cx="12" cy="12" r="9"/><circle cx="9" cy="10" r=".8"/><circle cx="15" cy="10" r=".8"/><path d="M9 15c1.5 1.3 4.5 1.3 6 0"/>',
 'phone': '<rect x="7" y="2" width="10" height="20" rx="2"/><path d="M11 18h2"/>',
 'bt': '<path d="M7 7l10 10-5 5V2l5 5L7 17"/>',
 'warn': '<path d="M12 3l10 18H2z"/><path d="M12 10v5M12 18h.01"/>',
})
OUT = G.OUT
CHIP = {'alert': ('#d93a3a', '#fff'), 'warn': ('#c8740c', '#fff'), 'n': ('rgba(255,255,255,.08)', '#cfd5da'), 'teal': ('#1f3033', TEAL), 'gold': ('rgba(234,197,120,.18)', GOLD)}

def chip(icon, txt='', kind='n', tip=''):
    bg, fg = CHIP[kind]
    return (f'<span title="{tip}" style="display:inline-flex;align-items:center;gap:3px;height:22px;padding:0 7px;border-radius:11px;background:{bg};color:{fg};'
            f'font-size:11px;font-weight:600;white-space:nowrap">{ic(icon, 13)}{txt}</span>')

# ======================= ROOMS (chips + quick sheet) =======================
R = [  # name, occ, temp, hum, chips[], line, extra(countdown)
 ('Kitchen', True, '—', '—', [('wifi_off', '4', 'alert', '4 devices offline'), ('bulb', '0/4', 'n', 'Lights')], 'Temp sensor offline · back usually 2 PM', '4:58'),
 ('Living Room', True, '—', '70%', [('wifi_off', '3', 'alert', '3 devices offline'), ('blinds', '3 open', 'n', 'Blinds')], 'Shades open for daylight', '4:58'),
 ('Guest Bedroom 1', True, '77°', '56%', [('pause', 'Paused', 'warn', 'URA automation off'), ('blinds', '1 open', 'n', 'Blinds')], 'Automation off here: nothing auto-switches', '4:58'),
 ('Master Bedroom', False, '73°', '56%', [('wifi_off', '1', 'alert', '1 device offline')], 'Expected ~5 PM', ''),
 ('Breakfast Nook', False, '73°', '69%', [('blinds', 'open', 'n', 'Blinds')], 'Expected ~5 PM', ''),
 ('Dining Room', False, '74°', '63%', [], '', ''),
 ('Study A', False, '77°', '—', [], 'Expected ~5 PM', ''),
 ('Study B', False, '76°', '49%', [], 'Expected ~9 PM', ''),
 ('Game Room', False, '76°', '59%', [('wifi_off', '1', 'alert', '1 device offline')], 'Expected ~4 PM', ''),
 ('Media Room', False, '77°', '65%', [('blinds', 'closed', 'n', 'Blinds')], '', ''),
 ('Jaya Bedroom', False, '80°', '55%', [('blinds', '2 open', 'n', 'Blinds')], 'Expected ~4 PM', ''),
 ('Ziri Bedroom', False, '74°', '59%', [], 'Expected ~7 PM', ''),
 ('Kitchen Pantry', False, '78°', '59%', [('wifi_off', '1', 'alert', '1 device offline')], '', ''),
 ('Laundry', False, '77°', '63%', [('drop', '', 'n', 'Humidity fan room')], '', ''),
 ('Garage Hallway', False, '76°', '53%', [('lock', 'offline', 'warn', 'Door lock offline')], '', ''),
 ('Receiving Room', False, '74°', '58%', [], 'Expected ~5 PM', ''),
]

def room_card(n, occ, t, h, chips, line, cd, sel=False):
    ch = ''.join(chip(*c) for c in chips)
    pill = f'<span style="display:inline-flex;height:22px;align-items:center;padding:0 8px;border-radius:8px;background:{"rgba(234,197,120,.25)" if occ else "rgba(255,255,255,.06)"};color:{GOLD if occ else "#aab2b8"};font-size:11px;font-weight:600">{t} · {h}</span>'
    st = (f'<span class="xs gold" style="font-weight:600">In use · {cd}</span>' if occ else '<span class="xs dim">Empty</span>')
    bg = 'background:linear-gradient(165deg,#3a3122,#2a241a);border-color:#6a5630;' if occ else ''
    ring = 'outline:2px solid #5fc4cf;outline-offset:2px;' if sel else ''
    return f"""<button type="button" class="tile" aria-label="{n} quick controls" style="padding:12px 14px;text-align:left;font:inherit;color:inherit;cursor:pointer;gap:7px;{bg}{ring}">
      <div class="row"><span class="sm" style="font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{n}</span>{pill}</div>
      <div class="row" style="justify-content:flex-start">{st}</div>
      <div style="display:flex;gap:4px;flex-wrap:nowrap;overflow:hidden;min-height:22px">{ch}</div>
      <div class="xs teal" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-height:15px">{line}</div></button>"""

def rooms_page(fname, sheet=False):
    filt = ''.join(f'<button type="button" aria-pressed="{"true" if i == 0 else "false"}" class="btn" style="{"background:#1f3033;color:#5fc4cf" if i == 0 else ""}">{t}</button>'
                   for i, t in enumerate(['In use first · 47', 'Back Hallway', 'Master Suite', 'Entertainment', 'Upstairs', 'Needs attention · 6']))
    cards = ''.join(room_card(*r, sel=(sheet and r[0] == 'Kitchen')) for r in R)
    legend = ''.join(chip(*c) + f'<span class="xs dim" style="margin:0 10px 0 4px">{d}</span>' for c, d in [
        (('wifi_off', 'n', 'alert'), 'devices offline'), (('window', '', 'warn'), 'window open, HVAC on'), (('pause', '', 'warn'), 'URA paused / manual / held'),
        (('user', 'Oji', 'n'), 'who is here'), (('bulb', '2', 'n'), 'lights on'), (('fan', '', 'n'), 'fan on'), (('clock', '', 'alert'), 'unusual for this hour')])
    body = f"""<div style="display:flex;flex-direction:column;height:100%;gap:10px">
      <div class="row" style="padding:2px 4px 0"><div><div style="font-size:28px;font-weight:300">Rooms</div><div class="s" style="font-size:14px">3 of 47 in use · tap a room for its controls · hold for the full page</div></div>
        <div style="display:flex;gap:6px">{filt}</div></div>
      <div style="display:grid;grid-template-columns:repeat(4,1fr);grid-template-rows:repeat(4,1fr);gap:9px;flex-grow:1;min-height:0">{cards}</div>
      <div style="display:flex;align-items:center;flex-wrap:nowrap;overflow:hidden;padding:0 4px">{legend}</div>
    </div>"""
    if sheet:
        light = lambda n, on, b: f"""<div class="li" style="margin:0"><span class="row" style="gap:8px;justify-content:flex-start"><span style="color:{GOLD if on else '#5b6166'}">{ic('bulb', 18)}</span>{n}</span>
            <span class="row" style="gap:10px">{'<span style="width:90px;height:8px;border-radius:4px;background:#2b2f33;position:relative"><span style="position:absolute;left:0;top:0;bottom:0;width:' + str(b) + '%;border-radius:4px;background:#eac578"></span></span>' if b is not None else ''}{sw(on)}</span></div>"""
        sheet_html = f"""
      <div style="position:absolute;inset:0;background:rgba(8,9,10,.55)"></div>
      <section aria-label="Kitchen quick controls" role="dialog" style="position:absolute;right:16px;top:16px;bottom:16px;width:470px;border-radius:22px;background:#1d2022;border:1px solid rgba(255,255,255,.07);box-shadow:0 20px 60px rgba(0,0,0,.5);padding:20px;box-sizing:border-box;display:flex;flex-direction:column;gap:12px">
        <div class="row"><div><div style="font-size:24px;font-weight:300">Kitchen</div><div class="sm gold">In use · empty in 4:58 if no motion</div></div><button class="rb" aria-label="Close" style="width:40px;height:40px">✕</button></div>
        <div style="display:flex;gap:5px">{chip('wifi_off', '4 offline', 'alert')}{chip('bulb', '0 of 4 on')}{chip('fan', 'off')}{chip('auto', 'URA on', 'teal')}</div>
        <div class="why">URA leaves the lights off: 100 lx is enough and it’s midday. Temperature and humidity sensors are offline, so the room reads “—”.</div>
        <div class="cap" style="margin-top:4px">Lights</div>
        <div style="display:flex;flex-direction:column;gap:6px">{light('Ceiling', False, None)}{light('Island pendants', False, 0)}{light('Range hood', False, None)}<div class="li" style="margin:0;opacity:.6"><span>Under-cabinet</span><span class="xs red">offline</span></div></div>
        <div class="cap" style="margin-top:4px">Fan</div>
        <div class="li" style="margin:0"><span>Ceiling fan</span><span class="row" style="gap:6px"><span class="sq" style="width:34px;height:34px">0</span><span class="sq" style="width:34px;height:34px">1</span><span class="sq" style="width:34px;height:34px">2</span><span class="sq" style="width:34px;height:34px">3</span></span></div>
        <div class="cap" style="margin-top:4px">URA in this room</div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px"><div class="li" style="margin:0"><span>Automation</span>{sw(True)}</div><div class="li" style="margin:0"><span>Manual</span>{sw(False)}</div><div class="li" style="margin:0"><span>Hold occupied</span>{sw(False)}</div><div class="li" style="margin:0"><span>Hold empty</span>{sw(False)}</div></div>
        <div class="grow"></div>
        <div class="row"><span class="xs dim">Motion now · 100 lx · next use ~2 PM · 26% of the week</span><a class="btn t" href="RoomGuest1.dc.html">Full room page {ic('arrow', 14)}</a></div>
      </section>"""
        body = body + sheet_html
    page(fname, 'ura-v9 B2 · Rooms' + (' · quick sheet' if sheet else ''), 'Rooms2.dc.html', body, 'position:relative')

# ======================= CLIMATE =======================
def climate():
    zones = [('Main + Master', 'Home', 70, 76, 76, 'idle', 'Home preset: Oji’s room cluster. 4 quick returns today.', 51),
             ('Upstairs', 'Away', 68, 80, 78, 'idle', 'Away: kids out. A pre-arrival borrow ran and returned at noon.', 52),
             ('Back Hall', 'Home', 70, 77, 77, 'idle', 'Home: Guest Bedroom 1 and the kitchen are in use.', 56)]
    presets = ['Home', 'Away', 'Sleep', 'Wake', 'Vacation']
    zt = ''
    for n, pre, lo, hi, cur, act, why, hum in zones:
        # dual range track 60..85
        x0 = (lo - 60) / 25 * 100; x1 = (hi - 60) / 25 * 100; xc = (cur - 60) / 25 * 100
        col = GOLD if pre == 'Home' else TEAL
        track = f"""<div style="position:relative;height:34px;margin:6px 6px 0">
            <div style="position:absolute;left:0;right:0;top:13px;height:8px;border-radius:4px;background:#16181a"></div>
            <div style="position:absolute;left:{x0}%;width:{x1 - x0}%;top:13px;height:8px;border-radius:4px;background:{col};opacity:.85"></div>
            <div style="position:absolute;left:calc({x0}% - 11px);top:6px;width:22px;height:22px;border-radius:50%;background:#fff"></div>
            <div style="position:absolute;left:calc({x1}% - 11px);top:6px;width:22px;height:22px;border-radius:50%;background:#fff"></div>
            <div style="position:absolute;left:calc({xc}% - 1px);top:0;width:2px;height:34px;background:#eceff1;opacity:.6"></div></div>
            <div class="row xs dim" style="margin:2px 6px 0"><span>heat {lo}°</span><span>now {cur}°</span><span>cool {hi}°</span></div>"""
        pills = ''.join(f'<button type="button" aria-pressed="{"true" if p == pre else "false"}" style="border:0;border-radius:10px;padding:7px 0;flex:1;font:600 12px \'Open Sans\';background:{("#3a3222" if p == "Home" else "#1f3033") if p == pre else "#16181a"};color:{col if p == pre else "#aab2b8"}">{p}</button>' for p in presets)
        zt += tile(f"""<div class="row">{hd('thermo', n, f'{cur}° · {hum}% · {act}', 'w' if pre == 'Home' else '')}<span class="mid {'gold' if pre == 'Home' else 'teal'}" style="font-size:22px">{pre}</span></div>
          <div style="display:flex;gap:5px;margin-top:12px">{pills}</div>
          {track}
          <div class="grow"></div><div class="why" style="margin-top:8px">{why}</div>""", '', n)
    feats = [
        ('Quick room response', True, '8 fast entries · 5 quick returns', 'Wakes a zone the moment a room is entered'),
        ('Presets follow the house', True, 'Guest presets on', 'Home / Away / Sleep follow house state and occupancy'),
        ('Empty-zone setback', True, '1 sweep today', 'Sets an empty zone to Away after 5 min'),
        ('Pre-arrival', True, '1 borrow, returned', 'Conditions a zone before someone gets home'),
        ('Pre-cool (energy)', True, '40% likely · −2° · off-season', 'Cools ahead of the peak on sunny days'),
        ('AC nudge', True, '0 today · 0 resets', 'Eases the AC when a zone overshoots'),
        ('AC ease-off at peak', True, '1.5 kWh avoided this cycle', 'Backs the AC off when power is expensive'),
        ('Keep my changes', False, '2 manual changes today', 'Off: URA restores its preset after a grace period'),
        ('Fan assist', True, 'idle', 'Runs room fans before the AC'),
        ('Solar covers', True, 'summer only', 'Closes covers against afternoon sun'),
    ]
    fgrid = ''.join(f"""<div style="padding:11px 12px;border-radius:14px;background:#16181a;display:flex;flex-direction:column;gap:4px">
        <div class="row"><span class="sm" style="font-weight:600">{a}</span>{sw(b)}</div><div class="xs teal">{c}</div><div class="xs dim">{d}</div></div>""" for a, b, c, d in feats)
    features = tile(f"""<div class="row">{hd('auto', 'What URA does for comfort', '10 behaviours | 9 on')}<span class="xs dim">Away delay 5 min · entry wait 3 min · return window 10 min</span></div>
      <div style="display:grid;grid-template-columns:repeat(5,1fr);gap:8px;margin-top:12px" class="grow">{fgrid}</div>""", 'grid-column:1/4', 'Features')
    saved = tile(f"""{hd('leaf', 'Saved by climate', 'AC ease-off | rough estimate', 'g')}
      <div style="display:flex;gap:16px;margin-top:12px"><div><div class="mid green">$0.13</div><div class="xs dim">this cycle</div></div><div><div class="mid">$0.65</div><div class="xs dim">lifetime</div></div></div>
      <div class="sm dim" style="margin-top:8px">1.5 kWh avoided this cycle · 6.7 kWh in 30 days</div>
      <div class="grow"></div><div class="xs dim">Winter: little to ease. Summer is where this pays.</div>""", '', 'Saved')
    body = f"""<div style="display:flex;flex-direction:column;height:100%;gap:12px">
      <div class="row" style="padding:2px 4px 0"><div><div style="font-size:28px;font-weight:300">Climate</div><div class="s" style="font-size:14px">Winter · heat-cool ranges · zones run on presets, not set points</div></div><div class="sm teal">Rooms holding HVAC: Guest Bedroom 1, Kitchen, Living Room</div></div>
      <div style="display:grid;grid-template-columns:1fr 1fr 1fr 270px;grid-template-rows:250px 1fr;gap:12px;flex-grow:1;min-height:0">{zt}{saved}{features}
        {tile(hd('hand', 'Manual changes', 'Guard | watching', 'o') + '<div class="grow"></div><div class="mid">2</div><div class="xs dim" style="margin-top:4px">today, both Upstairs · none fought back</div><div class="li" style="margin-top:10px"><span class="xs">Keep my changes</span>' + sw(False) + '</div>', '', 'Manual')}
      </div>
    </div>"""
    page('Climate2.dc.html', 'ura-v9 B2 · Climate', 'Climate2.dc.html', body)

# ======================= ENERGY (vertical, deep) =======================
def series(d, n=48):
    out = []
    last = 0
    for i in range(n):
        if str(i) in d: last = d[str(i)]
        out.append(last if str(i) in d or i < max(int(k) for k in d) else None)
    return out

def chart(lines, w, h, ymax, ylab, now_i=25, n=48, bands=True, fills=()):
    """lines: [(values, color, kind)] kind=line|area|dash ; values length n with None gaps."""
    out = []
    if bands:
        for a, b in [(10, 18), (34, 42)]:
            out.append(f'<rect x="{w*a/n:.1f}" y="0" width="{w*(b-a)/n:.1f}" height="{h}" fill="#b9853f" opacity=".08"/>')
    for g in range(1, 4):
        out.append(f'<line x1="0" x2="{w}" y1="{h*g/4:.0f}" y2="{h*g/4:.0f}" stroke="#2b2f33"/>')
        out.append(f'<text x="4" y="{h*g/4-4:.0f}" fill="#5b6166" font-size="10" font-family="Open Sans">{ymax*(4-g)/4:g}{ylab}</text>')
    for vals, col, kind in lines:
        pts = [(w * i / (n - 1), h - h * v / ymax) for i, v in enumerate(vals) if v is not None]
        if not pts: continue
        d = 'M' + ' L'.join(f'{x:.1f} {y:.1f}' for x, y in pts)
        if kind == 'area':
            out.append(f'<path d="{d} L{pts[-1][0]:.1f} {h} L{pts[0][0]:.1f} {h} Z" fill="{col}" opacity=".22"/>')
            out.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="2"/>')
        elif kind == 'dash':
            out.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="1.6" stroke-dasharray="4 4"/>')
        elif kind == 'step':
            ds = f'M{pts[0][0]:.1f} {pts[0][1]:.1f}' + ''.join(f' H{x:.1f} V{y:.1f}' for x, y in pts[1:])
            out.append(f'<path d="{ds}" fill="none" stroke="{col}" stroke-width="2" stroke-dasharray="6 3"/>')
        else:
            out.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="2"/>')
    x = w * now_i / (n - 1)
    out.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="0" y2="{h}" stroke="#eceff1" stroke-opacity=".35" stroke-dasharray="2 3"/>')
    ticks = ''.join(f'<text x="{min(max(w*hh/24, 10), w-10):.1f}" y="{h+16}" fill="#8a9299" font-size="11" text-anchor="middle" font-family="Open Sans">{hh:02d}</text>' for hh in (0, 6, 12, 18, 24))
    return f'<svg width="{w}" height="{h+20}" viewBox="0 0 {w} {h+20}" aria-hidden="true">{"".join(out)}{ticks}</svg>'

def legend(items):
    return '<div style="display:flex;gap:14px;flex-wrap:wrap">' + ''.join(
        f'<span class="xs dim" style="display:inline-flex;align-items:center;gap:6px"><span style="width:14px;height:3px;border-radius:2px;background:{c}"></span>{t}</span>' for t, c in items) + '</div>'

def energy():
    H = json.load(open(os.path.join(os.path.dirname(__file__), 'hist_1205.json')))
    sol = series(H['sensor.envoy_482543015950_production_ct_power'])
    L = H['sensor.span_panel_current_power']; Rr = H['sensor.span_panel_current_power_2']
    house = [round((L.get(str(i), 0) + Rr.get(str(i), 0)) / 1000, 2) if str(i) in L else None for i in range(48)]
    soc = series(H['sensor.envoy_482543015950_battery']); res = series(H['sensor.envoy_482543015950_reserve_battery_level'])
    fc = [None] * 48
    for t, p50, p10 in H['solcast']:
        hh, mm = int(t[:2]), int(t[3:]); fc[hh * 2 + mm // 30] = p50
    for i in range(48):
        if sol[i] is None and i < 26: sol[i] = 0
    # planned SOC ahead (illustrative from plan: hold 20 to 14:30, charge to 60 by 17:00, drain to drain-target 20 by 21:00, hold)
    plan = [None] * 48
    for i, v in [(25, 21.5), (29, 22), (34, 60), (42, 24), (47, 22)]:
        plan[i] = v
    # fill linear
    idx = [i for i, v in enumerate(plan) if v is not None]
    for a, b in zip(idx, idx[1:]):
        for i in range(a + 1, b): plan[i] = plan[a] + (plan[b] - plan[a]) * (i - a) / (b - a)

    sec = lambda t, sub: f'<div class="row" style="padding:18px 4px 2px"><div><div style="font-size:22px;font-weight:300">{t}</div><div class="xs dim">{sub}</div></div></div>'

    posture = tile(f"""<div class="row"><div class="cap">Energy posture · 12:37</div><div style="display:flex;gap:6px">{chip('grid', 'Grid connected', 'teal')}{chip('pulse', 'Situation normal', 'teal')}{chip('storm', 'No storm hold', 'teal')}</div></div>
      <div style="font-size:27px;font-weight:300;line-height:1.35;margin-top:10px">Solar is carrying the house. The battery drained for this morning’s peak and is refilling from the sun; at 2:30 PM URA tops it up from the grid to 60% so the 5–9 PM peak runs on stored power.</div>
      <div style="display:flex;gap:28px;margin-top:16px">
        <div><div class="xs dim">Now</div><div class="mid">4.3¢ <span class="u">off-peak</span></div></div>
        <div><div class="xs dim">Next</div><div class="mid">5 PM <span class="u">mid-peak 8.6¢</span></div></div>
        <div><div class="xs dim">Saved today</div><div class="mid green">$1.87</div></div>
        <div><div class="xs dim">This cycle</div><div class="mid">$39.43 <span class="u">saved · $41 spent</span></div></div>
        <div><div class="xs dim">Bill forecast</div><div class="mid">$136.59</div></div></div>""", 'background:linear-gradient(135deg,#1d3a3d 0%,#1f2224 65%);padding:22px', 'Posture')

    flow = f"""<svg width="1150" height="128" viewBox="0 0 1150 128" aria-hidden="true">
      <defs><marker id="ah" markerWidth="8" markerHeight="8" refX="6" refY="4" orient="auto"><path d="M0 0L8 4L0 8z" fill="#5fc4cf"/></marker></defs>
      {''.join(f'<g><rect x="{x}" y="50" width="150" height="70" rx="16" fill="#16181a" stroke="{c}" stroke-opacity=".5"/><text x="{x+75}" y="78" fill="#eceff1" font-size="14" font-weight="600" text-anchor="middle" font-family="Open Sans">{t}</text><text x="{x+75}" y="100" fill="{c}" font-size="13" text-anchor="middle" font-family="Open Sans">{v}</text></g>' for x, t, v, c in [(0, 'Solar', '5.6 kW', '#e9b85c'), (250, 'Battery', '22% · −0.4 kW', GREEN), (500, 'House', '6.4 kW', '#eceff1'), (750, 'Grid', '+0.1 kW import', TEAL), (1000, 'EV', 'idle', '#8a9299')])}
      <path d="M150 85 H245" stroke="#e9b85c" stroke-width="3" marker-end="url(#ah)"/><path d="M400 85 H495" stroke="{GREEN}" stroke-width="3" marker-end="url(#ah)"/>
      <path d="M745 85 H655" stroke="{TEAL}" stroke-width="2" stroke-dasharray="4 4" marker-end="url(#ah)"/><path d="M75 50 Q 300 0 570 48" stroke="#e9b85c" stroke-width="3" fill="none" marker-end="url(#ah)"/>
      <path d="M995 85 H655" stroke="#3a3f44" stroke-width="2" stroke-dasharray="2 6"/>
      <text x="320" y="18" fill="#8a9299" font-size="11" font-family="Open Sans">solar → house direct</text></svg>"""
    flows = tile(f"""{hd('swap', 'Power right now', 'Envoy + SPAN | live')}<div style="margin-top:6px">{flow}</div>""", 'grid-column:1/-1', 'Flow')

    ch1 = tile(f"""<div class="row">{hd('chart', 'Solar vs house · today', 'kW | 30-min')}{legend([('Solar actual', '#e9b85c'), ('Forecast (Solcast)', '#e9b85c80'), ('House draw', '#eceff1')])}</div>
      <div style="margin-top:12px">{chart([(fc, '#e9b85c', 'dash'), (sol, '#e9b85c', 'area'), (house, '#eceff1', 'line')], 680, 170, 10, ' kW')}</div>
      <div class="why" style="margin-top:6px">Running ahead of a moderate forecast; 52 kWh expected, 85 kWh tomorrow (excellent).</div>""", 'grid-column:1/3', 'Solar chart')
    ch2 = tile(f"""<div class="row">{hd('battery', 'Battery today + plan', '% | reserve floor', 'g')}{legend([('Charge', GREEN), ('Reserve URA set', TEAL), ('Plan', '#7cc68d80')])}</div>
      <div style="margin-top:12px">{chart([(soc, GREEN, 'area'), (res, TEAL, 'step'), (plan, '#7cc68d', 'dash')], 345, 170, 100, '%')}</div>
      <div class="why" style="margin-top:6px">Drained 46→17% across the 5–9 AM peak; reserve walked 46→10→20.</div>""", 'grid-column:3/4', 'SOC chart')

    strat = tile(f"""{hd('battery', 'Battery strategy', 'Self-consumption | hold at reserve', 'g')}
      <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin-top:12px">
        {''.join(f'<div class="li" style="margin:0;flex-direction:column;align-items:flex-start;gap:2px"><span class="xs dim">{a}</span><span style="font-weight:600">{b}</span></div>' for a, b in [('Reserve now', '20% (verified)'), ('Peak buffer', '60% need'), ('Charge window', 'opens 2:30 PM'), ('Tonight’s drain', 'to 20% (moderate sun)'), ('Pre-peak cap', '90%'), ('Fill margin', '1.4×'), ('Arbitrage', '$0.68 today · $12.02 cycle'), ('Efficiency', '85.5% measured'), ('Hardware', 'obeying commands')])}
      </div><div class="why" style="margin-top:10px">Reserve command trail agrees: URA 20 · battery 20 · Enphase cloud 20.</div>""", 'grid-column:1/3', 'Strategy')
    storm = tile(f"""{hd('storm', 'Inclement weather', 'NWS + forecast | clear', 'g')}<div class="mid green" style="margin-top:12px">No hold</div>
      <div class="sm dim" style="margin-top:6px">2 of 2 forecast sources OK · no alerts for the county</div>
      <div class="grow"></div><div class="xs dim">If a storm alert lands, URA holds a reserve (floor 10%) and can pre-charge from the grid.</div>""", '', 'Storm')

    evt = tile(f"""<div class="row">{hd('car', 'EV charging', 'Plan | resting')}<button class="btn t">{ic('plug', 16)} Charge now 30 min</button></div>
      <div style="display:grid;grid-template-columns:1fr 1fr 1.2fr;gap:12px;margin-top:12px">
        <div class="li" style="margin:0;flex-direction:column;align-items:flex-start;gap:4px;position:relative;overflow:hidden"><span class="xs dim">CX-90 · Garage A</span><span class="mid">21%</span><span class="xs dim">180 mi · 110 min to full on L1</span><img src="/_blob/4e0990b4121ac20d312152f5cf1baa51" alt="" style="position:absolute;right:-40px;bottom:-4px;width:170px;opacity:.9"></div>
        <div class="li" style="margin:0;flex-direction:column;align-items:flex-start;gap:4px"><span class="xs dim">Chargers</span><span class="sm">Garage A 0 kW · Garage B 0 kW</span><span class="xs dim">idle</span></div>
        <div class="li" style="margin:0;flex-direction:column;align-items:flex-start;gap:4px"><span class="xs dim">Rules</span><span class="sm">Waits for off-peak · pauses at peak</span><span class="xs dim">EV waits until battery 85% · resumes at 95%</span></div>
      </div>
""", 'grid-column:1/3', 'EV')
    tou = tile(f"""{hd('tag', 'Rates today', 'PEC winter TOU')}<div style="margin-top:14px">{tou_bar(12.6, 360)}</div>
      <div class="sm dim" style="margin-top:8px">Off-peak 4.3¢ · mid-peak 8.6¢ · delivery adds ~4.3¢</div><div class="xs dim">Meter feed down 6 days: billing from URA counters</div>""", '', 'Rates')

    units = [(22, 92, 203), (22, 95, 206), (22, 92, 206), (22, 92, 206), (24, 95, 135), (22, 96, 134), (23, 95, 133), (23, 98, 132)]
    bank = ''.join(f"""<div style="flex:1;padding:10px 8px;border-radius:12px;background:#16181a;text-align:center">
        <div style="height:60px;width:26px;margin:0 auto;border-radius:6px;background:#22262a;position:relative;overflow:hidden"><div style="position:absolute;left:0;right:0;bottom:0;height:{s}%;background:{GREEN}"></div></div>
        <div class="sm" style="margin-top:6px;font-weight:600">{s}%</div><div class="xs dim">health {h}%</div><div class="xs dim">{c} cycles</div></div>""" for s, h, c in units)
    infra_rows = [
        ('grid', 'Utility grid', 'Connected · Enpower says on-grid', 'green'),
        ('panel', 'SPAN panels', 'Left 1.4 kW · right 5.0 kW · main relay closed', 'green'),
        ('sun', 'Envoy + microinverters', 'Online · 5.6 kW · streaming', 'green'),
        ('pulse', 'Emporia mains (cross-check)', '20.8 kWh from grid today', 'green'),
        ('gen', 'Generac 22 kW', 'Stopped · overload fault: service required · Nomic Tue 2 PM', 'orange'),
        ('ups', 'AV closet UPS', 'Online · 100% · load 29%', 'green'),
        ('ups', 'Network UPS (U8)', 'Not reporting (comm lost)', 'orange'),
    ]
    infra = tile(f"""{hd('grid', 'Microgrid health', 'Every box between the street and the outlets', 'o')}
      <div style="display:flex;gap:8px;margin-top:12px">{bank}</div>
      <div style="margin-top:10px">{''.join(f'<div class="li"><span class="row" style="gap:8px;justify-content:flex-start"><span class="{c}">{ic(i, 18)}</span>{a}</span><span class="xs {c if c != "green" else "dim"}">{b}</span></div>' for i, a, b, c in infra_rows)}</div>""", 'grid-column:1/3', 'Infrastructure')
    save = tile(f"""{hd('leaf', 'What URA has saved', 'Peak avoidance + arbitrage', 'g')}
      <div class="big green" style="margin-top:14px">$769.60</div><div class="xs dim">lifetime · $695.71 peak avoidance · $73.89 arbitrage</div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-top:14px">
        <div class="li" style="margin:0;flex-direction:column;align-items:flex-start"><span class="xs dim">This cycle</span><span style="font-weight:600">$39.43</span></div>
        <div class="li" style="margin:0;flex-direction:column;align-items:flex-start"><span class="xs dim">Today</span><span style="font-weight:600">$1.87</span></div>
        <div class="li" style="margin:0;flex-direction:column;align-items:flex-start"><span class="xs dim">kWh moved off-peak</span><span style="font-weight:600">601 this cycle</span></div>
        <div class="li" style="margin:0;flex-direction:column;align-items:flex-start"><span class="xs dim">Tomorrow</span><span style="font-weight:600">$3.54 cost forecast</span></div></div>""", '', 'Savings')
    ctl = [('Smart battery fill', True), ('Grid arbitrage', True), ('EV rate timing', True), ('Pre-cool', True), ('Load shedding', False), ('Grid cap 12 kW', True), ('Summer export', False), ('EV on solar', True), ('Battery-aware EV', True)]
    controls = tile(f"""{hd('auto', 'What URA may do', 'Energy | 7 of 9 on')}
      <div style="display:grid;grid-template-columns:repeat(5,1fr);gap:8px;margin-top:12px">{''.join(f'<div class="li" style="margin:0"><span class="xs">{a}</span>{sw(b)}</div>' for a, b in ctl)}
      <div class="li" style="margin:0"><span class="xs dim">Pre-peak cap 90% · margin 1.4</span></div></div>""", 'grid-column:1/-1', 'Controls')

    body = f"""<div style="display:flex;flex-direction:column;gap:12px">
      {posture}{flows}
      {sec('Graphs', 'Today, 30-minute buckets from the recorder · wall: rendered on open, not live-ticking')}
      <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:12px">{ch1}{ch2}</div>
      {sec('Battery strategy', 'What the battery is doing and why')}
      <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:12px">{strat}{storm}</div>
      {sec('EV charging + rates', '')}
      <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:12px">{evt}{tou}</div>
      {sec('Grid + microgrid', 'Hardware health, top to bottom')}
      <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:12px">{infra}{save}</div>
      {sec('Controls', '')}
      {controls}
    </div>"""
    page('Energy2.dc.html', 'ura-v9 B2 · Energy (scroll)', 'Energy2.dc.html', body, 'padding-bottom:24px', height=2420)

# ======================= PEOPLE =======================
def people():
    P = [('Oji', 'Amboseli, Kenya', 'Amboseli Serena Safari Lodge', '8,957 mi', 'GPS · 92% sure', 'Left 6:05 AM (house went to Guest)', 'Last room: Receiving Room',
          ('warn', 'Cameras tagged “Oji” at Garage A (12:28) and the Living Room (12:35); his phone is in Kenya. Camera matches not trusted.')),
         ('Ezinne', 'Amboseli, Kenya', 'Amboseli Serena Safari Lodge', '8,957 mi', 'GPS · 92% sure', 'Away since 6:05 AM', 'Last room: Guest Bedroom 2', None),
         ('Jaya', 'Austin', 'St. Stephen’s Episcopal School', '11.9 mi', 'Wi-Fi · 90% sure', 'Home briefly 10:50–11:05 (door camera + Bluetooth)', 'Last room: Patio', ('warn', 'Living Room camera tagged “Jaya” at 12:21 while her phone is away. Camera match not trusted.')),
         ('Ziri', 'Austin', 'Carothers Dormitory', '16.6 mi', 'Wi-Fi · 90% sure', 'Away since 6:05 AM', 'Last room: Jaya Bedroom', None)]
    cards = ''
    for n, city, place, dist, src, when, last, flag in P:
        f = (f'<div style="margin-top:8px;padding:8px 10px;border-radius:10px;background:rgba(200,116,12,.15);color:{ORANGE}" class="xs">{flag[1]}</div>' if flag else '')
        cards += tile(f"""<div class="row"><div class="row" style="gap:10px"><div style="width:44px;height:44px;border-radius:50%;background:#1f2225;display:flex;align-items:center;justify-content:center;color:#aab2b8;font-weight:600">{n[0]}</div>
              <div><div class="t" style="font-size:17px">{n}</div><div class="xs dim">{src}</div></div></div><span class="xs dim">{dist}</span></div>
          <div style="margin-top:12px" class="row"><span style="color:{TEAL}">{ic('pin', 18)}</span><div style="flex:1"><div class="sm" style="font-weight:600">{place}</div><div class="xs dim">{city}</div></div></div>
          <div class="xs dim" style="margin-top:10px">{when}</div><div class="xs dim">{last}</div>{f}""", '', n)
    hero = tile(f"""<div class="row"><div><div style="font-size:28px;font-weight:300">People</div><div class="s" style="font-size:14px">1 inside · 4 residents out · Guest mode since 6:05 AM · <span class="gold">places shown on Oji’s account only; other accounts and kiosks see “Away”</span></div></div><button class="btn t">{ic('user', 16)} Guest left</button></div>
      <div style="font-size:19px;font-weight:300;line-height:1.4;margin-top:8px">One person is home, recognised by face but not a resident. Oji and Ezinne are in Kenya; Jaya is at school; Ziri is at the dorm.</div>""",
                'grid-column:1/-1;background:linear-gradient(135deg,#2e2a20,#1e1f1f 70%)', 'Census')
    ev = [('in', '10:50', 'Jaya', 'front door camera'), ('out', '10:32', 'Oji?', 'Garage A camera'), ('in', '11:28', 'Oji?', 'Garage A camera'), ('in', '12:31', 'unidentified', 'Garage A doorbell'), ('out', '12:28', 'Oji?', 'Garage A camera')]
    trail = tile(f"""{hd('pulse', 'Evidence trail', 'How URA knows | summary')}
      <div style="display:grid;grid-template-columns:1fr 1fr 1fr 1fr;gap:6px;margin-top:12px">
        {''.join(f'<div class="li" style="margin:0;flex-direction:column;align-items:flex-start;gap:2px"><span class="xs dim">{a}</span><span style="font-weight:600" class="{c}">{b}</span></div>' for a, b, c in [('Phones', '4 of 4 away', ''), ('Bluetooth proxies', '57 of 62 up', ''), ('Cameras', '19 of 19 up', 'green'), ('Headcount', 'low confidence', 'orange')])}
      </div>
      <div class="cap" style="margin-top:12px">Door crossings today · 4 in, 5 out</div>
      <div style="display:flex;gap:6px;margin-top:6px">{''.join(f'<div class="li" style="margin:0;flex:1;flex-direction:column;align-items:flex-start;gap:2px"><span class="xs {"teal" if d == "in" else "dim"}">{d} · {t}</span><span class="sm" style="font-weight:600">{w}</span><span class="xs dim">{s}</span></div>' for d, t, w, s in ev)}</div>
      <div class="why" style="margin-top:10px">Where signals disagree, URA trusts phones over camera names. Full trail on the v8 People console.</div>""", 'grid-column:1/-1', 'Trail')
    body = f"""<div style="display:grid;grid-template-columns:repeat(4,1fr);grid-template-rows:auto 1fr auto;gap:10px;height:100%">{hero}{cards}{trail}</div>"""
    page('People2.dc.html', 'ura-v9 B2 · People', 'People2.dc.html', body)

if __name__ == '__main__':
    rooms_page('Rooms2.dc.html'); rooms_page('Rooms2Sheet.dc.html', sheet=True); climate(); energy(); people()
    cv = json.load(open(os.path.join(OUT, 'canvas.json')))
    # shift existing boards down to make room for draft 2 at the top
    for k, b in cv['boards'].items():
        b['y'] += 3260
    for k, n in cv['notes'].items():
        n['y'] += 3260
    for k, nt in list(cv['notes'].items()):
        if k == 't1': nt['text'] = 'Draft 1 · direction B · v8 recreated'
    new = [('Rooms2.dc.html', 'B2 · Rooms: v8 chips, tap for quick controls', 0, 0, 720), ('Rooms2Sheet.dc.html', 'B2 · Rooms: Kitchen quick sheet open', 1360, 0, 720),
           ('Climate2.dc.html', 'B2 · Climate: presets + ranges, what URA does, savings', 0, 860, 720), ('People2.dc.html', 'B2 · People: where everyone is + evidence trail', 1360, 860, 720),
           ('Energy2.dc.html', 'B2 · Energy: vertical scroll, deep', 2720, 0, 2420)]
    for f, t, x, y, h in new:
        cv['boards'][f] = {'x': x, 'y': y, 'w': 1280, 'h': h, 'title': t + ' (live 12:37)'}
    cv['order'] = [n[0] for n in new] + [o for o in cv['order'] if o not in [n[0] for n in new]]
    cv['notes']['t3'] = {'x': 0, 'y': -300, 'text': 'Draft 2 · operator feedback 12-05 · Home, Actions, Security unchanged from draft 1', 'kind': 'title1', 'maxW': 4000}
    json.dump(cv, open(os.path.join(OUT, 'canvas.json'), 'w'))
    print('ok')
