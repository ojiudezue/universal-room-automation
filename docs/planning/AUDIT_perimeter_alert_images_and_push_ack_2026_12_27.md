# AUDIT: perimeter alert images per channel, and the ack code over push (2026-12-27)

Read-only probe, run 2026-12-27 ~11:48-12:25 CST (`date` = Sun Dec 27 11:47 CST at start). Sources: repo code at HEAD (develop), URA DB (read-only), Loki `{job="haos",container="homeassistant"}` and the WhatsApp bridge add-on stream `container=app_cf9fc682_ha_wa_bridge*`, live HA config entries, HA/Companion/Pushover docs. I did not read the PRESENCE/HVAC state-of-play docs (neither topic is in scope).

Operator report: "perimeter pages not reaching text with the images, push can't carry images?, can push send back the ack code?"

## Answer first

1. **WhatsApp is carrying the image. I could not reproduce "text without image" on it.** The WhatsApp bridge add-on logged `media: {mimetype:'image/jpeg', data:<base64>, filename:'g5_bullet_1798390359_cb427c.jpg'}` followed by `Sent media message to 14258299520@s.whatsapp.net` for the 2026-12-27 10:52:42 CST alert. Of 142 perimeter WhatsApp rows in the DB, 116 have a matching media send within 15 s, 0 are text-only, and 26 have no bridge log line at all (all before 12-20 13:05 CST; bridge-log coverage before then is unverified).
2. **iMessage and Pushover have NOT been receiving perimeter pages since 12-23, by operator config, not by fault.** The operator's `nm_person_hazard_overrides` for `exterior_person` CRITICAL is `companion:true, whatsapp:true, imessage:false, pushover:false`. The DB shows `matrix_branch=hazard_override` and the channels `companion,whatsapp` only from 12-23. Before that (`matrix_branch=legacy_fallback`) all four channels fired. If "text" means iMessage, it is switched off for this alert class. This is the likeliest reading of "not reaching text".
3. **Push (companion) image: the code sets `data.image`, but to an absolute `https://madronehaos.phalanxmadrone.com/...` URL.** That host sits behind the Cloudflare client-certificate rule (HTTP 403 for a client without a cert; the Repairs issue `external_url_unreachable` has been open since 2026-12-17 19:25 UTC). I could not observe what the phone actually showed, so whether the image renders on the phone is **unknown**. The fix is likely small: use the docs-recommended relative `/media/local/ura/snapshots/<file>` form.
4. **Pushover cannot carry the image today.** The code sends `attachment_url`, a key neither HA's pushover notify nor the Pushover API supports (installed-source and docs checks below). It is silently ignored. Pushover is off for this alert class anyway.
5. **Push already has an ack path.** The ack code is the safe word. The CRITICAL companion push carries a text-input action "Acknowledge (safe word)" that feeds the same inbound handler as the WhatsApp and iMessage replies. It has fired once (2026-12-26 14:31 UTC, `No active alert to acknowledge`), so it works end to end on the operator's iPhone. Nothing new is needed unless the operator wants a one-tap ack with no safe word (a deliberate security choice, see section 5).

## 1. Producer: how each channel gets its image

Flow in `custom_components/universal_room_automation/perimeter_alert.py`:
- Local file: `_capture_at_detection_snapshot` (perimeter_alert.py:4342+) writes a JPEG into `PERIMETER_SNAPSHOT_DIR = "/media/ura/snapshots"` (const.py:3256), awaited at 1907 as `snapshot_path`. Live grab via `camera.snapshot` is the main source (card PERIMETER-FRIGATE-SNAPSHOT-CAPTURE-NEVER-1: 0 of 272 from Frigate stored events, 244 live grabs).
- URL: `_resolve_snapshot_url_and_delay` (2418-2484) returns either `/api/frigate/notifications/<event_id>/snapshot.jpg` (Frigate, cached event id) or the camera's `entity_picture` (`/api/camera_proxy/...?token=`). Both go through `_absolutize` (4043-4073), which prefixes `hass.config.external_url`, else `internal_url`. Live values: external `https://madronehaos.phalanxmadrone.com`, internal `http://192.168.13.13:8123` (supervisor `/core/api/config`). So the URL is always the external, Cloudflare-fronted host.
- Both are passed to `nm.async_notify(snapshot_url=..., snapshot_path=...)` (2125-2140).

