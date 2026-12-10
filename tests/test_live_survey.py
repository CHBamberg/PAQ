"""Opt-in PAQ live checks; every selected scenario creates one REAL test session.

    pytest tests/test_live_survey.py --live-url 'https://example.org/survey/?c=TESTCODE'
    pytest tests/test_live_survey.py --live-url 'https://example.org/survey/?c=TESTCODE' --live-scenario all
    pytest tests/test_live_survey.py --live-url 'https://example.org/survey/?c=TESTCODE' --live-scenario filled-notes --live-scenario progress

Without --live-url the live test is skipped. --live-scenario selects blank-notes
(default), filled-notes, progress, or all; pytest parameter IDs also permit -k
selection. --live-headed shows Chromium; --live-timeout bounds each recording in
seconds (default 300). Only PAQ-only groups are supported. Each run verifies the
server's test_group flag before navigation and again before session creation.
The progress scenario requires at least three clips. A survey directory URL
must end in /; redirects and cross-origin requests are blocked. Missing Chromium
causes a clear failure for an explicitly requested live run.
Test-group configuration can change concurrently; this client-side check cannot
make verification and session creation atomic. Never use a production group.
All runs create persistent test records; failed runs may leave partial records.
No admin or deletion operations are performed. The printed unique run ID is used
as the participant identifier when enabled and as notes in filled-notes runs;
blank-notes runs intentionally leave notes empty. Server-generated participant
IDs are printed for identification even when external IDs are disabled. The
checks do not verify database persistence or exports.
"""
from __future__ import annotations

import time
import math
import urllib.parse
import uuid
import sqlite3
import wave
from types import SimpleNamespace

import pytest


def checked_config(config):
    if not isinstance(config, dict) or config.get("test_group") is not True:
        raise ValueError("server did not report test_group=true; refusing to create a session")
    if config.get("module") != "paq" or config.get("modules") != ["paq"]:
        raise ValueError("only PAQ-only groups are supported; RGT and custom modules are unsupported")
    if config.get("module_enabled") is not True:
        raise ValueError("PAQ is not enabled")
    if config.get("response_format") not in ("items", "circumplex"):
        raise ValueError("unsupported PAQ response format")
    return config


def parse_link(url):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.username or parsed.password:
        raise ValueError("--live-url must be an HTTP(S) survey URL without credentials")
    if parsed.path and not parsed.path.endswith("/") and "." not in parsed.path.rsplit("/", 1)[-1]:
        raise ValueError("survey directory URL must end in /")
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    if len(query.get("c", [])) != 1 or not query["c"][0]:
        raise ValueError("--live-url must contain exactly one nonempty c test-group code")
    if query.get("mode", [""])[0] == "interviewer":
        raise ValueError("interviewer mode is not supported")
    return parsed, query["c"][0]


def get_config(request, api_url, code):
    response = request.get(api_url, params={"r": "config", "c": code}, timeout=10000, max_redirects=0)
    if response.status != 200:
        raise ValueError(f"config preflight returned HTTP {response.status}")
    try:
        data = response.json()
    except Exception as exc:
        raise ValueError("config preflight returned invalid JSON") from exc
    return checked_config(data)


def validate_request(req, origin, api_url, code, recheck):
    target = urllib.parse.urlsplit(req.url)
    if (target.scheme, target.netloc) != origin or req.redirected_from:
        raise ValueError("cross-origin request or redirect refused")
    if req.method not in ("GET", "POST"):
        raise ValueError("unexpected request method")
    if req.method == "POST":
        q = urllib.parse.parse_qs(target.query, keep_blank_values=True)
        if target.path != urllib.parse.urlsplit(api_url).path or set(q) != {"r"} or len(q["r"]) != 1 or q["r"][0] not in ("session", "play", "response", "interview", "comment"):
            raise ValueError("unexpected POST endpoint or query")
        if q["r"] == ["session"]:
            body = req.post_data_json
            if not isinstance(body, dict) or body.get("access_code") != code or body.get("module") != "paq":
                raise ValueError("unexpected session group or module")
            recheck()


