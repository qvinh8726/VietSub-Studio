"""Ed25519 release signing and verification CLI for VietSub Studio.

Signs and verifies both release packages:
- Portable one-file archive: ``VietSub-Studio-Portable-v<ver>.zip`` -> ``.zip.sig``
- Windows Setup installer:   ``VietSub-Studio-Setup-v<ver>.exe`` -> ``.exe.sig``

Keep generated private keys strictly outside the repository (e.g.
``%USERPROFILE%\\.vietsub-signing\\release-ed25519.pem``). For automated tag
releases on GitHub Actions, store the encrypted PEM and its passphrase in
protected repository secrets (``RELEASE_SIGNING_KEY`` and
``RELEASE_SIGNING_PASSPHRASE``) and pass ``--passphrase-env``. Never pass
passphrases as CLI arguments.
"""

import argparse
import getpass
import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from Cryptodome.PublicKey import ECC
from Cryptodome.Signature import eddsa

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from vietsub import updater  # noqa: E402


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_inside_repo(target_path):
    resolved = Path(target_path).resolve()
    repo = REPO_ROOT.resolve()
    try:
        resolved.relative_to(repo)
        return True
    except ValueError:
        return False


def _restrict_private_key_permissions(path):
    """Restrict private key file permissions without invoking a shell."""
    target = Path(path)
    if os.name == "nt":
        system_root = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows"
        icacls = os.path.join(system_root, "System32", "icacls.exe")
        if not os.path.isfile(icacls):
            icacls = shutil.which("icacls") or "icacls"
        username = os.environ.get("USERNAME") or getpass.getuser()
        if not username:
            raise RuntimeError("Không xác định được tài khoản Windows để giới hạn quyền private key.")
        domain = (os.environ.get("USERDOMAIN") or "").strip()
        principals = [f"{domain}\\{username}", username] if domain else [username]
        last_proc = None
        for principal in principals:
            proc = subprocess.run(
                [icacls, str(target), "/inheritance:r", "/grant:r", f"{principal}:(R,W)"],
                shell=False,
                check=False,
                capture_output=True,
                text=True,
            )
            last_proc = proc
            returncode = getattr(proc, "returncode", 0)
            if not isinstance(returncode, int) or returncode == 0:
                return
        detail = ((getattr(last_proc, "stderr", "") or getattr(last_proc, "stdout", "")) or "").strip()
        raise RuntimeError(
            f"Không thể giới hạn quyền truy cập private key bằng icacls "
            f"(exit {getattr(last_proc, 'returncode', 'unknown')}): {detail or 'lỗi không xác định'}"
        )
    else:
        os.chmod(target, 0o600)


_RELEASE_ASSET_PATTERNS = (
    re.compile(r"VietSub-Studio-Portable-v([0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?)\.zip"),
    re.compile(r"VietSub-Studio-Setup-v([0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?)\.exe"),
)


def _resolve_passphrase(
    passphrase=None,
    passphrase_env=None,
    *,
    passphrase_stdin=False,
    confirm=False,
):
    if passphrase_env and passphrase_stdin:
        raise ValueError("Chỉ chọn một trong --passphrase-env hoặc --passphrase-stdin.")
    if passphrase is not None:
        secret = passphrase
    elif passphrase_env:
        secret = os.environ.get(passphrase_env, "")
        if not secret:
            raise ValueError(f"Biến môi trường passphrase '{passphrase_env}' đang trống.")
    elif passphrase_stdin:
        secret = sys.stdin.readline().rstrip("\r\n")
        if not secret:
            raise ValueError("Passphrase đọc từ stdin đang trống.")
    else:
        secret = getpass.getpass("Nhập passphrase cho private key Ed25519 (tối thiểu 12 ký tự): ")
        if confirm:
            again = getpass.getpass("Nhập lại passphrase: ")
            if secret != again:
                raise ValueError("Passphrase nhập lại không khớp.")
    if not isinstance(secret, str) or len(secret) < 12:
        raise ValueError("Passphrase cho private key phải dài tối thiểu 12 ký tự.")
    return secret


def infer_version_from_asset(asset_path):
    name = Path(asset_path).name
    for pattern in _RELEASE_ASSET_PATTERNS:
        match = pattern.fullmatch(name)
        if match:
            return match.group(1)
    raise ValueError(
        f"Không suy ra được version từ tên file '{name}'. Hãy truyền thêm --version."
    )


