"""The quality gates for the new layers stay wired: type checking, coverage floor and their CI steps."""
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
WORKFLOW = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")


def pinned(requirements_file, package):
    for line in (ROOT / requirements_file).read_text(encoding="utf-8").splitlines():
        if line.startswith(package + "=="):
            return line.split("==", 1)[1].strip()
    return None


class QualityGateTests(unittest.TestCase):
    def test_every_strictly_typed_module_exists_and_the_new_core_modules_are_listed(self):
        pyright = PYPROJECT["tool"]["pyright"]
        self.assertEqual(pyright["typeCheckingMode"], "strict")
        for relative in pyright["include"]:
            self.assertTrue((ROOT / relative).is_file(), f"{relative} is listed for pyright but does not exist")
        for required in ("vietsub/core/fsio.py", "vietsub/core/jobstore.py", "vietsub/core/context.py",
                         "vietsub/desktop/secrets.py"):
            self.assertIn(required, pyright["include"])

    def test_the_coverage_floor_covers_core_and_services(self):
        coverage = PYPROJECT["tool"]["coverage"]
        self.assertTrue(coverage["run"]["branch"])
        self.assertEqual(sorted(coverage["run"]["source"]), ["vietsub/core", "vietsub/services"])
        self.assertGreaterEqual(coverage["report"]["fail_under"], 85)
        for package in coverage["run"]["source"]:
            self.assertTrue((ROOT / package / "__init__.py").is_file())

    def test_ci_runs_both_gates_with_pinned_tools(self):
        self.assertIn("python -m coverage run -m unittest discover -s tests", WORKFLOW)
        self.assertIn("run: python -m coverage report", WORKFLOW)
        self.assertIn("run: python -m pyright", WORKFLOW)
        self.assertIn("-r requirements-test.txt", WORKFLOW)
        self.assertRegex(pinned("requirements-test.txt", "coverage") or "", r"^\d+\.\d+")
        self.assertRegex(pinned("requirements-dev.txt", "pyright") or "", r"^\d+\.\d+\.\d+$")
        self.assertIn("-r requirements-test.txt", (ROOT / "requirements-dev.txt").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