def validate_clip_progress(values, items, response_count):
    """Compare each clip screen with the server's presentation count, repeats included."""
    assert len(items) >= 3, "progress scenario requires at least three PAQ presentations"
    assert len(values) == len(items) == response_count, "progress, presentation and response counts differ"
    total = items[0].get("n_total")
    assert type(total) is int and total == len(items), "invalid or incomplete server presentation total"
    for index, (value, item) in enumerate(zip(values, items)):
        assert item.get("n_total") == total and item.get("n_done") == index, "inconsistent server presentation counts"
        expected = 100 * index / total
        assert math.isfinite(value) and math.isclose(value, expected, abs_tol=0.11), (
            f"presentation {index + 1}/{total}: progress {value:.2f}%, expected {expected:.2f}%"
        )


def leave_page(page, action):
    page.evaluate("() => { document.querySelector('#app > *').dataset.old = '1'; }")
    action()
    page.wait_for_function("() => !document.querySelector('#app > [data-old]')", timeout=30000)


def complete_rating(page, scenario, run_id, number, timeout_s):
    deadline = time.monotonic() + timeout_s
    page.evaluate("() => { document.querySelector('#step-paq').dataset.liveClip = 'current'; }")
    if page.query_selector(".player #play"):
        page.click(".player #play")
    while time.monotonic() < deadline:
        if not page.query_selector('#step-paq[data-live-clip="current"]'):
            return
        if page.query_selector("#step-interview:not([hidden])"):
            page.click("#interview-done")
        elif page.query_selector("#step-paq:not([hidden])"):
            if page.query_selector("#circumplex-wrap:not(.locked) #paq-circumplex"):
                page.locator("#paq-circumplex").focus()
                page.keyboard.press("ArrowRight")
            elif page.query_selector("#paq:not(.locked)"):
                rows = page.locator("#paq tr[data-key]")
                assert rows.count() == 8, "expected eight PAQ items"
                for i in range(rows.count()):
                    rows.nth(i).locator(f"input[value='{(i + number) % 5 + 1}']").check()
            else:
                page.wait_for_timeout(200)
                continue
            page.check('input[name="paq_noticed_sounds"][value="birds"]')
            page.check('input[name="paq_comfort"][value="3"]')
            page.fill("#paq-notes", run_id if scenario == "filled-notes" else "")
            page.click("#submit")
        elif page.query_selector(".step.scale:not([hidden])"):
            step = page.locator(".step.scale:not([hidden])")
            rows = step.locator("tr[data-key]")
            for i in range(rows.count()):
                rows.nth(i).locator("input[type=radio]").first.check()
            step.locator("button.primary").click()
        elif page.query_selector("#step-comment:not([hidden])"):
            page.fill("#comment-input", run_id)
            page.click("#comment-next")
        else:
            page.wait_for_timeout(200)
            continue
        page.wait_for_timeout(200)
    pytest.fail(f"recording {number}: timed out after {timeout_s}s")


def test_live_survey(request, live_scenario):
    url = request.config.getoption("--live-url")
    if not url:
        pytest.skip("requires explicit --live-url")
    timeout_s = request.config.getoption("--live-timeout")
    run_survey(url, live_scenario, timeout_s, request.config.getoption("--live-headed"))


