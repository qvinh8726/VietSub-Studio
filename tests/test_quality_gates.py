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


class BuildRecipeTests(unittest.TestCase):
    def test_there_is_one_spec_without_upx_and_every_build_entry_point_uses_it(self):
        specs = sorted(path.name for path in ROOT.glob("*.spec"))
        self.assertEqual(specs, ["VietSub Studio.spec"])
        lines = (ROOT / specs[0]).read_text(encoding="utf-8").splitlines()
        spec = "\n".join(line for line in lines if not line.lstrip().startswith("#"))      # code only
        self.assertIn("USE_UPX = False", spec)
        self.assertNotIn("upx=True", spec)
        self.assertEqual(spec.count("upx=USE_UPX"), 2, "the EXE and the onedir COLLECT both follow the switch")
        for layout, script in (("onefile", "build_portable.bat"), ("onedir", "build_app.bat")):
            text = (ROOT / script).read_text(encoding="utf-8")
            self.assertIn(f"set VIETSUB_BUILD_LAYOUT={layout}", text, script)
            self.assertIn('"VietSub Studio.spec"', text, script)
        self.assertIn("VIETSUB_BUILD_LAYOUT: onefile", WORKFLOW)
        self.assertIn('"VietSub Studio.spec"', WORKFLOW)
        for document in ("README.md", "RELEASING.md", "docs/v2.0.2-cleanup-audit.md"):
            self.assertNotIn("Portable.spec", (ROOT / document).read_text(encoding="utf-8"), document)


if __name__ == "__main__":
    unittest.main()
