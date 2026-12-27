"""NM-PUSH-IMAGE-FORM-1 — image form for companion + Pushover pushes.

Companion: a local snapshot under one of ``hass.config.media_dirs`` is sent as
the relative ``/media/<key>/<rel>`` path (fetched over the app's own
authenticated HA connection); otherwise the absolute URL is kept.
Pushover: ``data["attachment"]`` = local path only when
``hass.config.is_allowed_path`` is True; ``attachment_url`` is never sent.
Drives the real senders; asserts on the service-call payload.
"""

import pytest

from test_notification_manager import _make_hass, _make_config  # noqa: F401
from test_notification_manager import NotificationManager, Severity

ABS_URL = "https://example.invalid/api/frigate/notifications/abc/snapshot.jpg"


def _nm(media_dirs, allowed):
    hass = _make_hass()
    hass.config.media_dirs = media_dirs
    hass.config.is_allowed_path = lambda p: allowed
    return hass, NotificationManager(hass, _make_config())


def _payload(hass):
    args = hass.services.async_call.await_args.args
    return args[2]


@pytest.mark.asyncio
async def test_companion_uses_relative_media_path_derived_from_media_dirs(tmp_path):
    base = tmp_path / "x"
    (base / "ura" / "snap shots").mkdir(parents=True)
    f = base / "ura" / "snap shots" / "front door.jpg"
    f.write_bytes(b"jpg")
    hass, nm = _nm({"cams": str(base)}, True)
    ok = await nm._send_companion(
        "t", "m", Severity.HIGH, "notify.mobile_app_x",
        snapshot_url=ABS_URL, snapshot_path=str(f),
    )
    assert ok is True
    assert _payload(hass)["data"]["image"] == "/media/cams/ura/snap%20shots/front%20door.jpg"


@pytest.mark.asyncio
async def test_companion_falls_back_to_absolute_url_outside_media_dirs(tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    other = tmp_path / "elsewhere"
    other.mkdir()
    f = other / "s.jpg"
    f.write_bytes(b"jpg")
    hass, nm = _nm({"local": str(media)}, True)
    await nm._send_companion(
        "t", "m", Severity.HIGH, "notify.mobile_app_x",
        snapshot_url=ABS_URL, snapshot_path=str(f),
    )
    assert _payload(hass)["data"]["image"] == ABS_URL


@pytest.mark.asyncio
async def test_companion_sibling_prefix_dir_is_not_inside(tmp_path):
    # /tmp/x vs /tmp/x2: a string-prefix check would wrongly match.
    media = tmp_path / "x"
    media.mkdir()
    sib = tmp_path / "x2"
    sib.mkdir()
    f = sib / "s.jpg"
    f.write_bytes(b"jpg")
    hass, nm = _nm({"cams": str(media)}, True)
    await nm._send_companion(
        "t", "m", Severity.HIGH, "notify.mobile_app_x",
        snapshot_url=ABS_URL, snapshot_path=str(f),
    )
    assert _payload(hass)["data"]["image"] == ABS_URL


@pytest.mark.asyncio
async def test_pushover_attachment_is_local_path_when_allowed(tmp_path):
    f = tmp_path / "s.jpg"
    f.write_bytes(b"jpg")
    hass, nm = _nm({}, True)
    ok = await nm._send_pushover(
        "t", "m", Severity.HIGH, "ukey",
        snapshot_url=ABS_URL, snapshot_path=str(f),
    )
    assert ok is True
    extra = _payload(hass)["data"]
    assert extra["attachment"] == str(f)
    assert "attachment_url" not in extra


@pytest.mark.asyncio
async def test_pushover_no_attachment_when_not_allowed(tmp_path):
    f = tmp_path / "s.jpg"
    f.write_bytes(b"jpg")
    hass, nm = _nm({}, False)
    await nm._send_pushover(
        "t", "m", Severity.HIGH, "ukey",
        snapshot_url=ABS_URL, snapshot_path=str(f),
    )
    extra = _payload(hass).get("data", {})
    assert "attachment" not in extra
    assert "attachment_url" not in extra


@pytest.mark.asyncio
async def test_pushover_url_only_never_sends_attachment_url():
    hass, nm = _nm({}, True)
    await nm._send_pushover(
        "t", "m", Severity.MEDIUM, "ukey", snapshot_url=ABS_URL,
    )
    payload = _payload(hass)
    assert "attachment_url" not in payload.get("data", {})
    assert "attachment" not in payload.get("data", {})
