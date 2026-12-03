"""Tests for file-based module texts (pilot: core + paq, de/en), export script, validation, fallback, and precedence."""
from __future__ import annotations

import json
import re
import sqlite3
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXPORT_SCRIPT = ROOT / "scripts" / "export_module_texts.py"


def get_json(url: str) -> dict:
    with urllib.request.urlopen(url) as r:
        assert r.status == 200
        return json.loads(r.read().decode())


def placeholders(s: str) -> set[str]:
    return set(re.findall(r"\{(\w+)\}", s))


def test_pilot_files_exist_and_match_placeholders():
    """Pilot files for core and paq exist in de/en, have identical keys per module, and preserve placeholders."""
    for mod in ("core", "paq"):
        de = json.loads((ROOT / "private" / "modules" / mod / "texts" / "de.json").read_text(encoding="utf-8"))
        en = json.loads((ROOT / "private" / "modules" / mod / "texts" / "en.json").read_text(encoding="utf-8"))
        assert isinstance(de, dict) and isinstance(en, dict)
        assert len(de) > 0
        assert set(de.keys()) == set(en.keys())
        for k in de:
            assert isinstance(de[k], str) and de[k].strip()
            assert isinstance(en[k], str) and en[k].strip()
            assert placeholders(de[k]) == placeholders(en[k]), f"{mod}.{k} placeholder mismatch"


def test_export_script_writes_and_merges_db_overrides(tmp_path):
    """export_module_texts.py exports core+paq and merges SQLite text_overrides when --db is given."""
    db_path = tmp_path / "test.sqlite"
    with sqlite3.connect(db_path) as c:
        c.execute("CREATE TABLE text_overrides (lang TEXT, tkey TEXT, tvalue TEXT)")
        c.execute("INSERT INTO text_overrides VALUES ('en', 'welcome_title', 'Custom DB Welcome')")
        c.execute("INSERT INTO text_overrides VALUES ('de', 'rate_submit', 'Eigener Knopf')")

    out_dir = tmp_path / "modules"
    res = subprocess.run(
        [sys.executable, str(EXPORT_SCRIPT), "--out-dir", str(out_dir), "--db", str(db_path)],
        capture_output=True, text=True, check=True,
    )
    assert "wrote core/texts/en.json" in res.stdout
    core_en = json.loads((out_dir / "core" / "texts" / "en.json").read_text(encoding="utf-8"))
    paq_de = json.loads((out_dir / "paq" / "texts" / "de.json").read_text(encoding="utf-8"))
    assert core_en["welcome_title"] == "Custom DB Welcome"
    assert paq_de["rate_submit"] == "Eigener Knopf"


def test_loader_validates_and_ignores_malformed_files(tmp_path):
    """platform_module_texts() ignores invalid JSON, empty/non-string values, and unsafe keys without crashing."""
    priv = tmp_path / "private"
    (priv / "modules" / "core" / "texts").mkdir(parents=True)
    (priv / "modules" / "paq" / "texts").mkdir(parents=True)
    (priv / "modules" / "bad..mod" / "texts").mkdir(parents=True)

    (priv / "modules" / "core" / "texts" / "en.json").write_text(json.dumps({
        "welcome_title": "From Core File",
        "empty_val": "   ",
        "num_val": 123,
        "too_long": "x" * 4001,
        "bad key!": "ignored",
    }), encoding="utf-8")
    (priv / "modules" / "paq" / "texts" / "en.json").write_text("{not valid json", encoding="utf-8")
    (priv / "modules" / "bad..mod" / "texts" / "en.json").write_text('{"welcome_title": "Hacked"}', encoding="utf-8")

    php = (
        f"require {json.dumps(str(ROOT / 'private/lib/platform.php'))}; "
        f"echo json_encode(platform_module_texts({json.dumps(str(priv))}));"
    )
    out = subprocess.run(["php", "-r", php], capture_output=True, text=True, check=True).stdout
    loaded = json.loads(out)
    assert loaded == {"en": {"welcome_title": "From Core File"}}


def test_precedence_and_fallback_in_config_api(env):
    """Precedence: static/texts.json < module texts (r=texts) < text_overrides (r=config) < group_texts; no secrets exposed."""
    # Without DB overrides, r=config texts is empty (preserves existing contract)
    cfg0 = get_json(f"{env['url']}/api.php?r=config")
    assert not cfg0["texts"]

    # 1. Modify module text file in temp workspace -> served by r=texts
    core_en = env["priv"] / "modules" / "core" / "texts" / "en.json"
    data = json.loads(core_en.read_text(encoding="utf-8"))
    data["welcome_title"] = "File Welcome"
    data["consent_text"] = "File Consent"
    core_en.write_text(json.dumps(data), encoding="utf-8")

    mod_texts = get_json(f"{env['url']}/api.php?r=texts")
    assert mod_texts["en"]["welcome_title"] == "File Welcome"
    assert mod_texts["en"]["consent_text"] == "File Consent"
    raw_dump = json.dumps(mod_texts)
    assert "admin_password" not in raw_dump and "db_credentials" not in raw_dump

    # 2. Study-wide DB override in r=config beats module text file
    with sqlite3.connect(env["db"]) as c:
        c.execute("INSERT INTO text_overrides (lang, tkey, tvalue) VALUES ('en', 'welcome_title', 'DB Welcome')")
    cfg2 = get_json(f"{env['url']}/api.php?r=config")
    assert cfg2["texts"]["en"]["welcome_title"] == "DB Welcome"
    assert "consent_text" not in cfg2["texts"]["en"]

    # 3. Group DB override beats study-wide DB override
    with sqlite3.connect(env["db"]) as c:
        c.execute("INSERT INTO group_texts (lang, tkey, tvalue, gcode) VALUES ('en', 'welcome_title', 'Group Welcome', 'TSTGCODE')")
    cfg3 = get_json(f"{env['url']}/api.php?r=config&c=TSTGCODE")
    assert cfg3["texts"]["en"]["welcome_title"] == "Group Welcome"
    # Other groups still see study-wide DB override
    cfg4 = get_json(f"{env['url']}/api.php?r=config&c=OPENCODE")
    assert cfg4["texts"]["en"]["welcome_title"] == "DB Welcome"
