"""Download the files the browser needs for the repetition check of the repertory grid module (about 160 MB).

    python3 scripts/fetch_assets.py                       # into public/ of this clone (for local testing)
    python3 scripts/fetch_assets.py --out ~/marcellolussana.net/httpdocs/PAQ-modular      # into the web folder (on the server)

Files:
  static/vendor/        transformers.js and the ONNX runtime (WebAssembly), pinned version
  models/<name>/        the quantised multilingual sentence-embedding model

Everything is served from your own web space, so participants' browsers contact no third-party servers.
The files are not stored in git (.gitignore) and deploy.sh does not touch them: put them in the web folder once.
Without them the repetition check still works, with a text comparison instead of the embedding.
"""
from __future__ import annotations

import argparse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TRANSFORMERS_VERSION = "3.8.1"
CDN = f"https://cdn.jsdelivr.net/npm/@huggingface/transformers@{TRANSFORMERS_VERSION}/dist/"
VENDOR_FILES = ["transformers.min.js", "ort-wasm-simd-threaded.jsep.mjs", "ort-wasm-simd-threaded.jsep.wasm"]
MODEL = "Xenova/paraphrase-multilingual-MiniLM-L12-v2"          # = rgt.embedding_model in config.ini
MODEL_FILES = ["config.json", "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json", "onnx/model_quantized.onnx"]


def download(url: str, dest: Path, base: Path) -> None:
    if dest.exists() and dest.stat().st_size > 0:
        print(f"exists   {dest.relative_to(base)}")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    print(f"download {url}")
    with urllib.request.urlopen(url) as r, open(tmp, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    tmp.rename(dest)
    print(f"         -> {dest.relative_to(base)} ({dest.stat().st_size / 1e6:.1f} MB)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=ROOT / "public", help="web folder (default: public/ of this clone)")
    ap.add_argument("--model", default=MODEL, help=f"model name on huggingface.co (default {MODEL}); must match rgt.embedding_model")
    a = ap.parse_args()
    out = a.out.expanduser().resolve()
    for name in VENDOR_FILES:
        download(CDN + name, out / "static" / "vendor" / name, out)
    for name in MODEL_FILES:
        try:
            download(f"https://huggingface.co/{a.model}/resolve/main/{name}", out / "models" / a.model / name, out)
        except Exception as exc:                  # special_tokens_map.json is optional for some models
            if name == "special_tokens_map.json":
                print(f"skipped  {name} ({exc})")
            else:
                raise
    print(f"done: {out}")


if __name__ == "__main__":
    main()
