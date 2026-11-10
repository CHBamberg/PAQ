"""Browser test of the repertory grid report: the page is drawn in the browser from the embedded data."""
from __future__ import annotations

import pytest

from test_browser import new_page, pw, set_setting  # noqa: F401  (pw is a fixture)
from test_rgt import PASSWORD, TESTGRP, answer, call, hear, rgt_on, session, sql  # noqa: F401


@pytest.fixture(scope="module")
def data(env, rgt_on):
    """Two finished sessions with the same poles and one that stops after one answer; one with an identifier."""
    sql(env, "DELETE FROM rgt_participants")
    set_setting(env, "interface.participant_id", '"ask"')
    ids = []
    for ext, n in (("R-01", 6), ("R-02", 1)):
        pid = session(env, external_id=ext)[1]["participant_id"]
        ids.append(pid)
        for _ in range(n):
            nxt = call(env, "next", pid=pid)[1]
            assert "triad" in nxt or nxt.get("done"), nxt
            if nxt.get("done"):
                break
            hear(env, pid, nxt["triad"])
            answer(env, pid, nxt["triad"], sim="calm water", con="busy traffic")
    yield env
    set_setting(env, "interface.participant_id", None)


def login(page, env, path):
    page.goto(f"{env['url']}/report.php")
    page.fill("input[name=password]", PASSWORD)
    page.click("button")
    page.goto(f"{env['url']}{path}")
    page.wait_for_selector("#kpis .kpi")


def test_rgt_report_is_drawn_and_filters_work(data, pw):
    ctx, page = new_page(pw, "desktop")
    try:
        login(page, data, "/report.php?module=rgt")
        assert "Repertory grid" in page.inner_text("h1")
        assert page.is_checked("#f-test") is False                  # test groups are left out by default
        assert page.locator("#kpis .kpi b").first.inner_text() == "0"
        page.check("#f-test")
        assert page.locator("#kpis .kpi b").first.inner_text() == "2"          # sessions started
        txt = page.inner_text("#groups")
        assert "calm water" in page.inner_text("#groups") or "calm water" in txt   # most frequent labels
        assert page.locator("#groups .heat").count() >= 1 and page.locator("#groups .bar").count() >= 7
        assert "R-01" in page.inner_text("#t-checks")               # the identifier is shown when it exists
        page.uncheck("#f-test")
        assert page.locator("#kpis .kpi b").first.inner_text() == "0"
        assert not page.problems, page.problems
    finally:
        ctx.close()


def test_rgt_report_takes_options_from_the_address_and_embeds(data, pw):
    ctx, page = new_page(pw, "desktop")
    try:
        login(page, data, "/report.php?module=rgt&include_test=1&embed=1")
        assert page.is_checked("#f-test")
        assert page.locator("#kpis .kpi b").first.inner_text() == "2"
        assert "log out" not in page.inner_text("header")           # embedded in the admin area: no header links
        assert not page.problems, page.problems
    finally:
        ctx.close()
