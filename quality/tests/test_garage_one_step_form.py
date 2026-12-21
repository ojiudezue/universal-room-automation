"""GARAGE-ONE-STEP-TURN-ON-1 D2: what the operator sees and does
(PLANNING_garage_one_step_turn_on.md §7 D2).

The REAL Security options step (unbound, on a fake flow object, the
test_garage_completion pattern) with the REAL setup context: residents from
`person.*` states, derived rows from a producer holding REAL
`garage_derive.DerivedInputs`, iCloud3 picks joined through fake entity /
device registries and an executor-read index. The setup page and the snapshot
publisher run on the REAL AutoOpenController (test_garage_auto_open_d4 rig).
"""

from __future__ import annotations

import json
import pathlib
from datetime import timedelta
from types import SimpleNamespace

import pytest

from _lockout_harness import load

import test_garage_auto_open_d4 as D4

const = load("const")
GD = load("garage_derive")
URA = pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "universal_room_automation"

OJI = "person.oji"
JAYA = "person.jaya"
DOOR_A = "cover.ratgdo_garage_a"
JAYA_IC3 = "device_tracker.renamed_jaya"
OJI_PHONE = "device_tracker.oji_iphone"
LABEL = "Jaya's phone"
JAYA_APP = "device_tracker.jaya_app_phone"


def _step():
    cf = load("config_flow")
    for name in dir(cf):
        obj = getattr(cf, name)
        if isinstance(obj, type) and hasattr(obj, "async_step_coordinator_security"):
            return obj
    raise AssertionError("no options flow")


class _Reg:
    def __init__(self, e):
        self.e = e
        for k, v in e.items():
            v.entity_id = k

    @property
    def entities(self):
        return self.e

    def async_get(self, k):
        return self.e.get(k)


class _Prod:
    def __init__(self, rows):
        self.rows = rows

    def derived(self, p):
        return self.rows.get(p)


@pytest.fixture
def regs(monkeypatch):
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er
    ents = _Reg({
        JAYA_IC3: SimpleNamespace(platform="icloud3", device_id="dj"),
        OJI_PHONE: SimpleNamespace(platform="mobile_app", device_id="do"),
    })
    devs = _Reg({"dj": SimpleNamespace(identifiers={("icloud3", "jaya_iphone")},
                                       model="iPhone 14")})
    monkeypatch.setattr(er, "async_get", lambda hass: ents)
    monkeypatch.setattr(dr, "async_get", lambda hass: devs)
    return ents


def _rows(oji_line_extra=None):
    oji = GD.DerivedInputs(person=OJI, phones=[OJI_PHONE], phones_source=GD.SRC_PERSON_TRACKER,
                           phone_via={OJI_PHONE: GD.SRC_PERSON_TRACKER},
                           in_car=["sensor.oji_audio"], in_car_source=GD.SRC_APP_SENSOR,
                           doors=[DOOR_A], doors_source=GD.SRC_ALL)
    jaya = GD.DerivedInputs(person=JAYA, health=[GD.H_NO_PHONE, GD.H_NO_IN_CAR])
    return {OJI: oji, JAYA: jaya}


