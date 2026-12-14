"""Unit tests for Phase 4 packaging & distribution: Windows Installer, Winget, and font subsetting."""
from __future__ import annotations

import hashlib
import importlib.util
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from . import _isolation  # python -m unittest tests.test_packaging_phase4
except ImportError:
    import _isolation  # noqa: F401  python -m unittest discover -s tests

from tools import build_installer, generate_winget_manifest, subset_fonts

REPO_ROOT = Path(__file__).resolve().parent.parent
HAS_FONTTOOLS = importlib.util.find_spec("fontTools") is not None
HAS_PYYAML = importlib.util.find_spec("yaml") is not None


class WindowsInstallerRecipeTests(unittest.TestCase):
    def test_inno_setup_script_has_required_upgrade_and_scope_directives(self):
        iss_path = build_installer.validate_iss_script()
        text = iss_path.read_text(encoding="utf-8")
        self.assertIn("PrivilegesRequiredOverridesAllowed=dialog commandline", text)
        self.assertIn("VersionInfoVersion={#MyAppNumericVersion}", text)
        self.assertIn("CloseApplications=force", text)
        self.assertIn("RestartApplications=yes", text)
        self.assertIn(".vietsub-installer", text)
        self.assertTrue((REPO_ROOT / "packaging" / "installer" / "installer.marker").is_file())
        self.assertIn("[InstallDelete]", text)
        self.assertIn(r'Type: filesandordirs; Name: "{app}\_internal"', text)
        self.assertNotIn(r'Name: "{autoprograms}\Uninstall {#MyAppName}"', text)
        self.assertIn("HUONG_DAN_SU_DUNG.txt", text)
        self.assertIn("LICENSE", text)
        self.assertIn("VietSub Studio.exe", text)

    def test_build_scripts_and_workflows_wire_installer_and_font_subsetting(self):
        installer_bat = (REPO_ROOT / "build_installer.bat").read_text(encoding="utf-8")
        self.assertIn("set VIETSUB_BUILD_LAYOUT=onedir", installer_bat)
        self.assertIn("subset_fonts.py", installer_bat)
        self.assertIn("set VIETSUB_SUBSET_FONTS_DIR=build_fonts_subset", installer_bat)
        self.assertIn('"VietSub Studio.spec"', installer_bat)
        self.assertIn("build_installer.py", installer_bat)

        for script in ("build_portable.bat", "build_app.bat"):
            text = (REPO_ROOT / script).read_text(encoding="utf-8")
            self.assertIn("subset_fonts.py", text, script)
            self.assertIn("VIETSUB_SUBSET_FONTS_DIR", text, script)

        spec_text = (REPO_ROOT / "VietSub Studio.spec").read_text(encoding="utf-8")
        self.assertIn("VIETSUB_SUBSET_FONTS_DIR", spec_text)
        self.assertIn("'fontTools'", spec_text)

        tests_yml = (REPO_ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
        self.assertIn("package-installer:", tests_yml)
        self.assertIn("tools/subset_fonts.py", tests_yml)
        self.assertIn("tools/build_installer.py", tests_yml)

        release_yml = (REPO_ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        self.assertIn("build-portable:", release_yml)
        self.assertIn("build-installer:", release_yml)
        self.assertIn("tools/subset_fonts.py", release_yml)
        self.assertIn("tools/build_installer.py", release_yml)
        self.assertIn("tools/make_release.py", release_yml)
        self.assertGreaterEqual(release_yml.count("--self-check-crypto"), 2)
        self.assertIn("INPUT_VERSION: ${{ inputs.version }}", release_yml)
        self.assertIn("GITHUB_REF_NAME_VALUE: ${{ github.ref_name }}", release_yml)
        self.assertNotIn('"${{ inputs.version }}"', release_yml)
        self.assertNotIn('"${{ github.ref_name }}"', release_yml)
        self.assertIn("does not match app.APP_VERSION", release_yml)
        self.assertIn("is_stable == 'true'", release_yml)

    def test_installer_asset_names_accept_stable_and_prerelease_versions(self):
        self.assertEqual(
            build_installer.installer_asset_names("2.1.0"),
            ("VietSub-Studio-Setup-v2.1.0.exe", "VietSub-Studio-Setup-v2.1.0.exe.sha256.txt"),
        )
        self.assertEqual(
            build_installer.installer_asset_names("v3.0.0-beta.1"),
            ("VietSub-Studio-Setup-v3.0.0-beta.1.exe", "VietSub-Studio-Setup-v3.0.0-beta.1.exe.sha256.txt"),
        )
        with self.assertRaises(ValueError):
            build_installer.installer_asset_names("not-a-version")

    def test_validate_onedir_source_requires_mz_exe_and_internal_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(FileNotFoundError):
                build_installer.validate_onedir_source(root / "missing")

            onedir = root / "VietSub Studio"
            onedir.mkdir()
            with self.assertRaises(FileNotFoundError):
                build_installer.validate_onedir_source(onedir)

            exe = onedir / build_installer.EXE_NAME
            exe.write_bytes(b"NOPE")
            with self.assertRaises(ValueError):
                build_installer.validate_onedir_source(onedir)

            exe.write_bytes(b"MZvalid")
            with self.assertRaises(ValueError):
                build_installer.validate_onedir_source(onedir)

            (onedir / "_internal").mkdir()
            self.assertEqual(build_installer.validate_onedir_source(onedir), onedir.resolve())

    def test_build_installer_invokes_iscc_writes_checksum_and_emits_winget(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            onedir = root / "dist_installer" / "VietSub Studio"
            (onedir / "_internal").mkdir(parents=True)
            (onedir / build_installer.EXE_NAME).write_bytes(b"MZapp-binary")
            fake_iscc = root / "ISCC.exe"
            fake_iscc.write_bytes(b"MZiscc")
            output_dir = root / "release_installer"
            winget_dir = root / "release_winget"
            setup_bytes = b"MZinno-setup-payload" * 32
            captured_cmd: list[str] = []

            def fake_run(cmd, **kwargs):
                captured_cmd.extend(cmd)
                output_dir.mkdir(parents=True, exist_ok=True)
                (output_dir / "VietSub-Studio-Setup-v2.1.0.exe").write_bytes(setup_bytes)
                return subprocess.CompletedProcess(cmd, 0)

            with patch.object(build_installer.subprocess, "run", side_effect=fake_run):
                exe_path, chk_path = build_installer.build_installer(
                    onedir,
                    output_dir,
                    version="2.1.0",
                    iscc_path=fake_iscc,
                    clean=True,
                    winget_output=winget_dir,
                    release_date="2026-12-08",
                )

            self.assertEqual(captured_cmd[0], str(fake_iscc))
            self.assertIn("/DMyAppVersion=2.1.0", captured_cmd)
            self.assertIn("/DMyAppNumericVersion=2.1.0.0", captured_cmd)
            self.assertTrue(exe_path.is_file())
            self.assertTrue(chk_path.is_file())
            expected_sha = hashlib.sha256(setup_bytes).hexdigest()
            self.assertEqual(
                chk_path.read_text(encoding="ascii"),
                f"{expected_sha}  VietSub-Studio-Setup-v2.1.0.exe\n",
            )
            manifest_dir = winget_dir / "manifests" / "q" / "qvinh8726" / "VietSubStudio" / "2.1.0"
            self.assertTrue((manifest_dir / "qvinh8726.VietSubStudio.installer.yaml").is_file())
            self.assertIn(expected_sha.upper(), (manifest_dir / "qvinh8726.VietSubStudio.installer.yaml").read_text(encoding="utf-8"))

            # Non-empty output directory is refused unless --clean is passed.
            with self.assertRaises(FileExistsError):
                build_installer.build_installer(onedir, output_dir, version="2.1.0", iscc_path=fake_iscc, clean=False)

    def test_build_installer_dry_run_validates_without_running_iscc(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            onedir = root / "VietSub Studio"
            (onedir / "_internal").mkdir(parents=True)
            (onedir / build_installer.EXE_NAME).write_bytes(b"MZapp")
            with patch.object(build_installer.subprocess, "run") as run_mock:
                exe_path, chk_path = build_installer.build_installer(
                    onedir, root / "out", version="2.1.0", dry_run=True
                )
            run_mock.assert_not_called()
            self.assertEqual(exe_path.name, "VietSub-Studio-Setup-v2.1.0.exe")
            self.assertEqual(chk_path.name, "VietSub-Studio-Setup-v2.1.0.exe.sha256.txt")

    def test_build_installer_numeric_version_iscc_hint_and_clean_guards(self):
        self.assertEqual(build_installer.numeric_installer_version("2.1.0"), "2.1.0.0")
        self.assertEqual(build_installer.numeric_installer_version("v3.0.0-beta.1"), "3.0.0.0")
        cmd = build_installer.build_iscc_command(
            Path("ISCC.exe"),
            build_installer.DEFAULT_ISS_PATH,
            version="v3.0.0-RC.1",
            source_dir=Path("src"),
            output_dir=Path("out"),
        )
        self.assertIn("/DMyAppVersion=3.0.0-RC.1", cmd)
        self.assertIn("/DMyAppNumericVersion=3.0.0.0", cmd)

        with (
            patch.object(build_installer, "iscc_candidate_paths", return_value=[]),
            self.assertRaisesRegex(FileNotFoundError, r"Inno Setup 6\.3\+"),
        ):
            build_installer.find_iscc()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            onedir = root / "dist_installer" / "VietSub Studio"
            (onedir / "_internal").mkdir(parents=True)
            (onedir / build_installer.EXE_NAME).write_bytes(b"MZapp")

            for unsafe_out in (REPO_ROOT, REPO_ROOT.parent, onedir, onedir.parent, onedir / "nested"):
                with self.subTest(unsafe_out=unsafe_out), self.assertRaises(ValueError):
                    build_installer.prepare_output_directory(unsafe_out, clean=True, source_dir=onedir)
            with self.assertRaises(ValueError):
                build_installer.build_installer(onedir, REPO_ROOT, version="3.0.0", clean=True, dry_run=True)
            with self.assertRaises(ValueError):
                build_installer.build_installer(onedir, onedir, version="3.0.0", clean=True, dry_run=True)


class WingetManifestTests(unittest.TestCase):
    def test_generate_manifests_from_installer_checksum_and_sha256(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            installer_bytes = b"MZsetup-installer-bytes"
            expected_sha = hashlib.sha256(installer_bytes).hexdigest().upper()
            installer_file = root / "VietSub-Studio-Setup-v2.1.0.exe"
            installer_file.write_bytes(installer_bytes)
            checksum_file = root / "VietSub-Studio-Setup-v2.1.0.exe.sha256.txt"
            checksum_file.write_text(f"{expected_sha.lower()}  {installer_file.name}\n", encoding="ascii")

            for mode, kwargs in (
                ("installer", {"installer_path": installer_file}),
                ("checksum", {"checksum_file": checksum_file}),
                ("sha256", {"sha256": expected_sha.lower()}),
            ):
                with self.subTest(mode=mode):
                    out_dir = root / f"out-{mode}"
                    manifest_dir = generate_winget_manifest.generate_manifests(
                        version="2.1.0",
                        output_dir=out_dir,
                        release_date="2026-12-08",
                        clean=True,
                        **kwargs,
                    )
                    self.assertEqual(
                        manifest_dir,
                        out_dir / "manifests" / "q" / "qvinh8726" / "VietSubStudio" / "2.1.0",
                    )
                    files = sorted(path.name for path in manifest_dir.iterdir())
                    self.assertEqual(files, sorted(generate_winget_manifest.TEMPLATE_FILES))

                    installer_yaml = (manifest_dir / "qvinh8726.VietSubStudio.installer.yaml").read_text(encoding="utf-8")
                    self.assertNotIn("{{", installer_yaml)
                    self.assertIn(f"InstallerSha256: {expected_sha}", installer_yaml)
                    self.assertIn(
                        "https://github.com/qvinh8726/VietSub-Studio/releases/download/v2.1.0/VietSub-Studio-Setup-v2.1.0.exe",
                        installer_yaml,
                    )
                    self.assertIn("Scope: user", installer_yaml)
                    self.assertIn("Scope: machine", installer_yaml)
                    self.assertIn("ProductCode: '{8F6C6A4E-2B5E-4F1D-9E71-3C4A9B0F21E7}_is1'", installer_yaml)
                    self.assertIn("Custom: /CURRENTUSER", installer_yaml)
                    self.assertIn("Custom: /ALLUSERS", installer_yaml)
                    self.assertIn("ReleaseDate: 2026-12-08", installer_yaml)

                    vi_yaml = (manifest_dir / "qvinh8726.VietSubStudio.locale.vi-VN.yaml").read_text(encoding="utf-8")
                    self.assertIn("PackageLocale: vi-VN", vi_yaml)
                    self.assertIn("ManifestType: locale", vi_yaml)

                    if HAS_PYYAML:
                        import yaml

                        for filename in generate_winget_manifest.TEMPLATE_FILES:
                            parsed = yaml.safe_load((manifest_dir / filename).read_text(encoding="utf-8"))
                            self.assertIsInstance(parsed, dict)
                            self.assertEqual(parsed["PackageIdentifier"], "qvinh8726.VietSubStudio")
                            self.assertEqual(parsed["PackageVersion"], "2.1.0")
                            self.assertEqual(parsed["ManifestVersion"], "1.6.0")

    def test_generate_manifests_rejects_invalid_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            valid_sha = "a" * 64
            with self.assertRaises(ValueError):
                generate_winget_manifest.generate_manifests(version="2.1.0", sha256="short", output_dir=root)
            with self.assertRaises(ValueError):
                generate_winget_manifest.generate_manifests(version="2.1.0", sha256=valid_sha, release_date="08-12-2026", output_dir=root)
            for impossible_date in ("2026-02-30", "2026-02-29", "2026-13-01", "20260201"):
                with self.subTest(impossible_date=impossible_date), self.assertRaises(ValueError):
                    generate_winget_manifest.generate_manifests(
                        version="2.1.0", sha256=valid_sha, release_date=impossible_date, output_dir=root
                    )
            with self.assertRaises(ValueError):
                generate_winget_manifest.generate_manifests(
                    version="2.1.0",
                    sha256=valid_sha,
                    installer_url="http://github.com/qvinh8726/VietSub-Studio/releases/download/v2.1.0/x.exe",
                    output_dir=root,
                )
            for bad_url in (
                "https://evil.example/VietSub-Studio-Setup-v2.1.0.exe",
                "https://github.com/qvinh8726/VietSub-Studio/releases/download/../../evil/x.exe",
                "https://github.com/qvinh8726/VietSub-Studio/releases/download/%252e%252e/x.exe",
                "https://user:pass@github.com/qvinh8726/VietSub-Studio/releases/download/v2.1.0/x.exe",
                "https://github.com:8443/qvinh8726/VietSub-Studio/releases/download/v2.1.0/x.exe",
            ):
                with self.subTest(bad_url=bad_url), self.assertRaises(ValueError):
                    generate_winget_manifest.generate_manifests(
                        version="2.1.0",
                        sha256=valid_sha,
                        installer_url=bad_url,
                        output_dir=root,
                    )
            bad_exe = root / "not-exe.exe"
            bad_exe.write_bytes(b"NOPE")
            with self.assertRaises(ValueError):
                generate_winget_manifest.generate_manifests(version="2.1.0", installer_path=bad_exe, output_dir=root)


class FontSubsettingTests(unittest.TestCase):
    def test_latin_and_cjk_codepoint_sets_preserve_vietnamese_and_subtitle_characters(self):
        latin = subset_fonts.build_latin_codepoints(REPO_ROOT)
        for ch in subset_fonts.VIETNAMESE_LETTERS:
            self.assertIn(ord(ch), latin, f"Missing Vietnamese character: {ch!r}")
        for ch in ("₫", "…", "—", "–", "“", "”", "→", "\u2060", "♪", "★"):
            self.assertIn(ord(ch), latin, f"Missing subtitle symbol: {ch!r}")
        # All 8 Vietnamese NFD combining diacritical marks.
        self.assertEqual(len(subset_fonts.VIETNAMESE_NFD_MARKS), 8)
        for cp in (0x0300, 0x0301, 0x0302, 0x0303, 0x0306, 0x0309, 0x031B, 0x0323):
            self.assertIn(cp, latin)

        jis1 = subset_fonts.jis0208_level1_codepoints()
        self.assertEqual(len(jis1), 2965)

        cjk = subset_fonts.build_cjk_codepoints(REPO_ROOT, include_traditional=True)
        for ch in subset_fonts.CJK_SAMPLE_CHARS:
            self.assertIn(ord(ch), cjk, f"Missing CJK character: {ch!r}")
        for ch in "啰囧冇嘅啲佢喺咗嘢嚟諗咁嗰裏爲説":
            self.assertIn(ord(ch), cjk, f"Missing common CJK/Cantonese character: {ch!r}")
        self.assertTrue(jis1.issubset(cjk))
        self.assertTrue(latin.issubset(cjk))

        fonts_css = (REPO_ROOT / "static" / "fonts.css").read_text(encoding="utf-8")
        self.assertIn("U+3040-309F", fonts_css)
        self.assertIn("U+30A0-30FF", fonts_css)

    @unittest.skipUnless(HAS_FONTTOOLS, "fonttools is installed with requirements-build.txt")
    def test_subset_directory_shrinks_fonts_keeps_vietnamese_and_copies_licenses(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_dir = root / "src_fonts"
            out_dir = root / "out_fonts"
            report_file = root / "report.json"
            src_dir.mkdir()
            # Copy the fast UI/subtitle fonts + OFL licenses to keep the unit test under 1 second.
            for name in ("anton.ttf", "anton-OFL.txt", "be-vietnam-pro-regular.ttf", "jetbrains-mono.ttf", "be-vietnam-pro-OFL.txt"):
                shutil.copy2(REPO_ROOT / "static" / "fonts" / name, src_dir / name)

            summary = subset_fonts.subset_directory(
                src_dir,
                out_dir,
                repo_root=REPO_ROOT,
                clean=True,
                report_path=report_file,
            )
            self.assertGreater(summary["saved_bytes"], 0)
            self.assertLess(summary["after_bytes"], summary["before_bytes"])
            self.assertTrue((out_dir / "anton-OFL.txt").is_file())
            self.assertTrue((out_dir / "be-vietnam-pro-OFL.txt").is_file())
            self.assertTrue(report_file.is_file())

            for font_name in ("anton.ttf", "be-vietnam-pro-regular.ttf", "jetbrains-mono.ttf"):
                missing = subset_fonts.verify_font_coverage(
                    out_dir / font_name,
                    subset_fonts.VIETNAMESE_LETTERS + subset_fonts.VIETNAMESE_NFD_MARKS,
                )
                self.assertEqual(missing, [], f"{font_name} lost Vietnamese/NFD characters: {missing}")

            # Refuses in-place overwrite of upstream fonts directory.
            with self.assertRaises(ValueError):
                subset_fonts.subset_directory(src_dir, src_dir)


if __name__ == "__main__":
    unittest.main()
