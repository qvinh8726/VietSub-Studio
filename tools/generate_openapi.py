"""Write docs/openapi.json from the routes registered in app.py.

    python tools/generate_openapi.py           rewrite the file
    python tools/generate_openapi.py --check   exit 1 if the file is out of date (the app version is ignored)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "docs" / "openapi.json"


def current_document() -> dict:
    # Importing the app must not touch the developer's real settings folder.
    os.environ.setdefault("VIETSUB_STUDIO_CONFIG_DIR", tempfile.mkdtemp(prefix="vietsub-openapi-"))
    sys.path.insert(0, str(ROOT))
    import app
    from vietsub.api.openapi import build_document

    return build_document(app.app, app.APP_VERSION)


def without_version(document: dict) -> dict:
    return {**document, "info": {key: value for key, value in document["info"].items() if key != "version"}}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="only compare; do not write")
    arguments = parser.parse_args()
    document = current_document()
    if arguments.check:
        saved = json.loads(TARGET.read_text(encoding="utf-8")) if TARGET.is_file() else {"info": {}}
        if without_version(saved) != without_version(document):
            print("docs/openapi.json is out of date; run: python tools/generate_openapi.py")
            return 1
        return 0
    TARGET.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {TARGET.relative_to(ROOT).as_posix()}: {len(document['paths'])} paths")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
