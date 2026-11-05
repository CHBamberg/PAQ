"""Browser test of the repertory grid module: a simulated participant and an interviewer session in headless Chromium."""
from __future__ import annotations

import sqlite3

import pytest

from test_browser import db, new_page, no_overflow, pw, set_setting, write_wav  # noqa: F401  (pw is a fixture)

N_CLIPS = 5
CODE = "TSTGCODE"          # group "test" of the shared fixture: min_play_fraction = 0


@pytest.fixture(scope="module")
def site(env):
    audio = env["base"] / "public" / "audio"
    audio.mkdir(exist_ok=True)
    with sqlite3.connect(env["db"]) as c:
        c.execute("DELETE FROM clip_use"); c.execute("DELETE FROM clips")
        for i in range(1, N_CLIPS + 1):
            name = f"grid_{i:02d}.wav"
            write_wav(audio / name, freq=220 * i)
            c.execute("INSERT INTO clips (clip_id, filename) VALUES (?,?)", (i, name))
            c.execute("INSERT INTO clip_use (clip_id, module_id) VALUES (?, 'rgt')", (i,))
    set_setting(env, "modules.enabled", '["rgt"]')
    set_setting(env, "rgt.similarity_backend", '"text"')
    set_setting(env, "rgt.max_triads", "2")
    set_setting(env, "device.block_mobile", "false")
    return env


def run_grid(page, url, interviewer=False):
    screens = []
    page.goto(url)
    page.wait_for_selector("#consent")
    no_overflow(page, "welcome", screens)
    page.check("#consent")
    if interviewer:
        page.fill("#pw", "secret-pw")
    page.click("#go")
    page.wait_for_selector("input[name=age_group]")
    for name, val in [("age_group", "25-34"), ("gender", "na"), ("first_language", "en"), ("sound_expertise", "hobby"), ("residence", "city")]:
        page.check(f"input[name={name}][value='{val}']")
    page.click("#go")
    page.wait_for_selector("input[name=device]")
    page.check("input[name=device][value=headphones]"); page.check("input[name=env][value=quiet]"); page.check("input[name=hear][value=no]")
    page.click("#go")
    page.wait_for_selector("#play")
    page.click("#play")
    page.wait_for_function("!document.getElementById('go').disabled", timeout=15000)
    page.click("#go")
    page.wait_for_selector(".example")
    no_overflow(page, "instructions", screens)
    page.click("#go")
    for n in range(1, 10):
        page.wait_for_selector(".clips, #credits", state="attached", timeout=15000)
        if page.query_selector("#credits"):
            break
        no_overflow(page, f"triad {n}", screens)
        assert page.is_disabled(".clip[data-pos=A] .selbtn")              # nothing can be chosen before listening
        for pos in "ABC":
            page.click(f".clip[data-pos={pos}] .playbtn")
            page.wait_for_selector(f".clip[data-pos={pos}] .status.ok", timeout=15000)
        page.click(".clip[data-pos=A] .selbtn"); page.click(".clip[data-pos=B] .selbtn")
        page.wait_for_selector("#form:not([hidden])")
        assert "C" in page.inner_text("#con-label") and "A" in page.inner_text("#sim-label")
        no_overflow(page, f"answer {n}", screens)
        page.fill("#sim", f"calm {n}"); page.fill("#con", f"busy {n}")
        heading = page.inner_text("h1")
        page.click("#submit")
        if interviewer:
            page.wait_for_selector(".iv")
            no_overflow(page, "interviewer panel", screens)
            page.check("input[name=j][value=new]")
            page.fill("#note", "ok")
            page.click("#go")
        page.wait_for_function("(h) => { const e = document.querySelector('h1'); return e && e.textContent !== h; }", arg=heading, timeout=15000)
    else:
        pytest.fail("the task did not end")
    return screens