def run_survey(url, scenario, timeout_s=300, headed=False):
    if not 1 <= timeout_s <= 3600:
        pytest.fail("--live-timeout must be between 1 and 3600 seconds")
    parsed, code = parse_link(url)
    api_url = urllib.parse.urljoin(urllib.parse.urlunsplit(parsed), "api.php")
    run_id = "LIVE-TEST-" + uuid.uuid4().hex[:16]
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=not headed, args=["--autoplay-policy=no-user-gesture-required"])
        context = browser.new_context(viewport={"width": 1280, "height": 800}, service_workers="block")
        try:
            config = get_config(context.request, api_url, code)
            query = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
            id_param = config.get("interface", {}).get("participant_id_param", "pid")
            query = [(k, v) for k, v in query if k != id_param]
            query.append((id_param, run_id))
            safe_url = urllib.parse.urlunsplit(parsed._replace(query=urllib.parse.urlencode(query), fragment=""))
            page = context.new_page()
            page.set_default_timeout(10000)
            blocked = []
            responses = []
            sessions = []
            clip_progress = []
            next_items = []

            def guard(route):
                req = route.request
                try:
                    validate_request(req, (parsed.scheme, parsed.netloc), api_url, code,
                                     lambda: get_config(context.request, api_url, code))
                except Exception as exc:
                    blocked.append(str(exc))
                    route.abort()
                    return
                try:
                    result = route.fetch(max_redirects=0, timeout=30000)
                    if 300 <= result.status < 400:
                        blocked.append("redirect refused")
                        route.abort()
                    else:
                        route.fulfill(response=result)
                except Exception:
                    blocked.append("request failed or redirect refused")
                    route.abort()

            def on_response(response):
                q = urllib.parse.parse_qs(urllib.parse.urlsplit(response.url).query)
                if response.request.method == "GET" and q.get("r") == ["next"]:
                    try:
                        data = response.json()
                        if response.status == 200 and isinstance(data.get("item"), dict):
                            next_items.append(data["item"])
                    except Exception:
                        blocked.append("invalid next response JSON")
                if response.request.method == "POST" and q.get("r") in (["response"], ["session"]):
                    try:
                        data = response.json()
                        body = response.request.post_data_json
                        (sessions if q["r"] == ["session"] else responses).append((response.status, data, body))
                        if q["r"] == ["session"] and response.status == 200:
                            print("Server participant ID:", data.get("participant_id"), flush=True)
                    except Exception:
                        blocked.append("invalid session/response JSON")

            page.route("**/*", guard)
            page.on("response", on_response)
            print(f"\nLive test {run_id}, scenario {scenario}")
            page.goto(safe_url, wait_until="domcontentloaded", timeout=30000)
            idle = 0
            for _ in range(400):
                if blocked:
                    pytest.fail("live safety check failed: " + "; ".join(blocked))
                page.wait_for_selector("#app > *", timeout=30000)
                if page.query_selector("#credits"):
                    break
                if page.query_selector(".spinner"):
                    page.wait_for_timeout(200)
                    idle = 0
                elif page.query_selector("#consent"):
                    leave_page(page, lambda: (page.check("#consent"), page.click("#go")))
                elif page.query_selector("#ext_id"):
                    leave_page(page, lambda: (page.fill("#ext_id", run_id), page.click("#go")))
                elif page.query_selector("input[name=age_group]"):
                    def demographics():
                        for name, val in [("age_group", "25-34"), ("gender", "na"), ("first_language", "en"), ("sound_expertise", "hobby"), ("residence", "city"), ("site_relation", "resident"), ("participant_type", "lay")]:
                            if page.query_selector(f'input[name="{name}"][value="{val}"]'):
                                page.check(f'input[name="{name}"][value="{val}"]')
                        page.click("#go")
                    leave_page(page, demographics)
                elif page.query_selector("input[name=device]"):
                    def listening():
                        for name, val in [("device", "headphones"), ("env", "quiet"), ("hear", "no"), ("visit_purpose", "walk")]:
                            page.check(f'input[name="{name}"][value="{val}"]')
                        page.click("#go")
                    leave_page(page, listening)
                elif page.query_selector("#step-paq"):
                    clip_progress.append(float(page.locator("#progress").get_attribute("data-progress") or 0))
                    complete_rating(page, scenario, run_id, len(responses) + 1, timeout_s)
                elif page.query_selector("#play") and page.query_selector("#go"):
                    def volume():
                        page.click("#play")
                        page.wait_for_function("!document.getElementById('go').disabled", timeout=30000)
                        page.click("#go")
                    leave_page(page, volume)
                elif page.query_selector("ol.muted") and page.query_selector("#go"):
                    leave_page(page, lambda: page.click("#go"))
                else:
                    idle += 1
                    if idle >= 25:
                        pytest.fail(f"unsupported or unexpected page: {page.title()} / {page.locator('#app').inner_text()[:300]}")
                    page.wait_for_timeout(200)
                    continue
                idle = 0
            else:
                pytest.fail("survey did not finish within 400 steps")
            assert not blocked, blocked
            assert len(sessions) == 1 and sessions[0][0] == 200, "session creation failed or was repeated"
            assert responses and all(status == 200 for status, _, _ in responses), "PAQ responses failed"
            assert responses[-1][1].get("done") is True, "server did not confirm completion"
            for _, _, body in responses:
                assert body.get("noticed_sounds") == ["birds"] and body.get("comfort") == 3
                assert body.get("notes") == (run_id if scenario == "filled-notes" else None) or (scenario != "filled-notes" and body.get("notes") == "")
                assert ("ratings" in body) if config["response_format"] == "items" else ("iso_pleasant" in body and "iso_eventful" in body)
            if scenario == "progress":
                validate_clip_progress(clip_progress, next_items, len(responses))
        finally:
            context.close()
            browser.close()


