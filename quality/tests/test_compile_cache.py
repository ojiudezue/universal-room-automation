"""_compile_cache: a re-import after a same-size, same-mtime source edit runs the NEW code.

This is the staleness case .pyc mtime validation gets wrong; the cache keys on content.
"""
from __future__ import annotations

import importlib
import importlib._bootstrap_external as _bx
import os
import sys

import pytest

import _compile_cache as cc

# Under the kill switch the cache is deliberately off: the behaviour tests do not apply.
_OFF = not cc._INSTALLED
_skip_off = pytest.mark.skipif(_OFF, reason="URA_NO_COMPILE_CACHE=1")


def _fresh_import(name):
    sys.modules.pop(name, None)
    importlib.invalidate_caches()
    return importlib.import_module(name)


@_skip_off
def test_same_size_same_mtime_edit_is_not_served_stale(tmp_path, monkeypatch):
    assert _bx.SourceLoader.source_to_code is cc._cached_source_to_code  # installed
    mod = tmp_path / "ura_cc_probe_mod.py"
    mod.write_text("VALUE = 1\n")
    st = os.stat(mod)
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(sys, "dont_write_bytecode", True)  # no .pyc: isolate the cache
    try:
        assert _fresh_import("ura_cc_probe_mod").VALUE == 1
        mod.write_text("VALUE = 2\n")  # same size
        os.utime(mod, ns=(st.st_atime_ns, st.st_mtime_ns))  # same mtime
        assert _fresh_import("ura_cc_probe_mod").VALUE == 2
    finally:
        sys.modules.pop("ura_cc_probe_mod", None)


@_skip_off
def test_unchanged_reimport_is_a_cache_hit(tmp_path, monkeypatch):
    mod = tmp_path / "ura_cc_probe_hit.py"
    mod.write_text("X = object()\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    try:
        first = _fresh_import("ura_cc_probe_hit")
        hits = cc.STATS["hits"]
        second = _fresh_import("ura_cc_probe_hit")
        assert cc.STATS["hits"] == hits + 1
        # Fresh namespace each import: module-level objects are NOT shared.
        assert first.X is not second.X
    finally:
        sys.modules.pop("ura_cc_probe_hit", None)


def test_registered_as_a_suite_plugin(request):
    # Wire-in anchor: the cache is active for the whole run only via conftest pytest_plugins.
    assert request.config.pluginmanager.has_plugin("_compile_cache")
