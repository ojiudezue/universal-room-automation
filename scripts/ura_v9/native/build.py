"""Native target of generate.py: model -> plugin files + panel document(s) -> out/native/ (and, with --save, the panel).

Outputs (committed, so tests run with no HA):
  out/native/ura-wall.<panel>.json      the panel document
  out/native/ura-wall-probe.json        popup contents as plain views, for previews
  out/native/plugin/...                 plugin source files; out/native/ura-cards-<ver>.zip
  out/native/v9_ref.json                the v9 paths and entity ids of the same build (drift + hold-map tests)
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import model  # noqa: E402

from . import cards as C  # noqa: E402
from . import emit, plugin  # noqa: E402
from .caps import PANEL_KS_VERSION  # noqa: E402

OUT = HERE.parent / "out" / "native"
ENTITY_RE = re.compile(r"\b(?:sensor|binary_sensor|switch|light|cover|lock|climate|select|number|button|weather|sun|person|fan|media_player|camera|script|input_boolean)\.[a-z0-9_]+\b")


def v9_ref(cfg, used_map):
    paths = sorted({v["path"] for v in cfg["views"]})
    ents = set(used_map) | set(ENTITY_RE.findall(json.dumps(cfg)))
    return {"paths": paths, "entities": sorted(ents)}


def to_png(path: Path):
    """dashboardPreview answers JPEG; keep PNG files as the acceptance artefacts."""
    try:
        from PIL import Image
    except ImportError:
        return path
    im = Image.open(path)
    if im.format != "PNG":
        im.save(path, "PNG")
    return path


def previews(docs, panel):
    from . import push
    pv = OUT / "previews" / ("text" + C._os.environ["URA_KS_TEXT_SCALE_SIM"].replace(".", "") if C._K != 1 else "")
    res = {}
    for d in docs:
        for v in d["views"]:
            p = pv / f"{d['id']}__{v['path']}.png"
            # the first draw after installPlugin can still use the previous templates (seen 12-08): draw twice
            push.preview(d["id"], v["path"], p, panel)
            r = push.preview(d["id"], v["path"], p, panel)
            if "error" in r or r.get("ok") is False:
                res[p.name] = r
                continue
            to_png(p)
            res[p.name] = {"cards": len(r.get("cards", [])), "min_w": min((c["w"] for c in r.get("cards", []) if c["type"].startswith("plugin:")), default=None)}
    return res


def build(R, v9cfg, v9_used, a):
    ver = a.ks_version or PANEL_KS_VERSION[a.panel]
    M = model.build(R, a.panel)
    if R.missing():
        print("NATIVE UNRESOLVED:", R.missing())
        sys.exit(2)
    doc = emit.document(M, ver, in_use_first=a.in_use_first)
    probe = emit.probe_document(M, ver)
    fs = plugin.files(model.NATIVE_TO_V9, emit.HA_BASE)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"ura-wall.{a.panel}.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False))
    (OUT / "ura-wall-probe.json").write_text(json.dumps(probe, indent=1, ensure_ascii=False))
    (OUT / "v9_ref.json").write_text(json.dumps(v9_ref(v9cfg, v9_used), indent=1))
    z = plugin.write(OUT, fs)
    print(f"native: panel={a.panel} ks={ver} views={len(doc['views'])} cards={sum(len(s['cards']) for v in doc['views'] for s in v['sections'])} "
          f"plugin={z.name} ({z.stat().st_size} B) doc={len(json.dumps(doc)) // 1024} KB")
    if a.save:
        from . import push
        res = push.push(z, [doc, probe], C.VERSION, a.panel)
        print("push:", res)
        if "installPlugin" in res and a.preview:
            import time
            time.sleep(10)  # a fresh install keeps drawing the previous templates for a few seconds (12-08)
    if a.preview:
        print("previews:", json.dumps(previews([doc, probe], a.panel), indent=1))
    return doc
