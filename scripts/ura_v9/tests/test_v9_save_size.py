"""Save-time style hoisting (generate.hoist_styles): HA drops a websocket frame over 4 MiB, and the Madrone save
crossed it on 2026-12-22. Hoisting must shrink the document without changing any card's effective extra_styles."""
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
_spec = importlib.util.spec_from_file_location("v9_generate", HERE / "generate.py")
gen = importlib.util.module_from_spec(_spec)
_saved = sys.argv
sys.argv = ["generate.py"]
_spec.loader.exec_module(gen)
sys.argv = _saved

CSS = "@media (max-width: 1200px) { ha-card { height: auto !important; } }" * 5


def _effective(card, tpls):
    if "extra_styles" in card:
        return card["extra_styles"]
    t = card.get("template")
    for name in reversed([t] if isinstance(t, str) else (t or [])):
        r = _effective(tpls.get(name, {}), tpls)
        if r is not None:
            return r
    return None


def _cards(o, acc):
    if isinstance(o, dict):
        if o.get("type") == "custom:button-card":
            acc.append(o)
        for v in o.values():
            _cards(v, acc)
    elif isinstance(o, list):
        for v in o:
            _cards(v, acc)
    return acc


def _cfg():
    base = {"v9_base": {"extra_styles": "base-styles"}}
    cards = [
        {"type": "custom:button-card", "extra_styles": CSS},
        {"type": "custom:button-card", "template": "v9_base", "extra_styles": CSS},       # own beats template
        {"type": "custom:button-card", "template": ["v9_base"]},                         # template only
        {"type": "custom:button-card", "custom_fields": {"x": {"card": {"type": "custom:button-card",
                                                                         "extra_styles": "nested"}}}},
        {"type": "tile", "entity": "light.x"},
    ]
    return {"button_card_templates": base, "views": [{"path": "a", "cards": cards * 40}]}


def test_hoist_keeps_every_cards_effective_styles():
    cfg = _cfg()
    out = gen.hoist_styles(cfg)
    before = [_effective(c, cfg["button_card_templates"]) for c in _cards(cfg["views"], [])]
    after = [_effective(c, out["button_card_templates"]) for c in _cards(out["views"], [])]
    assert before == after
    assert not any("extra_styles" in c for c in _cards(out["views"], []))


def test_hoist_shrinks_and_does_not_mutate_input():
    cfg = _cfg()
    snapshot = json.dumps(cfg, sort_keys=True)
    out = gen.hoist_styles(cfg)
    assert json.dumps(cfg, sort_keys=True) == snapshot
    assert len(gen._compact(out)) < len(gen._compact(cfg)) / 2


def test_hoisted_template_goes_last_so_it_keeps_the_cards_precedence():
    out = gen.hoist_styles(_cfg())
    card = _cards(out["views"], [])[1]
    assert card["template"][0] == "v9_base" and card["template"][-1].startswith("v9_xs_")