def _fake(cls, options=None, rows=None, ic3=None, profiles=None):
    current = {"security_garage_entities": [DOOR_A], **(options or {})}
    if profiles is not None:
        current["person_profiles"] = profiles
    ran = []

    async def _exec(fn, *a):
        ran.append(fn)
        return ic3 if ic3 is not None else [
            {"ic3_devicename": "jaya_iphone", "fname": "Jaya", "device_type": "iPhone",
             "tracking_mode": "track", "mobile_app_device": ""}]

    states = {OJI: SimpleNamespace(entity_id=OJI, state="home", attributes={}),
              JAYA: SimpleNamespace(entity_id=JAYA, state="home", attributes={}),
              DOOR_A: SimpleNamespace(entity_id=DOOR_A, state="closed",
                                      attributes={"friendly_name": "Garage A"})}
    hass = SimpleNamespace(
        data={const.DOMAIN: {"arrival_approach": _Prod(rows if rows is not None else _rows())}},
        states=SimpleNamespace(
            get=lambda e: states.get(e),
            async_all=lambda d=None: [s for e, s in states.items() if e.startswith(f"{d}.")]),
        config=SimpleNamespace(path=lambda *p: "/nonexistent"),
        async_add_executor_job=_exec,
    )
    forms = []
    fake = SimpleNamespace(
        hass=hass,
        _config_entry=SimpleNamespace(options=dict(current)),
        _get_current=lambda k, d=None: current.get(k, d),
        async_create_entry=lambda title, data: {"type": "create_entry", "data": data},
        async_show_form=lambda step_id, data_schema, errors=None, description_placeholders=None: (
            forms.append(description_placeholders) or {
                "type": "form", "errors": errors, "schema": data_schema,
                "placeholders": description_placeholders}),
        ran=ran,
    )
    fake._people_validate_trackers = lambda flat: cls._people_validate_trackers(fake, flat)
    return fake


def _keys(schema):
    return [str(k) for k in schema.schema]


@pytest.mark.asyncio
async def test_security_summary_lines(regs):
    cls = _step()
    form = await cls.async_step_coordinator_security(_fake(cls), None)
    text = form["placeholders"]["garage_people_summary"]
    lines = text.split("\n")
    assert lines[0].startswith("Jaya: cannot: no phone")
    assert lines[1] == ("Oji: door Garage A · phone device_tracker.oji_iphone · "
                        "in-car sensor.oji_audio · ready")


@pytest.mark.asyncio
async def test_user_link_label(regs):
    """A phone found for Jaya that sits on Oji's HA login is labelled."""
    rows = _rows()
    rows[JAYA] = GD.DerivedInputs(person=JAYA, phones=[OJI_PHONE],
                                  phone_via={OJI_PHONE: GD.SRC_PERSON_TRACKER},
                                  login_person={OJI_PHONE: OJI})
    cls = _step()
    form = await cls.async_step_coordinator_security(_fake(cls, rows=rows), None)
    assert "(via Oji's HA login)" in form["placeholders"]["garage_people_summary"]


@pytest.mark.asyncio
async def test_pick_offered_above_the_allowlist_with_no_default(regs):
    cls = _step()
    fake = _fake(cls)
    form = await cls.async_step_coordinator_security(fake, None)
    keys = _keys(form["schema"])
    assert keys.index(LABEL) == keys.index("security_auto_open_persons") - 1
    marker = next(k for k in form["schema"].schema if str(k) == LABEL)
    assert marker.default is vol_undefined() and not (marker.description or {}).get(
        "suggested_value")
    sel = form["schema"].schema[marker].serialize()["selector"]["select"]
    assert [o["value"] for o in sel["options"]] == [JAYA_IC3, "none"]
    assert sel["options"][0]["label"] == "Jaya (iPhone 14)"
    assert fake.ran == [GD.read_icloud3_config]  # index read in the executor
    # Oji has a phone: no pick for him.
    assert "Oji's phone" not in keys


def vol_undefined():
    import voluptuous as vol
    return vol.UNDEFINED


@pytest.mark.asyncio
async def test_pick_no_default_no_write(regs):
    """A save with no pick (or "none") writes nothing to any profile."""
    cls = _step()
    prof = {OJI: {"rooms_bedroom": ["r1"]}}
    res = await cls.async_step_coordinator_security(
        _fake(cls, profiles=prof), {"security_auto_open_persons": [JAYA]})
    assert res["data"]["person_profiles"] == prof
    res = await cls.async_step_coordinator_security(
        _fake(cls, profiles=prof), {"security_auto_open_persons": [JAYA], LABEL: "none"})
    assert res["data"]["person_profiles"] == prof and LABEL not in res["data"]


