#!/usr/bin/env python3
"""Measure encoder settings with VMAF instead of guessing.

Usage:
    python scripts/vmaf_tune.py clip_a.mp4 clip_b.mp4
    python scripts/vmaf_tune.py clip.mp4 --crfs 16,20,24 --heights 720,1080
    python scripts/vmaf_tune.py clip.mp4 --codec libx265 --preset slow

Each input is re-wrapped losslessly, scaled with the application's exact
scaler flags, encoded with the app's encoder settings, then scored with
libvmaf against that scaled reference. Output is a table of VMAF, bitrate and
encode time per configuration, which is how docs/TUNING.md was produced.

Requires an FFmpeg with libvmaf, libx264 and libx265 (the bundled build has
all three) and bin/vmaf_v0.6.1.json.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import config  # noqa: E402
import utils  # noqa: E402

SCALE = config.SCALE_FLAGS
SAMPLE_SECONDS = 6.0


def run(cmd: list[str], cwd: str) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)  # noqa: S603
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr[-2000:])


def make_reference(source: str, workdir: str, height: int) -> str:
    """Lossless delivery-size reference built with the app's scaler."""
    path = f"ref_{Path(source).stem}_{height}.mkv"
    target = os.path.join(workdir, path)
    if os.path.exists(target):
        return path
    run([utils.get_ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error",
         "-i", os.path.abspath(source),
         "-t", str(SAMPLE_SECONDS), "-an",
         "-vf", f"scale=-2:{height}:flags={SCALE},format=yuv420p",
         "-c:v", "ffv1", "-level", "3", path], cwd=workdir)
    return path


def encode(reference: str, output: str, codec: str, preset: str, crf: int, workdir: str) -> float:
    if codec == "libx265":
        args = ["-c:v", "libx265", "-preset", preset, "-crf", str(crf),
                "-pix_fmt", "yuv420p10le", "-x265-params", "log-level=error"]
    else:
        args = ["-c:v", "libx264", "-preset", preset, "-crf", str(crf),
                "-pix_fmt", "yuv420p"]
    started = time.monotonic()
    run([utils.get_ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error",
         "-i", reference, *args, "-an", output], cwd=workdir)
    return time.monotonic() - started


def score(reference: str, dist: str, workdir: str, normalise: bool) -> float:
    model = utils.find_resource_path(config.VMAF_MODEL_FILENAME) or config.VMAF_MODEL_FILENAME
    # A Windows model path contains a colon, which filter option parsing eats,
    # so the model is copied into the working directory and named relatively.
    model_copy = Path(workdir) / Path(model).name
    if not model_copy.exists():
        model_copy.write_bytes(Path(model).read_bytes())
    log = "vmaf.json"
    graph_prefix = "scale=1920:1080:flags=bicubic," if normalise else ""
    graph = (
        f"[0:v]{graph_prefix}format=yuv420p,setpts=PTS-STARTPTS[d];"
        f"[1:v]{graph_prefix}format=yuv420p,setpts=PTS-STARTPTS[r];"
        f"[d][r]libvmaf=model=path={model_copy.name}:log_fmt=json:log_path={log}"
    )
    run([utils.get_ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error",
         "-i", dist, "-i", reference, "-lavfi", graph, "-f", "null", "-"], cwd=workdir)
    with open(os.path.join(workdir, log), encoding="utf-8") as handle:
        return json.load(handle)["pooled_metrics"]["vmaf"]["mean"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("references", nargs="+", help="source clips to measure")
    parser.add_argument("--crfs", default="16,18,20,22,24",
                        help="comma-separated CRF values (default: 16,18,20,22,24)")
    parser.add_argument("--heights", default="1080", help="delivery heights to test")
    parser.add_argument("--codec", default="libx264", choices=["libx264", "libx265"])
    parser.add_argument("--preset", default="slow", help="encoder preset")
    args = parser.parse_args()

    if not utils.get_ffmpeg_path():
        print("FFmpeg not found; see docs/TUNING.md.")
        return 1

    crfs = [int(value) for value in args.crfs.split(",") if value.strip()]
    heights = [int(value) for value in args.heights.split(",") if value.strip()]
    print(f"# {args.codec} preset={args.preset}  (VMAF vs the scaled reference)\n")
    print("| source | height | CRF | VMAF | kbps | seconds |")
    print("|---|---|---|---|---|---|")

    with tempfile.TemporaryDirectory(prefix="pr_tune_") as workdir:
        for source in args.references:
            for height in heights:
                reference = make_reference(source, workdir, height)
                for crf in crfs:
                    dist = f"dist_{crf}.mkv"
                    seconds = encode(reference, dist, args.codec, args.preset, crf, workdir)
                    vmaf = score(reference, dist, workdir, normalise=height >= 2000)
                    size = os.path.getsize(os.path.join(workdir, dist))
                    kbps = size * 8 / SAMPLE_SECONDS / 1000
                    print(f"| {Path(source).stem} | {height} | {crf} | {vmaf:.2f} | "
                          f"{kbps:.0f} | {seconds:.1f} |")
                    os.remove(os.path.join(workdir, dist))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
