"""The validation and escaping helpers in private/lib/security.php, called through the PHP command line.

Cases that document a known bug are marked xfail(strict=True): they fail loudly (XPASS) once the bug is fixed,
so the marker has to be removed then.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

SECURITY = Path(__file__).resolve().parent.parent / "private" / "lib" / "security.php"
PHP = shutil.which("php")
pytestmark = pytest.mark.skipif(PHP is None, reason="php not installed")


def php(code: str):
    """Run PHP code that echoes json_encode(...) after loading security.php; return the decoded value."""
    out = subprocess.run([PHP, "-r", f"require '{SECURITY}'; {code}"], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr or out.stdout
    return json.loads(out.stdout)


def throws(call: str) -> bool:
    return php(f"try {{ {call}; echo json_encode(false); }} catch (Throwable $e) {{ echo json_encode(true); }}")


# --- integers and floats
def test_int_valid():
    assert php("echo json_encode([paq_sanitize_int('42'), paq_sanitize_int(7, 1, 10), paq_sanitize_int('007')]);") == [42, 7, 7]


@pytest.mark.parametrize("call", ["paq_sanitize_int('abc')", "paq_sanitize_int('1.5')", "paq_sanitize_int(1.5)", "paq_sanitize_int(0, 1, 10)",
                                  "paq_sanitize_int(11, 1, 10)", "paq_sanitize_int('')"])
def test_int_invalid(call):
    assert throws(call)


def test_float_valid_and_invalid():
    assert php("echo json_encode([paq_sanitize_float('1.5'), paq_sanitize_float(2, 0, 3)]);") == [1.5, 2.0]
    for call in ("paq_sanitize_float('x')", "paq_sanitize_float(NAN)", "paq_sanitize_float(INF)", "paq_sanitize_float(true)",
                 "paq_sanitize_float(5, 0, 3)", "paq_sanitize_float([1])"):
        assert throws(call), call


# --- strings
def test_string_trimmed_and_limited():
    assert php("echo json_encode(paq_sanitize_string(\"  a\\r\\nb  \"));") == "a\nb"
    assert throws("paq_sanitize_string(str_repeat('x', 11), 10)")
    assert not throws("paq_sanitize_string(str_repeat('x', 10), 10)")
    assert throws("paq_sanitize_string('abc', 10, '/^\\\\d+$/')")


def test_string_length_counts_characters_not_bytes():
    assert not throws("paq_sanitize_string(str_repeat('ä', 10), 10)")


# --- request parameters
def test_get_helpers_fall_back_to_the_default():
    code = ("$_GET = ['n' => '12', 'bad' => 'x', 'b' => 'yes', 'arr' => ['1']]; "
            "echo json_encode([paq_get_int('n', 0, 20), paq_get_int('bad', null, null, 5), paq_get_int('missing', null, null, 9), "
            "paq_get_bool('b'), paq_get_bool('missing'), paq_get_string('arr', 10, 'd')]);")
    assert php(code) == [12, 5, 9, True, False, "d"]


# --- paths
def test_validate_path_inside_and_traversal():
    base = tempfile.mkdtemp()
    Path(base, "sub").mkdir()
    Path(base, "sub", "a.wav").touch()
    assert php(f"echo json_encode(basename(paq_validate_path('sub/a.wav', '{base}')));") == "a.wav"
    assert throws(f"paq_validate_path('../etc/passwd', '{base}')")
    assert throws(f"paq_validate_path('sub/missing.wav', '{base}')")


def test_validate_path_follows_symlinks_out_of_the_base_is_rejected():
    base, outside = tempfile.mkdtemp(), tempfile.mkdtemp()
    Path(outside, "secret.txt").touch()
    Path(base, "link").symlink_to(outside)
    assert throws(f"paq_validate_path('link/secret.txt', '{base}')")


@pytest.mark.xfail(strict=True, reason="known bug: prefix comparison without a trailing separator lets a sibling folder 'base-private' pass")
def test_validate_path_sibling_with_same_prefix_is_rejected():
    root = Path(tempfile.mkdtemp())
    (root / "audio").mkdir(); (root / "audio-private").mkdir(); (root / "audio-private" / "x.wav").touch()
    (root / "audio" / "link").symlink_to(root / "audio-private")      # resolves to a sibling whose name starts with the base name
    assert throws(f"paq_validate_path('link/x.wav', '{root / 'audio'}')")


@pytest.mark.xfail(strict=True, reason="known bug: any '..' is rejected, also in harmless file names such as 'a..b.wav'")
def test_validate_path_allows_double_dots_inside_a_file_name():
    base = tempfile.mkdtemp()
    Path(base, "a..b.wav").touch()
    assert not throws(f"paq_validate_path('a..b.wav', '{base}')")


# --- escaping
def test_escape_html():
    assert php("echo json_encode(paq_escape_html('<a href=\"x\">\\'&</a>'));") == "&lt;a href=&quot;x&quot;&gt;&apos;&amp;&lt;/a&gt;"


@pytest.mark.xfail(strict=True, reason="known bug: '<', '</script>' and double quotes are not escaped, invalid UTF-8 raises a TypeError")
def test_escape_js_is_safe_inside_an_inline_script():
    out = php("echo json_encode(paq_escape_js('a</script><img src=x onerror=1>\"q\"'));")
    assert "</script>" not in out and '"' not in out.replace('\\"', "")


@pytest.mark.xfail(strict=True, reason="known bug: '</script>' is left unescaped (needs JSON_HEX_TAG)")
def test_escape_json_is_safe_inside_an_inline_script():
    assert "</" not in php("echo json_encode(paq_escape_json('</script>'));")
