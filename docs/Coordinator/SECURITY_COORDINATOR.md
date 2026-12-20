# SECURITY COORDINATOR DESIGN

**Version:** 1.0  
**Status:** Design Complete  
**Last Updated:** 2026-01-24  
**Scope:** Intrusion detection, access control, anomaly monitoring

---

## TABLE OF CONTENTS

1. [Overview](#1-overview)
2. [Armed States](#2-armed-states)
3. [Entry Point Monitoring](#3-entry-point-monitoring)
4. [Sanctioned vs Unsanctioned Entry](#4-sanctioned-vs-unsanctioned-entry)
5. [Anomaly Detection](#5-anomaly-detection)
6. [Response Actions](#6-response-actions)
7. [Notification Strategy](#7-notification-strategy)
8. [House State Integration](#8-house-state-integration)
9. [Implementation](#9-implementation)
10. [Sensors & Entities](#10-sensors--entities)
11. [Diagnostics](#11-diagnostics)

---

## 1. OVERVIEW

### Purpose

The Security Coordinator **detects and responds to anomalous human activity**:
- Unauthorized entry
- Unexpected presence
- Suspicious patterns
- Access control

### Design Principles

| Principle | Description |
|-----------|-------------|
| **Know Who's Home** | Leverages Census for occupancy awareness |
| **Sanctioned Entry** | Distinguishes expected from unexpected |
| **Graduated Response** | Response matches threat level |
| **Multi-Signal** | Combines sensors, cameras, patterns |
| **No False Comfort** | Better to alert than miss |

### What Security Monitors

```
SECURITY COORDINATOR SCOPE
├── Entry Points
│   ├── Doors (front, back, garage)
│   ├── Windows (if monitored)
│   └── Garage doors
│
├── Motion Detection
│   ├── Interior motion sensors
│   ├── Exterior motion sensors
│   └── Camera person detection (Frigate)
│
├── Presence Awareness
│   ├── Census (who's in which room)
│   ├── Known vs unknown persons
│   └── Expected arrivals (geofence)
│
└── Patterns
    ├── Normal entry times
    ├── Expected behaviors
    └── Anomaly detection
```

### What Security Does NOT Monitor

| Not This | That's This |
|----------|-------------|
| Environmental hazards | Safety Coordinator |
| House state inference | Presence Coordinator |
| Comfort settings | Comfort Coordinator |

---

## 2. ARMED STATES

### State Definitions

```python
class ArmedState(Enum):
    """Security armed states."""
    
    DISARMED = "disarmed"
    # No monitoring active
    # Used when: Family home and awake
    # Monitors: Nothing actively
    
    HOME = "home"
    # Perimeter monitoring only
    # Used when: Family home, sleeping or evening
    # Monitors: Entry points (doors, windows, garage)
    # Ignores: Interior motion
    
    AWAY = "away"
    # Full monitoring
    # Used when: Nobody home
    # Monitors: All entry points + interior motion
    
    VACATION = "vacation"
    # Enhanced monitoring
    # Used when: Extended away
    # Monitors: Everything + extra logging + patterns
```

### State Transition Rules

```python
# Armed state follows House State but can be manually overridden

HOUSE_STATE_TO_ARMED = {
    HouseState.AWAY: ArmedState.AWAY,
    HouseState.ARRIVING: ArmedState.DISARMED,  # Disarm for arrival (auto-follow, off by default;
                                               # unchanged by LOCK-RELEASE-ON-ARRIVING, parked
                                               # sibling plan §13: body-only ARRIVING still disarms
                                               # if auto-follow is ever turned on)
    HouseState.HOME_DAY: ArmedState.DISARMED,
    HouseState.HOME_EVENING: ArmedState.HOME,   # Perimeter only
    HouseState.HOME_NIGHT: ArmedState.HOME,
    HouseState.SLEEP: ArmedState.HOME,          # Full home arm
    HouseState.WAKING: ArmedState.DISARMED,
    HouseState.GUEST: ArmedState.HOME,          # Modified - guest areas OK
    HouseState.VACATION: ArmedState.VACATION,
    HouseState.EMERGENCY: ArmedState.DISARMED,  # Safety takes over
}
```

---

## 3. ENTRY POINT MONITORING

### Entry Point Types

```python
@dataclass
class EntryPoint:
    """Monitored entry point."""
    
    entity_id: str
    name: str
    type: str              # "door", "window", "garage"
    location: str          # "front", "back", "garage", "side"
    is_perimeter: bool     # True = monitored in HOME mode
    is_primary: bool       # True = normal entry point


# Example configuration
ENTRY_POINTS = [
    EntryPoint("binary_sensor.front_door", "Front Door", "door", "front", True, True),
    EntryPoint("binary_sensor.back_door", "Back Door", "door", "back", True, True),
    EntryPoint("binary_sensor.garage_entry", "Garage Entry", "door", "garage", True, True),
    EntryPoint("cover.garage_door", "Garage Door", "garage", "garage", True, True),
    EntryPoint("binary_sensor.master_window", "Master Window", "window", "side", True, False),
    # etc.
]
```

### Entry Event Processing

```python
@dataclass
class EntryEvent:
    """Detected entry event."""
    
    timestamp: datetime
    entry_point: EntryPoint
    event_type: str         # "opened", "closed", "unlocked"
    person_detected: bool   # Camera/motion confirmed
    person_id: str | None   # If identified by Census
    
    
class EntryProcessor:
    """Process entry events and determine response."""
    
    async def process(
        self, 
        event: EntryEvent, 
        armed_state: ArmedState,
        census: CensusData,
    ) -> SecurityVerdict:
        
        # DISARMED: Log only
        if armed_state == ArmedState.DISARMED:
            return SecurityVerdict.LOG_ONLY
        
        # Check if entry is sanctioned
        verdict = await self._evaluate_entry(event, armed_state, census)
        
        return verdict
    
    async def _evaluate_entry(
        self,
        event: EntryEvent,
        armed_state: ArmedState,
        census: CensusData,
    ) -> SecurityVerdict:
        
        # HOME mode: Only perimeter matters
        if armed_state == ArmedState.HOME:
            if not event.entry_point.is_perimeter:
                return SecurityVerdict.LOG_ONLY
        
        # Check if person is known
        if event.person_id and event.person_id in census.known_persons:
            return SecurityVerdict.SANCTIONED
        
        # Check expected arrivals (geofence approaching)
        if event.person_id in self._expected_arrivals:
            return SecurityVerdict.SANCTIONED
        
        # Unknown entry while armed
        if armed_state == ArmedState.AWAY:
            return SecurityVerdict.ALERT
        
        if armed_state == ArmedState.VACATION:
            return SecurityVerdict.ALERT_HIGH
        
        # HOME mode perimeter breach
        if armed_state == ArmedState.HOME:
            return SecurityVerdict.INVESTIGATE
        
        return SecurityVerdict.LOG_ONLY
```

---

## 4. SANCTIONED VS UNSANCTIONED ENTRY

### Core Concept

```
SANCTIONED ENTRY
├── Known person (in Census) arrives
├── Expected arrival (geofence approaching)
├── Scheduled entry (cleaning service, etc.)
└── Manual authorization ("Guest arriving")

UNSANCTIONED ENTRY
├── Unknown person detected
├── Entry while nobody expected
├── Entry through unusual point
└── Entry at unusual time
```

### Verdict Types

```python
class SecurityVerdict(Enum):
    """Result of entry evaluation."""
    
    SANCTIONED = "sanctioned"
    # Entry is expected and authorized
    # Action: Log, no alert
    
    LOG_ONLY = "log_only"
    # Entry recorded but not evaluated (disarmed)
    # Action: Log only
    
    INVESTIGATE = "investigate"
    # Unusual but not clearly threatening
    # Action: Log, minor alert, watch for follow-up
    
    NOTIFY = "notify"
    # Unexpected but known person
    # Action: Notify owner, don't alarm
    
    ALERT = "alert"
    # Unsanctioned entry, potential intrusion
    # Action: Full alert, security lighting
    
    ALERT_HIGH = "alert_high"
    # High-confidence intrusion (vacation mode)
    # Action: Maximum response
```

### Sanctioning Logic

```python
class SanctionChecker:
    """Determine if entry is sanctioned."""
    
    def __init__(self):
        self._expected_arrivals: set[str] = set()
        self._scheduled_entries: list[ScheduledEntry] = []
        self._temporary_guests: dict[str, datetime] = {}
    
    def is_sanctioned(
        self,
        person_id: str | None,
        entry_point: EntryPoint,
        timestamp: datetime,
        census: CensusData,
    ) -> tuple[bool, str]:
        """
        Check if entry is sanctioned.
        
        Returns: (is_sanctioned, reason)
        """
        
        # Known family member
        if person_id in census.known_persons:
            return True, f"Known person: {person_id}"
        
        # Expected arrival (approaching via geofence)
        if person_id in self._expected_arrivals:
            return True, f"Expected arrival: {person_id}"
        
        # Temporary guest
        if person_id in self._temporary_guests:
            if datetime.now() < self._temporary_guests[person_id]:
                return True, f"Authorized guest: {person_id}"
        
        # Scheduled entry
        for entry in self._scheduled_entries:
            if entry.matches(entry_point, timestamp):
                return True, f"Scheduled: {entry.description}"
        
        # Not sanctioned
        return False, "Unknown/unexpected entry"
    
    def add_expected_arrival(self, person_id: str) -> None:
        """Add expected arrival (from geofence)."""
        self._expected_arrivals.add(person_id)
    
    def add_temporary_guest(
        self, 
        person_id: str, 
        until: datetime
    ) -> None:
        """Authorize temporary guest."""
        self._temporary_guests[person_id] = until
```

---

## 5. ANOMALY DETECTION

### Anomaly Types

```python
class AnomalyType(Enum):
    """Types of security anomalies."""
    
    UNUSUAL_TIME = "unusual_time"
    # Entry at unexpected time (3am when usually 6pm)
    
    UNUSUAL_POINT = "unusual_point"
    # Entry through window instead of door
    
    MOTION_NO_ENTRY = "motion_no_entry"
    # Interior motion without entry event
    
    CAMERA_UNKNOWN = "camera_unknown"
    # Camera sees person, Census doesn't recognize
    
    MULTIPLE_FAILURES = "multiple_failures"
    # Multiple lock/entry attempts
    
    PATTERN_BREAK = "pattern_break"
    # Behavior doesn't match normal patterns
```

### Pattern Learning

```python
class SecurityPatternLearner:
    """Learn normal patterns to detect anomalies."""
    
    def __init__(self):
        self._entry_patterns: dict[str, list[int]] = {}  # person -> [hours]
        self._entry_point_patterns: dict[str, Counter] = {}
    
    def record_entry(
        self,
        person_id: str,
        entry_point: str,
        timestamp: datetime,
    ) -> None:
        """Record entry for pattern learning."""
        
        # Track typical entry hours
        if person_id not in self._entry_patterns:
            self._entry_patterns[person_id] = []
        self._entry_patterns[person_id].append(timestamp.hour)
        
        # Track typical entry points
        if person_id not in self._entry_point_patterns:
            self._entry_point_patterns[person_id] = Counter()
        self._entry_point_patterns[person_id][entry_point] += 1
    
    def is_unusual_time(
        self, 
        person_id: str, 
        hour: int
    ) -> tuple[bool, float]:
        """Check if entry time is unusual for this person."""
        
        patterns = self._entry_patterns.get(person_id, [])
        if len(patterns) < 10:
            return False, 0.0  # Not enough data
        
        # Calculate how unusual this hour is
        hour_counts = Counter(patterns)
        total = sum(hour_counts.values())
        this_hour_freq = hour_counts.get(hour, 0) / total
        
        # Very unusual if < 5% of entries at this hour
        is_unusual = this_hour_freq < 0.05
        anomaly_score = 1.0 - this_hour_freq
        
        return is_unusual, anomaly_score
```

---

## 6. RESPONSE ACTIONS

### Response Matrix

| Verdict | Armed State | Actions |
|---------|-------------|---------|
| ALERT_HIGH | VACATION | All lights, all notifications, camera recording |
| ALERT | AWAY | Security lights, full notifications, camera recording |
| INVESTIGATE | HOME | Entry lights, notification to owner |
| NOTIFY | Any | Notification only |
| SANCTIONED | Any | Log only |

### Response Implementation

```python
class SecurityResponseGenerator:
    """Generate responses to security events."""
    
    async def generate(
        self,
        verdict: SecurityVerdict,
        event: EntryEvent,
        armed_state: ArmedState,
    ) -> SecurityResponse:
        
        actions = []
        notifications = []
        
        if verdict == SecurityVerdict.ALERT_HIGH:
            # Maximum response
            actions.extend([
                self._all_lights_on(),
                self._security_lights_flash(),
                self._camera_record(event.entry_point),
                self._lock_other_doors(),
            ])
            notifications.append(self._alert_notification(event, Severity.HIGH))
            
        elif verdict == SecurityVerdict.ALERT:
            # Standard intrusion response
            actions.extend([
                self._security_lights_on(event.entry_point),
                self._camera_record(event.entry_point),
            ])
            notifications.append(self._alert_notification(event, Severity.HIGH))
            
        elif verdict == SecurityVerdict.INVESTIGATE:
            # Minor response, investigate
            actions.append(self._entry_lights_on(event.entry_point))
            notifications.append(self._investigate_notification(event))
            
        elif verdict == SecurityVerdict.NOTIFY:
            # Just notify
            notifications.append(self._info_notification(event))
        
        return SecurityResponse(
            verdict=verdict,
            event=event,
            actions=actions,
            notifications=notifications,
        )
    
    def _security_lights_flash(self) -> CoordinatorAction:
        """Flash security lights red."""
        return NotificationAction(
            coordinator="security",
            action_type="security_lights",
            severity=Severity.HIGH,
            confidence=0.90,
            reason="Intruder alert - flashing lights",
            channels=["lights"],
            message="intruder",  # Light pattern name
        )
    
    def _camera_record(self, entry_point: EntryPoint) -> CoordinatorAction:
        """Trigger camera recording."""
        # Affordance for Frigate/UniFi Protect
        return ServiceCallAction(
            coordinator="security",
            action_type="camera_record",
            severity=Severity.HIGH,
            confidence=0.90,
            reason=f"Recording at {entry_point.name}",
            domain="camera",
            service="record",
            service_data={
                "entity_id": self._get_camera_for_entry(entry_point),
                "duration": 60,
            },
        )
```

---

## 7. NOTIFICATION STRATEGY

### Channel Selection

| Verdict | Channels | Repeat |
|---------|----------|--------|
| ALERT_HIGH | iMessage + Speaker + Lights | Every 30s until acknowledged |
| ALERT | iMessage + Speaker + Lights | Every 2min until acknowledged |
| INVESTIGATE | iMessage + Entry Light | Once |
| NOTIFY | iMessage | Once |

### Light Patterns for Security

```python
SECURITY_LIGHT_PATTERNS = {
    "intruder": {
        "color": (255, 0, 0),    # Red
        "effect": "flash",
        "interval_ms": 500,
        "duration_seconds": 60,
    },
    "armed": {
        "color": (255, 0, 0),
        "brightness": 50,
        "effect": "solid",
        "lights": ["light.entry_hall"],  # Entry lights only
    },
    "investigate": {
        "color": (255, 255, 0),  # Yellow
        "effect": "pulse",
        "duration_seconds": 30,
    },
}
```

---

## 7b. LOCK REGIME VS ARMING (GARAGE-REMOTE-LOCKOUT-SCHEDULE-1 Phase 1, shipped v5.108.1)

Arming (ArmedState, auto-follow, sanction checker, alerts) and the **lock regime** (what is
locked) are separate. `domain_coordinators/security_lock_regime.py` `LockRegimeController`,
owned by SC (`SecurityCoordinator.lock_regime`), owns one policy: the two opener "remote
lockout" locks (`security_lockout_entities`, never in `security_lock_entities`; the options
step rejects overlap). It never touches ArmedState and never goes through `evaluate()`.

- **Engage** (direct `lock.lock`, regime-owned): SLEEP or VACATION edge; GUEST inside the CM
  sleep window with switch *Garage Lockout On Guest Nights* ON (default ON, operator Q-G1), on
  the GUEST edge or at `sleep_start_hour` by a regime clock. Edge-only: edges in the first
  `GARAGE_LOCKOUT_BOOT_RECHECK_S` (120 s) after setup only rebuild `reason`; the kill switch
  OFF → ON never catches up. Each lockout's whole engage predicate (kill switch, SC alive,
  release generation, no release in flight, house state, re-engage row, lockout `unlocked`) is
  evaluated synchronously immediately before its own call, with no `await` between. Under SC
  observation mode an engage is logged `would_engage` and not issued.
- **Release** (direct `lock.unlock` + read-back at 20 s, one retry, then HIGH NM): wake,
  HOME_* / ARRIVING only on an operator trigger (`override_set` / `override_clear`, see below), morning backstop (`sleep_end_hour` +
  `garage_lockout_morning_backstop_min`, never for VACATION), any resident arrival (person →
  `home`, `SIGNAL_PERSON_ARRIVING`, proximity distance crossing inside
  `garage_lockout_approach_radius_m`, optional approach zone), critical smoke/fire/CO with
  egress unlock configured, kill switch ON → OFF, and SC teardown when the LIVE CM entry says SC
  should not run (the Enabled switch's real disable path). **Release is never suppressed by SC
  observation mode.** A release also unlocks a lockout whose `lock.lock` is still in flight.
- **House edges never release on their own (HOUSE-STATE-FIRST-PRINCIPLES-1 step 1a D4, shipped
  v5.108.19; plan `docs/planning/PLANNING_house_state_axes_step1.md` rev 3, INV-LOCK).**
  HOME_* and ARRIVING are body evidence (census or any zone occupied), not identity. While an episode is open
  (reason != `none`) a HOME_* / ARRIVING edge (or the boot recheck reading one) releases ONLY when its trigger is in
  `LOCK_HOUSE_RELEASE_OPERATOR_TRIGGERS` (`override_set`, `override_clear`; rung 1); otherwise it records
  `house_edge_ignored` (count `lock_regime_house_edges_ignored`) and keeps the reason, backstop, re-engage timer and
  manual-unlock memory. The decision is `_edge_decision(new_state, reason, operator)` alone; no episode flag holds it.
  The LOCK-RELEASE-ON-ARRIVING taint (`garage_arrival_taint`, `arriving_hold`) is retired. Releases that remain: the
  resident's own person edge / approach zone / proximity / `SIGNAL_PERSON_ARRIVING`, WAKING (sleep-like reasons), the
  morning backstop (sleep-like reasons), an operator-trigger house edge, hazard, kill switch, SC disable. Sleep-like
  episodes therefore end by WAKING or the backstop; VACATION episodes by a resident arrival or the operator. With reason
  `none` every house edge does nothing (an operator ARRIVING / HOME_* no longer unlocks a hand-locked lockout). The boot
  recheck no longer releases a `boot_unknown` lock found in an awake house (the backstop does). A restored override
  re-emitted at boot settle uses `override_set`, so it counts as an operator act (known, accepted).
  **Page flag `_episode_saw_empty`** (Store `garage_episode_saw_empty`; a legacy `garage_arrival_taint: True` loads as
  True): set when, with reason != `none`, a live house edge has `away` / `vacation` / `arriving` on its old OR new side
  (not gated on operator), or a boot rebuild / boot recheck reads `away` / `arriving`; cleared at every episode
  boundary (`_end_episode_flags`: any engage, a boot SLEEP/VACATION rebuild, every `reason = none` write). It only
  pages (D4b and the boot gap page below); it never holds or releases. Snapshot `lock_regime_episode_saw_empty`.
  **Trip-wire (D3):** if a `house_state:*` or `boot_recheck` release ever writes an unlock without an operator trigger
  (WAKING exempt), one NM HIGH `hazard_type = lock_release_uncorroborated`
  (`location = garage_lockout:house_state`) names the trigger, the episode reason and the last four house-state
  edges. It observes, never blocks; steady state is zero. Kill switch `LOCK_RELEASE_UNCORROBORATED_TRIPWIRE_ENABLED`
  (rung 1). Counter `lock_regime_uncorroborated_releases`.
  **Still-locked trip-wire (D4):** `LOCK_RELEASE_ARRIVAL_STILL_LOCKED_S` (90 s, rung 1, 0 = off) after a resident's S1
  person release call (anchored after the suspicious-arrival hold), each lockout still reading exactly `locked` pages
  one NM HIGH `lockout_locked_after_arrival` (`location = garage_lockout:still_locked:<lock>`), unless the regime
  locked again since (`engage_seq`), a `lockout_release_failed` NM for that lock was sent since the release, a re-lock
  of that lock was OBSERVED after the arrival (an `unlocked` / `locking` / `open` / `opening` -> `locked` event; an
  `unavailable` -> `locked` return is not one, code-review fix-up A-1 / B-H1 / D-M1), or that lock was already paged
  in this engage episode. A lockout reading `unavailable` / `unknown` at the check is re-checked once after the same
  window and then paged ("unreadable") unless it reads unlocked. One pending check per person; a later edge in the
  same engage episode never postpones it (B-L1). D4b: a resident `unknown/unavailable -> home` edge rejected by the really-away rule (departure never seen),
  in an engaged episode that saw an empty house (`_episode_saw_empty`) or while the house reads away/arriving, records `arrival_uncounted` and pages
  `lockout_locked_resident_uncounted_return` on the same check (a page, not a release; kill switch
  `LOCK_RELEASE_UNCOUNTED_RETURN_PAGE_ENABLED`, True; D0 measured 0 false pages/week). Pending checks are not
  persisted. Counters `lock_regime_still_locked_pages`, `lock_regime_uncounted_returns`.
  **Boot gap-return page (fix-up D-L2):** at the boot recheck (decision `house_edge_ignored` or `no_change`), when
  the restart restored the house `away` / `arriving` OR the episode saw an empty house (step 1a delta M3), the episode
  is still held, a resident reads `home` and a lockout still reads `locked` (no unlock in
  flight, no failure or still-locked page already sent), one NM HIGH `lockout_locked_boot_gap_return` per lock; never a
  release. Kill switch `LOCK_RELEASE_BOOT_GAP_RETURN_PAGE_ENABLED` (rung 1, True).
  **Engage reason persisted (fix-up D-H1):** Store key `garage_reason` (every change of `reason`). A restart with a
  lockout locked and the house not `sleep` / `vacation` rebuilds the stored reason instead of `boot_unknown`, so a
  VACATION lock is not released by the daytime boot backstop after the house left VACATION.
- **Residents:** every `person.*` minus `security_lockout_excluded_persons`, tracked live
  (added/removed domain trackers) and persisted in Store
  `universal_room_automation.lock_regime_residents`.
- **Re-engage** after an arrival at night: `garage_lockout_reengage_delay_s` (900 s) later,
  only if both doors are closed, the house still reads SLEEP (or GUEST for a guest night),
  it is still inside the sleep window and every releasing resident is settled (home, or back
  beyond the radius); abandoned after `GARAGE_LOCKOUT_REENGAGE_MAX_WAIT_S` (3600 s).
- **Optimizer:** `_check_safety_denylist` disallows any SC-owned cover (configured garage list
  first, then garage/gate device class) at every level; `honor_optimizer_intent` also vetoes.
- **Diagnostics:** `lock_regime_garage_lockout_{enabled,reason,last_action,reengage_at,missing_residents}`
  on the Security armed-state sensor.
- **Residuals:** HA down at night (no URA release possible); integration disabled/deleted
  (teardown reads "should run", no release); Presence observation ON (no edges); first 120 s
  after a restart (edges do not engage); SC observation ON is not "zero writes" for releases.

### 7c. Never-auto-lock locks + the away lock (SC-LOCK-SWEEP-EXCLUDE-1 + SC-LOCK-REGIME-DOOR-LOCKS-1, shipped)

Plan: `docs/planning/PLANNING_sc_lock_exclude_and_door_regime.md` rev 3.

- **Never auto-lock** (`security_lock_sweep_exclude`, options flow, read live, a subset of
  `security_lock_entities`): the periodic lock sweep (`_evaluate_lock_check`) and lockdown
  (`_generate_lockdown_actions`, both callers) skip these locks, and the garage engage predicate
  refuses one (`why=excluded`, legacy overlap guard). They still show in `doors` (note
  "not auto-locked"; `unlocked` is not a problem, `jammed` / offline is), stay on the
  offline-lock notice, and are still unlocked by the hazard egress path. The aggregator counts
  them as `locks_excluded`, not in `locks_total/locked/unlocked/jammed`, so they never block
  ARMED and never raise the optimizer SECURITY_POSTURE finding; compliance drops them by key.
  `sensor.ura_security_last_lock_sweep` attr `excluded` lists those seen per sweep.
- **Away lock** (lock-regime policy 2, switch *Away Lock*, default OFF): locks every
  `security_away_lock_entities` lock (must also be never-auto-lock, and never a lockout) once
  EVERY `security_away_lock_persons` person reads exactly `not_home` (named zones are not away)
  for `SECURITY_AWAY_LOCK_ENGAGE_DWELL_S` (300 s), measured from persisted per-person
  `not_home` stamps (never `person.last_changed`). One attempt per all-away formation: if the
  read-back (20 s) does not see `locked` (passage mode), one LOW advisory and no ownership.
  Release (direct unlock + read-back + one retry + HIGH NM, never suppressed by observation or
  either switch) whenever a listed person reads `home` (any reading, a restored state and a
  short blip included: no blip gate on the release side; also at the boot recheck for a person
  who got home while HA was down), on P2 (arriving signal, 15-min really-away gate), on a
  critical hazard, the switch going OFF, or SC disable. It only unlocks locks it owns or has an
  engage in flight for; a human unlock drops ownership; a lock that is unavailable at release
  stays owned (retried by the next release); `jammed` / `locking` / `unlocking` get an unlock
  attempt. A release during an engage loop stops the loop (release epoch), and cfg is re-read
  per lock. It never touches the garage policy's `reason` / `release_gen` / backstop /
  re-engage. Boot: replayed edges never arm; the 120 s boot recheck arms the remaining dwell.
  Store `universal_room_automation.lock_regime_residents` carries `residents`,
  `away_lock_owned`, `away_not_home_since`, `away_lock_inflight` (an engage whose read-back was
  lost to a restart; owned at setup unless it reads `unlocked`) and `away_attempted_marker`
  (the outing an attempt belonged to, so a restart mid-outing neither re-locks nor re-notifies).
  Teardown flushes the Store. Diagnostics:
  `lock_regime_away_lock_{enabled,owned,last_action,pending_engage_at}`.
- **Accepted residual (review B6):** a live edit of `security_away_lock_persons` is not
  re-evaluated. A person added while already `not_home` has no since-stamp until their next
  state change, so nothing engages until then; removing the last at-home person does not
  re-arm either. Same shape as "OFF -> ON never catches up".
- **Accepted redundant defences (review C G12/G13, not separately mutation-anchored):** the
  away release's own dwell cancel and save (the attempted latch + the per-ownership saves
  cover them), its no-target early return, the re-arm kill-switch / entities gate (the engage
  predicate re-checks both), and `_clear_attempted`'s save (always paired with the stamp-pop
  save). Each is backed by a tested layer; removing one alone cannot cause a wrong lock write.

### 7d. Garage command helper, empty-garage close, departure close (GARAGE-ARRIVE-DEPART-AUTO-1 D1/D2)

Plan `docs/planning/PLANNING_garage_arrive_depart.md` rev 2 (+ operator amendment 2026-12-20).
`domain_coordinators/security_garage_auto.py` `GarageAutoController` (built in SC `async_setup`) is the ONE
place a URA garage command is issued (`_issue_garage_command`). The periodic sweep and the lockdown no
longer put `cover.close_cover` in the CM action batch: they queue `(door, reason, alert)` on
`SecurityCoordinator._pending_garage_closes`, and `evaluate()` drains the queue through the helper AFTER
the observation gate (observation mode logs `would close`, sends nothing). The helper applies, with no
`await` between the last check and the call:
- **INV-G6:** the cover's registry `platform` must be in `GARAGE_DISCRETE_COMMAND_PLATFORMS`
  (`esphome` today, verified from HA `components/esphome/cover.py`: close = `cover_command(position=0.0)`),
  and the door must read `open`/`closed` (unknown/unavailable or stuck in travel > `GARAGE_TRAVEL_MAX_S`
  = refused + NM once per door per day). A door on another platform is never commanded, sweep included.
- **INV-G4:** per-door in-flight lock; no second command within `GARAGE_CLOSE_READBACK_S`.
- **INV-G3** (skipped only for a security-alert lockdown; both lockdown callers are alerts): the garage
  room's inputs (room entries whose `area_id` is the door's registry area; motion / presence / occupancy
  lists + room-camera person legs) must be available, not quarantined (`input_room_quarantined`, error =
  quarantined), off for `GARAGE_CLOSE_CLEAR_S`; the room's fused occupancy off; a garage with no
  still-capable input waits `GARAGE_EMPTY_CLOSE_MIN_MOTION_ONLY`; room-camera vehicle legs clear for
  `GARAGE_VEHICLE_CLEAR_S`; no manual-open hold-off (`GARAGE_MANUAL_OPEN_HOLDOFF_MIN`).
- Seam C4 ledger note (local ring + `decision_calibrator` when loaded) BEFORE the service call, which
  carries `context=ura_write_context()`.

The sweep pre-checks INV-G3 and spends no retry on a held door (`_last_lock_sweep["garage_held"]`).
D1 (tick every `GARAGE_AUTO_TICK_S`): an open door, clear, whose activity anchor (door change and every
input change) is older than `GARAGE_EMPTY_CLOSE_MIN` (or the motion-only dwell) closes, reason
`empty_garage`; a garage with no resolved room is inert. D2: a `home -> not_home` person edge held
`GARAGE_DEPART_EDGE_HOLD_S` (a return cancels), not a stale source (`arrival_edges.stale_source_departure`),
binds to doors opened within `GARAGE_DEPART_BIND_S` before the edge; after `GARAGE_DEPART_CLOSE_S` the
bound door closes, reason `departure`, retried on the tick while a vehicle/occupancy blocker clears. The
bound departure skips a MANUAL hold-off only (the leaver's own open). Kill: `switch.ura_security_garage_auto_close`
(D1 and D2 only; the sweep and lockdown keep closing through the helper).
Room rules: the executor blocks `cover` / `button` / `switch` entities on the same registry device as a
configured or garage-class cover; room cover automation uses the configured-first guard.

## 8. HOUSE STATE INTEGRATION

### Automatic Armed State

```python
async def _on_house_state_changed(self, data: dict) -> None:
    """React to house state changes."""
    
    new_house_state = data["state"]
    recommended_armed = HOUSE_STATE_TO_ARMED.get(new_house_state)
    
    if recommended_armed and not self._manual_override:
        await self._set_armed_state(recommended_armed)
        
        _LOGGER.info(
            f"Armed state auto-changed to {recommended_armed.value} "
            f"(house state: {new_house_state.name})"
        )
```

### Entry Path Disarming

```python
async def _prepare_for_arrival(self, person_id: str) -> None:
    """Prepare for expected arrival."""
    
    # Add to expected arrivals
    self._sanction_checker.add_expected_arrival(person_id)
    
    # If AWAY, prepare to disarm entry path
    if self._armed_state == ArmedState.AWAY:
        # Don't fully disarm yet, but suppress alerts for this person
        self._arrival_pending = person_id
        
        _LOGGER.info(f"Preparing for arrival: {person_id}")
```

---

## 9. IMPLEMENTATION

```python
class SecurityCoordinator(BaseCoordinator):
    """Intrusion detection and access control."""
    
    COORDINATOR_ID = "security"
    PRIORITY = 80
    
    def __init__(self, hass: HomeAssistant, manager: CoordinatorManager):
        super().__init__(hass, manager)
        
        self._armed_state = ArmedState.DISARMED
        self._manual_override = False
        self._entry_processor = EntryProcessor()
        self._sanction_checker = SanctionChecker()
        self._pattern_learner = SecurityPatternLearner()
        self._response_generator = SecurityResponseGenerator()
    
    async def async_setup(self) -> None:
        """Setup security coordinator."""
        
        # Subscribe to house state changes
        async_dispatcher_connect(
            self.hass,
            SIGNAL_HOUSE_STATE_CHANGED,
            self._on_house_state_changed,
        )
        
        # Register entry point triggers
        for entry_point in ENTRY_POINTS:
            self.register_state_trigger(
                entity_id=entry_point.entity_id,
                intent_type="entry_event",
            )
        
        # Register motion sensor triggers
        for motion_sensor in self._motion_sensors:
            self.register_state_trigger(
                entity_id=motion_sensor,
                intent_type="motion_event",
                condition=lambda old, new: new.state == "on",
            )
    
    async def evaluate(
        self,
        intents: list[Intent],
        context: CoordinatorContext,
    ) -> list[CoordinatorAction]:
        
        actions = []
        
        for intent in intents:
            if intent.type == "entry_event":
                response = await self._handle_entry(intent, context)
                if response:
                    actions.extend(response.actions)
                    
            elif intent.type == "motion_event":
                response = await self._handle_motion(intent, context)
                if response:
                    actions.extend(response.actions)
                    
            elif intent.type == "house_state_changed":
                await self._on_house_state_changed(intent.data)
        
        return actions
    
    async def _handle_entry(
        self,
        intent: Intent,
        context: CoordinatorContext,
    ) -> SecurityResponse | None:
        
        entity_id = intent.data["entity_id"]
        new_state = intent.data["new_state"]
        
        # Find entry point
        entry_point = self._get_entry_point(entity_id)
        if not entry_point:
            return None
        
        # Only process "opened" events
        if new_state not in ("on", "open", "unlocked"):
            return None
        
        # Build entry event
        event = EntryEvent(
            timestamp=datetime.now(),
            entry_point=entry_point,
            event_type=new_state,
            person_detected=await self._check_camera_detection(entry_point),
            person_id=await self._identify_person(entry_point),
        )
        
        # Get census data
        census = context.census
        
        # Process entry
        verdict = await self._entry_processor.process(
            event, 
            self._armed_state,
            census,
        )
        
        # Record for pattern learning
        if event.person_id:
            self._pattern_learner.record_entry(
                event.person_id,
                entry_point.entity_id,
                event.timestamp,
            )
        
        # Generate response
        return await self._response_generator.generate(
            verdict,
            event,
            self._armed_state,
        )
    
    # Services
    async def async_arm(self, state: str) -> None:
        """Manually arm to specific state."""
        self._armed_state = ArmedState(state)
        self._manual_override = True
    
    async def async_disarm(self) -> None:
        """Disarm security."""
        self._armed_state = ArmedState.DISARMED
        self._manual_override = False
    
    async def async_authorize_guest(
        self, 
        name: str, 
        duration_hours: float
    ) -> None:
        """Authorize temporary guest."""
        until = datetime.now() + timedelta(hours=duration_hours)
        self._sanction_checker.add_temporary_guest(name, until)
```

---

## 10. SENSORS & ENTITIES

### Created Sensors

```yaml
sensor.ura_security_armed_state:
  state: "home"
  attributes:
    auto_set: true
    manual_override: false
    house_state: "HOME_EVENING"

binary_sensor.ura_security_alert:
  state: "off"
  device_class: safety
  attributes:
    alert_type: null
    location: null
    timestamp: null

sensor.ura_security_last_entry:
  state: "Front Door"
  attributes:
    timestamp: "2026-01-24T18:30:00"
    person: "oji"
    sanctioned: true
```

### Services

| Service | Parameters | Description |
|---------|------------|-------------|
| `ura.security_arm` | state | Set armed state |
| `ura.security_disarm` | none | Disarm |
| `ura.authorize_guest` | name, duration_hours | Temp guest |
| `ura.add_expected_arrival` | person_id | Expect arrival |

---

## 11. DIAGNOSTICS

```yaml
sensor.ura_security_diagnostics:
  state: "healthy"
  attributes:
    armed_state: "home"
    entry_points_monitored: 8
    motion_sensors_monitored: 6
    entries_today: 12
    alerts_today: 0
    false_positives_7d: 1
    pattern_data_entries: 1547
```

---

## KEY DESIGN QUESTIONS

### Q1: Camera Integration

**Question:** How should Frigate/UniFi Protect cameras integrate?

**Options:**
1. **Person detection** → Use camera person detection to confirm entry
2. **Recording** → Trigger recording on security events
3. **Identification** → Use facial recognition (privacy concerns)

**Current Design:** Affordance for detection + recording, not identification.

**Recommendation Needed:** Camera integration preferences?

---

### Q2: Lock Integration

**Question:** Do you have smart locks? How should they integrate?

**Options:**
1. **Auto-lock** → Lock doors on arming
2. **Alert on unlock** → Notify on unexpected unlocks
3. **Temporary codes** → Generate guest codes

**Recommendation Needed:** Smart lock integration?

---

### Q3: Geofence Radius

**Question:** What radius triggers "approaching home"?

**Options:**
- 500m: Very early warning
- 200m: Reasonable advance notice
- 100m: Just before arrival

**Recommendation Needed:** Preferred geofence radius for pre-arming?

---

**Document Status:** Design Complete - Pending Answers  
**Priority:** 80 (Second highest after Safety)  
**Dependencies:** Census, Entry Sensors, House State
