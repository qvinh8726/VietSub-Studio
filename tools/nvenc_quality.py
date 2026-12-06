"""Measure the NVENC quality setting against the libx264 setting the renderer ships.

For every clip the script encodes the same frames with the renderer's own encoder
arguments (libx264 veryfast crf 20, and h264_nvenc at several -cq values) and scores each
result against the source with FFmpeg's ssim, psnr and (when built in) libvmaf filters.
A -cq value passes when it is not worse than libx264 by more than the tolerances below.

    python tools/nvenc_quality.py                      synthetic clips
    python tools/nvenc_quality.py --source a.mp4 ...   real footage (read only; --seconds from --start of each)
    python tools/nvenc_quality.py --check              exit 1 if the renderer's NVENC_CQ does not pass

Needs FFmpeg with a working h264_nvenc (an NVIDIA GPU); without one it reports that and exits 2.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from vietsub.editor import renderer  # needs the repository root on sys.path

CQ_VALUES = (23, 24, 26, 28, 30)
#: How far below libx264 crf 20 an NVENC result may score and still count as equal.
TOLERANCE = {"ssim": 0.002, "psnr": 0.5, "vmaf": 1.0}
SYNTHETIC = {
    "testsrc2": "testsrc2=s=1080x1920:r=30",
    "mandelbrot": "mandelbrot=s=1080x1920:r=30",
    "bars-light-noise": "smptehdbars=s=1080x1920:r=30,noise=alls=4:allf=t",
}


def run(command):
    return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)


def has_filter(ffmpeg, name):
    return bool(re.search(rf"\s{name}\s", run([ffmpeg, "-hide_banner", "-filters"]).stdout))


def reference(ffmpeg, source, target, seconds, start=0.0):
    """A lossless yuv420p copy of the clip: what every encode is compared with.

    Synthetic clips are 1080x1920; real footage keeps its own size and frame rate, as a
    render without reframing does.
    """
    if source in SYNTHETIC:
        inputs, scale = ["-f", "lavfi", "-i", SYNTHETIC[source]], "format=yuv420p"
    else:
        inputs, scale = ["-ss", str(start), "-i", source], "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p"
    result = run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *inputs, "-t", str(seconds), "-an", "-vf", scale,
                  "-c:v", "libx264", "-qp", "0", "-preset", "ultrafast", str(target)])
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[-400:])


def score(ffmpeg, encoded, source, with_vmaf):
    # Frame N is compared with frame N: both streams get the same timestamps by frame index. Pairing
    # by the files' own timestamps is off by one frame wherever the containers round them differently.
    count = 3 if with_vmaf else 2
    by_index = "settb=AVTB,setpts=N*40000"
    graph = (f"[0:v]{by_index},split={count}" + "".join(f"[a{n}]" for n in range(count))
             + f";[1:v]{by_index},split={count}" + "".join(f"[b{n}]" for n in range(count))
             + ";[a0][b0]ssim;[a1][b1]psnr" + (";[a2][b2]libvmaf" if with_vmaf else ""))
    text = run([ffmpeg, "-hide_banner", "-i", str(encoded), "-i", str(source), "-lavfi", graph, "-f", "null", "-"]).stderr
    found = {"ssim": re.search(r"SSIM.*All:([\d.]+)", text), "psnr": re.search(r"PSNR.*average:([\d.]+|inf)", text),
             "vmaf": re.search(r"VMAF score: ([\d.]+)", text)}
    return {name: float(match.group(1)) for name, match in found.items() if match}


def measure(ffmpeg, source, seconds, work, start=0.0):
    lossless = work / "reference.mkv"
    reference(ffmpeg, source, lossless, seconds, start)
    with_vmaf = has_filter(ffmpeg, "libvmaf")
    rows = {}
    for label, arguments in (("libx264", renderer._encoder_args("libx264")),
                             *((f"nvenc-cq{cq}", ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", str(cq)]) for cq in CQ_VALUES)):
        encoded = work / f"{label}.mp4"
        result = run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(lossless), *arguments,
                      "-pix_fmt", "yuv420p", str(encoded)])
        if result.returncode:
            raise RuntimeError(f"{label}: {result.stderr.strip()[-300:]}")
        rows[label] = {**score(ffmpeg, encoded, lossless, with_vmaf),
                       "kbps": round(encoded.stat().st_size * 8 / seconds / 1000)}
    return rows


def passes(row, baseline):
    return all(row[name] >= baseline[name] - margin for name, margin in TOLERANCE.items() if name in row and name in baseline)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", action="append", default=[], help="a real video to measure (repeatable)")
    parser.add_argument("--seconds", type=float, default=8.0)
    parser.add_argument("--start", type=float, default=0.0, help="where in each --source the measured part starts")
    parser.add_argument("--check", action="store_true", help="fail when the renderer's NVENC_CQ does not pass")
    parser.add_argument("--json", type=Path, help="also write the measurements to this file")
    arguments = parser.parse_args(argv)
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not renderer.detect_encoders(ffmpeg, refresh=True).get("h264_nvenc"):
        print("h264_nvenc is not available here (no FFmpeg or no NVIDIA encoder); nothing was measured.", file=sys.stderr)
        return 2
    report = {}
    for index, source in enumerate(arguments.source or list(SYNTHETIC)):
        label = source if source in SYNTHETIC else f"footage-{index + 1}"      # real file names stay out of the report
        with tempfile.TemporaryDirectory(prefix="vietsub-nvenc-") as temporary:
            report[label] = measure(ffmpeg, source, arguments.seconds, Path(temporary), arguments.start)
    configured = f"nvenc-cq{renderer.NVENC_CQ}"
    verdict = {cq: all(passes(rows[f"nvenc-cq{cq}"], rows["libx264"]) for rows in report.values()) for cq in CQ_VALUES}
    highest = max((cq for cq, good in verdict.items() if good), default=None)
    summary = {"configured_cq": renderer.NVENC_CQ, "configured_passes": verdict.get(renderer.NVENC_CQ),
               "highest_passing_cq": highest, "passes_by_cq": verdict, "tolerance": TOLERANCE, "clips": report}
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    if arguments.json:
        arguments.json.write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    if arguments.check and not verdict.get(renderer.NVENC_CQ):
        print(f"{configured} scores below libx264 crf 20 beyond the tolerance; use -cq {highest}.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
