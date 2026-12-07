"""Comprehensive report audit: exact ground-truth verification across PAQ, generic questionnaires, RGT, filters, and CSVs."""
from __future__ import annotations

import csv
import http.cookiejar
import io
import json
import re
import sqlite3
import urllib.parse
import urllib.request

import pytest

PASSWORD = "secret-pw"


def _admin_opener(env):
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    op.open(urllib.request.Request(env["url"] + "/admin.php", data=urllib.parse.urlencode({"password": PASSWORD}).encode()))
    return op


def _csrf(html: str) -> str:
    m = re.search(r'name="csrf" value="([^"]+)"', html)
    assert m
    return m.group(1)


def _add_group(op, env, name: str, test: bool = False) -> str:
    html = op.open(f"{env['url']}/admin.php?tab=groups").read().decode()
    form = {"csrf": _csrf(html), "action": "add_group", "name": name, "max": "0", "until": ""}
    if test:
        form["test"] = "1"
    op.open(urllib.request.Request(f"{env['url']}/admin.php?tab=groups", data=urllib.parse.urlencode(form).encode())).read()
    rows = list(csv.DictReader((env["priv"] / "access_codes.csv").open(encoding="utf-8")))
    return next(r["code"] for r in rows if r["note"] == name).replace("-", "")


def _report_json(op, env, qs: str = "") -> dict:
    html = op.open(f"{env['url']}/report.php{qs}").read().decode()
    m = re.search(r"const D = (\{.*?\});\n", html)
    assert m, f"Missing D JSON for {qs}"
    return json.loads(m.group(1))


def _csv_rows(op, env, what: str, qs: str = "") -> list[dict]:
    sep = "&" if "?" in what else "?"
    url = f"{env['url']}/report.php?download={what}{('&' + qs.lstrip('?')) if qs else ''}"
    with op.open(url) as r:
        assert r.status == 200
        return list(csv.DictReader(io.StringIO(r.read().decode("utf-8-sig"))))