@pytest.mark.asyncio
async def test_pick_writes_via_merge_profile_save(regs, monkeypatch):
    cls = _step()
    PP = load("person_profiles")
    calls = []
    real = PP.merge_profile_save
    monkeypatch.setattr(PP, "merge_profile_save",
                        lambda *a, **k: (calls.append(a), real(*a, **k))[1])
    prof = {OJI: {"rooms_bedroom": ["r1"]}, JAYA: {"auto_music": False}}
    res = await cls.async_step_coordinator_security(
        _fake(cls, profiles=prof), {"security_auto_open_persons": [JAYA], LABEL: JAYA_IC3})
    out = res["data"]["person_profiles"]
    assert out[JAYA] == {"auto_music": False, "phone_trackers": [JAYA_IC3]}
    assert out[OJI] == {"rooms_bedroom": ["r1"]}  # other persons untouched
    assert calls and calls[0][1] == {"phone_trackers": [JAYA_IC3]}
    assert LABEL not in res["data"]


@pytest.mark.asyncio
async def test_pick_respects_stale_door_validation(regs):
    cls = _step()
    prof = {JAYA: {"garage_doors": ["cover.gone"]}}
    res = await cls.async_step_coordinator_security(
        _fake(cls, profiles=prof), {"security_auto_open_persons": [JAYA], LABEL: JAYA_IC3})
    assert res["type"] == "form"
    assert res["errors"] == {"base": "people_garage_door_unknown"}


@pytest.mark.asyncio
async def test_profiles_byte_identical_on_allowlist_only_save(regs):
    """M7: an allowlist-only save leaves the options and every profile
    byte-identical apart from the training opt-in stamp."""
    cls = _step()
    prof = {OJI: {"phone_trackers": [OJI_PHONE], "garage_doors": [DOOR_A]}}
    opts = {"garage_open_required_signals": ["in_car"], "person_in_car_entities": ["sensor.x"],
            "lock_sweep": 1}
    fake = _fake(cls, options=opts, profiles=prof)
    before = json.dumps(fake._config_entry.options, sort_keys=True)
    res = await cls.async_step_coordinator_security(fake, {"security_auto_open_persons": [OJI]})
    data = dict(res["data"])
    data.pop("garage_auto_open_accepted_at")
    data.pop("security_auto_open_persons")
    want = json.loads(before)
    assert json.dumps(data, sort_keys=True) == json.dumps(want, sort_keys=True)


@pytest.mark.asyncio
async def test_advanced_section_roundtrip(regs):
    """The hand-set fields sit in the collapsed `garage_advanced` section and
    flatten back to the same top-level options on save."""
    cls = _step()
    form = await cls.async_step_coordinator_security(_fake(cls), None)
    keys = _keys(form["schema"])
    assert "garage_advanced" in keys and "person_in_car_entities" not in keys
    sec = next(v for k, v in form["schema"].schema.items() if str(k) == "garage_advanced")
    assert sec.options == {"collapsed": True}
    assert {str(k) for k in sec.schema.schema} == {
        "person_in_car_entities", "garage_confirm_entities", "garage_open_required_signals"}
    res = await cls.async_step_coordinator_security(_fake(cls), {
        "garage_advanced": {"person_in_car_entities": ["sensor.y"],
                            "garage_open_required_signals": ["phone_gps"]}})
    assert res["data"]["person_in_car_entities"] == ["sensor.y"]
    assert res["data"]["garage_open_required_signals"] == ["phone_gps"]
    assert "garage_advanced" not in res["data"]


def test_translations_have_placeholder():
    for f in ("strings.json", "translations/en.json"):
        st = json.loads((URA / f).read_text())["options"]["step"]["coordinator_security"]
        assert "{garage_people_summary}" in st["description"]
        sec = st["sections"]["garage_advanced"]
        assert set(sec["data"]) == {"person_in_car_entities", "garage_confirm_entities",
                                    "garage_open_required_signals", "garage_auto_open_turn_on"}


