"""The lint ratchet: only growth of a (file, rule) pair fails; the tools themselves are not run."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import lint_baseline
from tools.lint_baseline import Finding, Regression

ROOT = Path(__file__).resolve().parents[1]


class CompareTests(unittest.TestCase):
    def test_only_growth_is_a_regression_and_fixes_are_counted(self):
        baseline = {"app.py": {"BLE001": 3, "F401": 2}, "old.py": {"S110": 1}}
        current = {"app.py": {"BLE001": 3, "F401": 1}}
        self.assertEqual(lint_baseline.compare(current, baseline), ([], 2))
        self.assertEqual(lint_baseline.compare(baseline, baseline), ([], 0))

    def test_more_findings_a_new_rule_and_a_new_file_all_fail(self):
        baseline = {"app.py": {"BLE001": 3}}
        current = {"app.py": {"BLE001": 4, "F841": 1}, "vietsub/new.py": {"F401": 1}}
        regressions, fixed = lint_baseline.compare(current, baseline)
        self.assertEqual(regressions, [Regression("app.py", "BLE001", 3, 4), Regression("app.py", "F841", 0, 1),
                                       Regression("vietsub/new.py", "F401", 0, 1)])
        self.assertEqual(fixed, 0)

    def test_counts_are_sorted_and_per_rule(self):
        findings = [Finding("b.py", "F401", 9, ""), Finding("a.py", "S110", 1, ""), Finding("b.py", "E731", 2, ""),
                    Finding("b.py", "F401", 3, "")]
        counts = lint_baseline.count(findings)
        self.assertEqual(counts, {"a.py": {"S110": 1}, "b.py": {"E731": 1, "F401": 2}})
        self.assertEqual(list(counts), ["a.py", "b.py"])
        self.assertEqual(list(counts["b.py"]), ["E731", "F401"])

    def test_paths_are_repository_relative_with_forward_slashes(self):
        self.assertEqual(lint_baseline.relative_posix(str(ROOT / "vietsub" / "editor" / "tts.py")), "vietsub/editor/tts.py")
        backslash = chr(92)
        self.assertEqual(lint_baseline.relative_posix(backslash.join(["vietsub", "editor", "tts.py"])), "vietsub/editor/tts.py")
        self.assertEqual(lint_baseline.relative_posix("./app.py"), "app.py")
        self.assertEqual(lint_baseline.relative_posix(backslash.join([".", "app.py"])), "app.py")

    def test_asserts_are_ignored_in_qa_tools_only(self):
        findings = [Finding("tools/system_qa.py", "B101", 1, ""), Finding("tools/system_qa.py", "B110", 2, ""),
                    Finding("vietsub/storage.py", "B101", 3, "")]
        self.assertEqual(lint_baseline.drop_ignored("bandit", findings), findings[1:])
        self.assertEqual(lint_baseline.drop_ignored("ruff", findings), findings)

    def test_the_report_lists_every_candidate_location(self):
        findings = [Finding("app.py", "BLE001", 10, "first"), Finding("app.py", "BLE001", 20, "second"),
                    Finding("app.py", "F401", 1, "unrelated")]
        text = lint_baseline.report("ruff", findings, [Regression("app.py", "BLE001", 1, 2)], 0)
        self.assertIn("app.py:10: BLE001 first", text)
        self.assertIn("app.py:20: BLE001 second", text)
        self.assertNotIn("unrelated", text)
        self.assertIn("THẤT BẠI", text)
        self.assertIn("--update", lint_baseline.report("ruff", findings, [], 4))


class MainTests(unittest.TestCase):
    def run_main(self, findings, baseline, *arguments):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "baseline.json"
            if baseline is not None:
                path.write_text(json.dumps(baseline), encoding="utf-8")
            with (patch.object(lint_baseline, "BASELINE_PATH", path),
                  patch.dict(lint_baseline.TOOLS, {"ruff": lambda root: list(findings)}, clear=True),
                  patch("builtins.print")):
                code = lint_baseline.main(list(arguments))
            return code, json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None

    def test_exit_codes_follow_the_baseline(self):
        findings = [Finding("app.py", "BLE001", 1, "")]
        self.assertEqual(self.run_main(findings, {"ruff": {"app.py": {"BLE001": 1}}})[0], 0)
        self.assertEqual(self.run_main(findings, {"ruff": {}})[0], 1)
        self.assertEqual(self.run_main(findings, None)[0], 1)
        self.assertEqual(self.run_main([], {"ruff": {"app.py": {"BLE001": 1}}})[0], 0)

    def test_update_rewrites_only_the_selected_tool(self):
        code, written = self.run_main([Finding("app.py", "F401", 1, "")], {"ruff": {}, "bandit": {"x.py": {"B110": 1}}},
                                      "ruff", "--update")
        self.assertEqual(code, 0)
        self.assertEqual(written, {"ruff": {"app.py": {"F401": 1}}, "bandit": {"x.py": {"B110": 1}}})

    def test_a_tool_that_cannot_run_is_an_error_not_a_pass(self):
        def broken(root):
            raise lint_baseline.ToolError("missing")
        with patch.dict(lint_baseline.TOOLS, {"ruff": broken}, clear=True), patch("builtins.print"):
            self.assertEqual(lint_baseline.main([]), 2)


class CommittedBaselineTests(unittest.TestCase):
    def test_the_committed_baseline_is_normalized_and_points_at_existing_files(self):
        raw = lint_baseline.BASELINE_PATH.read_text(encoding="utf-8")
        data = json.loads(raw)
        self.assertEqual(sorted(data), ["bandit", "ruff"])
        self.assertEqual(raw, json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
        for tool, files in data.items():
            for path, rules in files.items():
                with self.subTest(tool=tool, path=path):
                    self.assertNotIn("\\", path)
                    self.assertTrue((ROOT / path).is_file(), "run: python tools/lint_baseline.py --update")
                    self.assertTrue(all(isinstance(value, int) and value > 0 for value in rules.values()))


if __name__ == "__main__":
    unittest.main()