@pytest.fixture(scope="module")
def seeded_env(env):
    """Seed known ground-truth sessions across 2 normal groups and 2 test groups (PAQ, survey, RGT, legacy, repeats, excluded, unfinished)."""
    op = _admin_opener(env)
    g_norm_a = _add_group(op, env, "AuditNormA", test=False)
    g_norm_b = _add_group(op, env, "AuditNormB", test=False)
    g_test_paq = _add_group(op, env, "AuditTestPAQ", test=True)
    g_test_srv = _add_group(op, env, "AuditTestSurvey", test=True)

    with sqlite3.connect(env["db"]) as c:
        # Ensure clips 1..4 are enabled for paq, example_survey, and rgt
        for cid in (1, 2, 3, 4):
            for mod in ("paq", "example_survey", "rgt"):
                c.execute("INSERT OR IGNORE INTO clip_use (clip_id, module_id) VALUES (?, ?)", (cid, mod))

        def add_paq(pid, person_id, code, finished_at, stop_reason, excluded, clip_ratings):
            c.execute(
                "INSERT INTO participants (participant_id, person_id, access_code, language, started_at, finished_at, stop_reason, excluded, config_version, config_snapshot) "
                "VALUES (?,?,?,?, '2026-02-01T10:00:00Z', ?, ?, ?, '1.0', '{}')",
                (pid, person_id, code, "en", finished_at, stop_reason, excluded),
            )
            for idx, (cid, is_rep, val) in enumerate(clip_ratings, 1):
                cur = c.execute(
                    "INSERT INTO presentations (participant_id, order_index, clip_id, is_repeat, item_order) VALUES (?,?,?,?,'[]')",
                    (pid, idx, cid, is_rep),
                )
                pres_id = cur.lastrowid
                c.execute(
                    "INSERT INTO ratings (presentation_id, pleasant, vibrant, eventful, chaotic, annoying, monotonous, uneventful, calm, "
                    "response_format, iso_pleasant, iso_eventful, rt_ms, language, submitted_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?, 'items', 0.2, 0.1, 4000, 'en', '2026-02-01T10:01:00Z')",
                    (pres_id, val, val, val, val, val, val, val, val),
                )

        def add_survey(pid, person_id, code, finished_at, excluded, clip_answers, legacy_answers=None):
            stop = "completed" if finished_at else None
            c.execute(
                "INSERT INTO survey_sessions (participant_id, module_id, person_id, access_code, language, started_at, finished_at, stop_reason, excluded, config_version) "
                "VALUES (?, 'example_survey', ?, ?, 'en', '2026-02-01T10:05:00Z', ?, ?, ?, '1.0')",
                (pid, person_id, code, finished_at, stop, excluded),
            )
            if legacy_answers:
                for qid, val in legacy_answers.items():
                    c.execute(
                        "INSERT INTO survey_answers (participant_id, module_id, presentation_id, clip_id, question_id, answer_text, submitted_at) "
                        "VALUES (?, 'example_survey', NULL, NULL, ?, ?, '2026-02-01T10:06:00Z')",
                        (pid, qid, val),
                    )
                return
            for idx, (cid, ans) in enumerate(clip_answers, 1):
                cur = c.execute(
                    "INSERT INTO survey_presentations (participant_id, module_id, order_index, clip_id) VALUES (?, 'example_survey', ?, ?)",
                    (pid, idx, cid),
                )
                pres_id = cur.lastrowid
                for qid, val in ans.items():
                    c.execute(
                        "INSERT INTO survey_answers (participant_id, module_id, presentation_id, clip_id, question_id, answer_text, submitted_at) "
                        "VALUES (?, 'example_survey', ?, ?, ?, ?, '2026-02-01T10:06:00Z')",
                        (pid, pres_id, cid, qid, val),
                    )

        def add_rgt(pid, person_id, code, finished_at):
            c.execute(
                "INSERT INTO rgt_participants (participant_id, person_id, access_code, mode, language, started_at, finished_at, stop_reason, excluded, config_version, config_snapshot, clip_mapping) "
                "VALUES (?,?,?, 'self', 'en', '2026-02-01T10:10:00Z', ?, ?, 0, '1.0', '{}', '{}')",
                (pid, person_id, code, finished_at, "saturation" if finished_at else None),
            )
            cur = c.execute(
                "INSERT INTO rgt_triads (participant_id, order_index, pos_a, pos_b, pos_c) VALUES (?, 1, 1, 2, 3)",
                (pid,),
            )
            tid = cur.lastrowid
            ccur = c.execute(
                "INSERT INTO rgt_constructs (participant_id, triad_id, similarity_pole, contrast_pole, auto_is_new, created_at) "
                "VALUES (?,?, 'calm', 'busy', 1, '2026-02-01T10:11:00Z')",
                (pid, tid),
            )
            cid = ccur.lastrowid
            c.execute(
                "INSERT INTO rgt_responses (triad_id, pair_a, pair_b, odd_one, no_difference, construct_id, rt_ms, language, submitted_at) "
                "VALUES (?, 'a', 'b', 'c', 0, ?, 5000, 'en', '2026-02-01T10:11:00Z')",
                (tid, cid),
            )

        # AuditNormA:
        # - 2 completed PAQ (P-NA-1: 2 non-repeat + 1 repeat = 3 ratings; P-NA-2: 2 non-repeat = 2 ratings)
        # - 1 unfinished PAQ (P-NA-3: 1 rating)
        # - 1 excluded completed PAQ (P-NA-4: 2 ratings)
        # - 1 completed Survey (S-NA-1: 2 clips)
        # - 1 legacy completed Survey (S-NA-LEG: NULL presentation_id/clip_id, lowercase code)
        add_paq("P-NA-1", "P-NA-1", g_norm_a, "2026-02-01T10:02:00Z", "completed", 0, [(1, 0, 4), (2, 0, 3), (1, 1, 4)])
        add_paq("P-NA-2", "P-NA-2", g_norm_a, "2026-02-01T10:02:00Z", "completed", 0, [(1, 0, 5), (2, 0, 2)])
        add_paq("P-NA-3", "P-NA-3", g_norm_a, None, None, 0, [(1, 0, 3)])
        add_paq("P-NA-4", "P-NA-4", g_norm_a, "2026-02-01T10:02:00Z", "completed", 1, [(1, 0, 4), (2, 0, 4)])
        add_survey("S-NA-1", "S-NA-1", g_norm_a, "2026-02-01T10:07:00Z", 0, [
            (1, {"visit_purpose": "rest", "noticed_sounds": '["birds"]', "comfort": "4", "notes": "NormA clip 1"}),
            (2, {"visit_purpose": "walk", "noticed_sounds": '["water"]', "comfort": "5", "notes": "NormA clip 2"}),
        ])
        add_survey("S-NA-LEG", "S-NA-LEG", g_norm_a.lower(), "2026-02-01T10:07:00Z", 0, [], legacy_answers={
            "visit_purpose": "commute", "noticed_sounds": '["traffic"]', "comfort": "3", "notes": "NormA legacy",
        })

        # AuditNormB:
        # - 1 mixed-module person MIX-NB (PAQ completed 2 ratings + Survey completed 2 clips + RGT completed 1 triad)
        add_paq("P-NB-MIX", "MIX-NB", g_norm_b, "2026-02-01T10:02:00Z", "completed", 0, [(1, 0, 4), (2, 0, 4)])
        add_survey("S-NB-MIX", "MIX-NB", g_norm_b, "2026-02-01T10:07:00Z", 0, [
            (1, {"visit_purpose": "rest", "noticed_sounds": '["birds"]', "comfort": "5", "notes": "NormB clip 1"}),
            (2, {"visit_purpose": "other", "noticed_sounds": '["wind"]', "comfort": "3", "notes": ""}),
        ])
        add_rgt("R-NB-MIX", "MIX-NB", g_norm_b, "2026-02-01T10:12:00Z")

        # AuditTestPAQ:
        # - 1 completed PAQ (2 ratings)
        # - 1 unfinished Survey (1 clip answered, finished_at=NULL)
        add_paq("P-TP-1", "P-TP-1", g_test_paq, "2026-02-01T10:02:00Z", "completed", 0, [(1, 0, 1), (2, 0, 1)])
        add_survey("S-TP-1", "S-TP-1", g_test_paq, None, 0, [
            (1, {"visit_purpose": "walk", "noticed_sounds": '["traffic"]', "comfort": "2", "notes": "TestPAQ unf"}),
        ])

        # AuditTestSurvey:
        # - 1 completed Survey (2 clips, HTML payload in notes)
        # - 1 excluded completed Survey (2 clips)
        # - 1 completed RGT
        add_survey("S-TS-1", "S-TS-1", g_test_srv, "2026-02-01T10:07:00Z", 0, [
            (1, {"visit_purpose": "rest", "noticed_sounds": '["birds"]', "comfort": "4", "notes": "<script>x</script> TestSurveyNote"}),
            (2, {"visit_purpose": "walk", "noticed_sounds": '["music"]', "comfort": "5", "notes": ""}),
        ])
        add_survey("S-TS-2", "S-TS-2", g_test_srv, "2026-02-01T10:07:00Z", 1, [
            (1, {"visit_purpose": "commute", "noticed_sounds": '["voices"]', "comfort": "1", "notes": "TestSurvey excluded"}),
            (2, {"visit_purpose": "commute", "noticed_sounds": '["voices"]', "comfort": "1", "notes": ""}),
        ])
        add_rgt("R-TS-1", "R-TS-1", g_test_srv, "2026-02-01T10:12:00Z")

    return {
        **env,
        "codes": {
            "AuditNormA": g_norm_a,
            "AuditNormB": g_norm_b,
            "AuditTestPAQ": g_test_paq,
            "AuditTestSurvey": g_test_srv,
        },
    }


