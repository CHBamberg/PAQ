#!/usr/bin/env python3
"""Export interface texts from public/static/texts.json (and optional SQLite text_overrides)
into per-module, per-language JSON files: private/modules/<module>/texts/<lang>.json.

Phase 1 pilot supports 'core' and 'paq' in 'de' and 'en'.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PAQ_KEYS = {
    "instr_title", "instr_text", "rate_label", "rate_prompt", "rate_listen",
    "rate_heard", "rate_incomplete", "rate_submit", "rate_next",
    "scale_1", "scale_2", "scale_3", "scale_4", "scale_5",
    "circumplex_prompt", "circumplex_hint", "circumplex_missing",
    "circumplex_pleasant", "circumplex_unpleasant", "circumplex_eventful", "circumplex_uneventful",
    "circumplex_vibrant", "circumplex_chaotic", "circumplex_monotonous", "circumplex_calm",
}

CORE_KEYS = {
    "title", "start", "next", "loading", "error",
    "mobile_title", "mobile_text",
    "welcome_title", "welcome_text", "consent_text", "consent_check",
    "inactive_title", "code_missing", "code_invalid", "code_expired", "code_used_up",
    "too_many_title", "too_many",
    "resume_title", "resume_text", "resume_yes", "resume_no",
    "demo_title", "demo_text", "demo_missing",
    "id_title", "id_text", "id_label", "id_invalid", "id_from_link",
    "required_legend",
    "about_title", "setting_text", "device_q", "device_headphones", "device_speakers",
    "device_model_q", "environment_q", "environment_quiet", "environment_some", "environment_noisy",
    "hearing_q", "hearing_no", "hearing_yes", "hearing_na", "setting_missing",
    "audio_error", "volume_title", "volume_text", "play", "pause", "replay", "volume_done", "paused_left",
    "end_title", "end_text", "credits",
    "module_off_title", "module_off_text",
    "interviewer_title", "interviewer_text", "interviewer_password", "interviewer_wrong",
    "part_title", "part_text",
}


def classify_key(key: str) -> str | None:
    """Return the owning module ID for a text key, or None for other/unclassified modules."""
    if key in PAQ_KEYS:
        return "paq"
    if key in CORE_KEYS or key.startswith("demo_"):
        return "core"
    return None


def load_db_overrides(db_path: Path) -> dict[str, dict[str, str]]:
    """Read study-wide text_overrides from a SQLite database, if present."""
    overrides: dict[str, dict[str, str]] = {}
    if not db_path.is_file():
        return overrides
    with sqlite3.connect(db_path) as conn:
        has_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='text_overrides'"
        ).fetchone()
        if not has_table:
            return overrides
        for lang, tkey, tvalue in conn.execute("SELECT lang, tkey, tvalue FROM text_overrides"):
            if isinstance(lang, str) and isinstance(tkey, str) and isinstance(tvalue, str):
                overrides.setdefault(lang, {})[tkey] = tvalue
    return overrides


def export_module_texts(
    source: Path,
    out_dir: Path,
    modules: list[str],
    langs: list[str],
    db_path: Path | None = None,
    dry_run: bool = False,
) -> dict[tuple[str, str], int]:
    """Export texts for the given modules and languages. Returns {(module, lang): key_count}."""
    raw = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Expected JSON object in {source}")

    db_overrides = load_db_overrides(db_path) if db_path else {}
    counts: dict[tuple[str, str], int] = {}

    for lang in langs:
        base_lang = raw.get(lang)
        if not isinstance(base_lang, dict):
            raise ValueError(f"Language {lang!r} missing from {source}")
        merged = dict(base_lang)
        merged.update(db_overrides.get(lang, {}))

        for mod in modules:
            mod_texts = {
                k: v for k, v in merged.items()
                if classify_key(k) == mod and isinstance(v, str) and v.strip() != ""
            }
            target = out_dir / mod / "texts" / f"{lang}.json"
            if not dry_run:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(json.dumps(mod_texts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            counts[(mod, lang)] = len(mod_texts)
    return counts


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", type=Path, default=ROOT / "public" / "static" / "texts.json")
    ap.add_argument("--out-dir", type=Path, default=ROOT / "private" / "modules")
    ap.add_argument("--modules", nargs="+", default=["core", "paq"])
    ap.add_argument("--langs", nargs="+", default=["de", "en"])
    ap.add_argument("--db", type=Path, default=None, help="Optional SQLite DB to merge text_overrides")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    counts = export_module_texts(args.source, args.out_dir, args.modules, args.langs, args.db, args.dry_run)
    for (mod, lang), n in sorted(counts.items()):
        action = "would write" if args.dry_run else "wrote"
        print(f"{action} {mod}/texts/{lang}.json ({n} keys)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
