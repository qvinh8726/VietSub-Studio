"""Run SRT files through the app's single SRT reader and report what it accepts.

    python tools/srt_reader_check.py file.srt folder/ ...

Each file is read as the app reads it (UTF-8, with or without a BOM) and parsed by
vietsub.core.srt_utils.parse_cues. The report has counts and refusal codes only, never
subtitle text or file names, so it can be shared. Exit status 1 when a file is refused.
"""
from __future__ import annotations

import argparse
import json
import sys
from itertools import pairwise
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from vietsub.core import srt_utils  # needs the repository root on sys.path


def check(path):
    """{"ok", "cues", "duration_ms", "features"} for an accepted file, {"ok": False, "code"} otherwise."""
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return {"ok": False, "code": "not_utf8"}
    try:
        cues = srt_utils.parse_cues(text)
    except srt_utils.SrtSyntaxError as error:
        return {"ok": False, "code": error.code, "position": error.position}
    features = sorted(name for name, present in (
        ("bom", raw.startswith(b"\xef\xbb\xbf")),
        ("crlf", b"\r\n" in raw),
        ("dot_milliseconds", any("." in line.split("-->")[0] for line in text.splitlines() if "-->" in line)),
        ("multi_line", any("\n" in cue["text"] for cue in cues)),
        ("markup", any("<" in cue["text"] or "{\\" in cue["text"] for cue in cues)),
        ("index_gaps", [cue["index"] for cue in cues] != list(range(1, len(cues) + 1))),
        ("overlaps", any(later["start_ms"] < earlier["end_ms"] for earlier, later in pairwise(cues))),
    ) if present)
    return {"ok": True, "cues": len(cues), "duration_ms": cues[-1]["end_ms"], "features": features}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("paths", nargs="+", type=Path)
    arguments = parser.parse_args(argv)
    files = []
    for path in arguments.paths:
        files += sorted(path.rglob("*.srt")) if path.is_dir() else [path]
    results = [check(path) for path in files]
    refused = [result for result in results if not result["ok"]]
    print(json.dumps({"files": len(results), "accepted": len(results) - len(refused), "refused": len(refused),
                      "results": results}, ensure_ascii=False, indent=1))
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