@pytest.mark.parametrize("config", [None, {}, {"test_group": False}, {"test_group": 1}, {"test_group": True, "module": "paq", "modules": ["paq", "rgt"]}])
def test_safety_rejects_unverified_config(config):
    with pytest.raises(ValueError):
        checked_config(config)


def test_safety_rejects_missing_or_ambiguous_code():
    for link in ("https://example.org/", "https://example.org/?c=a&c=b", "file:///x?c=a", "https://example.org/survey?c=a"):
        with pytest.raises(ValueError):
            parse_link(link)


@pytest.mark.parametrize("url,method,body,redirect", [
    ("https://other.invalid/api.php?r=session", "POST", {"access_code": "X", "module": "paq"}, None),
    ("https://example.org/api.php?r=session", "POST", {"access_code": "X", "module": "paq"}, object()),
    ("https://example.org/other.php?r=session", "POST", {"access_code": "X", "module": "paq"}, None),
    ("https://example.org/api.php?r=session&c=OTHER", "POST", {"access_code": "X", "module": "paq"}, None),
    ("https://example.org/api.php?r=session&r=play", "POST", {"access_code": "X", "module": "paq"}, None),
    ("https://example.org/api.php?r=session", "POST", {"access_code": "OTHER", "module": "paq"}, None),
    ("https://example.org/api.php?r=session", "POST", {"access_code": "X", "module": "rgt"}, None),
    ("https://example.org/api.php?r=admin", "POST", {}, None),
])
def test_guard_rejects_unsafe_requests(url, method, body, redirect):
    req = SimpleNamespace(url=url, method=method, post_data_json=body, redirected_from=redirect)
    with pytest.raises(ValueError):
        validate_request(req, ("https", "example.org"), "https://example.org/api.php", "X", lambda: None)


def test_guard_rechecks_before_session():
    req = SimpleNamespace(url="https://example.org/api.php?r=session", method="POST",
                          post_data_json={"access_code": "X", "module": "paq"}, redirected_from=None)
    def reject():
        checked_config({"test_group": False})
    with pytest.raises(ValueError, match="test_group"):
        validate_request(req, ("https", "example.org"), "https://example.org/api.php", "X", reject)


def test_progress_uses_presentations_including_attention_repeats():
    items = [{"n_done": i, "n_total": 4, "clip_id": [1, 2, 1, 3][i]} for i in range(4)]
    validate_clip_progress([0.0, 25.0, 50.0, 75.0], items, 4)


@pytest.mark.parametrize("values", [[0, 10, 20], [0, 33.3, 43.3], [0, 33.3, 100]])
def test_progress_rejects_wrong_even_monotonic_percentages(values):
    items = [{"n_done": i, "n_total": 3} for i in range(3)]
    with pytest.raises(AssertionError, match="expected"):
        validate_clip_progress(values, items, 3)


def test_progress_accepts_rounded_fractions():
    validate_clip_progress([0.0, 33.3, 66.7],
                           [{"n_done": i, "n_total": 3} for i in range(3)], 3)


