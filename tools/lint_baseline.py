"""Ratchet for Ruff and Bandit: findings that predate the gate are frozen, new ones fail.

The codebase is older than any lint gate, so both tools report hundreds of findings.
Instead of reformatting or annotating everything, tools/lint-baseline.json records how
many findings of each rule every file has. A run fails when a (file, rule) pair has more
findings than recorded, which includes any finding in a file or rule missing from the
baseline, and passes otherwise. Counts are used instead of line numbers so unrelated
edits that move code do not invalidate the baseline.

    python tools/lint_baseline.py            check Ruff and Bandit
    python tools/lint_baseline.py ruff       check one tool
    python tools/lint_baseline.py --update   rewrite the baseline after fixing findings
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
BASELINE_PATH = ROOT / "tools" / "lint-baseline.json"
BANDIT_TARGETS = ("app.py", "automate.py", "vietsub", "tools")
# (path prefix, rule) pairs that are never reported. The QA scripts in tools/ use
# assert as their checking mechanism; application code gets no such exemption.
IGNORED: dict[str, tuple[tuple[str, str], ...]] = {"bandit": (("tools/", "B101"),)}

Counts = dict[str, dict[str, int]]


class Finding(NamedTuple):
    path: str
    rule: str
    line: int
    message: str


class Regression(NamedTuple):
    path: str
    rule: str
    allowed: int
    found: int


class ToolError(RuntimeError):
    """A linter could not run or produced output this script does not understand."""


def relative_posix(filename: str, root: Path = ROOT) -> str:
    """Repository-relative path with forward slashes, whatever the tool or OS printed."""
    windows = PureWindowsPath(filename)
    if windows.is_absolute() or Path(filename).is_absolute():
        try:
            return Path(filename).resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            return PurePosixPath(*windows.parts).as_posix()
    return PurePosixPath(*[part for part in windows.parts if part != "."]).as_posix()


def _run(tool: str, command: Sequence[str], root: Path) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(command, cwd=root, capture_output=True, text=True, encoding="utf-8", check=False)
    except OSError as error:
        raise ToolError(f"Không chạy được {tool}: {error}") from error


def _parse_json(tool: str, completed: subprocess.CompletedProcess[str]) -> object:
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        detail = (completed.stderr or completed.stdout).strip()[:2000]
        raise ToolError(
            f"{tool} không trả JSON (mã thoát {completed.returncode}). "
            f"Cài công cụ bằng: python -m pip install -r requirements-dev.txt\n{detail}"
        ) from error


def run_ruff(root: Path = ROOT) -> list[Finding]:
    command = [sys.executable, "-m", "ruff", "check", "--output-format", "json", "--exit-zero", "--no-cache", "."]
    payload = _parse_json("Ruff", _run("Ruff", command, root))
    if not isinstance(payload, list):
        raise ToolError("Ruff trả về JSON không phải danh sách.")
    return [
        Finding(relative_posix(item["filename"], root), item.get("code") or "syntax-error",
                int((item.get("location") or {}).get("row") or 0), str(item.get("message") or ""))
        for item in payload
    ]


def run_bandit(root: Path = ROOT) -> list[Finding]:
    command = [sys.executable, "-m", "bandit", "-c", "pyproject.toml", "-r", *BANDIT_TARGETS, "-f", "json", "-q"]
    payload = _parse_json("Bandit", _run("Bandit", command, root))
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise ToolError("Bandit trả về JSON không có danh sách results.")
    if payload.get("errors"):
        raise ToolError(f"Bandit không phân tích được một số file: {payload['errors']}")
    return [
        Finding(relative_posix(item["filename"], root), item["test_id"], int(item.get("line_number") or 0),
                f"[{item.get('issue_severity', '?')}] {item.get('issue_text', '')}")
        for item in payload["results"]
    ]


TOOLS: dict[str, Callable[[Path], list[Finding]]] = {"ruff": run_ruff, "bandit": run_bandit}


def drop_ignored(tool: str, findings: Iterable[Finding]) -> list[Finding]:
    ignored = IGNORED.get(tool, ())
    return [finding for finding in findings
            if not any(finding.path.startswith(prefix) and finding.rule == rule for prefix, rule in ignored)]


def count(findings: Iterable[Finding]) -> Counts:
    counts: Counts = {}
    for finding in findings:
        rules = counts.setdefault(finding.path, {})
        rules[finding.rule] = rules.get(finding.rule, 0) + 1
    return {path: dict(sorted(rules.items())) for path, rules in sorted(counts.items())}


def compare(current: Counts, baseline: Counts) -> tuple[list[Regression], int]:
    """Return the (file, rule) pairs that grew, and how many findings were fixed."""
    regressions = [
        Regression(path, rule, baseline.get(path, {}).get(rule, 0), found)
        for path, rules in current.items()
        for rule, found in rules.items()
        if found > baseline.get(path, {}).get(rule, 0)
    ]
    fixed = sum(
        max(0, allowed - current.get(path, {}).get(rule, 0))
        for path, rules in baseline.items()
        for rule, allowed in rules.items()
    )
    return regressions, fixed


def load_baseline(path: Path) -> dict[str, Counts]:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ToolError(f"{path.name} phải là một đối tượng JSON.")
    return data


def write_baseline(data: dict[str, Counts], path: Path) -> None:
    text = json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def report(tool: str, findings: Sequence[Finding], regressions: Sequence[Regression], fixed: int) -> str:
    lines = []
    for regression in regressions:
        lines.append(f"{tool}: {regression.path} có {regression.found} phát hiện {regression.rule}, "
                     f"baseline cho phép {regression.allowed}. Các vị trí hiện có:")
        lines.extend(f"    {finding.path}:{finding.line}: {finding.rule} {finding.message}"
                     for finding in findings if finding.path == regression.path and finding.rule == regression.rule)
    if regressions:
        lines.append(f"{tool}: THẤT BẠI, {len(regressions)} cặp (file, luật) tăng so với baseline.")
    else:
        lines.append(f"{tool}: đạt, không có phát hiện mới ({len(findings)} phát hiện nằm trong baseline).")
    if fixed:
        lines.append(f"{tool}: baseline đang rộng hơn thực tế {fixed} phát hiện; chạy "
                     "`python tools/lint_baseline.py --update` để siết lại.")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tools", nargs="*", metavar="tool", help=f"công cụ cần chạy: {', '.join(TOOLS)} (mặc định: tất cả)")
    parser.add_argument("--update", action="store_true", help="ghi lại baseline theo kết quả hiện tại")
    arguments = parser.parse_args(argv)
    unknown = [tool for tool in arguments.tools if tool not in TOOLS]
    if unknown:
        parser.error(f"không có công cụ: {', '.join(unknown)}")
    baseline = load_baseline(BASELINE_PATH)
    failed = False
    try:
        for tool in arguments.tools or list(TOOLS):
            findings = drop_ignored(tool, TOOLS[tool](ROOT))
            current = count(findings)
            if arguments.update:
                baseline[tool] = current
                print(f"{tool}: đã ghi {len(findings)} phát hiện vào baseline.")
                continue
            regressions, fixed = compare(current, baseline.get(tool, {}))
            print(report(tool, findings, regressions, fixed))
            failed = failed or bool(regressions)
    except ToolError as error:
        print(error, file=sys.stderr)
        return 2
    if arguments.update:
        write_baseline(baseline, BASELINE_PATH)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
