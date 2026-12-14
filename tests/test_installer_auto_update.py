"""Unit and negative security tests for Setup installer 1-click auto-update and CI signing."""
from __future__ import annotations

import base64
import hashlib
import io
import os
import subprocess
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from Cryptodome.PublicKey import ECC
from Cryptodome.Signature import eddsa

try:
    from . import _isolation  # python -m unittest tests.test_installer_auto_update
except ImportError:
    import _isolation  # noqa: F401  python -m unittest discover -s tests

import app
from tools import sign_release
from vietsub.desktop import updater


def _build_signed_installer_fixture(
    version: str = "9.9.9",
    setup_bytes: bytes = b"MZinno-setup-verified-binary" * 32,
):
    key = ECC.generate(curve="Ed25519")
    raw_pub = key.public_key().export_key(format="raw")
    key_id = updater.public_key_id(raw_pub)
    trusted = {key_id: raw_pub.hex()}

    exe_name, chk_name, sig_name = updater.signed_installer_asset_names(version)
    exe_hash = hashlib.sha256(setup_bytes).hexdigest()
    chk_bytes = f"{exe_hash}  {exe_name}\n".encode("ascii")
    msg = updater.canonical_release_message(version, exe_name, exe_hash)
    sig_text = updater.format_signature_text(key_id, eddsa.new(key, "rfc8032").sign(msg))
    sig_bytes = sig_text.encode("ascii")

    base_url = f"https://github.com/qvinh8726/VietSub-Studio/releases/download/v{version}"
    payload = {
        "tag_name": f"v{version}",
        "name": f"VietSub Studio v{version}",
        "html_url": f"https://github.com/qvinh8726/VietSub-Studio/releases/tag/v{version}",
        "prerelease": "-" in version,
        "draft": False,
        "assets": [
            {
                "name": exe_name,
                "browser_download_url": f"{base_url}/{exe_name}",
                "digest": f"sha256:{exe_hash}",
                "size": len(setup_bytes),
            },
            {
                "name": chk_name,
                "browser_download_url": f"{base_url}/{chk_name}",
                "size": len(chk_bytes),
            },
            {
                "name": sig_name,
                "browser_download_url": f"{base_url}/{sig_name}",
                "size": len(sig_bytes),
            },
        ],
    }
    return key, key_id, trusted, setup_bytes, chk_bytes, sig_bytes, payload


