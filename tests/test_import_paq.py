"""Import of sessions exported from another PAQ database (private/import_paq.php)."""
from __future__ import annotations

import csv
import io
import sqlite3
import subprocess
from pathlib import Path

import pytest

from test_rgt import Admin

DATA = Path(__file__).resolve().parent / "data"
DE, EN = "P-4MkX78zvFk4m", "P-u7D3uc-ja37S"


@pytest.fixture(scope="module")
def files(env, tmp_path_factory):
    """The old exports, with the clip names of the test database (01.flac -> clip_01.flac)."""
    d = tmp_path_factory.mktemp("old")
    (d / "p.csv").write_text((DATA / "old_participants.csv").read_text())
    (d / "r.csv").write_text(__import__("re").sub(r",0(\d)\.flac,", r",clip_0\1.flac,", (DATA / "old_ratings.csv").read_text()))
    return d / "p.csv", d / "r.csv"


def run(env, files, *extra, code="OPENCODE"):
    priv = Path(env["db"]).parent.parent
    return subprocess.run(["php", str(priv / "import_paq.php"), str(files[0]), str(files[1]), "--code", code,
                           "--id", f"{DE}=03", "--id", f"{EN}=04", *extra], capture_output=True, text=True)


def count(env, sql, *a):
    with sqlite3.connect(env["db"]) as c:
        return c.execute(sql, a).fetchone()[0]


def test_dry_run_writes_nothing(env, files):
    r = run(env, files)
    assert r.returncode == 0, r.stderr
    assert "DRY RUN" in r.stdout and "03" in r.stdout and "04" in r.stdout
    assert count(env, "SELECT COUNT(*) FROM participants WHERE participant_id IN (?,?)", DE, EN) == 0


def test_refuses_unknown_clip_code_and_bad_data(env, files, tmp_path):
    assert "not in the list of group codes" in run(env, files, code="NOSUCHCODE").stderr
    bad = tmp_path / "r.csv"
    bad.write_text(files[1].read_text().replace("clip_03.flac", "nope.flac"))
    r = run(env, (files[0], bad), "--apply")
    assert r.returncode == 1 and "nope.flac" in r.stderr
    bad.write_text(files[1].read_text().replace(",2,4,5,4,4,1,1,2,", ",9,4,5,4,4,1,1,2,"))
    assert "not 1 to 5" in run(env, (files[0], bad)).stderr
    assert count(env, "SELECT COUNT(*) FROM participants WHERE participant_id IN (?,?)", DE, EN) == 0


def test_import_and_report(env, files):
    r = run(env, files, "--apply")
    assert r.returncode == 0, r.stderr
    assert "Imported 2 sessions with 6 ratings" in r.stdout
    assert count(env, "SELECT COUNT(*) FROM ratings r JOIN presentations p USING (presentation_id) WHERE p.participant_id = ?", DE) == 3
    with sqlite3.connect(env["db"]) as c:
        row = c.execute("SELECT external_id, access_code, person_id, language, stop_reason, config_version FROM participants WHERE participant_id = ?", (EN,)).fetchone()
        order = c.execute("SELECT p.order_index, c.filename, r.pleasant, r.rt_ms FROM presentations p JOIN clips c USING (clip_id) JOIN ratings r USING (presentation_id) WHERE p.participant_id = ? ORDER BY 1", (DE,)).fetchall()
    assert row == ("04", "OPENCODE", EN, "en", "completed", "imported (0.1-test)")
    assert order == [(1, "clip_03.flac", 2, 32689), (2, "clip_01.flac", 4, 24961), (3, "clip_02.flac", 3, 22338)]
    # the report and the downloads show them like any other session, with their identifier and group
    a = Admin(env)
    _, text = a.get("/report.php?download=ratings&include_unfinished=1")
    rows = list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))
    mine = [x for x in rows if x["participant_id"] in (DE, EN)]
    assert len(mine) == 6 and {x["external_id"] for x in mine} == {"03", "04"} and {x["group"] for x in mine} == {"open"}
    assert [x["filename"] for x in mine if x["participant_id"] == DE] == ["clip_03.flac", "clip_01.flac", "clip_02.flac"]


def test_second_import_is_refused(env, files):
    r = run(env, files, "--apply")
    assert r.returncode == 1 and "exists already" in r.stderr
    assert count(env, "SELECT COUNT(*) FROM participants WHERE participant_id IN (?,?)", DE, EN) == 2
