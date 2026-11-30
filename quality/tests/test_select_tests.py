"""scripts/select_tests.py — targeted pre-review selection (not the deploy gate)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "select_tests.py"
_CV = "custom_components/universal_room_automation/crossing_vision.py"


@pytest.fixture(scope="module")
def st():
    spec = importlib.util.spec_from_file_location("select_tests_under_test", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_direct_reference_is_selected(st):
    assert "quality/tests/test_crossing_vision_shadow.py" in st.select([_CV], True, False)


def test_reference_propagates_through_a_test_rig_import(st):
    # p3_first never names crossing_vision; it imports test_crossing_vision_shadow's rig.
    assert "quality/tests/test_crossing_vision_p3_first.py" in st.select([_CV], True, False)


def test_unrelated_file_not_selected(st):
    assert "quality/tests/test_kanban_render.py" not in st.select([_CV], True, False)


def test_package_root_not_affected_by_a_leaf_change(st):
    # The root __init__ is named by nearly every test; a leaf change must not select ~all.
    assert len(st.select([_CV], True, False)) < 50


@pytest.mark.parametrize("f", ["quality/tests/conftest.py", "pytest.ini"])
def test_harness_change_selects_all(st, f):
    assert st.select([f], True, False) is None


def test_changed_test_file_selects_itself(st):
    f = "quality/tests/test_kanban_render.py"
    assert st.select([f], True, False) == [f]

