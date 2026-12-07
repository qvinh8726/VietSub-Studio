# Security Policy / Chính sách bảo mật

## Supported version

Security fixes currently target the latest release only.

## Reporting a vulnerability

Do not publish credentials, Notebook URLs, private video links, cookies, browser-profile data, or other sensitive information in a public issue. Send a private report through GitHub's security advisory feature when available, or contact the maintainer through the profile linked on the repository.

Include the affected version, reproduction steps, impact, and a minimal proof of concept that does not contain real user data.

## Báo cáo lỗ hổng

Không đăng công khai mật khẩu, link Notebook riêng, link video riêng tư, cookie, dữ liệu profile trình duyệt hoặc thông tin nhạy cảm trong Issue. Hãy dùng tính năng báo cáo bảo mật riêng tư của GitHub khi có thể, hoặc liên hệ maintainer qua hồ sơ GitHub của repository.

Báo cáo nên có phiên bản bị ảnh hưởng, các bước tái hiện, mức độ tác động và ví dụ tối thiểu không chứa dữ liệu thật của người dùng.

## Data handling summary / Tóm tắt xử lý dữ liệu

- Videos are downloaded on the user's computer; Douzy is no longer used. Douyin's public share page is read over HTTP first. Douyin and Kuaishou pages are otherwise opened in the automation browser (Google Chrome by default, or Microsoft Edge or a custom Chromium `.exe`) with the app's own profile in the config folder (`chrome_debug_profile`, `edge_debug_profile` or `custom_browser_profile`), never the user's everyday profile, and the app reads the video address that the page itself receives; it does not re-implement the platforms' request signatures.
- The automation browser only starts when Gemini Notebook, a download or a login button needs it. It is started with `--remote-debugging-port=0`, so its DevTools endpoint listens on a random loopback port that the app reads back from `DevToolsActivePort` in its own profile, and Chrome's DevTools origin check stays on (`--remote-allow-origins` is not used). The endpoint has no authentication of its own: a program already running under the same Windows account can find the port and drive that browser, including the sessions signed in inside the app's profile. Before each use the app checks that the process on the port is the selected browser executable started with the app's own `--user-data-dir`; a browser that is not the app's own is never driven and never closed. The status request to the port bypasses system and VPN proxies. Xiaohongshu, Bilibili, TikTok, and YouTube use the bundled yt-dlp. An old Douzy library database is only read, to reuse videos it already holds.
- Share links are resolved over HTTP, and every redirect must stay on the platform's own hosts. Profile, playlist, collection, and livestream links are rejected.
- Cookies are kept in a per-domain cookie jar, so a platform's cookies are only sent to that platform's hosts. The browser profile cookies reach yt-dlp through a temporary Netscape file that is deleted after the download, and YouTube never receives them; `--cookies-from-browser` is never used. A user-chosen `cookies.txt` is copied to a temporary file for yt-dlp, so the original is never modified.
- Optional per-platform Cookie headers are encrypted with Windows DPAPI, like API keys, and the settings endpoint only reports whether one is saved.
- OCR is delegated to the locally installed VideOCR CLI.
- Subtitle text is submitted either to the user's Gemini Notebook through the local automation browser session or to the OpenAI-compatible API provider the user configured.
- Notebook mode needs no API key, and VietSub Studio does not bundle Google credentials. API keys are encrypted with Windows DPAPI and saved per provider and Base URL host; the API client refuses redirects, so a key is only sent to the host it was saved for.
- At startup the app asks `api.github.com` for the latest release (or the GitHub releases list including pre-releases when the Beta channel toggle is enabled in Settings; drafts are always ignored), unless "Tự kiểm tra bản mới khi mở app" is switched off in Settings; then it contacts GitHub only when the user presses "Kiểm tra bản mới ngay". Release files are downloaded only when the user installs an update, and pre-release updates must pass the same SHA-256 and Ed25519 signature checks as stable releases.
- Packaged settings are stored locally under `%APPDATA%\VietSub Studio`. The same folder holds `jobs.sqlite3`, a local history of Auto Edit tasks (action, status, error text, output path). It is never uploaded. The app treats what it reads back from it as untrusted: the history API returns no file paths, and an output file is only served for a task that is live or restored through its project manifest, which checks that the path lies inside the project folder.
- The local Flask control plane binds to loopback and requires a fresh per-launch capability token for API requests; Host, Origin, Fetch Metadata, path, and mutation content-type checks are also enforced. The desktop window uses a random port; `--server` mode listens on the fixed port 5000.
- Threat model of that token: the checks stop other websites open in a browser from calling the API. In the desktop window the page is served without the token and receives it over the native pywebview bridge, so a local process that fetches the page over loopback does not obtain it. In `--server` (browser) mode the token is embedded in the page, and any local process that can reach port 5000 can read it. Neither mode protects against a program that can read the app's memory or drive its automation browser. Do not run the app on a shared or untrusted machine.
- In the desktop window, a local MP4 or MKV is picked through the native file dialog and read in place; its container header is checked first. In browser mode, MP4 uploads are capped at 8 GiB and must contain an MP4 `ftyp` container header before being admitted to managed cache.
- The self-updater only accepts release files from the official repository. Before it replaces the executable, the downloaded ZIP must match the release checksum file (`.zip.sha256.txt`) and the size and digest GitHub reports, the EXE inside must match the bundled `SHA256.txt`, and an Ed25519 signature (`.zip.sig`) over the version, file name and ZIP hash must verify against a public key embedded in the app (`vietsub/updater.py`). The signing key is kept offline and a release without a valid signature is refused, so a compromised publisher account alone cannot push an update to existing installs.
- Not covered: the first download from GitHub, and Windows code signing. The executable has no Authenticode signature, so SmartScreen still warns; compare the published SHA-256 before the first run (see README).
