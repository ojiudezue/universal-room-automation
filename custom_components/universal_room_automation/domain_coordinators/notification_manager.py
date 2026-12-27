"""Notification Manager — centralized notification delivery and inbound handling.

Handles 6 channel types (Pushover, Companion App, WhatsApp, iMessage, TTS, Alert Lights)
with severity-based routing, per-person config, ack/cooldown/re-fire for
CRITICAL alerts, quiet hours, daily digest mode, and SQLite persistence.

v3.6.29: Initial implementation (C4a).
v3.9.7: C4b — Inbound message parsing, safe word ack, response dict, TTS ack.
v3.9.8: C4b+ — BlueBubbles/iMessage channel, Pushover device targeting fix.
"""

from __future__ import annotations

import asyncio
import contextvars
import logging
import os
import re
from urllib.parse import quote
from collections import defaultdict, deque
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
# functools.partial used for digest scheduling. HA's
# get_hassjob_callable_job_type() explicitly unwraps partials before
# checking iscoroutinefunction (verified Reviewer B 2026-05-26), so this
# works correctly regardless of Python version. Python 3.12+ also fixed
# inspect.iscoroutinefunction(partial) directly. v4.6.15 thread-safety fix.
from functools import partial
from typing import Any

try:
    from enum import StrEnum
except ImportError:
    from enum import Enum

    class StrEnum(str, Enum):
        pass

from homeassistant.components import webhook
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_call_later,
    async_track_time_change,
)
from homeassistant.util import dt as dt_util

from ..const import (
    GARAGE_ARRIVE_ACTION_PREFIX,
    GARAGE_CLOSE_ACTION_PREFIX,
    TRAINING_ACTION_PREFIX,
    CONF_NM_ALERT_LIGHTS,
    CONF_NM_COMPANION_ENABLED,
    CONF_NM_COMPANION_SEVERITY,
    CONF_NM_COOLDOWN_CO,
    CONF_NM_COOLDOWN_DEFAULT,
    CONF_NM_COOLDOWN_FLOODING,
    CONF_NM_COOLDOWN_FREEZE,
    CONF_NM_COOLDOWN_INTRUSION,
    CONF_NM_COOLDOWN_SMOKE,
    CONF_NM_COOLDOWN_WATER_LEAK,
    CONF_NM_ENABLED,
    CONF_NM_IMESSAGE_ENABLED,
    CONF_NM_IMESSAGE_SEVERITY,
    CONF_NM_LIGHTS_ENABLED,
    CONF_NM_LIGHTS_SEVERITY,
    CONF_NM_PERSONS,
    CONF_NM_PERSON_COMPANION_SERVICE,
    CONF_NM_PERSON_DELIVERY_PREF,
    CONF_NM_PERSON_DIGEST_CHANNELS,
    CONF_NM_PERSON_DIGEST_EVENING,
    CONF_NM_PERSON_DIGEST_EVENING_ENABLED,
    CONF_NM_PERSON_DIGEST_MORNING,
    CONF_NM_PERSON_ENTITY,
    CONF_NM_PERSON_IMESSAGE_HANDLE,
    CONF_NM_PERSON_PUSHOVER_DEVICE,
    CONF_NM_PERSON_PUSHOVER_KEY,
    CONF_NM_PERSON_WHATSAPP_PHONE,
    CONF_NM_PUSHOVER_ENABLED,
    CONF_NM_PUSHOVER_SERVICE,
    CONF_NM_PUSHOVER_SEVERITY,
    CONF_NM_QUIET_MANUAL_END,
    CONF_NM_QUIET_MANUAL_START,
    CONF_NM_QUIET_USE_HOUSE_STATE,
    CONF_NM_SAFE_WORD,
    CONF_NM_SILENCE_DURATION,
    CONF_NM_TTS_ENABLED,
    CONF_NM_TTS_SEVERITY,
    CONF_NM_TTS_SPEAKERS,
    CONF_NM_WHATSAPP_ENABLED,
    CONF_NM_WHATSAPP_SENDER_ENTRY,
    NM_WHATSAPP_SENDER_DEFAULT,
    CONF_NM_WHATSAPP_SEVERITY,
    DEFAULT_NM_COMPANION_SEVERITY,
    DEFAULT_NM_COOLDOWN_CO,
    DEFAULT_NM_COOLDOWN_DEFAULT,
    DEFAULT_NM_COOLDOWN_FLOODING,
    DEFAULT_NM_COOLDOWN_FREEZE,
    DEFAULT_NM_COOLDOWN_INTRUSION,
    DEFAULT_NM_COOLDOWN_SMOKE,
    DEFAULT_NM_COOLDOWN_WATER_LEAK,
    DEFAULT_NM_IMESSAGE_SEVERITY,
    DEFAULT_NM_LIGHTS_SEVERITY,
    DEFAULT_NM_PUSHOVER_SEVERITY,
    DEFAULT_NM_SILENCE_DURATION,
    DEFAULT_NM_TTS_SEVERITY,
    DEFAULT_NM_WHATSAPP_SEVERITY,
    DOMAIN,
    NM_DIGEST_CHANNELS,
    CONF_NM_BUCKET_CAPACITY,
    CONF_NM_BUCKET_REFILL_PER_MIN,
    CONF_NM_DRY_RUN,
    DEFAULT_NM_DRY_RUN,
    NM_BOOT_SETTLE_LOCATION_KEYED_HAZARDS,
    NM_BOOT_SETTLE_S,
    NM_BUCKET_CAPACITY_DEFAULT,
    NM_BUCKET_REFILL_PER_MIN_DEFAULT,
    NM_CRITICAL_REPEAT_INTERVAL,
    NM_REPEAT_PHASE1_S,
    NM_REPEAT_PHASE1_WINDOW_S,
    NM_REPEAT_PHASE2_S,
    NM_REPEAT_DAILY_AFTER_S,
    NM_REPEAT_HOME_CAP_S,
    NM_REPEAT_CAP_AWAY_STATES,
    NM_REPEAT_HOME_BUDGET_RESET_S,
    NM_SECURITY_ACK_HAZARDS,
    # NM-IMAGE-1 (2026-08-11): security-image force-immediate.
    NM_HAZARD_EXTERIOR_PERSON,
    NM_REPEAT_SKIPPED_ONE_PER_VISIT,
    NM_REPEAT_SKIPPED_ONE_PER_EPISODE,
    PERIMETER_VISIT_GAP_S,
    NM_SECURITY_HAZARDS,
    NM_ROUTE_REASON_FORCE_IMMEDIATE_SECURITY_IMAGE,
    NM_ROUTE_REASON_DND_SUPPRESSED_SECURITY_IMAGE,
    CONF_NM_PERSON_SAFE_WORD,
    CONF_NM_SECURITY_ACK_PERSONS,
    NM_DEDUP_CRITICAL,
    NM_DEDUP_HIGH,
    NM_DEDUP_LOW,
    NM_DEDUP_MEDIUM,
    NM_OVERFLOW_QUEUE_MAX,
    NM_REPEAT_INTERVAL_LIFE_SAFETY,
    NM_REPEAT_INTERVAL_NON_LIFE_SAFETY,
    NM_SCHEDULED_LIFE_SAFETY_HAZARDS,
    NM_INTRUDER_REPEAT_OFFSETS_S,
    NM_LS_POST_ACK_REPAGE,
    NM_LS_ACKED_CLEAR_POLL_S,
    NM_LS_REPEAT_OFFSETS_S,
    NM_LS_REPEAT_TAIL_S,
    NM_REPEAT_CHANNELS,
    NM_REPEAT_DUE_SLACK_S,
    NM_REPEAT_ESCALATION_CHANNELS,
    NM_REPEAT_FALLBACK_CHANNELS,
    NM_REPEAT_GENTLE_ENABLED,
    NM_REPEAT_SPEECH_ON,
    NM_SUMMARY_LINE_TRIPWIRE_S,
    NM_SUMMARY_TAIL_HAZARDS,
    NM_INTRUDER_SUMMARY_ONLY,
    NM_DELIVERY_DIGEST,
    NM_DELIVERY_IMMEDIATE,
    NM_DELIVERY_OFF,
    RETENTION_NOTIFICATION_LOG,
    VERSION,
    WEBHOOK_BB_ID,
    # NM Cycle C (2026-07-20) — matrix, DND-bypass, mute-shortcut keys.
    CONF_NM_PERSON_ROUTING_MATRIX,
    CONF_NM_PERSON_HAZARD_OVERRIDES,
    CONF_NM_PERSON_DND_BYPASS_SEVERITIES,
    CONF_NM_MUTE_DEFAULT_DURATION_MINUTES,
    DEFAULT_NM_PERSON_DND_BYPASS_SEVERITIES,
    DEFAULT_NM_MUTE_DEFAULT_DURATION_MINUTES,
    SERVICE_NM_MUTE_PERSON_CHANNEL,
    NM_CHANNELS_KNOWN,
    # Halo S1b: NM panel channel.
    CONF_ENTRY_TYPE,
    CONF_ROOM_NAME,
    ENTRY_TYPE_ROOM,
    STATE_OCCUPIED,
    EVENT_HALO_READY,
    HALO_DOMAIN,
    NM_PANEL_CALL_TIMEOUT_S,
    NM_PANEL_COORDINATORS,
    NM_PANEL_HOUSEWIDE_HAZARDS,
    NM_PANEL_LEASE_TTL_MIN_DEFAULT,
    NM_PANEL_LEVEL_MAP,
    NM_PANEL_NIGHT_STATES,
    NM_PANEL_OWNER,
    NM_PANEL_TARGET_ADJACENT_ENABLED,
    NM_PANEL_TARGET_SOURCE_ROOM_ENABLED,
    NM_PANEL_TARGET_ZONE_ENABLED,
    NM_PANEL_TTL_S_MAX,
    NM_PANEL_TTL_S_MIN,
)
from .base import Severity
from ._nm_cycle_a import is_life_safety_hazard, nm_cycle_a_knob
from .energy_pool import _parse_hhmm
from .signals import SIGNAL_NM_ALERT_STATE_CHANGED, SIGNAL_NM_ENTITIES_UPDATE

_LOGGER = logging.getLogger(__name__)

# NM-ROUTING-FORM-UNREAD-1 D4: per-person keys the Coordinator Manager routing
# form saves at the top level of the options as {person_id: value}.
_NM_FORM_PERSON_KEYS = (
    CONF_NM_PERSON_ROUTING_MATRIX,
    CONF_NM_PERSON_HAZARD_OVERRIDES,
    CONF_NM_PERSON_DND_BYPASS_SEVERITIES,
)

# NM-ACK-CLEARS-ALL: bulk-ack authority levels for async_acknowledge.
BULK_ACK_TRUSTED = "trusted"
BULK_ACK_NON_SECURITY = "non_security"


class AlertState(StrEnum):
    """Notification Manager alert state machine states."""

    IDLE = "idle"
    ALERTING = "alerting"
    REPEATING = "repeating"
    COOLDOWN = "cooldown"
    RE_EVALUATE = "re_evaluate"


# Severity string to Severity enum mapping
SEVERITY_MAP: dict[str, Severity] = {
    "LOW": Severity.LOW,
    "MEDIUM": Severity.MEDIUM,
    "HIGH": Severity.HIGH,
    "CRITICAL": Severity.CRITICAL,
}

# Dedup windows per severity (seconds)
DEDUP_WINDOWS: dict[Severity, int] = {
    Severity.CRITICAL: NM_DEDUP_CRITICAL,
    Severity.HIGH: NM_DEDUP_HIGH,
    Severity.MEDIUM: NM_DEDUP_MEDIUM,
    Severity.LOW: NM_DEDUP_LOW,
}

# Light patterns consolidated from Safety + Security
LIGHT_PATTERNS: dict[str, dict[str, Any]] = {
    "fire": {"color": (255, 100, 0), "effect": "flash", "interval_ms": 250},
    "smoke": {"color": (255, 100, 0), "effect": "flash", "interval_ms": 250},
    "water_leak": {"color": (0, 0, 255), "effect": "pulse", "interval_ms": 1000},
    "flooding": {"color": (0, 0, 255), "effect": "pulse", "interval_ms": 500},
    "carbon_monoxide": {"color": (255, 100, 0), "effect": "flash", "interval_ms": 500},
    "co": {"color": (255, 100, 0), "effect": "flash", "interval_ms": 500},
    "freeze_risk": {"color": (100, 150, 255), "effect": "pulse", "interval_ms": 1000},
    "warning": {"color": (255, 255, 0), "effect": "pulse", "interval_ms": 1000},
    "intruder": {"color": (255, 0, 0), "effect": "flash", "interval_ms": 200},
    "armed": {"color": (255, 0, 0), "effect": "solid", "brightness": 30},
    "investigate": {"color": (255, 255, 0), "effect": "pulse", "interval_ms": 800},
    "arriving": {"color": (255, 180, 100), "effect": "fade", "interval_ms": 2000},
    "sequential": {"color": None, "effect": "sequential", "interval_ms": 300},
}

# Cooldown config key mapping
COOLDOWN_CONFIG: dict[str, tuple[str, int]] = {
    "smoke": (CONF_NM_COOLDOWN_SMOKE, DEFAULT_NM_COOLDOWN_SMOKE),
    "fire": (CONF_NM_COOLDOWN_SMOKE, DEFAULT_NM_COOLDOWN_SMOKE),
    "carbon_monoxide": (CONF_NM_COOLDOWN_CO, DEFAULT_NM_COOLDOWN_CO),
    "co": (CONF_NM_COOLDOWN_CO, DEFAULT_NM_COOLDOWN_CO),
    "flooding": (CONF_NM_COOLDOWN_FLOODING, DEFAULT_NM_COOLDOWN_FLOODING),
    "water_leak": (CONF_NM_COOLDOWN_WATER_LEAK, DEFAULT_NM_COOLDOWN_WATER_LEAK),
    "freeze_risk": (CONF_NM_COOLDOWN_FREEZE, DEFAULT_NM_COOLDOWN_FREEZE),
    "intrusion": (CONF_NM_COOLDOWN_INTRUSION, DEFAULT_NM_COOLDOWN_INTRUSION),
}


# =========================================================================
# C4b: Response dictionary for inbound message parsing
# =========================================================================

# VISION-INTERIOR-SIGHTINGS-1 D3: the describe command (text channels only).
_DESCRIBE_PREFIX = "describe "
_DESCRIBE_CHANNELS = frozenset({"imessage", "whatsapp"})

RESPONSE_COMMANDS: dict[str, str] = {
    # Acknowledge
    "1": "ack", "ack": "ack", "ok": "ack", "acknowledge": "ack", "a": "ack",
    # Status
    "2": "status", "status": "status", "s": "status", "info": "status",
    # Silence
    "3": "silence", "stop": "silence", "silence": "silence",
    "mute": "silence", "quiet": "silence",
    # Help
    "help": "help", "?": "help", "h": "help",
}

RESPONSE_DICT_TEXT = "Reply: 1=Ack  2=Status  3=Silence"
CRITICAL_RESPONSE_TEXT = (
    "Reply with your safe word to acknowledge.\n"
    "Reply: 2=Status  3=Silence non-critical alerts (30 min)"
)
WEBHOOK_ID = f"{DOMAIN}_pushover_reply"

# v5.37.1: "all quiet" heartbeat digest. When True, digest-pref recipients
# receive a minimal "all quiet" summary on their scheduled tick even when
# nothing is pending and the optimizer has no section — so "no digest" is
# distinguishable from "broken". Kill switch — set False to restore the
# prior silent-skip behavior (reviewed-change rung).
NM_DIGEST_HEARTBEAT_ENABLED = True
# Gentle summary line on a DB error (review G: plain wording). Never marks the
# alarm as shown (A-LOW-2), so the missing-line trip-wire still fires.
NM_LS_SUMMARY_UNAVAILABLE_LINE = "Alarm status unavailable; check Home Assistant."

# NM-NO-CHANNEL-FIRED-1 (2026-11-13). Audit-row outcome labels + the
# channel label of a channel-agnostic digest-queue row written when legacy
# routing gives a digest-pref recipient no channel at a sub-HIGH severity.
NM_BUCKET_NO_CHANNEL_FIRED = "no_channel_fired"
NM_BUCKET_DIGEST_QUEUED = "digest_queued"
NM_DIGEST_FALLBACK_CHANNEL = "digest"
# Zero-route trip-wire. Rung-1 module constants (reviewed change): they bound
# an integrity alarm, not operator policy. Threshold = no_channel_fired audit
# rows inside the rolling window that raise ONE HIGH NM alert (HIGH is the
# lowest severity that is forced immediate, so it reaches any channel whose
# gate is <= HIGH). Pre-fix the house logged ~43/day; post-fix the expected
# rate is ~0, so 20/day is a real routing hole. 0 disables (kill switch).
# The cooldown equals the window: at most one trip-wire alert per window.
# In-memory only: a restart re-arms with an empty window (by design — the
# next window will re-trip if the hole persists).
NM_NO_ROUTE_TRIPWIRE_COUNT = 20
NM_NO_ROUTE_TRIPWIRE_WINDOW_S = 86400

# NM-IMESSAGE-OUTBOUND-DEAD-1 (PLANNING_nm_dead_channel_alert.md): dead
# message-channel alert. Rung-1 module constants (reviewed change): they
# bound an integrity alarm, not operator policy.
# NM_CHANNEL_DEAD_ALERT_H: hours a message channel (pushover / companion /
# whatsapp / imessage) must fail every send, measured from its first failure
# after its last success and across restarts, before NM opens a dead-channel
# episode (persistent notification + anomaly row + one HIGH alert).
# 6 h skips the 2 h 10-18 transient and still holds ~5 sends on iMessage's
# quietest measured day. KILL SWITCH: 0 = feature off (no episode, no Store
# writes, no persistent notification, no anomaly row).
NM_CHANNEL_DEAD_ALERT_H = 6
# NM_CHANNEL_DEAD_MIN_FAILURES: consecutive failures also required, so one
# send 6 h ago plus one failure now is not "dead". Same value as the inline
# degraded threshold in _update_channel_health (left unnamed there).
NM_CHANNEL_DEAD_MIN_FAILURES = 3
NM_CHANNEL_DEAD_KIND = "nm_channel_dead"
NM_CHANNEL_DEAD_STORE_KEY = f"{DOMAIN}.nm_channel_dead"
NM_CHANNEL_DEAD_PN_PREFIX = "ura_nm_channel_dead_"
_NM_CHANNEL_DEAD_ENABLE_KEYS = {
    "pushover": CONF_NM_PUSHOVER_ENABLED,
    "companion": CONF_NM_COMPANION_ENABLED,
    "whatsapp": CONF_NM_WHATSAPP_ENABLED,
    "imessage": CONF_NM_IMESSAGE_ENABLED,
}


def _dead_channel_store(hass: Any) -> Any:
    """Store for the dead-channel failure clock (pattern room_entities.py)."""
    from homeassistant.helpers.storage import Store  # noqa: PLC0415

    return Store(hass, 1, NM_CHANNEL_DEAD_STORE_KEY)

# Echo-loop guard knobs (2026-08-05 BlueBubbles echo incident). Rung-1
# module constants: changing these should require review — they bound a
# spam-loop breaker, not operator policy. 0 for NM_ECHO_GUARD_TTL_S
# disables the echo-match rail (kill switch); the reply min-interval has
# no kill switch by design (a floor of seconds between auto-replies can
# never suppress a legitimate command RESPONSE, only slow a machine loop).
NM_ECHO_GUARD_TTL_S = 600
# Review A H-1: sized for real fan-out (per-recipient sends + digest +
# repeat-cycle bodies all record); dedup-on-append keeps identical
# per-recipient bodies to one slot so eviction tracks distinct texts.
NM_ECHO_GUARD_BUFFER_LEN = 100
NM_REPLY_MIN_INTERVAL_S = 30.0
# NM-INBOUND-IGNORE-AGENT-PREFIX-1: inbound texts that start with one of these
# prefixes are messages another of the operator's agents (Factotum) sent to
# the operator over BlueBubbles/WhatsApp; their echo must never be parsed as a
# command. Rung 1 (narrows the command trust boundary). Kill switch: ().
NM_INBOUND_IGNORE_PREFIXES: tuple[str, ...] = (
    "\U0001F9ED Factotum",
    # Uptime Kuma monitor alerts sent over BlueBubbles echo back as inbound
    # and drew "Unknown command" auto-replies (11-30 notification_inbound).
    "\U0001F3E0 Kuma",
    # The operator's HomeLab agent sends over the same iMessage account;
    # "HomeLab:", "HomeLab ALERT:" and "HomeLab resolved:" all echo back as
    # inbound (~56 "Unknown command" replies/day measured 12-02).
    "\U0001F3E0 HomeLab",
)
# NM-INBOUND-IGNORE-AGENT-PREFIX-1 (operator 11-12): a real command is one
# short line, so an unrecognised inbound that is multi-line or longer than
# this many chars (after strip) gets no reply; the inbound row is still
# logged as "unknown_suppressed". Rung 1. Kill switch: 0 (reply to all).
NM_UNKNOWN_REPLY_MAX_LEN = 80
# Reply to a short unrecognised text. Flag-independent on purpose: "help"
# lists the diag menu when NM_DIAG_ENABLED, so this never names a disabled
# feature. Keep RESPONSE_DICT_TEXT unchanged for its other uses.
NM_UNKNOWN_REPLY_TEXT = (
    "Sorry, I didn't understand that. Reply 1=Ack, 2=Status, 3=Silence, "
    "or 'help' for more."
)


def _nm_prefix_norm(text: str) -> str:
    """Casefold and drop U+FE0F / zero-width / BOM chars for prefix matching."""
    for ch in ("\ufe0f", "\u200b", "\u200c", "\u200d", "\ufeff"):
        text = text.replace(ch, "")
    return text.strip().casefold()
# Review B B1: rail 2 scopes to the channels where the echo mechanism
# exists (BB webhook sync-back). Companion/pushover cannot self-echo;
# gating them would only degrade the interactive ack UX.
NM_REPLY_RATE_LIMITED_CHANNELS = ("imessage", "whatsapp")
# Review A H-2: reply kinds never swallowed by rail 2 — a security deny
# must always be answered or a repeat unauthorized attempt reads as
# success. Echo-safety holds: the deny text is rail-1 dropped on return.
NM_REPLY_RATE_LIMIT_EXEMPT_COMMANDS = (
    "safe_word_unauthorized",
    # SAFEWORD-WINDOW-1 fix-up C-LOW-3: cap-reject feedback must never be
    # rate-dropped — otherwise an operator retrying "duke 5h" quickly
    # would get silent no-op and think the feature broke.
    "safe_word_window_rejected",
)

# SAFEWORD-WINDOW-1: "duke Nh" / "duke Nm" pre-parse (see
# docs/planning/PLANNING_safeword_window.md). Rung-1 module constants —
# changing them requires review (bounds a rare-fire security-alert path).
# Kill switch: NM_SAFEWORD_WINDOW_ENABLED=False → pre-parse skipped,
# bare "duke" continues to ack normally with no window semantics.
# Hard cap 180 min (3h): a longer perimeter blackout is a category of
# physical-security risk; over-cap requests are REJECTED with a reply
# (not silently clamped) so operator intent is never hidden.
NM_SAFEWORD_WINDOW_ENABLED: bool = True
NM_SAFEWORD_WINDOW_MAX_MIN: int = 180
NM_SAFEWORD_WINDOW_MIN_MIN: int = 1
# Parse "<word> N[h|m]" — n>=1 digit, unit h or m. Anchored, single
# trailing token; whitespace between word and duration required so
# "duke2h" as a literal safeword still matches _match_safe_word.
_NM_SAFEWORD_WINDOW_RE = re.compile(
    r"^(?P<word>.+?)\s+(?P<n>\d+)\s*(?P<unit>[hm])$"
)

# NM-RECOVERY-AGEBOUND-1 (2026-08-14). Rung-1 module constant: boot
# recovery in `_recover_state_from_db` walks `get_active_critical`
# newest-first with no freshness bound, which resurrected a 326-row
# historical backlog of unacked CRITICALs after the twin-eaten incident.
# `get_active_critical` is also called by ack/cooldown/inbound paths that
# legitimately want the current row regardless of age — so the bound
# lives at the recovery caller, NOT in the DAO. Kill switch: set to 0
# for unbounded (restores pre-fix behavior — recovery will resurrect any
# unacked CRITICAL row). Requires review to change (safety-adjacent).
NM_RECOVERY_MAX_AGE_H = 24.0

# NM-INBOUND-HOUSE-QUERIES-1 (docs/planning/PLANNING_nm_diag_text_menu.md):
# read-only "diag" house-status menu over inbound text. Rung-1 constants —
# they bound a new inbound path next to the CRITICAL-ack parser, so changing
# them requires review.
# Kill switches on this branch, and what each covers (Review A A4):
# - NM_DIAG_ENABLED: the diag menu only. False -> no diag token is ever
#   resolved and _process_inbound_reply is byte-identical to the pre-cycle
#   code (the I4 oracle diffs exactly this function).
# - NM_WHATSAPP_INBOUND_ENABLED: WhatsApp inbound ingestion
#   (_parse_whatsapp_event). False -> every WhatsApp inbound is ignored, as it
#   effectively was before the bridge-key fix.
# - Companion person attribution (_person_for_companion_event) has no switch:
#   it only lets status / silence / text-input replies reach the tapping
#   person; an unresolvable user keeps the pre-fix no-reply behaviour.
NM_DIAG_ENABLED: bool = True
# WhatsApp inbound: the self-chat, or the safe word only from a configured
# person on the configured sender line (NM-WHATSAPP-SECOND-LINE-SENDER-1).
# Rung 1: widening a command trust boundary must require review.
# Kill switch: False drops every WhatsApp inbound.
NM_WHATSAPP_INBOUND_ENABLED: bool = True
# NM-WHATSAPP-SECOND-LINE-SENDER-1 (rung 1). When a send carrying the chosen
# sender entry's config_entry_id raises ServiceValidationError (the entry
# unloaded between the pre-check and the call; wa_bridge raises before any
# send), retry this many times without the key so the default line sends.
# 0 = no retry (the pre-check fallback still applies).
NM_WHATSAPP_SENDER_RETRY: int = 1
# Rung 1 safety bound: a configured phone shorter than this (digits only)
# cannot identify a person on the second line (strict matcher).
NM_WHATSAPP_STRICT_PHONE_MIN_DIGITS: int = 10
# stuck_signal kind for the sender-fallback trip-wire (alerts went silent
# again because the chosen line is unusable).
NM_WHATSAPP_SENDER_FALLBACK_KIND = "nm_whatsapp_sender_fallback"
# Rung 1 (fix-up B2): a sender fallback while HA is not yet running, or
# within this many seconds of NM setup (boot / CM reload, when the sender
# entry may still be loading), logs but does not page and does not consume
# the trip-wire latches. 0 = page immediately (pre-fix-up behaviour).
NM_WHATSAPP_SENDER_BOOT_GRACE_S: int = 120
# NM-WHATSAPP-SECOND-LINE-SENDER-1 residual (rung 1, v5.109.20): per-sending-
# line rate cap, applied ONLY to alerts leaving on a non-default sender line
# (the second number was banned once, 2026-12-06, ~1 h after automated sends
# began; the old homelab engine kept <=1 per 30 s and <=20 per hour). The main
# self-chat line is never capped. Exempt: HIGH+ life-safety alerts and replies
# (the second-line safe-word confirmation). Over cap = not sent on WhatsApp,
# _send_whatsapp returns False, counted in `whatsapp_line_rate_limited`.
# In-memory: a restart resets the window. Kill switch: 0 disables that limit.
NM_WHATSAPP_LINE_MIN_GAP_S: int = 30  # 0 = no minimum gap
NM_WHATSAPP_LINE_MAX_PER_HOUR: int = 20  # 0 = no hourly cap
# Sliding window for both hourly caps; 0 empties the window on every check,
# which disables BOTH hourly caps (the per-chat min gaps still apply).
NM_WHATSAPP_LINE_WINDOW_S: int = 3600
# Life-safety sends on the sender line get their own LOOSER limits (operator
# 2026-12-27): a flapping smoke/leak sensor must not burst the line banned
# 12-06 that also carries Hermes; push/Pushover/speakers stay uncapped, so the
# alert still reaches the operator. Both classes check against ONE per-line
# window of real sends (life-safety sends also count toward the ordinary cap).
NM_WHATSAPP_LINE_LS_MIN_GAP_S: int = 10  # 0 = no minimum gap
NM_WHATSAPP_LINE_LS_MAX_PER_HOUR: int = 60  # 0 = no hourly cap
# Fix-up B1: the line a WhatsApp REPLY goes out on (the line its inbound
# arrived on). "" = the default (main) line, i.e. no config_entry_id. Set
# per inbound by _process_inbound_reply; alerts never read it.
_NM_WA_REPLY_LINE: contextvars.ContextVar[str] = contextvars.ContextVar(
    "nm_wa_reply_line", default=""
)


def _is_service_validation_error(err: BaseException) -> bool:
    """True for HA's ServiceValidationError (what wa_bridge raises for an
    unknown or unloaded config_entry_id, before any send)."""
    try:
        from homeassistant.exceptions import ServiceValidationError  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return False
    return isinstance(err, ServiceValidationError)
# Review B LOW-4: drop a WhatsApp inbound whose (from, timestamp, body) was
# already processed within this many seconds, so a bridge replay after a
# reconnect can never re-apply a safe word or a silence. Rung 1. Kill switch:
# 0 disables dedup. Payloads without a bridge timestamp are not deduped.
NM_WHATSAPP_DEDUP_TTL_S: int = 600
# WhatsApp send service domains, in preference order: ha-wa-bridge 3.x
# (`wa_bridge`), then the 2.x domain. The last entry is used when neither
# service is registered, so the failure logs and marks channel health.
NM_WHATSAPP_SERVICE_DOMAINS: tuple[str, ...] = ("wa_bridge", "whatsapp")
# PERIMETER-IDENTITY-FOLLOWUP-1 (v5.107.5, rung 1): Pushover priority for a
# quiet follow-up (`async_notify(quiet=True)`). Pushover priorities: -2 no
# alert, -1 quiet, 0 normal, 1 high (bypasses the user's quiet hours). 0 is
# a normal notification with the device's default sound, never the siren.
NM_QUIET_PUSHOVER_PRIORITY: int = 0
# PERIMETER-FP D7 fix-up (review A-M1 / B-MED-1): `notification_log.delivered`
# value for an immediate send that FAILED. 0 is the digest-queue marker
# (`get_pending_digest` reads `delivered = 0`) and 1/2 mean delivered
# (`delivered > 0` readers); -1 is read by neither, so a failed send is
# recorded without being re-queued into the next digest.
NM_DELIVERED_FAILED: int = -1

# ---------------------------------------------------------------------------
# NM alerts cycle 1 (PLANNING_nm_alerts_cycle1_noise_and_no_void.md §6).
# All rung-1 module constants: changing one needs a reviewed code change.
# ---------------------------------------------------------------------------
# D2 no-void: hold an alert that reached no channel for the recipient's next
# summary. KILL SWITCH False = the quiet-hours early return stays at its
# original spot with no writes, no held writes anywhere, and the summary
# reader / timers are not widened (byte-identical pre-cycle).
NM_HOLD_FOR_SUMMARY_ENABLED: bool = True
# Morning summary time for a recipient with no stored morning time (matches
# the persons-step default).
NM_HELD_SUMMARY_DEFAULT_TIME: str = "08:00"
# A non-digest recipient's summary reads held rows newer than this; older
# ones are drained by the high-water mark without being shown.
NM_HELD_LOOKBACK_H: int = 30
# Trip-wire: a held row older than this and still unsummarised raises the
# `nm_held_not_summarised` stuck signal. 0 = trip-wire off.
NM_HELD_ROW_MAX_AGE_H: int = 30
NM_HELD_STUCK_KIND: str = "nm_held_not_summarised"
# Audit outcome of a held row.
NM_BUCKET_HELD_FOR_SUMMARY: str = "held_for_summary"
# D1.3 life-safety floor fallback channel order (phone first). Empty tuple =
# no floor fallback.
NM_LS_FLOOR_FALLBACK_ORDER: tuple[str, ...] = (
    "companion", "pushover", "whatsapp", "imessage",
)
NM_ROUTE_REASON_LS_FLOOR_FALLBACK: str = "ls_floor_fallback"
# D1.4 owner fallback (operator 12-23). False = no owner fallback (not
# recommended: an empty recipient list then silences life safety).
NM_LS_OWNER_FALLBACK_ENABLED: bool = True
NM_ROUTE_REASON_LS_OWNER_FALLBACK: str = "ls_owner_fallback"
NM_LS_NO_RECIPIENT_ISSUE_ID: str = "nm_no_life_safety_recipient"
# D3 page once: only life-safety hazards take the repeat/ack slot.
# False = every CRITICAL repeats (pre-cycle).
NM_REPEAT_LIFE_SAFETY_ONLY: bool = True
# NM multi-alarm repeat (PLANNING_nm_multi_alarm_repeat.md §10). Rung 1:
# life-safety behaviour changes only by reviewed code. False = the slot-only
# behaviour (derive, "Also unacked" line, union routing, other leases, the
# LS-over-LS lease keep, cadence hint, ack promote + retry, per-alarm safe
# word, boot stale sweep + multi-key recovery, resume load, trip-wire and
# stop-on-clear all off). Always-on regardless: ack ep0 guard, owner clear
# after the guard, location-aware slot ack, episode id at recovery, cadence
# functions lifted to parameters, diagnostics attributes.
NM_LS_MULTI_ENABLED: bool = True
# §7A stop on a verified clear (operator Q1). False = latch until ack.
# Effective only when NM_LS_MULTI_ENABLED is True.
NM_LS_STOP_ON_CLEAR: bool = True
# Retry after an ack-promote / boot derive returned None. 0 = no retry.
NM_LS_RELOAD_RETRY_S: int = 30
# Max "Also unacked" lines (text only; cadence and ack set never capped).
# 0 = only "and N more".
NM_LS_ALSO_LINE_MAX: int = 5
# Trip-wire grace (row logged -> slot loaded across send awaits). 0 = off.
NM_LS_ORPHAN_GRACE_S: int = 120
# One HIGH per stuck key set per this many seconds.
NM_LS_ORPHAN_RENOTIFY_S: int = 3600
# Continuous clear per contributor before a stop. Must stay >= Safety's
# HAZARD_MIN_HOLD_S (300) and > the 60 s CRITICAL dedup (INV-CLEAR-RELAPSE;
# pinned by test_clear_hold_exceeds_dedup_windows).
NM_LS_CLEAR_HOLD_S: int = 300
# False = a clear stops repeats with the audit row only (no message).
NM_LS_ALL_CLEAR_NOTIFY: bool = True
# A clearable key "unknown" (dead / unmapped / unstamped contributor) this
# long while unacked raises nm.ls_clear_unknown_persistent. 0 = off.
NM_LS_CLEAR_UNKNOWN_WARN_S: int = 1800
NM_ROUTE_REASON_LS_CLEARED: str = "ls_cleared"
NM_ROUTE_REASON_STALE_ON_BOOT: str = "stale_on_boot"
# Review B-MED-3: the two multi-alarm trip-wire notices are HIGH (never the
# repeat slot) but bypass quiet hours like life safety: a silent life-safety
# alarm at 03:00 must not wait for the morning summary.
NM_LS_TRIPWIRE_HAZARDS: frozenset[str] = frozenset({
    "nm_ls_alarm_unrepeated", "nm_ls_clear_unknown_persistent",
    "nm_ls_alarm_unrouted", "nm_ls_derive_failing",
})
# Review D-L6: consecutive repeat rounds whose alarm-set read failed before
# a WARNING anomaly says other alarms may be going unlisted. Module constant
# (review-gated): a protocol window, not an operator policy.
NM_LS_DERIVE_FAIL_ROUNDS: int = 3
# D4 home-and-awake security = one quiet push. Empty set = off.
NM_HOME_AWAKE_STATES: frozenset[str] = frozenset({
    "home_day", "home_evening", "waking", "arriving", "guest",
})
# Push-capable channels for the one quiet push, in order. Empty tuple = the
# quiet form without the one-channel cap.
NM_HOME_AWAKE_PUSH_ORDER: tuple[str, ...] = ("companion", "pushover")
NM_MATRIX_BRANCH_HOME_AWAKE_QUIET: str = "home_awake_quiet"
# D5 summary grouped by (hazard, place). False = one line per row (pre-cycle).
NM_DIGEST_GROUPING_ENABLED: bool = True
# D6 out-of-box defaults derived from the registries. False = absent keys
# read as today (no derived recipients, absent channel enables = False).
NM_DERIVE_DEFAULTS_ENABLED: bool = True
# Debounce for registry bursts (person / mobile_app) before re-deriving.
NM_DERIVE_DEBOUNCE_S: int = 10
# Hazard used to ask "does a recipient have a life-safety route" when the
# Repairs issue is re-checked on an options refresh (a base-set member).
_NM_LS_PROBE_HAZARD: str = "smoke"
# Flag on a derived recipient dict (nm_derive.LS_ONLY_FLAG).
_NM_LS_ONLY_FLAG: str = "_life_safety_only"
_NM_CHANNEL_ENABLE_KEYS: dict[str, str] = {
    "pushover": CONF_NM_PUSHOVER_ENABLED,
    "companion": CONF_NM_COMPANION_ENABLED,
    "whatsapp": CONF_NM_WHATSAPP_ENABLED,
    "imessage": CONF_NM_IMESSAGE_ENABLED,
    "tts": CONF_NM_TTS_ENABLED,
    "lights": CONF_NM_LIGHTS_ENABLED,
}
_NM_HANDLE_KEYS: dict[str, str] = {
    "pushover": CONF_NM_PERSON_PUSHOVER_KEY,
    "companion": CONF_NM_PERSON_COMPANION_SERVICE,
    "whatsapp": CONF_NM_PERSON_WHATSAPP_PHONE,
    "imessage": CONF_NM_PERSON_IMESSAGE_HANDLE,
}
# How long after "diag" a bare digit maps to a menu item. 0 -> names only
# (digits never map; the menu lists words).
NM_DIAG_MENU_WINDOW_S: int = 120
# After a send closed the window (send rail), a bare 1/2/3 within this many
# seconds of the window opening gets a "menu closed" notice (no effect) when
# no alert reply is expected. 0 -> no notice, digits go straight to legacy.
NM_DIAG_CLOSED_NOTICE_S: int = 300
# Diag loop backstop per (person, channel). NOT a kill switch.
NM_DIAG_REPLY_BUDGET: int = 10
NM_DIAG_REPLY_BUDGET_WINDOW_S: int = 600
# Reply cap incl. the channel title prefix (Pushover message limit is 1024
# chars, https://pushover.net/api, verified 2026-11-07).
NM_DIAG_MAX_REPLY_CHARS: int = 900
# Longest title prefix a reply carries ("*URA*\n" on WhatsApp).
_NM_DIAG_TITLE_PREFIX_LEN = len("*URA*\n")
DIAG_ITEMS: tuple[str, ...] = (
    "doors", "garage", "who", "hvac", "energy", "alerts", "health",
)
# Exact whole-text match only (no first-token / substring parse — I3).
DIAG_COMMANDS: dict[str, str] = {
    "diag": "menu", "menu": "menu", "house": "menu",
    **{item: item for item in DIAG_ITEMS},
}
DIAG_MENU_TEXT = (
    "House menu (reply number or word):\n"
    "1 doors  2 garage  3 who\n"
    "4 hvac   5 energy  6 alerts\n"
    "7 health"
)
DIAG_MENU_WORDS_TEXT = (
    "House menu (reply a word):\n"
    "doors garage who hvac\n"
    "energy alerts health"
)
DIAG_MENU_ALERT_TEXT = (
    "Alert active: numbers mean ack/status/silence.\n"
    "Use words: doors garage who hvac\n"
    "energy alerts health"
)
DIAG_BAD_PICK_TEXT = "Pick 1-7 or a name:\ndoors garage who hvac energy alerts health"
DIAG_CLOSED_NOTICE_TEXT = (
    "Menu closed: an alert was just sent.\n"
    "Reply diag to reopen, or use words (ack, silence)."
)
DIAG_HELP_LINE = "diag = house status menu"

# Halo level order (halo/const.py LEVEL_RANK) — used to never downgrade a
# held panel lease (Halo S1b review A2).
_PANEL_LEVEL_RANK = {"info": 1, "warn": 2, "alert": 3, "critical": 4}


def conditioning_live_entity_id(
    hass: Any, location: Any, signal: str, slug: str,
) -> str | None:
    """Live entity read by NM memory conditioning for (location, signal).

    ROOM-OCCUPIED-ENTITY-REGISTRY-RESOLVE-1 D3: ``humidity`` is a room-owned
    URA key, so for a location that IS a room name the registry id of that
    room's humidity sensor is read (None on a registry miss, counted). co2 /
    tvoc (no URA room key) and non-room locations keep the name-built id as
    a logged, counted last-resort fallback.
    """
    from ..room_entities import (  # noqa: PLC0415
        note_name_fallback_read,
        resolve_room_entity_id,
        room_entry_id_for_name,
    )

    if signal == "humidity":
        room_eid = room_entry_id_for_name(hass, str(location))
        if room_eid is not None:
            return resolve_room_entity_id(hass, room_eid, "sensor", signal)
    fallback = f"sensor.{slug}_{signal}"
    note_name_fallback_read(str(location), signal, fallback)
    return fallback


class NotificationManager:
    """Centralized notification delivery for all domain coordinators.

    NOT a BaseCoordinator subclass — does not manage rooms or participate
    in intent/evaluate/action pipeline. Standalone service owned by
    CoordinatorManager, stored in hass.data[DOMAIN]["notification_manager"].
    """

    def __init__(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
    ) -> None:
        """Initialize the Notification Manager."""
        self.hass = hass
        self._config = config

        # State
        self._messaging_suppressed = False
        # B-2026-08-03-3(a): timestamp of the current suppression episode.
        # Set on suppress, cleared on resume. Restored across HA restart via
        # NMDiagnosticsSensor RestoreEntity so the "N days suppressed" figure
        # survives restarts.
        #
        # LOW-A3 (Reviewer A) fix-up: correct the reachability wording.
        # First boot AFTER this fix ships (switch was ON from a prior
        # restart, no persisted _suppressed_since exists) the resync path
        # stamps the current restart time — this is a TRANSITIONAL
        # UNDERREPORT of the true suppression duration and SELF-HEALS on
        # the next OFF→ON flip cycle. The switch-`last_changed` fallback
        # in `_log_nm_suppression_daily_warning` is therefore only
        # reachable when BOTH the NMDiagnosticsSensor restore AND the
        # resync-stamp path miss (a rare cold-boot ordering race), which
        # is why it exists as an honest approximation rather than a
        # primary source.
        self._suppressed_since: datetime | None = None
        self._alert_state = AlertState.IDLE
        self._active_alert_data: dict[str, Any] | None = None
        self._repeat_unsub: CALLBACK_TYPE | None = None
        self._cooldown_unsub: CALLBACK_TYPE | None = None
        self._countdown_task: asyncio.Task | None = None
        self._digest_unsubs: list[CALLBACK_TYPE] = []
        self._action_unsub: CALLBACK_TYPE | None = None

        # NM alerts cycle 1 D6: registry-derived recipients (in memory only;
        # never written to config). Empty until the first derivation run.
        self._derived: Any = None
        self._derived_persons: list[dict[str, Any]] = []
        self._derive_generation: int = 0
        self._derive_started_unsub: CALLBACK_TYPE | None = None
        self._derive_registry_unsub: CALLBACK_TYPE | None = None
        self._derive_debounce_unsub: CALLBACK_TYPE | None = None
        self._derive_device_unsub: CALLBACK_TYPE | None = None
        # Review B-F4: the boot derive task is tracked and cancelled on
        # teardown; a derive finishing after teardown rebuilds no timers.
        self._derive_task: Any = None
        self._derive_torn_down = False
        # NM multi-alarm (review B-MED-2): set first in teardown; every new
        # multi-alarm timer / slot write checks it after its awaits.
        self._ls_torn_down = False
        self._derive_config_fingerprint: Any = None
        # D1.4: owner ids added to the active life-safety episode by the
        # owner fallback (repeat loop + companion ack allowlist read it).
        # Cleared on ack and on boot (in memory only).
        self._ls_owner_fallback_ids: set[str] = set()
        self._ls_owner_fallback_cfgs: dict[str, dict[str, Any]] = {}
        self._ls_owner_issue_active: bool = False
        # D2 held-row trip-wire: last check time (bounded to one per hour).
        self._held_tripwire_checked_at: datetime | None = None
        # NM multi-alarm (§3, §9, §7A). The DB `acknowledged` column is the
        # alarm membership authority; these are hints / timers / counters.
        self._ls_others_min_interval_s: int | None = None
        self._ls_others_snapshot: list[dict[str, Any]] = []
        self._ls_reload_unsub: CALLBACK_TYPE | None = None
        self._ls_tripwire_unsub: CALLBACK_TYPE | None = None
        self._ls_tripwire_last: dict[frozenset, datetime] = {}
        self._ls_unrouted_keys: set[tuple[str, str, str]] = set()
        self._ls_derive_fail_rounds = 0
        # Episode whose slot key a successful derive has listed at least
        # once (slot-liveness may only conclude "acked elsewhere" then).
        self._ls_slot_seen_episode: str | None = None
        # key -> {person_id: channels received in that key's last round}.
        self._ls_paged_this_boot: dict[tuple[str, str, str], dict[str, set[str]]] = {}
        self._ls_unknown_since: dict[tuple[str, str, str], datetime] = {}
        self._ls_clear_verdict_counts: dict[str, int] = {
            "active": 0, "cleared": 0, "unknown": 0,
        }
        self._ls_cleared_total: int = 0
        self._last_ack_still_repeating: list[str] = []
        # NM-REPEAT-SCHEDULE-GENTLE-1 (plan 2.2-2.8). Progress cache over DB
        # truth: key -> {"first_ts", "idx", "last_served_at"}; rebuilt from
        # the per-key repeat audit rows (get_ls_repeat_progress) whenever an
        # entry is missing or its first_ts differs (a new episode).
        self._ls_progress: dict[tuple[str, str, str], dict[str, Any]] = {}
        # Soonest absolute due time over the non-slot alarms (the absolute
        # replacement of _ls_others_min_interval_s) and over all alarms.
        self._ls_others_next_due_at: datetime | None = None
        self._ls_next_due_at: datetime | None = None
        # Person ids that actually got a summary timer (_setup_digest_timers).
        self._summary_timer_ids: set[str] = set()
        # Summary-only keys -> when they became summary-only / last rendered.
        self._ls_summary_only_since: dict[tuple[str, str, str], datetime] = {}
        self._ls_summary_rendered_at: dict[tuple[str, str, str], datetime] = {}
        # Renew-only panel lease timer (2.7).
        self._ls_panel_renew_unsub: CALLBACK_TYPE | None = None
        # Per-key recipients/channels the last combined round paged (S8).
        self._ls_round_paged_last: dict | None = None
        # Fix-up D-MED-4 (operator Q3 "stay quiet"): life-safety keys that
        # were acknowledged while the hazard was still present -> severity
        # rank at ack. Dropped when the source reports the hazard inactive
        # (poll every NM_LS_ACKED_CLEAR_POLL_S) or on a severity increase.
        self._ls_acked_present: dict[tuple[str, str, str], int] = {}
        self._ls_acked_poll_unsub: CALLBACK_TYPE | None = None
        # D2R-HIGH-1: Safety's verified-clear count per record at ack time.
        self._ls_acked_clear_count: dict[tuple[str, str, str], Any] = {}

        # Runtime caches
        self._dedup_cache: dict[str, float] = {}
        self._channel_health: dict[str, dict[str, Any]] = {
            "pushover": {"status": "ok", "last_success": None, "failures": 0},
            "companion": {"status": "ok", "last_success": None, "failures": 0},
            "whatsapp": {"status": "ok", "last_success": None, "failures": 0},
            "imessage": {"status": "ok", "last_success": None, "failures": 0},
            "tts": {"status": "ok", "last_success": None, "failures": 0},
            "lights": {"status": "ok", "last_success": None, "failures": 0},
            # Halo S1b (M1): seeded so _update_channel_health / the panel
            # status setter are not silently dropped for an unseeded key.
            "panels": {"status": "off", "last_success": None, "failures": 0},
        }
        # NM-IMESSAGE-OUTBOUND-DEAD-1: dead message-channel episode state.
        # _dead_clock[C] = {"failing_since": iso, "consecutive_failures": n,
        # "opened_at": iso|None, "alerted_at": iso|None}; persisted in the
        # NM_CHANNEL_DEAD_STORE_KEY Store on transitions only. Absent = healthy.
        for _ch in NM_DIGEST_CHANNELS:
            self._channel_health[_ch]["failing_since"] = None
        self._dead_clock: dict[str, dict[str, Any]] = {}
        # Outcomes recorded before the Store load completes (review M2).
        self._dead_clock_loaded: bool = False
        self._dead_pending: dict[str, dict[str, Any]] = {}
        # RAM-only re-entrancy guard (review H2): set synchronously before
        # the emit task is scheduled, cleared in the task's finally.
        self._dead_emit_in_flight: dict[str, bool] = {}
        self._dead_tasks: set[asyncio.Task] = set()
        self._dead_gen: int = 0
        self._dead_store_obj: Any = None
        self._dead_saved_gen: int = 0
        # Injectable clock (tests pass a fake; never wall time in tests).
        self._dead_now = dt_util.utcnow
        # Halo S1b: panel channel state. Ledger is in memory only (leases are
        # TTL-bounded on the Halo side); keyed by lease id ->
        # {"areas": [area_id...], "level": str, "expires_at": utc ts}.
        self._panel_channel_enabled: bool = False
        self._panel_lease_ttl_min: float = float(NM_PANEL_LEASE_TTL_MIN_DEFAULT)
        self._panel_leases: dict[str, dict[str, Any]] = {}
        # M3: one lock serialises every panel delivery / release / re-assert.
        self._panel_lock = asyncio.Lock()
        self._panel_ready_unsub: CALLBACK_TYPE | None = None
        self._panel_tasks: set[asyncio.Task] = set()
        self._light_original_states: dict[str, dict[str, Any]] = {}
        self._light_pattern_task: asyncio.Task | None = None

        # Sensor caches
        self._last_notification: dict[str, Any] | None = None
        self._notifications_today_count: int = 0
        self._cooldown_remaining: int = 0
        self._cooldown_hazard_type: str | None = None
        self._cooldown_location: str | None = None

        # Diagnostic counters (for anomaly/delivery/diagnostics sensors)
        self._send_attempts: int = 0
        self._send_successes: int = 0
        self._send_failures: int = 0
        # NM-NO-CHANNEL-FIRED-1: recipients for whom an alert routed to no
        # channel and no digest row (counted as NOT delivered).
        self._no_route_count: int = 0
        self._no_route_times: deque[datetime] = deque()
        self._no_route_tripwire_last: datetime | None = None
        self._last_digest_flush: dict[str, datetime] = {}
        self._dedup_suppressions: int = 0
        self._quiet_suppressions: int = 0
        self._notifications_by_severity: dict[str, int] = {
            "LOW": 0, "MEDIUM": 0, "HIGH": 0, "CRITICAL": 0,
        }
        self._notifications_by_channel: dict[str, int] = {
            "pushover": 0, "companion": 0, "whatsapp": 0, "imessage": 0, "tts": 0, "lights": 0,
        }
        # Rolling window for anomaly detection (hourly counts, last 24h)
        self._hourly_counts: list[int] = [0] * 24
        self._current_hour_idx: int = -1

        # v4.6.2 D6: routine-shift notification state
        self._regime_event_unsub: CALLBACK_TYPE | None = None
        # NM-PERIMETER-REPEAT-STORM-1 option A: per-hazard home repeat
        # budget {hazard: {"used_at": iso, "last_page_at": iso}}. Persisted
        # via get/restore_persistence_state (NM diagnostics RestoreEntity).
        self._repeat_home_budget: dict[str, dict[str, str]] = {}
        self._house_state_unsub: CALLBACK_TYPE | None = None
        self._repeat_home_budget_cleared_at: str | None = None
        self._regime_digest_unsub: CALLBACK_TYPE | None = None

        # C4b: Inbound handling
        self._wa_unsub: CALLBACK_TYPE | None = None
        self._webhook_unsub: bool = False
        self._bb_webhook_registered: bool = False
        self._silence_until: datetime | None = None
        # SAFEWORD-WINDOW-1 D2: perimeter-scoped silence window opened by
        # "duke Nh" safeword variant. RAM-only (non-invariant in plan) —
        # not persisted in get_persistence_state, cleared on restart.
        #
        # CIRCLING-LABEL-1 refactor tripwire: this field is READ directly
        # by
        # ``perimeter_alert.PerimeterAlertManager.
        # _classification_transition_exemption_permitted`` via
        # ``getattr(nm, "_perimeter_silence_until", None)``. Any rename
        # or migration to a different persistence surface MUST update
        # that consumer (I3 of the transition-exemption invariants —
        # otherwise a safeword window silently stops blocking the
        # exemption path).
        self._perimeter_silence_until: datetime | None = None
        self._perimeter_silence_suppressions: int = 0
        # SAFEWORD-WINDOW-1 fix-up B-LOW-1: bounded ring of last 10
        # suppressed events, mirroring the nm_routing_audit_recent
        # pattern. Powers the operator's tuning-goal ("did the window
        # actually suppress anything worth knowing about?").
        self._perimeter_silence_recent: deque = deque(maxlen=10)
        # Tracks the window we last emitted a "resumed" NM note for, so the
        # first async_notify call after expiry emits exactly once (I5).
        self._perimeter_silence_last_notified_expiry: datetime | None = None
        self._inbound_today_count: int = 0
        self._inbound_by_channel: dict[str, int] = {
            "whatsapp": 0, "pushover": 0, "companion": 0, "imessage": 0,
        }
        self._inbound_by_command: dict[str, int] = {
            "ack": 0, "status": 0, "silence": 0, "help": 0, "safe_word": 0, "unknown": 0,
        }
        # Echo-loop guard (2026-08-05 incident): outbound sends synced back
        # through the BlueBubbles webhook as inbound (isFromMe guard defeated
        # by payload) and each auto-reply re-triggered itself — 12 replies in
        # 7s, and an echo even matched the silence path. Two rails, both
        # payload-shape-agnostic:
        #   1. Ring buffer of recent outbound texts — any inbound exactly
        #      matching a recent outbound is dropped as a self-echo.
        #   2. Min interval between auto-replies per (person, channel) —
        #      breaks any residual ping-pong regardless of content.
        self._recent_outbound_texts: deque[tuple[str, datetime]] = deque(
            maxlen=NM_ECHO_GUARD_BUFFER_LEN
        )
        self._echo_suppressed_count: int = 0
        self._last_reply_at: dict[tuple[str, str], datetime] = {}
        # VISION-INTERIOR-SIGHTINGS-1 D3: per-requester describe cooldown
        # stamps (RAM). Outcome counts go to `_inbound_by_command`
        # (surfaced as the inbound sensor's `by_command`; review B-L4).
        self._describe_last: dict[str, datetime] = {}
        # NM-INBOUND-HOUSE-QUERIES-1: diag menu windows, RAM only (a restart
        # closes every window). (person_id, channel) -> (opened_at, epoch
        # captured at inbound entry). The send rail bumps the epoch at the
        # top of each of the four text senders (menu_safe=False).
        self._diag_windows: dict[tuple[str, str], tuple[datetime, int]] = {}
        self._diag_send_epoch: int = 0
        # (person_id, channel) -> reply times inside the budget window, and
        # whether the over-budget notice was already sent this window.
        self._diag_budget: dict[tuple[str, str], list[datetime]] = {}
        self._diag_budget_notified_at: dict[tuple[str, str], datetime] = {}
        self._inbound_by_command["diag"] = 0
        # NM-WHATSAPP-SECOND-LINE-SENDER-1: sends that wanted the chosen
        # sender line but went out via the default line (RAM, since boot),
        # the current fallback reason ("" = sender usable or unset), and the
        # one-shot INFO latch for a 2.x install ignoring the option.
        self._wa_sender_fallbacks: int = 0
        self._wa_sender_state: str = ""
        self._wa_sender_state_entry: str | None = None
        self._wa_sender_2x_logged: bool = False
        # WhatsApp line rate cap (v5.109.20): per sender entry id, the send
        # timestamps inside the sliding window, the skip counter and the
        # once-per-hour WARNING stamp. RAM only (restart resets).
        self._wa_line_sends: dict[str, deque[float]] = {}
        # Review B B-1: the min gap is per (line, recipient chat); the hourly
        # caps stay per line across all recipients.
        self._wa_line_last: dict[tuple[str, str], float] = {}
        self._wa_line_rate_limited: int = 0
        self._wa_line_rate_limited_ls: int = 0
        self._wa_line_warned_at: dict[bool, float] = {}
        # Fix-up B2: boot / reload grace anchor for the fallback page.
        self._wa_sender_grace_anchor: datetime = dt_util.utcnow()
        # Review B LOW-4: (from, timestamp, body) -> first-seen time.
        self._wa_inbound_seen: dict[tuple[str, Any, str], datetime] = {}

        # =====================================================================
        # NM Cycle B (2026-07-20): Safety rails
        # =====================================================================
        # B0: dry-run gate — mirrored from CM options AND live Switch state.
        # Read at every emit site via `_dry_run_active`; Switch entity may
        # override at runtime via `set_dry_run_active(bool)`.
        self._dry_run_active: bool = bool(
            self._config.get(CONF_NM_DRY_RUN, DEFAULT_NM_DRY_RUN)
        )
        # B2: safe-word ack registry — restart-safe. Keyed by episode_key
        # `f"{coord_id}:{hazard_type}:{location}:{episode_id}"`. Value is a
        # small dict; grows once per acked episode, capped by natural episode
        # cadence (not per-tick — DB write-flood safe).
        self._ack_registry: dict[str, dict[str, Any]] = {}
        self._active_episode_id: str | None = None
        # NM-MULTI-ALERT-TRACKING-1: row id the last ack hit; consumed once
        # by _start_cooldown.
        self._last_acked_row_id: int | None = None
        # B3: per-channel token buckets. Continuous-refill; life-safety
        # bypasses. Capacity + refill rate default from module const, live-
        # overridable via Number entities calling `set_bucket_capacity` /
        # `set_bucket_refill_per_min`.
        self._bucket_capacity: float = float(
            self._config.get(CONF_NM_BUCKET_CAPACITY, NM_BUCKET_CAPACITY_DEFAULT)
        )
        self._bucket_refill_per_min: float = float(
            self._config.get(CONF_NM_BUCKET_REFILL_PER_MIN, NM_BUCKET_REFILL_PER_MIN_DEFAULT)
        )
        self._bucket_tokens: dict[str, float] = {
            ch: self._bucket_capacity
            for ch in ("pushover", "companion", "whatsapp", "imessage", "tts", "lights")
        }
        self._bucket_last_refill: float = dt_util.utcnow().timestamp()
        # NM Cycle B fix-up (2026-07-20, C-HIGH-1 / B-B5): overflow is an
        # HONEST DROP COUNTER this cycle — no drain/replay. A correct drain
        # requires per-payload capture + staleness re-validation on refill,
        # AND per-recipient routing changes payload shape (Cycle C rework).
        # Building drain here would ship a footgun with stale replays. We
        # keep a small ring of RECENT DROPS for diagnostic surface only;
        # the aggregate counter (`overflow_dropped_total`) is the
        # authoritative signal. Deferred: real drain → Cycle C.
        self._overflow_recent_drops: deque[dict[str, Any]] = deque(
            maxlen=NM_OVERFLOW_QUEUE_MAX,
        )
        self._overflow_dropped_total: int = 0
        # B4: boot-settle window — collapse per-(coord, hazard) to one emit
        # in the first NM_BOOT_SETTLE_S seconds after `async_setup` returns.
        self._boot_settle_until: float = 0.0  # set in async_setup
        self._boot_settle_seen: set[tuple[str, ...]] = set()

        # =====================================================================
        # NM Cycle C (2026-07-20): routing matrix + DND-bypass + mute registry.
        # =====================================================================
        # C4: `_person_channel_mutes[(person_id, channel)] = expires_at_dt`.
        # Absolute-time expiries survive restart cleanly; past-expiry entries
        # pruned on restore. Consulted BEFORE the routing matrix so a mute
        # neuters any routing decision short of the DND-bypass safety floor.
        self._person_channel_mutes: dict[tuple[str, str], datetime] = {}
        # C1 (fix-up 2026-07-20, D4/B-MED-1): coordinator-owned materialized
        # matrix. Legacy → matrix materialization writes HERE, never into
        # `entry.data / entry.options / person_cfg` (which would silently
        # freeze operator-driven changes to legacy severity thresholds).
        # `_materialized_matrix[person_id][SEV_KEY][channel] = bool`.
        # Rebuilt in `_refresh_config` whenever the relevant legacy keys
        # or persons list changes (cheap hash-diff). Kill switch = clear
        # the dict; next `_route_for_recipient` re-materializes.
        self._materialized_matrix: dict[str, dict[str, dict[str, bool]]] = {}
        # Hash of the legacy-shape inputs used to build the last
        # materialization — used by `_refresh_config` to detect drift.
        self._materialized_matrix_key: tuple | None = None
        # NM Cycle C-2 fix-up (M-B1): bounded routing-decision ring used
        # by the D4 audit card. Populated FROM `_emit_audit_row` (same
        # decision data — no new DB writes, RAM only). Excluded from the
        # recorder via `NMDiagnosticsSensor._unrecorded_attributes`.
        self._routing_audit_log: deque[dict[str, Any]] = deque(maxlen=10)

    # =========================================================================
    # NM Cycle B B0: dry-run gate + write helper
    # =========================================================================

    @property
    def dry_run_active(self) -> bool:
        """Return True if outbound service calls are short-circuited."""
        return self._dry_run_active

    async def set_dry_run_active(self, value: bool) -> None:
        """Live toggle from `NMDryRunSwitch`. Never raises."""
        if value == self._dry_run_active:
            return
        self._dry_run_active = bool(value)
        _LOGGER.warning(
            "NM dry-run gate set to %s — outbound sends %s",
            self._dry_run_active,
            "SHORT-CIRCUITED" if self._dry_run_active else "resumed",
        )
        async_dispatcher_send(self.hass, SIGNAL_NM_ENTITIES_UPDATE)

    async def _log_dry_run(
        self,
        channel: str,
        target: str,
        coordinator_id: str = "unknown",
        severity_str: str = "MEDIUM",
        title: str = "",
        hazard_type: str | None = None,
        location: str | None = None,
        acknowledged: int = 0,
    ) -> None:
        """Write a minimal dry-run row to `notification_log`.

        ``acknowledged`` (Halo S1b, H2): the panels channel passes 1 so a
        delivery-record row written from a background task can never be
        resurrected by ``get_active_critical``. Default 0 = prior behaviour.

        Safety-first: writes ONE row per short-circuited send call. Any
        DB failure is swallowed (never propagates into the emit path).
        """
        try:
            database = self.hass.data.get(DOMAIN, {}).get("database")
            if database is None:
                _LOGGER.debug(
                    "dry-run: would send channel=%s target=%s (no DB)",
                    channel, target,
                )
                return
            await database.log_notification(
                coordinator_id=coordinator_id,
                severity=severity_str,
                title=title or f"[dry-run] {channel}",
                message=f"[dry-run] would-have-target={target}",
                hazard_type=hazard_type,
                location=location,
                person_id=None,
                channel=channel,
                delivered=0,
                dry_run=1,
                **({"acknowledged": 1} if acknowledged else {}),
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("dry-run log failed (swallowed)", exc_info=True)

    # =========================================================================
    # NM Cycle B B3: token-bucket helpers
    # =========================================================================

    def _bucket_refill(self) -> None:
        """Continuous refill up to capacity; no-op if capacity already full."""
        now = dt_util.utcnow().timestamp()
        elapsed_min = max(0.0, (now - self._bucket_last_refill) / 60.0)
        if elapsed_min <= 0:
            return
        add = elapsed_min * self._bucket_refill_per_min
        for ch in list(self._bucket_tokens.keys()):
            self._bucket_tokens[ch] = min(
                self._bucket_capacity,
                self._bucket_tokens.get(ch, 0.0) + add,
            )
        self._bucket_last_refill = now

    def _bucket_take(self, channel: str, life_safety: bool) -> bool:
        """Consume 1 token for channel. Life-safety bypasses the gate."""
        if life_safety:
            return True
        self._bucket_refill()
        tokens = self._bucket_tokens.get(channel, 0.0)
        if tokens >= 1.0:
            self._bucket_tokens[channel] = tokens - 1.0
            return True
        return False

    def _enqueue_overflow(
        self, channel: str, coordinator_id: str, hazard_type: str | None,
    ) -> None:
        """Record an overflow DROP (Cycle B honest-drop semantics).

        NM Cycle B fix-up (2026-07-20, C-HIGH-1 / B-B5): no drain / no
        replay in Cycle B. Every call is a dropped send. The recent-drops
        ring is diagnostic-only; the aggregate `_overflow_dropped_total`
        counter is the authoritative signal. Cycle C will add per-
        recipient routing + payload capture, at which point real drain
        becomes safe.
        """
        self._overflow_dropped_total += 1
        self._overflow_recent_drops.append({
            "channel": channel,
            "coordinator_id": coordinator_id,
            "hazard_type": hazard_type,
            "dropped_at": dt_util.utcnow().timestamp(),
        })

    # Legacy attribute aliases so existing test/dashboard consumers keep
    # working without asserting a queue-with-replay contract.
    @property
    def _overflow_queue(self) -> deque[dict[str, Any]]:
        """DEPRECATED alias — returns the recent-drops ring (no replay)."""
        return self._overflow_recent_drops

    @property
    def _overflow_dropped_count(self) -> int:
        """DEPRECATED alias — returns the aggregate drop counter."""
        return self._overflow_dropped_total

    def set_bucket_capacity(self, capacity: float) -> None:
        """Live-attr push from `NMBucketCapacityNumber`."""
        capacity = max(1.0, float(capacity))
        self._bucket_capacity = capacity
        # Clamp existing token counts to new capacity.
        for ch in list(self._bucket_tokens.keys()):
            self._bucket_tokens[ch] = min(self._bucket_tokens[ch], capacity)
        _LOGGER.info("NM bucket capacity set to %.1f per channel", capacity)
        async_dispatcher_send(self.hass, SIGNAL_NM_ENTITIES_UPDATE)

    def set_bucket_refill_per_min(self, rate: float) -> None:
        """Live-attr push from `NMBucketRefillNumber`."""
        rate = max(0.0, float(rate))
        # Force a refill snapshot at the OLD rate before switching so the
        # accumulated fractional tokens land under the correct rate.
        self._bucket_refill()
        self._bucket_refill_per_min = rate
        _LOGGER.info("NM bucket refill set to %.2f tokens/min", rate)
        async_dispatcher_send(self.hass, SIGNAL_NM_ENTITIES_UPDATE)

    def _bucket_snapshot(self) -> dict[str, float]:
        """Refill-then-snapshot; used by sensor attribute reads only."""
        self._bucket_refill()
        return {ch: round(v, 2) for ch, v in self._bucket_tokens.items()}

    # =========================================================================
    # NM Cycle B B4: boot-settle guard
    # =========================================================================

    def _boot_settle_should_suppress(
        self, coordinator_id: str, hazard_type: str | None,
        location: str | None = None,
    ) -> bool:
        """Collapse repeat (coord, hazard) emits within boot-settle window.

        Hazards in NM_BOOT_SETTLE_LOCATION_KEYED_HAZARDS key on
        (coord, hazard, location) instead: their location carries a
        sub-kind, so a different location is not a duplicate.
        """
        now = dt_util.utcnow().timestamp()
        if now >= self._boot_settle_until:
            return False
        key: tuple[str, ...] = (coordinator_id, str(hazard_type or ""))
        if hazard_type in NM_BOOT_SETTLE_LOCATION_KEYED_HAZARDS:
            key = key + (str(location or ""),)
        if key in self._boot_settle_seen:
            return True
        self._boot_settle_seen.add(key)
        return False

    @property
    def device_info(self) -> DeviceInfo:
        """Return device info for the NM device.

        v5.94.0 D2: routes through the single canonical author in `_devices.py`.
        """
        from .._devices import _nm_device_info
        return _nm_device_info()

    @property
    def enabled(self) -> bool:
        """Return whether NM is enabled."""
        from ..coordinator_gate import coordinator_should_run
        return coordinator_should_run(self._config, "notification_manager")

    @property
    def messaging_suppressed(self) -> bool:
        """Return whether outbound messaging is suppressed."""
        return self._messaging_suppressed

    async def async_suppress_messaging(self) -> None:
        """Kill switch — suppress all outbound messaging and stop active alerts.

        Cancels all timers (repeat, cooldown, countdown) and alert lights.
        Preserves _silence_until so it can resume if messaging is re-enabled.
        """
        was_suppressed = self._messaging_suppressed
        self._messaging_suppressed = True
        # B-2026-08-03-3(a): stamp the suppression origin. Only set on the
        # flip edge; a restart re-sync (switch.on → suppress_messaging) with
        # a valid restored timestamp must NOT clobber the true origin.
        if not was_suppressed and self._suppressed_since is None:
            self._suppressed_since = dt_util.utcnow()
        _LOGGER.warning("Messaging suppressed — all outbound notifications halted")

        # Cancel repeat timer
        if self._repeat_unsub:
            self._repeat_unsub()
            self._repeat_unsub = None
        # NM multi-alarm (invariant exit 2): no hint, no retry, no trip-wire
        # while killed; resume re-loads the unacked LS alarms.
        self._ls_clear_hint()
        self._ls_cancel_reload()
        self._ls_cancel_tripwire()
        # NM-REPEAT-SCHEDULE-GENTLE-1 (2.3, 2.7): kill clears the progress
        # cache (resume rebuilds it from DB) and the panel renew timer.
        self._ls_cancel_panel_renew()
        self._ls_progress.clear()

        # Cancel cooldown timer + countdown task
        if self._cooldown_unsub:
            self._cooldown_unsub()
            self._cooldown_unsub = None
        if self._countdown_task and not self._countdown_task.done():
            self._countdown_task.cancel()
            self._countdown_task = None

        # Cancel alert light pattern + restore lights
        if self._light_pattern_task and not self._light_pattern_task.done():
            self._light_pattern_task.cancel()
            self._light_pattern_task = None
        await self._restore_alert_lights()

        # Halo S1b: kill switch releases every URA panel lease (owner-wide,
        # never release_all — that also clears non-URA owners).
        self._panel_release_owner_wide()

        # Reset alert state to IDLE regardless of current state
        if self._alert_state != AlertState.IDLE:
            _LOGGER.info("Alert state %s cancelled by messaging kill switch", self._alert_state.value)
            self._alert_state = AlertState.IDLE
            self._active_alert_data = None
            self._clear_ls_owner_episode()  # review B-F3
            self._cooldown_remaining = 0

    async def async_resume_messaging(self) -> None:
        """Resume outbound messaging."""
        self._messaging_suppressed = False
        # B-2026-08-03-3(a): clear suppression origin on resume.
        self._suppressed_since = None
        _LOGGER.info("Messaging resumed — outbound notifications re-enabled")
        # NM multi-alarm §8 Resume: unacked LS alarms re-enter (exit 2 is
        # not an ack). No stale sweep: the rows were live when killed.
        if NM_LS_MULTI_ENABLED and self.enabled:
            if self._alert_state == AlertState.IDLE:
                await self._ls_load_from_db(reason="resume")
            if self._alert_state not in (
                AlertState.ALERTING, AlertState.REPEATING,
            ):
                self._ls_arm_tripwire()

    @property
    def alert_state(self) -> AlertState:
        """Return the current alert state."""
        return self._alert_state

    @property
    def active_alert(self) -> bool:
        """Return whether there is an active (unacknowledged) alert."""
        return self._alert_state in (AlertState.ALERTING, AlertState.REPEATING)

    @property
    def cooldown_remaining(self) -> int:
        """Return seconds remaining in cooldown (0 if not in cooldown)."""
        return self._cooldown_remaining

    @property
    def channel_status(self) -> dict[str, dict[str, Any]]:
        """Return per-channel health status."""
        return self._channel_health

    @property
    def last_notification(self) -> dict[str, Any] | None:
        """Return the last notification data."""
        return self._last_notification

    @property
    def notifications_today(self) -> int:
        """Return count of notifications today."""
        return self._notifications_today_count

    @property
    def delivery_rate(self) -> float:
        """Return delivery success rate (0-100%)."""
        # NM-NO-CHANNEL-FIRED-1 (3): an alert that routed to no channel for
        # a recipient is an undelivered alert, not an absent one.
        denom = self._send_attempts + self._no_route_count
        if denom == 0:
            return 100.0
        return round(self._send_successes / denom * 100, 1)

    @property
    def diagnostics_summary(self) -> dict[str, Any]:
        """Return diagnostic summary for the diagnostics sensor."""
        return {
            "send_attempts": self._send_attempts,
            "send_successes": self._send_successes,
            "send_failures": self._send_failures,
            "no_route_count": self._no_route_count,
            "delivery_rate": self.delivery_rate,
            "dedup_suppressions": self._dedup_suppressions,
            "quiet_suppressions": self._quiet_suppressions,
            "by_severity": dict(self._notifications_by_severity),
            "by_channel": dict(self._notifications_by_channel),
            # NM alerts cycle 1 D6.7: recipient derivation visibility.
            **self.derive_status(),
            "inbound_today": self._inbound_today_count,
            "messaging_suppressed": self._messaging_suppressed,
            # B-2026-08-03-3(a): expose suppression origin timestamp (ISO
            # string; None when messaging is not suppressed). Sensor surface
            # promotes this to a top-level attribute so operator dashboards
            # can render "suppressed since <date>" without introspection.
            "suppressed_since": (
                self._suppressed_since.isoformat()
                if self._suppressed_since is not None
                else None
            ),
            "safe_word_configured": self.safe_word_configured,
            # NM-WHATSAPP-SECOND-LINE-SENDER-1 D4.
            "whatsapp_sender_entry": self._wa_sender_display(),
            "whatsapp_sender_fallbacks": self._wa_sender_fallbacks,
            "whatsapp_line_rate_limited": self._wa_line_rate_limited,
            "whatsapp_line_rate_limited_life_safety": (
                self._wa_line_rate_limited_ls
            ),
            "inbound_channels_active": [
                ch for ch, enabled in [
                    ("whatsapp", self._wa_unsub is not None),
                    ("pushover", self._webhook_unsub),
                    ("companion", self._action_unsub is not None),
                    ("imessage", self._bb_webhook_registered),
                ] if enabled
            ],
            # NM Cycle B (2026-07-20): safety-rails attributes
            "dry_run_active": self._dry_run_active,
            # Fix-up (C-HIGH-1 / B-B5): honest DROP COUNTER — no drain in
            # Cycle B. `overflow_dropped_total` is authoritative; the
            # legacy `overflow_queue_depth` alias reports recent-drops ring
            # depth for continuity with dashboards but does NOT imply a
            # queued replay will happen.
            "overflow_dropped_total": self._overflow_dropped_total,
            "overflow_queue_depth": len(self._overflow_recent_drops),
            "overflow_dropped_count": self._overflow_dropped_total,
            "bucket_capacity_remaining_per_channel": self._bucket_snapshot(),
            "bucket_capacity": self._bucket_capacity,
            "bucket_refill_per_min": self._bucket_refill_per_min,
            "active_ack_registry_size": len(self._ack_registry),
            # Notification Hygiene FIX 2: expose ladder state so the
            # operator can SEE the current cadence phase + the age that
            # drove it. Both are attribute-only (no recorder churn — the
            # sensor's _unrecorded_attributes covers per-tick fields).
            "unacked_critical_age_s": self._unacked_critical_age_s(),
            "repeat_phase": self._repeat_phase(),
            # NM multi-alarm D6: other unacked life-safety alarms listed by
            # the last round, the delay actually scheduled, verdict counts.
            "ls_other_alarms": list(self._ls_others_snapshot),
            "ls_other_count": len(self._ls_others_snapshot),
            # NM-REPEAT-SCHEDULE-GENTLE-1 D1: absolute time of the next
            # life-safety page (None with no alarm / gentle switch off).
            "ls_next_due_at": (
                self._ls_next_due_at.isoformat()
                if self._ls_next_due_at is not None
                and self._alert_state == AlertState.REPEATING
                else None
            ),
            "effective_repeat_interval_s": (
                self._effective_repeat_interval_s()
                if self._alert_state == AlertState.REPEATING
                and self._active_alert_data
                else None
            ),
            "ls_clear_verdicts": dict(self._ls_clear_verdict_counts),
            "ls_cleared_total": self._ls_cleared_total,
            # NM Cycle C-2 D4 (fix-up M-B1): bounded routing-decision ring
            # for the audit card. `_unrecorded_attributes` on the sensor
            # keeps this out of the recorder (per-tick churn otherwise).
            "nm_routing_audit_recent": list(self._routing_audit_log),
            # SAFEWORD-WINDOW-1 D4: perimeter-scoped safeword window state.
            # RAM-only; both keys null after restart (documented non-invariant).
            "perimeter_silence_active": (
                self._perimeter_silence_until is not None
                and dt_util.utcnow() < self._perimeter_silence_until
            ),
            "perimeter_silence_expires_at": (
                self._perimeter_silence_until.isoformat()
                if self._perimeter_silence_until is not None
                else None
            ),
            "perimeter_silence_suppressions_today": (
                self._perimeter_silence_suppressions
            ),
            # B-LOW-1 fix-up: newest-first-visible via deque insertion
            # order (append adds to right; caller sees oldest→newest).
            "perimeter_silence_recent_suppressions": list(
                self._perimeter_silence_recent
            ),
        }

    @property
    def anomaly_status(self) -> str:
        """Return anomaly status based on notification volume patterns.

        Uses a simple heuristic: if current hour's count exceeds 3x the
        rolling average, flag as advisory/alert.
        """
        if self._notifications_today_count == 0:
            return "nominal"
        # Need at least a few hours of data
        non_zero = [c for c in self._hourly_counts if c > 0]
        if len(non_zero) < 2:
            return "learning"
        avg = sum(self._hourly_counts) / max(len(non_zero), 1)
        if avg == 0:
            return "nominal"
        current = self._hourly_counts[self._current_hour_idx] if self._current_hour_idx >= 0 else 0
        ratio = current / avg
        if ratio > 5:
            return "alert"
        if ratio > 3:
            return "advisory"
        return "nominal"

    @property
    def inbound_today(self) -> int:
        """Return count of inbound messages today."""
        return self._inbound_today_count

    @property
    def inbound_by_channel(self) -> dict[str, int]:
        """Return inbound message breakdown by channel."""
        return dict(self._inbound_by_channel)

    @property
    def inbound_by_command(self) -> dict[str, int]:
        """Return inbound message breakdown by parsed command."""
        return dict(self._inbound_by_command)

    @property
    def echo_suppressed_count(self) -> int:
        """Return count of self-echo inbounds dropped since boot."""
        return self._echo_suppressed_count

    # =========================================================================
    # v3.21.0 D4: Alert state persistence
    # =========================================================================

    def get_persistence_state(self) -> dict[str, Any]:
        """Return serializable alert/cooldown/dedup state for RestoreEntity persistence.

        NM Cycle B B2: includes ``ack_registry`` and ``active_episode_id`` so
        an acked CRITICAL cannot re-fire after a mid-episode HA restart.
        """
        return {
            "alert_state": self._alert_state.value,
            "cooldown_remaining": self._cooldown_remaining,
            "cooldown_hazard_type": self._cooldown_hazard_type,
            "cooldown_location": self._cooldown_location,
            "dedup_cache": {k: v for k, v in self._dedup_cache.items()},
            "active_alert_severity": self._active_alert_data.get("severity") if self._active_alert_data else None,
            # NM Cycle B B2 — restart-safe ack registry
            "ack_registry": {k: dict(v) for k, v in self._ack_registry.items()},
            "active_episode_id": self._active_episode_id,
            "repeat_home_budget": {
                k: dict(v) for k, v in self._repeat_home_budget.items()
            },
            # NM Cycle C C4 — restart-safe per-(person, channel) mutes.
            # Keys serialised as "person_id::channel" (colon-tuple avoided
            # so JSON round-trip is clean). Expiry values as ISO strings.
            "person_channel_mutes": {
                f"{pid}::{ch}": exp.isoformat()
                for (pid, ch), exp in self._person_channel_mutes.items()
            },
            # B-2026-08-03-3(a): persist suppression origin so "N days
            # suppressed" survives restart. ISO string or None.
            "suppressed_since": (
                self._suppressed_since.isoformat()
                if self._suppressed_since is not None
                else None
            ),
            # NM-REPAGE-IMG-1: persist snapshot payload alongside the
            # pending-ack episode so post-restart re-pages still carry
            # the image. LOW-2 fix-up: stamp the alert's created_at as
            # the identity key so restore can refuse to graft a stale
            # snapshot (acked-alert-A) onto a DB-recovered different
            # alert (alert-B) after a crash-between-DB-ack-and-save.
            "active_alert_snapshot_url": (
                self._active_alert_data.get("snapshot_url")
                if self._active_alert_data else None
            ),
            "active_alert_snapshot_path": (
                self._active_alert_data.get("snapshot_path")
                if self._active_alert_data else None
            ),
            "active_alert_snapshot_created_at": (
                self._active_alert_data.get("created_at")
                if self._active_alert_data else None
            ),
        }

    def restore_repeat_home_budget(self, state: dict[str, Any] | None) -> None:
        """Restore the home repeat budget. Called by the NM diagnostics
        sensor UNCONDITIONALLY (not behind its IDLE gate — the cap's own
        cooldown is the likeliest restart state). Entries used at or before
        a real away transition already seen this boot are dropped."""
        budget = (state or {}).get("repeat_home_budget")
        if not isinstance(budget, dict):
            return
        cleared = self._repeat_home_budget_cleared_at or ""
        restored = {
            str(k): {
                "used_at": str(v.get("used_at", "")),
                "last_page_at": str(v.get("last_page_at", "")),
            }
            for k, v in budget.items() if isinstance(v, dict)
        }
        if cleared:
            restored = {
                k: v for k, v in restored.items()
                if v["last_page_at"] > cleared
            }
        # Live entries (set this boot) win over restored ones.
        restored.update(self._repeat_home_budget)
        self._repeat_home_budget = restored

    def restore_persistence_state(self, state: dict[str, Any]) -> None:
        """Restore alert/cooldown/dedup state from persisted attributes.

        Review fix F8: COOLDOWN state is reset to IDLE on restore because
        the tick task that decrements the countdown is not restarted.
        A restart naturally interrupts the alert flow; live sensors will
        re-trigger alerts if hazards persist.
        """
        if not state:
            return
        if alert_state := state.get("alert_state"):
            try:
                restored = AlertState(alert_state)
                # F8: Don't restore COOLDOWN — tick task won't be running
                if restored == AlertState.COOLDOWN:
                    self._alert_state = AlertState.IDLE
                    self._cooldown_remaining = 0
                    self._cooldown_hazard_type = None
                    self._cooldown_location = None
                    _LOGGER.info("NM: Reset COOLDOWN to IDLE on restart (tick task not restarted)")
                else:
                    self._alert_state = restored
            except ValueError:
                pass
        # NM-RECOVERY-AGEBOUND-1 fix-up (2026-08-14, MED-1): transitional
        # case — a pre-fix boot resurrected a stale unacked CRITICAL and
        # persisted `alert_state=repeating`. The current boot's recovery
        # (freshness-bounded) skipped the row, so `_active_alert_data` is
        # None. Without this reset the restored REPEATING is a zombie —
        # dashboards would show REPEATING with an empty alert. Reset to
        # IDLE. Fires at most once per (upgraded) install.
        if (
            self._alert_state == AlertState.REPEATING
            and self._active_alert_data is None
        ):
            _LOGGER.debug(
                "NM: zombie REPEATING on restore — no active alert data "
                "(post recovery-agebound skip); resetting to IDLE"
            )
            self._alert_state = AlertState.IDLE
        if self._alert_state != AlertState.IDLE:
            # Only restore cooldown fields if we didn't reset to IDLE above
            self._cooldown_remaining = state.get("cooldown_remaining", 0)
            self._cooldown_hazard_type = state.get("cooldown_hazard_type")
            self._cooldown_location = state.get("cooldown_location")
        self.restore_repeat_home_budget(state)
        dedup = state.get("dedup_cache")
        if isinstance(dedup, dict):
            self._dedup_cache = {k: float(v) for k, v in dedup.items() if isinstance(v, (int, float))}

        # NM-REPAGE-IMG-1: restore snapshot payload onto active alert data
        # so re-pages after HA restart still carry the image. Merged into
        # whatever `_recover_state_from_db` already populated (it runs
        # BEFORE this restore per file comments).
        #
        # LOW-2 fix-up (cross-episode bleed guard): only merge when the
        # persisted snapshot's identity (alert created_at) matches the
        # DB-recovered alert's created_at. Otherwise a stale snapshot
        # from an acked alert-A could graft onto DB-recovered alert-B
        # (crash-between-DB-ack-and-persistence-save ordering). Legacy
        # persisted blobs lacking the identity field are NOT merged —
        # safe default (worst case: one text-only re-page cycle
        # post-upgrade).
        _snap_url = state.get("active_alert_snapshot_url")
        _snap_path = state.get("active_alert_snapshot_path")
        _snap_created = state.get("active_alert_snapshot_created_at")
        if (_snap_url or _snap_path) and self._active_alert_data is not None:
            _active_created = self._active_alert_data.get("created_at")
            if _snap_created and _active_created and _snap_created == _active_created:
                self._active_alert_data.setdefault("snapshot_url", _snap_url)
                self._active_alert_data.setdefault("snapshot_path", _snap_path)
            else:
                _LOGGER.debug(
                    "NM: skipping snapshot restore — identity mismatch "
                    "(persisted created_at=%s, active created_at=%s)",
                    _snap_created, _active_created,
                )

        # NM Cycle B B2: restore ack registry + active episode id
        registry = state.get("ack_registry")
        if isinstance(registry, dict):
            self._ack_registry = {
                str(k): dict(v) for k, v in registry.items()
                if isinstance(v, dict)
            }
        active_ep = state.get("active_episode_id")
        if isinstance(active_ep, str):
            self._active_episode_id = active_ep
        # B-2026-08-03-3(a): restore suppressed_since so post-restart
        # "N days suppressed" is honest. Guarded — a malformed value falls
        # through to None (daily-warning hook then approximates from the
        # switch's last_changed).
        sus = state.get("suppressed_since")
        if isinstance(sus, str):
            try:
                self._suppressed_since = datetime.fromisoformat(sus)
            except (TypeError, ValueError):
                self._suppressed_since = None
        # NM Cycle C C4: restore mutes; drop past-expiry entries.
        mutes = state.get("person_channel_mutes")
        if isinstance(mutes, dict):
            now = dt_util.utcnow()
            restored: dict[tuple[str, str], datetime] = {}
            for key, iso in mutes.items():
                if not isinstance(key, str) or "::" not in key:
                    continue
                pid, _, ch = key.partition("::")
                if ch not in NM_CHANNELS_KNOWN:
                    continue
                try:
                    exp = datetime.fromisoformat(iso)
                except (TypeError, ValueError):
                    continue
                if exp > now:
                    restored[(pid, ch)] = exp
            self._person_channel_mutes = restored
            _LOGGER.info(
                "NM Cycle C: restored %d active mute(s) (pruned expired)",
                len(restored),
            )
        # NM Cycle B fix-up (2026-07-20, B-B2): LATE ack-cancel path.
        # If the DB-recovery step already armed us to REPEATING for the
        # SAME episode that was acked before restart (present in the
        # restored registry), cancel the arm now. This is the real
        # protection — the pre-fix guard inside `_recover_state_from_db`
        # was dead because recovery runs BEFORE the sensor restores
        # attributes into NM. Primary protection remains the DB
        # `acknowledged=0` filter; this catches the residual race where
        # the DB row wasn't marked acked before restart.
        if (
            self._alert_state == AlertState.REPEATING
            and self._active_episode_id
            and self._active_episode_id in self._ack_registry
        ):
            _LOGGER.info(
                "NM: cancelling REPEATING arm on restore — episode %s already "
                "acked (registry)", self._active_episode_id,
            )
            if self._repeat_unsub:
                try:
                    self._repeat_unsub()
                except Exception:  # noqa: BLE001
                    _LOGGER.debug(
                        "NM: repeat_unsub raised during ack-cancel (swallowed)",
                        exc_info=True,
                    )
                self._repeat_unsub = None
            # Halo S1b (review B LOW): release the acked episode's panel lease
            # (no-op while the panel channel is off, e.g. early boot).
            _boot_data = self._active_alert_data or {}
            _boot_id = self._panel_lease_id(
                _boot_data.get("coordinator_id"), _boot_data.get("hazard_type"),
                _boot_data.get("location"),
            )
            self._alert_state = AlertState.IDLE
            self._active_alert_data = None
            self._clear_ls_owner_episode()  # review B-F3
            self._panel_release_id(_boot_id)

    @property
    def safe_word_configured(self) -> bool:
        """Return whether a safe word is configured."""
        word = self._config.get(CONF_NM_SAFE_WORD, "")
        return bool(word and len(word.strip()) >= 4)

    # =========================================================================
    # NM alerts cycle 1 D6: the ONE recipient accessor + derived defaults
    # =========================================================================
    # INV-EXPLICIT: a key present in the Coordinator Manager options is read
    # verbatim; derivation fills only ABSENT keys, each key separately.

    def _persons_source(self) -> str:
        """'stored' when CONF_NM_PERSONS is saved (even empty), else 'derived'."""
        return "stored" if CONF_NM_PERSONS in self._config else "derived"

    def persons(self, include_derived: bool = True) -> list[dict[str, Any]]:
        """Every NM recipient reader goes through here (plan §4).

        Stored ``CONF_NM_PERSONS`` when the key is present (an empty saved
        list means "nobody"; life safety still has the owner fallback),
        otherwise the registry-derived list (owner first).
        """
        if CONF_NM_PERSONS in self._config:
            return list(self._config.get(CONF_NM_PERSONS) or [])
        if include_derived and NM_DERIVE_DEFAULTS_ENABLED:
            return list(self._derived_persons)
        return []

    @property
    def _ls_only_ids(self) -> set[str]:
        """Derived recipients who get life safety only (never operators)."""
        return {
            p.get(CONF_NM_PERSON_ENTITY, "")
            for p in self.persons()
            if p.get(_NM_LS_ONLY_FLAG)
        }

    def _channel_enabled(self, channel: str) -> bool:
        """Stored enable when the key is present; else the derived default.

        Only companion has a derived default (True when at least one derived
        recipient has a phone notify service); every other channel needs a
        key / number / handle that cannot be derived, so absent = False.
        """
        key = _NM_CHANNEL_ENABLE_KEYS.get(channel)
        if key is None:
            return False
        if key in self._config:
            return bool(self._config.get(key))
        if channel == "companion" and NM_DERIVE_DEFAULTS_ENABLED:
            return any(
                p.get(CONF_NM_PERSON_COMPANION_SERVICE)
                for p in self._derived_persons
            )
        return False

    def derive_status(self) -> dict[str, Any]:
        """NM status attributes for D6.7 / D6.6."""
        res = self._derived
        source = self._persons_source()
        if source == "derived":
            recipients_source = "derived"
        else:
            absent_channels = [
                ch for ch, key in _NM_CHANNEL_ENABLE_KEYS.items()
                if key not in self._config
            ]
            recipients_source = (
                "mixed"
                if any(ch == "companion" for ch in absent_channels)
                and self._derived_persons else "stored"
            )
        stored_channels_off = all(
            not bool(self._config.get(key))
            for ch, key in _NM_CHANNEL_ENABLE_KEYS.items()
            if ch in ("pushover", "companion", "whatsapp", "imessage")
        )
        suggestion = (
            source == "stored"
            and not self.persons(include_derived=False)
            and stored_channels_off
        )
        return {
            "recipients_source": recipients_source,
            "derived_recipients": list(res.status) if res is not None else [],
            "derive_misses": res.misses if res is not None else 0,
            "derive_generation": self._derive_generation,
            "derivation_suggestion": (
                "Alerts are saved with no recipient and every channel off: "
                "only the owner life-safety fallback is active."
                if suggestion else None
            ),
        }

    async def async_derive_recipients(self) -> None:
        """One derivation run (D6.2). Bumps the generation, rebuilds the
        summary timers. Never raises."""
        if not NM_DERIVE_DEFAULTS_ENABLED:
            return
        from .nm_derive import derive_recipients  # noqa: PLC0415

        try:
            res = await derive_recipients(self.hass, self._config)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("NM derive failed (swallowed)", exc_info=True)
            return
        if self._derive_torn_down:
            return
        self._derived = res
        self._derived_persons = list(res.persons)
        self._derive_generation += 1
        self._derive_config_fingerprint = self._config_fingerprint()
        try:
            self._rebuild_digest_timers()
        except Exception:  # noqa: BLE001
            _LOGGER.debug("NM digest timer rebuild failed", exc_info=True)
        _LOGGER.info(
            "NM derive #%d: source=%s derived_recipients=%d misses=%d owner=%s",
            self._derive_generation, self._persons_source(),
            len(res.persons), res.misses, res.owner_person or "unresolved",
        )

    def _config_fingerprint(self) -> str:
        try:
            return repr(sorted(
                (str(k), repr(v)) for k, v in (self._config or {}).items()
            ))
        except Exception:  # noqa: BLE001
            return ""

    def _schedule_rederive(self, *_args: Any) -> None:
        """Debounced re-derive (registry bursts at boot, options refresh)."""
        if not NM_DERIVE_DEFAULTS_ENABLED:
            return
        if self._derive_debounce_unsub is not None:
            try:
                self._derive_debounce_unsub()
            except Exception:  # noqa: BLE001
                pass
            self._derive_debounce_unsub = None

        async def _fire(_now: Any = None) -> None:
            self._derive_debounce_unsub = None
            await self.async_derive_recipients()

        try:
            self._derive_debounce_unsub = async_call_later(
                self.hass, NM_DERIVE_DEBOUNCE_S, _fire,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("NM derive debounce schedule failed", exc_info=True)

    @callback
    def _on_registry_update_for_derive(self, event: Event) -> None:
        """Entity-registry update touching a person or a mobile_app entity."""
        try:
            data = getattr(event, "data", None) or {}
            eid = str(data.get("entity_id") or "")
            relevant = eid.startswith("person.")
            if not relevant and data.get("action") == "remove":
                relevant = eid.startswith(("device_tracker.", "sensor.", "binary_sensor."))
            if not relevant and eid:
                from homeassistant.helpers import entity_registry as er  # noqa: PLC0415

                ent = er.async_get(self.hass).async_get(eid)
                relevant = getattr(ent, "platform", None) == "mobile_app"
        except Exception:  # noqa: BLE001
            relevant = False
        if relevant:
            self._schedule_rederive()

    @staticmethod
    def _device_entry_ids(dev: Any) -> set[str]:
        """Config entry ids of a device. Newer HA deprecates
        ``DeviceEntry.config_entries`` (removal 2027.10) in favour of
        ``config_entry_id``; read that when the attribute exists and touch
        the deprecated one only on an HA that lacks it."""
        if dev is None:
            return set()
        if hasattr(type(dev), "config_entry_id") or "config_entry_id" in getattr(
            dev, "__dict__", {}
        ):
            cid = getattr(dev, "config_entry_id", None)
            return {cid} if cid else set()
        return set(getattr(dev, "config_entries", None) or ())

    @callback
    def _on_device_registry_update_for_derive(self, event: Event) -> None:
        """Device-registry update for a mobile_app device (or a removal)."""
        try:
            data = getattr(event, "data", None) or {}
            relevant = data.get("action") == "remove"
            if not relevant:
                from homeassistant.helpers import device_registry as dr  # noqa: PLC0415

                dev = dr.async_get(self.hass).async_get(data.get("device_id") or "")
                entry_ids = self._device_entry_ids(dev)
                mobile_ids = {
                    e.entry_id
                    for e in self.hass.config_entries.async_entries("mobile_app")
                }
                relevant = bool(entry_ids & mobile_ids)
        except Exception:  # noqa: BLE001
            relevant = False
        if relevant:
            self._schedule_rederive()

    def _on_options_refreshed(self) -> None:
        """Options changed since the last derivation: re-derive (debounced)
        and drop the Repairs issue once a life-safety route exists."""
        fp = self._config_fingerprint()
        if fp == self._derive_config_fingerprint:
            return
        self._derive_config_fingerprint = fp
        if self._ls_owner_issue_active and self._has_ls_route():
            self._clear_ls_owner_issue()
        if self._derived is not None:
            self._schedule_rederive()

    def _rebuild_digest_timers(self) -> None:
        for unsub in self._digest_unsubs:
            try:
                unsub()
            except Exception:  # noqa: BLE001
                pass
        self._digest_unsubs.clear()
        self._setup_digest_timers()

    async def _resolve_owner_cfg(self) -> tuple[dict[str, Any] | None, str | None, str]:
        """(owner recipient dict or None, owner person or None, status).

        Uses the derived owner when derivation has run; otherwise resolves on
        demand (INV-LS-OWNER covers boot before the first derivation).
        """
        from .nm_derive import (  # noqa: PLC0415
            STATUS_NO_PHONE,
            derived_person_dict,
            phone_service_for_user,
            resolve_owner,
        )

        res = self._derived
        if res is not None and res.owner_person:
            for p in self._derived_persons:
                if p.get(CONF_NM_PERSON_ENTITY) == res.owner_person:
                    return p, res.owner_person, "ok"
            for s in res.status:
                if s.get("person") == res.owner_person:
                    return None, res.owner_person, str(s.get("status"))
            return None, res.owner_person, STATUS_NO_PHONE
        uid, person = await resolve_owner(self.hass)
        if person is None or uid is None:
            return None, None, "owner has no person entry"
        service, status = phone_service_for_user(self.hass, uid)
        if service is None:
            return None, person, status
        return derived_person_dict(person, service, ls_only=False), person, "ok"

    def _has_ls_route(self) -> bool:
        """At least one recipient has a life-safety route with a handle."""
        for p in self.persons():
            pid = p.get(CONF_NM_PERSON_ENTITY, "")
            for ch in self._route_for_recipient(
                pid, _NM_LS_PROBE_HAZARD, Severity.CRITICAL,
            ):
                if self._channel_enabled(ch) and p.get(_NM_HANDLE_KEYS.get(ch, ""), ""):
                    return True
        return False

    def _raise_ls_owner_issue(self, detail: str) -> None:
        self._ls_owner_issue_active = True
        try:
            from homeassistant.helpers import issue_registry as ir  # noqa: PLC0415

            ir.async_create_issue(
                self.hass, DOMAIN, NM_LS_NO_RECIPIENT_ISSUE_ID,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=NM_LS_NO_RECIPIENT_ISSUE_ID,
                translation_placeholders={"detail": detail},
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("NM: create_issue failed (swallowed)", exc_info=True)

    def _clear_ls_owner_issue(self) -> None:
        if not self._ls_owner_issue_active:
            return
        self._ls_owner_issue_active = False
        try:
            from homeassistant.helpers import issue_registry as ir  # noqa: PLC0415

            ir.async_delete_issue(self.hass, DOMAIN, NM_LS_NO_RECIPIENT_ISSUE_ID)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("NM: delete_issue failed (swallowed)", exc_info=True)

    # =========================================================================
    # Lifecycle
    # =========================================================================

    async def async_setup(self) -> None:
        """Set up the Notification Manager — recover state, prune DB, set up digest timers."""
        if not self.enabled:
            _LOGGER.info("Notification Manager disabled")
            return

        _LOGGER.info("Notification Manager starting setup")

        # NM Cycle B B4: arm boot-settle window — first NM_BOOT_SETTLE_S
        # seconds collapse repeat (coord, hazard) emits to one to prevent
        # restart-replay fan-out.
        self._boot_settle_until = dt_util.utcnow().timestamp() + NM_BOOT_SETTLE_S
        self._boot_settle_seen.clear()

        # Prune old notifications
        database = self.hass.data.get(DOMAIN, {}).get("database")
        if database:
            pruned = await database.prune_notification_log(RETENTION_NOTIFICATION_LOG)
            if pruned:
                _LOGGER.info("Pruned %d old notification log entries", pruned)
            pruned_inbound = await database.prune_inbound_log(RETENTION_NOTIFICATION_LOG)
            if pruned_inbound:
                _LOGGER.info("Pruned %d old inbound log entries", pruned_inbound)

        # Recover state from DB
        await self._recover_state_from_db()

        # NM-IMESSAGE-OUTBOUND-DEAD-1: load the persisted dead-channel clock
        # (merges any outcomes recorded before this point) and close
        # episodes of channels that are no longer enabled.
        await self._dead_load()

        # Set up digest timers
        self._setup_digest_timers()

        # NM alerts cycle 1 D6.2: derive recipients after HA has started
        # (immediately when it already runs), and again on person /
        # mobile_app registry changes (debounced) and on options refresh.
        if NM_DERIVE_DEFAULTS_ENABLED:
            try:
                from homeassistant.const import (  # noqa: PLC0415
                    EVENT_HOMEASSISTANT_STARTED,
                )
                from homeassistant.helpers.entity_registry import (  # noqa: PLC0415
                    EVENT_ENTITY_REGISTRY_UPDATED,
                )

                if getattr(self.hass, "is_running", False) is True:
                    self._derive_task = self.hass.async_create_task(
                        self.async_derive_recipients(),
                    )
                else:
                    async def _on_started(_event: Any) -> None:
                        self._derive_started_unsub = None
                        await self.async_derive_recipients()

                    self._derive_started_unsub = self.hass.bus.async_listen_once(
                        EVENT_HOMEASSISTANT_STARTED, _on_started,
                    )
                self._derive_registry_unsub = self.hass.bus.async_listen(
                    EVENT_ENTITY_REGISTRY_UPDATED,
                    self._on_registry_update_for_derive,
                )
                # Review B-F7: device-registry updates too (plan D6.2).
                from homeassistant.helpers.device_registry import (  # noqa: PLC0415
                    EVENT_DEVICE_REGISTRY_UPDATED,
                )

                self._derive_device_unsub = self.hass.bus.async_listen(
                    EVENT_DEVICE_REGISTRY_UPDATED,
                    self._on_device_registry_update_for_derive,
                )
            except Exception:  # noqa: BLE001
                _LOGGER.debug("NM derive scheduling failed", exc_info=True)

        # Subscribe to companion app action events
        self._action_unsub = self.hass.bus.async_listen(
            "mobile_app_notification_action", self._handle_companion_action
        )

        # NM Cycle C C4: register the `nm.mute_person_channel` service.
        # Idempotent — HA `services.async_register` overwrites an existing
        # registration silently. Wrapped in try/except so an unavailable
        # `hass.services` (test stubs) does not break setup.
        try:
            # v5.62.2 BUGFIX: this handler was a SYNC `def`, so HA ran it in an
            # executor thread, where `hass.async_create_task()` is not
            # thread-safe — the coroutine was created and dropped
            # ("coroutine ... was never awaited") and the service call returned
            # HTTP 500. The operator's mute escape hatch had therefore NEVER
            # worked; discovered 2026-08-08 while trying to mute an alert loop
            # in real time, which is the worst moment to find a broken kill
            # switch. An `async def` handler runs on the event loop and can
            # simply await the coroutine.
            async def _mute_service_handler(call):
                person_id = call.data.get("person_id")
                channel = call.data.get("channel")
                duration = call.data.get("duration_minutes")
                await self.async_mute_person_channel(
                    person_id=person_id,
                    channel=channel,
                    duration_minutes=duration,
                )
            self.hass.services.async_register(
                DOMAIN,
                SERVICE_NM_MUTE_PERSON_CHANNEL,
                _mute_service_handler,
            )
            _LOGGER.info(
                "NM Cycle C: registered service %s.%s",
                DOMAIN, SERVICE_NM_MUTE_PERSON_CHANNEL,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "NM Cycle C: mute service registration skipped (test stub?)",
                exc_info=True,
            )

        # C4b: Subscribe to WhatsApp inbound events
        if self._channel_enabled("whatsapp"):
            self._wa_unsub = self.hass.bus.async_listen(
                "whatsapp_message_received", self._handle_whatsapp_reply
            )

        # C4b: Register Pushover reply webhook
        if self._channel_enabled("pushover"):
            try:
                webhook.async_register(
                    self.hass, DOMAIN, "NM Pushover Reply",
                    WEBHOOK_ID, self._handle_pushover_webhook,
                )
                self._webhook_unsub = True
            except Exception as e:
                _LOGGER.warning("Failed to register Pushover webhook: %s", e)

        # C4b+: Register BlueBubbles inbound webhook
        if self._channel_enabled("imessage"):
            try:
                webhook.async_register(
                    self.hass, DOMAIN, "NM BlueBubbles Reply",
                    WEBHOOK_BB_ID, self._handle_bb_webhook,
                )
                self._bb_webhook_registered = True
            except Exception as e:
                _LOGGER.warning("Failed to register BlueBubbles webhook: %s", e)

        # v4.6.2 D6: subscribe to regime-shift events for optional notification.
        # async_dispatcher_connect is fire-and-safe from the event loop —
        # capture unsubscribe so async_teardown can clean it up (Bug Class #38).
        from homeassistant.helpers.dispatcher import async_dispatcher_connect
        from .signals import SIGNAL_REGIME_EVENT_EMITTED

        self._regime_event_unsub = async_dispatcher_connect(
            self.hass,
            SIGNAL_REGIME_EVENT_EMITTED,
            self._handle_regime_event,
        )
        # NM-PERIMETER-REPEAT-STORM-1 option A: away/vacation resets the
        # home repeat budget.
        from .signals import SIGNAL_HOUSE_STATE_CHANGED
        self._house_state_unsub = async_dispatcher_connect(
            self.hass,
            SIGNAL_HOUSE_STATE_CHANGED,
            self._on_house_state_for_repeat_budget,
        )

        # Weekly digest flush: Sunday (weekday=6) at 09:00 local time.
        self._regime_digest_unsub = async_track_time_change(
            self.hass,
            self._flush_regime_weekly_digest,
            hour=9,
            minute=0,
            second=0,
        )

        # HIGH-A2(b): if security-ack gating is active (FIX 5(b)) and
        # CONF_NM_SECURITY_ACK_PERSONS is empty, name the resolved
        # fallback person in a one-shot WARNING so the operator can
        # verify or configure the authority list explicitly.
        try:
            allowed = list(
                self._config.get(CONF_NM_SECURITY_ACK_PERSONS, []) or []
            )
            if not allowed:
                _persons = self.persons()
                if _persons:
                    _fallback = _persons[0].get(CONF_NM_PERSON_ENTITY, "")
                    if _fallback:
                        _LOGGER.warning(
                            "NM security-alert ack authority defaulting "
                            "to %s — configure nm_security_ack_persons "
                            "if this is not intended.",
                            _fallback,
                        )
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "NM security-ack fallback warning skipped (swallowed)",
                exc_info=True,
            )

        _LOGGER.info(
            "Notification Manager ready (state=%s, today=%d)",
            self._alert_state,
            self._notifications_today_count,
        )

    async def async_teardown(self) -> None:
        """Tear down the Notification Manager."""
        self._ls_torn_down = True
        # Cancel repeat timer
        if self._repeat_unsub:
            self._repeat_unsub()
            self._repeat_unsub = None
        # NM multi-alarm: tracked timers + in-memory hints.
        self._ls_cancel_reload()
        self._ls_cancel_tripwire()
        self._ls_clear_hint()
        self._ls_paged_this_boot.clear()
        self._ls_unknown_since.clear()
        self._ls_cancel_panel_renew()
        self._ls_progress.clear()
        self._ls_cancel_acked_poll()
        self._ls_acked_present.clear()
        self._ls_acked_clear_count.clear()
        self._summary_timer_ids = set()

        # Cancel cooldown timer
        if self._cooldown_unsub:
            self._cooldown_unsub()
            self._cooldown_unsub = None

        # Cancel digest timers
        for unsub in self._digest_unsubs:
            unsub()
        self._digest_unsubs.clear()

        # NM alerts cycle 1 D6.2: derivation listeners / debounce / task.
        self._derive_torn_down = True
        _dt = self._derive_task
        self._derive_task = None
        if _dt is not None and hasattr(_dt, "done") and not _dt.done():
            try:
                _dt.cancel()
            except Exception:  # noqa: BLE001
                pass
        for _attr in (
            "_derive_started_unsub", "_derive_registry_unsub",
            "_derive_debounce_unsub", "_derive_device_unsub",
        ):
            _u = getattr(self, _attr, None)
            if _u is not None:
                try:
                    _u()
                except Exception:  # noqa: BLE001
                    pass
                setattr(self, _attr, None)

        # v4.6.2 D6: cancel regime-event subscription and digest timer
        if self._regime_event_unsub:
            self._regime_event_unsub()
            self._regime_event_unsub = None
        if self._house_state_unsub:
            self._house_state_unsub()
            self._house_state_unsub = None
        if self._regime_digest_unsub:
            self._regime_digest_unsub()
            self._regime_digest_unsub = None

        # Cancel countdown task
        if self._countdown_task and not self._countdown_task.done():
            self._countdown_task.cancel()
            self._countdown_task = None

        # Cancel action listener
        if self._action_unsub:
            self._action_unsub()
            self._action_unsub = None

        # Cancel inbound listeners (C4b)
        if self._wa_unsub:
            self._wa_unsub()
            self._wa_unsub = None
        if self._webhook_unsub:
            try:
                webhook.async_unregister(self.hass, WEBHOOK_ID)
            except Exception:
                pass
            self._webhook_unsub = False
        if self._bb_webhook_registered:
            try:
                webhook.async_unregister(self.hass, WEBHOOK_BB_ID)
            except Exception:
                pass
            self._bb_webhook_registered = False

        # Cancel light pattern
        if self._light_pattern_task and not self._light_pattern_task.done():
            self._light_pattern_task.cancel()
            try:
                await self._light_pattern_task
            except (asyncio.CancelledError, Exception):
                pass
            self._light_pattern_task = None

        # Restore lights if active
        await self._restore_alert_lights()

        # Halo S1b: stop listening for halo_ready and cancel in-flight panel
        # tasks. NO release (R2 decision): leases are TTL-bounded on Halo.
        if self._panel_ready_unsub:
            self._panel_ready_unsub()
            self._panel_ready_unsub = None
        for _task in list(self._panel_tasks):
            if not _task.done():
                _task.cancel()
        self._panel_tasks.clear()

        # NM-IMESSAGE-OUTBOUND-DEAD-1: cancel in-flight emits, then flush any
        # unsaved dead-channel clock so a restart resumes the episode.
        for _task in list(self._dead_tasks):
            if not _task.done():
                _task.cancel()
        self._dead_tasks.clear()
        self._dead_emit_in_flight.clear()
        if self._dead_dirty and self._dead_clock_loaded:
            await self._dead_save_now()

        _LOGGER.info("Notification Manager stopped")

    # =========================================================================
    # Core notification entry point
    # =========================================================================

    async def async_notify(
        self,
        coordinator_id: str,
        severity: Severity,
        title: str,
        message: str,
        hazard_type: str | None = None,
        location: str | None = None,
        source_anomaly_id: int | None = None,
        snapshot_url: str | None = None,
        snapshot_path: str | None = None,
        route_reason: str | None = None,
        *,
        quiet: bool = False,
        companion_actions: list[dict[str, Any]] | None = None,
        summary_only: bool = False,
    ) -> bool:
        """Main notification entry point — called by coordinators.

        ``summary_only`` (EC-ENPHASE-CONNECTIVITY-RESILIENCE-1 D2): hold the
        alert for each recipient's next summary (the same per-person loop as
        the quiet-hours hold, with its guards) and send no push, whatever the
        time. False = byte-identical.

        ``companion_actions`` (GARAGE-ARRIVE-DEPART-AUTO-1 Amendment 2):
        extra Companion App action buttons placed before the standard ones
        on a non-critical, non-quiet push (e.g. ``URA_GARAGE_CLOSE|<cover>``).

        Returns True when the notification went through the delivery path,
        False when it was dropped before it (disabled, kill switch, quiet
        hours, silence, perimeter window, dedup, boot-settle). Callers that
        latch on a send (``fire_stuck_signal``) use it; others ignore it.

        ``quiet`` (PERIMETER-IDENTITY-FOLLOWUP-1, v5.107.5): a non-interrupting
        follow-up. Same severity (so it clears the same per-channel severity
        floors and reaches the same recipients/channels), but each channel's
        quiet form: Pushover ``priority`` NM_QUIET_PUSHOVER_PRIORITY (no siren),
        Companion without the critical sound, text channels without the
        response menu. The house-wide side effects (wall panel, TTS, alert
        lights, CRITICAL ack/re-page engine) are skipped. False = byte-identical.

        Routes to appropriate channels based on severity and config.

        ``route_reason`` (CONSOL-1, wired 2026-10-20): caller-supplied audit
        label (e.g. NM_ROUTE_REASON_ENRICHED). When not None it replaces the
        computed route_reason on the delivered-path audit row; None keeps the
        computed label byte-identically. Before this param existed, every
        perimeter call that passed it raised TypeError and the alert was lost.

        Args:
            source_anomaly_id: Row id of the anomaly_log row that triggered
                this notification.  When provided, it is threaded into the
                D5 NM correlation row as ``linked_event_id`` so the two rows
                can be joined analytically.  Callers that don't have a row id
                at dispatch time (e.g., energy circuit NM alert, which fires
                before the D4 circuit row is written) leave this as None.
        """
        if not self.enabled:
            return False

        # v3.15.3: Messaging kill switch — block all outbound
        if self._messaging_suppressed:
            _LOGGER.debug("Notification suppressed by messaging kill switch: %s", title)
            return False

        # v3.15.3: Live severity re-check — re-read config from config entry
        # so OptionsFlow changes take effect without restart
        self._refresh_config()

        # Fix-up D-MED-4 (operator Q3 "stay quiet"): an acknowledged, still
        # present life-safety hazard re-raised at the same or lower severity
        # is not paged again; a severity increase pages as a new episode.
        if await self._ls_acked_present_blocks(
            coordinator_id, severity, title, hazard_type, location,
        ):
            return False

        # NM alerts cycle 1 D2 (INV-ONE-PER-EVENT): one per-notify set shared
        # by every held-for-summary write site, so one alert gives each
        # recipient at most one summary row.
        _queued: set[str] = set()

        # EC-ENPHASE-CONNECTIVITY-RESILIENCE-1 D2: summary line only, no
        # push, regardless of quiet hours (landed-late write episodes).
        if summary_only:
            _held_any = False
            for _pcfg in self.persons():
                if self._v1_explicit_stop(_pcfg, hazard_type, severity):
                    continue
                if await self._queue_summary_row(
                    _pcfg, coordinator_id, severity, title, message,
                    hazard_type, location, _queued,
                ):
                    _held_any = True
            _LOGGER.debug(
                "Notification held for summary (summary_only): %s (held=%s)",
                title, _held_any,
            )
            return _held_any

        # NM alerts cycle 1 D4 (INV-HOME-AWAKE-QUIET): security while the
        # house is home and awake = one quiet push. Computed before the panel
        # call so the quiet form (no panel / TTS / lights / siren / repeat)
        # applies. An operator-added extra life-safety hazard keeps its loud,
        # repeating path.
        _home_awake_security = self._is_home_awake_security(hazard_type)
        if _home_awake_security:
            quiet = True

        # Halo S1b: wall-panel channel. Placed BEFORE quiet hours (panels have
        # their own night gate) and before every other channel; gating is
        # synchronous, the halo.* call runs as a tracked background task so a
        # slow Halo never delays TTS/push. Off switch = no-op.
        if not quiet:
            self._schedule_panel_delivery(
                coordinator_id, severity, title, message, hazard_type, location,
                log_row=True,
            )

        # NM-IMAGE-1 (rev-2): pre-computed force-immediate predicate for the
        # security-image class. Consumed at BOTH suppression sites below —
        # the global quiet-hours early-return AND the per-person
        # effective_pref override — so the two sites cannot diverge if
        # config re-reads between them. Predicate is truthy on
        # `snapshot_path or snapshot_url` (rev-2 MED-4); empty string
        # means "no snapshot" and does NOT force. Kill switch:
        # NM_SECURITY_HAZARDS == frozenset() → predicate always False →
        # both sites revert to pre-cycle behavior byte-identically.
        # Uses the MODULE binding of NM_SECURITY_HAZARDS (rev-2 MED-3)
        # so a test monkeypatch on
        # `notification_manager.NM_SECURITY_HAZARDS` cleanly disables the
        # override at both sites.
        _force_immediate_for_security_image = (
            hazard_type in NM_SECURITY_HAZARDS
            and bool(snapshot_path or snapshot_url)
        )

        # Quiet hours check.
        #
        # NM Cycle C C3: replaces the flat "CRITICAL bypasses" gate with
        # a two-layer decision (safety floor + per-recipient bypass set).
        # * Global (recipient-less) DND-bypass reuses the DEFAULT_NM_PERSON_
        #   DND_BYPASS_SEVERITIES set → {CRITICAL} preserves v5.26.0
        #   behavior byte-identically for the global path.
        # * Life-safety hazards (NM_LIFE_SAFETY_HAZARDS) ALWAYS bypass
        #   (hard safety floor — see `_recipient_bypasses_dnd`).
        # * Per-recipient DND-bypass is evaluated per-person inside the
        #   fan-out loop below; here we only decide the GLOBAL emit.
        # NM Cycle C fix-up (2026-07-20, D3/B-HIGH-1): the global gate
        # must suppress only if BOTH the global default set fails AND no
        # configured recipient's per-recipient bypass set contains this
        # severity. Otherwise widened per-recipient bypass sets below
        # CRITICAL become unreachable (early-return kills the entire
        # per-person loop). Life-safety floor unchanged.
        # NM alerts cycle 1 D2.1: with NM_HOLD_FOR_SUMMARY_ENABLED the
        # quiet-hours early return moves below dedup / boot-settle and holds
        # the alert for the summary first. Kill switch False = this original
        # spot, no writes (pre-cycle).
        if not NM_HOLD_FOR_SUMMARY_ENABLED and self._v1_quiet_suppress(
            hazard_type, severity, _force_immediate_for_security_image,
        ):
            _LOGGER.debug("Notification suppressed during quiet hours: %s", title)
            self._quiet_suppressions += 1
            return False

        # C4b: Silence check — suppress non-CRITICAL when silenced
        # NM alerts cycle 1 D1.2: life safety at HIGH or above is never
        # silenced (matches the perimeter safe-word gate).
        if (
            severity != Severity.CRITICAL
            and not (
                severity >= Severity.HIGH
                and is_life_safety_hazard(self.hass, hazard_type)
            )
            and self._silence_until
            and dt_util.utcnow() < self._silence_until
        ):
            _LOGGER.debug("Notification suppressed by silence: %s", title)
            return False

        # SAFEWORD-WINDOW-1 D2: perimeter-scoped silence window opened by
        # "duke Nh". Scope invariants (see PLANNING_safeword_window.md):
        #   I1 never-blanket:  life-safety hazards ALWAYS pass through.
        #   I2 perimeter-only: only NM_SECURITY_HAZARDS (exterior_person /
        #                      exterior_vehicle) are ever suppressed here.
        #   I3 no repeat-suppress: the ack from "duke Nh" already stopped
        #                      the in-flight re-page via async_acknowledge;
        #                      this gate only affects NEW first-fires.
        #   I5 auto-expiry + surfaced: on the first async_notify after
        #                      expiry we emit exactly one "resumed" NM note.
        if (
            self._perimeter_silence_until
            and dt_util.utcnow() >= self._perimeter_silence_until
            and self._perimeter_silence_last_notified_expiry
            != self._perimeter_silence_until
        ):
            expired_at = self._perimeter_silence_until
            self._perimeter_silence_last_notified_expiry = expired_at
            self._perimeter_silence_until = None
            # Fire-and-forget the resume note so it doesn't reenter this
            # notify frame (the note itself is severity LOW, hazard None →
            # would not hit the perimeter gate anyway, but we keep the
            # cleared-window state consistent first).
            self.hass.async_create_task(
                self._emit_perimeter_window_resumed_note(expired_at)
            )
        if (
            self._perimeter_silence_until
            and dt_util.utcnow() < self._perimeter_silence_until
            and hazard_type in NM_SECURITY_HAZARDS
            and not is_life_safety_hazard(self.hass, hazard_type)
        ):
            _LOGGER.info(
                "NM: perimeter alert suppressed by safeword window "
                "(hazard=%s until=%s title=%s)",
                hazard_type,
                self._perimeter_silence_until.isoformat(),
                title,
            )
            self._perimeter_silence_suppressions += 1
            self._perimeter_silence_recent.append({
                "ts": dt_util.utcnow().isoformat(),
                "hazard": hazard_type,
                "title": title,
                "location": location,
            })
            return False

        # Dedup check
        if self._is_deduplicated(coordinator_id, title, location, severity):
            _LOGGER.debug("Notification deduplicated: %s", title)
            self._dedup_suppressions += 1
            return False

        # NM Cycle B B4: boot-settle collapse (per (coord, hazard)) for the
        # first NM_BOOT_SETTLE_S after async_setup. Life-safety CRITICAL
        # never collapses — safety trumps quieting.
        # NM Cycle C-2 D2: union helper — base frozenset ∪ operator extras.
        life_safety_hazard = is_life_safety_hazard(self.hass, hazard_type)
        if not life_safety_hazard and self._boot_settle_should_suppress(
            coordinator_id, hazard_type, location,
        ):
            _LOGGER.info(
                "NM: boot-settle suppress duplicate %s/%s within %ds window",
                coordinator_id, hazard_type, NM_BOOT_SETTLE_S,
            )
            # STUCK-SENSOR-S3B-S1-1: _is_deduplicated stamped this key as
            # sent above, but it was not sent. For latch-on-delivery callers
            # (stuck_signal) un-stamp it, or their next-tick retry would be
            # deduped for the full dedup window (900 s at MEDIUM).
            if hazard_type in NM_BOOT_SETTLE_LOCATION_KEYED_HAZARDS:
                self._dedup_cache.pop(
                    f"{coordinator_id}:{title}:{location or ''}", None,
                )
            return False

        # Hierarchical memory MVP (Stage 1) — NM severity conditioning
        # (deliverable 5a). Demote LOW hazard severity one notch when
        # the reading is within MEMORY_NM_CONDITIONING_SD_WINDOW of the
        # room-context baseline. Safety floor: MEMORY_INELIGIBLE_HAZARD_
        # TYPES are NEVER conditioned. Both the module const AND the
        # runtime switch entity must be True. Facade insufficient_history
        # → NO change (bias toward keeping severity).
        try:
            from ..const import (  # noqa: PLC0415
                MEMORY_INELIGIBLE_HAZARD_TYPES,
                MEMORY_NM_CONDITIONING_ENABLED,
                MEMORY_NM_CONDITIONING_SD_WINDOW,
            )
            if (
                MEMORY_NM_CONDITIONING_ENABLED
                and severity in (Severity.LOW, Severity.MEDIUM)
                and hazard_type
                and hazard_type not in MEMORY_INELIGIBLE_HAZARD_TYPES
                and hazard_type in ("high_humidity", "high_co2", "high_tvoc")
                and location
            ):
                # Runtime switch guard (default ON). v5.47.2: resolve the
                # entity_id from the registry by unique_id — the actual id
                # is device-name-derived (live:
                # switch.ura_coordinator_manager_memory_nm_conditioning),
                # so the old hardcoded guess never matched and conditioning
                # was inert (same class as the fan_veto fused-sensor bench
                # find, v5.46.0). Slug guess kept as fallback.
                _sw = None
                try:
                    from homeassistant.helpers import (  # noqa: PLC0415
                        entity_registry as er,
                    )
                    _sw_eid = er.async_get(self.hass).async_get_entity_id(
                        "switch", DOMAIN,
                        f"{DOMAIN}_memory_nm_conditioning",
                    )
                    if _sw_eid:
                        _sw = self.hass.states.get(_sw_eid)
                except Exception:  # noqa: BLE001
                    _sw = None
                if _sw is None:
                    _sw = self.hass.states.get(
                        "switch.ura_memory_nm_conditioning",
                    )
                # MED B3: _sw is None (entity not yet registered — boot
                # window) must mean NO conditioning (fall through unchanged),
                # not ON. Only condition when the switch exists AND reads on.
                if _sw is not None and str(_sw.state).lower() == "on":
                    facade = self.hass.data.get(DOMAIN, {}).get(
                        "memory_facade",
                    )
                    if facade is not None:
                        _slug = str(location).lower().replace(
                            " ", "_",
                        ).replace("-", "_")
                        _signal_map = {
                            "high_humidity": "humidity",
                            "high_co2": "co2",
                            "high_tvoc": "tvoc",
                        }
                        _signal = _signal_map[hazard_type]
                        ans = await facade.baseline(
                            f"room:{_slug}", _signal,
                            caller_id="observer",
                        )
                        if ans.verdict == "insufficient_history":
                            _LOGGER.debug(
                                "memory conditioning skipped: insufficient "
                                "history for %s/%s",
                                f"room:{_slug}", _signal,
                            )
                        if ans.verdict == "ok" and ans.value:
                            # ROOM-OCCUPIED-ENTITY-REGISTRY-RESOLVE-1 D3.
                            _live_id = conditioning_live_entity_id(
                                self.hass, location, _signal, _slug,
                            )
                            live = (
                                self.hass.states.get(_live_id)
                                if _live_id else None
                            )
                            try:
                                live_val = (
                                    float(live.state) if live else None
                                )
                            except (TypeError, ValueError):
                                live_val = None
                            if live_val is not None:
                                mean = ans.value["mean"]
                                sd = max(ans.value["sd"], 1e-6)
                                z = abs(live_val - mean) / sd
                                if z <= MEMORY_NM_CONDITIONING_SD_WINDOW:
                                    # Demote one notch — never below LOW
                                    # (the floor), never suppress.
                                    if severity == Severity.MEDIUM:
                                        _LOGGER.info(
                                            "NM memory-conditioning: "
                                            "%s=%.2f in %s is normal-"
                                            "for-context (z=%.2f, "
                                            "mean=%.2f, sd=%.2f) — "
                                            "demoting MEDIUM->LOW",
                                            _signal, live_val, location,
                                            z, mean, sd,
                                        )
                                        severity = Severity.LOW
                                    else:
                                        _LOGGER.debug(
                                            "NM memory-conditioning: "
                                            "%s=%.2f in %s normal (z="
                                            "%.2f) — already at LOW "
                                            "floor, no change",
                                            _signal, live_val, location,
                                            z,
                                        )
        except Exception:  # noqa: BLE001 — never fail a notify on memory I/O
            _LOGGER.debug(
                "NM memory conditioning raised (non-fatal)",
                exc_info=True,
            )

        # NM alerts cycle 1 D2.1 (V1, settled): the quiet-hours early return,
        # moved after silence / perimeter silence / dedup / boot-settle and
        # before TTS / lights / the per-person loop. Predicate unchanged. It
        # holds the alert for each recipient's summary first (the helper's
        # guards apply stored-`off` and life-safety-only), and returns True
        # when a row was held so latch-on-delivery callers latch.
        if NM_HOLD_FOR_SUMMARY_ENABLED and self._v1_quiet_suppress(
            hazard_type, severity, _force_immediate_for_security_image,
        ):
            _held_any = False
            for _pcfg in self.persons():
                if self._v1_explicit_stop(_pcfg, hazard_type, severity):
                    continue
                if await self._queue_summary_row(
                    _pcfg, coordinator_id, severity, title, message,
                    hazard_type, location, _queued,
                ):
                    _held_any = True
            _LOGGER.debug(
                "Notification held for summary during quiet hours: %s "
                "(held=%s)", title, _held_any,
            )
            self._quiet_suppressions += 1
            return _held_any

        severity_str = severity.name
        database = self.hass.data.get(DOMAIN, {}).get("database")
        now_str = dt_util.utcnow().isoformat()

        _LOGGER.info(
            "NM notify: coordinator=%s severity=%s title=%s",
            coordinator_id, severity_str, title,
        )

        # C4b: Append response dict to message for text channels
        if quiet:
            message_with_dict = message
        elif severity == Severity.CRITICAL:
            message_with_dict = f"{message}\n\n{CRITICAL_RESPONSE_TEXT}"
        else:
            message_with_dict = f"{message}\n\n{RESPONSE_DICT_TEXT}"

        # Determine which channels qualify by severity threshold
        channels_fired: list[str] = []
        # PERIMETER-IDENTITY-FOLLOWUP-1 review HIGH: a quiet follow-up is
        # informational. Its rows keep their TRUE severity but are written
        # pre-acknowledged (same idiom as the [ACK] audit row) so
        # get_active_critical / get_active_criticals never resurrect one as
        # a live CRITICAL (restart recovery would resume siren paging).
        _row_ack = 1 if quiet else 0

        # --- Global channels (TTS, Alert Lights) — always immediate ---
        # NM Cycle C fix-up (2026-07-20, D-R1 HIGH / C-INV-3 over-delivery):
        # the widened quiet-hours gate above admits the notify when ANY
        # recipient's DND-bypass set covers this severity. That's correct
        # for reaching the per-recipient messaging fan-out, but the
        # recipient-less global channels (TTS + alert lights) must NOT
        # inherit one person's personal bypass — otherwise a single
        # recipient's widened set wakes the whole house. Gate the two
        # global emits on the GLOBAL predicate: default set {CRITICAL}
        # + life-safety floor (via `_recipient_bypasses_dnd(None, ...)`).
        # NM Cycle C fix-up (2026-07-20, D-R4 LOW): under dry-run the
        # tts/lights paths must NOT burn bucket tokens (no-burn ruling)
        # and must not write a `delivered=1` row. `_send_tts` /
        # `_trigger_alert_lights` already short-circuit to `_log_dry_run`
        # which writes a `dry_run=1, delivered=0` row on our behalf.
        _global_dnd_ok = (
            not self._is_quiet_hours()
            or self._recipient_bypasses_dnd(None, hazard_type, severity)
        )
        # Quiet follow-up: `not quiet` first so it never consumes a slot.
        _tts_gate = not quiet and (
            self._channel_qualifies("tts", severity) if self._dry_run_active
            else self._channel_ready("tts", severity, hazard_type)
        )
        if _global_dnd_ok and _tts_gate:
            await self._send_tts(title, message)
            channels_fired.append("tts")
            if database and not self._dry_run_active:
                await database.log_notification(
                    coordinator_id, severity_str, title, message,
                    hazard_type, location, None, "tts", 1,
                )

        _lights_gate = not quiet and (
            self._channel_qualifies("lights", severity) if self._dry_run_active
            else self._channel_ready("lights", severity, hazard_type)
        )
        if _global_dnd_ok and _lights_gate:
            await self._trigger_alert_lights(hazard_type or "warning", severity)
            channels_fired.append("lights")
            if database and not self._dry_run_active:
                await database.log_notification(
                    coordinator_id, severity_str, title, message,
                    hazard_type, location, None, "lights", 1,
                )

        # --- Per-person channels ---
        # NM Cycle B fix-up (2026-07-20, C-HIGH-2): hoist bucket-take to
        # ONE take per channel per notification (see docstring on
        # `_gate_channels_for_notify`). Previously each `_channel_ready`
        # inside the per-person loop burned a token per person + per
        # unconfigured/digest-pref person, blowing capacity on fan-out.
        persons = self.persons()
        # NM Cycle C: run legacy → matrix migration exactly once so router
        # decisions are self-consistent for the process lifetime.
        self._migrate_legacy_severity_to_matrix()
        _channel_gate = self._gate_channels_for_notify(
            persons, severity, hazard_type, coordinator_id,
            force_immediate_for_security_image=(
                _force_immediate_for_security_image
            ),
            home_awake_security=_home_awake_security,
        )
        # NM alerts cycle 1 D1: life safety at HIGH or above (union set).
        _ls_high = (
            severity >= Severity.HIGH
            and is_life_safety_hazard(self.hass, hazard_type)
        )
        _ls_only = self._ls_only_ids
        _any_person_fired = False
        for person_cfg in persons:
            person_id = person_cfg.get(CONF_NM_PERSON_ENTITY, "")
            delivery_pref = person_cfg.get(CONF_NM_PERSON_DELIVERY_PREF, NM_DELIVERY_IMMEDIATE)

            # NM alerts cycle 1 D6.4 (INV-LS-ONLY-RESIDENT): a derived
            # life-safety-only resident gets nothing for any other hazard:
            # no send, no row, no audit row. Later recipients still run.
            if person_id in _ls_only and not is_life_safety_hazard(
                self.hass, hazard_type,
            ):
                continue

            # CRITICAL/HIGH always immediate. NM-IMAGE-1 (rev-2): image-
            # bearing security-class alerts (hazard in NM_SECURITY_HAZARDS
            # with a truthy snapshot) also force immediate, so the digest
            # queue path (which does NOT persist snapshot_path/
            # snapshot_url) never eats the attachment. Predicate computed
            # once at the top of `async_notify` and reused verbatim; both
            # suppression sites (early-return above and this override)
            # see the SAME Python-level value.
            if (
                severity in (Severity.CRITICAL, Severity.HIGH)
                or _force_immediate_for_security_image
            ):
                effective_pref = NM_DELIVERY_IMMEDIATE
            else:
                effective_pref = delivery_pref

            if effective_pref == NM_DELIVERY_OFF:
                continue

            # NM Cycle C C3: per-recipient quiet-hours veto for IMMEDIATE-pref
            # recipients only. A digest-pref recipient's rows are queued to
            # the DB and delivered at flush time — DND does not skip them.
            # IMMEDIATE-pref recipients keep the DND skip (a send is an
            # interruption). NM alerts cycle 1 D2.2 (V2): the skipped alert
            # is held for the recipient's summary instead of voided.
            _in_quiet = self._is_quiet_hours()
            _dnd_bypass = self._recipient_bypasses_dnd(
                person_id, hazard_type, severity,
            )
            if (
                _in_quiet
                and not _dnd_bypass
                and effective_pref == NM_DELIVERY_IMMEDIATE
            ):
                _v2_held = False
                if NM_HOLD_FOR_SUMMARY_ENABLED:
                    _v2_held = await self._queue_summary_row(
                        person_cfg, coordinator_id, severity, title,
                        message, hazard_type, location, _queued,
                        matrix_branch="dnd",
                    )
                if not _v2_held and database:
                    # NM-IMAGE-1 (rev-2): distinguish the L9 case from the
                    # generic "dnd_suppressed" reason. Cycle 1 D2.2: a
                    # stored `off` refused by the helper is labelled
                    # `pref_off` (off means off except life safety).
                    _stored_off = (
                        NM_HOLD_FOR_SUMMARY_ENABLED
                        and delivery_pref == NM_DELIVERY_OFF
                    )
                    _reason = (
                        "pref_off" if _stored_off
                        else NM_ROUTE_REASON_DND_SUPPRESSED_SECURITY_IMAGE
                        if _force_immediate_for_security_image
                        else "dnd_suppressed"
                    )
                    await self._emit_audit_row(
                        coordinator_id=coordinator_id,
                        severity=severity,
                        title=title,
                        hazard_type=hazard_type,
                        location=location,
                        recipient_id=person_id,
                        channel=None,
                        route_reason=_reason,
                        dnd_bypass_applied=False,
                        bucket_outcome="quiet_hours_suppressed",
                        matrix_branch="dnd",
                        delivered=0,
                        dry_run=1 if self._dry_run_active else 0,
                    )
                continue

            # NM Cycle C C1/C4: per-recipient routing matrix + mutes.
            _router_allowed = self._route_for_recipient(
                person_id, hazard_type, severity,
            )
            _matrix_branch = self._route_branch_label(
                self._get_person_cfg(person_id) or person_cfg,
                hazard_type, severity,
            )
            # NM alerts cycle 1 D4 (INV-HOME-AWAKE-QUIET): home-and-awake
            # security = ONE quiet push. Sits above the router (stored
            # overrides included) only in this case.
            # `_matrix_branch` keeps the router's branch for every policy
            # test below; only the audit row's label changes.
            _audit_branch = _matrix_branch
            # V3(a) reads the router's own set (a home-awake recipient with
            # no push channel is held, not voided).
            _router_nonempty = bool(_router_allowed)
            if _home_awake_security:
                _router_allowed = self._home_awake_channels(
                    person_cfg, _router_allowed, severity,
                )
                _audit_branch = NM_MATRIX_BRANCH_HOME_AWAKE_QUIET
            _dnd_bypass_applied = _in_quiet and _dnd_bypass
            # PERIMETER-FP D7 (v5.107.0): what ACTUALLY fired for THIS
            # recipient (channels_fired is per notify, not per person).
            fired_for_person: list[str] = []
            # NM-NO-CHANNEL-FIRED-1: entry-reset per recipient.
            _digest_queued = False
            # NM alerts cycle 1 D2: entry-reset per recipient.
            _held = False
            _ls_fallback_used = False
            # Channels whose send was attempted for R (the floor fallback
            # never re-sends on a channel that was just tried).
            _attempted: set[str] = set()

            # Pushover
            _pushover_key = person_cfg.get(CONF_NM_PERSON_PUSHOVER_KEY, "")
            _pushover_device = person_cfg.get(CONF_NM_PERSON_PUSHOVER_DEVICE, "")
            if _channel_gate.get("pushover", False) and "pushover" in _router_allowed:
                if _pushover_key and effective_pref == NM_DELIVERY_IMMEDIATE:
                    _attempted.add("pushover")
                    _ok = await self._send_pushover(title, message_with_dict, severity, _pushover_key, _pushover_device, snapshot_url=snapshot_url, snapshot_path=snapshot_path, quiet=quiet)
                    # NM alerts cycle 1 D2.4 (V6): count only a real send.
                    if _ok:
                        channels_fired.append("pushover")
                        fired_for_person.append("pushover")
                    if database:
                        await database.log_notification(
                            coordinator_id, severity_str, title, message,
                            hazard_type, location, person_id, "pushover",
                            1 if _ok else NM_DELIVERED_FAILED,
                            acknowledged=_row_ack,
                            # Review A-MED-1: a dry-run send is a dry-run row
                            # (never an unacked alarm for the multi-alarm set).
                            dry_run=1 if self._dry_run_active else 0,
                        )
            if (
                effective_pref == NM_DELIVERY_DIGEST
                and _pushover_key
                and "pushover" in _router_allowed
                and database
            ):
                await database.log_notification(
                    coordinator_id, severity_str, title, message,
                    hazard_type, location, person_id, "pushover", 0,
                    # Review B-F6: a dry-run queue row stays dry_run.
                    dry_run=1 if self._dry_run_active else 0,
                )
                _digest_queued = True

            # Companion App
            _companion_svc = person_cfg.get(CONF_NM_PERSON_COMPANION_SERVICE, "")
            if _channel_gate.get("companion", False) and "companion" in _router_allowed:
                if _companion_svc and effective_pref == NM_DELIVERY_IMMEDIATE:
                    _attempted.add("companion")
                    _ok = await self._send_companion(
                        title, message, severity, _companion_svc,
                        is_critical=(severity == Severity.CRITICAL and not quiet),
                        snapshot_url=snapshot_url,
                        snapshot_path=snapshot_path,
                        quiet=quiet,
                        extra_actions=companion_actions,
                    )
                    if _ok:
                        channels_fired.append("companion")
                        fired_for_person.append("companion")
                    if database:
                        await database.log_notification(
                            coordinator_id, severity_str, title, message,
                            hazard_type, location, person_id, "companion",
                            1 if _ok else NM_DELIVERED_FAILED,
                            acknowledged=_row_ack,
                            # Review A-MED-1: a dry-run send is a dry-run row
                            # (never an unacked alarm for the multi-alarm set).
                            dry_run=1 if self._dry_run_active else 0,
                        )
            if (
                effective_pref == NM_DELIVERY_DIGEST
                and _companion_svc
                and "companion" in _router_allowed
                and database
            ):
                await database.log_notification(
                    coordinator_id, severity_str, title, message,
                    hazard_type, location, person_id, "companion", 0,
                    # Review B-F6: a dry-run queue row stays dry_run.
                    dry_run=1 if self._dry_run_active else 0,
                )
                _digest_queued = True

            # WhatsApp
            _phone = person_cfg.get(CONF_NM_PERSON_WHATSAPP_PHONE, "")
            if _channel_gate.get("whatsapp", False) and "whatsapp" in _router_allowed:
                if _phone and effective_pref == NM_DELIVERY_IMMEDIATE:
                    _attempted.add("whatsapp")
                    # PERIMETER-FP D7: count WhatsApp only when it was sent.
                    _wa_ok = await self._send_whatsapp(
                        title, message_with_dict, _phone,
                        snapshot_url=snapshot_url, snapshot_path=snapshot_path,
                        life_safety=(
                            severity >= Severity.HIGH and life_safety_hazard
                        ),
                    )
                    if _wa_ok:
                        channels_fired.append("whatsapp")
                        fired_for_person.append("whatsapp")
                    if database:
                        await database.log_notification(
                            coordinator_id, severity_str, title, message,
                            hazard_type, location, person_id, "whatsapp",
                            1 if _wa_ok else NM_DELIVERED_FAILED,
                            acknowledged=_row_ack,
                            # Review A-MED-1: a dry-run send is a dry-run row
                            # (never an unacked alarm for the multi-alarm set).
                            dry_run=1 if self._dry_run_active else 0,
                        )
            if (
                effective_pref == NM_DELIVERY_DIGEST
                and _phone
                and "whatsapp" in _router_allowed
                and database
            ):
                await database.log_notification(
                    coordinator_id, severity_str, title, message,
                    hazard_type, location, person_id, "whatsapp", 0,
                    # Review B-F6: a dry-run queue row stays dry_run.
                    dry_run=1 if self._dry_run_active else 0,
                )
                _digest_queued = True

            # iMessage (BlueBubbles)
            _imessage_handle = person_cfg.get(CONF_NM_PERSON_IMESSAGE_HANDLE, "")
            if _channel_gate.get("imessage", False) and "imessage" in _router_allowed:
                if _imessage_handle and effective_pref == NM_DELIVERY_IMMEDIATE:
                    _attempted.add("imessage")
                    _ok = await self._send_imessage(title, message_with_dict, _imessage_handle, snapshot_url=snapshot_url, snapshot_path=snapshot_path)
                    if _ok:
                        channels_fired.append("imessage")
                        fired_for_person.append("imessage")
                    if database:
                        await database.log_notification(
                            coordinator_id, severity_str, title, message,
                            hazard_type, location, person_id, "imessage",
                            1 if _ok else NM_DELIVERED_FAILED,
                            acknowledged=_row_ack,
                            # Review A-MED-1: a dry-run send is a dry-run row
                            # (never an unacked alarm for the multi-alarm set).
                            dry_run=1 if self._dry_run_active else 0,
                        )
            if (
                effective_pref == NM_DELIVERY_DIGEST
                and _imessage_handle
                and "imessage" in _router_allowed
                and database
            ):
                await database.log_notification(
                    coordinator_id, severity_str, title, message,
                    hazard_type, location, person_id, "imessage", 0,
                    # Review B-F6: a dry-run queue row stays dry_run.
                    dry_run=1 if self._dry_run_active else 0,
                )
                _digest_queued = True

            # NM alerts cycle 1 D1.3: life-safety floor fallback. Life safety
            # at HIGH+ on the legacy branch that fired nothing for this
            # recipient (empty router set, or every gate closed): send on
            # the first enabled channel with a handle, OUTSIDE the channel
            # gate and `_channel_qualifies`, taking no token. Stored
            # overrides / matrix rows are authoritative and untouched.
            if (
                _ls_high
                and not fired_for_person
                and _matrix_branch == "legacy_fallback"
            ):
                _fb_ch = await self._ls_floor_fallback_send(
                    person_cfg, title, message, message_with_dict, severity,
                    snapshot_url=snapshot_url, snapshot_path=snapshot_path,
                    companion_actions=companion_actions,
                    exclude=_attempted,
                )
                if _fb_ch is not None:
                    channels_fired.append(_fb_ch)
                    fired_for_person.append(_fb_ch)
                    _ls_fallback_used = True
                    if database:
                        await database.log_notification(
                            coordinator_id, severity_str, title, message,
                            hazard_type, location, person_id, _fb_ch, 1,
                            acknowledged=_row_ack,
                        )

            # NM-NO-CHANNEL-FIRED-1 (2026-11-13): a digest-pref recipient
            # whose LEGACY routing yields no channel at this severity gets
            # ONE channel-agnostic digest row. Explicit matrix / override
            # rows are operator intent and are respected. Fix-up A2: only a
            # mute covering EVERY digest channel suppresses it.
            _digest_chs = (
                person_cfg.get(CONF_NM_PERSON_DIGEST_CHANNELS)
                or sorted(NM_CHANNELS_KNOWN)
            )
            # NM-SECURITY-IMAGE-SUBHIGH-NO-ROUTE-1: image-forced IMMEDIATE
            # from digest falls back to the digest row when nothing fired.
            _image_forced_from_digest = (
                delivery_pref == NM_DELIVERY_DIGEST
                and _force_immediate_for_security_image
                and severity not in (Severity.CRITICAL, Severity.HIGH)
                and not fired_for_person
            )
            if (
                (
                    effective_pref == NM_DELIVERY_DIGEST
                    or _image_forced_from_digest
                )
                and not _digest_queued
                and database
                and _matrix_branch == "legacy_fallback"
                and not all(
                    self._mute_active(person_id, _ch)
                    for _ch in _digest_chs
                )
            ):
                # NM alerts cycle 1 D2: routed through the one helper (shared
                # per-notify set + dry_run). Kill switch: the original write.
                if NM_HOLD_FOR_SUMMARY_ENABLED:
                    _held = await self._queue_summary_row(
                        person_cfg, coordinator_id, severity, title,
                        message, hazard_type, location, _queued,
                        matrix_branch=_audit_branch,
                        dnd_bypass_applied=_dnd_bypass_applied,
                    )
                else:
                    await database.log_notification(
                        coordinator_id, severity_str, title, message,
                        hazard_type, location, person_id,
                        NM_DIGEST_FALLBACK_CHANNEL, 0,
                    )
                    _digest_queued = True

            # NM alerts cycle 1 D2.3 (V3): nothing succeeded for an
            # IMMEDIATE recipient and either (a) the router set was
            # non-empty (bucket closed / no handle / failed send, any
            # branch), or (b) the set was empty on the legacy branch.
            # An empty set from an override / matrix row / mute /
            # class_filter is an explicit stop and stays no_channel_fired.
            if (
                NM_HOLD_FOR_SUMMARY_ENABLED
                and not fired_for_person
                and not _digest_queued
                and not _held
                and (
                    effective_pref == NM_DELIVERY_IMMEDIATE
                    # Review D-LOW-1: a digest-pref recipient whose routed
                    # channels have no handle queued nothing -> held.
                    or (
                        effective_pref == NM_DELIVERY_DIGEST
                        and _router_nonempty
                    )
                )
                and (
                    _router_nonempty
                    or (
                        _matrix_branch == "legacy_fallback"
                        # A mute covering every summary channel is an
                        # explicit stop (same rule as the fallback above).
                        and not all(
                            self._mute_active(person_id, _ch)
                            for _ch in _digest_chs
                        )
                    )
                )
            ):
                _held = await self._queue_summary_row(
                    person_cfg, coordinator_id, severity, title, message,
                    hazard_type, location, _queued,
                    matrix_branch=_audit_branch,
                    dnd_bypass_applied=_dnd_bypass_applied,
                )

            if fired_for_person:
                _any_person_fired = True
                # Fix-up A-LOW-1: the all-clear union includes the FIRST
                # alert's channels (a clear before any repeat still reaches
                # this person, on every channel they were paged on).
                if (
                    NM_REPEAT_GENTLE_ENABLED
                    and severity == Severity.CRITICAL
                    and not quiet
                    and is_life_safety_hazard(self.hass, hazard_type)
                ):
                    self._ls_paged_this_boot.setdefault(
                        self._ls_key(coordinator_id, hazard_type, location), {},
                    ).setdefault(person_id, set()).update(fired_for_person)

            # NM Cycle C C2: single per-recipient audit row. A held row's
            # audit row was written by `_queue_summary_row` (one audit row
            # per recipient per notify).
            if database and not _held:
                per_person_fired = sorted(set(fired_for_person))
                _audit_route_reason = (
                    NM_ROUTE_REASON_FORCE_IMMEDIATE_SECURITY_IMAGE
                    if _force_immediate_for_security_image
                    else (
                        "hazard_override" if _matrix_branch == "hazard_override"
                        else "matrix_default" if _matrix_branch == "matrix_default"
                        else "legacy_fallback"
                    )
                )
                if route_reason is not None:
                    _audit_route_reason = route_reason
                if _ls_fallback_used:
                    _audit_route_reason = NM_ROUTE_REASON_LS_FLOOR_FALLBACK
                await self._emit_audit_row(
                    coordinator_id=coordinator_id,
                    severity=severity,
                    title=title,
                    hazard_type=hazard_type,
                    location=location,
                    recipient_id=person_id,
                    channel=",".join(per_person_fired) or None,
                    route_reason=_audit_route_reason,
                    dnd_bypass_applied=_dnd_bypass_applied,
                    bucket_outcome=(
                        "accepted" if per_person_fired
                        else NM_BUCKET_DIGEST_QUEUED if _digest_queued
                        else NM_BUCKET_NO_CHANNEL_FIRED
                    ),
                    matrix_branch=_audit_branch,
                    delivered=1 if per_person_fired else 0,
                    dry_run=1 if self._dry_run_active else 0,
                    acknowledged=_row_ack,
                    # Fix-up A1: an IMMEDIATE-pref recipient whose router
                    # allowed no channel dropped by its OWN policy - not a
                    # routing hole.
                    routing_hole=not (
                        effective_pref == NM_DELIVERY_IMMEDIATE
                        and not _router_allowed
                    ),
                )

        # NM alerts cycle 1 D1.4 (INV-LS-OWNER): life safety at HIGH+ that
        # fired no per-person channel for anyone (TTS / lights do not count)
        # goes to the owner's derived phone, outside the gate.
        if _ls_high and not _any_person_fired and NM_LS_OWNER_FALLBACK_ENABLED:
            _owner_ch = await self._ls_owner_fallback(
                coordinator_id, severity, title, message, hazard_type,
                location, snapshot_url=snapshot_url,
                snapshot_path=snapshot_path,
                companion_actions=companion_actions, row_ack=_row_ack,
            )
            if _owner_ch is not None:
                channels_fired.append(_owner_ch)
        elif _ls_high and _any_person_fired:
            # The next life-safety alert routed normally: the Repairs
            # issue is stale.
            self._clear_ls_owner_issue()

        # Activity log: notification sent
        activity_logger = self.hass.data.get(DOMAIN, {}).get("activity_logger")
        if activity_logger:
            self.hass.async_create_task(
                activity_logger.log(
                    coordinator="notification",
                    action="notification_sent",
                    description=f"{severity_str} alert: {title} via {', '.join(channels_fired) or 'none'}",
                    importance="notable" if severity != Severity.CRITICAL else "critical",
                    details={
                        "severity": severity_str,
                        "source_coordinator": coordinator_id,
                        "channels": channels_fired,
                        "hazard_type": hazard_type,
                        "location": location,
                    },
                )
            )

        # v4.6.3 D5/D11/D12: Emit anomaly correlation event for NM alert dispatch.
        # This is NOT a re-write of the source anomaly — it records that an alert
        # was dispatched, enabling "alert dispatch rate" queries without double-counting
        # the original anomaly.
        if channels_fired:  # Only emit if alert actually went through a channel
            # B2 fix: await directly (A5) and pass source_anomaly_id for linked_event_id
            await self._emit_nm_dispatch_anomaly(
                coordinator_id=coordinator_id,
                severity_str=severity_str,
                title=title,
                channels_fired=channels_fired,
                hazard_type=hazard_type,
                location=location,
                source_anomaly_id=source_anomaly_id,
            )

        # Update sensor caches
        self._last_notification = {
            "severity": severity_str,
            "coordinator": coordinator_id,
            "title": title,
            "message": message,
            "hazard_type": hazard_type,
            "location": location,
            "channels": channels_fired,
            "timestamp": now_str,
        }
        self._notifications_today_count += 1
        self._notifications_by_severity[severity_str] = (
            self._notifications_by_severity.get(severity_str, 0) + 1
        )
        self._update_hourly_count()

        # Fire entity updates
        async_dispatcher_send(self.hass, SIGNAL_NM_ENTITIES_UPDATE)

        # NM-NO-CHANNEL-FIRED-1 (4): zero-route trip-wire.
        await self._maybe_fire_no_route_tripwire()

        # CRITICAL: start ack/repeat engine (never for a quiet follow-up)
        if severity == Severity.CRITICAL and not quiet:
            await self._enter_alerting(
                coordinator_id, severity_str, title, message,
                hazard_type, location,
                snapshot_url=snapshot_url,
                snapshot_path=snapshot_path,
            )
        return True

    async def _maybe_fire_no_route_tripwire(self) -> None:
        """NM-NO-CHANNEL-FIRED-1 (4): zero-route trip-wire.

        When >= NM_NO_ROUTE_TRIPWIRE_COUNT no_channel_fired outcomes fall in
        the rolling NM_NO_ROUTE_TRIPWIRE_WINDOW_S window, record an
        ``nm.no_route_tripwire`` anomaly and raise ONE HIGH NM alert (HIGH is
        forced immediate). Cooldown = window. The stamp is set BEFORE the
        inner notify so a no-route of the alert itself cannot recurse.
        """
        if NM_NO_ROUTE_TRIPWIRE_COUNT <= 0:
            return
        now = dt_util.utcnow()
        window = timedelta(seconds=NM_NO_ROUTE_TRIPWIRE_WINDOW_S)
        while self._no_route_times and now - self._no_route_times[0] > window:
            self._no_route_times.popleft()
        count = len(self._no_route_times)
        if count < NM_NO_ROUTE_TRIPWIRE_COUNT:
            return
        last = self._no_route_tripwire_last
        if last is not None and now - last < window:
            return
        self._no_route_tripwire_last = now
        try:
            from .anomaly_event import (  # noqa: PLC0415
                AnomalyEvent,
                AnomalySeverity,
                AnomalyType,
                build_context_json,
            )
            database = self.hass.data.get(DOMAIN, {}).get("database")
            if database is not None:
                await database.save_anomaly_event(AnomalyEvent(
                    coordinator="notification",
                    type="nm.no_route_tripwire",
                    severity=AnomalySeverity.WARNING,
                    anomaly_type=AnomalyType.POINT_IN_TIME,
                    detected_at=now.isoformat(),
                    payload=build_context_json(
                        source_signal="NM_NO_ROUTE_TRIPWIRE",
                        extra={
                            "count": count,
                            "threshold": NM_NO_ROUTE_TRIPWIRE_COUNT,
                            "window_s": NM_NO_ROUTE_TRIPWIRE_WINDOW_S,
                        },
                    ),
                    observed_value=float(count),
                    sample_size=count,
                ))
        except Exception:  # noqa: BLE001
            _LOGGER.debug("no-route trip-wire anomaly write failed", exc_info=True)
        await self.async_notify(
            "notification", Severity.HIGH,
            "URA alerts reaching nobody",
            (
                f"{count} alerts in the last "
                f"{NM_NO_ROUTE_TRIPWIRE_WINDOW_S // 3600} h routed to no "
                "channel and no digest. Check NM channel severity gates and "
                "recipient routing."
            ),
            hazard_type="nm_no_route",
        )

    async def _emit_nm_dispatch_anomaly(
        self,
        coordinator_id: str,
        severity_str: str,
        title: str,
        channels_fired: list,
        hazard_type: str | None,
        location: str | None,
        source_anomaly_id: int | None = None,
    ) -> None:
        """Emit AnomalyEvent for NM alert dispatch correlation (D5 / D11 / D12).

        Writes a distinct 'nm_alert_dispatched' event so alert-dispatch rate
        can be queried without conflating it with the source anomaly.
        Never raises — exceptions are swallowed.

        B2 fix: ``source_anomaly_id`` is threaded into ``linked_event_id`` in
        context_json so the NM correlation row can be joined to the source
        anomaly row.  Callers that don't have a row id at dispatch time pass
        None, in which case the field is omitted from context_json (the
        build_context_json helper drops None values).

        Lookup strategy: the id comes from the caller via async_notify's
        ``source_anomaly_id`` kwarg, which callers set to the return value of
        save_anomaly_event() / store_event() when they have it.  No DB
        round-trip is required here.
        """
        try:
            from homeassistant.util import dt as dt_util  # noqa: PLC0415
            from .anomaly_event import (  # noqa: PLC0415
                AnomalyEvent,
                AnomalySeverity,
                AnomalyType,
                build_context_json,
            )

            _severity_map = {
                "critical": AnomalySeverity.CRITICAL,
                "high": AnomalySeverity.WARNING,
                "medium": AnomalySeverity.INFO,
                "low": AnomalySeverity.INFO,
            }
            now_iso = dt_util.utcnow().isoformat()
            _ctx = build_context_json(
                source_signal="SIGNAL_NM_DISPATCH",
                linked_event_id=source_anomaly_id,  # B2 fix: FK to source anomaly row
                extra={
                    "source_coordinator": coordinator_id,
                    "severity": severity_str,
                    "title": title,
                    "channels": channels_fired,
                    "hazard_type": hazard_type,
                    "location": location,
                },
            )
            _event = AnomalyEvent(
                coordinator="notification",
                type="nm.alert_dispatched",
                severity=_severity_map.get(severity_str, AnomalySeverity.WARNING),
                anomaly_type=AnomalyType.POINT_IN_TIME,
                detected_at=now_iso,
                payload=_ctx,
                # Binary correlation rows have no natural metric values — leave defaults (0.0/0)
                observed_value=1.0,  # Sentinel: 1 dispatch occurred
                sample_size=1,
            )
            database = self.hass.data.get(DOMAIN, {}).get("database")
            if database is not None:
                await database.save_anomaly_event(_event)
                _LOGGER.debug(
                    "NM dispatch anomaly emitted: source=%s severity=%s channels=%s linked=%s",
                    coordinator_id, severity_str, channels_fired, source_anomaly_id,
                )
            # D12: also log to activity_logger with action="anomaly"
            # A2 fix: include source_anomaly_id in description so distinct dispatches
            # don't coalesce in the dedup window (same severity + channel → same static string).
            activity_logger = self.hass.data.get(DOMAIN, {}).get("activity_logger")
            if activity_logger:
                await activity_logger.log(
                    coordinator="notification",
                    action="anomaly",
                    description=(
                        f"NM alert dispatched: {severity_str} from {coordinator_id} "
                        f"via {', '.join(channels_fired)} "
                        f"(id={source_anomaly_id} t={now_iso[:19]})"
                    ),
                    importance="notable" if severity_str != "critical" else "critical",
                    details={
                        "type": "nm.alert_dispatched",
                        "source_coordinator": coordinator_id,
                        "severity": severity_str,
                        "channels": channels_fired,
                        "linked_event_id": source_anomaly_id,
                    },
                )
        except Exception:
            _LOGGER.debug("_emit_nm_dispatch_anomaly failed (swallowed)", exc_info=True)

    # =========================================================================
    # Channel dispatchers
    # =========================================================================

    def _companion_media_path(self, snapshot_path: str | None) -> str | None:
        """Map a local snapshot file to ``/media/<key>/<rel>`` using
        ``hass.config.media_dirs`` (read at send time; never hard-coded).
        Returns None when no media dir contains the file."""
        if not snapshot_path:
            return None
        try:
            media_dirs = dict(getattr(self.hass.config, "media_dirs", None) or {})
        except (TypeError, ValueError):
            return None
        target = os.path.realpath(snapshot_path)
        for key, base in media_dirs.items():
            if not isinstance(key, str) or not isinstance(base, str) or not base:
                continue
            root = os.path.realpath(base)
            try:
                if os.path.commonpath([target, root]) != root or target == root:
                    continue
            except ValueError:
                continue
            rel = os.path.relpath(target, root).replace(os.sep, "/")
            return "/media/" + quote(key, safe="") + "/" + "/".join(
                quote(seg, safe="") for seg in rel.split("/")
            )
        return None

    def _pushover_attachment_path(self, snapshot_path: str | None) -> str | None:
        """Local snapshot path for Pushover ``attachment``, only when HA
        would accept it (``hass.config.is_allowed_path``)."""
        if not snapshot_path:
            return None
        try:
            allowed = self.hass.config.is_allowed_path(snapshot_path)
        except Exception:  # noqa: BLE001 — never block the send
            return None
        return snapshot_path if allowed is True else None

    async def _send_pushover(
        self,
        title: str,
        message: str,
        severity: Severity,
        user_key: str,
        device: str = "",
        snapshot_url: str | None = None,
        snapshot_path: str | None = None,
        *,
        menu_safe: bool = False,
        quiet: bool = False,
    ) -> bool:
        """Send notification via Pushover.

        ``quiet``: send at NM_QUIET_PUSHOVER_PRIORITY with no sound override
        regardless of severity (non-siren follow-up).

        NM-PUSH-IMAGE-FORM-1: HA pushover notify reads only
        ``data["attachment"]`` (a local path, allow-listed); the old
        ``attachment_url`` key was silently ignored and is no longer sent.
        """
        # NM-INBOUND-HOUSE-QUERIES-1 send rail (see _send_companion).
        if not menu_safe:
            self._diag_send_epoch += 1
        if self._dry_run_active:
            await self._log_dry_run(channel="pushover", target=device or user_key[:8], title=title)
            return True
        service_name = self._config.get(CONF_NM_PUSHOVER_SERVICE, "notify.pushover")
        try:
            domain, service = service_name.split(".", 1)
            data: dict[str, Any] = {
                "title": title,
                "message": message,
            }
            # Target specific device if configured, otherwise sends to all
            if device:
                data["target"] = device
            # Set priority based on severity
            extra: dict[str, Any] = {}
            if quiet:
                extra = {"priority": NM_QUIET_PUSHOVER_PRIORITY}
            elif severity == Severity.CRITICAL:
                extra = {"priority": 1, "sound": "siren"}
            elif severity == Severity.HIGH:
                extra = {"priority": 1}
            # NM-PUSH-IMAGE-FORM-1: HA's pushover notify reads ONLY
            # data["attachment"] as a LOCAL file path, gated on
            # hass.config.is_allowed_path (attachment_url is unsupported).
            _att = NotificationManager._pushover_attachment_path(self, snapshot_path)
            if _att:
                extra["attachment"] = _att
            if extra:
                data["data"] = extra
            await self.hass.services.async_call(domain, service, data, blocking=True)
            self._update_channel_health("pushover", True)
            # NM alerts cycle 1 D2.4 (V6): True = the service call
            # returned without raising.
            return True
        except Exception as e:
            _LOGGER.error("Pushover send failed: %s", e)
            self._update_channel_health("pushover", False)
            return False
        finally:
            # Review B LOW-2: close windows again AFTER the send await — a
            # `diag` that opened a window during this send must not survive.
            if not menu_safe:
                self._diag_send_epoch += 1

    async def _send_companion(
        self,
        title: str,
        message: str,
        severity: Severity,
        service_name: str,
        is_critical: bool = False,
        snapshot_url: str | None = None,
        snapshot_path: str | None = None,
        *,
        menu_safe: bool = False,
        reply: bool = False,
        quiet: bool = False,
        extra_actions: list[dict[str, Any]] | None = None,
    ) -> bool:
        """Send notification via HA Companion App.

        ``reply=True`` (only from ``_send_reply``, Review A A2): a text reply
        carries NO action buttons — the plain Acknowledge button bulk-acks
        without a safe word and must never sit under a CRITICAL's status
        reply. Alert pushes keep their buttons.
        """
        # NM-INBOUND-HOUSE-QUERIES-1 send rail: close every diag menu window
        # (sync, before dry-run return and before any await).
        if not menu_safe:
            self._diag_send_epoch += 1
        if self._dry_run_active:
            await self._log_dry_run(channel="companion", target=service_name, title=title)
            return True
        try:
            domain, service = service_name.split(".", 1)
            data: dict[str, Any] = {
                "title": title,
                "message": message,
            }
            if reply or quiet:
                # No actions on a reply or a quiet follow-up: the plain
                # Acknowledge button bulk-acks every open CRITICAL without
                # the safe word (review MEDIUM, v5.107.5).
                pass
            elif is_critical:
                data["data"] = {
                    "actions": [
                        {
                            "action": "ACKNOWLEDGE_URA_CRITICAL",
                            "title": "Acknowledge (safe word)",
                            "behavior": "textInput",
                            "textInputPlaceholder": "Enter safe word",
                            "textInputButtonTitle": "Submit",
                        },
                        {"action": "STATUS_URA", "title": "Status"},
                        {"action": "SILENCE_URA", "title": "Silence 30min"},
                    ],
                    "push": {"sound": {"name": "default", "critical": 1, "volume": 1.0}},
                }
            else:
                data["data"] = {
                    "actions": [
                        *(extra_actions or []),
                        {"action": "ACKNOWLEDGE_URA", "title": "Acknowledge"},
                        {"action": "STATUS_URA", "title": "Status"},
                        {"action": "SILENCE_URA", "title": "Silence 30min"},
                    ],
                }
            # SNAP-1: Companion `data.image` documented behavior is URL
            # (http/https or `/local/…`). Local-file paths under `/media/`
            # were NOT verified against the installed companion build;
            # we therefore keep the URL form for this channel and only
            # populate `image` when a URL is threaded.
            # NM-PUSH-IMAGE-FORM-1: prefer the relative /media/<key>/...
            # form (fetched over the app's authenticated HA connection —
            # the external URL may sit behind mTLS the phone can't pass);
            # fall back to the absolute URL when no media dir holds it.
            _img = NotificationManager._companion_media_path(self, snapshot_path) or snapshot_url
            if _img:
                data.setdefault("data", {})["image"] = _img
            await self.hass.services.async_call(domain, service, data, blocking=True)
            self._update_channel_health("companion", True)
            # NM alerts cycle 1 D2.4 (V6): True = the service call
            # returned without raising.
            return True
        except Exception as e:
            _LOGGER.error("Companion app send failed: %s", e)
            self._update_channel_health("companion", False)
            return False
        finally:
            # Review B LOW-2: close windows again AFTER the send await — a
            # `diag` that opened a window during this send must not survive.
            if not menu_safe:
                self._diag_send_epoch += 1

    async def _send_whatsapp(
        self, title: str, message: str, phone: str,
        snapshot_url: str | None = None,
        snapshot_path: str | None = None,
        *,
        menu_safe: bool = False,
        sender_entry: str | None = None,
        life_safety: bool = False,
    ) -> bool:
        """Send notification via WhatsApp (ha-wa-bridge).

        ``life_safety`` (v5.109.20): True exempts the send from the
        second-line rate cap (HIGH+ life-safety alerts and their all-clears).

        ``sender_entry`` (fix-up B1): None = an ALERT, sent from the
        configured sender line (option); "" = force the default line (no
        ``config_entry_id``, the payload of today); an entry id = that line.
        Replies pass the line their inbound arrived on (``_send_reply``).

        PERIMETER-FP D7 (v5.107.0): returns True only when the send was
        attempted without a known-bad bridge status AND the service call did
        not raise (dry-run returns True, as callers treated it as sent).
        Known gap: wa_bridge returns no ack, so a logged-out phone session
        behind a connected bridge still reads as success.

        SNAP-1: prefer ``media_path`` (local file, verified accepted by
        the installed whatsapp integration at
        /config/custom_components/whatsapp/__init__.py:109-124 — gated
        by ``hass.config.is_allowed_path``). URL form retained as
        fallback / kill-switch. When BOTH are provided, ``media_path``
        wins and ``media_url`` is dropped (the two are mutually
        exclusive in the integration's ``get_media_data`` at
        __init__.py:90-124, which reads path first if `media_url` is
        absent, and reads url first when present — passing both would
        make the server-side fetch the URL, defeating the point).
        """
        # NM-INBOUND-HOUSE-QUERIES-1 send rail (see _send_companion).
        if not menu_safe:
            self._diag_send_epoch += 1
        if self._dry_run_active:
            await self._log_dry_run(channel="whatsapp", target=phone, title=title)
            return True
        _wa_res: tuple | None = None
        try:
            outbound_text = f"*{title}*\n{message}"
            _echo_stamp = None
            payload: dict[str, Any] = {
                "number": phone,
                "message": outbound_text,
            }
            if snapshot_path:
                payload["media_path"] = snapshot_path
            elif snapshot_url:
                payload["media_url"] = snapshot_url
            # ha-wa-bridge 3.x renamed its domain whatsapp -> wa_bridge (same
            # send_message fields); prefer it, fall back to a 2.x install.
            wa_domain = next(
                (d for d in NM_WHATSAPP_SERVICE_DOMAINS
                 if self.hass.services.has_service(d, "send_message")),
                NM_WHATSAPP_SERVICE_DOMAINS[-1],
            )
            # NM-WHATSAPP-SECOND-LINE-SENDER-1 D2: the chosen sender line.
            # Unset option -> no key -> payload byte-identical to pre-cycle.
            _sender_opt = (
                self._wa_sender_option() if sender_entry is None
                else sender_entry
            )
            _sender_id: str | None = None
            _fell_back = False
            if wa_domain == "wa_bridge":
                if _sender_opt:
                    _sender_id, _reason = self._wa_sender_resolve(_sender_opt)
                    if _sender_id is None:
                        _fell_back = True
                        self._wa_sender_fallback(_reason, _sender_opt)
                    else:
                        self._wa_sender_ok()
                _ready, _status = self._wa_bridge_ready(_sender_id)
                if not _ready:
                    _LOGGER.warning(
                        "WhatsApp send skipped: wa_bridge not ready (status=%s)",
                        _status,
                    )
                    self._update_channel_health("whatsapp", False)
                    return False
            elif _sender_opt and not self._wa_sender_2x_logged:
                self._wa_sender_2x_logged = True
                _LOGGER.info(
                    "WhatsApp sender line option ignored: %s has no "
                    "per-entry sending", wa_domain,
                )
            if _sender_id is not None:
                payload["config_entry_id"] = _sender_id
                # v5.109.20 rate cap: alerts on a non-default line only;
                # replies (sender_entry given) are exempt; life-safety gets
                # the looser LS limits.
                # Review B B-2: the slot is RESERVED here (before the await)
                # and released if the send fails or leaves the line.
                if sender_entry is None:
                    _wa_res = self._wa_line_allow(_sender_id, phone, life_safety)
                    if _wa_res is None:
                        return False
                else:
                    # Replies are never capped but count toward the line's
                    # hourly window (real traffic on the line).
                    _wa_res = self._wa_line_count(_sender_id)
            # NM-ECHO-GUARD-SEND-RACE-1 (supersedes Review B B2 order): seed
            # the echo buffer BEFORE the blocking send. BlueBubbles reflects
            # the outbound back through the inbound webhook WHILE this await
            # is still running (~3 s with an attachment; echoes measured
            # 25-110 ms before the delivery row), so recording after the call
            # let the echo through as an unknown reply. B2's proof-of-send
            # intent is kept by the except-branch forget below.
            _echo_stamp = self._record_outbound_text(outbound_text)
            _retries_left = NM_WHATSAPP_SENDER_RETRY
            while True:
                try:
                    await self.hass.services.async_call(
                        wa_domain, "send_message",
                        payload,
                        blocking=True,
                    )
                    break
                except Exception as _svc_err:  # noqa: BLE001
                    # D2: the chosen entry unloaded between the pre-check and
                    # the call. wa_bridge raises ServiceValidationError in
                    # _resolve_bridge BEFORE any send, so resending without
                    # the key cannot double-send.
                    if (
                        "config_entry_id" not in payload
                        or _retries_left <= 0
                        or not _is_service_validation_error(_svc_err)
                    ):
                        raise
                    _retries_left -= 1
                    payload.pop("config_entry_id", None)
                    # B-2: the retry goes out on the default line.
                    self._wa_line_release(_wa_res)
                    _wa_res = None
                    _fell_back = True
                    self._wa_sender_fallback("sender_rejected", _sender_id)
            if _fell_back:
                # Review A A1: count fallback SENDS (this call succeeded
                # without the chosen line), not fallback decisions.
                self._wa_sender_fallbacks += 1
            self._update_channel_health("whatsapp", True)
            return True
        except Exception as e:
            _LOGGER.error("WhatsApp send failed: %s", e)
            # Proof-of-send (Review B B2): a failed dispatch must not leave
            # the slot this call seeded in the echo buffer.
            self._forget_outbound_text(outbound_text, _echo_stamp)
            # B-2: a failed send frees its reserved slot.
            self._wa_line_release(_wa_res)
            self._update_channel_health("whatsapp", False)
            return False
        finally:
            # Review B LOW-2: close windows again AFTER the send await — a
            # `diag` that opened a window during this send must not survive.
            if not menu_safe:
                self._diag_send_epoch += 1

    # PERIMETER-FP D7: wa_bridge `connection_status` values that mean
    # "down" (wa_bridge 3.1.1 client.py:30-91). Anything else is UNKNOWN and
    # treated as ready (today's behaviour) — the check can only turn a send
    # into a failure on a known-bad answer (INV-WA-TRUTH).
    _WA_BRIDGE_DOWN_STATUSES = frozenset(
        {"auth_failed", "error", "reconnecting", "disconnected"}
    )

    def _wa_line_allow(
        self, line: str, recipient: str, life_safety: bool = False,
    ) -> tuple | None:
        """Reserve a send slot on ``line`` for ``recipient`` (rate cap).

        Returns a reservation (pass to ``_wa_line_release`` if the send fails
        or leaves the line) or None when capped. The hourly caps count every
        send on the line; the min gap is per (line, recipient). Reserving
        before the send await stops concurrent alert tasks all passing the
        check. A skip counts and logs.
        """
        now = dt_util.utcnow().timestamp()
        key = (line, str(recipient))
        sends = self._wa_line_sends.setdefault(line, deque())
        while sends and now - sends[0] >= NM_WHATSAPP_LINE_WINDOW_S:
            sends.popleft()
        if life_safety:
            gap, cap = NM_WHATSAPP_LINE_LS_MIN_GAP_S, NM_WHATSAPP_LINE_LS_MAX_PER_HOUR
        else:
            gap, cap = NM_WHATSAPP_LINE_MIN_GAP_S, NM_WHATSAPP_LINE_MAX_PER_HOUR
        reason = ""
        last_sent = self._wa_line_last.get(key)
        if gap > 0 and last_sent is not None and now - last_sent < gap:
            reason = "min_gap"
        elif cap > 0 and len(sends) >= cap:
            reason = "hourly_cap"
        if not reason:
            sends.append(now)
            self._wa_line_last[key] = now
            return (line, key, now, last_sent)
        cls = "life-safety" if life_safety else "ordinary"
        if life_safety:
            self._wa_line_rate_limited_ls += 1
        else:
            self._wa_line_rate_limited += 1
        _LOGGER.debug(
            "WhatsApp %s alert skipped on line %s: rate cap (%s)",
            cls, line, reason,
        )
        last = self._wa_line_warned_at.get(life_safety)
        if last is None or now - last >= NM_WHATSAPP_LINE_WINDOW_S:
            self._wa_line_warned_at[life_safety] = now
            limits = ", ".join(
                [f"<=1 per {gap}s per chat"] * (gap > 0)
                + [f"<={cap} per hour"] * (cap > 0)
            )
            _LOGGER.warning(
                "WhatsApp sending line %s is rate-capped for %s alerts (%s; "
                "%s); those alerts are skipped on WhatsApp while capped "
                "(other channels unaffected)",
                line, cls, reason, limits,
            )
        return None

    def _wa_line_count(self, line: str) -> tuple:
        """Count an uncapped send (reply) in the line window; releasable."""
        now = dt_util.utcnow().timestamp()
        self._wa_line_sends.setdefault(line, deque()).append(now)
        return (line, None, now, None)

    def _wa_line_release(self, res: tuple | None) -> None:
        """Undo a reservation from ``_wa_line_allow`` (send failed / moved)."""
        if res is None:
            return
        line, key, stamp, prev = res
        sends = self._wa_line_sends.get(line)
        if sends is not None:
            try:
                sends.remove(stamp)
            except ValueError:
                pass
        if key is not None and self._wa_line_last.get(key) == stamp:
            if prev is None:
                self._wa_line_last.pop(key, None)
            else:
                self._wa_line_last[key] = prev

    def _wa_sender_option(self) -> str:
        """The configured sender entry id, or "" (sentinel/empty/absent).

        NM-OPTIONS-STALE-UNTIL-RESTART-1 (v5.109.20): reads the LIVE CM entry
        options through ``nm_cycle_a_knob`` (cache flushed by the CM update
        listener), so a save applies on the next send with no rebuild;
        ``self._config`` (the startup copy) is the fallback when the CM entry
        or key is absent.
        """
        live = nm_cycle_a_knob(self.hass, CONF_NM_WHATSAPP_SENDER_ENTRY, None)
        if live is None:
            live = self._config.get(CONF_NM_WHATSAPP_SENDER_ENTRY, "")
        raw = str(live or "").strip()
        if not raw or raw == NM_WHATSAPP_SENDER_DEFAULT:
            return ""
        return raw

    def _wa_sender_resolve(self, entry_id: str) -> tuple[str | None, str]:
        """(entry_id, "") when the chosen line is usable, else (None, reason).

        Registry lookup by entry id (never title): the entry must exist, be a
        ``wa_bridge`` entry, be LOADED, and its bridge must not report a
        known-down status. Never raises.
        """
        try:
            from homeassistant.config_entries import ConfigEntryState  # noqa: PLC0415
            entry = self.hass.config_entries.async_get_entry(entry_id)
            if entry is None or getattr(entry, "domain", None) != "wa_bridge":
                return None, "sender_entry_missing"
            if getattr(entry, "state", None) != ConfigEntryState.LOADED:
                return None, "sender_not_loaded"
        except Exception:  # noqa: BLE001
            return None, "sender_entry_missing"
        try:
            bridges = self.hass.data.get("wa_bridge")
            bridge = bridges.get(entry_id) if isinstance(bridges, dict) else None
            status = getattr(bridge, "connection_status", None)
            if status in self._WA_BRIDGE_DOWN_STATUSES:
                return None, "sender_down"
        except Exception:  # noqa: BLE001
            pass
        return entry_id, ""

    def _wa_sender_page_suppressed(self) -> bool:
        """Fix-up B2: True while HA is not running yet or within
        NM_WHATSAPP_SENDER_BOOT_GRACE_S of NM setup (boot ordering: the
        sender entry may load after URA)."""
        if getattr(self.hass, "is_running", False) is not True:
            return True
        age = (dt_util.utcnow() - self._wa_sender_grace_anchor).total_seconds()
        return age < NM_WHATSAPP_SENDER_BOOT_GRACE_S

    def _wa_sender_fallback(self, reason: str, entry_id: str | None) -> None:
        """A fallback decision: WARN + trip-wire once per state change.

        Inside the boot grace the fallback is logged only: no page, and
        neither the local state latch nor the per-day stuck-signal latch
        is consumed, so a real fallback after the grace still pages.
        """
        health = self._channel_health.get("whatsapp")
        if isinstance(health, dict):
            health["sender_fallback"] = reason
        if reason == self._wa_sender_state:
            return
        if self._wa_sender_page_suppressed():
            _LOGGER.info(
                "WhatsApp sender line %s unusable (%s) during startup; "
                "sending via the default line, not paging",
                entry_id, reason,
            )
            return
        self._wa_sender_state = reason
        self._wa_sender_state_entry = entry_id
        _LOGGER.warning(
            "WhatsApp sender line %s unusable (%s); sending via the default "
            "line, alerts will not notify", entry_id, reason,
        )
        from ._stuck_signal_nm import fire_stuck_signal  # noqa: PLC0415

        self._dead_spawn(
            fire_stuck_signal(
                self.hass,
                NM_WHATSAPP_SENDER_FALLBACK_KIND,
                (str(entry_id), reason),
                (
                    f"The WhatsApp sending line ({entry_id}) is unusable "
                    f"({reason}). Alerts are going out from the default "
                    "WhatsApp line, which does not make the phone notify."
                ),
                remedy=(
                    "Check the wa_bridge entry for the sending line, or set "
                    "the WhatsApp sending line back to Default."
                ),
                title_override="WhatsApp alerts sending from the default line",
                severity="HIGH",
            ),
            "ura_nm_wa_sender_fallback",
        )

    def _wa_sender_ok(self) -> None:
        """Chosen line usable again: clear the fallback state; after a paged
        fallback, log the recovery, stamp it and pair the stuck-signal
        recovery (Review B B2)."""
        health = self._channel_health.get("whatsapp")
        if self._wa_sender_state:
            prior, entry_id = self._wa_sender_state, self._wa_sender_state_entry
            _LOGGER.info(
                "WhatsApp sender line %s usable again (was %s)", entry_id, prior,
            )
            self._wa_sender_state = ""
            self._wa_sender_state_entry = None
            if isinstance(health, dict):
                health["sender_recovered_at"] = dt_util.utcnow().isoformat()
            from ._stuck_signal_nm import fire_stuck_signal_recovered  # noqa: PLC0415

            self._dead_spawn(
                fire_stuck_signal_recovered(
                    self.hass,
                    NM_WHATSAPP_SENDER_FALLBACK_KIND,
                    (str(entry_id), prior),
                    f"The WhatsApp sending line ({entry_id}) is usable again.",
                ),
                "ura_nm_wa_sender_recovered",
            )
        if isinstance(health, dict):
            health.pop("sender_fallback", None)

    def _wa_sender_display(self) -> dict[str, Any] | None:
        """Diagnostics: the configured sender line (title + id) or None."""
        entry_id = self._wa_sender_option()
        if not entry_id:
            return None
        title = None
        try:
            entry = self.hass.config_entries.async_get_entry(entry_id)
            title = getattr(entry, "title", None) if entry is not None else None
        except Exception:  # noqa: BLE001
            title = None
        return {"id": entry_id, "title": title}

    def _wa_bridge_ready(self, entry_id: str | None = None) -> tuple[bool, str]:
        """Pre-send check. Returns (ready, status_label). Never raises.

        ``entry_id`` (D2): the usable chosen sender line; readiness is that
        bridge's own status, so a down second line never fails a send while
        the main line is up (the caller already fell back) and a down main
        line does not block the second. None = today's any-bridge logic.
        """
        if entry_id:
            try:
                bridges = self.hass.data.get("wa_bridge")
                bridge = bridges.get(entry_id) if isinstance(bridges, dict) else None
                status = getattr(bridge, "connection_status", None)
                if status in self._WA_BRIDGE_DOWN_STATUSES:
                    return False, str(status)
                if status == "connected":
                    return True, "connected"
                return True, self._wa_probe_unknown(str(status))
            except Exception:  # noqa: BLE001
                return True, self._wa_probe_unknown("exception")
        # Public signal: wa_bridge config entries exist but none is LOADED.
        try:
            from homeassistant.config_entries import ConfigEntryState  # noqa: PLC0415
            entries = list(self.hass.config_entries.async_entries("wa_bridge"))
            if entries and not any(
                getattr(e, "state", None) == ConfigEntryState.LOADED for e in entries
            ):
                return False, "entry_not_loaded"
        except Exception:  # noqa: BLE001
            pass
        # Private signal, fully guarded.
        try:
            bridges = self.hass.data.get("wa_bridge")
            if not isinstance(bridges, dict) or not bridges:
                return True, self._wa_probe_unknown("no_bridge_data")
            statuses = [getattr(b, "connection_status", None) for b in bridges.values()]
            if any(st == "connected" for st in statuses):
                return True, "connected"
            known_bad = [st for st in statuses if st in self._WA_BRIDGE_DOWN_STATUSES]
            if known_bad and len(known_bad) == len(statuses):
                return False, str(known_bad[0])
            return True, self._wa_probe_unknown(str(statuses))
        except Exception:  # noqa: BLE001
            return True, self._wa_probe_unknown("exception")

    def _wa_probe_unknown(self, label: str) -> str:
        self._whatsapp_probe_unknown = getattr(self, "_whatsapp_probe_unknown", 0) + 1
        if not getattr(self, "_whatsapp_probe_unknown_logged", False):
            self._whatsapp_probe_unknown_logged = True
            _LOGGER.info(
                "WhatsApp pre-send check: bridge status unknown (%s) — "
                "sending as before", label,
            )
        return f"unknown:{label}"

    async def _send_imessage(
        self, title: str, message: str, handle: str,
        snapshot_url: str | None = None,
        snapshot_path: str | None = None,
        *,
        menu_safe: bool = False,
    ) -> bool:
        """Send notification via BlueBubbles (iMessage).

        IMSG-IMAGE-FAIL-1 (2026-08-14): mirror the working WhatsApp leg's
        key usage. The installed BlueBubbles integration accepts a local
        HA path via ``attachment`` and a URL via ``media_url`` — verified
        live via the diagnostic send end-to-end delivery with exactly
        this payload shape. Snapshots at ``/media/ura/snapshots/`` are
        inside HA's auto-allowed media directory. The prior SNAP-1
        docstring/warn claim that BlueBubbles lacks attachment support
        is FALSE for the installed version and has been removed
        (No-Fabrication hygiene).
        """
        # NM-INBOUND-HOUSE-QUERIES-1 send rail (see _send_companion).
        if not menu_safe:
            self._diag_send_epoch += 1
        if self._dry_run_active:
            await self._log_dry_run(channel="imessage", target=handle, title=title)
            return True
        try:
            outbound_text = f"{title}\n{message}"
            _echo_stamp = None
            payload: dict[str, Any] = {
                "addresses": handle,
                "message": outbound_text,
            }
            if snapshot_path:
                payload["attachment"] = snapshot_path
            elif snapshot_url:
                payload["media_url"] = snapshot_url
            # NM-ECHO-GUARD-SEND-RACE-1 (supersedes Review B B2 order): seed
            # the echo buffer BEFORE the blocking send. BlueBubbles reflects
            # the outbound back through the inbound webhook WHILE this await
            # is still running (~3 s with an attachment; echoes measured
            # 25-110 ms before the delivery row), so recording after the call
            # let the echo through as an unknown reply. B2's proof-of-send
            # intent is kept by the except-branch forget below.
            _echo_stamp = self._record_outbound_text(outbound_text)
            await self.hass.services.async_call(
                "bluebubbles", "send_message",
                payload,
                blocking=True,
            )
            self._update_channel_health("imessage", True)
            # NM alerts cycle 1 D2.4 (V6): True = the service call
            # returned without raising.
            return True
        except Exception as e:
            _LOGGER.error("iMessage send via BlueBubbles failed: %s", e)
            # Proof-of-send (Review B B2): a failed dispatch must not leave
            # the slot this call seeded in the echo buffer.
            self._forget_outbound_text(outbound_text, _echo_stamp)
            self._update_channel_health("imessage", False)
            return False
        finally:
            # Review B LOW-2: close windows again AFTER the send await — a
            # `diag` that opened a window during this send must not survive.
            if not menu_safe:
                self._diag_send_epoch += 1

    async def _send_tts(self, title: str, message: str) -> None:
        """Send TTS announcement to configured speakers."""
        speakers = self._config.get(CONF_NM_TTS_SPEAKERS, [])
        if not speakers:
            return
        if self._dry_run_active:
            await self._log_dry_run(channel="tts", target=",".join(speakers), title=title)
            return
        try:
            for speaker in speakers:
                await self.hass.services.async_call(
                    "tts", "speak",
                    {
                        "media_player_entity_id": speaker,
                        "message": f"{title}. {message}",
                    },
                    blocking=False,
                )
            self._update_channel_health("tts", True)
        except Exception as e:
            _LOGGER.error("TTS send failed: %s", e)
            self._update_channel_health("tts", False)

    # =========================================================================
    # Alert lights
    # =========================================================================

    async def _trigger_alert_lights(
        self, hazard_type: str, severity: Severity
    ) -> None:
        """Activate alert light pattern for a hazard type."""
        light_entities = self._config.get(CONF_NM_ALERT_LIGHTS, [])
        if not light_entities:
            return

        # NM Cycle B B0: dry-run short-circuits the pattern trigger itself
        # so `_run_light_pattern` is never scheduled. `_restore_alert_lights`
        # is deliberately NOT gated — it must always run to keep state honest.
        if self._dry_run_active:
            await self._log_dry_run(
                channel="lights", target=",".join(light_entities),
                hazard_type=hazard_type,
            )
            return

        pattern = LIGHT_PATTERNS.get(hazard_type, LIGHT_PATTERNS["warning"])

        # Save original states before first activation
        if not self._light_original_states:
            await self._store_alert_light_states(light_entities)

        # Cancel existing pattern
        if self._light_pattern_task and not self._light_pattern_task.done():
            self._light_pattern_task.cancel()

        # Start new pattern
        self._light_pattern_task = self.hass.async_create_task(
            self._run_light_pattern(light_entities, pattern)
        )
        self._update_channel_health("lights", True)

    async def _store_alert_light_states(self, entities: list[str]) -> None:
        """Save current light states for later restoration."""
        for entity_id in entities:
            state = self.hass.states.get(entity_id)
            if state:
                self._light_original_states[entity_id] = {
                    "state": state.state,
                    "brightness": state.attributes.get("brightness"),
                    "rgb_color": state.attributes.get("rgb_color"),
                    "color_temp_kelvin": state.attributes.get("color_temp_kelvin"),
                }

    async def _ura_light_call(
        self, service: str, data: dict[str, Any], blocking: bool = False,
    ) -> None:
        """Every NM light write (pattern + restore) — stamped as URA's.

        Room lighting Slice C (v5.103.28): the alert flash and the restore
        carry the URA write mark so the room D2 manual-change listener never
        opens a hold on them (plan R2-1 discriminator).
        """
        try:
            from ..ura_context import ura_ctx_kwargs  # noqa: PLC0415
            ctx_kw = ura_ctx_kwargs("light")
        except Exception:  # noqa: BLE001
            ctx_kw = {}
        await self.hass.services.async_call(
            "light", service, data, blocking=blocking, **ctx_kw,
        )

    async def _restore_alert_lights(self) -> None:
        """Restore lights to their pre-alert states."""
        for entity_id, orig in self._light_original_states.items():
            try:
                if orig["state"] == "off":
                    await self._ura_light_call(
                        "turn_off", {"entity_id": entity_id}, blocking=False
                    )
                else:
                    svc_data: dict[str, Any] = {"entity_id": entity_id}
                    if orig.get("brightness"):
                        svc_data["brightness"] = orig["brightness"]
                    if orig.get("rgb_color"):
                        svc_data["rgb_color"] = orig["rgb_color"]
                    elif orig.get("color_temp_kelvin"):
                        svc_data["color_temp_kelvin"] = orig["color_temp_kelvin"]
                    await self._ura_light_call(
                        "turn_on", svc_data, blocking=False
                    )
            except Exception as e:
                _LOGGER.warning("Failed to restore light %s: %s", entity_id, e)
        self._light_original_states.clear()

    async def _run_light_pattern(
        self, entities: list[str], pattern: dict[str, Any]
    ) -> None:
        """Run a light pattern until cancelled."""
        effect = pattern.get("effect", "flash")
        color = pattern.get("color")
        interval = pattern.get("interval_ms", 500) / 1000.0
        brightness = pattern.get("brightness", 255)

        try:
            if effect == "solid":
                svc_data: dict[str, Any] = {
                    "entity_id": entities,
                    "brightness": brightness,
                }
                if color:
                    svc_data["rgb_color"] = list(color)
                await self._ura_light_call(
                    "turn_on", svc_data, blocking=False
                )
                return

            cycle = 0
            while True:
                # NM Cycle C fix-up (2026-07-20, D7): re-check dry-run
                # each loop iteration so toggling ON mid-pattern stops
                # emission promptly (was pinned to the state at entry).
                if self._dry_run_active:
                    return
                if effect == "flash":
                    if cycle % 2 == 0:
                        svc_data = {"entity_id": entities, "brightness": 255}
                        if color:
                            svc_data["rgb_color"] = list(color)
                        await self._ura_light_call(
                            "turn_on", svc_data, blocking=False
                        )
                    else:
                        await self._ura_light_call(
                            "turn_off", {"entity_id": entities}, blocking=False
                        )
                elif effect == "pulse":
                    br = 255 if cycle % 2 == 0 else 50
                    svc_data = {"entity_id": entities, "brightness": br}
                    if color:
                        svc_data["rgb_color"] = list(color)
                    await self._ura_light_call(
                        "turn_on", svc_data, blocking=False
                    )
                elif effect == "sequential":
                    idx = cycle % len(entities)
                    # Turn all off, then turn one on
                    await self._ura_light_call(
                        "turn_off", {"entity_id": entities}, blocking=False
                    )
                    await self._ura_light_call(
                        "turn_on",
                        {"entity_id": entities[idx], "brightness": 255},
                        blocking=False,
                    )
                elif effect == "fade":
                    svc_data = {"entity_id": entities, "brightness": 255, "transition": interval}
                    if color:
                        svc_data["rgb_color"] = list(color)
                    await self._ura_light_call(
                        "turn_on", svc_data, blocking=False
                    )
                    return  # fade is a one-shot

                cycle += 1
                await asyncio.sleep(interval)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            _LOGGER.error("Light pattern error: %s", e)

    # =========================================================================
    # Ack / Cooldown / Re-fire engine
    # =========================================================================

    async def _enter_alerting(
        self,
        coordinator_id: str,
        severity_str: str,
        title: str,
        message: str,
        hazard_type: str | None,
        location: str | None,
        snapshot_url: str | None = None,
        snapshot_path: str | None = None,
    ) -> None:
        """Enter ALERTING state for a CRITICAL notification."""
        # NM alerts cycle 1 D3 (INV-REPEAT-LS-ONLY): only life safety takes
        # the repeat/ack slot. Any other CRITICAL is sent once (already done
        # by async_notify) and its rows are acked at once, the existing
        # delivered-only branch. Kill switch False = every CRITICAL repeats.
        if NM_REPEAT_LIFE_SAFETY_ONLY and not is_life_safety_hazard(
            self.hass, hazard_type,
        ):
            _LOGGER.info(
                "NM: %r (%s) is not life safety: sent once, no repeat/ack "
                "slot", title, hazard_type,
            )
            database = self.hass.data.get(DOMAIN, {}).get("database")
            if database:
                try:
                    await database.acknowledge_matching_notifications(
                        coordinator_id, hazard_type, location,
                    )
                except Exception:  # noqa: BLE001 - never fail a notify
                    _LOGGER.debug("NM page-once ack failed", exc_info=True)
            return
        # NM-MULTI-ALERT-TRACKING-1 (SIMPLIFY): an unacknowledged LIFE-SAFETY
        # alert keeps the single active slot against a NON-life-safety
        # newcomer (e.g. a perimeter CRITICAL). The newcomer was already
        # delivered on its channels by async_notify; it just does not take
        # over the repeat cadence or the ack target. Life-safety newcomers,
        # and any newcomer over a non-life-safety slot, preempt as before.
        # Fix-up A-MED-1 / D-MED-1 (gentle 2.4): every life-safety alarm is
        # anchored on its FIRST unacknowledged DB row, on every path (a
        # re-raise of an open alarm that does not hold the slot too).
        # Read before any slot write (the only await added here).
        _db_first_ts = None
        if NM_REPEAT_GENTLE_ENABLED and is_life_safety_hazard(self.hass, hazard_type):
            _db_first_ts = await self._ls_db_first_ts(
                None, coordinator_id, hazard_type, location,
            )
        if self._life_safety_slot_holds_against(hazard_type):
            _LOGGER.info(
                "NM: active life-safety alert %r retains slot; %r (%s) "
                "delivered without taking the repeat/ack slot",
                (self._active_alert_data or {}).get("hazard_type"),
                title, hazard_type,
            )
            # The newcomer is delivered-only: ack its rows so a restart can
            # never resurrect it as the active alert.
            database = self.hass.data.get(DOMAIN, {}).get("database")
            if database:
                await database.acknowledge_matching_notifications(
                    coordinator_id, hazard_type, location,
                )
            return
        # Halo S1b (M2): a newcomer that takes the slot from a different
        # active episode releases that episode's panel lease now — after the
        # swap, ack can no longer reach the old id. Same id = same lease
        # (renewed by this notify), so nothing is released.
        if (
            self._alert_state in (AlertState.ALERTING, AlertState.REPEATING)
            and self._active_alert_data
        ):
            _old = self._active_alert_data
            _old_id = self._panel_lease_id(
                _old.get("coordinator_id"), _old.get("hazard_type"),
                _old.get("location"),
            )
            if _old_id != self._panel_lease_id(
                coordinator_id, hazard_type, location,
            ):
                if (
                    NM_LS_MULTI_ENABLED
                    and is_life_safety_hazard(self.hass, _old.get("hazard_type"))
                    and is_life_safety_hazard(self.hass, hazard_type)
                ):
                    # NM multi-alarm §3 Preempt: the old LS alarm's rows are
                    # still unacked, so it stays an alarm: keep its lease
                    # (the next round renews it) and lower the cadence hint
                    # to include its interval (sync, no await).
                    if NM_REPEAT_GENTLE_ENABLED:
                        # Gentle T3: the old slot's ABSOLUTE due time joins
                        # the others' soonest due (its progress persists).
                        _okey = self._ls_key(
                            _old.get("coordinator_id"), _old.get("hazard_type"),
                            _old.get("location"),
                        )
                        _odue = self._ls_due_at(
                            _old.get("hazard_type"),
                            self._ls_t0(_okey, _old.get("created_at")),
                            self._ls_idx(_okey, _old.get("created_at")),
                        )
                        _nd = self._ls_others_next_due_at
                        if _odue is not None:
                            self._ls_others_next_due_at = (
                                _odue if _nd is None else min(_nd, _odue)
                            )
                    else:
                        _old_iv = self._repeat_interval_for(
                            _old.get("hazard_type"), _old.get("created_at"),
                        )
                        _hint = self._ls_others_min_interval_s
                        self._ls_others_min_interval_s = (
                            _old_iv if _hint is None else min(int(_hint), _old_iv)
                        )
                else:
                    self._panel_release_id(_old_id)
        # NM multi-alarm: a slot is being taken; pending loader retry and
        # trip-wire checks are moot (each re-arms on its own exit).
        self._ls_cancel_reload()
        self._ls_cancel_tripwire()
        # Cancel any existing cooldown/countdown from a previous alert
        if self._cooldown_unsub:
            self._cooldown_unsub()
            self._cooldown_unsub = None
        if self._countdown_task and not self._countdown_task.done():
            self._countdown_task.cancel()
            self._countdown_task = None
        self._cooldown_remaining = 0

        # NM-REPEAT-SCHEDULE-GENTLE-1 (2.4): a same-key CRITICAL while that
        # key holds the slot unacked is the same episode: keep its start.
        _created_at = dt_util.utcnow().isoformat()
        if (
            NM_REPEAT_GENTLE_ENABLED
            and self._alert_state in (AlertState.ALERTING, AlertState.REPEATING)
            and self._active_alert_data
            and self._slot_ls_key() == self._ls_key(
                coordinator_id, hazard_type, location,
            )
            and self._active_alert_data.get("created_at")
        ):
            _created_at = str(self._active_alert_data.get("created_at"))
        elif _db_first_ts:
            _created_at = str(_db_first_ts)
        self._alert_state = AlertState.ALERTING
        # NM Cycle B B2: assign episode id — one per _enter_alerting so
        # ack registry keys are stable across REPEATING and across restart.
        episode_id = f"{coordinator_id}:{hazard_type or ''}:{location or ''}:{dt_util.utcnow().timestamp():.0f}"
        self._active_episode_id = episode_id
        self._active_alert_data = {
            "coordinator_id": coordinator_id,
            "severity": severity_str,
            "title": title,
            "message": message,
            "hazard_type": hazard_type,
            "location": location,
            "episode_id": episode_id,
            # Notification Hygiene FIX 2: stamp the alert's creation time
            # so the repeat-decay ladder can compute unacked-age. Survives
            # restart via persistence (get/restore_persistence_state).
            "created_at": _created_at,
            # NM-REPAGE-IMG-1: retain the snapshot payload so 5-min re-pages
            # of an image-bearing CRITICAL carry the same photo as the
            # original dispatch (WhatsApp media + iMessage/BlueBubbles
            # attachment). Persisted via get/restore_persistence_state so
            # re-pages after HA restart still carry the image.
            "snapshot_url": snapshot_url,
            "snapshot_path": snapshot_path,
        }

        async_dispatcher_send(self.hass, SIGNAL_NM_ALERT_STATE_CHANGED)

        # NM-PERIMETER-REPEAT-STORM-1 option A: the first notification has
        # already gone out (async_notify sends before calling here). If this
        # hazard's home repeat budget is used, start no repeat chain.
        if self._repeat_home_budget_blocks(hazard_type):
            await self._cap_repeat_home(
                reason="repeat_skipped_home_budget", digest=False,
            )
            return
        # PERIMETER-ALERT-STORM-AWAY-1 D3: one visit = one alert. An
        # exterior_person CRITICAL keeps the slot (ack target, cooldown) but
        # never starts a repeat chain. Keyed strictly on the hazard string;
        # the life-safety slot hold above runs first and is unchanged.
        if self._exterior_person_no_repeat(hazard_type):
            await self._cap_repeat_home(
                reason=NM_REPEAT_SKIPPED_ONE_PER_VISIT, digest=False,
            )
            return
        # EC-ENPHASE-CONNECTIVITY-RESILIENCE-1 D2: an Envoy write-episode
        # CRITICAL pages once; the episode's close notice is the "resolved"
        # page. Same slot/ack handling as exterior_person above.
        if self._write_episode_no_repeat(hazard_type):
            await self._cap_repeat_home(
                reason=NM_REPEAT_SKIPPED_ONE_PER_EPISODE, digest=False,
            )
            return

        # Start repeat timer
        self._alert_state = AlertState.REPEATING
        self._schedule_repeat()

    @staticmethod
    def _exterior_person_no_repeat(hazard_type: str | None) -> bool:
        """D3: True iff this hazard is exterior_person and the visit gate is
        on (``PERIMETER_VISIT_GAP_S`` > 0; 0 = pre-cycle repeat behaviour)."""
        return (
            hazard_type == NM_HAZARD_EXTERIOR_PERSON
            and PERIMETER_VISIT_GAP_S > 0
        )

    @staticmethod
    def _write_episode_no_repeat(hazard_type: str | None) -> bool:
        """EC-ENPHASE-CONNECTIVITY-RESILIENCE-1 D2: True iff this is an Envoy
        write-episode page and the operator has not opted back into the
        repeat-until-ack engine (``WRITE_EPISODE_S1_REPEAT_UNTIL_ACK``)."""
        from . import energy_const as _ec  # noqa: PLC0415 — knob read live
        return (
            hazard_type == _ec.WRITE_EPISODE_HAZARD
            and not _ec.WRITE_EPISODE_S1_REPEAT_UNTIL_ACK
        )

    def _life_safety_slot_holds_against(self, new_hazard_type: str | None) -> bool:
        """True iff the active slot holds an unacked life-safety alert and the
        newcomer is NOT life-safety. Classification reuses
        ``is_life_safety_hazard`` (base set + operator extras)."""
        if self._alert_state not in (AlertState.ALERTING, AlertState.REPEATING):
            return False
        if not self._active_alert_data:
            return False
        if not is_life_safety_hazard(
            self.hass, self._active_alert_data.get("hazard_type")
        ):
            return False
        return not is_life_safety_hazard(self.hass, new_hazard_type)

    # =========================================================================
    # NM multi-alarm repeat (PLANNING_nm_multi_alarm_repeat.md)
    # =========================================================================

    @staticmethod
    def _ls_key(
        coordinator_id: Any, hazard_type: Any, location: Any,
    ) -> tuple[str, str, str]:
        """The one alarm-key normaliser (§3). Mirrors the DAO grouping
        ``coordinator_id, LOWER(COALESCE(hazard_type,'')),
        COALESCE(location,'')``. No raw tuple compares anywhere."""
        return (
            str(coordinator_id or ""),
            str(hazard_type or "").lower(),
            str(location or ""),
        )

    def _slot_ls_key(self) -> tuple[str, str, str]:
        d = self._active_alert_data or {}
        return self._ls_key(
            d.get("coordinator_id"), d.get("hazard_type"), d.get("location"),
        )

    async def _derive_ls_alarms(self, database: Any = None) -> list[dict] | None:
        """Every unacked life-safety alarm from DB truth (§3 Derive).

        ``None`` = unknown (no DB, DAO missing, DAO error, a non-list
        answer); never read as "no alarms". ``[]`` = a real empty result.
        Sorted newest ``last_ts`` first, tie on the larger row id."""
        if database is None:
            database = self.hass.data.get(DOMAIN, {}).get("database")
        getter = getattr(database, "get_unacked_critical_episodes", None)
        if getter is None:
            return None
        try:
            rows = await getter()
        except Exception:  # noqa: BLE001 - an error is "unknown", not empty
            _LOGGER.warning("NM multi-alarm: derive raised", exc_info=True)
            return None
        if not isinstance(rows, list):
            return None
        out: list[dict] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            if not is_life_safety_hazard(self.hass, row.get("hazard_type")):
                continue
            entry = dict(row)
            entry["key"] = self._ls_key(
                row.get("coordinator_id"), row.get("hazard_type"),
                row.get("location"),
            )
            out.append(entry)

        def _order(e: dict) -> tuple[str, int]:
            try:
                rid = int(e.get("id") or 0)
            except (TypeError, ValueError):
                rid = 0
            return (str(e.get("last_ts") or ""), rid)

        out.sort(key=_order, reverse=True)
        return out

    @staticmethod
    def _ls_raw_hazard(entry: dict) -> str:
        raw = entry.get("raw_hazard_type")
        return str(raw if raw is not None else entry.get("hazard_type") or "")

    @staticmethod
    def _ls_raw_location(entry: dict) -> str | None:
        if "raw_location" in entry:
            return entry.get("raw_location")
        return entry.get("location")

    @staticmethod
    def _ls_label(hazard: Any, location: Any) -> str:
        text = str(hazard or "").replace("_", " ").strip().title() or "Alarm"
        return f"{text}, {location}" if location else text

    @staticmethod
    def _ls_fmt_age(seconds: int) -> str:
        seconds = max(0, int(seconds))
        if seconds < 60:
            return f"{seconds}s"
        if seconds < 3600:
            return f"{seconds // 60}m"
        return f"{seconds // 3600}h {(seconds % 3600) // 60}m"

    def _ls_also_line(self, alarms: list[dict]) -> str:
        """``Also unacked: <Hazard>, <Location> (<age>); ...`` newest first,
        at most NM_LS_ALSO_LINE_MAX entries then ``and N more``. Text only:
        the cadence and the ack set are never capped."""
        if not alarms:
            return ""
        cap = max(0, int(NM_LS_ALSO_LINE_MAX))
        shown = alarms[:cap]
        items = [
            f"{self._ls_label(a['hazard'], a['location'])} "
            f"({self._ls_fmt_age(self._age_s(a.get('created')))})"
            for a in shown
        ]
        extra = len(alarms) - len(shown)
        if not items:
            return f"Also unacked: {extra} more"
        text = "Also unacked: " + "; ".join(items)
        if extra > 0:
            text += f" and {extra} more"
        return text

    def _ls_round_guard(self, ep0: str | None) -> bool:
        """Post-await round guard (§3): still enabled, not killed, still
        REPEATING the same episode. False = the new owner has its timer."""
        return (
            self.enabled
            and not self._messaging_suppressed
            and not self._ls_torn_down
            and self._alert_state == AlertState.REPEATING
            and self._active_episode_id == ep0
        )

    def _ls_slot_guard(self, ep0: str | None) -> bool:
        """Ack-side guard (§7 step 4, same rule as _cap_repeat_home)."""
        return (
            not self._ls_torn_down
            and self._active_episode_id == ep0
            and self._alert_state in (AlertState.ALERTING, AlertState.REPEATING)
        )

    def _ls_cancel_reload(self) -> None:
        if self._ls_reload_unsub:
            self._ls_reload_unsub()
            self._ls_reload_unsub = None

    def _ls_arm_reload(self) -> None:
        """One tracked retry of the loader after a derive returned None."""
        self._ls_cancel_reload()
        if (
            not NM_LS_MULTI_ENABLED or int(NM_LS_RELOAD_RETRY_S) <= 0
            or self._ls_torn_down
        ):
            return
        self._ls_reload_unsub = async_call_later(
            self.hass, int(NM_LS_RELOAD_RETRY_S), self._ls_reload_fire,
        )

    async def _ls_reload_fire(self, _now: Any = None) -> None:
        self._ls_reload_unsub = None
        if not NM_LS_MULTI_ENABLED or not self.enabled or self._messaging_suppressed:
            return
        if self._alert_state == AlertState.RE_EVALUATE:
            # Busy: re-evaluation is about to write the slot; try again.
            self._ls_arm_reload()
            return
        if self._alert_state in (AlertState.ALERTING, AlertState.REPEATING):
            return
        await self._ls_load_from_db(reason="retry")

    def _ls_clear_hint(self) -> None:
        self._ls_others_min_interval_s = None
        self._ls_others_next_due_at = None
        self._ls_others_snapshot = []

    def _ls_note_acked_present(self, snap: dict) -> None:
        """Record an acknowledged life-safety key (Q3) and start the poll
        that drops it once the source reports the hazard inactive."""
        if (
            not NM_REPEAT_GENTLE_ENABLED or NM_LS_POST_ACK_REPAGE
            or not is_life_safety_hazard(self.hass, snap.get("hazard_type"))
        ):
            return
        try:
            rank = int(Severity[str(snap.get("severity") or "CRITICAL").upper()])
        except KeyError:
            rank = int(Severity.CRITICAL)
        key = self._ls_key(
            snap.get("coordinator_id"), snap.get("hazard_type"), snap.get("location"),
        )
        # Unreadable counter (None) is stored too: _ls_acked_still_same is
        # then False on every check, so the record never silences a raise.
        count = self._ls_source_clear_count(key)
        self._ls_acked_present[key] = max(rank, self._ls_acked_present.get(key, 0))
        self._ls_acked_clear_count[key] = count
        self._ls_arm_acked_poll()

    def _ls_source_clear_count(self, key: tuple) -> Any:
        """Safety's verified-clear count for the key; None when the source
        has no such method or it fails (callers fail toward paging)."""
        cm = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
        coord = getattr(cm, "coordinators", {}).get(key[0]) if cm else None
        fn = getattr(coord, "hazard_clear_count", None)
        if fn is None:
            return None
        try:
            value = fn(key[1], key[2])
            return None if value is None else str(value)
        except Exception:  # noqa: BLE001
            return None

    def _ls_acked_still_same(self, key: tuple) -> bool:
        """The acknowledged hazard has not been verified clear since the
        ack (counter unchanged and readable)."""
        count = self._ls_source_clear_count(key)
        return count is not None and count == self._ls_acked_clear_count.get(key)

    def _ls_drop_acked(self, key: tuple) -> None:
        self._ls_acked_present.pop(key, None)
        self._ls_acked_clear_count.pop(key, None)

    def _ls_arm_acked_poll(self) -> None:
        if self._ls_acked_poll_unsub or self._ls_torn_down or not self._ls_acked_present:
            return
        self._ls_acked_poll_unsub = async_call_later(
            self.hass, max(1, int(NM_LS_ACKED_CLEAR_POLL_S)), self._ls_acked_poll_fire,
        )

    def _ls_cancel_acked_poll(self) -> None:
        if self._ls_acked_poll_unsub:
            self._ls_acked_poll_unsub()
            self._ls_acked_poll_unsub = None

    async def _ls_acked_poll_fire(self, _now: Any = None) -> None:
        """Prune only: drop records whose hazard Safety has verified clear
        (or whose counter is unreadable). Correctness does not depend on
        the poll: every re-raise checks the counter itself."""
        self._ls_acked_poll_unsub = None
        for key in list(self._ls_acked_present):
            if not self._ls_acked_still_same(key):
                self._ls_drop_acked(key)
        self._ls_arm_acked_poll()

    async def _ls_acked_present_blocks(
        self, coordinator_id: Any, severity: Any, title: str,
        hazard_type: Any, location: Any,
    ) -> bool:
        """True = stay quiet (acknowledged, still present, not escalated)."""
        if not self._ls_acked_present:
            return False
        key = self._ls_key(coordinator_id, hazard_type, location)
        acked = self._ls_acked_present.get(key)
        if acked is None:
            return False
        if not self._ls_acked_still_same(key):
            # D2R-HIGH-1: verified clear since the ack (counter moved) or
            # no readable counter: a new episode, page it.
            self._ls_drop_acked(key)
            return False
        # Counter unchanged: the same hazard, or a relapse inside Safety's
        # clear hold -> Q3 stays quiet.
        try:
            rank = int(severity)
        except (TypeError, ValueError):
            rank = int(Severity.CRITICAL)
        if rank > acked:
            self._ls_drop_acked(key)
            return False
        _LOGGER.info(
            "NM: %s/%s/%s acknowledged and still present; re-raise at %s "
            "stays quiet (operator Q3)", key[0], key[1], key[2], severity,
        )
        try:
            await self._emit_audit_row(
                coordinator_id=str(coordinator_id or ""),
                severity=severity if isinstance(severity, Severity) else Severity.CRITICAL,
                title=title, hazard_type=hazard_type, location=location,
                recipient_id=None, channel=None,
                route_reason="ls_acked_still_present",
                dnd_bypass_applied=False, bucket_outcome="ls_acked_still_present",
                matrix_branch="ls_acked_still_present", delivered=0,
                dry_run=1 if self._dry_run_active else 0, acknowledged=1,
                routing_hole=False,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("acked-present audit row failed", exc_info=True)
        return True

    def _ls_force_planning_round(self) -> None:
        """Fix-up D-MED-2: at load (boot, resume, reload, promotion) the
        other open alarms' due times are unknown until a round rebuilds them
        from the DB. Arm the first round now (1 s): it rebuilds every open
        alarm's progress and serves exactly what is due (a quiet round when
        nothing is), so no older alarm pages late."""
        if NM_LS_MULTI_ENABLED and self._ls_gentle_active():
            self._ls_others_next_due_at = self._ls_now()

    def _ls_cancel_panel_renew(self) -> None:
        if self._ls_panel_renew_unsub:
            self._ls_panel_renew_unsub()
            self._ls_panel_renew_unsub = None

    def _ls_arm_panel_renew(self) -> None:
        """Plan 2.7: a renew-only timer every ttl/2 while a life-safety slot
        repeats, so the panel keeps showing an alarm through the 6 h tail.
        Idempotent; self-terminating when no slot repeats."""
        if self._ls_panel_renew_unsub or self._ls_torn_down:
            return
        self._ls_panel_renew_unsub = async_call_later(
            self.hass, max(1.0, self._panel_ttl_s() / 2.0),
            self._ls_panel_renew_fire,
        )

    async def _ls_panel_renew_fire(self, _now: Any = None) -> None:
        self._ls_panel_renew_unsub = None
        if (
            not self.enabled or self._messaging_suppressed or self._ls_torn_down
            or self._alert_state not in (AlertState.ALERTING, AlertState.REPEATING)
            or not self._ls_gentle_active()
        ):
            return
        ep0 = self._active_episode_id
        data = dict(self._active_alert_data or {})
        derived = await self._derive_ls_alarms()
        # Fix-up B-MED-1: an ack / clear / kill / teardown during the read
        # must not re-assert the panel lease of an alarm that just ended.
        if (
            self._ls_torn_down
            or not self.enabled
            or self._messaging_suppressed
            or self._active_episode_id != ep0
            or self._alert_state not in (AlertState.ALERTING, AlertState.REPEATING)
        ):
            return
        slot_key = self._slot_ls_key()
        for e in derived or []:
            if e["key"] == slot_key:
                continue
            self._schedule_panel_delivery(
                e.get("coordinator_id") or "unknown", Severity.CRITICAL,
                e.get("title") or "", e.get("message") or "",
                self._ls_raw_hazard(e), self._ls_raw_location(e),
                log_row=False,
            )
        if not data:
            return
        self._schedule_panel_delivery(
            data.get("coordinator_id", "unknown"), Severity.CRITICAL,
            data.get("title", ""), data.get("message", ""),
            data.get("hazard_type"), data.get("location"),
            log_row=False,
        )
        if self._alert_state in (AlertState.ALERTING, AlertState.REPEATING):
            self._ls_arm_panel_renew()

    async def _ls_load_from_db(self, *, reason: str) -> bool | None:
        """Derive and load the newest unacked LS alarm into an idle/cooling
        slot. None = derive unknown (retry armed); False = nothing to load."""
        ep0 = self._active_episode_id
        st0 = self._alert_state
        derived = await self._derive_ls_alarms()
        if derived is None:
            self._ls_arm_reload()
            return None
        if not derived:
            return False
        return await self._load_ls_slot(
            derived[0], reason=reason, guard_episode=ep0, guard_state=st0,
        )

    async def _load_ls_slot(
        self,
        entry: dict,
        *,
        reason: str,
        guard_episode: str | None,
        guard_state: AlertState,
    ) -> bool:
        """§3 loader checklist: (1) the only await first (owner membership),
        (2) re-check the caller's guard, (3) synchronous slot writes."""
        hazard = self._ls_raw_hazard(entry)
        await self._restore_ls_owner_membership(hazard)
        if (
            self._active_episode_id != guard_episode
            or self._alert_state != guard_state
            or not self.enabled
            or self._messaging_suppressed
            or self._ls_torn_down
        ):
            _LOGGER.debug("NM multi-alarm: slot moved during load (%s)", reason)
            return False
        if self._cooldown_unsub:
            self._cooldown_unsub()
            self._cooldown_unsub = None
        if self._countdown_task and not self._countdown_task.done():
            self._countdown_task.cancel()
            self._countdown_task = None
        self._cooldown_remaining = 0
        self._ls_cancel_reload()
        self._ls_cancel_tripwire()
        coord = str(entry.get("coordinator_id") or "")
        location = self._ls_raw_location(entry)
        # Gentle 2.4: the alarm's age is from its FIRST unacked row.
        created_at = (
            entry.get("first_ts") if NM_REPEAT_GENTLE_ENABLED
            else entry.get("last_ts")
        ) or dt_util.utcnow().isoformat()
        episode_id = (
            f"{coord}:{hazard or ''}:{location or ''}:"
            f"{dt_util.utcnow().timestamp():.0f}"
        )
        self._alert_state = AlertState.REPEATING
        self._active_episode_id = episode_id
        self._active_alert_data = {
            "coordinator_id": coord,
            "severity": "CRITICAL",
            "title": entry.get("title") or "",
            "message": entry.get("message") or "",
            "hazard_type": hazard or None,
            "location": location,
            "episode_id": episode_id,
            "created_at": created_at,
            "repeat_count": 0,
        }
        # Its key came from a successful derive: slot liveness is armed.
        self._ls_slot_seen_episode = episode_id
        async_dispatcher_send(self.hass, SIGNAL_NM_ALERT_STATE_CHANGED)
        self._ls_force_planning_round()
        self._schedule_repeat()
        _LOGGER.info(
            "NM multi-alarm: loaded life-safety alarm %s/%s/%s into the slot "
            "(reason=%s)", coord, hazard, location, reason,
        )
        return True

    def _ls_prune_paged(self, derived: list[dict] | None, *drop: Any) -> None:
        """Pop paged-recipient sets of keys that left the alarm set."""
        for key in drop:
            self._ls_paged_this_boot.pop(key, None)
            # Gentle 2.3 sync point: ack / verified clear pop the progress.
            self._ls_progress.pop(key, None)
        if isinstance(derived, list):
            live = {e["key"] for e in derived}
            for key in list(self._ls_paged_this_boot):
                if key not in live:
                    self._ls_paged_this_boot.pop(key, None)
            for key in list(self._ls_progress):
                if key not in live:
                    self._ls_progress.pop(key, None)

    async def _ls_step5(
        self,
        ep0: str | None,
        *,
        reason: str,
        slot_key: tuple[str, str, str],
        acked_row_id: int | None = None,
    ) -> None:
        """§7 step 5: the slot's rows are acked; promote the newest
        remaining LS alarm, else cool down ([]), else (None, after one
        inline retry) cool down and arm the reload retry."""
        derived = await self._derive_ls_alarms()
        if not self._ls_slot_guard(ep0):
            return
        if derived is None:
            derived = await self._derive_ls_alarms()
            if not self._ls_slot_guard(ep0):
                return
        self._ls_prune_paged(derived, slot_key)
        self._clear_ls_owner_episode()
        if derived:
            self._last_acked_row_id = None
            self._last_ack_still_repeating = [
                self._ls_label(e["key"][1], self._ls_raw_location(e))
                for e in derived
            ]
            await self._load_ls_slot(
                derived[0], reason=reason, guard_episode=ep0,
                guard_state=self._alert_state,
            )
            return
        if acked_row_id is not None:
            self._last_acked_row_id = acked_row_id
        await self._start_cooldown()
        if derived is None:
            self._ls_arm_reload()

    async def _ls_slot_exit(
        self, ep0: str | None, *, reason: str, acked_row_id: int | None = None,
    ) -> None:
        """A slot whose own rows were acked by a clear or elsewhere: stop
        its timer, light pattern and lease exactly as an ack does, then the
        §7 step 5 branch. Guard FIRST (review B-HIGH-1): if the slot moved
        during the caller's awaits, the newcomer owns its timer and lease."""
        if not self._ls_slot_guard(ep0):
            return
        snap = dict(self._active_alert_data or {})
        slot_key = self._slot_ls_key()
        if self._repeat_unsub:
            self._repeat_unsub()
            self._repeat_unsub = None
        if self._light_pattern_task and not self._light_pattern_task.done():
            self._light_pattern_task.cancel()
            self._light_pattern_task = None
            await self._restore_alert_lights()
            if not self._ls_slot_guard(ep0):
                return
        self._panel_release_id(self._panel_lease_id(
            snap.get("coordinator_id"), snap.get("hazard_type"),
            snap.get("location"),
        ))
        _LOGGER.info(
            "NM multi-alarm: slot %s/%s/%s left the alarm set (%s)",
            *slot_key, reason,
        )
        await self._ls_step5(
            ep0, reason=reason, slot_key=slot_key, acked_row_id=acked_row_id,
        )

    def _ls_safety(self) -> Any:
        mgr = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
        coords = getattr(mgr, "coordinators", None) or {}
        try:
            return coords.get("safety")
        except Exception:  # noqa: BLE001
            return None

    def _ls_verdict(self, safety: Any, entry: dict) -> tuple[str, str]:
        """§7A consumer side of rule 1: Safety missing / disabled / not the
        alarm's coordinator = unknown. Then the Safety producer decides."""
        if entry.get("coordinator_id") != "safety":
            return ("unknown", "not_safety")
        fn = getattr(safety, "ls_clear_verdict_detail", None)
        if safety is None or fn is None or not getattr(safety, "enabled", False):
            return ("unknown", "safety_missing")
        try:
            verdict, why = fn(
                entry.get("hazard_type"), entry.get("location"),
                NM_LS_CLEAR_HOLD_S,
            )
        except Exception:  # noqa: BLE001 - a broken verdict never clears
            _LOGGER.debug("NM ls_clear_verdict raised", exc_info=True)
            return ("unknown", "error")
        if verdict not in ("active", "cleared", "unknown"):
            return ("unknown", "bad_verdict")
        return (verdict, str(why))

    async def _ls_clear_partition(
        self,
        ep0: str | None,
        slot_entry: dict,
        others: list[dict],
        database: Any,
    ) -> tuple[list[dict], list[dict], bool] | None:
        """§7A consumer: verdict for the slot and every derived key, cutoff
        captured in the same sync block. Cleared keys are acked up to the
        cutoff; an ack that does not return True keeps the key live.
        Returns (live_others, cleared, slot_cleared) or None (guard)."""
        safety = self._ls_safety()
        clear_cutoff = dt_util.utcnow().isoformat()
        candidates = [slot_entry] + list(others)
        verdicts = {}
        for e in candidates:
            verdicts[e["key"]] = self._ls_verdict(safety, e)
            self._ls_clear_verdict_counts[verdicts[e["key"]][0]] += 1
        persistent = self._ls_track_unknown(candidates, verdicts)
        cleared: list[dict] = []
        for e in candidates:
            if verdicts[e["key"]][0] != "cleared":
                continue
            ack = getattr(database, "acknowledge_matching_notifications", None)
            ok: Any = False
            if ack is not None:
                try:
                    ok = await ack(
                        e.get("coordinator_id"), self._ls_raw_hazard(e),
                        self._ls_raw_location(e), cutoff=clear_cutoff,
                    )
                except Exception:  # noqa: BLE001
                    ok = False
            if not self._ls_round_guard(ep0):
                return None
            if ok is not True:
                _LOGGER.warning(
                    "NM multi-alarm: clear ack failed for %s; alarm stays "
                    "live this round", e["key"],
                )
                continue
            await self._emit_audit_row(
                coordinator_id=e.get("coordinator_id") or "unknown",
                severity=Severity.CRITICAL,
                title=f"[CLEARED] {e.get('title') or ''}",
                hazard_type=self._ls_raw_hazard(e) or None,
                location=self._ls_raw_location(e),
                recipient_id=None,
                channel=None,
                route_reason=NM_ROUTE_REASON_LS_CLEARED,
                dnd_bypass_applied=False,
                bucket_outcome=NM_ROUTE_REASON_LS_CLEARED,
                matrix_branch=NM_ROUTE_REASON_LS_CLEARED,
                delivered=0,
                # Review D-L7: reached only after a real (True) ack.
                dry_run=0,
                acknowledged=1,
                routing_hole=False,
            )
            self._ls_cleared_total += 1
            self._ls_unknown_since.pop(e["key"], None)
            self._panel_release_id(self._panel_lease_id(
                e.get("coordinator_id"), self._ls_raw_hazard(e),
                self._ls_raw_location(e),
            ))
            cleared.append(e)
            if not self._ls_round_guard(ep0):
                return None
        if persistent:
            await self._ls_fire_anomaly(
                "nm.ls_clear_unknown_persistent", persistent,
                "Life-safety alarm cannot verify its clear",
                (
                    "This alarm stays open until someone acknowledges it, "
                    if NM_REPEAT_GENTLE_ENABLED else
                    "This alarm will repeat until someone acknowledges it, "
                )
                + "because URA cannot confirm it has cleared: "
                + "; ".join(
                    self._ls_unverified_text(safety, k) for k in sorted(persistent)
                ),
            )
            if not self._ls_round_guard(ep0):
                return None
        cleared_keys = {e["key"] for e in cleared}
        live = [e for e in others if e["key"] not in cleared_keys]
        return (live, cleared, slot_entry["key"] in cleared_keys)

    def _ls_unverified_text(self, safety: Any, key: tuple) -> str:
        """'Smoke, Kitchen (check: Kitchen Smoke Heiman)' - names the sensor
        that is offline, or says none is set up (review G-LOW)."""
        label = self._ls_label(key[1], key[2])
        names: list[str] = []
        try:
            fn = getattr(safety, "ls_unverified_sensors", None)
            if fn is not None:
                names = list(fn(key[1], key[2]) or [])
        except Exception:  # noqa: BLE001 - display only
            names = []
        if names:
            return f"{label} (offline: {', '.join(names)})"
        return f"{label} (no working sensor is set up for it)"

    def _ls_track_unknown(
        self, candidates: list[dict], verdicts: dict,
    ) -> frozenset:
        """Keys of a clearable class 'unknown' for a dead / unmapped /
        unstamped contributor for NM_LS_CLEAR_UNKNOWN_WARN_S. Latch-only
        classes return 'latch_class' / 'not_safety' and never count."""
        now = dt_util.utcnow()
        warn = int(NM_LS_CLEAR_UNKNOWN_WARN_S)
        seen = set()
        due = set()
        for e in candidates:
            key = e["key"]
            seen.add(key)
            verdict, why = verdicts[key]
            if verdict == "unknown" and why in (
                "no_contributors", "dead", "unstamped", "raiser_moved",
            ):
                since = self._ls_unknown_since.setdefault(key, now)
                if warn > 0 and (now - since).total_seconds() >= warn:
                    due.add(key)
            else:
                self._ls_unknown_since.pop(key, None)
        for key in list(self._ls_unknown_since):
            if key not in seen:
                self._ls_unknown_since.pop(key, None)
        return frozenset(due)

    def _ls_cancel_tripwire(self) -> None:
        if self._ls_tripwire_unsub:
            self._ls_tripwire_unsub()
            self._ls_tripwire_unsub = None

    def _ls_arm_tripwire(self) -> None:
        """§9: one-shot check NM_LS_ORPHAN_GRACE_S after COOLDOWN / IDLE /
        recovery / resume. Tracked; cancelled on slot entry, kill, teardown."""
        self._ls_cancel_tripwire()
        if (
            not NM_LS_MULTI_ENABLED or int(NM_LS_ORPHAN_GRACE_S) <= 0
            or self._ls_torn_down
        ):
            return
        self._ls_tripwire_unsub = async_call_later(
            self.hass, int(NM_LS_ORPHAN_GRACE_S), self._check_ls_unrepeated,
        )

    async def _check_ls_unrepeated(self, _now: Any = None) -> None:
        """§9 trip-wire: an unacked LS alarm older than the grace while NM
        is not repeating. Never concludes "no orphans" from an error."""
        self._ls_tripwire_unsub = None
        grace = int(NM_LS_ORPHAN_GRACE_S)
        if (
            not NM_LS_MULTI_ENABLED or grace <= 0 or not self.enabled
            or self._messaging_suppressed or self._ls_torn_down
        ):
            return
        if self._alert_state in (
            AlertState.ALERTING, AlertState.REPEATING, AlertState.RE_EVALUATE,
        ):
            self._ls_arm_tripwire()
            return
        derived = await self._derive_ls_alarms()
        if derived is None:
            self._ls_arm_tripwire()
            return
        orphans = [e for e in derived if self._age_s(e.get("last_ts")) >= grace]
        if not orphans:
            return
        keys = frozenset(e["key"] for e in orphans)
        await self._ls_fire_anomaly(
            "nm.ls_alarm_unrepeated", keys,
            "Life-safety alarm not repeating",
            "An unacknowledged life-safety alarm is not repeating: "
            + "; ".join(self._ls_label(k[1], k[2]) for k in sorted(keys)),
            extra={
                "ages_s": {
                    "|".join(e["key"]): self._age_s(e.get("last_ts"))
                    for e in orphans
                },
                "unrouted": sorted("|".join(k) for k in self._ls_unrouted_keys),
            },
        )
        self._ls_arm_tripwire()

    async def _ls_fire_anomaly(
        self,
        anomaly_type: str,
        keys: frozenset,
        title: str,
        message: str,
        extra: dict[str, Any] | None = None,
    ) -> None:
        """WARNING AnomalyEvent + ONE HIGH notify (never CRITICAL, so it can
        never enter _enter_alerting), deduped per key set per
        NM_LS_ORPHAN_RENOTIFY_S (shape of _maybe_fire_no_route_tripwire)."""
        now = dt_util.utcnow()
        stamp_key = frozenset({anomaly_type}) | frozenset(
            "|".join(k) for k in keys
        )
        last = self._ls_tripwire_last.get(stamp_key)
        if last is not None and (
            (now - last).total_seconds() < int(NM_LS_ORPHAN_RENOTIFY_S)
        ):
            return
        # Review A-LOW-1: drop stamps past the re-notify window.
        for _k, _t in list(self._ls_tripwire_last.items()):
            if (now - _t).total_seconds() >= int(NM_LS_ORPHAN_RENOTIFY_S):
                self._ls_tripwire_last.pop(_k, None)
        self._ls_tripwire_last[stamp_key] = now
        try:
            from .anomaly_event import (  # noqa: PLC0415
                AnomalyEvent,
                AnomalySeverity,
                AnomalyType,
                build_context_json,
            )
            database = self.hass.data.get(DOMAIN, {}).get("database")
            if database is not None:
                await database.save_anomaly_event(AnomalyEvent(
                    coordinator="notification",
                    type=anomaly_type,
                    severity=AnomalySeverity.WARNING,
                    anomaly_type=AnomalyType.POINT_IN_TIME,
                    detected_at=now.isoformat(),
                    payload=build_context_json(
                        source_signal=anomaly_type.upper().replace(".", "_"),
                        extra={
                            "keys": sorted("|".join(k) for k in keys),
                            **(extra or {}),
                        },
                    ),
                    observed_value=float(len(keys)),
                    sample_size=len(keys),
                ))
        except Exception:  # noqa: BLE001
            _LOGGER.debug("NM %s anomaly write failed", anomaly_type, exc_info=True)
        await self.async_notify(
            coordinator_id="notification", severity=Severity.HIGH,
            title=title, message=message,
            hazard_type=anomaly_type.replace(".", "_"),
        )

    async def _ls_round_prepare(
        self, data: dict,
    ) -> tuple[list[dict], list[dict]] | None:
        """Round derive + guard + slot liveness + stop-on-clear partition +
        owner recompute + cadence hint (§3, §7A). None = stop this round
        (guard failed, or the slot left the alarm set and step 5 ran).
        Any failure: WARNING and ([], []) = send the slot exactly as today,
        keeping the previous hint."""
        ep0 = self._active_episode_id
        database = self.hass.data.get(DOMAIN, {}).get("database")
        derived = await self._derive_ls_alarms(database)
        if not self._ls_round_guard(ep0):
            return None
        if derived is None:
            _LOGGER.warning(
                "NM multi-alarm: could not read unacked life-safety alarms; "
                "repeating the active alarm only this round"
            )
            self._ls_derive_fail_rounds += 1
            if self._ls_derive_fail_rounds >= int(NM_LS_DERIVE_FAIL_ROUNDS):
                await self._ls_fire_anomaly(
                    "nm.ls_derive_failing", frozenset(),
                    "Life-safety alarm list unreadable",
                    "URA cannot read its list of unacknowledged life-safety "
                    "alarms; only the current alarm is repeating. Other "
                    "alarms may not be listed.",
                    extra={"rounds": self._ls_derive_fail_rounds},
                )
                if not self._ls_round_guard(ep0):
                    return None
            return ([], [])
        self._ls_derive_fail_rounds = 0
        try:
            slot_key = self._slot_ls_key()
            by_key = {e["key"]: e for e in derived}
            if slot_key in by_key:
                self._ls_slot_seen_episode = ep0
            elif self._ls_slot_seen_episode == ep0 and not self._dry_run_active:
                # The slot's rows were acked elsewhere (an ack or a clear
                # that raced this slot).
                await self._ls_slot_exit(ep0, reason="slot_acked_elsewhere")
                return None
            others = [e for e in derived if e["key"] != slot_key]
            self._ls_prune_paged(derived)
            cleared: list[dict] = []
            if NM_LS_STOP_ON_CLEAR:
                slot_entry = dict(by_key.get(slot_key) or {})
                slot_entry.update({
                    "key": slot_key,
                    "coordinator_id": slot_key[0],
                    "hazard_type": slot_key[1],
                    "location": slot_key[2],
                    "raw_hazard_type": data.get("hazard_type"),
                    "raw_location": data.get("location"),
                    "title": data.get("title"),
                })
                parted = await self._ls_clear_partition(
                    ep0, slot_entry, others, database,
                )
                if parted is None:
                    return None
                others, cleared, slot_cleared = parted
                if slot_cleared:
                    await self._ls_send_all_clear_separate(cleared, others)
                    if not self._ls_round_guard(ep0):
                        return None
                    row_id = slot_entry.get("id")
                    await self._ls_slot_exit(
                        ep0, reason="slot_cleared",
                        acked_row_id=row_id if isinstance(row_id, int) else None,
                    )
                    return None
            for hz in sorted({self._ls_raw_hazard(e) for e in others}):
                await self._restore_ls_owner_membership(hz)
            if not self._ls_round_guard(ep0):
                return None
            if NM_REPEAT_GENTLE_ENABLED:
                # Gentle 2.3: rebuild missing / other-episode progress from
                # the per-key repeat audit rows, then the others' soonest
                # ABSOLUTE due time (T2).
                await self._ls_rebuild_progress(
                    [(slot_key, data.get("created_at"))]
                    + [(e["key"], e.get("first_ts")) for e in others]
                )
                if not self._ls_round_guard(ep0):
                    return None
                # (the others' next due time is set after the round, in
                # _ls_gentle_record_served / _ls_gentle_quiet_round)
                self._ls_others_snapshot = [
                    {"key": "|".join(e["key"]),
                     "age_s": self._age_s(e.get("first_ts"))}
                    for e in others
                ]
                return (others, cleared)
            self._ls_others_min_interval_s = min(
                (
                    self._repeat_interval_for(e.get("hazard_type"), e.get("last_ts"))
                    for e in others
                ),
                default=None,
            )
            self._ls_others_snapshot = [
                {"key": "|".join(e["key"]), "age_s": self._age_s(e.get("last_ts"))}
                for e in others
            ]
            return (others, cleared)
        except Exception:  # noqa: BLE001 - new code never stops the slot
            _LOGGER.warning(
                "NM multi-alarm: round preparation failed; repeating the "
                "active alarm only", exc_info=True,
            )
            if not self._ls_round_guard(ep0):
                return None
            return ([], [])

    def _ls_person_cfgs(self) -> dict[str, dict[str, Any]]:
        cfgs = {
            p.get(CONF_NM_PERSON_ENTITY, ""): p for p in self.persons()
            if p.get(CONF_NM_PERSON_ENTITY, "")
        }
        for oid, ocfg in self._ls_owner_fallback_cfgs.items():
            cfgs.setdefault(oid, ocfg)
        return cfgs

    def _ls_all_clear_by_person(
        self, cleared: list[dict],
    ) -> dict[str, tuple[list[str], set[str]]]:
        """Per recipient paged for a cleared key in its current episode:
        (all-clear lines, channels received in that key's last round).
        Pops each cleared key's paged set (an exit)."""
        out: dict[str, tuple[list[str], set[str]]] = {}
        try:
            at = dt_util.as_local(dt_util.utcnow()).strftime("%H:%M")
        except Exception:  # noqa: BLE001 - stub envs
            at = dt_util.utcnow().strftime("%H:%M")
        for e in cleared:
            paged = self._ls_paged_this_boot.pop(e["key"], {}) or {}
            line = (
                f"All clear: {self._ls_label(e['key'][1], self._ls_raw_location(e))} "
                f"(cleared {at}, no ack needed)"
            )
            for pid, chans in paged.items():
                lines, chs = out.setdefault(pid, ([], set()))
                lines.append(line)
                chs.update(chans)
        if not NM_LS_ALL_CLEAR_NOTIFY:
            return {}
        return out

    async def _ls_send_text(
        self, cfg: dict[str, Any], channels: set[str], title: str, message: str,
    ) -> list[str]:
        """All-clear transport: the per-channel senders directly (never
        async_notify, so it can never enter _enter_alerting); no TTS, no
        lights, no DND gate (the recipient was already woken)."""
        fired: list[str] = []
        for ch in ("pushover", "companion", "whatsapp", "imessage"):
            if ch not in channels:
                continue
            if ch == "pushover":
                key = cfg.get(CONF_NM_PERSON_PUSHOVER_KEY, "")
                if key:
                    fired.append(ch)
                    await self._send_pushover(
                        title, message, Severity.HIGH, key,
                        cfg.get(CONF_NM_PERSON_PUSHOVER_DEVICE, ""),
                    )
            elif ch == "companion":
                svc = cfg.get(CONF_NM_PERSON_COMPANION_SERVICE, "")
                if svc:
                    fired.append(ch)
                    await self._send_companion(
                        title, message, Severity.HIGH, svc, is_critical=False,
                    )
            elif ch == "whatsapp":
                phone = cfg.get(CONF_NM_PERSON_WHATSAPP_PHONE, "")
                if phone:
                    fired.append(ch)
                    # Life-safety all-clear: exempt from the line rate cap.
                    await self._send_whatsapp(
                        title, message, phone, life_safety=True,
                    )
            elif ch == "imessage":
                handle = cfg.get(CONF_NM_PERSON_IMESSAGE_HANDLE, "")
                if handle:
                    fired.append(ch)
                    await self._send_imessage(title, message, handle)
        return fired

    async def _ls_send_all_clear_separate(
        self, cleared: list[dict], live: list[dict],
    ) -> None:
        """The slot cleared, so no round message rides: one separate
        all-clear per paged recipient, naming what still repeats."""
        by_person = self._ls_all_clear_by_person(cleared)
        if not by_person:
            return
        still = ""
        if live:
            still = "\nStill repeating: " + "; ".join(
                self._ls_label(e["key"][1], self._ls_raw_location(e)) for e in live
            )
        cfgs = self._ls_person_cfgs()
        for pid, (lines, chans) in by_person.items():
            cfg = cfgs.get(pid)
            if not cfg:
                continue
            await self._ls_send_text(
                cfg, chans, "All clear", "\n".join(lines) + still,
            )

    async def _ls_round_send_combined(
        self,
        data: dict,
        others: list[dict],
        all_clear: dict[str, tuple[list[str], set[str]]],
        persons: list[dict],
        channel_gate: dict[str, bool],
        snap_url: str | None,
        snap_path: str | None,
        gentle_plan: dict | None = None,
    ) -> tuple[list[str], set[str]]:
        """§5: one combined message per recipient per channel per round.

        NM-REPEAT-SCHEDULE-GENTLE-1 (``gentle_plan`` given, 2.5 / 2.11): a
        recipient is sent a message only if an alarm routed to them is due;
        the headline is their first due routed alarm and every other routed
        alarm (due, not due, summary-only) is a line; channels are
        ``_repeat_channels`` (push, escalation once per alarm).
        chan(P, A) = gate(A) ∩ route(P, A) (DND moot for LS, kept for
        symmetry). Headline = the slot if routed to P, else P's newest
        routed alarm; the body lists P's other routed alarms. With no
        others and no all-clear this sends exactly what the slot-only loop
        sends (same calls, same order)."""
        slot = {
            "key": self._slot_ls_key(), "is_slot": True,
            "coordinator_id": data.get("coordinator_id", "unknown"),
            "hazard": data.get("hazard_type"), "location": data.get("location"),
            "title": data.get("title", ""), "message": data.get("message", ""),
            "created": data.get("created_at"),
        }
        alarms = [slot] + [
            {
                "key": e["key"], "is_slot": False,
                "coordinator_id": e.get("coordinator_id") or "unknown",
                "hazard": self._ls_raw_hazard(e),
                "location": self._ls_raw_location(e),
                "title": e.get("title") or "", "message": e.get("message") or "",
                "created": (
                    e.get("first_ts") if NM_REPEAT_GENTLE_ENABLED
                    else e.get("last_ts")
                ),
            }
            for e in others
        ]
        gates = {slot["key"]: channel_gate}
        try:
            for a in alarms[1:]:
                gates[a["key"]] = self._gate_channels_for_notify(
                    persons, Severity.CRITICAL, a["hazard"], a["coordinator_id"],
                )
        except Exception:  # noqa: BLE001 - never lose the slot's own send
            _LOGGER.warning(
                "NM multi-alarm: routing other alarms failed; slot only",
                exc_info=True,
            )
            alarms = [slot]
        fired: list[str] = []
        repeated: set[str] = set()
        round_paged: dict[tuple[str, str, str], dict[str, set[str]]] = {}
        routed_keys: set[tuple[str, str, str]] = set()
        quiet = self._is_quiet_hours()
        cfgs = self._ls_person_cfgs()
        handled_clear: set[str] = set()
        for person_cfg in persons:
            person_id = person_cfg.get(CONF_NM_PERSON_ENTITY, "")
            routed: list[tuple[dict, set[str]]] = []
            for a in alarms:
                if quiet and not self._recipient_bypasses_dnd(
                    person_id, a["hazard"], Severity.CRITICAL,
                ):
                    continue
                allowed = self._route_for_recipient(
                    person_id, a["hazard"], Severity.CRITICAL,
                )
                chans = {
                    ch for ch in ("pushover", "companion", "whatsapp", "imessage")
                    if gates[a["key"]].get(ch, False) and ch in allowed
                }
                if chans:
                    routed.append((a, chans))
            clear_lines = all_clear.get(person_id)
            _p_escalate = False
            if gentle_plan is not None:
                _due_routed = [
                    (a, c) for a, c in routed
                    if (gentle_plan.get(a["key"]) or {}).get("due")
                    and not self._ls_summary_for_person(
                        a["hazard"], (gentle_plan.get(a["key"]) or {}).get("idx", -1),
                        person_id,
                    )
                ]
                _p_escalate = any(
                    (gentle_plan.get(a["key"]) or {}).get("escalate")
                    for a, _c in _due_routed
                )
                if _due_routed:
                    # Headline = first due routed alarm; the rest are lines.
                    routed = _due_routed + [
                        (a, c) for a, c in routed if (a, c) not in _due_routed
                    ]
                else:
                    routed = []
            if not routed:
                if clear_lines and person_id not in handled_clear:
                    handled_clear.add(person_id)
                    await self._ls_send_text(
                        person_cfg, clear_lines[1], "All clear",
                        "\n".join(clear_lines[0]),
                    )
                continue
            head = routed[0][0]
            rest = [a for a, _ in routed[1:]]
            title = head["title"]
            message = head["message"]
            also = self._ls_also_line(rest)
            if also:
                message = f"{message}\n{also}"
            if clear_lines and person_id not in handled_clear:
                handled_clear.add(person_id)
                # Review G-HIGH: the live alarm reads first; the all-clear
                # line goes last so a lock-screen preview never opens with
                # "All clear" while another alarm is still active.
                message = message + "\n" + "\n".join(clear_lines[0])
            s_url = snap_url if head["is_slot"] else None
            s_path = snap_path if head["is_slot"] else None
            union: set[str] = set()
            for _a, chans in routed:
                union |= chans
            if gentle_plan is not None:
                union = self._repeat_channels(person_cfg, union, _p_escalate)
            sent: set[str] = set()
            if "pushover" in union:
                key = person_cfg.get(CONF_NM_PERSON_PUSHOVER_KEY, "")
                device = person_cfg.get(CONF_NM_PERSON_PUSHOVER_DEVICE, "")
                if key:
                    fired.append("pushover")
                    sent.add("pushover")
                    if await self._send_pushover(
                        title, message, Severity.CRITICAL, key, device,
                        snapshot_url=s_url, snapshot_path=s_path,
                    ):
                        repeated.add(person_id)
            if "companion" in union:
                svc = person_cfg.get(CONF_NM_PERSON_COMPANION_SERVICE, "")
                if svc:
                    fired.append("companion")
                    sent.add("companion")
                    if await self._send_companion(
                        title, message, Severity.CRITICAL, svc,
                        is_critical=True,
                        snapshot_url=s_url, snapshot_path=s_path,
                    ):
                        repeated.add(person_id)
            if "whatsapp" in union:
                phone = person_cfg.get(CONF_NM_PERSON_WHATSAPP_PHONE, "")
                if phone:
                    fired.append("whatsapp")
                    sent.add("whatsapp")
                    if await self._send_whatsapp(
                        title, message, phone,
                        snapshot_url=s_url, snapshot_path=s_path,
                        life_safety=True,
                    ):
                        repeated.add(person_id)
            if "imessage" in union:
                handle = person_cfg.get(CONF_NM_PERSON_IMESSAGE_HANDLE, "")
                if handle:
                    fired.append("imessage")
                    sent.add("imessage")
                    if await self._send_imessage(
                        title, message, handle,
                        snapshot_url=s_url, snapshot_path=s_path,
                    ):
                        repeated.add(person_id)
            for a, chans in routed:
                got = chans & sent
                if got:
                    routed_keys.add(a["key"])
                    if gentle_plan is not None and not (
                        gentle_plan.get(a["key"]) or {}
                    ).get("due"):
                        # Listed, not paged: not this key's page.
                        continue
                    round_paged.setdefault(a["key"], {})[person_id] = set(got)
        # Owner fallback members (INV-LS-OWNER): every alarm listed.
        for _oid in sorted(self._ls_owner_fallback_ids - repeated):
            _ocfg = self._ls_owner_fallback_cfgs.get(_oid) or {}
            _osvc = _ocfg.get(CONF_NM_PERSON_COMPANION_SERVICE, "")
            if not _osvc:
                continue
            if gentle_plan is not None and not any(
                (gentle_plan.get(a["key"]) or {}).get("due")
                and self._ls_owner_covers(a["hazard"], cfgs)
                for a in alarms
            ):
                # D-LOW-1: the owner pages only when an alarm it covers
                # (one no configured person is routed for) is due.
                continue
            o_msg = data.get("message", "")
            also = self._ls_also_line(alarms[1:])
            if also:
                o_msg = f"{o_msg}\n{also}"
            o_clear = all_clear.get(_oid)
            if o_clear and _oid not in handled_clear:
                handled_clear.add(_oid)
                o_msg = o_msg + "\n" + "\n".join(o_clear[0])
            if await self._send_companion(
                data.get("title", ""), o_msg, Severity.CRITICAL, _osvc,
                is_critical=True,
                snapshot_url=snap_url, snapshot_path=snap_path,
            ):
                fired.append("companion")
                for a in alarms:
                    routed_keys.add(a["key"])
                    if gentle_plan is not None and not (
                        gentle_plan.get(a["key"]) or {}
                    ).get("due"):
                        continue
                    round_paged.setdefault(a["key"], {}).setdefault(
                        _oid, set(),
                    ).add("companion")
        # Paged recipients no round message reached still get the all-clear.
        for pid, (lines, chans) in all_clear.items():
            if pid in handled_clear:
                continue
            cfg = cfgs.get(pid)
            if cfg:
                await self._ls_send_text(cfg, chans, "All clear", "\n".join(lines))
        # Gentle 2.11 (always on: a bug fix, allowed by the D7 golden): the
        # all-clear reaches P on every channel P was paged on this episode,
        # so accumulate, never overwrite with the last (push-only) round.
        for key, recips in round_paged.items():
            acc = self._ls_paged_this_boot.setdefault(key, {})
            for pid, chans in recips.items():
                acc.setdefault(pid, set()).update(chans)
        self._ls_round_paged_last = round_paged
        self._ls_unrouted_keys = {
            a["key"] for a in alarms[1:]
            if a["key"] not in routed_keys
            # Gentle 2.6: a not-due or summary-only alarm is not unrouted.
            and (
                gentle_plan is None
                or (gentle_plan.get(a["key"]) or {}).get("due")
            )
        }
        return fired, repeated

    def _schedule_repeat(self) -> None:
        """Schedule the next repeat notification.

        NM Cycle B B1: cadence selected by hazard subtype. Smoke/CO/flood
        follow the operator's repeat schedule (D7: standard ladder by default,
        fast_start, or urgent 30 s); other life-safety hazards repeat at 30 s;
        everything else uses the decay ladder. See ``_repeat_interval_for_active_alert``.
        """
        if self._repeat_unsub:
            self._repeat_unsub()
        if self._ls_gentle_active():
            # NM-REPEAT-SCHEDULE-GENTLE-1 T4: the soonest ABSOLUTE due time,
            # converted to a delay only here, at arm time (sends that took
            # 20 s never drift the schedule).
            try:
                self._ls_next_due_at = self._ls_gentle_next_due()
                interval = max(
                    1.0,
                    (self._ls_next_due_at - self._ls_now()).total_seconds(),
                )
            except Exception:  # noqa: BLE001 - a timer must always be armed
                _LOGGER.warning(
                    "NM gentle repeat: due time failed; using the pre-cycle "
                    "cadence for this arm", exc_info=True,
                )
                self._ls_next_due_at = None
                interval = self._effective_repeat_interval_s()
            self._ls_arm_panel_renew()
        else:
            self._ls_next_due_at = None
            interval = self._effective_repeat_interval_s()
        self._repeat_unsub = async_call_later(
            self.hass, interval, self._repeat_alert
        )

    def _effective_repeat_interval_s(self) -> int:
        """Next repeat delay: the slot's own cadence, or the faster cadence
        of another unacked life-safety alarm (the §3 hint). The hint's only
        wrong direction is one round too fast."""
        interval = self._repeat_interval_for_active_alert()
        hint = self._ls_others_min_interval_s
        if NM_LS_MULTI_ENABLED and hint is not None:
            interval = min(int(interval), int(hint))
        return interval

    def _repeat_interval_for_active_alert(self) -> int:
        """Slot wrapper over ``_repeat_interval_for`` (same values as before:
        hazard and age read from the active alert)."""
        hazard = ""
        if self._active_alert_data:
            hazard = str(self._active_alert_data.get("hazard_type") or "").lower()
        return self._interval_at_age(hazard, self._unacked_critical_age_s)

    def _repeat_interval_for(self, hazard_type: Any, created_at: Any) -> int:
        """NM multi-alarm D1: the cadence of ANY alarm, from its own hazard
        and its own age (``created_at``)."""
        return self._interval_at_age(
            str(hazard_type or "").lower(), lambda: self._age_s(created_at),
        )

    def _interval_at_age(self, hazard: str, age_fn: Any) -> int:
        """Return the repeat cadence (seconds) for ``hazard`` whose unacked
        age is ``age_fn()`` (evaluated lazily, only where needed).

        Extracted so tests + review-C mutation can anchor on ONE site.

        Notification Hygiene FIX 2: non-life-safety CRITICALs use a
        decay ladder based on unacked age so a stuck alert (e.g.
        reserve_soc storm) doesn't page every 5 minutes for hours.
        Smoke/CO/flood (NM_SCHEDULED_LIFE_SAFETY_HAZARDS) follow this same
        ladder ("standard"); other life-safety hazards stay 30 s flat. Ladder
        is disabled (falls back to legacy 300s flat) when
        ``NM_REPEAT_PHASE1_WINDOW_S == 0``.

        NM-REPEAT-SCHEDULE-GENTLE-1: with NM_REPEAT_GENTLE_ENABLED life
        safety never reaches here (``_ls_due_at`` decides); this is the
        pre-cycle cadence the kill switch restores. The retired schedule
        select is no longer read (stored values ignored = "standard").
        """
        if is_life_safety_hazard(self.hass, hazard):
            if hazard not in NM_SCHEDULED_LIFE_SAFETY_HAZARDS:
                return NM_REPEAT_INTERVAL_LIFE_SAFETY
        # Kill switch: window=0 → legacy flat cadence.
        if int(NM_REPEAT_PHASE1_WINDOW_S) <= 0:
            return NM_REPEAT_INTERVAL_NON_LIFE_SAFETY
        age = age_fn()
        if age < int(NM_REPEAT_PHASE1_WINDOW_S):
            return int(NM_REPEAT_PHASE1_S)
        if age < int(NM_REPEAT_DAILY_AFTER_S):
            return int(NM_REPEAT_PHASE2_S)
        return 86400

    def _repeat_home_cap_reached(self) -> bool:
        """NM-PERIMETER-REPEAT-STORM-1: stop repeating a non-life-safety
        CRITICAL past the first hour while the house is home.

        False (keep repeating) when: the cap knob is 0; the hazard is
        life-safety (base set + extras, incl. smoke/CO/flood on the
        "standard" ladder); the page is younger than the cap; the house
        state is away/vacation; or the house state is unknown (fails
        toward paging). House state read via ``_panel_house_state``.
        """
        cap = int(NM_REPEAT_HOME_CAP_S)
        if cap <= 0 or not self._active_alert_data:
            return False
        _hz = self._active_alert_data.get("hazard_type")
        if is_life_safety_hazard(self.hass, _hz):
            return False
        if self._unacked_critical_age_s() < cap:
            return False
        return self._house_known_home() is True

    def _house_known_home(self) -> bool | None:
        """True = known home state, False = away/vacation, None = unknown."""
        state = self._panel_house_state()
        if state in NM_REPEAT_CAP_AWAY_STATES:
            return False
        try:
            from .house_state import HouseState
            known = {str(s.value) for s in HouseState}
        except Exception:  # noqa: BLE001 — unknown => keep paging
            return None
        return True if state in known else None

    @callback
    def _on_house_state_for_repeat_budget(self, payload: Any) -> None:
        """A real transition INTO away/vacation ends the home session: reset
        every budget. Accepts the dict presence dispatches
        (presence.py:9916-9925) and the HouseStateChange dataclass (pattern:
        routine_forecaster.py:398-403). A payload without a distinct old
        state is not a transition and is ignored. The clear time is recorded
        so a later RestoreEntity push cannot resurrect a cleared budget."""
        if isinstance(payload, dict):
            old = payload.get("old_state") or payload.get("previous_state")
            new = payload.get("new_state")
        else:
            old = getattr(payload, "previous_state", None) or getattr(
                payload, "old_state", None
            )
            new = getattr(payload, "new_state", None)
        old_s = str(old or "").lower()
        new_s = str(new or "").lower()
        if not old_s or old_s == new_s or new_s not in NM_REPEAT_CAP_AWAY_STATES:
            return
        self._repeat_home_budget_cleared_at = dt_util.utcnow().isoformat()
        if self._repeat_home_budget:
            self._repeat_home_budget.clear()
            async_dispatcher_send(self.hass, SIGNAL_NM_ENTITIES_UPDATE)

    def _repeat_home_budget_blocks(self, hazard_type: str | None) -> bool:
        """True when a NEW page of ``hazard_type`` must start no repeat chain:
        cap + budget knobs on, not life-safety, house known home, and this
        hazard's budget was used with a page of it within
        NM_REPEAT_HOME_BUDGET_RESET_S. Refreshes last_page_at when blocking.
        Away/vacation clears all budgets; unknown keeps paging."""
        reset_s = int(NM_REPEAT_HOME_BUDGET_RESET_S)
        if int(NM_REPEAT_HOME_CAP_S) <= 0 or reset_s <= 0:
            return False
        if is_life_safety_hazard(self.hass, hazard_type):
            return False
        home = self._house_known_home()
        if home is False:
            # Away at page time: full ladder, but do NOT clear — the boot
            # default (house_state.py:153 initial AWAY) would wipe the budget
            # on every restart. Only a real transition clears (listener).
            return False
        if home is None:
            return False
        key = str(hazard_type or "")
        entry = self._repeat_home_budget.get(key)
        if not entry:
            return False
        now = dt_util.utcnow()
        try:
            last = datetime.fromisoformat(str(entry.get("last_page_at")))
            if last.tzinfo is None:
                last = last.replace(tzinfo=timezone.utc)
            quiet = (now - last).total_seconds()
        except (TypeError, ValueError):
            quiet = float(reset_s)
        if quiet >= reset_s:
            self._repeat_home_budget.pop(key, None)
            return False
        entry["last_page_at"] = now.isoformat()
        return True

    async def _cap_repeat_home(
        self, reason: str = "repeat_capped_home", digest: bool = True,
    ) -> None:
        """Stop the repeat chain cleanly, ending in the SAME state an ack
        reaches: the slot's rows are marked acknowledged (as
        ``async_acknowledge`` does, so restart recovery via
        ``get_active_critical`` cannot resurrect it) and ``_start_cooldown``
        runs (COOLDOWN with the hazard's minutes, ``set_cooldown`` stamped on
        the row). Also writes the ``repeat_capped_home`` outcome row (which is
        what distinguishes a cap from a human ack) and one digest line per
        recipient. No ack registry entry, no ack TTS, no bulk sweep."""
        data = dict(self._active_alert_data or {})
        # HIGH-2: the slot identity this cap acts on. A newcomer (e.g. smoke)
        # can take the slot during the awaits below; it must not be cooled.
        episode = data.get("episode_id")
        state = self._panel_house_state()
        if reason == "repeat_capped_home":
            # Option A: mark this hazard's home repeat budget used.
            _page_at = str(data.get("created_at") or dt_util.utcnow().isoformat())
            self._repeat_home_budget[str(data.get("hazard_type") or "")] = {
                "used_at": dt_util.utcnow().isoformat(),
                "last_page_at": _page_at,
            }
        _LOGGER.info(
            "NM: repeat " + reason + " (house=%s, age=%ss, repeats=%s): %s",
            state, self._unacked_critical_age_s(),
            data.get("repeat_count", 0), data.get("title"),
        )
        if self._repeat_unsub:
            self._repeat_unsub()
            self._repeat_unsub = None
        if self._light_pattern_task and not self._light_pattern_task.done():
            self._light_pattern_task.cancel()
            self._light_pattern_task = None
            await self._restore_alert_lights()
        self._panel_release_id(self._panel_lease_id(
            data.get("coordinator_id"), data.get("hazard_type"),
            data.get("location"),
        ))
        await self._emit_audit_row(
            coordinator_id=data.get("coordinator_id", "unknown"),
            severity=Severity.CRITICAL,
            title=data.get("title", ""),
            hazard_type=data.get("hazard_type"),
            location=data.get("location"),
            recipient_id=None,
            channel=None,
            route_reason=reason,
            dnd_bypass_applied=False,
            bucket_outcome=reason,
            matrix_branch=f"repeat_{int(data.get('repeat_count') or 0)}",
            delivered=0,
            dry_run=1 if self._dry_run_active else 0,
            acknowledged=1,
            routing_hole=False,
        )
        database = self.hass.data.get(DOMAIN, {}).get("database")
        if database is not None:
            for person_cfg in (
                self.persons() if digest else []
            ):
                person_id = person_cfg.get(CONF_NM_PERSON_ENTITY, "")
                if not person_id:
                    continue
                try:
                    await database.log_notification(
                        data.get("coordinator_id", "unknown"), "MEDIUM",
                        f"Repeats stopped: {data.get('title', '')}",
                        (
                            "Unacknowledged CRITICAL page repeated for the first "
                            f"hour; repeats stopped because the house is {state}."
                        ),
                        data.get("hazard_type"), data.get("location"), person_id,
                        NM_DIGEST_FALLBACK_CHANNEL, 0,
                    )
                except Exception:  # noqa: BLE001
                    _LOGGER.debug("NM cap digest row failed", exc_info=True)
            # Same DB step as async_acknowledge (this episode's rows only).
            acked_id = await database.acknowledge_notification(
                coordinator_id=data.get("coordinator_id"),
                hazard_type=data.get("hazard_type"),
            )
            await database.acknowledge_matching_notifications(
                data.get("coordinator_id"),
                data.get("hazard_type"),
                data.get("location"),
            )
        else:
            acked_id = None
        # HIGH-2 / LOW-1: only cool the slot if it still holds THIS episode
        # and nothing (a concurrent ack) has already moved it on.
        if (
            not self._active_alert_data
            or self._active_alert_data.get("episode_id") != episode
            or self._alert_state not in (AlertState.ALERTING, AlertState.REPEATING)
        ):
            _LOGGER.debug("NM cap: slot changed during cap; leaving it alone")
            return
        self._last_acked_row_id = acked_id if isinstance(acked_id, int) else None
        await self._start_cooldown()

    def _unacked_critical_age_s(self) -> int:
        """Return the age (seconds) of the active CRITICAL alert (slot
        wrapper over ``_age_s``). 0 when no alert is active."""
        if not self._active_alert_data:
            return 0
        return self._age_s(self._active_alert_data.get("created_at"))

    def _age_s(self, created: Any) -> int:
        """Age (seconds) of an alarm created at ``created`` (ISO string).

        Returns 0 when created_at is missing / unparseable (fail-safe: use
        the tightest cadence).
        """
        if not created:
            return 0
        try:
            # LOW-A5 hardening: prefer dt_util.parse_datetime (returns
            # None on invalid input rather than raising); fall back to
            # datetime.fromisoformat when a stub environment (tests)
            # lacks parse_datetime. Coerce tz-naive → UTC so subtract
            # never raises against dt_util.utcnow (aware).
            _parse = getattr(dt_util, "parse_datetime", None)
            if _parse is not None:
                ts = _parse(str(created))
                if ts is None:
                    return 0
            else:
                ts = datetime.fromisoformat(str(created))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=getattr(dt_util, "UTC", timezone.utc))
            age = (dt_util.utcnow() - ts).total_seconds()
            return max(0, int(age))
        except (TypeError, ValueError):
            return 0

    # =========================================================================
    # NM-REPEAT-SCHEDULE-GENTLE-1 (PLANNING_nm_repeat_schedule_gentle.md)
    # =========================================================================

    @staticmethod
    def _ls_now() -> datetime:
        """utcnow, always tz-aware (gentle due-time arithmetic compares it
        with parsed aware row timestamps; a naive clock must never raise)."""
        now = dt_util.utcnow()
        if now.tzinfo is None:
            now = now.replace(tzinfo=getattr(dt_util, "UTC", timezone.utc))
        return now

    @staticmethod
    def _ls_parse_ts(value: Any) -> datetime | None:
        """ISO string -> aware datetime, None when missing / unparseable."""
        if not value:
            return None
        try:
            _parse = getattr(dt_util, "parse_datetime", None)
            ts = _parse(str(value)) if _parse is not None else (
                datetime.fromisoformat(str(value))
            )
        except (TypeError, ValueError):
            return None
        if ts is None:
            return None
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=getattr(dt_util, "UTC", timezone.utc))
        return ts

    @staticmethod
    def _ls_offsets_for(hazard: Any) -> tuple[int, ...]:
        """Plan 2.1: intruder-class offsets, else the smoke schedule (which
        operator extras follow)."""
        if str(hazard or "").lower() in NM_SUMMARY_TAIL_HAZARDS:
            return tuple(int(x) for x in NM_INTRUDER_REPEAT_OFFSETS_S)
        return tuple(int(x) for x in NM_LS_REPEAT_OFFSETS_S)

    @staticmethod
    def _ls_due_at_idx(t0: datetime, offsets: tuple[int, ...], idx: int) -> datetime:
        """Plan 2.2: due time of the page AFTER served index ``idx`` (-1 =
        nothing served). Offsets from t0, then tail pages counted from the
        LAST offset (never from a round time, so no drift)."""
        nxt = int(idx) + 1
        if nxt < len(offsets):
            return t0 + timedelta(seconds=offsets[nxt])
        m = nxt - len(offsets) + 1
        return t0 + timedelta(
            seconds=offsets[-1] + m * int(NM_LS_REPEAT_TAIL_S),
        )

    def _ls_owner_covers(self, hazard: Any, cfgs: dict[str, Any]) -> bool:
        """Owner fallback covers an alarm no configured person is routed for."""
        for pid in cfgs:
            if pid in self._ls_owner_fallback_ids:
                continue
            try:
                if self._route_for_recipient(pid, hazard, Severity.CRITICAL):
                    return False
            except Exception:  # noqa: BLE001
                continue
        return True

    def _summary_deliverable(self, person_cfg: dict[str, Any]) -> bool:
        """Fix-up D-MED-3: the person's summary can actually be delivered
        (mirrors _deliver_digest: a selected / fallback channel that is
        enabled AND has this person's target)."""
        targets = {
            "pushover": CONF_NM_PERSON_PUSHOVER_KEY,
            "companion": CONF_NM_PERSON_COMPANION_SERVICE,
            "whatsapp": CONF_NM_PERSON_WHATSAPP_PHONE,
            "imessage": CONF_NM_PERSON_IMESSAGE_HANDLE,
        }
        selected = person_cfg.get(CONF_NM_PERSON_DIGEST_CHANNELS) or list(targets)
        for ch in selected:
            conf = targets.get(ch)
            if conf and person_cfg.get(conf) and self._channel_enabled(ch):
                return True
        return False

    def _ls_person_has_summary(self, person_id: Any) -> bool:
        """A summary timer is armed for the person AND it can be delivered."""
        if person_id not in self._summary_timer_ids:
            return False
        for p in self.persons():
            if p.get(CONF_NM_PERSON_ENTITY, "") == person_id:
                try:
                    return self._summary_deliverable(p)
                except Exception:  # noqa: BLE001 - unknown = page
                    return False
        return False

    def _ls_has_summary_recipient(self, hazard: Any) -> bool:
        """Plan 2.8 + fix-up D-LOW-3: EVERY person routed for this hazard has
        a deliverable summary (then the alarm is summary-only). Anyone
        routed without one keeps the 6 h push; nobody routed = page."""
        routed = []
        for p in self.persons():
            pid = p.get(CONF_NM_PERSON_ENTITY, "")
            try:
                if self._route_for_recipient(pid, hazard, Severity.CRITICAL):
                    routed.append(pid)
            except Exception:  # noqa: BLE001 - unknown routing = page
                return False
        return bool(routed) and all(self._ls_person_has_summary(pid) for pid in routed)

    def _ls_summary_for_person(self, hazard: Any, idx: int, person_id: Any) -> bool:
        """Per-person summary-only (D-LOW-3): past the intruder's last offset
        and this person has a deliverable summary -> no tail push for them."""
        return (
            NM_INTRUDER_SUMMARY_ONLY
            and str(hazard or "").lower() in NM_SUMMARY_TAIL_HAZARDS
            and int(idx) >= len(self._ls_offsets_for(hazard)) - 1
            and self._ls_person_has_summary(person_id)
        )

    def _ls_summary_only(self, hazard: Any, idx: int) -> bool:
        """Intruder-class alarm past its last offset with a summary
        recipient: no more pushes, the summary carries its line. Off by
        default (operator G2): the 6 h push continues alongside the line."""
        if not NM_INTRUDER_SUMMARY_ONLY:
            return False
        if str(hazard or "").lower() not in NM_SUMMARY_TAIL_HAZARDS:
            return False
        if int(idx) < len(self._ls_offsets_for(hazard)) - 1:
            return False
        return self._ls_has_summary_recipient(hazard)

    def _ls_due_at(self, hazard: Any, t0: datetime, idx: int) -> datetime | None:
        """Plan 2.2: absolute time of the next page, None = summary-only."""
        if self._ls_summary_only(hazard, idx):
            return None
        return self._ls_due_at_idx(t0, self._ls_offsets_for(hazard), idx)

    def _ls_serve_to(
        self, hazard: Any, t0: datetime, idx: int, now: datetime,
    ) -> int:
        """Plan 2.2: serving a due alarm moves to the HIGHEST index whose due
        time is <= now + slack, so missed offsets collapse into one page and
        a timer a few seconds early serves its offset once."""
        offsets = self._ls_offsets_for(hazard)
        limit = now + timedelta(seconds=int(NM_REPEAT_DUE_SLACK_S))
        new = int(idx) + 1
        while self._ls_due_at_idx(t0, offsets, new) <= limit:
            new += 1
        return new

    def _ls_progress_entry(self, key: tuple, first_ts: Any) -> dict | None:
        """Cache entry for ``key`` when it belongs to the same episode
        (same first_ts), else None (rebuild from DB)."""
        entry = self._ls_progress.get(key)
        if entry is not None and entry.get("first_ts") == str(first_ts or ""):
            return entry
        return None

    def _ls_t0(self, key: tuple, first_ts: Any) -> datetime:
        """The alarm's start (its first unacked row). Missing / unparseable
        first_ts: treated as just started, pinned in the cache so the next
        page is +first offset, never "no page" (plan section 7)."""
        ts = self._ls_parse_ts(first_ts)
        if ts is not None:
            return ts
        entry = self._ls_progress.setdefault(
            key, {"first_ts": str(first_ts or ""), "idx": -1,
                  "last_served_at": None},
        )
        if entry.get("first_ts") != str(first_ts or ""):
            entry.update({"first_ts": str(first_ts or ""), "idx": -1,
                          "last_served_at": None, "t0": None})
        if not entry.get("t0"):
            entry["t0"] = self._ls_now().isoformat()
        return self._ls_parse_ts(entry["t0"]) or self._ls_now()

    def _ls_idx(self, key: tuple, first_ts: Any) -> int:
        entry = self._ls_progress_entry(key, first_ts)
        return int(entry["idx"]) if entry is not None else -1

    async def _ls_rebuild_progress(self, alarms: list[tuple]) -> None:
        """Plan 2.3: (key, first_ts) pairs whose cache entry is missing or
        from another episode are rebuilt from the per-key repeat audit
        rows. DB error: WARNING + nm.ls_progress_unreadable, index -1 (an
        offset already past pages once, collapsed: fail toward paging)."""
        missing = [
            (k, f) for k, f in alarms if self._ls_progress_entry(k, f) is None
        ]
        if not missing:
            return
        database = self.hass.data.get(DOMAIN, {}).get("database")
        getter = getattr(database, "get_ls_repeat_progress", None)
        rows: Any = None
        if getter is not None:
            try:
                _starts = [self._ls_parse_ts(f) for _, f in missing]
                rows = await getter(
                    None if any(x is None for x in _starts)
                    else min(_starts).isoformat()
                )
            except Exception:  # noqa: BLE001 - unknown, never "nothing served"
                rows = None
        if not isinstance(rows, dict):
            _LOGGER.warning(
                "NM gentle repeat: could not read repeat progress; treating "
                "%d alarm(s) as not yet repeated", len(missing),
            )
            await self._ls_fire_anomaly(
                "nm.ls_progress_unreadable", frozenset(k for k, _ in missing),
                "Life-safety repeat progress unreadable",
                "URA could not read which repeats were already sent; an "
                "alarm may be repeated once more than scheduled.",
            )
            rows = {}
        for key, first_ts in missing:
            idx = -1
            row = rows.get(key)
            if row is not None:
                row_ts = self._ls_parse_ts(row.get("timestamp"))
                start = self._ls_parse_ts(first_ts)
                if row_ts is not None and (start is None or row_ts >= start):
                    idx = int(row.get("idx", -1))
            if self._ls_progress_entry(key, first_ts) is None:
                self._ls_progress[key] = {
                    "first_ts": str(first_ts or ""), "idx": idx,
                    "last_served_at": None,
                }

    def _ls_min_due(self, others: list[dict]) -> datetime | None:
        """Soonest due time over derived (non-slot) alarms; None when every
        one is summary-only or there are none."""
        dues = []
        for e in others:
            hz = self._ls_raw_hazard(e)
            d = self._ls_due_at(
                hz, self._ls_t0(e["key"], e.get("first_ts")),
                self._ls_idx(e["key"], e.get("first_ts")),
            )
            if d is not None:
                dues.append(d)
        return min(dues) if dues else None

    def _ls_gentle_slot_due(self) -> datetime | None:
        """The slot's own next due time from its start + cached progress."""
        data = self._active_alert_data or {}
        key = self._slot_ls_key()
        first = data.get("created_at")
        t0 = self._ls_t0(key, first)
        return self._ls_due_at(
            data.get("hazard_type"), t0, self._ls_idx(key, first),
        )

    def _ls_gentle_next_due(self) -> datetime:
        """Plan 2.5: soonest due time over the slot and the other alarms
        (absolute). Every alarm summary-only: a silent round one tail away."""
        cands = [
            d for d in (self._ls_gentle_slot_due(), self._ls_others_next_due_at)
            if d is not None
        ]
        if not cands:
            return self._ls_now() + timedelta(seconds=int(NM_LS_REPEAT_TAIL_S))
        return min(cands)

    def _ls_gentle_active(self) -> bool:
        """Gentle schedule governs the slot: switch on and the slot is a
        life-safety alarm."""
        return bool(
            NM_REPEAT_GENTLE_ENABLED
            and self._active_alert_data
            and is_life_safety_hazard(
                self.hass, self._active_alert_data.get("hazard_type"),
            )
        )

    def _ls_gentle_phase(self) -> str:
        """Plan T6: ``ls_offset_<i>`` / ``ls_tail_<n>`` / ``summary_only``
        for the slot's NEXT page."""
        data = self._active_alert_data or {}
        hazard = data.get("hazard_type")
        idx = self._ls_idx(self._slot_ls_key(), data.get("created_at"))
        if self._ls_summary_only(hazard, idx):
            return "summary_only"
        nxt = idx + 1
        n_off = len(self._ls_offsets_for(hazard))
        if nxt < n_off:
            return f"ls_offset_{nxt}"
        return f"ls_tail_{nxt - n_off + 1}"

    @staticmethod
    def _repeat_channels(
        cfg: dict[str, Any], routed: set[str], escalate: bool,
    ) -> set[str]:
        """Plan 2.11: repeat channels for one recipient. routed ∩ push; if
        empty routed ∩ fallback (Pushover); if still empty every routed
        channel (never zero for a routed recipient). Escalating round:
        plus routed ∩ (WhatsApp, iMessage)."""
        out = {c for c in NM_REPEAT_CHANNELS if c in routed}
        if not out:
            out = {c for c in NM_REPEAT_FALLBACK_CHANNELS if c in routed}
        if not out:
            out = set(routed)
        if escalate:
            out |= {c for c in NM_REPEAT_ESCALATION_CHANNELS if c in routed}
        return out

    def _ls_speak_on_repeat(self, escalated: bool) -> bool:
        """Operator Q1: speech never repeats under "first_only"."""
        mode = NM_REPEAT_SPEECH_ON
        if mode == "every_page":
            return True
        if mode == "escalation":
            return bool(escalated)
        return False

    async def _ls_gentle_round_plan(
        self, data: dict, others: list[dict],
    ) -> dict[tuple[str, str, str], dict[str, Any]]:
        """Plan 2.2: per alarm (slot + others) due / served index /
        escalation for this round. Progress rebuilt from DB first."""
        self._ls_round_paged_last = None
        slot_key = self._slot_ls_key()
        items = [(slot_key, data.get("hazard_type"), data.get("created_at"))] + [
            (e["key"], self._ls_raw_hazard(e), e.get("first_ts")) for e in others
        ]
        await self._ls_rebuild_progress([(k, f) for k, _h, f in items])
        now = self._ls_now()
        slack = timedelta(seconds=int(NM_REPEAT_DUE_SLACK_S))
        plan: dict[tuple[str, str, str], dict[str, Any]] = {}
        for key, hz, first in items:
            t0 = self._ls_t0(key, first)
            idx = self._ls_idx(key, first)
            due_at = self._ls_due_at(hz, t0, idx)
            due = due_at is not None and now >= due_at - slack
            served = self._ls_serve_to(hz, t0, idx, now) if due else idx
            last_off = len(self._ls_offsets_for(hz)) - 1
            plan[key] = {
                "due": due,
                "summary_only": due_at is None,
                "first_ts": str(first or ""),
                "idx": idx,
                "served": served,
                "escalate": bool(
                    due and NM_REPEAT_ESCALATION_CHANNELS
                    and idx < last_off <= served
                ),
            }
        self._ls_summary_track(plan)
        return plan

    def _ls_summary_track(self, plan: dict) -> None:
        now = self._ls_now()
        for key, p in plan.items():
            if p.get("summary_only"):
                self._ls_summary_only_since.setdefault(key, now)
            else:
                self._ls_summary_only_since.pop(key, None)
                self._ls_summary_rendered_at.pop(key, None)
        for key in list(self._ls_summary_only_since):
            if key not in plan:
                self._ls_summary_only_since.pop(key, None)
                self._ls_summary_rendered_at.pop(key, None)

    async def _ls_check_summary_line_tripwire(self) -> None:
        """Plan 2.8 trip-wire: a summary-only alarm whose line no summary
        rendered for NM_SUMMARY_LINE_TRIPWIRE_S."""
        limit = int(NM_SUMMARY_LINE_TRIPWIRE_S)
        if limit <= 0:
            return
        now = self._ls_now()
        missing = set()
        for key, since in self._ls_summary_only_since.items():
            ref = max(since, self._ls_summary_rendered_at.get(key, since))
            if (now - ref).total_seconds() >= limit:
                missing.add(key)
        if missing:
            await self._ls_fire_anomaly(
                "nm.ls_summary_line_missing", frozenset(missing),
                "Unacknowledged alarm missing from summaries",
                "No summary has listed these unacknowledged alarms: "
                + "; ".join(self._ls_label(k[1], k[2]) for k in sorted(missing)),
            )

    async def _ls_gentle_quiet_round(
        self,
        ep0: str | None,
        data: dict,
        others: list[dict],
        all_clear: dict[str, tuple[list[str], set[str]]],
        plan: dict,
    ) -> None:
        """Plan 2.6: no alarm due. No page and no speech; all-clears of keys
        cleared this round still go out; a round with a summary-only alarm
        writes ONE pre-acked ``repeat_summary_only`` row."""
        if all_clear:
            cfgs = self._ls_person_cfgs()
            for pid, (lines, chans) in all_clear.items():
                cfg = cfgs.get(pid)
                if cfg:
                    await self._ls_send_text(
                        cfg, chans, "All clear", "\n".join(lines),
                    )
            if not self._ls_round_guard(ep0):
                return
        self._ls_unrouted_keys = set()
        if any(p.get("summary_only") for p in plan.values()):
            await self._emit_audit_row(
                coordinator_id=data.get("coordinator_id", "unknown"),
                severity=Severity.CRITICAL,
                title=data.get("title", ""),
                hazard_type=data.get("hazard_type"),
                location=data.get("location"),
                recipient_id=None,
                channel=None,
                route_reason="repeat_summary_only",
                dnd_bypass_applied=False,
                bucket_outcome="repeat_summary_only",
                matrix_branch="repeat_summary_only",
                delivered=0,
                dry_run=1 if self._dry_run_active else 0,
                acknowledged=1,
                routing_hole=False,
            )
            await self._ls_check_summary_line_tripwire()
            if not self._ls_round_guard(ep0):
                return
        self._ls_others_next_due_at = self._ls_min_due(others)
        self._schedule_repeat()

    async def _ls_gentle_record_served(
        self,
        data: dict,
        others: list[dict],
        plan: dict,
        fired: list[str],
    ) -> None:
        """Plan 2.3 / S8: one pre-acked ``repeat`` row per served key
        (``matrix_branch=ls_idx_<i>``, the key's own coordinator / hazard /
        location, ``channel`` = channels sent for that key), then the
        progress cache. Every DUE key is served (an unrouted one too: the
        unrouted trip-wire reports it; never a 1 s re-fire loop)."""
        now = self._ls_now()
        paged = self._ls_round_paged_last
        slot_key = self._slot_ls_key()
        info = {slot_key: (
            data.get("coordinator_id") or "", data.get("hazard_type"),
            data.get("location"), data.get("title", ""),
        )}
        for e in others:
            info[e["key"]] = (
                e.get("coordinator_id") or "", self._ls_raw_hazard(e) or None,
                self._ls_raw_location(e), e.get("title") or "",
            )
        for key, p in plan.items():
            if not p.get("due"):
                continue
            if paged is None:
                chans = {c for c in fired if c != "tts"}
            else:
                chans = set()
                for v in (paged.get(key) or {}).values():
                    chans |= set(v)
            entry = self._ls_progress.setdefault(key, {})
            entry.update({
                "first_ts": p["first_ts"], "idx": int(p["served"]),
                "last_served_at": now.isoformat(),
            })
            coord, hz, loc, title = info.get(key, (key[0], key[1], key[2], ""))
            if self._ls_summary_only(hz, int(p["served"])):
                # Summary-only from now: the trip-wire clock starts here,
                # not at the next (silent) round one tail later.
                self._ls_summary_only_since.setdefault(key, now)
            await self._emit_audit_row(
                coordinator_id=coord,
                severity=Severity.CRITICAL,
                title=title,
                hazard_type=hz,
                location=loc,
                recipient_id=None,
                channel=",".join(sorted(chans)) or None,
                route_reason="repeat",
                dnd_bypass_applied=False,
                bucket_outcome="repeat",
                matrix_branch=f"ls_idx_{int(p['served'])}",
                delivered=1 if chans else 0,
                dry_run=1 if self._dry_run_active else 0,
                acknowledged=1,
                routing_hole=False,
            )
        self._ls_others_next_due_at = self._ls_min_due(others)

    def reschedule_repeat_for_config_change(self) -> bool:
        """D7 (Review B-MED-2): re-arm the pending repeat after a schedule save.

        Called from the CM in-place options handler. Re-reads config, and if
        an alert is REPEATING, cancels the pending repeat and schedules the
        next one with the interval the new schedule gives. Returns True when
        a repeat was re-armed.
        """
        self._refresh_config()
        if self._alert_state == AlertState.REPEATING and self._active_alert_data:
            self._schedule_repeat()
            return True
        return False

    def _repeat_phase(self) -> str:
        """Return the current repeat-phase label for diagnostics.

        - "idle"       : no active CRITICAL
        - "life_safety": 30s cadence (intruder / extras; gentle switch off)
        - "ls_offset_<i>" / "ls_tail_<n>" / "summary_only": gentle switch on,
          the slot's next page (offset index / tail page) or summary-only
        - "phase1"     : first PHASE1_WINDOW_S of unacked age
        - "phase2"     : until DAILY_AFTER_S
        - "daily"      : one repeat per day
        - "legacy"     : ladder disabled via kill switch
        """
        if not self._active_alert_data:
            return "idle"
        hazard = str(self._active_alert_data.get("hazard_type") or "").lower()
        if is_life_safety_hazard(self.hass, hazard):
            if NM_REPEAT_GENTLE_ENABLED:
                return self._ls_gentle_phase()
            # Smoke/CO/flood -> ladder labels; other life-safety -> 30 s label.
            if hazard not in NM_SCHEDULED_LIFE_SAFETY_HAZARDS:
                return "life_safety"
        if int(NM_REPEAT_PHASE1_WINDOW_S) <= 0:
            return "legacy"
        age = self._unacked_critical_age_s()
        if age < int(NM_REPEAT_PHASE1_WINDOW_S):
            return "phase1"
        if age < int(NM_REPEAT_DAILY_AFTER_S):
            return "phase2"
        return "daily"

    async def _repeat_alert(self, _now: Any = None) -> None:
        """Repeat the active CRITICAL alert."""
        if not self.enabled or self._messaging_suppressed:
            return
        if self._alert_state != AlertState.REPEATING or not self._active_alert_data:
            return

        # v3.15.3: Re-read config so severity changes take effect on repeats
        self._refresh_config()

        data = self._active_alert_data
        # PERIMETER-ALERT-STORM-AWAY-1 D3: a REPEATING exterior_person slot
        # (restored from a pre-ship chain) is capped before any send.
        if self._exterior_person_no_repeat(data.get("hazard_type")):
            await self._cap_repeat_home(
                reason=NM_REPEAT_SKIPPED_ONE_PER_VISIT, digest=False,
            )
            return
        if self._write_episode_no_repeat(data.get("hazard_type")):
            await self._cap_repeat_home(
                reason=NM_REPEAT_SKIPPED_ONE_PER_EPISODE, digest=False,
            )
            return
        # NM-PERIMETER-REPEAT-STORM-1: home cap — decided BEFORE any send so
        # a restored (post-restart) page follows the same rule.
        if self._repeat_home_cap_reached():
            await self._cap_repeat_home()
            return
        # NM multi-alarm (§3 Round): derive every other unacked life-safety
        # alarm from the DB, guard after the await, stop-on-clear partition.
        _ls_multi = NM_LS_MULTI_ENABLED and is_life_safety_hazard(
            self.hass, data.get("hazard_type"),
        )
        _ls_others: list[dict] = []
        _ls_all_clear: dict[str, tuple[list[str], set[str]]] = {}
        if _ls_multi:
            _prep = await self._ls_round_prepare(data)
            if _prep is None:
                return
            _ls_others, _ls_cleared = _prep
            if _ls_cleared:
                _ls_all_clear = self._ls_all_clear_by_person(_ls_cleared)
            data = self._active_alert_data
        # NM-REPEAT-SCHEDULE-GENTLE-1 (2.2-2.6): which alarms are due this
        # round. Nothing due = a quiet round (no send, no speech).
        _gentle = self._ls_gentle_active()
        _g_plan: dict[tuple[str, str, str], dict[str, Any]] = {}
        if _gentle:
            _ep0 = self._active_episode_id
            _g_plan_or_none = await self._ls_gentle_round_plan(data, _ls_others)
            if _g_plan_or_none is None or not self._ls_round_guard(_ep0):
                return
            _g_plan = _g_plan_or_none
            if not any(v["due"] for v in _g_plan.values()):
                await self._ls_gentle_quiet_round(
                    _ep0, data, _ls_others, _ls_all_clear, _g_plan,
                )
                return
        _LOGGER.info("Repeating CRITICAL alert: %s", data.get("title"))
        _repeat_n = int(data.get("repeat_count") or 0) + 1
        data["repeat_count"] = _repeat_n
        _repeat_fired: list[str] = []

        # NM multi-alarm §6: every other LS alarm's lease is renewed first,
        # then the slot's, so the slot stays the most recent retarget.
        for _other in _ls_others:
            self._schedule_panel_delivery(
                _other.get("coordinator_id") or "unknown", Severity.CRITICAL,
                _other.get("title") or "", _other.get("message") or "",
                self._ls_raw_hazard(_other), self._ls_raw_location(_other),
                log_row=False,
            )
        # Halo S1b (H1): repeats bypass async_notify, so this is the renewal
        # (and retarget) site for an unacked episode's panel lease. No DB row
        # per repeat (the original notify already logged one).
        self._schedule_panel_delivery(
            data.get("coordinator_id", "unknown"), Severity.CRITICAL,
            data.get("title", ""), data.get("message", ""),
            data.get("hazard_type"), data.get("location"),
            log_row=False,
        )

        # NM-REPAGE-IMG-1: reuse the original snapshot on every re-page so
        # image-bearing CRITICALs (perimeter/security) keep carrying the
        # photo. Graceful fallback: if the local file no longer exists at
        # re-page time, drop `snapshot_path` (keeping any `snapshot_url`)
        # and log at DEBUG — never crash or block the re-page.
        _snap_url = data.get("snapshot_url")
        _snap_path = data.get("snapshot_path")
        if _snap_path:
            # LOW-1 fix-up: off-load the stat() to the executor —
            # os.path.exists on the event loop is sync-I/O-on-loop.
            try:
                _snap_exists = await self.hass.async_add_executor_job(
                    os.path.exists, _snap_path,
                )
            except (OSError, TypeError):
                _snap_exists = False
            if not _snap_exists:
                _LOGGER.debug(
                    "NM re-page: snapshot file missing at %s — falling "
                    "back to text-only (url=%s)",
                    _snap_path, bool(_snap_url),
                )
                _snap_path = None

        # Re-send to all qualifying channels
        # NM Cycle C fix-up (2026-07-20, D1/D2 CRITICAL): rebuild the
        # per-person fan-out to mirror `async_notify`. Prior code
        # referenced `_router_allowed` (never defined here) → NameError
        # on first repeat tick with companion/whatsapp/imessage
        # configured, killing the repeat chain (life-safety regression).
        # Pushover branch had no router gate at all — matrix / override
        # / mute / DND all bypassed on repeats.
        #
        # LIFE-SAFETY EXCEPTION (documented ruling): for hazards in
        # NM_LIFE_SAFETY_HAZARDS mutes+DND are SKIPPED so smoke/CO/etc.
        # continue paging (parallels DND safety floor). Non-life-safety
        # repeats HONOR per-recipient mutes/DND so a MED-during-episode
        # mute halts repeats for that channel.
        persons = self.persons()
        _hz = data.get("hazard_type")
        _coord_id = data.get("coordinator_id", "unknown")
        # NM Cycle C-2 D2: union helper — extras bypass repeat mute/DND.
        life_safety_hazard = is_life_safety_hazard(self.hass, _hz)
        # Ensure materialized matrix is fresh for the legacy-fallback path.
        self._migrate_legacy_severity_to_matrix()
        _channel_gate = self._gate_channels_for_notify(
            persons, Severity.CRITICAL, _hz, _coord_id,
        )
        # NM alerts cycle 1 review D-HIGH-1: ids that actually received a
        # per-person repeat this round (the owner loop below covers the rest).
        _repeated_ids: set[str] = set()
        # NM multi-alarm §5: a life-safety slot sends through the combined
        # per-recipient composer (identical calls when nothing else is
        # unacked); everything else keeps the slot-only loop below.
        if _ls_multi:
            try:
                _c_fired, _repeated_ids = await self._ls_round_send_combined(
                    data, _ls_others, _ls_all_clear, persons, _channel_gate,
                    _snap_url, _snap_path, gentle_plan=_g_plan or None,
                )
                _repeat_fired.extend(_c_fired)
                # Review D-L5: another unacked alarm that reached nobody this
                # round (per-person routing) is signalled while repeating.
                if self._ls_unrouted_keys:
                    _unr = frozenset(self._ls_unrouted_keys)
                    await self._ls_fire_anomaly(
                        "nm.ls_alarm_unrouted", _unr,
                        "Life-safety alarm reaches nobody",
                        "No one is set up to receive these unacknowledged "
                        "alarms: " + "; ".join(
                            self._ls_label(k[1], k[2]) for k in sorted(_unr)
                        ),
                    )
            except Exception:  # noqa: BLE001 - the reschedule below must run
                _LOGGER.warning(
                    "NM multi-alarm: combined send failed this round",
                    exc_info=True,
                )
        for person_cfg in ([] if _ls_multi else persons):
            person_id = person_cfg.get(CONF_NM_PERSON_ENTITY, "")
            if _gentle and self._ls_summary_for_person(
                _hz, (_g_plan.get(self._slot_ls_key()) or {}).get("idx", -1),
                person_id,
            ):
                # D-LOW-3: this person reads it in their summary.
                continue
            # Per-recipient DND veto — life-safety hazards bypass via
            # `_recipient_bypasses_dnd`'s safety floor. Non-life-safety
            # repeats respect the recipient's DND-bypass set.
            if self._is_quiet_hours() and not self._recipient_bypasses_dnd(
                person_id, _hz, Severity.CRITICAL,
            ):
                continue
            # Per-recipient router — same intersection semantics as
            # async_notify. `_route_for_recipient` handles the
            # mute-skip-on-life-safety exception internally.
            _router_allowed = self._route_for_recipient(
                person_id, _hz, Severity.CRITICAL,
            )
            if _gentle:
                # Gentle S3 (2.11): push only, escalation once.
                _routed = {
                    ch for ch in ("pushover", "companion", "whatsapp", "imessage")
                    if _channel_gate.get(ch, False) and ch in _router_allowed
                }
                _router_allowed = self._repeat_channels(
                    person_cfg, _routed,
                    any(v["escalate"] for v in _g_plan.values()),
                )
            if _channel_gate.get("pushover", False) and "pushover" in _router_allowed:
                key = person_cfg.get(CONF_NM_PERSON_PUSHOVER_KEY, "")
                device = person_cfg.get(CONF_NM_PERSON_PUSHOVER_DEVICE, "")
                if key:
                    _repeat_fired.append("pushover")
                    if await self._send_pushover(
                        data["title"], data["message"], Severity.CRITICAL, key, device,
                        snapshot_url=_snap_url, snapshot_path=_snap_path,
                    ):
                        _repeated_ids.add(person_id)
            if _channel_gate.get("companion", False) and "companion" in _router_allowed:
                svc = person_cfg.get(CONF_NM_PERSON_COMPANION_SERVICE, "")
                if svc:
                    _repeat_fired.append("companion")
                    if await self._send_companion(
                        data["title"], data["message"], Severity.CRITICAL, svc,
                        is_critical=True,
                        snapshot_url=_snap_url, snapshot_path=_snap_path,
                    ):
                        _repeated_ids.add(person_id)
            if _channel_gate.get("whatsapp", False) and "whatsapp" in _router_allowed:
                phone = person_cfg.get(CONF_NM_PERSON_WHATSAPP_PHONE, "")
                if phone:
                    _repeat_fired.append("whatsapp")
                    if await self._send_whatsapp(
                        data["title"], data["message"], phone,
                        snapshot_url=_snap_url, snapshot_path=_snap_path,
                        life_safety=life_safety_hazard,
                    ):
                        _repeated_ids.add(person_id)
            if _channel_gate.get("imessage", False) and "imessage" in _router_allowed:
                handle = person_cfg.get(CONF_NM_PERSON_IMESSAGE_HANDLE, "")
                if handle:
                    _repeat_fired.append("imessage")
                    if await self._send_imessage(
                        data["title"], data["message"], handle,
                        snapshot_url=_snap_url, snapshot_path=_snap_path,
                    ):
                        _repeated_ids.add(person_id)
        # NM alerts cycle 1 D1.4 (INV-LS-OWNER): an owner added to this
        # episode by the owner fallback gets every repeat round, sent
        # directly to the derived phone (outside the gate, like the first
        # send). Never a summary row (repeat rounds never hold).
        if life_safety_hazard and not _ls_multi:
            # Every id that got the owner-fallback send, stored or not,
            # unless it already received a per-person repeat this round.
            for _oid in sorted(self._ls_owner_fallback_ids - _repeated_ids):
                _ocfg = self._ls_owner_fallback_cfgs.get(_oid) or {}
                _osvc = _ocfg.get(CONF_NM_PERSON_COMPANION_SERVICE, "")
                if not _osvc:
                    continue
                # Review A-LOW-2: recorded only after the send result.
                if await self._send_companion(
                    data["title"], data["message"], Severity.CRITICAL, _osvc,
                    is_critical=True,
                    snapshot_url=_snap_url, snapshot_path=_snap_path,
                ):
                    _repeat_fired.append("companion")
        # `life_safety_hazard` is retained for readers; DND/mute skips
        # happen inside `_recipient_bypasses_dnd` and `_route_for_recipient`.
        _ = life_safety_hazard

        # TTS repeat
        # NM Cycle C fix-up (2026-07-20, D-R1 + D-R4): apply GLOBAL quiet-
        # hours predicate explicitly (default {CRITICAL} + life-safety
        # floor); under dry-run use non-consuming gate to honor no-burn.
        # Repeats are Severity.CRITICAL so the DND predicate is
        # byte-identical to the pre-fix behavior — documented for
        # consistency with the initial-notify path.
        _global_dnd_ok_repeat = (
            not self._is_quiet_hours()
            or self._recipient_bypasses_dnd(None, _hz, Severity.CRITICAL)
        )
        _tts_gate_repeat = (
            self._channel_qualifies("tts", Severity.CRITICAL) if self._dry_run_active
            else self._channel_ready("tts", Severity.CRITICAL, _hz)
        )
        if _gentle and not self._ls_speak_on_repeat(
            any(v["escalate"] for v in _g_plan.values()),
        ):
            # Operator Q1 (gentle S5): speech on the first alert only.
            _tts_gate_repeat = False
        if _global_dnd_ok_repeat and _tts_gate_repeat:
            _repeat_fired.append("tts")
            _tts_msg = data["message"]
            if _ls_others:
                # §5: house-level channels follow the slot, count appended.
                # (Live only with the gentle switch off or a speech knob
                # other than first_only; kept for the kill-switch golden.)
                _tts_msg = f"{_tts_msg} ({len(_ls_others)} more unacknowledged)"
            await self._send_tts(data["title"], _tts_msg)
        # (data.get was assigned to `_hz` above; local scope only.)

        if _gentle:
            # Gentle S8 (2.3): one pre-acked row per SERVED key (the progress
            # truth a restart rebuilds from), then the progress cache.
            await self._ls_gentle_record_served(
                data, _ls_others, _g_plan, _repeat_fired,
            )
            if self._messaging_suppressed or self._alert_state != AlertState.REPEATING:
                return
            self._schedule_repeat()
            return
        # NM-PERIMETER-REPEAT-STORM-1: one audit row per resend (not per
        # channel) so resends can be counted. Pre-acked + "[audit]" message,
        # so get_active_critical can never resurrect it.
        await self._emit_audit_row(
            coordinator_id=_coord_id,
            severity=Severity.CRITICAL,
            title=data.get("title", ""),
            hazard_type=_hz,
            location=data.get("location"),
            recipient_id=None,
            channel=",".join(sorted(set(_repeat_fired))) or None,
            route_reason="repeat",
            dnd_bypass_applied=False,
            bucket_outcome="repeat",
            matrix_branch=f"repeat_{_repeat_n}",
            delivered=1 if _repeat_fired else 0,
            dry_run=1 if self._dry_run_active else 0,
            acknowledged=1,
            routing_hole=False,
        )

        # Re-check suppression — kill switch may have been toggled between awaits
        if self._messaging_suppressed or self._alert_state != AlertState.REPEATING:
            return

        # Schedule next repeat
        self._schedule_repeat()

    def _get_person_safe_word(self, person_id: str | None) -> str:
        """Return the personal safe word for ``person_id`` if configured.

        FIX 5(a): each entry in CONF_NM_PERSONS may carry
        CONF_NM_PERSON_SAFE_WORD (optional). Empty/absent → the person
        uses the global CONF_NM_SAFE_WORD (returned by caller as the
        fallback). Case-insensitive comparison happens at the caller.
        """
        if not person_id:
            return ""
        persons = self.persons()
        for p in persons:
            if p.get(CONF_NM_PERSON_ENTITY) == person_id:
                word = str(p.get(CONF_NM_PERSON_SAFE_WORD, "") or "").strip()
                return word
        return ""

    def _match_safe_word(
        self, text: str, person_id: str | None,
    ) -> tuple[bool, str]:
        """Return (matched, source) for a safe-word attempt.

        Source is "personal" when the sender's personal word matched,
        "global" when the global word matched, else "". Minimum length
        4 chars — mirrors legacy guard against trivial words.
        """
        text_l = (text or "").strip().lower()
        if len(text_l) < 4:
            return (False, "")
        personal = self._get_person_safe_word(person_id).strip().lower()
        if personal and text_l == personal:
            return (True, "personal")
        global_word = str(
            self._config.get(CONF_NM_SAFE_WORD, "") or ""
        ).strip().lower()
        if global_word and len(global_word) >= 4 and text_l == global_word:
            return (True, "global")
        return (False, "")

    def _is_authorized_to_ack(
        self, person_id: str | None, hazard_type: str | None,
    ) -> tuple[bool, str]:
        """Return (allowed, reason) for ack authority on this hazard.

        FIX 5(b): security-family hazards (NM_SECURITY_ACK_HAZARDS) may
        only be acked by persons on CONF_NM_SECURITY_ACK_PERSONS. Empty
        list defaults to the first tracked person in CONF_NM_PERSONS
        (the operator). Non-security hazards: any recipient may ack.
        """
        hz = str(hazard_type or "").lower()
        if hz not in NM_SECURITY_ACK_HAZARDS:
            return (True, "any")
        allowed = self._operator_person_entities()
        if person_id and person_id in allowed:
            return (True, "authorized_security")
        return (False, "unauthorized_security")

    def _ls_who_can_ack_text(self) -> str:
        """'only Oji can stop this one' (review G-LOW): plain words naming
        the people allowed to ack a security alarm."""
        names = [
            str(self._get_person_name(pid))
            for pid in self._operator_person_entities() if pid
        ]
        if not names:
            return "only the house owner can stop this one"
        return "only " + " or ".join(names) + " can stop this one"

    def _operator_person_entities(self) -> list[str]:
        """The operator as NM persons: ``CONF_NM_SECURITY_ACK_PERSONS``, else
        the first ``CONF_NM_PERSONS`` entry's ``CONF_NM_PERSON_ENTITY``.
        Shared by security-ack authority and the interior describe access
        rule (VISION-INTERIOR-SIGHTINGS-1 Q2)."""
        allowed = list(self._config.get(CONF_NM_SECURITY_ACK_PERSONS, []) or [])
        if not allowed:
            # NM alerts cycle 1 §4: the derived list puts the owner first;
            # life-safety-only residents are never operators.
            _ls_only = self._ls_only_ids
            persons = [
                p for p in self.persons()
                if p.get(CONF_NM_PERSON_ENTITY, "") not in _ls_only
            ]
            if persons:
                first = persons[0].get(CONF_NM_PERSON_ENTITY, "")
                if first:
                    allowed = [first]
        return allowed

    async def async_acknowledge(
        self,
        safe_word_verified: bool = False,
        acked_by_person: str | None = None,
        acked_by_channel: str | None = None,
        safe_word_source: str | None = None,
        authority_reason: str | None = None,
        bulk_authority: str | None = None,
    ) -> None:
        """Acknowledge the active alert — stops repeating, starts cooldown.

        NM-ACK-CLEARS-ALL: ``bulk_authority`` decides whether the ack also
        sweeps the whole unacked CRITICAL backlog. ``None`` (default,
        conservative) = slot alert only; ``BULK_ACK_NON_SECURITY`` = sweep
        all but NM_SECURITY_ACK_HAZARDS rows; ``BULK_ACK_TRUSTED`` = sweep
        everything (button / service / companion / authorized safe word).

        NM Cycle B B2: on ack, write the current episode into
        ``_ack_registry`` so a mid-episode HA restart won't re-fire the
        same alert. Registry entry cadence = once per acked episode
        (bounded by hazard cadence, not per tick — write-flood safe).
        """
        # Captured before any await: the bulk sweep never reaches a CRITICAL
        # logged after the operator acked.
        ack_cutoff = dt_util.utcnow().isoformat()
        # NM multi-alarm §7 step 1 (always on): the slot instance this ack
        # acts on. A newcomer that takes the slot during the awaits below is
        # never cooled, promoted over, or stripped of its owner membership.
        ep0 = self._active_episode_id
        self._last_ack_still_repeating = []
        if self._alert_state not in (AlertState.ALERTING, AlertState.REPEATING):
            _LOGGER.debug("No active alert to acknowledge")
            # NM-ACK-CLEARS-ALL: still clear any leftover unacked CRITICAL
            # backlog (no slot/state change) so restart can't re-raise it.
            await self._ack_all_criticals_and_release(bulk_authority, ack_cutoff)
            return

        _LOGGER.info(
            "Alert acknowledged (safe_word_verified=%s, by=%s via=%s)",
            safe_word_verified, acked_by_person, acked_by_channel,
        )
        # Snapshot alert data BEFORE cooldown/teardown clears it — the
        # audit row is emitted after DB ack (below).
        _snap = dict(self._active_alert_data) if self._active_alert_data else None

        # NM Cycle B B2: record ack in registry (survives restart via
        # persistence dict → RestoreEntity round-trip in NMDiagnosticsSensor).
        if self._active_episode_id:
            self._ack_registry[self._active_episode_id] = {
                "acked_at": dt_util.utcnow().isoformat(),
                "safe_word_verified": bool(safe_word_verified),
            }
            # NM Cycle B fix-up (2026-07-20, B-B3): bound the registry
            # to the most recent 20 acked episodes (dict insertion
            # order preserves recency). Prune on write so persistence
            # payloads stay small and restart replay stays bounded.
            while len(self._ack_registry) > 20:
                oldest = next(iter(self._ack_registry))
                self._ack_registry.pop(oldest, None)

        # Cancel repeat
        if self._repeat_unsub:
            self._repeat_unsub()
            self._repeat_unsub = None
        # NM alerts cycle 1 D1.4: the owner fallback recipient belongs to
        # this episode only; the ack ends it. NM multi-alarm §7 step 3: the
        # clear now runs only after the post-await guard (below), so a
        # newcomer that took the slot keeps the membership it added.

        # Cancel light pattern
        if self._light_pattern_task and not self._light_pattern_task.done():
            self._light_pattern_task.cancel()
            self._light_pattern_task = None
        await self._restore_alert_lights()

        # Halo S1b: release the acked episode's panel lease (id from the
        # snapshot captured above, before any teardown clears the slot).
        if _snap:
            self._panel_release_id(self._panel_lease_id(
                _snap.get("coordinator_id"), _snap.get("hazard_type"),
                _snap.get("location"),
            ))

        # Mark acknowledged in DB
        database = self.hass.data.get(DOMAIN, {}).get("database")
        if database:
            # NM-MULTI-ALERT-TRACKING-1: target the alert in the slot, not
            # merely the latest unacked CRITICAL row (a later non-life-safety
            # CRITICAL may have been logged while a life-safety alert kept
            # the slot).
            if _snap:
                acked_id = await database.acknowledge_notification(
                    coordinator_id=_snap.get("coordinator_id"),
                    hazard_type=_snap.get("hazard_type"),
                    # NM multi-alarm §7 step 2 (always on): location-aware.
                    location=_snap.get("location"),
                )
                # NM writes one row per channel: ack every sibling row of the
                # slot alert so none resurrects on restart.
                await database.acknowledge_matching_notifications(
                    _snap.get("coordinator_id"),
                    _snap.get("hazard_type"),
                    _snap.get("location"),
                )
                # Consumed by _start_cooldown (same ack) to stamp THIS row.
                self._last_acked_row_id = (
                    acked_id if isinstance(acked_id, int) else None
                )
            else:
                await database.acknowledge_notification()
            # NM-ACK-CLEARS-ALL: one operator ack clears EVERY unacked
            # CRITICAL (all coordinators/channels), not just the slot alert.
            await self._ack_all_criticals_and_release(bulk_authority, ack_cutoff)
        if _snap:
            self._ls_note_acked_present(_snap)

        # Notification Hygiene FIX 4 + FIX 5(c): write an audit row for
        # the ack itself (who acked, via which channel, when, against
        # which alert). Reuses `_emit_audit_row` so the ack rides the
        # existing notification-audit surface — no new table. The alert's
        # original title + created-at are threaded into the row's title
        # for lightweight traceability without a schema change.
        if _snap:
            try:
                orig_title = str(_snap.get("title") or "")
                created_at = str(_snap.get("created_at") or "")
                await self._emit_audit_row(
                    coordinator_id=str(_snap.get("coordinator_id") or "unknown"),
                    severity=Severity.CRITICAL,
                    title=f"[ACK] {orig_title} (created_at={created_at})",
                    hazard_type=_snap.get("hazard_type"),
                    location=_snap.get("location"),
                    recipient_id=acked_by_person,
                    channel=acked_by_channel or "unknown",
                    route_reason=(
                        # LOW-A7 + C-MED-2: encode safe-word source and
                        # ack authority into route_reason so the audit
                        # row records who / how (personal|global,
                        # companion_trusted|authorized_security|any).
                        (
                            "ack_safe_word"
                            + (f":{safe_word_source}" if safe_word_source else "")
                            + (f":{authority_reason}" if authority_reason else "")
                        )
                        if safe_word_verified
                        else (
                            "ack"
                            + (f":{authority_reason}" if authority_reason else "")
                        )
                    ),
                    dnd_bypass_applied=False,
                    bucket_outcome="ack",
                    matrix_branch="ack",
                    delivered=1,
                    dry_run=0,
                    # IMSG-IMAGE-FAIL-1 BELT: the [ACK] audit row is
                    # written pre-acknowledged so get_active_critical
                    # (acknowledged=0 filter) can never resurrect it,
                    # even if a future change removed the sentinel
                    # exclusion. Ledger analytics shape unchanged —
                    # severity stays CRITICAL, message stays '[audit]'.
                    acknowledged=1,
                )
            except Exception:  # noqa: BLE001
                _LOGGER.debug("ack audit row emit failed (swallowed)", exc_info=True)

        # NM multi-alarm §7 step 4 (always on): if the slot moved during the
        # awaits (newcomer or a concurrent ack), its owner's timer runs: no
        # cooldown, no promote, no owner clear. Same rule as _cap_repeat_home.
        if not self._ls_slot_guard(ep0):
            _LOGGER.debug("NM ack: slot changed during ack; leaving it alone")
            return
        _slot_key = self._ls_key(
            (_snap or {}).get("coordinator_id"), (_snap or {}).get("hazard_type"),
            (_snap or {}).get("location"),
        )
        if NM_LS_MULTI_ENABLED:
            # §7 step 5: promote the newest remaining LS alarm, else cool
            # down ([]), else (None twice) cool down + arm the retry.
            _acked = self._last_acked_row_id
            await self._ls_step5(
                ep0, reason="ack_promote", slot_key=_slot_key,
                acked_row_id=_acked,
            )
            return
        self._clear_ls_owner_episode()
        # Start cooldown
        await self._start_cooldown()

    async def _ack_all_criticals_and_release(
        self, bulk_authority: str | None, cutoff: str,
    ) -> None:
        """NM-ACK-CLEARS-ALL: ack every unacked CRITICAL row (up to
        ``cutoff``) the ack's authority covers and release each acked
        episode's panel lease. Touches no slot/alert state."""
        if bulk_authority not in (BULK_ACK_TRUSTED, BULK_ACK_NON_SECURITY):
            return
        database = self.hass.data.get(DOMAIN, {}).get("database")
        bulk = getattr(database, "acknowledge_all_criticals", None)
        if bulk is None:
            return
        exclude = (
            () if bulk_authority == BULK_ACK_TRUSTED
            else tuple(NM_SECURITY_ACK_HAZARDS)
        )
        for ep in await bulk(cutoff, exclude) or []:
            self._panel_release_id(self._panel_lease_id(
                ep.get("coordinator_id"), ep.get("hazard_type"),
                ep.get("location"),
            ))
            # Review D2-MED-1: every life-safety alarm this ack covered is
            # "acknowledged" for Q3, not only the slot alarm.
            self._ls_note_acked_present({**ep, "severity": "CRITICAL"})

    @staticmethod
    def _safe_word_bulk_authority(authority_reason: str | None) -> str:
        """Verified safe word sweeps the backlog; security-family rows only
        when the sender carries security authority."""
        if authority_reason in ("authorized_security", "companion_trusted"):
            return BULK_ACK_TRUSTED
        return BULK_ACK_NON_SECURITY

    async def _start_cooldown(self) -> None:
        """Start the post-ack cooldown period."""
        # NM multi-alarm: no slot is repeating any more -> no cadence hint;
        # the trip-wire watches for an LS alarm left unrepeated (§9).
        self._ls_clear_hint()
        # Fix-up B-LOW-1: ack / clear end the panel renewals now.
        self._ls_cancel_panel_renew()
        if not self._active_alert_data:
            self._alert_state = AlertState.IDLE
            async_dispatcher_send(self.hass, SIGNAL_NM_ALERT_STATE_CHANGED)
            self._ls_arm_tripwire()
            return

        hazard_type = self._active_alert_data.get("hazard_type", "")
        conf_key, default_mins = COOLDOWN_CONFIG.get(
            hazard_type or "", (CONF_NM_COOLDOWN_DEFAULT, DEFAULT_NM_COOLDOWN_DEFAULT)
        )
        cooldown_mins = int(self._config.get(conf_key, default_mins))
        cooldown_secs = cooldown_mins * 60

        self._alert_state = AlertState.COOLDOWN
        self._cooldown_remaining = cooldown_secs
        self._cooldown_hazard_type = hazard_type
        self._cooldown_location = self._active_alert_data.get("location")

        # Set cooldown in DB
        database = self.hass.data.get(DOMAIN, {}).get("database")
        if database:
            expires = (dt_util.utcnow() + timedelta(seconds=cooldown_secs)).isoformat()
            acked_id = self._last_acked_row_id
            self._last_acked_row_id = None
            if isinstance(acked_id, int):
                # NM-MULTI-ALERT-TRACKING-1: stamp the row the ack hit, not
                # whatever is now the newest unacked CRITICAL.
                await database.set_cooldown(acked_id, expires)
            else:
                active = await database.get_active_critical()
                # Use the most recent critical — it was just acknowledged
                active_cd = await database.get_active_cooldown()
                if active:
                    await database.set_cooldown(active["id"], expires)
                elif active_cd:
                    await database.set_cooldown(active_cd["id"], expires)

        async_dispatcher_send(self.hass, SIGNAL_NM_ALERT_STATE_CHANGED)
        async_dispatcher_send(self.hass, SIGNAL_NM_ENTITIES_UPDATE)

        # Schedule cooldown expiry. NM-PERIMETER-REPEAT-STORM-1 (B-LOW-1):
        # cancel any timer a concurrent cap/ack already armed so none orphans.
        if self._cooldown_unsub:
            self._cooldown_unsub()
        self._cooldown_unsub = async_call_later(
            self.hass, cooldown_secs, self._cooldown_expired
        )

        # Cancel existing countdown if any
        if self._countdown_task and not self._countdown_task.done():
            self._countdown_task.cancel()
        # Start countdown updater
        self._countdown_task = self.hass.async_create_task(self._countdown_tick())
        self._ls_arm_tripwire()

    async def _countdown_tick(self) -> None:
        """Update cooldown_remaining every 10 seconds."""
        while self._alert_state == AlertState.COOLDOWN and self._cooldown_remaining > 0:
            await asyncio.sleep(10)
            self._cooldown_remaining = max(0, self._cooldown_remaining - 10)
            async_dispatcher_send(self.hass, SIGNAL_NM_ENTITIES_UPDATE)

    async def _cooldown_expired(self, _now: Any = None) -> None:
        """Handle cooldown expiry — re-evaluate if hazard still active."""
        if self._alert_state != AlertState.COOLDOWN:
            return

        self._cooldown_unsub = None
        self._cooldown_remaining = 0
        self._alert_state = AlertState.RE_EVALUATE

        _LOGGER.info("Cooldown expired, re-evaluating hazard")

        await self._re_evaluate_hazard()

    async def _re_evaluate_hazard(self) -> None:
        """Check if the hazard is still active after cooldown."""
        if not self._active_alert_data:
            self._alert_state = AlertState.IDLE
            self._active_alert_data = None
            self._clear_ls_owner_episode()  # review B-F3
            async_dispatcher_send(self.hass, SIGNAL_NM_ALERT_STATE_CHANGED)
            async_dispatcher_send(self.hass, SIGNAL_NM_ENTITIES_UPDATE)
            self._ls_arm_tripwire()
            return

        hazard_type = self._active_alert_data.get("hazard_type", "")
        location = self._active_alert_data.get("location", "")
        coordinator_id = self._active_alert_data.get("coordinator_id", "")

        # Query source coordinator
        coordinator_manager = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
        still_active = False
        if coordinator_manager:
            coordinator = coordinator_manager.coordinators.get(coordinator_id)
            if coordinator:
                still_active = coordinator.is_hazard_active(hazard_type, location)

        if (
            still_active
            and NM_REPEAT_GENTLE_ENABLED
            and not NM_LS_POST_ACK_REPAGE
            and is_life_safety_hazard(self.hass, hazard_type)
        ):
            # NM-REPEAT-SCHEDULE-GENTLE-1, operator Q3 ("stay quiet"): an
            # acknowledged life-safety alarm is not re-paged while it stays
            # present. The next page is a new episode its producer raises
            # when the hazard clears and comes back.
            _LOGGER.info(
                "Hazard %s at %s still present after cooldown; acknowledged, "
                "staying quiet until it clears and returns (slot to idle)",
                hazard_type, location,
            )
            self._ls_cancel_panel_renew()
            _cleared_id = self._panel_lease_id(
                coordinator_id, hazard_type, location,
            )
            self._alert_state = AlertState.IDLE
            self._active_alert_data = None
            self._clear_ls_owner_episode()
            self._panel_release_id(_cleared_id)
            async_dispatcher_send(self.hass, SIGNAL_NM_ALERT_STATE_CHANGED)
            async_dispatcher_send(self.hass, SIGNAL_NM_ENTITIES_UPDATE)
            self._ls_arm_tripwire()
            return
        if still_active:
            _LOGGER.warning(
                "Hazard %s at %s still active after cooldown — re-firing",
                hazard_type, location,
            )
            data = self._active_alert_data
            await self.async_notify(
                coordinator_id=data["coordinator_id"],
                severity=Severity.CRITICAL,
                title=data["title"],
                message=data["message"],
                hazard_type=data.get("hazard_type"),
                location=data.get("location"),
            )
        else:
            _LOGGER.info("Hazard cleared after cooldown — returning to idle")
            # Halo S1b (R2-11): capture the lease id before the slot clears.
            _cleared_id = self._panel_lease_id(
                coordinator_id, hazard_type, location,
            )
            self._alert_state = AlertState.IDLE
            self._active_alert_data = None
            self._clear_ls_owner_episode()  # review B-F3
            self._panel_release_id(_cleared_id)
            async_dispatcher_send(self.hass, SIGNAL_NM_ALERT_STATE_CHANGED)
            async_dispatcher_send(self.hass, SIGNAL_NM_ENTITIES_UPDATE)
            self._ls_arm_tripwire()

    # =========================================================================
    # C4b: Inbound message handling
    # =========================================================================

    @callback
    def _handle_companion_action(self, event: Event) -> None:
        """Handle companion app notification action button press."""
        action = event.data.get("action", "")
        if isinstance(action, str) and action.startswith(GARAGE_CLOSE_ACTION_PREFIX):
            # GARAGE-ARRIVE-DEPART-AUTO-1 Amendment 2: the operator's Close
            # on "open N min; I can't confirm it's empty". Routed through the
            # ONE garage helper (INV-G6 / G4 still apply; the operator's tap
            # stands in for the occupancy check).
            door = action[len(GARAGE_CLOSE_ACTION_PREFIX):]
            manager = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
            sc = manager.coordinators.get("security") if manager is not None else None
            ctrl = getattr(sc, "garage_auto", None) if sc is not None else None
            if ctrl is not None and door:
                self.hass.async_create_task(
                    ctrl.request_close(door, "operator_button", alert=True)
                )
            return
        if isinstance(action, str) and action.startswith(GARAGE_ARRIVE_ACTION_PREFIX):
            # GARAGE-ARRIVE-DEPART-AUTO-1 D4 (operator amendment): the ask
            # prompt's Yes / No and the "I'm arriving" fail-safe. Policy and
            # every gate live in the consumer (AutoOpenController).
            manager = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
            sc = manager.coordinators.get("security") if manager is not None else None
            ctrl = getattr(sc, "garage_auto", None) if sc is not None else None
            auto_open = getattr(ctrl, "auto_open", None) if ctrl is not None else None
            if auto_open is not None:
                self.hass.async_create_task(auto_open.async_handle_action(action))
            return
        if isinstance(action, str) and action.startswith(TRAINING_ACTION_PREFIX):
            # DECISION-TRAINING-MODE-1 T2: Accept / Keep training / Turn off
            # (decline page) and Undo (graduation page).
            cal = self.hass.data.get(DOMAIN, {}).get("decision_calibrator")
            if cal is not None:
                cal.handle_action(action, dt_util.utcnow())
            return
        if action == "ACKNOWLEDGE_URA":
            # C-MED-2: companion route is operator-grade — stamp the
            # authority reason so the ack audit row records it.
            self.hass.async_create_task(
                self.async_acknowledge(
                    acked_by_person="companion_user",
                    acked_by_channel="companion",
                    authority_reason="companion_trusted",
                    bulk_authority=BULK_ACK_TRUSTED,
                )
            )
        elif action == "STATUS_URA":
            self.hass.async_create_task(
                self._process_inbound_reply(
                    self._person_for_companion_event(event), "companion", "status",
                )
            )
        elif action == "SILENCE_URA":
            self.hass.async_create_task(
                self._process_inbound_reply(
                    self._person_for_companion_event(event), "companion", "silence",
                )
            )
        elif action == "ACKNOWLEDGE_URA_CRITICAL":
            # Text input action — the reply text is in event.data
            text = event.data.get("reply_text", event.data.get("textInput", ""))
            if text:
                self.hass.async_create_task(
                    self._process_inbound_reply(
                        self._person_for_companion_event(event), "companion", text,
                    )
                )

    def _person_for_companion_event(self, event) -> str | None:
        """NM-COMPANION-STATUS-NO-REPLY-1: person entity for a Companion
        action, from the event's ``context.user_id``.

        Same lookup as the arrester's ``_resolve_context_user_to_person``
        (hvac_override.py:880-907): walk ``person.*`` states and match the
        ``user_id`` attribute. Restricted to NM-configured persons, because
        ``_send_reply`` can only reach a configured person. Unresolvable ->
        None (the pre-fix behaviour: processed, no reply). Never raises.
        """
        try:
            user_id = getattr(getattr(event, "context", None), "user_id", None)
            if not user_id:
                return None
            # NM alerts cycle 1 D1.4: the owner added by the life-safety
            # owner fallback may ack the episode.
            configured = {
                p.get(CONF_NM_PERSON_ENTITY)
                for p in self.persons()
            } | set(self._ls_owner_fallback_ids)
            from ..person_ids import person_state_for_user_id  # noqa: PLC0415

            st = person_state_for_user_id(self.hass, user_id, allowed=configured)
            if st is not None:
                return st.entity_id
        except Exception:  # noqa: BLE001 — never break the action handler
            _LOGGER.debug("NM: companion person lookup failed", exc_info=True)
        return None

    @callback
    def _handle_whatsapp_reply(self, event: Event) -> None:
        """Handle inbound WhatsApp message via ha-wa-bridge.

        NM-WA-INBOUND-KEYS-1 (2026-11-07): the installed bridge
        (ha-wa-bridge: whatsapp 2.x / wa_bridge 3.x, event ``whatsapp_message_received``)
        sends ``from`` / ``to`` / ``body`` / ``isGroup`` / ``fromMe`` …, not
        ``phone`` / ``message``, so every WhatsApp inbound was dropped here.
        Parsed via ``_parse_whatsapp_event``; legacy keys still accepted.
        """
        phone, message, rule = self._parse_whatsapp_event(event.data or {})
        if not message:
            return
        if self._is_whatsapp_replay(event.data or {}):
            _LOGGER.debug("WhatsApp inbound replay dropped (dedup)")
            return
        if rule == "second_line":
            # NM-WHATSAPP-SECOND-LINE-SENDER-1 D3 (operator 2026-12-27:
            # "Alerts only and safe word only"). The chat is shared with
            # another agent, so only the safe word ever reaches
            # _process_inbound_reply; anything else is counted and dropped
            # here, with no reply of any kind (INV-SILENT).
            person_id = self._match_person_by_phone_strict(phone)
            if person_id is None:
                _LOGGER.debug(
                    "WhatsApp second-line message from unknown phone %s (ignored)",
                    phone[-4:] if phone else "?",
                )
                return
            if not self._wa_second_line_is_safe_word(message, person_id):
                self._inbound_by_command["second_line_ignored"] = (
                    self._inbound_by_command.get("second_line_ignored", 0) + 1
                )
                _LOGGER.debug(
                    "WhatsApp second-line non-safe-word ignored (len=%d)",
                    len(message),
                )
                return
        else:
            person_id = self._match_person_by_phone(phone)
        if person_id is None:
            _LOGGER.debug("WhatsApp message from unknown phone %s (ignored)", phone[-4:] if phone else "?")
            return
        if rule == "second_line":
            # Fix-up B1: the safe-word ack goes back on the second line.
            self.hass.async_create_task(
                self._process_inbound_reply(
                    person_id, "whatsapp", message,
                    reply_line=self._wa_sender_option(),
                )
            )
            return
        # Self-chat / legacy: reply on the default (main) line, as today.
        self.hass.async_create_task(
            self._process_inbound_reply(person_id, "whatsapp", message)
        )

    def _is_whatsapp_replay(self, data: dict) -> bool:
        """True if this (from, timestamp, body) was processed within
        NM_WHATSAPP_DEDUP_TTL_S; otherwise records it and returns False."""
        ts = data.get("timestamp")
        if NM_WHATSAPP_DEDUP_TTL_S <= 0 or ts in (None, ""):
            return False
        now = dt_util.utcnow()
        self._wa_inbound_seen = {
            k: t for k, t in self._wa_inbound_seen.items()
            if (now - t).total_seconds() < NM_WHATSAPP_DEDUP_TTL_S
        }
        key = (str(data.get("from", "")), ts, str(data.get("body", "")))
        if key in self._wa_inbound_seen:
            return True
        self._wa_inbound_seen[key] = now
        return False

    @staticmethod
    def _wa_jid_digits(jid: str) -> str:
        """'15550001:12@c.us' -> '15550001' (strip @server and :device)."""
        local = str(jid or "").split("@", 1)[0].split(":", 1)[0]
        return "".join(ch for ch in local if ch.isdigit())

    def _wa_second_line_is_safe_word(self, body: str, person_id: str) -> bool:
        """D3 pre-check: the body is this person's safe word, bare or in the
        window form ("<word> 2h"). Reuses _match_safe_word verbatim, so the
        second line never accepts a body the self-chat would not."""
        if self._match_safe_word(body, person_id)[0]:
            return True
        if not NM_SAFEWORD_WINDOW_ENABLED:
            return False
        m = _NM_SAFEWORD_WINDOW_RE.match((body or "").strip().lower())
        if not m or not self._match_safe_word(m.group("word"), person_id)[0]:
            return False
        minutes = int(m.group("n")) * (60 if m.group("unit") == "h" else 1)
        # Only the window shapes _process_inbound_reply answers deliberately:
        # in range (acked) or over cap for an authorised sender (the cap
        # hint). A bad shape ("duke 0m") or an unauthorised over-cap there
        # falls through to the unknown-reply path, which must never answer
        # on the second line (INV-SILENT), so it is ignored here instead.
        if minutes < NM_SAFEWORD_WINDOW_MIN_MIN:
            return False
        if minutes > NM_SAFEWORD_WINDOW_MAX_MIN:
            return bool(
                self._is_authorized_to_ack(person_id, NM_HAZARD_EXTERIOR_PERSON)[0]
            )
        return True

    def _match_person_by_phone_strict(self, digits: str) -> str | None:
        """Second-line person match: configured phone normalised to digits,
        at least NM_WHATSAPP_STRICT_PHONE_MIN_DIGITS long, and the sender
        digits end with its last 10 digits. A short configured phone never
        matches (no suffix match for strangers)."""
        sender = "".join(ch for ch in str(digits or "") if ch.isdigit())
        if not sender:
            return None
        for p in self.persons():
            p_digits = "".join(
                ch for ch in str(p.get(CONF_NM_PERSON_WHATSAPP_PHONE, "") or "")
                if ch.isdigit()
            )
            if len(p_digits) < NM_WHATSAPP_STRICT_PHONE_MIN_DIGITS:
                continue
            if sender.endswith(p_digits[-10:]):
                return p.get(CONF_NM_PERSON_ENTITY)
        return None

    def _parse_whatsapp_event(self, data: dict) -> tuple[str, str, str]:
        """Return (sender phone digits, text, rule) or ("", "", "") to ignore.

        ``rule`` is "self" (self-chat), "legacy" (legacy keys) or
        "second_line" (NM-WHATSAPP-SECOND-LINE-SENDER-1: a direct message
        delivered to the configured sender line E, i.e. the option is set to
        E, the HA-set event ``config_entry_id`` is E and ``fromMe`` is not
        true). A second-line candidate may only ever act as the safe word;
        ``_handle_whatsapp_reply`` enforces that before any processing.

        Review A (A1/A7): on the main line, SELF-CHAT ONLY. The bridge runs
        on the operator's own number (NM person phone == bridge ``to``,
        verified 2026-11-07), so every direct chat from anyone else to that
        number is personal conversation and is NEVER parsed as a command —
        configured family members included (they use iMessage). The only
        other accepted shape is the second-line candidate above (unset
        option = unreachable). Rules, in order:
        - ``NM_WHATSAPP_INBOUND_ENABLED`` False -> ignore everything.
        - Groups, newsletters and broadcasts are ignored (``isGroup`` or a
          ``@g.us`` / ``@newsletter`` / ``@broadcast`` from/to), for every
          payload shape (checked before the legacy branch).
        - Legacy shape (``phone`` / ``message``, no bridge emits it today:
          0 of 1704 recorder events) passes through for old callers/tests.
        - Bridge shape: accepted only when from-number == to-number (the
          self-chat); ``_handle_whatsapp_reply`` then requires that number to
          be a configured NM person phone. NM's own sends also land in the
          self-chat; echo rail 1 (``_is_self_echo``, every ``_send_whatsapp``
          body is recorded) drops them first in ``_process_inbound_reply``.
          Recorder 2026-11-07: 0 of 1704 bridge events had fromMe=true, so
          the bridge may not emit own messages at all today.
        - Otherwise a second-line candidate (rule above), else ignored.
        """
        if not NM_WHATSAPP_INBOUND_ENABLED:
            return "", "", ""
        frm = str(data.get("from", "") or "")
        to = str(data.get("to", "") or "")
        non_direct = ("@g.us", "@newsletter", "@broadcast")
        if data.get("isGroup") or frm.endswith(non_direct) or to.endswith(non_direct):
            return "", "", ""
        # Review C LOW-3 / B B5: legacy keys only on events without a bridge
        # entry id; a bridge event carrying them goes through the gates below.
        if ("message" in data or "phone" in data) and not data.get("config_entry_id"):
            return (
                str(data.get("phone", "") or ""),
                str(data.get("message", "") or ""),
                "legacy",
            )
        frm_digits = self._wa_jid_digits(frm)
        if not frm_digits:
            return "", "", ""
        if frm_digits == self._wa_jid_digits(to):
            return frm_digits, str(data.get("body", "") or ""), "self"
        sender_entry = self._wa_sender_option()
        if (
            sender_entry
            and data.get("config_entry_id") == sender_entry
            and not data.get("fromMe")  # Review C LOW-1: any truthy value
        ):
            return frm_digits, str(data.get("body", "") or ""), "second_line"
        return "", "", ""  # not the self-chat: personal conversation

    async def _handle_pushover_webhook(
        self, hass: HomeAssistant, webhook_id: str, request
    ) -> None:
        """Handle Pushover reply webhook POST."""
        try:
            data = await request.json()
        except Exception:
            try:
                data = await request.post()
            except Exception:
                return
        user_key = data.get("user", "")
        message = data.get("message", "")
        if not message:
            return
        person_id = self._match_person_by_pushover_key(user_key)
        if person_id is None:
            _LOGGER.debug("Pushover reply from unknown user_key: %s (ignored)", user_key[:8] if user_key else "?")
            return
        await self._process_inbound_reply(person_id, "pushover", message)

    async def _handle_bb_webhook(
        self, hass: HomeAssistant, webhook_id: str, request,
    ) -> None:
        """Handle BlueBubbles new-message webhook POST."""
        try:
            data = await request.json()
        except Exception:
            return

        # Only process incoming new-message events
        event_type = data.get("type", "")
        if event_type != "new-message":
            return

        msg_data = data.get("data", {})

        # Skip messages sent by us
        if msg_data.get("isFromMe", False):
            return

        text = msg_data.get("text", "")
        if not text:
            return

        # Extract sender handle (phone or email)
        handle_obj = msg_data.get("handle", {})
        sender = handle_obj.get("address", "") if isinstance(handle_obj, dict) else ""

        person_id = self._match_person_by_imessage_handle(sender)

        # v3.15.3: Only process messages from known persons — BB webhook
        # fires for ALL incoming iMessages, not just NM reply threads.
        # Unknown senders are silently ignored to prevent spam loops.
        if person_id is None:
            return

        await self._process_inbound_reply(person_id, "imessage", text)

    def _match_person_by_phone(self, phone: str) -> str | None:
        """Match a phone number to a person entity ID."""
        persons = self.persons()
        for p in persons:
            p_phone = p.get(CONF_NM_PERSON_WHATSAPP_PHONE, "")
            if p_phone and phone.endswith(p_phone[-10:]):
                return p.get(CONF_NM_PERSON_ENTITY)
        return None

    def _match_person_by_pushover_key(self, user_key: str) -> str | None:
        """Match a Pushover user key to a person entity ID."""
        persons = self.persons()
        for p in persons:
            p_key = p.get(CONF_NM_PERSON_PUSHOVER_KEY, "")
            if p_key and p_key == user_key:
                return p.get(CONF_NM_PERSON_ENTITY)
        return None

    def _match_person_by_imessage_handle(self, handle: str) -> str | None:
        """Match an iMessage handle (phone or email) to a person entity ID."""
        persons = self.persons()
        normalized = handle.strip().lower()
        for p in persons:
            p_handle = p.get(CONF_NM_PERSON_IMESSAGE_HANDLE, "").strip().lower()
            if not p_handle:
                continue
            # Email match: exact case-insensitive
            if "@" in p_handle and p_handle == normalized:
                return p.get(CONF_NM_PERSON_ENTITY)
            # Phone match: last 10 digits (same logic as WhatsApp)
            if "@" not in p_handle and normalized.endswith(p_handle[-10:]):
                return p.get(CONF_NM_PERSON_ENTITY)
        return None

    def _record_outbound_text(
        self, text: str
    ) -> tuple[datetime, datetime | None]:
        """Remember an outbound message body for echo detection.

        Dedup-on-append (Review A H-1): per-recipient fan-out sends the
        identical body N times — refresh the existing slot's timestamp
        instead of burning N slots, so eviction tracks DISTINCT texts.

        Returns ``(stamp_written, previous_stamp_or_None)`` so a failed
        send can undo exactly its own seed via ``_forget_outbound_text``.
        """
        candidate = text.strip()
        now = dt_util.utcnow()
        for i, (existing, sent_at) in enumerate(self._recent_outbound_texts):
            if existing == candidate:
                self._recent_outbound_texts[i] = (candidate, now)
                return (now, sent_at)
        self._recent_outbound_texts.append((candidate, now))
        return (now, None)

    def _forget_outbound_text(
        self, text: str, seed: tuple[datetime, datetime | None] | None
    ) -> None:
        """Undo a ``_record_outbound_text`` seed after a failed send.

        Acts only while the slot still carries this call's stamp. If the
        seed refreshed a slot from an earlier send of the same body, the
        earlier stamp is restored (that send's echo cover survives);
        otherwise the slot is removed. A slot re-stamped by a later send
        belongs to that send and is left alone.
        """
        if seed is None:
            return
        stamp, previous = seed
        candidate = text.strip()
        for i, (existing, sent_at) in enumerate(self._recent_outbound_texts):
            if existing == candidate:
                if sent_at == stamp:
                    if previous is None:
                        del self._recent_outbound_texts[i]
                    else:
                        self._recent_outbound_texts[i] = (candidate, previous)
                return

    def _is_self_echo(self, raw_text: str) -> bool:
        """True when an inbound text is one of our own recent sends.

        2026-08-05 incident: BB syncs our outbound back through the
        new-message webhook with the isFromMe guard defeated, so every
        auto-reply re-triggered itself. Exact-match against the outbound
        ring buffer is payload-shape-agnostic and false-positive-safe: a
        human typing our full multi-line message verbatim within the TTL
        is not a plausible command.
        """
        if NM_ECHO_GUARD_TTL_S <= 0:
            return False  # kill switch
        candidate = raw_text.strip()
        if not candidate:
            return False
        cutoff = dt_util.utcnow() - timedelta(seconds=NM_ECHO_GUARD_TTL_S)
        return any(
            text == candidate and sent_at >= cutoff
            for text, sent_at in self._recent_outbound_texts
        )

    async def _process_inbound_reply(
        self,
        person_id: str | None,
        channel: str,
        raw_text: str,
        *,
        reply_line: str = "",
    ) -> str:
        """Process an inbound text reply. Returns response text.

        ``reply_line`` (fix-up B1): the WhatsApp line every reply produced
        by this inbound goes out on ("" = the default / main line). Set
        unconditionally on entry (no reset needed: only replies read it, and
        every inbound sets its own value before any reply)."""
        _NM_WA_REPLY_LINE.set(reply_line)
        # NM-INBOUND-HOUSE-QUERIES-1 step 0 (HIGH-1): capture the send-rail
        # epoch and the clock BEFORE any await on this path. Every diag window
        # write / comparison below uses these locals, never a re-read, so a
        # send racing this inbound bumps the epoch AFTER the stored value.
        epoch_at_entry = self._diag_send_epoch
        now_at_entry = dt_util.utcnow()
        # Echo-loop rail 1: drop our own reflected sends before they can
        # match any command (an echo once matched the silence path and
        # silenced alerts without operator intent).
        if channel in ("imessage", "whatsapp") and self._is_self_echo(raw_text):
            self._echo_suppressed_count += 1
            # Review A M-1: keep inbound totals consistent with what the
            # channel actually delivered — the drop is visible both in
            # the "echo" pseudo-command and the channel counter.
            self._inbound_today_count += 1
            if channel in self._inbound_by_channel:
                self._inbound_by_channel[channel] += 1
            self._inbound_by_command["echo"] = (
                self._inbound_by_command.get("echo", 0) + 1
            )
            _LOGGER.debug(
                "NM: dropped self-echo inbound on %s (%d suppressed)",
                channel, self._echo_suppressed_count,
            )
            return ""
        # NM-INBOUND-IGNORE-AGENT-PREFIX-1: another agent's message to the
        # operator, reflected back as inbound. Never a command.
        # Review LOW: ignore variation selectors / zero-width chars and case.
        _norm = _nm_prefix_norm(raw_text)
        if any(_norm.startswith(_nm_prefix_norm(p))
               for p in NM_INBOUND_IGNORE_PREFIXES if p):
            self._inbound_today_count += 1
            if channel in self._inbound_by_channel:
                self._inbound_by_channel[channel] += 1
            self._inbound_by_command["agent_prefix"] = (
                self._inbound_by_command.get("agent_prefix", 0) + 1
            )
            _LOGGER.debug("NM: dropped agent-prefixed inbound on %s", channel)
            return ""
        text = raw_text.strip().lower()
        database = self.hass.data.get(DOMAIN, {}).get("database")

        # v3.15.3: Kill switch blocks replies too
        if self._messaging_suppressed:
            return ""

        # Track inbound
        self._inbound_today_count += 1
        if channel in self._inbound_by_channel:
            self._inbound_by_channel[channel] += 1

        # VISION-INTERIOR-SIGHTINGS-1 D3: `describe <room|person>` on the
        # text channels, after the echo rail and the messaging kill, before
        # the command table.
        if channel in _DESCRIBE_CHANNELS and text.startswith(_DESCRIBE_PREFIX):
            await self._handle_describe_command(
                database, person_id, channel, raw_text,
                raw_text.strip()[len(_DESCRIBE_PREFIX):].strip(),
            )
            return ""

        # Parse command
        command = RESPONSE_COMMANDS.get(text)
        # FIX 5(a): personal-first safe-word match (per-person word
        # takes precedence; global word is the fallback for persons
        # without a personal one).
        # SAFEWORD-WINDOW-1 D1: pre-parse "<word> Nh"/"<word> Nm" trailing
        # duration and strip it BEFORE _match_safe_word (which is exact
        # equality). Runs after _is_self_echo (:3091) so our own reflected
        # replies cannot re-enter here. The reply strings we emit for this
        # feature do not contain any operator safeword by construction.
        # Kill switch NM_SAFEWORD_WINDOW_ENABLED=False → skip pre-parse
        # entirely; bare "duke" continues to ack normally.
        _window_minutes: int | None = None
        _window_over_cap: bool = False
        if NM_SAFEWORD_WINDOW_ENABLED:
            _m = _NM_SAFEWORD_WINDOW_RE.match(text)
            if _m is not None:
                _n_raw = int(_m.group("n"))
                _unit = _m.group("unit")
                _minutes = _n_raw * 60 if _unit == "h" else _n_raw
                if _minutes < NM_SAFEWORD_WINDOW_MIN_MIN:
                    # "duke 0m" — bad shape, fall through unchanged. The
                    # raw text will fail _match_safe_word (duration suffix)
                    # and end in the normal unknown/context path.
                    pass
                elif _minutes > NM_SAFEWORD_WINDOW_MAX_MIN:
                    # I4: reject-with-reply above cap. First verify the
                    # word portion actually IS a safeword — otherwise a
                    # stranger typing "hello 5h" would learn our cap.
                    _pw = _m.group("word").strip().lower()
                    _pw_match, _ = self._match_safe_word(_pw, person_id)
                    if _pw_match:
                        _window_over_cap = True
                elif _minutes >= NM_SAFEWORD_WINDOW_MIN_MIN:
                    _pw = _m.group("word").strip().lower()
                    _pw_match, _pw_src = self._match_safe_word(_pw, person_id)
                    if _pw_match:
                        # Rebind text so the downstream branch treats it
                        # as an exact safeword hit. Preserve the source.
                        text = _pw
                        _window_minutes = _minutes
        # A4 (fix-up): apply the same authority gate as A1 to the cap-
        # reject path. Unauthorized senders who type "duke 5h" get silent
        # fall-through (no side-channel confirming the cap or the word);
        # authorized senders get the "capped at 3h" hint. Companion
        # channel is auto-authorized to match existing convention.
        if _window_over_cap:
            _cap_allowed, _ = self._is_authorized_to_ack(
                person_id, NM_HAZARD_EXTERIOR_PERSON,
            )
            if channel == "companion":
                _cap_allowed = True
            if not _cap_allowed:
                # Silent fall-through: do not confirm the cap or the word.
                _window_over_cap = False
            else:
                response = (
                    f"Window capped at {NM_SAFEWORD_WINDOW_MAX_MIN // 60}h — "
                    f"try 'duke {NM_SAFEWORD_WINDOW_MAX_MIN // 60}h' or less."
                )
                await self._log_and_reply(
                    database, person_id, channel, raw_text,
                    "safe_word_window_rejected", response, success=False,
                )
                return response
        is_safe_word, _sw_source = self._match_safe_word(text, person_id)

        # NM-INBOUND-HOUSE-QUERIES-1 step 4: synchronous diag resolution (no
        # await, no I/O). Safe word wins; an UNRESOLVED Companion action
        # (person None) is skipped — a resolved Companion person
        # (_person_for_companion_event) gets diag, under the same send and
        # state rails keyed (person, "companion");
        # NM_DIAG_ENABLED=False -> None always (pre-cycle path, I4 oracle).
        diag = (
            None
            if (is_safe_word or person_id is None or not NM_DIAG_ENABLED)
            else self._resolve_diag(
                text, person_id, channel, epoch_at_entry, now_at_entry,
            )
        )

        # Check if currently silenced
        if self._silence_until and dt_util.utcnow() < self._silence_until:
            if (
                command not in ("status", "help")
                and not is_safe_word
                and diag is None
            ):
                response = "Alerts silenced. Will resume at {}.".format(
                    self._silence_until.strftime("%H:%M")
                )
                await self._log_and_reply(
                    database, person_id, channel, raw_text,
                    "silenced", response, success=True,
                )
                return response

        has_active_alert = self._alert_state in (
            AlertState.ALERTING, AlertState.REPEATING
        )
        is_critical = (
            has_active_alert
            and self._active_alert_data
            and self._active_alert_data.get("severity") == "CRITICAL"
        )

        # Safe word match
        if is_safe_word:
            self._inbound_by_command["safe_word"] += 1
            # A2 (fix-up): defensive init to close the latent
            # UnboundLocalError booby-trap in the elif-has_active_alert
            # branch (auth_reason was previously defined only inside the
            # is_critical branch).
            allowed = True
            auth_reason: str | None = None
            if is_critical:
                person_name = self._get_person_name(person_id)
                hazard_type = self._active_alert_data.get("hazard_type", "")
                location = self._active_alert_data.get("location", "")
                # FIX 5(b): ack-authority for security-family CRITICALs.
                # Unauthorized senders get a polite reply and the repeat
                # keeps running — repeat is NOT cleared.
                allowed, auth_reason = self._is_authorized_to_ack(
                    person_id, hazard_type,
                )
                # C-MED-2 (adjudicated): the authenticated companion
                # route is operator-grade — an ack arriving via the
                # companion action pipeline (channel=="companion") is
                # AUTHORIZED for every hazard class. This applies only
                # to the companion route; inbound message channels with
                # unresolvable senders remain denied for security
                # hazards. Companion-route acks record acked_by_person
                # as "companion_user" for the audit trail.
                if channel == "companion":
                    allowed = True
                    auth_reason = "companion_trusted"
                if not allowed and NM_LS_MULTI_ENABLED:
                    # NM multi-alarm §7 (per-alarm authority): denied for
                    # the slot, but authorized for other unacked LS alarms:
                    # ack those (non-security sweep never touches the slot's
                    # security-class rows) and keep the slot repeating.
                    _pa_cutoff = dt_util.utcnow().isoformat()
                    _pa_ep = self._active_episode_id
                    _pa_slot = self._slot_ls_key()
                    _pa_derived = await self._derive_ls_alarms(database)
                    _pa_ok = [
                        e for e in (_pa_derived or [])
                        if e["key"] != _pa_slot
                        # Review A-LOW-2: only alarms the sweep's cutoff covers.
                        and str(e.get("first_ts") or "") <= _pa_cutoff
                        and self._is_authorized_to_ack(
                            person_id, self._ls_raw_hazard(e),
                        )[0]
                    ]
                    if _pa_ok and self._ls_slot_guard(_pa_ep):
                        await self._ack_all_criticals_and_release(
                            BULK_ACK_NON_SECURITY, _pa_cutoff,
                        )
                        self._ls_prune_paged(None, *[e["key"] for e in _pa_ok])
                        _acked_txt = "; ".join(
                            self._ls_label(e["key"][1], self._ls_raw_location(e))
                            for e in _pa_ok
                        )
                        response = (
                            f"Acknowledged: {_acked_txt}. Still repeating: "
                            f"{self._ls_label(hazard_type, location)} "
                            f"({self._ls_who_can_ack_text()})"
                        )
                        _LOGGER.warning(
                            "NM ack: per-alarm authority; acked %s, slot %s "
                            "still repeating (person=%s)",
                            _acked_txt, hazard_type, person_id,
                        )
                        await self._log_and_reply(
                            database, person_id, channel, "[safe_word]",
                            "safe_word_partial", response, success=True,
                        )
                        return response
                if not allowed:
                    response = (
                        "Acknowledged receipt, but this alert class "
                        "needs an authorized person to ack — still "
                        "repeating."
                    )
                    _LOGGER.warning(
                        "NM ack DENIED (unauthorized security ack): "
                        "person=%s hazard=%s channel=%s",
                        person_id, hazard_type, channel,
                    )
                    await self._log_and_reply(
                        database, person_id, channel, "[safe_word]",
                        "safe_word_unauthorized", response, success=False,
                    )
                    return response
                _ack_person = person_id or (
                    "companion_user" if channel == "companion" else None
                )
                await self.async_acknowledge(
                    safe_word_verified=True,
                    acked_by_person=_ack_person,
                    acked_by_channel=channel,
                    safe_word_source=_sw_source or None,
                    authority_reason=auth_reason,
                    bulk_authority=self._safe_word_bulk_authority(auth_reason),
                )
                await self._announce_ack(person_name, hazard_type, location)
                response = f"CRITICAL alert acknowledged by {person_name}."
                if self._last_ack_still_repeating:
                    response += " Still repeating: " + "; ".join(
                        self._last_ack_still_repeating
                    ) + "."
            elif has_active_alert:
                _ack_person = person_id or (
                    "companion_user" if channel == "companion" else None
                )
                await self.async_acknowledge(
                    safe_word_verified=True,
                    acked_by_person=_ack_person,
                    acked_by_channel=channel,
                    safe_word_source=_sw_source or None,
                    authority_reason=auth_reason,
                    bulk_authority=self._safe_word_bulk_authority(auth_reason),
                )
                response = "Alert acknowledged."
            else:
                response = "No active alert to acknowledge."
            # SAFEWORD-WINDOW-1 D3: if the operator sent "duke Nh", open
            # the perimeter-scoped window here — AFTER a successful ack
            # (I3: existing ack path already cancelled the re-page loop),
            # or immediately when there is no active alert. Authority-
            # denied branches returned early above, so reaching this line
            # implies the ack was not denied.
            # A1 (fix-up): authorize BEFORE opening the window. In the
            # is_critical branch we've already denied+returned above on
            # unauthorized. In the elif/else branches (has_active_alert
            # non-CRITICAL, or no active alert) the ack path had no auth
            # check — but opening a 3h perimeter blackout must. Reuse the
            # existing security-ack allowlist with EXTERIOR_PERSON as the
            # authority key (matches the class the window governs).
            # Companion channel auto-authorized (existing convention).
            if _window_minutes is not None:
                _win_allowed, _ = self._is_authorized_to_ack(
                    person_id, NM_HAZARD_EXTERIOR_PERSON,
                )
                if channel == "companion":
                    _win_allowed = True
                if not _win_allowed:
                    _LOGGER.warning(
                        "NM safeword window DENIED (unauthorized): "
                        "person=%s channel=%s requested_min=%d",
                        person_id, channel, _window_minutes,
                    )
                    _window_minutes = None
                    response = f"{response} (window not opened — not authorized.)"
            if _window_minutes is not None:
                _expiry = dt_util.utcnow() + timedelta(minutes=_window_minutes)
                self._perimeter_silence_until = _expiry
                # Reset the "expired-notified" marker so the paired
                # "resumed" note will fire after this new expiry (I5).
                self._perimeter_silence_last_notified_expiry = None
                _LOGGER.info(
                    "NM: safeword window opened person=%s window_min=%d "
                    "expiry=%s",
                    person_id, _window_minutes, _expiry.isoformat(),
                )
                response = (
                    f"{response} Perimeter alerts silenced for "
                    f"{_window_minutes}m; resume at "
                    f"{_expiry.strftime('%H:%M')}."
                )
                # NM note (start). Piggy-backs on the low-severity notify
                # path so it appears in the operator's NM log surface.
                self.hass.async_create_task(
                    self._emit_perimeter_window_opened_note(
                        person_id, _window_minutes, _expiry,
                    )
                )
            await self._log_and_reply(
                database, person_id, channel, "[safe_word]",
                "safe_word", response, success=is_critical or has_active_alert,
            )
            return response

        # NM-INBOUND-HOUSE-QUERIES-1 step 7: read-only diag answer.
        if diag is not None:
            return await self._handle_diag(
                database, person_id, channel, raw_text, diag, now_at_entry,
            )

        if command == "ack":
            self._inbound_by_command["ack"] += 1
            if is_critical:
                response = "CRITICAL alert requires safe word. Reply with your safe word to acknowledge."
            elif has_active_alert:
                await self.async_acknowledge(
                    acked_by_person=person_id,
                    acked_by_channel=channel,
                )
                response = "Alert acknowledged."
            else:
                response = "No active alerts."
            await self._log_and_reply(
                database, person_id, channel, raw_text,
                "ack", response, success=has_active_alert and not is_critical,
            )
            return response

        if command == "status":
            self._inbound_by_command["status"] += 1
            response = self._build_status_response()
            await self._log_and_reply(
                database, person_id, channel, raw_text,
                "status", response, success=True,
            )
            return response

        if command == "silence":
            self._inbound_by_command["silence"] += 1
            silence_mins = int(
                self._config.get(CONF_NM_SILENCE_DURATION, DEFAULT_NM_SILENCE_DURATION)
            )
            self._silence_until = dt_util.utcnow() + timedelta(minutes=silence_mins)
            response = f"Non-CRITICAL alerts silenced for {silence_mins} minutes."
            await self._log_and_reply(
                database, person_id, channel, raw_text,
                "silence", response, success=True,
            )
            return response

        if command == "help":
            self._inbound_by_command["help"] += 1
            response = RESPONSE_DICT_TEXT
            if is_critical:
                response = CRITICAL_RESPONSE_TEXT
            if NM_DIAG_ENABLED:
                response = f"{response}\n{DIAG_HELP_LINE}"
            await self._log_and_reply(
                database, person_id, channel, raw_text,
                "help", response, success=True,
            )
            return response

        # Unrecognized — only reply when there's an active alert or recent
        # notification context. Otherwise silently ignore to prevent spam from
        # random texts that happen to come from known persons.
        has_context = (
            self._alert_state != AlertState.IDLE
            or self._notifications_today_count > 0
        )
        if not has_context:
            _LOGGER.debug("Ignoring unrecognized inbound '%s' — no alert context", raw_text)
            return ""

        _stripped = raw_text.strip()
        # Review A A1: while an alert is live (alerting/repeating) a garbled
        # multi-line ack still gets the help reply, so the sender can retry.
        _alert_live = self._alert_state in (
            AlertState.ALERTING, AlertState.REPEATING,
        )
        if NM_UNKNOWN_REPLY_MAX_LEN > 0 and not _alert_live and (
            "\n" in _stripped or len(_stripped) > NM_UNKNOWN_REPLY_MAX_LEN
        ):
            # Not a command attempt (another agent's alert, a pasted note):
            # keep the audit row, send nothing.
            self._inbound_by_command["unknown_suppressed"] = (
                self._inbound_by_command.get("unknown_suppressed", 0) + 1
            )
            await self._log_and_reply(
                database, person_id, channel, raw_text,
                "unknown_suppressed", "", success=False, send=False,
            )
            return ""

        self._inbound_by_command["unknown"] += 1
        response = NM_UNKNOWN_REPLY_TEXT
        await self._log_and_reply(
            database, person_id, channel, raw_text,
            "unknown", response, success=False,
        )
        return response

    # =========================================================================
    # NM-INBOUND-HOUSE-QUERIES-1: diag text menu
    # =========================================================================

    def _resolve_diag(
        self,
        text: str,
        person_id: str,
        channel: str,
        epoch_at_entry: int,
        now_at_entry: datetime,
    ) -> str | None:
        """Map normalized inbound text to a diag action, or None (legacy).

        Synchronous by design (HIGH-1): this is the ONLY place a menu window
        is written, from the step-0 locals, before any await on the path.
        Returns an item key, "menu", "bad_pick", "closed_notice" or None.
        """
        key = (person_id, channel)
        cmd = DIAG_COMMANDS.get(text)
        if cmd == "menu":
            # Only open a window while no CRITICAL alert machinery is live
            # (state rail); a resend refreshes opened_at and the epoch.
            if self._alert_state is AlertState.IDLE:
                self._diag_windows[key] = (now_at_entry, epoch_at_entry)
            return "menu"
        if cmd is not None:
            return cmd  # names resolve regardless of window and alert state
        if not text.isdecimal():  # A5: "\u00b3".isdigit() is True but int() raises
            return None
        rec = self._diag_windows.get(key)
        if rec is None:
            return None
        opened_at, stored_epoch = rec
        age_s = (now_at_entry - opened_at).total_seconds()
        if age_s >= max(NM_DIAG_MENU_WINDOW_S, NM_DIAG_CLOSED_NOTICE_S):
            del self._diag_windows[key]  # lazy prune
            return None
        if stored_epoch != epoch_at_entry:
            # Send rail closed this window. Notice only when no alert reply
            # is expected; otherwise the digit is legacy (I1).
            if (
                NM_DIAG_MENU_WINDOW_S > 0
                and NM_DIAG_CLOSED_NOTICE_S > 0
                and text in ("1", "2", "3")
                and age_s < NM_DIAG_CLOSED_NOTICE_S
                and self._alert_state is AlertState.IDLE
                and not self._active_alert_data
            ):
                del self._diag_windows[key]
                return "closed_notice"
            return None
        if self._alert_state is not AlertState.IDLE:
            return None  # state rail (CRITICAL-only defence)
        if age_s >= NM_DIAG_MENU_WINDOW_S:
            return None
        n = int(text)
        if 1 <= n <= len(DIAG_ITEMS):
            return DIAG_ITEMS[n - 1]
        return "bad_pick"

    def _diag_menu_text(self) -> str:
        if self._alert_state is not AlertState.IDLE:
            return DIAG_MENU_ALERT_TEXT
        if NM_DIAG_MENU_WINDOW_S <= 0:
            return DIAG_MENU_WORDS_TEXT
        return DIAG_MENU_TEXT

    async def _build_diag_answer(self, item: str) -> str:
        """Render one house_status item (read-only, never raises)."""
        from .. import house_status

        max_chars = NM_DIAG_MAX_REPLY_CHARS - _NM_DIAG_TITLE_PREFIX_LEN
        try:
            if item == "alerts":
                result = await house_status.alerts(self.hass, self)
            else:
                result = getattr(house_status, item)(self.hass)
            return house_status.render(result, max_chars)
        except Exception:  # noqa: BLE001 — a status query must never crash NM
            _LOGGER.debug("NM diag: %s answer failed", item, exc_info=True)
            return f"{item.capitalize()}\nstatus unavailable"

    async def _handle_diag(
        self,
        database,
        person_id: str,
        channel: str,
        raw_text: str,
        diag: str,
        now_at_entry: datetime,
    ) -> str:
        """Answer a resolved diag action: budget, build, log, reply (rail2 off)."""
        self._inbound_by_command["diag"] = self._inbound_by_command.get("diag", 0) + 1
        key = (person_id, channel)
        window_s = NM_DIAG_REPLY_BUDGET_WINDOW_S
        times = [
            t for t in self._diag_budget.get(key, [])
            if (now_at_entry - t).total_seconds() < window_s
        ]
        if len(times) >= NM_DIAG_REPLY_BUDGET:
            self._diag_budget[key] = times
            notified = self._diag_budget_notified_at.get(key)
            if notified is not None and (now_at_entry - notified).total_seconds() < window_s:
                # Silent for the rest of the window: row logged, no reply.
                if database:
                    await database.log_inbound(
                        person_id, channel, raw_text,
                        "diag_rate_limited", "", None, False,
                    )
                async_dispatcher_send(self.hass, SIGNAL_NM_ENTITIES_UPDATE)
                return ""
            self._diag_budget_notified_at[key] = now_at_entry
            oldest = min(times) if times else now_at_entry
            mins = max(1, int((window_s - (now_at_entry - oldest).total_seconds()) // 60) + 1)
            response = f"Too many requests,\ntry again in {mins} min"
            await self._log_and_reply(
                database, person_id, channel, raw_text,
                "diag_rate_limited", response, success=False, rail2=False,
            )
            return response
        times.append(now_at_entry)
        self._diag_budget[key] = times

        if diag == "menu":
            response = self._diag_menu_text()
        elif diag == "bad_pick":
            response = DIAG_BAD_PICK_TEXT
        elif diag == "closed_notice":
            response = DIAG_CLOSED_NOTICE_TEXT
        else:
            response = await self._build_diag_answer(diag)
        await self._log_and_reply(
            database, person_id, channel, raw_text,
            f"diag_{diag}", response, success=True, rail2=False,
        )
        return response

    def _build_status_response(self) -> str:
        """Build a status response summarizing current alert state."""
        if self._alert_state == AlertState.IDLE:
            return "URA Alert Status: No active alerts. All clear."

        lines = ["URA Alert Status:"]
        if self._active_alert_data:
            data = self._active_alert_data
            lines.append(
                f"- Active: {data.get('hazard_type', 'unknown')} "
                f"in {data.get('location', 'unknown')} "
                f"({data.get('severity', '?')})"
            )
        lines.append(f"- State: {self._alert_state.value.upper()}")
        if self._alert_state == AlertState.COOLDOWN:
            mins = self._cooldown_remaining // 60
            lines.append(f"- Cooldown: {mins}min remaining")
        if self._silence_until and dt_util.utcnow() < self._silence_until:
            lines.append(
                f"- Silenced until {self._silence_until.strftime('%H:%M')}"
            )
        return "\n".join(lines)

    async def _announce_ack(
        self, person_name: str, hazard_type: str, location: str
    ) -> None:
        """Announce CRITICAL alert acknowledgment via TTS."""
        speakers = self._config.get(CONF_NM_TTS_SPEAKERS, [])
        if not speakers:
            return
        # NM-ACK-TTS-IGNORES-DISABLE-1: honour the TTS channel enable switch
        # (and its severity threshold) via the same oracle the alert path
        # uses. Acks only exist for CRITICAL alerts. No token is burned.
        if not self._channel_qualifies("tts", Severity.CRITICAL):
            return
        message = f"{hazard_type} alert acknowledged by {person_name}"
        if location:
            message += f" in {location}"
        # NM Cycle B B0: gate the ack-announce TTS emit too — it's a direct
        # tts.speak call that bypasses _send_tts's gate.
        if self._dry_run_active:
            await self._log_dry_run(
                channel="tts", target=",".join(speakers),
                title="[dry-run] ack announce", hazard_type=hazard_type,
                location=location,
            )
            return
        try:
            for speaker in speakers:
                await self.hass.services.async_call(
                    "tts", "speak",
                    {"media_player_entity_id": speaker, "message": message},
                    blocking=False,
                )
        except Exception as e:
            _LOGGER.error("TTS ack announcement failed: %s", e)

    async def _emit_perimeter_window_opened_note(
        self,
        person_id: str | None,
        window_minutes: int,
        expiry: datetime,
    ) -> None:
        """SAFEWORD-WINDOW-1 D3: emit NM note when a window opens.

        Fix-up B-LOW-2: this LOW-severity note IS DND-suppressed at
        night by design (quiet-hours gate in async_notify). That is
        intentional — the SMS reply to the operator's "duke Nh" is the
        guaranteed real-time feedback; the note is an operator-log
        breadcrumb that need not wake the household.
        """
        try:
            person = self._get_person_name(person_id) if person_id else "operator"
            await self.async_notify(
                coordinator_id="notification_manager",
                severity=Severity.LOW,
                title="Perimeter alerts silenced",
                message=(
                    f"Silenced for {window_minutes}m by {person}; "
                    f"resume at {expiry.strftime('%H:%M')}."
                ),
                hazard_type=None,
            )
        except Exception as e:  # pragma: no cover — never block on note
            _LOGGER.debug("NM: failed to emit safeword-window-opened note: %s", e)

    async def _emit_perimeter_window_resumed_note(
        self,
        expired_at: datetime,
    ) -> None:
        """SAFEWORD-WINDOW-1 D3: emit NM note when a window expires.

        Fix-up B-LOW-2: LOW-severity → DND-suppressed at night by
        design. The next perimeter alert AFTER expiry is what actually
        matters and it flows through unmuted; this note is a log-only
        breadcrumb.
        """
        try:
            await self.async_notify(
                coordinator_id="notification_manager",
                severity=Severity.LOW,
                title="Perimeter alerts resumed",
                message=(
                    f"Safeword window expired at "
                    f"{expired_at.strftime('%H:%M')}; alerts flowing normally."
                ),
                hazard_type=None,
            )
        except Exception as e:  # pragma: no cover
            _LOGGER.debug("NM: failed to emit safeword-window-resumed note: %s", e)

    async def _log_and_reply(
        self,
        database,
        person_id: str | None,
        channel: str,
        raw_text: str,
        parsed_command: str,
        response: str,
        success: bool,
        *,
        rail2: bool = True,
        send: bool = True,
    ) -> None:
        """Log inbound to DB, send reply, and update sensors.

        ``send=False``: log + sensor update only, no outbound (suppressed
        long/multi-line unknowns, NM-INBOUND-IGNORE-AGENT-PREFIX-1).

        ``rail2=False`` (diag replies only, NM-INBOUND-HOUSE-QUERIES-1
        HIGH-2): the reply neither checks nor stamps ``_last_reply_at``, so a
        diag exchange can never swallow a later ack / safe-word / silence
        confirmation (I1b). The diag budget bounds diag loops instead.
        """
        alert_id = None
        if self._active_alert_data and database:
            alert_id = await self._slot_row_id(database)

        if database:
            await database.log_inbound(
                person_id, channel, raw_text,
                parsed_command, response, alert_id, success,
            )

        # Send reply back via originating channel.
        # Echo-loop rail 2: floor between auto-reply SENDS per
        # (person, channel), scoped to the echo-capable channels only
        # (Review B B1: companion/pushover cannot self-echo — never gate
        # them). Command PROCESSING above is never gated — ack/silence
        # state mutation is complete BEFORE this point (Review A M-2
        # invariant), so at worst a confirmation TEXT is swallowed, never
        # the command's effect. Security denials are exempt (Review A
        # H-2): a repeat unauthorized attempt must never look like
        # success.
        if not send:
            pass
        elif person_id and not rail2:
            await self._send_reply(person_id, channel, response)
        elif person_id:
            key = (person_id, channel)
            now = dt_util.utcnow()
            last = self._last_reply_at.get(key)
            rate_limited = (
                channel in NM_REPLY_RATE_LIMITED_CHANNELS
                and parsed_command not in NM_REPLY_RATE_LIMIT_EXEMPT_COMMANDS
                and last is not None
                and (now - last).total_seconds() < NM_REPLY_MIN_INTERVAL_S
            )
            if rate_limited:
                _LOGGER.debug(
                    "NM: reply to %s on %s suppressed by min-interval rail",
                    person_id, channel,
                )
            else:
                self._last_reply_at[key] = now
                await self._send_reply(person_id, channel, response)

        async_dispatcher_send(self.hass, SIGNAL_NM_ENTITIES_UPDATE)

    async def _handle_describe_command(
        self, database, person_id: str | None, channel: str, raw_text: str,
        target: str,
    ) -> None:
        """D3 (plan §9.D3, Q2): one describe request. Unresolved requester
        -> nothing. Access by ``select.ura_interior_describe_access``
        (default operator only); denied -> "Not available." with no call.
        Per-requester cooldown ``INTERIOR_DESCRIBE_NM_COOLDOWN_S`` on accepted
        requests. The answer goes to the requester only, when ready."""
        from ..const import (  # noqa: PLC0415
            DEFAULT_INTERIOR_DESCRIBE_ACCESS,
            INTERIOR_DESCRIBE_ACCESS_HASS_KEY,
            INTERIOR_DESCRIBE_AFFECT_ENABLED,
            INTERIOR_DESCRIBE_NM_COOLDOWN_S,
        )
        from ..interior_vision import describe_access  # noqa: PLC0415

        def _count(key: str) -> None:
            self._inbound_by_command[key] = self._inbound_by_command.get(key, 0) + 1

        if person_id is None:
            _count("describe_unresolved_requester")
            return
        mode = self.hass.data.get(DOMAIN, {}).get(
            INTERIOR_DESCRIBE_ACCESS_HASS_KEY) or DEFAULT_INTERIOR_DESCRIBE_ACCESS
        residents = [
            p.get(CONF_NM_PERSON_ENTITY) for p in self.persons()
            if p.get(CONF_NM_PERSON_ENTITY) not in self._ls_only_ids
        ]
        allowed, include_affect = describe_access(
            mode, person_id, self._operator_person_entities(), residents,
            bool(INTERIOR_DESCRIBE_AFFECT_ENABLED),
        )
        if not allowed:
            _count("describe_denied")
            await self._log_and_reply(
                database, person_id, channel, raw_text, "describe_denied",
                "Not available.", success=False, rail2=False,
            )
            return
        now = dt_util.utcnow()
        last = self._describe_last.get(person_id)
        cooldown = float(INTERIOR_DESCRIBE_NM_COOLDOWN_S)
        if cooldown > 0 and last is not None and (now - last).total_seconds() < cooldown:
            _count("describe_cooldown")
            await self._log_and_reply(
                database, person_id, channel, raw_text, "describe_cooldown",
                f"Please wait {int(cooldown)} s before asking again.",
                success=False, rail2=False,
            )
            return
        presence = None
        cm = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
        if cm is not None:
            try:
                presence = cm.coordinators.get("presence")
            except Exception:  # noqa: BLE001
                presence = None
        if presence is None:
            await self._log_and_reply(
                database, person_id, channel, raw_text, "describe",
                "Interior vision is not running.", success=False, rail2=False,
            )
            return

        async def _reply(text: str) -> None:
            # Review A-L4: the messaging kill can flip during the call.
            if self._messaging_suppressed:
                _count("describe_reply_suppressed")
                return
            await self._send_reply(person_id, channel, text)

        immediate = presence.request_room_description(
            target, requester=person_id, reason="nm_describe",
            include_affect=include_affect, reply=_reply,
        )
        if immediate:
            _count("describe_refused")
            await self._log_and_reply(
                database, person_id, channel, raw_text, "describe", immediate,
                success=False, rail2=False,
            )
            return
        self._describe_last[person_id] = now
        _count("describe_scheduled")
        if database:
            try:
                await database.log_inbound(
                    person_id, channel, raw_text, "describe", "(describing)", None, True,
                )
            except Exception:  # noqa: BLE001
                _LOGGER.debug("NM: describe inbound row failed", exc_info=True)

    async def _send_reply(
        self, person_id: str, channel: str, message: str
    ) -> None:
        """Send a text response back via the originating channel."""
        # WhatsApp (fix-up B1): on the line the inbound arrived on (the
        # per-inbound reply line set by _process_inbound_reply; "" = main).
        persons = self.persons()
        person_cfg = next(
            (p for p in persons if p.get(CONF_NM_PERSON_ENTITY) == person_id),
            None,
        )
        if not person_cfg:
            return

        if channel == "whatsapp":
            phone = person_cfg.get(CONF_NM_PERSON_WHATSAPP_PHONE, "")
            if phone:
                await self._send_whatsapp(
                    "URA", message, phone, menu_safe=True,
                    sender_entry=_NM_WA_REPLY_LINE.get(),
                )
        elif channel == "imessage":
            handle = person_cfg.get(CONF_NM_PERSON_IMESSAGE_HANDLE, "")
            if handle:
                await self._send_imessage("URA", message, handle, menu_safe=True)
        elif channel == "pushover":
            key = person_cfg.get(CONF_NM_PERSON_PUSHOVER_KEY, "")
            device = person_cfg.get(CONF_NM_PERSON_PUSHOVER_DEVICE, "")
            if key:
                await self._send_pushover(
                    "URA", message, Severity.LOW, key, device, menu_safe=True,
                )
        elif channel == "companion":
            svc = person_cfg.get(CONF_NM_PERSON_COMPANION_SERVICE, "")
            if svc:
                await self._send_companion(
                    "URA", message, Severity.LOW, svc, menu_safe=True, reply=True,
                )

    def _get_person_name(self, person_id: str | None) -> str:
        """Get a display name for a person entity ID."""
        if not person_id:
            return "someone"
        state = self.hass.states.get(person_id)
        if state and state.attributes.get("friendly_name"):
            return state.attributes["friendly_name"]
        from ..person_ids import display_of  # noqa: PLC0415

        return display_of(person_id)  # RA9

    # =========================================================================
    # Quiet hours
    # =========================================================================

    def is_quiet_hours_active(self) -> bool:
        """Public quiet-hours predicate — sibling coordinators (e.g. the
        OptimizationCoordinator) reuse NM's single source of truth.

        Renamed from the private ``_is_quiet_hours`` so cross-coordinator
        callers don't poke at a private method. The private name is kept as
        a back-compat alias for in-NM callers.
        """
        return self._is_quiet_hours()

    def _is_quiet_hours(self) -> bool:
        """Check if we're currently in quiet hours."""
        use_house_state = self._config.get(CONF_NM_QUIET_USE_HOUSE_STATE, True)

        if use_house_state:
            coordinator_manager = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
            if coordinator_manager:
                state_str = str(coordinator_manager.house_state).lower()
                return state_str in ("sleep", "home_night")
            return False

        # Manual schedule
        start = self._config.get(CONF_NM_QUIET_MANUAL_START, "22:00")
        end = self._config.get(CONF_NM_QUIET_MANUAL_END, "07:00")
        now = dt_util.now().strftime("%H:%M")

        if start <= end:
            return start <= now <= end
        # Overnight range (e.g., 22:00 - 07:00)
        return now >= start or now <= end

    # =========================================================================
    # Deduplication
    # =========================================================================

    def _is_deduplicated(
        self,
        coordinator_id: str,
        title: str,
        location: str | None,
        severity: Severity,
    ) -> bool:
        """Check if this notification was recently sent (dedup)."""
        key = f"{coordinator_id}:{title}:{location or ''}"
        window = DEDUP_WINDOWS.get(severity, NM_DEDUP_MEDIUM)
        now = dt_util.utcnow().timestamp()

        last_sent = self._dedup_cache.get(key, 0.0)
        if now - last_sent < window:
            return True

        self._dedup_cache[key] = now

        # Prune old entries
        cutoff = now - max(DEDUP_WINDOWS.values())
        self._dedup_cache = {
            k: v for k, v in self._dedup_cache.items() if v > cutoff
        }
        return False

    # =========================================================================
    # Live config refresh
    # =========================================================================

    def _refresh_config(self) -> None:
        """Re-read config from the coordinator manager config entry.

        v3.15.3: Severity threshold changes in OptionsFlow take effect immediately
        instead of requiring a full HA restart. This prevents the scenario where
        raising severity doesn't stop in-flight low-severity alerts.
        """
        from ..const import CONF_ENTRY_TYPE, ENTRY_TYPE_COORDINATOR_MANAGER
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_COORDINATOR_MANAGER:
                new_config = {**entry.data, **entry.options}
                self._config = new_config
                # NM Cycle B B0: honor options-flow change to dry-run when
                # the Switch entity isn't the source of the toggle. Switch
                # calls set_dry_run_active() directly and wins if both set.
                if CONF_NM_DRY_RUN in new_config:
                    self._dry_run_active = bool(new_config[CONF_NM_DRY_RUN])
                # D4/B-MED-1: re-materialize if the legacy inputs changed.
                # Cheap tuple-hash — no persistence side effects.
                try:
                    self._migrate_legacy_severity_to_matrix()
                except Exception:  # noqa: BLE001
                    _LOGGER.debug(
                        "NM materialized-matrix rebuild failed on refresh",
                        exc_info=True,
                    )
                # NM-IMESSAGE-OUTBOUND-DEAD-1 (review M4): a channel turned
                # off mid-episode closes its episode.
                try:
                    self._dead_sweep_unconfigured()
                except Exception:  # noqa: BLE001
                    _LOGGER.debug("NM dead-channel sweep failed", exc_info=True)
                # NM alerts cycle 1 D6.2 / D1.4: an options change re-derives
                # (debounced) and re-checks the life-safety Repairs issue.
                try:
                    self._on_options_refreshed()
                except Exception:  # noqa: BLE001
                    _LOGGER.debug("NM options-refresh hooks failed", exc_info=True)
                return

    # =========================================================================
    # Channel qualification
    # =========================================================================

    def _channel_ready(
        self, channel: str, severity: Severity, hazard_type: str | None,
    ) -> bool:
        """Channel qualifies AND has a token (or life-safety bypass).

        NM Cycle B B3 wrapper: single site for token-bucket enforcement.
        Overflow rejections enqueue a marker + count; life-safety CRITICAL
        bypasses the bucket entirely (safety must never be rate-limited).

        NM Cycle B fix-up (2026-07-20, C-HIGH-2): Callers that fan-out
        per-person MUST hoist this call to ONE take per channel per
        notification (see `_gate_channels_for_notify`), otherwise N
        persons burn N tokens per hazard. This helper remains as the
        single-shot gate for TTS/lights and _repeat_alert.

        Coordinator-id provenance: real emitters route through
        `async_notify(coordinator_id=...)` which no longer calls this
        helper on the per-person path. Any residual call site here (TTS,
        lights, hoisted-shim in `_gate_channels_for_notify`) does not
        know the coord id at wrapper level; the caller may pass a
        specific id via `_take_channel_once`.
        """
        if not self._channel_qualifies(channel, severity):
            return False
        # NM Cycle C-2 D2: union helper — extras bypass token bucket.
        # NM alerts cycle 1 D1.1: life safety at HIGH or above is exempt.
        life_safety = (
            severity >= Severity.HIGH
            and is_life_safety_hazard(self.hass, hazard_type)
        )
        if not self._bucket_take(channel, life_safety):
            # Note: coordinator_id is unknown at this generic wrapper;
            # C-HIGH-2 hoisted callers use `_take_channel_once` with
            # the real coord id.
            self._enqueue_overflow(channel, "unknown", hazard_type)
            _LOGGER.debug(
                "NM bucket exhausted for %s — drop counted (total=%d)",
                channel, self._overflow_dropped_total,
            )
            return False
        return True

    def _take_channel_once(
        self,
        channel: str,
        severity: Severity,
        hazard_type: str | None,
        coordinator_id: str,
    ) -> bool:
        """Single-take gate with real coordinator_id provenance.

        NM Cycle B fix-up (2026-07-20, C-HIGH-2 + C-HIGH-1): hoisted
        callers must use this variant so overflow drops record the
        actual coordinator_id (not the placeholder used by the generic
        `_channel_ready` wrapper). Returns True iff the channel
        qualifies AND a token was taken (or life-safety bypass).
        """
        if not self._channel_qualifies(channel, severity):
            return False
        # NM Cycle C-2 D2: union helper — extras bypass token bucket.
        # NM alerts cycle 1 D1.1: life safety at HIGH or above is exempt.
        life_safety = (
            severity >= Severity.HIGH
            and is_life_safety_hazard(self.hass, hazard_type)
        )
        if not self._bucket_take(channel, life_safety):
            self._enqueue_overflow(channel, coordinator_id, hazard_type)
            _LOGGER.debug(
                "NM bucket exhausted for %s (coord=%s) — drop counted (total=%d)",
                channel, coordinator_id, self._overflow_dropped_total,
            )
            return False
        return True

    def _gate_channels_for_notify(
        self,
        persons: list[dict],
        severity: Severity,
        hazard_type: str | None,
        coordinator_id: str,
        force_immediate_for_security_image: bool = False,
        home_awake_security: bool = False,
    ) -> dict[str, bool]:
        """Compute per-channel fire-decision ONCE per notification.

        C-HIGH-2 fix: previously `_channel_ready` was called inside the
        per-person loop and BEFORE key/handle/pref checks, so N persons
        consumed N tokens even when only 1 was configured, and
        unconfigured / digest-pref persons still burned tokens.

        New semantics: for each per-person channel, first determine
        whether ANY person has (a) a valid handle/key/service for that
        channel AND (b) an effective delivery preference of
        IMMEDIATE. Only then take exactly ONE token.

        Dry-run gate policy (documented ruling): when dry_run is
        active we STILL evaluate the qualification check, but we do
        NOT burn tokens — otherwise the observation would distort the
        very counters we're observing. The `_send_*` helpers already
        short-circuit to `_log_dry_run` in dry-run mode.
        """
        channels = ("pushover", "companion", "whatsapp", "imessage")
        # Which key on the per-person dict identifies "configured" for each
        # channel, and which delivery-pref key gates immediate/digest.
        handle_keys = {
            "pushover":  CONF_NM_PERSON_PUSHOVER_KEY,
            "companion": CONF_NM_PERSON_COMPANION_SERVICE,
            "whatsapp":  CONF_NM_PERSON_WHATSAPP_PHONE,
            "imessage":  CONF_NM_PERSON_IMESSAGE_HANDLE,
        }
        result: dict[str, bool] = {ch: False for ch in channels}
        # NM Cycle C fix-up (2026-07-20, B-HIGH-2): only burn a token
        # for channels with ≥1 actual receiving recipient POST-mute /
        # matrix / DND intersection. Prior code burned on
        # configured+immediate alone, so a fully-muted channel or a
        # channel excluded by every recipient's routing matrix would
        # still drain a token per notification.
        for ch in channels:
            any_receiving = False
            for person_cfg in persons:
                delivery_pref = person_cfg.get(
                    CONF_NM_PERSON_DELIVERY_PREF, NM_DELIVERY_IMMEDIATE,
                )
                # NM-IMAGE-1 (rev-2): must mirror the per-person Site B
                # override so a digest-pref recipient with a security
                # image emits and reserves a token (otherwise
                # any_receiving stays False for a digest-only household
                # and Site B's transport call falls through the closed
                # channel gate).
                if (
                    severity in (Severity.CRITICAL, Severity.HIGH)
                    or force_immediate_for_security_image
                ):
                    effective_pref = NM_DELIVERY_IMMEDIATE
                else:
                    effective_pref = delivery_pref
                if effective_pref != NM_DELIVERY_IMMEDIATE:
                    continue
                if not person_cfg.get(handle_keys[ch], ""):
                    continue
                _pid = person_cfg.get(CONF_NM_PERSON_ENTITY, "")
                # Per-recipient DND — life-safety floor inside helper.
                if self._is_quiet_hours() and not self._recipient_bypasses_dnd(
                    _pid, hazard_type, severity,
                ):
                    continue
                # Per-recipient router intersection (mute + matrix +
                # override + life-safety exception). If this channel
                # would not fire for any recipient, don't burn a token.
                allowed = self._route_for_recipient(_pid, hazard_type, severity)
                # NM alerts cycle 1 D4: same one-channel cap as the loop.
                if home_awake_security:
                    allowed = self._home_awake_channels(
                        person_cfg, allowed, severity,
                    )
                if ch not in allowed:
                    continue
                any_receiving = True
                break
            if not any_receiving:
                continue
            # Channel qualifies by severity threshold? (non-consuming)
            if not self._channel_qualifies(ch, severity):
                continue
            if self._dry_run_active:
                # Dry-run: gate PASSES for observation purposes but does
                # NOT burn tokens (ruling C-HIGH-2). Log a drop-would-
                # block marker if the bucket is empty and non-life-safety
                # — makes dry-run rows reflect real production behavior.
                # NM Cycle C-2 D2: union helper — extras bypass dry-run bucket check.
                # NM alerts cycle 1 D1.1: same exemption as production.
                life_safety = (
                    severity >= Severity.HIGH
                    and is_life_safety_hazard(self.hass, hazard_type)
                )
                if not life_safety:
                    self._bucket_refill()
                    if self._bucket_tokens.get(ch, 0.0) < 1.0:
                        _LOGGER.debug(
                            "dry-run: %s bucket would block (0 tokens; coord=%s)",
                            ch, coordinator_id,
                        )
                result[ch] = True
                continue
            # Live path: take exactly one token.
            result[ch] = self._take_channel_once(
                ch, severity, hazard_type, coordinator_id,
            )
        return result

    # =========================================================================
    # NM Cycle C (2026-07-20): per-recipient router + DND-bypass + mute + audit
    # =========================================================================
    # See PLANNING_nm_cycle_c_routing_matrix.md. Invariants:
    #   C-INV-1 backward-compat: no matrix set → `_route_for_recipient`
    #     reproduces `_channel_qualifies` semantics byte-identically.
    #   C-INV-2 dry-run zero-outbound: every new codepath routes through
    #     the Cycle B dry-run-gated `_send_*` helpers — no new
    #     `hass.services.async_call`.
    #   C-INV-3 DND-bypass determinism: quiet-hours alert fires iff
    #     `severity in recipient.dnd_bypass` OR hazard ∈ NM_LIFE_SAFETY_HAZARDS.

    def _get_person_cfg(self, recipient_id: str | None) -> dict | None:
        """Return the per-person config dict for a recipient id, or None."""
        if not recipient_id:
            return None
        persons = self.persons()
        for person_cfg in persons:
            if person_cfg.get(CONF_NM_PERSON_ENTITY, "") == recipient_id:
                # NM-ROUTING-FORM-UNREAD-1 D4: the routing form saves
                # {person_id: value} at the TOP level of the options; overlay
                # it on a COPY (never the aliased options dict). Form values
                # win; inner keys stay a fallback.
                merged = dict(person_cfg)
                for key in _NM_FORM_PERSON_KEYS:
                    top = self._config.get(key)
                    if isinstance(top, dict) and recipient_id in top:
                        merged[key] = top[recipient_id]
                return merged
        return None

    def _mute_active(self, person_id: str, channel: str) -> bool:
        """True iff a mute for (person, channel) is present AND not expired.

        Expired entries pruned inline so the map self-heals.
        """
        key = (person_id, channel)
        expires = self._person_channel_mutes.get(key)
        if expires is None:
            return False
        if dt_util.utcnow() >= expires:
            # Self-heal: drop the past-expiry entry.
            self._person_channel_mutes.pop(key, None)
            return False
        return True

    async def async_mute_person_channel(
        self,
        person_id: str,
        channel: str,
        duration_minutes: int | None = None,
    ) -> None:
        """Public entry point for `nm.mute_person_channel` service.

        Validates person_id ∈ CONF_NM_PERSONS AND channel ∈ NM_CHANNELS_KNOWN.
        ``duration_minutes=0`` CLEARS an existing mute (documented kill
        semantics). ``None`` uses the operator-configured default.
        """
        person_cfg = self._get_person_cfg(person_id)
        if person_cfg is None:
            _LOGGER.warning(
                "NM mute: unknown person_id=%s (not in CONF_NM_PERSONS)",
                person_id,
            )
            return
        if channel not in NM_CHANNELS_KNOWN:
            _LOGGER.warning(
                "NM mute: unknown channel=%s (known=%s)",
                channel, sorted(NM_CHANNELS_KNOWN),
            )
            return
        # NM Cycle C fix-up (2026-07-20, D6/B-LOW-2): tts and lights are
        # RECIPIENT-LESS global channels; muting them per-person is a
        # silent no-op (the per-person mute layer only applies to
        # per-recipient sends). Reject with an explicit error so the
        # operator can pick the right knob (global severity gate).
        if channel in ("tts", "lights"):
            _LOGGER.error(
                "NM mute: channel=%r is a global channel and cannot be "
                "muted per-person (use severity gate or Alert Lights entity)",
                channel,
            )
            return
        if duration_minutes is None:
            duration_minutes = int(
                self._config.get(
                    CONF_NM_MUTE_DEFAULT_DURATION_MINUTES,
                    DEFAULT_NM_MUTE_DEFAULT_DURATION_MINUTES,
                )
            )
        try:
            duration_minutes = int(duration_minutes)
        except (TypeError, ValueError):
            _LOGGER.warning("NM mute: bad duration_minutes=%r", duration_minutes)
            return
        key = (person_id, channel)
        if duration_minutes <= 0:
            # Kill semantics: clear the mute.
            existed = self._person_channel_mutes.pop(key, None) is not None
            _LOGGER.info(
                "NM mute cleared for (person=%s, channel=%s) (existed=%s)",
                person_id, channel, existed,
            )
            async_dispatcher_send(self.hass, SIGNAL_NM_ENTITIES_UPDATE)
            return
        expires_at = dt_util.utcnow() + timedelta(minutes=duration_minutes)
        self._person_channel_mutes[key] = expires_at
        _LOGGER.info(
            "NM mute set for (person=%s, channel=%s) until %s (%d min)",
            person_id, channel, expires_at.isoformat(), duration_minutes,
        )
        async_dispatcher_send(self.hass, SIGNAL_NM_ENTITIES_UPDATE)

    def active_mutes_per_person(self) -> dict[str, list[str]]:
        """Sensor-attribute helper — muted channels grouped by person.

        Prunes past-expiry entries as a side effect (self-heal).
        """
        now = dt_util.utcnow()
        out: dict[str, list[str]] = {}
        for (pid, ch), expires in list(self._person_channel_mutes.items()):
            if expires <= now:
                self._person_channel_mutes.pop((pid, ch), None)
                continue
            out.setdefault(pid, []).append(ch)
        for pid in out:
            out[pid].sort()
        return out

    def _recipient_bypasses_dnd(
        self,
        recipient_id: str | None,
        hazard_type: str | None,
        severity: Severity,
    ) -> bool:
        """C-INV-3: does this alert bypass quiet-hours for this recipient?

        Order (deterministic — NO third condition):
          1. Life-safety hazard → always bypass (hard safety floor).
          2. severity ∈ recipient.dnd_bypass_severities → bypass.
          3. Otherwise → suppressed by DND.

        Global-recipient (recipient_id=None) branches: uses default set
        `{CRITICAL}` so back-compat with v5.26.0's CRITICAL-bypass is
        preserved for TTS/lights.
        """
        # 1. Safety floor — hard-coded, not a per-recipient knob.
        # NM Cycle C-2 D2: union helper — extras also bypass DND.
        # SAFETY-NM-REFIRE-UNWIRED-1 (Review B-MED-1): only at HIGH or above;
        # a MEDIUM/LOW leak/freeze/CO reading is held by quiet hours.
        if severity >= Severity.HIGH and is_life_safety_hazard(self.hass, hazard_type):
            return True
        # 1b. NM multi-alarm trip-wire notices (review B-MED-3).
        if severity >= Severity.HIGH and str(hazard_type or "") in NM_LS_TRIPWIRE_HAZARDS:
            return True
        # 2. Per-recipient set.
        person_cfg = self._get_person_cfg(recipient_id)
        if person_cfg is not None:
            bypass_list = person_cfg.get(
                CONF_NM_PERSON_DND_BYPASS_SEVERITIES,
                DEFAULT_NM_PERSON_DND_BYPASS_SEVERITIES,
            )
        else:
            bypass_list = DEFAULT_NM_PERSON_DND_BYPASS_SEVERITIES
        bypass_set = {str(s).upper() for s in (bypass_list or ())}
        return severity.name.upper() in bypass_set

    def _route_for_recipient(
        self,
        recipient_id: str | None,
        hazard_type: str | None,
        severity: Severity,
    ) -> set[str]:
        """Return the set of channels that should fire for this tuple.

        Layering (top-to-bottom, first hit wins for that channel):

        A. **Mute** — (recipient_id, channel) with unexpired expiry:
           excludes channel unconditionally (mute never neuters the
           life-safety floor because life-safety hazards route via TTS
           / lights, which are recipient-less, not per-person mutes).
        B. **Hazard override** — recipient's `CONF_NM_PERSON_HAZARD_OVERRIDES`
           for `(hazard_type, severity)` returns an explicit channel set.
        C. **2D matrix** — recipient's `CONF_NM_PERSON_ROUTING_MATRIX`
           for `severity` returns an explicit channel set.
        D. **Legacy fallback (C-INV-1)** — no matrix / override present:
           delegate PER-CHANNEL to `_channel_qualifies(channel, severity)`.
           This is the byte-identical backcompat path.

        Notes:
        * When `recipient_id is None` (global channels TTS/lights), only
          layers D (channel-global severity gate) applies. Mute is a
          per-person concept; overrides and matrix are per-person.
        """
        # NM alerts cycle 1 D6.4: class filter FIRST (before the
        # materialized / legacy computation and the person_cfg None return).
        # A derived life-safety-only resident routes nowhere for any other
        # hazard (union helper: extras count as life safety).
        if (
            recipient_id
            and recipient_id in self._ls_only_ids
            and not is_life_safety_hazard(self.hass, hazard_type)
        ):
            return set()
        candidate_channels: tuple[str, ...] = tuple(sorted(NM_CHANNELS_KNOWN))
        person_cfg = self._get_person_cfg(recipient_id)

        # Life-safety exception (fix-up ruling 2026-07-20): for
        # NM_LIFE_SAFETY_HAZARDS, mutes and per-recipient DND do NOT
        # suppress messaging channels on initial or repeat sends. An
        # explicit hazard-override / matrix still applies (operator
        # intent is authoritative routing, not a snooze). This mirrors
        # `_recipient_bypasses_dnd`'s safety floor.
        # NM Cycle C-2 D2: union helper — extras bypass mute in router.
        # Review B-MED-1: the mute bypass needs severity >= HIGH.
        life_safety = (
            severity >= Severity.HIGH
            and is_life_safety_hazard(self.hass, hazard_type)
        )

        # D. Legacy fallback — the byte-identical oracle path. For legacy
        # (no matrix/override) *materialized* matrix lookup: prefer the
        # coordinator-owned materialization over person_cfg so live
        # options changes take effect (see `_materialized_matrix`).
        materialized = self._materialized_matrix.get(recipient_id or "")
        if materialized is not None:
            sev_key = severity.name.upper()
            per_sev = materialized.get(sev_key) or {}
            legacy: set[str] = {
                ch for ch, allowed in per_sev.items()
                if ch in NM_CHANNELS_KNOWN and bool(allowed)
            }
        else:
            legacy = {
                ch for ch in candidate_channels
                if self._channel_qualifies(ch, severity)
            }

        # If recipient not resolved (e.g., TTS/lights global emit),
        # skip mute + matrix + override layers. Backcompat path only.
        if person_cfg is None:
            return legacy

        # A. Mute — exclude explicitly muted channels from the final set.
        # Life-safety hazards skip mutes entirely.
        if life_safety:
            muted_channels: set[str] = set()
        else:
            muted_channels = {
                ch for ch in candidate_channels
                if self._mute_active(recipient_id, ch)
            }

        # B. Hazard override wins over 2D matrix if both are set.
        hazard_overrides = person_cfg.get(CONF_NM_PERSON_HAZARD_OVERRIDES) or {}
        haz_key = (hazard_type or "").lower()
        sev_key = severity.name.upper()
        # C-INV-1 self-check: the router must not silently fall through
        # on empty containers. `override_hit` / `matrix_hit` flags let
        # callers audit which branch fired.
        override_hit: dict | None = None
        if isinstance(hazard_overrides, dict) and haz_key:
            per_haz = hazard_overrides.get(haz_key)
            if isinstance(per_haz, dict):
                per_sev = per_haz.get(sev_key)
                if isinstance(per_sev, dict):
                    override_hit = per_sev

        if override_hit is not None:
            fired = {
                ch for ch, allowed in override_hit.items()
                if ch in NM_CHANNELS_KNOWN and bool(allowed)
            }
            return fired - muted_channels

        # C. 2D matrix.
        matrix = person_cfg.get(CONF_NM_PERSON_ROUTING_MATRIX) or {}
        if isinstance(matrix, dict) and matrix:
            per_sev = matrix.get(sev_key)
            if isinstance(per_sev, dict):
                fired = {
                    ch for ch, allowed in per_sev.items()
                    if ch in NM_CHANNELS_KNOWN and bool(allowed)
                }
                return fired - muted_channels

        # D. Legacy fallback minus mutes.
        return legacy - muted_channels

    def _route_branch_label(
        self,
        person_cfg: dict,
        hazard_type: str | None,
        severity: Severity,
    ) -> str:
        """Thin wrapper — single source of truth is `_route_for_recipient`.

        A-MED-1 fix-up: prior duplicate logic drifted from the router.
        Now delegates via a routing decision to guarantee the audit row
        matches the actual routing branch. A partial matrix with no row
        for this severity is `legacy_fallback`, because that is the set
        the router uses (NM alerts cycle 1 review D-MED-1).
        """
        pid = person_cfg.get(CONF_NM_PERSON_ENTITY, "") if person_cfg else ""
        # NM alerts cycle 1 D6.4: same class-filter test, first.
        if (
            pid
            and pid in self._ls_only_ids
            and not is_life_safety_hazard(self.hass, hazard_type)
        ):
            return "class_filter"
        overrides = person_cfg.get(CONF_NM_PERSON_HAZARD_OVERRIDES) or {}
        haz_key = (hazard_type or "").lower()
        sev_key = severity.name.upper()
        if isinstance(overrides, dict) and haz_key:
            per_haz = overrides.get(haz_key)
            if isinstance(per_haz, dict) and isinstance(per_haz.get(sev_key), dict):
                return "hazard_override"
        matrix = person_cfg.get(CONF_NM_PERSON_ROUTING_MATRIX) or {}
        # NM alerts cycle 1 review D-MED-1: a partial matrix with no row
        # for this severity routes through the router's LEGACY set
        # (`_route_for_recipient` step D), so it is labelled
        # `legacy_fallback`. The label is a policy input (floor fallback,
        # digest fallback, V3(b)) and must match the set actually used.
        if (
            isinstance(matrix, dict)
            and matrix
            and isinstance(matrix.get(sev_key), dict)
        ):
            return "matrix_default"
        _ = pid  # reserved for future audit hooks
        return "legacy_fallback"

    def _legacy_matrix_key(self) -> tuple:
        """Cheap hash of the inputs that decide legacy-fallback semantics.

        Rebuilt whenever severity thresholds / enabled channels / persons
        list changes — the coordinator-owned matrix must follow live
        options changes (fix-up D4/B-MED-1 — kill the process-lifetime
        latch that froze routing to the boot-time snapshot).
        """
        from ..const import (
            CONF_NM_PUSHOVER_ENABLED, CONF_NM_PUSHOVER_SEVERITY,
            CONF_NM_COMPANION_ENABLED, CONF_NM_COMPANION_SEVERITY,
            CONF_NM_WHATSAPP_ENABLED, CONF_NM_WHATSAPP_SEVERITY,
            CONF_NM_IMESSAGE_ENABLED, CONF_NM_IMESSAGE_SEVERITY,
            CONF_NM_TTS_ENABLED, CONF_NM_TTS_SEVERITY,
            CONF_NM_LIGHTS_ENABLED, CONF_NM_LIGHTS_SEVERITY,
        )
        cfg = self._config
        persons = self.persons()
        person_ids = tuple(
            p.get(CONF_NM_PERSON_ENTITY, "") for p in persons
        )
        return (
            self._channel_enabled("pushover"),
            str(cfg.get(CONF_NM_PUSHOVER_SEVERITY, "")),
            self._channel_enabled("companion"),
            str(cfg.get(CONF_NM_COMPANION_SEVERITY, "")),
            self._channel_enabled("whatsapp"),
            str(cfg.get(CONF_NM_WHATSAPP_SEVERITY, "")),
            self._channel_enabled("imessage"),
            str(cfg.get(CONF_NM_IMESSAGE_SEVERITY, "")),
            self._channel_enabled("tts"),
            str(cfg.get(CONF_NM_TTS_SEVERITY, "")),
            self._channel_enabled("lights"),
            str(cfg.get(CONF_NM_LIGHTS_SEVERITY, "")),
            person_ids,
            # NM alerts cycle 1 D6.2: a re-derive (e.g. the owner installs
            # the phone app) must re-materialize.
            self._derive_generation,
            # D4 (LOW-8): a form save of any per-person routing key must
            # re-materialize (a form-saved matrix stops materialization).
            repr(cfg.get(CONF_NM_PERSON_ROUTING_MATRIX)),
            repr(cfg.get(CONF_NM_PERSON_HAZARD_OVERRIDES)),
            repr(cfg.get(CONF_NM_PERSON_DND_BYPASS_SEVERITIES)),
        )

    def _migrate_legacy_severity_to_matrix(self) -> None:
        """Materialize legacy severity gates into a coord-owned matrix.

        Fix-up ruling (2026-07-20, D4/B-MED-1): does NOT mutate
        `person_cfg` (which is aliased into `entry.data/options` and
        would silently freeze routing against live options changes).
        Instead, writes into `self._materialized_matrix` keyed by
        person_id.

        Idempotent + change-detecting: recomputes only when the hash of
        the legacy inputs (`_legacy_matrix_key`) changed since the last
        run. Kill switch = clearing `self._materialized_matrix` forces
        a rebuild on next call.

        Migration self-check (C-5): after build, asserts each person's
        matrix is non-empty and covers all 4 severities × all
        NM_CHANNELS_KNOWN. Missing keys log at WARNING (safety-visible
        breakage of the byte-identical backcompat guarantee).
        """
        key = self._legacy_matrix_key()
        if key == self._materialized_matrix_key and self._materialized_matrix:
            return
        persons = self.persons()
        new_materialized: dict[str, dict[str, dict[str, bool]]] = {}
        expected_channels = frozenset(NM_CHANNELS_KNOWN)
        expected_severities = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
        for person_cfg in persons:
            pid = person_cfg.get(CONF_NM_PERSON_ENTITY, "")
            if not pid:
                continue
            if (self._get_person_cfg(pid) or person_cfg).get(
                CONF_NM_PERSON_ROUTING_MATRIX
            ):
                # Explicit operator-authored matrix — never overwrite
                # (per-person router already consults person_cfg first).
                continue
            matrix: dict[str, dict[str, bool]] = {}
            for sev in (Severity.LOW, Severity.MEDIUM, Severity.HIGH, Severity.CRITICAL):
                per_sev: dict[str, bool] = {}
                for ch in sorted(NM_CHANNELS_KNOWN):
                    per_sev[ch] = self._channel_qualifies(ch, sev)
                matrix[sev.name.upper()] = per_sev
            # C-5 self-check.
            missing_sev = [s for s in expected_severities if s not in matrix]
            missing_ch = [
                (s, ch) for s in expected_severities
                for ch in expected_channels
                if ch not in (matrix.get(s) or {})
            ]
            if missing_sev or missing_ch:
                _LOGGER.warning(
                    "NM materialized-matrix self-check FAILED for %s "
                    "(missing_sev=%s missing_ch=%s) — backcompat may be broken",
                    pid, missing_sev, missing_ch[:6],
                )
            new_materialized[pid] = matrix
        self._materialized_matrix = new_materialized
        self._materialized_matrix_key = key
        _LOGGER.info(
            "NM Cycle C: matrix materialized (persons=%d)", len(new_materialized),
        )

    # =========================================================================
    # NM alerts cycle 1: delivery-decision helpers (D1, D2, D4)
    # =========================================================================

    def _v1_explicit_stop(
        self, person_cfg: dict[str, Any], hazard_type: str | None,
        severity: Severity,
    ) -> bool:
        """Review D-LOW-2 (INV-EXPLICIT): the quiet-hours hold skips a
        recipient whose saved override / matrix row / class filter routes
        this alert nowhere, or whose mutes cover every summary channel.
        An empty LEGACY set (floors) is not a stop: it is held."""
        pid = person_cfg.get(CONF_NM_PERSON_ENTITY, "")
        if self._route_for_recipient(pid, hazard_type, severity):
            return False
        if self._route_branch_label(person_cfg, hazard_type, severity) != (
            "legacy_fallback"
        ):
            return True
        chs = (
            person_cfg.get(CONF_NM_PERSON_DIGEST_CHANNELS)
            or sorted(NM_CHANNELS_KNOWN)
        )
        return all(self._mute_active(pid, ch) for ch in chs)

    def _v1_quiet_suppress(
        self,
        hazard_type: str | None,
        severity: Severity,
        force_immediate_for_security_image: bool,
    ) -> bool:
        """The V1 quiet-hours early-return predicate (unchanged semantics).

        True when quiet hours are on and no recipient would take this alert
        now: no global bypass, no per-recipient bypass, no digest-pref
        recipient for a sub-HIGH alert, and not a security-image emit.
        """
        if not self._is_quiet_hours():
            return False
        global_bypass = self._recipient_bypasses_dnd(
            None, hazard_type, severity,
        )
        if global_bypass:
            return False
        for _pcfg in self.persons():
            _pid = _pcfg.get(CONF_NM_PERSON_ENTITY, "")
            if self._recipient_bypasses_dnd(_pid, hazard_type, severity):
                return False
            # v5.36.1 FIX 1: a digest-pref recipient with a sub-HIGH alert
            # during DND reaches the per-recipient fan-out (row queued).
            if severity not in (Severity.CRITICAL, Severity.HIGH):
                if _pcfg.get(
                    CONF_NM_PERSON_DELIVERY_PREF, NM_DELIVERY_IMMEDIATE,
                ) == NM_DELIVERY_DIGEST:
                    return False
        # NM-IMAGE-1 (rev-2 HIGH-1): a security-image emit is never dropped
        # here; the per-person loop decides.
        if force_immediate_for_security_image:
            return False
        return True

    async def _queue_summary_row(
        self,
        person_cfg: dict[str, Any],
        coordinator_id: str,
        severity: Severity,
        title: str,
        message: str,
        hazard_type: str | None,
        location: str | None,
        queued: set[str],
        *,
        matrix_branch: str = "dnd",
        dnd_bypass_applied: bool = False,
        repeat_round: bool = False,
    ) -> bool:
        """D2: hold one alert for one recipient's next summary.

        Writes the channel-agnostic fallback row (``dry_run`` = current
        state) plus ONE audit row ``bucket_outcome=held_for_summary`` and
        returns True. Guards return False without writing (never raise):
        life safety at HIGH+, a life-safety-only recipient, a STORED
        ``delivery_pref=off``, a repeat round, an already-queued recipient
        (INV-ONE-PER-EVENT), or no database.
        """
        person_id = person_cfg.get(CONF_NM_PERSON_ENTITY, "")
        if not NM_HOLD_FOR_SUMMARY_ENABLED:
            return False
        if (
            severity >= Severity.HIGH
            and is_life_safety_hazard(self.hass, hazard_type)
        ):
            _LOGGER.debug("NM hold refused: life safety %s", hazard_type)
            return False
        if person_id in self._ls_only_ids:
            _LOGGER.debug("NM hold refused: %s is life-safety only", person_id)
            return False
        if person_cfg.get(CONF_NM_PERSON_DELIVERY_PREF) == NM_DELIVERY_OFF:
            _LOGGER.debug("NM hold refused: %s stored pref off", person_id)
            return False
        if repeat_round:
            _LOGGER.debug("NM hold refused: repeat round")
            return False
        if person_id in queued:
            _LOGGER.debug("NM hold refused: %s already queued", person_id)
            return False
        database = self.hass.data.get(DOMAIN, {}).get("database")
        if not database:
            _LOGGER.debug("NM hold refused: no database")
            return False
        _dry = 1 if self._dry_run_active else 0
        try:
            await database.log_notification(
                coordinator_id, severity.name, title, message,
                hazard_type, location, person_id,
                NM_DIGEST_FALLBACK_CHANNEL, 0, dry_run=_dry,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("NM held row write failed (swallowed)", exc_info=True)
            return False
        queued.add(person_id)
        try:
            await self._emit_audit_row(
                coordinator_id=coordinator_id,
                severity=severity,
                title=title,
                hazard_type=hazard_type,
                location=location,
                recipient_id=person_id,
                channel=NM_DIGEST_FALLBACK_CHANNEL,
                route_reason=NM_BUCKET_HELD_FOR_SUMMARY,
                dnd_bypass_applied=dnd_bypass_applied,
                bucket_outcome=NM_BUCKET_HELD_FOR_SUMMARY,
                matrix_branch=matrix_branch,
                delivered=0,
                dry_run=_dry,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("NM held audit write failed (swallowed)", exc_info=True)
        # Trip-wire check off the hot path (rate-limited inside; HA-tracked
        # task so it is cancelled with the loop, never re-entrant here).
        if NM_HELD_ROW_MAX_AGE_H > 0:
            _last = self._held_tripwire_checked_at
            if _last is None or (
                dt_util.utcnow() - _last
            ) >= timedelta(hours=1):
                try:
                    self.hass.async_create_task(self._check_held_tripwire())
                except Exception:  # noqa: BLE001
                    _LOGGER.debug("NM trip-wire schedule failed", exc_info=True)
        return True

    async def _check_held_tripwire(self, *, force: bool = False) -> None:
        """D2.7: stuck signal when a held row outlives NM_HELD_ROW_MAX_AGE_H.

        Bounded to one DB count per hour (or forced from `_fire_digest`).
        """
        if NM_HELD_ROW_MAX_AGE_H <= 0 or not NM_HOLD_FOR_SUMMARY_ENABLED:
            return
        now = dt_util.utcnow()
        last = self._held_tripwire_checked_at
        if not force and last is not None and (now - last) < timedelta(hours=1):
            return
        self._held_tripwire_checked_at = now
        database = self.hass.data.get(DOMAIN, {}).get("database")
        counter = getattr(database, "count_held_unsummarised_before", None)
        if counter is None:
            return
        try:
            cutoff = (now - timedelta(hours=NM_HELD_ROW_MAX_AGE_H)).isoformat()
            # Review A-MED-2: scoped to the CURRENT recipients (rows of a
            # removed recipient never page; no drain is written).
            _pids = [
                p.get(CONF_NM_PERSON_ENTITY, "") for p in self.persons()
                if p.get(CONF_NM_PERSON_ENTITY, "")
                and p.get(CONF_NM_PERSON_ENTITY, "") not in self._ls_only_ids
            ]
            if not _pids:
                return
            stale = int(await counter(
                NM_DIGEST_FALLBACK_CHANNEL, cutoff, person_ids=_pids,
            ) or 0)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("NM held trip-wire count failed", exc_info=True)
            return
        try:
            from . import _stuck_signal_nm  # noqa: PLC0415

            if stale > 0:
                await _stuck_signal_nm.fire_stuck_signal(
                    self.hass, NM_HELD_STUCK_KIND, (),
                    f"{stale} held alert(s) older than "
                    f"{NM_HELD_ROW_MAX_AGE_H} h were never summarised",
                    remedy="Check the summary channel (companion / WhatsApp).",
                    # Review B-F1: HIGH, like the no-route trip-wire, so it is
                    # not itself held into the summary it reports on.
                    severity="HIGH",
                )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("NM held trip-wire signal failed", exc_info=True)

    def _is_home_awake_security(self, hazard_type: str | None) -> bool:
        """D4: security hazard, not life safety, house home-and-awake."""
        if not NM_HOME_AWAKE_STATES:
            return False
        if hazard_type not in NM_SECURITY_HAZARDS:
            return False
        if is_life_safety_hazard(self.hass, hazard_type):
            return False
        return self._panel_house_state() in NM_HOME_AWAKE_STATES

    def _home_awake_channels(
        self, person_cfg: dict[str, Any], allowed: set[str],
        severity: Severity,
    ) -> set[str]:
        """D4: replace a non-empty channel set with ONE push channel.

        The first of NM_HOME_AWAKE_PUSH_ORDER that is enabled and has a
        handle for this recipient; empty when none qualifies (V3(a) then
        holds the alert). An empty router set (explicit stop / floors)
        stays empty. Empty push order = quiet form without the cap.
        """
        if not NM_HOME_AWAKE_PUSH_ORDER:
            return allowed
        if not allowed:
            return set()
        for ch in NM_HOME_AWAKE_PUSH_ORDER:
            # Review A-MED-1: the channel must also qualify for this
            # severity (its floor); none qualifying -> empty -> V3 holds.
            if (
                self._channel_enabled(ch)
                and person_cfg.get(_NM_HANDLE_KEYS.get(ch, ""), "")
                and self._channel_qualifies(ch, severity)
            ):
                return {ch}
        return set()

    async def _send_on_channel(
        self,
        channel: str,
        person_cfg: dict[str, Any],
        title: str,
        message: str,
        message_with_dict: str,
        severity: Severity,
        *,
        snapshot_url: str | None,
        snapshot_path: str | None,
        companion_actions: list[dict[str, Any]] | None,
    ) -> bool:
        handle = person_cfg.get(_NM_HANDLE_KEYS.get(channel, ""), "")
        if not handle:
            return False
        if channel == "companion":
            return bool(await self._send_companion(
                title, message, severity, handle,
                is_critical=(severity == Severity.CRITICAL),
                snapshot_url=snapshot_url, snapshot_path=snapshot_path,
                extra_actions=companion_actions,
            ))
        if channel == "pushover":
            return bool(await self._send_pushover(
                title, message_with_dict, severity, handle,
                person_cfg.get(CONF_NM_PERSON_PUSHOVER_DEVICE, ""),
                snapshot_url=snapshot_url, snapshot_path=snapshot_path,
            ))
        if channel == "whatsapp":
            # LS floor fallback only: exempt from the line rate cap.
            return bool(await self._send_whatsapp(
                title, message_with_dict, handle,
                snapshot_url=snapshot_url, snapshot_path=snapshot_path,
                life_safety=True,
            ))
        if channel == "imessage":
            return bool(await self._send_imessage(
                title, message_with_dict, handle,
                snapshot_url=snapshot_url, snapshot_path=snapshot_path,
            ))
        return False

    async def _ls_floor_fallback_send(
        self,
        person_cfg: dict[str, Any],
        title: str,
        message: str,
        message_with_dict: str,
        severity: Severity,
        *,
        snapshot_url: str | None,
        snapshot_path: str | None,
        companion_actions: list[dict[str, Any]] | None,
        exclude: set[str] | frozenset[str] = frozenset(),
    ) -> str | None:
        """D1.3: first enabled channel with a handle, outside the gate.

        Takes no rate-limiter token and skips `_channel_qualifies`. Returns
        the channel that sent, or None.
        """
        for ch in NM_LS_FLOOR_FALLBACK_ORDER:
            if ch in exclude:
                continue
            if not self._channel_enabled(ch):
                continue
            if not person_cfg.get(_NM_HANDLE_KEYS.get(ch, ""), ""):
                continue
            if await self._send_on_channel(
                ch, person_cfg, title, message, message_with_dict, severity,
                snapshot_url=snapshot_url, snapshot_path=snapshot_path,
                companion_actions=companion_actions,
            ):
                return ch
        return None

    async def _ls_owner_fallback(
        self,
        coordinator_id: str,
        severity: Severity,
        title: str,
        message: str,
        hazard_type: str | None,
        location: str | None,
        *,
        snapshot_url: str | None,
        snapshot_path: str | None,
        companion_actions: list[dict[str, Any]] | None,
        row_ack: int,
    ) -> str | None:
        """D1.4 (INV-LS-OWNER): send to the owner's derived phone service.

        Raises the Repairs issue + WARNING on every use. For a CRITICAL the
        owner joins the active episode (repeat loop + ack allowlist).
        """
        owner_cfg, owner_person, status = await self._resolve_owner_cfg()
        _LOGGER.warning(
            "NM: life-safety alert '%s' (%s) reached no recipient channel; "
            "owner fallback -> %s (%s)",
            title, hazard_type, owner_person or "unresolved owner", status,
        )
        if owner_cfg is None:
            self._raise_ls_owner_issue(
                f"the owner has no phone app ({status})"
                if owner_person else "the owner has no person entry"
            )
            return None
        self._raise_ls_owner_issue(
            "life-safety alerts reached no configured recipient; the owner's "
            "phone was used"
        )
        svc = owner_cfg.get(CONF_NM_PERSON_COMPANION_SERVICE, "")
        ok = bool(await self._send_companion(
            title, message, severity, svc,
            is_critical=(severity == Severity.CRITICAL),
            snapshot_url=snapshot_url, snapshot_path=snapshot_path,
            extra_actions=companion_actions,
        ))
        database = self.hass.data.get(DOMAIN, {}).get("database")
        if database:
            try:
                await database.log_notification(
                    coordinator_id, severity.name, title, message,
                    hazard_type, location, owner_person, "companion",
                    1 if ok else NM_DELIVERED_FAILED, acknowledged=row_ack,
                    dry_run=1 if self._dry_run_active else 0,
                )
                await self._emit_audit_row(
                    coordinator_id=coordinator_id,
                    severity=severity,
                    title=title,
                    hazard_type=hazard_type,
                    location=location,
                    recipient_id=owner_person,
                    channel="companion" if ok else None,
                    route_reason=NM_ROUTE_REASON_LS_OWNER_FALLBACK,
                    dnd_bypass_applied=False,
                    bucket_outcome=(
                        "accepted" if ok else NM_BUCKET_NO_CHANNEL_FIRED
                    ),
                    matrix_branch=NM_ROUTE_REASON_LS_OWNER_FALLBACK,
                    delivered=1 if ok else 0,
                    dry_run=1 if self._dry_run_active else 0,
                    acknowledged=row_ack,
                )
            except Exception:  # noqa: BLE001
                _LOGGER.debug("NM owner fallback rows failed", exc_info=True)
        if severity == Severity.CRITICAL and owner_person:
            self._ls_owner_fallback_ids.add(owner_person)
            self._ls_owner_fallback_cfgs[owner_person] = dict(owner_cfg)
        return "companion" if ok else None

    async def _restore_ls_owner_membership(self, hazard_type: str | None) -> None:
        """Review B-F2: recompute owner-fallback membership for a restored
        life-safety slot (memory-only state is empty after a restart)."""
        try:
            if not NM_LS_OWNER_FALLBACK_ENABLED:
                return
            if not is_life_safety_hazard(self.hass, hazard_type):
                return
            if self._has_ls_route():
                return
            owner_cfg, owner_person, _status = await self._resolve_owner_cfg()
            if owner_cfg is None or not owner_person:
                return
            self._ls_owner_fallback_ids.add(owner_person)
            self._ls_owner_fallback_cfgs[owner_person] = dict(owner_cfg)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("NM owner membership restore failed", exc_info=True)

    def _clear_ls_owner_episode(self) -> None:
        """D1.4: the owner's episode membership ends on ack (and boot)."""
        self._ls_owner_fallback_ids.clear()
        self._ls_owner_fallback_cfgs.clear()

    async def _emit_audit_row(
        self,
        *,
        coordinator_id: str,
        severity: Severity,
        title: str,
        hazard_type: str | None,
        location: str | None,
        recipient_id: str | None,
        channel: str | None,
        route_reason: str,
        dnd_bypass_applied: bool,
        bucket_outcome: str,
        matrix_branch: str,
        delivered: int,
        dry_run: int,
        acknowledged: int = 0,
        routing_hole: bool = True,
    ) -> None:
        """C2: write a single audit row via the extended `log_notification`.

        Write-volume safe: called ONLY on routing decisions that emit or
        are dry-run-logged. Idle ticks emit zero rows.

        NM Cycle C-2 fix-up (M-B1): also append to the in-RAM
        `_routing_audit_log` ring (maxlen=10) that feeds the D4 audit
        card via the `nm_routing_audit_recent` attribute on
        `sensor.ura_notification_manager_notification_diagnostics`. This
        is a RAM-only side effect — no additional DB writes.
        """
        try:
            self._routing_audit_log.append({
                "at": dt_util.utcnow().isoformat(),
                "coordinator_id": coordinator_id,
                "severity": (
                    getattr(severity, "name", None) or str(severity)
                ),
                "hazard": hazard_type,
                "location": location,
                "person": recipient_id,
                "channel": channel,
                "route_reason": route_reason,
                "dnd_bypass_applied": bool(dnd_bypass_applied),
                "bucket_outcome": bucket_outcome,
                "matrix_branch": matrix_branch,
                "delivered": int(delivered),
                "dry_run": int(dry_run),
            })
        except Exception:  # noqa: BLE001
            _LOGGER.debug("NM audit ring append failed (swallowed)", exc_info=True)
        if (
            bucket_outcome == NM_BUCKET_NO_CHANNEL_FIRED
            and routing_hole
            and not dry_run
        ):
            self._no_route_count += 1
            # Trip-wire scope = MEDIUM+ (audit proposal (c)); LOW holes
            # still count toward delivery_rate. Compared by integer VALUE,
            # not class identity: isinstance() mis-scoped a LOW whose
            # Severity class came from a re-imported base module. A value
            # that is not int-like fails open into the trip-wire.
            try:
                _sev_val = int(severity)
            except (TypeError, ValueError):
                _sev_val = int(Severity.MEDIUM)
            if _sev_val >= int(Severity.MEDIUM):
                self._no_route_times.append(dt_util.utcnow())
        try:
            database = self.hass.data.get(DOMAIN, {}).get("database")
            if database is None:
                return
            await database.log_notification(
                coordinator_id=coordinator_id,
                severity=getattr(severity, "name", None) or str(severity),
                title=title,
                message="[audit]",
                hazard_type=hazard_type,
                location=location,
                person_id=recipient_id,
                channel=channel,
                delivered=delivered,
                dry_run=dry_run,
                recipient_id=recipient_id,
                route_reason=route_reason,
                dnd_bypass_applied=1 if dnd_bypass_applied else 0,
                bucket_outcome=bucket_outcome,
                matrix_branch=matrix_branch,
                acknowledged=int(acknowledged),
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("NM audit row write failed (swallowed)", exc_info=True)

    def _channel_qualifies(self, channel: str, severity: Severity) -> bool:
        """Check if a channel should fire for a given severity.

        NM Cycle C: kept as the DEPRECATED oracle for C-INV-1 backcompat.
        The router (`_route_for_recipient`) delegates to this method for
        the no-matrix / no-override fallback path so byte-identity holds
        by construction. Slated for removal one deploy after C1 lives.
        """
        channel_config = {
            "pushover": (CONF_NM_PUSHOVER_ENABLED, CONF_NM_PUSHOVER_SEVERITY, DEFAULT_NM_PUSHOVER_SEVERITY),
            "companion": (CONF_NM_COMPANION_ENABLED, CONF_NM_COMPANION_SEVERITY, DEFAULT_NM_COMPANION_SEVERITY),
            "whatsapp": (CONF_NM_WHATSAPP_ENABLED, CONF_NM_WHATSAPP_SEVERITY, DEFAULT_NM_WHATSAPP_SEVERITY),
            "imessage": (CONF_NM_IMESSAGE_ENABLED, CONF_NM_IMESSAGE_SEVERITY, DEFAULT_NM_IMESSAGE_SEVERITY),
            "tts": (CONF_NM_TTS_ENABLED, CONF_NM_TTS_SEVERITY, DEFAULT_NM_TTS_SEVERITY),
            "lights": (CONF_NM_LIGHTS_ENABLED, CONF_NM_LIGHTS_SEVERITY, DEFAULT_NM_LIGHTS_SEVERITY),
        }

        conf = channel_config.get(channel)
        if not conf:
            return False

        enabled_key, severity_key, default_severity = conf
        # NM alerts cycle 1 D6.3: stored value when present, else derived.
        if not self._channel_enabled(channel):
            return False

        threshold_str = self._config.get(severity_key, default_severity)
        threshold = SEVERITY_MAP.get(threshold_str, Severity.MEDIUM)
        return severity >= threshold

    # =========================================================================
    # Digest
    # =========================================================================

    def _setup_digest_timers(self) -> None:
        """Set up daily digest delivery timers for each person.

        NM alerts cycle 1 D2.6 (V5): with NM_HOLD_FOR_SUMMARY_ENABLED every
        recipient except a life-safety-only resident gets a morning timer
        (stored morning time, else NM_HELD_SUMMARY_DEFAULT_TIME); a
        non-digest recipient's summary carries held rows only and is
        silent when nothing is held. Kill switch: digest-pref only.
        """
        persons = self.persons()
        _ls_only = self._ls_only_ids
        # NM-REPEAT-SCHEDULE-GENTLE-1 (2.8): the ids that ACTUALLY got a
        # summary timer (an unparseable time warns, skips, and is not here).
        self._summary_timer_ids = set()
        for person_cfg in persons:
            delivery_pref = person_cfg.get(CONF_NM_PERSON_DELIVERY_PREF, NM_DELIVERY_IMMEDIATE)
            person_id = person_cfg.get(CONF_NM_PERSON_ENTITY, "")
            if person_id in _ls_only:
                continue
            if delivery_pref != NM_DELIVERY_DIGEST:
                if not NM_HOLD_FOR_SUMMARY_ENABLED:
                    continue
                _held_time = person_cfg.get(
                    CONF_NM_PERSON_DIGEST_MORNING, NM_HELD_SUMMARY_DEFAULT_TIME,
                ) or NM_HELD_SUMMARY_DEFAULT_TIME
                try:
                    parsed = _parse_hhmm(_held_time)
                    if parsed is None:
                        raise ValueError(_held_time)
                    hour, minute = parsed
                    self._digest_unsubs.append(async_track_time_change(
                        self.hass,
                        partial(self._fire_digest, person_id, person_cfg),
                        hour=hour,
                        minute=minute,
                        second=0,
                    ))
                    if person_id:
                        self._summary_timer_ids.add(person_id)
                except (ValueError, AttributeError):
                    _LOGGER.warning("Invalid held-summary time: %s", _held_time)
                continue

            # Morning digest
            morning_time = person_cfg.get(CONF_NM_PERSON_DIGEST_MORNING, "08:00")
            try:
                # HA TimeSelector stores "HH:MM:SS"; _parse_hhmm accepts both
                # (NM-DIGEST-TIME-HHMMSS-1). None -> ValueError -> warn + skip.
                parsed = _parse_hhmm(morning_time)
                if parsed is None:
                    raise ValueError(morning_time)
                hour, minute = parsed
                # Pass partial-bound coroutine function directly. The previous
                # lambda + async_create_task pattern fired HA's frame helper
                # warning "calls async_create_task from a thread other than the
                # event loop, which may cause crash or data corruption" and
                # left the coroutine never-awaited (verified 2026-05-26).
                unsub = async_track_time_change(
                    self.hass,
                    partial(self._fire_digest, person_id, person_cfg),
                    hour=hour,
                    minute=minute,
                    second=0,
                )
                self._digest_unsubs.append(unsub)
                if person_id:
                    self._summary_timer_ids.add(person_id)
            except (ValueError, AttributeError):
                _LOGGER.warning("Invalid morning digest time: %s", morning_time)

            # Evening digest (optional)
            if person_cfg.get(CONF_NM_PERSON_DIGEST_EVENING_ENABLED, False):
                evening_time = person_cfg.get(CONF_NM_PERSON_DIGEST_EVENING, "18:00")
                try:
                    # HA TimeSelector stores "HH:MM:SS"; _parse_hhmm accepts both
                    # (NM-DIGEST-TIME-HHMMSS-1). None -> ValueError -> warn + skip.
                    parsed = _parse_hhmm(evening_time)
                    if parsed is None:
                        raise ValueError(evening_time)
                    hour, minute = parsed
                    # Pass partial-bound coroutine directly — see morning-digest
                    # block above for rationale (frame-helper warning + never-
                    # awaited coroutine bug).
                    unsub = async_track_time_change(
                        self.hass,
                        partial(self._fire_digest, person_id, person_cfg),
                        hour=hour,
                        minute=minute,
                        second=0,
                    )
                    self._digest_unsubs.append(unsub)
                    if person_id:
                        self._summary_timer_ids.add(person_id)
                except (ValueError, AttributeError):
                    _LOGGER.warning("Invalid evening digest time: %s", evening_time)

    async def _fire_digest(
        self,
        person_id: str,
        person_cfg: dict[str, Any],
        _now=None,
    ) -> None:
        """Deliver the daily digest for a person.

        `_now` parameter accepts the datetime passed by HA's
        async_track_time_change scheduler when called as the timer callback.
        Default None for direct in-process invocation.
        """
        database = self.hass.data.get(DOMAIN, {}).get("database")
        if not database:
            return

        # NM-REPEAT-SCHEDULE-GENTLE-1 (2.8): "still unacknowledged" line.
        ls_line = await self._ls_unacked_summary_lines(person_id)
        # NM alerts cycle 1 D2.6: a recipient whose stored pref is not
        # digest gets a held-rows-only summary (silent when nothing held).
        if (
            NM_HOLD_FOR_SUMMARY_ENABLED
            and person_cfg.get(
                CONF_NM_PERSON_DELIVERY_PREF, NM_DELIVERY_IMMEDIATE,
            ) != NM_DELIVERY_DIGEST
        ):
            await self._fire_held_summary(
                person_id, person_cfg, database, ls_line=ls_line,
            )
            await self._check_held_tripwire(force=True)
            return

        pending = await database.get_pending_digest(
            person_id, include_held=True,
        ) if NM_HOLD_FOR_SUMMARY_ENABLED else await database.get_pending_digest(
            person_id,
        )
        # v4.7.36 Phase 3 — optimizer digest section. The optimizer's
        # contribution renders independently of NM-pending items so even
        # a clean NM day can carry an "Optimizer (N findings)" section.
        opt_section = self._build_optimizer_digest_section()
        heartbeat = False
        if not pending and not opt_section:
            # v5.37.1: deliver a minimal "all quiet" heartbeat so a silent
            # tick is distinguishable from a broken pipeline. Kill switch:
            # set NM_DIGEST_HEARTBEAT_ENABLED=False to restore the prior
            # silent-skip behavior. Recipient scope is inherited from the
            # existing digest-pref loop; delivery routes through the same
            # _deliver_digest path so digest_channels multi-select applies.
            if not NM_DIGEST_HEARTBEAT_ENABLED and not ls_line:
                return
            heartbeat = True

        # NM-NO-CHANNEL-FIRED-1 (2): alerts that reached nobody since the
        # last flush (restart: last 24 h). "All quiet" must not hide them.
        # Fix-up A4/B1: capture the window end BEFORE the count query and
        # the delivery await; stamp this value so a row written meanwhile
        # lands in the next flush's window instead of neither.
        _flush_now = dt_util.utcnow()
        _since = self._last_digest_flush.get(person_id) or (
            _flush_now - timedelta(seconds=NM_NO_ROUTE_TRIPWIRE_WINDOW_S)
        )
        no_route = await database.count_no_route_since(
            person_id, _since.isoformat(),
        )
        no_route_line = (
            f"{no_route} alert{'s' if no_route != 1 else ''} had no route "
            "(reached no channel and no digest)."
            if no_route else ""
        )

        if heartbeat:
            today = dt_util.now().strftime("%B %d, %Y")
            digest_message = (
                f"URA Daily Summary ({today})\n\n"
                + (no_route_line or (
                    "" if ls_line else "All quiet — no items."
                ))
            )
        else:
            digest_message = self._format_digest(pending) if pending else ""
            if opt_section:
                if digest_message:
                    digest_message = digest_message.rstrip() + "\n\n" + opt_section
                else:
                    today = dt_util.now().strftime("%B %d, %Y")
                    digest_message = (
                        f"URA Daily Summary ({today})\n\n{opt_section}"
                    )
            if no_route_line:
                digest_message = digest_message.rstrip() + "\n\n" + no_route_line
        # MUSIC-FOLLOWING-TRANSFER-REPAIR-1 D5.4: one music-following line
        # (empty when no room change had music and a speaker ahead).
        mf_line = self._build_music_following_digest_section()
        if mf_line:
            digest_message = digest_message.rstrip() + "\n\n" + mf_line
        # AI-ROOM-RULES-TRUST-REPAIR-1 D6.4: one room-rules line.
        rr_line = self._build_room_rules_digest_section()
        if rr_line:
            digest_message = digest_message.rstrip() + "\n\n" + rr_line
        if ls_line:
            # Top of the body: the alarm reads first.
            digest_message = ls_line + "\n\n" + digest_message

        sent = await self._deliver_digest(person_id, person_cfg, digest_message)
        if sent and ls_line and ls_line != NM_LS_SUMMARY_UNAVAILABLE_LINE:
            self._ls_mark_summary_rendered(person_id)

        if sent:
            self._last_digest_flush[person_id] = _flush_now
            # v5.37.1 Review B MEDIUM-1: do NOT mark on a heartbeat-only
            # flush. The "no-op" reasoning only held for the pending
            # snapshot taken above — a LOW/MEDIUM row INSERTed between
            # that read and this UPDATE would be marked delivered=2
            # WITHOUT ever appearing in a digest body (silent loss).
            # The pre-heartbeat code returned before ever reaching the
            # mark, so gating restores the original race-free semantics.
            # NM-DIGEST-MARK-RACE-1 (2026-11-15): the same race applied to
            # every flush, not just the heartbeat — the UPDATE swept rows
            # INSERTed during `_deliver_digest`. Mark only up to the max id
            # READ into this body (high-water mark). Optimizer-only flush
            # (pending empty, opt_section sent): no real row was in the
            # body, and there is no race-free audit snapshot from this
            # read (it excludes audit rows), so mark NOTHING — audit rows
            # are left for the next flush that carries real rows.
            _hwm = max(
                (r["id"] for r in pending if r.get("id") is not None),
                default=None,
            )
            if not heartbeat and _hwm is not None:
                if NM_HOLD_FOR_SUMMARY_ENABLED:
                    await database.mark_digest_delivered(
                        person_id, _hwm, include_held=True,
                    )
                else:
                    await database.mark_digest_delivered(person_id, _hwm)
            if heartbeat:
                _LOGGER.info("Digest heartbeat delivered to %s (all quiet)", person_id)
            else:
                _LOGGER.info("Digest delivered to %s (%d items)", person_id, len(pending))
        if NM_HOLD_FOR_SUMMARY_ENABLED:
            await self._check_held_tripwire(force=True)

    async def _fire_held_summary(
        self,
        person_id: str,
        person_cfg: dict[str, Any],
        database: Any,
        ls_line: str = "",
    ) -> None:
        """D2.6: held rows only, newer than NM_HELD_LOOKBACK_H.

        NM-REPEAT-SCHEDULE-GENTLE-1 (2.8): ``ls_line`` (computed BEFORE the
        nothing-held early return) is sent alone when nothing is held; the
        drain branch still runs.

        No heartbeat, no optimizer / music / room-rules sections. Nothing
        held = no message. When the window is empty but older unsummarised
        rows exist, drain them with ONE bounded mark (nothing sent).
        """
        now = dt_util.utcnow()
        cutoff = (now - timedelta(hours=NM_HELD_LOOKBACK_H)).isoformat()
        pending = await database.get_pending_digest(
            person_id, include_held=True, since_iso=cutoff,
        )
        if not pending:
            older = await database.get_pending_digest(
                person_id, include_held=True, before_iso=cutoff,
            )
            _old_max = max(
                (r["id"] for r in older if r.get("id") is not None),
                default=None,
            )
            if _old_max is not None:
                await database.mark_digest_delivered(
                    person_id, _old_max, include_held=True,
                )
                _LOGGER.info(
                    "NM held summary: drained %d row(s) older than %d h for "
                    "%s without showing them", len(older), NM_HELD_LOOKBACK_H,
                    person_id,
                )
            if ls_line:
                if (
                    await self._deliver_digest(person_id, person_cfg, ls_line)
                    and ls_line != NM_LS_SUMMARY_UNAVAILABLE_LINE
                ):
                    self._ls_mark_summary_rendered(person_id)
            return
        digest_message = self._format_digest(pending)
        if ls_line:
            digest_message = ls_line + "\n\n" + digest_message
        sent = await self._deliver_digest(person_id, person_cfg, digest_message)
        if not sent:
            return
        if ls_line and ls_line != NM_LS_SUMMARY_UNAVAILABLE_LINE:
            self._ls_mark_summary_rendered(person_id)
        self._last_digest_flush[person_id] = now
        _hwm = max(
            (r["id"] for r in pending if r.get("id") is not None),
            default=None,
        )
        if _hwm is not None:
            await database.mark_digest_delivered(
                person_id, _hwm, include_held=True,
            )
        _LOGGER.info(
            "Held summary delivered to %s (%d items)", person_id, len(pending),
        )

    async def _ls_unacked_summary_lines(self, person_id: str) -> str:
        """Plan 2.8: one read of the unacked alarms; the life-safety ones
        routed to this person, oldest first. "" when none (the summary is
        then byte-identical to pre-cycle). DB error: a status-unavailable
        line. Gentle switch off: always ""."""
        if not NM_REPEAT_GENTLE_ENABLED:
            return ""
        database = self.hass.data.get(DOMAIN, {}).get("database")
        getter = getattr(database, "get_unacked_critical_episodes", None)
        if getter is None:
            return ""
        try:
            rows = await getter()
        except Exception:  # noqa: BLE001
            rows = None
        if not isinstance(rows, list):
            return NM_LS_SUMMARY_UNAVAILABLE_LINE
        items = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            hz = r.get("raw_hazard_type") or r.get("hazard_type")
            if not is_life_safety_hazard(self.hass, hz):
                continue
            try:
                if not self._route_for_recipient(person_id, hz, Severity.CRITICAL):
                    continue
            except Exception:  # noqa: BLE001 - unknown routing: list it
                pass
            items.append((str(r.get("first_ts") or ""), r))
        if not items:
            return ""
        items.sort(key=lambda t: t[0])
        parts = []
        for first, r in items:
            label = self._ls_label(
                r.get("raw_hazard_type") or r.get("hazard_type"),
                r.get("raw_location") if "raw_location" in r else r.get("location"),
            )
            ts = self._ls_parse_ts(first)
            try:
                since = dt_util.as_local(ts).strftime("%a %H:%M") if ts else "?"
            except Exception:  # noqa: BLE001 - stub envs
                since = ts.strftime("%a %H:%M") if ts else "?"
            parts.append(f"{label} (since {since})")
        return (
            "Still unacknowledged: " + "; ".join(parts) + ". Acknowledge from "
            "the alarm notification on your phone, or reply with your safe word."
        )

    def _ls_mark_summary_rendered(self, person_id: str) -> None:
        """Trip-wire bookkeeping: the summary-only keys routed to this person
        had their line rendered now."""
        now = self._ls_now()
        for key in list(self._ls_summary_only_since):
            try:
                if self._route_for_recipient(person_id, key[1], Severity.CRITICAL):
                    self._ls_summary_rendered_at[key] = now
            except Exception:  # noqa: BLE001
                self._ls_summary_rendered_at[key] = now

    async def _deliver_digest(
        self,
        person_id: str,
        person_cfg: dict[str, Any],
        digest_message: str,
    ) -> bool:
        """Deliver a digest message to a person via configured channels.

        Behavior:
        - If ``CONF_NM_PERSON_DIGEST_CHANNELS`` is a non-empty list, fan the
          digest out to EVERY selected channel that is (a) globally enabled
          AND (b) has a configured per-person target. Returns True if at
          least one channel succeeded.
        - If it is empty/absent (default), preserve the legacy first-wins
          fallback chain (pushover → companion → whatsapp → imessage) —
          byte-identical to pre-multi-channel behavior for unconfigured
          persons.
        """
        # NM alerts cycle 1 D2.4 (V6): a channel counts only when its send
        # helper returned True; nothing sent = the caller marks nothing.
        selected = person_cfg.get(CONF_NM_PERSON_DIGEST_CHANNELS) or []
        if selected:
            sent_any = False
            selected_set = set(selected)
            if "pushover" in selected_set and self._channel_enabled("pushover"):
                key = person_cfg.get(CONF_NM_PERSON_PUSHOVER_KEY, "")
                device = person_cfg.get(CONF_NM_PERSON_PUSHOVER_DEVICE, "")
                if key:
                    if await self._send_pushover(
                        "URA Daily Summary", digest_message, Severity.LOW, key, device
                    ):
                        sent_any = True
            if "companion" in selected_set and self._channel_enabled("companion"):
                svc = person_cfg.get(CONF_NM_PERSON_COMPANION_SERVICE, "")
                if svc:
                    if await self._send_companion(
                        "URA Daily Summary", digest_message, Severity.LOW, svc
                    ):
                        sent_any = True
            if "whatsapp" in selected_set and self._channel_enabled("whatsapp"):
                phone = person_cfg.get(CONF_NM_PERSON_WHATSAPP_PHONE, "")
                if phone:
                    # PERIMETER-FP D7: only a real send counts.
                    if await self._send_whatsapp("URA Daily Summary", digest_message, phone):
                        sent_any = True
            if "imessage" in selected_set and self._channel_enabled("imessage"):
                handle = person_cfg.get(CONF_NM_PERSON_IMESSAGE_HANDLE, "")
                if handle:
                    if await self._send_imessage("URA Daily Summary", digest_message, handle):
                        sent_any = True
            return sent_any

        # Legacy first-wins fallback chain (empty selection). A failed send
        # falls through to the next channel.
        sent = False
        if self._channel_enabled("pushover"):
            key = person_cfg.get(CONF_NM_PERSON_PUSHOVER_KEY, "")
            device = person_cfg.get(CONF_NM_PERSON_PUSHOVER_DEVICE, "")
            if key:
                if await self._send_pushover("URA Daily Summary", digest_message, Severity.LOW, key, device):
                    sent = True

        if not sent and self._channel_enabled("companion"):
            svc = person_cfg.get(CONF_NM_PERSON_COMPANION_SERVICE, "")
            if svc:
                if await self._send_companion("URA Daily Summary", digest_message, Severity.LOW, svc):
                    sent = True

        if not sent and self._channel_enabled("whatsapp"):
            phone = person_cfg.get(CONF_NM_PERSON_WHATSAPP_PHONE, "")
            if phone:
                # PERIMETER-FP D7: a failed send falls through to iMessage.
                if await self._send_whatsapp("URA Daily Summary", digest_message, phone):
                    sent = True

        if not sent and self._channel_enabled("imessage"):
            handle = person_cfg.get(CONF_NM_PERSON_IMESSAGE_HANDLE, "")
            if handle:
                if await self._send_imessage("URA Daily Summary", digest_message, handle):
                    sent = True

        return sent

    def _build_music_following_digest_section(self) -> str:
        """The music-following line for the NM digest; "" on none / error."""
        try:
            mf = (self.hass.data.get(DOMAIN, {}) or {}).get("music_following")
            if mf is None or not hasattr(mf, "digest_section"):
                return ""
            return mf.digest_section() or ""
        except Exception:  # noqa: BLE001
            _LOGGER.warning("music following digest section failed", exc_info=True)
            return ""

    def _build_room_rules_digest_section(self) -> str:
        """The room-rules line for the NM digest; "" on none / error."""
        try:
            from ..room_rules_health import digest_section  # noqa: PLC0415
            return digest_section(self.hass) or ""
        except Exception:  # noqa: BLE001
            _LOGGER.warning("room rules digest section failed", exc_info=True)
            return ""

    def _build_optimizer_digest_section(self) -> str:
        """Render the optimizer's section for the NM person digest.

        v4.7.36 Phase 3 hook: reuses the morning/evening NM digest cadence
        rather than introducing a parallel scheduler. The optimizer also
        persists a digest row via ``persist_daily_digest`` on each fire so
        the section is durably available for review later.

        Returns an empty string on any failure / no findings.
        """
        try:
            domain_data = self.hass.data.get(DOMAIN, {}) or {}
            cm = domain_data.get("coordinator_manager")
            if cm is None:
                return ""
            coords = getattr(cm, "coordinators", None) or {}
            opt = coords.get("optimization")
            if opt is None:
                return ""
            # B1 fix-up: schedule via ``hass.async_create_task`` so HA holds a
            # strong reference (no GC mid-flight) and surfaces exceptions.
            # Bare ``asyncio.create_task`` is Bug Class #19 (untracked task).
            try:
                self.hass.async_create_task(
                    opt.persist_daily_digest(),
                    name="ura_optimizer_persist_daily_digest",
                )
            except Exception:  # noqa: BLE001
                # B5 fix-up: a render bug shouldn't silently strip the
                # optimizer section forever at DEBUG level — escalate to
                # WARNING so it's visible in HA logs.
                _LOGGER.warning(
                    "optimizer.persist_daily_digest schedule failed",
                    exc_info=True,
                )
            section = opt.format_digest_section()
            return section or ""
        except Exception:  # noqa: BLE001
            # B6 fix-up: escalate render-section failure to WARNING.
            _LOGGER.warning(
                "optimizer digest section build failed", exc_info=True,
            )
            return ""

    def _format_digest(self, items: list[dict]) -> str:
        """Format pending digest items into a readable summary.

        NM-IMAGE-1 (2026-08-11, D3): defensive belt-and-suspenders filter
        of the `"[audit]"` message sentinel. `get_pending_digest`
        excludes it at the SELECT already; this filter guarantees no
        audit sentinel ever reaches a rendered digest body even if a
        future caller passes a hand-built item list.
        """
        if NM_DIGEST_GROUPING_ENABLED:
            return self._format_digest_grouped(items)
        today = dt_util.now().strftime("%B %d, %Y")
        lines = [f"URA Daily Summary ({today})", ""]

        # Group by coordinator (defensive: skip audit-sentinel rows).
        by_coordinator: dict[str, list[dict]] = defaultdict(list)
        for item in items:
            if item.get("message") == "[audit]":
                continue
            by_coordinator[item.get("coordinator_id", "unknown")].append(item)

        for coord_id, coord_items in by_coordinator.items():
            lines.append(f"{coord_id.title()} ({len(coord_items)} events):")

            # Group by title+location and count
            counts: dict[str, int] = defaultdict(int)
            for item in sorted(coord_items, key=lambda x: x.get("severity", ""), reverse=True):
                key = f"{item.get('severity', '?')}|{item.get('title', '')} — {item.get('location', '')}"
                counts[key] += 1

            for key, count in counts.items():
                sev, msg = key.split("|", 1)
                icon = "!!" if sev in ("HIGH", "CRITICAL") else "!"
                prefix = f"  {icon} {count}x " if count > 1 else f"  {icon} "
                lines.append(f"{prefix}{msg}")
            lines.append("")

        return "\n".join(lines)

    def _format_digest_grouped(self, items: list[dict]) -> str:
        """NM alerts cycle 1 D5: one line per (hazard or title, place).

        Key ``(coalesce(hazard_type, title), coalesce(location, ''))``
        across the whole flush. A line shows the most recent title, the
        location, ``×N`` when N > 1 and the first-last local time. Life
        safety and security groups first, "House health"
        (``coordinator_id == 'stuck_signal'``) last, the rest by time.
        A single-row group renders exactly as today's line.
        """
        today = dt_util.now().strftime("%B %d, %Y")
        lines = [f"URA Daily Summary ({today})", ""]
        groups: dict[tuple[str, str], list[dict]] = {}
        for item in items:
            if item.get("message") == "[audit]":
                continue
            key = (
                str(item.get("hazard_type") or item.get("title") or ""),
                str(item.get("location") or ""),
            )
            groups.setdefault(key, []).append(item)

        def _ts(row: dict) -> str:
            return str(row.get("timestamp") or "")

        def _local_hhmm(ts: str) -> str:
            try:
                dt = datetime.fromisoformat(ts)
                return dt_util.as_local(dt).strftime("%H:%M")
            except (TypeError, ValueError):
                return ""

        def _line(rows: list[dict]) -> str:
            rows = sorted(rows, key=_ts)
            latest = rows[-1]
            sevs = {str(r.get("severity", "")) for r in rows}
            icon = "!!" if sevs & {"HIGH", "CRITICAL"} else "!"
            msg = f"{latest.get('title', '')} — {latest.get('location', '')}"
            if len(rows) == 1:
                return f"  {icon} {msg}"
            first, last = _local_hhmm(_ts(rows[0])), _local_hhmm(_ts(rows[-1]))
            span = f" ({first}–{last})" if first and last else ""
            return f"  {icon} {msg} ×{len(rows)}{span}"

        urgent: list[list[dict]] = []
        middle: list[list[dict]] = []
        health: list[list[dict]] = []
        for rows in groups.values():
            hz = rows[0].get("hazard_type")
            if all(r.get("coordinator_id") == "stuck_signal" for r in rows):
                health.append(rows)
            elif hz in NM_SECURITY_HAZARDS or is_life_safety_hazard(self.hass, hz):
                urgent.append(rows)
            else:
                middle.append(rows)
        for bucket in (urgent, middle, health):
            bucket.sort(key=lambda rs: min(_ts(r) for r in rs))
        for rows in urgent + middle:
            lines.append(_line(rows))
        if health:
            if urgent or middle:
                lines.append("")
            lines.append("House health:")
            for rows in health:
                lines.append(_line(rows))
        lines.append("")
        return "\n".join(lines)

    # =========================================================================
    # Recovery from DB
    # =========================================================================

    async def _newest_unacked_life_safety_row(self, database) -> dict | None:
        """Newest unacked non-audit CRITICAL row whose hazard is life-safety."""
        getter = getattr(database, "get_active_criticals", None)
        if getter is None:
            return None
        rows = await getter()
        if not isinstance(rows, list):
            return None
        for row in rows:
            if (
                isinstance(row, dict)
                and is_life_safety_hazard(self.hass, row.get("hazard_type"))
                and not self._recovery_row_is_stale(row)
            ):
                return row
        return None

    @staticmethod
    def _recovery_row_is_stale(row: dict) -> bool:
        """Same freshness bound as recovery (NM_RECOVERY_MAX_AGE_H; 0 = off;
        unparseable/missing timestamp = fresh), so the life-safety swap can
        never pick a row recovery would then drop."""
        if NM_RECOVERY_MAX_AGE_H <= 0:
            return False
        ts_str = row.get("timestamp") or ""
        if not ts_str:
            return False
        try:
            ts = datetime.fromisoformat(ts_str)
        except (ValueError, TypeError):
            return False
        now = dt_util.utcnow()
        if ts.tzinfo is None and now.tzinfo is not None:
            ts = ts.replace(tzinfo=now.tzinfo)
        elif ts.tzinfo is not None and now.tzinfo is None:
            ts = ts.replace(tzinfo=None)
        return (now - ts).total_seconds() / 3600.0 > NM_RECOVERY_MAX_AGE_H

    async def _slot_row_id(self, database) -> int | None:
        """Row id of the alert in the active slot (newest matching unacked
        row), falling back to the newest unacked CRITICAL."""
        data = self._active_alert_data or {}
        getter = getattr(database, "get_active_criticals", None)
        if getter is not None:
            rows = await getter()
            if isinstance(rows, list):
                for row in rows:
                    if (
                        isinstance(row, dict)
                        and row.get("coordinator_id") == data.get("coordinator_id")
                        and (row.get("hazard_type") or "")
                        == (data.get("hazard_type") or "")
                    ):
                        return row.get("id")
        active = await database.get_active_critical()
        return active.get("id") if active else None

    async def _recover_state_from_db(self) -> None:
        """Recover NM state from database after restart."""
        await self._recover_state_from_db_inner()
        # NM multi-alarm §9: the trip-wire watches an idle/cooling boot.
        if NM_LS_MULTI_ENABLED and self._alert_state not in (
            AlertState.ALERTING, AlertState.REPEATING,
        ):
            self._ls_arm_tripwire()

    async def _recover_ls_multi(self, database: Any) -> bool | None:
        """NM multi-alarm §8: boot stale sweep, then load the newest fresh
        LS alarm via the one loader. True = slot loaded; False = no fresh
        LS alarm (today's non-LS branch runs); None = derive unknown (nothing
        acked, retry armed, today's recovery path runs as the fallback)."""
        derived = await self._derive_ls_alarms(database)
        if derived is None:
            _LOGGER.warning(
                "NM recovery: could not read unacked life-safety alarms; "
                "using the single-slot recovery and retrying"
            )
            self._ls_arm_reload()
            return None
        sweep_cutoff = dt_util.utcnow().isoformat()
        safety = self._ls_safety()
        fresh: list[dict] = []
        for e in derived:
            if not self._recovery_row_is_stale({"timestamp": e.get("last_ts")}):
                fresh.append(e)
                continue
            # Review D-M1 (orchestrator decision, fail-safe): an old alarm is
            # acked at boot ONLY when Safety verifies it cleared. "active" or
            # "unknown" (incl. Safety not ready yet, latch-only classes)
            # keeps it unacked and repeating like any other alarm.
            verdict = self._ls_verdict(safety, e)[0]
            if verdict != "cleared":
                _LOGGER.warning(
                    "NM recovery: old life-safety alarm %s (last row %s) kept: "
                    "clear not verified (%s)", e["key"], e.get("last_ts"),
                    verdict,
                )
                fresh.append(e)
                continue
            ok: Any = False
            try:
                ok = await database.acknowledge_matching_notifications(
                    e.get("coordinator_id"), self._ls_raw_hazard(e),
                    self._ls_raw_location(e), cutoff=sweep_cutoff,
                )
            except Exception:  # noqa: BLE001
                ok = False
            if ok is not True:
                _LOGGER.warning(
                    "NM recovery: stale life-safety alarm %s could not be "
                    "acked; left unacked", e["key"],
                )
                continue
            _LOGGER.info(
                "NM recovery: stale life-safety alarm %s (last row %s) acked "
                "on boot (NM_RECOVERY_MAX_AGE_H=%.1f)",
                e["key"], e.get("last_ts"), NM_RECOVERY_MAX_AGE_H,
            )
            self._ls_paged_this_boot.pop(e["key"], None)
            await self._emit_audit_row(
                coordinator_id=e.get("coordinator_id") or "unknown",
                severity=Severity.CRITICAL,
                title=f"[STALE] {e.get('title') or ''}",
                hazard_type=self._ls_raw_hazard(e) or None,
                location=self._ls_raw_location(e),
                recipient_id=None,
                channel=None,
                route_reason=NM_ROUTE_REASON_STALE_ON_BOOT,
                dnd_bypass_applied=False,
                bucket_outcome=NM_ROUTE_REASON_STALE_ON_BOOT,
                matrix_branch=NM_ROUTE_REASON_STALE_ON_BOOT,
                delivered=0,
                dry_run=0,  # the boot ack on the real rows is real even in dry run (review D2 L7),
                acknowledged=1,
                routing_hole=False,
            )
        if not fresh:
            return False
        # Order kept: derived is newest-first and every kept-old alarm is
        # older than every fresh one, so fresh[0] is still the newest.
        _LOGGER.warning(
            "Recovering %d unacknowledged life-safety alarm(s) from DB",
            len(fresh),
        )
        return await self._load_ls_slot(
            fresh[0], reason="boot", guard_episode=self._active_episode_id,
            guard_state=self._alert_state,
        )

    async def _ls_db_first_ts(
        self, database: Any, coordinator_id: Any, hazard_type: Any, location: Any,
    ) -> Any:
        """Gentle 2.4: the key's first unacknowledged row (``first_ts``), or
        None (no unacked row / DB unreadable)."""
        if database is None:
            database = self.hass.data.get(DOMAIN, {}).get("database")
        getter = getattr(database, "get_unacked_critical_episodes", None)
        if getter is None:
            return None
        key = self._ls_key(coordinator_id, hazard_type, location)
        try:
            eps = await getter()
        except Exception:  # noqa: BLE001
            eps = None
        for e in eps if isinstance(eps, list) else []:
            if not isinstance(e, dict):
                continue
            if self._ls_key(
                e.get("coordinator_id"), e.get("hazard_type"), e.get("location"),
            ) == key and e.get("first_ts"):
                return e.get("first_ts")
        return None

    async def _recovery_first_ts(self, database: Any, active: dict) -> Any:
        """Gentle 2.4 (T7, single-slot recovery): the key's first unacked
        row (``first_ts``), fallback the recovered row's own timestamp."""
        first = await self._ls_db_first_ts(
            database, active.get("coordinator_id"), active.get("hazard_type"),
            active.get("location"),
        )
        return first or active.get("timestamp")

    async def _recovery_ack_if_cleared(self, database: Any, active: dict) -> bool:
        """2.12: ack an old life-safety row at boot (with a stale_on_boot
        audit row) only when Safety verifies its clear. True = acked."""
        entry = {
            "coordinator_id": active.get("coordinator_id"),
            "hazard_type": str(active.get("hazard_type") or "").lower(),
            "location": active.get("location"),
            "raw_hazard_type": active.get("hazard_type"),
            "raw_location": active.get("location"),
        }
        verdict = self._ls_verdict(self._ls_safety(), entry)[0]
        if verdict != "cleared":
            _LOGGER.warning(
                "NM recovery: old life-safety alarm %s/%s/%s kept: clear not "
                "verified (%s)", active.get("coordinator_id"),
                active.get("hazard_type"), active.get("location"), verdict,
            )
            return False
        try:
            ok = await database.acknowledge_matching_notifications(
                active.get("coordinator_id", ""), active.get("hazard_type"),
                active.get("location"), cutoff=dt_util.utcnow().isoformat(),
            )
        except Exception:  # noqa: BLE001
            ok = False
        if ok is not True:
            return False
        await self._emit_audit_row(
            coordinator_id=active.get("coordinator_id") or "unknown",
            severity=Severity.CRITICAL,
            title=f"[STALE] {active.get('title') or ''}",
            hazard_type=active.get("hazard_type"),
            location=active.get("location"),
            recipient_id=None,
            channel=None,
            route_reason=NM_ROUTE_REASON_STALE_ON_BOOT,
            dnd_bypass_applied=False,
            bucket_outcome=NM_ROUTE_REASON_STALE_ON_BOOT,
            matrix_branch=NM_ROUTE_REASON_STALE_ON_BOOT,
            delivered=0,
            dry_run=0,
            acknowledged=1,
            routing_hole=False,
        )
        return True

    async def _recover_state_from_db_inner(self) -> None:
        database = self.hass.data.get(DOMAIN, {}).get("database")
        if not database:
            return

        # Refresh today count
        await self.async_refresh_today_count()

        # Load last notification
        last = await database.get_last_notification()
        if last:
            self._last_notification = {
                "severity": last.get("severity", ""),
                "coordinator": last.get("coordinator_id", ""),
                "title": last.get("title", ""),
                "message": last.get("message", ""),
                "hazard_type": last.get("hazard_type"),
                "location": last.get("location"),
                "channels": [last.get("channel", "")],
                "timestamp": last.get("timestamp", ""),
            }

        # NM multi-alarm §8: one authority for life-safety slots at boot.
        if NM_LS_MULTI_ENABLED:
            if await self._recover_ls_multi(database):
                return

        # Check for unacked CRITICAL — resume repeating
        active = await database.get_active_critical()
        # NM-MULTI-ALERT-TRACKING-1: an unacked life-safety row outranks a
        # newer non-life-safety one (mirrors the live slot guard).
        if active and not is_life_safety_hazard(self.hass, active.get("hazard_type")):
            ls_row = await self._newest_unacked_life_safety_row(database)
            if ls_row is not None:
                active = ls_row
        # NM alerts cycle 1 D3.2: a restored slot that is not life safety is
        # acked and dropped (only life safety repeats).
        if (
            active
            and NM_REPEAT_LIFE_SAFETY_ONLY
            and not is_life_safety_hazard(self.hass, active.get("hazard_type"))
        ):
            _LOGGER.info(
                "NM recovery: dropping non-life-safety unacked CRITICAL "
                "(coord=%s hazard=%s location=%s): page-once",
                active.get("coordinator_id", ""), active.get("hazard_type"),
                active.get("location"),
            )
            try:
                await database.acknowledge_matching_notifications(
                    active.get("coordinator_id", ""), active.get("hazard_type"),
                    active.get("location"),
                )
            except Exception:  # noqa: BLE001
                _LOGGER.debug("NM recovery: ack of dropped slot failed", exc_info=True)
            active = None
        if active:
            # NM-RECOVERY-AGEBOUND-1 (2026-08-14): freshness bound.
            # `get_active_critical` returns newest-first regardless of
            # age — after the twin-eaten incident 326 historical unacked
            # CRITICALs sat in the log. Recovery must not resurrect a
            # stale row. NM_RECOVERY_MAX_AGE_H = 0 disables (kill
            # switch; see constant doc). Unparseable / missing timestamp
            # falls through as fresh — we don't age-bound what we can't
            # age (preserves existing recovery for pre-timestamp rows).
            if NM_RECOVERY_MAX_AGE_H > 0:
                ts_str = active.get("timestamp") or ""
                if ts_str:
                    try:
                        ts = datetime.fromisoformat(ts_str)
                        now = dt_util.utcnow()
                        # Normalize both to the same awareness so the
                        # subtraction never raises (real HA utcnow is
                        # aware; test stubs may be naive).
                        if ts.tzinfo is None and now.tzinfo is not None:
                            ts = ts.replace(tzinfo=now.tzinfo)
                        elif ts.tzinfo is not None and now.tzinfo is None:
                            ts = ts.replace(tzinfo=None)
                        age_h = (now - ts).total_seconds() / 3600.0
                        if age_h > NM_RECOVERY_MAX_AGE_H and is_life_safety_hazard(
                            self.hass, active.get("hazard_type"),
                        ):
                            # NM-REPEAT-SCHEDULE-GENTLE-1 2.12 (always on):
                            # an unacked life-safety alarm is never dropped
                            # by age; acked only on a verified clear (same
                            # rule as the multi path).
                            if await self._recovery_ack_if_cleared(
                                database, active,
                            ):
                                active = None
                        elif age_h > NM_RECOVERY_MAX_AGE_H:
                            _LOGGER.info(
                                "NM recovery: skipping stale unacked CRITICAL "
                                "(age=%.1fh > NM_RECOVERY_MAX_AGE_H=%.1fh) "
                                "coord=%s hazard=%s location=%s",
                                age_h, NM_RECOVERY_MAX_AGE_H,
                                active.get("coordinator_id", ""),
                                active.get("hazard_type"),
                                active.get("location"),
                            )
                            active = None
                    except (ValueError, TypeError) as e:
                        _LOGGER.debug(
                            "NM recovery: could not parse timestamp %r (%s); "
                            "treating as fresh", ts_str, e,
                        )
        if active:
            # NM Cycle B fix-up (2026-07-20, B-B2): the ack-registry skip
            # that used to live here is DEAD at this point — recovery
            # runs BEFORE the sensor's RestoreEntity populates
            # `_ack_registry`. The DB `acknowledged=0` filter inside
            # `get_active_critical` is the PRIMARY protection. The
            # secondary registry-based cancel now lives in
            # `restore_persistence_state`, which runs after the sensor
            # restores its extra_state_attributes and pushes them back
            # into NM.
            _LOGGER.warning("Recovering unacknowledged CRITICAL alert from DB")
            self._alert_state = AlertState.REPEATING
            # NM multi-alarm (always on, C-M3): a recovered slot gets an
            # episode id in the _enter_alerting format.
            _rec_ep = (
                f"{active.get('coordinator_id', '')}:"
                f"{active.get('hazard_type') or ''}:"
                f"{active.get('location') or ''}:"
                f"{dt_util.utcnow().timestamp():.0f}"
            )
            self._active_episode_id = _rec_ep
            self._active_alert_data = {
                "episode_id": _rec_ep,
                "coordinator_id": active.get("coordinator_id", ""),
                "severity": "CRITICAL",
                "title": active.get("title", ""),
                "message": active.get("message", ""),
                "hazard_type": active.get("hazard_type"),
                "location": active.get("location"),
                # Notification Hygiene FIX 2: unacked-age survives restart —
                # pull the alert's insert timestamp so the ladder
                # continues from the true age, not from zero. The
                # notification_log.timestamp column is written at insert
                # time by `log_notification` (database.py:3806).
                "created_at": (
                    await self._recovery_first_ts(database, active)
                    if NM_REPEAT_GENTLE_ENABLED else active.get("timestamp")
                ) or dt_util.utcnow().isoformat(),
            }
            # Review B-F2 (INV-LS-OWNER across restart): a restored life-
            # safety slot with no recipient route re-adds the owner, so the
            # repeats and the owner's Ack survive the restart.
            await self._restore_ls_owner_membership(active.get("hazard_type"))
            # D-MED-2: reached with multi-alarm on when the derive was
            # unknown at boot; the planning round re-derives the others.
            self._ls_force_planning_round()
            self._schedule_repeat()
            async_dispatcher_send(self.hass, SIGNAL_NM_ALERT_STATE_CHANGED)
            return

        # Check for active cooldown — resume timer
        cooldown = await database.get_active_cooldown()
        if cooldown:
            expires_str = cooldown.get("cooldown_expires", "")
            try:
                expires = datetime.fromisoformat(expires_str)
                now = dt_util.utcnow()
                if hasattr(expires, "tzinfo") and expires.tzinfo is None:
                    from datetime import timezone
                    expires = expires.replace(tzinfo=timezone.utc)
                remaining = (expires - now).total_seconds()
                if remaining > 0:
                    _LOGGER.info("Recovering cooldown from DB (%d seconds remaining)", remaining)
                    self._alert_state = AlertState.COOLDOWN
                    self._cooldown_remaining = int(remaining)
                    self._active_alert_data = {
                        "coordinator_id": cooldown.get("coordinator_id", ""),
                        "severity": "CRITICAL",
                        "title": cooldown.get("title", ""),
                        "message": cooldown.get("message", ""),
                        "hazard_type": cooldown.get("hazard_type"),
                        "location": cooldown.get("location"),
                    }
                    self._cooldown_hazard_type = cooldown.get("hazard_type")
                    self._cooldown_location = cooldown.get("location")
                    self._cooldown_unsub = async_call_later(
                        self.hass, remaining, self._cooldown_expired
                    )
                    self._countdown_task = self.hass.async_create_task(self._countdown_tick())
                    async_dispatcher_send(self.hass, SIGNAL_NM_ALERT_STATE_CHANGED)
            except (ValueError, TypeError) as e:
                _LOGGER.warning("Failed to parse cooldown expiry: %s", e)

    # =========================================================================
    # Helpers
    # =========================================================================

    async def async_refresh_today_count(self) -> None:
        """Refresh the today notification count from DB."""
        database = self.hass.data.get(DOMAIN, {}).get("database")
        if database:
            today = await database.get_notifications_today()
            self._notifications_today_count = len(today)

    async def async_test_notification(
        self,
        severity: str = "MEDIUM",
        channel: str | None = None,
    ) -> None:
        """Send a test notification to verify channel configuration."""
        sev = SEVERITY_MAP.get(severity.upper(), Severity.MEDIUM)
        title = "URA Test Notification"
        message = f"This is a test notification at {severity} severity."

        if channel:
            # Send to a specific channel only
            _LOGGER.info("Test notification to channel=%s severity=%s", channel, severity)
            persons = self.persons()
            if channel == "pushover":
                for p in persons:
                    key = p.get(CONF_NM_PERSON_PUSHOVER_KEY, "")
                    device = p.get(CONF_NM_PERSON_PUSHOVER_DEVICE, "")
                    if key:
                        await self._send_pushover(title, message, sev, key, device)
            elif channel == "companion":
                for p in persons:
                    svc = p.get(CONF_NM_PERSON_COMPANION_SERVICE, "")
                    if svc:
                        await self._send_companion(title, message, sev, svc)
            elif channel == "whatsapp":
                for p in persons:
                    phone = p.get(CONF_NM_PERSON_WHATSAPP_PHONE, "")
                    if phone:
                        await self._send_whatsapp(title, message, phone)
            elif channel == "imessage":
                for p in persons:
                    handle = p.get(CONF_NM_PERSON_IMESSAGE_HANDLE, "")
                    if handle:
                        await self._send_imessage(title, message, handle)
            elif channel == "tts":
                await self._send_tts(title, message)
            elif channel == "lights":
                await self._trigger_alert_lights("warning", sev)
            self._last_notification = {
                "severity": severity, "coordinator": "test", "title": title,
                "message": message, "hazard_type": None, "location": None,
                "channels": [channel], "timestamp": dt_util.utcnow().isoformat(),
            }
            self._notifications_today_count += 1
            async_dispatcher_send(self.hass, SIGNAL_NM_ENTITIES_UPDATE)
        else:
            await self.async_notify(
                coordinator_id="test",
                severity=sev,
                title=title,
                message=message,
                hazard_type=None,
                location=None,
            )

    # =========================================================================
    # Halo S1b — wall-panel channel (PLANNING_wallpanel_integration.md §S1b)
    # =========================================================================
    # One emission site (async_notify) + one renew site (_repeat_alert); the
    # release sites are ack, re-eval cleared, kill switch, panel switch off
    # and slot preemption; re-assert on halo_ready / channel enable. Every
    # halo.* call carries owner="ura" and an id minted by _panel_lease_id;
    # URA never calls halo.release_all.

    @property
    def panel_channel_enabled(self) -> bool:
        """Return whether the wall-panel channel is on."""
        return self._panel_channel_enabled

    def set_panel_lease_ttl_min(self, minutes: float) -> None:
        """Live setter from ``number.ura_nm_panel_lease_ttl_min``."""
        self._panel_lease_ttl_min = float(minutes)

    def _panel_ttl_s(self) -> int:
        """Lease TTL in seconds, clamped to Halo's accepted range."""
        return int(max(
            NM_PANEL_TTL_S_MIN,
            min(NM_PANEL_TTL_S_MAX, round(self._panel_lease_ttl_min * 60)),
        ))

    async def async_set_panel_channel_enabled(self, enabled: bool) -> None:
        """Live toggle from ``switch.ura_nm_panel_channel``. Never raises.

        On: subscribe ``halo_ready`` and, if Halo's service exists, run one
        re-assert (rebuilds the restored ALERTING episode after a restart).
        Off: unsubscribe, then one owner-wide release (the channel's last
        call). While off nothing is subscribed and nothing is called (I1).
        """
        enabled = bool(enabled)
        if enabled == self._panel_channel_enabled:
            return
        self._panel_channel_enabled = enabled
        if enabled:
            self._set_panel_health("enabled")
            try:
                self._panel_ready_unsub = self.hass.bus.async_listen(
                    EVENT_HALO_READY, self._handle_halo_ready,
                )
            except Exception:  # noqa: BLE001
                _LOGGER.debug("NM panels: halo_ready subscribe failed", exc_info=True)
            try:
                halo_present = bool(self.hass.services.has_service(
                    HALO_DOMAIN, "indicate",
                ))
            except Exception:  # noqa: BLE001
                halo_present = False
            if halo_present:
                self._spawn_panel_task(self._panel_reassert(), "ura_nm_panel_reassert")
            else:
                self._set_panel_health("absent")
            return
        if self._panel_ready_unsub:
            self._panel_ready_unsub()
            self._panel_ready_unsub = None
        # Release runs with the switch already off; it bypasses the enabled
        # check on purpose (it is the clean-up, not a delivery).
        self._panel_leases.clear()
        self._spawn_panel_task(
            self._panel_release_task(None), "ura_nm_panel_release_owner",
        )
        self._set_panel_health("off")

    def _spawn_panel_task(self, coro: Any, name: str) -> None:
        """Run a panel coroutine as a tracked background task (R2-9)."""
        task = self.hass.async_create_background_task(coro, name)
        if isinstance(task, asyncio.Task):
            self._panel_tasks.add(task)
            task.add_done_callback(self._panel_tasks.discard)

    def _panel_live(self) -> bool:
        """Channel on AND messaging not suppressed (re-checked under lock)."""
        return self._panel_channel_enabled and not self._messaging_suppressed

    @staticmethod
    def _panel_location_tokens(location: str | None) -> list[str]:
        """S0 rule: a location is one room title or a ", "-joined list."""
        if not location:
            return []
        return [t.strip() for t in str(location).split(", ") if t.strip()]

    @classmethod
    def _panel_lease_id(
        cls,
        coordinator_id: str | None,
        hazard_type: str | None,
        location: str | None,
    ) -> str:
        """``ura:<coord>:<hazard|none>:<sorted room slugs joined by +|house>``.

        Same notification -> same id -> Halo renews (R2-8).
        """
        slugs = sorted({
            re.sub(r"[^a-z0-9]+", "_", tok.lower()).strip("_")
            for tok in cls._panel_location_tokens(location)
        } - {""})
        loc_key = "+".join(slugs) if slugs else "house"
        return (
            f"{NM_PANEL_OWNER}:{coordinator_id or 'unknown'}:"
            f"{hazard_type or 'none'}:{loc_key}"
        )

    def _panel_house_state(self) -> str:
        """House state, same coercion as ``_is_quiet_hours`` (L5)."""
        cm = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
        if cm is None:
            return ""
        return str(getattr(cm, "house_state", "")).lower()

    def _panel_rooms(self) -> list[dict[str, Any]]:
        """Room coordinators as ``{key, entry_id, names, area, occupied}``.

        Iterates ``hass.data[DOMAIN]`` like
        ``aggregation._get_room_coordinators`` but duck-typed on
        ``_get_room_area`` so NM does not import coordinator.py. Key =
        ``data[room_name] or title``, the expression the adjacency cache uses
        (presence.py ``_rebuild_adjacency_cache``). Occupied is the room
        coordinator's ``STATE_OCCUPIED`` (``data["occupied"] is True``); the
        zone tracker's lossy per-room view is never read (ledger #19).
        """
        rooms: list[dict[str, Any]] = []
        for obj in list(self.hass.data.get(DOMAIN, {}).values()):
            get_area = getattr(obj, "_get_room_area", None)
            entry = getattr(obj, "entry", None)
            if not callable(get_area) or entry is None:
                continue
            try:
                edata = getattr(entry, "data", None)
                # Same room filter as presence._rebuild_adjacency_cache.
                # (entry.data is a MappingProxyType in HA — not a dict.)
                if not isinstance(edata, Mapping) or (
                    edata.get(CONF_ENTRY_TYPE) != ENTRY_TYPE_ROOM
                ):
                    continue
                title = getattr(entry, "title", "") or ""
                room_name = edata.get(CONF_ROOM_NAME, "") or ""
                key = room_name or title
                if not key:
                    continue
                area = get_area()
                cdata = getattr(obj, "data", None) or {}
                occupied = cdata.get(STATE_OCCUPIED) is True
            except Exception:  # noqa: BLE001
                continue
            rooms.append({
                "key": key,
                "entry_id": getattr(entry, "entry_id", None),
                "names": {n for n in (room_name, title) if n},
                "area": area or None,
                "occupied": occupied,
            })
        return rooms

    def _panel_target_areas(
        self,
        coordinator_id: str,
        hazard_type: str | None,
        location: str | None,
    ) -> list[str]:
        """Audience-based targeting (S1b.2). Sorted, de-duplicated area ids.

        T1 own room occupied; T2 a room of the same house zone occupied;
        T3 adjacent to an occupied room in EITHER direction; T4 (safety only)
        the hazard's own room. House-wide hazards ignore occupancy. Empty
        audience -> [] (caller sends nothing).
        """
        rooms = self._panel_rooms()
        if str(hazard_type or "").lower() in NM_PANEL_HOUSEWIDE_HAZARDS:
            return sorted({r["area"] for r in rooms if r["area"]})

        cm = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
        presence = None
        if cm is not None:
            try:
                presence = cm.coordinators.get("presence")
            except Exception:  # noqa: BLE001
                presence = None

        def _zone(room: dict[str, Any]) -> str | None:
            # L3: zone membership resolves data[room_name] with a raw
            # entry_id fallback (presence.py zone discovery): try both.
            if presence is None or not hasattr(presence, "get_room_zone"):
                return None
            z = presence.get_room_zone(room["key"])
            if z is None and room["entry_id"]:
                z = presence.get_room_zone(room["entry_id"])
            return z

        def _adj(room: dict[str, Any]) -> set[str]:
            if presence is None or not hasattr(presence, "get_adjacent_rooms"):
                return set()
            return set(presence.get_adjacent_rooms(room["key"]) or [])

        occ = [r for r in rooms if r["occupied"]]
        occ_keys = {r["key"] for r in occ}
        targets: set[str] = set(occ_keys)  # T1

        if NM_PANEL_TARGET_ZONE_ENABLED and occ:
            occ_zones = {z for z in (_zone(r) for r in occ) if z is not None}
            for r in rooms:
                z = _zone(r)
                if z is not None and z in occ_zones:
                    targets.add(r["key"])

        if NM_PANEL_TARGET_ADJACENT_ENABLED and occ:
            adj = {r["key"]: _adj(r) for r in rooms}
            for r in rooms:
                if adj.get(r["key"], set()) & occ_keys:  # R lists an occupied O
                    targets.add(r["key"])
            for o in occ:  # an occupied O lists R
                targets.update(adj.get(o["key"], set()))

        if NM_PANEL_TARGET_SOURCE_ROOM_ENABLED and coordinator_id == "safety":
            tokens = set(self._panel_location_tokens(location))
            for r in rooms:
                if r["names"] & tokens:
                    targets.add(r["key"])

        return sorted({
            r["area"] for r in rooms if r["key"] in targets and r["area"]
        })

    def _schedule_panel_delivery(
        self,
        coordinator_id: str,
        severity: Severity,
        title: str,
        message: str,
        hazard_type: str | None,
        location: str | None,
        log_row: bool = True,
    ) -> bool:
        """Synchronous gating + targeting, then one tracked delivery task.

        Gate order (S1b.3): switch off; coordinator allowlist; level map;
        operator silence (M4); night gate; dry-run; targeting. Returns True
        when a delivery task was scheduled. Never raises into the caller.
        """
        # 1. Off = byte-identical no-op: no has_service, no listener, no row.
        if not self._panel_channel_enabled:
            return False
        try:
            # (Kill switch: every caller already returns while suppressed,
            # and _panel_deliver re-checks _panel_live() under the lock.)
            # 2. Coordinator allowlist.
            if coordinator_id not in NM_PANEL_COORDINATORS:
                return False
            # 3. Level map.
            sev_name = getattr(severity, "name", str(severity))
            level = NM_PANEL_LEVEL_MAP.get(coordinator_id, {}).get(sev_name)
            if level is None:
                return False
            # 3a. Operator silence (M4) — same predicate as async_notify.
            if (
                severity != Severity.CRITICAL
                and self._silence_until
                and dt_util.utcnow() < self._silence_until
            ):
                return False
            # 4. Night gate (L1: the union predicate, base + extras).
            if self._panel_house_state() in NM_PANEL_NIGHT_STATES and not (
                coordinator_id == "safety"
                or is_life_safety_hazard(self.hass, hazard_type)
            ):
                return False
            lease_id = self._panel_lease_id(coordinator_id, hazard_type, location)
            # 5. Dry-run: one dry_run row (acknowledged=1, H2), no call.
            if self._dry_run_active:
                if log_row:
                    self._spawn_panel_task(
                        self._log_dry_run(
                            channel="panels", target=lease_id,
                            coordinator_id=coordinator_id, severity_str=sev_name,
                            title=title, hazard_type=hazard_type,
                            location=location, acknowledged=1,
                        ),
                        "ura_nm_panel_dry_run",
                    )
                return False
            # 6. Targeting.
            areas = self._panel_target_areas(coordinator_id, hazard_type, location)
            if not areas:
                _LOGGER.debug(
                    "NM panels: empty audience for %s — nothing sent", lease_id,
                )
                return False
        except Exception:  # noqa: BLE001
            _LOGGER.debug("NM panels: gating failed (swallowed)", exc_info=True)
            return False
        self._spawn_panel_task(
            self._panel_deliver(
                lease_id, areas, level,
                coordinator_id, sev_name, title, message, hazard_type, location,
                log_row,
            ),
            "ura_nm_panel_deliver",
        )
        return True

    async def _panel_call(
        self, service: str, data: dict[str, Any],
    ) -> dict[str, Any] | None:
        """One halo.* call (R2-9). Returns the response, or None on failure.

        Exceptions never propagate; health records the failure.
        """
        try:
            async with asyncio.timeout(NM_PANEL_CALL_TIMEOUT_S):
                resp = await self.hass.services.async_call(
                    HALO_DOMAIN, service, data,
                    blocking=True, return_response=True,
                )
        except TimeoutError:
            self._set_panel_health("error", f"{service}: timeout")
            return None
        except Exception as err:  # noqa: BLE001
            if type(err).__name__ == "ServiceNotFound":
                self._set_panel_health("absent")
            else:
                self._set_panel_health("error", f"{service}: {err!r}")
            return None
        return resp if isinstance(resp, dict) else {}

    def _panel_health_from_response(self, resp: dict[str, Any]) -> bool:
        """Map a halo.indicate response to channel health. True = shown/held."""
        results = set(resp.values())
        if "unavailable" in results:
            self._set_panel_health("unavailable")
        elif results & {"accepted", "suppressed_sleep"}:
            self._set_panel_health("ok")
        else:
            self._set_panel_health("no_surface")
        return bool(results & {"accepted", "suppressed_sleep"})

    async def _panel_deliver(
        self,
        lease_id: str,
        areas: list[str],
        level: str,
        coordinator_id: str,
        severity_str: str,
        title: str,
        message: str,
        hazard_type: str | None,
        location: str | None,
        log_row: bool,
    ) -> None:
        """indicate (+ retarget release) under the panel lock (M3)."""
        async with self._panel_lock:
            if not self._panel_live():
                return
            ttl_s = self._panel_ttl_s()
            old = self._panel_leases.get(lease_id)
            dropped = sorted(set(old["areas"]) - set(areas)) if old else []
            # Review A2: the id carries no severity; while the lease is held
            # (until release), a lower-severity re-notify never downgrades it.
            if old and _PANEL_LEVEL_RANK.get(old["level"], 0) > _PANEL_LEVEL_RANK.get(level, 0):
                level = old["level"]
            # Ledger first, then the await (R2-2 / S1b.4).
            self._panel_leases[lease_id] = {
                "areas": list(areas),
                "level": level,
                "expires_at": dt_util.utcnow().timestamp() + ttl_s,
            }
            resp = await self._panel_call("indicate", {
                "area_id": list(areas),
                "owner": NM_PANEL_OWNER,
                "id": lease_id,
                "level": level,
                "ttl_s": ttl_s,
            })
            if not self._panel_live():
                # Switch off / kill switch flipped during the await: take
                # back what was just shown (M3).
                self._panel_leases.pop(lease_id, None)
                await self._panel_call(
                    "release", {"owner": NM_PANEL_OWNER, "id": lease_id},
                )
                return
            if dropped:
                # Halo indicate only adds: retarget needs an explicit release.
                await self._panel_call("release", {
                    "owner": NM_PANEL_OWNER, "id": lease_id, "area_id": dropped,
                })
            if resp is None:
                return
            shown = self._panel_health_from_response(resp)
            if not log_row:
                return
            database = self.hass.data.get(DOMAIN, {}).get("database")
            if database is None:
                return
            try:
                # H2: a delivery record, never an ack target.
                await database.log_notification(
                    coordinator_id, severity_str, title, message,
                    hazard_type, location, None, "panels", 1 if shown else 0,
                    acknowledged=1,
                )
            except Exception:  # noqa: BLE001
                _LOGGER.debug("NM panels: log row failed (swallowed)", exc_info=True)

    def _panel_release_id(self, lease_id: str) -> None:
        """Release one URA lease: ledger pop now, halo.release in a task."""
        if not self._panel_channel_enabled:
            return
        self._panel_leases.pop(lease_id, None)
        self._spawn_panel_task(
            self._panel_release_task(lease_id), "ura_nm_panel_release",
        )

    def _panel_release_owner_wide(self) -> None:
        """Release every URA lease (kill switch). Never release_all."""
        if not self._panel_channel_enabled:
            return
        self._panel_leases.clear()
        self._spawn_panel_task(
            self._panel_release_task(None), "ura_nm_panel_release_owner",
        )

    async def _panel_release_task(self, lease_id: str | None) -> None:
        data: dict[str, Any] = {"owner": NM_PANEL_OWNER}
        if lease_id is not None:
            data["id"] = lease_id
        async with self._panel_lock:
            # Review B MED: a delivery queued ahead of this release (FIFO
            # lock) may have re-written the ledger after the caller's pop;
            # pop again under the lock so re-assert cannot resurrect it.
            if lease_id is None:
                self._panel_leases.clear()
            else:
                self._panel_leases.pop(lease_id, None)
            await self._panel_call("release", data)

    @callback
    def _handle_halo_ready(self, _event: Event) -> None:
        """Halo entry (re)started: re-assert URA leases.

        Subscribed only while the channel is on; _panel_reassert re-checks
        _panel_live() under the lock."""
        self._spawn_panel_task(self._panel_reassert(), "ura_nm_panel_reassert")

    async def _panel_reassert(self) -> None:
        """Re-send unexpired ledger entries with their REMAINING ttl (R2-2),
        then rebuild the restored ALERTING episode if the ledger lacks it
        (R2-1(a): after an HA restart the ledger is empty)."""
        async with self._panel_lock:
            if not self._panel_live():
                return
            now = dt_util.utcnow().timestamp()
            for lease_id, entry in list(self._panel_leases.items()):
                remaining = entry["expires_at"] - now
                if remaining <= 0:
                    self._panel_leases.pop(lease_id, None)
                    continue
                resp = await self._panel_call("indicate", {
                    "area_id": list(entry["areas"]),
                    "owner": NM_PANEL_OWNER,
                    "id": lease_id,
                    "level": entry["level"],
                    "ttl_s": int(max(NM_PANEL_TTL_S_MIN, min(
                        NM_PANEL_TTL_S_MAX, round(remaining),
                    ))),
                })
                if resp is not None:
                    self._panel_health_from_response(resp)
            data = self._active_alert_data
            rebuild = (
                self._alert_state in (AlertState.ALERTING, AlertState.REPEATING)
                and bool(data)
                and self._panel_lease_id(
                    data.get("coordinator_id"), data.get("hazard_type"),
                    data.get("location"),
                ) not in self._panel_leases
            )
        if rebuild:
            # Targeting recomputed now; same gates as any delivery.
            self._schedule_panel_delivery(
                data.get("coordinator_id", "unknown"), Severity.CRITICAL,
                data.get("title", ""), data.get("message", ""),
                data.get("hazard_type"), data.get("location"),
                log_row=False,
            )

    def _set_panel_health(self, status: str, detail: str | None = None) -> None:
        """Non-boolean status setter for the panels channel (M1).

        Review A4: does NOT feed the global ``_send_attempts`` /
        ``delivery_rate`` counters (a panel lease is not a message). ``ok``
        resets failures; ``error`` counts one and becomes ``degraded`` at 3
        consecutive failures (same threshold/semantics as
        ``_update_channel_health``, so the channel-status sensor surfaces it);
        ``absent`` / ``no_surface`` / ``unavailable`` / ``enabled`` / ``off``
        are states, not send outcomes.
        """
        health = self._channel_health.get("panels")
        if health is None:
            return
        if status == "ok":
            health["last_success"] = dt_util.utcnow().isoformat()
            health["failures"] = 0
        elif status == "error":
            health["failures"] = health.get("failures", 0) + 1
            if health["failures"] >= 3:
                status = "degraded"
        health["status"] = status
        health["detail"] = detail
        health["status_at"] = dt_util.utcnow().isoformat()

    def _update_channel_health(self, channel: str, success: bool) -> None:
        """Update channel health tracking."""
        self._send_attempts += 1
        if success:
            self._send_successes += 1
            if channel in self._notifications_by_channel:
                self._notifications_by_channel[channel] += 1
        else:
            self._send_failures += 1

        health = self._channel_health.get(channel)
        if not health:
            return
        if success:
            health["status"] = "ok"
            health["last_success"] = dt_util.utcnow().isoformat()
            health["failures"] = 0
        else:
            health["failures"] = health.get("failures", 0) + 1
            if health["failures"] >= 3:
                health["status"] = "degraded"
        # NM-IMESSAGE-OUTBOUND-DEAD-1: the single detection hook, message
        # channels only (tts / lights / panels are out of scope).
        if channel in NM_DIGEST_CHANNELS:
            self._dead_on_outcome(channel, success)

    # =========================================================================
    # NM-IMESSAGE-OUTBOUND-DEAD-1: dead message-channel episode
    # =========================================================================

    def _dead_on_outcome(self, channel: str, success: bool) -> None:
        """Advance channel's persisted failure clock; open an episode at N h.

        Sync (called from the sync producer). All async work goes through
        tracked tasks (_dead_spawn). Never raises into the send path.
        """
        try:
            if NM_CHANNEL_DEAD_ALERT_H <= 0:
                return
            now = self._dead_now()
            if not self._dead_clock_loaded:
                buf = self._dead_pending.setdefault(
                    channel,
                    {"success": False, "first_fail": None, "failures": 0},
                )
                if success:
                    buf.update(success=True, first_fail=None, failures=0)
                else:
                    if buf["first_fail"] is None:
                        buf["first_fail"] = now.isoformat()
                    buf["failures"] += 1
                return
            st = self._dead_clock.get(channel)
            if success:
                if st is None:
                    return  # no-op path: zero Store writes
                self._dead_close(channel)
                return
            if st is None:
                st = {
                    "failing_since": now.isoformat(),
                    "consecutive_failures": 0,
                    "opened_at": None,
                    "alerted_at": None,
                }
                self._dead_clock[channel] = st
                self._dead_schedule_save()
            st["consecutive_failures"] = int(st.get("consecutive_failures", 0)) + 1
            # The count is not a transition: mark it unsaved (teardown
            # flushes it) without a per-send Store write.
            self._dead_gen += 1
            self._channel_health[channel]["failing_since"] = st["failing_since"]
            self._dead_evaluate(channel, now)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("NM dead-channel clock update failed", exc_info=True)

    def _dead_evaluate(self, channel: str, now: datetime) -> None:
        """Schedule the episode emit when the threshold is crossed."""
        st = self._dead_clock.get(channel)
        if st is None or st.get("alerted_at") is not None:
            return
        if self._dead_emit_in_flight.get(channel):
            return
        if int(st.get("consecutive_failures", 0)) < NM_CHANNEL_DEAD_MIN_FAILURES:
            return
        since = self._dead_parse(st.get("failing_since"))
        if since is None:
            return
        if now - since < timedelta(hours=NM_CHANNEL_DEAD_ALERT_H):
            return
        self._dead_emit_in_flight[channel] = True
        if not self._dead_spawn(
            self._maybe_open_dead_channel_episode(channel, st["failing_since"]),
            f"ura_nm_channel_dead_{channel}",
        ):
            self._dead_emit_in_flight.pop(channel, None)

    def _dead_spawn(self, coro: Any, name: str) -> bool:
        """Run coro as a tracked background task (cancelled in teardown)."""
        if self._ls_torn_down:  # Review B B3: never spawn after teardown
            coro.close()
            return False
        task = self.hass.async_create_background_task(coro, name)
        if isinstance(task, asyncio.Task):
            self._dead_tasks.add(task)
            task.add_done_callback(self._dead_tasks.discard)
            return True
        coro.close()  # no loop-backed task (stub hass): never leak the coro
        return False

    def _dead_close(self, channel: str) -> None:
        """Close C's episode: clear state + Store entry, dismiss the PN."""
        self._dead_clock.pop(channel, None)
        self._channel_health[channel]["failing_since"] = None
        self._dead_schedule_save()
        self._dead_spawn(
            self._dead_dismiss(channel), f"ura_nm_channel_dead_dismiss_{channel}",
        )

    async def _dead_dismiss(self, channel: str) -> None:
        try:
            await self.hass.services.async_call(
                "persistent_notification", "dismiss",
                {"notification_id": f"{NM_CHANNEL_DEAD_PN_PREFIX}{channel}"},
                blocking=False,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("NM dead-channel dismiss failed", exc_info=True)

    def _dead_snapshot(self) -> dict[str, Any]:
        return {"channels": {c: dict(s) for c, s in self._dead_clock.items()}}

    @property
    def _dead_dirty(self) -> bool:
        """True while a transition has not reached the Store yet."""
        return self._dead_saved_gen < self._dead_gen

    def _dead_schedule_save(self) -> None:
        self._dead_gen += 1
        self._dead_spawn(self._dead_save_now(), "ura_nm_channel_dead_save")

    async def _dead_save_now(self) -> None:
        gen = self._dead_gen
        try:
            # One Store per NM (review B): HA's Store write lock is
            # per-instance and writes its latest data, so overlapping saves
            # serialise and the newest snapshot lands last.
            await self._dead_store().async_save(self._dead_snapshot())
            self._dead_saved_gen = max(self._dead_saved_gen, gen)
        except Exception:  # noqa: BLE001 — Store failure falls back to RAM
            _LOGGER.debug("NM dead-channel Store save failed", exc_info=True)

    def _dead_store(self) -> Any:
        """The single Store instance for this NM (load, saves, flush)."""
        if self._dead_store_obj is None:
            self._dead_store_obj = _dead_channel_store(self.hass)
        return self._dead_store_obj

    @staticmethod
    def _dead_parse(value: Any) -> datetime | None:
        """Parse a stored ISO timestamp; naive -> UTC; bad -> None."""
        if not isinstance(value, str):
            return None
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed

    def _dead_validate(self, st: Any) -> dict[str, Any] | None:
        """Validate one restored channel entry (review A); None = drop."""
        if not isinstance(st, dict):
            return None
        since = self._dead_parse(st.get("failing_since"))
        count = st.get("consecutive_failures")
        if (
            since is None or isinstance(count, bool)
            or not isinstance(count, int) or count < 1
        ):
            return None
        out: dict[str, Any] = {
            "failing_since": since.isoformat(),
            "consecutive_failures": count,
        }
        for key in ("opened_at", "alerted_at"):
            raw = st.get(key)
            if raw is None:
                out[key] = None
                continue
            parsed = self._dead_parse(raw)
            if parsed is None:
                return None
            out[key] = parsed.isoformat()
        return out

    async def _dead_load(self) -> None:
        """Load the persisted clock; never stops NM setup (review A)."""
        try:
            await self._dead_load_inner()
        except Exception:  # noqa: BLE001
            _LOGGER.warning(
                "NM dead-channel clock load failed; starting with an empty "
                "clock", exc_info=True,
            )
            self._dead_clock.clear()
            self._dead_pending.clear()
            self._dead_clock_loaded = True
            for ch in NM_DIGEST_CHANNELS:
                self._channel_health[ch]["failing_since"] = None

    async def _dead_load_inner(self) -> None:
        """Load the persisted clock and merge pre-load outcomes (review M2)."""
        if NM_CHANNEL_DEAD_ALERT_H <= 0:
            self._dead_pending.clear()
            self._dead_clock_loaded = True
            return
        stored: dict[str, Any] = {}
        try:
            data = await self._dead_store().async_load() or {}
            stored = dict(data.get("channels") or {})
        except Exception:  # noqa: BLE001
            _LOGGER.debug("NM dead-channel Store load failed", exc_info=True)
        changed = False
        dismiss: list[str] = []
        for ch in NM_DIGEST_CHANNELS:
            raw = stored.get(ch)
            if raw is not None:
                valid = self._dead_validate(raw)
                if valid is None:
                    _LOGGER.warning(
                        "NM dead-channel: dropping invalid stored entry for "
                        "%s: %r", ch, raw,
                    )
                    changed = True
                else:
                    self._dead_clock[ch] = valid
            buf = self._dead_pending.get(ch)
            if not buf:
                continue
            changed = True
            if buf["success"]:
                # A buffered success wins: the persisted episode is over.
                if self._dead_clock.pop(ch, None) is not None:
                    dismiss.append(ch)
            if buf["failures"] <= 0:
                continue
            cur = self._dead_clock.get(ch)
            if cur is None:
                self._dead_clock[ch] = {
                    "failing_since": buf["first_fail"],
                    "consecutive_failures": buf["failures"],
                    "opened_at": None,
                    "alerted_at": None,
                }
            else:
                buf_t = self._dead_parse(buf["first_fail"])
                cur_t = self._dead_parse(cur["failing_since"])
                if buf_t is not None and cur_t is not None and buf_t < cur_t:
                    cur["failing_since"] = buf["first_fail"]
                cur["consecutive_failures"] += buf["failures"]
        self._dead_pending.clear()
        self._dead_clock_loaded = True
        for ch in NM_DIGEST_CHANNELS:
            st = self._dead_clock.get(ch)
            self._channel_health[ch]["failing_since"] = (
                st["failing_since"] if st else None
            )
        for ch in dismiss:
            self._dead_spawn(
                self._dead_dismiss(ch), f"ura_nm_channel_dead_dismiss_{ch}",
            )
        if changed:
            self._dead_schedule_save()
        self._dead_sweep_unconfigured()
        now = self._dead_now()
        for ch in list(self._dead_clock):
            self._dead_evaluate(ch, now)

    def _dead_sweep_unconfigured(self) -> None:
        """Close episodes of channels now disabled (review M4): a disabled
        channel never sends, never succeeds, so it would never close."""
        if not self._dead_clock_loaded:
            return
        for ch, conf_key in _NM_CHANNEL_DEAD_ENABLE_KEYS.items():
            if ch in self._dead_clock and not self._channel_enabled(ch):
                self._dead_close(ch)

    async def _dead_write_anomaly(self, channel: str, st: dict[str, Any]) -> None:
        try:
            from .anomaly_event import (  # noqa: PLC0415
                AnomalyEvent,
                AnomalySeverity,
                AnomalyType,
                build_context_json,
            )
            database = self.hass.data.get(DOMAIN, {}).get("database")
            if database is None:
                return
            n = int(st.get("consecutive_failures", 0))
            await database.save_anomaly_event(AnomalyEvent(
                coordinator="notification",
                type="nm.channel_dead",
                severity=AnomalySeverity.WARNING,
                anomaly_type=AnomalyType.POINT_IN_TIME,
                detected_at=self._dead_now().isoformat(),
                payload=build_context_json(
                    source_signal="NM_CHANNEL_DEAD",
                    extra={
                        "channel": channel,
                        "failing_since": st.get("failing_since"),
                        "consecutive_failures": n,
                        "threshold_h": NM_CHANNEL_DEAD_ALERT_H,
                    },
                ),
                observed_value=float(n),
                sample_size=n,
            ))
        except Exception:  # noqa: BLE001
            _LOGGER.debug("NM dead-channel anomaly write failed", exc_info=True)

    async def _maybe_open_dead_channel_episode(
        self, channel: str, failing_since: str,
    ) -> None:
        """Open C's episode: anomaly row + persistent notification (once per
        episode, whatever happens to the alert), then one HIGH alert via
        fire_stuck_signal keyed on the episode (review H1)."""
        try:
            st = self._dead_clock.get(channel)
            if st is None or st.get("failing_since") != failing_since:
                return  # recovered (or a new episode) since scheduling
            n = int(st.get("consecutive_failures", 0))
            diagnosis = (
                f"{channel} has failed every send since {failing_since} "
                f"({n} tries). Alerts still go out on the other channels."
            )
            if st.get("opened_at") is None:
                st["opened_at"] = self._dead_now().isoformat()
                self._dead_schedule_save()
                await self._dead_write_anomaly(channel, st)
                try:
                    await self.hass.services.async_call(
                        "persistent_notification", "create",
                        {
                            "title": f"Notification channel dead: {channel}",
                            "message": diagnosis,
                            "notification_id": (
                                f"{NM_CHANNEL_DEAD_PN_PREFIX}{channel}"
                            ),
                        },
                        blocking=False,
                    )
                except Exception:  # noqa: BLE001
                    _LOGGER.debug("NM dead-channel PN failed", exc_info=True)
            from ._stuck_signal_nm import fire_stuck_signal  # noqa: PLC0415

            ok = await fire_stuck_signal(
                self.hass,
                NM_CHANNEL_DEAD_KIND,
                (channel, failing_since),
                diagnosis,
                remedy=(
                    f"Check the {channel} integration and its service. "
                    "The alert closes on its next successful send."
                ),
                title_override=f"Notification channel dead: {channel}",
                severity="HIGH",
            )
            if ok and self._dead_clock.get(channel) is st:
                st["alerted_at"] = self._dead_now().isoformat()
                self._dead_schedule_save()
        finally:
            self._dead_emit_in_flight.pop(channel, None)

    def _update_hourly_count(self) -> None:
        """Track notification count for the current hour (anomaly detection)."""
        now = dt_util.now()
        hour_idx = now.hour
        if hour_idx != self._current_hour_idx:
            # New hour — reset the slot
            self._current_hour_idx = hour_idx
            self._hourly_counts[hour_idx] = 0
        self._hourly_counts[hour_idx] += 1

    # =========================================================================
    # v4.6.2 D6: Routine shift notification handlers
    # =========================================================================

    @callback
    def _handle_regime_event(self, payload: dict) -> None:
        """Dispatch notification for a regime-shift event.

        Called synchronously on the event loop when SIGNAL_REGIME_EVENT_EMITTED
        fires. Uses entry.async_create_background_task to move the async work
        off the callback (Bug Class #19 — untracked tasks).
        """
        from ..const import DOMAIN as _DOMAIN
        cm_entry = self.hass.config_entries.async_get_entry(
            next(
                (
                    e.entry_id
                    for e in self.hass.config_entries.async_entries(_DOMAIN)
                    if e.data.get("entry_type") == "coordinator_manager"
                ),
                "",
            )
        )
        if cm_entry is None:
            # Fallback: create background task on hass (untracked but acceptable
            # here since NM lifecycle is tied to CoordinatorManager which holds
            # the CM entry — the task completes quickly).
            self.hass.async_create_background_task(
                self._dispatch_regime_notification(payload),
                "ura_regime_notification",
            )
        else:
            cm_entry.async_create_background_task(
                self.hass,
                self._dispatch_regime_notification(payload),
                "ura_regime_notification",
            )

    async def _dispatch_regime_notification(self, payload: dict) -> None:
        """Async body for regime-shift notification routing.

        Reads current notification_mode from CM entry.options at dispatch time
        so changes to the Select entity take effect without a restart.
        """
        from ..const import (
            CONF_ROUTINE_CHANGE_NOTIFICATION_MODE,
            CONF_ROUTINE_EVENT_COOLDOWN_DAYS,
            CONF_ROUTINE_EVENT_MIN_SEVERITY,
            DOMAIN as _DOMAIN,
        )

        # Read live mode from CM entry options
        cm_opts: dict = {}
        for entry in self.hass.config_entries.async_entries(_DOMAIN):
            if entry.data.get("entry_type") == "coordinator_manager":
                cm_opts = {**entry.data, **entry.options}
                break

        mode = cm_opts.get(CONF_ROUTINE_CHANGE_NOTIFICATION_MODE, "silent")

        if mode == "silent":
            _LOGGER.debug(
                "Regime event suppressed (mode=silent, person=%s)",
                payload.get("person_id"),
            )
            return

        person_id = payload.get("person_id", "unknown")
        severity = int(payload.get("severity", 0))
        time_bin = payload.get("time_bin")
        day_type = payload.get("day_type")

        if mode == "event":
            # v4.6.2 review fix B#3 (extended): RoutineEventMinSeverityNumber +
            # RoutineEventCooldownDaysNumber follow the URA Mirror Pattern
            # (RestoreEntity, no write-back to entry.options). Reading
            # entry.options would only return the install-time seed.
            # Read the live entity state instead.
            _ms = self.hass.states.get(
                "number.ura_coordinator_manager_routine_event_min_severity"
            )
            try:
                min_sev = (
                    int(float(_ms.state))
                    if _ms is not None and _ms.state not in ("unknown", "unavailable", None)
                    else int(cm_opts.get(CONF_ROUTINE_EVENT_MIN_SEVERITY, 1))
                )
            except (ValueError, TypeError):
                min_sev = int(cm_opts.get(CONF_ROUTINE_EVENT_MIN_SEVERITY, 1))
            if severity < min_sev:
                _LOGGER.debug(
                    "Regime event below severity floor (severity=%d < floor=%d, person=%s)",
                    severity, min_sev, person_id,
                )
                return

            database = self.hass.data.get(_DOMAIN, {}).get("database")
            # v4.6.2 review fix B#3 (extended): read cooldown from live entity
            # state (URA Mirror Pattern — Number doesn't write to entry.options).
            _cd = self.hass.states.get(
                "number.ura_coordinator_manager_routine_event_cooldown_days"
            )
            try:
                cooldown_days = (
                    int(float(_cd.state))
                    if _cd is not None and _cd.state not in ("unknown", "unavailable", None)
                    else int(cm_opts.get(CONF_ROUTINE_EVENT_COOLDOWN_DAYS, 30))
                )
            except (ValueError, TypeError):
                cooldown_days = int(cm_opts.get(CONF_ROUTINE_EVENT_COOLDOWN_DAYS, 30))
            if database is not None and time_bin is not None and day_type is not None:
                try:
                    last_notified = await database.get_regime_last_notified(
                        person_id, time_bin, day_type
                    )
                    if last_notified:
                        from datetime import timedelta as _td
                        last_dt = dt_util.parse_datetime(last_notified)
                        if last_dt and (dt_util.utcnow() - last_dt) < _td(days=cooldown_days):
                            _LOGGER.debug(
                                "Regime event in cooldown (person=%s, last=%s)",
                                person_id, last_notified,
                            )
                            return
                    # Record this notification for future cooldown checks
                    await database.upsert_regime_last_notified(
                        person_id,
                        time_bin,
                        day_type,
                        dt_util.utcnow().isoformat(),
                    )
                except Exception as e:
                    _LOGGER.warning(
                        "Regime cooldown check failed (person=%s): %s",
                        person_id, e, exc_info=True,
                    )

            _SEVERITY_NAMES = {0: "low", 1: "moderate", 2: "significant"}
            _TB_NAMES = {
                0: "overnight", 1: "early morning", 2: "morning",
                3: "afternoon", 4: "evening", 5: "night",
            }
            _DT_NAMES = {0: "weekday", 1: "weekend"}
            sev_name = _SEVERITY_NAMES.get(severity, str(severity))
            tb_name = _TB_NAMES.get(time_bin, f"bin {time_bin}")
            dt_name = _DT_NAMES.get(day_type, "")

            message = (
                f"Routine pattern shift detected for {person_id} "
                f"in {tb_name} {dt_name}. Severity: {sev_name}."
            )
            _LOGGER.info("Routine shift notification: %s", message)
            await self.async_notify(
                coordinator_id="bayesian",
                severity=Severity.LOW,
                title="Routine Pattern Shift",
                message=message,
                hazard_type=None,
                location=None,
            )

        elif mode == "weekly_digest":
            database = self.hass.data.get(_DOMAIN, {}).get("database")
            if database is not None:
                try:
                    anomaly_log_id = payload.get("anomaly_log_id", 0) or 0
                    await database.enqueue_regime_weekly_digest(
                        anomaly_log_id=anomaly_log_id,
                        person_id=person_id,
                        severity=severity,
                        queued_at=dt_util.utcnow().isoformat(),
                    )
                    _LOGGER.debug(
                        "Regime event queued for weekly digest (person=%s)", person_id
                    )
                except Exception as e:
                    _LOGGER.warning(
                        "Failed to enqueue regime weekly digest (person=%s): %s",
                        person_id, e, exc_info=True,
                    )

    @callback
    def _flush_regime_weekly_digest(self, _now: Any) -> None:
        """Trigger the weekly digest flush every Sunday at 09:00.

        async_track_time_change fires every day at 09:00; the weekday guard
        (weekday==6 for Sunday) ensures the digest only sends once per week.
        Background task so the @callback doesn't block the event loop.
        """
        from homeassistant.util import dt as _dt_util
        now = _dt_util.now()
        if now.weekday() != 6:  # 6 = Sunday
            return

        from ..const import DOMAIN as _DOMAIN
        cm_entry = None
        cm_opts: dict = {}
        for entry in self.hass.config_entries.async_entries(_DOMAIN):
            if entry.data.get("entry_type") == "coordinator_manager":
                cm_entry = entry
                cm_opts = {**entry.data, **entry.options}
                break

        from ..const import CONF_ROUTINE_CHANGE_NOTIFICATION_MODE
        mode = cm_opts.get(CONF_ROUTINE_CHANGE_NOTIFICATION_MODE, "silent")
        if mode != "weekly_digest":
            return

        # v4.6.2 review fix B#5: track the flush task against the CM entry so
        # it gets cancelled on entry unload (Bug Class #19). Falls back to
        # the untracked hass.async_create_background_task only when the CM
        # entry can't be resolved (shouldn't happen in practice).
        if cm_entry is not None:
            cm_entry.async_create_background_task(
                self.hass,
                self._send_regime_weekly_digest(),
                "ura_regime_weekly_digest",
            )
        else:
            _LOGGER.warning(
                "_flush_regime_weekly_digest: CM entry not found, using "
                "untracked task (will not cancel cleanly on unload)"
            )
            self.hass.async_create_background_task(
                self._send_regime_weekly_digest(),
                "ura_regime_weekly_digest",
            )

    async def _send_regime_weekly_digest(self) -> None:
        """Flush the weekly digest queue and send a single notification."""
        from ..const import DOMAIN as _DOMAIN
        database = self.hass.data.get(_DOMAIN, {}).get("database")
        if database is None:
            return
        try:
            rows = await database.flush_regime_weekly_digest_queue()
        except Exception as e:
            _LOGGER.warning(
                "Failed to flush regime weekly digest queue: %s", e, exc_info=True
            )
            return

        if not rows:
            _LOGGER.debug("Weekly regime digest: queue empty, nothing to send")
            return

        person_counts: dict[str, int] = {}
        for row in rows:
            pid = row.get("person_id", "unknown")
            person_counts[pid] = person_counts.get(pid, 0) + 1

        summary_parts = [
            f"{pid} ({cnt} change{'s' if cnt > 1 else ''})"
            for pid, cnt in sorted(person_counts.items())
        ]
        message = (
            f"Weekly routine digest: {', '.join(summary_parts)}. "
            f"Total events: {len(rows)}."
        )
        _LOGGER.info("Sending weekly routine digest: %s", message)
        await self.async_notify(
            coordinator_id="bayesian",
            severity=Severity.LOW,
            title="Weekly Routine Digest",
            message=message,
            hazard_type=None,
            location=None,
        )