def test_audit_matrix_paq_survey_rgt_and_csv_ground_truth(seeded_env):
    """Verify exact ground-truth counts across all filter combinations, group selections, mixed-module dedup, legacy rows, and CSVs."""
    op = _admin_opener(seeded_env)

    # 1) Mixed-module deduplication in #t-codes (AuditNormB has PAQ + Survey + RGT sharing MIX-NB -> 1 started, 1 finished)
    d_def = _report_json(op, seeded_env)
    codes_by_name = {c["group"]: c for c in d_def["codes"]}
    assert (codes_by_name["AuditNormA"]["started"], codes_by_name["AuditNormA"]["finished"]) == (6, 5)
    assert (codes_by_name["AuditNormB"]["started"], codes_by_name["AuditNormB"]["finished"]) == (1, 1)
    assert (codes_by_name["AuditTestPAQ"]["started"], codes_by_name["AuditTestPAQ"]["finished"]) == (2, 1)
    assert (codes_by_name["AuditTestSurvey"]["started"], codes_by_name["AuditTestSurvey"]["finished"]) == (3, 3)

    # 2) Default (include_test=0, include_marked=0, include_unfinished=0, include_repeats=0, all groups):
    # PAQ: NormA (4 started, 3 finished, 2 included, 4 non-repeat ratings) + NormB (1,1,1,2) => (5, 4, 3, 6)
    # Survey: NormA (2 started, 2 finished, 2 included, 3 responses [2+1 legacy]) + NormB (1,1,1,2) => (3, 3, 3, 5)
    assert set(d_def["all_groups"]) == {"AuditNormA", "AuditNormB"}
    assert (d_def["kpi"]["started"], d_def["kpi"]["finished"], d_def["kpi"]["included"], d_def["kpi"]["ratings"]) == (5, 4, 3, 6)
    assert all(s["group"] in ("AuditNormA", "AuditNormB") for s in d_def["sessions"])
    sv_def = next(s for s in d_def["surveys"] if s["id"] == "example_survey")
    assert (sv_def["started"], sv_def["finished"], sv_def["included"], sv_def["responses"]) == (3, 3, 3, 5)
    assert "TestSurveyNote" not in json.dumps(d_def)

    # Default CSVs: no test rows anywhere
    rat_rows = _csv_rows(op, seeded_env, "ratings")
    assert {r["group"] for r in rat_rows} == {"AuditNormA", "AuditNormB"}, rat_rows
    assert {r["group"] for r in _csv_rows(op, seeded_env, "participants")} == {"AuditNormA", "AuditNormB"}
    assert {r["group"] for r in _csv_rows(op, seeded_env, "survey&module=example_survey")} == {"AuditNormA", "AuditNormB"}
    assert {r["group"] for r in _csv_rows(op, seeded_env, "survey_long")} == {"AuditNormA", "AuditNormB"}
    assert {r["group"] for r in _csv_rows(op, seeded_env, "rgt_constructs")} == {"AuditNormB"}
    assert {r["group"] for r in _csv_rows(op, seeded_env, "rgt_participants")} == {"AuditNormB"}

    # 3) Toggles with include_test=0: unfinished, marked, repeats
    d_unf = _report_json(op, seeded_env, "?include_unfinished=1")
    assert (d_unf["kpi"]["included"], d_unf["kpi"]["ratings"]) == (4, 7)
    d_mrk = _report_json(op, seeded_env, "?include_marked=1")
    assert (d_mrk["kpi"]["included"], d_mrk["kpi"]["ratings"]) == (4, 8)
    d_rep = _report_json(op, seeded_env, "?include_repeats=1")
    assert (d_rep["kpi"]["included"], d_rep["kpi"]["ratings"]) == (3, 7)

    # 4) include_test=1 (unfinished=0, marked=0):
    # PAQ: +TestPAQ (1,1,1,2) => (6, 5, 4, 8)
    # Survey: +TestPAQ (1,0,0,0) + TestSurvey (2,2,1,2) => (6, 5, 4, 7)
    d_test = _report_json(op, seeded_env, "?include_test=1")
    assert set(d_test["all_groups"]) == {"AuditNormA", "AuditNormB", "AuditTestPAQ", "AuditTestSurvey"}
    assert (d_test["kpi"]["started"], d_test["kpi"]["finished"], d_test["kpi"]["included"], d_test["kpi"]["ratings"]) == (6, 5, 4, 8)
    sv_test = next(s for s in d_test["surveys"] if s["id"] == "example_survey")
    assert (sv_test["started"], sv_test["finished"], sv_test["included"], sv_test["responses"]) == (6, 5, 4, 7)

    # With include_test=1&include_unfinished=1&include_marked=1:
    # Survey: TestPAQ unfinished (+1 incl, +1 resp) + TestSurvey excluded (+1 incl, +2 resp) => (6, 5, 6, 10)
    d_all_on = _report_json(op, seeded_env, "?include_test=1&include_unfinished=1&include_marked=1")
    sv_all_on = next(s for s in d_all_on["surveys"] if s["id"] == "example_survey")
    assert (sv_all_on["started"], sv_all_on["finished"], sv_all_on["included"], sv_all_on["responses"]) == (6, 5, 6, 10)

    # 5) Group selection combinations:
    # 5a) 0 groups (gsel=1): everything 0, all CSVs empty
    d_zero = _report_json(op, seeded_env, "?include_test=1&gsel=1")
    assert (d_zero["kpi"]["started"], d_zero["kpi"]["finished"], d_zero["kpi"]["included"], d_zero["kpi"]["ratings"]) == (0, 0, 0, 0)
    sv_zero = next(s for s in d_zero["surveys"] if s["id"] == "example_survey")
    assert (sv_zero["started"], sv_zero["finished"], sv_zero["included"], sv_zero["responses"]) == (0, 0, 0, 0)
    for dl in ("ratings", "participants", "survey&module=example_survey", "survey_long", "rgt_constructs", "rgt_participants"):
        assert _csv_rows(op, seeded_env, dl, "?include_test=1&gsel=1") == []

    # 5b) Single survey-only test group (AuditTestSurvey): PAQ=(0,0,0,0), Survey=(2,2,1,2)
    d_ts = _report_json(op, seeded_env, "?include_test=1&gsel=1&g[]=AuditTestSurvey")
    assert (d_ts["kpi"]["started"], d_ts["kpi"]["finished"], d_ts["kpi"]["included"], d_ts["kpi"]["ratings"]) == (0, 0, 0, 0)
    sv_ts = next(s for s in d_ts["surveys"] if s["id"] == "example_survey")
    assert (sv_ts["started"], sv_ts["finished"], sv_ts["included"], sv_ts["responses"]) == (2, 2, 1, 2)
    assert {r["group"] for r in _csv_rows(op, seeded_env, "survey&module=example_survey", "?include_test=1&gsel=1&g[]=AuditTestSurvey")} == {"AuditTestSurvey"}
    assert {r["group"] for r in _csv_rows(op, seeded_env, "rgt_participants", "?include_test=1&gsel=1&g[]=AuditTestSurvey")} == {"AuditTestSurvey"}

    # 5c) Multi-group (AuditNormB + AuditTestPAQ): PAQ=(2,2,2,4), Survey=(2,1,1,2)
    d_multi = _report_json(op, seeded_env, "?include_test=1&gsel=1&g[]=AuditNormB&g[]=AuditTestPAQ")
    assert (d_multi["kpi"]["started"], d_multi["kpi"]["finished"], d_multi["kpi"]["included"], d_multi["kpi"]["ratings"]) == (2, 2, 2, 4)
    sv_multi = next(s for s in d_multi["surveys"] if s["id"] == "example_survey")
    assert (sv_multi["started"], sv_multi["finished"], sv_multi["included"], sv_multi["responses"]) == (2, 1, 1, 2)


