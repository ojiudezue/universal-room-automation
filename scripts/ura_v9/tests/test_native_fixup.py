"""Tier-2 review fix-up for the KS native target (docs/reviews/code-review/ks_native_d1d2_A.md, _B.md).

  .venv-ha/bin/python -m pytest scripts/ura_v9/tests -q
"""
from __future__ import annotations

import datetime as _dt
import json
import re

import pytest

from test_native import DOC, OUT, PROBE, SPECS, walk  # noqa: F401  (also puts scripts/ura_v9 on sys.path)

import model  # noqa: E402
from native import cards as C  # noqa: E402
from native import emit, plugin  # noqa: E402
from native import push as PUSH  # noqa: E402

DOOR_IDS = {"cover.konnected_f0f5bd523b00_garage_door", "cover.ratgdov25i_dbfe2a_door"}


# ------------------------------------------------------------------ A1 doors
def test_door_covers_never_slider_or_one_tap():
    """A garage door / door / gate cover is a state Pill or tile whose tap opens more-info, everywhere it appears."""
    seen = 0
    for doc in (DOC, PROBE):
        for c in walk(doc):
            if c.get("entity") in DOOR_IDS and c.get("type") in ("pill", "tile"):
                seen += 1
                assert c.get("button_type", "state") == "state", c
                assert c.get("tap_action") == {"action": "more-info", "entity": c["entity"]}, c
    assert seen >= 4  # Garage A + B room popups and the Security view


def test_door_classification_uses_device_class_not_name():
    from resolve import DOOR_CLASSES, Resolver
    R = Resolver([{"entity_id": "cover.shade_called_garage_door", "platform": "x", "unique_id": "1"}], [],
                 [{"entity_id": "cover.shade_called_garage_door", "state": "open", "attributes": {"device_class": "shade"}},
                  {"entity_id": "cover.x", "state": "open", "attributes": {"device_class": "garage"}}], [])
    assert R.device_class("cover.shade_called_garage_door") not in DOOR_CLASSES
    assert R.device_class("cover.x") in DOOR_CLASSES


# ------------------------------------------------------------------ A2, A3, A7, A8, A9, B3 (template semantics, string level)
def _tmpl(key):
    return json.dumps(next(t for k, _, t in SPECS if k == key))


def test_needs_checks_guard_null_state():
    s = _tmpl("needs")
    hits = list(re.finditer(r"!contains\(\[[^\]]*\], state\((config\.[a-z]+)\)\)", s))
    assert len(hits) >= 3
    for m in hits:
        assert f"state({m.group(1)}) != null && !contains" in s, m.group(0)


def test_lock_green_only_when_locked():
    s = _tmpl("security")
    assert "== 'locked' ? '#7cc68d'" in s and "== 'closed' ? '#7cc68d'" in s
    assert "'locked' : " not in s  # no branch prints "locked" for a state that is not locked


def test_zone_names_count_from_list_length():
    assert "len((attr(config.entity, 'rooms') ?? [])) == 1 ? 'In use: '" in _tmpl("zone")


def test_countdown_redraws_each_minute_and_no_ring_animation():
    s = _tmpl("room")
    assert "now.minute * 0" in s
    assert '"animate"' not in s


def test_timeout_override_zero_falls_back():
    assert "(num(state(config.timeout_override)) ?? 0) > 0 ?" in _tmpl("room")


def test_names_never_null():
    for k in ("room", "zone", "hvac-zone"):
        assert '"=config.name"' not in _tmpl(k)


def test_storm_none_reads_clear():
    sit = next(c for c in walk(DOC) if c.get("title") == "Situation")
    assert sit["sub_labels"]["none"] == "clear"


# ------------------------------------------------------------------ B5, B7
def test_probe_skips_missing_slug():
    d = emit.probe_document({"rooms": [], "zones": []}, "2026.12.5", room_slugs=("nope",), zone_slug="nope")
    assert d["views"] == []


def test_plugin_version_follows_content(tmp_path):
    fs = plugin.files(model.NATIVE_TO_V9, emit.HA_BASE, version="0.0.0")
    h = plugin.content_hash(fs)
    lock = tmp_path / "lock.json"
    assert plugin.resolve_version(h, lock) == (C.VERSION, True)
    lock.write_text(json.dumps({"version": "0.4.2", "hash": h}))
    assert plugin.resolve_version(h, lock) == ("0.4.2", False)
    assert plugin.resolve_version("other", lock) == ("0.4.3", True)
    committed = json.loads((OUT / "plugin.lock.json").read_text())
    assert committed["hash"] == h, "out/native/plugin.lock.json is stale: rerun generate.py"


