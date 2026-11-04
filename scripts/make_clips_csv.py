"""Write private/data/clips.csv from the audio files in public/audio/ and keep config.ini consistent.

    python scripts/make_clips_csv.py [--dry-run]

- Every .flac / .wav file directly in public/audio/ becomes one clip, in natural file-name order
  (clip_id 1, 2, 3 ...). Subfolders are ignored.
- The volume-setting page plays the first seconds of a random one of these clips, so no extra file is needed.
- [stimuli] n_clips in config.ini is set to the number of clips.
- Labels already in clips.csv are kept for files that stay (the label is never shown to participants).
- Checks: FLAC files must start with "fLaC" (no tag in front); [attention] min_gap must fit the number of clips.

Then: commit, push, `git pull` on the server, and (if sessions already exist there)
`php private/setup.php --reset-data` before `php private/setup.php`: the clip set cannot change after sessions exist.
"""
from __future__ import annotations

import argparse
import csv
import re
import sys

import paqconf

AUDIO = paqconf.PUBLIC / "audio"
CSV_PATH = paqconf.PRIVATE / "data" / "clips.csv"
INI_PATH = paqconf.PRIVATE / "config.ini"
EXTS = {".flac", ".wav"}


def natural(s: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def set_ini_value(text: str, section: str, key: str, value: str) -> str:
    """Replace `key = value` in [section], keeping the rest of the line (the comment) as it is."""
    out, cur, done = [], None, False
    for line in text.splitlines(keepends=True):
        m = re.match(r"\s*\[([^\]]+)\]", line)
        if m:
            cur = m.group(1)
        if not done and cur == section:
            m = re.match(rf"(\s*{re.escape(key)}\s*=\s*)([^;\r\n]*?)([ \t]*)((?:;.*)?)(\r?\n?)$", line)
            if m:
                line = f"{m.group(1)}{value}{m.group(3) or ' '}{m.group(4)}{m.group(5)}" if m.group(4) else f"{m.group(1)}{value}{m.group(5)}"
                done = True
        out.append(line)
    if not done:
        raise SystemExit(f"config.ini: [{section}] {key} not found")
    return "".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="show what would be written, change nothing")
    args = ap.parse_args()

    files = sorted((p.name for p in AUDIO.iterdir() if p.is_file() and p.suffix.lower() in EXTS), key=natural) if AUDIO.is_dir() else []
    if not files:
        raise SystemExit(f"no .flac/.wav files in {AUDIO}")

    for name in files:
        p = AUDIO / name
        if p.suffix.lower() == ".flac" and p.read_bytes()[:4] != b"fLaC":
            print(f"WARNING: {name} does not start with 'fLaC' (tag in front?). "
                  "bash scripts/upload_server_files.sh removes it on upload.", file=sys.stderr)

    labels = {}
    if CSV_PATH.exists():
        with open(CSV_PATH, newline="", encoding="utf-8") as f:
            labels = {r["filename"]: r.get("label", "") for r in csv.DictReader(f)}
    rows = [{"clip_id": i, "filename": n, "label": labels.get(n, "")} for i, n in enumerate(files, start=1)]

    load = paqconf.load_ini(INI_PATH)
    gap = int(paqconf._strip(load["attention"].get("min_gap", "3"))) if load.has_section("attention") else 3
    attention = load.has_section("attention") and paqconf._strip(load["attention"].get("enabled", "false")).lower() == "true"
    if attention and len(rows) < gap + 1:
        print(f"WARNING: [attention] min_gap = {gap} needs at least {gap + 1} clips; with {len(rows)} clips no "
              "repeated recording can be placed. Lower min_gap or set enabled = false.", file=sys.stderr)

    print(f"{len(rows)} clips")
    for r in rows:
        print(f"  {r['clip_id']:>3}  {r['filename']}")
    if args.dry_run:
        print("(dry run: nothing written)")
        return

    with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["clip_id", "filename", "label"], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    text = INI_PATH.read_text(encoding="utf-8")
    text = set_ini_value(text, "stimuli", "n_clips", str(len(rows)))
    INI_PATH.write_text(text, encoding="utf-8")
    print(f"written: {CSV_PATH}\nupdated: [stimuli] n_clips in {INI_PATH}")


if __name__ == "__main__":
    main()
