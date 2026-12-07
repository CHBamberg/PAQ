"""Tests for F9: Italian SATP language pilot (terms, adjusted angles, module texts, ISO calculation, and browser switching)."""
from __future__ import annotations

import csv
import json
import math
import sqlite3
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
EXPECTED_IT_TERMS = {
    "pleasant": "Piacevole",
    "vibrant": "Vivace",
    "eventful": "Dinamico",
    "chaotic": "Caotico",
    "annoying": "Disturbante",
    "monotonous": "Monotono",
    "uneventful": "Statico",
    "calm": "Calmo",
}
EXPECTED_IT_ANGLES = [0, 57, 104, 142, 170, 274, 285, 336]


def _call(env, route, method="GET", body=None):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(f"{env['url']}/api.php?r={route}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(req) as r:
        return r.status, json.loads(r.read().decode())


def test_italian_texts_terms_and_angles_files():
    """Italian JSON files, paq_terms.csv rows, config.ini angles, and core/module.json options are valid and complete."""
    # 1) core/module.json options include 'it'
    core_mod = json.loads((ROOT / "private/modules/core/module.json").read_text(encoding="utf-8"))
    lang_set = next(s for s in core_mod["settings"] if s["key"] == "study.languages")
    def_set = next(s for s in core_mod["settings"] if s["key"] == "study.default_language")
    assert "it" in lang_set["options"] and "it" in def_set["options"]

    # 2) paq_terms.csv has all 8 verified SATP Italian terms
    with (ROOT / "private/data/paq_terms.csv").open(encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["lang"] == "it"]
    assert len(rows) == 8
    for r in rows:
        assert r["term"] == EXPECTED_IT_TERMS[r["key"]]
        assert r["verified"] == "1"
        assert "110050" in r["source"]

    # 3) All module it.json files are valid JSON, non-empty, and match en.json keys
    for mod in ("core", "paq", "example_survey"):
        en = json.loads((ROOT / f"private/modules/{mod}/texts/en.json").read_text(encoding="utf-8"))
        it = json.loads((ROOT / f"private/modules/{mod}/texts/it.json").read_text(encoding="utf-8"))
        assert set(it.keys()) == set(en.keys()), f"{mod}/texts/it.json keys mismatch en.json"
        for k, v in it.items():
            assert isinstance(v, str) and v.strip() != "", f"{mod}/texts/it.json[{k}] empty"


def test_italian_offered_in_api_and_iso_angles_computed(env):
    """API offers 'it', serves Italian texts/terms/angles, and computes ISO coordinates with Italian adjusted angles."""
    st, cfg = _call(env, "config")
    assert st == 200
    assert "it" in cfg["languages"]
    assert {it["key"]: it["terms"]["it"] for it in cfg["items"]} == EXPECTED_IT_TERMS

    st, texts = _call(env, "texts")
    assert st == 200 and "it" in texts
    assert texts["it"]["welcome_title"] == "Benvenuto"
    assert texts["it"]["circumplex_vibrant"] == "Vivace"
    assert texts["it"]["example_survey_title"] == "Breve questionario sul contesto"

    # Start an Italian PAQ session on test group and verify ISO calculation uses Italian angles
    st, sess = _call(env, "session", "POST", {"module": "paq", "access_code": "TSTGCODE", "language": "it"})
    assert st == 200
    pid = sess["participant_id"]
    st, nxt = _call(env, f"next&pid={pid}")
    assert st == 200 and nxt["done"] is False
    pres_id = nxt["item"]["presentation_id"]

    # Deliberately asymmetric ratings so adjusted angles (57, 104, 142, 170, 274, 285, 336) differ from 45-deg ISO
    ratings = {
        "pleasant": 5, "vibrant": 4, "eventful": 2, "chaotic": 1,
        "annoying": 2, "monotonous": 3, "uneventful": 4, "calm": 5,
    }
    st, res = _call(env, "response", "POST", {
        "participant_id": pid, "presentation_id": pres_id, "ratings": ratings, "language": "it",
    })
    assert st == 200

    # Independent ground-truth ISO calculation using Italian angles
    keys = ["pleasant", "vibrant", "eventful", "chaotic", "annoying", "monotonous", "uneventful", "calm"]
    xs = [ratings[k] * math.cos(math.radians(a)) for k, a in zip(keys, EXPECTED_IT_ANGLES)]
    ys = [ratings[k] * math.sin(math.radians(a)) for k, a in zip(keys, EXPECTED_IT_ANGLES)]
    max_x = sum(4 * abs(math.cos(math.radians(a))) for a in EXPECTED_IT_ANGLES) / 2
    max_y = sum(4 * abs(math.sin(math.radians(a))) for a in EXPECTED_IT_ANGLES) / 2
    exp_p = round(sum(xs) / max_x, 6)
    exp_e = round(sum(ys) / max_y, 6)

    import http.cookiejar
    import io
    import urllib.parse

    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    op.open(urllib.request.Request(env["url"] + "/report.php", data=urllib.parse.urlencode({"password": "secret-pw"}).encode()))
    csv_text = op.open(f"{env['url']}/report.php?download=ratings&include_test=1").read().decode("utf-8-sig")
    row = next(r for r in csv.DictReader(io.StringIO(csv_text)) if r["participant_id"] == pid)
    assert row["language"] == "it"
    assert abs(float(row["iso_pleasant"]) - exp_p) < 1e-4
    assert abs(float(row["iso_eventful"]) - exp_e) < 1e-4


def test_italian_language_switcher_in_browser(env):
    """Language switcher offers IT and switches UI + PAQ terms to Italian in Chromium."""
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context()
        page = ctx.new_page()
        try:
            page.goto(f"{env['url']}/?c=TSTGCODE&lang=en")
            page.wait_for_selector("#lang-switch button[data-lang=it]")
            assert "Welcome" in page.locator("h1").inner_text()

            page.click("#lang-switch button[data-lang=it]")
            assert "Benvenuto" in page.locator("h1").inner_text()
            page.check("#consent")
            page.click("#go")
            page.wait_for_selector("input[name=age_group]")
            assert "Alcune domande su di te" in page.locator("h1").inner_text()
        finally:
            ctx.close()
            browser.close()