# ------------------------------------------------------------------ A11 allowlist + quiet window
def test_allowlist_has_no_screen_or_settings_commands():
    banned = {"setDefaultNativeDashboard", "openNativeDashboard", "closeNativeDashboard", "haNavigate", "loadUrl", "loadStartUrl",
              "reload", "restartApp", "installUpdate", "editNativeDashboard"}
    assert not (banned & PUSH.ALLOWED)
    assert not any(c.startswith("fleet") for c in PUSH.ALLOWED)
    with pytest.raises(PUSH.PushError):
        PUSH.check_command("setDefaultNativeDashboard")
    with pytest.raises(PUSH.PushError):
        PUSH.check_command("dashboardDelete", {"id": "ura-rooms"})
    PUSH.check_command("dashboardDelete", {"id": "ura-wall-probe"})


@pytest.mark.parametrize("t,inside", [("06:54", False), ("06:55", True), ("08:00", True), ("10:39", True), ("10:40", False), ("23:00", False)])
def test_quiet_window(t, inside):
    assert PUSH.in_quiet_window(_dt.time.fromisoformat(t)) is inside


def test_push_margin_before_window():
    assert PUSH.in_quiet_window(_dt.time(6, 50), margin_min=10) is True
    assert PUSH.in_quiet_window(_dt.time(6, 40), margin_min=10) is False


# ------------------------------------------------------------------ A6, B1, B2 push with a fake panel
class FakeKS:
    def __init__(self, version=None, enabled=False, fail=()):
        self.version, self.enabled, self.fail, self.calls = version, enabled, set(fail), []

    def __call__(self, cmd, body=None, panel="master", check_window=True):
        assert check_window is False  # the window is checked once, at push start
        self.calls.append(cmd)
        if cmd in self.fail:
            return {"ok": False, "error": f"{cmd} broke"}
        if cmd == "listPlugins":
            return {"ok": True, "data": [{"id": "ura-cards", "version": self.version, "enabled": self.enabled}] if self.version else []}
        if cmd == "dashboardList":
            return {"ok": True, "data": [{"id": "ura-wall"}]}
        return {"ok": True, "data": {}}


DOCS = [{"id": "ura-wall", "title": "URA wall"}, {"id": "ura-wall-probe", "title": "probe"}]


@pytest.fixture
def zipf(tmp_path, monkeypatch):
    monkeypatch.setattr(PUSH, "in_quiet_window", lambda *a, **k: False)
    return _pkg(tmp_path, keys=())  # a real package with no cards: the registry check passes on any panel


def test_push_installs_then_skips_when_unchanged(zipf):
    ks = FakeKS()
    PUSH.push(zipf, DOCS, "0.4.0", _call=ks)
    assert ks.calls[:3] == ["listPlugins", "installPlugin", "enablePlugin"]
    assert ks.calls.count("dashboardPut") == 2 and "dashboardCreate" in ks.calls
    ks2 = FakeKS(version="0.4.0", enabled=True)
    out = PUSH.push(zipf, DOCS, "0.4.0", _call=ks2)
    assert "installPlugin" not in ks2.calls and out["plugin"].startswith("unchanged")


def test_push_reinstalls_when_disabled_or_other_version(zipf):
    PUSH.push(zipf, DOCS, "0.4.0", _call=FakeKS())
    for ks in (FakeKS(version="0.4.0", enabled=False), FakeKS(version="0.3.0", enabled=True)):
        PUSH.push(zipf, DOCS, "0.4.0", _call=ks)
        assert "installPlugin" in ks.calls and "enablePlugin" in ks.calls


@pytest.mark.parametrize("bad", ["installPlugin", "enablePlugin"])
def test_push_plugin_failure_saves_no_document_and_no_hash(zipf, bad):
    PUSH.push(zipf, DOCS, "0.4.0", _call=FakeKS())  # a good push first: its hash must be forgotten on failure
    ks = FakeKS(fail={bad})
    with pytest.raises(PUSH.PushError):
        PUSH.push(zipf, DOCS, "0.4.1", _call=ks)
    assert "dashboardPut" not in ks.calls
    assert not (zipf.parent / ".pushed_plugin_master").exists()


