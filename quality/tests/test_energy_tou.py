"""Tests for TOURateEngine — JSON loading, period aliases, rate_source, fallbacks."""

import pytest
import json
import tempfile
import os
from datetime import datetime
from unittest.mock import MagicMock
import sys
import types
import importlib

# ---------------------------------------------------------------------------
# Mock homeassistant before importing URA code
# ---------------------------------------------------------------------------

def _mock_module(name, **attrs):
    mod = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(mod, k, v)
    return mod

_identity = lambda fn: fn  # noqa: E731
_mock_cls = MagicMock

_mods = {
    "homeassistant": {},
    "homeassistant.core": {"HomeAssistant": _mock_cls, "callback": _identity},
    "homeassistant.config_entries": {"ConfigEntry": _mock_cls},
    "homeassistant.const": MagicMock(),
    "homeassistant.helpers": {},
    "homeassistant.helpers.device_registry": {"DeviceInfo": dict},
    "homeassistant.helpers.entity": {"DeviceInfo": dict, "EntityCategory": _mock_cls()},
    "homeassistant.helpers.entity_platform": {"AddEntitiesCallback": _mock_cls},
    "homeassistant.helpers.event": {},
    "homeassistant.helpers.dispatcher": {},
    "homeassistant.helpers.update_coordinator": {
        "DataUpdateCoordinator": _mock_cls, "UpdateFailed": Exception,
    },
    "homeassistant.helpers.selector": _mock_cls(),
    "homeassistant.helpers.entity_registry": {"async_get": _mock_cls()},
    "homeassistant.helpers.sun": {},
    "homeassistant.util": {},
    "homeassistant.util.dt": {
        "utcnow": datetime.utcnow,
        "now": datetime.now,
        "as_local": lambda dt: dt,
    },
    "homeassistant.components": {},
    "homeassistant.components.sensor": {
        "SensorEntity": type("SensorEntity", (), {}),
        "SensorDeviceClass": _mock_cls(), "SensorStateClass": _mock_cls(),
    },
    "homeassistant.components.binary_sensor": {
        "BinarySensorEntity": type("BinarySensorEntity", (), {}),
        "BinarySensorDeviceClass": _mock_cls(),
    },
    "homeassistant.components.button": {"ButtonEntity": type("ButtonEntity", (), {})},
}

for name, attrs in _mods.items():
    if isinstance(attrs, dict):
        sys.modules.setdefault(name, _mock_module(name, **attrs))
    else:
        sys.modules.setdefault(name, attrs)

sys.modules.setdefault("aiosqlite", MagicMock())

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

_cc = types.ModuleType("custom_components")
_cc.__path__ = [os.path.join(os.path.dirname(__file__), "..", "..", "custom_components")]
sys.modules.setdefault("custom_components", _cc)

_ura = types.ModuleType("custom_components.universal_room_automation")
_ura_path = os.path.join(_cc.__path__[0], "universal_room_automation")
_ura.__path__ = [_ura_path]
_ura.__package__ = "custom_components.universal_room_automation"
sys.modules["custom_components.universal_room_automation"] = _ura

_const_spec = importlib.util.spec_from_file_location(
    "custom_components.universal_room_automation.const",
    os.path.join(_ura_path, "const.py"),
)
_const_mod = importlib.util.module_from_spec(_const_spec)
sys.modules["custom_components.universal_room_automation.const"] = _const_mod
_const_spec.loader.exec_module(_const_mod)
_ura.const = _const_mod

_dc_path = os.path.join(_ura_path, "domain_coordinators")
_dc = types.ModuleType("custom_components.universal_room_automation.domain_coordinators")
_dc.__path__ = [_dc_path]
_dc.__package__ = "custom_components.universal_room_automation.domain_coordinators"
sys.modules["custom_components.universal_room_automation.domain_coordinators"] = _dc
_ura.domain_coordinators = _dc

for _submod_name in ("energy_const", "energy_tou"):
    _full_name = f"custom_components.universal_room_automation.domain_coordinators.{_submod_name}"
    _spec = importlib.util.spec_from_file_location(
        _full_name, os.path.join(_dc_path, f"{_submod_name}.py"),
    )
    _mod = importlib.util.module_from_spec(_spec)
    sys.modules[_full_name] = _mod
    _spec.loader.exec_module(_mod)
    setattr(_dc, _submod_name, _mod)