def infer_version_from_zip(zip_path):
    name = Path(zip_path).name
    match = _RELEASE_ASSET_PATTERNS[0].fullmatch(name)
    if not match:
        raise ValueError(
            f"Không suy ra được version từ tên file '{name}'. Hãy truyền thêm --version."
        )
    return match.group(1)


def resolve_release_assets(
    *,
    zip_path=None,
    exe_path=None,
    asset_paths=None,
    release_dir=None,
    version=None,
):
    explicit = []
    if zip_path:
        explicit.append(Path(zip_path))
    if exe_path:
        explicit.append(Path(exe_path))
    if asset_paths:
        explicit.extend(Path(item) for item in asset_paths if item)

    if explicit and release_dir:
        raise ValueError("Chỉ chọn một trong --zip/--exe/--asset hoặc --release-dir.")

    if explicit:
        resolved = []
        seen = set()
        for path in explicit:
            if not path.is_file():
                raise FileNotFoundError(f"Không tìm thấy file phát hành: {path}")
            key = str(path.resolve())
            if key in seen:
                continue
            seen.add(key)
            resolved_version = (
                str(version).strip().removeprefix("v") if version else infer_version_from_asset(path)
            )
            updater.parse_release_version(resolved_version)
            resolved.append((path, resolved_version))
        return resolved

    if release_dir:
        directory = Path(release_dir)
        if not directory.is_dir():
            raise FileNotFoundError(f"Không tìm thấy thư mục release: {directory}")
        if version:
            resolved_version = str(version).strip().removeprefix("v")
            updater.parse_release_version(resolved_version)
            zip_name, _ = updater.release_asset_names(resolved_version)
            exe_name, _ = updater.installer_asset_names(resolved_version)
            found = [
                candidate
                for candidate in (directory / zip_name, directory / exe_name)
                if candidate.is_file()
            ]
            if not found:
                raise FileNotFoundError(
                    f"Không tìm thấy {zip_name} hoặc {exe_name} trong {directory}"
                )
            return [(path, resolved_version) for path in found]

        zips = sorted(directory.glob("VietSub-Studio-Portable-v*.zip"))
        exes = sorted(directory.glob("VietSub-Studio-Setup-v*.exe"))
        if len(zips) > 1 or len(exes) > 1:
            raise ValueError(
                f"Thư mục {directory} chứa quá nhiều file phát hành "
                f"({len(zips)} ZIP, {len(exes)} EXE); hãy truyền --version hoặc tách thư mục."
            )
        candidates = [*zips, *exes]
        if not candidates:
            raise FileNotFoundError(
                f"Không tìm thấy file VietSub-Studio-Portable-v*.zip hoặc "
                f"VietSub-Studio-Setup-v*.exe trong {directory}."
            )
        resolved = [(path, infer_version_from_asset(path)) for path in candidates]
        versions = {ver for _, ver in resolved}
        if len(versions) > 1:
            raise ValueError(
                f"Thư mục {directory} chứa nhiều phiên bản khác nhau ({', '.join(sorted(versions))}); "
                "hãy tách thư mục hoặc truyền --version."
            )
        return resolved

    raise ValueError("Cần chỉ định --zip, --exe, --asset hoặc --release-dir.")


def resolve_zip_path(zip_path=None, release_dir=None, version=None):
    if zip_path and release_dir:
        raise ValueError("Chỉ chọn một trong --zip hoặc --release-dir.")
    if zip_path:
        path = Path(zip_path)
        if not path.is_file():
            raise FileNotFoundError(f"Không tìm thấy ZIP: {path}")
        resolved_version = (
            str(version).strip().removeprefix("v") if version else infer_version_from_zip(path)
        )
        updater.parse_release_version(resolved_version)
        return path, resolved_version
    if release_dir:
        directory = Path(release_dir)
        if not directory.is_dir():
            raise FileNotFoundError(f"Không tìm thấy thư mục release: {directory}")
        if version:
            resolved_version = str(version).strip().removeprefix("v")
            updater.parse_release_version(resolved_version)
            zip_name, _ = updater.release_asset_names(resolved_version)
            candidate = directory / zip_name
            if not candidate.is_file():
                raise FileNotFoundError(f"Không tìm thấy {zip_name} trong {directory}")
            return candidate, resolved_version
        zips = sorted(directory.glob("VietSub-Studio-Portable-v*.zip"))
        if len(zips) != 1:
            raise ValueError(
                f"Cần đúng 1 file ZIP release trong {directory} (tìm thấy {len(zips)})."
            )
        return zips[0], infer_version_from_zip(zips[0])
    raise ValueError("Cần chỉ định --zip hoặc --release-dir.")


