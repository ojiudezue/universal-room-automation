"""DECISION-TRAINING-MODE-1: the CM-owned decision calibrator (setup calibration).

Plan: ``docs/planning/PLANNING_decision_training_mode.md`` rev 4 (setup
calibration). v5.109.0 shipped the rev-2 statistical gate; rev 4 removes the
gate: a decision acts from the operator's explicit opt-in at a default
operating point (``point_t``), a one-shot guided fit moves it to the house's
own number, and a bounded re-fit (one grid step per move) keeps it there.

Invariants (plan §4): INV-S1 an operating point keeps acting until turn-off,
Store load failure, a record parse reset, or target <= 0; INV-S2 labels are
human; INV-S3 automatic moves are one step, floor/cap bounded, one raise per
new false group; INV-S4 never actuates; INV-S5 deploying changes no state and
sends no page; INV-S6 ``STORE_VERSION`` stays 1 (fields are additive).

The calibrator owns, per registered decision: episodes (C3), the URA-command
ledger and attribution (C4/C5), labels (C6), the likelihood-ratio table, the
threshold, graduation / decline / operator acceptance (C7), the training
clock, and persistence (one HA Store, ``f"{DOMAIN}.decision_calibration"``).
It never actuates anything (INV-T4): no ``hass.services`` call anywhere in
this module. NM pages go through an injected ``notify`` callable.

The consumer (garage: ``AutoOpenController`` in security_garage_auto.py)
owns the signals, ``score_fn``, ``gate_fn``, the action, the allowlist, the
target rate and the safety floors (C0).

Every caller passes ``now``; there is no wall-clock read in the math.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable

from homeassistant.core import callback

from ..const import (
    CLOCK_INTERVAL_MIN,
    DAY0_FIT_TIMEOUT_S,
    DAYS_PER_MONTH,
    DECLINE_REMINDER_DAYS,
    DOMAIN,
    DRIFT_FACTOR,
    DRIFT_WINDOW_DAYS,
    EPISODE_RING_MAX,
    GRAD_CONFIDENCE_ACCESS,
    GRAD_CONFIDENCE_COMFORT,
    GUIDED_MARGIN,
    PRIOR_EXPOSURE_MONTHS,
    RECORDER_ATTR_BUDGET_B,
    REFIT_CAP,
    REFIT_FLOOR_ACCESS,
    REFIT_FLOOR_COMFORT,
    REFIT_MIN_LABELS,
    REFIT_MOVES_KEPT,
    REFIT_MOVES_SHOWN,
    REFIT_STEP,
    RULE_REVERSAL_IGNORED_STATES,
    SETUP_MAX_DAYS,
    THRESHOLD_GRID,
    TRAINING_ACTION_PREFIX,
    TRAINING_LOCAL_MIN_P,
    TRAINING_MIN_RECALL,
    TRAINING_MIN_SUBJECT_POSITIVES,
    TRAINING_UNCONFIRMED_PAGE_SHARE,
    TRAINING_UNCONFIRMED_WINDOW_DAYS,
    ZERO_FIRE_H,
)

_LOGGER = logging.getLogger(__name__)

STORE_KEY = f"{DOMAIN}.decision_calibration"
# INV-S6: NEVER bump. HA's Store calls _async_migrate_func on a major-version
# change and the base raises NotImplementedError -> every decision
# unavailable. New fields are additive with raw.get defaults.
STORE_VERSION = 1
# D2b (garage I2): the LR inputs changed (prior absent bucket mapped onto the
# non-present states; state counts from "seen at any point in the episode").
# Part of every ledger hash, so the change resets evidence once (the
# operating point carries over, plan §5.2).
LR_INPUT_VERSION = "lr_seen_v1"
# v5.109.4 (GARAGE-ONE-STEP-TURN-ON-1 §4.3): "bluetooth a2dp" / "bluetooth hfp"
# left GARAGE_IN_CAR_ON_STATES. Rows recorded before that carry in_car=on that
# may have come from earbuds, and the row never recorded the raw reading, so
# every pre-migration garage_open row whose in_car was ever "on" is dropped
# once. Marker persisted in the Store payload; a re-load never re-runs it.
MIGRATION_A2DP_IN_CAR = "a2dp_in_car_v1"
_MIGRATION_A2DP_DECISION = "garage_open"

# Operating-point bases (plan §5.1). "legacy" = a v5.109.0 acting record.
BASIS_DEFAULT = "default"
BASIS_HISTORY = "history_fit"
BASIS_GUIDED = "guided"
BASIS_REFIT = "refit"
BASIS_OPERATOR = "operator"
BASIS_GRADUATED = "graduated"
BASIS_LEGACY = "legacy"
_AUTOMATIC_BASES = frozenset({BASIS_GUIDED, BASIS_REFIT, BASIS_GRADUATED, BASIS_HISTORY})
# The guided fit replaces only these (never an operator / re-fit value).
_GUIDED_REPLACES = frozenset({BASIS_DEFAULT, BASIS_HISTORY, BASIS_LEGACY})
# Step completion labels (plan §5.5): fail_safe_open is a MISS, never a step.
_STEP_LABEL_BY_SOURCE = {"manual_open": "hit", "confirm": "confirm",
                         "prompt_yes": "prompt_yes"}

TRAINING = "training"
GRADUATED = "graduated"
OPERATOR_ACCEPTED = "operator_accepted"
DECLINED = "declined"
OFF = "off"
UNAVAILABLE = "unavailable"
ACTING_STATES = frozenset({GRADUATED, OPERATOR_ACCEPTED})

HIT = "hit"
FALSE = "false"
UNLABELABLE = "unlabelable"
OUT_OF_SCOPE = "out_of_scope"
UNCONFIRMED = "unconfirmed"

OUTCOME_KINDS = frozenset({
    "confirm", "reversal", "prompt_yes", "prompt_no", "fail_safe_open",
    # A-H2: entry evidence after a URA open (marks the acted episode; a
    # later manual close is then the driver closing behind them, not a
    # reversal). Never a label on its own.
    "entry",
})

_OPEN_STATES = frozenset({"opening", "open"})
_CLOSE_STATES = frozenset({"closing", "closed"})
_LEDGER_MAX = 200


# --------------------------------------------------------------------- math


def gammp(a: float, x: float) -> float:
    """Regularized lower incomplete gamma P(a, x) (series / continued
    fraction, Numerical Recipes 6.2). ``a > 0``; ``x <= 0`` -> 0."""
    if x <= 0.0:
        return 0.0
    if a <= 0.0:
        return 1.0
    gln = math.lgamma(a)
    if x < a + 1.0:
        ap, total, delta = a, 1.0 / a, 1.0 / a
        for _ in range(1000):
            ap += 1.0
            delta *= x / ap
            total += delta
            if abs(delta) < abs(total) * 1e-14:
                break
        return min(1.0, total * math.exp(-x + a * math.log(x) - gln))
    b = x + 1.0 - a
    c = 1.0 / 1e-300
    d = 1.0 / b
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < 1e-300:
            d = 1e-300
        c = b + an / c
        if abs(c) < 1e-300:
            c = 1e-300
        d = 1.0 / d
        de = d * c
        h *= de
        if abs(de - 1.0) < 1e-14:
            break
    return max(0.0, 1.0 - math.exp(-x + a * math.log(x) - gln) * h)


def gamma_cdf(shape: float, rate: float, x: float) -> float:
    """P(Gamma(shape, rate) <= x). ``rate <= 0`` (no exposure) -> 0."""
    if rate <= 0.0:
        return 0.0
    return gammp(shape, rate * x)


def gamma_quantile(shape: float, rate: float, q: float) -> float | None:
    """Inverse of :func:`gamma_cdf` by bisection (display only)."""
    if rate <= 0.0:
        return None
    lo, hi = 0.0, 1.0
    while gamma_cdf(shape, rate, hi) < q and hi < 1e9:
        hi *= 2.0
    for _ in range(60):
        mid = (lo + hi) / 2.0
        if gamma_cdf(shape, rate, mid) < q:
            lo = mid
        else:
            hi = mid
    return hi


def derive_garage_open_prior(inputs: dict[str, Any]) -> dict[str, Any]:
    """T3: build ``DECISION_PRIOR_GARAGE_OPEN_V1`` from the D0 audit numbers
    (``DECISION_PRIOR_GARAGE_OPEN_V1_INPUTS``). Absent buckets are stored as
    state ``_other`` (they move totals only)."""
    fpop = int(inputs["false_population"])
    counts: dict[str, Any] = {}
    hits_total = 0
    for name, (state, h_on, h_off, f_on) in inputs["signals"].items():
        f_on = min(int(f_on), fpop)
        counts[name] = {
            "hits": {state: int(h_on), "_other": int(h_off)},
            "falses": {state: f_on, "_other": fpop - f_on},
        }
        hits_total = max(hits_total, int(h_on) + int(h_off))
    return {
        "exposure_months": round(float(inputs["exposure_days"]) / DAYS_PER_MONTH, 4),
        "hits": hits_total,
        "falses": fpop,
        "false_by_t": {},
        "signal_counts": counts,
        "fit_date": inputs["fit_date"],
        "source": inputs["source"],
    }


def naive_bayes_score(signals: dict[str, Any], lr_table: dict[str, Any] | None,
                      groups: dict[str, str] | None = None) -> float:
    """Shared scoring arithmetic: odds = base_odds x prod LR, at most ONE
    contribution per independence group (the strongest |log LR| wins,
    INV-G5). Unknown signal / state = LR 1. Returns a probability."""
    table = lr_table or {}
    try:
        log_odds = math.log(max(1e-9, float(table.get("base_odds", 1.0))))
    except (TypeError, ValueError):
        log_odds = 0.0
    per_group: dict[str, float] = {}
    sig_tab = table.get("signals") or {}
    for name, state in (signals or {}).items():
        lr = (sig_tab.get(name) or {}).get(str(state))
        if lr is None:
            continue
        try:
            llr = math.log(max(1e-9, float(lr)))
        except (TypeError, ValueError):
            continue
        group = (groups or {}).get(name, name)
        prev = per_group.get(group)
        if prev is None or abs(llr) > abs(prev):
            per_group[group] = llr
    log_odds += sum(per_group.values())
    log_odds = max(-50.0, min(50.0, log_odds))
    return 1.0 / (1.0 + math.exp(-log_odds))


# ----------------------------------------------------------------- spec


@dataclass
class DecisionTarget:
    label_entity: str
    manual_open_transitions: tuple[tuple[str, str], ...] = (
        ("closed", "opening"), ("closed", "open"),
    )
    confirm_entities: tuple[str, ...] = ()
    # A-M1: extra seconds a URA CLOSE command on this target may take to
    # reach the door (the opener's own pre-close delay). Read at attribution
    # time, OUTSIDE the ledger hash (a live device setting, not a schema).
    close_extra_s: Callable[[], float] | None = None


@dataclass(frozen=True)
class SetupStep:
    """One guided setup step (plan §5.5). ``done_by`` holds LABEL kinds only
    (``hit``, ``prompt_yes``, ``confirm``)."""

    id: str
    text: str
    per_subject: bool = True
    done_by: frozenset = frozenset({"hit", "prompt_yes", "confirm"})


@dataclass
class DecisionSpec:
    decision_id: str
    safety_class: str
    signals: dict[str, dict[str, Any]]  # name -> {"states": (...), "group": str}
    score_fn: Callable[[dict[str, Any], dict[str, Any]], float]
    score_fn_version: str
    gate_fn: Callable[[dict[str, Any]], bool]
    gate_fn_version: str
    targets: tuple[DecisionTarget, ...]
    episode_gap_s: float
    label_window_s: float
    reversal_window_s: float
    confirm_window_s: float
    co_subject_s: float
    ura_attribution_s: float
    record_floor: float
    target_false_per_month: float
    seed_prior: str | None = None
    # Plan §5.6: one of default_t / day0_fit is required (register raises).
    default_t: float | None = None
    # async (hass) -> {"t": float, "evidence": ...} | None; once per ledger
    # hash after an explicit opt-in.
    day0_fit: Callable[[Any], Any] | None = None
    setup_steps: tuple[SetupStep, ...] = ()
    # The subjects a per-subject step is owed by (garage: the allowlist).
    subjects_fn: Callable[[], list[str]] | None = None

    def ledger_hash(self) -> str:
        """C2: score_fn_version, signal schema, label + confirm entities and
        the windows. Gate, target rate and seed are OUTSIDE the hash."""
        payload = {
            "lr_input_version": LR_INPUT_VERSION,
            "score_fn_version": self.score_fn_version,
            "signals": {
                k: {"states": sorted(str(s) for s in v.get("states", ())),
                    "group": str(v.get("group", k))}
                for k, v in sorted(self.signals.items())
            },
            "targets": sorted(
                [t.label_entity, sorted(t.confirm_entities)] for t in self.targets
            ),
            "windows": [self.episode_gap_s, self.label_window_s,
                        self.reversal_window_s, self.confirm_window_s,
                        self.co_subject_s, self.ura_attribution_s],
        }
        raw = json.dumps(payload, sort_keys=True, default=str)
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    def groups(self) -> dict[str, str]:
        return {k: str(v.get("group", k)) for k, v in self.signals.items()}


@dataclass
class CalibrationResult:
    state: str
    threshold: float | None = None
    lr_table: dict[str, Any] | None = None
    table_version: int | None = None
    p_meets_target: float | None = None
    p_local: float | None = None
    false_per_month_ucb95: float | None = None
    recall_at_threshold: float | None = None
    recall_by_subject: dict[str, float] = field(default_factory=dict)
    hits: int = 0
    falses: int = 0
    misses: int = 0
    out_of_scope: int = 0
    unlabelable: int = 0
    unconfirmed: int = 0
    days: float = 0.0
    exposure_months: float = 0.0
    blocked_by: list[str] = field(default_factory=list)
    declined_offer: dict[str, Any] | None = None
    # Setup calibration (plan §5.9).
    basis: str | None = None
    point_t: float | None = None
    point_set_at: str | None = None
    refit_moves: list[dict[str, Any]] = field(default_factory=list)
    setup_steps: dict[str, Any] = field(default_factory=dict)
    setup_complete: bool | None = None
    setup_deadline: str | None = None
    days_since_opt_in: float | None = None
    steps_per_day: float | None = None
    setup_eta: str | None = None
    overridden_by_consumer: bool = False
    override_t: float | None = None
    score: float | None = None
    health: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


# ------------------------------------------------------------ calibrator


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if isinstance(dt, datetime) else None


def _dt(raw: Any) -> datetime | None:
    if isinstance(raw, datetime):
        return raw
    if isinstance(raw, str) and raw:
        try:
            return datetime.fromisoformat(raw)
        except ValueError:
            return None
    return None


class _Decision:
    """Mutable per-decision state (persisted except ``spec`` / ``last_accrual``
    / the per-tick metrics / the consumer override note)."""

    def __init__(self, decision_id: str) -> None:
        self.decision_id = decision_id
        self.spec: DecisionSpec | None = None
        self.ledger_hash: str | None = None
        self.registered_at: datetime | None = None
        self.exposure_months = 0.0
        self.last_accrual: datetime | None = None  # memory only
        self.state = TRAINING
        # The operating point (plan §5.1). ``threshold`` is an alias.
        self.point_t: float | None = None
        self.basis: str | None = None
        self.point_set_at: datetime | None = None
        self.opted_in_at: datetime | None = None
        self.refit_moves: list[dict[str, Any]] = []
        self.refit_marker: datetime | None = None
        self.undo_hold = False
        self.at_max_paged: str | None = None
        self.day0_attempted_hash: str | None = None
        self.setup_steps: dict[str, dict[str, Any]] = {}
        self.guided_applied = False
        self.guided_subjects: list[str] = []
        self.deadline_paged = False
        self.accepted_t: float | None = None
        self.extensions = 0
        self.table_version = 0
        self.lr_table: dict[str, Any] = {}
        self.episodes: deque = deque(maxlen=EPISODE_RING_MAX)
        self.misses: deque = deque(maxlen=EPISODE_RING_MAX)
        self.ledger: deque = deque(maxlen=_LEDGER_MAX)
        self.offer: dict[str, Any] | None = None
        self.last_eval_at: datetime | None = None
        self.last_label_at: datetime | None = None
        self.decline_paged = False
        self.declined_at: datetime | None = None
        self.reminder_sent = False
        self.last_metrics: dict[str, Any] = {}
        self.point_metrics: dict[str, Any] = {}  # memory only
        self.drift: bool = False  # memory only
        self.override_t: float | None = None  # memory only (consumer note)
        self.blocked_by: list[str] = []

    @property
    def threshold(self) -> float | None:
        """v5.109.0 name of the operating point (consumers and tests)."""
        return self.point_t

    @threshold.setter
    def threshold(self, value: float | None) -> None:
        self.point_t = None if value is None else float(value)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ledger_hash": self.ledger_hash,
            "registered_at": _iso(self.registered_at),
            "exposure_months": self.exposure_months,
            "state": self.state,
            # v5.109.0 readers: the acting threshold under its old name.
            "threshold": self.point_t if self.state in ACTING_STATES else None,
            "point_t": self.point_t,
            "basis": self.basis,
            "point_set_at": _iso(self.point_set_at),
            "opted_in_at": _iso(self.opted_in_at),
            "refit_moves": list(self.refit_moves[-REFIT_MOVES_KEPT:]),
            "refit_marker": _iso(self.refit_marker),
            "undo_hold": self.undo_hold,
            "at_max_paged": self.at_max_paged,
            "day0_attempted_hash": self.day0_attempted_hash,
            "setup_steps": self.setup_steps,
            "guided_applied": self.guided_applied,
            "guided_subjects": list(self.guided_subjects),
            "deadline_paged": self.deadline_paged,
            "accepted_t": self.accepted_t,
            "extensions": self.extensions,
            "table_version": self.table_version,
            "lr_table": self.lr_table,
            "episodes": list(self.episodes),
            "misses": list(self.misses),
            "ledger": list(self.ledger),
            "offer": self.offer,
            "last_eval_at": _iso(self.last_eval_at),
            "last_label_at": _iso(self.last_label_at),
            "decline_paged": self.decline_paged,
            "declined_at": _iso(self.declined_at),
            "reminder_sent": self.reminder_sent,
        }

    def load(self, raw: dict[str, Any]) -> None:
        """Additive fields default via ``raw.get`` (INV-S6). Raises on a
        record that cannot be parsed (the caller resets + pages it)."""
        self.ledger_hash = raw.get("ledger_hash")
        self.registered_at = _dt(raw.get("registered_at"))
        self.exposure_months = float(raw.get("exposure_months") or 0.0)
        self.state = str(raw.get("state") or TRAINING)
        # Legacy rule (plan §5.1): a v5.109.0 acting record keeps its
        # threshold as the operating point, basis "legacy".
        if "point_t" in raw:
            pt = raw.get("point_t")
            self.basis = raw.get("basis")
        elif self.state in ACTING_STATES and raw.get("threshold") is not None:
            pt = raw.get("threshold")
            self.basis = BASIS_LEGACY
        else:
            pt = None
            self.basis = raw.get("basis")
        self.point_t = None if pt is None else float(pt)
        if self.point_t is not None and not (0.0 < self.point_t <= 1.0):
            raise ValueError(f"point_t out of range: {self.point_t}")
        self.point_set_at = _dt(raw.get("point_set_at"))
        self.opted_in_at = _dt(raw.get("opted_in_at"))
        self.refit_moves = [dict(m) for m in (raw.get("refit_moves") or [])]
        self.refit_marker = _dt(raw.get("refit_marker"))
        self.undo_hold = bool(raw.get("undo_hold"))
        self.at_max_paged = raw.get("at_max_paged")
        self.day0_attempted_hash = raw.get("day0_attempted_hash")
        self.setup_steps = {
            str(k): {str(sk): dict(sv) for sk, sv in (v or {}).items()}
            for k, v in (raw.get("setup_steps") or {}).items()
        }
        self.guided_applied = bool(raw.get("guided_applied"))
        self.guided_subjects = [str(x) for x in (raw.get("guided_subjects") or [])]
        self.deadline_paged = bool(raw.get("deadline_paged"))
        self.accepted_t = raw.get("accepted_t")
        self.extensions = int(raw.get("extensions") or 0)
        self.table_version = int(raw.get("table_version") or 0)
        self.lr_table = dict(raw.get("lr_table") or {})
        self.episodes = deque(raw.get("episodes") or [], maxlen=EPISODE_RING_MAX)
        self.misses = deque(raw.get("misses") or [], maxlen=EPISODE_RING_MAX)
        self.ledger = deque(raw.get("ledger") or [], maxlen=_LEDGER_MAX)
        self.offer = raw.get("offer")
        self.last_eval_at = _dt(raw.get("last_eval_at"))
        self.last_label_at = _dt(raw.get("last_label_at"))
        self.decline_paged = bool(raw.get("decline_paged"))
        self.declined_at = _dt(raw.get("declined_at"))
        self.reminder_sent = bool(raw.get("reminder_sent"))


class DecisionCalibrator:
    """Seam C0-C10. Construct, ``await async_load()``, consumers
    ``register()``; the CM drives ``async_tick()`` hourly and
    ``async_stop()`` at teardown."""

    def __init__(
        self,
        hass: Any,
        *,
        store: Any = None,
        notify: Callable[..., Any] | None = None,
        track_state: Callable[..., Any] | None = None,
        states_get: Callable[[str], Any] | None = None,
        priors: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        self._hass = hass
        self._store = store
        self._notify = notify
        self._track_state = track_state
        self._states_get = states_get or (
            (lambda eid: hass.states.get(eid)) if hass is not None else (lambda eid: None)
        )
        self._priors = priors
        self._decisions: dict[str, _Decision] = {}
        self._raw_loaded: dict[str, Any] = {}
        self._migrations: set[str] = set()
        self._loaded = False
        self._load_failed = False
        self._state_unsub: Any = None
        self._stopped = False  # B-M1: no resubscribe / save after stop
        self._paged: dict[str, str] = {}  # key -> ISO day
        self._tasks: set[Any] = set()  # day-0 fits (cancelled in async_stop)
        self._day0_running: set[str] = set()
        self.evaluations = 0  # since setup (diagnostic)

    # ------------------------------------------------------------ store

    def _get_store(self) -> Any:
        if self._store is None:
            from homeassistant.helpers.storage import Store  # noqa: PLC0415

            self._store = Store(self._hass, STORE_VERSION, STORE_KEY)
        return self._store

    async def async_load(self) -> None:
        """Load before any consumer registers. A failure = every decision
        ``unavailable`` (the consumer never acts) and nothing is saved, so a
        good Store is never overwritten by an empty one."""
        try:
            raw = await self._get_store().async_load()
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Decision calibration: Store load failed", exc_info=True)
            self._load_failed = True
            self._loaded = True
            return
        if raw is not None and not isinstance(raw, dict):
            self._load_failed = True
            self._loaded = True
            return
        self._raw_loaded = dict((raw or {}).get("decisions") or {})
        self._migrations = set((raw or {}).get("migrations") or [])
        self._loaded = True
        self._migrate_a2dp_in_car()

    @staticmethod
    def _row_in_car_on(row: Any) -> bool:
        if not isinstance(row, dict):
            return False
        if (row.get("signals") or {}).get("in_car") == "on":
            return True
        return "on" in ((row.get("seen") or {}).get("in_car") or [])

    def _migrate_a2dp_in_car(self) -> int:
        """One-time drop of ``garage_open`` rows that may hold an A2DP
        ``in_car=on`` (see ``MIGRATION_A2DP_IN_CAR``). Idempotent via the
        persisted marker; logs the count (0 included). Returns the count."""
        if MIGRATION_A2DP_IN_CAR in self._migrations:
            return 0
        dropped = 0
        raw = self._raw_loaded.get(_MIGRATION_A2DP_DECISION)
        if isinstance(raw, dict):
            for key in ("episodes", "misses"):
                rows = list(raw.get(key) or [])
                keep = [r for r in rows if not self._row_in_car_on(r)]
                dropped += len(rows) - len(keep)
                raw[key] = keep
            if dropped:
                raw["lr_table"] = {}  # re-derived at register()
        self._migrations.add(MIGRATION_A2DP_IN_CAR)
        _LOGGER.info(
            "Decision calibration: %s migration dropped %d %s row(s) with in_car=on",
            MIGRATION_A2DP_IN_CAR, dropped, _MIGRATION_A2DP_DECISION,
        )
        self._save()  # B-L5: the marker is durable even when 0 rows dropped
        return dropped

    def _save(self) -> None:
        if self._stopped or self._load_failed or not self._loaded:
            return
        try:
            self._get_store().async_delay_save(self._payload, 5)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Decision calibration: save scheduling failed", exc_info=True)

    def _save_now(self) -> None:
        """Operator actions (plan §5.3): a real ``async_save`` now, not the
        5 s delayed save, so an immediate restart cannot lose the action."""
        if self._stopped or self._load_failed or not self._loaded:
            return
        store = self._get_store()
        saver = getattr(store, "async_save", None)
        create = getattr(self._hass, "async_create_task", None)
        if saver is None or create is None:
            self._save()
            return
        coro = None
        try:
            coro = saver(self._payload())
            create(coro)
        except Exception:  # noqa: BLE001
            if coro is not None and hasattr(coro, "close"):
                coro.close()
            _LOGGER.debug("Decision calibration: immediate save failed", exc_info=True)
            self._save()

    def _payload(self) -> dict[str, Any]:
        out = dict(self._raw_loaded)
        for did, d in self._decisions.items():
            out[did] = d.to_dict()
        return {"decisions": out, "migrations": sorted(self._migrations)}

    # ---------------------------------------------------------- register

    def _prior(self, spec: DecisionSpec) -> dict[str, Any] | None:
        if not spec.seed_prior:
            return None
        if self._priors is not None and spec.seed_prior in self._priors:
            return self._priors[spec.seed_prior]
        from .. import const as _c  # noqa: PLC0415

        prior = getattr(_c, spec.seed_prior, None)
        return prior if isinstance(prior, dict) else None

    def register(self, spec: DecisionSpec, now: datetime) -> None:
        """C2. Same ledger hash = no-op for clock and ledger (restarts and
        re-registers never reset). A changed hash resets the ledger, the clock
        and the LR table only; the operating point and its history carry
        over (plan §5.2). Never sets an operating point (INV-S5)."""
        if spec.default_t is None and spec.day0_fit is None:
            raise ValueError(
                f"{spec.decision_id}: DecisionSpec needs default_t or day0_fit"
            )
        d = self._decisions.get(spec.decision_id)
        if d is None:
            d = _Decision(spec.decision_id)
            raw = self._raw_loaded.get(spec.decision_id)
            if raw is not None:
                try:
                    if not isinstance(raw, dict):  # D-L3: same exit as a bad field
                        raise TypeError(f"record is {type(raw).__name__}")
                    d.load(raw)
                except Exception:  # noqa: BLE001
                    # INV-S1 exit 3: this record only; reset and say so.
                    _LOGGER.warning("Decision calibration: bad stored record for %s",
                                    spec.decision_id, exc_info=True)
                    d = _Decision(spec.decision_id)
                    self._page(
                        f"record_reset:{spec.decision_id}", now,
                        f"Calibration record reset: {spec.decision_id}",
                        f"The stored calibration record for {spec.decision_id} could "
                        "not be read and was reset. It is off until you opt in again.",
                    )
            self._decisions[spec.decision_id] = d
        new_hash = spec.ledger_hash()
        d.spec = spec
        if d.ledger_hash != new_hash or d.registered_at is None:
            had_history = d.ledger_hash is not None
            fresh = _Decision(spec.decision_id)
            fresh.spec = spec
            fresh.ledger_hash = new_hash
            fresh.registered_at = now
            if had_history:
                self._carry(d, fresh)
            self._decisions[spec.decision_id] = fresh
            d = fresh
            if had_history and d.point_t is not None:
                # INV-S5: a decision with no operating point gets no page
                # (nothing changed for the operator).
                if d.state in ACTING_STATES:
                    tail = f"It still acts at t={d.point_t:.2f}."
                else:
                    tail = "It was turned off and stays off."
                self._page(
                    f"hash_reset:{spec.decision_id}", now,
                    f"Evidence restarted: {spec.decision_id}",
                    f"{spec.decision_id}: signals changed, evidence restarted. {tail}",
                )
        if d.table_version == 0 or not d.lr_table:
            d.lr_table = self._derive_table(d)
            d.table_version = max(1, d.table_version + 1)
        d.last_accrual = now
        if d.opted_in_at is not None and d.point_t is not None and d.state in ACTING_STATES:
            # B2: a fit cancelled by a restart never marked the hash; retry it.
            self._maybe_day0(d, now, True)
        self._resubscribe()
        self._save()

    @staticmethod
    def _carry(old: _Decision, fresh: _Decision) -> None:
        """Plan §5.2: what a ledger-hash reset keeps."""
        fresh.state = old.state
        fresh.point_t = old.point_t
        fresh.basis = old.basis
        fresh.point_set_at = old.point_set_at
        fresh.opted_in_at = old.opted_in_at
        fresh.refit_moves = list(old.refit_moves)
        fresh.undo_hold = old.undo_hold
        fresh.at_max_paged = old.at_max_paged
        fresh.accepted_t = old.accepted_t
        fresh.guided_applied = old.guided_applied
        fresh.guided_subjects = list(old.guided_subjects)
        fresh.deadline_paged = old.deadline_paged
        fresh.setup_steps = {k: {sk: dict(sv) for sk, sv in v.items()}
                             for k, v in old.setup_steps.items()}
        # The new ledger starts now: the re-fit counts only its labels.
        fresh.refit_marker = None
        if old.offer is not None and old.point_t is None:
            # v5.109.0 drain: the pending decline keeps its offer.
            fresh.offer = old.offer
            fresh.declined_at = old.declined_at
            fresh.decline_paged = old.decline_paged
            fresh.reminder_sent = old.reminder_sent
        if fresh.state in (TRAINING, DECLINED) and fresh.point_t is not None:
            fresh.state = OPERATOR_ACCEPTED

    def _resubscribe(self) -> None:
        if self._track_state is None or self._stopped:
            return
        if self._state_unsub is not None:
            try:
                self._state_unsub()
            except Exception:  # noqa: BLE001
                pass
            self._state_unsub = None
        ents = sorted({
            t.label_entity for d in self._decisions.values() if d.spec
            for t in d.spec.targets
        })
        if ents:
            self._state_unsub = self._track_state(self._hass, ents, self._on_label_state)

    async def async_stop(self) -> None:
        """B-M1: unsubscribe, flush the Store NOW (a reload inside the 5 s
        delay_save window must not lose a label), then go inert."""
        if self._state_unsub is not None:
            try:
                self._state_unsub()
            except Exception:  # noqa: BLE001
                pass
            self._state_unsub = None
        for task in list(self._tasks):
            try:
                task.cancel()
            except Exception:  # noqa: BLE001
                pass
        self._tasks.clear()
        if not self._stopped and self._loaded and not self._load_failed:
            try:
                await self._get_store().async_save(self._payload())
            except Exception:  # noqa: BLE001
                _LOGGER.warning("Decision calibration: final save failed", exc_info=True)
        self._stopped = True
        try:
            from ..const import DOMAIN  # noqa: PLC0415

            bucket = (getattr(self._hass, "data", None) or {}).get(DOMAIN)
            if isinstance(bucket, dict) and bucket.get("decision_calibrator") is self:
                bucket.pop("decision_calibrator", None)
        except Exception:  # noqa: BLE001
            pass

    # ---------------------------------------------------------- evaluate

    def evaluate(
        self, decision_id: str, subject: str, target: str, now: datetime,
        signals: dict[str, Any], *, table_version: int | None,
        acted: bool = False, episode_hint: str | None = None,
    ) -> str | None:
        """C3. Returns the episode id (None if not registered / unavailable)."""
        d = self._decisions.get(decision_id)
        if d is None or d.spec is None or self._load_failed:
            return None
        spec = d.spec
        if target not in {t.label_entity for t in spec.targets}:
            return None
        self.evaluations += 1
        d.last_eval_at = now
        ep = self._open_episode(d, subject, target, now)
        if ep is None:
            ep = {
                "id": uuid.uuid4().hex, "subject": subject, "target": target,
                "start": now.isoformat(), "last": now.isoformat(),
                "peak_at": now.isoformat(), "signals": {}, "score": -1.0,
                "gate": False, "closed": False, "table_version": table_version,
                "acted": False, "acted_at": None, "status": "open",
                "label": None, "label_source": None, "group": None,
                "hint": episode_hint, "snapshot": True,
            }
            d.episodes.append(ep)
        ep["last"] = now.isoformat()
        if episode_hint and not ep.get("hint"):
            ep["hint"] = episode_hint
        if ep.get("label") is None:
            # D2b: every state seen while the episode is open earns weight in
            # the LR table, not only the peak snapshot's.
            seen = ep.setdefault("seen", {})
            for k, v in signals.items():
                lst = seen.setdefault(k, [])
                if str(v) not in lst:
                    lst.append(str(v))
        try:
            score = float(spec.score_fn(dict(signals), d.lr_table))
        except Exception:  # noqa: BLE001
            score = 0.0
        if ep.get("label") is None and score >= float(ep.get("score", -1.0)):
            ep["score"] = score
            ep["signals"] = {k: str(v) for k, v in signals.items()}
            ep["peak_at"] = now.isoformat()
            try:
                ep["gate"] = bool(spec.gate_fn(dict(signals)))
            except Exception:  # noqa: BLE001
                ep["gate"] = False
            st = self._states_get(target)
            ep["closed"] = getattr(st, "state", None) == "closed"
            ep["table_version"] = table_version
            ep["snapshot"] = score >= spec.record_floor
        if acted and not ep.get("acted"):
            ep["acted"] = True
            ep["acted_at"] = now.isoformat()
        self._save()
        return ep["id"]

    def _open_episode(self, d: _Decision, subject: str, target: str,
                      now: datetime) -> dict[str, Any] | None:
        gap = d.spec.episode_gap_s if d.spec else 0
        for ep in reversed(d.episodes):
            if ep["subject"] != subject or ep["target"] != target:
                continue
            if ep["status"] != "open":
                return None
            last = _dt(ep["last"])
            if last is not None and (now - last).total_seconds() > gap:
                ep["status"] = "closed"
                return None
            return ep
        return None

    def end_episode(self, decision_id: str, subject: str, target: str,
                    now: datetime) -> None:
        d = self._decisions.get(decision_id)
        if d is None:
            return
        for ep in reversed(d.episodes):
            if ep["subject"] == subject and ep["target"] == target:
                if ep["status"] == "open":
                    ep["status"] = "closed"
                    self._save()
                return

    def latest_episode(self, decision_id: str, subject: str,
                       target: str) -> dict[str, Any] | None:
        d = self._decisions.get(decision_id)
        if d is None:
            return None
        for ep in reversed(d.episodes):
            if ep["subject"] == subject and ep["target"] == target:
                return ep
        return None

    # ------------------------------------------------ ledger + attribution

    def note_ura_command(self, target: str, service: str, now: datetime,
                         source: str) -> None:
        """C4: every URA command on a label entity, BEFORE the call."""
        for d in self._decisions.values():
            if d.spec and target in {t.label_entity for t in d.spec.targets}:
                d.ledger.append({"target": target, "service": service,
                                 "at": now.isoformat(), "source": source})
        self._save()

    def drop_ura_command(self, target: str, service: str, at: datetime) -> None:
        """D-L1: forget a ledger note whose service call raised (the door
        never moved, so a human change right after is the human's)."""
        stamp = at.isoformat()
        for d in self._decisions.values():
            for i in range(len(d.ledger) - 1, -1, -1):
                rec = d.ledger[i]
                if (rec["target"], rec["service"], rec["at"]) == (target, service, stamp):
                    del d.ledger[i]
                    break
        self._save()

    def _attribution_s(self, d: _Decision, target: str, direction: str) -> float:
        """INV-T2 window: ``ura_attribution_s``, plus the target's own
        pre-close delay for a close (A-M1)."""
        base = float(d.spec.ura_attribution_s)
        if direction != "close":
            return base
        for t in d.spec.targets:
            if t.label_entity == target and t.close_extra_s is not None:
                try:
                    extra = float(t.close_extra_s())
                except Exception:  # noqa: BLE001
                    extra = 0.0
                return base + max(0.0, extra)
        return base

    def _ura_command_within(self, d: _Decision, target: str, direction: str,
                            now: datetime, window_s: float) -> dict[str, Any] | None:
        want = "open_cover" if direction == "open" else "close_cover"
        for rec in reversed(d.ledger):
            if rec["target"] != target or rec["service"] != want:
                continue
            at = _dt(rec["at"])
            if at is None:
                continue
            age = (now - at).total_seconds()
            if 0 <= age <= window_s:
                return rec
            if age > window_s:
                return None
        return None

    def attribute(self, decision_id: str, target: str, old: str | None,
                  new: str | None, now: datetime, context: Any = None) -> str | None:
        """C5: ``"ura"`` / ``"manual"`` for a direction-bearing change out of
        a settled state, else None (transitional, unknown, completion)."""
        d = self._decisions.get(decision_id)
        if d is None or d.spec is None:
            return None
        if new in RULE_REVERSAL_IGNORED_STATES - _OPEN_STATES - _CLOSE_STATES:
            return None
        if old not in ("open", "closed") or new in (None, old):
            return None
        if old == "closed" and new in _OPEN_STATES:
            direction = "open"
        elif old == "open" and new in _CLOSE_STATES:
            direction = "close"
        else:
            return None
        if self._ura_command_within(
            d, target, direction, now, self._attribution_s(d, target, direction)
        ):
            return "ura"
        try:
            from ..ura_context import is_ura_context  # noqa: PLC0415

            if is_ura_context(context):
                return "ura"
        except Exception:  # noqa: BLE001
            pass
        return "manual"

    @callback
    def _on_label_state(self, event: Any) -> None:
        data = getattr(event, "data", {}) or {}
        new = data.get("new_state")
        old = data.get("old_state")
        now = getattr(new, "last_changed", None) or getattr(event, "time_fired", None)
        if not isinstance(now, datetime):
            from homeassistant.util import dt as dt_util  # noqa: PLC0415

            now = dt_util.utcnow()
        self.note_state_change(
            data.get("entity_id"), getattr(old, "state", None),
            getattr(new, "state", None), now, getattr(new, "context", None),
        )

    def note_state_change(self, target: str, old: str | None, new: str | None,
                          now: datetime, context: Any = None) -> None:
        for did, d in self._decisions.items():
            if d.spec is None or target not in {t.label_entity for t in d.spec.targets}:
                continue
            who = self.attribute(did, target, old, new, now, context)
            if who != "manual":
                continue
            if old == "closed":
                spec_t = next(t for t in d.spec.targets if t.label_entity == target)
                if (old, new) in spec_t.manual_open_transitions:
                    self._label_manual_open(d, target, now)
                    self._after_label(d, now)
            elif old == "open":
                self._label_manual_close(d, target, now)
        self._save()

    def _after_label(self, d: _Decision, now: datetime) -> None:
        """Plan D3: a guided step completes within the drive-in that earns
        it, not at the next hourly tick."""
        try:
            self._update_setup(d, now)
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Decision calibration: setup update failed", exc_info=True)

    # ------------------------------------------------------------ labels

    def _label(self, d: _Decision, ep: dict[str, Any], label: str, source: str,
               group: str | None, now: datetime) -> None:
        ep["label"] = label
        ep["label_source"] = source
        ep["group"] = group or ep["id"]
        ep["labelled_at"] = now.isoformat()
        if ep["status"] == "open":
            ep["status"] = "closed"
        if not ep.get("snapshot"):
            # record_floor gates snapshot storage, never the counts.
            ep["score"] = None
        d.last_label_at = now

    def _in_scope(self, d: _Decision, ep: dict[str, Any]) -> bool:
        try:
            return bool(d.spec.gate_fn(dict(ep.get("signals") or {})))
        except Exception:  # noqa: BLE001
            return False

    def _label_manual_open(self, d: _Decision, target: str, now: datetime) -> None:
        spec = d.spec
        window = spec.label_window_s
        cands = []
        for ep in d.episodes:
            if ep["target"] != target or ep.get("label") is not None or ep.get("acted"):
                continue
            peak = _dt(ep["peak_at"])
            if peak is None or not (0 <= (now - peak).total_seconds() <= window):
                continue
            if not self._in_scope(d, ep) or not ep.get("closed"):
                continue
            cands.append((peak, ep))
        if not cands:
            best = None
            for ep in d.episodes:
                peak = _dt(ep["peak_at"])
                if ep["target"] == target and peak is not None and (
                    0 <= (now - peak).total_seconds() <= window
                ):
                    if best is None or (ep.get("score") or 0) > (best.get("score") or 0):
                        best = ep
            d.misses.append({
                "target": target, "at": now.isoformat(), "source": "manual_open",
                "snapshot": dict(best["signals"]) if best else None,
                "subject": best["subject"] if best else None,
            })
            d.last_label_at = now
            return
        cands.sort(key=lambda x: x[0])
        anchor = cands[-1][0]
        group = uuid.uuid4().hex
        members = [ep for peak, ep in cands
                   if abs((anchor - peak).total_seconds()) <= spec.co_subject_s]
        subjects = {ep["subject"] for ep in members}
        for ep in members:
            self._label(d, ep, HIT, "manual_open", group, now)
        # C6: the same subject's episodes on OTHER targets in the window.
        for ep in d.episodes:
            peak = _dt(ep["peak_at"])
            if (
                ep["target"] != target and ep["subject"] in subjects
                and ep.get("label") is None and not ep.get("acted")
                and peak is not None and 0 <= (now - peak).total_seconds() <= window
            ):
                self._label(d, ep, UNLABELABLE, "sibling_target", None, now)

    def _label_manual_close(self, d: _Decision, target: str, now: datetime) -> None:
        """C5 reversal: a manual close within ``reversal_window_s`` of a URA
        open on the target, with NO entry evidence since that open, -> the
        acted episode is FALSE. With entry evidence it is the driver closing
        behind them (A-H2): no label, a later confirm still counts."""
        rec = self._ura_command_within(d, target, "open", now, d.spec.reversal_window_s)
        if rec is None:
            return
        for ep in reversed(d.episodes):
            if ep["target"] == target and ep.get("acted") and ep.get("label") is None:
                if ep.get("entry_seen"):
                    return
                self._label(d, ep, FALSE, "reversal", None, now)
                return

    def note_outcome(self, decision_id: str, subject: str, target: str,
                     kind: str, now: datetime, *,
                     episode_hint: str | None = None,
                     lead_s: float | None = None) -> bool:
        """C6 acted labels + the amendment's prompt / fail-safe kinds.
        ``episode_hint`` (A-L3): label only that episode, never a newer or
        older one of the same subject/target."""
        d = self._decisions.get(decision_id)
        if d is None or d.spec is None or kind not in OUTCOME_KINDS:
            return False
        ep = None
        for cand in reversed(d.episodes):
            if cand["subject"] == subject and cand["target"] == target:
                if episode_hint is not None and cand.get("hint") != episode_hint:
                    continue
                ep = cand
                break
        if episode_hint is not None and ep is None:
            return False
        if kind == "entry":
            if ep is None or not ep.get("acted") or ep.get("label") is not None:
                return False
            ep["entry_seen"] = True
            self._save()
            return True
        if kind == "fail_safe_open":
            if ep is not None and ep.get("label") is None and self._in_scope(d, ep):
                self._label(d, ep, HIT, "fail_safe_open", None, now)
            else:
                d.misses.append({"target": target, "at": now.isoformat(),
                                 "source": "fail_safe_open", "subject": subject,
                                 "snapshot": dict(ep["signals"]) if ep else None})
                d.last_label_at = now
            self._save()
            return True
        if ep is None or ep.get("label") not in (None, UNCONFIRMED):
            return False
        if kind == "confirm":
            if not ep.get("acted"):
                return False
            self._label(d, ep, HIT, "confirm", None, now)
            if lead_s is not None:
                ep["lead_s"] = float(lead_s)  # garage I3 (stored only)
        elif kind == "reversal":
            self._label(d, ep, FALSE, "no_entry_close", None, now)
        elif kind == "prompt_yes":
            self._label(d, ep, HIT, "prompt_yes", None, now)
        elif kind == "prompt_no":
            self._label(d, ep, FALSE, "prompt_no", None, now)
        if kind in ("confirm", "prompt_yes"):
            self._after_label(d, now)
        self._save()
        return True

    def _sweep_labels(self, d: _Decision, now: datetime) -> None:
        """Close idle episodes; label passive FALSE / out_of_scope /
        unlabelable / acted unconfirmed once their windows passed."""
        spec = d.spec
        pending: list[dict[str, Any]] = []
        for ep in d.episodes:
            if ep["status"] == "open":
                last = _dt(ep["last"])
                if last is not None and (now - last).total_seconds() > spec.episode_gap_s:
                    ep["status"] = "closed"
            if ep["status"] != "closed" or ep.get("label") is not None:
                continue
            peak = _dt(ep["peak_at"])
            if peak is None:
                continue
            age = (now - peak).total_seconds()
            if ep.get("acted"):
                acted_at = _dt(ep.get("acted_at")) or peak
                if (now - acted_at).total_seconds() > max(
                    spec.confirm_window_s, spec.reversal_window_s
                ):
                    self._label(d, ep, UNCONFIRMED, "no_outcome", None, now)
                continue
            if not self._in_scope(d, ep):
                self._label(d, ep, OUT_OF_SCOPE, "gate", None, now)
                continue
            if not ep.get("closed"):
                self._label(d, ep, UNLABELABLE, "door_not_closed", None, now)
                continue
            if age > spec.label_window_s:
                pending.append(ep)
        pending.sort(key=lambda e: (e["target"], e["peak_at"]))
        i = 0
        while i < len(pending):
            anchor = pending[i]
            a_peak = _dt(anchor["peak_at"])
            group = uuid.uuid4().hex
            j = i
            while j < len(pending) and pending[j]["target"] == anchor["target"] and (
                (_dt(pending[j]["peak_at"]) - a_peak).total_seconds() <= spec.co_subject_s
            ):
                self._label(d, pending[j], FALSE, "no_manual_open", group, now)
                j += 1
            i = j

    # -------------------------------------------------------- derivation

    def _labelled(self, d: _Decision) -> list[dict[str, Any]]:
        return [ep for ep in d.episodes if ep.get("label") in (HIT, FALSE)
                and self._in_scope(d, ep)]

    def _derive_table(self, d: _Decision) -> dict[str, Any]:
        """LR(s) per seam: Laplace + prior counts scaled to PRIOR_EXPOSURE_MONTHS."""
        spec = d.spec
        prior = self._prior(spec) if spec else None
        scale = 0.0
        if prior and float(prior.get("exposure_months") or 0) > 0:
            scale = PRIOR_EXPOSURE_MONTHS / float(prior["exposure_months"])
        labelled = self._labelled(d) if spec else []
        hits = [ep for ep in labelled if ep["label"] == HIT]
        falses = [ep for ep in labelled if ep["label"] == FALSE]
        H = len(hits) + scale * float((prior or {}).get("hits") or 0)
        F = len(falses) + scale * float((prior or {}).get("falses") or 0)
        sig_out: dict[str, dict[str, float]] = {}
        for name, meta in (spec.signals if spec else {}).items():
            states = [str(s) for s in meta.get("states", ())]
            n = max(1, len(states))
            pc = ((prior or {}).get("signal_counts") or {}).get(name) or {}
            ph = self._spread_absent(pc.get("hits") or {}, states)
            pf = self._spread_absent(pc.get("falses") or {}, states)
            ph_tot = scale * sum(float(v) for v in ph.values())
            pf_tot = scale * sum(float(v) for v in pf.values())
            h_tot = len(hits) + ph_tot
            f_tot = len(falses) + pf_tot
            sig_out[name] = {}
            for s in states:
                h_s = sum(1 for ep in hits if self._saw(ep, name, s))
                f_s = sum(1 for ep in falses if self._saw(ep, name, s))
                num = (h_s + 1 + scale * float(ph.get(s, 0))) / (h_tot + n)
                den = (f_s + 1 + scale * float(pf.get(s, 0))) / (f_tot + n)
                sig_out[name][s] = round(num / den, 6)
        return {"base_odds": round((H + 1) / (F + 1), 6), "signals": sig_out}

    @staticmethod
    def _spread_absent(counts: dict[str, Any], states: list[str]) -> dict[str, float]:
        """D2b: the prior's absent bucket (``_other``) is spread evenly over
        the schema states the prior did not count, instead of only moving
        the totals (which gave every unseeded state the same LR)."""
        out = {k: float(v) for k, v in counts.items() if k != "_other"}
        other = float(counts.get("_other") or 0.0)
        rest = [s for s in states if s not in out]
        if other > 0 and rest:
            share = other / len(rest)
            for s in rest:
                out[s] = out.get(s, 0.0) + share
        return out

    @staticmethod
    def _saw(ep: dict[str, Any], name: str, state: str) -> bool:
        """D2b: the state was seen at any point in the episode (episodes
        stored before D2b fall back to the peak snapshot)."""
        seen = (ep.get("seen") or {}).get(name)
        if seen:
            return state in seen
        return (ep.get("signals") or {}).get(name) == state

    def _metrics_at(self, d: _Decision, t: float, groups: dict[str, Any],
                    k_prior_scale: float, prior: dict[str, Any] | None) -> dict[str, Any]:
        spec = d.spec
        target = float(spec.target_false_per_month)
        k = sum(1 for g in groups["false"].values() if g >= t)
        kp = 0.0
        if prior:
            kp = float((prior.get("false_by_t") or {}).get(f"{t:.2f}", 0)) * k_prior_scale
        E = d.exposure_months
        prior_e = PRIOR_EXPOSURE_MONTHS if prior else 0.0
        p_meets = gamma_cdf(0.5 + kp + k, prior_e + E, target) if target > 0 else 0.0
        p_local = gamma_cdf(0.5 + k, E, target) if target > 0 else 0.0
        pos = list(groups["hit"].values())
        recall = (sum(1 for s in pos if s >= t) / len(pos)) if pos else 0.0
        by_subj: dict[str, float] = {}
        for subj, scores in groups["by_subject"].items():
            if len(scores) >= TRAINING_MIN_SUBJECT_POSITIVES:
                by_subj[subj] = sum(1 for s in scores if s >= t) / len(scores)
        return {"t": t, "k": k, "p_meets": p_meets, "p_local": p_local,
                "recall": recall, "recall_by_subject": by_subj,
                "_shape": 0.5 + kp + k, "_rate": prior_e + E}

    @staticmethod
    def _with_ucb(m: dict[str, Any] | None) -> dict[str, Any] | None:
        """The 95 % bound is a bisection: computed only for the operating
        point actually kept (passing or offered), not every grid step."""
        if m is None or "ucb95" in m:
            return m
        m = dict(m)
        m["ucb95"] = gamma_quantile(m["_shape"], m["_rate"], 0.95)
        return m

    def _groups(self, d: _Decision) -> dict[str, Any]:
        """Rescore every labelled in-scope episode with the current table and
        collapse to groups (a group's score = its max member)."""
        spec = d.spec
        hit_g: dict[str, float] = {}
        false_g: dict[str, float] = {}
        by_subject: dict[str, list[float]] = {}
        for ep in self._labelled(d):
            try:
                s = float(spec.score_fn(dict(ep.get("signals") or {}), d.lr_table))
            except Exception:  # noqa: BLE001
                s = 0.0
            bucket = hit_g if ep["label"] == HIT else false_g
            g = ep.get("group") or ep["id"]
            bucket[g] = max(bucket.get(g, -1.0), s)
            if ep["label"] == HIT:
                by_subject.setdefault(ep["subject"], []).append(s)
        return {"hit": hit_g, "false": false_g, "by_subject": by_subject}

    def _grad_bar(self, spec: DecisionSpec) -> float:
        return GRAD_CONFIDENCE_ACCESS if spec.safety_class == "access" else GRAD_CONFIDENCE_COMFORT

    @staticmethod
    def _floor(spec: DecisionSpec) -> float:
        """INV-S3: no automatic value below this (operator may go lower)."""
        return REFIT_FLOOR_ACCESS if spec.safety_class == "access" else REFIT_FLOOR_COMFORT

    @staticmethod
    def _snap_up(t: float) -> float | None:
        for g in THRESHOLD_GRID:
            if g >= t - 1e-9:
                return g
        return None

    @staticmethod
    def _snap_down(t: float) -> float | None:
        out = None
        for g in THRESHOLD_GRID:
            if g <= t + 1e-9:
                out = g
        return out

    def _prior_and_scale(self, spec: DecisionSpec) -> tuple[dict[str, Any] | None, float]:
        prior = self._prior(spec)
        kps = 0.0
        if prior and float(prior.get("exposure_months") or 0) > 0:
            kps = PRIOR_EXPOSURE_MONTHS / float(prior["exposure_months"])
        return prior, kps

    def derive(self, decision_id: str, now: datetime) -> None:
        """Per tick for one decision: labels, the point's metrics, setup
        steps + the guided fit, then the bounded re-fit (plan §5.4-5.5).
        No statistical gate and no decline (plan §5.6): a decision without
        an operating point simply waits for its operator's opt-in."""
        d = self._decisions.get(decision_id)
        if d is None or d.spec is None:
            return
        spec = d.spec
        self._sweep_labels(d, now)
        prior, kps = self._prior_and_scale(spec)
        groups = self._groups(d)
        d.drift = self._drift(d, now)[2]
        if d.point_t is None:
            d.point_metrics = {}
            d.last_metrics = {}
            d.blocked_by = ["not_opted_in"] if d.state == TRAINING else []
            # v5.109.0 drain only: a stored `declined` record keeps its
            # one reminder. No new declines are made.
            if d.state == DECLINED and not d.reminder_sent and d.declined_at and (
                now - d.declined_at
            ).total_seconds() >= DECLINE_REMINDER_DAYS * 86400:
                d.reminder_sent = True
                self._page_decline(d, now, reminder=True)
            return
        d.point_metrics = self._with_ucb(
            self._metrics_at(d, d.point_t, groups, kps, prior)
        ) or {}
        d.last_metrics = d.point_metrics
        d.blocked_by = []
        if d.state not in ACTING_STATES:
            return  # off: metrics only, no automatic writer
        if self._update_setup(d, now):
            return  # the guided fit moved this tick; one move per tick
        self._refit(d, now, groups, kps, prior)

    # ------------------------------------------------------------ drift

    def _false_groups(self, d: _Decision) -> dict[str, datetime]:
        """False group id -> when its newest member was labelled."""
        out: dict[str, datetime] = {}
        for ep in self._labelled(d):
            if ep["label"] != FALSE:
                continue
            la = _dt(ep.get("labelled_at"))
            if la is None:
                continue
            g = ep.get("group") or ep["id"]
            if g not in out or la > out[g]:
                out[g] = la
        return out

    def _drift(self, d: _Decision, now: datetime) -> tuple[int, float, bool]:
        """False groups over DRIFT_WINDOW_DAYS vs DRIFT_FACTOR x expected."""
        cutoff = now - timedelta(days=DRIFT_WINDOW_DAYS)
        n = sum(1 for la in self._false_groups(d).values() if la >= cutoff)
        expected = float(d.spec.target_false_per_month) * DRIFT_WINDOW_DAYS / DAYS_PER_MONTH
        return n, expected, n > DRIFT_FACTOR * max(expected, 1e-9)

    def _move(self, d: _Decision, to: float, direction: str, reason: str,
              now: datetime, *, basis: str, group: str | None = None) -> dict[str, Any]:
        mv = {"id": uuid.uuid4().hex[:12], "from": d.point_t, "to": to,
              "dir": direction, "reason": reason, "at": now.isoformat(),
              "group": group, "from_basis": d.basis}
        d.refit_moves.append(mv)
        del d.refit_moves[:-REFIT_MOVES_KEPT]
        d.point_t = to
        d.basis = basis
        d.point_set_at = now
        self._save()
        return mv

    def _refit(self, d: _Decision, now: datetime, groups: dict[str, Any],
               kps: float, prior: dict[str, Any] | None) -> None:
        """INV-S3. Raise one step per NEW false group while drifting; lower
        one step after REFIT_MIN_LABELS labelled groups since the last move
        when the lower point passes the re-fit test. REFIT_STEP 0 = off."""
        if REFIT_STEP <= 0 or d.point_t is None or d.state not in ACTING_STATES:
            return
        spec = d.spec
        marker = d.refit_marker or d.point_set_at or d.opted_in_at
        new_false = sorted(
            (la, g) for g, la in self._false_groups(d).items()
            if marker is None or la > marker
        )
        if d.undo_hold:
            if not new_false:
                return
            d.undo_hold = False  # a new false group landed after the Undo
        if new_false and d.drift:
            newest_at, gid = new_false[-1]
            d.refit_marker = newest_at  # this group is spent: one raise max
            if d.point_t >= REFIT_CAP - 1e-9:
                mid = d.refit_moves[-1]["id"] if d.refit_moves else "none"
                if d.at_max_paged != mid:
                    d.at_max_paged = mid
                    self._page(
                        f"at_max:{d.decision_id}:{mid}", now,
                        f"False actions at the cap: {d.decision_id}",
                        f"{d.decision_id} is at its maximum ({REFIT_CAP:.2f}) and false "
                        "actions continue. It still acts at that point.",
                        actions=[{"action": f"{TRAINING_ACTION_PREFIX}{d.decision_id}|off",
                                  "title": "Turn off"}],
                        force=True,
                    )
                self._save()
                return
            to = self._snap_up(min(REFIT_CAP, round(d.point_t + REFIT_STEP, 2)))
            if to is not None:  # D-L1: a raise never ends below the floor
                to = max(to, self._snap_up(self._floor(spec)) or to)
            if to is None or to <= d.point_t + 1e-9:
                self._save()
                return
            frm = d.point_t
            mv = self._move(d, to, "up", "false_burst", now, basis=BASIS_REFIT, group=gid)
            n, expected, _ = self._drift(d, now)
            self._page(
                f"raise:{mv['id']}", now,
                f"Raised after false actions: {d.decision_id}",
                f"{n} false actions in {DRIFT_WINDOW_DAYS} days (expected about "
                f"{expected:.1f}). {d.decision_id} now acts at {to:.2f} (was {frm:.2f})."
                + (f" Your typed confidence {d.override_t:.2f} is in force; {to:.2f} is "
                   "the house's own number." if d.override_t is not None else ""),
                actions=[
                    {"action": f"{TRAINING_ACTION_PREFIX}{d.decision_id}|undo|{mv['id']}",
                     "title": "Undo"},
                    {"action": f"{TRAINING_ACTION_PREFIX}{d.decision_id}|off",
                     "title": "Turn off"},
                ],
                force=True,
            )
            return
        since = d.point_set_at
        n_lab = 0
        for bucket in (HIT, FALSE):
            seen: dict[str, datetime] = {}
            for ep in self._labelled(d):
                if ep["label"] != bucket:
                    continue
                la = _dt(ep.get("labelled_at"))
                if la is None:
                    continue
                g = ep.get("group") or ep["id"]
                if g not in seen or la > seen[g]:
                    seen[g] = la
            n_lab += sum(1 for la in seen.values() if since is None or la > since)
        if n_lab < REFIT_MIN_LABELS:
            return
        cand = self._snap_down(round(d.point_t - REFIT_STEP, 2))
        if cand is None or cand >= d.point_t - 1e-9 or cand < self._floor(spec) - 1e-9:
            return
        m = self._metrics_at(d, cand, groups, kps, prior)
        if (
            m["p_meets"] >= self._grad_bar(spec)
            and m["p_local"] >= TRAINING_LOCAL_MIN_P
            and m["recall"] >= TRAINING_MIN_RECALL
        ):
            self._move(d, cand, "down", "refit", now, basis=BASIS_REFIT)

    # ------------------------------------------------------- guided setup

    def _subjects(self, d: _Decision) -> list[str]:
        fn = d.spec.subjects_fn if d.spec else None
        if fn is None:
            return []
        try:
            return sorted({str(s) for s in (fn() or [])})
        except Exception:  # noqa: BLE001
            return []

    def _mark_steps(self, d: _Decision, subjects: list[str],
                    now: datetime | None = None) -> None:
        """A step is done for a subject when an episode whose PRIMARY subject
        (the group's highest-peak member) is that person gets a ``done_by``
        label. Co-riders get recall credit, never step credit."""
        for step in d.spec.setup_steps:
            first = step.id not in d.setup_steps
            rec = d.setup_steps.setdefault(step.id, {})
            by_group: dict[str, list[dict[str, Any]]] = {}
            for ep in d.episodes:
                if ep.get("label") != HIT:
                    continue
                kind = _STEP_LABEL_BY_SOURCE.get(ep.get("label_source"))
                if kind is None or kind not in step.done_by:
                    continue
                by_group.setdefault(ep.get("group") or ep["id"], []).append(ep)
            for members in by_group.values():
                primary = max(members, key=lambda e: float(e.get("score") or -1.0))
                subj = primary["subject"]
                if subj not in subjects or (rec.get(subj) or {}).get("done"):
                    continue
                if primary.get("score") is None:
                    continue
                rec[subj] = {"done": True, "episode": primary["id"],
                             "top_score": round(float(primary["score"]), 4),
                             "at": primary.get("labelled_at")}
            for subj in subjects:
                # A-L1: each person's week starts when they are first listed.
                # (people listed at the first pass count from the opt-in).
                rec.setdefault(subj, {"done": False,
                                      "since": None if first else _iso(now)})

    def _step_peaks(self, d: _Decision, subjects: list[str]) -> dict[str, float]:
        """Subject -> lowest peak over its done per-subject steps (all
        per-subject steps must be done for the subject to count)."""
        out: dict[str, float] = {}
        steps = [s for s in d.spec.setup_steps if s.per_subject]
        for subj in subjects:
            peaks = []
            for step in steps:
                r = (d.setup_steps.get(step.id) or {}).get(subj) or {}
                if not r.get("done") or r.get("top_score") is None:
                    break
                peaks.append(float(r["top_score"]))
            else:
                if peaks:
                    out[subj] = min(peaks)
        return out

    def _update_setup(self, d: _Decision, now: datetime) -> bool:
        """Steps, the one-shot guided fit, the SETUP_MAX_DAYS deadline.
        Returns True when the point moved."""
        spec = d.spec
        if not spec.setup_steps or d.point_t is None or d.state not in ACTING_STATES:
            return False
        subjects = self._subjects(d)
        if d.guided_applied and any(s not in d.guided_subjects for s in subjects):
            d.guided_applied = False  # a new subject reopens the fit once
        self._mark_steps(d, subjects, now)
        if not subjects or d.guided_applied:
            return False
        if d.undo_hold:
            # D-H1 / A-M1: an Undo holds EVERY automatic writer (the guided
            # fit included) until a new false group lands; the operator's
            # "set from what we have" tap is the only way past it.
            return False
        peaks = self._step_peaks(d, subjects)
        if len(peaks) == len(subjects):
            return self._guided_fit(d, now, peaks)
        anchor = d.opted_in_at or d.point_set_at
        due = []
        for subj in subjects:
            if subj in peaks:
                continue
            recs = [(d.setup_steps.get(st.id) or {}).get(subj) or {}
                    for st in spec.setup_steps if st.per_subject]
            if any(r.get("deadline_paged") for r in recs):
                continue
            since = max([x for x in [anchor] + [_dt(r.get("since")) for r in recs]
                         if x is not None], default=None)
            if since is not None and (now - since).total_seconds() >= SETUP_MAX_DAYS * 86400:
                due.append(subj)
                for r in recs:
                    r["deadline_paged"] = True
        if due:
            d.deadline_paged = True
            moved = self._guided_fit(d, now, peaks) if peaks else False
            missing = due
            self._page(
                f"setup_deadline:{d.decision_id}", now,
                f"Setup: still waiting on {len(missing)}: {d.decision_id}",
                (f"{SETUP_MAX_DAYS} days since {d.decision_id} was turned on. Still "
                 f"missing a guided step: {', '.join(missing)}. "
                 + ("The point was set from the people measured so far."
                    if moved else f"It keeps acting at {d.point_t:.2f}.")),
                actions=[{"action": f"{TRAINING_ACTION_PREFIX}{d.decision_id}|set_from_steps",
                          "title": "Set from what we have"}],
                force=True,
            )
            self._save()
            return moved
        return False

    def _guided_fit(self, d: _Decision, now: datetime, peaks: dict[str, float]) -> bool:
        """Plan §5.5: g = highest grid value <= min(peak) - GUIDED_MARGIN,
        bounded below by the floor. Lowers only, and never over an operator
        or re-fit value."""
        if not peaks:
            return False
        spec = d.spec
        weakest = min(peaks, key=lambda s: peaks[s])
        low = peaks[weakest]
        g = self._snap_down(round(low - GUIDED_MARGIN, 4))
        floor = self._floor(spec)
        weak = g is None or g < floor - 1e-9
        if weak:
            g = self._snap_up(floor)
        d.guided_applied = True
        d.guided_subjects = sorted(set(d.guided_subjects) | set(peaks))
        moved = False
        allowed = d.basis in _GUIDED_REPLACES or d.basis == BASIS_GUIDED
        if allowed and g is not None and d.point_t is not None and g < d.point_t - 1e-9:
            mv = self._move(d, g, "down", "guided", now, basis=BASIS_GUIDED)
            moved = True
            self._page(
                f"guided:{mv['id']}", now,
                f"Set for this house: {d.decision_id}",
                f"{weakest}'s arrival scored {low:.2f}; {d.decision_id} now acts at "
                f"{g:.2f} for this house (was {mv['from']:.2f}).",
                actions=[{"action": f"{TRAINING_ACTION_PREFIX}{d.decision_id}|undo|{mv['id']}",
                          "title": "Undo"}],
                force=True,
            )
        if weak:
            missing = self._missing_signal(d, weakest)
            self._page(
                f"guided_weak:{d.decision_id}:{weakest}", now,
                f"Weak evidence for {weakest}: {d.decision_id}",
                f"{weakest}'s arrival scored {low:.2f}, below the safety floor "
                f"{floor:.2f}; the point stays at the floor."
                + (f" Strongest missing signal: {missing}." if missing else ""),
                force=True,
            )
        self._save()
        return moved

    def _missing_signal(self, d: _Decision, subject: str) -> str | None:
        """The signal whose best state would add the most weight to the
        subject's measured arrival (from the LR table)."""
        ep_id = None
        for step in d.spec.setup_steps:
            r = (d.setup_steps.get(step.id) or {}).get(subject) or {}
            ep_id = r.get("episode") or ep_id
        ep = next((e for e in d.episodes if e["id"] == ep_id), None)
        sig = (ep or {}).get("signals") or {}
        best_name, best_gain = None, 0.0
        for name, states in ((d.lr_table or {}).get("signals") or {}).items():
            if not states:
                continue
            top_state = max(states, key=lambda s: float(states[s]))
            have = states.get(str(sig.get(name)), 1.0)
            try:
                gain = math.log(float(states[top_state]) / max(1e-9, float(have)))
            except (TypeError, ValueError):
                continue
            if gain > best_gain + 1e-12:
                best_name, best_gain = f"{name}={top_state}", gain
        return best_name

    # ------------------------------------------------------ day-0 fit hook

    def _spawn(self, coro: Any) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            coro.close()
            return
        task = loop.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _run_day0(self, decision_id: str, ledger_hash: str, now: datetime) -> None:
        """Plan §5.6: bounded, then check-and-set after the await (record
        still there, same hash, not off; a fit replaces only a default)."""
        d = self._decisions.get(decision_id)
        if d is None or d.spec is None or d.spec.day0_fit is None:
            self._day0_running.discard(decision_id)
            return
        try:
            res = await asyncio.wait_for(d.spec.day0_fit(self._hass), DAY0_FIT_TIMEOUT_S)
        except asyncio.CancelledError:
            self._day0_running.discard(decision_id)
            raise
        except Exception:  # noqa: BLE001 (incl. timeout)
            _LOGGER.warning("Decision calibration: day-0 fit failed for %s",
                            decision_id, exc_info=True)
            res = None
        self._day0_running.discard(decision_id)
        d1 = self._decisions.get(decision_id)
        if d1 is not None and d1.ledger_hash == ledger_hash and not self._stopped:
            d1.day0_attempted_hash = ledger_hash
            self._save()
        if res is None:
            return
        try:  # B3: stamp the write with the time after the await
            from homeassistant.util import dt as dt_util  # noqa: PLC0415

            now = dt_util.utcnow()
        except Exception:  # noqa: BLE001
            pass
        d2 = self._decisions.get(decision_id)
        if (self._stopped or d2 is None or d2.spec is None
                or d2.ledger_hash != ledger_hash or d2.state == OFF):
            return
        if not isinstance(res, dict) or res.get("t") is None:
            return
        if d2.point_t is not None and d2.basis != BASIS_DEFAULT:
            return
        self.set_operating_point(decision_id, res["t"], BASIS_HISTORY, now, explicit=False)

    def _page_decline(self, d: _Decision, now: datetime, *, reminder: bool = False) -> None:
        """v5.109.0 drain only (stored ``declined`` records)."""
        if not reminder and d.decline_paged:
            return
        d.decline_paged = True
        o = d.offer
        if o is None:
            body = (f"{d.decision_id} did not graduate in its training window and "
                    "no operating point had evidence (no labelled episodes).")
            actions = [
                {"action": f"{TRAINING_ACTION_PREFIX}{d.decision_id}|keep",
                 "title": "Keep training"},
                {"action": f"{TRAINING_ACTION_PREFIX}{d.decision_id}|off",
                 "title": "Turn off"},
            ]
        else:
            body = (f"At t={o['t']:.2f}: {o['false_per_month_measured']} false "
                    f"opens/month measured, 95% bound {o['false_per_month_ucb95']}, "
                    f"recall {o['recall']:.0%}, {o['arrivals']} arrivals.")
            actions = [
                {"action": f"{TRAINING_ACTION_PREFIX}{d.decision_id}|accept",
                 "title": "Accept"},
                {"action": f"{TRAINING_ACTION_PREFIX}{d.decision_id}|keep",
                 "title": "Keep training"},
                {"action": f"{TRAINING_ACTION_PREFIX}{d.decision_id}|off",
                 "title": "Turn off"},
            ]
        self._page(
            f"declined:{d.decision_id}:{'r' if reminder else 'p'}", now,
            f"Training {'reminder' if reminder else 'ended'}: {d.decision_id}",
            body, actions=actions, force=True,
        )

    # --------------------------------------------------- operator actions

    def set_operating_point(self, decision_id: str, t: Any, basis: str,
                            now: datetime, *, explicit: bool) -> bool:
        """Plan §5.3. The only writer of ``point_t`` besides the re-fit, the
        guided fit and Undo. Never called on boot or from ``register``."""
        d = self._decisions.get(decision_id)
        if d is None or d.spec is None or self._load_failed:
            return False
        spec = d.spec
        if float(spec.target_false_per_month) <= 0:
            return False
        try:
            tf = float(t)
        except (TypeError, ValueError):
            return False
        if not math.isfinite(tf) or tf > REFIT_CAP + 1e-9:
            return False
        if basis != BASIS_OPERATOR and tf < self._floor(spec) - 1e-9:
            return False
        snapped = self._snap_up(tf)
        if snapped is None:
            return False
        # (2) an explicit set clears `off` FIRST ...
        if d.state == OFF:
            if not explicit:
                return False
            if d.point_t is not None:
                d.state = OPERATOR_ACCEPTED
        elif not explicit and d.state not in ACTING_STATES:
            return False  # automatic writers never opt a decision in
        # (3) ... then a default never overwrites a point already set.
        if basis == BASIS_DEFAULT and d.point_t is not None:
            if explicit and d.opted_in_at is None:
                d.opted_in_at = now
            self._save_now()
            self._maybe_day0(d, now, explicit)
            return True
        frm = d.point_t
        prev_basis = d.basis
        d.point_t = snapped
        d.basis = basis
        d.state = OPERATOR_ACCEPTED
        d.point_set_at = now
        d.refit_marker = now
        d.offer = None
        d.decline_paged = False
        d.reminder_sent = False
        d.declined_at = None
        if explicit and d.opted_in_at is None:
            d.opted_in_at = now
        if basis != BASIS_DEFAULT:
            d.refit_moves.append({
                "id": uuid.uuid4().hex[:12], "from": frm, "to": snapped,
                "dir": "set", "reason": basis, "at": now.isoformat(),
                "group": None, "from_basis": prev_basis,
            })
            del d.refit_moves[:-REFIT_MOVES_KEPT]
        self._save_now()
        self._maybe_day0(d, now, explicit)
        return True

    def _maybe_day0(self, d: _Decision, now: datetime, explicit: bool) -> None:
        if not explicit or d.spec is None or d.spec.day0_fit is None:
            return
        if d.day0_attempted_hash == d.ledger_hash or d.decision_id in self._day0_running:
            return
        # B2: the hash is marked only when the fit ends (not when cancelled
        # by a stop), so a restart mid-fit retries at the next register.
        self._day0_running.add(d.decision_id)
        self._spawn(self._run_day0(d.decision_id, d.ledger_hash, now))

    def accept_default(self, decision_id: str, threshold: Any,
                       now: datetime | None = None) -> bool:
        """Garage I0 shim, KEPT (plan §5.8): the operator's opt-in at the
        consumer's default. Name and signature unchanged from v5.109.2."""
        if now is None:
            from homeassistant.util import dt as dt_util  # noqa: PLC0415

            now = dt_util.utcnow()
        return self.set_operating_point(decision_id, threshold, BASIS_DEFAULT, now,
                                        explicit=True)

    def accept_offer(self, decision_id: str, now: datetime) -> bool:
        """Accept a stored offer (v5.109.0 decline drain), from any state."""
        d = self._decisions.get(decision_id)
        if d is None or d.offer is None:
            return False
        return self.set_operating_point(decision_id, d.offer.get("t"), BASIS_OPERATOR,
                                        now, explicit=True)

    def keep_training(self, decision_id: str, now: datetime) -> bool:
        """v5.109.0 decline drain only. Never touches a decision that has an
        operating point (INV-S1)."""
        d = self._decisions.get(decision_id)
        if d is None or d.state not in (DECLINED, TRAINING) or d.point_t is not None:
            return False
        d.extensions += 1
        d.state = TRAINING
        d.decline_paged = False
        d.reminder_sent = False
        d.declined_at = None
        self._save()
        return True

    def turn_off(self, decision_id: str, now: datetime) -> bool:
        """INV-S1 exit 1. Keeps ``point_t`` / basis / moves, so an explicit
        opt-in later acts again at the kept point."""
        d = self._decisions.get(decision_id)
        if d is None:
            return False
        d.state = OFF
        self._save_now()
        return True

    def undo(self, decision_id: str, move_id: str, now: datetime) -> bool:
        """Plan §5.4: no-op unless ``move_id`` is the last move. Restores its
        ``from`` and holds every automatic move until a new false group."""
        d = self._decisions.get(decision_id)
        if d is None or d.spec is None or self._load_failed or not d.refit_moves:
            return False
        if d.state == OFF:
            return False  # A-L4: no write while off
        last = d.refit_moves[-1]
        if last.get("id") != move_id or last.get("dir") == "undo" or last.get("from") is None:
            return False
        try:
            restored = float(last["from"])
        except (TypeError, ValueError):
            return False  # A-L4: corrupt stored move
        if not (0.0 < restored <= 1.0):
            return False
        frm = d.point_t
        d.point_t = restored
        # A-L3 / D-L2: restore the previous basis, never relabel as operator.
        d.basis = last.get("from_basis") or BASIS_DEFAULT
        d.point_set_at = now
        d.refit_marker = now
        d.undo_hold = True
        d.refit_moves.append({
            "id": uuid.uuid4().hex[:12], "from": frm, "to": d.point_t, "dir": "undo",
            "reason": f"undo:{move_id}", "at": now.isoformat(), "group": None,
            "from_basis": None,
        })
        del d.refit_moves[:-REFIT_MOVES_KEPT]
        self._save_now()
        return True

    def set_from_steps(self, decision_id: str, now: datetime) -> bool:
        """The "Set from what we have" tap: the guided fit on the steps done."""
        d = self._decisions.get(decision_id)
        if (d is None or d.spec is None or self._load_failed or d.point_t is None
                or d.state not in ACTING_STATES or not d.spec.setup_steps):
            return False
        subjects = self._subjects(d)
        self._mark_steps(d, subjects, now)
        peaks = self._step_peaks(d, subjects)
        if not peaks:
            return False
        self._guided_fit(d, now, peaks)
        self._save_now()
        return True

    def note_override(self, decision_id: str, t: float | None) -> None:
        """Plan §5.7: the consumer reports that its own option fixes the
        threshold (display + health only; the calibrator keeps re-fitting)."""
        d = self._decisions.get(decision_id)
        if d is None:
            return
        try:
            d.override_t = None if t is None else float(t)
        except (TypeError, ValueError):
            d.override_t = None

    def last_move_id(self, decision_id: str) -> str | None:
        d = self._decisions.get(decision_id)
        if d is None or not d.refit_moves:
            return None
        return d.refit_moves[-1].get("id")

    def handle_action(self, action: str, now: datetime) -> bool:
        """``URA_TRAINING|<id>|accept|keep|off|set_from_steps`` and
        ``URA_TRAINING|<id>|undo|<move_id>`` (NM / buttons)."""
        if not isinstance(action, str) or not action.startswith(TRAINING_ACTION_PREFIX):
            return False
        parts = action[len(TRAINING_ACTION_PREFIX):].split("|")
        if len(parts) == 3:
            did, verb, move_id = parts
            if verb != "undo" or not move_id:
                return False
            return self.undo(did, move_id, now)
        if len(parts) != 2:
            return False
        did, verb = parts
        return {
            "accept": self.accept_offer, "keep": self.keep_training,
            "off": self.turn_off, "set_from_steps": self.set_from_steps,
        }.get(verb, lambda *_a: False)(did, now)

    # -------------------------------------------------------------- clock

    async def async_tick(self, now: datetime) -> None:
        """Hourly: accrue exposure, sweep labels, re-derive the LR table
        (the ONLY place ``table_version`` moves), C7, trip-wires."""
        if self._load_failed:
            return
        for did, d in self._decisions.items():
            if d.spec is None:
                continue
            if d.last_accrual is not None:
                dt_s = (now - d.last_accrual).total_seconds()
                dt_s = max(0.0, min(dt_s, 2 * CLOCK_INTERVAL_MIN * 60))
                d.exposure_months += dt_s / 86400.0 / DAYS_PER_MONTH
            d.last_accrual = now
            self._sweep_labels(d, now)
            table = self._derive_table(d)
            if table != d.lr_table:
                d.lr_table = table
                d.table_version += 1
            self.derive(did, now)
            self._tripwires(d, now)
        self._save()

    def _silence(self, d: _Decision, now: datetime) -> tuple[bool, bool]:
        """(no evaluations, no labels) for ZERO_FIRE_H, counted from the
        opt-in at the earliest (an opt-in after a quiet week is not silent)."""
        start = d.opted_in_at or d.point_set_at or d.registered_at
        lim = ZERO_FIRE_H * 3600

        def _quiet(last: datetime | None) -> bool:
            since = max([x for x in (last, start) if x is not None], default=None)
            return since is not None and (now - since).total_seconds() > lim

        return _quiet(d.last_eval_at), _quiet(d.last_label_at)

    def _tripwires(self, d: _Decision, now: datetime) -> None:
        # Plan §6: the silence pages fire only for an opted-in, acting
        # decision (an un-allowlisted decision never pages daily; the
        # dashboard still shows its silence).
        if d.point_t is not None and d.state in ACTING_STATES:
            no_eval, no_label = self._silence(d, now)
            if no_eval:
                self._page(f"zero_eval:{d.decision_id}", now,
                           f"Calibration silent: {d.decision_id}",
                           f"No evaluations for {d.decision_id} in {ZERO_FIRE_H} h. "
                           "The producer may be broken or not configured.")
            if no_label:
                self._page(f"zero_label:{d.decision_id}", now,
                           f"Calibration has no labels: {d.decision_id}",
                           f"No labels for {d.decision_id} in {ZERO_FIRE_H} h.")
            if REFIT_STEP <= 0 and d.drift:
                # Automatic re-fit off: the plain drift page is the only signal.
                n, expected, _ = self._drift(d, now)
                self._page(f"drift:{d.decision_id}", now,
                           f"False actions rising: {d.decision_id}",
                           f"{n} false groups in {DRIFT_WINDOW_DAYS} days "
                           f"(expected about {expected:.1f}).")
        acted = [ep for ep in d.episodes if ep.get("acted") and _dt(ep.get("acted_at"))
                 and (now - _dt(ep["acted_at"])).days < TRAINING_UNCONFIRMED_WINDOW_DAYS]
        if acted:
            share = sum(1 for ep in acted if ep.get("label") == UNCONFIRMED) / len(acted)
            if share > TRAINING_UNCONFIRMED_PAGE_SHARE:
                tgt = ", ".join(sorted({ep["target"] for ep in acted}))
                self._page(f"unconfirmed:{d.decision_id}", now,
                           "Set a confirm entity",
                           f"Set a confirm entity for {tgt}: most URA opens could "
                           "not be confirmed or refuted.")

    # --------------------------------------------------------------- NM

    def _page(self, key: str, now: datetime, title: str, message: str, *,
              actions: list[dict[str, Any]] | None = None, force: bool = False) -> None:
        day = now.date().isoformat()
        if not force and self._paged.get(key) == day:
            return
        self._paged[key] = day
        if self._notify is None:
            return
        try:
            res = self._notify(title=title, message=message, key=key, actions=actions)
            if hasattr(res, "__await__") and self._hass is not None:
                self._hass.async_create_task(res)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Decision calibration: page failed", exc_info=True)

    # ------------------------------------------------------------- result

    def _score(self, d: _Decision) -> float | None:
        """Plan §5.9: target / max(measured, target) x recall, 0-1; None
        until a hit exists (recall undefined)."""
        m = d.point_metrics or {}
        target = float(d.spec.target_false_per_month)
        if not m or target <= 0 or not any(
            ep.get("label") == HIT for ep in self._labelled(d)
        ):
            return None
        E = d.exposure_months
        measured = (m["k"] / E) if E > 0 else 0.0
        return round(target / max(measured, target) * float(m["recall"]), 4)

    def _health(self, d: _Decision, now: datetime | None) -> str:
        if d.point_t is None:
            return "not_opted_in"
        if d.state == OFF:
            return "off"
        if d.state not in ACTING_STATES:
            return d.state
        if now is not None and any(self._silence(d, now)):
            return "silent"
        if d.drift or d.point_t >= REFIT_CAP - 1e-9:
            return "drifting"
        if d.override_t is not None:
            return "overridden"
        m = d.point_metrics or {}
        if m:
            E = d.exposure_months
            measured = (m["k"] / E) if E > 0 else 0.0
            has_hit = any(ep.get("label") == HIT for ep in self._labelled(d))
            if measured > float(d.spec.target_false_per_month) or (
                has_hit and m["recall"] < TRAINING_MIN_RECALL
            ):
                return "watch"
        return "ok"

    def _setup_view(self, d: _Decision, now: datetime | None) -> dict[str, Any]:
        spec = d.spec
        out: dict[str, Any] = {"setup_steps": {}, "setup_complete": None,
                               "setup_deadline": None, "days_since_opt_in": None,
                               "steps_per_day": None, "setup_eta": None}
        start = d.opted_in_at
        if start is not None:
            out["setup_deadline"] = (start + timedelta(days=SETUP_MAX_DAYS)).isoformat()
            if now is not None:
                out["days_since_opt_in"] = round((now - start).total_seconds() / 86400.0, 3)
        if not spec.setup_steps:
            return out
        subjects = self._subjects(d)
        steps: dict[str, Any] = {}
        done = total = 0
        for step in spec.setup_steps:
            rec = d.setup_steps.get(step.id) or {}
            steps[step.id] = {
                s: {"done": bool((rec.get(s) or {}).get("done")),
                    "top_score": (rec.get(s) or {}).get("top_score")}
                for s in subjects
            }
            total += len(subjects)
            done += sum(1 for v in steps[step.id].values() if v["done"])
        out["setup_steps"] = steps
        out["setup_complete"] = bool(subjects) and (done == total or d.guided_applied)
        days = out["days_since_opt_in"]
        if days is not None and days > 0:
            rate = done / days
            out["steps_per_day"] = round(rate, 3)
            if total > done and rate > 0 and now is not None:
                out["setup_eta"] = (now + timedelta(days=(total - done) / rate)).isoformat()
        return out

    def result(self, decision_id: str) -> CalibrationResult:
        """C8. Anything but a registered, loaded decision = ``unavailable``."""
        d = self._decisions.get(decision_id)
        if self._load_failed or d is None or d.spec is None:
            return CalibrationResult(state=UNAVAILABLE)
        counts = {HIT: set(), FALSE: set()}
        n = {OUT_OF_SCOPE: 0, UNLABELABLE: 0, UNCONFIRMED: 0}
        for ep in d.episodes:
            lab = ep.get("label")
            if lab in counts:
                counts[lab].add(ep.get("group") or ep["id"])
            elif lab in n:
                n[lab] += 1
        m = d.last_metrics or {}
        threshold = d.point_t if d.state in ACTING_STATES else None
        if threshold is not None and float(d.spec.target_false_per_month) <= 0:
            threshold = None  # INV-S1 exit 4: target <= 0 never hands out a threshold
        state = d.state
        if state in ACTING_STATES and threshold is None:
            state = TRAINING
        reg = d.registered_at
        now = d.last_accrual
        setup = self._setup_view(d, now)
        return CalibrationResult(
            state=state,
            threshold=threshold,
            lr_table=dict(d.lr_table) if d.lr_table else None,
            table_version=d.table_version or None,
            p_meets_target=m.get("p_meets"),
            p_local=m.get("p_local"),
            false_per_month_ucb95=m.get("ucb95"),
            recall_at_threshold=m.get("recall"),
            recall_by_subject=dict(m.get("recall_by_subject") or {}),
            hits=len(counts[HIT]), falses=len(counts[FALSE]),
            misses=len(d.misses), out_of_scope=n[OUT_OF_SCOPE],
            unlabelable=n[UNLABELABLE], unconfirmed=n[UNCONFIRMED],
            days=round(((d.last_accrual or reg) - reg).total_seconds() / 86400.0, 3)
            if reg and (d.last_accrual or reg) else 0.0,
            exposure_months=round(d.exposure_months, 4),
            blocked_by=list(d.blocked_by),
            declined_offer=d.offer,
            basis=d.basis,
            point_t=d.point_t,
            point_set_at=_iso(d.point_set_at),
            refit_moves=[dict(x) for x in d.refit_moves[-REFIT_MOVES_SHOWN:]],
            overridden_by_consumer=d.override_t is not None,
            override_t=d.override_t,
            score=self._score(d),
            health=self._health(d, now),
            **setup,
        )

    def snapshot(self) -> dict[str, Any]:
        """Display (sensor attributes), capped: no episodes, last
        REFIT_MOVES_SHOWN moves; over RECORDER_ATTR_BUDGET_B the per-person
        step detail and the moves stay in the Store only."""
        out = {}
        for did in self._decisions:
            if self._decisions[did].spec is None:
                continue  # INV-S5: an unregistered decision has no attribute
            r = self.result(did).as_dict()
            r.pop("lr_table", None)
            out[did] = r
        try:
            size = len(json.dumps(out, default=str))
        except (TypeError, ValueError):
            size = RECORDER_ATTR_BUDGET_B + 1
        if size > RECORDER_ATTR_BUDGET_B:
            for r in out.values():
                r["setup_steps"] = {k: len(v) for k, v in (r.get("setup_steps") or {}).items()}
                r["refit_moves"] = r["refit_moves"][-1:]
                r["recall_by_subject"] = {}
                r["detail_in_store_only"] = True
        return out

    def training_count(self) -> int:
        return sum(1 for did in self._decisions
                   if self.result(did).state == TRAINING)
