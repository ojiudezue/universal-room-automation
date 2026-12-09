"""Plugin `ura-cards` package: manifest + card templates + `ura-dark` skin, as files and as a ZIP.

Version: derived from the content (§16 rule 4, review B7). `out/native/plugin.lock.json` records the last version and
the sha256 of every file but the manifest; a build whose content differs bumps the patch number and rewrites the lock.
Same content, same version, so the panel is never asked to reinstall identical bytes.
"""
from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

from . import cards as C
from .skin import SKIN, SKIN_KEY

LOCK = Path(__file__).resolve().parent.parent / "out" / "native" / "plugin.lock.json"


def _content(native_to_v9, ha_base):
    specs = C.card_specs(native_to_v9, ha_base)
    out = {"LICENSE": "Apache-2.0\n", f"assets/skins/{SKIN_KEY}.json": json.dumps(SKIN, indent=1, ensure_ascii=False)}
    for k, _, tmpl in specs:
        out[f"assets/cards/{k}.json"] = json.dumps(tmpl, ensure_ascii=False, separators=(",", ":"))
    return specs, out


def content_hash(fs: dict[str, str]) -> str:
    h = hashlib.sha256()
    for name in sorted(fs):
        if name != "kiosk-satellite-plugin.json":
            h.update(name.encode() + b"\0" + fs[name].encode() + b"\0")
    return h.hexdigest()


def resolve_version(chash: str, lock: Path = LOCK) -> tuple[str, bool]:
    """(version, changed). Changed content bumps the lock's patch number; no lock starts at cards.VERSION."""
    try:
        L = json.loads(lock.read_text())
    except (OSError, ValueError):
        return C.VERSION, True
    if L.get("hash") == chash:
        return L["version"], False
    a, b, c = (int(x) for x in L["version"].split("."))
    return f"{a}.{b}.{c + 1}", True


def files(native_to_v9, ha_base, version: str | None = None) -> dict[str, str]:
    specs, out = _content(native_to_v9, ha_base)
    version = version or resolve_version(content_hash(out))[0]
    manifest = {
        "schemaVersion": 1, "apiVersion": 1, "id": C.PLUGIN_ID, "name": "URA cards", "version": version,
        "minAndroidSdk": 24, "minAppVersion": "2026.12.3",
        "description": "Universal Room Automation cards and skin for the native wall dashboard.",
        "author": "URA", "license": "Apache-2.0",
        "capabilities": ["dashboard.card", "dashboard.skin"], "settings": [],
        "dashboard": {
            "cards": [dict(key=k, template=f"cards/{k}.json", **m) for k, m, _ in specs],
            "skins": [{"key": SKIN_KEY, "name": "URA dark", "skin": f"skins/{SKIN_KEY}.json"}],
        },
    }
    out["kiosk-satellite-plugin.json"] = json.dumps(manifest, indent=1, ensure_ascii=False)
    return out


def version_of(fs: dict[str, str]) -> str:
    return json.loads(fs["kiosk-satellite-plugin.json"])["version"]


def write(out_dir: Path, fs: dict[str, str], lock: Path = LOCK) -> Path:
    src = out_dir / "plugin"
    for name, body in fs.items():
        p = src / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    version = version_of(fs)
    for old in out_dir.glob(f"{C.PLUGIN_ID}-*.zip"):
        if old.name != f"{C.PLUGIN_ID}-{version}.zip":
            old.unlink()
    z = out_dir / f"{C.PLUGIN_ID}-{version}.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(fs):
            zi = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))  # stable bytes for a stable hash
            zi.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(zi, fs[name])
    lock.write_text(json.dumps({"version": version, "hash": content_hash(fs)}, indent=1) + "\n")
    return z
