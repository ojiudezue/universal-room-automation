"""Plugin `ura-cards` package: manifest + card templates + `ura-dark` skin, as files and as a ZIP."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

from . import cards as C
from .skin import SKIN, SKIN_KEY


def files(native_to_v9, ha_base) -> dict[str, str]:
    specs = C.card_specs(native_to_v9, ha_base)
    manifest = {
        "schemaVersion": 1, "apiVersion": 1, "id": C.PLUGIN_ID, "name": "URA cards", "version": C.VERSION,
        "minAndroidSdk": 24, "minAppVersion": "2026.12.3",
        "description": "Universal Room Automation cards and skin for the native wall dashboard.",
        "author": "URA", "license": "Apache-2.0",
        "capabilities": ["dashboard.card", "dashboard.skin"], "settings": [],
        "dashboard": {
            "cards": [dict(key=k, template=f"cards/{k}.json", **m) for k, m, _ in specs],
            "skins": [{"key": SKIN_KEY, "name": "URA dark", "skin": f"skins/{SKIN_KEY}.json"}],
        },
    }
    out = {"kiosk-satellite-plugin.json": json.dumps(manifest, indent=1, ensure_ascii=False), "LICENSE": "Apache-2.0\n",
           f"assets/skins/{SKIN_KEY}.json": json.dumps(SKIN, indent=1, ensure_ascii=False)}
    for k, _, tmpl in specs:
        out[f"assets/cards/{k}.json"] = json.dumps(tmpl, ensure_ascii=False, separators=(",", ":"))
    return out


def write(out_dir: Path, fs: dict[str, str]) -> Path:
    src = out_dir / "plugin"
    for name, body in fs.items():
        p = src / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    z = out_dir / f"{C.PLUGIN_ID}-{C.VERSION}.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(fs):
            zi = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))  # stable bytes for a stable hash
            zi.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(zi, fs[name])
    return z