# ------------------------------------------------ setup page + publisher


async def _ao(store=None, rows=None):
    r = await D4.make(D4._opts(), store=store)
    rows = rows if rows is not None else {
        D4.P: GD.DerivedInputs(person=D4.P, health=[GD.H_NO_PHONE])}

    class _P(D4._Producer):
        def derived(self, p):
            return rows.get(p)

    r.w.hass.data[const.DOMAIN]["arrival_approach"] = _P()
    r.ao._setup_first_tick = r.w.now - timedelta(seconds=600)  # past the boot grace
    return r


def _setup_pages(r):
    return [p for p in r.nm.pages if str(p.get("location", "")).startswith("garage_auto:setup:")]


@pytest.mark.asyncio
async def test_cannot_pages_on_save():
    """INV-O4: an allowlisted person who `cannot` pages once at the next tick
    after the save; a second tick in the window does not."""
    r = await _ao()
    r.ao.tick(r.w.now)
    await D4.settle()
    pages = _setup_pages(r)
    assert [p["location"] for p in pages] == [f"garage_auto:setup:no_phone:{D4.P}"]
    r.ao.tick(r.w.now + timedelta(days=6, hours=23))
    await D4.settle()
    assert len(_setup_pages(r)) == 1


@pytest.mark.asyncio
async def test_setup_page_persisted_across_restart():
    """The page stamp is in the Store: a restart inside 7 days sends none;
    7 days after the stamp it pages again."""
    r = await _ao()
    r.ao.tick(r.w.now)
    await D4.settle()
    saved = r.store.data
    assert saved["setup_paged"][D4.P]["no_phone"] == r.w.now.isoformat()
    r2 = await _ao(store=D4._Store(data=saved))
    r2.ao.tick(r2.w.now + timedelta(days=7) - timedelta(seconds=1))
    await D4.settle()
    assert _setup_pages(r2) == []
    r2.ao.tick(r2.w.now + timedelta(days=7))
    await D4.settle()
    assert len(_setup_pages(r2)) == 1


@pytest.mark.asyncio
async def test_no_setup_page_without_a_door():
    r = await _ao()
    r.ctrl._doors = []
    r.ao.tick(r.w.now)
    await D4.settle()
    assert _setup_pages(r) == []


@pytest.mark.asyncio
async def test_ready_person_is_not_paged():
    rows = {D4.P: GD.DerivedInputs(person=D4.P, phones=["device_tracker.x"],
                                   in_car=["sensor.y"], doors_source=GD.SRC_ALL)}
    r = await _ao(rows=rows)
    r.ao.tick(r.w.now)
    await D4.settle()
    assert _setup_pages(r) == []
    assert r.ao.setup_snapshot()[D4.P]["status"] == "ready"


@pytest.mark.asyncio
async def test_tripwire_door_pages_after_arrivals_without_a_vote():
    """§5: >= 3 paired arrivals in 7 days with 2 doors and no door vote
    (every arrival ambiguous) pages `tripwire_door`."""
    rows = {D4.P: GD.DerivedInputs(person=D4.P, phones=["device_tracker.x"],
                                   in_car=["sensor.y"])}
    r = await _ao(rows=rows)
    r.ctrl._doors = [D4.DOOR, D4.DOOR_A]
    t = r.w.now
    for i in range(3):
        at = t + timedelta(hours=i)
        r.ao.note_home_edge(D4.P, at)
        r.ao.note_home_edge("person.ada", at)  # ambiguous: no vote
        r.ao.note_manual_open(D4.DOOR, at)
    r.ao.tick(t + timedelta(hours=3))
    await D4.settle()
    locs = [p["location"] for p in _setup_pages(r)]
    assert f"garage_auto:setup:tripwire_door:{D4.P}" in locs