@pytest.fixture(scope="module")
def isolated_live_site(env):
    """A disposable local server and database, never the configured live URL."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
            browser.close()
        except Exception as exc:
            pytest.skip(f"local integration requires Playwright Chromium: {exc}")
    cfg = env["priv"] / "config.local.ini"
    text = cfg.read_text().replace("clip_duration_s = 2", "clip_duration_s = 2\nvolume_seconds = 1\nclips_per_participant = 3")
    text = text.replace("enabled = true\nn_repeats = 1", "enabled = false\nn_repeats = 1")
    cfg.write_text(text)
    (env["priv"] / "access_codes.csv").write_text(
        "code,max_uses,valid_until,note,test\nLOCALTEST,0,,test,1\nNOTTEST,0,,ordinary,0\n"
    )
    audio = env["base"] / "public" / "audio"
    with sqlite3.connect(env["db"]) as db:
        db.execute("DELETE FROM clip_use")
        db.execute("DELETE FROM clips")
        for i in range(1, 4):
            name = f"local_{i}.wav"
            with wave.open(str(audio / name), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(8000)
                w.writeframes(b"\0\0" * 16000)
            db.execute("INSERT INTO clips (clip_id, filename) VALUES (?,?)", (i, name))
            db.execute("INSERT INTO clip_use (clip_id, module_id) VALUES (?, 'paq')", (i,))
    return env


@pytest.mark.parametrize("scenario", ["blank-notes", "filled-notes", "progress"])
def test_local_full_runner(isolated_live_site, scenario):
    site = isolated_live_site
    with sqlite3.connect(site["db"]) as db:
        before = db.execute("SELECT COUNT(*) FROM participants").fetchone()[0]
    run_survey(site["url"] + "/?c=LOCALTEST", scenario, timeout_s=15)
    with sqlite3.connect(site["db"]) as db:
        assert db.execute("SELECT COUNT(*) FROM participants").fetchone()[0] == before + 1
        participant = db.execute("SELECT participant_id, visit_purpose FROM participants ORDER BY rowid DESC LIMIT 1").fetchone()
        assert participant[1] == "walk"
        notes = db.execute("SELECT r.notes FROM ratings r JOIN presentations p ON p.presentation_id=r.presentation_id WHERE p.participant_id=?", (participant[0],)).fetchall()
        assert len(notes) == 3
        assert all((n[0] or "").startswith("LIVE-TEST-") for n in notes) if scenario == "filled-notes" else all(not n[0] for n in notes)


def test_local_non_test_group_creates_no_session(isolated_live_site):
    site = isolated_live_site
    with sqlite3.connect(site["db"]) as db:
        before = db.execute("SELECT COUNT(*) FROM participants").fetchone()[0]
    with pytest.raises(ValueError, match="test_group"):
        run_survey(site["url"] + "/?c=NOTTEST", "blank-notes", timeout_s=15)
    with sqlite3.connect(site["db"]) as db:
        assert db.execute("SELECT COUNT(*) FROM participants").fetchone()[0] == before


def test_local_circumplex(isolated_live_site):
    site = isolated_live_site
    config = site["priv"] / "config.local.ini"
    original = config.read_text()
    try:
        config.write_text(original + 'paq.response_format = "circumplex"\n')
        run_survey(site["url"] + "/?c=LOCALTEST", "filled-notes", timeout_s=15)
        with sqlite3.connect(site["db"]) as db:
            assert db.execute("SELECT COUNT(*) FROM ratings WHERE response_format='circumplex'").fetchone()[0] == 3
    finally:
        config.write_text(original)


def test_local_progress_with_attention_repeat(isolated_live_site):
    site = isolated_live_site
    config = site["priv"] / "config.local.ini"
    original = config.read_text()
    try:
        config.write_text(original.replace("enabled = false\nn_repeats = 1\nmin_gap = 3",
                                           "enabled = true\nn_repeats = 1\nmin_gap = 1"))
        run_survey(site["url"] + "/?c=LOCALTEST", "progress", timeout_s=15)
        with sqlite3.connect(site["db"]) as db:
            participant = db.execute("SELECT participant_id FROM participants ORDER BY rowid DESC LIMIT 1").fetchone()[0]
            assert db.execute("SELECT COUNT(*) FROM presentations WHERE participant_id=?", (participant,)).fetchone()[0] == 4
    finally:
        config.write_text(original)
