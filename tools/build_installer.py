"""Compile the Windows Setup installer (Inno Setup 6.3+) from a PyInstaller onedir build.

Usage (from repository root after building the onedir layout):

    python tools/build_installer.py --source "dist_installer/VietSub Studio" --output release_installer --clean

Outputs:

    VietSub-Studio-Setup-v<version>.exe
    VietSub-Studio-Setup-v<version>.exe.sha256.txt

Optionally generates matching Winget manifests when ``--winget-output`` is supplied.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import app
from vietsub.desktop import updater as app_updater

EXE_NAME = "VietSub Studio.exe"
DEFAULT_ISS_PATH = REPO_ROOT / "packaging" / "installer" / "VietSubStudio.iss"
DEFAULT_SOURCE_DIR = REPO_ROOT / "dist_installer" / "VietSub Studio"
DEFAULT_OUTPUT_DIR = REPO_ROOT / "release_installer"

INNO_APP_ID = "{8F6C6A4E-2B5E-4F1D-9E71-3C4A9B0F21E7}"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def numeric_installer_version(version: str) -> str:
    normalized = str(version).strip().removeprefix("v")
    parsed = app_updater.parse_release_version(normalized)
    return f"{int(parsed[0])}.{int(parsed[1])}.{int(parsed[2])}.0"


def installer_asset_names(version: str) -> tuple[str, str]:
    normalized = str(version).strip().removeprefix("v")
    app_updater.parse_release_version(normalized)
    exe_name = f"VietSub-Studio-Setup-v{normalized}.exe"
    return exe_name, f"{exe_name}.sha256.txt"


def iscc_candidate_paths() -> list[Path]:
    candidates: list[Path] = []
    env_override = os.environ.get("ISCC_EXE", "").strip()
    if env_override:
        candidates.append(Path(env_override))
    for program in ("ISCC", "ISCC.exe", "iscc"):
        found = shutil.which(program)
        if found:
            candidates.append(Path(found))
    program_files_x86 = os.environ.get("ProgramFiles(x86)") or r"C:\Program Files (x86)"
    program_files = os.environ.get("ProgramFiles") or r"C:\Program Files"
    local_app_data = os.environ.get("LOCALAPPDATA") or ""
    for base in (program_files_x86, program_files):
        candidates.append(Path(base) / "Inno Setup 6" / "ISCC.exe")
    if local_app_data:
        candidates.append(Path(local_app_data) / "Programs" / "Inno Setup 6" / "ISCC.exe")
    return candidates


def find_iscc(explicit_path: str | Path | None = None) -> Path:
    if explicit_path:
        candidate = Path(explicit_path)
        if not candidate.is_file():
            raise FileNotFoundError(f"ISCC executable not found: {candidate}")
        return candidate
    for candidate in iscc_candidate_paths():
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        "Inno Setup 6.3+ (ISCC.exe) was not found. Note: ArchitecturesAllowed=x64compatible requires "
        "Inno Setup 6.3 or newer (install via `winget install JRSoftware.InnoSetup` "
        "or `choco install innosetup`, or pass --iscc /path/to/ISCC.exe)."
    )


def validate_onedir_source(source_dir: Path) -> Path:
    resolved = Path(source_dir).resolve()
    if not resolved.is_dir():
        raise FileNotFoundError(f"Onedir build folder not found: {resolved}")
    exe_path = resolved / EXE_NAME
    if not exe_path.is_file():
        raise FileNotFoundError(f"Missing {EXE_NAME} inside {resolved}")
    with open(exe_path, "rb") as handle:
        if handle.read(2) != b"MZ":
            raise ValueError(f"{exe_path} is not a Windows executable (missing MZ header).")
    internal_dir = resolved / "_internal"
    if not internal_dir.is_dir():
        raise ValueError(
            f"{resolved} is missing the _internal folder; build with VIETSUB_BUILD_LAYOUT=onedir first."
        )
    return resolved


def validate_iss_script(iss_path: Path = DEFAULT_ISS_PATH) -> Path:
    resolved = Path(iss_path).resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"Inno Setup script not found: {resolved}")
    content = resolved.read_text(encoding="utf-8")
    for required_token in (
        f"AppId={{{INNO_APP_ID}",
        "OutputBaseFilename=VietSub-Studio-Setup-v{#MyAppVersion}",
        "VersionInfoVersion={#MyAppNumericVersion}",
        "PrivilegesRequired=lowest",
        "ArchitecturesAllowed=x64compatible",
        "RestartApplications=yes",
        ".vietsub-installer",
        "[InstallDelete]",
    ):
        if required_token not in content:
            raise ValueError(f"Inno Setup script {resolved.name} is missing required directive: {required_token}")
    if "CloseApplications=yes" not in content and "CloseApplications=force" not in content:
        raise ValueError(f"Inno Setup script {resolved.name} must enable CloseApplications=yes or force")
    return resolved


def _assert_safe_clean_target(
    output_dir: Path,
    *,
    source_dir: Path | None = None,
    repo_root: Path = REPO_ROOT,
) -> Path:
    resolved = Path(output_dir).resolve()
    if resolved == resolved.parent:
        raise ValueError(f"Refusing to --clean filesystem root directory: {resolved}")
    resolved_repo = Path(repo_root).resolve()
    if resolved == resolved_repo or resolved_repo.is_relative_to(resolved):
        raise ValueError(
            f"Refusing to --clean output directory {resolved} because it matches or contains REPO_ROOT ({resolved_repo})."
        )
    if source_dir is not None:
        resolved_source = Path(source_dir).resolve()
        if (
            resolved == resolved_source
            or resolved_source.is_relative_to(resolved)
            or resolved.is_relative_to(resolved_source)
        ):
            raise ValueError(
                f"Refusing to --clean output directory {resolved} because it overlaps source directory ({resolved_source})."
            )
    return resolved


def prepare_output_directory(
    output_dir: Path,
    clean: bool,
    *,
    source_dir: Path | None = None,
    repo_root: Path = REPO_ROOT,
) -> Path:
    resolved = Path(output_dir).resolve()
    if clean:
        _assert_safe_clean_target(resolved, source_dir=source_dir, repo_root=repo_root)
    if resolved.exists() and any(resolved.iterdir()):
        if not clean:
            raise FileExistsError(f"{resolved} is not empty; pass --clean to replace it.")
        shutil.rmtree(resolved)
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def build_iscc_command(
    iscc_path: Path,
    iss_path: Path,
    *,
    version: str,
    source_dir: Path,
    output_dir: Path,
    repo_root: Path = REPO_ROOT,
) -> list[str]:
    normalized = str(version).strip().removeprefix("v")
    numeric_version = numeric_installer_version(normalized)
    return [
        str(iscc_path),
        "/Qp",
        f"/DMyAppVersion={normalized}",
        f"/DMyAppNumericVersion={numeric_version}",
        f"/DSourceDir={source_dir}",
        f"/DOutputDir={output_dir}",
        f"/DRepoRoot={repo_root}",
        str(iss_path),
    ]


def verify_installer_output(installer_path: Path, checksum_path: Path) -> str:
    if not installer_path.is_file():
        raise FileNotFoundError(f"Expected installer executable was not created: {installer_path}")
    size = installer_path.stat().st_size
    if size <= 0:
        raise ValueError(f"Installer executable is empty: {installer_path}")
    with open(installer_path, "rb") as handle:
        if handle.read(2) != b"MZ":
            raise ValueError(f"Installer {installer_path.name} is missing Windows MZ header.")
    digest = sha256_file(installer_path)
    checksum_text = checksum_path.read_bytes().decode("ascii")
    parsed = app_updater.parse_update_checksum(checksum_text, installer_path.name)
    if parsed != digest:
        raise RuntimeError("Installer checksum file does not match the compiled Setup EXE.")
    return digest


def build_installer(
    source_dir: Path = DEFAULT_SOURCE_DIR,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    *,
    version: str | None = None,
    iss_path: Path = DEFAULT_ISS_PATH,
    iscc_path: str | Path | None = None,
    clean: bool = False,
    dry_run: bool = False,
    winget_output: Path | None = None,
    release_date: str = "",
) -> tuple[Path, Path]:
    resolved_version = str(version or app.APP_VERSION).strip().removeprefix("v")
    exe_name, checksum_name = installer_asset_names(resolved_version)
    validated_iss = validate_iss_script(iss_path)
    validated_source = validate_onedir_source(source_dir)
    if clean:
        _assert_safe_clean_target(output_dir, source_dir=validated_source)

    if dry_run:
        resolved_out = Path(output_dir).resolve()
        compiler = Path(iscc_path) if iscc_path else Path("ISCC.exe")
        cmd = build_iscc_command(
            compiler,
            validated_iss,
            version=resolved_version,
            source_dir=validated_source,
            output_dir=resolved_out,
        )
        print("DRY RUN:", " ".join(cmd))
        return resolved_out / exe_name, resolved_out / checksum_name

    compiler = find_iscc(iscc_path)
    resolved_out = prepare_output_directory(output_dir, clean, source_dir=validated_source)
    command = build_iscc_command(
        compiler,
        validated_iss,
        version=resolved_version,
        source_dir=validated_source,
        output_dir=resolved_out,
    )
    completed = subprocess.run(command, cwd=REPO_ROOT, check=False)
    if completed.returncode != 0:
        raise RuntimeError(f"ISCC failed with exit code {completed.returncode}.")

    installer_path = resolved_out / exe_name
    checksum_path = resolved_out / checksum_name
    if not installer_path.is_file():
        raise RuntimeError(f"ISCC succeeded but did not produce {installer_path}")

    digest = sha256_file(installer_path)
    checksum_path.write_bytes(f"{digest}  {exe_name}\n".encode("ascii"))
    verify_installer_output(installer_path, checksum_path)

    if winget_output is not None:
        from tools import generate_winget_manifest

        generate_winget_manifest.generate_manifests(
            version=resolved_version,
            sha256=digest,
            output_dir=winget_output,
            release_date=release_date,
            clean=clean,
        )

    return installer_path, checksum_path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the Windows Setup installer using Inno Setup 6.3+.")
    parser.add_argument("--source", default=str(DEFAULT_SOURCE_DIR), help="PyInstaller onedir output folder.")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT_DIR), help="Output directory for Setup EXE + checksum.")
    parser.add_argument("--version", default=None, help="Defaults to app.APP_VERSION.")
    parser.add_argument("--iss", default=str(DEFAULT_ISS_PATH), help="Path to Inno Setup .iss script.")
    parser.add_argument("--iscc", default="", help="Optional explicit path to ISCC.exe.")
    parser.add_argument("--clean", action="store_true", help="Replace a non-empty output directory.")
    parser.add_argument("--dry-run", action="store_true", help="Validate inputs and print the ISCC command only.")
    parser.add_argument("--winget-output", default="", help="Optional directory to emit Winget manifests.")
    parser.add_argument("--release-date", default="", help="Optional YYYY-MM-DD release date for Winget manifest.")
    args = parser.parse_args(argv)

    installer_path, checksum_path = build_installer(
        Path(args.source),
        Path(args.output),
        version=args.version,
        iss_path=Path(args.iss),
        iscc_path=args.iscc or None,
        clean=args.clean,
        dry_run=args.dry_run,
        winget_output=Path(args.winget_output) if args.winget_output else None,
        release_date=args.release_date,
    )
    if not args.dry_run:
        print(f"Installer: {installer_path}")
        print(f"Checksum:  {checksum_path}")
        print(checksum_path.read_text(encoding="ascii").strip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
