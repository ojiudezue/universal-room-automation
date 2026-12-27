"""Envoy write-verification tripwire.

Reads-only oracle-vs-commanded reconciliation for three battery-strategy
surfaces (reserve_soc, charge_from_grid, storage_mode). NEVER actuates
(invariant W-6 — see PLANNING_envoy_write_verification_and_redundancy.md).

Covers three operator-observed failure shapes:
  (a) local write rejected on dispatch tick
  (b) accepted locally but never propagates to the cloud (primary target)
  (c) applied then silently reverted at any later tick

Emits AnomalyEvent + optional Notification-Manager CRITICAL alerts. NM
alerts are latched per-surface once per day to avoid spam.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Optional

from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .energy_const import (
    CONF_CONDUCT_DISCHARGE_EPSILON_W,
    CONF_CONDUCT_ENABLED,
    CONF_CONDUCT_N_TICKS,
    CONF_CONDUCT_SOC_DEADBAND_PCT,
    CONF_PENDING_ATTEMPT_1_AGE_S,
    CONF_PENDING_ATTEMPT_2_AGE_S,
    CONF_PENDING_ATTEMPT_3_AGE_S,
    CONF_PENDING_MAX_ATTEMPTS,
    CONF_PENDING_STANDDOWN_COOLOFF_S,
    CONF_PENDING_WATCHDOG_ENABLED,
    DEFAULT_WRITE_VERIFY_WINDOW_S,
    ENVOY_RESERVE_UNIQUE_SUFFIX,
    ENVOY_SOC_UNIQUE_SUFFIX,
    STORAGE_MODE_CLOUD_TO_LOCAL,
    WRITE_VERIFY_NM_CRITICAL_AFTER_S,
    WRITE_VERIFY_NM_SURFACES,
    WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID,
    WRITE_VERIFY_SURFACE_RESERVE,
    WRITE_VERIFY_SURFACE_STORAGE_MODE,
)

if TYPE_CHECKING:
    from .energy import EnergyCoordinator

_LOGGER = logging.getLogger(__name__)


STATUS_OK = "ok"
STATUS_MISMATCH = "mismatch"
STATUS_REVERTED = "reverted"
STATUS_INCONCLUSIVE = "inconclusive"
STATUS_UNMAPPED = "unmapped"
STATUS_NO_DATA = "no_data"
STATUS_UNIT_MISMATCH = "unit_mismatch"
# v5.17.2 — a record retires to STALE when the strategy's CURRENT desire
# for the surface equals the oracle-observed value (i.e. the old command
# is no longer wanted; state has converged on the new intent). A stale
# record's `verified_at` is FROZEN at retirement time and it is NEVER
# re-checked, re-stamped, or counted toward mismatch/self-heal counters.
# A fresh schedule() on the same surface replaces the record wholesale
# and revives it normally.
STATUS_STALE = "stale"
# EC-ENPHASE-CONNECTIVITY-RESILIENCE-1 B2 (A2) — the service call itself
# RAISED (e.g. enphase_ev `ServiceValidationError`
# `charge_from_grid_toggle_not_applied` / `battery_settings_update_debounced`,
# Retry-After backoff, auth). Not STATUS_OK, so `is_reserve_verifiable`
# reads False with no code change there.
STATUS_DISPATCH_FAILED = "dispatch_failed"
# EC reserve oracle phase 2 D3 — the cloud oracle disagrees with the
# command but the TRUSTED local Envoy reserve sensor is strictly within the
# dispatch deadband of it: the gateway applied the write and the cloud read
# is stale. Never paged. Not STATUS_OK (is_reserve_verifiable stays False).
STATUS_CLOUD_STALE = "cloud_stale"
# EC reserve oracle phase 2 D5 — the service call raised enphase_ev
# `control_change_pending` (a second change inside its confirmation
# window). Deferred, not failed: no page; retried by the D1 rules.
STATUS_DISPATCH_DEFERRED = "dispatch_deferred"
# enphase_ev translation key for the deferred raise (control_updates.py).
CONTROL_CHANGE_PENDING_KEY = "control_change_pending"


# ═══════════════════════════════════════════════════════════════════════
# EC-ENPHASE-CONNECTIVITY-RESILIENCE-1 (v5.109.18) — CFG outcome witness
# (D1), write episodes + bounded paging (D2), CFG re-send backoff (D3),
# episode display (D5). PLANNING_ec_enphase_write_resilience.md.
# Enphase specifics (translation keys, enphase_ev cloud-state entities)
# stay in this write-verify layer (brand guard).
# ═══════════════════════════════════════════════════════════════════════
# enphase_ev refusal: "wait before changing battery settings again". Wait,
# not fail (D3): deferred, no dispatch_failed, next send at the next slot.
DEBOUNCED_KEY = "battery_settings_update_debounced"
_CFG_ERROR_TEXT: dict[str, str] = {
    DEBOUNCED_KEY: (
        "Enphase asked URA to wait before changing battery settings again"
    ),
    "charge_from_grid_toggle_not_applied": (
        "Enphase did not apply the charge-from-grid change"
    ),
    "charge_from_grid_unavailable": (
        "Enphase reports charge-from-grid is unavailable on this system "
        "right now"
    ),
}


def cfg_error_text(translation_key: Optional[str], exc_type: Optional[str]) -> str:
    """Plain page text for an enphase_ev refusal (D3 table)."""
    if translation_key in _CFG_ERROR_TEXT:
        return _CFG_ERROR_TEXT[translation_key]
    return (
        "Enphase cloud rejected the write "
        f"({translation_key or exc_type or 'error'})"
    )


# enphase_ev cloud-state entities (translation keys, resolved through the
# entity registry by platform + translation_key, never by entity_id).
ENPHASE_EV_PLATFORM = "enphase_ev"
ENPHASE_EV_TK_CLOUD_REACHABLE = "cloud_reachable"
ENPHASE_EV_TK_CLOUD_BACKOFF_ENDS = "cloud_backoff_ends"
ENPHASE_EV_TK_SERVICE_STATUS = "site_service_status"

# D2 page routing: the 9 write-landing alert types become episode evidence
# (no direct page). KEPT (daily latch, unchanged): write_churn,
# ev_toggle_tripwire, hardware_noncompliance.
EPISODE_ROUTED_ALERT_TYPES = frozenset({
    "cloud_write_leg_unavailable",
    "self_heal_starvation",
    "mismatch",
    "reverted",
    "persistent_mismatch",
    "dispatch_failed",
    "reserve_enforced_divergence",
    "pending_write_stuck",
    "pending_write_stuck_final",
    "pending_write_standdown",
})
EPISODE_SURFACES = (
    WRITE_VERIFY_SURFACE_RESERVE,
    WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID,
)

STAKES_S1 = "S1"
STAKES_S2 = "S2"
STAKES_S3 = "S3"
_STAKES_RANK = {STAKES_S3: 0, STAKES_S2: 1, STAKES_S1: 2}
_STAKES_PAGE_SEVERITY = {STAKES_S1: "critical", STAKES_S2: "high"}

# Per-sample verdicts.
V_GRID = "grid"
V_NOT_GRID = "not_grid"
V_UNDECIDED = "undecided"
V_MISSING = "missing"

# Outcomes.
OUT_PENDING = "pending"
OUT_LANDED = "landed"
OUT_LANDED_LATE = "landed_late"
OUT_NEVER = "never_landed"
OUT_ROLLED_BACK = "rolled_back"
OUT_CLOUD_DISAGREES = "cloud_disagrees"
OUT_UNDECIDED_NO_POWER = "undecided_no_power"
OUT_UNDECIDED_BAND = "undecided_band"
OUT_ABSTAIN_HEADROOM = "abstain_headroom"
OUT_ABSTAIN_RESERVE_PENDING = "abstain_reserve_pending"
_OUT_FALLBACK_ELIGIBLE = frozenset({
    OUT_UNDECIDED_NO_POWER, OUT_UNDECIDED_BAND,
    OUT_ABSTAIN_HEADROOM, OUT_ABSTAIN_RESERVE_PENDING,
})
# Fix-up round 2 D2-HIGH-1: outcomes that mean the wanted value is live.
_OUT_RESOLVED = frozenset({OUT_LANDED, OUT_LANDED_LATE, OUT_CLOUD_DISAGREES})
_OUT_DECISIVE = frozenset({
    OUT_LANDED, OUT_LANDED_LATE, OUT_NEVER, OUT_ROLLED_BACK,
    OUT_CLOUD_DISAGREES,
})


@dataclass
class CfgSample:
    """One witness sample. ``t`` = data time (the Envoy bundle's
    ``last_reported``); B/N/S in W, None = missing or stale."""

    t: datetime
    b: Optional[float]
    n: Optional[float]
    s: Optional[float]


def classify_cfg_sample(
    b: Optional[float], n: Optional[float], s: Optional[float],
    charge_w: float, off_w: float,
) -> str:
    """D1 meter-balance verdict for one sample (N = L + B - S, L >= 0).

    grid-charging iff G_lo = max(0, B - S) >= charge_w; not grid-charging
    iff G_hi = max(0, min(B, N)) < off_w; otherwise undecided. Any input
    None → missing."""
    if b is None or n is None or s is None:
        return V_MISSING
    g_lo = max(0.0, float(b) - float(s))
    if g_lo >= float(charge_w):
        return V_GRID
    g_hi = max(0.0, min(float(b), float(n)))
    if g_hi < float(off_w):
        return V_NOT_GRID
    return V_UNDECIDED


def classify_cfg_outcome(
    value: bool,
    send_at: datetime,
    samples: list,
    now: datetime,
    *,
    cloud_on: Optional[bool],
    cloud_changed_at: Optional[datetime],
    headroom: Optional[str],
    charge_w: float,
    off_w: float,
    on_window_s: float,
    off_window_s: float,
    late_s: float,
    confirm_s: float,
    unlanded_since: Optional[datetime] = None,
) -> str:
    """D1 outcome of the CFG write ``value`` sent at ``send_at`` (pure).

    v5.109.18 fix-up A-MED-1: ``never_landed`` is judged from
    ``unlanded_since`` (the episode open, or the rollback instant; default
    ``send_at``) over every sample since then, not from the latest re-send,
    so backoff re-sends cannot push a stuck write's page out. The latest
    send still anchors landed vs landed_late and the leg's window.

    Samples with data time <= ``send_at`` are ignored (they describe the
    state before the write). ``landed`` = a sample with the target verdict;
    ``landed_late`` only when a sample showed the OPPOSITE verdict after the
    leg's window closed and before the pass (the 5-min sweep cannot prove
    lateness from absence). ``never_landed`` only at ``late_s`` when every
    sample in the window was present and decided and none passed (INV-W5).
    After a landed pass, a cloud switch that changed after the send and now
    reads the opposite value: two consecutive samples with the opposite
    verdict → ``rolled_back``; a sample later than ``confirm_s`` after the
    cloud change still showing the commanded state → ``cloud_disagrees``.
    Headroom (ON only) is consulted only when the window closed with no
    pass, so it never overrides a landed sample."""
    target = V_GRID if value else V_NOT_GRID
    opposite = V_NOT_GRID if value else V_GRID
    window = float(on_window_s if value else off_window_s)
    post = []
    for smp in sorted(samples, key=lambda x: x.t):
        if smp.t <= send_at:
            continue
        post.append(
            (smp.t, classify_cfg_sample(smp.b, smp.n, smp.s, charge_w, off_w))
        )
    first_pass = next(
        (i for i, (_t, v) in enumerate(post) if v == target), None,
    )
    if first_pass is not None:
        late = any(
            v == opposite and (t - send_at).total_seconds() > window
            for t, v in post[:first_pass]
        )
        base = OUT_LANDED_LATE if late else OUT_LANDED
        if (
            cloud_on is not None
            and bool(cloud_on) != bool(value)
            and cloud_changed_at is not None
            and cloud_changed_at > send_at
        ):
            rb = classify_cfg_rollback(
                value, cloud_changed_at, samples,
                charge_w=charge_w, off_w=off_w, confirm_s=confirm_s,
            )
            if rb is not None:
                return rb
        return base
    elapsed = (now - send_at).total_seconds()
    if elapsed < window:
        return OUT_PENDING
    if value and headroom in (OUT_ABSTAIN_RESERVE_PENDING, OUT_ABSTAIN_HEADROOM):
        return headroom
    anchor = unlanded_since if unlanded_since is not None else send_at
    if anchor > send_at:
        anchor = send_at
    if (now - anchor).total_seconds() < float(late_s):
        return OUT_PENDING
    in_win = [
        classify_cfg_sample(smp.b, smp.n, smp.s, charge_w, off_w)
        for smp in sorted(samples, key=lambda x: x.t)
        if smp.t > anchor
        and (smp.t - anchor).total_seconds() <= float(late_s)
    ]
    if not in_win or V_MISSING in in_win:
        return OUT_UNDECIDED_NO_POWER
    if V_UNDECIDED in in_win:
        return OUT_UNDECIDED_BAND
    return OUT_NEVER


def classify_cfg_rollback(
    value: bool,
    flip_at: datetime,
    samples: list,
    *,
    charge_w: float,
    off_w: float,
    confirm_s: float,
) -> Optional[str]:
    """D1 rollback rule after a landed write (pure). The cloud switch read
    the opposite value from ``flip_at`` with no URA send of that value (a
    URA send of the opposite value supersedes the episode first). Two
    consecutive samples after the flip with the opposite verdict →
    ``rolled_back``; a sample later than ``confirm_s`` after the flip still
    showing the commanded state → ``cloud_disagrees`` (oracle wrong, battery
    fine); else None (not yet decided).

    v5.109.18 fix-up A-LOW-2: both opposite samples must fall within
    ``confirm_s`` of the flip (plan §D1)."""
    target = V_GRID if value else V_NOT_GRID
    opposite = V_NOT_GRID if value else V_GRID
    after = [
        (smp.t, classify_cfg_sample(smp.b, smp.n, smp.s, charge_w, off_w))
        for smp in sorted(samples, key=lambda x: x.t)
        if smp.t > flip_at
    ]
    for i in range(len(after) - 1):
        if (
            after[i][1] == opposite and after[i + 1][1] == opposite
            and (after[i + 1][0] - flip_at).total_seconds() <= float(confirm_s)
        ):
            return OUT_ROLLED_BACK
    if any(
        v == target and (t - flip_at).total_seconds() > float(confirm_s)
        for t, v in after
    ):
        return OUT_CLOUD_DISAGREES
    return None


def resend_slot_offset_s(k: int, base_s: float, factor: float, cap_s: float) -> float:
    """Capped exponential schedule (D3): slot k opens at
    ``sum_{i<k} min(base * factor**i, cap)`` after the anchor
    (300/2/3600 → +5, +15, +35, +75 min, then hourly).

    v5.109.18 fix-up A-LOW-1: factor is clamped to >= 1 and a cap <= 0
    falls back to the base, so offsets never stop growing."""
    base = float(base_s)
    fac = max(1.0, float(factor))
    cap = float(cap_s) if float(cap_s) > 0 else base
    total = 0.0
    step = base
    for _ in range(max(0, int(k))):
        total += min(step, cap)
        if step < cap:
            step *= fac
    return total


def episode_stakes(surface: str, value: Any, ctx: dict[str, Any]) -> str:
    """Pure stakes class of a write episode if it does not land (D2 table).

    CFG OFF: S1 in peak / mid_peak, else S3. CFG ON: S1 while an inclement
    pre-onset floor is registered; S2 when commanded reserve - SOC >
    ``DEFAULT_TOPUP_S2_GAP_PCT``; else S3. Reserve: S1 when the value is a
    protected (inclement / EVSE-hold) floor and the local witness reads
    below it; S2 for a raise; S3 for a lower."""
    from . import energy_const as _ec  # noqa: PLC0415
    if surface == WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID:
        if not value:
            # Rank the period against the season's bottom rate through the
            # shared TOU helper (no period-name literals here); a ctx built
            # without the ranked flag falls back to the helper's pinned rule.
            above = ctx.get("above_bottom")
            if above is None:
                from .energy_tou import above_bottom_rate  # noqa: PLC0415
                above = above_bottom_rate(None, None, ctx.get("period"))
            return STAKES_S1 if above else STAKES_S3
        if ctx.get("inclement_floor_active"):
            return STAKES_S1
        cmd = ctx.get("commanded_reserve")
        soc = ctx.get("soc")
        if (
            cmd is not None and soc is not None
            and float(cmd) - float(soc) > float(_ec.DEFAULT_TOPUP_S2_GAP_PCT)
        ):
            return STAKES_S2
        return STAKES_S3
    try:
        cmd = float(value)
    except (TypeError, ValueError):
        return STAKES_S3
    local = ctx.get("local_reserve")
    floors = ctx.get("protected_floors") or ()
    # v5.109.18 fix-up A-HIGH-1: the commanded value may be the floor's
    # same-value nudge (`_nudge_value`); S1 = the witness reads below the
    # FLOOR itself.
    if local is not None:
        for f in floors:
            try:
                if _matches_desire(int(round(cmd)), int(round(float(f)))) and (
                    float(local) < float(f)
                ):
                    return STAKES_S1
            except (TypeError, ValueError):
                continue
    observed = ctx.get("observed_reserve")
    if observed is not None and cmd > float(observed):
        return STAKES_S2
    return STAKES_S3


@dataclass
class WriteEpisode:
    """D2 write episode (RAM only; restart = none)."""

    episode_id: str
    surface: str
    value: Any
    opened_at: datetime
    sends: list = field(default_factory=list)
    suppressed: int = 0
    last_suppress_reason: Optional[str] = None
    last_send_at: Optional[datetime] = None
    slot_k: int = 1
    slot_anchor: Optional[datetime] = None
    stakes: str = STAKES_S3
    stakes_period: Optional[str] = None
    stakes_at_last_send: str = STAKES_S3
    bypass_used: bool = False
    rollback_resend_due: bool = False
    rollback_seen: bool = False
    physics_outcome: Optional[str] = None
    outcome: str = OUT_PENDING
    outcome_at: Optional[datetime] = None
    fallback: bool = False
    evidence: list = field(default_factory=list)
    cloud_ok: bool = False
    samples: list = field(default_factory=list)
    first_page: Optional[str] = None
    escalated: bool = False
    summary_sent: bool = False
    close_sent: bool = False
    cloud_disagrees_logged: bool = False
    pages: list = field(default_factory=list)
    last_error: Optional[str] = None
    service_status: Any = None
    hold_until: Optional[datetime] = None
    landed_detail: Optional[str] = None
    # D1 epoch: the latest send (window start) while not landed; the
    # landing send's epoch while landed; reset to the confirmation time on
    # a rollback.
    epoch_at: Optional[datetime] = None
    landed_at: Optional[datetime] = None
    landed_epoch: Optional[datetime] = None
    cloud_flip_at: Optional[datetime] = None
    flip_resolved: Optional[datetime] = None
    # v5.109.18 fix-up A-MED-1: never_landed is judged from here (episode
    # open, the first real send of an evidence-opened episode, or the
    # rollback instant), not from the latest re-send.
    unlanded_since: Optional[datetime] = None
    # v5.109.18 fix-up: when the first page went out (page memory, B4/B5).
    first_page_at: Optional[datetime] = None
    # D-MED-4: one re-arm of the page latches after a resolved close.
    repaged: bool = False
    # Fix-up round 3 D3-MED-3: an episode that adopted a restored reserve
    # page carries the page's nudge pair (None + unknown=True: pair lost).
    restored_pair: Optional[tuple] = None
    restored_pair_unknown: bool = False


def _matches_desire(commanded: int, desire: int) -> bool:
    """EC reserve oracle phase 2 fix-up HIGH-2: True iff ``commanded`` is
    ``desire`` or its D2 same-value-drop nudge (`_nudge_value(desire)`)."""
    from .energy_battery import _nudge_value  # noqa: PLC0415 — lazy, no cycle
    return int(commanded) == int(desire) or int(commanded) == _nudge_value(
        int(desire)
    )


def _same_reserve_desire(a: Any, b: Any) -> bool:
    """v5.109.18 fix-up A-HIGH-1: True iff reserve values ``a`` and ``b`` are
    the same desire (equal, or one is the other's same-value nudge). Reuses
    `_matches_desire` in both directions (the plain/nudge alternation of
    `_reserve_emit_value`). Unparseable → False."""
    try:
        ia, ib = int(round(float(a))), int(round(float(b)))
    except (TypeError, ValueError):
        return False
    return _matches_desire(ia, ib) or _matches_desire(ib, ia)


def _same_reserve_desire_tracked(a: Any, b: Any, battery: Any) -> bool:
    """v5.109.18 fix-up round 2 D2-LOW-1: equal values are one desire; a
    nudge-distance pair is one desire ONLY when it is the nudge URA itself
    applied (`_reserve_last_nudge_pair`, stamped where the nudge is emitted).
    A slider move 30 -> 31 is a new desire."""
    try:
        ia, ib = int(round(float(a))), int(round(float(b)))
    except (TypeError, ValueError):
        return False
    if ia == ib:
        return True
    if not _same_reserve_desire(ia, ib):
        return False
    pair = getattr(battery, "_reserve_last_nudge_pair", None)
    try:
        return pair is not None and {int(pair[0]), int(pair[1])} == {ia, ib}
    except (TypeError, ValueError, IndexError):
        return False


def _coerce_nudge_pair(pair: Any) -> Optional[tuple[int, int]]:
    """Fix-up round 3 D3-MED-3: a persisted nudge pair, or None."""
    try:
        if pair is None or len(pair) != 2:
            return None
        return (int(pair[0]), int(pair[1]))
    except (TypeError, ValueError):
        return None


def _normalize_percent(
    raw: Any, unit: Optional[str]
) -> tuple[Optional[float], bool]:
    """Normalize a numeric reading intended to be a percentage.

    Returns ``(value_or_none, is_percent_unit)``. Accepts:
      - "%" or None (assume %) → returned as-is
      - fractional 0-1 → multiplied by 100 (with is_percent_unit=False so
        the caller may flag a wiring/units anomaly)
    """
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return None, False
    u = (unit or "").strip()
    if u in ("", "%"):
        return v, True
    # Unknown unit — return the value but mark as non-percent so the
    # caller can flag it as a distinct WIRING anomaly (not "reverted").
    return v, False


@dataclass
class _VerifyRecord:
    """Last outcome per surface for the diagnostic attrs."""

    commanded: Any = None
    oracle_seen: Any = None
    verified_at: Optional[str] = None
    status: str = STATUS_NO_DATA
    # Rider (2026-07-13, B-LOW-2 close): True iff this record was
    # rehydrated from KV on restart. Surfaced verbatim in the
    # `last_verified_write_*` display attr so operators can distinguish
    # a pre-restart verified outcome from a post-restart fresh one.
    # Timestamps (`verified_at`) are PRESERVED across restore so age
    # renders honestly. Cleared as soon as `_check` writes a fresh
    # outcome to this surface (the RAM record is replaced wholesale).
    restored: bool = False


@dataclass
class _MismatchCounts:
    """Rolling 24h mismatch counts per surface."""

    counts: dict[str, list[datetime]] = field(default_factory=dict)

    def increment(self, surface: str) -> None:
        self.counts.setdefault(surface, []).append(dt_util.utcnow())

    def value(self, surface: str) -> int:
        cutoff = dt_util.utcnow() - timedelta(hours=24)
        arr = self.counts.get(surface, [])
        # prune
        arr[:] = [t for t in arr if t >= cutoff]
        return len(arr)


@dataclass
class _ReserveWitnessConfirm:
    """EC reserve false-revert fix-up D1 — remembered witness confirmation.

    A trusted native-Envoy reserve reading strictly within the dispatch
    deadband of the commanded value ``value``, first seen at ``first_at``
    (>= the ledger's commanded_at), last re-seen at ``last_at``. The cloud
    oracle raw value read at the FIRST stamp is ``cloud_at_first`` (V);
    the sweep gate qualifies only while the cloud still reads V. RAM only.
    """

    value: float
    first_at: datetime
    last_at: datetime
    cloud_at_first: float


class WriteVerifier:
    """Schedule, wait, compare — the delayed reconciliation loop.

    Reused pattern: ``ComplianceTracker.schedule_check`` at
    ``coordinator_diagnostics.py:352`` — same "schedule a delayed compare,
    emit an anomaly on mismatch" shape. This class is a battery-write
    specialization with a 15-min window (vs Compliance's 2 min) and a
    per-surface NM trip latch (reuses the pattern at
    ``energy.py:317`` — ``_fill_priority_nm_trip_date``).
    """

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: "EnergyCoordinator",
        verify_window_s: int = DEFAULT_WRITE_VERIFY_WINDOW_S,
    ) -> None:
        self.hass = hass
        self._coord = coordinator
        self._verify_window_s = int(verify_window_s)
        # Per-surface last verified outcome (RAM only; attrs surface it).
        self._records: dict[str, _VerifyRecord] = {
            s: _VerifyRecord() for s in WRITE_VERIFY_NM_SURFACES
        }
        # Per-surface NM trip latch — ISO date string (YYYY-MM-DD).
        self._nm_trip_date_by_surface: dict[str, str] = {}
        # Rolling 24h mismatch counters.
        self._mismatch_counts = _MismatchCounts()
        # Reversion coalesce — one anomaly per standing reversion per surface.
        self._last_reversion_at_by_surface: dict[str, datetime] = {}
        # NM alerts cycle 1 D7b: when a surface's first divergence alert
        # (mismatch / reverted) fired; cleared when the surface verifies or
        # retires STALE. In memory: after a restart a still-REVERTED surface
        # re-seeds it on its first sweep (escalation clock restarts at boot).
        self._first_div_alert_at: dict[str, datetime] = {}
        # Once-per-boot INFO log for disabled surfaces (no oracle configured).
        self._disabled_logged: set[str] = set()
        # Fix-up A/B-HIGH-1 — per-surface pending-check cancel handle.
        # schedule() cancels prior handle before scheduling; cancel_all()
        # (Fix-up B-HIGH-3, Bug Class #38) cancels all on teardown.
        self._pending_by_surface: dict[str, Any] = {}
        # Fix-up A-MED-1 fallback log throttling.
        self._last_soc_fallback_state: Optional[str] = None
        # Review B-H1-1 (2026-07-13) — track the commanded value each
        # surface's pending check is waiting on. If the SAME value is
        # re-dispatched (self-heal loop against a persistently uncooperative
        # cloud leg), we let the existing check mature rather than
        # cancel+reschedule forever (which starves the 15-min compare).
        self._pending_commanded_by_surface: dict[str, Any] = {}
        # Review B-H1-1 — per-surface count of consecutive self-heal
        # re-dispatches (same value). At N=3 we emit a
        # write_verification_failed-class anomaly + fire NM (once/day latch)
        # so the alarm is not maskable by the heal loop even if no check
        # ever matures.
        self._self_heal_consecutive: dict[str, int] = {}
        # Review A-MED-1 = B-H1-2 — per-surface count of consecutive
        # cycles where the cloud (write) target read unavailable/unknown.
        # At N=3 we hold, emit a once/day "cloud write leg unavailable"
        # anomaly + fire NM, and only retry at a 6-cycle backoff.
        self._unavailable_consecutive: dict[str, int] = {}
        self._unavailable_backoff_ticks: dict[str, int] = {}
        # B2 (A4) — rolling per-surface dispatch stamps for the churn
        # trip-wire + per-surface ISO-date latch (one alarm per day).
        self._dispatch_stamps: dict[str, list[datetime]] = {}
        self._churn_alarm_date: dict[str, str] = {}
        # EC-EV-TOGGLE-TRIPWIRE-1 — rolling per-EVSE strategy-toggle
        # stamps (switch.turn_on + switch.turn_off, excluding
        # force-charge/operator paths) + per-local-day latch (one alert
        # per EVSE per calendar day). In-memory only; restart resets.
        self._ev_toggle_stamps: dict[str, list[datetime]] = {}
        self._ev_toggle_alarm_date: dict[str, str] = {}

        # ─── v5.19.0 behavioral write-verify state ────────────────────
        # D1 CONDUCT — reserve-surface only. Consecutive-tick counter,
        # episode start, last evaluation reason (populated for
        # observability), and a per-episode alarm latch so a single
        # standing episode = exactly one anomaly + one NM per day.
        self._conduct_consec: dict[str, int] = {}
        self._conduct_episode_started_at: dict[str, Optional[datetime]] = {}
        self._conduct_last_soc: dict[str, Optional[float]] = {}
        self._conduct_last_discharge_w: dict[str, Optional[float]] = {}
        self._conduct_last_commanded: dict[str, Any] = {}
        self._conduct_last_abstain_reason: dict[str, Optional[str]] = {}
        self._conduct_alarm_latched_at: dict[str, Optional[datetime]] = {}
        # D2 PENDING watchdog — per-surface episode state. `commanded_at`
        # is the anchor: a new commanded_at value opens a fresh episode
        # and resets attempts. `attempts_fired` grows 0→3; at 3 with
        # divergence still standing we HARD STAND-DOWN and pin
        # `standdown_at`; resumes on convergence, fresh commanded_at, or
        # cool-off expiry (then one fresh probe attempt).
        self._pending_episode_at: dict[str, Optional[datetime]] = {}
        self._pending_attempts_fired: dict[str, int] = {}
        self._pending_last_attempt_at: dict[str, Optional[datetime]] = {}
        self._pending_standdown_at: dict[str, Optional[datetime]] = {}
        self._pending_cooloff_probe_fired: dict[str, bool] = {}
        self._pending_last_divergence_age_s: dict[str, Optional[float]] = {}
        self._pending_last_oracle: dict[str, Any] = {}
        # Fix-up ROOT 2 (D-HIGH-3) — value at hard stand-down. Used by:
        #   (a) `is_standdown_active_for_value` — the normal `_result`
        #       dispatch leg skips same-value re-dispatch of a stuck
        #       surface (auto-resume when effective desire changes).
        #   (b) `is_pending_episode_active` — during a pending episode the
        #       overlapping `self_heal_starvation` alarm is suppressed so
        #       the more-specific alarm owns the surface.
        self._pending_standdown_value: dict[str, Any] = {}
        # EC-SELFHEAL-UNEXPLAINED-RESENDS-1: one INFO line per instance
        # when the Envoy reserve sensor cannot be resolved as the witness.
        self._reserve_witness_unresolved_logged: bool = False
        # EC reserve oracle phase 2 D3 — per-site cloud-stale anomaly
        # latches, keyed on the effective desire (None = clear). One
        # `reserve_cloud_oracle_stale` anomaly per (site, desire) episode;
        # cleared when the cloud matches the command.
        self._cloud_stale_check_latch: Optional[tuple] = None
        self._cloud_stale_sweep_latch: Optional[tuple] = None
        # EC reserve false-revert fix-up D1 — remembered witness
        # confirmation (RAM only; restart = None) and the ONE per-sweep
        # witness read `(C, T_c, local, reason)` cached for the D3 gate.
        self._reserve_witness_confirm: Optional[_ReserveWitnessConfirm] = None
        self._sweep_witness: Optional[tuple] = None
        # D4 — enforced-vs-effective-desire dwell (RAM only; restart = 0).
        self._enforced_divergence_since: Optional[datetime] = None
        self._enforced_divergence_s: float = 0.0
        self._enforced_divergence_fired: bool = False
        # D5 — surfaces with an open `control_change_pending` episode
        # (one coalesced anomaly per episode; closed by the next
        # successful dispatch on that surface).
        self._deferred_episode_open: set[str] = set()
        # EC-ENPHASE-CONNECTIVITY-RESILIENCE-1 D2/D3 — one open write
        # episode per surface (CFG, reserve). RAM only (plan §8: a restart
        # sends on the first tick and may page once more). Sibling of
        # `_deferred_episode_open`, which is NOT touched.
        self._write_episodes: dict[str, WriteEpisode] = {}
        # D5 display: last CFG outcome (survives the episode's close).
        self._cfg_outcome: Optional[str] = None
        self._cfg_outcome_at: Optional[datetime] = None
        # D5 zero-fire trip-wire state.
        self._cfg_on_dates: dict[str, datetime] = {}
        self._cfg_decisive_at: Optional[datetime] = None
        self._cfg_witness_silent_fired_at: Optional[datetime] = None

    # ------------------------------------------------------------------
    # Blind-window guard predicate (see PLANNING_ec_blind_window_evse_guard.md)
    # ------------------------------------------------------------------
    def is_reserve_verifiable(self) -> bool:
        """Return True iff the reserve write path has a fresh verified outcome.

        Coarse predicate consumed by the blind-window EVSE guard: "can we
        prove a reserve command took right now?" A False here means the
        reserve write path is unverifiable (stale/no-data/pending beyond
        the attempt-3 watchdog), which is the second half of the guard's
        entry predicate (the first half being `blind_hold_active`).

        Fix-up A-CRIT-1 (Batch 1) — RULING enforced here:
          (a) Only STATUS_OK counts as verifiable. STATUS_STALE is EXPLICITLY
              excluded: a STALE record has been retired (its `verified_at` is
              frozen at retirement time and never re-checked) — a resting
              STALE record cannot prove a live-write took NOW. Previously
              STALE returned True which made the guard's entry predicate
              unable to fire during a quiet outage between write episodes.
          (b) `verified_at` must be fresher than `CONF_RESERVE_VERIFIABLE_MAX_AGE_S`.
              Between write episodes an OK record rests indefinitely; without
              a freshness bound the predicate would report the reserve write
              path healthy forever, blinding the guard during a live outage
              that started AFTER the last successful verify.
          (c) The cloud oracle for the reserve surface must be READABLE now.
              An oracle-unreadable condition (envoy blind / entity
              unavailable / no oracle configured) means we CANNOT prove the
              write took right now regardless of what the record says.

        REUSES the existing per-surface status vocabulary (STATUS_*).
        Considers the RESERVE surface only — the guard's invariant is
        battery-reserve-specific.
        """
        try:
            # (c) Oracle-readability precondition — evaluated FIRST so a
            # blind oracle short-circuits even a fresh OK record. When the
            # cloud (or its integration) is dark, the last-known outcome
            # is not evidence about NOW.
            from .energy_const import CONF_RESERVE_VERIFIABLE_MAX_AGE_S
            oracle = self._oracle_entity_for(WRITE_VERIFY_SURFACE_RESERVE)
            if not oracle:
                return False
            oracle_probe = self._read_oracle_raw(oracle)
            if oracle_probe is None:
                return False

            rec = self._records.get(WRITE_VERIFY_SURFACE_RESERVE)
            if rec is None:
                return False

            # (a) OK-only. STATUS_STALE, NO_DATA, INCONCLUSIVE, MISMATCH,
            # REVERTED, UNMAPPED, UNIT_MISMATCH — none of these prove the
            # write took right now.
            if rec.status != STATUS_OK:
                return False

            # A pending episode past the attempt-3 watchdog age is by
            # contract "unverifiable" even if the RAM record still reads OK
            # (episode may have been armed post-OK).
            if self.is_pending_episode_active(WRITE_VERIFY_SURFACE_RESERVE):
                return False

            # (b) Freshness gate. Reuse the existing 600s stamp-age gate
            # style used at ~line 815 for `_desired_stamped_at`. Value 0
            # disables the gate (kill-switch for emergency backout).
            max_age = int(CONF_RESERVE_VERIFIABLE_MAX_AGE_S)
            if max_age > 0:
                if not rec.verified_at:
                    return False
                try:
                    stamp = dt_util.parse_datetime(rec.verified_at)
                except Exception:  # noqa: BLE001
                    stamp = None
                if stamp is None:
                    return False
                # tz-aware / tz-naive alignment: match `now` to `stamp`'s
                # awareness so the subtraction never raises. Production HA
                # emits aware ISO from `dt_util.utcnow().isoformat()`; test
                # mocks bind naive `datetime.utcnow`. Both cases yield a
                # valid `age_s`.
                now = dt_util.utcnow()
                try:
                    if stamp.tzinfo is None and now.tzinfo is not None:
                        stamp = stamp.replace(tzinfo=now.tzinfo)
                    elif stamp.tzinfo is not None and now.tzinfo is None:
                        stamp = stamp.replace(tzinfo=None)
                    age_s = (now - stamp).total_seconds()
                except Exception:  # noqa: BLE001
                    return False
                if age_s > float(max_age):
                    return False

            return True
        except Exception:  # noqa: BLE001 — defensive; guard is a read-only oracle
            return False

    # ------------------------------------------------------------------
    # Cloud oracle entity id resolution (respects operator overrides)
    # ------------------------------------------------------------------
    def _oracle_entity_for(self, surface: str) -> Optional[str]:
        """Resolve cloud-oracle entity id for a surface via battery
        strategy's ``_get_entity`` choke point.

        Uses new logical keys wired into ``_build_entity_map`` and
        default constants from ``energy_const``.
        """
        try:
            battery = getattr(self._coord, "_battery", None)
            if battery is None:
                return None
            from .energy_const import (
                DEFAULT_CLOUD_CHARGE_FROM_GRID_ORACLE_ENTITY,
                DEFAULT_CLOUD_RESERVE_ORACLE_ENTITY,
                DEFAULT_CLOUD_STORAGE_MODE_ORACLE_ENTITY,
            )
            key_map = {
                WRITE_VERIFY_SURFACE_RESERVE: (
                    "cloud_reserve_oracle",
                    DEFAULT_CLOUD_RESERVE_ORACLE_ENTITY,
                ),
                WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID: (
                    "cloud_charge_from_grid_oracle",
                    DEFAULT_CLOUD_CHARGE_FROM_GRID_ORACLE_ENTITY,
                ),
                WRITE_VERIFY_SURFACE_STORAGE_MODE: (
                    "cloud_storage_mode_oracle",
                    DEFAULT_CLOUD_STORAGE_MODE_ORACLE_ENTITY,
                ),
            }
            key, default = key_map.get(surface, (None, None))
            if key is None:
                return None
            return battery._get_entity(key, default)  # noqa: SLF001
        except Exception:  # noqa: BLE001
            _LOGGER.debug("oracle entity resolution failed", exc_info=True)
            return None

    def _local_entity_for(self, surface: str) -> Optional[str]:
        """H1 (2026-07-13) — resolve LOCAL (Envoy/Enpower) entity id for
        a surface as the SECONDARY WITNESS under cloud-first writes.

        RESERVE (EC-SELFHEAL-UNEXPLAINED-RESENDS-1, 2026-10-18): prefer the
        local Envoy ``sensor.envoy_<serial>_reserve_battery_level`` found
        via the entity registry (``_envoy_reserve_sensor_eid``). The
        Enpower ``reserve_soc_number`` read only 10.0/unavailable since
        2026-08-05 and is used ONLY when that sensor is not RESOLVABLE
        (registry miss / disabled / non-Envoy SOC anchor) — never because
        the sensor's state is unavailable (callers abstain on that).

        Under cloud-first writes, the cloud oracle reflects the APPLIED
        state (with lag). The local entity is what the on-house gateway
        actually shows; when local and cloud disagree beyond the verify
        window, that's the "gateway didn't hear it" signal — distinct
        from a cloud-side reversion. Storage_mode is currently excluded
        (local `select.enpower_*_storage_mode` values may differ in
        vocabulary; a future fix-up can extend witness coverage).
        """
        try:
            battery = getattr(self._coord, "_battery", None)
            if battery is None:
                return None
            from .energy_const import (
                DEFAULT_CHARGE_FROM_GRID_ENTITY,
                DEFAULT_RESERVE_SOC_ENTITY,
                DEFAULT_STORAGE_MODE_ENTITY,
            )
            key_map = {
                WRITE_VERIFY_SURFACE_RESERVE: (
                    "reserve_soc_number",
                    DEFAULT_RESERVE_SOC_ENTITY,
                ),
                WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID: (
                    "charge_from_grid",
                    DEFAULT_CHARGE_FROM_GRID_ENTITY,
                ),
                WRITE_VERIFY_SURFACE_STORAGE_MODE: (
                    "storage_mode",
                    DEFAULT_STORAGE_MODE_ENTITY,
                ),
            }
            key, default = key_map.get(surface, (None, None))
            if key is None:
                return None
            if surface == WRITE_VERIFY_SURFACE_RESERVE:
                envoy_eid = self._envoy_reserve_sensor_eid(battery)
                if envoy_eid is not None:
                    return envoy_eid
            # Pass role="read" so the failover flag DOES NOT redirect us
            # back to the cloud entity — we want the raw local leg here.
            return battery._get_entity(key, default, role="read")  # noqa: SLF001
        except Exception:  # noqa: BLE001
            _LOGGER.debug("local entity resolution failed", exc_info=True)
            return None

    def _envoy_reserve_sensor_eid(self, battery: Any) -> Optional[str]:
        """Resolve the Envoy reserve sensor via the entity registry.

        Anchor = configured SOC entity (``battery_soc``); it must be an
        ``enphase_envoy`` registry entry whose unique_id ends in
        ``ENVOY_SOC_UNIQUE_SUFFIX``. Serial = the unique_id prefix. The
        witness is the ``sensor`` (domain filter is load-bearing: the
        Enpower ``number`` carries the same ``_reserve_soc`` suffix) with
        unique_id ``<serial>ENVOY_RESERVE_UNIQUE_SUFFIX``, and must not be
        disabled (a disabled entry never gets a state → the watchdog would
        abstain forever). Resolvability is a REGISTRY property; the
        sensor's state is not consulted here. None → caller falls back;
        INFO logged once per instance. No caching (registry is cheap).
        """
        try:
            anchor = battery._get_entity("battery_soc")  # noqa: SLF001
            if anchor:
                from homeassistant.helpers import entity_registry as er
                reg = er.async_get(self.hass)
                ent = reg.async_get(anchor)
                uid = str(getattr(ent, "unique_id", "") or "")
                if (
                    ent is not None
                    and getattr(ent, "platform", None) == "enphase_envoy"
                    and uid.endswith(ENVOY_SOC_UNIQUE_SUFFIX)
                ):
                    serial = uid[: -len(ENVOY_SOC_UNIQUE_SUFFIX)]
                    eid = reg.async_get_entity_id(
                        "sensor",
                        "enphase_envoy",
                        f"{serial}{ENVOY_RESERVE_UNIQUE_SUFFIX}",
                    ) if serial else None
                    if eid:
                        sen = reg.async_get(eid)
                        if (
                            sen is not None
                            and getattr(sen, "disabled_by", None) is None
                        ):
                            return eid
        except Exception:  # noqa: BLE001
            _LOGGER.debug("envoy reserve sensor resolution failed", exc_info=True)
        if not self._reserve_witness_unresolved_logged:
            self._reserve_witness_unresolved_logged = True
            _LOGGER.info(
                "WriteVerifier: reserve witness — Envoy reserve sensor not "
                "resolved (SOC anchor not enphase_envoy, sensor not "
                "registered, or disabled); using the configured reserve "
                "number as the local witness",
            )
        return None

    # ------------------------------------------------------------------
    # EC reserve oracle phase 2 D1.1 — the ONE trust rule for the local
    # reserve witness (consumers: `_reserve_action`, D3 `_local_confirms`,
    # D4 dwell). Stream tier dropped (D0-P5 NO-GO, rev 2.2).
    # ------------------------------------------------------------------
    def trusted_local_reserve(
        self, battery: Any, target: Any, soc: Any,
    ) -> tuple[Optional[float], str]:
        """Return ``(local, "local")`` when the native Envoy reserve sensor
        is trusted for ``target``, else ``(None, <untrusted reason>)``.

        Trusted iff: the kill switch is on; the witness resolves through
        `_envoy_reserve_sensor_eid` (never the Enpower-number fallback of
        `_local_entity_for`); its state is numeric; and it is not inside
        the low-SOC ratchet regime (``soc <= target + margin and
        target < local <= soc + span``). SOC unknown: trusted only when
        ``local <= target``. Never raises.
        """
        try:
            from . import energy_const as _ec  # noqa: PLC0415
            if not _ec.RESERVE_LOCAL_WITNESS_ENABLED:
                return None, "disabled"
            eid = self._envoy_reserve_sensor_eid(battery)
            if not eid:
                fb = None
                try:
                    fb = battery._get_entity(  # noqa: SLF001
                        "reserve_soc_number", _ec.DEFAULT_RESERVE_SOC_ENTITY,
                        role="read",
                    )
                except Exception:  # noqa: BLE001
                    fb = None
                return None, ("fallback_only" if fb else "unresolved")
            st = self.hass.states.get(eid)
            if st is None or st.state in ("unavailable", "unknown", None):
                return None, "unavailable"
            try:
                local = float(st.state)
            except (TypeError, ValueError):
                return None, "unavailable"
            tgt = float(target)
            if soc is None:
                if local <= tgt:
                    return local, "local"
                return None, "soc_unknown_high"
            soc_f = float(soc)
            if (
                soc_f <= tgt + float(_ec.RESERVE_LOCAL_LOW_SOC_MARGIN_PCT)
                and tgt < local <= soc_f + float(_ec.RESERVE_LOCAL_RATCHET_SPAN_PCT)
            ):
                return None, "low_soc_guard"
            return local, "local"
        except Exception:  # noqa: BLE001
            # Fail CLOSED (fix-up T11): an error never yields a trusted value.
            _LOGGER.debug("trusted_local_reserve raised", exc_info=True)
            return None, "error"

    def _local_confirms(self, battery: Any, commanded: Any) -> bool:
        """D3: True iff the trusted local witness is STRICTLY within the
        dispatch deadband of ``commanded`` (at exactly the deadband the
        existing CRITICAL path runs — R2-M4). Never raises."""
        try:
            if battery is None or commanded is None:
                return False
            from . import energy_const as _ec  # noqa: PLC0415
            soc = self._read_soc_via_resolver(battery)
            local, _src = self.trusted_local_reserve(battery, commanded, soc)
            if local is None:
                return False
            return abs(local - float(commanded)) < float(
                _ec.RESERVE_DISPATCH_DEADBAND_PCT
            )
        except Exception:  # noqa: BLE001
            return False

    # ------------------------------------------------------------------
    # EC reserve false-revert fix-up D1 — remembered witness confirmation
    # (PLANNING_ec_reserve_false_revert_fixup.md rev 2 §3.1 / §5 D1).
    # ------------------------------------------------------------------
    def _witness_memory_step(self, battery: Any) -> None:
        """Stamp / clear the remembered witness confirmation. Runs as the
        FIRST statement of the reserve `_sweep_surface`, above the STALE
        fast path, on every sweep. Exactly one `trusted_local_reserve`
        read; the result is cached on `_sweep_witness` for the gate in the
        same sweep. Untrusted reasons (incl. "unavailable") neither stamp
        nor clear. Never raises."""
        try:
            self._sweep_witness = None
            from . import energy_const as _ec  # noqa: PLC0415
            if not _ec.RESERVE_WITNESS_MEMORY_ENABLED:
                return
            cmd, cmd_at = self._commanded_ledger(
                battery, WRITE_VERIFY_SURFACE_RESERVE,
            )
            if cmd is None or cmd_at is None:
                self._reserve_witness_confirm = None
                return
            soc = self._read_soc_via_resolver(battery)
            local, reason = self.trusted_local_reserve(battery, cmd, soc)
            self._sweep_witness = (cmd, cmd_at, local, reason)
            if local is None:
                return  # untrusted / Envoy down: no change
            now = dt_util.utcnow()
            if abs(local - float(cmd)) < float(_ec.RESERVE_DISPATCH_DEADBAND_PCT):
                mem = self._reserve_witness_confirm
                if (
                    mem is None
                    or mem.value != float(cmd)
                    or mem.first_at < cmd_at
                ):
                    oracle = self._oracle_entity_for(WRITE_VERIFY_SURFACE_RESERVE)
                    raw = self._read_oracle_raw(oracle) if oracle else None
                    if raw is None:
                        return
                    self._reserve_witness_confirm = _ReserveWitnessConfirm(
                        value=float(cmd),
                        first_at=now,
                        last_at=now,
                        cloud_at_first=float(raw),
                    )
                else:
                    mem.last_at = now
                return
            # Trusted contrary reading (>= deadband away) → clear.
            self._reserve_witness_confirm = None
        except Exception:  # noqa: BLE001
            _LOGGER.debug("witness memory step raised", exc_info=True)

    def _witness_confirmed_for(
        self, commanded: Any, commanded_at: Any, oracle_raw: Any,
    ) -> bool:
        """D1 gate: True iff the switch is on, the memory is for
        (commanded, first_at >= commanded_at), this sweep's cached witness
        read is for the same ledger with reason "unavailable", and the
        cloud still reads the value V recorded at the first stamp. Never
        raises (fails to False)."""
        try:
            from . import energy_const as _ec  # noqa: PLC0415
            if not _ec.RESERVE_WITNESS_MEMORY_ENABLED:
                return False
            mem = self._reserve_witness_confirm
            if mem is None or commanded is None or oracle_raw is None:
                return False
            if not isinstance(commanded_at, datetime) or commanded_at.tzinfo is None:
                return False
            if mem.value != float(commanded) or mem.first_at < commanded_at:
                return False
            sw = self._sweep_witness
            if sw is None:
                return False
            sw_cmd, sw_at, _sw_local, sw_reason = sw
            if float(sw_cmd) != float(commanded) or sw_at != commanded_at:
                return False
            if sw_reason != "unavailable":
                return False
            return float(oracle_raw) == mem.cloud_at_first
        except Exception:  # noqa: BLE001
            return False

    async def _note_cloud_stale(
        self, site: str, battery: Any, commanded: Any, oracle_raw: Any,
    ) -> None:
        """D3: one `reserve_cloud_oracle_stale` anomaly per (site,
        effective desire) episode. Never NM, never pages."""
        desire = self._effective_reserve_desired(battery)
        key = ("set", desire)
        attr = (
            "_cloud_stale_check_latch" if site == "check"
            else "_cloud_stale_sweep_latch"
        )
        if getattr(self, attr) == key:
            return
        setattr(self, attr, key)
        await self._emit_anomaly(
            WRITE_VERIFY_SURFACE_RESERVE,
            "reserve_cloud_oracle_stale",
            {
                "site": site,
                "commanded": commanded,
                "oracle_seen": oracle_raw,
                "effective_desire": desire,
            },
        )

    # ------------------------------------------------------------------
    # Schedule (called from dispatch tap in energy.py)
    # ------------------------------------------------------------------
    async def schedule(
        self,
        surface: str,
        commanded_value: Any,
        commanded_at: Optional[datetime] = None,
    ) -> None:
        """Schedule a delayed verification check for a commanded write.

        Never raises. If the surface has no oracle configured, logs once
        at INFO and returns cleanly (disabled per operator).
        """
        if surface not in WRITE_VERIFY_NM_SURFACES:
            _LOGGER.debug("WriteVerifier: unknown surface %s", surface)
            return

        oracle = self._oracle_entity_for(surface)
        if not oracle:
            if surface not in self._disabled_logged:
                _LOGGER.info(
                    "WriteVerifier: %s verification DISABLED "
                    "(no cloud oracle entity configured)",
                    surface,
                )
                self._disabled_logged.add(surface)
            return

        commanded_at = commanded_at or dt_util.utcnow()

        # Review A-MED-1 = B-H1-2 (2026-07-13) — unavailable-cloud
        # re-dispatch loop guard. If the cloud (write) target reads
        # unavailable/unknown/None, we must NOT re-dispatch every cycle
        # indefinitely. N-strike (3 consecutive cycles) then hold with a
        # once-per-day anomaly + NM alert; retry at a 6-cycle backoff.
        # Applies uniformly to reserve, charge_from_grid, storage_mode.
        oracle_probe = self._read_oracle_raw(oracle)
        if oracle_probe is None:
            n = self._unavailable_consecutive.get(surface, 0) + 1
            self._unavailable_consecutive[surface] = n
            backoff = self._unavailable_backoff_ticks.get(surface, 0)
            if n >= 3:
                # Backoff: only retry (schedule a check) every 6th cycle
                # after tripping the N-strike threshold.
                if backoff <= 0:
                    self._unavailable_backoff_ticks[surface] = 6
                    await self._emit_anomaly(
                        surface,
                        "cloud_write_leg_unavailable",
                        {
                            "commanded": commanded_value,
                            "consecutive_unavailable": n,
                        },
                    )
                    await self._maybe_fire_nm(
                        surface,
                        title=f"Cloud write leg unavailable: {surface}",
                        message=(
                            f"URA has attempted to dispatch {surface}="
                            f"{commanded_value!r} for {n} consecutive cycles "
                            "but the cloud write leg reads unavailable. "
                            "Verification is on backoff."
                        ),
                        alert_type="cloud_write_leg_unavailable",
                        # NM alerts cycle 1 review A-MED-3: HIGH (a cloud
                        # read outage, not a rejected write).
                        severity="high",
                    )
                else:
                    self._unavailable_backoff_ticks[surface] = backoff - 1
                _LOGGER.debug(
                    "WriteVerifier: %s cloud target unavailable "
                    "(consecutive=%d, backoff=%d) — schedule suppressed",
                    surface, n,
                    self._unavailable_backoff_ticks[surface],
                )
                return
            _LOGGER.debug(
                "WriteVerifier: %s cloud target unavailable "
                "(consecutive=%d) — scheduling anyway (pre-N-strike)",
                surface, n,
            )
        else:
            # Cloud is healthy — reset counters.
            self._unavailable_consecutive[surface] = 0
            self._unavailable_backoff_ticks[surface] = 0

        # Review B-H1-1 (2026-07-13) — supersession starvation fix.
        # When a pending check exists for THE SAME commanded value, do
        # NOT cancel+reschedule. The 5-min self-heal loop otherwise
        # re-dispatches the same command every cycle and starves the
        # 15-min check forever. Instead: let the existing check mature,
        # count consecutive self-heals, and at N=3 emit an
        # unmaskable-by-heal-loop anomaly + NM (once/day). A DIFFERENT
        # commanded value is a legitimate fresh command and still
        # supersedes (cancels the stale check).
        prior_commanded = self._pending_commanded_by_surface.get(surface)
        prior = self._pending_by_surface.get(surface)
        if prior is not None and prior_commanded == commanded_value:
            # Same-value self-heal — count it, maybe raise the alarm,
            # then return WITHOUT cancelling or rescheduling. The
            # in-flight check will mature and reset the counter on OK.
            n = self._self_heal_consecutive.get(surface, 0) + 1
            self._self_heal_consecutive[surface] = n
            _LOGGER.debug(
                "WriteVerifier: %s same-value self-heal "
                "(commanded=%s, count=%d) — leaving pending check to mature",
                surface, commanded_value, n,
            )
            if n >= 3:
                # Root 2 (b) — alarm coordination. During an active
                # pending episode (attempt fired OR stand-down pinned)
                # for this surface, the more-specific
                # `pending_write_stuck` / `pending_write_standdown` alarm
                # owns the surface; suppress the overlapping
                # `self_heal_starvation` emit so we do not double-fire.
                if self.is_pending_episode_active(surface):
                    _LOGGER.debug(
                        "WriteVerifier: %s self_heal_starvation "
                        "suppressed (pending episode active)",
                        surface,
                    )
                elif self._desire_matches_oracle(
                    surface,
                    commanded_value,
                    self._read_oracle_raw(oracle),
                    self._read_oracle_unit(oracle),
                ):
                    # EC-CFG-SELFHEAL-FALSE-CRITICAL-1 — re-read the cloud
                    # oracle right before paging. The cloud switch lags the
                    # write by ~15 min; on 11-07/11-08 it flipped to the
                    # commanded value 0.2-0.3 s before the CRITICAL went out.
                    # If it now confirms the command, the write landed:
                    # reset the streak, no anomaly/NM. Applies to every
                    # surface (reserve's phase-2 witness only covered one).
                    self._self_heal_consecutive[surface] = 0
                    _LOGGER.debug(
                        "WriteVerifier: %s self_heal_starvation "
                        "suppressed (cloud oracle now confirms %r)",
                        surface, commanded_value,
                    )
                elif (
                    surface == WRITE_VERIFY_SURFACE_RESERVE
                    and self._local_confirms(
                        getattr(self._coord, "_battery", None),
                        commanded_value,
                    )
                ):
                    # EC reserve oracle phase 2 D3 — the trusted local
                    # witness confirms the command: the loop is a stale
                    # cloud oracle, not a rejected write. No anomaly/NM.
                    _LOGGER.debug(
                        "WriteVerifier: %s self_heal_starvation "
                        "suppressed (local witness confirms)",
                        surface,
                    )
                else:
                    await self._emit_anomaly(
                        surface,
                        "write_verification_failed",
                        {
                            "commanded": commanded_value,
                            "reason": "self_heal_starvation",
                            "consecutive_self_heals": n,
                        },
                    )
                    await self._maybe_fire_nm(
                        surface,
                        title=f"Envoy write self-heal loop: {surface}",
                        message=(
                            f"URA has re-dispatched {surface}={commanded_value!r} "
                            f"{n} consecutive cycles without cloud confirmation. "
                            "The write leg may be silently rejecting writes."
                        ),
                        alert_type="self_heal_starvation",
                    )
            return

        # Fresh command (different value) or no prior — cancel any
        # pending check for this surface BEFORE scheduling a new one.
        # A stale in-flight check that fires after a fresh command would
        # compare cloud state against the OLD commanded value, producing
        # a spurious mismatch. Also captures the cancel callback
        # (pre-fix-up: discarded → timer leak on teardown, Bug Class #38).
        prior = self._pending_by_surface.pop(surface, None)
        self._pending_commanded_by_surface.pop(surface, None)
        # Reset self-heal counter on a legitimate fresh command.
        self._self_heal_consecutive[surface] = 0
        if prior is not None:
            try:
                prior()
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "WriteVerifier: cancel prior %s handle failed (swallowed)",
                    surface, exc_info=True,
                )

        async def _delayed(_now: Any = None) -> None:
            # Clear own handle before running compare (self is complete now).
            self._pending_by_surface.pop(surface, None)
            self._pending_commanded_by_surface.pop(surface, None)
            try:
                await self._check(surface, commanded_value, commanded_at)
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "WriteVerifier delayed check raised (swallowed)",
                    exc_info=True,
                )

        try:
            handle = async_call_later(
                self.hass, self._verify_window_s, _delayed
            )
            # Capture cancel callback for supersession + teardown.
            self._pending_by_surface[surface] = handle
            self._pending_commanded_by_surface[surface] = commanded_value
            _LOGGER.debug(
                "WriteVerifier: scheduled %s verify (commanded=%s) in %ds",
                surface, commanded_value, self._verify_window_s,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "WriteVerifier: schedule failed (swallowed)",
                exc_info=True,
            )

    # ------------------------------------------------------------------
    # Compare (delayed callback body)
    # ------------------------------------------------------------------
    async def _check(
        self,
        surface: str,
        commanded_value: Any,
        commanded_at: datetime,
    ) -> None:
        """Perform the compare + emit any anomalies. Never actuates (W-6)."""
        # Fix-up A/B-HIGH-1 belt: even if cancel was raced, early-return
        # when the commanded ledger has advanced past our commanded_at.
        try:
            battery = getattr(self._coord, "_battery", None)
            if battery is not None:
                _, ledger_at = self._commanded_ledger(battery, surface)
                if ledger_at is not None and ledger_at > commanded_at:
                    _LOGGER.debug(
                        "WriteVerifier: %s check superseded "
                        "(ledger=%s > commanded_at=%s)",
                        surface, ledger_at, commanded_at,
                    )
                    return
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "supersession guard raised (swallowed)", exc_info=True,
            )
        oracle = self._oracle_entity_for(surface)
        if not oracle:
            return
        oracle_raw = self._read_oracle_raw(oracle)
        rec = self._records[surface]

        if oracle_raw is None:
            rec.commanded = commanded_value
            rec.oracle_seen = None
            rec.verified_at = dt_util.utcnow().isoformat()
            rec.status = STATUS_INCONCLUSIVE
            _LOGGER.debug(
                "WriteVerifier: %s inconclusive (oracle unavailable)",
                surface,
            )
            return

        oracle_unit = self._read_oracle_unit(oracle)
        status, matched = self._compare(
            surface, commanded_value, oracle_raw, oracle_unit,
        )
        rec.commanded = commanded_value
        rec.oracle_seen = oracle_raw
        rec.verified_at = dt_util.utcnow().isoformat()
        rec.status = status

        if status == STATUS_UNMAPPED:
            await self._emit_anomaly(
                surface,
                "write_verification_unmapped_mode",
                {"commanded": commanded_value, "oracle_seen": oracle_raw},
            )
            _LOGGER.warning(
                "WriteVerifier: %s unmapped oracle value %r — "
                "verification inconclusive",
                surface, oracle_raw,
            )
            return
        if status == STATUS_UNIT_MISMATCH:
            # Distinct WIRING bug class — NEVER alert as a reverted write.
            await self._emit_anomaly(
                surface,
                "write_verification_unit_mismatch",
                {
                    "commanded": commanded_value,
                    "oracle_seen": oracle_raw,
                    "oracle_unit": oracle_unit,
                },
            )
            _LOGGER.warning(
                "WriteVerifier: %s WIRING/units mismatch — commanded %s vs "
                "oracle %s (unit=%r). Likely factor-of-1000 or sign-convention "
                "wiring bug, not a real cloud reversion. Fix the integration "
                "before treating this as a verification failure.",
                surface, commanded_value, oracle_raw, oracle_unit,
            )
            return

        if status == STATUS_OK or matched:
            # Reset self-heal + unavailable counters — cloud confirmed
            # the write (Review B-H1-1 / A-MED-1).
            self._self_heal_consecutive[surface] = 0
            self._unavailable_consecutive[surface] = 0
            self._unavailable_backoff_ticks[surface] = 0
            if surface == WRITE_VERIFY_SURFACE_RESERVE:
                self._cloud_stale_check_latch = None
            _LOGGER.info(
                "WriteVerifier: %s OK (commanded=%s, oracle=%s)",
                surface, commanded_value, oracle_raw,
            )
            await self._episode_cloud_confirms(surface)
            return

        # EC reserve oracle phase 2 D3 — before any MISMATCH anomaly/NM:
        # the trusted local witness confirms the command → the cloud read
        # is stale. CLOUD_STALE, counters reset as for OK, one anomaly per
        # (desire) episode, never paged (INV-R2).
        if surface == WRITE_VERIFY_SURFACE_RESERVE:
            _bat = getattr(self._coord, "_battery", None)
            if self._local_confirms(_bat, commanded_value):
                rec.status = STATUS_CLOUD_STALE
                self._self_heal_consecutive[surface] = 0
                self._unavailable_consecutive[surface] = 0
                self._unavailable_backoff_ticks[surface] = 0
                await self._note_cloud_stale(
                    "check", _bat, commanded_value, oracle_raw,
                )
                await self._episode_cloud_confirms(surface)
                return

        # MISMATCH
        self._mismatch_counts.increment(surface)
        await self._emit_anomaly(
            surface,
            "write_verification_failed",
            {"commanded": commanded_value, "oracle_seen": oracle_raw},
        )
        _LOGGER.warning(
            "WriteVerifier: %s MISMATCH (commanded=%s, oracle=%s)",
            surface, commanded_value, oracle_raw,
        )
        await self._maybe_fire_nm(
            surface,
            title=f"Envoy write not applied: {surface}",
            message=(
                f"Commanded {surface}={commanded_value!r} but Enphase cloud "
                f"reports {oracle_raw!r} after {self._verify_window_s}s. "
                "Check the Enpower device link."
            ),
            alert_type="mismatch",
            # NM alerts cycle 1 D7b ladder: first alert HIGH.
            severity="high",
        )
        self._first_div_alert_at.setdefault(surface, dt_util.utcnow())

    # ------------------------------------------------------------------
    # Reversion sweep — called from _async_decision_cycle tail
    # ------------------------------------------------------------------
    async def reversion_sweep(self) -> None:
        """Detect shape-(c) silent reversion for each surface. Never actuates.

        For each surface where URA has previously commanded a value AND that
        commanded_at is older than verify_window_s AND no new command has
        been dispatched since, compare the cloud oracle to the last
        commanded value. If they differ, emit ``write_reverted`` and
        NM-latch once per day. Coalesce so a standing-reverted state does
        not spam every 5 min.
        """
        gen = int(self.__dict__.get("_teardown_gen", 0))
        try:
            battery = getattr(self._coord, "_battery", None)
            if battery is None:
                return
            for surface in WRITE_VERIFY_NM_SURFACES:
                await self._sweep_surface(battery, surface)
            # EC-ENPHASE-CONNECTIVITY-RESILIENCE-1 D1/D2/D5: episode step.
            try:
                await self._episodes_step(battery, gen=gen)
            except Exception:  # noqa: BLE001
                _LOGGER.debug("episodes step raised (swallowed)", exc_info=True)
            # v5.19.0 — behavioral tripwires on the reserve surface only.
            # D1 conduct: SOC below floor + discharging + no exception.
            # D2 pending: divergence age past attempt-triggered ladder.
            # Both are RESERVE-SURFACE ONLY today: they read the SOC
            # resolver and the local hardware-enforced reserve sensor
            # (a semantic that only maps to the reserve surface).
            try:
                await self._conduct_check_reserve(battery)
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "conduct check raised (swallowed)", exc_info=True,
                )
            try:
                # EC-OBSERVATION-MODE-RESERVE-BYPASS-1 (D2): no re-send
                # ladder in observation mode. The episode is FROZEN, not
                # reset: attempts, episode_at and any stand-down pin are
                # preserved, so after the mode turns off the `_result`
                # same-value skip, `is_reserve_verifiable` / the blind-window
                # EVSE guard and the self-heal/reverted alarm suppression
                # all see the same episode they saw before (plan rev 3).
                if not getattr(self._coord, "_observation_mode", False):
                    await self._pending_watchdog_reserve(battery)
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "pending watchdog raised (swallowed)", exc_info=True,
                )
            # EC reserve oracle phase 2 D4 — enforced-vs-desired dwell
            # trip-wire (alert only; INV-R1 falsifier in code, no soak).
            try:
                await self._enforced_divergence_tick(battery)
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "enforced divergence tick raised (swallowed)",
                    exc_info=True,
                )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("reversion_sweep raised (swallowed)", exc_info=True)

    async def _sweep_surface(self, battery: Any, surface: str) -> None:
        # EC reserve false-revert fix-up D1 — witness memory stamp/clear is
        # its own step ABOVE the STALE fast path (a contrary reading seen
        # while the record is STALE must still clear the memory).
        if surface == WRITE_VERIFY_SURFACE_RESERVE:
            self._witness_memory_step(battery)
        # v5.17.2 — a STALE record has been retired: strategy's current
        # desire equals oracle, so the old command is no longer wanted.
        # Skip entirely — no re-read, no re-stamp, no mismatch increment,
        # no NM. The record revives only when schedule() fires (fresh
        # dispatch), which replaces the record wholesale.
        rec = self._records.get(surface)
        if rec is not None and rec.status == STATUS_STALE:
            _LOGGER.debug(
                "WriteVerifier: %s sweep skipped (record is STALE, "
                "verified_at frozen at %s)",
                surface, rec.verified_at,
            )
            return
        commanded, commanded_at = self._commanded_ledger(battery, surface)
        if commanded is None or commanded_at is None:
            return
        window = timedelta(seconds=self._verify_window_s)
        now = dt_util.utcnow()
        if (now - commanded_at) < window:
            return  # Still inside the initial verify window
        oracle = self._oracle_entity_for(surface)
        if not oracle:
            return
        oracle_raw = self._read_oracle_raw(oracle)
        if oracle_raw is None:
            return  # inconclusive read; skip silently
        oracle_unit = self._read_oracle_unit(oracle)
        status, matched = self._compare(
            surface, commanded, oracle_raw, oracle_unit,
        )
        if status == STATUS_UNIT_MISMATCH:
            # WIRING bug — do NOT treat as reverted. Log + emit distinct
            # anomaly, do not fire NM.
            await self._emit_anomaly(
                surface,
                "write_verification_unit_mismatch",
                {
                    "commanded": commanded,
                    "oracle_seen": oracle_raw,
                    "oracle_unit": oracle_unit,
                },
            )
            _LOGGER.warning(
                "WriteVerifier: %s WIRING/units mismatch during reversion "
                "sweep (commanded=%s oracle=%s unit=%r) — NOT alerting as "
                "reverted.",
                surface, commanded, oracle_raw, oracle_unit,
            )
            return
        if status == STATUS_UNMAPPED or matched:
            # Successful verified — reset coalesce so a future flip re-fires.
            self._last_reversion_at_by_surface.pop(surface, None)
            self._first_div_alert_at.pop(surface, None)
            if surface == WRITE_VERIFY_SURFACE_RESERVE:
                self._cloud_stale_sweep_latch = None
            # H1 (2026-07-13) — SECONDARY WITNESS. Under cloud-first
            # writes, cloud is the primary write leg + oracle. The LOCAL
            # entity is now an independent witness: if cloud shows APPLIED
            # but local disagrees beyond the verify window, that's the
            # "gateway didn't hear it" signal (distinct from a real
            # reversion). Emit an anomaly (never NM-critical) so ops has
            # a durable record without noise.
            try:
                await self._witness_compare(surface, commanded)
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "witness compare raised (swallowed)", exc_info=True,
                )
            if matched:
                await self._episode_cloud_confirms(surface)
            return
        # v5.17.2 — STALE-RETIREMENT branch. Before treating a divergence
        # as a genuine reversion, ask: does the STRATEGY still want the
        # commanded value? If the current desire matches the oracle
        # (state has converged on the new intent) AND differs from the
        # stale commanded value, the old command is no longer wanted →
        # retire the record as STATUS_STALE, freeze verified_at, and
        # STOP re-checking / re-stamping / incrementing mismatch.
        # `_current_desire` reuses the SAME `_last_*_desired` fields
        # written by `_result()` at energy_battery.py:3929-3945 (the
        # canonical "strategy intent" ledger — desired reserve was
        # already used for the reserve-sweep's supersession belt).
        desire = self._current_desire(battery, surface)
        if desire is not None and desire != commanded:
            desire_matches_oracle = self._desire_matches_oracle(
                surface, desire, oracle_raw, oracle_unit,
            )
            if desire_matches_oracle:
                rec = self._records[surface]
                # Freeze verified_at at retirement (do NOT re-stamp on
                # subsequent sweeps — the STALE-fast-path at the top of
                # _sweep_surface returns before we get here).
                if rec.status != STATUS_STALE:
                    rec.commanded = commanded
                    rec.oracle_seen = oracle_raw
                    rec.verified_at = now.isoformat()
                    rec.status = STATUS_STALE
                # Clear coalesce so a genuine future flip can re-fire
                # cleanly on the fresh (superseding) record.
                self._last_reversion_at_by_surface.pop(surface, None)
                self._first_div_alert_at.pop(surface, None)
                _LOGGER.info(
                    "WriteVerifier: %s RETIRED as STALE "
                    "(commanded=%s no longer desired; desire=%s == oracle=%s)",
                    surface, commanded, desire, oracle_raw,
                )
                return
        # ── v5.17.5 D3 — freshness gate before genuine-reversion ──────
        # Before treating this divergence as a GENUINE reversion (which
        # stamps REVERTED, emits an anomaly, and fires NM — pressure that
        # ultimately drives self-heal re-dispatches from the strategy),
        # check the STAMP AGE of the strategy's desired-* ledger. If the
        # strategy has NOT stamped a fresh desire within N decision
        # intervals (blind-hold branches RETURN before reaching
        # `_result`, so the stamp goes stale), the "desire" we read via
        # `_current_desire` is at best stale intent and cannot be
        # authoritative for classifying the operator's manual change as
        # a "reversion". Retire the record as STALE and stand down —
        # exactly like the v5.17.2 desire-matches-oracle path — no
        # anomaly, no NM, no re-dispatch pressure.
        #
        # Live incident 2026-07-15 18:31: the reversion sweep treated the
        # operator's manual de-escalation (reserve 10, CFG off) as an
        # external reversion of the frozen 15:06 attain intent (reserve
        # 80, CFG on) that determine_mode had been blind-held from
        # updating. NM fired and the strategy re-dispatched reserve=80.
        # The operator had to disable the whole EnergyCoordinator.
        #
        # Threshold: 2× decision interval (= 600s at the default 5-min
        # cadence). Does NOT require persistence — post-boot the stamp
        # is None until the first _result run; None → treat as stale →
        # stand down, closing review-B's restart question.
        _dsa = getattr(battery, "_desired_stamped_at", None)
        _stale_desire = True
        if _dsa is not None:
            try:
                _age = (dt_util.utcnow() - _dsa).total_seconds()
                _stale_desire = _age > 600
            except Exception:  # noqa: BLE001
                _stale_desire = True
        if _stale_desire:
            rec = self._records[surface]
            if rec.status != STATUS_STALE:
                rec.commanded = commanded
                rec.oracle_seen = oracle_raw
                rec.verified_at = now.isoformat()
                rec.status = STATUS_STALE
            self._last_reversion_at_by_surface.pop(surface, None)
            self._first_div_alert_at.pop(surface, None)
            _LOGGER.info(
                "WriteVerifier: %s sweep — desire stale (blind?) — "
                "standing down (desired_stamped_at=%s, commanded=%s, "
                "oracle=%s)",
                surface, _dsa, commanded, oracle_raw,
            )
            return
        # Fix-up B-MED-2 — emit ONCE per TRANSITION into REVERTED, not
        # per verify-window tick. DB write-flood history (v5.0.0-v5.2.1
        # rollback) mandates that a standing-reverted state does not
        # generate a new anomaly row every 15 min. NM is separately
        # latched per-day by _maybe_fire_nm; the anomaly bus needs the
        # tighter guard.
        rec = self._records[surface]
        was_reverted = (rec.status == STATUS_REVERTED)
        rec.commanded = commanded
        rec.oracle_seen = oracle_raw
        rec.verified_at = now.isoformat()
        rec.status = STATUS_REVERTED
        # Always keep the coalesce timestamp fresh (for legacy reads).
        self._last_reversion_at_by_surface[surface] = now
        if was_reverted:
            _LOGGER.debug(
                "WriteVerifier: %s still REVERTED (coalesced, no re-emit)",
                surface,
            )
            # NM alerts cycle 1 D7b: still diverged -> age escalation.
            await self._maybe_escalate_persistent(
                surface, commanded, oracle_raw, now,
            )
            return
        # EC reserve oracle phase 2 D3 — AFTER the B-MED-2 coalesce, and
        # deferring to the pending-episode suppression (R1-M7: an armed
        # pending episode keeps the existing path and is never touched
        # here). Local confirms → CLOUD_STALE, one anomaly per (desire)
        # episode, no `write_reverted`, no NM.
        if (
            surface == WRITE_VERIFY_SURFACE_RESERVE
            and not self.is_pending_episode_active(surface)
            and (
                self._local_confirms(battery, commanded)
                # Fix-up D1: a remembered witnessed landing, Envoy down,
                # cloud unchanged since the first confirmation.
                or self._witness_confirmed_for(
                    commanded, commanded_at, oracle_raw,
                )
            )
        ):
            rec.status = STATUS_CLOUD_STALE
            await self._note_cloud_stale("sweep", battery, commanded, oracle_raw)
            await self._episode_cloud_confirms(surface)
            return
        self._mismatch_counts.increment(surface)
        # D2-LOW-1 (review D re-pass): while a pending episode is armed
        # on this surface, the more-specific `pending_write_stuck` /
        # `pending_write_standdown` alarm owns the divergence; suppress
        # the overlapping `write_reverted` emission + NM so one
        # divergence yields the pending ladder's alarms only. The
        # separate `write_verification_failed` (t+15m) is left as-is per
        # spec (distinct meaning). Record status remains REVERTED above
        # so state is honest; only the alarm surface is coordinated.
        if self.is_pending_episode_active(surface):
            _LOGGER.debug(
                "WriteVerifier: %s write_reverted emit suppressed "
                "(pending episode active)",
                surface,
            )
            return
        await self._emit_anomaly(
            surface,
            "write_reverted",
            {"commanded": commanded, "oracle_seen": oracle_raw},
        )
        _LOGGER.warning(
            "WriteVerifier: %s REVERTED (commanded=%s, oracle=%s)",
            surface, commanded, oracle_raw,
        )
        await self._maybe_fire_nm(
            surface,
            title=f"Envoy write reverted: {surface}",
            message=(
                f"URA commanded {surface}={commanded!r} earlier, but the "
                f"Enphase cloud now reports {oracle_raw!r} with no "
                "intervening URA command. Someone or something else changed "
                "it. Check the Enphase app."
            ),
            alert_type="reverted",
            # NM alerts cycle 1 D7b ladder: first alert HIGH.
            severity="high",
        )
        self._first_div_alert_at.setdefault(surface, now)

    async def _maybe_escalate_persistent(
        self, surface: str, commanded: Any, oracle_raw: Any, now: datetime,
    ) -> None:
        """D7b: a surface still diverged WRITE_VERIFY_NM_CRITICAL_AFTER_S
        after its first alert -> one CRITICAL `persistent_mismatch` (own
        latch key, so HIGH then CRITICAL can both fire the same day)."""
        if WRITE_VERIFY_NM_CRITICAL_AFTER_S <= 0:
            return
        if self.is_pending_episode_active(surface):
            return
        first = self._first_div_alert_at.get(surface)
        if first is None:
            self._first_div_alert_at[surface] = now
            return
        if (now - first).total_seconds() < WRITE_VERIFY_NM_CRITICAL_AFTER_S:
            return
        await self._maybe_fire_nm(
            surface,
            title=f"Envoy write still not applied: {surface}",
            message=(
                f"URA commanded {surface}={commanded!r} but the Enphase cloud "
                f"still reports {oracle_raw!r} more than "
                f"{WRITE_VERIFY_NM_CRITICAL_AFTER_S // 60} min after the "
                "first alert. Check the Enphase app."
            ),
            alert_type="persistent_mismatch",
            severity="critical",
        )

    async def _witness_compare(self, surface: str, commanded: Any) -> None:
        """H1 (2026-07-13) — secondary-witness compare (local vs commanded).

        Only meaningful under cloud-first writes: cloud already matched
        as PRIMARY oracle; if the LOCAL entity disagrees, that's the
        gateway-didn't-hear-it signal. Emits a distinct anomaly type
        (``write_local_witness_divergence``), never NM-critical.
        Reserve + charge_from_grid only — storage_mode witness is
        deferred pending local-vocab audit (see _local_entity_for).
        """
        if surface == WRITE_VERIFY_SURFACE_STORAGE_MODE:
            return
        local_eid = self._local_entity_for(surface)
        if not local_eid:
            return
        local_raw = self._read_oracle_raw(local_eid)
        if local_raw is None:
            return  # local unavailable — inconclusive, skip silently
        local_unit = self._read_oracle_unit(local_eid)
        status, matched = self._compare(
            surface, commanded, local_raw, local_unit,
        )
        if status == STATUS_UNIT_MISMATCH:
            # Unit mismatch on the LOCAL leg is a separate wiring
            # concern; not the witness-divergence case. Skip.
            return
        if matched or status == STATUS_UNMAPPED:
            return
        # Local disagrees with commanded (which cloud already confirmed).
        # This is the gateway-didn't-hear-it condition.
        await self._emit_anomaly(
            surface,
            "write_local_witness_divergence",
            {
                "commanded": commanded,
                "local_seen": local_raw,
            },
        )
        _LOGGER.info(
            "WriteVerifier: %s LOCAL WITNESS DIVERGENCE "
            "(commanded=%s, local=%s) — cloud OK, gateway may not have "
            "propagated the write yet",
            surface, commanded, local_raw,
        )

    def _current_desire(self, battery: Any, surface: str) -> Any:
        """v5.17.2 — read the strategy's CURRENT desire for a surface.

        Reuses the SAME `_last_*_desired` fields written each tick by
        `energy_battery.py::_result()` (see stamp block ~line 3929-3945).
        This is the ledger `_result` already consults when it asks the
        oracle "should I dispatch?" — reusing it here (rather than a
        second, drift-prone source) is the invariant the operator called
        out. Returns None if the strategy has not stamped a desire yet
        (early boot).
        """
        if surface == WRITE_VERIFY_SURFACE_RESERVE:
            return getattr(battery, "_last_reserve_level_desired", None)
        if surface == WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID:
            return getattr(battery, "_last_charge_from_grid_desired", None)
        if surface == WRITE_VERIFY_SURFACE_STORAGE_MODE:
            return getattr(battery, "_last_storage_mode_desired", None)
        return None

    def _desire_matches_oracle(
        self,
        surface: str,
        desire: Any,
        oracle_raw: Any,
        oracle_unit: Optional[str],
    ) -> bool:
        """True iff the strategy's current desire matches the oracle
        (via the SAME `_compare` used everywhere else — no second
        comparison rule)."""
        status, matched = self._compare(
            surface, desire, oracle_raw, oracle_unit,
        )
        return bool(matched) and status == STATUS_OK

    def _commanded_ledger(
        self, battery: Any, surface: str
    ) -> tuple[Any, Optional[datetime]]:
        """Read the last-commanded (value, timestamp) for a surface."""
        if surface == WRITE_VERIFY_SURFACE_RESERVE:
            return (
                getattr(battery, "_last_reserve_level", None),
                getattr(battery, "_last_reserve_level_at", None),
            )
        if surface == WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID:
            return (
                getattr(battery, "_last_charge_from_grid_command", None),
                getattr(battery, "_last_charge_from_grid_command_at", None),
            )
        if surface == WRITE_VERIFY_SURFACE_STORAGE_MODE:
            return (
                getattr(battery, "_last_storage_mode_command", None),
                getattr(battery, "_last_storage_mode_command_at", None),
            )
        return (None, None)

    # ------------------------------------------------------------------
    # Read + compare helpers
    # ------------------------------------------------------------------
    def _read_oracle_raw(self, entity_id: str) -> Any:
        """Read oracle state. None on unavailable/unknown/missing/error."""
        try:
            st = self.hass.states.get(entity_id)
            if st is None or st.state in ("unavailable", "unknown", None):
                return None
            return st.state
        except Exception:  # noqa: BLE001
            return None

    def _read_oracle_unit(self, entity_id: str) -> Optional[str]:
        """Read the oracle entity's ``unit_of_measurement`` attribute.

        Cross-source unit vigilance — never assume; honor what the
        integration reports. Returns None if not available.
        """
        try:
            st = self.hass.states.get(entity_id)
            if st is None:
                return None
            return st.attributes.get("unit_of_measurement")
        except Exception:  # noqa: BLE001
            return None

    def _compare(
        self,
        surface: str,
        commanded: Any,
        oracle_raw: Any,
        oracle_unit: Optional[str] = None,
    ) -> tuple[str, bool]:
        """Return (status, matched_bool).

        matched=True means the oracle reflects the commanded value.
        status=STATUS_UNMAPPED when the oracle returned a value not in the
        local↔cloud map (storage_mode only) — treat as inconclusive.
        status=STATUS_UNIT_MISMATCH when a numeric compare shows a
        ~factor-of-1000 disagreement (WIRING bug, not a reversion).
        Units are read from oracle_unit and honored; never assumed.
        """
        try:
            if surface == WRITE_VERIFY_SURFACE_RESERVE:
                cval = float(commanded) if commanded is not None else None
                oval_norm, is_percent = _normalize_percent(oracle_raw, oracle_unit)
                if cval is None or oval_norm is None:
                    return STATUS_INCONCLUSIVE, False
                # Factor-of-1000 guard (0-100 vs 0-100000 / 0.0-1.0).
                # Distinct anomaly — never alert as reverted.
                if cval > 0 and (
                    oval_norm / cval > 500 or (cval / oval_norm > 500 if oval_norm > 0 else False)
                ):
                    return STATUS_UNIT_MISMATCH, False
                if not is_percent:
                    return STATUS_UNIT_MISMATCH, False
                # Fix-up A-HIGH-2 / B-MED-1: align verify tolerance with
                # the ±2 dispatch deadband. A 1.0-pt tolerance produced a
                # "1<delta<2" forever-REVERTED band because dispatch would
                # not re-send (deadband) yet verify would keep failing.
                matched = abs(oval_norm - cval) <= 2.0
                return (STATUS_OK if matched else STATUS_MISMATCH, matched)
            if surface == WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID:
                cbool = bool(commanded)
                obool = str(oracle_raw).lower() == "on"
                matched = (cbool == obool)
                return (STATUS_OK if matched else STATUS_MISMATCH, matched)
            if surface == WRITE_VERIFY_SURFACE_STORAGE_MODE:
                if str(oracle_raw) not in STORAGE_MODE_CLOUD_TO_LOCAL:
                    # Not in the known map — inconclusive (never alert).
                    return STATUS_UNMAPPED, False
                normalized = STORAGE_MODE_CLOUD_TO_LOCAL[str(oracle_raw)]
                matched = (str(commanded) == normalized)
                return (STATUS_OK if matched else STATUS_MISMATCH, matched)
        except (TypeError, ValueError):
            return STATUS_INCONCLUSIVE, False
        return STATUS_INCONCLUSIVE, False

    # ------------------------------------------------------------------
    # Anomaly emit + NM latch
    # ------------------------------------------------------------------
    async def _emit_anomaly(
        self, surface: str, type_str: str, extra: dict[str, Any]
    ) -> None:
        """Emit AnomalyEvent via existing bus. Never raises.

        Fix-up D-MED-4 / C-M10 — severity plumbing. The persisted
        `severity` was hardcoded WARNING while callers threaded a
        `severity_class` string ("ALERT"/"HIGH"/"CRITICAL") in `extra`.
        Analytics grouped by severity therefore saw every conduct /
        pending emit as WARNING, defeating the ratified escalation.

        Mapping (per ratification #1: conduct = ALERT, not CRITICAL —
        money leak, not safety):
          * "ALERT"    → AnomalySeverity.ALERT
          * "HIGH"     → AnomalySeverity.ALERT   (attempt #2 rung; the
                          enum has no HIGH bucket — ALERT is the correct
                          rung above ADVISORY and below CRITICAL per
                          anomaly_event.py:46-68)
          * "CRITICAL" → AnomalySeverity.CRITICAL (attempt #3 / final)
          * missing/other → WARNING (unchanged default).
        """
        try:
            from ..const import DOMAIN  # noqa: PLC0415
            from .anomaly_event import (  # noqa: PLC0415
                AnomalyEvent,
                AnomalySeverity,
                AnomalyType,
                build_context_json,
            )
            # EC-ENPHASE-CONNECTIVITY-RESILIENCE-1 D2: every row on a surface
            # with an open write episode carries its id (stamped by the
            # producer, never inferred from row timing — Bug Class #67).
            _ep = self.__dict__.get("_write_episodes", {}).get(surface)
            if _ep is not None and "episode_id" not in extra:
                extra = {**extra, "episode_id": _ep.episode_id}
            payload = build_context_json(
                source_signal="write_verify",
                extra={"surface": surface, **extra},
            )
            sev_class = str(extra.get("severity_class", "")).upper()
            if sev_class == "CRITICAL":
                severity = AnomalySeverity.CRITICAL
            elif sev_class in ("ALERT", "HIGH"):
                severity = AnomalySeverity.ALERT
            else:
                severity = AnomalySeverity.WARNING
            event = AnomalyEvent(
                coordinator="energy",
                type=type_str,
                severity=severity,
                anomaly_type=AnomalyType.POINT_IN_TIME,
                detected_at=dt_util.utcnow().isoformat(),
                payload=payload,
                entity_id=self._oracle_entity_for(surface),
            )
            database = self.hass.data.get(DOMAIN, {}).get("database")
            if database is not None:
                await database.save_anomaly_event(event)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("_emit_anomaly failed (swallowed)", exc_info=True)

    # ------------------------------------------------------------------
    # B2 — dispatch outcome + write churn (called from the energy.py tap)
    # ------------------------------------------------------------------
    async def record_dispatch_failed(
        self,
        surface: str,
        commanded_value: Any,
        service: str,
        exc_type: Optional[str],
        translation_key: Optional[str],
    ) -> None:
        """I-R1: a battery-surface service call RAISED. Record status
        ``dispatch_failed``, emit one ``battery_write_failed`` anomaly per
        failure, and page once per surface per day (severity high).
        Never raises; never actuates (W-6).

        EC reserve oracle phase 2 D5: ``translation_key ==
        "control_change_pending"`` is DEFERRED, not a failure: status
        ``dispatch_deferred``, ONE coalesced ``battery_write_deferred``
        anomaly per surface per episode (closed by the next successful
        dispatch, `note_dispatch_succeeded`), no NM. Surface-agnostic."""
        try:
            rec = self._records.get(surface)
            if rec is None:
                rec = _VerifyRecord()
                self._records[surface] = rec
            rec.commanded = commanded_value
            rec.oracle_seen = None
            rec.verified_at = dt_util.utcnow().isoformat()
            rec.restored = False
            # EC-ENPHASE-CONNECTIVITY-RESILIENCE-1 D3: the refusal text names
            # the episode's page; a CFG `battery_settings_update_debounced`
            # is a wait (deferred), not a failure, while the backoff is on.
            _cfg_surface = surface == WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID
            _ep = self._eps().get(surface) if _cfg_surface else None
            if _ep is not None:
                _ep.last_error = cfg_error_text(translation_key, exc_type)
            from . import energy_const as _ec  # noqa: PLC0415
            _debounced_wait = (
                _cfg_surface
                and translation_key == DEBOUNCED_KEY
                and float(_ec.DEFAULT_CFG_RESEND_BASE_S) > 0
            )
            if _debounced_wait:
                # Own branch: `_deferred_episode_open` (control_change_pending
                # coalescer) is not touched. One row per refusal (rare).
                rec.status = STATUS_DISPATCH_DEFERRED
                await self._emit_anomaly(
                    surface,
                    "battery_write_deferred",
                    {
                        "commanded": commanded_value,
                        "service": service,
                        "exception": exc_type,
                        "translation_key": translation_key,
                    },
                )
                return
            if translation_key == CONTROL_CHANGE_PENDING_KEY:
                rec.status = STATUS_DISPATCH_DEFERRED
                if surface in self._deferred_episode_open:
                    return
                self._deferred_episode_open.add(surface)
                await self._emit_anomaly(
                    surface,
                    "battery_write_deferred",
                    {
                        "commanded": commanded_value,
                        "service": service,
                        "exception": exc_type,
                        "translation_key": translation_key,
                    },
                )
                return
            rec.status = STATUS_DISPATCH_FAILED
            await self._emit_anomaly(
                surface,
                "battery_write_failed",
                {
                    "commanded": commanded_value,
                    "service": service,
                    "exception": exc_type,
                    "translation_key": translation_key,
                    "severity_class": "ALERT",
                },
            )
            detail = translation_key or exc_type or "error"
            await self._maybe_fire_nm(
                surface,
                title=f"Battery command failed: {surface}",
                message=(
                    f"URA sent {surface}={commanded_value!r} but the "
                    f"Enphase service call failed ({detail}). The battery "
                    "may not have changed. URA keeps treating the command "
                    "as intended, so EV charging stays paused where needed."
                ),
                alert_type="dispatch_failed",
                severity="high",
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("record_dispatch_failed raised (swallowed)", exc_info=True)

    async def note_dispatch_succeeded(self, surface: str) -> None:
        """D5: a dispatch on ``surface`` did not raise → close any open
        `control_change_pending` episode (the next one re-emits)."""
        self._deferred_episode_open.discard(surface)

    async def note_dispatch(
        self, surface: str, now: Optional[datetime] = None,
    ) -> None:
        """I-R4: count one dispatched write on ``surface``. Above
        ``DEFAULT_BATTERY_WRITE_CHURN_MAX_PER_H`` in the rolling window →
        one anomaly + one NM per surface per day. Alert only."""
        try:
            from . import energy_const as _ec  # noqa: PLC0415
            max_n = int(getattr(_ec, "DEFAULT_BATTERY_WRITE_CHURN_MAX_PER_H", 0))
            if max_n <= 0:
                return
            window_s = int(getattr(_ec, "BATTERY_WRITE_CHURN_WINDOW_S", 3600))
            now = now or dt_util.utcnow()
            arr = self._dispatch_stamps.setdefault(surface, [])
            arr.append(now)
            cutoff = now - timedelta(seconds=window_s)
            arr[:] = [t for t in arr if t > cutoff]
            if len(arr) <= max_n:
                return
            today = now.date().isoformat()
            if self._churn_alarm_date.get(surface) == today:
                return
            self._churn_alarm_date[surface] = today
            await self._emit_anomaly(
                surface,
                "battery_write_churn",
                {
                    "writes_in_window": len(arr),
                    "window_s": window_s,
                    "max_per_window": max_n,
                    "severity_class": "ALERT",
                },
            )
            await self._maybe_fire_nm(
                surface,
                title=f"Battery command churn: {surface}",
                message=(
                    f"URA sent {len(arr)} {surface} commands in the last "
                    f"{window_s // 60} min (limit {max_n}). Enphase may "
                    "start rejecting battery commands."
                ),
                alert_type="write_churn",
                severity="high",
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("note_dispatch raised (swallowed)", exc_info=True)

    async def note_ev_toggle(
        self,
        charger_id: str,
        action: str,
        pause_owners: Optional[list[str]] = None,
        now: Optional[datetime] = None,
    ) -> None:
        """EC-EV-TOGGLE-TRIPWIRE-1 — count ONE strategy-driven switch
        toggle on EVSE ``charger_id``. ``action`` is ``"charger_on"`` or
        ``"charger_off"``. Above
        ``DEFAULT_EV_TOGGLE_TRIPWIRE_MAX_PER_H`` in the rolling window →
        one anomaly row per EVSE per LOCAL day. Diagnostic only: the NM
        page is gated on ``EV_TOGGLE_TRIPWIRE_NOTIFY_ENABLED`` (default
        False, operator 2026-10-24 "don't page me about EV"). Never
        touches actuation; mirrors ``note_dispatch`` (write-churn)."""
        try:
            from . import energy_const as _ec  # noqa: PLC0415
            max_n = int(getattr(
                _ec, "DEFAULT_EV_TOGGLE_TRIPWIRE_MAX_PER_H", 0,
            ))
            if max_n <= 0:
                return  # kill-switch
            window_s = int(getattr(
                _ec, "DEFAULT_EV_TOGGLE_TRIPWIRE_WINDOW_S", 3600,
            ))
            now_utc = now or dt_util.utcnow()
            arr = self._ev_toggle_stamps.setdefault(charger_id, [])
            arr.append(now_utc)
            cutoff = now_utc - timedelta(seconds=window_s)
            arr[:] = [t for t in arr if t > cutoff]
            if len(arr) <= max_n:
                return
            # Per-local-day latch (operator-facing day boundary).
            # Derive LOCAL day from the injected `now_utc` so a late-evening
            # local trip and an early-morning local flip-flop next day are
            # judged on the SAME clock the NM latch uses (A-MED-1 / B-LOW-1).
            today = dt_util.as_local(now_utc).date().isoformat()
            if self._ev_toggle_alarm_date.get(charger_id) == today:
                return
            self._ev_toggle_alarm_date[charger_id] = today
            toggles = len(arr)
            owners = pause_owners or []
            owners_str = ",".join(owners) if owners else "none"
            await self._emit_anomaly(
                charger_id,
                "ev_toggle_tripwire",
                {
                    "charger_id": charger_id,
                    "last_action": action,
                    "toggles_in_window": toggles,
                    "window_s": window_s,
                    "max_per_window": max_n,
                    "pause_owners": owners_str,
                    "severity_class": "ALERT",
                },
            )
            if not bool(getattr(
                _ec, "EV_TOGGLE_TRIPWIRE_NOTIFY_ENABLED", False,
            )):
                return  # diagnostic only — anomaly row, no page
            await self._maybe_fire_nm(
                charger_id,
                title=f"EV charger flip-flop: {charger_id}",
                message=(
                    f"URA's battery/EV strategy switched {charger_id} "
                    f"on and off {toggles} times in the last "
                    f"{window_s // 60} min (limit {max_n}). It keeps "
                    "running, but this looks like a flip-flop — check "
                    f"the battery/EV settings. Paused by: {owners_str}."
                ),
                alert_type="ev_toggle_tripwire",
                severity="high",
                hazard_type="ev_toggle_tripwire",
                location=str(charger_id),
                date_key=today,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("note_ev_toggle raised (swallowed)", exc_info=True)

    async def _maybe_fire_nm(
        self, surface: str, title: str, message: str,
        alert_type: str = "mismatch",
        severity: str = "critical",
        hazard_type: str = "envoy_write_verification",
        location: str = "battery",
        date_key: str | None = None,
    ) -> None:
        """Fire NM alert once per (surface, alert_type) per calendar day.

        Fix-up B-MED-3: latch is per (surface, alert_type) so that a
        mismatch alert and a subsequent reversion alert on the SAME
        surface do not share a latch — they represent distinct operator
        events and each deserves at most one notification per day.

        Notification Hygiene FIX 3: ``severity`` is now caller-controlled
        (default preserves legacy CRITICAL behavior). The pending-write
        stuck ladder demotes intermediate attempts to "high" so only the
        FINAL attempt + pending_write_standdown page the operator at
        CRITICAL and thus enter the repeat/safe-word/footer machinery
        (which is severity-derived in NM — line 1338 gate on
        Severity.CRITICAL).
        """
        # EC-ENPHASE-CONNECTIVITY-RESILIENCE-1 D2: the episode gate WRAPS
        # the daily latch. A ROUTED write-landing signal on the CFG / reserve
        # surface becomes evidence on the open episode and sends nothing;
        # the episode pages (once) by stakes and outcome. KEPT alert types
        # fall through to the daily latch unchanged.
        if (
            alert_type in EPISODE_ROUTED_ALERT_TYPES
            and surface in EPISODE_SURFACES
            and self._episode_paging_on()
        ):
            try:
                await self._episode_note_evidence(surface, alert_type)
            except Exception:  # noqa: BLE001
                _LOGGER.debug("episode evidence raised (swallowed)", exc_info=True)
            return
        # A-MED-1: callers may pass a `date_key` tied to a specific clock
        # (e.g. LOCAL day for operator-facing surfaces). Default preserves
        # the historical UTC behaviour for all existing callers.
        today = date_key if date_key is not None else (
            dt_util.utcnow().date().isoformat()
        )
        key = f"{surface}:{alert_type}"
        if self._nm_trip_date_by_surface.get(key) == today:
            _LOGGER.debug(
                "WriteVerifier: %s/%s NM alert suppressed "
                "(already fired today)",
                surface, alert_type,
            )
            return
        try:
            send = getattr(self._coord, "_send_nm_alert", None)
            if send is not None:
                await send(
                    title=title,
                    message=message,
                    severity=severity,
                    hazard_type=hazard_type,
                    location=location,
                )
            self._nm_trip_date_by_surface[key] = today
        except Exception:  # noqa: BLE001
            _LOGGER.debug("NM alert failed (swallowed)", exc_info=True)

    # ------------------------------------------------------------------
    # EC-ENPHASE-CONNECTIVITY-RESILIENCE-1 — write episodes (D2), CFG
    # outcome witness (D1), CFG re-send gate (D3), display (D5).
    # ------------------------------------------------------------------
    def _eps(self) -> dict[str, "WriteEpisode"]:
        return self.__dict__.setdefault("_write_episodes", {})

    @staticmethod
    def _episodes_enabled() -> bool:
        """Episode bookkeeping runs iff any of D1 / D2 / D3 is on. With every
        kill knob at its kill value nothing here runs (INV-W6)."""
        from . import energy_const as _ec  # noqa: PLC0415
        return (
            float(_ec.DEFAULT_CFG_RESEND_BASE_S) > 0
            or bool(_ec.WRITE_EPISODE_PAGING_ENABLED)
            or float(_ec.DEFAULT_CFG_OUTCOME_CHARGE_W) > 0
        )

    @staticmethod
    def _episode_paging_on() -> bool:
        from . import energy_const as _ec  # noqa: PLC0415
        return bool(_ec.WRITE_EPISODE_PAGING_ENABLED)

    def _read_local_reserve_fresh(self, battery: Any) -> Optional[float]:
        """The registry-resolved Envoy reserve sensor (never the Enpower
        number), fresh within the Envoy bundle age. None when unresolved,
        unavailable or stale."""
        try:
            from . import energy_const as _ec  # noqa: PLC0415
            eid = self._envoy_reserve_sensor_eid(battery)
            if not eid:
                return None
            return battery._read_fresh_float(  # noqa: SLF001
                eid, float(_ec.DEFAULT_NET_POWER_MAX_AGE_S),
            )
        except Exception:  # noqa: BLE001
            return None

    def _episode_ctx(self, battery: Any, now: datetime) -> dict[str, Any]:
        """Inputs to `episode_stakes` (REUSES TOU, inclement, EVSE-hold)."""
        ctx: dict[str, Any] = {}
        tou: Any = None
        try:
            tou = getattr(battery, "_tou", None) or getattr(
                self._coord, "_tou", None,
            )
            ctx["period"] = (
                tou.get_current_period(dt_util.as_local(now))
                if tou is not None else None
            )
        except Exception:  # noqa: BLE001
            ctx["period"] = None
        try:
            from .energy_tou import above_bottom_rate, season_at  # noqa: PLC0415
            ctx["above_bottom"] = above_bottom_rate(
                tou, season_at(tou, dt_util.as_local(now)),
                ctx["period"],
            )
        except Exception:  # noqa: BLE001
            ctx["above_bottom"] = None
        dec = getattr(battery, "_last_inclement_decision", None)
        ctx["inclement_floor_active"] = (
            getattr(dec, "preonset_floor", None) is not None
        )
        ctx["commanded_reserve"] = getattr(battery, "_last_reserve_level", None)
        try:
            ctx["soc"] = self._read_soc_via_resolver(battery)
        except Exception:  # noqa: BLE001
            ctx["soc"] = None
        local = self._read_local_reserve_fresh(battery)
        ctx["local_reserve"] = local
        floors: list[float] = []
        try:
            if dec is not None and getattr(dec, "hold_depth", None) not in (
                None, "allow_discharge",
            ):
                floors.append(float(dec.reserve_floor))
            if getattr(dec, "preonset_floor", None) is not None:
                floors.append(float(dec.preonset_floor))
            if getattr(self._coord, "_evse_battery_hold_active", False):
                _h = getattr(self._coord, "_evse_hold_soc", None)
                if _h is not None:
                    floors.append(float(_h))
        except (TypeError, ValueError):
            pass
        ctx["protected_floors"] = tuple(floors)
        observed = local
        if observed is None:
            try:
                oracle = self._oracle_entity_for(WRITE_VERIFY_SURFACE_RESERVE)
                raw = self._read_oracle_raw(oracle) if oracle else None
                observed = float(raw) if raw is not None else None
            except (TypeError, ValueError):
                observed = None
        ctx["observed_reserve"] = observed
        return ctx

    def _refresh_stakes(
        self, ep: "WriteEpisode", battery: Any, now: datetime, *,
        force: bool = False,
    ) -> str:
        """Re-evaluate stakes at a TOU boundary or an outcome change (or
        when forced). Returns the current class."""
        ctx = self._episode_ctx(battery, now)
        period = ctx.get("period")
        if force or period != ep.stakes_period:
            ep.stakes = episode_stakes(ep.surface, ep.value, ctx)
            ep.stakes_period = period
        return ep.stakes

    async def _open_episode(
        self, surface: str, value: Any, now: datetime, battery: Any, *,
        sink: Optional[list] = None,
    ) -> "WriteEpisode":
        # Fix-up round 3 D3-MED-1/2: every open (gate, evidence, sweep) first
        # settles a restored, unclosed page for this surface: same desire →
        # this episode adopts it; otherwise its "no longer needed" close.
        adopt = await self._settle_restored_page(
            surface, battery, now, value, sink=sink,
        )
        ep = WriteEpisode(
            episode_id=f"{surface}:{value}:{now.isoformat()}",
            surface=surface,
            value=value,
            opened_at=now,
            slot_anchor=now,
            epoch_at=now,
            unlanded_since=now,
        )
        self._refresh_stakes(ep, battery, now, force=True)
        ep.stakes_at_last_send = ep.stakes
        self._inherit_page_memory(ep, now, force=adopt)
        if adopt:
            # The restored page now lives in this episode (persisted from
            # it, closed by it); consume the record so no later open can
            # send a second close for it.
            mem = self._page_memory().pop(surface, None) or {}
            ep.restored_pair = _coerce_nudge_pair(mem.get("nudge_pair"))
            ep.restored_pair_unknown = ep.restored_pair is None
        self._eps()[surface] = ep
        if surface == WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID and value is True:
            self.__dict__.setdefault("_cfg_on_dates", {})[
                dt_util.as_local(now).date().isoformat()
            ] = now
        await self._emit_anomaly(
            surface,
            "write_episode_open",
            {
                "episode_id": ep.episode_id,
                "commanded": value,
                "stakes": ep.stakes,
            },
        )
        return ep

    def _page_memory(self) -> dict[str, dict[str, Any]]:
        return self.__dict__.setdefault("_episode_page_memory", {})

    @staticmethod
    def _same_episode_value(
        surface: str, a: Any, b: Any, battery: Any = None,
    ) -> bool:
        if a is None or b is None:
            return False
        if surface == WRITE_VERIFY_SURFACE_RESERVE:
            return _same_reserve_desire_tracked(a, b, battery)
        if surface == WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID:
            return bool(a) == bool(b)
        return a == b

    def _remember_pages(
        self, ep: "WriteEpisode", reason: str, now: Optional[datetime] = None,
    ) -> None:
        """Page memory (fix-up B4/B5): the last paged, UNRESOLVED episode per
        surface. Fix-up round 2 D2-HIGH-1: a resolved close (landed, or the
        episode's outcome is a landing) CLEARS the memory, so a later new
        failure always pages; the close time bounds inheritance."""
        if reason == "landed" or ep.outcome in _OUT_RESOLVED:
            self._page_memory().pop(ep.surface, None)
            return
        if ep.first_page is None:
            return
        self._page_memory()[ep.surface] = {
            "episode_id": ep.episode_id,
            "closed_at": now or dt_util.utcnow(),
            "value": ep.value,
            "first_page": ep.first_page,
            "escalated": bool(ep.escalated),
            "at": ep.first_page_at or ep.opened_at,
            "reason": reason,
            "closed": bool(ep.close_sent),
            "nudge_pair": self._battery_nudge_pair(ep.surface),
        }

    def _battery_nudge_pair(self, surface: str) -> Optional[tuple[int, int]]:
        if surface != WRITE_VERIFY_SURFACE_RESERVE:
            return None
        battery = getattr(self._coord, "_battery", None)
        return _coerce_nudge_pair(
            getattr(battery, "_reserve_last_nudge_pair", None),
        )

    @staticmethod
    def _ep_same_reserve(ep: "WriteEpisode", x: Any, battery: Any) -> bool:
        """Reserve ``x`` is the episode's desire: the tracked rule, plus (round
        3 D3-MED-3) for an episode that adopted a restored page while no live
        nudge pair is known, the page's stored pair, or, if that was lost
        too, the value's nudge neighbour."""
        if _same_reserve_desire_tracked(x, ep.value, battery):
            return True
        if not _same_reserve_desire(x, ep.value) or _coerce_nudge_pair(
            getattr(battery, "_reserve_last_nudge_pair", None),
        ) is not None:
            return False
        if ep.restored_pair is not None:
            try:
                return set(ep.restored_pair) == {
                    int(round(float(x))), int(round(float(ep.value))),
                }
            except (TypeError, ValueError):
                return False
        return bool(ep.restored_pair_unknown)

    def _mem_same_value(
        self, surface: str, mem: dict[str, Any], x: Any, battery: Any,
    ) -> bool:
        """Fix-up round 3 D3-MED-3: is ``x`` the same desire as the page
        memory's value? Reserve: the live nudge pair, else the pair stored
        with the page, else (pair unknown, e.g. after a restart) a value and
        its nudge neighbour are one desire (the pre-round-2 rule)."""
        a = mem.get("value")
        if surface != WRITE_VERIFY_SURFACE_RESERVE:
            return self._same_episode_value(surface, a, x, battery)
        if a is None or x is None:
            return False
        pair = _coerce_nudge_pair(
            getattr(battery, "_reserve_last_nudge_pair", None),
        ) or _coerce_nudge_pair(mem.get("nudge_pair"))
        if pair is None:
            # Pair lost only across a restart; live memory keeps round 2.
            if mem.get("reason") != "restart":
                return self._same_episode_value(surface, a, x, battery)
            return _same_reserve_desire(a, x)
        try:
            ia, ib = int(round(float(a))), int(round(float(x)))
        except (TypeError, ValueError):
            return False
        return ia == ib or (
            _same_reserve_desire(ia, ib) and set(pair) == {ia, ib}
        )

    def _inherit_page_memory(
        self, ep: "WriteEpisode", now: datetime, *, force: bool = False,
    ) -> None:
        """A new episode for the SAME value inherits the paged state of the
        last paged, UNRESOLVED episode (expired, superseded, or open at a
        restart) only for continuity: it must open within
        `DEFAULT_WRITE_EPISODE_INHERIT_GAP_S` of that episode closing (fix-up
        round 2 D2-HIGH-1 / D2-MED-1; `force` = the restored-page adoption in
        `_settle_page_memory`). It then sends no fresh first page and still
        sends its close notice when it resolves. (The memory is replaced or
        cleared when this episode closes.)"""
        from . import energy_const as _ec  # noqa: PLC0415
        mem = self._page_memory().get(ep.surface)
        battery = getattr(self._coord, "_battery", None)
        if not mem or not self._mem_same_value(ep.surface, mem, ep.value, battery):
            return
        if not force:
            closed_at = mem.get("closed_at") or mem.get("at")
            try:
                if closed_at is None or (now - closed_at).total_seconds() >= float(
                    _ec.DEFAULT_WRITE_EPISODE_INHERIT_GAP_S
                ):
                    return
            except Exception:  # noqa: BLE001
                return
        ep.first_page = mem.get("first_page")
        ep.escalated = bool(mem.get("escalated"))
        ep.first_page_at = mem.get("at")
        # Unresolved by construction (a resolved close clears the memory),
        # so the new episode still owes its close notice.
        ep.close_sent = False
        ep.repaged = False

    async def _close_episode(
        self, ep: "WriteEpisode", reason: str, now: datetime, *,
        defer_page: bool = False, sink: Optional[list] = None,
    ) -> None:
        """Close an episode. ``defer_page`` (fix-up B2 / D-LOW-1): the close
        notice is queued and sent by `flush_episode_pages` AFTER the write
        that caused the close has been dispatched, as a tracked task."""
        eps = self._eps()
        if eps.get(ep.surface) is ep:
            del eps[ep.surface]
        if (
            self._episode_paging_on()
            and ep.first_page is not None
            and not ep.close_sent
        ):
            if defer_page or sink is not None:
                kwargs = self._episode_page_kwargs(ep, "close", now, reason=reason)
                # Round 3 LOW: a gate call queues into its OWN sink.
                (sink if sink is not None else self.__dict__.setdefault(
                    "_deferred_episode_pages", [],
                )).append(kwargs)
            else:
                await self._fire_episode_page(ep, "close", now, reason=reason)
        self._remember_pages(ep, reason, now)
        await self._emit_anomaly(
            ep.surface,
            "write_episode_close",
            {
                "episode_id": ep.episode_id,
                "reason": reason,
                "outcome": ep.outcome,
                "sends": len(ep.sends),
                "suppressed": ep.suppressed,
                "pages": [p.get("kind") for p in ep.pages],
            },
        )

    def _episode_record_send(
        self, ep: "WriteEpisode", now: datetime, kind: str,
        stakes: Optional[str] = None,
    ) -> None:
        if not ep.sends:
            # Fix-up B3: the first REAL send behaves like a new episode
            # (an evidence-opened episode had no send yet).
            ep.slot_k = 1
            ep.slot_anchor = now
            if ep.landed_at is None:
                ep.unlanded_since = now
        ep.sends.append({"at": now.isoformat(), "value": ep.value, "kind": kind})
        ep.last_send_at = now
        ep.hold_until = None
        if stakes is not None:
            ep.stakes_at_last_send = stakes
        if ep.landed_at is None:
            # The verdict window starts at the latest send (D1).
            ep.epoch_at = now

    @staticmethod
    def _episode_suppress(ep: "WriteEpisode", reason: str) -> bool:
        ep.suppressed += 1
        ep.last_suppress_reason = reason
        _LOGGER.debug(
            "WriteVerifier: %s re-send suppressed (%s, episode %s, "
            "suppressed=%d)", ep.surface, reason, ep.episode_id, ep.suppressed,
        )
        return True

    def _enphase_ev_cloud_entities(self, cfg_eid: Optional[str]) -> dict[str, str]:
        """Resolve the enphase_ev cloud-state entities through the entity
        registry by (platform, translation_key), preferring the config entry
        that owns the CFG write entity. Never by entity_id."""
        out: dict[str, str] = {}
        try:
            from homeassistant.helpers import entity_registry as er
            reg = er.async_get(self.hass)
            entities = getattr(reg, "entities", None)
            values = list(entities.values()) if hasattr(entities, "values") else []
            anchor = reg.async_get(cfg_eid) if cfg_eid else None
            # Fix-up A-LOW-3: only the config entry that owns the CFG write
            # entity. A CFG entity that is not itself an enphase_ev entity
            # (or has no config entry) → no hold (fail open); never the
            # first enphase_ev entity of some other entry.
            if (
                anchor is None
                or getattr(anchor, "platform", None) != ENPHASE_EV_PLATFORM
            ):
                return {}
            ce = getattr(anchor, "config_entry_id", None)
            if ce is None:
                return {}
            dup: set[str] = set()
            wanted = (
                ENPHASE_EV_TK_CLOUD_REACHABLE,
                ENPHASE_EV_TK_CLOUD_BACKOFF_ENDS,
                ENPHASE_EV_TK_SERVICE_STATUS,
            )
            for ent in values:
                if getattr(ent, "platform", None) != ENPHASE_EV_PLATFORM:
                    continue
                if getattr(ent, "config_entry_id", None) != ce:
                    continue
                if getattr(ent, "disabled_by", None) is not None:
                    continue
                tk = getattr(ent, "translation_key", None)
                if tk not in wanted:
                    continue
                if tk in out:
                    dup.add(tk)
                else:
                    out[tk] = ent.entity_id
            for tk in dup:  # ambiguous within the entry → no hold for it
                out.pop(tk, None)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("enphase_ev cloud entity resolution failed", exc_info=True)
        return out

    def _cfg_cloud_hold(
        self, cfg_eid: Optional[str], now: datetime,
    ) -> tuple[bool, Optional[datetime], Any]:
        """D3 cloud-state hold: True while the integration itself is backing
        off (``cloud_backoff_ends`` in the future) or unreachable
        (``cloud_reachable`` off). Missing / unknown / unavailable → no hold
        (fail open to the schedule). ``service_status`` is advisory only."""
        ents = self._enphase_ev_cloud_entities(cfg_eid)
        hold = False
        until: Optional[datetime] = None
        status = None
        try:
            st = self.hass.states.get(ents.get(ENPHASE_EV_TK_SERVICE_STATUS, ""))
            status = st.state if st is not None else None
        except Exception:  # noqa: BLE001
            status = None
        try:
            st = self.hass.states.get(ents.get(ENPHASE_EV_TK_CLOUD_REACHABLE, ""))
            if st is not None and st.state == "off":
                hold = True
        except Exception:  # noqa: BLE001
            pass
        try:
            st = self.hass.states.get(ents.get(ENPHASE_EV_TK_CLOUD_BACKOFF_ENDS, ""))
            if st is not None and st.state not in (
                None, "", "unknown", "unavailable",
            ):
                ts = dt_util.parse_datetime(str(st.state))
                if ts is not None:
                    if ts.tzinfo is None and now.tzinfo is not None:
                        ts = ts.replace(tzinfo=now.tzinfo)
                    if ts > now:
                        hold = True
                        until = ts
        except Exception:  # noqa: BLE001
            pass
        return hold, until, status

    async def cfg_resend_gate(
        self, service: str, target: Any, now: Optional[datetime] = None,
    ) -> bool:
        """D3: True = suppress this CFG service call (a same-value re-send
        inside the backoff). Called from ``_execute_service_action`` before
        ``async_call``. Precedence (first match wins): kill → value change
        (send, supersede, open) → no open episode (send, open) → cloud-state
        hold → rollback re-send → stakes-rise bypass → slot open → suppress.
        Never suppresses a value change (INV-W1)."""
        if service not in ("switch.turn_on", "switch.turn_off") or not target:
            return False
        battery = getattr(self._coord, "_battery", None)
        if battery is None:
            return False
        from .energy_const import DEFAULT_CHARGE_FROM_GRID_ENTITY
        try:
            cfg_eid = battery._get_entity(  # noqa: SLF001
                "charge_from_grid", DEFAULT_CHARGE_FROM_GRID_ENTITY,
                role="write",
            )
        except Exception:  # noqa: BLE001
            return False
        if not cfg_eid or target != cfg_eid:
            return False
        if not self._episodes_enabled():
            return False
        from . import energy_const as _ec  # noqa: PLC0415
        now = now or dt_util.utcnow()
        surface = WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID
        value = service == "switch.turn_on"
        ep = self._eps().get(surface)
        mine: list = []
        try:
            return await self._cfg_resend_gate_inner(
                surface, value, ep, now, battery, cfg_eid, mine,
            )
        finally:
            # No await between this and the caller's `take_episode_pages`:
            # each gate call hands over exactly the closes it raised.
            self.__dict__.setdefault("_deferred_episode_pages", []).extend(mine)

    async def _cfg_resend_gate_inner(
        self, surface: str, value: bool, ep: Any, now: datetime,
        battery: Any, cfg_eid: str, mine: list,
    ) -> bool:
        from . import energy_const as _ec  # noqa: PLC0415
        # Close pages raised here are queued and sent AFTER this write is
        # dispatched (fix-up B2): `_execute_service_action` flushes them.
        # Fix-up B1 / D-HIGH-1: a CFG change made outside this gate (the
        # CoordinatorManager evaluate path) or a desire change supersedes.
        if ep is not None and self._cfg_episode_superseded(ep, battery):
            await self._close_episode(ep, "superseded", now, sink=mine)
            ep = None
        # 3. Value change: always sent; the prior episode is superseded.
        if ep is not None and bool(ep.value) != value:
            await self._close_episode(ep, "superseded", now, sink=mine)
            ep = None
        # 4. Expired → treated as no episode.
        if ep is not None and (now - ep.opened_at).total_seconds() >= float(
            _ec.DEFAULT_WRITE_EPISODE_MAX_S
        ):
            await self._close_episode(ep, "expired", now, sink=mine)
            ep = None
        if ep is None:
            ep = await self._open_episode(surface, value, now, battery, sink=mine)
            self._episode_record_send(ep, now, "open", ep.stakes)
            return False
        # Fix-up B3: an episode with no send yet (opened from verifier
        # evidence) behaves like a new one: its first real send goes out.
        if not ep.sends:
            self._episode_record_send(ep, now, "open", ep.stakes)
            return False
        # 2. Kill: every tick re-sends (today's behavior).
        base_s = float(_ec.DEFAULT_CFG_RESEND_BASE_S)
        if base_s <= 0:
            self._episode_record_send(ep, now, "kill")
            return False
        # 5. Cloud-state hold (the integration's own backoff).
        if _ec.CFG_RESEND_RESPECT_CLOUD_BACKOFF:
            hold, until, status = self._cfg_cloud_hold(cfg_eid, now)
            ep.service_status = status
            if hold:
                ep.hold_until = until
                return self._episode_suppress(ep, "cloud_backoff")
        # 6. Rollback re-send (flag set by D1 in the verify sweep).
        if ep.rollback_resend_due and _ec.CFG_ROLLBACK_IMMEDIATE_RESEND:
            ep.rollback_resend_due = False
            self._episode_record_send(ep, now, "rollback")
            return False
        # 7. Stakes rose since the last send (one bypass per episode).
        stakes_now = self._refresh_stakes(ep, battery, now, force=True)
        if (
            _ec.CFG_STAKES_RISE_BYPASS
            and not ep.bypass_used
            and _STAKES_RANK.get(stakes_now, 0)
            > _STAKES_RANK.get(ep.stakes_at_last_send, 0)
        ):
            ep.bypass_used = True
            self._episode_record_send(ep, now, "stakes_bypass", stakes_now)
            return False
        # 8. Slot k open → send; overdue slots collapse to this one send.
        anchor = ep.slot_anchor or ep.opened_at
        factor = float(_ec.DEFAULT_CFG_RESEND_FACTOR)
        cap_s = float(_ec.DEFAULT_CFG_RESEND_CAP_S)
        # Fix-up A-MED-2: tick tolerance (a slot opens `tol` s early).
        tol = max(0.0, float(_ec.DEFAULT_CFG_RESEND_SLOT_TOLERANCE_S))
        elapsed = (now - anchor).total_seconds() + tol
        if elapsed >= resend_slot_offset_s(ep.slot_k, base_s, factor, cap_s):
            ep.slot_k += 1
            # Overdue slots collapse to this one send (bounded, A-LOW-1).
            guard = int(_ec.CFG_RESEND_SLOT_LOOP_MAX)
            while guard > 0 and elapsed >= resend_slot_offset_s(
                ep.slot_k, base_s, factor, cap_s,
            ):
                ep.slot_k += 1
                guard -= 1
            self._episode_record_send(ep, now, "slot", stakes_now)
            return False
        # 9. Suppress.
        return self._episode_suppress(ep, "backoff")

    def _cfg_episode_superseded(self, ep: "WriteEpisode", battery: Any) -> bool:
        """Fix-up B1 / D-HIGH-1 / D-MED-1: a CFG episode is superseded when
        the last CFG value URA commanded (`_last_charge_from_grid_command`,
        stamped by BOTH the tick tap and the CoordinatorManager evaluate
        path) or the strategy's current desire
        (`_last_charge_from_grid_desired`, only while its stamp is fresh)
        differs from the episode's value. URA's own change is never a
        rollback and never pages as one."""
        if ep.surface != WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID:
            return False
        v = bool(ep.value)
        cmd = getattr(battery, "_last_charge_from_grid_command", None)
        if cmd is not None and bool(cmd) != v and not self._stamp_predates_send(
            ep, getattr(battery, "_last_charge_from_grid_command_at", None),
        ):
            return True
        des = getattr(battery, "_last_charge_from_grid_desired", None)
        if (
            des is not None and bool(des) != v
            and self._desire_stamp_fresh(battery)
            and not self._stamp_predates_send(
                ep, getattr(battery, "_desired_stamped_at", None),
            )
        ):
            return True
        return False

    @staticmethod
    def _stamp_predates_send(ep: "WriteEpisode", stamp: Any) -> bool:
        """Fix-up round 2 B-MED-1 / B-LOW-4: a ledger or desire stamp OLDER
        than the episode's own last send cannot supersede it. Covers the
        in-flight window (the gate opened the episode and sent; the tap
        stamps the ledger only after `async_call` returns) and a blind
        de-escalate send made after the last desire stamp. Unknown → False
        (supersede as before)."""
        last = ep.last_send_at
        if last is None or stamp is None:
            return False
        try:
            return stamp < last
        except Exception:  # noqa: BLE001
            return False

    def take_episode_pages(self) -> list[dict[str, Any]]:
        """Fix-up round 2 B-LOW-1: hand the pages THIS gate call queued to
        its own caller, so a concurrent call cannot flush them early."""
        queued = self.__dict__.get("_deferred_episode_pages") or []
        self._deferred_episode_pages = []
        return list(queued)

    def flush_episode_pages(
        self, pages: Optional[list[dict[str, Any]]] = None,
    ) -> None:
        """Fix-up B2 / D-LOW-1: send the close notices queued by the gate,
        AFTER the write went out, each as a tracked background task (strong
        reference kept in `_episode_page_tasks`, cancelled by `cancel_all`).
        Never raises."""
        if pages is None:
            queued = self.__dict__.get("_deferred_episode_pages") or []
            self._deferred_episode_pages = []
        else:
            queued = list(pages)
        if not queued:
            return
        # Fix-up round 2 B-LOW-2: nothing is spawned after teardown.
        if self.__dict__.get("_episode_pages_torn_down"):
            return
        tasks = self.__dict__.setdefault("_episode_page_tasks", set())
        for kwargs in queued:
            try:
                coro = self._send_episode_page(kwargs)
                bg = getattr(self.hass, "async_create_background_task", None)
                task = (
                    bg(coro, "ura_ec_write_episode_page") if bg is not None
                    else self.hass.async_create_task(coro)
                )
                tasks.add(task)
                task.add_done_callback(tasks.discard)
            except Exception:  # noqa: BLE001
                try:
                    coro.close()
                except Exception:  # noqa: BLE001
                    pass
                _LOGGER.debug("episode page spawn failed (swallowed)", exc_info=True)

    def next_resend_at(self, ep: "WriteEpisode") -> Optional[datetime]:
        try:
            from . import energy_const as _ec  # noqa: PLC0415
            base_s = float(_ec.DEFAULT_CFG_RESEND_BASE_S)
            if base_s <= 0 or ep.surface != WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID:
                return None
            anchor = ep.slot_anchor or ep.opened_at
            tol = max(0.0, float(_ec.DEFAULT_CFG_RESEND_SLOT_TOLERANCE_S))
            nxt = anchor + timedelta(seconds=max(0.0, resend_slot_offset_s(
                ep.slot_k, base_s, float(_ec.DEFAULT_CFG_RESEND_FACTOR),
                float(_ec.DEFAULT_CFG_RESEND_CAP_S),
            ) - tol))
            if ep.hold_until is not None and ep.hold_until > nxt:
                nxt = ep.hold_until
            return nxt
        except Exception:  # noqa: BLE001
            return None

    # ---- D1 witness ----------------------------------------------------
    def _read_cfg_sample(self, battery: Any, now: datetime) -> CfgSample:
        """One witness sample: B and S through their existing fresh-gated
        properties, N through a classifier-local fresh read (the
        `net_power_w` property itself stays ungated). Data time = the net
        power state's `last_reported` (the three Envoy values share a poll)."""
        from . import energy_const as _ec  # noqa: PLC0415
        from .energy_battery import _state_age_s  # noqa: PLC0415
        b = s = n = None
        t = now
        try:
            b = battery.battery_power_w
            s = battery.solar_production_w
            n = battery._read_fresh_power_w(  # noqa: SLF001
                "net_power", float(_ec.DEFAULT_NET_POWER_MAX_AGE_S),
                stamp="last_reported",
            )
            eid = battery._get_entity("net_power")  # noqa: SLF001
            st = self.hass.states.get(eid) if eid else None
            age = _state_age_s(st, stamp="last_reported") if st is not None else None
            if n is not None and age is not None:
                t = now - timedelta(seconds=float(age))
        except Exception:  # noqa: BLE001
            _LOGGER.debug("CFG witness sample read failed", exc_info=True)
        return CfgSample(t=t, b=b, n=n, s=s)

    def _cfg_cloud_switch(self, battery: Any) -> tuple[Optional[bool], Optional[datetime]]:
        try:
            oracle = self._oracle_entity_for(WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID)
            st = self.hass.states.get(oracle) if oracle else None
            if st is None or st.state not in ("on", "off"):
                return None, None
            return st.state == "on", getattr(st, "last_changed", None)
        except Exception:  # noqa: BLE001
            return None, None

    def _cfg_headroom_state(self, battery: Any) -> Optional[str]:
        """Verdict-time headroom (ON leg): reserve pending (pending ladder
        active, or the local reserve differs from the commanded reserve) →
        abstain_reserve_pending; R - SOC below the minimum → abstain_headroom.
        R = local witness if fresh, else commanded. Unknown → None."""
        from . import energy_const as _ec  # noqa: PLC0415
        try:
            if self.is_pending_episode_active(WRITE_VERIFY_SURFACE_RESERVE):
                return OUT_ABSTAIN_RESERVE_PENDING
            cmd = getattr(battery, "_last_reserve_level", None)
            local = self._read_local_reserve_fresh(battery)
            # Fix-up A-HIGH-1: a nudged command is the same desire.
            if local is not None and cmd is not None and not (
                _same_reserve_desire(local, cmd)
            ):
                return OUT_ABSTAIN_RESERVE_PENDING
            r = local if local is not None else cmd
            soc = self._read_soc_via_resolver(battery)
            if r is None or soc is None:
                return None
            if float(r) - float(soc) < float(
                _ec.DEFAULT_CFG_OUTCOME_MIN_HEADROOM_PCT
            ):
                return OUT_ABSTAIN_HEADROOM
        except Exception:  # noqa: BLE001
            return None
        return None

    async def _cfg_physics_step(
        self, ep: "WriteEpisode", battery: Any, now: datetime,
    ) -> None:
        from . import energy_const as _ec  # noqa: PLC0415
        charge_w = float(_ec.DEFAULT_CFG_OUTCOME_CHARGE_W)
        if charge_w <= 0:
            ep.physics_outcome = None
            return
        off_w = float(_ec.DEFAULT_CFG_OFF_LANDED_W)
        confirm_s = float(_ec.DEFAULT_CFG_ROLLBACK_CONFIRM_S)
        ep.samples.append(self._read_cfg_sample(battery, now))
        if len(ep.samples) > 96:
            del ep.samples[: len(ep.samples) - 96]
        value = bool(ep.value)
        if ep.landed_at is None:
            po = classify_cfg_outcome(
                value, ep.epoch_at or ep.opened_at, ep.samples, now,
                cloud_on=None, cloud_changed_at=None,
                headroom=self._cfg_headroom_state(battery) if value else None,
                charge_w=charge_w, off_w=off_w,
                on_window_s=float(_ec.DEFAULT_CFG_ON_WINDOW_S),
                off_window_s=float(_ec.DEFAULT_CFG_OFF_WINDOW_S),
                late_s=float(_ec.DEFAULT_CFG_OUTCOME_LATE_S),
                confirm_s=confirm_s,
                unlanded_since=ep.unlanded_since or ep.opened_at,
            )
            if po in (OUT_LANDED, OUT_LANDED_LATE):
                ep.landed_at = now
                # Fix-up (D-MED-4 safety): the rollback attribution anchor
                # is the data time of the first passing sample, so a cloud
                # switch that snapped back BEFORE the battery was seen in
                # the commanded state is never read as a post-landing flip.
                _ep0 = ep.epoch_at or ep.opened_at
                _tgt = V_GRID if value else V_NOT_GRID
                ep.landed_epoch = next(
                    (
                        x.t for x in sorted(ep.samples, key=lambda y: y.t)
                        if x.t > _ep0 and classify_cfg_sample(
                            x.b, x.n, x.s, charge_w, off_w,
                        ) == _tgt
                    ),
                    _ep0,
                )
                ep.physics_outcome = po
            elif po == OUT_PENDING and ep.physics_outcome not in (
                None, OUT_PENDING, OUT_LANDED, OUT_LANDED_LATE,
                OUT_CLOUD_DISAGREES,
            ):
                pass  # a failing outcome stays until a pass or a new verdict
            else:
                ep.physics_outcome = po
            return
        cloud_on, changed = self._cfg_cloud_switch(battery)
        if (
            ep.cloud_flip_at is None
            and cloud_on is not None
            and cloud_on != value
            and changed is not None
            and ep.landed_epoch is not None
            and changed > ep.landed_epoch
            and changed != ep.flip_resolved
        ):
            ep.cloud_flip_at = changed
        if ep.cloud_flip_at is None:
            return
        rb = classify_cfg_rollback(
            value, ep.cloud_flip_at, ep.samples,
            charge_w=charge_w, off_w=off_w, confirm_s=confirm_s,
        )
        if rb == OUT_ROLLED_BACK:
            flip = ep.cloud_flip_at
            ep.flip_resolved = flip
            ep.cloud_flip_at = None
            ep.physics_outcome = OUT_ROLLED_BACK
            ep.landed_at = None
            ep.landed_epoch = None
            ep.epoch_at = now
            ep.unlanded_since = now
            ep.landed_detail = flip.isoformat() if flip else None
            if not ep.rollback_seen:
                ep.rollback_seen = True
                ep.rollback_resend_due = True
        elif rb == OUT_CLOUD_DISAGREES:
            ep.flip_resolved = ep.cloud_flip_at
            ep.cloud_flip_at = None
            ep.physics_outcome = OUT_CLOUD_DISAGREES
            if not ep.cloud_disagrees_logged:
                ep.cloud_disagrees_logged = True
                await self._emit_anomaly(
                    ep.surface,
                    "cfg_cloud_disagrees",
                    {"episode_id": ep.episode_id, "commanded": ep.value},
                )

    # ---- D2 outcome + paging ---------------------------------------------
    def _episode_outcome(self, ep: "WriteEpisode") -> tuple[str, bool]:
        """Effective outcome (and whether it came from the cloud fallback).
        CFG: the D1 outcome; when D1 cannot speak (undecided / abstain / off)
        the cloud verifier's latest signal maps onto the same classes.
        Reserve: the local-witness verifier's signals (A10)."""
        mapped = None
        for kind, _at in reversed(ep.evidence):
            if kind == "cloud_ok":
                mapped = OUT_LANDED
            elif kind == "reverted":
                mapped = OUT_ROLLED_BACK
            elif kind in ("persistent_mismatch", "pending_write_standdown"):
                mapped = OUT_NEVER
            else:
                continue
            break
        if ep.surface == WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID:
            from . import energy_const as _ec  # noqa: PLC0415
            po = ep.physics_outcome
            if po is not None and po not in _OUT_FALLBACK_ELIGIBLE:
                return po, False
            # Fix-up D-MED-2: while the physics witness is on and has no
            # verdict yet (no samples, or its window has not closed), the
            # outcome is pending: cloud evidence alone does not decide.
            if po is None and float(_ec.DEFAULT_CFG_OUTCOME_CHARGE_W) > 0:
                return OUT_PENDING, False
            if mapped is not None:
                return mapped, True
            return (po or OUT_PENDING), False
        # Fix-up round 2 D2-LOW-3 (traced, unreachable): a reserve
        # `reverted` / `persistent_mismatch` CAN be raised on the cloud
        # oracle alone when the local witness is unreadable, but it can never
        # page CRITICAL: the outcome change forces `_refresh_stakes`, whose
        # ctx reads the same `_read_local_reserve_fresh`, and
        # `episode_stakes` returns S1 for reserve only when that local
        # reading is not None. So no HIGH cap is needed here.
        return (mapped or OUT_PENDING), False

    async def _episode_evaluate(
        self, ep: "WriteEpisode", battery: Any, now: datetime,
    ) -> None:
        outcome, fallback = self._episode_outcome(ep)
        changed = outcome != ep.outcome
        prev = ep.outcome
        ep.fallback = fallback
        if changed:
            ep.outcome = outcome
            ep.outcome_at = now
            if ep.surface == WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID:
                self._cfg_outcome = outcome
                self._cfg_outcome_at = now
                if outcome in _OUT_DECISIVE and not fallback:
                    self._cfg_decisive_at = now
            # D3: a landed verdict resets the backoff schedule.
            if outcome in (OUT_LANDED, OUT_LANDED_LATE) and prev not in (
                OUT_LANDED, OUT_LANDED_LATE, OUT_CLOUD_DISAGREES,
            ):
                ep.slot_k = 1
                ep.slot_anchor = now
        self._refresh_stakes(ep, battery, now, force=changed)
        await self._episode_page_step(ep, now)
        if (
            ep.surface == WRITE_VERIFY_SURFACE_RESERVE
            and ep.outcome == OUT_LANDED
        ):
            await self._close_episode(ep, "landed", now)

    async def _episode_page_step(self, ep: "WriteEpisode", now: datetime) -> None:
        """Page matrix (D2). At most one first page, one S2→S1 escalation,
        one close notice and one landed-late summary line per episode."""
        if not self._episode_paging_on():
            return
        sev = _STAKES_PAGE_SEVERITY.get(ep.stakes)
        # Fix-up D-MED-2: cloud-only evidence never sends S1/CRITICAL.
        if ep.fallback and sev == "critical":
            sev = "high"
        o = ep.outcome
        if o in (OUT_NEVER, OUT_ROLLED_BACK):
            if sev is None:
                return
            # Fix-up D-MED-4: a new failure after the "resolved" close of
            # this episode re-arms the page latches once per episode.
            if ep.close_sent and ep.first_page is not None and not ep.repaged:
                ep.repaged = True
                ep.first_page = None
                ep.escalated = False
                ep.close_sent = False
            if ep.first_page is None:
                await self._fire_episode_page(ep, "first", now, severity=sev)
            elif (
                ep.first_page == "high"
                and sev == "critical"
                and not ep.escalated
            ):
                await self._fire_episode_page(ep, "escalation", now, severity=sev)
            return
        if o in (OUT_LANDED, OUT_LANDED_LATE, OUT_CLOUD_DISAGREES):
            if ep.first_page is not None and not ep.close_sent:
                await self._fire_episode_page(ep, "close", now, reason="landed")
            elif (
                o == OUT_LANDED_LATE
                and sev is not None
                and ep.first_page is None
                and not ep.summary_sent
            ):
                await self._fire_episode_page(ep, "summary", now, severity=sev)

    @staticmethod
    def _expiry_retry_text() -> str:
        """Fix-up round 2 D2-LOW-2: say what the gate really does after an
        expiry. The gate reopens the episode at slot 1, so "hourly" is true
        only when the schedule's FIRST step is already the hourly cap."""
        from . import energy_const as _ec  # noqa: PLC0415
        base = float(_ec.DEFAULT_CFG_RESEND_BASE_S)
        cap = float(_ec.DEFAULT_CFG_RESEND_CAP_S)
        if base <= 0:
            return "; URA re-sends it every decision cycle"
        first = resend_slot_offset_s(
            1, base, float(_ec.DEFAULT_CFG_RESEND_FACTOR), cap,
        )
        cap = cap if cap > 0 else base
        every = "hourly" if cap == 3600 else f"every {cap / 60.0:.0f} min"
        if first >= cap:
            return f"; URA keeps trying {every}"
        return (
            f"; URA keeps re-sending it on a backoff (next in about "
            f"{first / 60.0:.0f} min, then up to {every})"
        )

    def _landed_text(self, ep: "WriteEpisode") -> str:
        if ep.surface == WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID:
            last = ep.samples[-1] if ep.samples else None
            if ep.value and last is not None and last.b is not None:
                return f"battery charging {float(last.b) / 1000.0:.1f} kW"
            if not ep.value:
                return "battery not charging from the grid"
            return "confirmed by the Enphase cloud"
        battery = getattr(self._coord, "_battery", None)
        local = self._read_local_reserve_fresh(battery) if battery else None
        if local is not None:
            return f"reserve reads {local:.0f}%"
        return "confirmed by the Enphase cloud"

    async def _fire_episode_page(
        self, ep: "WriteEpisode", kind: str, now: datetime, *,
        severity: Optional[str] = None, reason: Optional[str] = None,
    ) -> None:
        """Send one episode page via `_send_nm_alert` with hazard
        `envoy_write_episode` (no daily latch; the episode bounds it)."""
        kwargs = self._episode_page_kwargs(
            ep, kind, now, severity=severity, reason=reason,
        )
        await self._send_episode_page(kwargs)

    async def _send_episode_page(self, kwargs: dict[str, Any]) -> None:
        try:
            send = getattr(self._coord, "_send_nm_alert", None)
            if send is not None:
                await send(**kwargs)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("episode page failed (swallowed)", exc_info=True)

    def _episode_page_kwargs(
        self, ep: "WriteEpisode", kind: str, now: datetime, *,
        severity: Optional[str] = None, reason: Optional[str] = None,
    ) -> dict[str, Any]:
        """Build one episode page and set its latch (before any await, so a
        re-entrant step cannot double-send)."""
        from . import energy_const as _ec  # noqa: PLC0415

        def _hm(t: Optional[datetime]) -> str:
            try:
                return dt_util.as_local(t).strftime("%H:%M") if t else "?"
            except Exception:  # noqa: BLE001
                return "?"

        cfg = ep.surface == WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID
        label = "Charge from grid" if cfg else "Battery reserve"
        val = ("ON" if ep.value else "OFF") if cfg else f"{ep.value}%"
        tail = f" [episode {ep.episode_id}]"
        unconfirmed = " (not confirmed at the battery)" if ep.fallback else ""
        quiet = summary_only = False
        if kind in ("first", "escalation", "summary"):
            if ep.outcome == OUT_ROLLED_BACK:
                title = f"{label} rolled back"
                resent = (
                    " URA re-sent it."
                    if cfg and _ec.CFG_ROLLBACK_IMMEDIATE_RESEND else ""
                )
                rb_at = None
                try:
                    rb_at = dt_util.parse_datetime(ep.landed_detail) if (
                        ep.landed_detail
                    ) else None
                except Exception:  # noqa: BLE001
                    rb_at = None
                msg = (
                    f"URA set {label.lower()} {val} at {_hm(ep.opened_at)}; "
                    f"it was switched back at {_hm(rb_at or ep.outcome_at)}"
                    f"{unconfirmed}.{resent}"
                )
            elif kind == "summary":
                title = f"{label} applied late"
                msg = (
                    f"URA set {label.lower()} {val} at {_hm(ep.opened_at)}; "
                    f"it took effect late ({_hm(ep.outcome_at)})."
                )
                summary_only = True
            else:
                title = f"{label} not applied"
                err = f" {ep.last_error}." if ep.last_error else ""
                nxt = self.next_resend_at(ep)
                retry = (
                    f" URA keeps re-sending on a backoff (next {_hm(nxt)})."
                    if nxt else ""
                )
                msg = (
                    f"URA set {label.lower()} {val} at {_hm(ep.opened_at)} "
                    f"and it has not taken effect{unconfirmed}.{err}{retry}"
                )
            if kind == "escalation":
                title = f"{title} (now costly)"
        else:  # close
            title = (
                f"{label} still not applied" if reason == "expired"
                else f"{label} write resolved"
            )
            quiet = True
            if reason == "landed":
                msg = f"{label} {val} landed at {_hm(now)} ({self._landed_text(ep)})."
            elif reason == "superseded":
                msg = (
                    f"URA changed the command at {_hm(now)}; the earlier write "
                    "is no longer needed."
                )
            else:
                # Fix-up B5: say plainly what happened (the gate reopens the
                # episode and keeps re-sending on its schedule).
                hours = float(_ec.DEFAULT_WRITE_EPISODE_MAX_S) / 3600.0
                keeps = self._expiry_retry_text() if cfg else ""
                msg = (
                    f"{label} {val} still not applied after {hours:.0f} "
                    f"hours{keeps}."
                )
            severity = "critical" if ep.escalated else (ep.first_page or "high")
        kwargs: dict[str, Any] = {
            "title": title,
            "message": msg + tail,
            "severity": severity or "high",
            "hazard_type": _ec.WRITE_EPISODE_HAZARD,
            "location": "battery",
        }
        if quiet:
            kwargs["quiet"] = True
        if summary_only:
            kwargs["summary_only"] = True
        # Latch BEFORE the await so a re-entrant step cannot double-send.
        if kind == "first":
            ep.first_page = severity
            ep.first_page_at = now
        elif kind == "escalation":
            ep.escalated = True
        elif kind == "summary":
            ep.summary_sent = True
        else:
            ep.close_sent = True
        ep.pages.append({"kind": kind, "severity": kwargs["severity"],
                         "at": now.isoformat()})
        return kwargs

    async def _episode_note_evidence(
        self, surface: str, kind: str, now: Optional[datetime] = None,
    ) -> None:
        """A ROUTED verifier signal (or cloud confirmation) becomes evidence
        on the surface's open episode (opened from the ledger if none)."""
        now = now or dt_util.utcnow()
        battery = getattr(self._coord, "_battery", None)
        if battery is None:
            return
        ledger, _at = self._commanded_ledger(battery, surface)
        eps = self._eps()
        ep = eps.get(surface)
        if (
            ep is not None
            and surface == WRITE_VERIFY_SURFACE_RESERVE
            and ledger is not None
            and ep.value is not None
            and not self._ep_same_reserve(ep, ledger, battery)
        ):
            await self._close_episode(ep, "superseded", now)
            ep = None
        # Fix-up B1 / D-HIGH-1 / D-MED-1: CFG command or desire changed.
        if ep is not None and self._cfg_episode_superseded(ep, battery):
            await self._close_episode(ep, "superseded", now)
            ep = None
        if ep is None:
            if kind == "cloud_ok" or ledger is None:
                return
            # Never open a CFG episode for a value URA no longer wants.
            if surface == WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID:
                des = getattr(battery, "_last_charge_from_grid_desired", None)
                if (
                    des is not None and bool(des) != bool(ledger)
                    and self._desire_stamp_fresh(battery)
                ):
                    return
            ep = await self._open_episode(surface, ledger, now, battery)
        if kind == "cloud_ok" and ep.evidence and ep.evidence[-1][0] == "cloud_ok":
            return
        ep.evidence.append((kind, now))
        if kind == "cloud_ok":
            ep.cloud_ok = True
        await self._episode_evaluate(ep, battery, now)

    async def _episode_cloud_confirms(self, surface: str) -> None:
        """Verify OK / local witness confirms → landed evidence."""
        if not self._episodes_enabled() or surface not in EPISODE_SURFACES:
            return
        if surface not in self._eps():
            return
        try:
            await self._episode_note_evidence(surface, "cloud_ok")
        except Exception:  # noqa: BLE001
            _LOGGER.debug("episode cloud-confirm raised", exc_info=True)

    async def _episodes_step(
        self, battery: Any, now: Optional[datetime] = None,
        gen: Optional[int] = None,
    ) -> None:
        """Per verify sweep: expiry, reserve supersession, the D1 sample +
        outcome, stakes, paging; then the D5 zero-fire trip-wire."""
        if not self._episodes_enabled():
            return
        from . import energy_const as _ec  # noqa: PLC0415
        now = now or dt_util.utcnow()
        # A live sweep means the coordinator is (re)set up: re-allow page
        # tasks after a teardown + re-setup of the same verifier (B-LOW-2).
        # Round 3 LOW: only a sweep that STARTED after the latest teardown
        # (its generation, captured before its first await) may re-allow.
        cur = int(self.__dict__.get("_teardown_gen", 0))
        if gen is None or gen == cur:
            self._episode_pages_torn_down = False
        await self._settle_page_memory(battery, now)
        for surface in list(self._eps()):
            ep = self._eps().get(surface)
            if ep is None:
                continue
            if (now - ep.opened_at).total_seconds() >= float(
                _ec.DEFAULT_WRITE_EPISODE_MAX_S
            ):
                await self._close_episode(ep, "expired", now)
                continue
            if surface == WRITE_VERIFY_SURFACE_RESERVE:
                cmd = getattr(battery, "_last_reserve_level", None)
                # Fix-up A-HIGH-1: the plain/nudge alternation of one
                # desire is not a new command.
                if cmd is not None and ep.value is not None and not (
                    self._ep_same_reserve(ep, cmd, battery)
                ):
                    await self._close_episode(ep, "superseded", now)
                    continue
            # Fix-up B1 / D-HIGH-1 / D-MED-1: supersede BEFORE the physics
            # step, so URA's own change can never classify as a rollback.
            if self._cfg_episode_superseded(ep, battery):
                await self._close_episode(ep, "superseded", now)
                continue
            if surface == WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID:
                await self._cfg_physics_step(ep, battery, now)
            await self._episode_evaluate(ep, battery, now)
        await self._cfg_witness_silent_check(now)

    def _memory_value_flipped(
        self, surface: str, mem: dict[str, Any], battery: Any,
    ) -> bool:
        """Fix-up round 2 D2-MED-1: the command or a FRESH desire now wants a
        different value than the remembered one (CFG: the opposite value;
        reserve: a value outside the tracked nudge band)."""
        if surface == WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID:
            cmd = getattr(battery, "_last_charge_from_grid_command", None)
            des = getattr(battery, "_last_charge_from_grid_desired", None)
            same = lambda x: bool(x) == bool(mem.get("value"))  # noqa: E731
        else:
            cmd = getattr(battery, "_last_reserve_level", None)
            des = getattr(battery, "_last_reserve_level_desired", None)
            same = lambda x: self._mem_same_value(  # noqa: E731
                surface, mem, x, battery,
            )
        if cmd is not None and not same(cmd):
            return True
        return bool(
            des is not None and not same(des) and self._desire_stamp_fresh(battery)
        )

    def _reserve_value_live(self, value: Any, battery: Any) -> bool:
        """Restart close-out evidence, reserve only: the LOCAL Envoy witness
        confirms the value. Fix-up round 3 D3-HIGH-1: CFG has no restart
        close-out; its restored page is always adopted and the live D1
        battery-power verdict closes it (the cloud switch is never proof)."""
        return self._local_confirms(battery, value)

    def _restored_episode(
        self, surface: str, mem: dict[str, Any], now: datetime,
    ) -> "WriteEpisode":
        value = mem.get("value")
        at = mem.get("at") or now
        ep = WriteEpisode(
            episode_id=str(
                mem.get("episode_id") or f"{surface}:{value}:{at.isoformat()}"
            ),
            surface=surface, value=value, opened_at=at,
            slot_anchor=at, epoch_at=at, unlanded_since=at,
        )
        ep.first_page = mem.get("first_page")
        ep.escalated = bool(mem.get("escalated"))
        ep.first_page_at = at
        return ep

    async def _settle_restored_page(
        self, surface: str, battery: Any, now: datetime,
        value: Any = None, *, sink: Optional[list] = None,
    ) -> bool:
        """Fix-up round 3: the ONE settle point for a restored, unclosed page
        (``reason == "restart"``). Called before any episode for the surface
        opens (`_open_episode`: gate, evidence, sweep). Returns True when the
        episode about to open (for ``value``; None = the page's own value)
        must ADOPT the page (no new first page, owes the close; never subject
        to the inherit gap). When the desire moved or ``value`` is a
        different desire, the old page gets its "no longer needed" close
        (queued into ``sink`` when given) and is dropped → False."""
        mem = self._page_memory().get(surface)
        if not mem or mem.get("reason") != "restart" or mem.get("closed"):
            return False
        moved = self._memory_value_flipped(surface, mem, battery) or (
            value is not None
            and not self._mem_same_value(surface, mem, value, battery)
        )
        if not moved:
            return True
        old = self._restored_episode(surface, mem, now)
        await self._close_episode(old, "superseded", now, sink=sink)
        self._page_memory().pop(surface, None)
        return False

    async def _settle_page_memory(self, battery: Any, now: datetime) -> None:
        """Once per verify sweep, for each surface with page memory and NO
        open episode:
        - a restored page (``restart``, close not yet sent): settled by
          `_settle_restored_page`; if still wanted, reserve whose LOCAL
          witness shows the value → "resolved" close; otherwise (and always
          for CFG, D3-HIGH-1) adopted into an episode that pages its close;
        - otherwise a flipped command / fresh desire drops the memory."""
        mem_all = self._page_memory()
        for surface in list(mem_all):
            mem = mem_all.get(surface)
            if not mem or surface in self._eps():
                continue
            if mem.get("reason") == "restart" and not mem.get("closed"):
                if not await self._settle_restored_page(surface, battery, now):
                    continue
                value = mem.get("value")
                if (
                    surface == WRITE_VERIFY_SURFACE_RESERVE
                    and self._reserve_value_live(value, battery)
                ):
                    ep = self._restored_episode(surface, mem, now)
                    ep.outcome = OUT_LANDED
                    await self._close_episode(ep, "landed", now)
                else:
                    await self._open_episode(surface, value, now, battery)
                continue
            if self._memory_value_flipped(surface, mem, battery):
                mem_all.pop(surface, None)

    async def _cfg_witness_silent_check(self, now: datetime) -> None:
        """D5 zero-fire trip-wire (§4)."""
        from . import energy_const as _ec  # noqa: PLC0415
        nights = int(_ec.DEFAULT_CFG_WITNESS_SILENT_NIGHTS)
        if nights <= 0 or float(_ec.DEFAULT_CFG_OUTCOME_CHARGE_W) <= 0:
            return
        win = timedelta(days=float(_ec.DEFAULT_CFG_WITNESS_SILENT_WINDOW_D))
        dates = self.__dict__.setdefault("_cfg_on_dates", {})
        for k in [k for k, t in dates.items() if t < now - win]:
            del dates[k]
        if len(dates) < nights:
            return
        decisive = getattr(self, "_cfg_decisive_at", None)
        if decisive is not None and decisive >= now - win:
            return
        fired = getattr(self, "_cfg_witness_silent_fired_at", None)
        if fired is not None and now - fired < win:
            return
        self._cfg_witness_silent_fired_at = now
        await self._emit_anomaly(
            WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID,
            "cfg_outcome_witness_silent",
            {
                "on_nights": len(dates),
                "window_d": float(_ec.DEFAULT_CFG_WITNESS_SILENT_WINDOW_D),
                "severity_class": "HIGH",
            },
        )

    def episode_attrs(self) -> dict[str, Any]:
        """D5 display attributes."""
        out: dict[str, Any] = {
            "cfg_outcome": getattr(self, "_cfg_outcome", None),
            "cfg_outcome_at": (
                self._cfg_outcome_at.isoformat()
                if getattr(self, "_cfg_outcome_at", None) else None
            ),
            "write_episode": None,
        }
        eps = self._eps()
        ep = eps.get(WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID) or eps.get(
            WRITE_VERIFY_SURFACE_RESERVE,
        )
        if ep is not None:
            nxt = self.next_resend_at(ep)
            out["write_episode"] = {
                "episode_id": ep.episode_id,
                "surface": ep.surface,
                "value": ep.value,
                "opened_at": ep.opened_at.isoformat(),
                "sends": len(ep.sends),
                "suppressed": ep.suppressed,
                "next_resend_at": nxt.isoformat() if nxt else None,
                "stakes": ep.stakes,
                "outcome": ep.outcome,
                "pages": [p.get("kind") for p in ep.pages],
            }
        return out

    # ------------------------------------------------------------------
    # Teardown (Fix-up B-HIGH-3, Bug Class #38 — timer leaks)
    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    # Rider (2026-07-13, B-LOW-2 close) — persist/restore _records
    # ------------------------------------------------------------------
    def dump_records_for_persist(self) -> dict[str, dict[str, Any]]:
        """Serialize per-surface `_records` for KV persistence.

        Called from EnergyCoordinator `_save_evse_state` (existing 15-min
        cadence + teardown — no new timer, Bug Class #19/#42). Preserves
        `verified_at` VERBATIM so age renders honestly after restore.
        """
        out: dict[str, dict[str, Any]] = {}
        for surface, rec in self._records.items():
            out[surface] = {
                "commanded": rec.commanded,
                "oracle_seen": rec.oracle_seen,
                "verified_at": rec.verified_at,
                "status": rec.status,
            }
        # Fix-up B4: each surface's paged state (open paged episode, else
        # the page memory) rides the same KV blob, so a page sent before a
        # restart still gets its close notice after it. Absent when nothing
        # was paged (byte-identical payload otherwise).
        pages: dict[str, dict[str, Any]] = {}
        try:
            for surface in EPISODE_SURFACES:
                ep = self._eps().get(surface)
                if ep is not None and ep.first_page is not None:
                    # Fix-up round 2 D2-HIGH-1: a resolved episode leaves no
                    # page memory (a later failure is a new episode).
                    if ep.outcome in _OUT_RESOLVED:
                        continue
                    at = ep.first_page_at or ep.opened_at
                    pages[surface] = {
                        "episode_id": ep.episode_id,
                        "closed_at": dt_util.utcnow().isoformat(),
                        "value": ep.value,
                        "first_page": ep.first_page,
                        "escalated": bool(ep.escalated),
                        "closed": bool(ep.close_sent),
                        "at": at.isoformat(),
                        "reason": "restart",
                        "nudge_pair": (
                            self._battery_nudge_pair(surface) or ep.restored_pair
                        ),
                    }
                    continue
                mem = self._page_memory().get(surface)
                if mem and mem.get("at") is not None:
                    pages[surface] = {
                        **{k: mem.get(k) for k in (
                            "value", "first_page", "escalated", "closed",
                            "reason", "episode_id", "nudge_pair",
                        )},
                        "at": mem["at"].isoformat(),
                        "closed_at": (
                            mem["closed_at"].isoformat()
                            if mem.get("closed_at") is not None
                            else mem["at"].isoformat()
                        ),
                    }
        except Exception:  # noqa: BLE001
            _LOGGER.debug("episode page state dump failed", exc_info=True)
        if pages:
            out["_episode_pages"] = pages
        return out

    def _restore_episode_pages(self, payload: Any) -> None:
        """Fix-up B4: re-adopt the persisted page state as page memory. An
        episode open at the restart comes back with reason ``restart`` (the
        next episode for the same value inherits it: no new first page, and
        the close notice when it resolves)."""
        if not isinstance(payload, dict):
            return
        mem = self._page_memory()
        for surface in EPISODE_SURFACES:
            d = payload.get(surface)
            if not isinstance(d, dict) or surface in mem:
                continue
            try:
                at = dt_util.parse_datetime(str(d.get("at")))
            except Exception:  # noqa: BLE001
                at = None
            fp = d.get("first_page")
            if at is None or fp not in ("high", "critical"):
                continue
            try:
                closed_at = dt_util.parse_datetime(str(d.get("closed_at")))
            except Exception:  # noqa: BLE001
                closed_at = None
            mem[surface] = {
                "episode_id": d.get("episode_id"),
                "closed_at": closed_at or at,
                "value": d.get("value"),
                "first_page": fp,
                "escalated": bool(d.get("escalated")),
                "closed": bool(d.get("closed")),
                "at": at,
                "reason": str(d.get("reason") or "restart"),
                "nudge_pair": _coerce_nudge_pair(d.get("nudge_pair")),
            }

    def restore_records_from_persist(
        self, payload: dict[str, Any]
    ) -> None:
        """Rehydrate `_records` from KV payload.

        Semantics:
          - Only surfaces still in NO_DATA state are rehydrated (do NOT
            clobber a post-boot fresh outcome).
          - `verified_at` is preserved as-is (original pre-restart ISO).
          - `restored=True` is set so `get_status_attrs()` surfaces the
            provenance.

        Supersession safety: restored `verified_at` is display-only.
        `_check`'s supersession guard compares the COMMANDED ledger
        (`_last_*_at` on battery), NOT `verified_at`. Restored commanded
        ledger keeps its OLD timestamp, so a fresh post-boot dispatch
        (newer commanded_at) cannot be false-superseded by the restored
        ledger.
        """
        if not isinstance(payload, dict):
            return
        try:
            self._restore_episode_pages(payload.get("_episode_pages"))
        except Exception:  # noqa: BLE001
            _LOGGER.debug("episode page state restore failed", exc_info=True)
        for surface in WRITE_VERIFY_NM_SURFACES:
            data = payload.get(surface)
            if not isinstance(data, dict):
                continue
            rec = self._records.get(surface)
            if rec is None:
                continue
            if rec.status != STATUS_NO_DATA:
                continue
            rec.commanded = data.get("commanded")
            rec.oracle_seen = data.get("oracle_seen")
            rec.verified_at = data.get("verified_at")
            # Rider fix-up C-LOW-1: normalize `status` — a corrupt KV
            # payload where `status` is not a str (list/dict/int) must
            # not poison the record. Coerce non-str to NO_DATA.
            raw_status = data.get("status")
            rec.status = raw_status if isinstance(raw_status, str) and raw_status else STATUS_NO_DATA
            rec.restored = True
        _LOGGER.info(
            "Rider: restored WriteVerifier records from KV: %s",
            {s: self._records[s].status for s in WRITE_VERIFY_NM_SURFACES},
        )

    def cancel_all(self) -> None:
        """Cancel every pending delayed check. Called from
        EnergyCoordinator teardown / async_shutdown path so
        async_call_later handles do not leak past coordinator lifetime.
        """
        self._episode_pages_torn_down = True
        self._teardown_gen = int(self.__dict__.get("_teardown_gen", 0)) + 1
        for task in list(self.__dict__.get("_episode_page_tasks") or ()):
            try:
                if not task.done():
                    task.cancel()
            except Exception:  # noqa: BLE001
                pass
        for surface, handle in list(self._pending_by_surface.items()):
            try:
                if handle is not None:
                    handle()
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "WriteVerifier: cancel %s failed (swallowed)",
                    surface, exc_info=True,
                )
        self._pending_by_surface.clear()
        self._pending_commanded_by_surface.clear()

    # ==================================================================
    # v5.19.0 — Behavioral write-verify (D1 conduct + D2 pending)
    # ==================================================================
    #
    # Invariant I-BWV (Behavioral Write-Verify), from planning doc:
    #   1. Conduct: for surface `reserve_soc`, if commanded floor F is
    #      standing and for N consecutive ticks SOC < F−deadband AND
    #      battery is discharging faster than ε AND no legal exception
    #      holds, then EXACTLY ONE hardware_noncompliance anomaly per
    #      standing episode, ≤1 NM/(surface,alert_type)/day.
    #   2. Pending: if commanded=V and (observed=oracle) diverges for
    #      age > attempt-N threshold, fire ≤3 escalating retries
    #      (each RE-DERIVING live desire at fire-time — I-D3 preserved),
    #      then HARD STAND-DOWN on attempt 3.
    #   3. Never fight the operator: no retry when `_desired_stamped_at`
    #      is stale, when record is STATUS_STALE, or when live desire
    #      moved from the diverged commanded value.
    #
    # Legal below-floor exceptions (D1 only; RATIFIED NARROW per operator
    # decision #2 2026-07-17). Ordered by cheapness:
    #   a. within initial verify window (rounded to _verify_window_s)
    #   b. STATUS_STALE record (desire moved; not authoritative)
    #   c. `_desired_stamped_at` stale (blind-hold branch — I-D3)
    #   d. explicitly-commanded drain: current strategy desire for the
    #      reserve surface is LOWER than the historical commanded floor
    #      we are auditing (i.e. URA has since lowered the floor; the
    #      hardware is legitimately catching up to the new lower value).
    #   e. inclement partial_hold_reserve_floor active: legit lower floor
    #      applied by inclement machinery (v5.5.3 lesson).
    #
    # Per B0-D1: legitimate drains never present as below-floor episodes
    # by construction (URA lowers the floor before draining), so this
    # exception list carries almost no live load — narrow (d)+(e) is
    # sufficient and does not swallow real defects.
    # ------------------------------------------------------------------

    def _local_reserve_witness_state(
        self, battery: Any
    ) -> tuple[Optional[float], Optional[str]]:
        """Read the local hardware-enforced reserve witness state + unit.

        Per B0-D2, `sensor.envoy_*_reserve_battery_level` is the honest
        hardware witness (its `unavailable` flaps mandate the abstain
        path). Since EC-SELFHEAL-UNEXPLAINED-RESENDS-1 `_local_entity_for`
        actually resolves it (registry, Envoy-anchored); the configured
        reserve number is only the unresolvable-sensor fallback.
        Unavailable/unknown → (None, None) = abstain, never fallback.
        Returns (float|None, unit_str|None).
        """
        eid = self._local_entity_for(WRITE_VERIFY_SURFACE_RESERVE)
        if not eid:
            return None, None
        try:
            st = self.hass.states.get(eid)
            if st is None or st.state in ("unavailable", "unknown", None):
                return None, None
            unit = st.attributes.get("unit_of_measurement")
            return float(st.state), unit
        except (TypeError, ValueError, AttributeError):
            return None, None

    def _read_soc_via_resolver(self, battery: Any) -> Optional[float]:
        """Route SOC read through the 3-tier resolver (energy_battery
        battery_soc property). Abstain on None.
        """
        try:
            return battery.battery_soc  # type: ignore[no-any-return]
        except Exception:  # noqa: BLE001
            return None

    def _read_battery_power_w(self, battery: Any) -> Optional[float]:
        """Read signed battery power in W.

        CONVENTION (see energy_battery.py:868-908): POSITIVE = charging,
        NEGATIVE = discharging. The B0 probe report (planning doc) refers
        to the raw sensor which uses positive=discharging; the property
        `battery_power_w` NEGATES that. Consumers of this method
        (discharge tests) must treat `< -ε` as "discharging faster than ε".
        """
        try:
            return battery.battery_power_w  # type: ignore[no-any-return]
        except Exception:  # noqa: BLE001
            return None

    def _reserve_desire(self, battery: Any) -> Optional[int]:
        d = self._current_desire(battery, WRITE_VERIFY_SURFACE_RESERVE)
        try:
            return int(d) if d is not None else None
        except (TypeError, ValueError):
            return None

    # ------------------------------------------------------------------
    # ROOT 1 — Effective post-overlay desired reserve.
    #
    # `_last_reserve_level_desired` on BatteryStrategy is the PRE-overlay
    # value (strategy tick output). The EVSE-hold overlay at
    # `energy.py:_apply_evse_battery_hold` raises the *commanded* value
    # via `max(existing, evse_hold_soc)` and stamps the ledger; the tap
    # at `energy.py:5240-5244` re-stamps `_last_reserve_level` with the
    # actually-dispatched value. Neither writes back to
    # `_last_reserve_level_desired`. Consequences the fix addresses:
    #   * Conduct exception (d) exempts every tick during a standing
    #     EVSE hold if it uses PRE-overlay desire (battery could drain
    #     into car unalarmed).
    #   * Watchdog cancel-on-move check would clobber an active hold if
    #     it compared commanded ledger against PRE-overlay desire.
    #   * `force_redispatch` would push PRE-overlay value 15 while the
    #     hardware needs the hold-raised 61 — reserving into the car.
    #
    # `_effective_reserve_desired` = max(PRE-overlay strategy desire,
    #   active EVSE hold value if `_evse_battery_hold_active`,
    #   inclement partial_hold reserve_floor if that decision is
    #   partial_hold). It IS the value the system actually wants on
    #   hardware right now.
    # ------------------------------------------------------------------
    def _energy_coord(self) -> Any:
        """Return the energy coordinator (owner of EVSE-hold overlay
        state). None if not wired (test fixtures)."""
        return self._coord

    def _evse_hold_state(self) -> tuple[bool, Optional[int]]:
        """(active, hold_soc) reading the ENERGY COORDINATOR overlay
        state — the real writer of the max()-raise. Falls back to
        (False, None) if the coord doesn't expose the fields (test)."""
        coord = self._energy_coord()
        try:
            active = bool(getattr(coord, "_evse_battery_hold_active", False))
            hold_soc = getattr(coord, "_evse_hold_soc", None)
            if hold_soc is not None:
                try:
                    hold_soc = int(hold_soc)
                except (TypeError, ValueError):
                    hold_soc = None
            return active, hold_soc
        except Exception:  # noqa: BLE001
            return False, None

    def _inclement_partial_hold_floor(self, battery: Any) -> Optional[int]:
        """If the LIVE inclement decision is a partial_hold, return its
        `reserve_floor` (the floor URA is legitimately enforcing lower
        than a static commanded value). Else None.

        Reads the REAL state `battery._last_inclement_decision` (an
        `InclementDecision` from inclement.py:493, `hold_depth` in
        {'allow_discharge','partial_hold','full_hold'}). Does NOT invent
        an attribute — `_inclement_partial_hold_active` did not exist on
        BatteryStrategy and was replaced with this read.
        """
        try:
            dec = getattr(battery, "_last_inclement_decision", None)
            if dec is None:
                return None
            if getattr(dec, "hold_depth", None) != "partial_hold":
                return None
            floor = getattr(dec, "reserve_floor", None)
            if floor is None:
                return None
            return int(floor)
        except Exception:  # noqa: BLE001
            return None

    def _dp_transition_floor(self) -> Optional[int]:
        """DP-owned drain-target % (`_dp_decision_soc`) when the DP state
        machine is in TRANSITIONED. Composed into effective desired reserve
        so watchdog + sweep treat the DP-elevated floor as desired, not as
        a wedge. Resolves the energy coordinator the same way
        `_evse_hold_state` does. Returns None outside TRANSITIONED or when
        DP is not wired.

        Bound to production state:
          * carrier: `EnergyCoordinator._dp_carrier` (energy.py:362)
          * floor:   `EnergyCoordinator._dp_decision_soc` (energy.py:370)
        Kept in lock-step with the composition legs in
        `_apply_evse_battery_hold` (energy.py:3224, 3320) — the same
        floor a hold-active tick would compose into the emitted value.
        """
        coord = self._energy_coord()
        if coord is None:
            return None
        try:
            carrier = getattr(coord, "_dp_carrier", None)
            if carrier is None:
                return None
            # State-scoped read: only fold DP floor while TRANSITIONED.
            # Reversion clears both carrier.state and `_dp_decision_soc`
            # (energy.py:3515), so outside TRANSITIONED the floor is None
            # anyway — but the state gate is the semantic contract.
            from .energy_drain_precedence import DPState  # noqa: PLC0415
            if getattr(carrier, "state", None) != DPState.TRANSITIONED:
                return None
            dp_soc = getattr(coord, "_dp_decision_soc", None)
            if dp_soc is None:
                return None
            return int(dp_soc)
        except Exception:  # noqa: BLE001
            return None

    def _reset_enforced_divergence(self) -> None:
        self._enforced_divergence_since = None
        self._enforced_divergence_s = 0.0
        self._enforced_divergence_fired = False

    async def _enforced_divergence_tick(self, battery: Any) -> None:
        """D4: track how long the TRUSTED local reserve has been >= the
        dispatch deadband away from the post-overlay effective desire.
        Past `RESERVE_ENFORCED_DIVERGENCE_TRIPWIRE_S`: one
        `reserve_enforced_divergence` anomaly per episode + one HIGH NM
        per day. Excluded ticks reset the dwell: trip-wire off,
        observation mode, effective desire None, stand-down pinned on it,
        untrusted witness (incl. the low-SOC guard), within deadband.
        RAM-only (restart resets, accepted R2-L1)."""
        from . import energy_const as _ec  # noqa: PLC0415
        tw = float(_ec.RESERVE_ENFORCED_DIVERGENCE_TRIPWIRE_S)
        if tw <= 0 or getattr(self._coord, "_observation_mode", False):
            self._reset_enforced_divergence()
            return
        eff = self._effective_reserve_desired(battery)
        if eff is None or self.is_standdown_active_for_value(
            WRITE_VERIFY_SURFACE_RESERVE, eff,
        ):
            self._reset_enforced_divergence()
            return
        soc = self._read_soc_via_resolver(battery)
        local, src = self.trusted_local_reserve(battery, eff, soc)
        if local is None or abs(local - eff) < float(
            _ec.RESERVE_DISPATCH_DEADBAND_PCT
        ):
            self._reset_enforced_divergence()
            return
        now = dt_util.utcnow()
        if self._enforced_divergence_since is None:
            self._enforced_divergence_since = now
        dwell = (now - self._enforced_divergence_since).total_seconds()
        self._enforced_divergence_s = dwell
        if dwell <= tw or self._enforced_divergence_fired:
            return
        self._enforced_divergence_fired = True
        cloud = None
        try:
            cloud = battery._get_state_float(  # noqa: SLF001
                battery._get_entity(  # noqa: SLF001
                    "reserve_soc_number", _ec.DEFAULT_RESERVE_SOC_ENTITY,
                    role="write",
                )
            )
        except Exception:  # noqa: BLE001
            cloud = None
        _la = getattr(battery, "_reserve_last_attempt_at", None)
        payload = {
            "local": local,
            "source": src,
            "cloud": cloud,
            "effective_desire": eff,
            "desire": getattr(battery, "_last_reserve_level_desired", None),
            "ledger": getattr(battery, "_last_reserve_level", None),
            "last_ok": getattr(battery, "_reserve_last_ok_value", None),
            "last_attempt": getattr(battery, "_reserve_last_attempt_value", None),
            "last_attempt_at": _la.isoformat() if _la is not None else None,
            "reserve_reference_source": getattr(
                battery, "_reserve_reference_source", None,
            ),
            "dwell_s": round(dwell),
            "severity_class": "HIGH",
        }
        await self._emit_anomaly(
            WRITE_VERIFY_SURFACE_RESERVE, "reserve_enforced_divergence", payload,
        )
        await self._maybe_fire_nm(
            WRITE_VERIFY_SURFACE_RESERVE,
            title="Battery reserve not following URA",
            message=(
                f"The gateway has enforced a reserve of {local:.0f}% for "
                f"{dwell / 60:.0f} min while URA wants {eff}% "
                f"(cloud reads {cloud!r}). URA's writes are not landing."
            ),
            alert_type="reserve_enforced_divergence",
            severity="high",
        )

    def _effective_reserve_desired(self, battery: Any) -> Optional[int]:
        """Post-overlay effective reserve — value the system wants on
        hardware right now. Returns None if strategy desire is unstamped.

        Composition (max() over all floors, matching the emit-side
        composition in `_apply_evse_battery_hold`):
          * pre-overlay strategy desire (`_last_reserve_level_desired`)
          * EVSE hold overlay (`_evse_hold_soc` when
            `_evse_battery_hold_active`)
          * inclement partial_hold reserve_floor
          * DP-owned drain floor (`_dp_decision_soc` when the DP carrier
            is TRANSITIONED)
        """
        raw = getattr(battery, "_last_reserve_level_desired", None)
        if raw is None:
            return None
        try:
            eff = int(raw)
        except (TypeError, ValueError):
            return None
        hold_active, hold_soc = self._evse_hold_state()
        if hold_active and hold_soc is not None:
            eff = max(eff, hold_soc)
        inc_floor = self._inclement_partial_hold_floor(battery)
        if inc_floor is not None:
            eff = max(eff, inc_floor)
        dp_floor = self._dp_transition_floor()
        if dp_floor is not None:
            eff = max(eff, dp_floor)
        return int(max(0, min(100, eff)))

    def _resolve_hold_owner(self, battery: Any) -> str:
        """Report which subsystem OWNS the current reserve floor.
        Derived from real state; no invented attribute reads.
        Priority: dp transition > evse hold > inclement partial/full >
        arbitrage phase > strategy default. DP outranks the EVSE hold
        overlay because a TRANSITIONED DP window owns the pause and
        raises the composed floor via `_dp_decision_soc` (energy.py:3224,
        3320); the hold overlay is the strategy-side wrapper that
        composes DP into its max().
        """
        dp_floor = self._dp_transition_floor()
        if dp_floor is not None:
            return "dp_transition"
        active, _hold_soc = self._evse_hold_state()
        if active:
            return "evse_battery_hold"
        try:
            dec = getattr(battery, "_last_inclement_decision", None)
            depth = getattr(dec, "hold_depth", None) if dec is not None else None
            if depth in ("partial_hold", "full_hold"):
                return "inclement"
        except Exception:  # noqa: BLE001
            pass
        try:
            phase = getattr(battery, "_arbitrage_phase", None)
            if phase and phase != "n/a":
                return f"arbitrage_{phase}"
        except Exception:  # noqa: BLE001
            pass
        return "strategy"

    # ------------------------------------------------------------------
    # ROOT 2 — Stand-down public accessors (consumed by BatteryStrategy
    # normal dispatch leg + self-heal alarm).
    # ------------------------------------------------------------------
    def is_standdown_active_for_value(
        self, surface: str, value: Any,
    ) -> bool:
        """True iff a HARD STAND-DOWN is active for `surface` at the
        non-compliant `value`. The normal `_result` dispatch leg reads
        this to SKIP same-value re-dispatch of the stuck surface — any
        change in effective desire cancels stand-down (value no longer
        matches) and the append proceeds normally, matching the ratified
        resume conditions (see D2 retry policy).
        """
        sd = self._pending_standdown_at.get(surface)
        if sd is None:
            return False
        sv = self._pending_standdown_value.get(surface)
        if sv is None:
            return False
        try:
            # Fix-up HIGH-2: a stand-down pinned on the nudged value
            # (`_nudge_value(target)`) covers the target too.
            # Round-2: the pin holds the DE-NUDGED desire (watchdog pins
            # `effective`) and every caller passes a de-nudged desire
            # (`_reserve_action` target, overlay effective) → exact match.
            # v - 1 and v + 1 both resume (stage-A contract C-3).
            return int(sv) == int(value)
        except (TypeError, ValueError):
            return sv == value

    def is_pending_episode_active(self, surface: str) -> bool:
        """True while a pending episode is armed (attempts fired > 0 or
        a stand-down is pinned). Consumed by the schedule() self-heal
        starvation alarm to suppress the overlapping emit for this
        surface — the more-specific `pending_write_stuck` /
        `pending_write_standdown` alarms own the surface once armed.
        """
        if self._pending_attempts_fired.get(surface, 0) > 0:
            return True
        if self._pending_standdown_at.get(surface) is not None:
            return True
        return False

    # ------------------------------------------------------------------
    # ROOT D-MED-3 — Grid outage witness.
    #
    # Enphase's `switch.enpower_*_grid_enabled` reflects grid presence
    # (state == "off" during a genuine outage). Configured via
    # `DEFAULT_GRID_ENABLED_ENTITY` (energy_const.py:223), resolvable
    # via BatteryStrategy `_get_entity("grid_enabled", default)` when the
    # operator has wired it. Behavior:
    #   * If witness reads "off" → grid outage active; conduct exempted
    #     (backup discharge below floor is legit).
    #   * If witness reads "on"  → grid up; no exception.
    #   * If witness unresolvable / unavailable / unknown → ABSTAIN by
    #     returning None; caller does NOT invent a witness.
    # ------------------------------------------------------------------
    def _grid_outage_active(self, battery: Any) -> Optional[bool]:
        """Return True (outage), False (grid up), or None.

        None has TWO distinct meanings:
          * Witness NOT configured / not resolvable — caller falls
            through (no exception, no abstain — same as pre-D2-MED-2).
          * Witness CONFIGURED but currently unavailable/unknown —
            caller ABSTAINS the conduct check for the tick (D2-MED-2).

        We distinguish via `_grid_witness_state` (see caller).
        """
        try:
            from .energy_const import DEFAULT_GRID_ENABLED_ENTITY
            eid = None
            try:
                eid = battery._get_entity(  # noqa: SLF001
                    "grid_enabled", DEFAULT_GRID_ENABLED_ENTITY, role="read",
                )
            except TypeError:
                eid = battery._get_entity(  # noqa: SLF001
                    "grid_enabled", DEFAULT_GRID_ENABLED_ENTITY,
                )
            except Exception:  # noqa: BLE001
                eid = None
            if not eid:
                return None
            st = self.hass.states.get(eid)
            if st is None or st.state in ("unavailable", "unknown", None):
                return None
            return str(st.state).lower() == "off"
        except Exception:  # noqa: BLE001
            return None

    def _grid_witness_configured_but_stale(self, battery: Any) -> bool:
        """True iff the grid-enabled entity is configured (via
        `_get_entity`) but its live state is unresolvable / unavailable
        / unknown. Used to distinguish "operator hasn't wired one" (no
        abstain) from "witness flapping" (abstain).
        """
        try:
            from .energy_const import DEFAULT_GRID_ENABLED_ENTITY
            try:
                eid = battery._get_entity(  # noqa: SLF001
                    "grid_enabled", DEFAULT_GRID_ENABLED_ENTITY, role="read",
                )
            except TypeError:
                eid = battery._get_entity(  # noqa: SLF001
                    "grid_enabled", DEFAULT_GRID_ENABLED_ENTITY,
                )
            except Exception:  # noqa: BLE001
                return False
            if not eid:
                return False
            st = self.hass.states.get(eid)
            # "State missing entirely" (st is None) is treated as
            # NOT configured — could be a stale entity id / operator
            # default that was never provisioned. Only actual flapping
            # (state exists and reads unavailable/unknown) triggers
            # abstain per D2-MED-2 (that's the B0-measured failure mode).
            if st is not None and st.state in ("unavailable", "unknown"):
                return True
            return False
        except Exception:  # noqa: BLE001
            return False

    def _desire_stamp_fresh(self, battery: Any) -> bool:
        """True if `_desired_stamped_at` is fresh (< 2× decision
        interval = 600s — same threshold as v5.17.5 D3 gate).
        """
        _dsa = getattr(battery, "_desired_stamped_at", None)
        if _dsa is None:
            return False
        try:
            return (dt_util.utcnow() - _dsa).total_seconds() <= 600
        except Exception:  # noqa: BLE001
            return False

    def _legal_conduct_exception(
        self,
        battery: Any,
        commanded_floor: int,
        commanded_at: datetime,
        now: datetime,
    ) -> Optional[str]:
        """Return a short reason string if a legal exception holds,
        else None. Narrow per operator decision #2.
        """
        # (a) within initial verify window
        if (now - commanded_at).total_seconds() < self._verify_window_s:
            return "within_verify_window"
        # (b) STATUS_STALE record — desire has retired.
        rec = self._records.get(WRITE_VERIFY_SURFACE_RESERVE)
        if rec is not None and rec.status == STATUS_STALE:
            return "record_stale"
        # (c) blind-hold — desire not fresh; no authoritative floor.
        if not self._desire_stamp_fresh(battery):
            return "desire_stale"
        # (d) explicitly-commanded lower drain: EFFECTIVE post-overlay
        # desire (Root 1 fix) is below the historical commanded floor.
        # Hardware is catching up to a legit lower target. Using the
        # PRE-overlay desire here would exempt every tick during an EVSE
        # hold — the hold RAISES commanded above pre-overlay desire, so
        # pre-overlay < commanded_floor is trivially true and the battery
        # could drain into the car unalarmed.
        effective = self._effective_reserve_desired(battery)
        if (
            effective is not None
            and effective < int(commanded_floor)
            # Fix-up HIGH-2: a nudged command (target + 1) is not a drain.
            and not _matches_desire(int(commanded_floor), effective)
        ):
            return "explicit_drain_desire_lower"
        # (e) inclement partial_hold is a legit lower floor — but only
        # WHILE SOC is at or above (inclement_reserve_floor - deadband).
        # Below that, hardware is violating even the inclement floor and
        # the alarm SHOULD fire (D2-MED-1, review D re-pass). Reads the
        # REAL InclementDecision.hold_depth == "partial_hold" from
        # `battery._last_inclement_decision` (inclement.py:493) —
        # NOT the invented `_inclement_partial_hold_active` attribute.
        inc_floor = self._inclement_partial_hold_floor(battery)
        if inc_floor is not None:
            soc_now = self._read_soc_via_resolver(battery)
            if soc_now is None or soc_now >= (
                int(inc_floor) - CONF_CONDUCT_SOC_DEADBAND_PCT
            ):
                return "inclement_partial_hold"
            # SOC below the inclement floor - deadband → do NOT exempt.
            # Fall through so the trigger check can fire.
        # (f) grid outage — Enpower `_grid_enabled` == "off". Backup
        # discharge below the commanded reserve is expected during an
        # outage. Witness semantics (D2-MED-2, review D re-pass):
        #   * True → grid down → exempt.
        #   * False → grid up → no exception (fall through).
        #   * None + entity CONFIGURED but state unavailable/unknown →
        #     ABSTAIN (caller returns without counting).
        #   * None + entity NOT configured → operator hasn't wired one;
        #     do not abstain (fall through) — preserves prior behavior
        #     for deployments without an Enpower witness.
        outage = self._grid_outage_active(battery)
        if outage is True:
            return "grid_outage"
        if outage is None and self._grid_witness_configured_but_stale(
            battery,
        ):
            return "grid_witness_unavailable"
        return None

    async def _conduct_check_reserve(self, battery: Any) -> None:
        """D1 — reserve-surface conduct check (detect-only, W-6 preserved).

        Sequence:
          1. Read commanded ledger; return if no floor.
          2. Read SOC via 3-tier resolver + battery_power_w. Abstain on
             None (increment nothing, do not fire).
          3. Legal-exception check (narrow list). If any holds → RESET
             the consecutive-tick counter to 0 and clear episode.
          4. Trigger test: `soc < commanded - deadband` AND
             `battery_power_w < -epsilon` (discharging faster than ε).
          5. On trigger: increment counter; at N emit ONCE per episode.
        """
        if not CONF_CONDUCT_ENABLED:
            return
        surface = WRITE_VERIFY_SURFACE_RESERVE
        commanded, commanded_at = self._commanded_ledger(battery, surface)
        if commanded is None or commanded_at is None:
            self._conduct_last_abstain_reason[surface] = "no_commanded"
            return
        try:
            commanded_floor = int(commanded)
        except (TypeError, ValueError):
            self._conduct_last_abstain_reason[surface] = "no_commanded"
            return
        now = dt_util.utcnow()
        soc = self._read_soc_via_resolver(battery)
        power_w = self._read_battery_power_w(battery)
        self._conduct_last_soc[surface] = soc
        self._conduct_last_discharge_w[surface] = power_w
        self._conduct_last_commanded[surface] = commanded_floor
        if soc is None:
            self._conduct_last_abstain_reason[surface] = "soc_blind"
            return
        if power_w is None:
            self._conduct_last_abstain_reason[surface] = "power_none"
            return
        exception_reason = self._legal_conduct_exception(
            battery, commanded_floor, commanded_at, now,
        )
        if exception_reason == "grid_witness_unavailable":
            # D2-MED-2 (review D re-pass): grid witness flapping is
            # measured behavior on this Envoy (B0). Rather than falling
            # through to the alarm-permissive path (previous behavior)
            # OR treating this as a legal exception that RESETS the
            # counter (would mask a real drift), ABSTAIN — do not count,
            # do not fire, do not reset. Counter state persists across
            # the abstain so a genuine episode is not erased by a flap.
            self._conduct_last_abstain_reason[surface] = (
                "grid_witness_unavailable"
            )
            return
        if exception_reason is not None:
            # Legal state — episode closes (if any) and counter resets.
            if self._conduct_consec.get(surface, 0) > 0:
                _LOGGER.debug(
                    "WriteVerifier: %s conduct RESET (exception=%s)",
                    surface, exception_reason,
                )
            self._conduct_consec[surface] = 0
            self._conduct_episode_started_at[surface] = None
            self._conduct_alarm_latched_at[surface] = None
            self._conduct_last_abstain_reason[surface] = exception_reason
            return
        below_floor = (
            soc < (commanded_floor - CONF_CONDUCT_SOC_DEADBAND_PCT)
        )
        # POWER SIGN: battery_power_w is POSITIVE=charging.
        # "Discharging faster than epsilon" → power_w < -epsilon.
        discharging = power_w < -float(CONF_CONDUCT_DISCHARGE_EPSILON_W)
        if not (below_floor and discharging):
            if self._conduct_consec.get(surface, 0) > 0:
                _LOGGER.debug(
                    "WriteVerifier: %s conduct counter reset "
                    "(soc=%.1f floor=%d power_w=%.0f)",
                    surface, soc, commanded_floor, power_w,
                )
            self._conduct_consec[surface] = 0
            self._conduct_episode_started_at[surface] = None
            self._conduct_alarm_latched_at[surface] = None
            self._conduct_last_abstain_reason[surface] = None
            return
        # Trigger tick.
        prev = self._conduct_consec.get(surface, 0)
        n = prev + 1
        self._conduct_consec[surface] = n
        if prev == 0:
            self._conduct_episode_started_at[surface] = now
        self._conduct_last_abstain_reason[surface] = None
        _LOGGER.debug(
            "WriteVerifier: %s conduct tick %d/%d "
            "(soc=%.1f floor=%d power_w=%.0f)",
            surface, n, CONF_CONDUCT_N_TICKS, soc, commanded_floor, power_w,
        )
        if n < CONF_CONDUCT_N_TICKS:
            return
        # Per-episode alarm latch — one anomaly + one NM per standing
        # episode. Latch clears when the episode ends (counter reset).
        if self._conduct_alarm_latched_at.get(surface) is not None:
            return
        self._conduct_alarm_latched_at[surface] = now
        _LOGGER.warning(
            "WriteVerifier: %s HARDWARE NONCOMPLIANCE — "
            "commanded_floor=%d, soc=%.1f, discharging=%.0f W for %d ticks",
            surface, commanded_floor, soc, power_w, n,
        )
        await self._emit_anomaly(
            surface,
            "hardware_noncompliance",
            {
                "commanded_floor": commanded_floor,
                "soc_observed": soc,
                "discharge_w_observed": power_w,
                "consecutive_ticks": n,
                "severity_class": "ALERT",
            },
        )
        await self._maybe_fire_nm(
            surface,
            title=f"Battery below floor while discharging: {surface}",
            message=(
                f"URA commanded reserve floor {commanded_floor}% but SOC "
                f"is {soc:.1f}% and battery is discharging at "
                f"{-power_w:.0f} W for {n} consecutive ticks with no "
                "legal exception. Hardware may not be enforcing the "
                "commanded floor."
            ),
            alert_type="hardware_noncompliance",
        )

    # ------------------------------------------------------------------
    # D2 pending-write watchdog + bounded-escalation retry ladder
    # ------------------------------------------------------------------
    def _pending_attempt_threshold_s(self, attempts_fired: int) -> int:
        """Divergence-age threshold for the NEXT attempt.

        attempts_fired = 0 → 900s (attempt #1 fires at 15m)
        attempts_fired = 1 → 1800s (attempt #2 fires at 30m)
        attempts_fired = 2 → 3600s (attempt #3 fires at 60m)
        """
        if attempts_fired == 0:
            return int(CONF_PENDING_ATTEMPT_1_AGE_S)
        if attempts_fired == 1:
            return int(CONF_PENDING_ATTEMPT_2_AGE_S)
        return int(CONF_PENDING_ATTEMPT_3_AGE_S)

    def _reset_pending_episode(self, surface: str) -> None:
        self._pending_episode_at[surface] = None
        self._pending_attempts_fired[surface] = 0
        self._pending_last_attempt_at[surface] = None
        self._pending_standdown_at[surface] = None
        self._pending_standdown_value.pop(surface, None)
        self._pending_cooloff_probe_fired[surface] = False
        self._pending_last_divergence_age_s[surface] = None

    async def _pending_watchdog_reserve(self, battery: Any) -> None:
        """D2 — pending-write watchdog on the reserve surface.

        Inference-only per operator ratification #3 (2026-07-17): the
        Enphase integration does NOT expose pending fields as HA state
        (B0-D2b confirmed). Divergence-age between URA's commanded
        ledger and the local hardware-enforced sensor drives detection.
        """
        if not CONF_PENDING_WATCHDOG_ENABLED:
            return
        surface = WRITE_VERIFY_SURFACE_RESERVE
        commanded, commanded_at = self._commanded_ledger(battery, surface)
        if commanded is None or commanded_at is None:
            return
        # STATUS_STALE — desire has retired, do not treat as stuck.
        rec = self._records.get(surface)
        if rec is not None and rec.status == STATUS_STALE:
            self._reset_pending_episode(surface)
            return
        # Read hardware witness. Abstain (do NOT increment attempts) on
        # unavailable per operator directive — sensor flaps are common.
        hw_value, hw_unit = self._local_reserve_witness_state(battery)
        if hw_value is None:
            _LOGGER.debug(
                "WriteVerifier: %s pending watchdog abstain "
                "(hardware witness unavailable)",
                surface,
            )
            return
        # Convergence check via the same _compare (percent-normalized).
        status, matched = self._compare(surface, commanded, hw_value, hw_unit)
        if matched and status == STATUS_OK:
            # Converged — close episode + clear stand-down.
            if (
                self._pending_episode_at.get(surface) is not None
                or self._pending_standdown_at.get(surface) is not None
            ):
                _LOGGER.info(
                    "WriteVerifier: %s pending watchdog — CONVERGED "
                    "(hw=%.1f == cmd=%s); resetting episode",
                    surface, hw_value, commanded,
                )
            self._reset_pending_episode(surface)
            self._pending_last_oracle[surface] = hw_value
            return
        # Diverged. Episode anchored to commanded_at — a fresh
        # commanded_at value opens a new episode (attempts reset).
        prev_episode_at = self._pending_episode_at.get(surface)
        if prev_episode_at is None or prev_episode_at != commanded_at:
            self._reset_pending_episode(surface)
            self._pending_episode_at[surface] = commanded_at
        now = dt_util.utcnow()
        divergence_age_s = (now - commanded_at).total_seconds()
        self._pending_last_divergence_age_s[surface] = divergence_age_s
        self._pending_last_oracle[surface] = hw_value
        # If we already HARD STOOD DOWN on this episode, allow ONE
        # cool-off probe attempt (fresh command); after that, silent.
        standdown_at = self._pending_standdown_at.get(surface)
        if standdown_at is not None:
            cooloff_probe_fired = self._pending_cooloff_probe_fired.get(
                surface, False,
            )
            if cooloff_probe_fired:
                return
            age = (now - standdown_at).total_seconds()
            if age < float(CONF_PENDING_STANDDOWN_COOLOFF_S):
                return
            # Fire ONE cool-off probe attempt — re-derives desire.
            await self._pending_fire_retry(
                battery, surface, attempt_index_note="cooloff_probe",
            )
            self._pending_cooloff_probe_fired[surface] = True
            return
        attempts_fired = self._pending_attempts_fired.get(surface, 0)
        # Check whether the age threshold for the next attempt is met.
        threshold = self._pending_attempt_threshold_s(attempts_fired)
        if divergence_age_s < threshold:
            return
        # Fix-up A-LOW-1 / C-M6b — LADDER SPACING gate. Without this, a
        # divergence pre-aged past ATTEMPT_3_AGE (e.g. post-restart) would
        # fire attempts 1/2/3 on three consecutive decision ticks. Enforce
        # ≥ ATTEMPT_1_AGE_S between attempts so ladder spacing matches
        # measured Enphase apply-lag (B0-D2 p90 = 7.7 min < 15 min).
        last_att = self._pending_last_attempt_at.get(surface)
        if last_att is not None:
            since_last = (now - last_att).total_seconds()
            if since_last < float(CONF_PENDING_ATTEMPT_1_AGE_S):
                _LOGGER.debug(
                    "WriteVerifier: %s pending watchdog — spacing gate "
                    "(since_last=%.0fs < %ds); attempt deferred",
                    surface, since_last, int(CONF_PENDING_ATTEMPT_1_AGE_S),
                )
                return
        # ─── LOAD-BEARING SEAM: freshness + desire re-derivation ──────
        # Ratified freshness constraint (2026-07-17):
        #   "Re-commands only if consistent with the energy situation
        #    NOW — never issue stale commands."
        # Each ladder attempt re-derives desire from live strategy state
        # at fire time; it never replays detection-time ledger value.
        if not self._desire_stamp_fresh(battery):
            # Blind — I-D3 forbids retries.
            _LOGGER.info(
                "WriteVerifier: %s pending watchdog — desire stale "
                "(blind) — retry suppressed (I-D3)",
                surface,
            )
            return
        # Root 1 fix — cancel-on-move compares against the EFFECTIVE
        # post-overlay desire, not the pre-overlay strategy desire. A
        # cool-off probe or ladder tick during an active EVSE hold must
        # continue to command the hold-raised value (e.g. 61), not the
        # pre-overlay strategy value (e.g. 15) — the latter would clobber
        # the hold and drain into the car.
        effective = self._effective_reserve_desired(battery)
        if effective is None:
            return
        try:
            _cmd_int = int(commanded)
        except (TypeError, ValueError):
            _cmd_int = None
        # EC reserve oracle phase 2 fix-up HIGH-2: a D2 nudge commands
        # `_nudge_value(effective)`; that is the SAME desire, not a move.
        if _cmd_int is None or not _matches_desire(_cmd_int, effective):
            _LOGGER.info(
                "WriteVerifier: %s pending watchdog — effective desire "
                "moved (commanded=%s, effective=%s); ladder CANCELLED",
                surface, commanded, effective,
            )
            self._reset_pending_episode(surface)
            return
        # Attempt number about to fire (1-indexed).
        attempt_no = attempts_fired + 1
        # Emit + optional NM per plan escalation:
        #   #1 → ALERT anomaly + NM once/day
        #   #2 → HIGH anomaly (still ALERT class in NM latch key)
        #   #3 → FINAL — pages operator; hard stand-down set below.
        severity_class = "ALERT"
        if attempt_no == 2:
            severity_class = "HIGH"
        elif attempt_no == 3:
            severity_class = "CRITICAL"
        await self._emit_anomaly(
            surface,
            "pending_write_stuck",
            {
                "commanded": commanded,
                "oracle_seen": hw_value,
                "divergence_age_s": divergence_age_s,
                "attempt": attempt_no,
                "severity_class": severity_class,
                "hw_witness": "envoy_reserve_battery_level",
                "hw_witness_entity": self._local_entity_for(surface),
            },
        )
        await self._maybe_fire_nm(
            surface,
            title=(
                f"Pending write stuck (attempt {attempt_no}"
                f"/{CONF_PENDING_MAX_ATTEMPTS}): {surface}"
            ),
            message=(
                f"URA commanded {surface}={commanded!r} but hardware "
                f"reports {hw_value!r} after {int(divergence_age_s)}s. "
                f"Re-dispatching (attempt {attempt_no})."
            ),
            alert_type=(
                "pending_write_stuck"
                if attempt_no < CONF_PENDING_MAX_ATTEMPTS
                else "pending_write_stuck_final"
            ),
            # Notification Hygiene FIX 3: attempts 1..(MAX-1) fire at
            # HIGH so they don't enter the CRITICAL repeat engine — the
            # per-day latch remains (once per alert_type per day). The
            # FINAL attempt escalates to CRITICAL so the operator gets
            # the safe-word/repeat treatment.
            severity=(
                "high"
                if attempt_no < CONF_PENDING_MAX_ATTEMPTS
                else "critical"
            ),
        )
        # Fire the retry — via BatteryStrategy.force_redispatch, which
        # re-derives desire at fire time (already re-derived above,
        # but force_redispatch re-checks for us — belt+suspenders).
        await self._pending_fire_retry(
            battery, surface, attempt_index_note=f"attempt_{attempt_no}",
        )
        self._pending_attempts_fired[surface] = attempt_no
        self._pending_last_attempt_at[surface] = now
        # HARD STAND-DOWN after final attempt.
        if attempt_no >= int(CONF_PENDING_MAX_ATTEMPTS):
            self._pending_standdown_at[surface] = now
            # Root 2 — capture the non-compliant value so the normal
            # dispatch leg can gate same-value re-dispatch.
            # Round-2 HIGH-2: pin the de-nudged desire (commanded is the
            # desire or its nudge — checked above), so the pin covers both.
            self._pending_standdown_value[surface] = effective
            _LOGGER.warning(
                "WriteVerifier: %s pending watchdog — HARD STAND-DOWN "
                "after %d attempts; surface marked non-compliant. "
                "URA will stop commanding this surface until convergence, "
                "fresh operator-driven desire change, or cool-off "
                "expiry (%.0fh).",
                surface, attempt_no,
                float(CONF_PENDING_STANDDOWN_COOLOFF_S) / 3600.0,
            )
            await self._maybe_fire_nm(
                surface,
                title=f"URA STAND-DOWN: {surface} non-compliant",
                message=(
                    f"After {attempt_no} identical retries spaced by "
                    "Enphase apply-lag, hardware still diverges. URA "
                    "has deliberately stopped commanding this surface. "
                    "Investigate manually."
                ),
                alert_type="pending_write_standdown",
            )

    async def _pending_fire_retry(
        self,
        battery: Any,
        surface: str,
        attempt_index_note: str,
    ) -> None:
        """Fire ONE re-dispatch via BatteryStrategy.force_redispatch.

        The strategy re-checks freshness + re-derives live desire at
        fire time (belt + suspenders vs the check we did above); if any
        precondition fails the call is a no-op with a DEBUG log.
        """
        # EC-OBSERVATION-MODE-RESERVE-BYPASS-1 (D2): defence-in-depth
        # chokepoint for the attempt ladder AND the cool-off probe.
        if getattr(self._coord, "_observation_mode", False):
            _LOGGER.debug(
                "WriteVerifier: %s retry (%s) suppressed by observation mode",
                surface, attempt_index_note,
            )
            return
        try:
            fn = getattr(battery, "force_redispatch", None)
            if fn is None:
                _LOGGER.debug(
                    "WriteVerifier: %s force_redispatch missing on "
                    "BatteryStrategy — retry skipped (%s)",
                    surface, attempt_index_note,
                )
                return
            _LOGGER.info(
                "WriteVerifier: %s pending watchdog — firing retry (%s)",
                surface, attempt_index_note,
            )
            await fn(surface)
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "WriteVerifier: force_redispatch raised (swallowed)",
                exc_info=True,
            )

    # ------------------------------------------------------------------
    # Public accessor consumed by BatteryStrategy.get_status()
    # ------------------------------------------------------------------
    def get_status_attrs(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        # EC-ENPHASE-CONNECTIVITY-RESILIENCE-1 D5 (display only). Fix-up
        # B6: only while episodes are enabled (kill = old attribute set).
        try:
            if self._episodes_enabled():
                out.update(self.episode_attrs())
        except Exception:  # noqa: BLE001
            _LOGGER.debug("episode attrs failed", exc_info=True)
        # EC reserve oracle phase 2 D4.
        out["reserve_enforced_divergence_s"] = round(
            float(self._enforced_divergence_s or 0.0)
        )
        # EC reserve false-revert fix-up D1 — witness memory (display only).
        _wm = self._reserve_witness_confirm
        out["reserve_witness_confirm"] = _wm.value if _wm else None
        out["reserve_witness_confirm_first_at"] = (
            _wm.first_at.isoformat() if _wm else None
        )
        out["reserve_witness_confirm_last_at"] = (
            _wm.last_at.isoformat() if _wm else None
        )
        out["reserve_witness_cloud_at_first"] = (
            _wm.cloud_at_first if _wm else None
        )
        # H1 (2026-07-13): expose write_route per surface so the operator
        # can SEE which leg (cloud|local) URA is writing to right now.
        # Surface names in `_write_failover_by_surface` (energy_battery
        # entity-config keys) differ from WRITE_VERIFY_SURFACE_* names —
        # map them explicitly.
        battery = getattr(self._coord, "_battery", None)
        failover = (
            getattr(battery, "_write_failover_by_surface", {}) or {}
        )
        surface_to_key = {
            WRITE_VERIFY_SURFACE_RESERVE: "reserve_soc_number",
            WRITE_VERIFY_SURFACE_CHARGE_FROM_GRID: "charge_from_grid",
            WRITE_VERIFY_SURFACE_STORAGE_MODE: "storage_mode",
        }
        for surface in WRITE_VERIFY_NM_SURFACES:
            rec = self._records[surface]
            route = (
                "cloud" if failover.get(surface_to_key.get(surface, ""))
                else "local"
            )
            out[f"last_verified_write_{surface}"] = {
                "commanded": rec.commanded,
                "oracle_seen": rec.oracle_seen,
                "verified_at": rec.verified_at,
                "status": rec.status,
                "write_route": route,
                # Rider (2026-07-13): honest post-restart flag; see
                # `_VerifyRecord.restored` docstring.
                "restored": rec.restored,
            }
        out["write_mismatch_counts_24h"] = {
            s: self._mismatch_counts.value(s)
            for s in WRITE_VERIFY_NM_SURFACES
        }
        # ─── v5.19.0 D3 observability attrs ───────────────────────────
        # D1 hardware_noncompliance state (reserve surface only today).
        surface = WRITE_VERIFY_SURFACE_RESERVE
        latched = self._conduct_alarm_latched_at.get(surface)
        started = self._conduct_episode_started_at.get(surface)
        commanded_floor = self._conduct_last_commanded.get(surface)
        out["hardware_noncompliance_state"] = {
            surface: {
                "active": latched is not None,
                "consecutive_ticks": self._conduct_consec.get(surface, 0),
                "soc_observed": self._conduct_last_soc.get(surface),
                "commanded_floor": commanded_floor,
                "discharge_w_observed": (
                    self._conduct_last_discharge_w.get(surface)
                ),
                "episode_started_at": (
                    started.isoformat() if started is not None else None
                ),
                "alarm_latched_at": (
                    latched.isoformat() if latched is not None else None
                ),
                "abstain_reason": (
                    self._conduct_last_abstain_reason.get(surface)
                ),
            },
        }
        # D2 pending_write_stuck state.
        ep_at = self._pending_episode_at.get(surface)
        sd_at = self._pending_standdown_at.get(surface)
        last_att = self._pending_last_attempt_at.get(surface)
        # Read the CURRENT desire so operators can see live desire vs
        # ledger-commanded at the moment attrs render.
        try:
            _live_desire = self._reserve_desire(
                getattr(self._coord, "_battery", None)
            )
        except Exception:  # noqa: BLE001
            _live_desire = None
        # A-NIT-1: explicit None passthrough — `_commanded_ledger`
        # tolerates a None battery (its getattr calls return None); the
        # prior `or self` fallback would mask real "battery not wired"
        # states by dispatching getattrs against WriteVerifier itself.
        _bat_for_ledger = getattr(self._coord, "_battery", None)
        commanded_ledger, commanded_at = self._commanded_ledger(
            _bat_for_ledger, surface,
        )
        out["pending_write_stuck_state"] = {
            surface: {
                "active": ep_at is not None,
                "commanded_at": (
                    commanded_at.isoformat()
                    if commanded_at is not None else None
                ),
                "commanded_value": commanded_ledger,
                "oracle_value": self._pending_last_oracle.get(surface),
                "divergence_age_s": (
                    self._pending_last_divergence_age_s.get(surface)
                ),
                "attempts_fired": self._pending_attempts_fired.get(surface, 0),
                "last_attempt_at": (
                    last_att.isoformat() if last_att is not None else None
                ),
                "standdown_at": (
                    sd_at.isoformat() if sd_at is not None else None
                ),
                "cooloff_probe_fired": (
                    self._pending_cooloff_probe_fired.get(surface, False)
                ),
                "live_desire": _live_desire,
                "desire_stamp_fresh": (
                    self._desire_stamp_fresh(_bat_for_ledger)
                    if _bat_for_ledger is not None else False
                ),
            },
        }
        # D3 three-way command_trail (from operator confusion 2026-07-16):
        # commanded (URA desire ledger) / hardware-enforced / cloud-oracle
        # each with age. Only reserve today.
        battery_obj = getattr(self._coord, "_battery", None)
        hw_val, _hw_unit = (
            self._local_reserve_witness_state(battery_obj)
            if battery_obj is not None else (None, None)
        )
        cloud_eid = self._oracle_entity_for(surface)
        cloud_val = self._read_oracle_raw(cloud_eid) if cloud_eid else None
        cloud_age_s: Optional[float] = None
        hw_age_s: Optional[float] = None
        try:
            if cloud_eid:
                st = self.hass.states.get(cloud_eid)
                if st is not None and getattr(st, "last_updated", None):
                    cloud_age_s = (
                        dt_util.utcnow() - st.last_updated
                    ).total_seconds()
        except Exception:  # noqa: BLE001
            pass
        try:
            hw_eid = self._local_entity_for(surface)
            if hw_eid:
                st = self.hass.states.get(hw_eid)
                if st is not None and getattr(st, "last_updated", None):
                    hw_age_s = (
                        dt_util.utcnow() - st.last_updated
                    ).total_seconds()
        except Exception:  # noqa: BLE001
            pass
        commanded_age_s: Optional[float] = None
        if commanded_at is not None:
            try:
                commanded_age_s = (
                    dt_util.utcnow() - commanded_at
                ).total_seconds()
            except Exception:  # noqa: BLE001
                commanded_age_s = None
        out["command_trail"] = {
            surface: {
                "commanded": {
                    "value": commanded_ledger,
                    "age_s": commanded_age_s,
                    # B-HIGH-1 / D-MED-1 fix — derive hold_owner from
                    # REAL state (evse-hold overlay flag, live inclement
                    # decision, arbitrage phase) rather than reading the
                    # invented `_reserve_hold_owner` attribute that never
                    # existed on BatteryStrategy.
                    "hold_owner": (
                        self._resolve_hold_owner(battery_obj)
                        if battery_obj is not None else None
                    ),
                    "live_desire": _live_desire,
                    # Root 1 — expose the EFFECTIVE post-overlay desire
                    # alongside pre-overlay live_desire so the operator
                    # can see which value hardware is actually being
                    # asked for during a hold.
                    "effective_desired": (
                        self._effective_reserve_desired(battery_obj)
                        if battery_obj is not None else None
                    ),
                },
                "hardware_enforced": {
                    "value": hw_val,
                    "age_s": hw_age_s,
                },
                "cloud_oracle": {
                    "value": cloud_val,
                    "age_s": cloud_age_s,
                },
            },
        }
        return out
