"""Precompute pair-covering triad sets for 3..N clips and write private/data/triad_sets.json.

    python scripts/make_triad_sets_json.py [--max 24]

The RGT module uses these sets (numbers 1..n are assigned to the real clips at random for every participant).
For more clips than the file contains, the server builds a valid, but not minimal, covering set by itself.
"""
from __future__ import annotations
import argparse, itertools, json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from make_triad_set import lower_bound, search   # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=int, default=24)
    ap.add_argument("--tries", type=int, default=120)
    ap.add_argument("--out", type=Path, default=Path(__file__).parent.parent / "private/data/triad_sets.json")
    a = ap.parse_args()
    out = {"3": [[1, 2, 3]]}
    for v in range(4, a.max + 1):
        b = lower_bound(v)
        while True:
            r = search(v, b, a.tries, 1)
            if r:
                break
            b += 1
        assert len({p for t in r for p in itertools.combinations(t, 2)}) == v * (v - 1) // 2
        out[str(v)] = [list(t) for t in r]
        print(v, len(r), "triads (lower bound", lower_bound(v), ")", flush=True)
    a.out.write_text(json.dumps(out, separators=(",", ":")) + "\n")
    print("written", a.out)


if __name__ == "__main__":
    main()