class InstallModeDetectionTests(unittest.TestCase):
    def test_detect_install_mode_distinguishes_source_portable_onedir_and_installer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # 1. Source mode (not frozen or non-Windows)
            self.assertEqual(
                updater.detect_install_mode(is_frozen=False, executable_path=str(root / "python.exe"), platform_name="nt"),
                updater.INSTALL_MODE_SOURCE,
            )
            self.assertEqual(
                updater.detect_install_mode(is_frozen=True, executable_path=str(root / "VietSub Studio"), platform_name="posix"),
                updater.INSTALL_MODE_SOURCE,
            )

            # 2. Portable one-file mode (frozen, no _internal, no unins*, no marker)
            portable_dir = root / "portable"
            portable_dir.mkdir()
            portable_exe = portable_dir / "VietSub Studio.exe"
            portable_exe.write_bytes(b"MZportable")
            self.assertEqual(
                updater.detect_install_mode(is_frozen=True, executable_path=str(portable_exe), platform_name="nt"),
                updater.INSTALL_MODE_PORTABLE,
            )

            # 3. Bare PyInstaller onedir mode (_internal only, no Inno Setup indicators)
            onedir_dir = root / "onedir"
            (onedir_dir / "_internal").mkdir(parents=True)
            onedir_exe = onedir_dir / "VietSub Studio.exe"
            onedir_exe.write_bytes(b"MZonedir")
            self.assertEqual(
                updater.detect_install_mode(is_frozen=True, executable_path=str(onedir_exe), platform_name="nt"),
                updater.INSTALL_MODE_ONEDIR,
            )

            # 4. Inno Setup installer mode via unins000.exe (including existing installs without marker)
            inno_unins_dir = root / "inno-unins"
            (inno_unins_dir / "_internal").mkdir(parents=True)
            inno_unins_exe = inno_unins_dir / "VietSub Studio.exe"
            inno_unins_exe.write_bytes(b"MZinno")
            (inno_unins_dir / "unins000.exe").write_bytes(b"MZunins")
            self.assertEqual(
                updater.detect_install_mode(is_frozen=True, executable_path=str(inno_unins_exe), platform_name="nt"),
                updater.INSTALL_MODE_INSTALLER,
            )

            # Case-insensitive unins001.EXE is also recognized
            inno_unins1_dir = root / "inno-unins1"
            inno_unins1_dir.mkdir()
            inno_unins1_exe = inno_unins1_dir / "VietSub Studio.exe"
            inno_unins1_exe.write_bytes(b"MZinno1")
            (inno_unins1_dir / "UNINS001.EXE").write_bytes(b"MZunins1")
            self.assertEqual(
                updater.detect_install_mode(is_frozen=True, executable_path=str(inno_unins1_exe), platform_name="nt"),
                updater.INSTALL_MODE_INSTALLER,
            )

            # 5. Inno Setup installer mode via lightweight marker file
            inno_marker_dir = root / "inno-marker"
            (inno_marker_dir / "_internal").mkdir(parents=True)
            inno_marker_exe = inno_marker_dir / "VietSub Studio.exe"
            inno_marker_exe.write_bytes(b"MZmarker")
            (inno_marker_dir / updater.INSTALLER_MARKER_FILENAME).write_text("vietsub-studio-inno-setup-v1\n", encoding="ascii")
            self.assertEqual(
                updater.detect_install_mode(is_frozen=True, executable_path=str(inno_marker_exe), platform_name="nt"),
                updater.INSTALL_MODE_INSTALLER,
            )

    def test_app_supports_update_for_installer_but_skips_auto_desktop_shortcut(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_path = str(root / "app_config.json")
            app_dir = root / "installed"
            (app_dir / "_internal").mkdir(parents=True)
            exe = app_dir / "VietSub Studio.exe"
            exe.write_bytes(b"MZinstalled")
            (app_dir / "unins000.exe").write_bytes(b"MZunins")

            with (
                patch.object(app, "CONFIG_PATH", config_path),
                patch.object(app, "CONFIG_DIR_OVERRIDE", ""),
                patch.object(app, "is_packaged_app", return_value=True),
                patch.object(app.sys, "executable", str(exe)),
                patch.object(app, "create_desktop_shortcut") as create_shortcut,
            ):
                self.assertEqual(app.detect_install_mode(), updater.INSTALL_MODE_INSTALLER)
                self.assertTrue(app.supports_in_place_update())
                self.assertEqual(app.ensure_initial_desktop_shortcut(), "")
            create_shortcut.assert_not_called()


class InstallerAutoUpdateTests(unittest.TestCase):
    def setUp(self):
        app.reset_update_cache()
        self.addCleanup(app.reset_update_cache)

    def test_get_update_status_supports_installer_mode_only_when_signed_exe_assets_exist(self):
        _, _, trusted, _, _, _, payload = _build_signed_installer_fixture("9.9.9")

        status = updater.get_update_status(
            force=True,
            cache={},
            cache_lock=threading.Lock(),
            current_version="4.1.0",
            fetch_payload=lambda: payload,
            supports_update=lambda: True,
            public_keys=trusted,
            install_mode=updater.INSTALL_MODE_INSTALLER,
        )
        self.assertTrue(status["update_available"])
        self.assertTrue(status["automatic_update_supported"])
        self.assertEqual(status["install_mode"], updater.INSTALL_MODE_INSTALLER)

        # Missing .exe.sig -> fail closed
        no_sig_payload = {**payload, "assets": payload["assets"][:2]}
        status_no_sig = updater.get_update_status(
            force=True,
            cache={},
            cache_lock=threading.Lock(),
            current_version="4.1.0",
            fetch_payload=lambda: no_sig_payload,
            supports_update=lambda: True,
            public_keys=trusted,
            install_mode=updater.INSTALL_MODE_INSTALLER,
        )
        self.assertFalse(status_no_sig["automatic_update_supported"])
        self.assertEqual(status_no_sig["install_mode"], updater.INSTALL_MODE_INSTALLER)

        # Portable mode cannot use Setup EXE assets
        status_portable = updater.get_update_status(
            force=True,
            cache={},
            cache_lock=threading.Lock(),
            current_version="4.1.0",
            fetch_payload=lambda: payload,
            supports_update=lambda: True,
            public_keys=trusted,
            install_mode=updater.INSTALL_MODE_PORTABLE,
        )
        self.assertFalse(status_portable["automatic_update_supported"])
        self.assertEqual(status_portable["install_mode"], updater.INSTALL_MODE_PORTABLE)

    def test_prepare_and_launch_installer_update_happy_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app_dir = root / "VietSub Studio"
            (app_dir / "_internal").mkdir(parents=True)
            current_exe = app_dir / "VietSub Studio.exe"
            current_exe.write_bytes(b"MZold-installed")
            (app_dir / "unins000.exe").write_bytes(b"MZunins")

            _, _, trusted, setup_bytes, chk_bytes, sig_bytes, payload = _build_signed_installer_fixture("9.9.9")

            def fake_download(url, destination, _max_bytes):
                if url.endswith(".sha256.txt"):
                    content = chk_bytes
                elif url.endswith(".sig"):
                    content = sig_bytes
                else:
                    content = setup_bytes
                Path(destination).write_bytes(content)
                return hashlib.sha256(content).hexdigest(), len(content)

            update_package = None
            try:
                with (
                    patch.dict(updater.RELEASE_PUBLIC_KEYS, trusted, clear=True),
                    patch.object(app, "is_packaged_app", return_value=True),
                    patch.object(app.sys, "executable", str(current_exe)),
                    patch.object(app, "download_release_asset", side_effect=fake_download),
                ):
                    update_package = app.prepare_update_executable(payload)

                self.assertEqual(update_package["install_mode"], updater.INSTALL_MODE_INSTALLER)
                self.assertEqual(update_package["version"], "9.9.9")
                self.assertEqual(update_package["target_path"], str(current_exe))
                installer_path = Path(update_package["installer_path"])
                self.assertTrue(installer_path.is_file())
                self.assertEqual(installer_path.read_bytes(), setup_bytes)
                self.assertEqual(
                    update_package["installer_command"],
                    [
                        str(installer_path),
                        "/SP-",
                        "/SILENT",
                        "/SUPPRESSMSGBOXES",
                        "/CLOSEAPPLICATIONS",
                        "/RESTARTAPPLICATIONS",
                        "/NORESTART",
                    ],
                )

                inherited = {
                    "_PYI_APPLICATION_HOME_DIR": r"C:\Temp\_MEI999",
                    "_MEIPASS2": r"C:\Temp\_MEI999",
                }
                with (
                    patch.dict(os.environ, inherited),
                    patch.object(subprocess, "Popen") as popen,
                ):
                    updater.launch_update_helper(update_package, popen=popen)

                popen.assert_called_once()
                cmd = popen.call_args.args[0]
                kwargs = popen.call_args.kwargs
                self.assertIsInstance(cmd, list)
                self.assertFalse(kwargs.get("shell", False))
                helper_script = cmd[-1]
                for flag in updater.INSTALLER_UPDATE_ARGS:
                    self.assertIn(flag, helper_script)
                self.assertIn("Wait-Process", helper_script)
                self.assertIn("Remove-Item -LiteralPath $updateTemp", helper_script)

                helper_env = kwargs["env"]
                self.assertEqual(helper_env["PYINSTALLER_RESET_ENVIRONMENT"], "1")
                self.assertEqual(helper_env["VIETSUB_UPDATE_INSTALLER"], str(installer_path))
                self.assertEqual(helper_env["VIETSUB_UPDATE_TARGET"], str(current_exe))
                self.assertEqual(helper_env["VIETSUB_UPDATE_TEMP"], update_package["update_dir"])
                for key in inherited:
                    self.assertNotIn(key, {name.upper() for name in helper_env})
            finally:
                if update_package:
                    Path(update_package["staged_path"]).unlink(missing_ok=True)
                    app.shutil.rmtree(update_package["update_dir"], ignore_errors=True)

    def test_installer_update_negative_security_cases_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app_dir = root / "VietSub Studio"
            (app_dir / "_internal").mkdir(parents=True)
            current_exe = app_dir / "VietSub Studio.exe"
            current_exe.write_bytes(b"MZold-installed")
            (app_dir / updater.INSTALLER_MARKER_FILENAME).write_text("vietsub-studio-inno-setup-v1\n", encoding="ascii")

            key, key_id, trusted, setup_bytes, chk_bytes, sig_bytes, payload = _build_signed_installer_fixture("9.9.9")
            exe_name, _, _ = updater.signed_installer_asset_names("9.9.9")

            def run_case(c_bytes, s_bytes, e_bytes, case_payload=payload):
                def dl(url, dest, _limit):
                    data = c_bytes if url.endswith(".sha256.txt") else s_bytes if url.endswith(".sig") else e_bytes
                    Path(dest).write_bytes(data)
                    return hashlib.sha256(data).hexdigest(), len(data)

                with (
                    patch.dict(updater.RELEASE_PUBLIC_KEYS, trusted, clear=True),
                    patch.object(app, "is_packaged_app", return_value=True),
                    patch.object(app.sys, "executable", str(current_exe)),
                    patch.object(app, "download_release_asset", side_effect=dl),
                ):
                    return app.prepare_update_executable(case_payload)

            # 1. Missing .exe.sig
            missing_sig_payload = {**payload, "assets": payload["assets"][:2]}
            with self.assertRaisesRegex(RuntimeError, r"\.exe\.sig"):
                run_case(chk_bytes, sig_bytes, setup_bytes, missing_sig_payload)

            # 2. Wrong SHA-256 checksum
            bad_chk = f"{'0' * 64}  {exe_name}\n".encode("ascii")
            with self.assertRaisesRegex(RuntimeError, "Checksum"):
                run_case(bad_chk, sig_bytes, setup_bytes)

            # 3. Forged signature (bit flip)
            scheme, kid, b64 = sig_bytes.decode("ascii").strip().split()
            raw_sig = bytearray(base64.b64decode(b64))
            raw_sig[0] ^= 0xFF
            bad_sig = f"{scheme} {kid} {base64.b64encode(bytes(raw_sig)).decode('ascii')}\n".encode("ascii")
            with self.assertRaisesRegex(RuntimeError, "Ed25519"):
                run_case(chk_bytes, bad_sig, setup_bytes)

            # 4. Tampered Setup EXE with recomputed SHA-256 + API digest (must fail Ed25519!)
            tampered_exe = bytearray(setup_bytes)
            tampered_exe[-1] ^= 0x01
            tampered_bytes = bytes(tampered_exe)
            tampered_hash = hashlib.sha256(tampered_bytes).hexdigest()
            tampered_chk = f"{tampered_hash}  {exe_name}\n".encode("ascii")
            tampered_payload = {
                **payload,
                "assets": [
                    {**payload["assets"][0], "digest": f"sha256:{tampered_hash}", "size": len(tampered_bytes)},
                    payload["assets"][1],
                    payload["assets"][2],
                ],
            }
            with self.assertRaisesRegex(RuntimeError, "Ed25519"):
                run_case(tampered_chk, sig_bytes, tampered_bytes, tampered_payload)

            # 5. Cross-asset replay: valid signature for Portable ZIP replayed onto Setup EXE
            zip_name, _, _ = updater.signed_release_asset_names("9.9.9")
            zip_msg = updater.canonical_release_message("9.9.9", zip_name, hashlib.sha256(setup_bytes).hexdigest())
            zip_sig = updater.format_signature_text(key_id, eddsa.new(key, "rfc8032").sign(zip_msg)).encode("ascii")
            with self.assertRaisesRegex(RuntimeError, "Ed25519"):
                run_case(chk_bytes, zip_sig, setup_bytes)

            # 6. Non-HTTPS download URL rejected before download
            http_payload = {
                **payload,
                "assets": [
                    {**payload["assets"][0], "browser_download_url": payload["assets"][0]["browser_download_url"].replace("https://", "http://")},
                    payload["assets"][1],
                    payload["assets"][2],
                ],
            }
            with self.assertRaises(ValueError):
                run_case(chk_bytes, sig_bytes, setup_bytes, http_payload)

            # 7. Non-MZ binary rejected even when checksum and signature match
            _, _, bad_trusted, non_mz_bytes, non_mz_chk, non_mz_sig, non_mz_payload = _build_signed_installer_fixture(
                "9.9.9", setup_bytes=b"NOT_AN_EXE_HEADER"
            )
            with (
                patch.dict(updater.RELEASE_PUBLIC_KEYS, bad_trusted, clear=True),
                patch.object(app, "is_packaged_app", return_value=True),
                patch.object(app.sys, "executable", str(current_exe)),
                patch.object(
                    app,
                    "download_release_asset",
                    side_effect=lambda url, dest, _limit: (
                        Path(dest).write_bytes(
                            non_mz_chk if url.endswith(".sha256.txt") else non_mz_sig if url.endswith(".sig") else non_mz_bytes
                        ),
                        (
                            hashlib.sha256(
                                non_mz_chk if url.endswith(".sha256.txt") else non_mz_sig if url.endswith(".sig") else non_mz_bytes
                            ).hexdigest(),
                            len(
                                non_mz_chk if url.endswith(".sha256.txt") else non_mz_sig if url.endswith(".sig") else non_mz_bytes
                            ),
                        ),
                    )[1],
                ),
                self.assertRaisesRegex(RuntimeError, "MZ"),
            ):
                app.prepare_update_executable(non_mz_payload)

    def test_api_update_install_returns_installer_mode_payload(self):
        update_package = {
            "install_mode": updater.INSTALL_MODE_INSTALLER,
            "version": "9.9.9",
            "target_path": r"C:\Program Files\VietSub Studio\VietSub Studio.exe",
            "staged_path": r"C:\Temp\VietSub-Studio-update-1\VietSub-Studio-Setup-v9.9.9.exe",
            "installer_path": r"C:\Temp\VietSub-Studio-update-1\VietSub-Studio-Setup-v9.9.9.exe",
            "update_dir": r"C:\Temp\VietSub-Studio-update-1",
        }
        with (
            patch.dict(app.app.config, TESTING=True),
            patch.object(app, "fetch_latest_release_payload", return_value={"tag_name": "v9.9.9"}),
            patch.object(app, "prepare_update_executable", return_value=update_package),
            patch.object(app, "launch_update_helper") as launch_helper,
            patch.object(app, "schedule_app_exit") as schedule_exit,
        ):
            response = app.app.test_client().post("/api/update/install")
        self.assertEqual(response.status_code, 202)
        body = response.get_json()
        self.assertEqual(body["version"], "9.9.9")
        self.assertEqual(body["install_mode"], "installer")
        self.assertIn("bộ cài đặt", body["message"])
        launch_helper.assert_called_once_with(update_package)
        schedule_exit.assert_called_once_with()


class MultiAssetSignReleaseTests(unittest.TestCase):
    def test_sign_and_verify_both_portable_zip_and_setup_exe_via_env_passphrase(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            key_path = root / "release-ed25519.pem"
            release_dir = root / "release-dist"
            release_dir.mkdir()
            passphrase = "ci-release-signing-passphrase-2026"

            info = sign_release.generate_keypair(key_path, passphrase=passphrase)
            trusted = {info["key_id"]: info["public_key_hex"]}

            zip_path = release_dir / "VietSub-Studio-Portable-v4.1.1.zip"
            with zipfile.ZipFile(zip_path, "w") as archive:
                archive.writestr("VietSub Studio/VietSub Studio.exe", b"MZportable-411")
            zip_sha = sign_release.sha256_file(zip_path)
            Path(f"{zip_path}.sha256.txt").write_bytes(f"{zip_sha}  {zip_path.name}\n".encode("ascii"))

            exe_path = release_dir / "VietSub-Studio-Setup-v4.1.1.exe"
            exe_path.write_bytes(b"MZsetup-411" * 64)
            exe_sha = sign_release.sha256_file(exe_path)
            Path(f"{exe_path}.sha256.txt").write_bytes(f"{exe_sha}  {exe_path.name}\n".encode("ascii"))

            # CLI sign via --passphrase-env signs both .zip and .exe in one pass.
            with (
                patch.dict(os.environ, {"RELEASE_SIGNING_PASSPHRASE": passphrase}),
                patch.dict(updater.RELEASE_PUBLIC_KEYS, trusted, clear=True),
            ):
                rc_sign = sign_release.main([
                    "sign",
                    "--release-dir",
                    str(release_dir),
                    "--key",
                    str(key_path),
                    "--passphrase-env",
                    "RELEASE_SIGNING_PASSPHRASE",
                ])
                self.assertEqual(rc_sign, 0)

                zip_sig = Path(f"{zip_path}.sig")
                exe_sig = Path(f"{exe_path}.sig")
                self.assertTrue(zip_sig.is_file())
                self.assertTrue(exe_sig.is_file())

                # Verify both assets against embedded RELEASE_PUBLIC_KEYS + mandatory .sha256.txt.
                rc_verify = sign_release.main([
                    "verify",
                    "--release-dir",
                    str(release_dir),
                    "--require-checksum",
                ])
                self.assertEqual(rc_verify, 0)

                # Tampering Setup EXE causes verify to fail closed.
                exe_path.write_bytes(b"MZtampered-411" * 64)
                with self.assertRaisesRegex(RuntimeError, "Checksum"):
                    sign_release.main([
                        "verify",
                        "--release-dir",
                        str(release_dir),
                        "--require-checksum",
                    ])

    def test_sign_supports_stdin_passphrase_and_forbids_cli_passphrase_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            key_path = root / "release-ed25519.pem"
            release_dir = root / "release-dist"
            release_dir.mkdir()
            passphrase = "stdin-passphrase-secret-2026"

            info = sign_release.generate_keypair(key_path, passphrase=passphrase)
            trusted = {info["key_id"]: info["public_key_hex"]}

            exe_path = release_dir / "VietSub-Studio-Setup-v4.1.1-beta.1.exe"
            exe_path.write_bytes(b"MZbeta-setup")
            exe_sha = sign_release.sha256_file(exe_path)
            Path(f"{exe_path}.sha256.txt").write_bytes(f"{exe_sha}  {exe_path.name}\n".encode("ascii"))

            # Direct --passphrase CLI flag must NOT exist (security: never leak secret in argv/ps).
            with self.assertRaises(SystemExit) as ctx:
                sign_release.main([
                    "sign",
                    "--release-dir",
                    str(release_dir),
                    "--key",
                    str(key_path),
                    "--passphrase",
                    passphrase,
                ])
            self.assertNotEqual(ctx.exception.code, 0)

            # --passphrase-stdin works cleanly without exposing secret in argv.
            with (
                patch.object(sign_release.sys, "stdin", io.StringIO(passphrase + "\n")),
                patch.dict(updater.RELEASE_PUBLIC_KEYS, trusted, clear=True),
            ):
                rc = sign_release.main([
                    "sign",
                    "--release-dir",
                    str(release_dir),
                    "--key",
                    str(key_path),
                    "--passphrase-stdin",
                ])
                self.assertEqual(rc, 0)
                self.assertTrue(Path(f"{exe_path}.sig").is_file())
                self.assertEqual(
                    sign_release.main(["verify", "--exe", str(exe_path), "--require-checksum"]),
                    0,
                )

    def test_sign_rejects_mixed_versions_and_missing_checksum_when_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            release_dir = root / "mixed"
            release_dir.mkdir()
            (release_dir / "VietSub-Studio-Portable-v4.1.0.zip").write_bytes(b"PK")
            (release_dir / "VietSub-Studio-Setup-v4.1.1.exe").write_bytes(b"MZ")

            with self.assertRaisesRegex(ValueError, "nhiều phiên bản"):
                sign_release.resolve_release_assets(release_dir=release_dir)

            # Single-asset verify with --require-checksum fails if .sha256.txt is absent.
            key_path = root / "k.pem"
            passphrase = "require-checksum-passphrase-2026"
            info = sign_release.generate_keypair(key_path, passphrase=passphrase)
            trusted = {info["key_id"]: info["public_key_hex"]}
            exe = release_dir / "VietSub-Studio-Setup-v4.1.1.exe"
            sign_release.sign_release_asset(
                exe,
                key_path=key_path,
                passphrase=passphrase,
                expected_public_keys=trusted,
            )
            with (
                patch.dict(updater.RELEASE_PUBLIC_KEYS, trusted, clear=True),
                self.assertRaises(FileNotFoundError),
            ):
                sign_release.verify_release_files(exe, require_checksum=True)


if __name__ == "__main__":
    unittest.main()
