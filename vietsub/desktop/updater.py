"""Verified auto-updater with SHA-256 and fail-closed Ed25519 signature checks."""

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import uuid
import zipfile
from urllib.parse import unquote, urlparse

GITHUB_REPOSITORY = "qvinh8726/VietSub-Studio"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPOSITORY}/releases/latest"
RELEASES_API = f"https://api.github.com/repos/{GITHUB_REPOSITORY}/releases?per_page=20"
LATEST_RELEASE_URL = f"https://github.com/{GITHUB_REPOSITORY}/releases/latest"
UPDATE_CACHE_TTL_SECONDS = 15 * 60
UPDATE_DOWNLOAD_MAX_BYTES = 512 * 1024 * 1024
UPDATE_SIGNATURE_MAX_BYTES = 4096
# Every portable build since v1.3.0 extracts exactly this member from the release ZIP.
UPDATE_ZIP_EXE_MEMBER = "VietSub Studio/VietSub Studio.exe"

INSTALL_MODE_SOURCE = "source"
INSTALL_MODE_PORTABLE = "portable"
INSTALL_MODE_INSTALLER = "installer"
INSTALL_MODE_ONEDIR = "onedir"
AUTO_UPDATE_INSTALL_MODES = frozenset({INSTALL_MODE_PORTABLE, INSTALL_MODE_INSTALLER})
INSTALLER_MARKER_FILENAME = ".vietsub-installer"
_UNINSTALLER_EXE_RE = re.compile(r"^unins\d{3}\.exe$", re.IGNORECASE)
INSTALLER_UPDATE_ARGS = (
    "/SP-",
    "/SILENT",
    "/SUPPRESSMSGBOXES",
    "/CLOSEAPPLICATIONS",
    "/RESTARTAPPLICATIONS",
    "/NORESTART",
)

SIGNATURE_FORMAT_VERSION = "vietsub-ed25519-v1"
SIGNATURE_DOMAIN = "vietsub-studio-release-v1"
ED25519_SPKI_PREFIX = bytes.fromhex("302a300506032b6570032100")

# Fail-closed embedded Ed25519 public keys: {key_id_16_hex: raw_32_byte_pubkey_64_hex}.
# Private signing keys are kept strictly offline outside the repository (see RELEASING.md).
RELEASE_PUBLIC_KEYS: dict[str, str] = {
    "47fad5684b02ccba": "ca51ad92d04672005001134d046af2769ba505b0a811b7e36b408aae01ff1017",
}


def _prerelease_tokens(prerelease):
    if not prerelease:
        return ()
    tokens = []
    for part in prerelease.split("."):
        if not part:
            raise ValueError("Phiên bản release không đúng định dạng.")
        tokens.append((0, int(part)) if part.isdigit() else (1, part.lower()))
    return tuple(tokens)


class ReleaseVersion(tuple):
    """Semantic version 3-tuple whose comparisons preserve SemVer pre-release order."""

    def __new__(cls, major, minor, patch, prerelease=()):
        instance = super().__new__(cls, (major, minor, patch))
        instance.prerelease = tuple(prerelease)
        return instance

    def _sort_key(self):
        return (tuple(self), 1 if not self.prerelease else 0, self.prerelease)

    @staticmethod
    def _other_key(other):
        if isinstance(other, ReleaseVersion):
            return other._sort_key()
        if isinstance(other, tuple) and len(other) == 3:
            return (other, 1, ())
        return None

    def __eq__(self, other):
        key = self._other_key(other)
        return self._sort_key() == key if key is not None else NotImplemented

    def __ne__(self, other):
        eq = self.__eq__(other)
        return NotImplemented if eq is NotImplemented else not eq

    def __lt__(self, other):
        key = self._other_key(other)
        return self._sort_key() < key if key is not None else NotImplemented

    def __le__(self, other):
        key = self._other_key(other)
        return self._sort_key() <= key if key is not None else NotImplemented

    def __gt__(self, other):
        key = self._other_key(other)
        return self._sort_key() > key if key is not None else NotImplemented

    def __ge__(self, other):
        key = self._other_key(other)
        return self._sort_key() >= key if key is not None else NotImplemented

    def __hash__(self):
        return hash(self._sort_key())


def parse_release_version(value: object) -> ReleaseVersion:
    if not isinstance(value, str):
        raise ValueError("Phiên bản release không hợp lệ.")
    match = re.fullmatch(
        r"v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?",
        value.strip(),
    )
    if not match:
        raise ValueError("Phiên bản release không đúng định dạng.")
    major, minor, patch = (int(part) for part in match.groups()[:3])
    prerelease = _prerelease_tokens(match.group(4))
    return ReleaseVersion(major, minor, patch, prerelease)


def is_newer_release(latest_version, current_version):
    return parse_release_version(latest_version) > parse_release_version(current_version)


def _has_path_traversal(path):
    current = str(path or "")
    for _ in range(8):
        lowered = current.lower()
        if ".." in current or "\\" in current or "%2e" in lowered or "%2f" in lowered or "%5c" in lowered:
            return True
        if any(segment in (".", "..") for segment in current.split("/")):
            return True
        decoded = unquote(current)
        if decoded == current:
            return False
        current = decoded
    return True