@pytest.mark.asyncio
async def test_snapshot_published_and_unrecorded():
    """D2.4: the security armed-state sensor publishes the setup rows as an
    unrecorded attribute."""
    S = load("sensor")
    r = await _ao()
    ent = S.SecurityArmedStateSensor.__new__(S.SecurityArmedStateSensor)
    ent.hass = r.w.hass
    r.sc.get_security_status = lambda: "ok"
    r.w.hass.data[const.DOMAIN]["coordinator_manager"] = SimpleNamespace(
        coordinators={"security": r.sc})
    attrs = S.SecurityArmedStateSensor.extra_state_attributes.fget(ent)
    row = attrs["garage_auto_open_setup"][D4.P]
    assert row["status"] == "cannot" and row["reason"] == "no_phone"
    assert "_derived" not in row
    assert "garage_auto_open_setup" in S.SecurityArmedStateSensor._unrecorded_attributes


# ---------------------------------------------------------------- D2 item 1
class _Cal:
    def __init__(self, state):
        self.state = state

    def result(self, did):
        assert did == "garage_open"
        return SimpleNamespace(state=self.state)


def _section_keys(form):
    sec = next(v for k, v in form["schema"].schema.items() if str(k) == "garage_advanced")
    return {str(k) for k in sec.schema.schema}


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["training", "graduated", "operator_accepted",
                                   "declined", "unavailable", None])
async def test_tick_only_when_off(regs, state):
    """Plan §5 item 1: the turn-on tick is absent unless garage_open is
    `off` (the first allowlist save is the opt-in otherwise). None = no
    calibrator at all."""
    cls = _step()
    fake = _fake(cls)
    if state is not None:
        fake.hass.data[const.DOMAIN]["decision_calibrator"] = _Cal(state)
    form = await cls.async_step_coordinator_security(fake, None)
    assert "garage_auto_open_turn_on" not in _section_keys(form)


@pytest.mark.asyncio
async def test_tick_shown_when_off(regs):
    cls = _step()
    fake = _fake(cls)
    fake.hass.data[const.DOMAIN]["decision_calibrator"] = _Cal("off")
    form = await cls.async_step_coordinator_security(fake, None)
    assert "garage_auto_open_turn_on" in _section_keys(form)


# ------------------------------------------------ review fix-up (v5.109.4)


@pytest.mark.asyncio
async def test_login_phone_is_offered_as_a_pick_and_counts_only_once_picked(regs):
    """D-HIGH-1: a phone on the person's HA login (not on any person.*) is a
    one-tap pick on the same save, listed before the iCloud3 phones."""
    regs.e[JAYA_APP] = SimpleNamespace(platform="mobile_app", device_id="dja",
                                        entity_id=JAYA_APP)
    rows = _rows()
    rows[JAYA] = GD.DerivedInputs(person=JAYA, login_candidates=[JAYA_APP],
                                  health=[GD.H_PICK_PHONE])
    cls = _step()
    form = await cls.async_step_coordinator_security(_fake(cls, rows=rows), None)
    marker = next(k for k in form["schema"].schema if str(k) == LABEL)
    opts = form["schema"].schema[marker].serialize()["selector"]["select"]["options"]
    assert [o["value"] for o in opts] == [JAYA_APP, JAYA_IC3, "none"]
    assert opts[0]["label"].endswith("(HA app, Jaya's login)")
    res = await cls.async_step_coordinator_security(
        _fake(cls, rows=rows), {"security_auto_open_persons": [JAYA], LABEL: JAYA_APP})
    assert res["data"]["person_profiles"][JAYA]["phone_trackers"] == [JAYA_APP]


@pytest.mark.asyncio
async def test_pick_never_offers_a_tracker_another_person_owns(regs):
    """D-LOW-1: an iCloud3 tracker on someone's person.* is not offered."""
    cls = _step()
    fake = _fake(cls)
    fake.hass.states.get(OJI).attributes["device_trackers"] = [JAYA_IC3]
    form = await cls.async_step_coordinator_security(fake, None)
    assert LABEL not in _keys(form["schema"])


