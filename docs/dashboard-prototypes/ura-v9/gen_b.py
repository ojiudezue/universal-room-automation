# Generator for ura-v9 direction B prototypes (v8 recreation pass). Live values 2026-12-05 ~12:00 CST.
import os, json
OUT = os.path.join(os.path.dirname(__file__), 'project')

TEAL, GOLD, GREEN, ORANGE, RED, DIM, TXT = '#5fc4cf', '#eac578', '#7cc68d', '#f0a35a', '#e5645a', '#8a9299', '#eceff1'

I = {  # 24px stroke icons
 'home': '<path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
 'power': '<path d="M12 3v8"/><path d="M6.3 6.6a8 8 0 1 0 11.4 0"/>',
 'door': '<path d="M5 21V4a1 1 0 0 1 1-1h12a1 1 0 0 1 1 1v17"/><path d="M3 21h18"/><circle cx="15" cy="12" r=".8"/>',
 'thermo': '<path d="M14 14.8V5a2 2 0 0 0-4 0v9.8a4 4 0 1 0 4 0z"/>',
 'bolt': '<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>',
 'shield': '<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/>',
 'users': '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20v-1a5 5 0 0 1 5-5h3a5 5 0 0 1 5 5v1"/><path d="M16 4.6a3.5 3.5 0 0 1 0 6.8"/><path d="M18.5 14.2A5 5 0 0 1 21.5 19v1"/>',
 'lock': '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
 'unlock': '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 7.6-1.8"/>',
 'garage': '<path d="M3 21V9l9-6 9 6v12"/><path d="M7 21v-9h10v9"/><path d="M7 15h10"/><path d="M7 18h10"/>',
 'blinds': '<rect x="4" y="3" width="16" height="18" rx="1"/><path d="M4 8h16"/><path d="M4 13h16"/><path d="M12 13v4"/>',
 'bulb': '<path d="M9 18h6"/><path d="M10 21h4"/><path d="M12 3a6 6 0 0 0-4 10.5V16h8v-2.5A6 6 0 0 0 12 3z"/>',
 'fan': '<circle cx="12" cy="12" r="2"/><path d="M12 10c0-4 1-7 4-7s3 4-2 7"/><path d="M14 12c4 0 7 1 7 4s-4 3-7-2"/><path d="M12 14c0 4-1 7-4 7s-3-4 2-7"/><path d="M10 12c-4 0-7-1-7-4s4-3 7 2"/>',
 'moon': '<path d="M20 14A8 8 0 1 1 10 4a6 6 0 0 0 10 10z"/>',
 'sun': '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
 'cloud': '<path d="M7 18a4.5 4.5 0 0 1-.4-9A6 6 0 0 1 18 8.5a4.5 4.5 0 0 1-.5 9.5z"/>',
 'car': '<path d="M5 17h14v-5l-2-5H7l-2 5z"/><circle cx="8" cy="17" r="1.8"/><circle cx="16" cy="17" r="1.8"/><path d="M5 12h14"/>',
 'battery': '<rect x="3" y="7" width="16" height="10" rx="2"/><path d="M21 11v2"/><path d="M6 10v4"/>',
 'tag': '<path d="M3 12V4a1 1 0 0 1 1-1h8l9 9-9 9z"/><circle cx="7.5" cy="7.5" r="1"/>',
 'plug': '<path d="M9 2v6M15 2v6"/><path d="M6 8h12v4a6 6 0 0 1-12 0z"/><path d="M12 18v4"/>',
 'drop': '<path d="M12 3s6 6.5 6 11a6 6 0 0 1-12 0c0-4.5 6-11 6-11z"/>',
 'camera': '<path d="M3 8a2 2 0 0 1 2-2h2l2-2h6l2 2h2a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><circle cx="12" cy="13" r="3.5"/>',
 'bell': '<path d="M6 16V11a6 6 0 0 1 12 0v5l2 2H4z"/><path d="M10 21h4"/>',
 'clock': '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
 'user': '<circle cx="12" cy="8" r="4"/><path d="M4 21v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v1"/>',
 'eye': '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
 'sofa': '<path d="M4 11V8a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v3"/><path d="M2 13a2 2 0 0 1 4 0v2h12v-2a2 2 0 0 1 4 0v5H2z"/><path d="M5 18v2M19 18v2"/>',
 'leaf': '<path d="M5 19c0-9 6-14 15-14 0 9-5 15-14 15"/><path d="M5 19l7-7"/>',
 'storm': '<path d="M7 15a4.5 4.5 0 0 1-.4-9A6 6 0 0 1 18 5.5a4.5 4.5 0 0 1 .5 9"/><path d="M13 12l-3 5h4l-3 5"/>',
 'music': '<path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/>',
 'flame': '<path d="M12 3c1 4 6 6 6 11a6 6 0 0 1-12 0c0-3 2-4 2-7 2 1 3 2 4 4 1-3 0-6 0-8z"/>',
 'snow': '<path d="M12 2v20M4 6l16 12M20 6L4 18"/>',
 'auto': '<path d="M4 12a8 8 0 0 1 14-5.3L20 9"/><path d="M20 4v5h-5"/><path d="M20 12a8 8 0 0 1-14 5.3L4 15"/><path d="M4 20v-5h5"/>',
 'off': '<circle cx="12" cy="12" r="8"/><path d="M6.5 6.5l11 11"/>',
 'arrow': '<path d="M5 12h14"/><path d="M13 6l6 6-6 6"/>',
 'pulse': '<path d="M3 12h4l3-7 4 14 3-7h4"/>',
}

def ic(name, size=20, color='currentColor', sw=1.8):
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="{sw}" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{I[name]}</svg>')

CSS = """
body{margin:0;background:#121415}
a{color:#5fc4cf;text-decoration:none}
.pg{width:1280px;height:720px;box-sizing:border-box;display:flex;color:#eceff1;font-family:'Open Sans',system-ui,sans-serif;font-variant-numeric:tabular-nums;overflow:hidden;position:relative;
 background:radial-gradient(620px 420px at 0% 0%,rgba(46,120,126,.30),transparent 70%),radial-gradient(560px 380px at 100% 100%,rgba(150,96,40,.20),transparent 70%),#121415}
.rail{width:64px;flex-shrink:0;display:flex;flex-direction:column;align-items:center;gap:10px;padding-top:22px}
.rail a{width:44px;height:44px;border-radius:12px;display:flex;align-items:center;justify-content:center;color:#7c858c}
.rail a[aria-current]{color:#121415;background:#5fc4cf}
.main{flex-grow:1;padding:16px 16px 16px 4px;box-sizing:border-box;min-width:0}
.tile{position:relative;overflow:hidden;border-radius:18px;background:linear-gradient(165deg,#272a2d 0%,#1d1f21 100%);border:1px solid rgba(255,255,255,.04);padding:18px;box-sizing:border-box;display:flex;flex-direction:column;min-width:0}
.hd{display:flex;gap:12px;align-items:center;position:relative;z-index:1}
.chip{width:40px;height:40px;border-radius:12px;background:#16181a;display:flex;align-items:center;justify-content:center;color:#5fc4cf;flex-shrink:0}
.chip.w{color:#eac578}.chip.g{color:#7cc68d}.chip.o{color:#f0a35a}.chip.d{color:#7c858c}
.t{font-size:15px;font-weight:600;line-height:1.2}
.s{font-size:12px;color:#8a9299;margin-top:2px;line-height:1.3}
.big{font-size:40px;font-weight:300;line-height:1}
.big sup,.mid sup{font-size:.4em;color:#8a9299;font-weight:400;margin-left:2px;vertical-align:.9em}
.mid{font-size:28px;font-weight:300;line-height:1.05}
.u{font-size:15px;color:#8a9299;font-weight:400;margin-left:3px}
.why{font-size:12.5px;color:#5fc4cf;line-height:1.45;position:relative;z-index:1}
.dim{color:#8a9299}.gold{color:#eac578}.green{color:#7cc68d}.orange{color:#f0a35a}.red{color:#e5645a}.teal{color:#5fc4cf}
.sm{font-size:12px}.xs{font-size:11px}
.grow{flex-grow:1}
.row{display:flex;align-items:center;justify-content:space-between;gap:8px}
.rb{width:52px;height:52px;border-radius:15px;border:0;background:rgba(14,15,16,.78);color:#eceff1;display:flex;align-items:center;justify-content:center;flex-shrink:0;cursor:pointer}
.rb.on{background:#5fc4cf;color:#121415}
.pill{display:inline-flex;gap:4px;background:rgba(14,15,16,.7);border-radius:999px;padding:4px}
.pill button{border:0;border-radius:999px;padding:9px 15px;min-height:40px;font:600 13px 'Open Sans',sans-serif;background:transparent;color:#aab2b8;cursor:pointer}
.pill button[aria-pressed=true]{background:#5fc4cf;color:#121415}
.sw{width:38px;height:22px;border-radius:11px;background:#3a3f44;position:relative;flex-shrink:0}
.sw::after{content:'';position:absolute;left:3px;top:3px;width:16px;height:16px;border-radius:50%;background:#8a9299}
.sw.on{background:#2c6268}.sw.on::after{left:19px;background:#5fc4cf}
.li{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:9px 12px;border-radius:12px;background:#16181a;font-size:13px}
.li+.li{margin-top:6px}
.btn{border:0;border-radius:12px;padding:10px 14px;min-height:40px;font:600 13px 'Open Sans',sans-serif;background:#16181a;color:#eceff1;cursor:pointer;display:inline-flex;gap:8px;align-items:center}
.btn.t{background:#1f3033;color:#5fc4cf}
.cap{font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:#7c858c;font-weight:600}
.sq{width:40px;height:40px;border-radius:11px;background:#16181a;display:flex;align-items:center;justify-content:center;color:#aab2b8}
.sq.on{background:#1f3033;color:#5fc4cf}
"""

