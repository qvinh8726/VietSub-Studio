# Releasing / Phát hành

These steps publish a release that every portable build since v1.3.0 can install by itself. The examples use `1.5.4`; replace it with the version you are releasing.

Các bước dưới đây phát hành một bản mà mọi bản portable từ v1.3.0 trở lên tự cài được. Ví dụ dùng `1.5.4`; hãy thay bằng phiên bản bạn phát hành.

## v2.1.0 release gate — 25/11/2026

Nhúng khóa công khai Ed25519 chính thức (`47fad5684b02ccba`) vào `RELEASE_PUBLIC_KEYS` trong `vietsub/updater.py`, nâng `APP_VERSION = "2.1.0"`, đồng bộ `CHANGELOG.md`, `README.md`, `HUONG_DAN_SU_DUNG.txt` và `landing-page/`. Sau khi commit `chore(release): prepare v2.1.0` lên `main` và toàn bộ 4 job của **Tests and package smoke** xanh trên đúng SHA, tải artifact `VietSub-Studio-Portable-v2.1.0-release-assets`, ký ngoại tuyến bằng `tools/sign_release.py sign` để tạo file thứ 3 (`VietSub-Studio-Portable-v2.1.0.zip.sig`), kiểm chứng cả 3 tệp với `REQUIRE_RELEASE_SIGNATURE=1` rồi mới gắn tag `v2.1.0` và phát hành GitHub Release.

## v2.0.2 release gate — 20/11/2026

Người dùng đã duyệt README và toàn bộ thay đổi v2.0.2. Chốt `APP_VERSION`/changelog/landing ở 2.0.2, commit source đã rà soát, push `main` và chỉ gắn tag/phát hành sau khi workflow **Tests and package smoke** của đúng SHA xanh toàn bộ. Lấy artifact `VietSub-Studio-Portable-v2.0.2-release-assets`, kiểm chứng ZIP + `.zip.sha256.txt` bằng release contract rồi xuất bản release thường, đánh dấu Latest và kiểm tra `releases/latest`. Giữ nguyên tag/assets v2.0.1 đã phát hành.

v2.0.2 bổ sung dependency nhẹ `requests` cho keep-alive, vẫn không đóng gói Edge-TTS/tách vocal/model. Chạy `python tools/benchmark_tts.py --cues 85 --latency .15 --output artifacts/tts-benchmark-v2.0.2.json` để đo offline với FFmpeg thật; báo số đo kèm điều kiện, không dùng thay cho live CapCut acceptance. Chế độ pitch mới chỉ tác động TTS, giữ legacy payload không alias theo hợp đồng cũ. Xem [hướng dẫn Auto Edit](<docs/AUTO_EDIT_GUIDE.md>) và [audit cleanup](<docs/v2.0.2-cleanup-audit.md>).

## v2.0.1 release gate — Creator Workbench

The four-phase implementation and the latest desktop/Soft Cinema integration are released as v2.0.1. Keep the already-published v2.0.0 tag/assets unchanged so the updater can offer this newer version. Historical Phase1/2 notes below describe those approval points, not the current release scope. Run all deterministic QA before publishing; no real account uploads are part of CI.

```powershell
python -m py_compile app.py automate.py tools/make_release.py tools/phase1_qa.py tools/phase2_qa.py tools/phase3_qa.py
python -m compileall -q vietsub
python -m unittest discover -s tests -v
node --check static/app.js
node --check static/workbench.js
node --check static/editor.js
node --check static/uploader.js
node --check static/sakuga-vfx.js
node --test tests/*.js tests/frontend/*.test.mjs
python tools/phase3_qa.py --output "$env:TEMP\vietsub-publish-qa"
```

Publish Hub needs the selected local Chromium browser; Playwright remains bundled and lazy-loaded, Patchright is optional. Independent account directories/storage_state must never be committed or packaged. Local schedules need the app running; uncertain final submissions require user reconciliation, not auto retry. See [Publish Hub capabilities](<docs/PUBLISH_HUB_GUIDE.md>) for visibility/platform limitations and account preparation. Facebook targets Page/Business Suite, not personal profiles. No production platform upload has been performed for release QA; mock and local browser tests do not establish live account/platform acceptance.

