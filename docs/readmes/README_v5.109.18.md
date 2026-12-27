# URA v5.109.18: perimeter photo on the phone push, Pushover attachment, two false alarms, AI-finding page cap

Card: NM-PUSH-IMAGE-FORM-1
Card: EXTERNAL-URL-CHECK-MTLS-FALSE-ALARM-1
Card: MEMORY-ALLOWLIST-MADRONE-ONLY-1
Card: OPTIMIZER-META-NEVER-PAGES-1

Tier 1 each (one adversarial review apiece; the AI cap got two). The Enphase write-resilience cycle that was
staged as v5.109.18 is still in Tier-3 review and ships as its own later release.

## What changes

### Perimeter photo on the phone push (NM-PUSH-IMAGE-FORM-1)
Operator 2026-12-27: push is now the first channel for perimeter alerts, so the push must carry the photo.
Probe: `docs/planning/AUDIT_perimeter_alert_images_and_push_ack_2026_12_27.md`.
- **Phone app (companion) pushes** set `image` to the relative `/media/<key>/<path>` form whenever the alert's
  local snapshot sits inside one of `hass.config.media_dirs` (derived at send time, never hard-coded; segments
  URL-quoted; containment by real path). The app fetches it over its own signed-in HA connection, so it no longer
  depends on the external URL, which is behind Cloudflare client-certificate mTLS (403 without the cert).
  Outside every media dir: the previous absolute URL, unchanged.
- **Pushover** sends `data.attachment` = the local snapshot path when `hass.config.is_allowed_path` allows it. The
  `attachment_url` key URA sent before is not read by HA's Pushover notify (notify.py:82-98), so Pushover never
  showed a photo; it now can. Pushover is off for perimeter alerts by the person's routing today.
- WhatsApp and iMessage unchanged (WhatsApp already carried the photo: 116 of 142 rows had a media send).
- Ack over push is unchanged and already works: CRITICAL pushes carry "Acknowledge (safe word)".
- Tests: `quality/tests/test_nm_push_image_form.py` (6); 7 per-site mutation drills all red.
- Review: `docs/reviews/code-review/v5.109.18_nm_push_image_form_review.md` (SHIP, 3 LOWs accepted).

### External URL check false alarm under mTLS (EXTERNAL-URL-CHECK-MTLS-FALSE-ALARM-1)
A Cloudflare-served 403 (Server: cloudflare + CF-Ray) now reads as reachable-but-locked, so the
`external_url_unreachable` repair clears. Limit, stated in the module: with mTLS on, the check proves only DNS +
the Cloudflare edge; a dead origin behind the lock also reads as reachable.

### Memory baseline rooms per house (MEMORY-ALLOWLIST-MADRONE-ONLY-1)
The memory baseline's room allowlist is resolved against this house's configured rooms (ownership from URA's own
room config, no entity-id parsing), filling to the cap, so Wigton gets a baseline instead of none. Madrone
byte-identical.

### AI optimizer findings never page CRITICAL (OPTIMIZER-META-NEVER-PAGES-1 residual)
Findings written by the optimizer's AI layer are capped at HIGH for paging (the stored row keeps its severity), so
they go to the summary like other HIGH alerts; fixed-rule CRITICAL alerts unchanged (operator 2026-12-27). LLM
`sensor_health` rows are no longer swallowed by the stuck-sensor persist suppressor.
Reviews: `v5.109.18_optimizer_ai_cap_A.md`, `_B.md` (SHIP). Known pre-existing gap carded on
OC-SHADOW-SAMPLES-EMPTY-1: digest-deferred AI findings are rebuilt every cycle and effectively never digested.

## Live acceptance (prospective)
- Next perimeter phone push carries `image: /media/local/ura/snapshots/<file>` and the photo shows on the phone.
- `repairs`: `external_url_unreachable` absent after the first probe.
- Wigton `sensor` memory baseline lists rooms; Madrone unchanged.
- No AI-layer finding pages CRITICAL (notification_log).

## Validated 2026-12-27 (post-restart, both houses restarted 12:32 CST)
| Criterion | Result | Evidence |
|---|---|---|
| Installed at both houses | PASS | `update.universal_room_automation_update` installed_version v5.109.18 at Madrone and Wigton (marketplace install via websocket `marketplace/repository/install`; the `update.install` service returned "No update available" until `marketplace/repository/refresh` ran) |
| No URA errors after restart | PASS | supervisor core log scan: no `universal_room_automation` ERROR/Traceback lines after restart |
| `external_url_unreachable` repair cleared | PASS | `.storage/repairs.issue_registry` holds no external_url issue at either house (Madrone's had been open since 12-17) |
| Phone push shows the perimeter photo | PENDING organic | needs the next perimeter alert; check the companion payload `image` = `/media/local/ura/snapshots/<file>` and the photo on the phone |
| Pushover attachment | as-expected, not exercised | Pushover is off for perimeter alerts by the person's routing; proven in-suite (`test_nm_push_image_form.py`) |
| AI findings never page CRITICAL | PENDING organic | next tier2_llm finding; proven in-suite (`test_optimizer_meta_never_pages.py`) |

Full suite before deploy: 26,539 passed / 4 failed. Three were `test_nm_life_safety_slot_precedence.py` DB-ack tests that pass alone and on the pre-merge base (write-queue timing flake under load, not this change); one was `test_garage_auto_d1_d2.py::test_companion_push_carries_extra_actions`, caused by this change (a stand-in sender object lacked the new helper) and fixed in 2f8794d2f by calling the helpers through the class (941 sender-touching tests green after).
