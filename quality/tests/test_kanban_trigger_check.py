"""scripts/kanban_trigger_check.py — PARKED-TRIGGER-WATCH-1.

The remote half is executed for real, by the local interpreter, against a real
SQLite file: only the ssh hop is replaced.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import kanban_trigger_check as ktc  # noqa: E402

LOCAL = [sys.executable, "-"]


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "ura.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE log (kind TEXT, n INTEGER)")
    con.execute("INSERT INTO log VALUES ('page', 7)")
    con.commit()
    con.close()
    return str(path)


def _rows(db):
    con = sqlite3.connect(db)
    try:
        return con.execute("SELECT * FROM log").fetchall()
    finally:
        con.close()


def test_only_parked_cards_with_a_query_are_collected():
    cards = [
        {"id": "A", "status": "parked", "trigger_sql": "SELECT 1"},
        {"id": "B", "status": "done", "trigger_sql": "SELECT 1"},
        {"id": "C", "status": "parked"},
    ]
    assert ktc.collect(cards) == {"A": "SELECT 1"}


def test_row_means_fired_and_no_row_means_quiet(db, capsys):
    res = ktc.run(
        {
            "HIT": "SELECT kind, n FROM log WHERE n > 5",
            "MISS": "SELECT kind FROM log WHERE n > 50",
        },
        db,
        LOCAL,
    )
    assert res == {"HIT": {"row": ["page", "7"]}, "MISS": {"row": None}}
    assert ktc.report(res) == 2
    out = capsys.readouterr().out
    assert "FIRED  HIT: page | 7" in out
    assert "1 fired, 1 quiet, 0 not evaluated" in out


def test_quoting_in_a_query_survives_the_trip(db):
    sql = "SELECT kind || '\"{x}\\n''é' FROM log\nWHERE kind LIKE '%ag%'"
    assert ktc.run({"Q": sql}, db, LOCAL)["Q"]["row"] == ["page\"{x}\\n'é"]


def test_all_quiet_exits_zero(db):
    res = ktc.run({"MISS": "SELECT 1 FROM log WHERE n > 50"}, db, LOCAL)
    assert ktc.report(res) == 0


def test_bad_query_is_an_error_and_does_not_hide_the_others(db, capsys):
    res = ktc.run({"BAD": "SELECT * FROM nope", "HIT": "SELECT 1"}, db, LOCAL)
    assert "no such table" in res["BAD"]["error"]
    assert res["HIT"] == {"row": ["1"]}
    assert ktc.report(res) == 1
    assert "FIRED  HIT" in capsys.readouterr().out


@pytest.mark.parametrize(
    "sql",
    ["DELETE FROM log", "DROP TABLE log", "SELECT 1; DELETE FROM log"],
)
def test_a_stored_query_cannot_write(db, sql):
    assert "error" in ktc.run({"W": sql}, db, LOCAL)["W"]
    assert _rows(db) == [("page", 7)]


def test_runaway_query_is_stopped(db, monkeypatch):
    monkeypatch.setattr(ktc, "QUERY_TIMEOUT_S", 0.2)
    sql = (
        "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) "
        "SELECT x FROM c WHERE x < 0"
    )
    assert "interrupted" in ktc.run({"SLOW": sql}, db, LOCAL)["SLOW"]["error"]


@pytest.mark.parametrize("value", ["", "  ", None, ["SELECT 1"]])
def test_unusable_query_is_an_error_not_quiet(db, value):
    assert ktc.report(ktc.run({"X": value}, db, LOCAL)) == 1


@pytest.mark.parametrize(
    "command",
    [
        [sys.executable, "-c", "import sys; sys.exit('no route to host')"],
        [sys.executable, "-c", "pass"],
        ["/nonexistent-ssh"],
    ],
)
def test_unreachable_host_is_an_error_for_every_card(db, command, capsys):
    res = ktc.run({"A": "SELECT 1", "B": "SELECT 1"}, db, command)
    assert ktc.report(res) == 1
    assert "0 quiet, 2 not evaluated" in capsys.readouterr().out


def test_main_reads_the_board_and_builds_the_ssh_command(tmp_path, monkeypatch):
    data = tmp_path / "k.yaml"
    data.write_text(
        yaml.safe_dump(
            {"cards": [{"id": "A", "status": "parked", "trigger_sql": "SELECT 1"}]}
        )
    )
    seen = {}

    def fake_run(queries, db, command):
        seen.update(queries=queries, db=db, command=command)
        return {"A": {"row": None}}

    monkeypatch.setattr(ktc, "run", fake_run)
    assert ktc.main(["--data", str(data), "--host", "h", "--db", "/d"]) == 0
    assert seen["queries"] == {"A": "SELECT 1"}
    assert seen["db"] == "/d"
    assert seen["command"][0] == "ssh" and seen["command"][-2:] == ["h", "python3 -"]


def test_missing_board_file_exits_one(tmp_path):
    assert ktc.main(["--data", str(tmp_path / "none.yaml")]) == 1