Commit only reviewed source/docs/tests; exclude scratch `hi.txt`/`plan_v2.txt`, profiles, cookies, media and artifacts. Push `main`, require the exact SHA's full **Tests and package smoke** workflow green, then tag/publish verified ZIP+SHA256 assets as v2.0.1. Keep release notes explicit about browser-selector drift, optional runtime/model setup and local scheduling.

## Phase 1 Creator Workbench preview / Bản xem trước Phase 1

The Phase 1 preview was implemented on the v1.8.0 baseline; Phase 2 is now added below. Keep `APP_VERSION` unchanged until all four phases are approved; do not publish the three-workspace shell as a complete v2.0.0 release. Phase 1 has no new runtime dependencies; editor AI libraries/models remain optional external runtimes, not portable defaults.

Phần Phase 1 đã hoàn tất, hiện tiếp tục Phase 2 Auto Edit bên dưới, cùng baseline v1.8.0. Chưa đổi version/push/release v2.0.0. Không đóng gói model ONNX/Demucs/inpainting. Local portable build/smoke là kiểm tra kỹ thuật; phát hành và xác nhận GitHub Actions của SHA phát hành vẫn là cổng Phase 4, không được thay thế bằng `py_compile`.

Additional local acceptance commands / Kiểm tra bổ sung:

```powershell
python -m py_compile vietsub/manifest.py vietsub/sources/browser.py vietsub/sources/browser_lifecycle.py tools/phase1_qa.py
python tools/phase1_qa.py --output "$env:TEMP\vietsub-phase1-qa"
# Opt-in isolated local Chrome lifecycle smoke (no platform/account traffic):
$env:VIETSUB_BROWSER_SMOKE = "1"
python -m unittest tests.test_browser_lifecycle.RealChromeLifecycleTests -v
Remove-Item Env:VIETSUB_BROWSER_SMOKE
```

The Phase 1 runner uses real local project handoff/signed media/settings/cleanup in a temporary sandbox at 1280×720, 1440×900 and 1920×1080. It must preserve all 115 legacy DOM IDs, preview/crop/transport state, local fonts, Sakuga behavior and the existing CSP. It does not validate external CAPTCHA/account sessions, render edited videos or upload anything. Keep generated QA artifacts and local scratch files out of the release commit.

## Phase 2 Auto Edit / Optional runtimes

Phase 2 adds no mandatory Python dependency: core uses FFmpeg/FFprobe + stdlib. Do not add `torch`, `demucs`, `onnxruntime`, `audio_separator` or `edge_tts` to the default portable requirements. Both PyInstaller specs explicitly exclude them; optional providers run in an external interpreter.

- Configure **Auto Edit → Runtime** (also linked from Settings) with an absolute external `python.exe` path. Commands are copy-only; app does not run pip or download models.
- Edge fallback: `<python.exe> -m pip install edge-tts` in that interpreter. Account/network/voice availability is still provider-dependent.
- Stem separation: `<python.exe> -m pip install "audio-separator[cpu]"`, separately obtain a compatible ONNX model and required metadata under its license, then set model directory + filename. The adapter defaults to offline mode; missing model/config fails explicitly, never returns original vocals as “instrumental”. BGM/SFX preservation is not guaranteed.
- CapCut uses an internal common-task compatibility route. A fixed anonymous Vietnamese phrase and rendered MP4 were live-tested on 2026-11-19; this is not an entitlement/uptime guarantee. CapCut compatibility can be disabled in Runtime. No request is made at boot and text is sent only on explicit synthesis/render. Explicit operator auth, if needed, is read only from `VIETSUB_CAPCUT_COOKIE` / `VIETSUB_CAPCUT_BEARER`, kept in memory and never sent to artifact hosts.

Additional acceptance (FFmpeg/Playwright Chromium required):

```powershell
python -m compileall -q vietsub
node --check static/editor.js
python -m unittest discover -s tests -v
node --test tests/*.js tests/frontend/*.test.mjs
python tools/phase2_qa.py --output "$env:TEMP\vietsub-phase2-qa"
# Optional live external test, fixed public phrase only; empty output directory:
python tools/editor_live_smoke.py --live --output "$env:TEMP\vietsub-capcut-live"
```

