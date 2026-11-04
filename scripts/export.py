"""Turn a dump made by `php private/backup.php` into analysis CSV files.

    python scripts/export.py path/to/dump-YYYYMMDD-HHMMSS [--out export/] [--include-test] [--include-unfinished]

Writes ratings_long.csv (one row per rating, with ISOPleasant/ISOEventful) and participants.csv.
Rating coding: 1 = strongly disagree ... 5 = strongly agree. ISO coordinates use the language-specific
angles from private/config.ini ([iso_angles]; default ISO/TS 12913-3). Repeated presentations stay in the
file (column is_repeat); drop them for the main analysis. Uses only the Python standard library.
For analysis with Soundscapy, see README.md.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path

import paqconf


def read(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return [{k: (None if v == r"\N" else v) for k, v in row.items()} for row in csv.DictReader(f)]


def iso(values: dict[str, float], angles: list[float]) -> tuple[float, float]:
    rho = 4.0
    sp = se = lp = le = 0.0
    for k, a in zip(paqconf.KEYS, angles):
        t = math.radians(a)
        sp += math.cos(t) * values[k]
        se += math.sin(t) * values[k]
        lp += abs(math.cos(t))
        le += abs(math.sin(t))
    return round(sp / (rho / 2 * lp), 4), round(se / (rho / 2 * le), 4)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("dump", type=Path)
    ap.add_argument("--out", type=Path, default=Path("export"))
    ap.add_argument("--include-test", action="store_true", help="keep the group 'test'")
    ap.add_argument("--include-unfinished", action="store_true")
    ap.add_argument("--codes", type=Path, default=paqconf.PRIVATE / "access_codes.csv",
                    help="access_codes.csv (maps codes to group names)")
    args = ap.parse_args()

    groups: dict[str, str] = {}
    if args.codes.exists():
        for r in read(args.codes):
            groups["".join(ch for ch in r["code"].upper() if ch.isalnum())] = (r.get("note") or "").strip() or "(no name)"

    parts = {p["participant_id"]: p for p in read(args.dump / "participants.csv")}
    for p in parts.values():
        code = p.get("access_code") or ""
        p["group"] = "(no code)" if not code else groups.get(code, "(unknown code)")
    clips = {c["clip_id"]: c["filename"] for c in read(args.dump / "clips.csv")}
    pres = {p["presentation_id"]: p for p in read(args.dump / "presentations.csv")}

    def keep(p: dict) -> bool:
        if p["group"] == "test" and not args.include_test:
            return False
        if p["stop_reason"] != "completed" and not args.include_unfinished:
            return False
        return p["excluded"] != "1"

    args.out.mkdir(parents=True, exist_ok=True)
    n = 0
    with open(args.out / "ratings_long.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["participant_id", "group", "language", "order_index", "clip_id", "filename", "is_repeat", *paqconf.KEYS,
                    "iso_pleasant", "iso_eventful", "rt_ms"])
        for r in read(args.dump / "ratings.csv"):
            pr = pres[r["presentation_id"]]
            p = parts[pr["participant_id"]]
            if not keep(p):
                continue
            lang = r.get("language") or p["language"]
            vals = {k: float(r[k]) for k in paqconf.KEYS}
            ip, ie = iso(vals, paqconf.angles(lang))
            w.writerow([p["participant_id"], p["group"], lang, pr["order_index"], pr["clip_id"], clips.get(pr["clip_id"], ""),
                        pr["is_repeat"], *[r[k] for k in paqconf.KEYS], ip, ie, r["rt_ms"] or ""])
            n += 1
    drop = {"config_snapshot", "user_agent", "headphone_sequence", "headphone_answers"}
    rows = [p for p in parts.values() if keep(p)]
    with open(args.out / "participants.csv", "w", newline="", encoding="utf-8") as f:
        cols = [c for c in (rows[0].keys() if rows else []) if c not in drop]
        w = csv.writer(f)
        w.writerow(cols)
        for p in rows:
            w.writerow([p[c] for c in cols])
    print(f"{n} ratings of {len(rows)} participants written to {args.out}")


if __name__ == "__main__":
    main()
