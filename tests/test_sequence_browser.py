"""Browser test: one link with both modules; a participant does the PAQ, then the repertory grid."""
from __future__ import annotations

import sqlite3

import pytest

from test_browser import KEYS, db, new_page, pw, set_setting, write_wav  # noqa: F401  (pw is a fixture)

CODE = "TSTGCODE"          # test group: listening is not enforced


@pytest.fixture(scope="module")
def site(env):
    audio = env["base"] / "public" / "audio"
    audio.mkdir(exist_ok=True)
    with sqlite3.connect(env["db"]) as c:
        c.execute("DELETE FROM clip_use"); c.execute("DELETE FROM clips")
        for i in range(1, 5):
            name = f"seq_{i:02d}.wav"
            write_wav(audio / name, freq=220 * i)
            c.execute("INSERT INTO clips (clip_id, filename) VALUES (?,?)", (i, name))
            c.execute("INSERT INTO clip_use (clip_id, module_id) VALUES (?, 'paq')", (i,))
            c.execute("INSERT INTO clip_use (clip_id, module_id) VALUES (?, 'rgt')", (i,))
    set_setting(env, "modules.enabled", '["paq","rgt"]')
    set_setting(env, "rgt.similarity_backend", '"text"')
    set_setting(env, "rgt.max_triads", "2")
    set_setting(env, "stimuli.clips_per_participant", "2")
    set_setting(env, "attention.enabled", "false")
    set_setting(env, "device.block_mobile", "false")
    return env


def test_paq_then_repertory_grid(site, pw):
    ctx, page = new_page(pw, "desktop")
    try:
        page.goto(f"{site['url']}/?c={CODE}&lang=en")
        page.wait_for_selector("#consent")
        assert "TEST GROUP" in page.inner_text(".testbar")
        page.check("#consent"); page.click("#go")
        page.wait_for_selector("input[name=age_group]")
        for name, val in [("age_group", "25-34"), ("gender", "na"), ("first_language", "en"), ("sound_expertise", "hobby"), ("residence", "city")]:
            page.check(f"input[name={name}][value='{val}']")
        page.check("input[name=site_relation][value=resident]")
        page.check("input[name=participant_type][value=lay]")
        page.click("#go")
        page.wait_for_selector("input[name=device]")
        page.check("input[name=device][value=headphones]"); page.check("input[name=env][value=quiet]"); page.check("input[name=hear][value=no]"); page.check("input[name=visit_purpose][value=walk]")
        page.click("#go")
        page.wait_for_selector("#play")
        page.click("#play")
        page.wait_for_function("!document.getElementById('go').disabled", timeout=15000)
        page.click("#go")                                                  # volume done, once for both parts
        page.wait_for_selector("ol.muted")                                 # PAQ instructions
        page.click("#go")
        for n in range(1, 6):                                              # PAQ ratings; a test group need not listen
            page.wait_for_selector("#paq, .part", state="attached", timeout=15000)
            if page.query_selector("#paq") is None:
                break
            for k in KEYS:
                page.check(f"input[name={k}][value='3']")
            page.check("input[name=paq_noticed_sounds][value=birds]")
            page.check("input[name=paq_comfort][value='3']")
            heading = page.inner_text("h1")
            page.click("#submit")
            page.wait_for_function("(h) => { const e = document.querySelector('h1'); return e && e.textContent !== h; }", arg=heading, timeout=15000)
        page.wait_for_selector("#go")
        assert page.inner_text("h1") == "Part 2 of 2"                      # transition page
        # both sessions exist already (the second was created at the transition) and are linked
        rows = db(site, "SELECT participant_id FROM participants ORDER BY started_at DESC LIMIT 1")
        pid1 = rows[0][0]
        assert db(site, "SELECT COUNT(*) FROM rgt_participants WHERE person_id=?", pid1)[0][0] == 1
        page.click("#go")
        page.wait_for_selector(".example")                                 # RGT instructions: no volume page again
        page.click("#go")
        for n in range(1, 6):
            page.wait_for_selector(".clips, #credits", state="attached", timeout=15000)
            if page.query_selector("#credits"):
                break
            for pos in "ABC":
                page.click(f".clip[data-pos={pos}] .playbtn")
                page.wait_for_selector(f".clip[data-pos={pos}] .status.ok", timeout=15000)
            page.click(".clip[data-pos=A] .selbtn"); page.click(".clip[data-pos=B] .selbtn")
            page.wait_for_selector("#form:not([hidden])")
            page.fill("#sim", f"calm {n}"); page.fill("#con", f"busy {n}")
            heading = page.inner_text("h1")
            page.click("#submit")
            page.wait_for_function("(h) => { const e = document.querySelector('h1'); return e && e.textContent !== h; }", arg=heading, timeout=15000)
        else:
            pytest.fail("the grid did not end")
    except Exception as e:
        raise AssertionError(f"{e}\n--- page text ---\n{page.inner_text('body')[:600]}\n--- problems ---\n{page.problems}") from None
    finally:
        ctx.close()
    assert page.problems == []
    assert db(site, "SELECT stop_reason FROM participants WHERE participant_id=?", pid1) == [("completed",)]
    assert db(site, "SELECT stop_reason, COUNT(*) FROM rgt_participants WHERE person_id=? GROUP BY stop_reason", pid1) == [("max_triads", 1)]
    # demographics were copied to the second session
    assert db(site, "SELECT age_group, listening_device FROM rgt_participants WHERE person_id=?", pid1) == [("25-34", "headphones")]