def test_audit_browser_ui_transitions_and_rgt_links(seeded_env):
    """Playwright UI verification across state transitions in admin.php?tab=report and RGT report."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context()
        page = ctx.new_page()
        try:
            _run_audit_browser_ui(seeded_env, page)
        finally:
            ctx.close()
            browser.close()


def _run_audit_browser_ui(seeded_env, page):
    page.goto(f"{seeded_env['url']}/admin.php")
    page.fill("input[name=password]", PASSWORD)
    page.press("input[name=password]", "Enter")
    page.wait_for_selector("a[href='admin.php?tab=report']")

    # 1) Admin Report tab iframe: default -> include_test -> AuditTestSurvey only -> back to all
    page.goto(f"{seeded_env['url']}/admin.php?tab=report")
    page.wait_for_selector("iframe#rep-frame")
    frame = page.frame_locator("iframe#rep-frame")
    frame.locator("#kpis").wait_for()
    assert frame.locator("#kpis .kpi b").all_inner_texts()[:4] == ["5", "4", "3", "6"]
    assert "3\nExample Survey included (3 started, 3 finished, 5 responses)" in frame.locator("#survey-kpis").inner_text()
    assert "TestSurveyNote" not in frame.locator("#survey-results").inner_text()

    # Toggle include_test ON -> all 4 groups checked, KPIs update to (6,5,4,8) & Survey (4 included, 6 started, 5 finished, 7 responses)
    frame.locator("#opts input[name=include_test]").check()
    frame.locator("#opts input[name='g[]'][value='AuditTestSurvey']").wait_for()
    assert frame.locator("#kpis .kpi b").all_inner_texts()[:4] == ["6", "5", "4", "8"]
    assert "4\nExample Survey included (6 started, 5 finished, 7 responses)" in frame.locator("#survey-kpis").inner_text()
    assert "TestSurveyNote" in frame.locator("#survey-results").inner_text()
    assert frame.locator("#survey-results script").count() == 0

    # Select ONLY AuditTestSurvey -> PAQ KPIs (0,0,0,0), Survey (1 included, 2 started, 2 finished, 2 responses), top CSV has only AuditTestSurvey
    for name in ("AuditNormA", "AuditNormB", "AuditTestPAQ"):
        frame.locator(f"#opts input[name='g[]'][value='{name}']").uncheck()
        page.wait_for_timeout(150)
    assert frame.locator("#kpis .kpi b").all_inner_texts()[:4] == ["0", "0", "0", "0"]
    assert "1\nExample Survey included (2 started, 2 finished, 2 responses)" in frame.locator("#survey-kpis").inner_text()
    top_href = page.locator("a.survey-csv").first.get_attribute("href")
    csv_text = page.request.get(f"{seeded_env['url']}/{top_href}").text()
    csv_groups = {r["group"] for r in csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff")))}
    assert csv_groups == {"AuditTestSurvey"}

    # 2) RGT report UI: default (1 started) -> #f-test checked (2 started) and CSV links update
    page.goto(f"{seeded_env['url']}/report.php?module=rgt")
    page.wait_for_selector("#kpis .kpi b")
    assert page.locator("#kpis .kpi b").first.inner_text().strip() == "1"
    assert "include_test=1" not in (page.locator("#dl-rgt-con").get_attribute("href") or "")
    page.check("#f-test")
    assert page.locator("#kpis .kpi b").first.inner_text().strip() == "2"
    assert "include_test=1" in (page.locator("#dl-rgt-con").get_attribute("href") or "")
    assert "include_test=1" in (page.locator("#dl-rgt-part").get_attribute("href") or "")