The deterministic UI runner uses a synthetic provider tone for audio alignment/mixing; it does not represent a live CapCut voice. Never run live TTS tests in CI automatically. Phase 2 local build smoke is validation only, not permission to tag/push/release v2.0.0. The integrated v2.0.1 now includes experimental CapCut Draft export: prepared media and draft JSON are bundled together, speed/tone remain timeline properties, and visual edits/audio mixing are baked. Verify import on the installed CapCut desktop version and relink media after moving the bundle.

## English

### 1. Prepare the version

1. Set `APP_VERSION` in `app.py`, for example `APP_VERSION = "1.5.4"`.
2. Move the notes under `## [Unreleased]` in `CHANGELOG.md` into a new `## [1.5.4] - YYYY-MM-DD` section. `tests/test_release_contract.py` fails when `APP_VERSION` differs from the newest changelog heading.
3. Run the checks:

   ```powershell
   python -m py_compile app.py automate.py tools/make_release.py
   python -m unittest discover -s tests -v
   node --check static/app.js
   node --check static/workbench.js
   node --check static/sakuga-vfx.js
   node --test tests/*.js tests/frontend/*.test.mjs
   python tools/workbench_qa.py --output "$env:TEMP\vietsub-workbench-qa"
   ```

   The UI check needs Playwright Chromium (`python -m playwright install chromium`) and FFmpeg/FFprobe in `PATH`. It uses temporary configuration/media and controlled queue fixtures. Open the 1280×720 and 1920×1080 screenshots before committing; confirm controls are not obscured and text stays within its pane. CI uploads the report and screenshots.

4. Commit and push to `main`, then wait for the **Tests and package smoke** workflow to pass.

### 2. Get the two release files

Use one of these sources:

