"""Fail when a function of the application is too complex to review.

Cyclomatic complexity is measured with radon. Its rank F starts at 41: the v3 refactor
split every function of that rank by phase, and this gate keeps new ones out.

    python tools/complexity_gate.py             check app.py, automate.py and vietsub/
    python tools/complexity_gate.py --top 10    also list the ten most complex functions
"""
from __future__ import annotations

import argparse
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
TARGETS = ("app.py", "automate.py", "vietsub")
#: The highest complexity a function may have (radon ranks A-E end at 40).
LIMIT = 40


class Measured(NamedTuple):
    path: str
    line: int
    name: str
    complexity: int


def python_files(root: Path, targets: Sequence[str] = TARGETS) -> Iterator[Path]:
    for target in targets:
        path = root / target
        if path.is_file():
            yield path
        else:
            yield from sorted(item for item in path.rglob("*.py") if "__pycache__" not in item.parts)


def measure(root: Path = ROOT, targets: Sequence[str] = TARGETS) -> list[Measured]:
    """Every function and method of the targets, most complex first."""
    from radon.complexity import cc_visit

    found = []
    for path in python_files(root, targets):
        for block in cc_visit(path.read_text(encoding="utf-8")):
            # A class block repeats the sum of its methods; only functions and methods are checked.
            if getattr(block, "letter", "") == "C":
                continue
            name = f"{block.classname}.{block.name}" if getattr(block, "classname", None) else block.name
            found.append(Measured(path.relative_to(root).as_posix(), block.lineno, name, block.complexity))
    return sorted(found, key=lambda item: (-item.complexity, item.path, item.line))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--top", type=int, default=0, metavar="N", help="also print the N most complex functions")
    arguments = parser.parse_args(argv)
    try:
        measured = measure()
    except ImportError:
        print("radon is not installed; run: python -m pip install -r requirements-dev.txt", file=sys.stderr)
        return 2
    for item in measured[:max(0, arguments.top)]:
        print(f"{item.complexity:>4}  {item.path}:{item.line}  {item.name}")
    too_complex = [item for item in measured if item.complexity > LIMIT]
    for item in too_complex:
        print(f"complexity {item.complexity} > {LIMIT}: {item.path}:{item.line} {item.name}", file=sys.stderr)
    if too_complex:
        print(f"complexity gate: FAILED, {len(too_complex)} function(s) above {LIMIT}. Split them by phase.",
              file=sys.stderr)
        return 1
    highest = measured[0].complexity if measured else 0
    print(f"complexity gate: passed, {len(measured)} functions, the highest complexity is {highest} (limit {LIMIT}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
