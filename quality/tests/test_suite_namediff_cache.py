"""suite_namediff.py cache hygiene (TEST-STRATEGY-REARCH-1 runtime slice, item 2).

Drives the real run_suite / cached_or_run with a fake interpreter (a shell script
standing in for `.venv-ha/bin/python`) so each case controls the exit status and
output exactly. Invariant: a cache entry exists only for a side that completed.
"""
from __future__ import annotations

import importlib.util
import json
import stat
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "suite_namediff.py"


@pytest.fixture
def nd(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("suite_namediff_under_test", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(mod, "wait_for_turn", lambda: None)
    return mod


def _fake_py(tmp_path: Path, nd, body: str) -> None:
    exe = tmp_path / "fakepy"
    exe.write_text("#!/bin/sh\n" + body + "\n")
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    nd.PY = exe


def _run(nd, tmp_path, key="k1"):
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    return nd.cached_or_run(key, lambda: (work, lambda: None), None, "baseline")


def test_complete_run_with_failures_is_cached(nd, tmp_path):
    _fake_py(tmp_path, nd, 'echo "FAILED quality/tests/test_a.py::test_x - boom"\n'
                           'echo "1 failed, 9 passed in 3.21s"\nexit 1')
    names, meta, hit = _run(nd, tmp_path)
    assert (names, hit) == ({"quality/tests/test_a.py::test_x"}, False)
    d = json.loads((tmp_path / "cache" / "k1.json").read_text())
    assert d["failing"] == ["quality/tests/test_a.py::test_x"]
    # Second call is a cache hit with the same set.
    names2, _, hit2 = _run(nd, tmp_path)
    assert (names2, hit2) == ({"quality/tests/test_a.py::test_x"}, True)


def test_killed_run_is_not_cached(nd, tmp_path):
    # SIGKILL mid-run: partial FAILED lines, no summary, negative return code.
    _fake_py(tmp_path, nd, 'echo "FAILED quality/tests/test_a.py::test_x - boom"\nkill -9 $$')
    with pytest.raises(nd.PartialRun):
        _run(nd, tmp_path)
    assert not (tmp_path / "cache" / "k1.json").exists()


def test_rc1_without_summary_line_is_not_cached(nd, tmp_path):
    _fake_py(tmp_path, nd, 'echo "FAILED quality/tests/test_a.py::test_x"\nexit 1')
    with pytest.raises(nd.PartialRun):
        _run(nd, tmp_path)
    assert not (tmp_path / "cache" / "k1.json").exists()


@pytest.mark.parametrize("rc", [2, 3, 4, 5])
def test_internal_error_or_usage_rc_is_not_cached(nd, tmp_path, rc):
    _fake_py(tmp_path, nd, f'echo "1 passed in 0.10s"\nexit {rc}')
    with pytest.raises(nd.PartialRun):
        _run(nd, tmp_path)
    assert not (tmp_path / "cache" / "k1.json").exists()


def test_all_passed_rc0_is_cached(nd, tmp_path):
    _fake_py(tmp_path, nd, 'echo "12 passed, 3 warnings in 1.50s"\nexit 0')
    names, _, hit = _run(nd, tmp_path)
    assert (names, hit) == (set(), False)
    assert (tmp_path / "cache" / "k1.json").exists()


def test_partial_cache_entry_on_disk_is_ignored_and_rerun(nd, tmp_path):
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache" / "k1.json").write_text(json.dumps(
        {"failing": ["stale::t"], "meta": {"returncode": -9, "summary": "FAILED x", "seconds": 1}}))
    _fake_py(tmp_path, nd, 'echo "4 passed in 0.20s"\nexit 0')
    names, _, hit = _run(nd, tmp_path)
    assert (names, hit) == (set(), False)


def test_truncated_cache_json_is_ignored(nd, tmp_path):
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache" / "k1.json").write_text('{"failing": ["a"')
    _fake_py(tmp_path, nd, 'echo "4 passed in 0.20s"\nexit 0')
    _, _, hit = _run(nd, tmp_path)
    assert hit is False


