"""KS capability map (PLANNING_ks_native_dashboard.md §16 rule 7/8).

Each capability names the first KS release that has it, or None while no release has it (or while we have not
verified it). The emitter asks `has(cap, version)` and never hard-codes a version workaround: when KS ships
something, flip the value here and regenerate. `ks_release_watch.py` points at the rows a new release may unblock.

"verified" = rendered by dashboardPreview on Master or seen on device; "docs" = KS docs / release notes only.
"""
from __future__ import annotations

KS_CAPS: dict[str, str | None] = {
    # verified on Master 2026.12.4 (dashboardPreview, 12-08)
    "plugin_cards": "2026.12.3", "plugin_skin": "2026.12.3", "docks": "2026.12.4", "card_visibility": "2026.12.4",
    "tile": "2026.12.4", "light": "2026.12.4", "thermostat": "2026.12.4", "cover": "2026.12.4", "clock_weather": "2026.12.4",
    "heading": "2026.12.4", "navigation": "2026.12.4", "button": "2026.12.4", "sensor": "2026.12.4", "badges": "2026.12.4",
    "picture_entity": "2026.12.4", "mini_media_player": "2026.12.4",
    # 2026.12.5 (Homelab update 12-08): verified on Master 12.5 by dashboardPreview (placeholders on 12.4); the Popup
    # link key is `hash` (dashboardSettings), Pill types are `button_type` switch|slider|state|name
    "pill": "2026.12.5", "popup": "2026.12.5", "separator": "2026.12.5", "swipe": "2026.12.5", "tabs": "2026.12.5",
    # unverified / not shipped: the emitter keeps its fallback
    "hidden_card_collapses": None,   # D0.e: does a card hidden by Visibility give back its grid cell?
    # 2026.12.6 (Entry Way runs it; Master is on 12.5): docs/release notes, not used by the emitter yet
    "map": "2026.12.6", "see_through_card_colors": "2026.12.6",
    "mini_graph": "2026.12.3",       # 12.3 release notes list it; not rendered by us yet
    "list_sort": None, "list_filter": None, "chart_card": None, "history_access": None,
    "per_user_condition": None, "html_card": None, "popup_page_depth": None,
}

# The KS version each panel runs (or is about to run). Override per build with --ks-version.
PANEL_KS_VERSION = {"master": "2026.12.5"}


def _v(s: str) -> tuple:
    return tuple(int(x) for x in s.split("."))


def has(cap: str, version: str) -> bool:
    if cap not in KS_CAPS:
        raise KeyError(f"unknown KS capability {cap!r}")
    v = KS_CAPS[cap]
    return v is not None and _v(version) >= _v(v)