# ---------------------------------------------------------------------------
# Imports under test
# ---------------------------------------------------------------------------

from custom_components.universal_room_automation.domain_coordinators.energy_tou import (
    TOURateEngine,
)
from custom_components.universal_room_automation.domain_coordinators.energy_const import (
    PEC_TOU_RATES,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _write_json(tmpdir, filename, data):
    """Write a JSON file to tmpdir and return the path."""
    path = os.path.join(tmpdir, filename)
    with open(path, "w") as f:
        json.dump(data, f)
    return path


_VALID_JSON = {
    "utility": "TestCo",
    "effective_date": "2026-06-01",
    "seasons": {
        "summer": {
            "months": [6, 7, 8, 9],
            "periods": {
                "off_peak": {"hours": [[0, 14], [21, 24]], "import_rate": 0.04, "export_rate": 0.04},
                "mid_peak": {"hours": [[14, 16], [20, 21]], "import_rate": 0.09, "export_rate": 0.09},
                "peak":     {"hours": [[16, 20]], "import_rate": 0.16, "export_rate": 0.16},
            },
        },
        "shoulder": {
            "months": [3, 4, 5, 10, 11],
            "periods": {
                "off_peak": {"hours": [[0, 17], [21, 24]], "import_rate": 0.04, "export_rate": 0.04},
                "mid_peak": {"hours": [[17, 21]], "import_rate": 0.08, "export_rate": 0.08},
            },
        },
        "winter": {
            "months": [12, 1, 2],
            "periods": {
                "off_peak": {"hours": [[0, 5], [9, 17], [21, 24]], "import_rate": 0.04, "export_rate": 0.04},
                "mid_peak": {"hours": [[5, 9], [17, 21]], "import_rate": 0.08, "export_rate": 0.08},
            },
        },
    },
    "fixed_charges": {
        "service_availability_monthly": 30.0,
        "delivery_per_kwh": 0.02,
        "transmission_per_kwh": 0.01,
    },
}


# ── Default (built-in) ──────────────────────────────────────────────────────

class TestDefaultEngine:
    """TOURateEngine with no file uses PEC defaults."""

    def test_default_rate_source(self):
        engine = TOURateEngine()
        assert engine.rate_source == "built-in PEC 2026"

    def test_default_season_march_is_shoulder(self):
        engine = TOURateEngine()
        now = datetime(2026, 3, 15, 18, 0)
        assert engine.get_season(now) == "shoulder"

    def test_default_rate_source_in_period_info(self):
        engine = TOURateEngine()
        info = engine.get_period_info()
        assert info["rate_source"] == "built-in PEC 2026"


# ── JSON file loading — happy path ──────────────────────────────────────────

class TestFromJsonFile:
    """Loading rates from a valid JSON file via _read_json_file + _from_parsed_data."""

    def test_loads_valid_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou.json", _VALID_JSON)
            filepath_str, data = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(data, filepath_str, "tou.json") if data else TOURateEngine()
            assert engine._rate_file_loaded is True
            assert "TestCo" in engine.rate_source

    def test_rates_match_json(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou.json", _VALID_JSON)
            filepath_str, data = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(data, filepath_str, "tou.json") if data else TOURateEngine()
            now = datetime(2026, 7, 15, 17, 0)  # summer, hour 17 = peak
            assert engine.get_current_period(now) == "peak"
            assert engine.get_current_rate(now) == 0.16

    def test_fixed_charges_loaded(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou.json", _VALID_JSON)
            filepath_str, data = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(data, filepath_str, "tou.json") if data else TOURateEngine()
            assert engine._fixed["delivery_per_kwh"] == 0.02
            assert engine._fixed["service_availability"] == 30.0

    def test_rate_source_includes_utility_and_date(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou.json", _VALID_JSON)
            filepath_str, data = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(data, filepath_str, "tou.json") if data else TOURateEngine()
            assert "TestCo" in engine.rate_source
            assert "2026-06-01" in engine.rate_source


# ── JSON file loading — fallbacks ────────────────────────────────────────────

class TestFromJsonFileFallbacks:
    """Fallback to PEC defaults on missing/invalid file (_read_json_file returns None)."""

    def test_missing_file_returns_defaults(self):
        filepath_str, data = TOURateEngine._read_json_file("/nonexistent/path", "tou.json")
        engine = TOURateEngine._from_parsed_data(data, filepath_str, "tou.json") if data else TOURateEngine()
        assert engine._rate_file_loaded is False
        assert engine.rate_source == "built-in PEC 2026"

    def test_invalid_json_returns_defaults(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "tou.json")
            with open(path, "w") as f:
                f.write("NOT VALID JSON {{{")
            filepath_str, data = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(data, filepath_str, "tou.json") if data else TOURateEngine()
            assert engine._rate_file_loaded is False
            assert engine.rate_source == "built-in PEC 2026"

    def test_missing_fixed_charges_uses_defaults(self):
        """JSON without fixed_charges should use PEC defaults for those."""
        data = {**_VALID_JSON}
        del data["fixed_charges"]
        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou.json", data)
            filepath_str, data = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(data, filepath_str, "tou.json") if data else TOURateEngine()
            assert engine._fixed["service_availability"] == 32.50
            assert engine._fixed["delivery_per_kwh"] == 0.022546
            # PEC TCOS, tariff effective 2026-10-01 (was 0.019930).
            assert engine._fixed["transmission_per_kwh"] == 0.020688


# ── Period alias normalization ───────────────────────────────────────────────

class TestPeriodAliases:
    """JSON with variant period names should be normalized."""

    def test_on_peak_normalized_to_peak(self):
        data = json.loads(json.dumps(_VALID_JSON))
        summer_periods = data["seasons"]["summer"]["periods"]
        summer_periods["on_peak"] = summer_periods.pop("peak")

        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou.json", data)
            filepath_str, data = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(data, filepath_str, "tou.json") if data else TOURateEngine()
            now = datetime(2026, 7, 15, 17, 0)  # summer, hour 17
            assert engine.get_current_period(now) == "peak"

    def test_on_peak_rate_accessible(self):
        data = json.loads(json.dumps(_VALID_JSON))
        summer_periods = data["seasons"]["summer"]["periods"]
        summer_periods["on_peak"] = summer_periods.pop("peak")

        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou.json", data)
            filepath_str, data = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(data, filepath_str, "tou.json") if data else TOURateEngine()
            now = datetime(2026, 7, 15, 17, 0)
            assert engine.get_current_rate(now) == 0.16

    def test_hyphenated_aliases(self):
        """'off-peak', 'mid-peak', 'on-peak' should all normalize."""
        data = json.loads(json.dumps(_VALID_JSON))
        summer = data["seasons"]["summer"]["periods"]
        summer["off-peak"] = summer.pop("off_peak")
        summer["mid-peak"] = summer.pop("mid_peak")
        summer["on-peak"] = summer.pop("peak")

        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou.json", data)
            filepath_str, data = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(data, filepath_str, "tou.json") if data else TOURateEngine()
            assert engine.get_current_period(datetime(2026, 7, 15, 10, 0)) == "off_peak"
            assert engine.get_current_period(datetime(2026, 7, 15, 15, 0)) == "mid_peak"
            assert engine.get_current_period(datetime(2026, 7, 15, 17, 0)) == "peak"

    def test_no_separator_aliases(self):
        """'offpeak', 'midpeak', 'onpeak' should all normalize."""
        data = json.loads(json.dumps(_VALID_JSON))
        summer = data["seasons"]["summer"]["periods"]
        summer["offpeak"] = summer.pop("off_peak")
        summer["midpeak"] = summer.pop("mid_peak")
        summer["onpeak"] = summer.pop("peak")

        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou.json", data)
            filepath_str, data = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(data, filepath_str, "tou.json") if data else TOURateEngine()
            assert engine.get_current_period(datetime(2026, 7, 15, 10, 0)) == "off_peak"
            assert engine.get_current_period(datetime(2026, 7, 15, 15, 0)) == "mid_peak"
            assert engine.get_current_period(datetime(2026, 7, 15, 17, 0)) == "peak"


# ── Validation ───────────────────────────────────────────────────────────────

class TestValidation:
    """Invalid period names are skipped; missing off_peak falls back to defaults."""

    def test_unknown_period_rejects_file(self):
        """v5.101+: unknown period name now rejects the file wholesale
        (previously warn+skip). Deliberate semantic change to prevent a
        misspelled period from silently dropping arbitrage windows."""
        data = json.loads(json.dumps(_VALID_JSON))
        data["seasons"]["shoulder"]["periods"]["super_off_peak"] = {
            "hours": [[0, 5]], "rate": 0.01,
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou.json", data)
            filepath_str, data = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(data, filepath_str, "tou.json") if data else TOURateEngine()
            assert engine._rate_file_loaded is False
            assert engine.rate_source == "built-in PEC 2026"

    def test_missing_off_peak_falls_back(self):
        """If a season is missing off_peak, fall back to PEC defaults entirely."""
        data = json.loads(json.dumps(_VALID_JSON))
        del data["seasons"]["shoulder"]["periods"]["off_peak"]
        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou.json", data)
            filepath_str, data = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(data, filepath_str, "tou.json") if data else TOURateEngine()
            assert engine._rate_file_loaded is False
            assert engine.rate_source == "built-in PEC 2026"


# ── Whole-file-rejection validation (v5.101+ TOU-FILE-NO-RATE-VALIDATION-1) ──


class TestWholeFileValidation:
    """A misspelled/missing rate field or malformed schema must REJECT the
    file wholesale — no silent 0.0 defaulting, no partial apply. The
    fail-safe is byte-identical to the missing-file path (return cls())."""

    def test_misspelled_rate_field_rejects_file(self):
        """THE DISCRIMINATING TEST for TOU-FILE-NO-RATE-VALIDATION-1.

        A period with 'rates' instead of 'rate' (or import_rate/export_rate)
        MUST be flagged by the validator with a missing-rate error, AND the
        file loader MUST reject the file. Previously this silently defaulted
        to 0.0, collapsing arbitrage economics.

        Anchors on the validator directly (not just the end-to-end fallback)
        because the loader has a legacy catch-all ``except`` that will fall
        back on ANY exception — the validator is the only surface that
        actually PROVES the missing-rate rule fires."""
        data = json.loads(json.dumps(_VALID_JSON))
        summer_peak = data["seasons"]["summer"]["periods"]["peak"]
        del summer_peak["import_rate"]
        del summer_peak["export_rate"]
        summer_peak["rates"] = 0.16  # <-- typo: 'rates' not 'rate'

        errors = TOURateEngine._validate_parsed_data(data)
        assert any("missing rate" in e and "peak" in e for e in errors), (
            f"Expected a 'missing rate' error for the peak period; got {errors!r}"
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou.json", data)
            filepath_str, parsed = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(parsed, filepath_str, "tou.json") if parsed else TOURateEngine()
            assert engine._rate_file_loaded is False, (
                "Misspelled rate field must reject the file, not silently load at 0.0"
            )
            assert engine.rate_source == "built-in PEC 2026"
            assert engine.get_current_rate(datetime(2026, 7, 15, 17, 0)) > 0.0

    def test_overlapping_hours_reject_file(self):
        data = json.loads(json.dumps(_VALID_JSON))
        # peak [16,20] overlaps mid_peak by extending to [14,20]
        data["seasons"]["summer"]["periods"]["mid_peak"]["hours"] = [[14, 20]]
        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou.json", data)
            filepath_str, parsed = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(parsed, filepath_str, "tou.json") if parsed else TOURateEngine()
            assert engine._rate_file_loaded is False
            assert engine.rate_source == "built-in PEC 2026"

    def test_out_of_range_hours_reject_file(self):
        data = json.loads(json.dumps(_VALID_JSON))
        data["seasons"]["summer"]["periods"]["off_peak"]["hours"] = [[0, 25], [21, 24]]
        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou.json", data)
            filepath_str, parsed = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(parsed, filepath_str, "tou.json") if parsed else TOURateEngine()
            assert engine._rate_file_loaded is False

    def test_uncovered_month_rejects_file(self):
        data = json.loads(json.dumps(_VALID_JSON))
        # Drop September from summer without moving it to another season
        data["seasons"]["summer"]["months"] = [6, 7, 8]
        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou.json", data)
            filepath_str, parsed = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(parsed, filepath_str, "tou.json") if parsed else TOURateEngine()
            assert engine._rate_file_loaded is False

    def test_double_claimed_month_rejects_file(self):
        data = json.loads(json.dumps(_VALID_JSON))
        # Add August to shoulder — it's already claimed by summer
        data["seasons"]["shoulder"]["months"] = [3, 4, 5, 8, 10, 11]
        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou.json", data)
            filepath_str, parsed = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(parsed, filepath_str, "tou.json") if parsed else TOURateEngine()
            assert engine._rate_file_loaded is False

    def test_negative_import_rate_rejects_file(self):
        data = json.loads(json.dumps(_VALID_JSON))
        data["seasons"]["summer"]["periods"]["peak"]["import_rate"] = -0.05
        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou.json", data)
            filepath_str, parsed = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(parsed, filepath_str, "tou.json") if parsed else TOURateEngine()
            assert engine._rate_file_loaded is False

    def test_absurd_rate_rejects_file(self):
        data = json.loads(json.dumps(_VALID_JSON))
        data["seasons"]["summer"]["periods"]["peak"]["import_rate"] = 42.0
        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou.json", data)
            filepath_str, parsed = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(parsed, filepath_str, "tou.json") if parsed else TOURateEngine()
            assert engine._rate_file_loaded is False

    def test_negative_export_rate_accepted(self):
        """Export rate CAN be negative (some tariffs charge for over-export)."""
        data = json.loads(json.dumps(_VALID_JSON))
        data["seasons"]["summer"]["periods"]["peak"]["export_rate"] = -0.02
        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou.json", data)
            filepath_str, parsed = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(parsed, filepath_str, "tou.json") if parsed else TOURateEngine()
            assert engine._rate_file_loaded is True
            assert engine.get_export_rate(datetime(2026, 7, 15, 17, 0)) == -0.02

    def test_valid_file_still_loads_and_matches_prior_rates(self):
        """Regression guard: the canonical _VALID_JSON fixture must still
        load and produce the same rates as before the validation gate."""
        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou.json", _VALID_JSON)
            filepath_str, parsed = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(parsed, filepath_str, "tou.json") if parsed else TOURateEngine()
            assert engine._rate_file_loaded is True
            assert engine.get_current_rate(datetime(2026, 7, 15, 17, 0)) == 0.16
            assert engine.get_current_rate(datetime(2026, 7, 15, 10, 0)) == 0.04

    def test_live_pec_shaped_file_loads(self):
        """The operator's real /config/universal_room_automation/tou_rates.json
        shape (verified live 2026-09-14) must still pass the new validator."""
        live_shape = {
            "utility": "PEC",
            "effective_date": "2026-01-01",
            "seasons": {
                "summer": {
                    "months": [6, 7, 8, 9],
                    "periods": {
                        "off_peak": {"hours": [[0, 14], [21, 24]], "import_rate": 0.043481, "export_rate": 0.043481},
                        "mid_peak": {"hours": [[14, 16], [20, 21]], "import_rate": 0.093169, "export_rate": 0.093169},
                        "peak":     {"hours": [[16, 20]], "import_rate": 0.161843, "export_rate": 0.161843},
                    },
                },
                "shoulder": {
                    "months": [3, 4, 5, 10, 11],
                    "periods": {
                        "off_peak": {"hours": [[0, 17], [21, 24]], "import_rate": 0.043481, "export_rate": 0.043481},
                        "mid_peak": {"hours": [[17, 21]], "import_rate": 0.086442, "export_rate": 0.086442},
                    },
                },
                "winter": {
                    "months": [12, 1, 2],
                    "periods": {
                        "off_peak": {"hours": [[0, 5], [9, 17], [21, 24]], "import_rate": 0.043481, "export_rate": 0.043481},
                        "mid_peak": {"hours": [[5, 9], [17, 21]], "import_rate": 0.086442, "export_rate": 0.086442},
                    },
                },
            },
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou.json", live_shape)
            filepath_str, parsed = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(parsed, filepath_str, "tou.json") if parsed else TOURateEngine()
            assert engine._rate_file_loaded is True
            assert engine.get_current_rate(datetime(2026, 7, 15, 17, 0)) == 0.161843


# ── Separate import/export rates ─────────────────────────────────────────────

class TestSeparateImportExport:
    """JSON can specify different import and export rates per period."""

    def test_asymmetric_rates(self):
        data = json.loads(json.dumps(_VALID_JSON))
        # Make shoulder mid_peak asymmetric
        data["seasons"]["shoulder"]["periods"]["mid_peak"]["import_rate"] = 0.10
        data["seasons"]["shoulder"]["periods"]["mid_peak"]["export_rate"] = 0.07

        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou.json", data)
            filepath_str, data = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(data, filepath_str, "tou.json") if data else TOURateEngine()
            now = datetime(2026, 3, 15, 18, 0)  # shoulder, hour 18 = mid_peak
            assert engine.get_current_rate(now) == 0.10
            assert engine.get_export_rate(now) == 0.07

    def test_symmetric_rate_fallback(self):
        """JSON with only 'rate' (no import_rate/export_rate) sets both to the same value."""
        data = json.loads(json.dumps(_VALID_JSON))
        # Replace import_rate/export_rate with single "rate" for shoulder mid_peak
        shoulder_mid = data["seasons"]["shoulder"]["periods"]["mid_peak"]
        del shoulder_mid["import_rate"]
        del shoulder_mid["export_rate"]
        shoulder_mid["rate"] = 0.085

        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou.json", data)
            filepath_str, data = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(data, filepath_str, "tou.json") if data else TOURateEngine()
            now = datetime(2026, 3, 15, 18, 0)
            assert engine.get_current_rate(now) == 0.085
            assert engine.get_export_rate(now) == 0.085

    def test_import_rate_overrides_rate(self):
        """If both 'rate' and 'import_rate' exist, import_rate wins."""
        data = json.loads(json.dumps(_VALID_JSON))
        shoulder_mid = data["seasons"]["shoulder"]["periods"]["mid_peak"]
        shoulder_mid["rate"] = 0.05  # should be ignored
        shoulder_mid["import_rate"] = 0.10
        shoulder_mid["export_rate"] = 0.07

        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou.json", data)
            filepath_str, data = TOURateEngine._read_json_file(tmpdir, "tou.json")
            engine = TOURateEngine._from_parsed_data(data, filepath_str, "tou.json") if data else TOURateEngine()
            now = datetime(2026, 3, 15, 18, 0)
            assert engine.get_current_rate(now) == 0.10
            assert engine.get_export_rate(now) == 0.07


# ---------------------------------------------------------------------------
# v4.5.0 D8: high-rate transition awareness
# ---------------------------------------------------------------------------

class TestNextHighRateTransition:
    """`get_next_high_rate_transition` must walk forward across midnight."""

    def test_summer_noon_returns_today_14h_mid_peak(self):
        """Summer at 12:00 → next transition is today 14:00 mid_peak."""
        engine = TOURateEngine()  # PEC defaults
        now = datetime(2026, 7, 15, 12, 0)  # July → summer
        result = engine.get_next_high_rate_transition(now)
        assert result is not None
        when, period = result
        assert when == datetime(2026, 7, 15, 14, 0)
        assert period == "mid_peak"

    def test_summer_late_night_crosses_midnight(self):
        """Summer at 22:00 → off_peak runs through midnight to 14:00 next day."""
        engine = TOURateEngine()
        now = datetime(2026, 7, 15, 22, 0)  # July, 10 PM
        result = engine.get_next_high_rate_transition(now)
        assert result is not None
        when, period = result
        assert when == datetime(2026, 7, 16, 14, 0)
        assert period == "mid_peak"

    def test_shoulder_afternoon_returns_today_17h(self):
        """Shoulder at 14:00 → mid_peak at 17:00 today."""
        engine = TOURateEngine()
        now = datetime(2026, 4, 15, 14, 0)  # April → shoulder
        result = engine.get_next_high_rate_transition(now)
        assert result is not None
        when, period = result
        assert when == datetime(2026, 4, 15, 17, 0)
        assert period == "mid_peak"

    def test_winter_late_night_crosses_to_morning_mid_peak(self):
        """Winter at 22:00 → next mid_peak at 05:00 next day."""
        engine = TOURateEngine()
        now = datetime(2026, 1, 15, 22, 0)  # January → winter
        result = engine.get_next_high_rate_transition(now)
        assert result is not None
        when, period = result
        assert when == datetime(2026, 1, 16, 5, 0)
        assert period == "mid_peak"

    def test_winter_after_morning_window_returns_evening_window(self):
        """Winter at 10:00 → next mid_peak at 17:00 today (evening window)."""
        engine = TOURateEngine()
        now = datetime(2026, 1, 15, 10, 0)
        result = engine.get_next_high_rate_transition(now)
        assert result is not None
        when, period = result
        assert when == datetime(2026, 1, 15, 17, 0)
        assert period == "mid_peak"

    def test_summer_inside_peak_finds_next_transition(self):
        """Summer at 17:00 (peak) → next high-rate transition skips current
        peak/mid_peak and finds tomorrow's 14:00 mid_peak (since we already
        ARE in a high-rate window — there's no "into" transition until
        we cycle back through off_peak)."""
        engine = TOURateEngine()
        now = datetime(2026, 7, 15, 17, 0)
        result = engine.get_next_high_rate_transition(now)
        assert result is not None
        when, _period = result
        # Must come after today's evening window ends and the off_peak
        # gap is bridged → tomorrow at 14:00.
        assert when == datetime(2026, 7, 16, 14, 0)

    def test_returns_none_when_no_high_rate_in_lookback(self):
        """Custom rate file with all-off_peak season → None."""
        all_offpeak = {
            "summer": {
                "months": [6, 7, 8, 9],
                "periods": {
                    "off_peak": {
                        "hours": [(0, 24)],
                        "import_rate": 0.04,
                        "export_rate": 0.04,
                    },
                },
            },
        }
        engine = TOURateEngine(rate_table=all_offpeak)
        now = datetime(2026, 7, 15, 12, 0)
        assert engine.get_next_high_rate_transition(now, lookback_hours=72) is None

    def test_lead_time_math_summer(self):
        """Charge window opens at (transition - lead_time). Default 360 min
        means at 08:00 today for the 14:00 mid_peak transition."""
        engine = TOURateEngine()
        from datetime import timedelta
        now = datetime(2026, 7, 15, 7, 30)  # 30 min before window open
        transition, _period = engine.get_next_high_rate_transition(now)
        assert transition == datetime(2026, 7, 15, 14, 0)
        window_open = transition - timedelta(minutes=360)
        assert window_open == datetime(2026, 7, 15, 8, 0)
        assert (now < window_open) is True  # 07:30 < 08:00


class TestTodayHighRateTransitions:
    """Diagnostic helper for at-a-glance display."""

    def test_summer_lists_two_windows(self):
        engine = TOURateEngine()
        now = datetime(2026, 7, 15, 8, 0)
        windows = engine.get_today_high_rate_transitions(now)
        # summer: mid_peak 14-16 + 20-21, peak 16-20
        assert (14, "mid_peak") in windows
        assert (16, "peak") in windows
        assert (20, "mid_peak") in windows

    def test_shoulder_lists_one_window(self):
        engine = TOURateEngine()
        now = datetime(2026, 4, 15, 8, 0)
        windows = engine.get_today_high_rate_transitions(now)
        # shoulder: mid_peak 17-21 only
        assert (17, "mid_peak") in windows
        assert all(p != "peak" for _h, p in windows)

    def test_winter_lists_two_windows(self):
        engine = TOURateEngine()
        now = datetime(2026, 1, 15, 8, 0)
        windows = engine.get_today_high_rate_transitions(now)
        # winter: mid_peak 05-09 + 17-21
        assert (5, "mid_peak") in windows
        assert (17, "mid_peak") in windows


# ── D1 loud failure + D2 toggle — TOU-FILE-TOGGLE-AND-LOUD-FAILURE-1 ─────────

import asyncio


class _FakeHass:
    """Minimal HA stub for async_from_json_file — runs the executor sync."""
    def __init__(self):
        self.data = {}
    async def async_add_executor_job(self, fn, *args):
        return fn(*args)


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro) if False else asyncio.new_event_loop().run_until_complete(coro)


class TestFileStatusAndToggle:
    """D1 (loud failure via tou_file_status + rejection_errors) + D2 (toggle)."""

    def test_rejected_file_status_and_errors_populated_and_rates_are_builtin(self):
        """Rejected file => file_status='rejected', rejection_errors non-empty,
        rates STILL equal built-in PEC (fallback is byte-safe)."""
        data = json.loads(json.dumps(_VALID_JSON))
        # Overlap: peak [16,20] vs mid_peak forced to [14,20] — rejected.
        data["seasons"]["summer"]["periods"]["mid_peak"]["hours"] = [[14, 20]]
        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou_rates.json", data)
            hass = _FakeHass()
            engine = _run(TOURateEngine.async_from_json_file(
                hass, tmpdir, "tou_rates.json",
            ))
            assert engine.file_status == "rejected"
            assert engine.rejection_errors, "rejection_errors must be populated"
            assert engine.rejected_filepath is not None
            # Rates fall back to PEC — verify against a native PEC engine.
            baseline = TOURateEngine()
            now = datetime(2026, 7, 15, 17, 0)
            assert engine.get_current_rate(now) == baseline.get_current_rate(now)
            assert engine.rate_source == "built-in PEC 2026"
            # get_period_info surfaces the status attribute.
            assert engine.get_period_info(now)["tou_file_status"] == "rejected"

    def test_valid_file_status_ok_and_no_alert(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou_rates.json", _VALID_JSON)
            hass = _FakeHass()
            engine = _run(TOURateEngine.async_from_json_file(
                hass, tmpdir, "tou_rates.json",
            ))
            assert engine.file_status == "ok"
            assert engine.rejection_errors == []
            assert engine._rate_file_loaded is True

    def test_absent_file_status_absent_and_no_alert(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            hass = _FakeHass()
            engine = _run(TOURateEngine.async_from_json_file(
                hass, tmpdir, "does_not_exist.json",
            ))
            assert engine.file_status == "absent"
            assert engine.rejection_errors == []
            assert engine.rate_source == "built-in PEC 2026"

    def test_toggle_false_with_valid_file_present_uses_builtin_and_status_disabled(self):
        """D2 kill switch: enabled=False => skip file entirely even if valid."""
        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou_rates.json", _VALID_JSON)
            hass = _FakeHass()
            engine = _run(TOURateEngine.async_from_json_file(
                hass, tmpdir, "tou_rates.json", enabled=False,
            ))
            assert engine.file_status == "disabled"
            assert engine.rejection_errors == []
            assert engine.rate_source == "built-in PEC 2026"
            baseline = TOURateEngine()
            now = datetime(2026, 7, 15, 17, 0)
            assert engine.get_current_rate(now) == baseline.get_current_rate(now)

    def test_toggle_default_matches_current_behaviour(self):
        """Default (enabled unset) is byte-identical to prior behaviour:
        a valid file wins exactly as before."""
        with tempfile.TemporaryDirectory() as tmpdir:
            _write_json(tmpdir, "tou_rates.json", _VALID_JSON)
            hass = _FakeHass()
            engine_default = _run(TOURateEngine.async_from_json_file(
                hass, tmpdir, "tou_rates.json",
            ))
            hass2 = _FakeHass()
            engine_explicit_true = _run(TOURateEngine.async_from_json_file(
                hass2, tmpdir, "tou_rates.json", enabled=True,
            ))
            assert engine_default.file_status == engine_explicit_true.file_status == "ok"
            now = datetime(2026, 7, 15, 17, 0)
            assert (
                engine_default.get_current_rate(now)
                == engine_explicit_true.get_current_rate(now)
                == 0.16  # from _VALID_JSON, not built-in PEC
            )