def test_isolate_propagates_partial_file(nd, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    _fake_py(tmp_path, nd, 'case "$*" in *b.py*) kill -9 $$;; esac\necho "1 passed in 0.10s"\nexit 0')
    with pytest.raises(nd.PartialRun):
        nd.cached_or_run("k2", lambda: (work, lambda: None), ["a.py", "b.py"], "baseline", True)
    assert not (tmp_path / "cache" / "k2.json").exists()


def test_isolate_complete_is_cached_with_max_rc(nd, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    _fake_py(tmp_path, nd, 'case "$*" in *b.py*) echo "FAILED b.py::t"; echo "1 failed in 0.1s"; exit 1;; esac\n'
                           'echo "1 passed in 0.10s"\nexit 0')
    names, meta, _ = nd.cached_or_run("k3", lambda: (work, lambda: None), ["a.py", "b.py"], "baseline", True)
    assert names == {"b.py::t"} and meta["returncode"] == 1
    assert (tmp_path / "cache" / "k3.json").exists()


def test_collection_error_rc2_is_complete_and_reported(nd, tmp_path):
    # Review A MEDIUM: a collection error (rc 2, summary, ERROR names) is a REAL failure the
    # diff must report, not a partial run to re-run.
    _fake_py(tmp_path, nd, 'echo "ERROR quality/tests/test_broken.py"\n'
                           'echo "!!!!!!! Interrupted: 1 error during collection !!!!!!!"\n'
                           'echo "1 error in 2.50s"\nexit 2')
    names, meta, hit = _run(nd, tmp_path)
    assert (names, hit) == ({"quality/tests/test_broken.py"}, False)
    assert meta["returncode"] == 2
    assert (tmp_path / "cache" / "k1.json").exists()


def test_keyboard_interrupt_rc2_is_not_cached(nd, tmp_path):
    _fake_py(tmp_path, nd, 'echo "FAILED quality/tests/test_a.py::t"\n'
                           'echo "!!!!!!! KeyboardInterrupt !!!!!!!"\n'
                           'echo "1 failed, 40 passed in 9.00s"\nexit 2')
    with pytest.raises(nd.PartialRun):
        _run(nd, tmp_path)
    assert not (tmp_path / "cache" / "k1.json").exists()


def test_keyboard_interrupt_after_a_collection_error_is_not_cached(nd, tmp_path):
    # Collected with an error, then interrupted while running: still partial.
    _fake_py(tmp_path, nd, 'echo "ERROR quality/tests/test_broken.py"\n'
                           'echo "1 error during collection"\n'
                           'echo "!!!!!!! KeyboardInterrupt !!!!!!!"\n'
                           'echo "1 error, 40 passed in 9.00s"\nexit 2')
    with pytest.raises(nd.PartialRun):
        _run(nd, tmp_path)


def test_rc2_collection_error_without_error_names_is_not_cached(nd, tmp_path):
    # Without a named ERROR id the diff would see no failure at all: refuse.
    _fake_py(tmp_path, nd, 'echo "1 error during collection"\necho "1 error in 2.50s"\nexit 2')
    with pytest.raises(nd.PartialRun):
        _run(nd, tmp_path)


@pytest.mark.parametrize("line", ["2 xfailed in 0.10s", "1 xpassed in 0.10s"])
def test_xfail_only_summary_is_complete(nd, tmp_path, line):
    # Review A LOW: an all-xfail/xpass --files target is complete.
    _fake_py(tmp_path, nd, f'echo "{line}"\nexit 0')
    _, _, hit = _run(nd, tmp_path)
    assert hit is False and (tmp_path / "cache" / "k1.json").exists()


def test_teardown_error_line_is_counted_as_failing(nd, tmp_path):
    # Review 2B: a teardown ERROR (exit 1, "N passed, 1 error") must reach the diff.
    _fake_py(tmp_path, nd, 'echo "ERROR quality/tests/test_x.py::test_y - Failed: Lingering timer"\n'
                           'echo "10 passed, 1 error in 3.00s"\nexit 1')
    names, meta, _ = _run(nd, tmp_path)
    assert names == {"quality/tests/test_x.py::test_y"} and meta["returncode"] == 1