Per channel, `domain_coordinators/notification_manager.py`:

| Channel | Code | Image field sent | Source |
|---|---|---|---|
| WhatsApp | `_send_whatsapp` 3651-3730 | `media_path` = local file (else `media_url`) | file on disk |
| iMessage / BlueBubbles | `_send_imessage` 3780-3850 | `attachment` = local file (else `media_url`) | file on disk |
| Companion (push) | `_send_companion` 3569-3650 (image at 3634-3635) | `data.image` = `snapshot_url` only; `snapshot_path` ignored | absolute external URL |
| Pushover | `_send_pushover` 3498-3560 (3546-3547) | `data.attachment_url` = `snapshot_url`; `snapshot_path` ignored | absolute external URL |

Consumer-side acceptance:
- wa_bridge 3.6.0 (installed `/config/custom_components/wa_bridge/__init__.py:109-154`): `media_path` must pass `hass.config.is_allowed_path`, then the file is read and base64'd to the add-on. Live `allowlist_external_dirs = ['/media', '/config/www']`, so `/media/ura/snapshots` is admitted. The add-on receives bytes, so it needs no filesystem access.
- bluebubbles 0.7.2 (`/config/custom_components/bluebubbles/__init__.py:101-176`): `attachment` is accepted, path-allowlisted, existence and non-empty checked, then `async_send_attachment`.
- HA pushover notify (dev venv copy `.venv-ha/.../components/pushover/notify.py`, not the live container, but the same code path): reads only `url, url_title, priority, retry, expire, ttl, callback_url, timestamp, sound, html` and `attachment` (local file, allowlisted). It never reads `attachment_url`. HA docs say the same: https://www.home-assistant.io/integrations/pushover/ ("Image attachments can be added using the `attachment` parameter, which must be a local file reference"; no URL form). The Pushover API itself has no URL attachment: https://pushover.net/api ("There is no `attachment_url` parameter"; attachments "cannot be included as a URL").

The SNAP-1 docstring at notification_manager.py:3516-3520 ("URL form retained (Pushover `attachment_url`...ratified path)") rests on a false premise. The `attachment_url` key is not a real parameter.

## 2. Fire check (7 days, UTC rows in `notification_log`; no image column exists)

Schema: `notification_log` (database.py:1492-1510) has no image or attachment column. Whether an image was set cannot be read from the DB; I used the bridge log and the snapshot directory instead.

Perimeter (`coordinator_id='perimeter_alert'`) CRITICAL rows, per local day:

| Day | companion | whatsapp | imessage | pushover |
|---|---|---|---|---|
| 12-20 | 19 | 19 | 23 | 19 |
| 12-21 | 83 | 83 | 91 | 83 |
| 12-22 | 14 | 14 | 21 | 14 |
| 12-23 | 5 | 5 | 0 | 0 |
| 12-24 | 1 | 1 | 0 | 0 |
| 12-25 | 3 | 3 | 0 | 0 |
| 12-26 | 6 | 6 | 0 | 0 |
| 12-27 (to 10:52) | 1 | 1 | 0 | 0 |

All sent rows are `delivered=1` (a `delivered=1` row means the service call did not raise). 879 `exterior_person` rows in 7 days (includes digest and audit rows).

Why iMessage and Pushover stopped: the latest `delivered` audit row (id 38821) has `matrix_branch=hazard_override`, `route_reason=enriched_llmvision`. The last four-channel row (id 38068, 12-22 21:24 UTC) has `matrix_branch=legacy_fallback`. The live options carry `nm_person_hazard_overrides.person.oji_udezue.exterior_person.CRITICAL = {companion:true, imessage:false, pushover:false, whatsapp:true, ...}` (core.config_entries, URA Coordinator Manager entry). Router logic: `_route_for_recipient` (notification_manager.py:8848-8960), layer B.

WhatsApp bridge evidence (Loki, 12-20 to 12-27): "Sent media message" counts 12-20:54, 12-21:137, 12-22:37, 12-23:5, 12-24:1, 12-25:3, 12-26:6, 12-27:1. Matching of the 142 whatsapp rows: 116 media, 26 no bridge line (pre-12-20 13:05, see above). Every media send went to 14258299520 (the operator's own number; the bridge runs on the operator's own number, so these land in self-chat, per notification_manager.py:7283-7297).

