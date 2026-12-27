# Quality Context

**Version:** 7.2
**Last Updated:** May 10, 2026 (v4.5.11.3 cycle aftermath)
**Current Production:** v4.5.11.3
**Status:** Active quality standards
**Bug Classes:** 60 documented (#1–#60 below; latest additions #55–#60 from the v5.10.0–v5.14.1 wave-2 review stack, folded in 2026-07-12)

**Quality bar — read every cycle:** Two independent staff-engineer-level code reviews using software engineering best practices. The bug-class catalog below is a regression-prevention reference, NOT the review framework. See `CLAUDE.md` § Review Protocol for the canonical statement.

---

## 🎯 QUALITY PHILOSOPHY

**Core Principle:** Quality over speed. One systematic fix prevents three future regressions.

**Quality Metrics:**
- Zero syntax errors in production ✅
- All tests passing before deployment ✅
- Context read before every build ✅
- Backward compatibility maintained ✅
- Documentation up to date ✅

---

## 📚 MANDATORY PRE-BUILD READING

**Before ANY code changes, read these documents:**

### 1. This Document (QUALITY_CONTEXT.md)
- **Purpose:** Understand quality standards
- **Key:** Known bug classes and prevention
- **Time:** 15 minutes

### 2. Development Checklist
- **Location:** `Quality Context/DEVELOPMENT_CHECKLIST.md`
- **Purpose:** Step-by-step validation process
- **Key:** Prevents regression cascades
- **Time:** 10 minutes

### 3. Current Roadmap
- **Location:** `ROADMAP_v11.md`
- **Purpose:** Understand project direction
- **Key:** Where we've been, where we're going
- **Time:** 10 minutes (scan), 30 minutes (full read)

### 4. Planning Document (if applicable)
- **Location:** `PLANNING_v3.x.x.md`
- **Purpose:** Detailed spec for next build
- **Key:** What to build, how to build it
- **Time:** 20-30 minutes

**Total time:** 55-85 minutes (worth it to prevent mistakes!)

---

## 🐛 KNOWN BUG CLASSES (Do Not Repeat!)

### Bug Class #1: Coordinator Lifecycle Confusion ⚠️

**The Mistake:**
```python
# ❌ WRONG - async_added_to_hass NEVER runs on coordinators!
class UniversalRoomCoordinator(DataUpdateCoordinator):
    async def async_added_to_hass(self):
        self._register_event_listeners()  # Never called!
```

**Why it fails:**
- `async_added_to_hass()` only runs on ENTITIES
- Coordinators have different lifecycle
- Result: Event listeners never registered, polling only (10-30s delays)

**The Fix:**
```python
# ✅ CORRECT - async_config_entry_first_refresh runs on coordinators
async def async_config_entry_first_refresh(self):
    await super().async_config_entry_first_refresh()
    self._register_event_listeners()  # After coordinator initialized
```

**Prevention:**
- [ ] Understand coordinator vs entity lifecycle
- [ ] Never use async_added_to_hass on coordinators
- [ ] Always use async_config_entry_first_refresh
- [ ] Test event-driven response times

**Discovered:** v3.2.0.9  
**Impact:** 10-30s delays → 2-5s response  
**Severity:** HIGH  

---

### Bug Class #2: Config Storage Pattern Violation ⚠️

**The Mistake:**
```python
# ❌ WRONG - Only reads entry.data, ignores entry.options
self.automation = RoomAutomation(hass, entry.data, self)
```

**Why it fails:**
- HA stores config in TWO places:
  - `entry.data` = Initial setup (immutable)
  - `entry.options` = User changes via Configure button
- Coordinator only reading entry.data → Config changes ignored
- UI shows "Turn On Always" but runtime uses "turn_on_if_dark"

**The Fix:**
```python
# ✅ CORRECT - Merge both sources (options override data)
config = {**entry.data, **entry.options}
self.automation = RoomAutomation(hass, config, self)
```

**Prevention:**
- [ ] ALWAYS merge entry.data + entry.options
- [ ] Never read only entry.data
- [ ] Test config changes take effect immediately
- [ ] Check all coordinators follow pattern

**Discovered:** v3.2.0.10  
**Impact:** Config changes now immediate  
**Severity:** HIGH  

---

### Bug Class #3: OptionsFlow Implementation Error ⚠️

**The Mistake:**
```python
# ❌ WRONG - OptionsFlow overwrites entry.data
class UniversalRoomAutomationOptionsFlow(OptionsFlow):
    async def async_step_automation_behavior(self, user_input=None):
        return self.async_create_entry(
            title="",
            data={**self._config_entry.options, **user_input}  # Overwrites!
        )
```

**Why it's wrong:**
- `async_create_entry(data=...)` in OptionsFlow overwrites entry.data
- Should update entry.options instead
- Breaks initial configuration values

**The Fix:**
```python
# ✅ CORRECT - Update entry.options, preserve entry.data
async def async_step_automation_behavior(self, user_input=None):
    self.hass.config_entries.async_update_entry(
        self._config_entry,
        options={**self._config_entry.options, **user_input}
    )
    return self.async_create_entry(title="", data={})
```

**Prevention:**
- [ ] OptionsFlow should NEVER overwrite entry.data
- [ ] Use async_update_entry for options
- [ ] Return empty data dict from async_create_entry
- [ ] Check all OptionsFlow methods

**Status:** Fixed in v3.2.0.10 (coordinator merge masks symptom)  
**Severity:** MEDIUM (masked by Bug Class #2 fix)  

---

### Bug Class #4: Domain Mismatch in Service Calls ⚠️

**The Mistake:**
```python
# ❌ WRONG - Calling light.turn_on on switch.entity_id
light_entities = ["light.bedroom", "switch.shelly_dining"]
await hass.services.async_call(
    'light', 
    'turn_on', 
    target={'entity_id': light_entities}
)
```

**Why it fails:**
- Shelly devices are switches (switch.entity_id)
- Can't call light.turn_on on switch entities
- Result: Shelly switches don't turn on

**The Fix:**
```python
# ✅ CORRECT - Separate by domain before service calls
lights = [e for e in entities if e.startswith('light.')]
switches = [e for e in entities if e.startswith('switch.')]

if lights:
    await hass.services.async_call(
        'light', 'turn_on', 
        target={'entity_id': lights}
    )
if switches:
    await hass.services.async_call(
        'switch', 'turn_on',
        target={'entity_id': switches}
    )
```

**Prevention:**
- [ ] Always separate entities by domain
- [ ] Check domain before service call
- [ ] Support multi-domain device lists
- [ ] Test with mixed device types (Shelly, Hue, etc.)

**Discovered:** v3.2.0.8  
**Impact:** Shelly switches now working  
**Severity:** HIGH  

---

### Bug Class #5: Race Conditions on Startup ⚠️

**The Mistake:**
```python
# ❌ WRONG - Assume resources ready immediately
def __init__(self):
    self.coordinators = self._get_zone_coordinators()
    # coordinators might not exist yet!
```

**Why it fails:**
- Integration entry setup runs BEFORE room entries
- Zone sensors created before room coordinators
- When __init__ runs, coordinators don't exist yet
- Result: Sensors show "unavailable" until reload

**The Fix:**
```python
# ✅ CORRECT - Deferred initialization with retry
async def async_added_to_hass(self):
    if self._get_zone_coordinators():
        self._coordinators_ready = True
    else:
        # Retry after 5s
        async def _delayed_check():
            await asyncio.sleep(5)
            if self._get_zone_coordinators():
                self._coordinators_ready = True
                self.async_write_ha_state()
            else:
                # Retry after 15s total
                await asyncio.sleep(10)
                if self._get_zone_coordinators():
                    self._coordinators_ready = True
                    self.async_write_ha_state()
        
        asyncio.create_task(_delayed_check())
```

**Prevention:**
- [ ] Don't assume resources ready immediately
- [ ] Use deferred initialization for dependencies
- [ ] Add retry logic with timeouts
- [ ] Log warnings if resources not found
- [ ] Test startup race conditions

**Discovered:** v3.2.9  
**Impact:** Zone sensors auto-recover in 5-15s  
**Severity:** MEDIUM  

---

### Bug Class #6: Python Cache Persistence 💾

**The Problem:**
- Delete `__pycache__` directory
- Restart Home Assistant
- Old code still runs!

**Root Cause:**
- Python loads modules into RAM
- HA restart doesn't flush Python cache
- Bytecode cache persists in memory

**The Fix:**
1. Delete `__pycache__`: `rm -rf __pycache__`
2. Restart Home Assistant
3. **If still broken:** Full host reboot

**Prevention:**
- [ ] Recommend full system reboot for critical fixes
- [ ] Clear __pycache__ before deployment
- [ ] Test with fresh HA instance
- [ ] Document cache behavior to users

**Discovered:** v3.2.0.9 debugging
**Impact:** Deployment confidence
**Severity:** LOW (workflow issue)

---

### Bug Class #7: Stale Data Source Driving Development Decisions ⚠️

**The Mistake:**
```
# ❌ WRONG - Acting on diagnostic data without verifying the data source is live/current
MCP ura-sqlite was configured to read ~/.cache/ura/universal_room_automation.db (a 12-day-old cached copy)
instead of the live Samba-mounted DB. "Missing table" diagnoses were phantom — tables existed on the live DB.
This motivated an entire 4-version repair cycle (v3.13.0-v3.13.3) with unnecessary urgency.
```

**Why it fails:**
- Cached/stale copies of databases, API responses, or config files diverge from live state
- Diagnoses based on stale data produce false negatives (missing tables, wrong schemas)
- Development work driven by phantom problems adds risk (new code paths, complexity) without fixing real issues
- The code itself may be individually correct, but the motivation was wrong — wasted effort

**The Fix:**
```
# ✅ CORRECT - Always verify data source freshness before acting on diagnostics
1. Check file modification timestamps (ls -la, stat) on the data source
2. Compare file sizes between cache and live copies
3. Run a known-good query (SELECT count(*) FROM sqlite_master) and cross-check
4. If using MCP tools, verify --db-path points to the live/mounted path, not a cache
5. When diagnosing "missing" resources, verify on the live system FIRST (HA API, SSH, etc.)
```

**Prevention:**
- [ ] Before any DB repair work: verify the MCP/tool data source is current (check mtime, file size)
- [ ] Cross-validate diagnostics against live HA instance (use ha-mcp, not just ura-sqlite)
- [ ] Never trust cached data for production diagnosis without freshness check
- [ ] Runtime form (v5.108.54): an entity's `last_changed` moves only when its STATE string changes. It is not a freshness signal for polled entities (a weather provider stuck on "sunny" read 6 h stale while reporting every 30 min). Use `last_reported` / `last_updated`.
- [ ] If data source is a mount (Samba/NFS), verify mount is active before querying
- [ ] Document data source paths in project memory so stale configs are caught early

**Discovered:** v3.13.3 (March 2026)
**Impact:** 4 unnecessary development cycles, added code complexity with marginal value
**Severity:** HIGH (process — leads to wasted effort and unnecessary code risk)

---

### Bug Class #8: Type Safety in Dynamically-Structured Data ⚠️

**The Mistake:**
```python
# ❌ WRONG - Assumes AI parser always returns proper dicts
for action in parsed_actions:
    target = action["target"]  # KeyError if not dict-like
    service_call = {**target, **action["data"]}  # TypeError if not dict
```

**Why it fails:**
- AI rule parser (or any external/dynamic data) can return non-dict values
- No defensive type checking before dict unpacking with `{**obj}`
- Result: TypeError/KeyError crashes rule execution for all rules, not just the bad one

**The Fix:**
```python
# ✅ CORRECT - Validate type before unpacking
for action in parsed_actions:
    if not isinstance(action, dict):
        continue
    target = action.get("target", {})
    if not isinstance(target, dict):
        target = {}
    data = action.get("data", {})
    if not isinstance(data, dict):
        data = {}
    service_call = {**target, **data}
```

**Prevention:**
- [ ] Guard `{**obj}` unpacking with `isinstance(obj, dict)` checks
- [ ] Use `.get()` with default empty dict for nested fields
- [ ] Never trust external/dynamic data shape (AI, webhooks, DB JSON)
- [ ] Test with intentionally malformed input

**Discovered:** v3.12.1
**Impact:** AI automation execution crashes on malformed rules
**Severity:** HIGH

---

### Bug Class #9: Database Corruption Cascade from Single Table Failure ⚠️

**The Mistake:**
```python
# ❌ WRONG - Single try/except wraps all table creations
def initialize(self):
    try:
        conn.execute("CREATE TABLE energy_snapshots ...")
        conn.execute("CREATE TABLE energy_daily ...")  # Never runs if above fails
        conn.execute("CREATE TABLE evse_state ...")     # Never runs
        conn.commit()
    except:
        rollback()  # ALL tables rolled back
```

**Why it fails:**
- B-tree corruption in one table triggers exception, rolling back ALL subsequent CREATE TABLE statements
- 22 other tables never created, breaking any code expecting those tables
- Single transaction scope means one failure = total schema failure

**The Fix:**
```python
# ✅ CORRECT - Per-table isolation with independent commit
for table_def in TABLE_DEFINITIONS:
    try:
        conn.execute(table_def.sql)
        conn.commit()
    except Exception as e:
        conn.rollback()
        if "corrupt" in str(e) and table_def.name in REPAIRABLE_TABLES:
            conn.execute(f"DROP TABLE IF EXISTS {table_def.name}")
            conn.execute(table_def.sql)
            conn.commit()
        else:
            _LOGGER.error("Table %s failed: %s", table_def.name, e)
```

**Prevention:**
- [ ] Wrap each DB table creation in its own try/except + commit
- [ ] Use whitelists (frozenset) for destructive auto-repair (DROP TABLE)
- [ ] Log failures but continue with other operations
- [ ] Test with intentionally corrupted tables

**Discovered:** v3.13.0
**Impact:** All coordinator DB operations broken by one corrupt table
**Severity:** CRITICAL

---

### Bug Class #10: Cross-Restart State Loss (In-Memory Only) ⚠️

**The Mistake:**
```python
# ❌ WRONG - Critical state in memory only
class EnergyCoordinator:
    def __init__(self):
        self.daily_consumption_kwh = 0.0  # Resets to 0 on restart
        self.load_shedding_level = 0      # Protection drops
        self.battery_full_time = None     # "unknown" until Envoy reconnects
        self.consumption_history = {}     # Prediction fallback to default
```

**Why it fails:**
- HA restart kills process → all in-memory state lost mid-day
- Midnight billing accumulators reset to zero
- Load shedding defenses drop instantly
- Battery timing unknown until next Envoy update
- Consumption predictions fall back to generic defaults

**The Fix:**
```python
# ✅ CORRECT - DB persistence with save/restore
async def async_setup(self):
    await self._restore_consumption_history()  # Per-DOW baselines
    await self._restore_midnight_snapshot()    # Billing + lifetime
    await self._restore_envoy_cache()          # Battery timing (4h staleness guard)
    await self._restore_load_shedding_level()  # 3-cycle grace period

async def async_teardown(self):
    await self._save_all_state()

# Also save periodically (every 15 min) for crash resilience
```

**Prevention:**
- [ ] Identify all critical state in each coordinator
- [ ] Persist to DB at shutdown + periodic intervals
- [ ] Restore at startup with date/staleness checks
- [ ] Add grace periods for restored state (e.g., 3-cycle hold on load shedding)
- [ ] Test: kill HA process, restart, verify state continuity

**Discovered:** v3.14.0, v3.15.0
**Impact:** Wrong energy calculations, lost load shedding protection, unknown battery timing
**Severity:** CRITICAL

---

### Bug Class #11: UTC vs Local Timezone Date Comparison ⚠️

**The Mistake:**
```python
# ❌ WRONG - Compare UTC date() against local date()
setting = sun_entity.attributes['setting']  # UTC datetime
now_local = dt_util.now()                   # Local timezone

if setting.date() == now_local.date():  # FALSE after midnight UTC!
    window_hours = (setting - rising).total_seconds() / 3600
else:
    window_hours = 4.0  # Fallback — wrong
```

**Why it fails:**
- Sunset at 7:40 PM CDT = 00:40 UTC **next day**
- `setting.date()` returns March 14 (UTC), `now_local.date()` returns March 13 (CDT)
- Date comparison fails → falls through to 4h default instead of correct 12h window
- All solar-dependent calculations (battery strategy, forecasting) are wrong

**The Fix:**
```python
# ✅ CORRECT - Convert to same timezone before comparing dates
rising_local = rising.astimezone(now_local.tzinfo)
setting_local = setting.astimezone(now_local.tzinfo)

if rising_local.date() == now_local.date():
    window_hours = (setting_local - rising_local).total_seconds() / 3600
```

**Prevention:**
- [ ] ALWAYS normalize datetimes to same timezone before `.date()` comparison
- [ ] Use `.astimezone(tz)` to convert UTC → local before date ops
- [ ] Never compare `.date()` between UTC-aware and local-aware datetimes
- [ ] Test across timezone boundaries (sunset near midnight UTC)

**Discovered:** v3.14.2
**Impact:** Solar window 4h instead of 12h, wrong battery strategy
**Severity:** HIGH

---

### Bug Class #12: Thread-Unsafe State Writes from Signal Handlers ⚠️

**The Mistake:**
```python
# ❌ WRONG - Direct state write from dispatcher callback
def _handle_census_update(self, data):
    self._attr_native_value = data["count"]
    self.async_write_ha_state()  # RuntimeError: not from event loop
```

**Why it fails:**
- HA 2026+ / Python 3.14 enforce that `async_write_ha_state()` must be called from the event loop thread
- Dispatcher signal callbacks may run in worker threads
- Result: RuntimeError, frozen UI, entity updates lost

**The Fix:**
```python
# ✅ CORRECT - Use scheduler-safe method
def _handle_census_update(self, data):
    self._attr_native_value = data["count"]
    self.async_schedule_update_ha_state()  # Safe from any thread
```

**Prevention:**
- [ ] Never call `async_write_ha_state()` from signal handlers or callbacks
- [ ] Use `async_schedule_update_ha_state()` for thread-safe state pushes
- [ ] Audit all `async_dispatcher_connect` handlers for direct state writes
- [ ] Search for `async_write_ha_state` outside of `async def` methods

**Discovered:** v3.15.2
**Impact:** RuntimeError, entity not updating, frozen UI
**Severity:** HIGH

---

### Bug Class #13: DB Returns Strings Where Datetime Expected ⚠️

**The Mistake:**
```python
# ❌ WRONG - Assumes DB always returns datetime objects
last_time = db_result['last_occupant_time']
attributes = {'time': last_time.isoformat()}  # AttributeError if string
```

**Why it fails:**
- SQLite returns timestamps as strings (ISO format), not datetime objects
- Code assumed datetime, called `.isoformat()` on an already-formatted string
- Result: AttributeError or double-encoding

**The Fix:**
```python
# ✅ CORRECT - Type guard before method call
last_time = db_result['last_occupant_time']
if isinstance(last_time, str):
    time_str = last_time
else:
    time_str = last_time.isoformat() if last_time else None
```

**Prevention:**
- [ ] Always guard DB values with `isinstance()` before calling type-specific methods
- [ ] SQLite returns strings for TEXT columns — never assume datetime
- [ ] Test with raw DB data, not just mocks with datetime objects

**Discovered:** v3.15.2
**Impact:** AttributeError in sensor attributes
**Severity:** MEDIUM

---

### Bug Class #14: Config Snapshot Staleness (Read Once at Init) ⚠️

**The Mistake:**
```python
# ❌ WRONG - Read config once, cache forever
class NotificationManager:
    async def async_setup(self):
        self._severity_threshold = self.config_entry.options.get('severity', 'LOW')

    async def async_notify(self, alert):
        if alert.severity >= self._severity_threshold:  # Stale value
            await self._send(alert)
```

**Why it fails:**
- Config read once at setup, cached in instance variable
- User changes severity via OptionsFlow → `entry.options` updated
- Coordinator still has old value in memory → changes ignored until restart

**The Fix:**
```python
# ✅ CORRECT - Re-read config on each operation
async def async_notify(self, alert):
    self._refresh_config()  # Re-read entry.options each time
    if alert.severity >= self._severity_threshold:
        await self._send(alert)

def _refresh_config(self):
    config = {**self._config_entry.data, **self._config_entry.options}
    self._severity_threshold = config.get('severity', 'LOW')
```

**Prevention:**
- [ ] For user-editable config, re-read at operation time (not just init)
- [ ] Call `_refresh_config()` at top of every public method
- [ ] Test: Change config in OptionsFlow, verify immediate effect without restart
- [ ] Don't rely on config_entry_update listener for immediate effect (async race)

**Discovered:** v3.15.3
**Impact:** Severity/filter changes ignored until HA restart
**Severity:** HIGH

---

### Bug Class #15: Inbound Message Spam (No Sender/Context Filtering) ⚠️

**The Mistake:**
```python
# ❌ WRONG - Process ALL inbound messages indiscriminately
def _handle_webhook(self, data):
    sender = data['sender']
    message = data['message']
    self._process_inbound_reply(sender, message)  # Fires for everything
```

**Why it fails:**
- Webhook fires for every message (group chats, random texts, spam)
- Unknown senders get "Unknown command" responses → reply loops
- Known persons' random texts trigger reply bot without alert context
- Kill switch doesn't block inbound processing

**The Fix:**
```python
# ✅ CORRECT - Three-layer inbound filter
def _handle_webhook(self, data):
    # Layer 1: Known sender only
    person_id = self._person_from_sender(data['sender'])
    if person_id is None:
        return  # Silently ignore

    # Layer 2: Context required (active alert or recent NM activity)
    if not self._is_reply_context_active():
        return

    # Layer 3: Kill switch
    if self._messaging_suppressed:
        return

    self._process_inbound_reply(person_id, data['message'])
```

**Prevention:**
- [ ] Add unknown sender filter to ALL inbound handlers
- [ ] Require alert/activity context before auto-replying
- [ ] Kill switch must block inbound processing too
- [ ] Test: unknown sender → no reply; known person without context → no reply

**Discovered:** v3.15.3.1
**Impact:** Unwanted replies to strangers, reply loops, spam
**Severity:** HIGH

---

### Bug Class #16: CRITICAL Severity Bypasses All Safety Filters ⚠️

**The Mistake:**
```python
# ❌ WRONG - Hardcode CRITICAL severity on routine alerts
async def _notify_circuit_anomaly(self, circuit):
    await self.nm.async_notify({
        'severity': 'CRITICAL',  # Bypasses quiet hours, kill switch, threshold
        'title': f"Breaker alert: {circuit.name}"
    })
```

**Why it fails:**
- CRITICAL is designed to bypass quiet hours, kill switch, and severity threshold
- Routine breaker alerts hardcoded as CRITICAL → bypass ALL NM protections
- Every unknown circuit spike → CRITICAL → unblockable notification spam

**The Fix:**
```python
# ✅ CORRECT - Severity appropriate to alert type
severity = 'HIGH'  # Important but not emergency
if circuit.name == 'unknown':
    return  # Filter unknown circuits entirely
if circuit.consumption_wh < 50:
    return  # Filter low-energy noise

await self.nm.async_notify({'severity': severity, 'title': ...})
```

**Prevention:**
- [ ] Reserve CRITICAL for true emergencies only (fire, break-in, generator failure)
- [ ] Derive severity from alert characteristics, never hardcode CRITICAL
- [ ] All filtering (kill switch, quiet hours) must apply to EVERY severity level
- [ ] Add energy/consumption threshold to filter noise alerts

**Discovered:** v3.16.0
**Impact:** Unblockable alert spam, kill switch ineffective
**Severity:** HIGH

---

### Bug Class #17: Unbounded Retry Loops on Dependent Initialization ⚠️

**The Mistake:**
```python
# ❌ WRONG - Retry forever without limit
async def async_added_to_hass(self):
    while True:
        try:
            await self._sync_to_nm()
            break
        except:
            await asyncio.sleep(10)  # No max retries!
```

**Why it fails:**
- If the dependent service (NM) never initializes, loop retries indefinitely
- Consumes asyncio task slot forever
- No logging after timeout → silent resource leak
- No cleanup on entity removal → orphaned task

**The Fix:**
```python
# ✅ CORRECT - Bounded retry with timeout
MAX_RETRIES = 18  # 18 * 10s = 3 minutes cap

async def async_added_to_hass(self):
    for attempt in range(MAX_RETRIES):
        try:
            await self._sync_to_nm()
            return
        except Exception as e:
            if attempt < MAX_RETRIES - 1:
                await asyncio.sleep(10)
            else:
                _LOGGER.warning("NM sync failed after %d attempts: %s", MAX_RETRIES, e)
                return  # Give up gracefully
```

**Prevention:**
- [ ] Every retry loop must have explicit max count
- [ ] Total wait time cap: max_retries * delay < 5 minutes
- [ ] Log warning and give up gracefully on timeout
- [ ] Store timer/task handle for cancellation on teardown
- [ ] Test: simulate dependency never initializing, verify cleanup

**Discovered:** v3.16.0
**Impact:** Resource leak, thread starvation, orphaned tasks
**Severity:** MEDIUM

---

### Bug Class #19: Untracked Background Tasks ⚠️

**Pattern:** `hass.async_create_task()` calls that create long-running background tasks (with `asyncio.sleep`) that are never tracked or cancelled on teardown.

**Impact:** Tasks survive coordinator teardown, wake up after delays, and call services against torn-down state — causing exceptions, incorrect hardware commands, or silent data corruption.

**Prevention:**
- [ ] Every `hass.async_create_task()` that includes an `asyncio.sleep` or delay MUST be tracked in a collection (e.g., `self._pending_tasks: set[asyncio.Task]`)
- [ ] All tracked tasks MUST be cancelled in `teardown()` / `async_stop()`
- [ ] Recursive task scheduling (task that creates another task) must have a bounded retry limit
- [ ] After an exception in a retry, do NOT schedule the next retry — return immediately

**Historical Example:** v3.18.0 — AC reset verify/retry tasks were fire-and-forget, surviving HVAC coordinator teardown and issuing thermostat commands against torn-down state.

**Discovered:** v3.18.0
**Impact:** Stale tasks issuing hardware commands after teardown
**Severity:** HIGH

---

### Bug Class #20: Concurrent Config Entry Reload Race ⚠️

**Pattern:** An OptionsFlow step modifies another config entry's options (via `async_update_entry`), triggering its reload concurrently with the current entry's reload. Shared state in `hass.data[DOMAIN]` is deleted during one entry's unload while another entry's setup reads it.

**Impact:** `KeyError`, `None` attribute access, or silently missing data during entry setup. The UI shows a save error on first attempt, succeeds on retry.

**Prevention:**
- [ ] NEVER call `async_update_entry()` on another config entry from within an OptionsFlow step
- [ ] If cross-entry updates are needed, defer them with `hass.async_create_task()` after the current entry's save completes
- [ ] In `async_unload_entry()`, set shared keys to `None` instead of deleting them
- [ ] In `async_setup_entry()`, guard all reads from shared `hass.data` with `is not None` checks

**Historical Example:** v3.18.0 — Room climate step updated the Zone Manager entry's zone thermostat, triggering ZM reload concurrent with room reload. The ZM unload deleted `zone_manager_entry`, crashing the room reload.

**Discovered:** v3.18.0
**Impact:** Config save errors, crashes on entry reload
**Severity:** HIGH

---

### Bug Class #21: Timezone Naive/Aware Datetime Mix ⚠️

**Pattern:** `datetime.fromisoformat()` may produce timezone-naive datetimes when parsing serialized timestamps that lack timezone info. Subtracting a tz-naive datetime from a tz-aware one (from `dt_util.now()`) raises `TypeError`.

**Impact:** Crash on any code path that compares persisted timestamps against current time — typically restore-from-storage paths that only trigger on HA restart.

**Prevention:**
- [ ] ALWAYS use `dt_util.parse_datetime()` (not `datetime.fromisoformat()`) when deserializing datetime strings that will be compared against `dt_util.now()` or `dt_util.utcnow()`
- [ ] `dt_util.parse_datetime()` handles both naive and aware datetimes safely
- [ ] When serializing datetimes for storage, always use `dt_util.now().isoformat()` (which includes timezone info)

**Historical Example:** v3.18.2 — Zone state restore used `datetime.fromisoformat()` for staleness check. Would crash if the stored timestamp lacked timezone info.

**Discovered:** v3.18.2
**Impact:** Crash on restart when restoring persisted timestamps
**Severity:** HIGH

### Bug Class #22: Enum Value Mismatch in Signal Handlers ⚠️

**Pattern:** Signal handlers compare payload fields against informal string names
("co", "freeze") instead of the actual enum `.value` strings ("carbon_monoxide",
"freeze_risk"). The handler compiles and runs without error, but the comparison
NEVER matches, making the safety-critical response completely dead code.

**Impact:** Safety-critical paths silently fail. In v3.22.0, CO fan-stop and
freeze emergency heat were both dead code until review caught the mismatch.

**Prevention:**
- [ ] When writing signal handlers, ALWAYS cross-reference the source enum's `.value` strings
- [ ] Grep for the `HazardType`, `SecurityEvent`, etc. enum definitions before hardcoding strings
- [ ] Prefer importing and using the enum directly: `if hazard_type == HazardType.CARBON_MONOXIDE.value:`
- [ ] Add a test for each hazard type string that verifies it matches an actual enum value

**Historical Example:** v3.22.0 Cycle F — HVAC `_handle_safety_hazard` checked
`"co"` (never matches `"carbon_monoxide"`) and `"freeze"` (never matches `"freeze_risk"`).
Both CRITICALs caught by adversarial review.

**Discovered:** v3.22.0
**Impact:** Safety-critical responses completely non-functional
**Severity:** CRITICAL

---

### Bug Class #23: Incomplete Observation Mode Gating ⚠️

**Pattern:** Observation mode is checked at the handler/response level but missed at
signal dispatch sites in other files, or checked AFTER side effects (state mutation,
signal dispatch, counter increments) have already fired. This makes observation mode
"leaky" — downstream coordinators still see signals and react.

**Impact:** Users enable observation mode expecting complete suppression of downstream
effects, but AI automations, NM alerts, or other coordinators still fire because
signals were dispatched before the gate.

**Prevention:**
- [ ] Gate observation mode at the DISPATCH site, not just the handler
- [ ] Grep for ALL dispatch sites of a signal across the entire codebase (signals may be dispatched from multiple files)
- [ ] Check observation mode BEFORE any side effects (state mutation, counter increments, signal dispatch)
- [ ] When adding observation mode to a coordinator, audit every `async_dispatcher_send` call in that coordinator's file AND any files that dispatch signals on its behalf

**Historical Examples:**
- v3.21.1: Safety `SIGNAL_SAFETY_HAZARD` dispatched before observation mode check — AI automations still fired
- v3.21.1: Security `_active_alert` set and `SIGNAL_SECURITY_EVENT` dispatched before observation mode dropped actions
- v3.21.1: BLE `SIGNAL_PERSON_ARRIVING` dispatched from `person_coordinator.py` bypassing Presence observation mode

**Discovered:** v3.21.1–v3.21.2
**Impact:** Observation mode doesn't fully suppress cross-coordinator effects
**Severity:** HIGH

---

### Bug Class #24: Lambda/Closure Scope Escape ⚠️

**Pattern:** A lambda or closure defined at module/init scope references a name
that only exists in method-local imports (`from ..const import DOMAIN` inside
specific methods), not at module level. The NameError only manifests at runtime
when the lambda is actually called, not at import time — making it hard to catch
in testing.

**Impact:** Runtime crash (NameError) in the code path that invokes the lambda.
Can cascade into other failures if the calling code doesn't have try/except.

**Prevention:**
- [ ] Any name referenced in a lambda/closure at module or `__init__` scope MUST be imported at module level
- [ ] When creating lazy lookup lambdas (e.g., `lambda: hass.data.get(DOMAIN, {})`), verify `DOMAIN` is in module scope
- [ ] Use `_DOMAIN` alias if the module uses both module-level and method-local imports of the same name

**Historical Examples:**
- v4.1.1: `energy.py` lambda `lambda: hass.data.get(DOMAIN, {}).get("bayesian_predictor")` — `DOMAIN` not imported at module level. Crashed energy coordinator decision cycle. Fixed v4.2.5 with `from ..const import DOMAIN as _DOMAIN`.

**Discovered:** v4.2.5
**Impact:** Energy coordinator prediction failure, cascading DB write worker timeouts
**Severity:** CRITICAL (when triggered)

---

### Bug Class #25: Unbounded DB DELETE in Write Queue ⚠️

**Pattern:** A DELETE operation without LIMIT runs inside the serialized `_db()` write queue. Table grows over time; DELETE takes progressively longer, eventually blocking all writes for minutes.

**Impact:** Write queue saturation (94+ items), 35s timeouts on all DB callers, HA event loop starvation, app disconnections, potential hardware reboot required.

**Prevention:**
- [ ] Every DELETE uses `WHERE rowid IN (SELECT rowid ... LIMIT 1000)` with batching loop
- [ ] Max batch count cap (500) prevents infinite loops
- [ ] `asyncio.sleep(0.1)` between batches yields write queue to other callers
- [ ] Heavy prunes scheduled nightly (2:30 AM), not on periodic timers

**Historical Examples:**
- v4.2.8: `prune_prediction_results()` ran unbounded DELETE every 30 min. After weeks, 43K+ rows blocked write queue for >120s. Fixed with batched LIMIT + nightly schedule.

**Discovered:** v4.2.8
**Severity:** CRITICAL

---

### Bug Class #26: High-Frequency DB Read from Sensor Platform ⚠️

**Pattern:** A sensor's `async_update()` queries the database every 30s (HA default interval). Under write congestion, reads block on WAL checkpoint. Hundreds of >10s update warnings saturate the event loop.

**Impact:** 202+ occurrences of "Update of sensor.X is taking over 10 seconds". HA becomes sluggish. App WebSocket connections drop due to message backpressure.

**Prevention:**
- [ ] Every `async_update()` that queries DB MUST have a cache TTL
- [ ] Zone/aggregation queries: 5-minute cache minimum
- [ ] Prediction/accuracy queries: 30-minute cache minimum
- [ ] Use `time.monotonic()` for cache timers (not wall clock)

**Historical Examples:**
- v4.2.11: Zone last occupant sensors + Bayesian accuracy sensor queried DB every 30s. Cached to 5 min / 30 min respectively. >10s warnings eliminated.

**Discovered:** v4.2.11
**Severity:** HIGH

---

### Bug Class #27: Orphaned Cleanup Method ⚠️

**Pattern:** A DB cleanup/prune method exists but is never called from any scheduler. The table grows unbounded for months until disk/memory pressure causes issues.

**Impact:** Tables grow to hundreds of thousands of rows. First prune attempt processes months of data, causing extended write queue congestion.

**Prevention:**
- [ ] Every DB INSERT table must have a matching cleanup method
- [ ] Every cleanup method must appear in the nightly maintenance schedule
- [ ] Check `grep -n "def cleanup_\|def prune_" database.py` against `grep -n "cleanup_\|prune_" __init__.py`

**Historical Examples:**
- v4.2.8: 5 cleanup methods existed since v3.5.0-v3.9.7 but were never scheduled: cleanup_census, cleanup_energy_history, cleanup_external_conditions, prune_notification_log, cleanup_person_data. First nightly run processed months of data.

**Discovered:** v4.2.8
**Severity:** MEDIUM (accumulates silently, detonates on first prune)

---

### Bug Class #28: Sync Function Passed to `add_update_listener` 🚨

**Pattern:** A sync `@callback`-decorated function is passed to `entry.add_update_listener()`. HA 2024+ awaits update listeners (does `async_create_task(listener(hass, entry))`). Sync function returns `None`, which is not a coroutine → `TypeError: a coroutine was expected, got None`.

**Impact (catastrophic, silent):**
- Every options-flow save fails with "Unknown error occurred" in the UI even though URA's handler runs successfully.
- The entry IS mutated in memory (HA does that before notifying listeners), but `_async_save_and_notify` crashes mid-iteration:
  - The async reload listener registered after the broken sync one **never fires** → URA doesn't pick up the new options.
  - The `_async_schedule_save` call may not run depending on call order → disk write is unreliable.
- Second-save-after-error appears to "succeed" (no banner) because HA's diff check sees identical merged dict and short-circuits — but no schedule_save runs that time either. Users assume it worked. **Mirage.**
- Some saves persist (next periodic global flush captures in-memory state); others are silently lost for months.

**Symptoms users report:**
- "Save errors first time, accepts second time, may be a mirage"
- "I changed X but it didn't take"
- `core.config_entries` `modified_at` field stuck on a months-old timestamp despite repeated UI edits

**Prevention:**
- [ ] **All `add_update_listener` handlers MUST be `async def`**, even if the body is synchronous (wrap with `async def` and call sync helpers from inside).
- [ ] Grep before deploy: `grep -B 3 "add_update_listener" custom_components/**/*.py | grep "@callback"` should be empty.
- [ ] Lint guard test (see `quality/tests/test_update_listener_async.py`).
- [ ] Distinguish carefully: `@callback def` is correct for entity state-update callbacks (`async_added_to_hass` dispatcher subscriptions, `_handle_update`, `_handle_coordinator_update`). It is **wrong** only for `add_update_listener` (config entry options change notification).

**Historical Examples:**
- v4.2.24 (CRITICAL): `coordinator.py:837` registered `_on_entry_update` as sync `@callback`. Months of room config edits silently failed (Living Room since 2026-03-14, Dining since 2026-01-20, Patio since 2026-01-07, Breakfast Nook since 2026-03-14). Symptom: "Unknown error occurred" UI banner; `TypeError: a coroutine was expected, got None` in HA logs. One-line fix: drop `@callback`, change `def` → `async def`. Body unchanged.

**Detection:**
```bash
# Find any sync @callback within 3 lines above an add_update_listener registration
grep -B 3 "add_update_listener" custom_components/**/*.py | grep "@callback"
```

```python
# Guard test (quality/tests/test_update_listener_async.py)
def test_no_sync_update_listeners():
    """No add_update_listener handler may be sync — HA 2024+ awaits them."""
    import asyncio, ast, pathlib
    src = pathlib.Path("custom_components/universal_room_automation").rglob("*.py")
    for path in src:
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            # Find any call to .add_update_listener(handler)
            if (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "add_update_listener"
                and node.args):
                handler = node.args[0]
                if isinstance(handler, ast.Name):
                    # Find the function definition by name in the same file
                    name = handler.id
                    for fn in ast.walk(tree):
                        if (isinstance(fn, ast.FunctionDef)
                            and fn.name == name):
                            assert False, (
                                f"{path}:{fn.lineno} sync handler '{name}' "
                                "passed to add_update_listener — must be async def"
                            )
```

**Discovered:** v4.2.24
**Severity:** CRITICAL (silent data loss on config saves; months of user edits dropped)

---

### Bug Class #30: Unit-of-Measurement Drift Across Firmware ⚠️

**Pattern:** A sensor that historically reported in one unit (e.g., W)
silently changes to another (e.g., kW) on a firmware/integration update.
Code that divides the raw value by 1000 (assuming W → kW) now divides
twice, producing a 1000× too small number. Threshold comparisons that
used to fire never fire (or vice-versa); accumulator math that used to
balance now drifts by 3 orders of magnitude.

**Impact:**
- Silent: no exception, no log error. Just wrong numbers.
- Detection-resistant: appears correct on a bench install (legacy firmware),
  fails in production after a routine integration update.
- Cascade: bill predictions, EV grid_import_cap, load shedding, drain
  protection — anything that does `value / 1000` to convert "Envoy watts"
  to kW silently breaks.

**Discovered:** v4.3.4 (battery_power kW vs W broke EV/plug battery
drain protection — the `< -100W` threshold never fired when entity
reported kW; -0.21 kW < -100 is False).

**Resurfaced:** v4.5.0 sweep — solar_production, net_power, and
total_consumption had the same bug class but unfixed. Net-power affected
billing accumulator (`kW × hours = kWh` math assumed kW), grid_import_cap
threshold, and load_shedding threshold.

**The Fix:**
```python
@property
def some_power_w(self) -> float | None:
    """Always returns W. Reads unit_of_measurement and scales kW → W."""
    state = self.hass.states.get(entity_id)
    if state is None or state.state in ("unknown", "unavailable"):
        return None
    try:
        value = float(state.state)
    except (ValueError, TypeError):
        return None
    uom = state.attributes.get("unit_of_measurement", "")
    if uom in ("kW", "kw"):
        value *= 1000.0
    return value
```

**Prevention:**
- [ ] For every Envoy/Emporia/Solcast/etc. sensor used in math, add a
      normalized `_w` (or `_kwh`) property that reads the entity's
      `unit_of_measurement` attribute.
- [ ] Production callers that do `/1000` or `*1000` MUST source from
      the normalized property — not the raw entity reader.
- [ ] Test fixtures must cover BOTH W and kW UoM cases (not just one).
- [ ] When adding new sensors that participate in threshold math, write
      a regression test asserting both UoM paths produce the same
      threshold-comparison outcome.
- [ ] Search for naked `/ 1000` and `* 1000` in domain coordinator code
      during code review — each should be paired with a UoM check or a
      normalized-property read.

**Severity:** HIGH (silent data drift; affects billing, threshold safety
checks, and energy accounting; very hard to detect post-deploy)

---

### Bug Class #31: Per-Unit vs Aggregate Sensor Reads on Multi-Unit Hardware ⚠️

**Pattern:** Code reads a sensor that *looks* aggregate (e.g.,
`current_battery_discharge`) but on multi-unit hardware actually reports
a single unit, a single zone, or a sliding average that lags the true
aggregate. Math built on the per-unit reading silently understates by a
factor equal to the number of units (or units-in-a-zone), or by an
unpredictable factor when polling intervals differ between integration
and source.

Sibling of #30 (kW vs W drift) — both are "the value you read isn't the
value the underlying system reports." #30 is unit-of-measurement drift,
#31 is per-unit vs aggregate drift.

**Impact:**
- Silent: no exception, no log error. The reading is internally
  consistent (all values from the same source), so balance checks pass.
- Detection-resistant: bench tests with single-unit hardware never
  reproduce the issue.
- Cascade: thresholds, accumulators, and savings math are all off by
  N× where N is the unit count. Defensive guards built on the
  understated reading don't fire when they should.

**Discovered:** v4.5.0 deploy — user observed Enphase Enlighten app
showing 31.9 kW battery charging while HA's `sensor.envoy_*_current_battery_discharge`
read 10.78 kW. Initial hypothesis (3× understatement from per-unit
reading) turned out to be a polling/ramp artifact (one entity per
system, but Enlighten samples ~real-time while HA Envoy integration
polls ~60s). Hypothesis disproved by entity-level investigation; the
shape of the bug class is real for multi-Envoy installs and other
multi-unit topologies.

**Prevention:**
- [ ] When code reads a power/energy sensor for math, document explicitly
      whether it's per-unit, per-zone, or aggregate.
- [ ] For multi-unit hardware (multi-Envoy, multi-EVSE, multi-inverter
      solar), search for ALL matching sensors via `ha_search_entities`
      during install — confirm there's exactly one source for each
      aggregate metric.
- [ ] Add a sanity-check log at startup that compares system-balance
      math (in - out) — discrepancies > 10% indicate one read is wrong.
- [ ] Defensive guards (like v4.5.0.2's grid-import guard) read net flow
      from a separate source (grid CT) rather than computed from battery
      reads, so they fire correctly even when battery reads are off.

**Severity:** HIGH (silent N× drift; would have masked v4.5.0's breaker
trip ramp behavior if the user hadn't noticed Enlighten's number)

---

### Bug Class #32: Form Field With No Runtime Reader ⚠️

**Pattern:** A `CONF_*` constant is defined in `const.py`, the form
collects it in `config_flow.py`, voluptuous validates it, the value
ends up in `entry.options` / `entry.data`, but **no runtime path reads
it**. The setting silently does nothing — the user toggles it, saves
it, sees it persisted in the form, and assumes it works.

This is the dual of #28 (untracked input fields). #28 is "the form
ignores the user's input"; #32 is "the form remembers the user's
input but the runtime ignores it." Both are silent.

**Impact:**
- User-facing setting that does nothing. No log error, no exception.
- Form's `default=self._get_current(...)` re-reads the saved value, so
  the field stays "checked" or "set" across edits — reinforcing the
  illusion that it works.
- Confusion debugging the "non-feature": users assume their config is
  the cause of unexpected behavior and toggle the dead field looking
  for an effect.

**Detection (one-liner per CONF):**
```bash
# For each CONF_X in const.py, count occurrences outside const.py +
# config_flow.py + strings/translations. Zero hits == this bug class.
grep -rn "CONF_X" custom_components/universal_room_automation \
  --exclude=const.py --exclude=config_flow.py
```

**Hits to date:**
- `CONF_COVER_TYPE` (v4.5.0.4) — venetian-blind tilt config was set in
  3 form locations, never read at runtime; venetian blinds always got
  `cover.open_cover` instead of `cover.open_cover_tilt`. Fixed in
  v4.5.0.4 by adding the runtime reader + tilt-aware verify path.
- `CONF_HVAC_EFFICIENCY_ALERTS` (v4.5.4) — climate-step boolean toggle,
  never read; HVAC coord's AnomalyDetector is not gated by it. No
  successor exists at any other level. Removed.
- `CONF_MUSIC_FOLLOWING_ENABLED` (deferred to CM cleanup cycle) — room
  form toggle; the real gate is `CONF_MUSIC_FOLLOWING_COORDINATOR_ENABLED`
  at CM level. Conceptual successor exists; deferring removal until
  the CM cleanup cycle so the MF wiring isn't touched twice.

**Prevention:**
- [ ] When adding a new form field in `config_flow.py`, the same PR
      MUST add a runtime reader, OR the field gets deleted in review.
      `quality/DEVELOPMENT_CHECKLIST.md` enforces this.
- [ ] Audit cycle for every cleanup release: for each `CONF_*` in
      `const.py`, confirm at least one reader exists in a domain
      coordinator, automation, or sensor. Zero readers = either
      delete the constant + form field, or add the reader.
- [ ] When removing a form field that's been live for any length of
      time, leave the runtime fallback that reads `entry.data` for
      legacy entries (see `_get_cover_open_mode` in v3.6.39 → v4.5.4).

**Severity:** MEDIUM — user-facing confusion, no functional damage,
but the latent bug exposes the user to incorrect mental models that
compound over time (the venetian blinds case sat for years).

---

### Bug Class #33: Partial Fix — Sibling Helpers Skipped ⚠️

**Pattern:** A fix correctly threads a config field through one or two
runtime sites (the obvious ones from the user's symptom) but misses
**cousin sites** that also depend on the same field — typically a
gate / pre-check / "is it already done?" helper that's logically
separate from the dispatcher but conceptually needs the same branch.
The fix ships, the immediate symptom resolves, the regression class
remains latent in the cousin sites.

**Subtype of #32** (Form Field With No Runtime Reader): the runtime
reader was added, just not in **all** the places it conceptually
needs to live. Different from a regression — the cousin sites were
never correct, the original symptom just hid them by routing around
that codepath.

**Detection:** when fixing a config-field-not-honored bug, before
calling it done:

```bash
# For the CONF_X you just plumbed through, list every helper that
# branches on a *related* attribute or makes a same-domain decision.
# Each one is a candidate sibling site.
grep -rn "current_position\|current_tilt_position\|state.state" custom_components/<area>/

# More general: grep for the obvious *competing* attribute the fix
# replaced, anywhere outside the function you fixed.
grep -rn "\.state\.state\|\.attributes\.get(" custom_components/<area>/ \
  | grep -v "<file_you_fixed>"
```

If the fix introduced a new branch (e.g. `if cover_type == 'tilt'`),
**every helper that touches the same domain** (covers, in this case)
should either branch the same way or be deliberately exempt with a
comment.

**Hits to date:**

- **`CONF_COVER_TYPE` v4.5.0.4 → v4.5.6 → v4.5.9 (THREE hits).**
  - v4.5.0.4 added tilt-aware branches to `_send_covers_with_verify`
    (dispatch) and `_cover_at_target` (verify). It missed the gate
    helpers `_are_covers_already_open` / `_are_covers_already_closed`
    (still comparing on `state.state`). Symptom: tilt blinds with
    position=0 + tilt=97 (slats wide open, blind lowered) reported
    `state="closed"` → gate returned True → timed-close runner
    silently skipped → user's Study A and Master Bedroom blinds
    stayed open all evening past their configured automation time.
    Fixed in v4.5.6 by (a) dropping the gate from the deterministic
    timed paths entirely (schedules should fire whether the blinds
    *look* in-target or not — verify resolves a no-op in zero retries)
    and (b) making both gate helpers cover_type-aware for the
    entry/exit paths, with thresholds matching the verify path
    (≤5 = closed, ≥95 = open) so all four sites agree on "closed" /
    "open" semantics for tilt blinds.
  - **v4.5.9 — third hit, in `hvac_covers.py`.** v4.5.6 fixed the
    per-room cover paths but didn't audit the HVAC coordinator's
    SEPARATE cover-dispatch path at `hvac_covers.py:_command_covers`.
    Symptom on 2026-05-09 18:00 CDT: HVAC's solar-gain controller
    reopened all closed covers via `cover.open_cover` — Study A and
    Master Bedroom (venetian) raised the blind to position=100 with
    slats stuck at tilt=0 instead of tilting slats open at position=0.
    Same v4.5.0.4 venetian-as-roller symptom in a different code
    path. Fixed in v4.5.9 by adding `cover_type` to the `ManagedCover`
    dataclass, three-tier resolution (room CONF → entity feature
    bitmask → "shade") in `discover_covers`, and tilt-aware dispatch
    + already-in-target check in the new `_command_close_one` /
    `_command_open_one` helpers.

**Lesson learned across the three hits:** when a config field gets a
new runtime branch, **find every dispatch path in the same domain**
before calling the fix done. Per-room and HVAC-coord cover dispatch
were two separate code paths a grep on the new constant wouldn't
catch — they share the cover service domain but no shared helper.
The detection one-liner under "Detection (one-liner per CONF)" above
must also include grepping the same SERVICE namespace
(`hass.services.async_call("cover", …)`) for sibling dispatchers
that don't reference the new CONF.

**Prevention:**

- [ ] When fixing a config-honored-vs-not bug, before calling the fix
      done, search the file (and adjacent files in the same domain)
      for **other helpers that make a same-shape decision** on the
      competing attribute. Each one is a candidate sibling — verify it
      either branches consistently or is deliberately exempt.
- [ ] Reviewer's mandate: a "fix CONF_X is honored" PR description
      that names only one or two sites is a yellow flag. Ask "what
      else in this domain depends on this field?"
- [ ] Lean on the verify path's thresholds when a gate / pre-check
      needs to make the same decision. If `_cover_at_target` says
      "closed when tilt ≤ 5", then `_are_covers_already_closed`
      should agree on the same threshold; otherwise the two helpers
      can disagree at boundaries and produce subtle bugs.
- [ ] Prefer **dropping the gate** for deterministic schedules when
      the dispatcher's no-op cost is low. v4.5.6 removed the gate
      from `check_timed_cover_open` / `check_timed_cover_close`
      because a schedule should fire deterministically; one extra
      idempotent service call per day is cheaper than reasoning about
      gate / dispatch / verify disagreement edges.

**Severity:** HIGH when the cousin site is a gate (silently skips the
action). MEDIUM when the cousin site is a logging or summary helper.
LOW when the cousin site is just diagnostic.

---

### Bug Class #29: Unbudgeted Scheduled Maintenance ⚠️

**Pattern:** A nightly or startup task iterates through N cleanup operations sequentially with no time budget. If early operations are slow (large backlogs), later operations never run. If ALL operations are slow, the task blocks the event loop for the entire duration.

**Impact:** Later tables in the cleanup list never get pruned (growing indefinitely). Long-running cleanup blocks other scheduled tasks. On startup catch-up with months of backlog, can block event loop for 30+ minutes.

**The Fix:**
```python
# ✅ CORRECT - Time-budgeted with rotating start index
_start = dt_util.utcnow()
_idx = hass.data[DOMAIN].get("_nightly_start_idx", 0)
n = len(cleanup_ops)
for i in range(n):
    op = cleanup_ops[(_idx + i) % n]
    if (dt_util.utcnow() - _start).total_seconds() > 300:  # 5-min budget
        _LOGGER.warning("Hit time budget — continuing tomorrow from %s", op.name)
        break
    await op.run()
    await asyncio.sleep(1.0)
hass.data[DOMAIN]["_nightly_start_idx"] = (_idx + 1) % n  # Rotate
```

**Prevention:**
- [ ] Every scheduled maintenance task MUST have a time budget (typically 5 minutes)
- [ ] Check elapsed time BEFORE each operation, not just after
- [ ] Rotate the start index so ALL tables get serviced over multiple nights
- [ ] Add `asyncio.sleep(1.0)` between operations to yield to the event loop
- [ ] Log a warning when budget is hit, naming the operation that will run first next time

**Historical Example:**
- v4.2.9: Nightly maintenance at 2:30 AM ran 7 cleanup operations in fixed order. Census cleanup (90 days, 100k+ rows) consumed the entire window; later tables (notifications, inbound, person data) never ran. Fixed with 5-min budget + rotating start index.

**Discovered:** v4.2.9
**Impact:** Starvation of later cleanup operations, unbounded event loop blocking
**Severity:** HIGH

---

### Bug Class #34: Function-Local Import Shadows Module-Level Import ⚠️

**Pattern:** A function-local `from X import Y` statement creates `Y` as a local variable for the **entire** function body. If `Y` is also imported at module level AND referenced earlier in the same function than the local import statement, `UnboundLocalError` is raised at runtime — Python's lexical-scope rule promotes `Y` to local at compile time, but the local binding doesn't exist until the import executes.

This is a pure Python scoping gotcha. Syntactically valid. Passes `py_compile`. Passes source-grep tests. **Crashes the moment the function is called.**

**Impact:** Whatever coordinator/handler/setup contains the function fails with `UnboundLocalError` at runtime. If it's a domain coordinator's `async_setup`, the coordinator never starts; its entities load as `unavailable`; dependent platforms (Number, Switch, Button) appear in the UI but their `_get_arrester()` / `_get_zone()` lookups return None.

The user-visible symptom is "all the new entities are greyed out / disabled" — easy to misdiagnose as a config issue when the actual cause is a scoping bug 100+ lines away from the entity registration.

**Detection (AST-walk):**
```python
# Pseudocode — see TestNoLocalImportShadowsModuleImport in
# quality/tests/test_v4511_ac_energy_aware_ramp_down.py
for func in ast.walk(tree):
    if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
        continue
    for import_node in walk_imports(func):
        for name in imported_names(import_node):
            if name in module_level_imports:
                used_at = earliest_use_of(name, func, before=import_node.lineno)
                if used_at is not None:
                    flag(f"{func.name} re-imports '{name}' at line "
                         f"{import_node.lineno}; '{name}' is used at line "
                         f"{used_at} → UnboundLocalError at runtime")
```

The earlier-use check is critical: not all function-local re-imports cause this bug. Only the ones where the name is referenced before the local import statement executes. Pre-existing safe patterns (deferred-import-at-end-of-function for activity_logger access) are unaffected.

**Historical Example:**
- **v4.5.11:** Added `from ..const import DOMAIN` inside `HVACCoordinator.async_setup` at line 459 to wire database access for the AC ramp-down feature. `DOMAIN` was already imported at module level (line 27) and used earlier in the same function at line 356 (`for ce in self.hass.config_entries.async_entries(DOMAIN)`). HVAC coord crashed during setup with `UnboundLocalError`. All v4.5.11 entities loaded but stayed `unavailable` because their `_get_arrester()` lookups returned None (the arrester was never set up). Decision cycle never ran. User experienced ~hours of confusion before traceback was extracted from the log buffer.

**Recurrence — v4.7.20 (conditional-import blind spot):** v4.7.20's fan-noise
fix-up hoisted `async_dispatcher_send` to a module-top import in `presence.py`
but left bare function-local imports of the same name inside `_run_inference`
(line 4443) and `_handle_face_arrival`. The local import in `_run_inference`
sits inside the **conditional** house-state-change branch, so on every tick
without a state change it never executes — leaving the textually-*later* uses
(`SIGNAL_PRESENCE_ENTITIES_UPDATE` dispatch + the new fan-gate dispatch) unbound
→ `UnboundLocalError` ~every tick. Fixed in v4.7.20.1 by removing the redundant
local imports.

**Blind spot in the original detection heuristic:** the v4.5.11 AST guard
(`TestNoLocalImportShadowsModuleImport`) only flags a re-import when the name is
used *before the import line* (`earliest_use_of(name, before=import_node.lineno)`).
v4.7.20 evaded it because the uses are textually *after* the import line — but the
import is **conditional**, so line order does not imply execution order. A correct
guard for the conditional case must flag ANY bare function-local re-import of a
name that is also module-top-imported, regardless of textual use position (this is
what `test_v4_7_20_1_dispatcher_unbound_regression.py` does for `async_dispatcher_send`).
Note: a generalized "any module-top name" guard currently flags ~14 pre-existing
latent sites in `presence.py` (CONF_* constants, `datetime`, `AnomalyDetector`) —
all non-triggering today; a file-wide cleanup is tracked as backlog rather than a
hotfix expansion.

**Discovered:** v4.5.11.2 (the hotfix); recurred v4.7.20 → fixed v4.7.20.1
**Impact:** Coordinator setup crashes, dependent entities never become operational, user-visible as "feature broken / greyed out"; or (v4.7.20 shape) a per-tick dispatch failure that degrades proactive sensor re-render and breaks downstream signal subscribers
**Severity:** HIGH (silent at code-review time, immediately fatal at runtime)

**Prevention:**
- [ ] AST-walk regression test in every quality test file that scans critical platform files (sensor.py, number.py, switch.py, button.py, every domain coordinator). Test pattern matches the structural detection above.
- [ ] In review: when adding any function-local `from X import Y`, mentally check whether `Y` is already imported at module level. If yes, delete the local import.
- [ ] Default to module-level imports. Function-local imports are only justified for genuine circular-import or lazy-load reasons.

---

### Bug Class #35: Button Entity Missing Refresh Signal ⚠️

**Pattern:** A `ButtonEntity` whose `available` property depends on a runtime-mutable resource (coordinator lookup, attribute presence on a manager, etc.) does NOT subscribe to any refresh signal. Unlike Number / Switch / Sensor entities — which HA re-evaluates on natural state-polling cycles — Button entities only refresh when:

1. They fire (user presses or service call), OR
2. Something explicitly triggers `async_schedule_update_ha_state()`, OR
3. The integration reloads.

If at platform `async_added_to_hass` time the runtime resource isn't ready yet, HA caches `available: False` and the button stays greyed-out **forever** until manual intervention.

**Impact:** A button that conceptually should work (the underlying coord IS available a few seconds later) appears permanently broken in the UI. User assumes the feature is broken; runs `homeassistant.update_entity` to recover; restarts again the next day and the same thing happens. Compounds confusion.

**Detection (source-grep + AST):**
```python
# Pseudocode — see TestButtonAutoRefresh in
# quality/tests/test_v4511_ac_energy_aware_ramp_down.py
for cls in walk_classes(tree):
    if not inherits_from(cls, "ButtonEntity"):
        continue
    has_available_property = has_method(cls, "available")
    has_signal_subscription = any(
        "async_dispatcher_connect" in body
        for method in cls.methods
        for body in [unparse(method)]
    )
    if has_available_property and not has_signal_subscription:
        flag(f"{cls.name}.available depends on runtime resource but "
             f"no refresh signal subscription; risks the stuck-unavailable "
             f"pattern after restart")
```

**Historical Example:**
- **v4.5.11.3:** 9 per-zone AC Ramp buttons (Force / Cancel / Clear Lockout × 3 zones) cached `available: False` after every restart. Numbers/Switch on the same device worked because HA polls their state naturally. Buttons stuck until a manual `homeassistant.update_entity` was issued. Fix: add `async_added_to_hass` to the button class that subscribes to `SIGNAL_HVAC_ENTITIES_UPDATE`; on each signal fire, call `async_schedule_update_ha_state()` which forces HA to re-query `available`. Same pattern HVAC sensors already used.

**Prevention:**
- [ ] Any Button entity whose `available` property depends on a non-static resource (coord lookup, manager attribute, registry walk) MUST subscribe to a refresh signal in `async_added_to_hass`. Pattern:
      ```python
      async def async_added_to_hass(self) -> None:
          await super().async_added_to_hass()
          self.async_on_remove(
              async_dispatcher_connect(
                  self.hass, SIGNAL_X, self._handle_refresh,
              )
          )

      @callback
      def _handle_refresh(self, *_a, **_kw) -> None:
          self.async_schedule_update_ha_state()
      ```
- [ ] Buttons whose `available` is always True (a static button on an always-loaded coord) don't need this — flag in review only when `available` is dynamic.
- [ ] Test fixture: after `async_setup`, simulate a dispatcher fire and assert that the button's `available` re-evaluates.

**Discovered:** v4.5.11.3
**Impact:** Permanent UI greyed-out state until manual intervention; user assumes feature is broken
**Severity:** MEDIUM (the underlying action still works via service call; only the UI is degraded — but user trust is degraded by every restart that recurs)

---

### Bug Class #36: Per-Zone Entity Registration Bypasses ZoneManager Dedup ⚠️

**Pattern:** A platform's `async_setup_entry` iterates the Zone Manager config entry's `zones` dict and creates one entity per home-zone — WITHOUT applying the thermostat-keyed dedup that `ZoneManager.async_discover_zones` does at runtime. When two home zones share a single physical thermostat (common in URA installs where one AC serves multiple "URA zones"), the platform creates parallel sets of per-zone entities pointing at the same physical HVAC zone.

The runtime ZoneManager dedupes correctly (`hvac_zones.py:282-313`): zones sharing a thermostat merge into one `ZoneState` with name `"X + Y"`, union of `ac_load_sensor`, OR of `ramp_zone_enabled`. But platform setup runs BEFORE the coordinator is instantiated, so it can't ask the ZoneManager for the resolved view — it must replicate the dedup logic itself. If it doesn't, the entity surface is wrong.

**Impact:**
- Duplicate per-zone sensors (state, last_action, kwh_rate) for shared-thermostat home zones — same data appears twice
- Zone-ID drift: phantom `zone_4` entities show `unknown` because they reference a zone that ZoneManager never created
- Cross-platform inconsistency: button/number platforms may use a different zone_id derivation than sensor/ZoneManager, breaking unique_id alignment

**Detection (source-grep + AST):**
```python
# AST scan: any platform whose async_setup_entry contains
# `<zm_data_var>.get("zones", {}).items()` for a zm_data_var named
# `merged`, `zm`, `zm_data`, `entry_data` etc. is suspect.
# See _count_zones_dict_loops in test_v4513_1_zone_dedup.py.
```

**Historical Example:**
- **v4.5.12 D7:** Sensor platform iterated Zone Manager `zones` dict and created 4 sets of D7 sensors (state, last_action, kwh_rate) for an install where 2 home zones (Entertainment + Master Suite) shared one thermostat. Live install showed `Zone 4 Status: unknown` (phantom zone). v4.5.13 confirmed the duplication via direct `hass.states.get` output. button.py + number.py also had local dedup helpers but with different zone_id derivations than ZoneManager, creating cross-platform unique_id drift.

**Prevention (Layer 3 — eliminate by construction):**
- A single shared helper `iter_canonical_hvac_zones(hass)` in `domain_coordinators/hvac_zones.py` encapsulates dedup + zone_id derivation. All per-zone platform setup paths MUST call it instead of looping over Zone Manager config independently.
- The helper mirrors ZoneManager's runtime dedup exactly. If runtime dedup ever changes, helper changes too — keep them in lockstep.

**Prevention (Layer 2 — backstop the helper):**
- [ ] AST regression test asserts no platform iterates `<zm_data_var>.get("zones", {})` directly
- [ ] AST regression test asserts every per-zone platform setup contains `iter_canonical_hvac_zones`
- [ ] Source-grep regression test asserts no platform has its own `seen.add(thermostat)` pattern (in-place dedup the helper supersedes)

**Prevention (Layer 1 — review checklist):**
- [ ] When adding a NEW per-zone entity surface (e.g., a future v4.6.x feature adds per-zone binary_sensor), route it through `iter_canonical_hvac_zones` and add a coverage test in `test_v4513_1_zone_dedup.py`
- [ ] Reviewer mentally executes the loop with a 2-home-zones-1-thermostat install case and confirms only 1 set of entities is created

**Discovered:** v4.5.12 (live validation post-deploy) — fix shipped v4.5.13.1
**Impact:** Duplicate per-zone entities, phantom zones with `unknown` state, cross-platform unique_id drift
**Severity:** MEDIUM (no incorrect actions taken — the duplicate sensors read the same source — but UX confused and entity registry polluted)

---

### Bug Class #37: API Contract Change Without Caller Signature Audit ⚠️

**Pattern:** A function's return-value shape (or a constructor's accepted-parameter shape) is changed — e.g., a helper that used to return `{a, b, c}` is extended to return `{a, b, c, d, e}` — without auditing every call site for keyword-unpack compatibility. Call sites using `func(**returned_dict)` against a fixed-signature receiver raise `TypeError: got an unexpected keyword argument 'd'` at runtime, AFTER deploy.

This is a special case of "API contract change broke a consumer" but with a sharp tooth: unlike a renamed key or removed field (which fails noisily at the access point), an extra key only fails when a downstream `**kwargs` spread hits a fixed-signature receiver. The caller looks correct; the receiver looks correct; the bug only shows up at the spread boundary.

**Why source-grep + AST tests typically miss this:** the structural pattern is fine (caller calls helper, gets dict, passes to receiver). The bug is a semantic gap between "helper returns N keys" and "receiver accepts M kwargs." Both are independently correct.

**Impact:**
- Platform setup raises TypeError at integration load time
- Affected entities are `unavailable` after restart (the platform's setup didn't complete for them)
- Other entities on the same platform may load fine if the failure is partial (Python's async_setup_platform handles per-entity failures gracefully in some HA versions)
- Easy to miss in unit tests if those tests only exercise the helper's output, not the integration with the receiver

**Detection (AST):**
```python
# In any platform setup file, look for `func(**returned_dict)` where
# `returned_dict` was assigned from a recently-changed helper.
# Heuristic: AST-walk every Call node; flag any with keywords spread
# (kw.arg is None) where the spread variable is named after a known
# helper output (e.g., zone_spec, config_dict, etc.).
# See test_no_kwarg_unpack_of_zone_spec_in_platforms in
# quality/tests/test_v4513_1_zone_dedup.py
```

**Detection (review):**
When changing a helper's return shape, grep every call site, then read each receiver's signature. Mental-execute the spread.

**Historical Example:**
- **v4.5.13.1 → v4.5.13.1.1:** `iter_canonical_hvac_zones` helper was extended from returning 3 keys `(zone_id, zone_name, climate_entity)` to 5 keys (adding `ac_load_sensor` and `ramp_zone_enabled` for future use). `number.py:71` had `cls = _hvac_zone_kwh_threshold_factory(**zone_spec)` — fixed 3-param signature. Platform setup raised TypeError on restart; all 3 per-zone kWh threshold sliders went `unavailable`. button.py's call site passed `zone_spec` positionally (not unpacked) so it was unaffected. The bug shipped because the review walked helper-correctness and unique_id alignment but didn't grep call sites for `**zone_spec`.

**Prevention:**
- [ ] **Before changing a helper's return shape (adding fields, renaming fields, removing fields):** grep every call site. For each, identify what happens at the receiver — positional pass, keyword spread, attribute access. Audit each.
- [ ] **For helpers used across multiple modules:** add an AST regression test asserting no caller does `**helper_output` against a fixed-signature receiver. The pattern `func(**varname)` for known helper-output variable names should be either blocked or pinned to specific receivers that accept `**kwargs`.
- [ ] **In Tier 1 reviews of helper changes:** include "call-site signature audit" as a mental-execution step alongside the usual edge-case walk. Source-grep tests are not sufficient.
- [ ] **When extending a helper:** prefer adding new fields with default values + only-when-asked semantics over changing the universal return shape. If extending the universal shape, ensure every caller can ignore the extras.

**Discovered:** v4.5.13.1 (live validation post-deploy) — micro-hotfix shipped v4.5.13.1.1
**Impact:** Per-zone tunable sliders unavailable; AC ramp-down feature loses per-zone configurability
**Severity:** HIGH (broken feature affecting tunability; user must roll back or hotfix the same day)

---

### Bug Class #38: Discarded `async_listen` Unsubscribe → Listener Leak Across Reload ⚠️

**Pattern:** A class registers an event-bus listener (`hass.bus.async_listen(...)`) or a periodic timer (`async_track_time_interval(...)`, `async_track_time_change(...)`) and **DISCARDS the unsubscribe callable** that the helper returns. The integration's unload path deletes the class instance from `hass.data` but never calls a teardown method that invokes the captured unsub.

After N reloads of the URA config entry, there are N+1 active listeners — every reload adds one, none get removed. Each fires the same callback for each event, producing N+1 calls per logical event.

**Why it's invisible:** the leak is silent — listeners are bound objects living inside HA's internal `_listeners` dict, with no count exposed to operators. The user only notices via secondary effects (duplicate DB writes, multiple downstream actions per event, etc.) that take weeks or months to surface.

**Impact (TransitionDetector case — v4.5.19):**
- Every reload leaked one `_on_location_change` handler
- Each leaked handler called `_log_transition` → `database.log_transition` → `INSERT INTO room_transitions`
- 11,284 byte-identical duplicate rows out of 134,569 (8.4%) over 90 days
- `_build_priors_from_transitions` aggregates counts WITHOUT timestamp dedup, so duplicates inflated Bayesian priors
- Predictions skewed toward recent transitions (more accumulated reloads = more weight)

**Detection (AST + source-grep):**

```python
# RED FLAG patterns:
self.hass.bus.async_listen("event_name", self._on_event)  # return discarded
async_track_time_interval(self.hass, self._cleanup, delta)  # return discarded
async_track_time_change(self.hass, self._tick, ...)  # return discarded

# CORRECT shape:
self._unsub_bus = self.hass.bus.async_listen("event_name", self._on_event)
# ... plus an async_teardown(self) method that calls self._unsub_bus()
# ... plus the integration's async_unload_entry calls await obj.async_teardown()

# OR for entities (preferred when the registration's lifecycle matches an entity's):
self.async_on_remove(
    self.hass.bus.async_listen("event_name", self._on_event)
)
```

**Detection (audit):**
For every class outside `Entity` subclasses that calls `async_listen`/`async_track_*`, verify:
1. Return value captured into a `self._unsub_*` field
2. Class has an `async_teardown` (or similar release method)
3. The integration's `async_unload_entry` calls teardown for that instance BEFORE removing the instance from `hass.data`

**Historical Example:**
- **v4.5.19:** `TransitionDetector.async_init` at `transitions.py:74` called `self.hass.bus.async_listen(...)` and discarded the return. `__init__.py:2266-2268` deleted the detector from `hass.data` without teardown. Latent for 6+ months across countless reloads. Caught by the v4.5.18 dedup-key widening (which falsified the multi-step hypothesis and pointed at "true duplicate writes" — leading to the listener-leak diagnosis).

**Prevention:**
- [ ] In code review of any class that calls `hass.bus.async_listen`, `async_track_time_*`, or `async_dispatcher_connect`, confirm the return value is captured.
- [ ] In code review of integration unload paths (`async_unload_entry`), confirm every captured unsub is called via a teardown method.
- [ ] If a class is short-lived (matches a single entity's lifecycle), prefer `async_on_remove(...)` to capture cleanup automatically.
- [ ] Test fixture: spin the integration up, reload it N times, assert `len(hass.bus.async_listeners().get("event_name", []))` stays at 1 (or at the expected steady-state count). Mirror the `test_reload_simulation_no_listener_leak` pattern in `test_v4519_transition_detector_teardown.py`.

**Discovered:** v4.5.19
**Impact:** 8.4% byte-identical duplicate DB writes; biased Bayesian priors; could silently affect prediction accuracy on any URA install
**Severity:** HIGH (latent prediction-quality bug; invisible without DB inspection)

---

### Bug Class #39: Schema Mirror Drift in Test Fixtures ⚠️

**Shape:** A test fixture creates an in-memory database by hand-copying CREATE TABLE statements from production into the fixture file. Over time, production schema migrations land but the fixture isn't updated. "Behavioral" tests pass against the drifted fixture but would fail against production.

**v4.6.3 example (Review C, CRITICAL):** `quality/tests/conftest_db.py` hand-typed DDL for `decision_log` and `compliance_log` tables to enable the new `real_schema_db` fixture (v4.6.3's flagship infra). By Tier 2 review the fixture had already drifted from `database.py`: `commanded_state` was renamed `commanded_state_json` in tests, `override_duration_minutes` declared REAL in tests but INTEGER in production, NOT NULL constraints partially missing. Tests using the fixture were validating the test-author's INSERT against the test-author's schema — pure self-consistency. **This is the exact bug class v4.6.3 was meant to prevent (v4.6.1.1-shape NOT NULL constraint mismatch), reproduced in the prevention infrastructure itself.**

**Prevention:**
- Behavioral test fixtures MUST extract schema from production source at runtime (regex over `database.py`, AST walk, or direct import of schema-creation functions).
- Add a regression test that introspects fixture + production schemas via `PRAGMA table_info(...)` and asserts column-set + type equality per table. If anyone hand-edits the fixture to drift again, this test fires.
- Never hand-copy DDL into tests. If extraction is hard, refactor production to expose its schema as an importable function — that's lower cost than the bug class it prevents.

**Discovered:** v4.6.3 (caught by Tier 2-DB Review C before deploy)
**Severity:** CRITICAL when shipping; would have invalidated v4.6.3's entire smoke-test premise

---

### Bug Class #40: Self-Validating Behavioral Tests ⚠️

**Shape:** A test named "behavioral" or "end-to-end" constructs an `_insert_x()` or similar helper that builds its own SQL INSERT/UPDATE/DELETE statement and runs it against a test fixture, then reads back to verify. **The production DAO is never called.** The test validates the test author's INSERT against the test author's schema. Production code can drift in shape (column order, sentinel handling, payload extraction priority chain) and the test will continue to pass.

**v4.6.3 example (Review C, CRITICAL):** `quality/tests/test_v463_behavioral_dao.py` originally defined `_insert_anomaly()` that built INSERT VALUES tuples in test code. The production `database.save_anomaly_event` has subtle priority-chain logic for reading metric fields (`event.observed_value` → `payload.get("observed_value")` → `payload["extra"].get("observed_value")`). The self-validating test could not catch the B1 CRITICAL where emit sites buried metric values under `payload["extra"]` and the DAO read from top-level — producing 0.0 sentinels in NOT NULL columns at the v4.6.3 boundary.

**Prevention:**
- Behavioral tests MUST call the production DAO/function under test. If the DAO is hard to instantiate without a real `hass`, refactor it to accept a connection parameter or expose a testable seam.
- Grep behavioral test files for raw SQL (`INSERT INTO`, `UPDATE`, `DELETE FROM`). Any hits in a file named `*_behavioral*` or `*_dao*` are suspect.
- Add a meta-test: `test_behavioral_tests_call_production_dao` that AST-walks the behavioral test files and asserts every test ends in a call to a production module's function.

**Discovered:** v4.6.3
**Severity:** CRITICAL — invalidates the test's claim to be "behavioral"; allows production drift to pass tests silently

---

### Bug Class #41: Dedup-Mask via Low-Cardinality Description ⚠️

**Shape:** A logging or notification pathway dedups events by a key built from `(coordinator, action, room, description)`. When `description` is a static string for a given event type, distinct events of the same type within the dedup window silently coalesce. The original event is logged once; subsequent distinct events are dropped. **The underlying DB write may still succeed, but downstream signals (refresh dispatchers, NM hooks) do not fire** — sensors that consume those signals under-refresh.

**v4.6.3 example (Review A, HIGH):** `activity_logger.py:147` builds dedup key from `(coordinator, action, room, description, importance)` over a 60-second window. The initial v4.6.3 build emitted compliance violations with description `"Compliance violation: <device>"` and NM dispatches with `"NM alert dispatched: <channel>"` — both static for a given device/channel. Burst violations of the same device within 60s coalesced silently. `anomaly_log` rows still wrote (different code path), but `SIGNAL_ACTIVITY_LOGGED` didn't fire for the deduped ones, so `URARecentAnomaliesSensor` under-refreshed and the HA Logbook missed entries.

**Prevention:**
- Descriptions for events that pass through a dedup layer MUST include an event-unique distinguisher: `z_score`, `event_id`, `timestamp_iso[:19]`, source anomaly id, or some other variable component.
- Better: dedup keys for "notable" or "distinct event" pathways should NOT include `description` at all — dedup should be on structured event identity (coordinator + type + scope + bucketed-time), not free text.
- Audit emit sites: grep for `_logger.log(...description=` and `activity_logger.log(...description=` in coordinator code; any static-string description in a high-frequency emit path is a dedup mask risk.

**Discovered:** v4.6.3 (caught by Tier 2-DB Review A before deploy)
**Severity:** HIGH — silent under-refresh of downstream signal consumers; sensors look stale without obvious cause

---

### Bug Class #42: Lambda + async_create_task in HA Scheduler Callback 🚨

**Shape:** A lambda wrapping `self.hass.async_create_task(self._some_coroutine())` is passed to an HA scheduler API (`async_track_time_interval`, `async_track_time_change`, `async_call_later`). HA's `HassJob` machinery inspects the callable to determine if it is a coroutine function, but **lambdas are never recognized as coroutine functions**. HA's frame helper then flags a thread-safety violation ("calls async_create_task from a thread other than the event loop, which may cause crash or data corruption"). **The coroutine returned by the inner `async_create_task` call is silently never awaited** — scheduled work simply does not run. Sensors show stale data; digests never fire.

**v4.6.15 example:** 5 sites used `lambda _now: self.hass.async_create_task(self._async_refresh())` as the callback for `async_track_time_interval` (3 telemetry sensors added in v4.6.13 — `CoordinatorOverrideFrequencySensor`, `CoordinatorComplianceRateSensor`, `URADBSizeSensor`) and `async_track_time_change` (2 NM digest schedulers added in v3.6.29 — morning + evening digests). All 5 silently stopped refreshing. Correlated with multiple HA-core crashes on 2026-05-26 (the live `system_log` showed 18 frame-helper warnings per boot before the fix).

**Sibling pattern (v4.6.3.1):** `async_create_task` called from a dispatcher signal handler fired by a non-event-loop thread. Same frame-helper violation, different entry point. Fixed in v4.6.3.2 by switching to `hass.add_job`. Root cause is the same: calling `async_create_task` outside the event-loop-thread contract.

**Prevention:**
- **Timer/scheduler callbacks:** pass coroutine functions DIRECTLY to HA scheduler APIs: `async_track_time_interval(hass, self._async_method, interval)`. HA's `HassJob` wraps them with `HassJobType.Coroutinefunction` correctly.
- **Closures with bound args:** use `functools.partial(self._async_method, arg1, arg2)`. HA's `get_hassjob_callable_job_type()` explicitly unwraps partials before introspection, so this works regardless of Python version.
- **Dispatcher-signal sync callbacks:** use `self.hass.add_job(coroutine)` instead of `self.hass.async_create_task(coroutine)`. `add_job` is thread-safe (uses `call_soon_threadsafe` internally) and stays correct whether the dispatcher fires on-loop or off-loop.
- **NEVER** wrap in `lambda: hass.async_create_task(...)` — this pattern is always wrong for scheduler callbacks.
- **AST regression test:** `quality/tests/test_v4615_threadsafety.py::test_no_lambda_wrapping_async_create_task` walks the URA tree and asserts no lambda body contains an `async_create_task` attribute call. Catches reintroduction at CI time.

**Detection:**
- **Static:** AST grep for `lambda` nodes containing `async_create_task` attribute calls.
- **Live:** `ha_get_logs(source="system", search="universal_room_automation")` for entries matching `"calls async_create_task from a thread other than the event loop"`. Zero hits = clean.
- **Behavioral evidence:** `RuntimeWarning: coroutine '<...>._async_refresh' was never awaited` (in mock/sqlalchemy traces) — the coroutine is created but the task never reaches the loop.

**Discovered:** v4.6.15 (thread-safety hotfix, 2026-05-26) — Tier 2-DB scale, 3 parallel reviewers.
**Severity:** CRITICAL — silent data staleness + correlated HA-core crashes.

---

### Bug Class #43: Bookkeeping Short-Circuit Defeated by External State Change ⚠️

**Shape:** A control loop maintains a "did we do this?" bookkeeping set (e.g., `_paused_by_us`). On each tick, the loop short-circuits if the ID is already in the set: `if state["is_on"] and evse_id not in self._paused_by_us`. An external actor (user, HA automation, another integration) changes the underlying device state between ticks. The bookkeeping set still says "we already handled it," so the loop skips re-issuing the control command. Policy is silently defeated without any log signal.

**v4.7.x example (D1, v4.7.x EV TOU Hardening):** `energy_pool.py:EVChargerController.determine_actions()` had `if state["is_on"] and evse_id not in self._paused_by_us`. A user who manually re-enabled a paused EVSE switch in HA would cause URA to silently stop enforcing the TOU pause — the bookkeeping set believed the device was already correctly handled. No log warning, no sensor alert. Cost: $1/hr grid charging at mid-peak rate.

**Fix:** Remove the bookkeeping guard from the enforcement path. The control loop must re-issue the command idempotently on every tick during the active policy period. Use the bookkeeping set only for *resuming* (we only resume EVSEs we paused), not for *enforcing* (we always re-enforce if policy is active). Provide a separate, explicit admin override path (e.g., a button + timed window) for legitimate bypasses.

**Detection:** grep for `if state["is_on"] and <entity_id> not in self._paused_by_<reason>` in any decision-cycle path. The guard is correct for resume logic; it is incorrect for enforcement logic.

**Related:** Bug Class #23 (observation mode gating), where policy bypasses are intentional but must be explicit.

**Discovered:** v4.7.x (2026-05-27 live cost-bleed incident; EV charging at mid-peak after manual EVSE re-enable)
**Severity:** HIGH — silently defeats a cost-control policy with no user-visible signal

---

### Bug Class #44: Cross-File sys.modules Pollution in Test Harness ⚠️

**Shape:** Test files use `sys.modules.setdefault(name, mock)` at module-import scope to stub HA dependencies before loading production code. When pytest collects multiple such files in one process, the first-loaded file wins the `setdefault` race — every subsequent file silently inherits the first file's mock. If the first file froze `dt_util.utcnow` to a fixed sentinel, all later files see that frozen clock regardless of their own mock setup.

**v4.7.x example (WPM-C4, Cycle A reviewer fix-up):** `test_v47x_ev_tou_hardening.py` uses `_FIXED_NOW = datetime(2026, 5, 27, 14, 0, 0, tzinfo=timezone.utc)` and installs it via `setdefault("homeassistant.util.dt", ...)`. When pytest collects EV TOU before weather-manager (alphabetical), the frozen clock propagates. `test_stale_entity` in the weather-manager test computed staleness as `(frozen_time - state.last_changed)` — because `_utcnow()` called `datetime.now()` (live) but production code called `dt_util.utcnow()` (frozen), the staleness delta was 0 hours instead of 8 hours, and the health check returned HEALTHY instead of STALE. In reverse collection order, EV TOU's `switch.py` failed with `ImportError: cannot import name 'async_call_later'` because the weather-manager test's `homeassistant.helpers.event` mock (lacking `async_call_later`) won the `setdefault` race.

**Two sub-patterns:**
1. **Frozen-time contamination:** File A installs a fixed `utcnow` via `setdefault`; File B's staleness tests receive wrong age calculations.
2. **Missing-attribute contamination:** File A's minimal `helpers.event` mock (missing `async_call_later`) wins `setdefault`; File B's switch load fails with `ImportError`.

**Fix:**
- Force-set (`sys.modules[name] = ...`) every mock that is safety-critical (timestamps, event helpers with specific method requirements) AFTER the `setdefault` loop in every test file. This ensures each file's mocks win regardless of collection order.
- For frozen-time tests: always use `sys.modules[name] = ...` (not `setdefault`) for `homeassistant.util.dt`.
- For live-time tests: additionally verify that the test helper (`_utcnow()`) calls `datetime.now()` directly, not via `sys.modules["homeassistant.util.dt"].utcnow()`, so it cannot be poisoned.
- Long-term: extract shared HA mock setup into `conftest.py` fixtures with per-module isolation and restore-on-teardown.

**Detection:**
- **Static:** Grep for `sys.modules.setdefault("homeassistant.util.dt"` in multiple test files — if more than one file registers a `utcnow` mock this way, there is an ordering race.
- **CI canary:** Run `pytest file_A.py file_B.py` AND `pytest file_B.py file_A.py` as separate jobs. Both orderings must pass.
- **Behavioral:** A staleness/age test that passes in isolation but fails when another test file runs first is the canonical symptom.

**Regression guard:** `quality/tests/test_v47x_weather_manager.py::TestDtUtilIsolation::test_weather_utcnow_helper_returns_live_time` asserts that the weather test's `_utcnow()` helper is not redirected to the EV TOU sentinel.

**SUITE-HYGIENE-1 update (2026-08-11).** `quality/tests/conftest.py` now installs an autouse module-scoped fixture (`_ura_sys_modules_snapshot`) that snapshots the test-synth prefix subset of `sys.modules` at each test module's setup and, at teardown, rebinds any REPLACED baseline value back to its original object. The containment is deliberately asymmetric: **REPLACED keys are restored** (the actual pollution vector — e.g. `_ura_pollute_probe` swapped from SEED to REPLACEMENT and back), but **ADDED keys are NOT popped** — the add-once/reuse-many contract many test loaders depend on (`if "ura_hvac_under_test" in sys.modules: return sys.modules[...]`) is preserved by design. Prefix scope: `_ura_`, `_dp_`, `_nm_`, `ura_`, `camera_resolver_`, `energy_tou`, `kanban_render`, `_provenance_harness`, `_reconcile_harness`, `_energy_bootstrap`. `homeassistant.*`, `aiosqlite`, `custom_components.*` are DELIBERATELY EXCLUDED — a wider prefix set was measured to fix 7 pre-existing failures but cause 7 new regressions (net zero) because many sibling tests share HA stubs installed by whichever loader ran first. Env-gated canary: `URA_SYSMODULES_CANARY=1` prints per-module pollution deltas (added/replaced counts + sample keys attributed to the offending module) to stderr; `URA_SYSMODULES_CANARY_STRICT=1` promotes any pollution detection to a `RuntimeError`. Regression anchor: `test_z_sysmodules_probe_0/A/B.py` — three collated files that seed, replace, and identity-assert the baseline object; if the restore-loop in `_restore_poison` is ever weakened or removed, probe_B REDs immediately. Verified 2026-08-11 by mutation drill (`for k, v in baseline.items(): if sys.modules.get(k) is not v: sys.modules[k] = v` removed → probe_B fails; restored → probe_B passes).

**Discovered:** v4.7.x Cycle A reviewer fix-up (2026-05-27); containment fixture SUITE-HYGIENE-1 (2026-08-11)
**Severity:** HIGH — silent test correctness failures; cross-file contamination is invisible unless both orderings are tested

---

### Bug Class #45: Lambda Closure Captures Stale Local Variable 🚨

**Shape:** A `lambda` is created inside a method (or passed as a callable argument) that captures a local variable by name. The local variable is recomputed on every call to the outer method, but the lambda captures the binding at the moment of its first creation — subsequent recomputations of the outer local do not update what the lambda reads.

This is a Python-specific variant of Bug Class #14 (Config Snapshot Staleness). Class #14 describes reading options once at `__init__`; Class #45 describes reading options once at the time the lambda is first created, even though the lambda appears inside a method that runs repeatedly.

**v4.7.1 example (CRIT A1/B1/C1):** In `energy.py::_async_evaluate_dynamic_presets`, the OverrideEngine was constructed with `get_options=lambda: cm_options`, where `cm_options` was a local variable computed by looking up the CM config entry. On subsequent ticks, the method re-ran and recomputed `cm_options`, but the lambda captured the value from the first execution. After a CM options change (e.g., slider adjustment), the engine continued reading the initial snapshot.

```python
# WRONG: lambda captures the local 'cm_options' at first creation
engine = OverrideEngine(get_options=lambda: cm_options)

# CORRECT: bound method re-reads entry.options on every call
engine = OverrideEngine(get_options=self._get_cm_options)
```

**Why it's easy to miss:** The lambda appears syntactically adjacent to the recomputed local, making it look like it always reads the fresh value. The bug is invisible in unit tests that only exercise the lambda once per test.

**Fix:**
- Replace `lambda: local_var` with a bound method `self._get_XXX()` that re-fetches from the source on every call (see `_get_cm_options` in `energy.py`).
- Never capture a computed config dict in a lambda; instead, capture `self` (which is stable) and fetch from `self.hass.config_entries` inside the callable.

**Detection:**
- **Static:** Grep for `lambda:` inside methods that also contain a `for entry in ... config_entries ...` lookup — any lambda that references the local produced by that lookup is suspect.
- **AST walk:** Check that no `lambda` expression references a name that is also the target of an assignment inside the same function body.
- **Behavioral:** A slider/number entity that appears to accept input but whose underlying logic ignores the new value after the first evaluation tick.

**Relationship to existing classes:**
- Bug Class #14 (Config Snapshot Staleness): same root cause (stale config), different mechanism (lambda vs init-time read).
- Bug Class #24 (Lambda/Closure Scope Escape): similar name but different problem — #24 is about loop variable capture in closures; #45 is about local variable capture in method-scoped lambdas passed as callables.
- Bug Class #32 (Form Field With No Runtime Reader): companion class — #32 is when the write path is missing; #45 is when the read path is stale.

**Discovered:** v4.7.1 fix-up, Cycle B Tier 2-DB review pass (Reviewers A, B, C all flagged it at CRITICAL)
**Severity:** CRITICAL — config changes silently ignored; no error, no log; indistinguishable from correct behavior during initial testing

---

### Bug Class #46 — `async_update_entry` from within `async_setup_entry` triggers re-entrant reload

**Shape:** A migration helper calls `hass.config_entries.async_update_entry(entry, options=...)` while still inside `async_setup_entry`. HA's update_listener machinery fires the registered update callback, which typically reloads the entry. On cold install or first boot after upgrade, the double-pass through `async_setup_entry` can blow HA's 120s bootstrap-2 budget, surfacing as `CancelledError: Global task timeout: Bootstrap stage 2 timeout` at whatever `await` happens to be running when the budget hits zero — NOT necessarily the actual slow path.

**v4.7.4 example:** Migration helper at `__init__.py:2319` set `CONF_ZONE_DYNAMIC_PRESET_CUSTOMIZE_BUCKETS=True` for zones with saved per-bucket cells, then called `async_update_entry`. On cold HA boot after HACS upgrade, the reload re-entered setup; user's HA bootstrap-2 timed out at TOU engine load on first boot. Second boot worked because migration already persisted → idempotent no-op.

**Prevention:** Do NOT call `async_update_entry` from anywhere in the setup path — including deferred tasks fired during bootstrap-2. The canonical fix is to derive migrated values lazily at read time (e.g., in the config-flow schema builder) instead of persisting them eagerly. This avoids the update_listener chain entirely. The value then persists naturally the next time the user saves the form.

**Detection:**
- Static: grep for `async_update_entry` calls textually inside `async_setup_entry` body. Most should be moved out entirely, not just deferred.
- Live: `Bootstrap stage 2 timeout` in HA core log with traceback pointing to `async_setup_entry` is the symptom; the file:line in the trace is often misleading (catches whatever await is running).

**Severity:** HIGH on cold install only; subsequent boots succeed because the migration is idempotent. Worst-case: user can't recover without SSH-level restart or HACS rollback.

**Incomplete fix incident (v4.7.4.1 → v4.7.4.3):**
v4.7.4.1's first attempt deferred the `async_update_entry` call via
`hass.async_create_task`, but the deferred task still triggered the same
reload chain — `async_setup_entry` still ran twice within the same
bootstrap-2 budget window. v4.7.4.3 shipped the true fix: drop the
migration entirely and derive the flag lazily at read time. **The
canonical fix for this bug class is to AVOID `async_update_entry` from
ANYWHERE in the setup path — including deferred tasks fired during
bootstrap-2 — by deriving migrated values at read time instead of
persisting them eagerly.**

**Filed 2026-05-28** after v4.7.4 first-boot incident.

**When `async_update_entry` IS safe in `async_setup_entry`:**
The following conditions make an `async_update_entry` call within the integration
setup path safe from the re-entrant reload hazard:

1. **Called before `entry.add_update_listener(...)` is registered.** If no
   update_listener has been registered yet, `async_update_entry` cannot trigger
   a reload. The 7 migration calls in `__init__.py` (lines 621, 658, 676, 689,
   701, 740, 1087) all fire before the listener is registered at line ~2526 and
   are therefore safe. If the `add_update_listener` call is ever moved earlier
   in the setup sequence, those calls become Bug Class #46 violations.

2. **Called from outside `async_setup_entry` entirely** (e.g., from a service
   handler, a post-startup deferred task that runs after bootstrap-2 closes, or
   an OptionsFlow `async_create_entry` handler). These are safe because
   bootstrap-2 has already completed by the time they fire.

Outside of these two conditions, treat any new `async_update_entry` call inside
the setup path as a Bug Class #46 violation and use lazy derivation instead.

---

### Bug Class #47 — Lazy Canonical Resolution UI Surface Violation

**Symptom.** A UI surface (config flow, options flow, panels, services) calls
`iter_canonical_hvac_zones` and presents the user with a merged canonical
label (e.g., `"Entertainment + Master Suite"`) that the user can't reconcile
against their own configuration. Saves under the merged key silently drop
half the data when read back through the raw `entry.options["zones"]` shape.

**Sub-class (post-review v4.7.5):** zone names that contain the literal
`" + "` substring collide with the canonical merge separator emitted by
`hvac_zones.py:788` (`f"{existing['zone_name']} + {zm_zone_name}"`). The
read-side split fallback in `energy.py` cannot distinguish a real
user-chosen name from a synthesized merge label. Fix: reject `" + "` in
zone names at config-flow validate time (see `config_flow.py`
`_ZONE_NAME_PLUS_SEPARATOR_RE`).

**Locked by:** `quality/tests/test_v475_d3_canonical_runtime_only.py`
(AST-scan asserts `config_flow.py` does not import or call
`iter_canonical_hvac_zones`) and the zone-name validator in
`async_step_zone_setup` / `async_step_zone_rooms`.

**Fix pattern.** Derive sibling sets locally from `entry.options["zones"]`
(see `_get_shared_thermostat_siblings`). Never persist a derived view.

---

### Lazy Canonical Resolution (architectural rule, v4.7.5)

**Principle.** The HVAC coordinator's canonical zone merge
(`iter_canonical_hvac_zones` in `domain_coordinators/hvac_zones.py`) is a
*runtime-only* concept. Any UI surface (the config flow, options flow handlers,
panels, services that render zone choices to the user) MUST show the raw house
zones from `entry.options["zones"]` and MUST NOT call `iter_canonical_hvac_zones`.

**Mirror to Bug Class #46.** Class #46 says: never persist a derived view
eagerly via `async_update_entry` inside `async_setup_entry`. Lazy Canonical
Resolution says: never persist or render a derived view (canonical zone label)
in the UI either. Derive lazily at read time — once on the runtime path, in
the coordinator that needs it.

**Enforcement.**
1. `iter_canonical_hvac_zones` callers are restricted to:
   - `domain_coordinators/` (coordinator runtime + per-tick evaluation)
   - per-zone platform setup in `button.py`, `number.py`, `sensor.py`
     (Bug Class #36 dedup)
   - `quality/tests/`
2. `config_flow.py` MUST NOT import or call `iter_canonical_hvac_zones`.
   AST-locked by `quality/tests/test_v475_d3_canonical_runtime_only.py`.
3. When a runtime consumer needs zone-config data for a canonical merged
   label, it MUST resolve back to a constituent raw house zone — split the
   merged name on `" + "` and pick the first one present in
   `entry.options["zones"]`. The Option C auto-mirror (v4.7.5) guarantees
   identical data across all sibling house zones, so the choice is
   deterministic.

**Reference:** see `energy.py::_async_evaluate_dynamic_presets` (`zone_data =
zm_zones.get(zone_name, …)` + `" + "` split fallback) and
`config_flow.py::_get_shared_thermostat_siblings` (computes sibling sets
locally without ever calling the merge function).

**Filed 2026-05-29** after v4.7.5 build (PLANNING_v4.7.5_zone_manager_ux.md
§D3).
---

### Bug Class #48 — Transient-sensor over-trust during reliable-truth-says-otherwise periods

**Symptom.** A persistent, high-confidence signal (phone tracker, BLE proximity,
geofence) reliably reports a state (away, asleep, etc.), but a transient
high-variance signal (camera person-classifier, mmWave bounce, PIR ghost) keeps
firing positive. Code treats the transient signal as authoritative, ignoring the
persistent counter-evidence. Result: state oscillation and downstream
re-actuation storms (HVAC presets flip, fans cycle, notifications page).

**Exemplar 1 — v4.7.13 (sleep-state).** Master bedroom mmWave drops a motionless
sleeper. Zone aggregator goes vacant. Zone preset flips `sleep → away`. Setpoint
shifts. Fan re-evaluates and changes speed. Sleeper shifts slightly, mmWave
re-acquires. Cycle repeats 4–8× per night. Fix: during `house_state == "sleep"`,
`ZoneAnyoneBinarySensor.is_on` falls back to `person.state == "home"` for any
`zone_persons` entry. Three-location short-circuit at `aggregation.py:3178`,
`hvac.py:915`, `hvac_fans.py:342`. Tier 1 ~40 LoC.

**Exemplar 2 — v4.7.14 (away-state).** All 4 phone trackers `not_home` AND
Bermuda healthy AND `person.*` all `not_home`. Frigate `*_person_detected` keeps
firing on shadows/objects (classifier model false-positives). URA's
`StateInferenceEngine.infer()` has no person-tracker veto path —
`person_coordinator.data` reports `location="away"` for every tracked person,
but `presence.py:1502` explicitly filters that out as if it carried no
information. House state bounces `away → arriving → home_day → away` every
60–90s. Fix: compute `all_tracked_persons_away` at `_run_inference`, pass to
`infer()` as a new kwarg, veto camera-driven occupancy when
`all_tracked_persons_away AND unidentified_count == 0` (guest path preserved).
`presence.py:1896-1922` + `presence.py:403-414` + `presence.py:1992-1998`.
Tier 1 ~78 LoC.

**Common shape.**
- Reliable signal: phone tracker / geofence / BLE / configured person list
- Transient signal: camera person-classifier / mmWave / PIR
- Bug: transient drives the decision; reliable signal's negative case is
  explicitly discarded as "no information" rather than treated as a veto

**Fix pattern.** Always provide a path for the reliable signal's negative case
to **veto** the transient signal's positive case, gated by:
1. The reliable signal must be **confirmed-empty**, not absent
   (`tracked_count > 0` guard for empty-config fail-safe).
2. The transient signal's legitimate use cases must be preserved
   (e.g., `unidentified_count == 0` to keep guest detection working).
3. Conservative bias: `"unknown"` states do NOT trigger the veto — only
   confirmed-away.

**Detection.** Live evidence is the activity stream bouncing through transient
states (e.g., `away → arriving → away` cycles every 60–90 s) while the reliable
signal is monotonically stable.

**Filed 2026-05-30** after v4.7.14 build, reviewer-recommended in
`v4.7.14_review_tier1.md`. v4.7.13 retro-classified as the first exemplar.

---

### Bug Class #49 — Tuple shape assumption drift

**Symptom.** A caller indexes into a tuple returned by an upstream accessor
using a mental model that disagrees with the accessor's canonical
contract. Tests built by the same author at the same time encode the
same wrong assumption, so the test suite ratifies the bug instead of
catching it. The change ships green, runs without raising, but produces
silently-wrong values that bias downstream decisions in a way only a
domain reviewer cross-checking against the canonical contract can spot.

**Exemplar — v4.7.16.3 (DPM baseline derivation).** The hotfix replaced
broken `getattr` probes in
`WeatherProviderManager._get_zone_baseline_high()` with a call to the
canonical `PresetManager.get_seasonal_setpoints(preset)` accessor.
The accessor returns `(cool_setpoint, heat_setpoint)` — authoritative at
`hvac_const.py:283` and `hvac.py:1190-1198` (which destructures
`baseline_cool, _baseline_heat = baseline`). The builder indexed
`pair[1]` (heat) instead of `pair[0]` (cool, which IS the cool_high
needed). DPM ran with baseline=70°F instead of 77°F → `delta = 91 − 70
= 21°F` → EXTREME bucket instead of intended `91 − 77 = 14°F` → HOT
bucket. Three accompanying tests asserted `pair[1]` and `"(cool_low,
cool_high)"` — all green, all wrong. Bug shipped to production. Caught
only by the retroactive Tier 1 review (which had been skipped pre-deploy).

**Common shape.**
- Upstream accessor has a canonical tuple-shape contract documented at
  exactly one location (e.g., a module-level constant's comment).
- Caller adds a new use-site that indexes the tuple by position.
- Caller's tests assert the indexing in source-grep style, encoding the
  same mental model the source uses.
- No site cross-references the canonical contract.

**Fix pattern.**
1. Source-grep tests that index a tuple by position MUST also include a
   parallel test that asserts the canonical contract at the upstream
   site (so a future refactor that swaps tuple order fails both tests
   in tandem rather than silently passing the caller's local belief).
2. Where multiple consumers index the same tuple, write a single
   "tuple-shape agreement" test that pins ALL of them together. The
   v4.7.16.4 fix-up file pattern is the reference:
   `quality/tests/test_hotfix_v4_7_16_3_dpm_baseline.py::TestTupleShapeAgreement`
3. When the canonical contract is documented in a comment at the
   source-of-truth (e.g., `hvac_const.py:283`), lock that comment with
   a test assertion so deletion of the comment is also caught.

**Detection.** The bug is **invisible at runtime** — no exception, no
log warning, no wrong-type error. Only behavioral drift in a downstream
metric (here: bucket classification one bucket hotter than spec) reveals
it. Standard Tier 1 review against the canonical consumer would catch
it in 30 seconds (the canonical consumer at `hvac.py:1190-1198` is two
lines from a comment that explicitly says "cool is the high"). The
reviewer's value is precisely this cross-reference.

**Procedural lesson.** v4.7.16.3 shipped without the Tier 1 review pass
that CLAUDE.md mandates. The retroactive review (run after deploy at
operator request) caught the CRITICAL within minutes. **The no-review
breach caused real harm:** users running v4.7.16.3 between deploy and
the v4.7.16.4 fix-up had DPM biased one bucket hotter than spec. The
operator-warning-as-mitigation in the README is not a system-level
safeguard. Filed 2026-06-01 alongside v4.7.16.4 fix-up.

### Bug Class #50 — Long-lived subscription stored in a list cleared by a periodic rebuild

**Symptom.** A subscription that must live for the lifetime of a
coordinator is appended to an unsubscribe-list that some OTHER routine
clears and rebuilds wholesale on a recurring trigger (options-flow save,
config-entry update, signal-subscription refresh). The long-lived sub is
silently torn down — at first refresh and again on every rebuild — and
never re-added, because the rebuild routine only knows about its own
subscription set. No exception, no log: the edge simply stops arriving.

**Exemplar — occupancy-substrate unification (B-C1).** The room
coordinator's `SIGNAL_SUBSTRATE_KIND_CHANGED` subscription (its Tier-1
fast-path that drives the HVAC away-flip) was appended to
`self._unsub_signal_listeners`. But `_update_signal_subscriptions()` —
called once during setup AND on every options-flow save via the
`add_update_listener` callback — clears that list wholesale and rebuilds
ONLY the M2 trigger/AI-rule signal set. Net effect: the substrate edge
was clobbered immediately at first refresh, leaving the room tier on the
30s poll with zero Tier-1 substrate edges, and re-clobbered on every
options save. The lux direct listener survived only because it lived on a
different list (`_unsub_state_listeners`). Runtime-invisible; the build
shipped green because the cycle tests didn't simulate an options-save
between substrate setup and a substrate dispatch.

**Common shape.**
- Two (or more) categories of subscription share one unsub list.
- One category is rebuilt periodically (clear-then-readd) by a routine
  scoped to only that category.
- A long-lived sub from the OTHER category is appended to the shared list
  and is collateral damage of the rebuild.

**Fix pattern.**
1. Give each independently-managed subscription category its OWN unsub
   list (`_unsub_substrate_listeners` separate from
   `_unsub_signal_listeners`). The rebuild routine touches only its own
   list.
2. Tear every list down in the SAME places (reload-clear,
   `async_unload_entry`) — grep that the new list is cleared everywhere
   the sibling lists are.
3. Add a behavioral regression test that fires the rebuild routine
   BETWEEN setup and a dispatch, and asserts the long-lived edge still
   reaches its handler. A source-grep "is it on the right list" test is a
   useful supplement but does not prove survival — only a clobber
   simulation does.

**Detection.** Invisible at runtime. The tell is structural: any time a
new long-lived subscription is appended to a list, check whether ANY
routine clears that list on a recurring trigger. If so, it needs its own
list. Filed 2026-06-05 alongside the occupancy-substrate fix-up.

---

### Bug Class #51 — Day-Boundary-Blind TOU Decision ⚠️

**Symptom.** A charging or load decision branches on the *current* TOU
period and acts on an adjacent-or-upcoming-period assumption ("hold for
upcoming peak", "drain before off_peak", "pre-charge before mid_peak")
without a real-time, midnight-crossing, season-aware lookahead. The
decision fires identically for both halves of a *bracketed* period
(pre/post-peak), because the branch only knows it's "in mid_peak" — not
whether the peak it's bracing for is ahead or behind it. Boundary cases
add a second failure mode: at the last day of a season, "look at today's
schedule" yields wrong answers for the post-midnight hour.

**Exemplar — summer mid_peak hold (this cycle).** The summer schedule is
`off_peak (0,14) + mid_peak (14,16) + peak (16,20) + mid_peak (20,21) +
off_peak (21,24)`. The pre-fix battery strategy unconditionally HELD the
battery during summer mid_peak "for the upcoming peak". Correct PRE-peak
(14-16) — wasteful POST-peak (20-21) where off_peak is one hour away and
tomorrow's solar will refill. The branch had no way to ask "is a real
peak still ahead before off_peak resumes?" so it fired the same code
path either way.

**Common shape.**
- A bracketed schedule (pre-X / X / post-X) where the bracket periods
  are the same TOU name.
- A decision that says "in period Y → assume X is upcoming" without
  asking the schedule whether X is actually upcoming from THIS hour.
- A schedule that crosses midnight and/or a season boundary, so naive
  "scan today's table" wrap-around silently uses the wrong table.

**Fix pattern.**
1. Add a real-time forward-walking helper on the rate engine that asks
   the question the decision actually needs (e.g.
   `peak_ahead_before_offpeak`), walks hour-by-hour, and is inherently
   season/midnight-safe because it re-derives season+period from the
   datetime on every step.
2. Make `get_next_transition`-style wrap helpers consult the NEXT day's
   season table, not today's, when they cross midnight.
3. Gate the decision on the new helper; preserve legacy fallback when
   no engine is wired (non-arbitrage harnesses cannot discriminate).
4. Test pre- AND post-bracket cases as DISTINCT tests — a single
   "during mid_peak" test will fire the same branch as production and
   miss the bug. Add exact-boundary-hour tests derived from the
   schedule, not literals (Bug Class #44 fixture authority).

**Detection.** Search for branches like `if period == "mid_peak":` or
`if current_period in ("peak", "mid_peak"):` followed by a hold/drain
decision that does NOT call a forward-walking helper. The corresponding
`peak_ahead_before_offpeak` / `get_next_high_rate_transition` calls
should be visible in the branch. Filed 2026-06-07 alongside the
summer mid_peak gate fix. First instance: summer mid_peak hold
(`energy_battery.py:~1031`).

---

### Bug Class #52 — RestoreEntity unavailable-coercion ⚠️

**Symptom.** A `RestoreEntity.async_added_to_hass` does
`target = last_state.state == "on"` (or analogous `== "1"` / `== <enum>`)
without first guarding against `unavailable` / `unknown`. When the
previous run wrote `unavailable` to `core.restore_state` (boot races,
integration outages, or any other reason an entity was unavailable at
shutdown), the next boot silently coerces that to **False**, then either
`setattr`s False onto a coordinator field or writes False to its own
`_is_on` attribute. Result: a switch the user intended ON, and that the
constructor / `entry.options` correctly seeded ON, silently flips OFF.
The user has no signal — no error, no log, no repair issue — until they
notice automation is no longer running.

**Exemplar — EC sub-switches (this cycle's incident).** On 2026-06-12,
an Envoy LAN outage produced a boot where EC failed to register (Bug
class #B from the cycle). The 6 EC sub-switches stored `unavailable`
into RestoreEntity state. The next boot, the factory at
`switch.py:617-648` ran `target = last_state.state == "on"` →
`target=False` → `setattr(energy, attr_name, False)` for every switch.
All 6 intended-ON switches (grid arbitrage, EV TOU management, EVSE
solar-aware, grid import cap, dynamic preset overrides, solar HVAC
banking) silently flipped OFF; manually re-enabled at 06:15 Z.
`HVACDynamicPresetSwitch` at `switch.py:1040-1075` had the identical
pattern and the identical risk.

**Common shape.**
- A `RestoreEntity` subclass.
- An `async_added_to_hass` that reads `last_state = await self.async_get_last_state()`.
- A guard for `last_state is None` (first install), but NO guard for
  `last_state.state not in ("on", "off")` (or analogous valid-states).
- A subsequent `setattr` to a coordinator OR a `self._is_on =`
  assignment that overrides a correctly-seeded constructor / options value.

**Fix pattern.**
1. Immediately after the `last_state is None` check, add:
   ```python
   if last_state.state not in ("on", "off"):
       _LOGGER.info(
           "Skipping RestoreEntity restore for %s — last_state=%s — "
           "keeping options-seeded value %s",
           self.unique_id, last_state.state, current_value,
       )
       return
   ```
   Treat skip identically to the first-install branch: the constructor /
   `entry.options` / default is the source of truth; no restore is
   applied, no deferred-restore retry is scheduled.
2. For multi-state entities (select, sensor with enum states) use the
   same guard against the entity's valid states set, not just
   `("on", "off")`.
3. CRITICAL: do NOT leave `_deferred_restore=True` when skipping — that
   would mean a later SIGNAL_*_READY fire would still apply the
   coerced-False value. The skip path is "constructor seed wins, chain
   ends here", same semantics as `last_state is None`.

**Detection.** Grep for `last_state.state == "on"` (or `== "1"`, etc.)
in `switch.py` / `binary_sensor.py` / `select.py`. Any hit that lacks a
preceding `if last_state.state not in (...): return` guard AND that
ends in `setattr(<coordinator>, ...)` or `self._is_on = ...` /
`self._attr_is_on = ...` is a candidate. Filed 2026-06-12 with the EC
Envoy boot-decoupling cycle. First instances fixed: `_ec_switch_factory`
at `switch.py:617-648` and `HVACDynamicPresetSwitch` at
`switch.py:1040-1075`. 23 remaining `== "on"` call sites in `switch.py`
audited and deferred to a follow-up cycle (see review ledger
`docs/reviews/code-review/ec_envoy_boot_decoupling.md`).

---

### Bug Class #53 — Computed-but-not-consumed control value ⚠️

**Symptom.** A decision function computes a control value (a reserve
floor, a clamp, a gate) and threads it into SOME of its sibling output
branches, but silently DROPS it in one or more other branches — while
still surfacing it in an attribute / observability field. The attribute
then *claims* a protection the running code does not actually enforce on
the dropped path. Passing tests + reviews can miss it because a
no-regression framing only checks the unchanged paths and an attribute
read looks correct.

**Exemplar — v5.5.0 inclement partial_hold floor.** `effective_reserve`
(`max(reserve_soc, decision.reserve_floor)`) was threaded into the peak
and mid_peak branches of `determine_mode` but NOT the off_peak drain
branch, so an off_peak `partial_hold` drained the battery to the
drain-target (20-30%) while `inclement_reserve_floor` attr reported 50%.
Reviewer A (does-it-actually-work framing) caught it; Reviewer B
(no-regression framing) structurally could not. A SECOND instance in the
SAME cycle: the arbitrage WAIT phase (`energy_battery.py:1521`) returns
`reserve_level=self.reserve_soc`, also ignoring the floor — found only by
a focused fourth review pass, shipped as a tracked follow-up.

**Detection.** When you thread a newly-computed control value into a
decision function, grep EVERY return/dispatch site of that function (and
its delegated sub-paths — arbitrage/attain/fallback state machines count)
and confirm each either consumes the value or is provably unreachable for
the cases the value protects. Do not trust that "the obvious branch" is
the only one. If an attribute surfaces the value, the attribute is a
promise — every code path must honor it or the attribute is lying.

---

### Bug Class #54 — Perceived actuation-latency misattribution (measure before blaming code) ⚠️

**Symptom.** "The light is slow / room automation got sluggish" is reported
after a stretch of code deploys, and the instinct is to hunt the recent
diffs for a latency regression. In practice the perceived lag usually
lives in a layer the code never touched: an actuator knocked offline by a
network event (the call silently no-ops — silent-actuator class, v5.7.2),
a flaky WiFi/Matter *sensor* whose detection→report leg starts the whole
chain late, or device-radio round-trip cost — none of which show up as a
code-path delta. Chasing the diff wastes review cycles and can "fix"
paths that were never slow.

**Exemplar — 2026-07-08 master-bath "sluggish light".** Operator reported
sluggish motion→light over a week spanning the HA 2026.7 upgrade +
v5.7.x/v5.8.x URA deploys. Measured from recorder history, the in-HA
latency distribution (motion state → device confirmed on) was
**byte-for-byte identical** pre-upgrade vs post-everything (night ~1.0s,
day ~1.5s — the delta being Matter round-trip per device class). The real
cause: a **network event at 00:39:32** took a batch of Shelly relays
offline (master-bath both light channels + stair closet, same second);
motion fired clean all day while `turn_on` no-op'd against dead relays.
`sensor.<room>_unavailable_entities` had it flagged the whole time
(`actuator_count=3`, `reason: offline_since_restart`).

**Triage protocol (in order — device layer BEFORE code layer):**
1. **Check the room's `unavailable_entities` sensor** (`actuator_count`,
   `details[].reason`) and the house `reconcile_health` sensor. A dead
   actuator fully explains "slow/absent" actuation. Batch `since`
   timestamps across rooms = network event, not URA.
2. **Measure, don't infer:** pull recorder history for the room's
   trigger sensor + actuated entity; compute `actuation.last_changed −
   motion.last_changed` per event. Then pull the SAME pair for a window
   pre-dating the suspect deploys and DIFF the distributions. Identical
   distributions = no code regression, full stop.
3. Remember the invisible leg: history timestamps start when HA *hears*
   the sensor — a slow/flaky sensor radio shifts the whole event and can
   never appear in these deltas. Repeated `unavailable` flaps on the
   sensor entity are the tell.
4. Only if the measured in-HA delta actually widened: NOW suspect the
   event→refresh→automation path (rate limiter, listener changes, event-
   loop load) and bisect by deploy date.

**Detection (pre-ship).** Any cycle touching the room update tick, state
listeners, or the automation entry path should state in its README how to
re-run the step-2 measurement, so the next "it feels slow" report starts
from data.

---

### Bug Class #55 — Cross-coordinator read without a verified writer ("reads without writers") ⚠️

**Symptom.** Code reads a key from `hass.data`, a coordinator's shared
dict, or `entry.options`/`entry.data` — but no code in the current tree
ever WRITES that key. The read is a permanent no-op (or silently re-pins
a stale value via an `or`-fallback), and tests that INJECT the key prove
nothing about the production path. Read-side dual of Bug Class #53
(computed-but-not-consumed is the write-side dual).

**Exemplars.** v5.10.0 Music Following: 3 CRITICALs where MF read keys no
writer produced (review doc `v5.10.0_music_following.md`). v5.14.0
A-HIGH-1: an options/data key still read via `or`-fallback after its last
writer was removed — recurrence surface distinct from #14 (fallback
across `data` vs `options`, not across defaults).

**Detection.** Every reader of a shared/persisted key must cite the
writer's `file:line` in review. If no writer can be cited, the read is a
finding. Test-authority corollary: the mutation "remove the writer" must
fail a named test; a test that injects the key itself is a stub.

---

### Bug Class #56 — Tripwire/telemetry blind to the channel it was built for ⚠️

**Symptom.** A safety tripwire or telemetry counter built to prevent a
specific historical incident instruments the *convenient* path, not the
*dangerous* one — so the exact channel implicated in the incident stays
uncounted and ungated.

**Exemplar — v5.11.0 OC hardening (B-HIGH-1, D-HIGH-1/2).** The DB
write-volume tripwire (built after the v5.2.1 write-flood rollback)
counted `optimizer_findings` writes (easy to instrument) but missed
`ura_activity_log` — the actual v5.2.1 flood channel. Sibling
occurrences: v4.6.1.1 dispatch shape, v5.2.1 itself.

**Detection.** When a guard exists because of a named incident, verify BY
NAME that it counts and gates the specific channel from that incident.
Planning docs for guard cycles must enumerate the full channel list and
state which channels the guard covers.

---

### Bug Class #57 — Partial state consumed as final ⚠️

**Symptom.** A short-circuit or threshold is evaluated against a
*running* per-cycle count (mid fan-in) rather than the *fleet total*, so
it fires prematurely. Sibling of Bug Class #7 (stale data source) but
distinct: the data isn't stale, it's incomplete-by-design and the
consumer treats it as complete.

**Exemplar — v5.11.0 A-HIGH-1.** An OC threshold short-circuited on the
running count while later contributors were still fanning in. Numerous
prior per-room fan-in bugs share the shape.

**Detection.** For any aggregate consumed by a gate, state the
completeness condition explicitly: at the moment of the read, is the
aggregate FINAL for this cycle? If a loop or gather is still in flight,
the consumer must wait for the barrier or be justified per-item.

---

### Bug Class #58 — Centralized subscription loses per-entry lifecycle hooks ⚠️

**Symptom.** A primitive is refactored out of a per-entry setup path into
a centralized manager; the entry-lifecycle hooks the OLD per-entry path
satisfied implicitly (new entry → subscribe; entry removed → unsubscribe;
reload → resubscribe) are silently dropped, and new/reloaded entries no
longer get the behavior until a restart or periodic rebuild.

**Exemplar — v4.7.24 → v5.12.0 substrate regression.** Centralizing
occupancy subscriptions in the substrate lost the per-room instant
onboarding the old per-entry path provided; new rooms fell back to
poll-bound latching until v5.12.0 restored lifecycle-driven
resubscription (SIGNAL_ROOM_ENTRY_LIFECYCLE + atomic
refresh_subscriptions). Related: Bug Class #50 (subscription cleared by
periodic rebuild).

**Detection.** When centralizing anything out of a per-entry path, list
what the old path provided *for free* at each lifecycle moment (setup,
unload, reload, options-update) and re-attach each explicitly. Review
question: "what did the OLD per-entry path provide that the NEW
centralized path does not?"

---

### Bug Class #59 — Display-name used as persistence key across a renameable upstream ⚠️

**Symptom.** A DB scope / persistence key is derived from a friendly name
or other user-facing display string owned by an upstream integration. The
moment the operator renames it upstream (or the vendor app re-keys), the
persisted history orphans and accumulation restarts from zero — a rename
bomb with no error.

**Exemplar — SPAN circuit re-key saga (v5.13.0 → v5.14.1).** Energy
`circuit_power` baselines were keyed on SPAN friendly names
(operator-mutable in the SPAN app); migrating 41 scopes to registry
`unique_id`-derived `span_nj-*` keys took three releases (one-shot ran
before span_panel loaded; then a discovery cache that latched empty).

**Detection.** For any persistence key, ask: "does ANY upstream let the
operator rename this component?" If yes, key on registry `unique_id` or a
DB primary key — never the display string. Applies to signals and
dispatch payloads too.

---

### Bug Class #60 — Hand-copied SQL/logic in tests (stub-mirror) ⚠️

**Symptom.** A test file re-implements the production logic it claims to
verify — hand-copied DDL, mirrored purge/migration SQL, or writes to a
test-owned seam production never uses. The suite stays green under ANY
production mutation because the test certifies its own mirror, not the
code.

**Exemplars.** v5.14.0 zone delete: the initial `test_zone_delete_flow.py`
mirrored the DAO purge in-test — ALL FIVE Review-C mutations went green
pre-fix-up. v5.13.0 C-HIGH-2/C-MED-1 (shape-blind predicate, hand-copied
DDL). v5.12.0 C-HIGH-1/2/3 (tests wrote to seams production never
writes). v5.9.0 "stub-mirror". v4.6.3 Review C.

**Detection.** Behavioral tests must import schema/DDL from production
constants and drive production code paths (real DAO calls, real
dispatcher) — never issue their own INSERT/UPDATE/DELETE against a
hand-built schema. Authority bar: for each load-bearing site, one
real-source mutation must turn a NAMED test red (Tier 2-DB Review C /
Tier 3 framing-C).

### Bug Class #61 — Cross-coordinator re-assertion (guard defeated by a second writer) ⚠️

**Symptom.** One coordinator installs a guard on a shared actuator (a
cooldown, hold, or suppression) and is correct in isolation — but a
DIFFERENT writer re-asserts that same actuator on its own cadence,
silently defeating the guard. The behavior is only broken house-wide.

**Exemplars.** v5.31.0 fan manual-off cooldown: the room-tier
`handle_temperature_based_fan_control` opened the cooldown and skipped
re-arm, but `actuator_reconciler._resolve_fan` independently re-issued
`turn_on` on the next reconcile edge (Review-B HIGH-1). Fixed by teaching
the reconciler to defer (`is_fan_in_manual_cooldown()`) while the cooldown
is live.

**Detection.** For any new guard/cooldown/hold on a shared actuator,
enumerate EVERY writer of that actuator (grep all `turn_on`/`turn_off`/
`set_*` call sites across coordinators AND the reconciler) and confirm
each honors the guard. This is the inverse of #53 (computed-but-not-
consumed): here the value IS consumed by its owner but re-asserted
elsewhere.

### Bug Class #62 — Source-text/grep-only test assertion ⚠️

**Symptom.** A test asserts the PRESENCE of a code substring
(`assert '"set_preset_mode"' in source`, `assert 'kind="temp"' in body`)
instead of driving the code path. It stays green under any logic change
that preserves the string — including dead-coding the whole feature.

**Exemplars.** v5.31.0 C-HIGH-2 (B2 preset-restore covered only by source
greps — a `False and …` neuter left every asserted substring intact, suite
green); avoided-accumulator MED (8 grep-only tests, zero behavioral).

**Detection.** Sibling of #60 (stub-mirror) and #44 (fixture authority):
every load-bearing site needs a behavioral test that a real-source
mutation turns red. Source-string asserts are acceptable ONLY as a
secondary refactor-invariant (e.g. shared-constant lockstep), never as the
sole coverage of behavior.

---

### Bug Class #63 — Coincidental-equality concept collision (equal values mask a concept split) ⚠️

**Symptom.** Two genuinely different quantities are treated as interchangeable
because they hold the SAME value in the common/live config. The wrong one is
substituted for the right one; the code produces the correct number on ~99% of
inputs, so nothing surfaces the bug. It fires only in a rarely-reached
discriminating config where the two diverge.

**Exemplar.** The EVSE drain-precedence "wrong drain target" bug (2026-08-24).
The battery **reserve/park floor** (`max()` of protections; what the battery
holds) and the **off-peak drain target** (how deep to drain for the car;
forecast-based) are distinct concepts but are both `10` in the live config
(`reserve_soc = 10`, excellent-night `drain_target = 10`). The builder/plan
sourced the DP drain target from the reserve/park floor (post-overlay, EVSE-hold
contaminated) and it "looked right" because the numbers matched. Survived a very
long time; it was an *understanding* failure, not complexity. A synonym-heavy
vocabulary (`reserve_soc` / `drain_target` / `park_floor` / `_last_reserve_level`
/ `_last_reserve_level_desired` / `effective_release_floor` / "release floor")
camouflaged the split. A first simulation "proved" the wrong source 9/9 because
its oracle was defined identically to the candidate (tautology) AND no scenario
had `reserve != drain`.

**Detection.**
- When a plan/fix treats value A as interchangeable with B "because they're the
  same anyway," STOP: state each one's meaning in plain language and ask whether
  they are the same *concept* or just the same *number in this config*.
- Find and TEST a discriminating config where they diverge (here `reserve >
  drain`, or the cross-midnight forecast roll). Fixture contracts must pin the
  two values DISTINCT — equal-value fixtures hide the leak (and make simulation
  oracles tautological). Acceptance criteria must discriminate the fix from a
  plausible different failure (sibling of the cross-investigation-synthesis rule).
- Ask the PRODUCER question (how is it computed / which derivation wins / does it
  mean what its name says), not only the consumer question. A domain with several
  names that all evaluate to the same number most of the time is itself the
  warning sign. Sibling of #53 (computed-but-not-consumed) and the Producer/
  Consumer rule in CLAUDE.md.

---

## ✅ MANDATORY VALIDATION CHECKLIST

**Before EVERY deployment, complete this checklist:**

### 1. Syntax Validation (5 minutes)
```bash
# All Python files must compile
for f in *.py; do 
    python3 -m py_compile "$f" && echo "✅ $f" || echo "❌ $f FAILED"
done

# JSON files must parse
python3 -c "import json; json.load(open('strings.json')); print('✅ strings.json')"
python3 -c "import json; json.load(open('manifest.json')); print('✅ manifest.json')"
```

**Pass criteria:** All files compile, no syntax errors

---

### 2. Config Storage Pattern (10 minutes)

**Check all coordinators:**
```python
# Search for: "= RoomAutomation(hass,"
# Verify pattern: config = {**entry.data, **entry.options}

# CORRECT pattern:
config = {**entry.data, **entry.options}
self.automation = RoomAutomation(hass, config, self)

# WRONG pattern:
self.automation = RoomAutomation(hass, entry.data, self)  # ❌
```

**Pass criteria:** All coordinators merge data + options

---

### 3. OptionsFlow Pattern (10 minutes)

**Check all OptionsFlow methods:**
```python
# Search for: "async_create_entry" in config_flow.py
# Verify pattern: async_update_entry + empty data

# CORRECT pattern:
self.hass.config_entries.async_update_entry(
    self._config_entry,
    options={**self._config_entry.options, **user_input}
)
return self.async_create_entry(title="", data={})

# WRONG pattern:
return self.async_create_entry(
    title="", 
    data={**self._config_entry.options, **user_input}  # ❌
)
```

**Pass criteria:** All OptionsFlow methods update entry.options

---

### 4. Domain Separation (15 minutes)

**Check all service calls:**
```python
# Search for: "hass.services.async_call"
# Verify: Entities separated by domain

# CORRECT pattern:
lights = [e for e in entities if e.startswith('light.')]
switches = [e for e in entities if e.startswith('switch.')]
fans = [e for e in entities if e.startswith('fan.')]

if lights:
    await hass.services.async_call('light', action, ...)
if switches:
    await hass.services.async_call('switch', action, ...)

# WRONG pattern:
await hass.services.async_call('light', action, 
    target={'entity_id': all_entities})  # ❌ Mixed domains
```

**Pass criteria:** All service calls separated by domain

---

### 5. Event Listener Registration (10 minutes)

**Check coordinators:**
```python
# Search for: "class.*Coordinator.*DataUpdateCoordinator"
# Verify: Event listeners in async_config_entry_first_refresh

# CORRECT pattern (coordinators):
async def async_config_entry_first_refresh(self):
    await super().async_config_entry_first_refresh()
    self._register_event_listeners()

# WRONG pattern (coordinators):
async def async_added_to_hass(self):  # ❌ Never runs!
    self._register_event_listeners()
```

**Check entities:**
```python
# CORRECT pattern (entities):
async def async_added_to_hass(self):
    self._register_event_listeners()
```

**Pass criteria:** Coordinators use first_refresh, entities use added_to_hass

---

### 6. Test Suite Execution (2 minutes)

```bash
cd Tests
bash pre_deployment_test.sh "VERSION"

# Must see output:
# ✅ ALL TESTS PASSED - Safe to deploy
```

**Pass criteria:** All tests passing, no failures

---

### 7. Version Numbers (2 minutes)

```bash
# Check all version references updated
grep -n "VERSION" const.py manifest.json

# Verify:
# const.py: VERSION = "X.X.X"
# manifest.json: "version": "X.X.X"
```

**Pass criteria:** Version consistent across files

---

### 8. Documentation (5 minutes)

**Required updates:**
- [ ] README updated with new features
- [ ] CHANGELOG entry added
- [ ] Context documents updated if needed
- [ ] Breaking changes documented

**Pass criteria:** All documentation current

---

## 🧪 TEST SUITE REQUIREMENTS

### Test Coverage Standards

**Minimum Coverage:** 90%
**Current Test Count:** 1,126 tests (as of v3.16.0)

**Required Tests:**
- Unit tests for all sensor types
- Integration tests for automation logic
- Regression tests for known bug classes
- Config flow tests for all steps
- Database tests for all operations
- Energy coordinator restart resilience tests
- Notification manager inbound/outbound tests
- AI automation type safety tests

### Test Execution

```bash
PYTHONPATH=quality .venv-ha/bin/python -m pytest quality/tests/ -v
```

**Mandatory:** Run before every deployment, no exceptions!

---

## 📋 DEVELOPMENT WORKFLOW

### Standard Build Process

**Phase 1: Preparation (10 minutes)**
1. Read quality context (this document)
2. Read development checklist
3. Read planning document
4. Review roadmap for context

**Phase 2: Implementation (Variable)**
1. Create version directory
2. Copy base files
3. Make changes systematically
4. Validate syntax after each file
5. Update version numbers

**Phase 3: Validation (15 minutes)**
1. Run validation checklist (above)
2. Execute test suite
3. Verify all checks pass
4. Document any new learnings

**Phase 4: Deployment (10 minutes)**
1. Copy to outputs directory
2. Create release notes
3. Present files to user
4. Update context documents

**Total:** Variable + ~45 minutes validation/deployment

---

## 🎯 QUALITY METRICS

### Code Quality
- [x] Zero syntax errors
- [x] All tests passing (1,126+)
- [x] Test coverage > 90%
- [x] No hardcoded values
- [x] Proper error handling

### Architecture Quality
- [x] Follows HA patterns
- [x] Coordinator pattern used
- [x] Event-driven where possible
- [x] Config storage pattern correct
- [x] Domain separation maintained

### Documentation Quality
- [x] Code comments clear
- [x] Docstrings complete
- [x] User documentation updated
- [x] Context documents current
- [x] Examples provided

### Process Quality
- [x] Context read before building
- [x] Validation checklist completed
- [x] Tests run before deployment
- [x] Version numbers consistent
- [x] Learnings documented

---

## 🚨 REGRESSION PREVENTION

### Test-First Mindset

**For every bug fixed:**
1. Write regression test first
2. Verify test fails with bug
3. Fix the bug
4. Verify test passes
5. Add test to test_regressions.py

### Bug Class #64 — Executor-typed HA callback (sync handler without `@callback`) ⚠️

**Symptom.** A plain (non-`async`, non-`@callback`) method passed to
`async_call_later`, `async_track_state_change_event`, `async_track_*`, or
`async_dispatcher_connect` is classified by HA (`core.py:347-360`, HA 2026.2.3)
as an EXECUTOR job and runs on a worker thread. Anything loop-only inside it
(`hass.async_create_task`, `async_call`, mutating loop-owned state) raises or
races. The failure is silent: the callback's work never happens, and any
"in-flight" latch set before the failing step stays set.

**Exemplar.** Lockout Phase 1 (2026-11-07, review B B-C1): none of the ten
timer/tracker callbacks in `security_lock_regime.py` had `@callback`, so every
arrival/backstop/proximity release raised in `_spawn` and poisoned
`_release_inflight` — a resident would be locked out all day. The suite stayed
green because the test fakes invoked callbacks directly on the loop.

**Detection.** For every callable handed to an HA scheduling/tracking helper:
is it `async def`, or decorated `@callback`? A lambda wrapping a coroutine call
is executor-typed too.

**Anchor pattern.** Test fakes for `async_call_later` / `async_track_*` must
assert `HassJob(cb).job_type == HassJobType.Callback` at registration; add one
test that enumerates every registered callback; add one real-HA test (real
helpers) proving the work happens on the loop. Beware: several test files
replace `homeassistant.core.callback` with a no-op at import, so a decorator
check must not depend on the patched name.

### Bug Class #65 — State context used as provenance past its 5 s lifetime ⚠️

**Symptom.** Code decides "URA wrote this" (or "a person wrote this") from
`state.context` long after the write. HA keeps a service call's context on an
entity only for `CONTEXT_RECENT_TIME_SECONDS = 5` (`helpers/entity.py:82`,
`1235-1240`); any later write, including an attribute-only refresh or a late
device report, gets a fresh Context. A context check minutes later is wrong in
both directions: URA's own write looks foreign, and a person using a URA-owned
control (Room lights switch) looks like URA.

**Exemplar.** v5.108.60 plan review P-M2 and review A-M1: the sleep-gate
quick-return restore first keyed on `is_ura_context(state.context)`; it would
have silently skipped restores after an attribute refresh, and its OR-shortcut
would have overridden a person's OFF made through URA's Room lights switch.

**Detection.** Any `is_ura_context` / `context.user_id` / `context.parent_id`
read on a state that may be older than a few seconds.

**Anchor pattern.** Use `last_changed` (does not move on attribute-only
writes; does move on any on/off cycle) against a recorded write time plus a
bounded slack. Test with an attribute-only update after the write, and with a
URA-context write past the bound.

### Bug Class #66 — Area lookup by `entity.area_id` only

**Symptom.** Code that finds a room's entities via
`entity_registry.entities` filtered on `entity.area_id` misses every entity
whose area comes from its device (the HA default). On the live house 87 of 89
configured room main lights carried no entity-level area, so the RESILIENCE-003
exit verify always reported "confirmed" and `sensor.<room>_lights_on` read 0.

**Anchor pattern.** Resolve entity area, else device area
(`er.async_entries_for_area` + `dr.async_entries_for_area` ->
`er.async_entries_for_device`), or better, check the entities the room is
configured to control. Fixed in v5.108.60 (`coordinator._get_entities_in_area`).

### Bug Class #67 — Consumer-inferred episode boundary ⚠️

**Symptom.** A consumer decides "is this the same incident or a new one?" from
its own view of time (poll streaks, DB history windows) instead of asking the
producer. In v5.109.17 NM's "stay quiet after acknowledge" rule went through
three versions in one day: a first-inactive-poll drop (re-paged or not
depending on poll timing), an inactive-for-the-whole-hold streak (started up to
60 s late, so a re-ignition right after a real clear stayed silent), and a
7-day rebuild from acked DB rows (brought Monday's acknowledgement back for
Thursday's fire). Two of the three could silence a genuinely new hazard.

**Anchor pattern.** The producer that owns the clear owns the boundary: Safety
exposes a per-key clear counter, bumped in the ONE helper every removal goes
through (`_pop_hazard_key`, plus manual clears and teardown) and tagged with a
per-instance token so a rebuilt producer never matches. The consumer stores the
value at acknowledge and treats "changed or unreadable" as a new incident. On a
safety path, any uncertainty pages: prefer an extra page to a missed one.

### Bug Class Prevention

**After discovering new bug class:**
1. Document in this file
2. Add to validation checklist
3. Create specific test
4. Update development checklist
5. Search codebase for similar patterns

### Continuous Monitoring

**After each deployment:**
1. Monitor for 7 days minimum
2. Track user feedback
3. Check error logs
4. Verify metrics stable
5. Plan improvements if needed

---

## 📚 DOCUMENTATION STANDARDS

### Code Documentation

**Every function needs:**
```python
def my_function(param1, param2):
    """Brief description (one line).
    
    Detailed description if needed (paragraph).
    
    Args:
        param1: Description of param1
        param2: Description of param2
    
    Returns:
        Description of return value
    
    Raises:
        ExceptionType: When and why
    """
```

### User Documentation

**Every feature needs:**
- Overview (what it does)
- Setup instructions (how to enable)
- Configuration options (what can be changed)
- Examples (how to use)
- Troubleshooting (common issues)

### Context Documentation

**After every version:**
- Update version history
- Document new learnings
- Add to known issues if applicable
- Update roadmap if priorities changed

---

## 🎓 LESSONS LEARNED

### What Works Well

**1. Quality-First Approach**
- Reading context prevents mistakes
- Systematic validation catches bugs early
- Test-first mindset builds confidence
- Documentation preserves knowledge

**2. Event-Driven Architecture**
- Sub-5-second response times
- Better user experience
- Scales well
- Coordinator pattern works

**3. Config Storage Pattern**
- Merging data + options is robust
- User changes take effect immediately
- Backward compatible
- Easy to understand

### What to Avoid

**1. Rushing Development**
- Skipping context → cascading regressions
- Skipping tests → bugs in production
- Skipping validation → config issues
- Skipping documentation → lost knowledge

**2. Assuming Resources Ready**
- Race conditions on startup
- Coordinators not initialized
- Entities not created yet
- Use deferred initialization

**3. Mixing Domains**
- Service calls fail
- Devices don't respond
- Confusing error messages
- Always separate by domain

---

## 🔄 CONTINUOUS IMPROVEMENT

### After Each Version

**Review Process:**
1. What went well?
2. What could be better?
3. New patterns discovered?
4. New bug classes found?
5. Documentation gaps identified?

**Update Documents:**
1. This quality context
2. Development checklist
3. Roadmap if needed
4. Planning docs for next version

**Share Learnings:**
1. Add to context documents
2. Update validation checklist
3. Create new tests
4. Document patterns

---

## ✅ FINAL CHECKLIST

**Before saying "I'm done":**

- [ ] All syntax checks pass
- [ ] All validation checks pass
- [ ] All tests pass (1,126+)
- [ ] Version numbers updated
- [ ] Documentation updated
- [ ] Context documents updated
- [ ] Release notes created
- [ ] Files in outputs directory
- [ ] No known issues outstanding
- [ ] Proud of the work

**Only if ALL checked → Present to user**

---

## 🎯 SUCCESS DEFINITION

**A successful build means:**

1. **Zero regressions** - Existing features still work
2. **All tests passing** - No broken functionality
3. **Quality maintained** - Standards upheld
4. **User value delivered** - Solves real problems
5. **Knowledge preserved** - Learnings documented

**Quality is not negotiable. Speed is variable.**

---

## 📋 TECH DEBT

### Architectural items from external review (2026-05-04)

A structured critique against current HA quality-scale rules surfaced 5
architectural debt items + 1 underlying code-health issue. **Full detail and
priority sequencing live in `docs/ROADMAP_v11.md` → "TECH DEBT & HARDENING
QUEUE → Architectural items"**. Summary for reviewers:

- **#0 (DONE in v4.5.2):** Test baseline cleanup. v4.5.0 calibrated the
  number at 57 failing + 14 errors (was masked as ~238 because
  `pytest-asyncio` wasn't pinned — async markers produced collection
  errors counted as failures, hiding the real count for ~2 months).
  v4.5.2 drove **isolated** failures to **zero** by:
  (a) pinning `pytest-asyncio`, `aiosqlite`, and `voluptuous` in
  `quality/requirements_test.txt`;
  (b) replacing `sys.modules.setdefault("aiosqlite", MagicMock())`
  with a try-import + defensive fallback in `quality/tests/conftest.py`
  (the MagicMock was making `await db.execute(...)` a no-op so DB
  harness "passes" hid an empty schema);
  (c) running the DB write worker in tests by wiring
  `hass.async_create_background_task = asyncio.ensure_future` and
  adding `_do_db_op_with_worker(db, ...)` to drive init+start+drain
  in a single coroutine (each `_run()` creates a fresh event loop);
  (d) adding `from __future__ import annotations` across 9 modules
  (`__init__.py`, `automation.py`, `binary_sensor.py`, `camera_census.py`,
  `config_flow.py`, `coordinator.py`, `person_coordinator.py`,
  `sensor.py`, `aggregation.py`, `transit_validator.py`,
  `perimeter_alert.py`) so PEP 604 unions (`X | None`) parse on
  Python 3.9;
  (e) updating stale tests to current behavior — `test_cycle_c_stub_cleanup`
  (5 entities resurrected as B2 Bayesian sensors in v4.0.2),
  `test_low_cleanup` (`_retry_restore` accepts equivalent guard
  patterns), `test_activity_logger` (post-v4.0.11 critical events
  use a 5-min safety-net dedup window).
  CI guard at `scripts/test_isolation_check.py` enforces the
  zero-isolated-fails baseline (run-per-file because of cross-test
  `sys.modules` pollution: bulk run still shows ~50 noise fails the
  isolation runner doesn't). Bulk-run cleanup is intentionally
  deferred — it's a presentation problem, not a regression-detection
  one.

  **v4.5.1 was skipped.** Originally scoped as config-flow restructure +
  barneyonline charge-rate control, but v4.5.0 deployment found that
  barneyonline's "rate control" was actually for Enphase IQ EV Chargers,
  not IQ Batteries — Enphase's residential firmware doesn't expose
  battery charge-rate to any integration. Config-flow restructure can
  wait (UX polish, not blocking). Memory:
  `project_v451_skipped_2026_05_07.md`.
- **#1:** Setup/unload symmetry (services never unregistered, panels never
  torn down, shared resources unloaded while consumers still depend on them).
- **#2:** Tracked background tasks (multiple `hass.async_create_task` sites
  without handle/cancel — same class as v4.2.22 cover runners we already
  fixed).
- **#3:** EntityDescription rollout (next coordinator add is the forcing
  function).
- **#4:** `ConfigEntry.runtime_data` migration (hygiene during next major
  refactor, not standalone).
- **#5:** Config subentries migration → promoted to v5.0 plan.

**Reaction note:** 2026-05-04 review captured the items. Sequencing is
ROI-driven, not item-number-driven. #0 first, then #1 + #2, then #3 on next
coordinator add, then #4 in next refactor, then #5 as v5.0.

### Music Following Device Group Duplication (v3.6.30)
Music Following was originally a house-level feature, later promoted to a coordinator. Its device appears in both the top-level "Universal Room Automation" integration group AND the "URA: Coordinator Manager" group. Other coordinators (Presence, Safety, Security, NM) only appear under Coordinator Manager. An orphaned "URA: Music Following" device (old identifier `coordinator_music_following`, 0 entities) also lingers in the registry.

**Risk:** MF initialization in `__init__.py` may be tied to the house config entry. Moving it or deleting the orphan could break MF functionality. No config flow entry point for MF exists in the house group.

**Status:** Parked. Will be addressed naturally by Tech Debt #5 (config subentries migration, v5.0).

---

**Quality Context v4.0**
**Last Updated:** March 18, 2026
**Next Update:** After discovering new patterns
**Status:** Active quality standards
