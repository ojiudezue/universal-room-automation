# KS native wall dashboard D1+D2: Review A (correctness, edge cases, security)

Branch `ks-native-d1d2` @ `fd9e88628`, base `dde22ef6c` (verified: `git merge-base dde22ef6c fd9e88628` = `dde22ef6c`).
Tier 2, framing A. Not HVAC or presence logic (display consumers only), so the state-of-play docs were not required.

## Verdict: FIX-REQUIRED (1 HIGH)

## Findings

| # | Sev | Where | Finding |
|---|---|---|---|
| A1 | HIGH | `scripts/ura_v9/native/emit.py:98` (`room_popup` covers), output `out/native/ura-wall.master.json` | Room covers are emitted as **slider Pills with no confirmation**, and the Garage rooms' covers are the garage doors: `pill cover.konnected_f0f5bd523b00_garage_door slider "Garage door"` and `pill cover.ratgdov25i_dbfe2a_door slider "Garage door"`. One drag (or tap) in the Garage room popup opens a garage door. `v_security` (emit.py:292-296) states the invariant "an open is never one stray tap" and routes garages to more-info; the room popup breaks it. `model.labels` already detects `device_class == garage` (model.py:102-103). Fix: in `room_popup`, emit covers whose device_class is garage/door/gate as `kind="state"` with `tap_action: more-info` (as `v_security` does), or drop them from the popup. (Same latent issue in v9 `rooms.py:289-297` `blinds_row`: one tap opens all room covers. Card it; out of scope here.) |
| A2 | MEDIUM | `native/cards.py:303,306,307` (`NM_ON`, `GEN_ON`, `ANOM_ON`) | Null state is treated as "on". `!contains([...], state(x))` is true when `state(x)` is null (KS not yet subscribed at boot, entity removed or renamed). The card then shows "NEEDS YOU · 3: Alert , Generator , HVAC anomaly ·". v9 guards with `nm&&`, `gs&&` and `an&&` (`js.py:133-137`) and shows All clear. That is a different truth from v9. Fix: prefix each with `state(config.X) != null &&`. Minor related point: v9 counts a lock as silent on `!ok()`, which includes null and `'None'` (js.py:68,134); native counts only unknown and unavailable (cards.py:304). |
| A3 | MEDIUM | `native/cards.py:416-422,435` (`_sec_line` locks) | Any lock state outside `['unlocked','open','unlocking']`, `unknown` and `unavailable` renders as green "locked". So `jammed`, `locking` and `opening` show **"locked" in green**. v9 draws only `locked` as green and everything else as dim or orange (`pages.py:733`). Fix: the off branch must require `state == 'locked'` (garages: `== 'closed'`); anything else shows the raw state in orange. |
| A4 | MEDIUM | `native/cards.py:244-248, 287-291`; `emit.py:176-185` | Unverified on device: (a) `confirmation` inside a **plugin block** action (Away hold, Lock all, Close blinds, End guest). The SDK says actions "work as on built-in cards" (`dashboard-cards.md:154`) but does not name `confirmation`. (b) `"tap": "=config.actions[i].tap"`, where the whole action object is one expression. The SDK documents expressions in action **values** (`dashboard-cards.md:143-152`), not a whole action. If (a) fails, Away becomes a hold without confirmation. If (b) fails, every quick action is dead. dashboardPreview is static and cannot show either. Required: a hand tap test on Master for each before boot-native, recorded in the README. |
| A5 | MEDIUM | `generate.py:164-170` + `native/push.py:43-45` | `--save` now pushes native before the v9 save. In 06:55-10:40 `push.call` raises SystemExit, and **the v9 release is blocked too**. Any KS network error or a NATIVE UNRESOLVED exit (`native/build.py:61-63`) also blocks the v9 save. Plan §16 rule 1 makes this intended, but it couples a v9 hotfix to panel reachability and the KS quiet window. At minimum, check the quiet window before any work and say v9 was not saved. Better: save v9 first, then push native. |
| A6 | MEDIUM | `native/push.py:62-73` | If `installPlugin` fails (`ok` false), `push` still `dashboardPut`s documents that reference the new card keys and settings. Once ura-wall is the boot native dashboard (operator answer), that puts a doc on screen against the old plugin. The module docstring "Nothing here changes what the panel shows" (push.py:5) stops being true once ura-wall is the default. Fix: return before the puts when install or enable fails. A failed `enablePlugin` result is also ignored. |
| A7 | LOW | `native/cards.py:187-188` (`ZNAMES`), `cards.py:258-261` (hero `rooms_s`) | The count comes from the state number and the names from the `rooms` list, then gets indexed `[0]`/`[1]`. If they disagree (state 1, list empty), the result is "In use: null" or an empty line. v9 uses the list length (`js.py:97`). Use `len(rl)` for the count, or guard `rl[0] != null`. |
| A8 | LOW | `native/cards.py:108` (`TOT`) | `num(state(timeout_override)) ?? config.timeout`: an override of 0 gives a 1-minute ring denominator. v9 falls back on 0 with `||` (rooms.py:53). Native also ignores the `timeout_remaining` sensor fallback that v9 `CD()` uses (js.py:78). It only reads `timeout_at`. |
| A9 | LOW | `emit.py:282` | "Storm watch: none" shows the raw `none`. v9 suppresses none, unknown and unavailable (js.py:113). Add `sub_labels={"none": "clear"}`. |
| A10 | LOW | `generate.py:110-112` | `--save-snapshot` writes full `get_states` and `config/auth/list` (user names and ids) to any path, and `.gitignore` has no pattern for it. Default the path to the scratch or out dir and gitignore `*snapshot*.json` under `scripts/ura_v9/`. No tokens are written (verified). |
| A11 | LOW | `scripts/ura_v9/tests/test_native.py` | No test covers `push.ALLOWED`, `OWN_DASHBOARDS` or the quiet window. These are pure functions and the cheapest guard against a later "just add reload" change. The expression semantics (A2, A3, A7) have no discriminating test. Without a KS evaluator, add string-level assertions at minimum: each `!contains(` on a state is preceded by `!= null &&`, and the lock off-branch requires `== 'locked'`. |