def generate_keypair(
    out_path,
    *,
    pub_out_path=None,
    passphrase=None,
    passphrase_env=None,
    force=False,
    allow_repo_for_test=False,
):
    out_path = Path(out_path)
    if not allow_repo_for_test and _is_inside_repo(out_path):
        raise ValueError(
            "Từ chối lưu private key bên trong thư mục repository. Hãy chọn đường dẫn ngoài repo."
        )
    if out_path.exists() and not force:
        raise FileExistsError(f"File private key đã tồn tại: {out_path} (dùng --force để ghi đè).")
    secret = _resolve_passphrase(passphrase, passphrase_env, confirm=True)
    key = ECC.generate(curve="Ed25519")
    raw_pub = key.public_key().export_key(format="raw")
    key_id = updater.public_key_id(raw_pub)
    pub_hex = raw_pub.hex()

    encrypted_pem = key.export_key(
        format="PEM",
        use_pkcs8=True,
        passphrase=secret,
        protection="scryptAndAES256-CBC",
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(encrypted_pem + "\n", encoding="ascii")
    _restrict_private_key_permissions(out_path)

    if pub_out_path:
        pub_target = Path(pub_out_path)
        pub_target.parent.mkdir(parents=True, exist_ok=True)
        pub_target.write_text(
            key.public_key().export_key(format="PEM") + "\n", encoding="ascii"
        )

    return {
        "private_key_path": str(out_path),
        "key_id": key_id,
        "public_key_hex": pub_hex,
    }


def _load_private_key(
    *,
    key_path=None,
    key_env=None,
    passphrase=None,
    passphrase_env=None,
    passphrase_stdin=False,
):
    pem_text = ""
    if key_path:
        pem_text = Path(key_path).read_text(encoding="ascii")
    elif key_env:
        raw_env = os.environ.get(key_env, "")
        if not raw_env:
            raise ValueError(f"Biến môi trường key '{key_env}' đang trống.")
        pem_text = raw_env if "BEGIN " in raw_env else Path(raw_env).read_text(encoding="ascii")
    else:
        raise ValueError("Cần chỉ định --key hoặc --key-env.")

    secret = _resolve_passphrase(
        passphrase,
        passphrase_env,
        passphrase_stdin=passphrase_stdin,
        confirm=False,
    )
    key = ECC.import_key(pem_text, passphrase=secret)
    if not key.has_private() or getattr(key, "curve", None) != "Ed25519":
        raise ValueError("File khóa không phải Ed25519 private key hợp lệ.")
    return key


def sign_release_asset(
    asset_path,
    *,
    version=None,
    key=None,
    key_path=None,
    key_env=None,
    passphrase=None,
    passphrase_env=None,
    passphrase_stdin=False,
    sig_out_path=None,
    expected_public_keys=None,
):
    asset_path = Path(asset_path)
    resolved_version = (
        str(version).strip().removeprefix("v") if version else infer_version_from_asset(asset_path)
    )
    updater.parse_release_version(resolved_version)
    signing_key = key or _load_private_key(
        key_path=key_path,
        key_env=key_env,
        passphrase=passphrase,
        passphrase_env=passphrase_env,
        passphrase_stdin=passphrase_stdin,
    )
    raw_pub = signing_key.public_key().export_key(format="raw")
    key_id = updater.public_key_id(raw_pub)
    pub_hex = raw_pub.hex()

    asset_sha256 = sha256_file(asset_path)
    message = updater.canonical_release_message(resolved_version, asset_path.name, asset_sha256)
    signature_bytes = eddsa.new(signing_key, "rfc8032").sign(message)
    signature_text = updater.format_signature_text(key_id, signature_bytes)

    trusted_map = expected_public_keys
    if trusted_map is None:
        trusted_map = (
            updater.RELEASE_PUBLIC_KEYS
            if updater.has_valid_public_keys()
            else {key_id: pub_hex}
        )
    updater.verify_release_signature(
        resolved_version,
        asset_path.name,
        asset_sha256,
        signature_text,
        public_keys=trusted_map,
    )

    sig_path = Path(sig_out_path) if sig_out_path else Path(f"{asset_path}.sig")
    sig_path.write_bytes(signature_text.encode("ascii"))
    return sig_path, key_id, pub_hex


def sign_release_zip(
    zip_path,
    *,
    version=None,
    key_path=None,
    key_env=None,
    passphrase=None,
    passphrase_env=None,
    passphrase_stdin=False,
    sig_out_path=None,
    expected_public_keys=None,
):
    return sign_release_asset(
        zip_path,
        version=version,
        key_path=key_path,
        key_env=key_env,
        passphrase=passphrase,
        passphrase_env=passphrase_env,
        passphrase_stdin=passphrase_stdin,
        sig_out_path=sig_out_path,
        expected_public_keys=expected_public_keys,
    )


def sign_release_dir(
    release_dir,
    *,
    version=None,
    key_path=None,
    key_env=None,
    passphrase=None,
    passphrase_env=None,
    passphrase_stdin=False,
    expected_public_keys=None,
):
    targets = resolve_release_assets(release_dir=release_dir, version=version)
    signing_key = _load_private_key(
        key_path=key_path,
        key_env=key_env,
        passphrase=passphrase,
        passphrase_env=passphrase_env,
        passphrase_stdin=passphrase_stdin,
    )
    results = []
    for asset_path, resolved_version in targets:
        sig_path, key_id, pub_hex = sign_release_asset(
            asset_path,
            version=resolved_version,
            key=signing_key,
            expected_public_keys=expected_public_keys,
        )
        results.append((sig_path, key_id, pub_hex))
    return results


def verify_release_files(
    asset_path,
    *,
    version=None,
    sig_path=None,
    public_key_hex=None,
    require_checksum=False,
):
    asset_path = Path(asset_path)
    resolved_version = (
        str(version).strip().removeprefix("v") if version else infer_version_from_asset(asset_path)
    )
    updater.parse_release_version(resolved_version)
    sig_file = Path(sig_path) if sig_path else Path(f"{asset_path}.sig")
    if not sig_file.is_file():
        raise FileNotFoundError(f"Không tìm thấy file chữ ký: {sig_file}")

    checksum_file = Path(f"{asset_path}.sha256.txt")
    asset_sha256 = sha256_file(asset_path)
    if checksum_file.is_file():
        expected_sha = updater.parse_update_checksum(
            checksum_file.read_text(encoding="ascii"), asset_path.name
        )
        if expected_sha != asset_sha256:
            raise RuntimeError(f"Checksum {checksum_file.name} không khớp với file {asset_path.name}.")
    elif require_checksum:
        raise FileNotFoundError(f"Không tìm thấy file checksum: {checksum_file}")

    public_keys = None
    if public_key_hex:
        raw_pub = bytes.fromhex(public_key_hex.strip())
        public_keys = {updater.public_key_id(raw_pub): raw_pub.hex()}

    sig_text = sig_file.read_text(encoding="ascii")
    key_id = updater.verify_release_signature(
        resolved_version,
        asset_path.name,
        asset_sha256,
        sig_text,
        public_keys=public_keys,
    )
    return sig_file, key_id, asset_sha256


def verify_release_dir(
    release_dir,
    *,
    version=None,
    public_key_hex=None,
    require_checksum=False,
):
    targets = resolve_release_assets(release_dir=release_dir, version=version)
    results = []
    for asset_path, resolved_version in targets:
        sig_file, key_id, asset_sha256 = verify_release_files(
            asset_path,
            version=resolved_version,
            public_key_hex=public_key_hex,
            require_checksum=require_checksum,
        )
        results.append((asset_path, sig_file, key_id, asset_sha256))
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Ed25519 release signer and verifier for VietSub Studio (Portable ZIP + Setup EXE).",
        allow_abbrev=False,
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_keygen = subparsers.add_parser("keygen", help="Generate encrypted Ed25519 signing key outside repo.", allow_abbrev=False)
    p_keygen.add_argument("--out", required=True, help="Output path for encrypted private key PEM (outside repo).")
    p_keygen.add_argument("--pub-out", default="", help="Optional path to save public PEM copy.")
    p_keygen.add_argument("--passphrase-env", default="", help="Read passphrase from environment variable.")
    p_keygen.add_argument("--force", action="store_true", help="Overwrite existing key file.")

    p_sign = subparsers.add_parser(
        "sign",
        help="Sign release asset(s) (Portable .zip and/or Setup .exe) and emit matching .sig files.",
        allow_abbrev=False,
    )
    p_sign.add_argument("--zip", dest="zip_path", default="", help="Path to VietSub-Studio-Portable-vX.Y.Z.zip.")
    p_sign.add_argument("--exe", "--installer", dest="exe_path", default="", help="Path to VietSub-Studio-Setup-vX.Y.Z.exe.")
    p_sign.add_argument("--asset", dest="asset_paths", action="append", default=[], help="Additional release asset path to sign.")
    p_sign.add_argument("--release-dir", default="", help="Folder containing Portable .zip and/or Setup .exe assets.")
    p_sign.add_argument("--version", default="", help="Override release version.")
    p_sign.add_argument("--key", dest="key_path", default="", help="Path to encrypted private key PEM.")
    p_sign.add_argument("--key-env", default="", help="Env var holding key PEM path or PEM text.")
    p_sign.add_argument("--passphrase-env", default="", help="Read key passphrase from env var (CI-safe).")
    p_sign.add_argument("--passphrase-stdin", action="store_true", help="Read key passphrase from stdin (CI-safe).")
    p_sign.add_argument("--public-key-hex", default="", help="Optional expected 64-hex Ed25519 public key.")

    p_verify = subparsers.add_parser(
        "verify",
        help="Verify release asset(s) (.zip / .exe), .sha256.txt, and .sig against embedded public keys.",
    )
    p_verify.add_argument("--zip", dest="zip_path", default="", help="Path to VietSub-Studio-Portable-vX.Y.Z.zip.")
    p_verify.add_argument("--exe", "--installer", dest="exe_path", default="", help="Path to VietSub-Studio-Setup-vX.Y.Z.exe.")
    p_verify.add_argument("--asset", dest="asset_paths", action="append", default=[], help="Additional release asset path to verify.")
    p_verify.add_argument("--release-dir", default="", help="Folder containing release files.")
    p_verify.add_argument("--sig", dest="sig_path", default="", help="Optional path to .sig (single-asset mode only).")
    p_verify.add_argument("--version", default="", help="Override release version.")
    p_verify.add_argument("--public-key-hex", default="", help="Optional 64-hex Ed25519 public key (defaults to embedded).")
    p_verify.add_argument("--require-checksum", action="store_true", help="Fail if matching .sha256.txt file is missing.")

    args = parser.parse_args(argv)
    if args.command == "keygen":
        info = generate_keypair(
            args.out,
            pub_out_path=args.pub_out or None,
            passphrase_env=args.passphrase_env or None,
            force=args.force,
        )
        print(f"Private key saved (outside repo): {info['private_key_path']}")
        print(f"KEY_ID={info['key_id']}")
        print(f"PUBLIC_KEY_HEX={info['public_key_hex']}")
        print(
            "\nPaste into vietsub/desktop/updater.py RELEASE_PUBLIC_KEYS:\n"
            f'    "{info["key_id"]}": "{info["public_key_hex"]}",'
        )
        return 0

    if args.command == "sign":
        targets = resolve_release_assets(
            zip_path=args.zip_path or None,
            exe_path=args.exe_path or None,
            asset_paths=args.asset_paths or None,
            release_dir=args.release_dir or None,
            version=args.version or None,
        )
        expected = None
        if args.public_key_hex:
            raw_pub = bytes.fromhex(args.public_key_hex.strip())
            expected = {updater.public_key_id(raw_pub): raw_pub.hex()}
        signing_key = _load_private_key(
            key_path=args.key_path or None,
            key_env=args.key_env or None,
            passphrase_env=args.passphrase_env or None,
            passphrase_stdin=args.passphrase_stdin,
        )
        for asset_file, version in targets:
            sig_file, key_id, _ = sign_release_asset(
                asset_file,
                version=version,
                key=signing_key,
                expected_public_keys=expected,
            )
            print(f"Signed: {sig_file}")
            print(f"Key ID: {key_id}")
        return 0

    if args.command == "verify":
        targets = resolve_release_assets(
            zip_path=args.zip_path or None,
            exe_path=args.exe_path or None,
            asset_paths=args.asset_paths or None,
            release_dir=args.release_dir or None,
            version=args.version or None,
        )
        if args.sig_path and len(targets) != 1:
            raise ValueError("Chỉ dùng --sig khi kiểm tra đúng 1 tệp phát hành.")
        for asset_file, version in targets:
            sig_file, key_id, asset_sha256 = verify_release_files(
                asset_file,
                version=version,
                sig_path=args.sig_path or None,
                public_key_hex=args.public_key_hex or None,
                require_checksum=args.require_checksum,
            )
            print(f"Verified OK: {asset_file.name}")
            print(f"SHA256:      {asset_sha256}")
            print(f"Signature:   {sig_file.name} (key_id={key_id})")
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
