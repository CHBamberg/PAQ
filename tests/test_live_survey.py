"""Fills in a survey on a REAL site like a participant would. Skipped unless --live-url is given.

  python3 -m pytest tests/test_live_survey.py -s --live-url "https://marcellolussana.net/PAQ-modular/?c=REHGPEN7&pid=01"

Quote the address (the & would otherwise end the command). Add --live-headed to watch the browser, --live-timeout N to allow more
than 300 seconds for a recording.

It clicks through: consent, the identifier page (if the link has none, it types the pid of the link or "LIVE-TEST"), demographics,
listening situation, volume, instructions, every recording (plays it to the end, then the interview step, the eight rows and the
scale questions, whatever the group has), and stops at the end page. It checks nothing in the backend.

It creates a REAL finished session in that group. Use the code of a test group; a normal group would get invented answers in its data.
The repertory grid part (RGT) is not filled in: the script stops there and says so.
"""
from __future__ import annotations

import urllib.parse

import pytest

from test_browser import new_page


@pytest.fixture(scope="module")
def pw(request):                                           # same as test_browser.pw, with the option for a visible window
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        try:
            b = p.chromium.launch(headless=not request.config.getoption("--live-headed"),
                                  args=["--autoplay-policy=no-user-gesture-required"])
        except Exception as e:
            pytest.skip(f"Chromium not available: {e}")
        yield p, b
        b.close()


def heading(page):
    el = page.query_selector("h1")
    return (el.inner_text().strip() if el else "")


def leave_page(page, action, timeout_ms=90000):
    """Run `action` (fills a page and clicks its button), then wait until the page has really been replaced. On a real server the
    answer to a click takes a moment, and the old page stays on the screen meanwhile; acting on it twice would block."""
    page.evaluate("() => { const r = document.querySelector('#app > *'); if (r) r.dataset.old = '1'; }")
    action()
    page.wait_for_function("() => { const r = document.querySelector('#app > *'); return !r || !r.dataset.old; }", timeout=timeout_ms)


def click_through_rating_page(page, n, timeout_s):
    """One recording: play it, then answer whichever steps appear (interview, eight rows, scales) until the page changes."""
    start = heading(page)
    page.click("#play")
    waited = 0
    while waited < timeout_s * 1000:
        if page.query_selector("#credits") or heading(page) != start or not page.query_selector(".player"):
            return
        iv = page.query_selector("#step-interview:not([hidden]) #interview-done:not([disabled])")
        paq = page.query_selector("#step-paq:not([hidden]) #submit:not([disabled])")
        scale = page.query_selector(".step.scale:not([hidden]) button.primary:not([disabled])")
        if iv:
            iv.click()
        elif paq:
            keys = page.eval_on_selector_all("#paq tr[data-key]", "rows => rows.map(r => r.dataset.key)")
            for i, k in enumerate(keys):                       # varied answers, so that the session does not look like straightlining
                page.check(f"#paq input[name={k}][value='{(i * 2 + n) % 5 + 1}']")
            paq.click()
        elif scale:
            step = page.query_selector(".step.scale:not([hidden])")
            rows = step.query_selector_all("tr[data-key]")
            for i, r in enumerate(rows):
                points = len(r.query_selector_all("input[type=radio]"))
                r.query_selector(f"input[value='{(i + n) % points + 1}']").check()
            scale.click()
        page.wait_for_timeout(300)
        waited += 300
    pytest.fail(f"recording {n}: no way forward after {timeout_s} s (page: '{heading(page)}')")


def test_fill_in_the_survey(request, pw):
    url = request.config.getoption("--live-url")
    if not url:
        pytest.skip("no --live-url given (this script runs against a real site only on request)")
    timeout_s = request.config.getoption("--live-timeout")
    query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    typed_id = (query.get("pid") or ["LIVE-TEST"])[0]
    ctx, page = new_page(pw, "desktop")
    seen, ratings, idle = [], 0, 0
    try:
        page.goto(url)
        for _ in range(400):
            page.wait_for_selector("#app > *", timeout=30000)
            if page.query_selector("#credits"):
                break
            h = heading(page)
            if page.query_selector(".spinner"):                                        # loading: the next page is coming
                page.wait_for_timeout(300); idle = 0
                continue
            if page.query_selector("#consent"):
                leave_page(page, lambda: (page.check("#consent"), page.click("#go")))
            elif page.query_selector("#ext_id"):
                leave_page(page, lambda: (page.fill("#ext_id", typed_id), page.click("#go")))
            elif page.query_selector("input[name=age_group]"):
                def demographics():
                    for name, val in [("age_group", "25-34"), ("gender", "na"), ("first_language", "en"), ("sound_expertise", "hobby"), ("residence", "city")]:
                        page.check(f"input[name={name}][value='{val}']")
                    page.check("input[name=site_relation][value=resident]")
                    page.check("input[name=participant_type][value=lay]")
                    page.click("#go")
                leave_page(page, demographics)
            elif page.query_selector("input[name=device]"):
                def listening_situation():
                    page.check("input[name=device][value=headphones]"); page.check("input[name=env][value=quiet]"); page.check("input[name=hear][value=no]")
                    page.click("#go")
                leave_page(page, listening_situation)
            elif page.query_selector(".player"):
                ratings += 1
                click_through_rating_page(page, ratings, timeout_s)
            elif page.query_selector("#play") and page.query_selector("#go"):          # volume page
                def volume():
                    page.click("#play")
                    page.wait_for_function("!document.getElementById('go').disabled", timeout=30000)
                    page.click("#go")
                leave_page(page, volume)
            elif page.query_selector("ol.muted") and page.query_selector("#go"):       # instructions
                leave_page(page, lambda: page.click("#go"))
            elif page.query_selector(".panel.part #go"):                               # "Part 2 of 2"
                leave_page(page, lambda: page.click("#go"))
            else:                                                                      # a page this script does not know
                page.wait_for_timeout(500); idle += 1
                if idle > 40:
                    pytest.fail(f"stopped at the page '{h}': this script does not fill it in "
                                "(the repertory grid part is not supported)\n" + "pages so far: " + " > ".join(seen))
                continue
            idle = 0
            if h and (not seen or seen[-1] != h):
                seen.append(h)
        else:
            pytest.fail("the end page was not reached after 400 steps; pages so far: " + " > ".join(seen))
        print(f"\nDone: {ratings} recordings rated; end page: '{heading(page)}'\nPages: " + " > ".join(seen))
        if page.problems:
            print("Browser messages: " + "; ".join(page.problems))
    finally:
        ctx.close()