## Cleared (holds because)

- **Away hold with confirmation**: `cards.py:244-246`. `tap` is `none`, and `hold` is select_option with `confirmation`, matching v9 `views.py:298-303` (device behaviour is A4).
- **Lock, garage and patio on Security**: `emit.py:293-296` overrides Pill tap to more-info. Lock-all only locks (`lock.lock`), with confirmation, on the same two locks as v9 `views.py:308`.
- **Secrets**: `push._token` reads env or `.env` and is never printed or written. Errors name the variable, not the value. `generate.ha_conn` only reads `.mcp.json` (`URA_MCP_JSON` override). `.pushed_plugin_*` holds a ZIP sha256, gitignored.
- **Allowlist**: `push.call` refuses any command outside `ALLOWED`. The list has no setDefault, open, close, navigate, reload, restart, fleet or settings command. `dashboardDelete` is limited to `OWN_DASHBOARDS`. The quiet window `[06:55, 10:40)` is checked before every call.
- **Release watch**: one unauthenticated GET to the public GitHub releases API with a generic `User-Agent: release-watch` and no user or project data. Read-only. It changes nothing.
- **Slug and URL maps**: `v9_to_native` is total (defaults to home; `test_v9_to_native_map_total` runs over every REF path). `NATIVE_TO_V9` values all exist in v9 paths (`test_hold_urls_match_v9_paths`). `ha_exit` covers every native view.
- **Registry and names**: model ids go through `R.ura_entity` and `R.ext`, the same as v9 (`views.py:272-296`). `label()` uses friendly_name only for display wording, not identity. Cover kind comes from `device_class`. The zone-to-thermostat mapping reads `climate_entity` from the zone status attributes.
- **Attribute names checked against the integration source**: `timeout_at` and `last_occupied_at` (binary_sensor.py:486,546), `residents_home` (sensor.py:6169), `decision_summary` (sensor.py:13705), zone status `current_temperature`, `target_temp_*` and `hvac_action` (read from the same entity v9 reads, pages.py:48-49), `rooms` and `total_rooms` (aggregation.py:4729), `entries` (security.py:2823), and TOU `next_period`, `hours_until_transition` and `import_rate`. Expression functions used (`minutes_until`, `num`, `fixed`, `date`, `upper`, `len`, `contains`, `clamp`, `abs`, `floor`, `active`, `??`) are all in `dashboard-cards.md:165-203`.
- **Energy sign and units match v9** (`pages.py:190-198`): battery discharge ≥ 0 means giving, net ≥ 0 means buying, SPAN legs are W÷1000, and the import rate is ×100 ¢. The energy preview renders sensible values.
- **v9 byte-identical**: `git diff dde22ef6c...fd9e88628` touches none of `views.py`, `pages.py`, `rooms.py`, `zones.py`, `js.py` or `resolve.py`. In `generate.py`, `views.build`, `scale_fonts` and the `ura_v9.json`/`entity_map.json` writes are unchanged and run on the same inputs. No offline snapshot exists in the tree, so a live diff was not run. Identity holds by construction. The deleted `ks.py` has no importers.
- **Tests**: `scripts/ura_v9/tests`: 15 passed (`PYTHONDONTWRITEBYTECODE=1`). Tree clean.

## Must-fix before ship

A1 (HIGH). Recommended in the same pass: A2, A3, A6 (each 1-5 lines). A4 is a device tap-test gate before boot-native. A5 needs an operator call (order v9-first or keep coupled).

## Bug classes

| Class | Findings |
|---|---|
| Destructive action without confirmation | A1 |
| Null/unknown handling (different truth than v9) | A2, A3, A7, A8, A9 |
| Unverified platform API assumption | A4 |
| Release coupling / partial-failure ordering | A5, A6 |
| Secrets/data hygiene | A10 |
| Test gap (#62-adjacent) | A11 |