- **CI build (recommended).** Open the workflow run for the exact commit you will tag and download the `VietSub-Studio-Portable-v1.5.4-release-assets` artifact. GitHub delivers every artifact wrapped in one more ZIP: extract it into an empty folder and use the two files inside. Never upload the artifact ZIP itself. Artifacts expire after the repository's retention period (90 days by default).
- **Local build.** Run `build_portable.bat`. It builds the EXE, writes the two files to `release\`, and checks them with `tests/test_release_contract.py`.

You must end up with exactly these two files:

```text
VietSub-Studio-Portable-v1.5.4.zip
VietSub-Studio-Portable-v1.5.4.zip.sha256.txt
```

To check a folder that holds only these two files, run from the repository root at the tagged commit:

```powershell
$env:RELEASE_DIR = "C:\path\to\folder"
python -m unittest discover -s tests -p test_release_contract.py -v
Remove-Item Env:RELEASE_DIR
```

### 3. Publish

1. Create the tag `v1.5.4` on that commit, either with `git tag v1.5.4` and `git push origin v1.5.4`, or from the GitHub release form.
2. Create a GitHub Release for `v1.5.4`, paste the 1.5.4 section of `CHANGELOG.md`, and attach the two files without renaming, re-zipping, or editing them.
3. Publish it as a normal release. Drafts and pre-releases are invisible to the updater, because it reads `releases/latest`.

### 4. Check the published release

1. The release page lists both files with exactly the names above.
2. On a test machine, start an older portable build (for example v1.5.3) from a writable folder. The update banner should offer **Tải & cài ngay**. Install it and confirm that the app restarts and shows the new version.
3. If the old build opens GitHub instead of installing, compare the asset names and the ZIP layout with the contract below. Fix the files on the same release; publish a new version only when the EXE itself is wrong.
4. Optional: update the version shown on the landing page (`landing-page/components/landing/data.ts`), then run `npm run lint`, `npm run typecheck`, and `npm run build` in `landing-page`.

### Updater contract

Published updaters depend on every point below. `tools/make_release.py` produces it and `tests/test_release_contract.py` checks it.

- The release is published (not a draft or pre-release) with the tag `v<version>`, and the version is higher than the previous release.
- The ZIP is named `VietSub-Studio-Portable-v<version>.zip`, is at most 512 MiB, and contains `VietSub Studio/VietSub Studio.exe` (a Windows `MZ` executable), `VietSub Studio/SHA256.txt`, `VietSub Studio/LICENSE`, and `VietSub Studio/HUONG_DAN_SU_DUNG.txt`.
- The checksum file is named `VietSub-Studio-Portable-v<version>.zip.sha256.txt` and holds one line: the 64-character SHA256 of the ZIP, two spaces, and the ZIP name.
- Never publish a flat ZIP without the `VietSub Studio/` folder, a checksum named `.zip.sha256`, or the CI artifact ZIP. This is how the 1.5.3 release broke automatic updates for 1.3.0 to 1.5.2.
- `build-manifest.json`, `dependencies.txt`, and the bare EXE belong to the `VietSub-Studio-build-info-<commit>` artifact. The updater does not need them on the release.

### Ed25519 Signed Releases & Automated CI Publishing (v4.1.1+)

Starting with `v2.1.0` (Portable) and expanded in `v4.1.1` (Portable + Windows Setup Installer), in-app 1-click automatic updates fail closed unless matching SHA-256 checksum and Ed25519 signature assets are verified against `RELEASE_PUBLIC_KEYS` embedded in `vietsub/desktop/updater.py`:

- Release assets required for signed 1-click auto-updates (6 files total — 3 for Portable, 3 for Setup Installer):
  ```text
  VietSub-Studio-Portable-v<version>.zip
  VietSub-Studio-Portable-v<version>.zip.sha256.txt
  VietSub-Studio-Portable-v<version>.zip.sig
  VietSub-Studio-Setup-v<version>.exe
  VietSub-Studio-Setup-v<version>.exe.sha256.txt
  VietSub-Studio-Setup-v<version>.exe.sig
  ```
- Both `.zip.sig` and `.exe.sig` use the same `vietsub-ed25519-v1` / `vietsub-studio-release-v1` canonical message format (`domain\nversion\nasset_name\nsha256:<hex>\n`), preserving 100% backward compatibility with all existing Portable releases.
- One-time key generation (keep the private PEM strictly outside the Git repository — never commit `*.pem`):
  ```powershell
  python tools/sign_release.py keygen --out "$env:USERPROFILE\.vietsub-signing\release-ed25519.pem"
  ```
  Paste the printed `"<key_id>": "<public_key_hex>"` into `RELEASE_PUBLIC_KEYS` in `vietsub/desktop/updater.py` before tagging.

#### Option A: Automated CI Signing & GitHub Release (Recommended)

Configure two repository secrets in **GitHub Settings → Secrets and variables → Actions** (and enforce 2FA + tag protection rules on `v*`):

1. `RELEASE_SIGNING_KEY`: contents of the passphrase-encrypted Ed25519 private key PEM file (`BEGIN ENCRYPTED PRIVATE KEY`, raw multi-line PEM or single-line base64).
2. `RELEASE_SIGNING_PASSPHRASE`: passphrase that unlocks `RELEASE_SIGNING_KEY`.

When you push a version tag (`git tag v<version>` and `git push origin v<version>`):
- `.github/workflows/release.yml` runs `build-portable` and `build-installer` with read-only permissions (`contents: read`).
- After both builds and `--self-check-crypto` smoke checks succeed, `publish-release` (the only job with `permissions: contents: write`) downloads both artifacts into `release-dist/`, writes `RELEASE_SIGNING_KEY` to `${{ runner.temp }}` with `0600` permissions (never inside the workspace), runs `python tools/sign_release.py sign --release-dir release-dist --passphrase-env RELEASE_SIGNING_PASSPHRASE` to produce both `.zip.sig` and `.exe.sig`, verifies every checksum and signature against embedded `RELEASE_PUBLIC_KEYS` (`--require-checksum`), and unconditionally shreds/deletes the temporary key file in an `if: always()` step.
- It extracts the matching `## [<version>]` section from `CHANGELOG.md` (falling back to `--generate-notes`), creates the GitHub Release (`--prerelease` if the tag contains `-`, otherwise `--latest`) or uploads assets with `--clobber` if the release already exists, attaching all 6 signed assets.
- On forks or `workflow_dispatch` dry runs without secrets configured, signing is skipped cleanly with a warning and no release is published on `workflow_dispatch`.

#### Option B: Offline Manual Signing (Fallback)

If you prefer not to store signing secrets in GitHub Actions or need to re-sign assets manually:

