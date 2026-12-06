# Changelog

All notable changes to VietSub Studio are documented here.

## [Unreleased]

### Hàng đợi

- Hàng đợi VietSub và hàng đợi Publish Hub nay lưu trong `jobs.sqlite3` thay cho hai file JSON. Lần mở đầu tiên, `workflow_queue.json` và `upload_queue.json` được nhập tự động rồi giữ lại dưới tên `*.migrated`; không job nào bị mất.
- Hàng đợi hiện theo trang 50 job. Job đang chạy có thanh tiến độ thật và thời gian còn lại ước tính ("còn khoảng 3 phút").
- Giao diện nhận thay đổi qua luồng sự kiện `/api/events` thay vì hỏi máy chủ mỗi giây; mất luồng thì tự quay về cách cũ rồi nối lại.

### Sửa lỗi

- Bản EXE chạy với `VIETSUB_STUDIO_CONFIG_DIR` (bản chạy thử, bản đặt cạnh nhau) không còn tự tạo shortcut ngoài Desktop, vốn ghi đè shortcut đang có.

### Từ điển

- Thiết lập → Dịch thuật & Từ điển có hai nút "Xuất ra file" và "Nhập từ file…" để chép các bộ từ điển sang máy khác. Nhập chỉ thêm bộ mới (tên trùng được đánh số), không bao giờ sửa bộ đang có; file sai thì không có gì được lưu.

### Tự động hoá

- Thêm mô tả OpenAPI của API cục bộ, sinh từ bảng route: `GET /api/openapi.json` và bản lưu `docs/openapi.json` (83 đường dẫn, 94 thao tác). Tài liệu liệt kê đường dẫn, phương thức, tham số và header token; chưa mô tả nội dung request và response.

### Đóng gói

- Chỉ còn một file spec (`VietSub Studio.spec`) cho cả hai kiểu đóng gói, chọn bằng `VIETSUB_BUILD_LAYOUT=onefile` hoặc `onedir`. Tắt nén UPX để giảm cảnh báo nhầm của phần mềm diệt virus và để kết quả build không phụ thuộc việc máy build có cài UPX hay không.

### Thiết lập

- Thêm nút "Xuất gói chẩn đoán": tạo file ZIP trong thư mục cấu hình gồm phiên bản app và công cụ, thiết lập không nhạy cảm và phần cuối nhật ký đã che bí mật, để gửi kèm khi báo lỗi.
- Thêm công tắc "Tự kiểm tra bản mới khi mở app" và nút "Kiểm tra bản mới ngay". Khi tắt, app không kết nối GitHub lúc mở. Nhãn phiên bản không còn ghi "mới nhất" khi app chưa kiểm tra được.

### Phụ đề (công cụ mới)

- Trình sửa SRT có menu "Công cụ": kiểm tra câu khó đọc, giãn câu đọc quá nhanh, dời toàn bộ mốc thời gian, xuất WebVTT và SRT song ngữ vào thư mục dự án.

### Hiệu năng

- Hàng đợi VietSub không còn kiểm kê lại file của mọi job mỗi lần thay đổi: dung lượng của job đã kết thúc được dùng lại khi file không đổi. Với 500 job, mỗi lần chụp hàng đợi giảm từ khoảng 0,49 giây xuống 0,02 giây.

### Auto Edit

- Lịch sử tác vụ Auto Edit được ghi bền vào `jobs.sqlite3` trong thư mục cấu hình. Tác vụ đang chạy lúc app bị đóng được ghi nhận là "bị gián đoạn" ở lần mở sau. API mới `GET /api/editor/history` trả danh sách tác vụ gần đây (không kèm đường dẫn file); giao diện cho danh sách này sẽ có ở bản sau.

### Phụ đề

- Trình sửa SRT, lồng tiếng TTS và bộ ghi phụ đề ASS dùng chung một bộ đọc SRT. File mà trình sửa nhận (ví dụ mốc giờ 1 chữ số) nay cũng được TTS và render nhận; file hỏng (thiếu dòng trống giữa hai câu, ký tự điều khiển) bị cả ba từ chối với cùng một quy tắc.

### Bảo mật

- Trong cửa sổ desktop, token API không còn nằm trong trang HTML: trang nhận token qua cầu nối native của pywebview, nên chương trình khác tải trang qua loopback không đọc được token. Chế độ `--server` giữ nguyên cách cũ.
- Ngoài Windows, app từ chối lưu API key, cookie và token thay vì ghi dạng văn bản thường (`plain:`); giá trị `plain:` đã lưu trước đây vẫn đọc được.
- Trình duyệt tự động hoá không còn mở cổng DevTools cố định `9222` kèm `--remote-allow-origins=*`: trình duyệt tự chọn một cổng loopback ngẫu nhiên, app đọc lại cổng đó từ profile riêng, và lớp kiểm tra Origin của Chrome được giữ nguyên.
- CSP không còn `'unsafe-inline'` cho style: hai thuộc tính `style` nội tuyến cuối cùng trong giao diện đã chuyển thành class CSS.

### Phụ thuộc và CI

- Nâng `requests` lên 2.34.2 (vá PYSEC-2026-2275), `playwright` lên 1.64.1, `pyinstaller` lên 6.22.3; các action `checkout`, `setup-python`, `upload-artifact` lên v7.
- CI có thêm job `static-checks`: Ruff và Bandit chạy theo baseline (chỉ chặn phát hiện mới, chưa định dạng lại mã), `pip-audit` kiểm tra các phụ thuộc đã ghim. `pyproject.toml` khai báo `requires-python >= 3.12`.

### Tài liệu

- `HUONG_DAN_SU_DUNG.txt` được viết lại bằng tiếng Việt có dấu (UTF-8 kèm BOM). `SECURITY.md` mô tả đúng chuỗi kiểm tra của trình cập nhật, cổng DevTools ngẫu nhiên và giới hạn của token loopback. Bỏ một link chết trong `docs/AUTO_EDIT_GUIDE.md`.

### Dọn dẹp

- Gỡ toàn bộ mã sidecar Douzy và lớp tương thích v1.5.x không còn được gọi (13 hàm, 308 dòng trong `app.py`). App vẫn đọc thư viện Douzy cũ để liệt kê và dùng lại video đã tải, nhưng không còn ghi vào cơ sở dữ liệu của Douzy.
- Các lời gọi MD5 dùng để ký request theo giao thức CapCut được đánh dấu `usedforsecurity=False`; giá trị băm không đổi.

### Thiết lập

- **Thư mục VideOCR:** app tự dò VideOCR ở các nơi cài thông dụng và cho chọn thư mục cài trong Thiết lập, thay cho đường dẫn khoá cứng `C:\Program Files\VideOCR`.

### Giao diện