Delivery receipts: 838 `sent (one check)`, 15 `delivered (two checks)`, 3 `error` for that number across the week. The "one check" is expected for self-chat with this bridge (docstring above: "NM's own sends also land in the self-chat"). I could not prove it is expected rather than a phone-offline symptom. Treat it as unknown.

Snapshot files: `/media/ura/snapshots` holds 462 files. The newest, `g5_bullet_1798390359_...jpg`, is from 12-27 10:52, matching the alert. For the 84 WhatsApp alert rows 12-18 to 12-27, 68 have a file within 45 s for the same camera key, 16 do not (mostly `rear_ptz`, `g5_bullet`, `sonoffwindow`). The matching is approximate (camera key derived from the entity id in the message). For the 16 without a file I did not establish what was sent; the bridge match above (116 media of 116 matched) suggests the file did exist, so the file match is a weaker check than the bridge log.

Errors in HA logs (Loki, 12-20 to 12-27, filter for snapshot/media_path/WhatsApp/iMessage/Pushover/Companion send failures): 11 hits, all iMessage via BlueBubbles on 12-20 03:53-04:44 CST ("Cannot connect to host 192.168.13.149:1234", then "Failed to create new chat! Message not found after 30 seconds! (HTTP 500)"). None after 12-20. No WhatsApp, Pushover or companion send errors. HA logs are WARNING and above only, so INFO lines like `snapshot=%s` (perimeter_alert.py:2145) are not visible.

## 3. Why "texts arrive without images"

I did not find a failure on WhatsApp. The mechanisms I can support:
- **iMessage is switched off for this alert class since 12-23** (operator hazard override). An iMessage-only reader sees no pages at all.
- **Before 12-23, iMessage image delivery had a history.** IMSG-IMAGE-FAIL-1 and NM-BB-IMAGE-1 (both done) fixed it. The 12-20 BlueBubbles outage (connect refused, then HTTP 500) is the only iMessage failure in the window.
- **The DB-logged message text is not the text sent.** DB rows hold the short message ("Perimeter Alert - Person Detected on binary_sensor... at 10:52:39."). The WhatsApp text actually sent includes the vision description and "Reply with your safe word to acknowledge." (bridge log). Anyone checking the DB sees a bare line.

Falsifier: a WhatsApp perimeter alert with a bridge log line `Sent message to` (no `media`) for the same timestamp. I searched all of 12-20 to 12-27 and found none (116 of 116 matched were media). What would still disprove "WhatsApp is fine": the operator's phone showing no image on a message the bridge logs as a media send. That is a phone-side question I cannot observe. A one-line check from the operator: open the 12-27 10:52 CST WhatsApp message in the self-chat.

## 4. Can push carry images?