```powershell
# Place Portable .zip (+ .sha256.txt) and Setup .exe (+ .sha256.txt) in one folder:
python tools/sign_release.py sign --release-dir "C:\path\to\release-dist" --key "$env:USERPROFILE\.vietsub-signing\release-ed25519.pem"
python tools/sign_release.py verify --release-dir "C:\path\to\release-dist" --require-checksum
# Optional non-interactive CI/local shell via env var (never pass passphrase as a CLI arg):
# $env:RELEASE_SIGNING_PASSPHRASE = "..."
# python tools/sign_release.py sign --release-dir "C:\path\to\release-dist" --key "$env:USERPROFILE\.vietsub-signing\release-ed25519.pem" --passphrase-env RELEASE_SIGNING_PASSPHRASE
```
For the Portable-only contract test:
```powershell
$env:RELEASE_DIR = "C:\path\to\portable-release"
$env:REQUIRE_RELEASE_SIGNATURE = "1"
python -m unittest discover -s tests -p test_release_contract.py -v
Remove-Item Env:RELEASE_DIR, Env:REQUIRE_RELEASE_SIGNATURE
```
Upload all 6 files unchanged to the GitHub Release tagged `v<version>`. CI `package-smoke` continues running `make_release.py` in unsigned staging mode and validates signing/verification using ephemeral keys in unit tests.

## Tiếng Việt

### 1. Chuẩn bị phiên bản

1. Sửa `APP_VERSION` trong `app.py`, ví dụ `APP_VERSION = "1.5.4"`.
2. Chuyển ghi chú dưới `## [Unreleased]` trong `CHANGELOG.md` sang mục mới `## [1.5.4] - YYYY-MM-DD`. `tests/test_release_contract.py` sẽ báo lỗi nếu `APP_VERSION` khác tiêu đề phiên bản mới nhất trong changelog.
3. Chạy kiểm tra:

   ```powershell
   python -m py_compile app.py automate.py tools/make_release.py
   python -m unittest discover -s tests -v
   node --check static/app.js
   node --check static/workbench.js
   node --check static/sakuga-vfx.js
   node --test tests/*.js tests/frontend/*.test.mjs
   python tools/workbench_qa.py --output "$env:TEMP\vietsub-workbench-qa"
   ```

   Kiểm thử UI cần Chromium của Playwright (`python -m playwright install chromium`) và FFmpeg/FFprobe trong `PATH`. Cấu hình/media dùng thư mục tạm; hàng đợi dùng fixture. Mở ảnh 1280×720 và 1920×1080 trước commit để kiểm tra nút bị che và chữ tràn pane. CI lưu report cùng ảnh dưới dạng artifact.

4. Commit, push lên `main` rồi chờ workflow **Tests and package smoke** chạy xanh.

### 2. Lấy hai file release

Chọn một trong hai nguồn:

- **Bản build của CI (khuyên dùng).** Mở lượt chạy workflow của đúng commit sẽ gắn tag và tải artifact `VietSub-Studio-Portable-v1.5.4-release-assets`. GitHub luôn bọc artifact trong thêm một lớp ZIP: giải nén vào một thư mục trống rồi dùng hai file bên trong. Không bao giờ upload chính file ZIP của artifact. Artifact hết hạn theo thời gian lưu của repository (mặc định 90 ngày).
- **Build trên máy.** Chạy `build_portable.bat`. Script build EXE, ghi hai file vào `release\` và kiểm tra bằng `tests/test_release_contract.py`.

Kết quả phải đúng hai file:

```text
VietSub-Studio-Portable-v1.5.4.zip
VietSub-Studio-Portable-v1.5.4.zip.sha256.txt
```

Để kiểm tra một thư mục chỉ chứa hai file này, chạy từ thư mục gốc repository ở đúng commit đã gắn tag:

```powershell
$env:RELEASE_DIR = "C:\duong\dan\thu-muc"
python -m unittest discover -s tests -p test_release_contract.py -v
Remove-Item Env:RELEASE_DIR
```

### 3. Phát hành

1. Tạo tag `v1.5.4` trên commit đó, bằng `git tag v1.5.4` và `git push origin v1.5.4`, hoặc tạo ngay trong form release của GitHub.
2. Tạo GitHub Release cho `v1.5.4`, dán mục 1.5.4 của `CHANGELOG.md` và đính kèm hai file, không đổi tên, không nén lại, không sửa nội dung.
3. Publish thành release bình thường. Trình cập nhật đọc `releases/latest`, nên không thấy bản nháp (draft) hay pre-release.

### 4. Kiểm tra sau khi phát hành

1. Trang release có đúng hai file với đúng tên ở trên.
2. Trên máy thử, mở một bản portable cũ (ví dụ v1.5.3) từ thư mục có quyền ghi. Banner cập nhật phải có nút **Tải & cài ngay**. Cài thử và xác nhận app tự mở lại với phiên bản mới.
3. Nếu bản cũ mở GitHub thay vì tự cài, hãy so tên file và cấu trúc ZIP với hợp đồng bên dưới. Sửa file ngay trên release đó; chỉ phát hành phiên bản mới khi chính EXE bị sai.
4. Tuỳ chọn: cập nhật số phiên bản trên landing page (`landing-page/components/landing/data.ts`), rồi chạy `npm run lint`, `npm run typecheck` và `npm run build` trong `landing-page`.

### Hợp đồng với trình cập nhật

Các bản đã phát hành phụ thuộc vào từng điểm dưới đây. `tools/make_release.py` tạo đúng định dạng này và `tests/test_release_contract.py` kiểm tra nó.

- Release đã publish (không phải draft hay pre-release), gắn tag `v<phiên bản>`, và phiên bản cao hơn release trước.
- ZIP tên `VietSub-Studio-Portable-v<phiên bản>.zip`, không quá 512 MiB, chứa `VietSub Studio/VietSub Studio.exe` (file thực thi Windows bắt đầu bằng `MZ`), `VietSub Studio/SHA256.txt`, `VietSub Studio/LICENSE` và `VietSub Studio/HUONG_DAN_SU_DUNG.txt`.
- File checksum tên `VietSub-Studio-Portable-v<phiên bản>.zip.sha256.txt`, gồm một dòng: SHA256 64 ký tự của ZIP, hai dấu cách, rồi tên ZIP.
- Không bao giờ phát hành ZIP phẳng thiếu thư mục `VietSub Studio/`, file checksum tên `.zip.sha256`, hoặc file ZIP của artifact CI. Release 1.5.3 hỏng tự cập nhật cho các bản 1.3.0 đến 1.5.2 chính vì lỗi này.
- `build-manifest.json`, `dependencies.txt` và file EXE rời thuộc artifact `VietSub-Studio-build-info-<commit>`. Trình cập nhật không cần chúng trên release.

### Ký Ed25519 & Phát hành tự động (2 quy trình song song)

Từ phiên bản hỗ trợ tự cập nhật 1-click cho **cả bản Portable (`.zip`) lẫn bản cài đặt Windows Setup (`.exe`)**, trình cập nhật trong app (`vietsub/desktop/updater.py`) áp dụng fail-closed **HTTPS + SHA-256 + Ed25519** đối chiếu khóa công khai nhúng cứng `RELEASE_PUBLIC_KEYS` trên trọn bộ **6 tệp release**:

```text
VietSub-Studio-Portable-v<version>.zip
VietSub-Studio-Portable-v<version>.zip.sha256.txt
VietSub-Studio-Portable-v<version>.zip.sig
VietSub-Studio-Setup-v<version>.exe
VietSub-Studio-Setup-v<version>.exe.sha256.txt
VietSub-Studio-Setup-v<version>.exe.sig
```

- **Quy trình 1 — Tự động hoàn toàn qua GitHub Actions Secrets (Khuyến nghị):**
  1. Nạp 2 secret trong **Settings → Secrets and variables → Actions** (bật 2FA và bảo vệ tag `v*`):
     - `RELEASE_SIGNING_KEY`: nội dung tệp PEM private key Ed25519 đã mã hóa passphrase (PEM nhiều dòng hoặc mã hóa base64 1 dòng; **tuyệt đối không commit private key vào Git**).
     - `RELEASE_SIGNING_PASSPHRASE`: mật khẩu mở khóa `RELEASE_SIGNING_KEY`.
  2. Sau khi cập nhật `APP_VERSION`, `CHANGELOG.md` và chờ workflow **Tests and package smoke** trên `main` xanh 100%, chỉ cần gắn và đẩy tag `git tag v<version> && git push origin v<version>`.
  3. `.github/workflows/release.yml` sẽ tự động build song song Portable + Setup Installer (`contents: read`), sau đó job `publish-release` (`contents: write`) tải artifact vào `release-dist/`, ghi khóa tạm trong `${{ runner.temp }}` (quyền `0600`), ký đồng thời `.zip.sig` & `.exe.sig` qua `--passphrase-env RELEASE_SIGNING_PASSPHRASE`, xác minh lại bằng `tools/sign_release.py verify --require-checksum`, xóa vĩnh viễn khóa tạm trong bước `if: always()`, trích xuất ghi chú từ `CHANGELOG.md` và tự tạo/cập nhật GitHub Release kèm đủ 6 tệp.
- **Quy trình 2 — Ký offline thủ công trên máy (Dự phòng):**
  1. Tải và giải nén 2 artifact của lượt chạy release vào cùng 1 thư mục `release-dist\`.
  2. Chạy ký tương tác (nhập passphrase ẩn qua `getpass`, không truyền mật khẩu trên dòng lệnh):
     ```powershell
     python tools/sign_release.py sign --release-dir "C:\duong\dan\release-dist" --key "$env:USERPROFILE\.vietsub-signing\release-ed25519.pem"
     python tools/sign_release.py verify --release-dir "C:\duong\dan\release-dist" --require-checksum
     ```
  3. Tải đủ 6 tệp (không đổi tên/nén lại) lên GitHub Release của tag `v<version>`.

### Windows Setup Installer, Winget, cắt font & kênh Beta

- **Cắt gọn font khi đóng gói:** `build_portable.bat`, `build_app.bat`, `build_installer.bat` và các workflow CI tự động chạy `python tools/subset_fonts.py --output build_fonts_subset --clean` rồi truyền `VIETSUB_SUBSET_FONTS_DIR=build_fonts_subset` cho `VietSub Studio.spec`. Font gốc trong `static/fonts/` được giữ nguyên trong Git; bản cắt giảm dung lượng bộ font từ ~18,5 MB xuống ~6,2 MB mà vẫn giữ đủ bảng chữ cái tiếng Việt (NFC + NFD), ASCII, ký tự phụ đề phổ biến, chữ Hán giản thể (GB2312), chữ phồn thể thông dụng (Big5 Level 1) và Kana.
- **Bộ cài đặt Windows (Inno Setup 6) & tự cập nhật 1-click:** Chạy `build_installer.bat` (hoặc `VIETSUB_BUILD_LAYOUT=onedir` rồi `python tools/build_installer.py --source "dist_installer/VietSub Studio" --output release_installer --clean --winget-output release_winget`). Đầu ra gồm `VietSub-Studio-Setup-v<version>.exe` và `.exe.sha256.txt` dùng công thức `packaging/installer/VietSubStudio.iss` (hỗ trợ `/CURRENTUSER`, `/ALLUSERS`, `CloseApplications=force`, `RestartApplications=yes` và tệp dấu `.vietsub-installer` giúp trình cập nhật nhận diện chế độ `installer` và chạy nâng cấp im lặng an toàn sau khi xác thực SHA-256 + Ed25519).
- **Winget manifest:** `tools/generate_winget_manifest.py` sinh bộ 4 file manifest chuẩn Winget 1.6.0 (`packaging/winget/templates/`) tại `release_winget/manifests/q/qvinh8726/VietSubStudio/<version>/` (gồm locale `en-US` và `vi-VN`). Kiểm tra bằng `winget validate --manifest ...` trước khi mở PR lên `microsoft/winget-pkgs`.
- **Workflow phát hành:** `.github/workflows/release.yml` chạy khi push tag `v*` (tự build + ký + đăng GitHub Release) hoặc chạy tay `workflow_dispatch` (chế độ dry-run build artifact, không tạo Release).
- **Bản thử nghiệm (Beta / pre-release):** Khi push tag có hậu tố `-` (ví dụ `v4.2.0-beta.1`), workflow tự đánh dấu **Pre-release** (`--prerelease`). Chỉ người dùng bật "Nhận bản thử nghiệm (Beta / pre-release)" trong Thiết lập mới nhận thông báo; cả bản Portable lẫn Setup Installer đều hỗ trợ tự cập nhật 1-click khi bản pre-release có đủ 3 tệp ký Ed25519 tương ứng.