- Thang cỡ chữ thống nhất 12/13/14/16 px thay cho 11 cỡ chữ lẻ (đa số 11–11,5 px); trạng thái disabled dễ nhận hơn; hàng đợi trống gọn hơn; rà lại nhãn; bỏ các nhãn nội bộ "Upload · Phase 3" và "WORKSPACE 0x" (PR #24).
- Tương phản đạt WCAG AA: chữ trên nút chính đổi sang màu tối (5,92:1 thay cho 3,18:1), chữ phụ `--text-3` sáng hơn (4,59:1 trên bề mặt tối nhất). Cửa sổ native dùng cùng màu nền tối với giao diện để không chớp sáng lúc mở app.
- Publish Hub và Auto Edit không còn để lộ dữ liệu kỹ thuật thô: giờ hẹn đăng hiện dạng ngày giờ Việt Nam thay cho số epoch, mã pha nội bộ được dịch, mã tác vụ 32 ký tự chuyển vào nút "Sao chép mã".

### Hiệu năng

- **Render khung dọc:** nền mờ của chế độ reframe 9:16 được tính trên bản thu nhỏ (1/4 hoặc 1/2 tuỳ độ mờ) rồi phóng lại đúng canvas, thay cho boxblur ở độ phân giải đầy đủ. Đo trên clip tổng hợp: nhanh hơn 2,1–2,8 lần, SSIM từ 0,992 trở lên so với kết quả cũ.
- **Luồng filter khi render:** lệnh render video không còn ép `-filter_complex_threads 1`. Đầu ra filter trùng khớp từng bit với trước đây; thời gian render giảm 1,4–1,9 lần tuỳ kịch bản trên máy đo. Pipeline ghép audio TTS giữ nguyên cờ vì đo không thấy lợi.
- **NVENC:** lệnh dò encoder dùng khung 256×256 thay cho 128×128, vốn bị GPU NVIDIA đời mới từ chối nên chế độ Tự động lặng lẽ rơi về CPU. Ô tiến độ Auto Edit hiện rõ đang mã hoá bằng `GPU NVENC` hay `CPU x264`. Mức chất lượng NVENC giữ `-cq 23` như v2.1.0: đo trên footage thật, `-cq 28` cho SSIM thấp hơn `libx264 -crf 20`.

## [2.1.0] - 2026-11-25

### Bảo mật & Cập nhật 1-click

- Áp dụng xác thực chữ ký số **Ed25519 fail-closed** cho trình cập nhật (`vietsub/updater.py`): nhúng sẵn khóa công khai release chính thức (`47fad5684b02ccba`), kiểm tra nghiêm ngặt `key_id == sha256(public_key)[:16]`, yêu cầu đủ 3 tệp `.zip`, `.zip.sha256.txt` và `.zip.sig`, và bổ sung tự kiểm tra RFC 8032 (`--self-check-crypto`) khi đóng gói EXE. Kèm công cụ ký ngoại tuyến `tools/sign_release.py` (không lưu private key trong repo hay CI).
- Siết biên bảo vệ chế độ thực (`TESTING=False`): bắt buộc CSRF token `X-VietSub-Token`, kiểm tra `Host`/`Origin`/Fetch-Metadata và strict JSON trên toàn bộ API mới/cũ; khóa cửa sổ bàn giao giữa hàng đợi VietSub, Auto Edit và Publish Hub khi đang cài cập nhật.
- Mở rộng mã hóa Windows DPAPI cho API key, cookie và OAuth2 token YouTube; bổ sung bộ lọc log/lỗi tập trung `vietsub/redaction.py` để ẩn bí mật, token và đường dẫn cá nhân khỏi log đĩa, `/api/progress` và phản hồi lỗi.

### Publish Hub v2

- Mặc định bật chế độ **Bán tự động (`Assisted Upload`)**: điền sẵn video, tiêu đề, mô tả, hashtag và dừng tại bước rà soát cuối để người dùng tự xác nhận đăng, giảm rủi ro đăng nhầm hoặc bị nền tảng chặn tự động hóa.
- Bổ sung **Debug Mode + Playwright Trace** có ký HMAC để chẩn đoán lỗi giao diện nền tảng cục bộ; tách bộ selector ra `vietsub/uploader/selectors.json` hỗ trợ ghi đè nóng qua `selectors.override.json` mà không cần build lại ứng dụng.
- Thêm nút **Dọn đã xong** (`DELETE /api/uploader/queue/finished`) chỉ xóa các job đã hoàn tất/lỗi/hủy và luôn bảo toàn job đang chạy hoặc `uncertain`.
- Bổ sung tùy chọn **YouTube Data API v3** (OAuth2 PKCE + Resumable Upload bằng `requests` sẵn có, không thêm thư viện nặng làm phình kích thước EXE).

### Biên tập & Tự động hóa

- **Từ điển thuật ngữ & xưng hô (Glossary):** Quản lý nhiều bộ từ điển lưu nguyên tử tại `glossaries.json`, tự chèn vào prompt dịch và hỗ trợ áp dụng 1-click trực tiếp lên bản SRT hiện hành.
- **Trình sửa SRT trực tiếp & Live Preview:** Chỉnh sửa nội dung/timecode ngay trong Workspace Auto Edit đồng bộ 2 chiều với Video Player, hiển thị phụ đề/banner trực tiếp trên khung preview, tự sao lưu `.bak` để hoàn tác và hiển thị cảnh báo `srt_stale_assets` khi bản render/TTS cũ hơn SRT.
- **Phụ đề động ASS (`static`, `karaoke_highlight`, `word_pop`):** Hỗ trợ hiệu ứng làm nổi bật theo từ kiểu TikTok/CapCut ngay trong bộ render FFmpeg/libass.
- **Hồ sơ Kênh (Channel Presets), Chạy 1 mạch (Auto Pipeline) & AI gợi ý Hook:** Gom trọn bộ từ điển, cấu hình Auto Edit và danh sách tài khoản Publish Hub vào từng Hồ sơ kênh (tự động đồng bộ Glossary khi đổi kênh); bật chuỗi tự động `VietSub → Auto Edit → Publish Hub` ngay trên thẻ Hàng đợi; dùng AI gợi ý các câu Hook ngắn để áp 1-click lên Top Banner.

### Giao diện Neutral Studio Dark & Ổn định

- Thiết kế lại toàn bộ giao diện desktop sang thang màu **Neutral Studio Dark** (`#111214 → #16181c → #1d2026 → #262a32`) với một màu nhấn chủ đạo Studio Blue (`#4c8bf5`), viền siêu mảnh `1px` và thanh cuộn gọn.
- Giải quyết triệt để lỗi nghẽn/tràn bố cục ở `1280×720` trên cả 3 Workspace: Hàng đợi VietSub luôn hiển thị thoáng kể cả khi mở Crop OCR; Auto Edit hiển thị đồng thời Video + Trình sửa SRT với thứ tự lớp overlay chặt chẽ; Hàng đợi Publish Hub bỏ giới hạn chiều cao `32%` và hết tràn nút.
- Tổ chức lại Ngăn Thiết lập thành 3 tab độc lập (**Chung · Dịch & Từ điển · Hồ sơ kênh**), giữ nguyên 115 legacy DOM IDs, sửa lỗi mất biểu tượng nút thu gọn Console và tiết chế mật độ hiệu ứng Sakuga VFX.
- Gộp toàn bộ bản vá ổn định đồng thời (concurrency, queue lock, async race DOM/IME) và kiểm chứng mở rộng qua 218 bài test JS, 868 bài test Python/Playwright cùng 5 kịch bản QA đa độ phân giải.

## [2.0.2] - 2026-11-20

### TTS song song, cache và độ ổn định

- Tái sử dụng HTTP/TLS qua `requests.Session` và connection pool; tổng hợp mặc định 3 câu CapCut hoặc 5 câu Edge đồng thời, với giới hạn cấu hình an toàn. Giảm tải khi HTTP 429, polling thích ứng 0,15 → 0,25 → 0,4 → 0,8 giây, deadline CapCut tổng 20 giây/câu và kiểm tra hủy mỗi 50 ms khi chờ.
- Cache audio thô theo provider/giọng/text chuẩn hóa/tốc độ tổng hợp gốc, giữ resource ID của giọng tùy chỉnh. Đổi pitch/tốc độ cục bộ, nghe thử và xuất Draft cùng dự án tái sử dụng cache; audio hỏng được loại bỏ và fallback theo câu. Adapter tùy chỉnh chưa hỗ trợ đồng thời vẫn được gọi tuần tự.
- Chuẩn hóa và ghép FFmpeg bằng filter script theo lô mặc định 25 câu, giữ thứ tự/timestamp, progress số câu và output tốt trước đó khi hủy/lỗi. Form TTS lấy đúng lựa chọn chưa lưu; log nêu trạng thái HTTP/poll và lý do fallback.
- Benchmark offline 85 câu với độ trễ provider giả lập 150 ms/câu và FFmpeg thật: tuần tự 24,59 s, CapCut 3 worker 5,74 s (4,28×), Edge 5 worker 4,03 s (6,10×); tiến trình audio giảm 255 xuống 8. Đây không phải cam kết tốc độ dịch vụ live.

### Pitch riêng track giọng đọc

- UI mới áp dụng cao độ riêng TTS trước mix/ducking; original/BGM giữ tông tự nhiên khi đổi tốc độ video. Thêm nhãn rõ phạm vi, chip nhanh và mẫu nghe thử ba giây dùng câu đầu có nội dung/cache.
- CapCut Draft bake cao độ riêng TTS, giữ native speed và không bật tone-modify cho bản phối. Payload/manifest cũ thiếu alias `tts_change_pitch` giữ hành vi legacy; lưu/chạy từ UI mới chuyển sang phạm vi TTS. Giữ 115 DOM IDs và các hợp đồng API hiện có.

### Tài liệu, repository và phát hành

- Viết lại README tiếng Việt với ba workspace, yêu cầu/thao tác thực tế, portable/SHA256/updater, hướng dẫn source/build, FAQ và credits Sakuga VFX. Đồng bộ landing page và link tải sang v2.0.2.
- Dọn ba tài liệu lịch sử đã kiểm tra tham chiếu, bổ sung ignore cho QA artifacts; giữ cấu hình, profile, hàng đợi, dữ liệu người dùng và công cụ QA còn sử dụng. Bằng chứng nằm trong `docs/v2.0.2-cleanup-audit.md`.
- Bổ sung regression concurrency/throttle/cache/cancellation, HTTP pooling và đo tần số để kiểm chứng pitch không đổi BGM; CI chạy cả test frontend lẫn test Node ở root tests. Giữ hợp đồng portable ZIP + `.zip.sha256.txt`; không đóng gói runtime AI/model tùy chọn.
- CapCut/Edge là dịch vụ online không chính thức; QA bản này dùng provider mô phỏng, không xác nhận uptime live hoặc import thực tế vào CapCut desktop. Lịch Publish Hub vẫn cần app/máy/mạng hoạt động.

## [2.0.1] - 2026-11-19

### Creator Workbench integration

- Builds on the released v2.0.0 three-module Creator Workbench: VietSub with Bulk Delete and headless Chrome, Auto Edit with CapCut TTS/NVENC and CPU fallback, and the six-platform Publish Hub with independent profiles and local schedules.
- Refined the desktop into three panes with keyboard-accessible Inspector tabs, preserved workspace/project state and all 115 legacy DOM IDs. Finite Sakuga feedback respects reduced motion and stops when idle or hidden.

### Auto Edit — speed, audio and experimental CapCut Draft

- Added one-click speed/pitch presets, 0.5–2× global speed, independent ±12-semitone pitch and a toggle to change audio pitch with playback speed. Video, subtitles, original audio/BGM and TTS share the adjusted timeline; audio extraction and TTS exports apply the same effects.
- Added a bounded three-second audio preview, optional BGM ducking, file-identity-based metadata caches and cached encoder/catalog detection. Cancellation removes only the current task's temporary outputs and preserves earlier successful exports.
- Added experimental CapCut Draft ZIP export through the cancellable Auto Edit queue. The bundle includes prepared media, desktop draft JSON and relinking instructions; speed and the pitch-with-speed toggle remain editable, while semitone pitch, visual edits and the audio mix are baked into the video. Automated QA verifies JSON/ZIP contents, not import into CapCut desktop; cross-version compatibility is not guaranteed.

### Landing page — Soft Cinema

- Redesigned `landing-page/` with warm paper/ink tones, cinematic imagery, an interactive three-workspace showcase, refreshed feature/FAQ/download content and responsive layouts.
- Added reduced-motion handling and reusable browser, accessibility and animation-lifecycle QA scripts. Generated screenshots, JSON reports and local QA notes stay outside source control.
- Aligned the landing copy and download links with v2.0.1 and experimental CapCut Draft export, including optional-runtime and platform limitations.

### QA and release

- Added speed/audio/CapCut Draft and motion regressions, three-resolution local FFmpeg/browser acceptance and portable asset checks. Updated earlier QA scripts to navigate Inspector tabs, use the offline catalog fixture and verify controls inside scroll panes.
- Added landing lint/typecheck/build and speed/pitch/Draft acceptance to Windows CI; portable smoke checks include the new motion stylesheet. No live account uploads or live TTS are performed by these checks.
- Preserved the updater ZIP/checksum contract and excluded scratch files, profiles/cookies, user media, caches and QA outputs from commits and release packages.
- Published this integration as v2.0.1 so existing v2.0.0 installations can receive it through the updater. The previously published v2.0.0 tag and assets remain unchanged.

## [2.0.0] - 2026-11-19

### Creator Workbench — 3-in-1

- VietSub, Auto Edit and Multi-Platform Publish Hub now share the fixed-height Fluent-style workspace shell, local fonts, Sakuga effects and versioned project manifests. All 115 legacy DOM IDs and VietSub API contracts are preserved.
- Publish Hub manages independent account profiles for TikTok, YouTube, Facebook Page/Meta Business Suite, Douyin, Bilibili and Xiaohongshu. Explicit headed manual login/finish and headless session checks use separate persistent profiles, OS-backed profile locks and private storage snapshots; no credentials appear in project manifests or public APIs.
- Added edited-video handoff or managed MP4 import, metadata editing/saving and explicit AI proposals from Vietnamese SRT, account multi-selection, visibility capability checks, and local scheduled queues with explicit timezone offsets/Asia-Saigon UI. Local scheduling requires the app and machine to be running.
- Upload jobs are durable and failure-isolated per account. A checkpoint precedes the irreversible submit click; restart or missing confirmation after that point becomes `uncertain` and requires reconciliation before retry. Cancel never claims to retract an already-published video. Screenshots are local, scoped and signed; unsupported privacy modes never silently become public.
- Browser adapters use platform-specific upload/form/confirmation flows and fail closed on changed UI, login walls, CAPTCHA, legal defaults or missing identity. No production account uploads were performed for release QA. Supported modes differ by platform and are documented; Facebook targets Page/Business Suite, not arbitrary personal profiles.
- Optional heavy AI runtimes remain external/lazy; the default portable build excludes ONNX/Demucs/torch and retains independent FFmpeg/CapCut functionality.

### QA and release

- Added uploader profile/browser/adapter/queue/API and Publish Hub frontend regressions, three-resolution Playwright QA with real local persistence and mocked external upload effects, existing VietSub/Auto Edit regressions, and portable build/smoke coverage. Live platform success is not inferred from mock tests.
- Preserved the existing updater ZIP layout/checksum contract. Release artifacts do not include scratch files, profiles/cookies, user media, build caches or QA screenshots.

### Creator Workbench v2.0.0 — Phase 2 Auto Edit

- Added a separate `vietsub.editor` service/queue and real Auto Edit workspace: inherited source crop with pointer/keyboard/numeric adjustments; boxblur, edge-safe delogo and rounded translucent solid bars; SRT-to-ASS with bundled fonts/presets, crop-aware placement, outline/shadow/background; fixed banners, PNG watermark/opacity/corners and exact 9:16 blurred-background reframing.
- Added FFmpeg render/extract workers with live percent/FPS, cancellation, validated unique MP4/WAV/MP3 outputs, actual NVENC encode probing and CPU fallback. Source media/SRT are never overwritten, active editor inputs are protected from queue cleanup, and the last successful result is retained on failure. Terminal outputs and interrupted reservations recover from the manifest without silently restarting tasks.
- Added a standard-library CapCut common-task HTTP client with offline Vietnamese/multilanguage catalog, explicit preview and cue synthesis, bounded polling/downloads, safe artifact handling and pluggable optional Edge fallback. The common-task RSA compatibility mode is configurable; an anonymous `Xin chào.` live smoke completed generation, cue alignment, ducked BGM mix and real MP4 rendering on 2026-11-19. This is an unofficial internal service; future availability/voice entitlement is not guaranteed and no credentials are bundled or scraped.
- Added speed/pitch controls, integrity-checked per-cue cache, timestamp alignment, modest atempo fitting and explicit trim warnings for speech that cannot fit a cue. FFmpeg sidechain ducking retains background duration after the final cue.
- Added lazy external Python adapters and status/configuration guidance for Edge TTS and audio-separator/ONNX. No package/model auto-install or model download at startup; missing optional runtimes do not affect FFmpeg mask/ASS/mute/extract. Separation remains model-dependent and may alter BGM/SFX. Portable specs explicitly exclude heavy optional libraries.
- Added real FFmpeg, mock HTTP, optional-absent, API/security/cancellation/recovery tests and a three-resolution Playwright editor runner. CapCut Draft export remains an optional follow-up, not a simulated button; multi-platform publishing is integrated above.

### Workspace foundation (Phase 1)

- Added a 48px Fluent-style Activity Rail with instant VietSub / Auto Edit / Publish workspaces. VietSub controls stay mounted; preview, normalized crop, transport and queue state survive navigation. Logs/results/settings remain shared.
- Added the standard-library-only `vietsub.manifest` interchange, atomic `<video-stem>.project.json` sidecars and lazy adaptation of legacy exports. The old `project.json` and result/API fields remain intact. Manifests retain source video, actual OCR crop/resolution, SRT, edited/TTS asset slots, publication metadata and independent stage state.
- Added job-ID-scoped project snapshots and explicit handoff APIs, quick actions on results and successful history, and same-origin signed media URLs. Missing/cleaned videos, invalid subtitles, corrupt/newer sidecars and active jobs fail safely without pretending to render or publish.
- Hardened bulk cleanup so inaccessible selected jobs remain retryable without blocking independent jobs; shared assets of failed inventories are protected and dry-run counts only eligible jobs. Added a success-only selection shortcut without changing the existing finished/error/cancelled selection behavior.
- Hardened browser recovery to return to headless at a verified, successful outer operation boundary, retain headed windows on unresolved login/cancellation/failure, and fail closed when browser ownership cannot be verified. Manual sign-in has a bounded ten-minute grace period; status polls do not extend it. Desktop shutdown performs bounded ownership-checked cleanup without waiting indefinitely on an active browser lease.
- Added manifest/API/storage/browser/frontend regressions and a deterministic three-resolution Playwright runner using real local handoff, signed media and temporary-file cleanup. No new runtime dependency or AI model is bundled. Version bump, portable release, push and remote CI verification remain Phase 4 work.

## [1.8.0] - 2026-11-19

### Added

- Queue/history multi-selection with per-item checkboxes, finished/older-than-three-days shortcuts and a tabular MB/GB reclaim badge. `POST /api/queue/bulk-delete` supports `ids`, `delete_files` (default false), `keep_srt` (default true) and non-mutating `dry_run`. It inventories tracked video and temporary files, deduplicates shared paths/hard links, protects running/prefetch jobs and files referenced by other jobs, and retains failed deletions for retry. Record-only deletion leaves media untouched; published metadata and unrelated project files are preserved.
- Opt-in `auto_delete_source_video` in settings (default false): removes source/project video only after successful subtitle validation, preserves SRTs, records cleanup results and keeps cleaned projects readable as successful history after restart.
- Batch source import accepts multiple share URLs across lines or multiple local files dropped/selected together. Imports are queued sequentially through the existing APIs, retain per-item failure feedback, and preserve the single-video preview/crop flow.
- Opt-in `generate_publish_metadata` (default false) uses the configured AI provider or Notebook session to create `<video-name>.publish.json` next to the subtitles. The versioned UTF-8 pack contains `title`, `description`, Vietnamese `hashtags`, `language` and `schema_version`; malformed responses are rejected before atomic writes. This prepares metadata for a future publishing module; it does not post videos.

### Changed

- Automation defaults to Chromium `--headless=new` with `--disable-blink-features=AutomationControlled`, reuses the initial tab, and closes the app-owned browser after 60 idle seconds. Active browser work holds a lease so downloads/translations are not interrupted. CLI and desktop use the same lifecycle.
- A captcha detected while hidden restarts the same automation profile visibly for manual verification. Session cookies survive the transition and the next automated operation returns to headless mode. Normal automation never opens a visible blank tab.
- The Windows 11 Studio Workbench remains `100vh`, with the existing palette, Sakuga VFX and DOM/API contracts intact. New storage/publication settings are additive and old settings files need no migration.

### Tests

- Added Python regression tests for deletion previews, file retention/removal, shared files and hard links, persistence/unlink errors, auto-cleanup/reload, publish pack validation, browser tab reuse, idle shutdown and captcha fallback. Frontend tests cover batch parsing/import, multi-selection and asynchronous deletion previews alongside the existing contract, Workbench and VFX tests.

## [1.7.0] - 2026-11-18

### Changed

- The desktop UI is now a dark Fluent 2 studio workbench: a 44px pipeline header, source tabs and queue sidebar, a dominant video/crop viewport, and a resizable console with logs/results. The document stays within the window; source, queue, settings and logs scroll independently. Existing controls, queue behavior and API routes are retained.
- Settings open in a keyboard-accessible drawer with focus trapping and Escape dismissal. Sidebar/console sizes and collapsed state survive relaunch through local storage and a versioned preference in the existing settings file. Old configurations need no migration.
- Be Vietnam Pro, Noto Sans SC and JetBrains Mono are bundled with their OFL licenses and served locally under the existing restrictive CSP. The interface follows the landing palette: forest/charcoal surfaces, yellow actions/OCR, mint success and vermilion errors.

### Added

- A zero-dependency Sakuga canvas adapter supplies short spring, impact, slash and smoke feedback and deduplicated pipeline transitions. Completion celebrates only a job observed running with a Vietnamese result ready. The renderer stops when idle/hidden, caps effects, and respects both the persisted motion setting and the operating system's reduced-motion preference.
- Video transport with play/pause, seek, timecode and source-FPS frame stepping. Stepping is approximate for VFR sources and disabled when FPS is unknown. Crop remains normalized to the source image across pane resize, aspect ratios and display scaling; unsupported playback codecs still allow OCR when dimensions are known.
- Optional cached FFprobe metadata and live transfer metrics: actual connection count, speed and preview bitrate. Unknown values stay unknown; fallback from parallel to single download updates the count, and background prefetch cannot overwrite foreground telemetry.
- Regression coverage for preserved DOM/field contracts, layout persistence, media fitting, VFX lifecycle, settings validation, metadata caching and downloader telemetry. A deterministic Playwright runner checks 1280×720, 1440×900, 1920×1080 and fractional DPI with real Flask assets/settings/media, controlled queue fixtures and saved screenshots; it does not call external OCR/translation services.

## [1.6.2] - 2026-11-18

### Changed

- Video files are now downloaded over 6 parallel connections when the server supports byte ranges, like a download manager. Each URL is first probed with `Range: bytes=0-0`; when the answer is `206` with `Content-Range: bytes 0-0/<size>` and the file is larger than 2 MB, six connections (`ThreadPoolExecutor(max_workers=6)`) each fetch one byte range and write it at its place in a pre-sized `.part` file. The range requests go to the address the probe was redirected to, so all of them read the same copy of the file. Many Chinese CDNs cap the speed of each connection (about 0.4 MB/s was reported), so the connections add up: against a test server capped at 0.4 MB/s per connection, a 6 MB file took 2.6 s instead of 15.4 s.
- The bytes of all connections are added up for the percent and MB/s shown in the app, and **Cancel job** stops every connection at its next read. A connection that drops resumes its own range from the first missing byte. When the server ignores ranges, answers a range it was not asked for, or a range keeps failing, the file is downloaded again over one connection with resume, as before. The log now ends each download with its size, time, average speed and number of connections.
- Douyin renditions are chosen for OCR instead of for the highest bitrate. H.264 still comes before H.265/ByteVC1, but among H.264 renditions 720p-1080p at a moderate 1.5-3.5 Mbps come first, then lighter ones, then heavier ones (lightest first), then other sizes. Burned-in subtitles stay as readable for VideOCR while a minute of video is about 15-20 MB instead of 40-60 MB at 5-8 Mbps. The log names the chosen rendition, for example "H.264 1080p, 2.6 Mbps". When width and height are missing, the size is read from the rendition name (`normal_720_0`).

### Fixed

- Download progress and messages from a background prefetch no longer reach the visible job's progress bar and console. The download threads have no workflow context of their own, so the callbacks are now bound to the thread that started the download.

## [1.6.1] - 2026-11-18

### Changed

- Google Chrome is now the automation browser by default, with its own profile in the config folder (`chrome_debug_profile`, passed as `--user-data-dir`). It runs next to the Chrome or Edge you work in and never touches your profile. Chrome is found through the `App Paths` registry entry, `Program Files`, `Program Files (x86)`, `%LOCALAPPDATA%\Google\Chrome\Application` and then `PATH`. Settings can switch to Microsoft Edge (`edge_debug_profile`) or another Chromium `.exe` (`custom_browser_profile`).
- The browser only starts when it is needed: Gemini Notebook translation, a download that needs a page, or a login button in Settings. Opening the app with an API provider, the status pill, the health check and the login list never start it, and the pill shows "not open" as a normal state instead of an error.
- Douyin tries three methods in order. (1) The public share page `www.iesdouyin.com/share/video/<id>/` over HTTP with an iPhone User-Agent: the `_ROUTER_DATA` or `RENDER_DATA` data gives the play address (`playwm` becomes `play`, H.264 preferred) without opening a browser. (2) The video in the browser at `www.douyin.com/jingxuan?modal_id=<id>`: the `aweme/detail` JSON, the page's `RENDER_DATA` or the modal's `<video>`. (3) yt-dlp with cookies exported from the browser profile (`context.cookies()`), a pasted Cookie header or `cookies.txt`, always through a temporary Netscape file that is deleted afterwards. `--cookies-from-browser` is never used.
- The Edge profile of 1.6.0 (`%LOCALAPPDATA%\Microsoft\Edge\User Data Debug`) is no longer used. Sign in once more to the platforms, and to Google for Gemini Notebook, in the new browser profile.

### Fixed

- Opening the app while Edge was running could fail with "debug port 9222 does not respond", and two requests at once could open two tabs. The cold-start wait ran the PowerShell/WMI owner check (about 1 s, sometimes blocked) on every 0.25 s poll. It now polls `http://127.0.0.1:9222/json/version` every 0.3 s for at most 15 s of wall time, reads the Windows TCP table first (a refused connection to 127.0.0.1 takes about 2 s on Windows), never sends that request through a system or VPN proxy, and checks the port owner once through the Windows API (about 2 ms; PowerShell is only the fallback). A lock lets only one request start the browser, which opens on `about:blank`; Notebook and the login pages reuse that tab.
- A start error now says why: the browser is not installed, port 9222 is used by another program (named in the message, never closed), or the app's profile is open without the debug port. An older automation browser of this app on the port, including the 1.6.0 Edge profile, is closed first.
- A Douyin video that is only shown to signed-in users no longer leaves the preview on "reading the video page" until the timeout. When Douyin leaves the video (for example a redirect to `/jingxuan` or to another video's modal) or shows its login popup without the video data, the download stops at once and asks you to open Douyin in Chrome from Settings, sign in once and try again. yt-dlp is then skipped, because it would get the same guest cookies, unless a Douyin Cookie header or a `cookies.txt` is set.
- A feed video that plays behind the modal is never taken for the requested one, and a share link that the browser resolves to Douyin's "video unavailable" feed page is rejected instead of downloading another video.
- "Could not open Microsoft Edge to download the Douyin video" followed by yt-dlp's "Fresh cookies (not necessarily logged in) are needed": downloads now use the browser chosen in Settings, and yt-dlp gets fresh cookies exported from its profile.
- The "Choose video", "Load preview" and "Add to queue" buttons no longer squeeze into one row, where "Add to queue" wrapped over four lines. The first two share a row, the main button has its own full-width row, labels never wrap, and below 480 px the buttons stack.
- A Douyin share page without data is logged as information instead of an error, and `/api/edge/show` returns a JSON error instead of a server error when Playwright fails.

### Added

- Settings: "Automation browser" (Google Chrome, Microsoft Edge or a custom `.exe` with a file picker), the profile path, and the hidden-browser toggle for every translation provider. The login buttons, header pill, captcha notice, health check and login list name the selected browser.

### Landing page

- Version 1.6.1, the six supported platforms, local MP4/MKV files used in place, and Chrome with its own profile; Douzy is gone.
- `npm run lint` (ESLint 9 with `eslint-config-next`) and `npm run typecheck` (TypeScript 7). typescript-eslint cannot use TypeScript 7 yet, so `@typescript/typescript6` is installed under the `typescript` name and `next build` type-checks with it, as the TypeScript 7 release notes recommend.
- Next.js 16.3.0 -> 16.4.6, which fixes the advisories reported for 16.3.0. `npm audit` still lists high-severity advisories in ESLint's dependencies (development only, nothing in the built site).

### Known issues

- Douyin's share page currently has no video data for most videos (the page loads it with signed JavaScript requests), so the HTTP method falls through in under a second and the browser is used.
- Videos that Douyin only shows to signed-in users need a one-time login in the app's browser profile.

## [1.6.0] - 2026-11-17

This release also contains every fix listed under 1.5.4.

### Added

- Downloads no longer need Douzy. A Douyin video is captured in the dedicated Edge profile: the app opens the video page, reads the `aweme/detail` JSON that the page itself requests (the page's SSR data and its `<video>` element are fallbacks), and streams the watermark-free MP4 with the profile's cookies, User-Agent and `Referer`. H.264 renditions are preferred over H.265 so VideOCR, FFmpeg and the preview can decode them. yt-dlp with the same cookies is the second method.
- New sources: Kuaishou (captured in Edge, since yt-dlp has no Kuaishou extractor), Xiaohongshu (yt-dlp, with Edge as the fallback), Bilibili, TikTok and YouTube (yt-dlp 2026.10.26 with the bundled yt-dlp-ejs scripts; YouTube also needs Deno 2.3+ or Node 22+ in `PATH`). One link is always one video: profiles, playlists, collections and livestreams are rejected.
- Share text pasted from the Douyin, Kuaishou and Xiaohongshu phone apps is understood. `v.douyin.com`, `xhslink.com` and `v.kuaishou.com` links are resolved over HTTP, and every redirect must stay on the platform. Douyin feed links with `?modal_id=` become `https://www.douyin.com/video/<id>`.
- When Douyin shows a captcha, or a Kuaishou/Xiaohongshu page shows nothing to download, the Edge window comes to the front and the app asks the user to solve the captcha or sign in there; it waits up to 3 minutes. A background prefetch never waits and leaves the download to the job.
- Previews and queued jobs show live download progress (percent, MB and speed). Cancel stops a download within about a second.
- A new Settings section shows whether the Edge profile is signed in to Douyin, Bilibili, Xiaohongshu and Kuaishou and opens each platform in Edge for a one-time login. An optional Cookie header per platform is stored encrypted with DPAPI and replaces the profile cookies with the same name; a Netscape `cookies.txt` can be used for the yt-dlp sources (yt-dlp gets a temporary copy, so the file itself is never modified). YouTube never receives the profile cookies, because yt-dlp warns that account cookies can get a Google account flagged.

### Fixed

- In the desktop window, an MP4 or MKV file is picked with the native file dialog and used where it is: no upload, no copy in `%TEMP%`, no copy in the app cache. A project gets a hard link on the same drive and a copy otherwise. Browser mode (`--browser`, `--server`) still uploads MP4 files through `%TEMP%`.
- Cancelling an API translation request no longer waits for a stalled response: `HTTPResponse.close()` blocks while another thread is reading, so the response is now closed in the background.

### Changed

- Douzy is no longer used or checked. The health panel drops the Douzy items and adds Edge for Douyin/Kuaishou, yt-dlp, and the JavaScript runtime for YouTube. A video that is still in an old Douzy library is reused without downloading, and the old Douzy history list only appears when that library exists.
- Downloaded videos wait in `<output folder>\.vietsub-downloads` and move into their project after translation; unused downloads older than 6 hours are removed at startup. `VIETSUB_STUDIO_DOWNLOAD_DIR` moves that folder.
- The download code moved into the `vietsub/sources` package; `app.py` keeps the old function names. The CLI accepts the same links as the app.
- CI checks that yt-dlp and yt-dlp-ejs are bundled in the packaged EXE.

### Known issues

- Douyin and Kuaishou change their web pages often, which can break downloads until the app is updated. For Douyin, the error lists the reason of each method (Edge, then yt-dlp); Kuaishou only has the Edge method.
- Xiaohongshu gives guests the same cookies as signed-in users, so its login state shows as unknown.

## [1.5.4] - 2026-11-17

### Security

- API keys are now stored per provider and Base URL origin. Switching to another provider or host no longer sends the previous key there, and the translation client refuses HTTP redirects instead of forwarding the `Authorization` header. A key saved by 1.5.3 or earlier is bound to the provider it was saved for on the first settings save.
- FFmpeg and FFprobe are taken from `PATH` only, never from the current or application folder, and Explorer and `taskkill` are started by absolute path from the Windows directory. A planted `ffprobe.exe`, `ffmpeg.exe` or `explorer.exe` next to the portable EXE (for example in Downloads) is no longer executed.
- The local API token is compared as bytes, so a non-ASCII token header returns 403 instead of a server error. `/api/open-folder` rejects a non-string path with 400.
- Line breaks inside a durable log message are escaped, so text from a provider or tool cannot fake extra log entries.

### Fixed

- Release assets follow the format every updater since 1.3.0 expects again. The 1.5.3 release published `.zip.sha256` instead of `.zip.sha256.txt` and a ZIP without the `VietSub Studio/` folder, so 1.3.0 to 1.5.2 could not update automatically. `tools/make_release.py` now builds exactly `VietSub-Studio-Portable-v<version>.zip` (with `VietSub Studio/VietSub Studio.exe`, `SHA256.txt`, `LICENSE` and `HUONG_DAN_SU_DUNG.txt`) and `VietSub-Studio-Portable-v<version>.zip.sha256.txt`, and `tests/test_release_contract.py` checks both against the updater.
- The update helper starts the new EXE with `PYINSTALLER_RESET_ENVIRONMENT=1`, so it does not inherit the extraction folder of the old process.
- The CLI no longer rewrites the desktop queue. The 1.5.3 notes listed this fix, but `automate.py` could still replace `workflow_queue.json` with an empty list after moving a Douzy video into its project. Only the desktop and server entry points now load and save the queue.
- CLI output is written as UTF-8, so redirecting `automate.py` to a file or pipe on a non-UTF-8 code page no longer fails with `UnicodeEncodeError` after a successful run.
- Douzy downloads no longer fail after a fixed 5 minutes. A download times out only when the sidecar's job status stops changing for 5 minutes (time fields such as timestamps and ETA are ignored) or after 6 hours in total.
- A `videocr_gui_config.ini` written in the Windows ANSI code page, for example under a profile folder with accented or Chinese characters, no longer breaks OCR, Settings or preview creation. Lines without `=` are ignored.
- The VideOCR time limit grows with the scanned span: three times its length plus 10 minutes, at least 30 minutes, and 4 hours when the duration is unknown. Every run used to stop at 30 minutes, including a single run over a 45-minute video.
- VideOCR output lines no longer go to the durable log one by one; a failed run writes its last 20 lines, so earlier steps are not rotated out of the log. FFprobe no longer opens a console window in the packaged EXE.
- Cancelling a job or closing the app stops the whole process tree of VideOCR, FFmpeg and Douzy (`taskkill /T /F`), not only the direct child. A process that does not exit is logged instead of hiding the original error, and Ctrl+C in the CLI also stops VideOCR and FFmpeg.
- Closing the app while the queue runs stops the worker before it can claim another job. A cancel sent while the next job is starting is kept, and new previews are refused while the worker hands over to the next job, so two Douzy downloads never run together.
- API translation requests can be cancelled and have a 30-minute deadline per attempt on top of the 180-second read timeout, so a stalled gateway no longer blocks the queue.
- A streamed reply that ends without `finish_reason` or `data: [DONE]` is treated as truncated and retried. Only a 400, 415 or 422 response that mentions streaming switches the job to non-streaming JSON; any other 400 is reported once with the provider's message. `Retry-After` is honoured up to 120 seconds, and `IncompleteRead` and connection resets are retried.
- Every subtitle file with more than 400 blocks or 24,000 characters is now split for translation, whatever the video length; videos longer than 45 minutes are still also split at 30-minute boundaries. A dense SRT under 45 minutes used to go out as one oversized request.
- A translated chunk that the model renumbered from 1, or whose timecodes it rewrote, is rebuilt on the source indexes and timecodes. Glued blocks (a missing blank line) and missing blocks are rejected before the chunk is cached, so a retry no longer reuses a bad chunk.
- Prompts name the job's real OCR language instead of always saying the input is Chinese, and Vietnamese OCR output is proofread instead of translated. The translation cache fingerprint now includes the system prompt, the prompt template and the source language.
- A settings file saved with a UTF-8 BOM is read normally. A state file that is only locked for a moment (antivirus, backup, OneDrive) is retried and never quarantined, and saving settings no longer writes defaults over a config that could not be read. Only invalid JSON is moved aside, under a unique `.corrupt-*` name.
- When the queue file cannot be written, adding, removing, retrying or clearing jobs returns HTTP 503 with the reason as JSON and keeps the in-memory queue unchanged. Other API errors are also returned as JSON instead of an HTML page.
- A finished job whose project folder was moved or deleted is reported as missing project files instead of an untranslated subtitle, and its retry asks for confirmation before starting over. Retry decisions now use an `error_code` instead of matching message text.
- Edge status polling reuses the Edge process check for 10 minutes per debug session instead of starting PowerShell and WMI every 5 seconds. Automation still checks the process before each use.
- The interface no longer freezes when a request hangs. Reads time out after 15 seconds and actions after 60 seconds (preview, upload and update install have no limit), a banner appears while the local server is unreachable and disappears when it answers again, and a failed progress poll no longer discards a good queue update.
- The **Cancel job** button shows "cancelling" only for the job that was cancelled, so the next job can be cancelled. A second click on an action that is still running is ignored. A 409 while installing an update shows the reason instead of switching to the manual GitHub download, and the progress caption names the translation provider in use.
- Unit tests run in a temporary sandbox and no longer read or write the real `%APPDATA%`, Douzy or VideOCR files.

### Changed

- The default translation instructions are now neutral and suit any kind of video. The Delta Force game glossary that 1.5.3 sent with every request is available as the **Game Delta Force** preset in Settings. Instructions saved in an earlier version are kept unchanged.
- Added the `VIETSUB_STUDIO_CONFIG_DIR` environment variable to keep settings, queue, managed videos, logs and the instance lock in a chosen folder.
- CI uploads `VietSub-Studio-Portable-v<version>-release-assets` with exactly the two release files and `VietSub-Studio-build-info-<commit>` with `build-manifest.json` and `dependencies.txt`; the bare EXE is no longer uploaded. CI also checks `static/app.js` and runs the new frontend tests. `RELEASING.md` describes the release steps.

### Known issues

- Selecting a local MP4 still writes a temporary copy to `%TEMP%` before it is copied into the managed cache, so it needs twice the free space. The fix is planned for 1.6.x.

## [1.5.3] - 2026-08-04

### Security

- Added a per-launch API capability token, local Host/Origin/Fetch-Metadata validation, JSON-only state changes, defensive response headers, and an 8 GiB validated MP4 upload limit.
- Hardened executable discovery, Douzy asset identity matching, thumbnail validation, updater reservation/rollback, and update startup liveness checks.

### Fixed

- Long videos are now OCRed in 10-minute chunks and merged back into one timestamp-safe SRT. If VideOCR crashes on a mixed-resolution HEVC segment, VietSub Studio normalizes that segment to a fixed-size H.264 crop with FFmpeg and retries automatically.
- Videos up to 45 minutes keep the single-request translation flow; longer videos are translated in smaller timestamp-preserving Gemini chunks and merged back into one SRT.
- Added DeepSeek API, OpenRouter, and custom OpenAI-compatible translation providers with encrypted Windows API-key storage, connection testing, retries, and per-chunk resume files.
- Added a shared game/sci-fi translation glossary and character-pronoun rules to every Gemini/API translation request; SRT timestamps remain strict while terminology notes stay outside the saved subtitle file.
- API translation now requests SSE streaming when available, so local gateways such as 9router can deliver partial output without waiting for one large response; non-streaming gateways still fall back to JSON.
- Queue mutations now persist with copy-on-write semantics, the worker converts unexpected exceptions into terminal job errors, corrupt queue/config files are quarantined, the CLI no longer loads or overwrites the desktop queue, and a cross-process lock prevents multiple app/CLI instances from sharing providers and state.
- Fixed stale preview/auto-name/resolution races, Gemini timeout cleanup, detached sidecar startup cleanup, native shutdown process cleanup, SRT ordering validation, and queue admission beyond the persisted limit.

### Changed

- Edge is now a required health capability on the stable loopback CDP port `9222`, allowing the dedicated profile to reconnect across app restarts; native startup exceptions/timeouts fall back to browser mode, and the frontend gates each queued source on source-aware health readiness with improved status/accessibility semantics.
- Extracted inline CSS/JavaScript into packaged static modules, added queue revision polling and bounded provider output buffers, and enabled durable rotating logs.
- Windows CI now builds and smoke-tests the packaged portable executable and uploads the verified artifact; Dependabot tracks Python and Actions dependencies.

## [1.5.2] - 2026-07-27

### Fixed

- Restored the native desktop window as the default launcher. The pywebview bridge now keeps its WebView module and window references private, preventing recursive bridge inspection from deadlocking the WebView2 UI thread.
- The browser launcher remains available explicitly with `--browser` as a diagnostic fallback.

## [1.5.1] - 2026-07-27

### Fixed

- The portable app now opens the local interface in the default browser by default when Windows WebView2 hangs during native window startup. The embedded WebView2 mode remains available with `--desktop` for systems where it works.

## [1.5.0] - 2026-07-27

### Added

- OCR speed options in Settings: choose the fast mobile model or the accurate server model, and skip frames between OCR scans to shorten the longest step of each job.
- The next queued Douyin video now downloads in the background while the current job is in its OCR or translation step, so sequential queue runs no longer pay the download time between jobs. The prefetch stays invisible: it does not write to the running job's console, is not affected by cancelling the running job, and never runs two Douzy sidecars at once.

### Fixed

- Rapid consecutive settings changes no longer overwrite each other; saves are debounced in the interface and serialized on the server.
- Invalid saved OCR options now fall back safely, malformed API values return validation errors instead of server errors, and queue handoff waits for background prefetch to stop before another Douzy download starts.

### Changed

- Local MP4 uploads are hard-linked into the project folder instantly instead of being copied a second time, falling back to a normal copy when the destination is on another drive.
- Settings now warn when the output directory is synced by OneDrive, since cloud sync slows down exporting and re-reading large videos.
- The app window opens faster: browser automation libraries load on first use instead of at startup.
- Queue and progress polling now reuse the validation result cached when a job succeeds instead of re-reading and re-parsing every SRT file on each poll, and job serialization moved outside the queue lock so the worker is never blocked by UI polling.
- The Gemini translation step starts watching for the reply immediately and accepts it after ~3 seconds of stable content once generation stops, removing about 12 seconds of fixed waiting per job.
- The interface only rebuilds the queue list when its data actually changes, skips overlapping poll requests, and polls every second while jobs are active but every 4 seconds when idle.
- Short share links resolve as soon as the redirect lands instead of waiting a fixed 2.5 seconds, Edge debug startup is detected within 0.25 seconds, and Douzy download completion is detected within 1 second.

## [1.4.0] - 2026-07-22

### Added

- Added a native Windows folder picker for choosing a project output directory independent from Douzy.

### Changed

- Completed Douyin projects now move the original MP4 and related Douzy assets into the named project folder after translation validation, keeping video, raw SRT, Vietnamese SRT, thumbnail, and metadata together.
- Empty output settings now default to `Documents\VietSub Studio` instead of the Douzy download directory.

## [1.3.2] - 2026-07-22

### Added

- Included the Douyin thumbnail in each result folder when Douzy or its metadata provides one.

### Changed

- VideOCR now processes the original Douzy download directly instead of creating a second full-size MP4 copy.

## [1.3.1] - 2026-07-22

### Fixed

- Prevented hidden or generic Google account links from being mistaken for an expired Gemini session.
- Waited for the Notebook chat UI before deciding that visible Edge fallback is required.
- Required the video, raw SRT, and validated Vietnamese SRT to exist before a job can report success.
- Cleared stale success cards and result actions when a job starts, retries, fails, or is cancelled.
- Kept failed project folders accessible as incomplete work without labeling them as finished results.

## [1.3.0] - 2026-07-21

### Added

- One-click portable EXE updates that download the official ZIP, verify its SHA256 checksum and GitHub digest, replace the running executable, and reopen the app.
- Automatic GitHub Releases fallback when an in-place update is unavailable or fails.

## [1.2.1] - 2026-07-21

### Added

- Automatic `VietSub Studio` Desktop shortcut creation on the first packaged EXE launch.
- An in-app action to recreate the Desktop shortcut after it is deleted or the portable folder is moved.

## [1.2.0] - 2026-07-21

### Added

- Local MP4 selection with preview and editable per-video OCR crop regions.
- Persistent queue storage across app restarts.
- Retry actions that reuse prepared video or raw OCR subtitles when available.
- Background Edge mode with visible login/Notebook fallback and a manual reopen button.

### Changed

- Douzy is now optional for local MP4 workflows and remains required for Douyin sources.
- Expired managed local previews are cleaned up when no queued job references them.

## [1.1.0] - 2026-07-21

### Added

- Video preview with a draggable, resizable OCR crop overlay and reusable crop defaults.
- Multi-video queue backed by a single sequential worker and per-job result tracking.
- Automatic GitHub release checks with an in-app update banner and update button.

### Changed

- Prepared preview videos are reused by the worker instead of being downloaded twice.
- The main interface now centers preview, crop editing, queue state, settings, and diagnostics.

## [1.0.0] - 2026-07-21

### Added

- Windows desktop interface powered by Flask and pywebview.
- Douyin video and share-text validation.
- Douzy download integration with cache reuse.
- VideOCR subtitle extraction with optional crop conversion through FFprobe.
- Gemini Notebook translation through a dedicated Microsoft Edge debug profile.
- Synchronized project naming for video, raw subtitles, and Vietnamese subtitles.
- Project manifests, atomic file writes, progress restoration, cancellation, and dependency diagnostics.
- Portable one-file Windows build with a custom application icon.
- Responsive desktop/mobile web interface and automated unit tests.

### Security and privacy

- Removed private Notebook defaults from distributed builds.
- Stored packaged-app settings under `%APPDATA%\VietSub Studio`.
- Excluded local configuration, shortcuts, and build artifacts from Git history.