NAV = [('Home.dc.html', 'Home', 'home'), ('Actions.dc.html', 'Quick actions', 'power'), ('Rooms.dc.html', 'Rooms', 'door'),
       ('Climate.dc.html', 'Climate', 'thermo'), ('Energy.dc.html', 'Energy', 'bolt'), ('Security.dc.html', 'Security', 'shield'),
       ('People.dc.html', 'People', 'users')]

CUR = ' aria-current="page"'
def page(fname, title, active, body, main_style='', height=720):
    rail = ''.join(
        f'<a href="{h}" aria-label="{l}"{CUR if h == active else ""}>{ic(i, 22, sw=1.9)}</a>' for h, l, i in NAV)
    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{title}</title>
<script src="./support.js"></script>
</head>
<body>
<x-dc>
<helmet>
<link href="https://fonts.googleapis.com/css2?family=Open+Sans:wght@300;400;600;700&amp;display=swap" rel="stylesheet">
<style>{CSS}</style>
</helmet>
<div class="pg" style="height:{height}px">
  <nav class="rail" aria-label="Dashboard sections">{rail}</nav>
  <main class="main" style="{main_style}">
{body}
  </main>
</div>
</x-dc>
<script type="text/x-dc" data-dc-script data-props='{{"$preview":{{"width":1280,"height":{height}}}}}'>
class Component extends DCLogic {{ renderVals() {{ return {{}}; }} }}
</script>
</body>
</html>
"""
    open(os.path.join(OUT, fname), 'w').write(html)

def hd(icon, title, sub, cls=''):
    return f'<div class="hd"><div class="chip {cls}">{ic(icon)}</div><div><div class="t">{title}</div><div class="s">{sub}</div></div></div>'

def tile(inner, style='', label=''):
    return f'<section class="tile" aria-label="{label}" style="{style}">{inner}</section>'

def sw(on): return f'<span class="sw{" on" if on else ""}" role="switch" aria-checked="{"true" if on else "false"}"></span>'

# ---------------- illustrations ----------------
def pendant(on, w=150, h=150, glow=GOLD):
    cone = (f'<defs><linearGradient id="cg{w}{h}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff3d6" stop-opacity=".55"/>'
            f'<stop offset="1" stop-color="#fff3d6" stop-opacity="0"/></linearGradient></defs>'
            f'<path d="M{w/2-28} {h*0.47} L{w/2-70} {h} L{w/2+70} {h} L{w/2+28} {h*0.47} Z" fill="url(#cg{w}{h})"/>') if on else ''
    bulb = f'<ellipse cx="{w/2}" cy="{h*0.47}" rx="26" ry="4" fill="{"#fff6df" if on else "#3a3f44"}"/>'
    return (f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" aria-hidden="true">{cone}'
            f'<line x1="{w/2}" y1="0" x2="{w/2}" y2="{h*0.24}" stroke="#555b61" stroke-width="1.5"/>'
            f'<path d="M{w/2-6} {h*0.24} h12 l22 {h*0.22} h-56 z" fill="{"#c9ccce" if on else "#5b6166"}"/>{bulb}</svg>')

def car_svg(w=230, charging=False, plug=True):
    port = (f'<circle cx="62" cy="66" r="15" fill="{GREEN}" opacity=".25"/><circle cx="62" cy="66" r="7" fill="{GREEN}"/>' if charging
            else '<circle cx="62" cy="66" r="6" fill="#3a3f44"/>')
    cable = '<path d="M0 104 C 30 104, 40 80, 62 70" stroke="#3a3f44" stroke-width="3" fill="none"/>' if plug else ''
    return (f'<svg width="{w}" height="{int(w*0.52)}" viewBox="0 0 230 120" aria-hidden="true">{cable}'
            '<path d="M40 96 L46 60 Q52 38 80 32 L150 26 Q190 26 206 44 L222 70 L224 96 Z" fill="#2b2f33"/>'
            '<path d="M84 38 L150 32 Q178 32 192 46 L198 56 L88 58 Z" fill="#15181b"/>'
            '<rect x="196" y="62" width="24" height="7" rx="3" fill="#7a1f1f"/>'
            '<path d="M40 96 L224 96" stroke="#16181a" stroke-width="2"/>'
            '<circle cx="88" cy="98" r="17" fill="#121416" stroke="#4b5157" stroke-width="4"/>'
            f'<circle cx="190" cy="98" r="17" fill="#121416" stroke="#4b5157" stroke-width="4"/>{port}</svg>')

def garage_svg(open_frac=0.0, w=120, h=96):
    slats = ''.join(f'<rect x="12" y="{20 + i*13}" width="{w-24}" height="10" rx="2" fill="#3a3f44"/>' for i in range(5) if 20 + i*13 > 20 + open_frac*65)
    return (f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" aria-hidden="true"><path d="M4 {h-2} V18 L{w/2} 4 L{w-4} 18 V{h-2}" fill="none" stroke="#4b5157" stroke-width="3"/>'
            f'<rect x="12" y="20" width="{w-24}" height="{h-24}" fill="#121416"/>{slats}</svg>')

def lock_svg(state, w=54):
    col = {'locked': GREEN, 'unlocked': ORANGE, 'unknown': DIM, 'offline': DIM}[state]
    shackle = 'M17 26V17a10 10 0 0 1 20 0v9' if state == 'locked' else 'M17 26V17a10 10 0 0 1 19-4'
    return (f'<svg width="{w}" height="{w}" viewBox="0 0 54 54" aria-hidden="true"><path d="{shackle}" fill="none" stroke="{col}" stroke-width="4" stroke-linecap="round"/>'
            f'<rect x="10" y="25" width="34" height="24" rx="6" fill="#2b2f33" stroke="{col}" stroke-width="2"/><circle cx="27" cy="37" r="3.5" fill="{col}"/></svg>')

def vslider(frac, h=230, label_top='', label_bot='', knob=True, color=TEAL, w=56):
    fill_h = max(6, int(h * frac))
    ticks = ''.join(f'<line x1="{w-14}" y1="{int(h*i/8)}" x2="{w-8}" y2="{int(h*i/8)}" stroke="#3a3f44" stroke-width="1.5"/>' for i in range(9))
    k = f'<circle cx="18" cy="{h-fill_h}" r="11" fill="#fff"/>' if knob else ''
    return (f'<svg width="{w}" height="{h+12}" viewBox="0 -6 {w} {h+12}" aria-hidden="true">{ticks}<rect x="12" y="0" width="12" height="{h}" rx="6" fill="#16181a"/>'
            f'<rect x="12" y="{h-fill_h}" width="12" height="{fill_h}" rx="6" fill="{color}"/>{k}</svg>')

def curve(points, w, h, now_x=None, color=TEAL, ymax=None, fill_id='cv'):
    ymax = ymax or max(p for p in points) or 1
    n = len(points) - 1
    xy = [(w * i / n, h - (h - 6) * p / ymax) for i, p in enumerate(points)]
    d = f'M{xy[0][0]:.1f} {xy[0][1]:.1f}'
    for (x0, y0), (x1, y1) in zip(xy, xy[1:]):
        cx = (x0 + x1) / 2
        d += f' C{cx:.1f} {y0:.1f} {cx:.1f} {y1:.1f} {x1:.1f} {y1:.1f}'
    area = d + f' L{w} {h} L0 {h} Z'
    dot = ''
    if now_x is not None:
        # interpolate y at now_x
        i = min(int(now_x / w * n), n - 1); f = now_x / w * n - i
        y = xy[i][1] + (xy[i + 1][1] - xy[i][1]) * f
        dot = f'<line x1="{now_x}" y1="0" x2="{now_x}" y2="{h}" stroke="#eceff1" stroke-opacity=".25" stroke-dasharray="2 3"/><circle cx="{now_x}" cy="{y:.1f}" r="5" fill="#eceff1"/>'
    return (f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" aria-hidden="true"><defs><linearGradient id="{fill_id}" x1="0" y1="0" x2="0" y2="1">'
            f'<stop offset="0" stop-color="{color}" stop-opacity=".45"/><stop offset="1" stop-color="{color}" stop-opacity="0"/></linearGradient></defs>'
            f'<path d="{area}" fill="url(#{fill_id})"/><path d="{d}" fill="none" stroke="{color}" stroke-width="2.5"/>{dot}</svg>')

def tou_bar(now_h=12.0, w=300):
    segs = [(0, 5, '#3a6b52'), (5, 9, '#b9853f'), (9, 17, '#3a6b52'), (17, 21, '#b9853f'), (21, 24, '#3a6b52')]
    rects = ''.join(f'<rect x="{w*a/24+1:.1f}" y="10" width="{w*(b-a)/24-2:.1f}" height="8" rx="4" fill="{c}"/>' for a, b, c in segs)
    dots = ''.join(f'<circle cx="{w*i/48:.1f}" cy="32" r="1.6" fill="{"#8a9299" if i % 12 == 0 else "#3a3f44"}"/>' for i in range(49))
    labels = ''.join(f'<text x="{min(max(w*i/24, 8), w-8):.1f}" y="50" fill="#8a9299" font-size="11" text-anchor="middle" font-family="Open Sans">{i:02d}</text>' for i in (0, 6, 12, 18, 24))
    x = w * now_h / 24
    return (f'<svg width="{w}" height="54" viewBox="0 0 {w} 54" aria-hidden="true">{rects}<rect x="{x-2:.1f}" y="2" width="4" height="24" rx="2" fill="#eceff1"/>{dots}{labels}</svg>')

def room_scene(kind, w, h, lit=False):
    """Stylised room renders — placeholders for the real photo set (§6.3)."""
    sky = '#2a3440' if kind == 'day' else '#111827'
    lamp_glow = (f'<radialGradient id="lg{kind}" cx="50%" cy="0%" r="70%"><stop offset="0" stop-color="#ffe2a8" stop-opacity=".35"/><stop offset="1" stop-color="#ffe2a8" stop-opacity="0"/></radialGradient>')
    if kind in ('day', 'living'):
        return (f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" aria-hidden="true" style="position:absolute;left:0;top:0">'
                f'<defs><linearGradient id="wall" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#2b2e31"/><stop offset="1" stop-color="#1c1e20"/></linearGradient>'
                f'<linearGradient id="win" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#8fa4b5"/><stop offset="1" stop-color="#55677a"/></linearGradient>'
                f'<radialGradient id="day" cx="70%" cy="30%" r="60%"><stop offset="0" stop-color="#cfe3f0" stop-opacity=".18"/><stop offset="1" stop-color="#cfe3f0" stop-opacity="0"/></radialGradient>{lamp_glow}</defs>'
                f'<rect width="{w}" height="{h}" fill="url(#wall)"/>'
                f'<rect x="{w*0.52}" y="{h*0.12}" width="{w*0.36}" height="{h*0.46}" rx="4" fill="url(#win)" opacity=".55"/>'
                f'<path d="M{w*0.58} {h*0.30} q20 -16 40 0 q16 -10 30 4 q14 2 10 12 h-86 q-6 -12 6 -16z" fill="#c4d1db" opacity=".45"/>'
                f'<line x1="{w*0.70}" y1="{h*0.12}" x2="{w*0.70}" y2="{h*0.58}" stroke="#2b2e31" stroke-width="4"/>'
                f'<rect width="{w}" height="{h}" fill="url(#day)"/>'
                f'<rect x="0" y="{h*0.74}" width="{w}" height="{h*0.26}" fill="#161719"/>'
                f'<rect x="{w*0.14}" y="{h*0.56}" width="{w*0.56}" height="{h*0.14}" rx="14" fill="#9a9ea2"/>'
                f'<rect x="{w*0.12}" y="{h*0.64}" width="{w*0.60}" height="{h*0.11}" rx="12" fill="#b4b8bb"/>'
                f'<rect x="{w*0.18}" y="{h*0.52}" width="{w*0.11}" height="{h*0.09}" rx="8" fill="#c8cbcd"/>'
                f'<rect x="{w*0.52}" y="{h*0.52}" width="{w*0.11}" height="{h*0.09}" rx="8" fill="#c8cbcd"/>'
                f'<rect x="{w*0.15}" y="{h*0.75}" width="5" height="{h*0.05}" fill="#6b4f35"/><rect x="{w*0.68}" y="{h*0.75}" width="5" height="{h*0.05}" fill="#6b4f35"/>'
                f'<ellipse cx="{w*0.44}" cy="{h*0.80}" rx="{w*0.15}" ry="10" fill="#8a6a48"/>'
                f'<rect x="{w*0.43}" y="{h*0.80}" width="5" height="{h*0.08}" fill="#6b4f35"/>'
                f'<rect x="{w*0.40}" y="{h*0.765}" width="16" height="12" rx="3" fill="#e9e7e2"/>'
                f'<path d="M{w*0.86} {h*0.75} q-30 -60 -6 -120 q10 40 6 120z M{w*0.86} {h*0.75} q20 -50 40 -90 q-6 50 -40 90z M{w*0.86} {h*0.75} q-46 -30 -60 -70 q40 18 60 70z" fill="#3f6b45"/>'
                f'<rect x="{w*0.82}" y="{h*0.74}" width="{w*0.08}" height="{h*0.08}" rx="4" fill="#2b2e31"/>'
                f'</svg>')
    # bedroom
    glow = f'<rect width="{w}" height="{h}" fill="url(#lg{kind})"/>' if lit else ''
    return (f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" aria-hidden="true" style="position:absolute;left:0;top:0">'
            f'<defs><linearGradient id="bw" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#2a2d30"/><stop offset="1" stop-color="#1b1d1f"/></linearGradient>{lamp_glow}'
            f'<radialGradient id="dl" cx="85%" cy="25%" r="55%"><stop offset="0" stop-color="#d9e6ef" stop-opacity=".16"/><stop offset="1" stop-color="#d9e6ef" stop-opacity="0"/></radialGradient></defs>'
            f'<rect width="{w}" height="{h}" fill="url(#bw)"/><rect width="{w}" height="{h}" fill="url(#dl)"/>{glow}'
            f'<rect x="{w*0.70}" y="{h*0.10}" width="{w*0.22}" height="{h*0.40}" rx="3" fill="#6f8293" opacity=".45"/>'
            f'<rect x="0" y="{h*0.76}" width="{w}" height="{h*0.24}" fill="#151618"/>'
            f'<rect x="{w*0.20}" y="{h*0.46}" width="{w*0.60}" height="{h*0.16}" rx="10" fill="#3a3e42"/>'
            f'<rect x="{w*0.16}" y="{h*0.60}" width="{w*0.68}" height="{h*0.16}" rx="10" fill="#c9cccf"/>'
            f'<rect x="{w*0.16}" y="{h*0.68}" width="{w*0.68}" height="{h*0.08}" rx="6" fill="#8d9296"/>'
            f'<rect x="{w*0.24}" y="{h*0.55}" width="{w*0.14}" height="{h*0.07}" rx="8" fill="#e4e6e8"/><rect x="{w*0.42}" y="{h*0.55}" width="{w*0.14}" height="{h*0.07}" rx="8" fill="#e4e6e8"/>'
            f'<rect x="{w*0.05}" y="{h*0.64}" width="{w*0.08}" height="{h*0.12}" rx="3" fill="#7a5b3e"/>'
            f'<path d="M{w*0.09} {h*0.64} v-{h*0.12} l-{w*0.03} -{h*0.05}" stroke="#555b61" stroke-width="2" fill="none"/>'
            f'<path d="M{w*0.045} {h*0.47} h{w*0.06} l-{w*0.01} -{h*0.03} h-{w*0.04} z" fill="{"#f1dfb6" if lit else "#4b5157"}"/>'
            f'</svg>')

X5_SVG = ('<svg width="150" height="56" viewBox="0 0 230 86" aria-hidden="true"><path d="M20 70 L26 42 Q32 26 58 22 L140 16 Q176 16 192 32 L210 54 L212 70 Z" fill="none" stroke="#5b6166" stroke-width="2.5" stroke-dasharray="6 5"/>'
          '<circle cx="62" cy="72" r="13" fill="none" stroke="#5b6166" stroke-width="2.5" stroke-dasharray="4 4"/><circle cx="172" cy="72" r="13" fill="none" stroke="#5b6166" stroke-width="2.5" stroke-dasharray="4 4"/></svg>')
X5_SMALL = X5_SVG.replace('width="150" height="56"', 'width="64" height="24"')
def x5_row(compact=False):
    txt = 'not connected yet' if compact else 'Not connected yet · placeholder'
    return (f'<div style="display:flex;align-items:center;gap:10px;padding:8px 10px;border-radius:12px;border:1px dashed #3a3f44;background:rgba(22,24,26,.6)">'
            f'<div style="flex-shrink:0;opacity:.8">{X5_SMALL if compact else X5_SVG}</div>'
            f'<div><div class="sm" style="font-weight:600">BMW X5</div><div class="xs dim">{txt}</div></div></div>')

CX90_IMG = '/_blob/d32d17fc6b61e15a48c57a7288c0caab'
def car_panel(name, where, val, unit, sub, why='', img=None, imgw=150, pad=12):
    sil = X5_SVG.replace('width="150" height="56"', 'width="%d" height="%d"' % (imgw, int(imgw * .37)))
    art = (f'<img src="{img}" alt="" style="position:absolute;right:-{imgw//5}px;bottom:4px;width:{imgw}px">' if img
           else f'<div style="position:absolute;right:-6px;bottom:6px;opacity:.75">{sil}</div>')
    dim = '' if img else ' dim'
    return (f'<div style="flex:1;min-width:0;position:relative;overflow:hidden;border-radius:14px;background:#16181a;padding:{pad}px;display:flex;flex-direction:column;gap:2px">'
            f'<div class="xs dim">{name} · {where}</div><div class="mid{dim}">{val}<span class="u">{unit}</span></div>'
            f'<div class="xs dim" style="position:relative;z-index:1">{sub}</div>'
            + (f'<div class="xs teal" style="position:relative;z-index:1;max-width:60%">{why}</div>' if why else '') + f'{art}</div>')

# ======================= HOME (direction B) =======================
def home():
    hero = f"""
    <section class="tile" aria-label="The house right now" style="grid-row:1/3;padding:26px;justify-content:space-between">
      <img src="/_blob/6e00cd64c65b26a143a4078df96cb5c8" alt="" style="position:absolute;left:0;top:0;width:100%;height:62%;object-fit:cover;object-position:40% 50%">
      <div style="position:absolute;inset:0;background:linear-gradient(180deg,rgba(18,20,21,.35) 0%,rgba(18,20,21,0) 25%,rgba(18,20,21,0) 40%,rgba(29,31,33,1) 62%,rgba(29,31,33,1) 100%)"></div>
      <div style="position:relative">
        <div style="font-size:60px;font-weight:300;line-height:1">12:00</div>
        <div class="s" style="font-size:14px;margin-top:6px;color:#dfe3e6">Saturday 5 December · 80° partly cloudy · sunset 5:33</div>
      </div>
      <div style="position:relative;display:flex;flex-direction:column;gap:14px">
        <div class="cap" style="color:#eac578">Guest mode · since 6:05 AM</div>
        <div style="font-size:22px;font-weight:300;line-height:1.35">A guest is home and the family is out. Guest Bedroom 1 is the only room in use, so URA has set the other two zones back.</div>
        <div class="why">Battery recharges from 2:30 PM so the 5 PM peak runs on stored power.</div>
        <div role="group" aria-label="House mode" class="pill" style="width:fit-content">
          <button type="button" aria-pressed="true">Auto</button><button type="button" aria-pressed="false">Sleep</button><button type="button" aria-pressed="false">Guest</button><button type="button" aria-pressed="false" aria-label="Away, hold to confirm">Away</button>
        </div>
        <div style="display:flex;gap:10px" role="group" aria-label="Quick actions">
          <button class="rb" type="button" aria-label="Garage doors">{ic('garage', 22)}</button>
          <button class="rb" type="button" aria-label="Lock all doors">{ic('lock', 22)}</button>
          <button class="rb" type="button" aria-label="Common lights off">{ic('bulb', 22)}</button>
          <button class="rb" type="button" aria-label="Close all blinds">{ic('blinds', 22)}</button>
          <button class="rb" type="button" aria-label="Guest left">{ic('user', 22)}</button>
        </div>
      </div>
    </section>"""
    nxt = [('clock', '2:30 PM', 'Charge to 60%', 'battery, for the peak', 'teal'),
           ('bolt', '5 PM', 'Peak starts', 'EV waits · battery runs', 'teal'),
           ('door', '~2 PM', 'Guest Bedroom 1', 'expected back in use', 'gold'),
           ('thermo', 'Now', '2 zones set back', 'Main + Upstairs are empty', 'teal')]
    strip = ''.join(f"""<div style="flex:1;min-width:0;padding:10px 12px;border-radius:14px;background:#16181a">
        <div class="row" style="justify-content:flex-start;gap:6px;color:{'#eac578' if c == 'gold' else '#5fc4cf'}">{ic(i, 15)}<span class="xs" style="font-weight:700">{t}</span></div>
        <div class="sm" style="font-weight:600;margin-top:5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{a}</div><div class="xs dim" style="margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{b}</div></div>""" for i, t, a, b, c in nxt)
    next_up = tile(f'<div class="row" style="margin-bottom:10px"><div class="cap">Next up · what URA will do</div><div class="xs dim">Guest mode holds until ended</div></div><div style="display:flex;gap:8px">{strip}</div>', 'grid-column:2/5;padding:14px', 'Next up')
    energy = tile(f"""{hd('bolt', 'Energy', 'Off-peak | Holding')}
      <div style="margin-top:16px;display:flex;align-items:flex-end;gap:14px"><div class="big">4.3<sup>¢</sup></div><div class="sm dim" style="padding-bottom:4px">→ 8.6¢ at 5 PM</div></div>
      <div style="margin-top:10px">{tou_bar(12.0, 196)}</div>
      <div class="grow"></div>
      <div class="row"><span class="sm">Spent <b style="font-weight:600">$3.14</b></span><span class="sm green">saved $1.87</span></div><div class="xs dim" style="margin-top:2px">Battery 20%</div>""", '', 'Energy')
    zones = [('Main + Master', 77, 'Away', 'empty'), ('Upstairs', 78, 'Away', 'empty'), ('Back Hall', 76, 'Home', 'Guest Bedroom 1')]
    zrows = ''.join(f'<div class="row" style="padding:7px 0;border-top:1px solid rgba(255,255,255,.05)"><span class="sm">{n}</span><span class="sm"><b style="font-weight:600">{t}°</b> <span class="{"gold" if p == "Home" else "dim"}">{p}</span></span></div>' for n, t, p, _ in zones)
    climate = tile(f"""{hd('thermo', 'Climate', 'Winter | Heat-cool')}
      <div style="margin-top:12px">{zrows}</div><div class="grow"></div>
      <div class="why">Holding Back Hall at Home for the guest; the rest is set back.</div>""", '', 'Climate')
    security = tile(f"""{hd('shield', 'Security', 'Disarmed | Guest home', 'g')}
      <div style="margin-top:16px" class="mid">Nothing open<br><span style="font-size:16px" class="orange">but Patio 5</span></div>
      <div class="grow"></div><div class="sm orange">2 locks not reporting</div>""", '', 'Security')
    people = tile(f"""{hd('users', 'People', 'Guest mode | 1 inside', 'w')}
      <div style="margin-top:16px;display:flex;gap:8px">
        <div style="width:46px;height:46px;border-radius:50%;background:#3a3222;border:2px solid {GOLD};display:flex;align-items:center;justify-content:center;color:{GOLD}">{ic('user', 22)}</div>
        {''.join('<div style="width:46px;height:46px;border-radius:50%;background:#1f2225;display:flex;align-items:center;justify-content:center;color:#5b6166">' + ic('user', 22) + '</div>' for _ in range(4))}
      </div>
      <div class="grow"></div><div class="sm">1 guest home · 4 residents out</div><div class="xs dim" style="margin-top:4px">Names hidden on wall panels in Guest mode</div>""", '', 'People')
    ev = tile(f"""{hd('car', 'Cars', '2 cars | 1 connected')}
      <div style="display:flex;flex-direction:column;gap:8px;margin-top:12px" class="grow">
        {car_panel('CX-90', 'Garage A', '180', 'mi', '21% · fuel 49%', '', CX90_IMG, 110, 10)}
        {car_panel('BMW X5', 'not connected', '—', '', 'placeholder until it’s linked', '', None, 110, 10)}
      </div>""", '', 'Car')
    solar = [0, 0, 0, 0, 0, 0, 0, 0.9, 2.29, 3.4, 4.36, 6.2, 7.75, 8.3, 8.58, 6.0, 2.98, 0.6, 0, 0, 0, 0, 0, 0, 0]
    hrs = ''.join(f'<div style="text-align:center;flex:1"><div class="xs dim">{h}</div><div class="sm" style="font-weight:600">{t}°</div><div class="xs {"teal" if r else "dim"}" style="min-height:14px">{str(r)+"%" if r else ""}</div></div>' for h, t, r in [('2P', 80, 39), ('3P', 81, 0), ('4P', 81, 0), ('5P', 81, 0), ('6P', 80, 0), ('7P', 77, 0)])
    days = ''.join(f'<div class="row xs" style="padding:3px 0;border-top:1px solid rgba(255,255,255,.05)"><span style="width:30px">{d}</span><span class="{c}" style="flex:1">{w}</span><span>{hi}° <span class="dim">{lo}°</span></span></div>' for d, w, c, hi, lo in [('Sun', 'Rain 100%', 'teal', 73, 58), ('Mon', 'Sunny, cold', 'dim', 59, 45)])
    weather = tile(f"""{hd('cloud', 'Weather', 'Feels 84° | humid 71%')}
      <div class="row" style="margin-top:8px;align-items:flex-end"><div class="big" style="font-size:36px">80<sup>°</sup></div><div class="xs dim" style="text-align:right;line-height:1.5">Inside 76.5°<br>Wind 5 mph S</div></div>
      <div style="display:flex;margin-top:8px">{hrs}</div>
      <div style="margin-top:4px">{days}</div>
      <div class="grow"></div><div class="why" style="font-size:11.5px">Sunday’s rain: no storm hold needed.</div>""", '', 'Weather')
    music = tile(f"""<div style="position:absolute;inset:0;background:radial-gradient(120px 120px at 30% 40%,#e7a35a,transparent 70%),radial-gradient(140px 140px at 80% 70%,#4fb3b8,transparent 70%),#22303a"></div>
      <div style="position:relative;margin-top:auto" class="sm">Music</div>""", '', 'Music')
    body = f"""<div style="display:grid;grid-template-columns:452px 1fr 1fr 1fr 44px;grid-template-rows:112px 1fr 1fr;gap:12px;height:100%">
      {hero.replace('grid-row:1/3', 'grid-row:1/4')}
      {next_up}
      {energy.replace('style=""', 'style="grid-column:2;grid-row:2"')}{climate.replace('style=""', 'style="grid-column:3;grid-row:2"')}{security.replace('style=""', 'style="grid-column:4;grid-row:2"')}
      {music.replace('style=""', 'style="grid-column:5;grid-row:2/4"')}
      {people.replace('style=""', 'style="grid-column:2;grid-row:3"')}{ev.replace('style=""', 'style="grid-column:3;grid-row:3"')}{weather.replace('style=""', 'style="grid-column:4;grid-row:3"')}
    </div>"""
    page('Home.dc.html', 'ura-v9 B · Home', 'Home.dc.html', body)

# ======================= QUICK ACTIONS =======================
def actions():
    big = [('garage', 'Garage doors', 'Both closed', ''), ('blinds', 'Patio covers', '1 of 5 open', 'o'), ('bulb', 'Common lights', '26 lights on', 'w'),
           ('lock', 'Doors', '1 unlocked · 2 silent', 'o'), ('user', 'Guest left', 'Ends Guest mode', '')]
    top = ''.join(tile(f"""{hd(i, t, s, c)}<div class="grow"></div><div class="row"><span class="xs dim">Tap to act · hold for detail</span><span class="teal">{ic('arrow', 18)}</span></div>""", '', t) for i, t, s, c in big)
    garage = tile(f"""{hd('garage', 'Garage', 'A + B | Closed')}
      <div style="display:flex;gap:10px;margin-top:14px">
        <div style="flex:1;text-align:center;padding:12px 6px;border-radius:14px;background:#16181a">{garage_svg(0, 96, 78)}<div class="sm" style="margin-top:6px">Garage A</div><div class="xs green">Closed</div></div>
        <div style="flex:1;text-align:center;padding:12px 6px;border-radius:14px;background:#16181a">{garage_svg(0, 96, 78)}<div class="sm" style="margin-top:6px">Garage B</div><div class="xs green">Closed</div></div>
      </div>
      <div class="li" style="margin-top:10px"><span>A remote lockout</span><span class="xs orange">Remotes work</span></div>
      <div class="li"><span>B remote lockout</span><span class="xs orange">Remotes work</span></div>
      <div class="li"><span>Auto lockout at night</span>{sw(False)}</div>
      <div class="grow"></div><div style="display:flex;gap:8px"><button class="btn" style="flex:1">Open both</button><button class="btn" style="flex:1">Close both</button></div>""", 'grid-row:2', 'Garage')
    covers = ''.join(f'<div style="text-align:center"><div style="width:44px;height:58px;border-radius:6px;background:#16181a;margin:0 auto;position:relative;overflow:hidden">'
                     + (''.join(f'<div style="height:5px;margin:4px 5px 0;border-radius:2px;background:#4b5157"></div>' for _ in range(8)) if s == 'closed' else f'<div style="position:absolute;inset:0;background:linear-gradient(180deg,#556779,#2e3a44)"></div><div style="height:6px;margin:3px 5px;border-radius:2px;background:#4b5157;position:relative"></div>')
                     + f'</div><div class="xs" style="margin-top:6px">{n}</div><div class="xs {"orange" if s == "open" else "dim"}">{s.capitalize()}</div></div>'
                     for n, s in [('1', 'closed'), ('2', 'closed'), ('3', 'closed'), ('4', 'closed'), ('5', 'open')])
    patio = tile(f"""{hd('blinds', 'Patio covers', 'Patio | 1 open', 'o')}
      <div style="display:flex;justify-content:space-between;margin-top:18px">{covers}</div>
      <div class="why" style="margin-top:14px">URA closes patio covers for solar heat only in summer.</div>
      <div class="grow"></div><div style="display:flex;gap:8px"><button class="btn" style="flex:1">Open all</button><button class="btn" style="flex:1">Close all</button></div>""", 'grid-row:2', 'Patio')
    doors = tile(f"""{hd('lock', 'Doors', 'Locks | 1 unlocked', 'o')}
      <div style="display:flex;gap:8px;margin-top:14px;justify-content:space-between">
        <div style="text-align:center;flex:1">{lock_svg('unknown')}<div class="xs">Front</div><div class="xs dim">No report</div></div>
        <div style="text-align:center;flex:1">{lock_svg('offline')}<div class="xs">Garage hall</div><div class="xs dim">Offline</div></div>
        <div style="text-align:center;flex:1">{lock_svg('unlocked')}<div class="xs">Master</div><div class="xs orange">Unlocked</div></div>
      </div>
      <div class="li" style="margin-top:12px"><span>Away lock (bedroom)</span>{sw(False)}</div>
      <div class="grow"></div><button class="btn t" style="width:100%;justify-content:center">{ic('lock', 18)} Lock all</button>""", 'grid-row:2', 'Doors')
    lights = tile(f"""{hd('bulb', 'Lights, fans, blinds', 'House | 26 lights on', 'w')}
      <div style="display:flex;justify-content:center;margin-top:-4px">{pendant(True, 160, 110)}</div>
      <button class="btn" style="width:100%;margin-top:8px">{ic('sofa', 18)} Common areas off</button>
      <button class="btn" style="width:100%;margin-top:8px">{ic('power', 18)} Whole house off</button>
      <button class="btn" style="width:100%;margin-top:8px">{ic('blinds', 18)} Close common blinds</button>
      <button class="btn" style="width:100%;margin-top:8px">{ic('blinds', 18)} Close all blinds</button>""", 'grid-row:2', 'Lights')
    body = f"""<div style="display:flex;flex-direction:column;height:100%;gap:12px">
      <div class="row" style="padding:4px 4px 0"><div><div style="font-size:28px;font-weight:300">Quick actions</div><div class="s" style="font-size:14px">Everything v8 put on its first page, one tap each</div></div><div class="sm gold">Guest mode · Away is hidden on this panel</div></div>
      <div style="display:grid;grid-template-columns:repeat(5,1fr);gap:12px;height:132px">{top}</div>
      <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:12px;flex-grow:1">{garage}{patio}{doors}{lights}</div>
    </div>"""
    page('Actions.dc.html', 'ura-v9 B · Quick actions', 'Actions.dc.html', body)

# ======================= ROOMS =======================
def rooms():
    zones = [('Back Hallway', 1, 'Home', True), ('Master Suite', 0, 'Away', False), ('Entertainment', 0, 'Away', False), ('Upstairs', 0, 'Away', False), ('Outside', 0, '—', False)]
    zt = ''.join(f"""<button type="button" aria-pressed="{'true' if i == 0 else 'false'}" style="flex:1;border:0;text-align:left;border-radius:14px;padding:12px 14px;background:{'#332c1f' if o else '#1f2124'};color:#eceff1;font:inherit;cursor:pointer;{'outline:1px solid #6a5630' if o else ''}">
        <div class="row"><span class="sm" style="font-weight:600">{n}</span><span class="xs {'gold' if o else 'dim'}">{c if o else 'empty'}</span></div><div class="xs dim" style="margin-top:4px">HVAC {p}</div></button>""" for i, (n, c, p, o) in enumerate(zones))
    def rc(name, state, temp, chips, why='', occ=False, href=None):
        ch = ''.join(f'<span title="{t}" style="width:30px;height:30px;border-radius:9px;background:{"#3a3222" if on and c == "w" else ("#1f3033" if on else "#16181a")};color:{GOLD if on and c == "w" else (TEAL if on else "#5b6166")};display:inline-flex;align-items:center;justify-content:center">{ic(i, 16)}</span>' for i, t, on, c in chips)
        tag = 'a' if href else 'section'
        hr = f' href="{href}"' if href else ''
        return f"""<{tag}{hr} class="tile" aria-label="{name}" style="padding:14px;color:inherit;{'background:linear-gradient(165deg,#3a3122,#2a241a);border-color:#6a5630' if occ else ''}">
          <div class="row"><span class="sm" style="font-weight:600">{name}</span><span class="xs {'gold' if occ else 'dim'}">{state}</span></div>
          <div class="mid" style="margin-top:4px;font-size:24px">{temp}</div>
          <div class="grow"></div>{f'<div class="xs teal" style="margin-bottom:8px;line-height:1.4">{why}</div>' if why else ''}
          <div style="display:flex;gap:5px">{ch}</div></{tag}>"""
    L = lambda on=False: ('bulb', 'Lights', on, 'w'); F = lambda on=False: ('fan', 'Fan', on, 't'); B = lambda on=False: ('blinds', 'Blinds', on, 't'); A = lambda on=True: ('auto', 'URA automation', on, 't'); M = lambda on=False: ('music', 'Music', on, 't')
    cards = [
        rc('Guest Bedroom 1', 'In use', '76°', [L(), F(), A(False), M()], 'URA automation is off in this room', True, 'RoomGuest1.dc.html'),
        rc('Kitchen', 'Empty', '76°', [L(), A(), M()], 'Back usually ~6 PM'),
        rc('Breakfast Nook', 'Empty', '—', [L(), B(), A()]),
        rc('Dining Room', 'Empty', '—', [L(), A()]),
        rc('Laundry', 'Empty', '—', [L(), F(), A()]),
        rc('Powder', 'Empty', '—', [L(), F(), A()]),
        rc('Garage Hallway', 'Empty', '—', [L(), A()], 'Door lock offline'),
        rc('Kitchen Pantry', 'Empty', '78°', [L(), A()]),
        rc('Butler Pantry', 'Empty', '—', [L(), A()]),
        rc('Guest 1 Closet', 'Empty', '76°', [L(), A()]),
        rc('Staircase', 'Empty', '—', [L(), A()]),
        rc('Breakfast Nook', 'Empty', '—', [L(), B(), A()]).replace('Breakfast Nook','Kitchen Hallway'),
    ]
    body = f"""<div style="display:flex;flex-direction:column;height:100%;gap:12px">
      <div class="row" style="padding:4px 4px 0"><div><div style="font-size:28px;font-weight:300">Rooms</div><div class="s" style="font-size:14px">1 of 47 rooms in use · Guest mode</div></div>
        <div class="row" style="gap:8px"><span class="xs dim">Chips: lights · fan · blinds · URA on · music</span><a class="btn" href="#">All 47 rooms {ic('arrow', 16)}</a></div></div>
      <div style="display:flex;gap:10px" role="group" aria-label="Zones">{zt}</div>
      <div class="cap" style="padding:0 4px">Back Hallway · 16 rooms</div>
      <div style="display:grid;grid-template-columns:repeat(4,1fr);grid-template-rows:repeat(3,1fr);gap:10px;flex-grow:1">{''.join(cards)}</div>
    </div>"""
    page('Rooms.dc.html', 'ura-v9 B · Rooms', 'Rooms.dc.html', body)

def room_guest1():
    hero = f"""<section class="tile" aria-label="Guest Bedroom 1" style="grid-row:1/3;padding:24px;justify-content:space-between">
      {room_scene('bed', 390, 688, lit=False)}
      <div style="position:absolute;inset:0;background:linear-gradient(180deg,rgba(18,20,21,.1) 0%,rgba(18,20,21,0) 40%,rgba(18,20,21,.85) 85%)"></div>
      <div style="position:relative"><a href="Rooms.dc.html" class="sm dim">← Rooms</a><div style="font-size:30px;font-weight:300;margin-top:8px">Guest Bedroom 1</div><div class="sm gold" style="margin-top:4px">In use · motion now · 76°</div></div>
      <div style="position:relative;display:flex;flex-direction:column;gap:12px">
        <div class="why">Held by motion (no phone here: the guest isn’t tracked). Bright daylight, so URA leaves the lights off.</div>
        <div style="display:flex;gap:10px"><button class="rb" aria-label="All lights">{ic('bulb', 22)}</button><button class="rb" aria-label="Night light">{ic('moon', 22)}</button><button class="rb" aria-label="Fan">{ic('fan', 22)}</button><button class="rb" aria-label="Music">{ic('music', 22)}</button></div>
      </div></section>"""
    light = tile(f"""{hd('bulb', 'Ceiling light', 'Guest room | Off', 'd')}<div class="grow" style="display:flex;justify-content:center;align-items:center">{pendant(False, 200, 170)}</div><div class="row"><span class="mid">Off</span><span class="xs dim">tap · hold to dim</span></div>""", '', 'Light')
    bath = tile(f"""{hd('bulb', 'Bath lights', 'Guest bath | Off', 'd')}<div class="grow"></div><div class="mid">Off</div><div class="xs dim" style="margin-top:4px">Overhead · sconce · shower</div>""", '', 'Bath')
    fan = tile(f"""{hd('fan', 'Ceiling fan', 'Guest room | Off', 'd')}<div class="grow"></div><div class="mid">Off</div><div class="why" style="margin-top:6px">Not needed: 76° and 57% humidity are in range.</div>""", '', 'Fan')
    clim = tile(f"""{hd('thermo', 'Climate', 'Back Hall zone | Home')}
      <div style="display:flex;gap:16px;align-items:flex-end;margin-top:10px" class="grow">
        <div>{vslider(0.62, 200, w=58)}</div>
        <div style="padding-bottom:6px"><div class="big">76<sup>°</sup></div><div class="sm dim">range 70–77°</div><div class="sm dim" style="margin-top:8px">Humidity 57%</div></div>
      </div>
      <div style="display:flex;gap:6px;margin-top:10px"><span class="sq on" title="Heat-cool">{ic('auto', 18)}</span><span class="sq" title="Heat">{ic('flame', 18)}</span><span class="sq" title="Cool">{ic('snow', 18)}</span><span class="sq" title="Off">{ic('off', 18)}</span></div>""", 'grid-row:1/3', 'Climate')
    know = tile(f"""{hd('pulse', 'What URA knows', 'Patterns | 7 days')}
      <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-top:14px" class="grow">
        <div class="li" style="flex-direction:column;align-items:flex-start;justify-content:space-between;margin:0"><span class="xs dim">In use this week</span><span class="mid">79%</span></div>
        <div class="li" style="flex-direction:column;align-items:flex-start;justify-content:space-between;margin:0"><span class="xs dim">Expected back</span><span class="mid teal">2 PM</span></div>
        <div class="li" style="flex-direction:column;align-items:flex-start;justify-content:space-between;margin:0"><span class="xs dim">Comfort score</span><span class="mid">91</span></div>
      </div>""", 'grid-column:2/4', 'Patterns')
    ctrl = tile(f"""{hd('auto', 'Room controls', 'URA | Automation off', 'o')}
      <div style="margin-top:12px"><div class="li"><span>URA automation</span>{sw(False)}</div><div class="li"><span>Hold occupied</span>{sw(False)}</div><div class="li"><span>Hold empty</span>{sw(False)}</div><div class="li"><span>Bath fan on humidity</span>{sw(True)}</div></div>""", '', 'Controls')
    body = f"""<div style="display:grid;grid-template-columns:390px 1fr 1fr 1fr;grid-template-rows:1fr 1fr;gap:12px;height:100%">
      {hero}{light}{fan}{clim.replace('grid-row:1/3', 'grid-column:4;grid-row:1/3')}{know}{bath.replace('style=""', 'style="display:none"')}
    </div>"""
    body = body.replace(know, know.replace('grid-column:2/4', 'grid-column:2/3'))
    body = body.replace('{bath', '')
    body = body.replace('</div>\n    ', '</div>\n    ')
    # rebuild cleanly: row2 = know (col2) + ctrl (col3)
    body = f"""<div style="display:grid;grid-template-columns:390px 1fr 1fr 300px;grid-template-rows:1fr 1fr;gap:12px;height:100%">
      {hero}{light}{fan}{clim.replace('grid-row:1/3', 'grid-column:4;grid-row:1/3')}{know.replace('grid-column:2/4', 'grid-column:2/3').replace('repeat(3,1fr)', 'repeat(1,1fr)')}{ctrl}
    </div>"""
    page('RoomGuest1.dc.html', 'ura-v9 B · Guest Bedroom 1', 'Rooms.dc.html', body)

# ======================= CLIMATE =======================
def climate():
    zones = [('Main + Master', 'Entertainment + Master Suite', 77, 68, 80, 'Away', 'Set back: empty since 11:40 (Oji and Ezinne out).', 51),
             ('Upstairs', 'Bedrooms + game room', 78, 68, 80, 'Away', 'Set back: empty since 10:40. 2 manual changes today.', 52),
             ('Back Hall', 'Kitchen + guest wing', 76, 70, 77, 'Home', 'Held at Home: Guest Bedroom 1 is in use.', 54)]
    zt = ''
    for n, sub, cur, lo, hi, pre, why, hum in zones:
        frac = (cur - 60) / 25
        zt += tile(f"""{hd('thermo', n, f'{sub}', 'w' if pre == 'Home' else '')}
          <div style="display:flex;gap:18px;align-items:center;margin-top:8px" class="grow">
            <div>{vslider(frac, 190, w=58, color=GOLD if pre == 'Home' else TEAL)}</div>
            <div><div class="big">{cur}<sup>°</sup></div><div class="sm dim" style="margin-top:6px">range {lo}–{hi}°</div><div class="sm dim">humidity {hum}%</div>
              <div class="sm {'gold' if pre == 'Home' else 'teal'}" style="margin-top:12px;font-weight:600">{pre}</div><div class="xs dim">idle</div></div>
          </div>
          <div class="why" style="min-height:38px;margin-top:8px">{why}</div>
          <div style="display:flex;gap:6px;margin-top:10px"><span class="sq on" title="Heat-cool">{ic('auto', 18)}</span><span class="sq" title="Heat">{ic('flame', 18)}</span><span class="sq" title="Cool">{ic('snow', 18)}</span><span class="sq" title="Off">{ic('off', 18)}</span>
          <span class="grow"></span><span class="btn" style="padding:8px 12px;min-height:40px">Presets</span></div>""", '', n)
    today = tile(f"""{hd('pulse', 'Today', 'HVAC | Advisory')}
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-top:12px">
        {''.join(f'<div class="li" style="margin:0;flex-direction:column;align-items:flex-start;gap:2px"><span class="xs dim">{a}</span><span style="font-weight:600">{b}</span></div>' for a, b in [('Manual changes', '2'), ('Comfort risk', 'Low'), ('AC nudges · resets', '0 · 0'), ('Empty-zone sweeps', '1')])}
      </div>
      <div class="li" style="margin-top:10px"><span>Keep my changes</span>{sw(False)}</div>
      <div class="xs dim" style="margin-top:6px">Guard is watching · pre-arrival idle</div>""", '', 'Today')
    sets = [('Quick room response', True), ('Guest presets', True), ('Auto presets', True), ('AC nudge', True), ('AC ease-off', True), ('Pre-cool', True), ('Empty-zone off', True), ('Zone control', True), ('Fan control', True), ('Pre-arrival', True), ('Solar covers', True)]
    settings = tile(f"""{hd('auto', 'What URA may do', 'Settings | 11 of 11 on')}
      <div style="margin-top:10px;display:grid;grid-template-columns:1fr;gap:0" class="grow">{''.join(f'<div class="row" style="padding:5px 2px;border-top:1px solid rgba(255,255,255,.05)"><span class="sm">{a}</span>{sw(b)}</div>' for a, b in sets[:3])}<div class="xs teal" style="padding-top:6px">+ 8 more, all on</div></div>
      <div class="xs dim">Away delay 5 min · entry wait 3 min · return window 10 min</div>""", '', 'Settings')
    body = f"""<div style="display:flex;flex-direction:column;height:100%;gap:12px">
      <div class="row" style="padding:4px 4px 0"><div><div style="font-size:28px;font-weight:300">Climate</div><div class="s" style="font-size:14px">Winter · URA zone control on · 1 of 3 zones in use</div></div><div class="sm teal">Rooms holding HVAC: Guest Bedroom 1</div></div>
      <div style="display:grid;grid-template-columns:1fr 1fr 1fr 290px;grid-template-rows:minmax(0,1fr);gap:12px;flex-grow:1;min-height:0">{zt}<div style="display:grid;grid-template-rows:auto 1fr;gap:12px">{today}{settings}</div></div>
    </div>"""
    page('Climate.dc.html', 'ura-v9 B · Climate', 'Climate.dc.html', body)

# ======================= ENERGY =======================
def energy():
    hero = tile(f"""<div class="row"><div class="cap">Battery plan · now</div><div class="xs dim">self-consumption</div></div>
      <div style="font-size:25px;font-weight:300;line-height:1.35;margin-top:10px">Holding at 20% through the cheap afternoon. From 2:30 PM URA charges to 60% so the 5–9 PM peak runs on the battery.</div>
      <div class="grow"></div>
      <div class="row" style="margin-top:12px"><span class="why">Tomorrow is sunny (85 kWh forecast), so tonight’s fill stays small.</span><span class="xs dim">Arbitrage saved $0.68 today</span></div>""", 'grid-column:1/3;background:linear-gradient(135deg,#1d3a3d 0%,#1f2224 70%)', 'Battery plan')
    price = tile(f"""{hd('tag', 'Price', 'Off-peak | Today')}
      <div style="display:flex;align-items:flex-end;justify-content:space-between;margin-top:14px"><div class="big">4.3<sup>¢</sup></div><div class="sm" style="text-align:right"><b style="font-weight:600">4.3 – 8.6</b><div class="xs dim">8.7¢ with delivery</div></div></div>
      <div class="grow"></div>{tou_bar(12.0, 246)}""", '', 'Price')
    batt = tile(f"""{hd('battery', 'Battery', '8 units | Holding', 'g')}
      <div style="display:flex;gap:16px;align-items:center;margin-top:6px" class="grow">
        <div style="width:58px;height:150px;border-radius:14px;background:#16181a;position:relative;overflow:hidden"><div style="position:absolute;left:0;right:0;bottom:0;height:20%;background:linear-gradient(0deg,#4f9c63,#7cc68d)"></div><div style="position:absolute;left:0;right:0;bottom:20%;border-top:2px dashed #eceff1;opacity:.5"></div></div>
        <div><div class="big">20<sup>%</sup></div><div class="xs dim" style="margin-top:6px">Reserve 20%</div><div class="xs dim">+0.3 kW</div><div class="xs green" style="margin-top:6px">Sun 2.3 · grid 1.2 kWh</div></div></div>""", '', 'Battery')
    solar = [0, 0, 0, 0, 0, 0, 0, 0.9, 2.29, 3.4, 4.36, 6.2, 7.75, 8.3, 8.58, 6.0, 2.98, 0.6, 0, 0, 0, 0, 0, 0, 0]
    sol = tile(f"""{hd('sun', 'Solar', 'Moderate day | 52 kWh forecast')}
      <div style="display:flex;align-items:flex-end;justify-content:space-between;margin-top:12px"><div class="big">5.2<span class="u">kW</span></div><div class="sm" style="text-align:right">Tomorrow<br><b style="font-weight:600" class="teal">85 kWh</b></div></div>
      <div class="grow"></div><div style="margin:0 -18px -18px">{curve(solar, 300, 80, 150, color='#e9b85c', fill_id='so')}</div>""", '', 'Solar')
    house = tile(f"""{hd('home', 'House draw', 'Now | All circuits')}<div class="grow"></div><div class="big">1.4<span class="u">kW</span></div>
      <div class="sm dim" style="margin-top:6px">Grid cost now $0.00/h</div>""", '', 'House')
    today = tile(f"""{hd('pulse', 'Today', 'Cost | So far')}
      <div style="display:flex;gap:18px;margin-top:14px"><div><div class="mid">$3.14</div><div class="xs dim">cost</div></div><div><div class="mid green">$1.87</div><div class="xs dim">saved</div></div></div>
      <div class="grow"></div><div class="sm dim">From grid 35.7 kWh · to grid 0.2</div><div class="sm" style="margin-top:4px">Bill forecast <b style="font-weight:600">$136.59</b> <span class="dim">· day 11</span></div>""", '', 'Today')
    ev = tile(f"""<div class="row">{hd('car', 'Cars', 'EV plan | waits for off-peak')}<button class="btn t" style="width:fit-content">{ic('plug', 16)} Charge now 30 min</button></div>
      <div style="display:flex;gap:10px;margin-top:12px" class="grow">
        {car_panel('CX-90', 'Garage A', '21', '%', '180 mi · 110 min to full', 'Pauses at peak', CX90_IMG, 200)}
        {car_panel('BMW X5', 'not connected', '—', '', 'placeholder until it’s linked', '', None, 180)}
      </div>""", '', 'EV')
    storm = tile(f"""{hd('storm', 'Storm watch', 'NWS | Clear', 'g')}<div class="grow"></div><div class="mid green">No hold</div><div class="xs dim" style="margin-top:4px">Battery is free to work normally</div>""", '', 'Storm')
    ctl = [('Smart battery fill', True), ('Grid arbitrage', True), ('EV rate timing', True), ('Pre-cool', True), ('Load shedding', False), ('Grid cap', True), ('Summer export', False), ('EV on solar', True), ('Battery-aware EV', True)]
    controls = tile(f"""{hd('auto', 'What URA may do', 'Energy | 7 of 9 on')}
      <div style="display:grid;grid-template-columns:1fr 1fr;column-gap:14px;margin-top:8px">{''.join(f'<div class="row" style="padding:5px 0;border-top:1px solid rgba(255,255,255,.05)"><span class="xs">{a}</span>{sw(b)}</div>' for a, b in ctl)}</div>
      <div class="xs dim" style="margin-top:6px">Pre-peak fill cap 90% · margin 1.4 · efficiency 85.5%</div>""", 'grid-row:2/4', 'Controls')
    body = f"""<div style="display:grid;grid-template-columns:1fr 1fr 1fr 1fr;grid-template-rows:200px 1fr 1fr;gap:12px;height:100%">
      {hero}{price}{batt}
      {sol}{house}{today}{controls.replace('grid-row:2/4', 'grid-column:4;grid-row:2/4')}
      {ev.replace('style=""', 'style="grid-column:1/3"')}{storm}
    </div>"""
    page('Energy.dc.html', 'ura-v9 B · Energy', 'Energy.dc.html', body)

# ======================= SECURITY =======================
def security():
    hero = tile(f"""<div><div style="font-size:28px;font-weight:300">Security</div><div class="s" style="font-size:14px">Disarmed · Guest mode · since 6:05 AM</div></div>
      <div class="grow"></div>
      <div style="font-size:40px;font-weight:300;line-height:1.15">Nothing open<br>but Patio 5.</div>
      <div class="sm orange" style="margin-top:10px">Front door and garage-hall locks aren’t reporting.</div>
      <div class="why" style="margin-top:12px">Last perimeter alert 11:49. No one unidentified outside now; no arrivals expected.</div>
      <div role="group" aria-label="Arm" class="pill" style="margin-top:18px;width:fit-content"><button aria-pressed="true">Disarmed</button><button aria-pressed="false">Arm home</button><button aria-pressed="false" aria-label="Arm away, hold to confirm">Arm away</button></div>""",
                'grid-row:1/3;background:linear-gradient(165deg,#1f2c26,#1b1e1d);padding:24px', 'Status')
    locks = tile(f"""{hd('lock', 'Locks', 'Doors | 1 unlocked', 'o')}
      <div style="display:flex;justify-content:space-between;margin-top:12px">
        <div style="text-align:center">{lock_svg('unknown', 48)}<div class="xs">Front</div><div class="xs dim">no report</div></div>
        <div style="text-align:center">{lock_svg('offline', 48)}<div class="xs">Garage hall</div><div class="xs dim">offline</div></div>
        <div style="text-align:center">{lock_svg('unlocked', 48)}<div class="xs">Master</div><div class="xs orange">unlocked</div></div></div>
      <div class="grow"></div><button class="btn t" style="width:100%;justify-content:center">{ic('lock', 16)} Lock all</button>""", '', 'Locks')
    garages = tile(f"""{hd('garage', 'Garages', 'A + B | Closed', 'g')}
      <div style="display:flex;gap:8px;margin-top:10px"><div style="text-align:center;flex:1">{garage_svg(0, 86, 66)}<div class="xs green">A closed</div></div><div style="text-align:center;flex:1">{garage_svg(0, 86, 66)}<div class="xs green">B closed</div></div></div>
      <div class="grow"></div><div class="li"><span class="xs">Remote lockout</span><span class="xs orange">off · auto off</span></div>""", '', 'Garages')
    openings = tile(f"""{hd('door', 'Openings', 'Doors + windows | 0 open', 'g')}<div class="grow"></div><div class="big">0</div><div class="sm dim" style="margin-top:4px">Patio 5 cover open (not an entry)</div>
      <div class="li" style="margin-top:10px"><span class="xs">HVAC pauses on open window</span>{sw(True)}</div>""", '', 'Openings')
    outside = tile(f"""{hd('eye', 'Outside now', 'Cameras | Tracked')}
      <div style="display:flex;gap:20px;margin-top:14px"><div><div class="mid">0</div><div class="xs dim">people</div></div><div><div class="mid">0</div><div class="xs dim">unknown</div></div><div><div class="mid">0</div><div class="xs dim">expected</div></div></div>
      <div class="grow"></div><div class="xs dim">Water: dry · Safety: normal</div>""", '', 'Outside')
    cams = ''.join(f'<div style="flex:1;border-radius:12px;overflow:hidden;position:relative;background:linear-gradient(160deg,{a},{b});min-height:110px"><div style="position:absolute;left:8px;bottom:6px" class="xs">{n}</div></div>'
                   for n, a, b in [('Entry', '#4a5562', '#22282e'), ('Garage A', '#3d4650', '#1d2226'), ('Back yard', '#4b5a4b', '#1f2620'), ('Front aerial', '#55606b', '#252a30')])
    cameras = tile(f"""<div class="row">{hd('camera', 'Cameras', 'Egress + exterior | 16')}<span class="btn" style="padding:6px 12px">All cameras {ic('arrow', 14)}</span></div><div style="display:flex;gap:8px;margin-top:12px" class="grow">{cams}</div><div class="xs dim" style="margin-top:8px">Interior cameras stay off shared screens</div>""",
                   'grid-column:2/5', 'Cameras')
    body = f"""<div style="display:grid;grid-template-columns:390px 1fr 1fr 1fr;grid-template-rows:1fr 1fr 1fr;gap:12px;height:100%">
      {hero.replace('grid-row:1/3', 'grid-row:1/4')}{locks}{garages}{openings}{outside.replace('style=""', 'style="grid-column:2"')}{cameras.replace('grid-column:2/5', 'grid-column:3/5;grid-row:2/4')}
      {tile(hd('bell', 'Alerts', 'Security + safety | Clear', 'g') + '<div class="grow"></div><div class="mid green">All clear</div><div class="xs dim" style="margin-top:4px">28 notifications today</div>', 'grid-column:2;grid-row:3', 'Alerts')}
    </div>"""
    page('Security.dc.html', 'ura-v9 B · Security', 'Security.dc.html', body)

# ======================= PEOPLE =======================
def people():
    hero = tile(f"""<div><div style="font-size:28px;font-weight:300">People</div><div class="s" style="font-size:14px">Census · 1 in the house</div></div>
      <div class="grow"></div>
      <div style="display:flex;gap:10px;margin-bottom:16px"><div style="width:72px;height:72px;border-radius:50%;background:#3a3222;border:2px solid {GOLD};display:flex;align-items:center;justify-content:center;color:{GOLD}">{ic('user', 34)}</div></div>
      <div style="font-size:34px;font-weight:300;line-height:1.2">One guest is home.<br>All four of you are out.</div>
      <div class="why" style="margin-top:12px">URA switched to Guest mode at 6:05 AM: someone was inside with no resident home. It holds until you end it.</div>
      <div style="display:flex;gap:8px;margin-top:16px"><button class="btn t" style="white-space:nowrap">{ic('user', 16)} Guest left</button><span class="pill"><button aria-pressed="true">Auto</button><button aria-pressed="false">Guest</button><button aria-pressed="false">Vacation</button></span></div>""",
                'grid-row:1/3;padding:24px;background:linear-gradient(165deg,#2e2a20,#1e1f1f)', 'Census')
    def person(n, where, since, zone):
        return tile(f"""<div class="row"><div style="width:52px;height:52px;border-radius:50%;background:#1f2225;display:flex;align-items:center;justify-content:center;color:#8a9299;font-size:18px;font-weight:600">{n[0]}</div><span class="xs dim">{zone}</span></div>
          <div class="grow"></div><div class="mid dim" style="margin-bottom:10px">Out</div><div class="t" style="font-size:17px">{n}</div><div class="sm dim" style="margin-top:2px">{where} · {zone} HVAC set back</div><div class="xs dim" style="margin-top:6px">{since}</div>""", '', n)
    ps = person('Oji', 'Away', 'phone · GPS', 'Main zone') + person('Ezinne', 'Away', 'phone · GPS', 'Main zone') + person('Jaya', 'Away', 'phone · Bluetooth', 'Upstairs') + person('Ziri', 'Away', 'phone · Bluetooth', 'Upstairs')
    sig = tile(f"""{hd('pulse', 'How sure', 'Signals | Agree 50%')}
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-top:12px">
        {''.join(f'<div class="li" style="margin:0;flex-direction:column;align-items:flex-start;gap:2px"><span class="xs dim">{a}</span><span style="font-weight:600" class="{c}">{b}</span></div>' for a, b, c in [('Headcount', 'Unsure', 'orange'), ('Visitors', 'Present', 'gold'), ('Count mismatch', 'No', 'green'), ('Unexpected person', 'No', 'green')])}
      </div><div class="grow"></div><div class="xs dim">Residents tracked 0/4 home · face matches today 1</div>""", 'grid-column:2/4', 'Signals')
    where = tile(f"""{hd('door', 'Where people are', 'Rooms | 1 in use', 'w')}<div class="grow"></div>
      <div class="li"><span>Guest Bedroom 1</span><span class="xs gold">1 · motion</span></div>
      <div class="li"><span>Back Hallway zone</span><span class="xs gold">occupied</span></div>
      <div class="li"><span>Other zones</span><span class="xs dim">empty</span></div>""", 'grid-column:4/6', 'Where')
    body = f"""<div style="display:grid;grid-template-columns:390px 1fr 1fr 1fr 1fr;grid-template-rows:1fr 1fr;gap:12px;height:100%">
      {hero}{ps}{sig}{where}
    </div>"""
    page('People.dc.html', 'ura-v9 B · People', 'People.dc.html', body)

if __name__ == '__main__':
    home(); actions(); rooms(); room_guest1(); climate(); energy(); security(); people()

    
    canvas = {"v": 3, "createdOnFiles": {"v": 1, "at": "2026-12-05T18:20:00Z"}, "title": "ura-v9 dashboard prototypes", "launch": {"view": "canvas"}, "pages": [],
              "boards": {}, "order": [], "notes": {}, "designSystems": []}
    B = [('Home.dc.html', 'B · Home'), ('Actions.dc.html', 'B · Quick actions'), ('Rooms.dc.html', 'B · Rooms'), ('RoomGuest1.dc.html', 'B · Room page: Guest Bedroom 1'),
         ('Climate.dc.html', 'B · Climate'), ('Energy.dc.html', 'B · Energy'), ('Security.dc.html', 'B · Security'), ('People.dc.html', 'B · People')]
    for i, (f, t) in enumerate(B):
        canvas['boards'][f] = {"x": (i % 2) * 1360, "y": (i // 2) * 860, "w": 1280, "h": 720, "title": t + ' (live 12:00, 5 Dec)'}
        canvas['order'].append(f)
    old = [('Main.dc.html', 'Earlier A · Calm Room'), ('Thinking.dc.html', 'Earlier B sketch'), ('RoomJaya.dc.html', 'Earlier room page')]
    for i, (f, t) in enumerate(old):
        canvas['boards'][f] = {"x": i * 1360, "y": 4 * 860 + 300, "w": 1280, "h": 720, "title": t}
        canvas['order'].append(f)
    canvas['notes'] = {"t1": {"x": 0, "y": -300, "text": "ura-v9 · direction B · v8 recreated (replacement pass, before simplification)", "kind": "title1", "maxW": 2640},
                       "t2": {"x": 0, "y": 4 * 860, "text": "Earlier drafts", "kind": "title1", "maxW": 2640}}
    json.dump(canvas, open(os.path.join(OUT, 'canvas.json'), 'w'))
    print('ok')
    