def _verify_https_url(url, message):
    parsed = urlparse(str(url or ""))
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        raise RuntimeError(message)
    return str(url)


def _verify_https_response(response, request_url, message="Kết nối tải bản cập nhật phải giữ HTTPS sau chuyển hướng."):
    geturl = getattr(response, "geturl", None)
    final_url = geturl() if callable(geturl) else getattr(response, "url", None)
    if final_url:
        _verify_https_url(final_url, message)
    elif request_url:
        _verify_https_url(request_url, message)


class _HttpsOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _verify_https_url(newurl, "Kết nối tải bản cập nhật phải giữ HTTPS sau chuyển hướng.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_HTTPS_OPENER = urllib.request.build_opener(_HttpsOnlyRedirectHandler)


def _open_https_request(req, *, timeout, urlopen):
    _verify_https_url(req.full_url, "URL bản cập nhật bắt buộc phải dùng HTTPS.")
    opener = _HTTPS_OPENER.open if urlopen is urllib.request.urlopen else urlopen
    return opener(req, timeout=timeout)


def _is_official_github_https(parsed):
    if parsed.scheme != "https" or parsed.username is not None or parsed.password is not None:
        return False
    if (parsed.hostname or "").lower() != "github.com":
        return False
    try:
        port = parsed.port
    except ValueError:
        return False
    return port in (None, 443)


def validate_release_url(value, repository=GITHUB_REPOSITORY):
    parsed = urlparse(value or "")
    expected_prefix = f"/{repository.lower()}/releases/"
    if not _is_official_github_https(parsed):
        raise ValueError("Link cập nhật không thuộc GitHub chính thức.")
    if _has_path_traversal(parsed.path) or not parsed.path.lower().startswith(expected_prefix):
        raise ValueError("Link cập nhật không thuộc repository chính thức.")
    return value


def _strip_version_prefix(value):
    stripped = str(value or "").strip().removeprefix("v")
    if stripped.startswith(("v", "V")):
        raise ValueError("Phiên bản release không đúng định dạng.")
    return stripped


def validate_release_download_url(value, version, repository=GITHUB_REPOSITORY):
    parsed = urlparse(value or "")
    normalized_version = _strip_version_prefix(version).lower()
    if not normalized_version:
        raise ValueError("Phiên bản release không hợp lệ.")
    expected_prefix = f"/{repository.lower()}/releases/download/v{normalized_version}/"
    if not _is_official_github_https(parsed):
        raise ValueError("File cập nhật không thuộc GitHub chính thức.")
    if _has_path_traversal(parsed.path) or not parsed.path.lower().startswith(expected_prefix):
        raise ValueError("File cập nhật không thuộc đúng release chính thức.")
    return value


def release_asset_names(version):
    base_name = f"VietSub-Studio-Portable-v{version}.zip"
    return base_name, f"{base_name}.sha256.txt"


def release_signature_name(version):
    zip_name, _ = release_asset_names(version)
    return f"{zip_name}.sig"


def signed_release_asset_names(version):
    zip_name, checksum_name = release_asset_names(version)
    return zip_name, checksum_name, f"{zip_name}.sig"


def installer_asset_names(version):
    normalized = _strip_version_prefix(version)
    parse_release_version(normalized)
    base_name = f"VietSub-Studio-Setup-v{normalized}.exe"
    return base_name, f"{base_name}.sha256.txt"


def installer_signature_name(version):
    exe_name, _ = installer_asset_names(version)
    return f"{exe_name}.sig"


def signed_installer_asset_names(version):
    exe_name, checksum_name = installer_asset_names(version)
    return exe_name, checksum_name, f"{exe_name}.sig"


def signed_update_asset_names(version, install_mode=INSTALL_MODE_PORTABLE):
    if install_mode == INSTALL_MODE_INSTALLER:
        return signed_installer_asset_names(version)
    if install_mode == INSTALL_MODE_PORTABLE:
        return signed_release_asset_names(version)
    raise ValueError(f"Chế độ cài đặt không hỗ trợ tự cập nhật: {install_mode}")


def _has_installer_footprint(executable_dir):
    if not executable_dir or not os.path.isdir(executable_dir):
        return False
    if os.path.isfile(os.path.join(executable_dir, INSTALLER_MARKER_FILENAME)):
        return True
    try:
        for entry in os.listdir(executable_dir):
            if _UNINSTALLER_EXE_RE.fullmatch(entry) and os.path.isfile(os.path.join(executable_dir, entry)):
                return True
    except OSError:
        return False
    return False


def detect_install_mode(*, is_frozen=None, executable_path=None, platform_name=None):
    """Classify the running app as source, installer (Inno Setup), onedir, or portable."""
    resolved_platform = os.name if platform_name is None else platform_name
    resolved_frozen = bool(getattr(sys, "frozen", False)) if is_frozen is None else bool(is_frozen)
    if resolved_platform != "nt" or not resolved_frozen:
        return INSTALL_MODE_SOURCE
    exe_path = sys.executable if executable_path is None else executable_path
    if not exe_path:
        return INSTALL_MODE_SOURCE
    executable_dir = os.path.dirname(os.path.abspath(str(exe_path)))
    if _has_installer_footprint(executable_dir):
        return INSTALL_MODE_INSTALLER
    if os.path.isdir(os.path.join(executable_dir, "_internal")):
        return INSTALL_MODE_ONEDIR
    return INSTALL_MODE_PORTABLE


def _resolve_install_mode(install_mode):
    if install_mode is None:
        return detect_install_mode()
    if callable(install_mode):
        return str(install_mode())
    return str(install_mode)


def build_installer_update_command(installer_path):
    raw_path = str(installer_path or "").strip()
    if not raw_path:
        raise ValueError("Đường dẫn bộ cài đặt cập nhật không hợp lệ.")
    return [os.path.abspath(raw_path), *INSTALLER_UPDATE_ARGS]


def public_key_id(raw_public_bytes):
    if not isinstance(raw_public_bytes, (bytes, bytearray)) or len(raw_public_bytes) != 32:
        raise ValueError("Public key Ed25519 phải dài đúng 32 bytes.")
    return hashlib.sha256(bytes(raw_public_bytes)).hexdigest()[:16]


def canonical_release_message(version, asset_name, asset_sha256):
    normalized_version = _strip_version_prefix(version)
    parse_release_version(normalized_version)
    raw_name = str(asset_name or "").strip()
    normalized_asset = os.path.basename(raw_name)
    if (
        not normalized_asset
        or normalized_asset != raw_name
        or "/" in raw_name
        or "\\" in raw_name
        or ".." in raw_name
        or any(ord(ch) < 32 or ord(ch) > 126 for ch in raw_name)
    ):
        raise ValueError("Tên file phát hành khi ký không hợp lệ.")
    digest_hex = str(asset_sha256 or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", digest_hex):
        raise ValueError("SHA-256 của file phát hành không hợp lệ.")
    return f"{SIGNATURE_DOMAIN}\n{normalized_version}\n{normalized_asset}\nsha256:{digest_hex}\n".encode("ascii")


def format_signature_text(key_id, signature_bytes):
    if not isinstance(key_id, str) or not re.fullmatch(r"[0-9a-f]{16}", key_id):
        raise ValueError("Key ID chữ ký Ed25519 không hợp lệ.")
    if not isinstance(signature_bytes, (bytes, bytearray)) or len(signature_bytes) != 64:
        raise ValueError("Chữ ký Ed25519 phải dài đúng 64 bytes.")
    sig_b64 = base64.b64encode(bytes(signature_bytes)).decode("ascii")
    return f"{SIGNATURE_FORMAT_VERSION} {key_id} {sig_b64}\n"


def parse_update_signature(text):
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    if len(lines) != 1:
        raise ValueError("File chữ ký Ed25519 của release không hợp lệ.")
    parts = lines[0].split()
    if len(parts) != 3:
        raise ValueError("File chữ ký Ed25519 của release không đúng định dạng.")
    scheme, key_id, sig_b64 = parts
    if scheme != SIGNATURE_FORMAT_VERSION:
        raise ValueError("Phiên bản chữ ký Ed25519 không được hỗ trợ.")
    if not re.fullmatch(r"[0-9a-f]{16}", key_id):
        raise ValueError("Key ID trong file chữ ký không hợp lệ.")
    try:
        signature_bytes = base64.b64decode(sig_b64.encode("ascii"), validate=True)
    except (ValueError, UnicodeEncodeError) as error:
        raise ValueError("Dữ liệu chữ ký Ed25519 không đúng base64.") from error
    if len(signature_bytes) != 64:
        raise ValueError("Chữ ký Ed25519 phải dài đúng 64 bytes.")
    return key_id, signature_bytes


def _import_ed25519_public_key(raw_bytes):
    from Cryptodome.PublicKey import ECC

    if not isinstance(raw_bytes, (bytes, bytearray)) or len(raw_bytes) != 32:
        raise ValueError("Public key Ed25519 phải dài đúng 32 bytes.")
    raw = bytes(raw_bytes)
    if not any(raw) or len(set(raw)) <= 1:
        raise ValueError("Public key placeholder không được phép.")
    key = ECC.import_key(ED25519_SPKI_PREFIX + raw)
    if getattr(key, "curve", None) != "Ed25519":
        raise ValueError("Khóa không thuộc đường cong Ed25519.")
    return key


def load_trusted_public_keys(public_keys=None):
    """Load and validate embedded Ed25519 public keys (fail-closed, never env-overridable)."""
    source = RELEASE_PUBLIC_KEYS if public_keys is None else public_keys
    if not isinstance(source, dict) or not source:
        raise RuntimeError(
            "Khóa công khai Ed25519 xác thực bản cập nhật chưa được cấu hình; đã chặn tự cài đặt."
        )
    loaded = {}
    for key_id, hex_value in source.items():
        if not isinstance(key_id, str) or not re.fullmatch(r"[0-9a-f]{16}", key_id):
            raise RuntimeError("Khóa công khai xác thực bản cập nhật không hợp lệ.")
        if not isinstance(hex_value, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", hex_value.strip()):
            raise RuntimeError("Khóa công khai xác thực bản cập nhật không hợp lệ.")
        try:
            raw = bytes.fromhex(hex_value.strip())
            if public_key_id(raw) != key_id:
                raise ValueError("Key ID mismatch")
            loaded[key_id] = _import_ed25519_public_key(raw)
        except Exception as error:
            raise RuntimeError("Khóa công khai xác thực bản cập nhật không hợp lệ.") from error
    if not loaded:
        raise RuntimeError(
            "Khóa công khai Ed25519 xác thực bản cập nhật chưa được cấu hình; đã chặn tự cài đặt."
        )
    return loaded


def has_valid_public_keys(public_keys=None):
    try:
        return bool(load_trusted_public_keys(public_keys))
    except RuntimeError:
        return False


def verify_release_signature(version, asset_name, asset_sha256, signature_text, *, public_keys=None):
    """Verify Ed25519 release signature over the canonical domain-separated release message."""
    from Cryptodome.Signature import eddsa

    trusted = load_trusted_public_keys(public_keys)
    try:
        key_id, signature_bytes = parse_update_signature(signature_text)
        message = canonical_release_message(version, asset_name, asset_sha256)
    except ValueError as error:
        raise RuntimeError(f"Chữ ký bản cập nhật không hợp lệ: {error}") from error
    key = trusted.get(key_id)
    if key is None:
        raise RuntimeError("Chữ ký bản cập nhật dùng khóa không nằm trong danh sách tin cậy.")
    try:
        eddsa.new(key, "rfc8032").verify(message, signature_bytes)
    except (ValueError, TypeError) as error:
        raise RuntimeError("Xác thực chữ ký Ed25519 thất bại; gói cập nhật không đáng tin cậy.") from error
    return key_id


def select_latest_release(releases, *, include_prereleases=False):
    """Pick the highest SemVer release from a GitHub releases list, skipping drafts."""
    items = releases if isinstance(releases, list) else None
    if items is None:
        raise RuntimeError("Dữ liệu release từ GitHub không hợp lệ.")
    best_version = None
    best_payload = None
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("draft"):
            continue
        try:
            raw_tag = _strip_version_prefix(item.get("tag_name", ""))
            if not raw_tag:
                continue
            parsed = parse_release_version(raw_tag)
        except ValueError:
            continue
        is_prerelease = bool(item.get("prerelease") or parsed.prerelease)
        if is_prerelease and not include_prereleases:
            continue
        if best_version is None or parsed > best_version:
            best_version = parsed
            best_payload = item
    if best_payload is None:
        raise RuntimeError("Không tìm thấy bản phát hành hợp lệ trên GitHub.")
    return best_payload


def fetch_latest_release_payload(
    *,
    current_version,
    include_prereleases=False,
    api_url=None,
    urlopen=urllib.request.urlopen,
):
    resolved_url = api_url or (RELEASES_API if include_prereleases else LATEST_RELEASE_API)
    req = urllib.request.Request(
        resolved_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"VietSub-Studio/{current_version}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with _open_https_request(req, timeout=10, urlopen=urlopen) as response:
            _verify_https_response(response, resolved_url)
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RuntimeError("Không thể kiểm tra bản cập nhật từ GitHub.") from error
    if include_prereleases:
        if isinstance(payload, list):
            return select_latest_release(payload, include_prereleases=True)
        if not isinstance(payload, dict) or payload.get("draft"):
            raise RuntimeError("Dữ liệu release từ GitHub không hợp lệ.")
        try:
            raw_tag = _strip_version_prefix(payload.get("tag_name", ""))
            parse_release_version(raw_tag)
        except ValueError as error:
            raise RuntimeError("Dữ liệu release từ GitHub không hợp lệ.") from error
        return payload
    if not isinstance(payload, dict) or payload.get("draft"):
        raise RuntimeError("Dữ liệu release từ GitHub không hợp lệ.")
    try:
        raw_tag = _strip_version_prefix(payload.get("tag_name", ""))
        parsed_version = parse_release_version(raw_tag)
    except ValueError as error:
        raise RuntimeError("Dữ liệu release từ GitHub không hợp lệ.") from error
    if payload.get("prerelease") or parsed_version.prerelease:
        raise RuntimeError("Kênh ổn định không chấp nhận bản phát hành thử nghiệm (pre-release).")
    return payload


def select_update_assets(
    payload,
    version,
    *,
    require_signature=True,
    repository=GITHUB_REPOSITORY,
    install_mode=INSTALL_MODE_PORTABLE,
):
    asset_name, checksum_name, sig_name = signed_update_asset_names(version, install_mode=install_mode)
    assets = {
        str(item.get("name", "")): item
        for item in payload.get("assets", [])
        if isinstance(item, dict)
    }
    primary_asset = assets.get(asset_name)
    checksum_asset = assets.get(checksum_name)
    if not primary_asset or not checksum_asset:
        if install_mode == INSTALL_MODE_INSTALLER:
            raise RuntimeError("Release mới chưa có đủ file Setup EXE và checksum để tự cập nhật.")
        raise RuntimeError("Release mới chưa có đủ file ZIP và checksum để tự cập nhật.")
    validate_release_download_url(primary_asset.get("browser_download_url"), version, repository=repository)
    validate_release_download_url(checksum_asset.get("browser_download_url"), version, repository=repository)
    if not require_signature:
        return primary_asset, checksum_asset
    sig_asset = assets.get(sig_name)
    if not sig_asset:
        suffix = ".exe.sig" if install_mode == INSTALL_MODE_INSTALLER else ".zip.sig"
        raise RuntimeError(f"Release mới thiếu tệp chữ ký Ed25519 ({suffix}) bắt buộc để tự cập nhật.")
    validate_release_download_url(sig_asset.get("browser_download_url"), version, repository=repository)
    return primary_asset, checksum_asset, sig_asset


def get_update_status(
    *,
    force=False,
    cache,
    cache_lock,
    current_version,
    fetch_payload,
    supports_update,
    public_keys=None,
    include_prereleases=False,
    install_mode=None,
):
    now = __import__("time").time()
    want_prereleases = bool(include_prereleases)
    detected_mode = _resolve_install_mode(install_mode)
    with cache_lock:
        cached = cache.get("status")
        cached_prereleases = bool(cache.get("include_prereleases", False))
        cached_mode = cache.get("install_mode")
        checked_at = cache.get("checked_at", 0.0)
        if (
            cached
            and not force
            and cached_prereleases == want_prereleases
            and (cached_mode is None or cached_mode == detected_mode)
            and now - (0.0 if checked_at is None else checked_at) < UPDATE_CACHE_TTL_SECONDS
        ):
            return dict(cached)

        payload = fetch_payload()
        if not isinstance(payload, dict) or payload.get("draft"):
            raise RuntimeError("Dữ liệu release từ GitHub không hợp lệ.")
        latest_version = _strip_version_prefix(payload.get("tag_name", ""))
        parsed_version = parse_release_version(latest_version)
        is_prerelease = bool(payload.get("prerelease") or parsed_version.prerelease)
        if is_prerelease and not want_prereleases:
            raise RuntimeError("Kênh ổn định không chấp nhận bản phát hành thử nghiệm (pre-release).")
        release_url = validate_release_url(payload.get("html_url") or LATEST_RELEASE_URL)
        can_auto_update = bool(supports_update())
        asset_mode = (
            detected_mode
            if detected_mode in AUTO_UPDATE_INSTALL_MODES
            else (INSTALL_MODE_PORTABLE if can_auto_update else None)
        )
        if asset_mode is not None:
            try:
                select_update_assets(
                    payload,
                    latest_version,
                    require_signature=True,
                    install_mode=asset_mode,
                )
                install_assets_available = has_valid_public_keys(public_keys)
            except (RuntimeError, ValueError):
                install_assets_available = False
        else:
            install_assets_available = False
        status = {
            "current_version": current_version,
            "latest_version": latest_version,
            "update_available": is_newer_release(latest_version, current_version),
            "release_name": str(payload.get("name") or f"VietSub Studio v{latest_version}"),
            "release_url": release_url,
            "automatic_update_supported": bool(can_auto_update and install_assets_available),
            "install_mode": detected_mode,
            "is_prerelease": is_prerelease,
            "channel": "beta" if want_prereleases else "stable",
        }
        cache.update({
            "checked_at": now,
            "status": status,
            "include_prereleases": want_prereleases,
            "install_mode": detected_mode,
        })
        return dict(status)


def parse_update_checksum(text: object, expected_filename: str) -> str:
    for line in str(text or "").splitlines():
        match = re.fullmatch(r"\s*([0-9A-Fa-f]{64})\s+\*?(.+?)\s*", line)
        if match and match.group(2) == expected_filename:
            return match.group(1).lower()
    raise ValueError("File checksum của release không hợp lệ.")


def find_update_executable_member(archive):
    members = {
        item.filename.replace("\\", "/"): item
        for item in archive.infolist()
        if not item.is_dir()
    }
    member = members.get(UPDATE_ZIP_EXE_MEMBER)
    if member is None or member.file_size <= 0:
        raise RuntimeError("ZIP cập nhật không chứa đúng file VietSub Studio.exe.")
    if member.file_size > UPDATE_DOWNLOAD_MAX_BYTES:
        raise RuntimeError("File EXE cập nhật vượt quá kích thước cho phép.")
    return member


def download_release_asset(url, destination, max_bytes, *, current_version="0.0.0", urlopen=urllib.request.urlopen):
    request_headers = {
        "Accept": "application/octet-stream",
        "User-Agent": f"VietSub-Studio/{current_version}",
    }
    digest = hashlib.sha256()
    total_bytes = 0
    req = urllib.request.Request(url, headers=request_headers)
    try:
        with _open_https_request(req, timeout=30, urlopen=urlopen) as response:
            _verify_https_response(response, url)
            with open(destination, "wb") as output:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > max_bytes:
                        raise RuntimeError("File cập nhật vượt quá kích thước cho phép.")
                    digest.update(chunk)
                    output.write(chunk)
    except OSError as error:
        raise RuntimeError("Không thể tải file cập nhật từ GitHub.") from error
    return digest.hexdigest(), total_bytes


def _download_and_verify_release_asset(
    payload,
    latest_version,
    install_mode,
    update_dir,
    *,
    download_asset,
    public_keys=None,
):
    trusted_keys = load_trusted_public_keys(public_keys)
    primary_asset, checksum_asset, sig_asset = select_update_assets(
        payload,
        latest_version,
        require_signature=True,
        install_mode=install_mode,
    )
    asset_name, checksum_name, sig_name = signed_update_asset_names(
        latest_version, install_mode=install_mode
    )

    checksum_path = os.path.join(update_dir, checksum_name)
    download_asset(
        checksum_asset["browser_download_url"],
        checksum_path,
        1024 * 1024,
    )
    with open(checksum_path, "r", encoding="utf-8-sig") as checksum_file:
        expected_hash = parse_update_checksum(checksum_file.read(), asset_name)

    sig_path = os.path.join(update_dir, sig_name)
    download_asset(
        sig_asset["browser_download_url"],
        sig_path,
        UPDATE_SIGNATURE_MAX_BYTES,
    )
    with open(sig_path, "r", encoding="utf-8-sig") as sig_file:
        signature_text = sig_file.read(UPDATE_SIGNATURE_MAX_BYTES + 1)
    try:
        key_id, _ = parse_update_signature(signature_text)
    except ValueError as error:
        raise RuntimeError(f"Chữ ký bản cập nhật không hợp lệ: {error}") from error
    if key_id not in trusted_keys:
        raise RuntimeError("Chữ ký bản cập nhật dùng khóa không nằm trong danh sách tin cậy.")

    asset_path = os.path.join(update_dir, asset_name)
    downloaded_hash, downloaded_size = download_asset(
        primary_asset["browser_download_url"],
        asset_path,
        UPDATE_DOWNLOAD_MAX_BYTES,
    )
    if downloaded_hash.lower() != expected_hash:
        label = "bộ cài đặt Setup" if install_mode == INSTALL_MODE_INSTALLER else "ZIP"
        raise RuntimeError(f"Checksum {label} cập nhật không khớp; đã huỷ cài đặt.")
    api_digest = str(primary_asset.get("digest") or "").lower()
    if api_digest and api_digest != f"sha256:{downloaded_hash.lower()}":
        raise RuntimeError("Digest GitHub của file cập nhật không khớp.")
    declared_size = int(primary_asset.get("size") or 0)
    if declared_size and downloaded_size != declared_size:
        raise RuntimeError("Kích thước file cập nhật không khớp với GitHub.")

    verify_release_signature(
        latest_version,
        asset_name,
        downloaded_hash,
        signature_text,
        public_keys=public_keys,
    )
    return asset_path


def _stage_portable_update(zip_path, update_dir, current_executable, latest_version):
    extracted_exe = os.path.join(update_dir, "VietSub Studio.exe")
    try:
        with zipfile.ZipFile(zip_path) as archive:
            member = find_update_executable_member(archive)
            exe_digest = hashlib.sha256()
            with archive.open(member) as source, open(extracted_exe, "wb") as destination:
                while True:
                    chunk = source.read(1024 * 1024)
                    if not chunk:
                        break
                    exe_digest.update(chunk)
                    destination.write(chunk)
            names = {item.filename.replace("\\", "/") for item in archive.infolist() if not item.is_dir()}
            if "VietSub Studio/SHA256.txt" in names:
                inner_text = archive.read("VietSub Studio/SHA256.txt").decode("ascii")
                if parse_update_checksum(inner_text, "VietSub Studio.exe") != exe_digest.hexdigest():
                    raise RuntimeError("SHA256 của file EXE bên trong ZIP không khớp.")
    except (OSError, UnicodeDecodeError, ValueError, zipfile.BadZipFile) as error:
        if isinstance(error, RuntimeError):
            raise
        raise RuntimeError("Không thể đọc ZIP cập nhật đã tải.") from error

    with open(extracted_exe, "rb") as executable_file:
        if executable_file.read(2) != b"MZ":
            raise RuntimeError("File EXE cập nhật không hợp lệ.")

    target_path = os.path.abspath(current_executable)
    if not os.path.isfile(target_path):
        raise FileNotFoundError("Không tìm thấy file VietSub Studio.exe hiện tại.")
    staged_path = os.path.join(
        os.path.dirname(target_path),
        f".VietSub Studio.update-{uuid.uuid4().hex}.exe",
    )
    shutil.copy2(extracted_exe, staged_path)
    return {
        "install_mode": INSTALL_MODE_PORTABLE,
        "version": latest_version,
        "target_path": target_path,
        "staged_path": staged_path,
        "update_dir": update_dir,
    }


def _stage_installer_update(installer_path, update_dir, current_executable, latest_version):
    if not os.path.isfile(installer_path) or os.path.getsize(installer_path) <= 0:
        raise RuntimeError("File cài đặt cập nhật không tồn tại hoặc bị rỗng.")
    with open(installer_path, "rb") as executable_file:
        if executable_file.read(2) != b"MZ":
            raise RuntimeError("File Setup cập nhật không hợp lệ (thiếu header MZ).")

    target_path = os.path.abspath(current_executable)
    if not os.path.isfile(target_path):
        raise FileNotFoundError("Không tìm thấy file VietSub Studio.exe hiện tại.")
    resolved_installer = os.path.abspath(installer_path)
    return {
        "install_mode": INSTALL_MODE_INSTALLER,
        "version": latest_version,
        "target_path": target_path,
        "staged_path": resolved_installer,
        "installer_path": resolved_installer,
        "installer_command": build_installer_update_command(resolved_installer),
        "update_dir": update_dir,
    }


def prepare_update_executable(
    payload,
    *,
    current_version,
    supports_update,
    current_executable,
    download_asset,
    public_keys=None,
    include_prereleases=True,
    install_mode=None,
):
    if not supports_update():
        raise RuntimeError("Tự cập nhật tại chỗ chỉ hỗ trợ bản portable hoặc bản cài đặt Windows Setup.")
    if not isinstance(payload, dict) or payload.get("draft"):
        raise RuntimeError("Dữ liệu release từ GitHub không hợp lệ.")

    latest_version = _strip_version_prefix(payload.get("tag_name", ""))
    parsed_version = parse_release_version(latest_version)
    if not include_prereleases and (payload.get("prerelease") or parsed_version.prerelease):
        raise RuntimeError("Kênh ổn định không chấp nhận bản phát hành thử nghiệm (pre-release).")
    if not is_newer_release(latest_version, current_version):
        raise RuntimeError("Bạn đang dùng phiên bản mới nhất.")

    resolved_mode = _resolve_install_mode(install_mode)
    if resolved_mode not in AUTO_UPDATE_INSTALL_MODES:
        resolved_mode = INSTALL_MODE_PORTABLE

    update_dir = tempfile.mkdtemp(prefix="VietSub-Studio-update-")
    staged_path = ""
    try:
        verified_asset_path = _download_and_verify_release_asset(
            payload,
            latest_version,
            resolved_mode,
            update_dir,
            download_asset=download_asset,
            public_keys=public_keys,
        )
        if resolved_mode == INSTALL_MODE_INSTALLER:
            package = _stage_installer_update(
                verified_asset_path, update_dir, current_executable, latest_version
            )
            staged_path = package["staged_path"]
            return package
        package = _stage_portable_update(
            verified_asset_path, update_dir, current_executable, latest_version
        )
        staged_path = package["staged_path"]
        return package
    except Exception:
        if staged_path and os.path.exists(staged_path):
            try:
                os.remove(staged_path)
            except OSError:
                pass
        shutil.rmtree(update_dir, ignore_errors=True)
        raise


def _build_clean_helper_env():
    # PyInstaller >= 6.9 treats a process started from the same one-file executable
    # as a worker that reuses the parent's unpacked files. The updated app must
    # outlive this process, so it needs a fresh bootloader environment.
    helper_env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith("_PYI_") and key.upper() != "_MEIPASS2"
    }
    helper_env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return helper_env


def _launch_installer_update_helper(
    update_package,
    helper_env,
    *,
    popen=subprocess.Popen,
    powershell_exe="powershell.exe",
):
    installer_path = str(
        update_package.get("installer_path") or update_package.get("staged_path") or ""
    ).strip()
    if not installer_path:
        raise ValueError("Thiếu đường dẫn file bộ cài đặt đã xác thực.")
    helper_env.update({
        "VIETSUB_UPDATE_PID": str(os.getpid()),
        "VIETSUB_UPDATE_TARGET": update_package["target_path"],
        "VIETSUB_UPDATE_INSTALLER": installer_path,
        "VIETSUB_UPDATE_TEMP": update_package["update_dir"],
    })
    helper_script = r"""
$ErrorActionPreference = 'Stop'
$appPid = [int]$env:VIETSUB_UPDATE_PID
$target = $env:VIETSUB_UPDATE_TARGET
$installer = $env:VIETSUB_UPDATE_INSTALLER
$updateTemp = $env:VIETSUB_UPDATE_TEMP
$targetDir = Split-Path -Parent $target
$installerArgs = @('/SP-', '/SILENT', '/SUPPRESSMSGBOXES', '/CLOSEAPPLICATIONS', '/RESTARTAPPLICATIONS', '/NORESTART')
Wait-Process -Id $appPid -Timeout 15 -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 300
$exitCode = 1
try {
    $proc = Start-Process -FilePath $installer -ArgumentList $installerArgs -Wait -PassThru
    $exitCode = [int]$proc.ExitCode
} catch {
    $exitCode = 1
} finally {
    if ($exitCode -eq 0) {
        Start-Sleep -Seconds 1
    }
    $running = Get-CimInstance Win32_Process -Filter "Name='VietSub Studio.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.ExecutablePath -eq $target }
    if (-not $running -and (Test-Path -LiteralPath $target)) {
        Start-Process -FilePath $target -WorkingDirectory $targetDir
    }
    for ($attempt = 0; $attempt -lt 15; $attempt++) {
        if (-not (Test-Path -LiteralPath $updateTemp)) { break }
        Remove-Item -LiteralPath $updateTemp -Recurse -Force -ErrorAction SilentlyContinue
        if (Test-Path -LiteralPath $updateTemp) { Start-Sleep -Milliseconds 500 }
    }
}
exit $exitCode
"""
    creation_flags = (
        getattr(subprocess, "CREATE_NO_WINDOW", 0)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    )
    return popen(
        [
            powershell_exe,
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            helper_script,
        ],
        env=helper_env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=creation_flags,
    )


def launch_update_helper(update_package, *, popen=subprocess.Popen, powershell_exe="powershell.exe"):
    helper_env = _build_clean_helper_env()
    if update_package.get("install_mode") == INSTALL_MODE_INSTALLER:
        return _launch_installer_update_helper(
            update_package,
            helper_env,
            popen=popen,
            powershell_exe=powershell_exe,
        )
    helper_env.update({
        "VIETSUB_UPDATE_PID": str(os.getpid()),
        "VIETSUB_UPDATE_TARGET": update_package["target_path"],
        "VIETSUB_UPDATE_STAGED": update_package["staged_path"],
        "VIETSUB_UPDATE_TEMP": update_package["update_dir"],
    })
    helper_script = r"""
$ErrorActionPreference = 'Stop'
$appPid = [int]$env:VIETSUB_UPDATE_PID
$target = $env:VIETSUB_UPDATE_TARGET
$staged = $env:VIETSUB_UPDATE_STAGED
$updateTemp = $env:VIETSUB_UPDATE_TEMP
$backup = "$target.old"
$targetDir = Split-Path -Parent $target
Wait-Process -Id $appPid -ErrorAction SilentlyContinue
$replaced = $false
for ($attempt = 0; $attempt -lt 40; $attempt++) {
    try {
        if (-not (Test-Path -LiteralPath $target)) {
            if (Test-Path -LiteralPath $backup) {
                Move-Item -LiteralPath $backup -Destination $target -Force
            } else {
                throw 'Không còn file ứng dụng gốc để thay thế.'
            }
        }
        if (Test-Path -LiteralPath $backup) { Remove-Item -LiteralPath $backup -Force }
        Move-Item -LiteralPath $target -Destination $backup -Force
        try {
            Move-Item -LiteralPath $staged -Destination $target -Force
        } catch {
            if (Test-Path -LiteralPath $target) { Remove-Item -LiteralPath $target -Force }
            if (Test-Path -LiteralPath $backup) {
                Move-Item -LiteralPath $backup -Destination $target -Force
            }
            throw
        }
        $replaced = $true
        break
    } catch {
        Start-Sleep -Milliseconds 500
    }
}
if (-not $replaced) {
    if (-not (Test-Path -LiteralPath $target) -and (Test-Path -LiteralPath $backup)) {
        for ($r = 0; $r -lt 10; $r++) {
            try {
                Move-Item -LiteralPath $backup -Destination $target -Force
                break
            } catch {
                Start-Sleep -Milliseconds 300
            }
        }
    }
    if (Test-Path -LiteralPath $staged) { Remove-Item -LiteralPath $staged -Force -ErrorAction SilentlyContinue }
    if (Test-Path -LiteralPath $updateTemp) { Remove-Item -LiteralPath $updateTemp -Recurse -Force -ErrorAction SilentlyContinue }
    if (Test-Path -LiteralPath $target) {
        Start-Process -FilePath $target -WorkingDirectory $targetDir
    }
    exit 1
}
try {
    $newProcess = Start-Process -FilePath $target -WorkingDirectory $targetDir -PassThru
    Start-Sleep -Seconds 8
    if ($newProcess.HasExited) { throw 'Bản cập nhật thoát trước khi khởi động ổn định.' }
} catch {
    for ($r = 0; $r -lt 10; $r++) {
        try {
            if (Test-Path -LiteralPath $target) { Remove-Item -LiteralPath $target -Force }
            if (Test-Path -LiteralPath $backup) {
                Move-Item -LiteralPath $backup -Destination $target -Force
            }
            break
        } catch {
            Start-Sleep -Milliseconds 300
        }
    }
    if (Test-Path -LiteralPath $staged) { Remove-Item -LiteralPath $staged -Force -ErrorAction SilentlyContinue }
    if (Test-Path -LiteralPath $updateTemp) { Remove-Item -LiteralPath $updateTemp -Recurse -Force -ErrorAction SilentlyContinue }
    if (Test-Path -LiteralPath $target) {
        Start-Process -FilePath $target -WorkingDirectory $targetDir
    }
    exit 1
}
if (Test-Path -LiteralPath $backup) { Remove-Item -LiteralPath $backup -Force -ErrorAction SilentlyContinue }
if (Test-Path -LiteralPath $updateTemp) { Remove-Item -LiteralPath $updateTemp -Recurse -Force -ErrorAction SilentlyContinue }
"""
    creation_flags = (
        getattr(subprocess, "CREATE_NO_WINDOW", 0)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    )
    return popen(
        [
            powershell_exe,
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            helper_script,
        ],
        env=helper_env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=creation_flags,
    )


def self_check_ed25519():
    """Verify bundled Cryptodome Ed25519 native extensions using RFC 8032 test vector 1."""
    from Cryptodome.Hash import SHA512  # noqa: F401
    from Cryptodome.Signature import eddsa

    pub_raw = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
    sig_raw = bytes.fromhex(
        "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
        "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"
    )
    key = _import_ed25519_public_key(pub_raw)
    eddsa.new(key, "rfc8032").verify(b"", sig_raw)
    try:
        eddsa.new(key, "rfc8032").verify(b"\x00", sig_raw)
    except ValueError:
        return True
    raise RuntimeError("Ed25519 self-check accepted a tampered message.")