@pytest.mark.parametrize("profile,lang", [("desktop", "en"), ("iPhone 13", "de")])
def test_participant_session(site, pw, profile, lang):
    ctx, page = new_page(pw, profile)
    try:
        run_grid(page, f"{site['url']}/?c={CODE}&lang={lang}")
    except Exception as e:
        raise AssertionError(f"{e}\n--- page text ---\n{page.inner_text('body')[:600]}\n--- problems ---\n{page.problems}") from None
    finally:
        ctx.close()
    assert page.problems == []
    pid, mode, reason, language = db(site, "SELECT participant_id, mode, stop_reason, language FROM rgt_participants ORDER BY started_at DESC LIMIT 1")[0]
    assert (mode, reason, language) == ("online", "max_triads", lang)
    assert db(site, "SELECT COUNT(*) FROM rgt_responses r JOIN rgt_triads t USING (triad_id) WHERE t.participant_id=?", pid)[0][0] == 2
    assert db(site, "SELECT COUNT(*) FROM rgt_play_events e JOIN rgt_triads t USING (triad_id) WHERE t.participant_id=?", pid)[0][0] >= 12
    assert [r[0] for r in db(site, "SELECT similarity_pole FROM rgt_constructs WHERE participant_id=? ORDER BY construct_id", pid)] == ["calm 1", "calm 2"]


def test_interviewer_session(site, pw):
    ctx, page = new_page(pw, "desktop")
    try:
        run_grid(page, f"{site['url']}/?c={CODE}&mode=interviewer&lang=en", interviewer=True)
    except Exception as e:
        raise AssertionError(f"{e}\n--- page text ---\n{page.inner_text('body')[:600]}\n--- problems ---\n{page.problems}") from None
    finally:
        ctx.close()
    assert page.problems == []
    pid, mode = db(site, "SELECT participant_id, mode FROM rgt_participants ORDER BY started_at DESC LIMIT 1")[0]
    assert mode == "interviewer"
    assert db(site, "SELECT COUNT(*) FROM rgt_judgements j JOIN rgt_constructs c USING (construct_id) WHERE c.participant_id=?", pid)[0][0] == 2


def test_wrong_interviewer_password(site, pw):
    ctx, page = new_page(pw, "desktop")
    try:
        page.goto(f"{site['url']}/?c={CODE}&mode=interviewer&lang=en")
        page.check("#consent"); page.fill("#pw", "nope"); page.click("#go")
        page.wait_for_selector("input[name=age_group]")
        for name, val in [("age_group", "25-34"), ("gender", "na"), ("first_language", "en"), ("sound_expertise", "hobby"), ("residence", "city")]:
            page.check(f"input[name={name}][value='{val}']")
        page.click("#go")
        page.wait_for_selector("input[name=device]")
        page.check("input[name=device][value=headphones]"); page.check("input[name=env][value=quiet]"); page.check("input[name=hear][value=no]")
        page.click("#go")
        page.wait_for_selector("#again")                                  # "the password is not correct"
        page.click("#again")
        page.wait_for_selector("#pw")
    finally:
        ctx.close()


def test_embedding_check_in_the_browser(site, pw):
    """With the model files in public/ (python3 scripts/fetch_assets.py) the browser embeds the poles and the server
    compares the vectors. Skipped if the files are not there."""
    if not (site["base"] / "public/static/vendor/transformers.min.js").exists() or not (site["base"] / "public/models").exists():
        pytest.skip("embedding model not downloaded (python3 scripts/fetch_assets.py)")
    set_setting(site, "rgt.similarity_backend", '"embedding"')
    set_setting(site, "rgt.embedding_wait_s", "60")
    ctx, page = new_page(pw, "desktop")
    try:
        run_grid(page, f"{site['url']}/?c={CODE}&lang=en")
    except Exception as e:
        raise AssertionError(f"{e}\n--- page text ---\n{page.inner_text('body')[:600]}\n--- problems ---\n{page.problems}") from None
    finally:
        ctx.close()
        set_setting(site, "rgt.similarity_backend", '"text"')
    assert page.problems == []
    pid = db(site, "SELECT participant_id FROM rgt_participants ORDER BY started_at DESC LIMIT 1")[0][0]
    rows = db(site, "SELECT similarity_backend, emb_similarity IS NOT NULL, emb_contrast IS NOT NULL FROM rgt_constructs WHERE participant_id=? ORDER BY construct_id", pid)
    assert rows[0][1:] == (1, 1)                                           # vectors were sent with the first answer
    assert rows[1][0] == "embedding"                                       # and the second answer was compared with them
