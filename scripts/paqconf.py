"""Paths and a small reader for private/config.ini (only what the scripts need)."""
from __future__ import annotations

import configparser
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRIVATE = ROOT / "private"
PUBLIC = ROOT / "public"
KEYS = ["pleasant", "vibrant", "eventful", "chaotic", "annoying", "monotonous", "uneventful", "calm"]
DEFAULT_ANGLES = [0, 45, 90, 135, 180, 225, 270, 315]


def _strip(v: str) -> str:
    return v.split(";")[0].strip().strip('"')


def load_ini(path: Path | None = None) -> configparser.ConfigParser:
    cp = configparser.ConfigParser(inline_comment_prefixes=(";",), interpolation=None)
    cp.optionxform = str
    cp.read(path or PRIVATE / "config.ini", encoding="utf-8")
    local = PRIVATE / "config.local.ini"
    if path is None and local.exists():
        cp.read(local, encoding="utf-8")
    return cp


def clips() -> list[dict]:
    cp = load_ini()
    f = PRIVATE / _strip(cp["stimuli"]["clips_file"])
    with open(f, newline="", encoding="utf-8") as h:
        return list(csv.DictReader(h))


def volume_clip() -> str:
    return _strip(load_ini()["stimuli"]["volume_clip"])


def angles(lang: str) -> list[float]:
    cp = load_ini()
    if cp.has_section("iso_angles") and cp.has_option("iso_angles", lang):
        return [float(x) for x in _strip(cp["iso_angles"][lang]).split("|")]
    return [float(a) for a in DEFAULT_ANGLES]
