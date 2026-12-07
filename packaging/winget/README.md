# Winget Distribution Manifests / Phân phối qua Winget

`packaging/winget/templates/` holds the Winget 1.6.0 multi-file manifest templates for `qvinh8726.VietSubStudio` (Inno Setup x64 installer, supporting both `user` and `machine` scopes).

## Generate manifests for a release

After building the Windows Setup installer (`VietSub-Studio-Setup-v<version>.exe`):

```powershell
python tools/generate_winget_manifest.py `
  --version 2.1.0 `
  --installer "release_installer/VietSub-Studio-Setup-v2.1.0.exe" `
  --release-date 2026-12-08 `
  --output release_winget `
  --clean
```

Or pass an already-computed SHA-256 checksum (or `.exe.sha256.txt` file):

```powershell
python tools/generate_winget_manifest.py `
  --version 2.1.0 `
  --checksum-file "release_installer/VietSub-Studio-Setup-v2.1.0.exe.sha256.txt" `
  --output release_winget `
  --clean
```

This generates the four standard Winget files under:

```text
release_winget/manifests/q/qvinh8726/VietSubStudio/<version>/
  qvinh8726.VietSubStudio.yaml
  qvinh8726.VietSubStudio.installer.yaml
  qvinh8726.VietSubStudio.locale.en-US.yaml
  qvinh8726.VietSubStudio.locale.vi-VN.yaml
```

## Validate and submit to `microsoft/winget-pkgs`

1. Publish the GitHub Release `v<version>` containing `VietSub-Studio-Setup-v<version>.exe`.
2. Validate locally on Windows:
   ```powershell
   winget validate --manifest "release_winget/manifests/q/qvinh8726/VietSubStudio/<version>"
   ```
3. Copy the generated folder into a fork of `microsoft/winget-pkgs` (or submit via `wingetcreate`) and open a Pull Request.
