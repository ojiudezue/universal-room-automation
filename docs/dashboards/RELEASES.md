# URA dashboard releases (four targets)

One entry per dashboard release (PLANNING_ks_native_dashboard.md §16 rule 4): commit, plugin version, panels pushed,
per-target checks. Targets: kiosk native (KS plugin `ura-cards` + one document per panel), desktop / tablet / phone
(the v9 Lovelace document at its three breakpoints). Feature status per target: `scripts/ura_v9/release_matrix.yaml`.

## Unreleased: branch `ks-native-d1d2` (D1 + D2), 2026-12-08

Not a release: built on a branch for review. Master's start surface was not changed (no `setDefaultNativeDashboard`).

| Target | What | Checks |
|---|---|---|
| Kiosk native | plugin `ura-cards` 0.3.0 (12 cards + `ura-dark` skin) installed on Master (KS 2026.12.5); documents `ura-wall` and `ura-wall-probe` saved with `dashboardPut` | `dashboardPreview` 1280x720 dark for 6 views + 3 popup layouts: `scripts/ura_v9/out/native/previews/`; text scale 1.15 simulated: `previews/text115/`; `pytest scripts/ura_v9/tests` 15 passed |
| Desktop / tablet / phone | v9 unchanged (emitter files untouched; `generate.py` refactor keeps the same v9 build path) | not re-saved |

Open on-device checks (D0): dock `url` opens v9 inside the kiosk; hidden card collapses its cell; Jinja text updates live
(the build uses no Jinja); `attr()` of a non-card entity is empty on a cold preview, so confirm it fills on device.