Companion docs (https://companion.home-assistant.io/docs/notifications/notification-attachments/): `image` under `data`; accepted forms are absolute URL reachable from the device, `/media/local/...` (media_source, recommended), `/local/...` (www), `/api/camera_proxy/...` (Android), `/api/image_proxy/...`. "Attachments are required to be accessible from the internet, but not necessarily without authentication." media_source content "requires authentication headers (which Home Assistant provides to the companion app)". Limit 10 MB for images.

What URA sends: absolute `https://madronehaos.phalanxmadrone.com/api/camera_proxy/...?token=` or `/api/frigate/notifications/<id>/snapshot.jpg` (see 1). Observations:
- `curl https://madronehaos.phalanxmadrone.com/manifest.json` from this Mac: HTTP 403 (12:20 CST). URA's own check gets 403 too and has had the repair issue open since 2026-12-17 19:25 UTC. Kanban card EXTERNAL-URL-CHECK-MTLS-FALSE-ALARM-1 (in_progress) records: Loki 19 warnings 12-17 to 12-26, all 403, homelab docs/CONFIGS.md:85 "HA mTLS (LIVE 2026-12-17)", Cloudflare custom rule blocks requests without a verified client certificate. So an unauthenticated fetch of that URL is refused. Whether the iOS notification extension presents a client cert or auth when fetching an absolute external URL: **unknown** (the docs page does not say).
- Devices: the operator's push target is `notify.mobile_app_phalanxiphone15promax` (nm_persons config). The registry shows `PhalanxiPhone15ProMax`, iOS 27.2.1, app 2026.12.0 (2026.3412). Other registered apps include Android phones and several macOS clients; no per-person internal/external URL setting is readable from the config entries, so I do not know which URL the app uses when the operator is in Lagos.
- The companion send ignores `snapshot_path` (3573 parameter unused for the payload) even though a local file exists in `/media/ura/snapshots`, which maps to `/media/local/ura/snapshots/<name>` under the docs' recommended media_source form (HAOS default local media dir is `/media`; `allowlist_external_dirs` includes `/media` live). Whether `media_source` local is configured as `local -> /media` here: I did not read it (media_dirs is not in the config API output). Verify before building.

So: push can carry an image. Today's URL is the weak link (absolute external host behind the cert rule). A relative `/media/local/ura/snapshots/<file>` goes through the app's own authenticated HA connection, which is how the app already reaches HA from abroad.

Pushover: cannot carry a URL. It can carry a local file via `data.attachment = <path>` (HA's notify opens and uploads it; path must be allowlisted; Pushover limit 5 MB, 1 attachment). Currently `attachment_url` is sent, which is ignored. Pushover is off for `exterior_person` CRITICAL by the override, so this is a latent bug, not today's symptom.

## 5. The ack code over push

- The ack code is the safe word (`CONF_NM_SAFE_WORD` global, `CONF_NM_PERSON_SAFE_WORD` per person; `_match_safe_word`, notification_manager.py:6678-6700). The alert text says "Reply with your safe word to acknowledge. Reply: 2=Status 3=Silence" (constants at 286-288). Inbound paths: WhatsApp `_handle_whatsapp_reply` (7234, self-chat only), BlueBubbles webhook, Pushover webhook (7316), and Companion actions.
- Companion CRITICAL push already carries (notification_manager.py:3604-3618): `ACKNOWLEDGE_URA_CRITICAL` with `behavior: textInput` ("Acknowledge (safe word)"), plus `STATUS_URA` and `SILENCE_URA`, three actions (the Android cap). Non-critical push carries one-tap `ACKNOWLEDGE_URA`. Plain Acknowledge on a CRITICAL was removed deliberately (comment at 3597-3600, review MEDIUM v5.107.5: it bulk-acked every open CRITICAL without the safe word).
- Handler: `_handle_companion_action` (7134-7194), subscribed to `mobile_app_notification_action` (2082). For textInput it reads `reply_text` (or `textInput`) and calls `_process_inbound_reply(person, "companion", text)`, the same path as WhatsApp and iMessage. Docs (https://companion.home-assistant.io/docs/notifications/actionable-notifications/) confirm `reply_text` is returned for `behavior: textInput`; `textInputButtonTitle` and `textInputPlaceholder` are iOS only; Android allows 3 actions. The docs do not state whether `behavior: textInput` works on Android (they document `REPLY` for that); unknown. The operator's phone is iOS.
- Fire check: `notification_inbound` for channel `companion`: 1 `safe_word` row (2026-12-26 14:31 UTC, success 0, reply "No active alert to acknowledge.") and 1 `silence` row (2026-12-22, success 1). So the text-input action has fired end to end once (no active alert to ack at the time). By comparison iMessage: 30 successful and 14 failed safe-word acks in 30 days.
- URA already sends other companion actionable notifications (`extra_actions`/`companion_actions` threading, notification_manager.py:2352, 2977, 3087, 9369-9472; prefixes `GARAGE_CLOSE_ACTION_PREFIX`, `GARAGE_ARRIVE_ACTION_PREFIX`, `TRAINING_ACTION_PREFIX` in 7134-7170).
- Answer to "can push send back the ack code": yes, it already does (iOS textInput). If the operator means a one-tap ack with no code, that is a policy choice that was removed on purpose. If the push does not show the action field, I do not know why; the likeliest check is long-press on the iPhone notification (iOS shows actions on expand).

## 6. Prior art (docs/planning, kanban.data.yaml)

| Id | Status | Relevance |
|---|---|---|
| SNAP-1 | done | at-detection local-file snapshot; kept URL form for companion and pushover |
| NM-IMAGE-1 | done | image attachments not landing (WhatsApp + iMessage); force-immediate for security images |
| NM-BB-IMAGE-1 | done | iMessage photo delivery via BlueBubbles attachment and media_url |
| IMSG-IMAGE-FAIL-1 | done | iMessage security images not arriving; fixed |
| NM-REPAGE-IMG-1 | done | re-pages re-attach the stored snapshot |
| PERIMETER-FRIGATE-SNAPSHOT-CAPTURE-NEVER-1 | done | snapshot source mix (live grab dominant) |
| FRIG2SNAP-1 | done | frigate2 instance-id snapshot URL |
| EXTERNAL-URL-CHECK-MTLS-FALSE-ALARM-1 | in_progress | mTLS 403 flagged as broken URL; same root cause as the companion image URL issue; fix is to treat 403 as reachable-but-gated |
| NM-DIAG-WHATSAPP-COMPANION-LIVE-CHECK-1 | waiting_operator | diag menu on WhatsApp and companion not proven live |

No card exists for: companion image via relative `/media/local/...` or `snapshot_path`; Pushover `attachment_url` being a no-op; per-person app URL reachability. I did not find a card on companion image. Not searched beyond kanban.data.yaml, KANBAN.md and the grep for `mTLS` in docs/planning (docs/BACKLOG.md was not searched).

## Mechanism(s) found

1. **iMessage and Pushover are off for exterior_person CRITICAL** by `nm_person_hazard_overrides` (since 12-23). Config, not code.
2. **WhatsApp image delivery is working** per the bridge log (116 of 116 matched sends carried media). No defect found.
3. **Companion image rides an absolute external URL behind the Cloudflare client-cert rule**; whether it renders is unknown. `snapshot_path` is ignored on this channel.
4. **Pushover sends a non-existent key (`attachment_url`)**; no image can ever arrive on that channel as coded.
5. **Ack over push already works** via the safe-word text-input action.

## What a fix would touch

- Companion image: `_send_companion` (notification_manager.py:3633-3635). Derive a relative `/media/local/ura/snapshots/<basename>` from `snapshot_path` when it is under `PERIMETER_SNAPSHOT_DIR` (const.py:3256), else keep `snapshot_url`. Needs a check that media_source local maps `/media` (see section 4), and a path-to-URL helper with a containment check (`_path_within`, perimeter_alert.py).
- Pushover image: `_send_pushover` (3546-3547). Replace `attachment_url` with `attachment = snapshot_path` (HA reads the local file; allowlisted). Also correct the SNAP-1 docstring at 3516-3520.
- Mind the 6 other call sites that thread snapshot args (2937, 3012, 3045, 5384-5415, 6538-6585, 9367-9472); the change is inside the two send functions so those need no edit.
- Tests: companion and pushover payload assertions. Existing tests may pin `attachment_url` and absolute-URL `image`; I did not check.

## Config-only?

- Re-enabling iMessage and/or Pushover for exterior_person CRITICAL is config-only (edit the hazard override in the URA NM per-person routing UI). Ask the operator whether they want it before suggesting it, since the override looks deliberate (companion + WhatsApp only).
- The companion image URL and Pushover attachment issues are not config-fixable. A config partial for the companion: if the phone app has a working connection, no setting changes what URL URA builds (`hass.config.external_url` is the only base used by `_absolutize`). Changing the HA `external_url` to a non-gated address would defeat the mTLS lock; not recommended.

## Open questions

- What does the operator actually see: which channel (WhatsApp self-chat, iMessage, iPhone push) lacks the image, and for which alert (time)? This audit found no failing WhatsApp send.
- Does the iOS companion app fetch absolute external image URLs with a client cert or auth? Unknown. A one-shot diagnostic push with `data.image` set to the `/media/local/ura/snapshots/<file>` form would answer it.
- Is media_source `local` mapped to `/media` on this HA? Unverified.
- `one check` receipts: self-chat artifact or phone-offline? Unknown.
- Is Android `behavior: textInput` honored? Docs silent; not needed for the iPhone.
- The 26 WhatsApp rows before 12-20 13:05 CST have no bridge-log line; whether the bridge log simply starts later or those sends failed is unverified.
- Bridge note: 2,984 `Bad MAC` session errors on 12-20 (inbound decrypt) were in the same stream; not investigated, one `Message ... error` x3 for the operator number is the only send-error evidence.
