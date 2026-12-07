"""Generate standards-compliant Winget 1.6.0 multi-file manifests for VietSub Studio.

Usage:

    python tools/generate_winget_manifest.py \\
        --installer "release_installer/VietSub-Studio-Setup-v2.1.0.exe" \\
        --output release_winget --clean

    python tools/generate_winget_manifest.py \\
        --version 2.1.0 --sha256 <64-hex> --output release_winget --clean

Writes the four manifest YAML files under
``<output>/manifests/q/qvinh8726/VietSubStudio/<version>/`` (or directly inside
``<output>`` when ``--flat`` is passed), ready for ``winget validate`` and
submission to ``microsoft/winget-pkgs``.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import re
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import app
from vietsub.desktop import updater as app_updater

PACKAGE_IDENTIFIER = "qvinh8726.VietSubStudio"
MANIFEST_VERSION = "1.6.0"
TEMPLATE_DIR = REPO_ROOT / "packaging" / "winget" / "templates"
DEFAULT_OUTPUT_DIR = REPO_ROOT / "release_winget"

TEMPLATE_FILES: tuple[str, ...] = (
    f"{PACKAGE_IDENTIFIER}.yaml",
    f"{PACKAGE_IDENTIFIER}.installer.yaml",
    f"{PACKAGE_IDENTIFIER}.locale.en-US.yaml",
    f"{PACKAGE_IDENTIFIER}.locale.vi-VN.yaml",
)

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def default_installer_filename(version: str) -> str:
    normalized = str(version).strip().removeprefix("v")
    app_updater.parse_release_version(normalized)
    return f"VietSub-Studio-Setup-v{normalized}.exe"


def default_installer_url(version: str, repository: str = app_updater.GITHUB_REPOSITORY) -> str:
    normalized = str(version).strip().removeprefix("v")
    filename = default_installer_filename(normalized)
    return f"https://github.com/{repository}/releases/download/v{normalized}/{filename}"


def default_release_notes_url(version: str, repository: str = app_updater.GITHUB_REPOSITORY) -> str:
    normalized = str(version).strip().removeprefix("v")
    app_updater.parse_release_version(normalized)
    return f"https://github.com/{repository}/releases/tag/v{normalized}"


def validate_installer_url(url: str, *, allow_custom_url: bool = False, repository: str = app_updater.GITHUB_REPOSITORY) -> str:
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme != "https" or not parsed.netloc or parsed.username is not None or parsed.password is not None:
        raise ValueError(f"Installer URL must be HTTPS without credentials: {url!r}")
    if app_updater._has_path_traversal(parsed.path):
        raise ValueError(f"Installer URL cannot contain path traversal segments: {url!r}")
    if not allow_custom_url:
        try:
            port = parsed.port
        except ValueError as error:
            raise ValueError(f"Installer URL has an invalid port: {url!r}") from error
        expected_prefix = f"/{repository.lower()}/releases/download/"
        if (
            (parsed.hostname or "").lower() != "github.com"
            or port not in (None, 443)
            or not parsed.path.lower().startswith(expected_prefix)
        ):
            raise ValueError(
                f"Installer URL must belong to https://github.com/{repository}/releases/download/ "
                "(pass --allow-custom-url to override)."
            )
    return cleaned


def validate_release_date(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        return ""
    if not _DATE_RE.fullmatch(cleaned):
        raise ValueError("Release date must use YYYY-MM-DD format.")
    try:
        datetime.date.fromisoformat(cleaned)
    except ValueError as error:
        raise ValueError(f"Release date is not a valid calendar date: {cleaned!r}") from error
    return cleaned


def validate_sha256(value: str) -> str:
    cleaned = value.strip()
    if not _SHA256_RE.fullmatch(cleaned):
        raise ValueError("Installer SHA-256 must be a 64-character hexadecimal string.")
    return cleaned.upper()


def resolve_sha256(
    *,
    installer_path: Path | None = None,
    checksum_file: Path | None = None,
    sha256: str = "",
    version: str,
) -> str:
    provided = sum(bool(item) for item in (installer_path, checksum_file, sha256))
    if provided != 1:
        raise ValueError("Specify exactly one of --installer, --checksum-file, or --sha256.")
    if installer_path is not None:
        resolved = Path(installer_path)
        if not resolved.is_file():
            raise FileNotFoundError(f"Installer file not found: {resolved}")
        with open(resolved, "rb") as handle:
            if handle.read(2) != b"MZ":
                raise ValueError(f"{resolved} is not a Windows executable (missing MZ header).")
        return sha256_file(resolved).upper()
    if checksum_file is not None:
        resolved_chk = Path(checksum_file)
        if not resolved_chk.is_file():
            raise FileNotFoundError(f"Checksum file not found: {resolved_chk}")
        expected_name = default_installer_filename(version)
        digest = app_updater.parse_update_checksum(
            resolved_chk.read_text(encoding="ascii"),
            expected_name,
        )
        return digest.upper()
    return validate_sha256(sha256)


def manifest_directory_for(output_dir: Path, version: str, *, flat: bool = False) -> Path:
    if flat:
        return Path(output_dir)
    publisher, package = PACKAGE_IDENTIFIER.split(".", 1)
    first_letter = publisher[0].lower()
    return Path(output_dir) / "manifests" / first_letter / publisher / package / version


def render_template(template_text: str, replacements: dict[str, str]) -> str:
    rendered = template_text
    for placeholder, value in replacements.items():
        rendered = rendered.replace(placeholder, value)
    leftover = re.findall(r"\{\{[A-Z0-9_]+\}\}", rendered)
    if leftover:
        raise ValueError(f"Unreplaced template placeholder(s): {', '.join(sorted(set(leftover)))}")
    return rendered


def generate_manifests(
    *,
    version: str | None = None,
    installer_path: Path | None = None,
    checksum_file: Path | None = None,
    sha256: str = "",
    installer_url: str = "",
    release_date: str = "",
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    template_dir: Path = TEMPLATE_DIR,
    flat: bool = False,
    clean: bool = False,
    allow_custom_url: bool = False,
) -> Path:
    resolved_version = str(version or app.APP_VERSION).strip().removeprefix("v")
    app_updater.parse_release_version(resolved_version)

    resolved_sha = resolve_sha256(
        installer_path=installer_path,
        checksum_file=checksum_file,
        sha256=sha256,
        version=resolved_version,
    )
    resolved_url = validate_installer_url(
        installer_url or default_installer_url(resolved_version),
        allow_custom_url=allow_custom_url,
    )
    release_notes_url = default_release_notes_url(resolved_version)

    cleaned_date = validate_release_date(release_date)
    release_date_line = f"ReleaseDate: {cleaned_date}\n" if cleaned_date else ""

    target_dir = manifest_directory_for(Path(output_dir), resolved_version, flat=flat)
    if target_dir.exists() and any(target_dir.iterdir()):
        if not clean:
            raise FileExistsError(f"{target_dir} is not empty; pass --clean to replace it.")
        shutil.rmtree(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    replacements = {
        "{{PACKAGE_IDENTIFIER}}": PACKAGE_IDENTIFIER,
        "{{VERSION}}": resolved_version,
        "{{INSTALLER_URL}}": resolved_url,
        "{{INSTALLER_SHA256}}": resolved_sha,
        "{{RELEASE_NOTES_URL}}": release_notes_url,
        "{{RELEASE_DATE_LINE}}": release_date_line,
    }

    for filename in TEMPLATE_FILES:
        source_file = Path(template_dir) / filename
        if not source_file.is_file():
            raise FileNotFoundError(f"Winget manifest template not found: {source_file}")
        rendered = render_template(source_file.read_text(encoding="utf-8"), replacements)
        (target_dir / filename).write_text(rendered, encoding="utf-8", newline="\n")

    return target_dir


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate Winget 1.6.0 manifests for VietSub Studio.")
    parser.add_argument("--version", default=None, help="Release version (defaults to app.APP_VERSION).")
    parser.add_argument("--installer", default="", help="Path to VietSub-Studio-Setup-vX.Y.Z.exe.")
    parser.add_argument("--checksum-file", default="", help="Path to .exe.sha256.txt checksum file.")
    parser.add_argument("--sha256", default="", help="Explicit 64-char hex SHA-256 of the Setup EXE.")
    parser.add_argument("--installer-url", default="", help="Override GitHub release download URL.")
    parser.add_argument("--allow-custom-url", action="store_true", help="Allow an HTTPS installer URL outside GitHub.")
    parser.add_argument("--release-date", default="", help="Optional release date (YYYY-MM-DD).")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT_DIR), help="Output root directory.")
    parser.add_argument("--flat", action="store_true", help="Write YAML files directly into --output.")
    parser.add_argument("--clean", action="store_true", help="Replace a non-empty target directory.")
    args = parser.parse_args(argv)

    target_dir = generate_manifests(
        version=args.version,
        installer_path=Path(args.installer) if args.installer else None,
        checksum_file=Path(args.checksum_file) if args.checksum_file else None,
        sha256=args.sha256,
        installer_url=args.installer_url,
        release_date=args.release_date,
        output_dir=Path(args.output),
        flat=args.flat,
        clean=args.clean,
        allow_custom_url=args.allow_custom_url,
    )
    print(f"Winget manifests written to: {target_dir}")
    for filename in TEMPLATE_FILES:
        print(f"  - {filename}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
