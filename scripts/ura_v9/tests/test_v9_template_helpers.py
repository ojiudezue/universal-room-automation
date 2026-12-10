"""Standalone button-card templates must not call prelude helpers they do not define.

Regression: 2855831e8 moved the lock tile clock to HD() (defined only in js.PRE), but PICT_JS is
not built on PRE, so every lock tile on Quick actions threw ButtonCardJSTemplateError (2026-12-09).
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pages  # noqa: E402

PRELUDE_ONLY = ["HD", "T12", "TD", "EW", "hd", "ic"]


def _standalone_templates():
    for name, val in vars(pages).items():
        if isinstance(val, str) and val.lstrip().startswith("[[[") and "const CSS=" not in val:
            yield name, val


def test_standalone_templates_define_what_they_call():
    found = list(_standalone_templates())
    assert any(n == "PICT_JS" for n, _ in found)
    for name, js in found:
        for h in PRELUDE_ONLY:
            if re.search(r"(?<![\w.$])" + h + r"\(", js):
                assert re.search(r"const " + h + r"=", js), f"{name} calls {h}() without defining it"
