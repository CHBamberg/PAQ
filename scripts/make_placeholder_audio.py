"""Create PLACEHOLDER clips for testing (synthetic noise/tones, not real recordings).

    python scripts/make_placeholder_audio.py [--seconds 30]

Writes the files named in private/data/clips.csv and the volume clip to public/audio/.
Files ending in .flac are encoded with ffmpeg (needs to be installed); .wav files are written directly.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import wave

import numpy as np

import paqconf

SR = 44100


def make(seed: int, seconds: float) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    t = np.arange(n) / SR
    noise = rng.standard_normal(n)
    # crude colour: one-pole low-pass with a seed-dependent cut-off
    a = 0.2 + 0.75 * ((seed * 37) % 10) / 10
    y = np.empty(n)
    acc = 0.0
    for i in range(n):
        acc = a * acc + (1 - a) * noise[i]
        y[i] = acc
    y /= np.abs(y).max() + 1e-9
    tone = 0.3 * np.sin(2 * np.pi * (220 + 55 * seed) * t) * (0.5 + 0.5 * np.sin(2 * np.pi * (0.1 + 0.05 * seed) * t))
    x = 0.6 * y + tone
    fade = int(0.05 * SR)
    x[:fade] *= np.linspace(0, 1, fade)
    x[-fade:] *= np.linspace(1, 0, fade)
    return 0.3 * x / np.abs(x).max()


def write_wav(path, x):
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=30.0)
    args = ap.parse_args()
    out = paqconf.PUBLIC / "audio"
    out.mkdir(parents=True, exist_ok=True)
    names = [c["filename"] for c in paqconf.clips()] + [paqconf.volume_clip()]
    for i, name in enumerate(names, start=1):
        x = make(i, args.seconds)
        target = out / name
        if name.lower().endswith(".flac"):
            if not shutil.which("ffmpeg"):
                raise SystemExit("ffmpeg is needed for .flac files")
            tmp = out / f".tmp_{i}.wav"
            write_wav(tmp, x)
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(tmp), "-map_metadata", "-1",
                            "-fflags", "+bitexact", str(target)], check=True)
            tmp.unlink()
        else:
            write_wav(target, x)
        print("written", target)


if __name__ == "__main__":
    main()
