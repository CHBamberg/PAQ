"""Setup upgrades older term tables without replacing administrator edits."""
import csv
import shutil
import sqlite3
import subprocess

import pytest


def terms(db):
    with sqlite3.connect(db) as con:
        return con.execute(
            "SELECT item_key, lang, term, verified, source FROM paq_terms ORDER BY item_key, lang"
        ).fetchall()


@pytest.mark.parametrize("partial", [False, True])
def test_setup_adds_missing_italian_terms_only(env, tmp_path, partial):
    base = tmp_path / "site"
    shutil.copytree(env["base"], base)
    db = base / "private/db/test.sqlite"
    csv_path = base / "private/data/paq_terms.csv"
    with csv_path.open(encoding="utf-8", newline="") as f:
        expected = {r["key"]: r for r in csv.DictReader(f) if r["lang"] == "it"}
    # A custom CSV may contain additional keys or languages: don't migrate those.
    with csv_path.open("a", encoding="utf-8") as f:
        f.write("extra,it,extra,1,custom\npleasant,fr,agréable,1,custom\n")
    with sqlite3.connect(db) as con:
        # Simulate an installation created before this migration existed.
        con.execute("DELETE FROM settings WHERE skey = 'terms.italian_migrated'")
        con.execute("DELETE FROM paq_terms WHERE lang = 'it'")
        con.execute("DELETE FROM paq_terms WHERE item_key = 'calm' AND lang = 'de'")
        con.execute("UPDATE paq_terms SET term = 'Custom', verified = 0, source = 'mine' WHERE item_key = 'pleasant' AND lang = 'en'")
        if partial:
            con.execute("INSERT INTO paq_terms VALUES ('pleasant', 'it', 'Personale', 0, 'my source')")
    before = terms(db)
    for _ in range(2):
        run = subprocess.run(
            ["php", str(base / "private/setup.php"), "--public-dir", str(base / "public")],
            capture_output=True, text=True,
        )
        assert run.returncode == 0, run.stdout + run.stderr
        after = terms(db)
        assert set(before) <= set(after)
        assert len(after) == len(before) + (7 if partial else 8)
        for key, row in expected.items():
            if partial and key == "pleasant":
                assert (key, "it", "Personale", 0, "my source") in after
            else:
                assert (key, "it", row["term"], int(row["verified"]), row["source"]) in after
        assert not any(row[0] == "extra" or row[1] == "fr" for row in after)
    with sqlite3.connect(db) as con:
        con.execute("DELETE FROM paq_terms WHERE item_key = 'calm' AND lang = 'it'")
    run = subprocess.run(
        ["php", str(base / "private/setup.php"), "--public-dir", str(base / "public")],
        capture_output=True, text=True,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert not any(row[:2] == ("calm", "it") for row in terms(db))


def test_fresh_database_has_all_bundled_terms(env):
    rows = terms(env["db"])
    with (env["priv"] / "data/paq_terms.csv").open(encoding="utf-8", newline="") as f:
        expected = {(r["key"], r["lang"], r["term"], int(r["verified"]), r["source"])
                    for r in csv.DictReader(f)}
    assert set(rows) == expected