@pytest.mark.parametrize("bad", ["dashboardPut", "dashboardCreate"])
def test_push_document_failure_raises(zipf, bad):
    with pytest.raises(PUSH.PushError):
        PUSH.push(zipf, DOCS, "0.4.0", _call=FakeKS(fail={bad}))


def test_push_refuses_in_quiet_window(tmp_path, monkeypatch):
    monkeypatch.setattr(PUSH, "in_quiet_window", lambda *a, **k: True)
    z = _pkg(tmp_path)
    ks = FakeKS()
    with pytest.raises(PUSH.PushError):
        PUSH.push(z, DOCS, "0.4.0", _call=ks)
    assert ks.calls == []


def test_force_plugin_reinstalls(zipf):
    PUSH.push(zipf, DOCS, "0.4.0", _call=FakeKS())
    ks = FakeKS(version="0.4.0", enabled=True)
    PUSH.push(zipf, DOCS, "0.4.0", force_plugin=True, _call=ks)
    assert "installPlugin" in ks.calls


# ------------------------------------------------------------------ 12-22 panel card registry lost kpi
def _pkg(tmp_path, keys=("kpi", "room")):
    import io
    import json as _j
    import zipfile as _z
    buf = io.BytesIO()
    with _z.ZipFile(buf, "w") as z:
        z.writestr("kiosk-satellite-plugin.json", _j.dumps({"id": "ura-cards", "dashboard": {"cards": [{"key": k} for k in keys]}}))
    p = tmp_path / "pkg.zip"
    p.write_bytes(buf.getvalue())
    return p


class RegistryKS(FakeKS):
    def __init__(self, registered, **kw):
        super().__init__(**kw)
        self.registered = registered

    def __call__(self, cmd, body=None, panel="master", check_window=True):
        if cmd == "dashboardPluginCards":
            self.calls.append(cmd)
            return {"ok": True, "data": [{"type": t} for t in self.registered]}
        return super().__call__(cmd, body, panel, check_window)


def test_push_refuses_when_registry_lacks_a_declared_card(tmp_path, monkeypatch):
    monkeypatch.setattr(PUSH, "in_quiet_window", lambda *a, **k: False)
    z = _pkg(tmp_path)
    ks = RegistryKS(["plugin:ura-cards/room"], version="0.4.4", enabled=True)
    with pytest.raises(PUSH.PushError, match="plugin:ura-cards/kpi"):
        PUSH.push(z, DOCS, "0.4.4", _call=ks)
    assert "dashboardPut" not in ks.calls


def test_push_saves_when_registry_has_every_card(tmp_path, monkeypatch):
    monkeypatch.setattr(PUSH, "in_quiet_window", lambda *a, **k: False)
    z = _pkg(tmp_path)
    ks = RegistryKS(["plugin:ura-cards/room", "plugin:ura-cards/kpi", "plugin:other/x"])
    PUSH.push(z, DOCS, "0.4.4", _call=ks)
    assert ks.calls.count("dashboardPut") == 2


def test_manifest_card_types_of_the_real_package():
    z = sorted((PUSH.Path(PUSH.__file__).resolve().parents[1] / "out" / "native").glob("ura-cards-*.zip"))[-1]
    types = PUSH.manifest_card_types(z.read_bytes())
    assert "plugin:ura-cards/kpi" in types and len(types) == 13


def test_push_skips_install_when_panel_has_the_same_bytes_without_hash_file(tmp_path, monkeypatch):
    import hashlib
    monkeypatch.setattr(PUSH, "in_quiet_window", lambda *a, **k: False)
    z = _pkg(tmp_path, keys=())
    sha = hashlib.sha256(z.read_bytes()).hexdigest()

    class ShaKS(FakeKS):
        def __call__(self, cmd, body=None, panel="master", check_window=True):
            if cmd == "listPlugins":
                self.calls.append(cmd)
                return {"ok": True, "data": [{"id": "ura-cards", "version": "0.4.4", "enabled": True, "sha256": sha}]}
            return super().__call__(cmd, body, panel, check_window)

    ks = ShaKS()
    assert not (tmp_path / ".pushed_plugin_master").exists()
    out = PUSH.push(z, DOCS, "0.4.4", _call=ks)
    assert "installPlugin" not in ks.calls and out["plugin"].startswith("unchanged")
    ks2 = ShaKS()
    PUSH.push(z, DOCS, "0.4.5", _call=ks2)  # other version: install
    assert "installPlugin" in ks2.calls
