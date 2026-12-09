"""`ura-dark` skin: the v9 palette, flat material (no blur, no shadows, no blurred text shadow: each costs every
frame on the rk3566 panels; kiosk-satellite-plugins docs/dashboard-skins.md)."""

SKIN_KEY = "ura-dark"

SKIN = {
    "radius": 18,
    "textOnDark": True,
    "tapSound": "tock",
    "colors": {
        "background": "#121415", "card": "#1b1e20", "border": "#ffffff0a", "box": "#16181a",
        "text": "#eceff1", "muted": "#8a9299", "primary": "#5fc4cf", "fill": "#5fc4cf",
        "inactive": "#6b737a", "dialog": "#1b1e20",
    },
    "controls": {"roundness": 0.3, "maxRadius": 14},
    "material": {
        "fill": "#1b1e20",
        "border": {"width": 1, "color": "#ffffff0a"},
        "pressed": {"opacity": 0.85},
        "unavailable": {"opacity": 0.5},
    },
    "background": "#121415",
    "light": {"colors": {"background": "#121415", "card": "#1b1e20", "text": "#eceff1", "muted": "#8a9299"}, "textOnDark": True},
}
