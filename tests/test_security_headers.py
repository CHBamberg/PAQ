"""Security headers on the responses that go through PHP (api.php, admin.php, report.php)."""
from __future__ import annotations

import re
import urllib.error
import urllib.request

import pytest

from test_browser import new_page, pw  # noqa: F401  (pw is a fixture)


def headers(env, path):
    try:
        r = urllib.request.urlopen(f"{env['url']}/{path}")
        return {k.lower(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as e:           # e.g. 401 from the admin login
        return {k.lower(): v for k, v in e.headers.items()}


def ancestors(h):
    return re.search(r"frame-ancestors ([^;]+)", h["content-security-policy"]).group(1).strip()


@pytest.mark.parametrize("path", ["api.php?r=config", "admin.php", "report.php"])
def test_common_headers(env, path):
    h = headers(env, path)
    assert h["x-content-type-options"] == "nosniff"
    assert "x-xss-protection" not in h                                     # deprecated, not sent
    csp = h["content-security-policy"]
    if not path.startswith("api"):
        for part in ("default-src 'self'", "object-src 'none'", "base-uri 'self'", "form-action 'self'"):
            assert part in csp


def test_api_cannot_be_framed_and_allows_nothing(env):
    h = headers(env, "api.php?r=config")
    assert h["x-frame-options"] == "DENY" and ancestors(h) == "'none'"
    assert h["content-security-policy"].startswith("default-src 'none'")


def test_admin_cannot_be_framed(env):
    h = headers(env, "admin.php")
    assert h["x-frame-options"] == "DENY" and ancestors(h) == "'none'"
    assert h["referrer-policy"] == "no-referrer" and "no-store" in h["cache-control"]


def test_report_can_be_framed_by_the_same_origin_only(env):
    """The admin area shows the report in an iframe: both headers must allow the same origin, and say the same."""
    h = headers(env, "report.php")
    assert h["x-frame-options"] == "SAMEORIGIN" and ancestors(h) == "'self'"
    assert h["referrer-policy"] == "no-referrer"


def test_report_tab_loads_in_the_admin_area(env, pw):
    ctx, page = new_page(pw, "desktop")
    try:
        page.goto(f"{env['url']}/admin.php")
        page.fill("input[name=password]", "secret-pw")
        page.click("button")
        page.wait_for_selector("nav")
        page.goto(f"{env['url']}/admin.php?tab=report")
        page.wait_for_selector("iframe")
        frame = next(f for f in page.frames if "report.php" in f.url)
        frame.wait_for_selector("h1", timeout=15000)
        assert "analysis" in frame.inner_text("h1")
    finally:
        ctx.close()