@pytest.mark.asyncio
async def test_pick_value_outside_the_options_writes_nothing(regs):
    cls = _step()
    prof = {OJI: {"rooms_bedroom": ["r1"]}}
    res = await cls.async_step_coordinator_security(
        _fake(cls, profiles=prof),
        {"security_auto_open_persons": [JAYA], LABEL: "device_tracker.someone_else"})
    assert res["data"]["person_profiles"] == prof


@pytest.mark.asyncio
async def test_stale_pick_label_never_reaches_the_options(regs):
    """B-L2: a label rendered earlier, gone from the context at submit."""
    cls = _step()
    fake = _fake(cls)
    await cls.async_step_coordinator_security(fake, None)
    assert LABEL in fake._garage_pick_labels
    rows = _rows()
    rows[JAYA] = GD.DerivedInputs(person=JAYA, phones=[OJI_PHONE])  # gained a phone
    fake.hass.data[const.DOMAIN]["arrival_approach"] = _Prod(rows)
    res = await cls.async_step_coordinator_security(
        fake, {"security_auto_open_persons": [JAYA], LABEL: JAYA_IC3})
    assert LABEL not in res["data"]


async def _ao_fresh(rows=None, nm=True):
    r = await _ao(rows=rows)
    r.ao._setup_first_tick = None
    if not nm:
        r.w.hass.data[const.DOMAIN].pop("notification_manager", None)
    return r


@pytest.mark.asyncio
async def test_setup_pages_wait_for_the_boot_grace():
    """A-2 / B-M2: no setup page in the first 600 s of ticks."""
    r = await _ao_fresh()
    t = r.w.now
    r.ao.tick(t)
    r.ao.tick(t + timedelta(seconds=599))
    await D4.settle()
    assert _setup_pages(r) == []
    r.ao.tick(t + timedelta(seconds=600))
    await D4.settle()
    assert len(_setup_pages(r)) == 1


@pytest.mark.asyncio
async def test_no_setup_page_while_the_producer_is_absent_or_unresolved():
    """A-2 / B-M2: no producer, or no derived row yet = pending, never
    "no phone", and no throttle stamp."""
    r = await _ao(rows={})
    r.ao.tick(r.w.now)
    await D4.settle()
    assert _setup_pages(r) == [] and not r.ao._setup_paged.get(D4.P)
    assert r.ao.setup_snapshot()[D4.P]["status"] == "pending"
    r.w.hass.data[const.DOMAIN].pop("arrival_approach")
    r.ao._setup_tick(r.w.now)
    await D4.settle()
    assert _setup_pages(r) == [] and not r.ao._setup_paged.get(D4.P)


@pytest.mark.asyncio
async def test_unsent_page_is_not_stamped_and_pages_are_high():
    """The throttle stamp follows a real send (no NM = no stamp, so the
    page goes out once NM is back); setup pages are HIGH (B-L6)."""
    r = await _ao()
    nm = r.w.hass.data[const.DOMAIN].pop("notification_manager")
    r.ao.tick(r.w.now)
    await D4.settle()
    assert not r.ao._setup_paged.get(D4.P)
    r.w.hass.data[const.DOMAIN]["notification_manager"] = nm
    r.ao.tick(r.w.now)
    await D4.settle()
    pages = _setup_pages(r)
    assert len(pages) == 1 and pages[0]["severity"].name == "HIGH"
    assert r.ao._setup_paged[D4.P]["no_phone"] == r.w.now.isoformat()


@pytest.mark.asyncio
async def test_setup_rows_never_mutate_the_producer_value():
    """B-L3."""
    d = GD.DerivedInputs(person=D4.P, phones=["device_tracker.x"], doors=["cover.orig"])
    r = await _ao(rows={D4.P: d})
    r.ao.setup_rows()
    assert d.doors == ["cover.orig"]
