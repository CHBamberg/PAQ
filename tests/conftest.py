"""Shared fixture: a copy of the site on the PHP built-in server with a temporary SQLite database."""
from __future__ import annotations

import shutil
import socket
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "secret-pw"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    if shutil.which("php") is None:
        pytest.skip("the php command is not installed (needs PHP 8.1 or newer with pdo_sqlite and mbstring; macOS: brew install php)")
    base = tmp_path_factory.mktemp("paq")
    shutil.copytree(ROOT / "public", base / "public", ignore=shutil.ignore_patterns("audio", "private_path.php"))
    shutil.copytree(ROOT / "private", base / "private",
                    ignore=shutil.ignore_patterns("db", "dumps", "db_credentials.ini",
                                                  "admin_token.hash", "access_codes.csv", "ip_salt.key", "config.local.ini"))
    priv = base / "private"
    (priv / "config.local.ini").write_text(
        '[server]\ndb_driver = "sqlite"\ndb_path = "db/test.sqlite"\n'
        '[stimuli]\nclip_duration_s = 2\n'
        '[access]\nrequire_code = true\nmin_play_fraction = 0.5\nmax_sessions_per_ip_hour = 100\n'
        'site_url = "http://example.test/paq/"\n'
        '[attention]\nenabled = true\nn_repeats = 1\nmin_gap = 3\n'
        '[interface]\ndemographics = true\nlistening_situation = true\nshow_credits = true\n'
        '[group.limited]\naccess.max_sessions_per_ip_hour = 2\n'
        '[group.test]\naccess.min_play_fraction = 0\n')
    (priv / "data" / "clips.csv").write_text(
        "clip_id,filename,label\n" + "".join(f"{i},clip_{i:02d}.flac,\n" for i in range(1, 11)))
    (base / "public" / "audio").mkdir(exist_ok=True)
    for i in range(1, 11):                                   # the survey only offers clips whose audio file exists
        (base / "public" / "audio" / f"clip_{i:02d}.flac").write_bytes(b"fLaC")
    (priv / "access_codes.csv").write_text(
        "code,max_uses,valid_until,note\n"
        f"TESTCODE,3,,pilot\nLIMTCODE,0,,limited\nTSTGCODE,0,,test\nOLDCODE1,0,2000-01-01,old\nOPENCODE,0,,open\n")
    pw_hash = subprocess.run(["php", "-r", f"echo password_hash('{PASSWORD}', PASSWORD_DEFAULT);"],
                             capture_output=True, text=True, check=True).stdout
    (priv / "admin_token.hash").write_text(pw_hash)
    out = subprocess.run(["php", str(priv / "setup.php"), "--public-dir", str(base / "public")], capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr
    port = free_port()
    proc = subprocess.Popen(["php", "-S", f"127.0.0.1:{port}", "-t", str(base / "public")],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    yield {"base": base, "url": f"http://127.0.0.1:{port}", "db": priv / "db" / "test.sqlite", "priv": priv}
    proc.terminate()
    proc.wait(timeout=5)


def pytest_addoption(parser):
    """Options of tests/test_live_survey.py, which fills in a survey on a real site instead of the test copy."""
    g = parser.getgroup("live survey")
    g.addoption("--live-url", default=None,
                help='full survey link including its query, e.g. "https://example.org/PAQ-modular/?c=GROUPCODE&pid=01" (quote it in the shell)')
    g.addoption("--live-headed", action="store_true", default=False, help="show the browser window while the survey is filled in")
    g.addoption("--live-timeout", type=int, default=300, help="seconds to wait for one recording to be heard (default 300)")
    g.addoption("--live-scenario", action="append", choices=["all", "blank-notes", "filled-notes", "progress"],
                default=[], help="live scenario to run; repeat to select several, or use all (default: blank-notes)")


def pytest_generate_tests(metafunc):
    if "live_scenario" in metafunc.fixturenames:
        selected = metafunc.config.getoption("--live-scenario")
        scenarios = ["blank-notes", "filled-notes", "progress"]
        chosen = scenarios if "all" in selected else list(dict.fromkeys(selected or ["blank-notes"]))
        metafunc.parametrize("live_scenario", chosen)
