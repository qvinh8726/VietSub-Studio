"""Running VideOCR: locating the CLI, building its command, long videos in segments, cancel and timeout."""
import ast
import copy
import hashlib
import json
import math
import os
import shutil
import subprocess
import tempfile
import time
from collections import deque
from queue import Empty, Queue

from vietsub.core import fsio
from vietsub.core.context import HOST as host


def read_videocr_gui_settings():
    """Parse videocr_gui_config.ini whatever code page VideOCR used to write it.

    VideOCR writes the file in the Windows ANSI code page, so a profile folder
    such as C:\\Users\\José breaks a strict UTF-8 read. Lines without "=" are
    ignored instead of raising.
    """
    if not os.path.isfile(host.VIDEOCR_CONFIG):
        return {}
    try:
        with open(host.VIDEOCR_CONFIG, "rb") as handle:
            raw = handle.read(1024 * 1024)
    except OSError:
        return {}
    text = ""
    for encoding in ("utf-8-sig", "mbcs", "latin-1"):
        try:
            text = raw.decode(encoding)
            break
        except (UnicodeDecodeError, LookupError):
            continue
    settings = {}
    for line in text.splitlines():
        key, separator, value = line.partition("=")
        if separator and key.strip():
            settings[key.strip()] = value.strip()
    return settings


def get_videocr_crop_coords():
    raw_crop_boxes = host.read_videocr_gui_settings().get("--saved_crop_boxes")
    if not raw_crop_boxes:
        return None
    try:
        crop_boxes = ast.literal_eval(raw_crop_boxes)
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        return None
    if isinstance(crop_boxes, (list, tuple)) and crop_boxes and isinstance(crop_boxes[0], dict):
        coords = crop_boxes[0].get("coords")
        required = ("crop_x", "crop_y", "crop_width", "crop_height")
        try:
            normalized = {key: float(coords[key]) for key in required}
        except (KeyError, TypeError, ValueError):
            return None
        if (
            0 <= normalized["crop_x"] < 1
            and 0 <= normalized["crop_y"] < 1
            and 0 < normalized["crop_width"] <= 1 - normalized["crop_x"]
            and 0 < normalized["crop_height"] <= 1 - normalized["crop_y"]
        ):
            return host.validate_crop_coords(normalized)
    return None


def get_saved_crop_coords():
    configured = host.load_app_config().get("crop_coords")
    if configured is not None:
        try:
            return host.validate_crop_coords(configured)
        except ValueError:
            pass
    return host.get_videocr_crop_coords()


def build_videocr_command(
    video_path,
    output_srt,
    ocr_lang,
    *,
    pixel_crop,
    use_gpu,
    use_server_model,
    normalize_to_simplified,
    frames_to_skip,
    time_start=None,
    time_end=None,
):
    cmd = [
        host.resolve_videocr_cli(),
        "--video_path", video_path,
        "--output", output_srt,
        "--lang", ocr_lang,
    ]
    if time_start is not None:
        cmd += ["--time_start", host.format_videocr_time(time_start)]
    if time_end is not None:
        cmd += ["--time_end", host.format_videocr_time(math.ceil(time_end))]
    if pixel_crop:
        crop_x, crop_y, crop_width, crop_height = pixel_crop
        cmd += [
            "--crop_x", str(crop_x),
            "--crop_y", str(crop_y),
            "--crop_width", str(crop_width),
            "--crop_height", str(crop_height),
        ]
    else:
        cmd += ["--use_fullframe", "true"]
    if frames_to_skip is not None:
        cmd += ["--frames_to_skip", str(frames_to_skip)]
    cmd += ["--use_gpu", use_gpu]
    cmd += ["--use_server_model", use_server_model]
    cmd += ["--normalize_to_simplified_chinese", normalize_to_simplified]
    return cmd


def videocr_candidate_paths():
    """Usual VideOCR install locations, most likely first (no filesystem access)."""
    roots = [
        os.environ.get("ProgramFiles") or r"C:\Program Files",
        os.environ.get("ProgramFiles(x86)") or r"C:\Program Files (x86)",
        os.path.join(host.LOCALAPPDATA, "Programs"),
        host.LOCALAPPDATA,
    ]
    candidates = [os.path.join(root, "VideOCR", host.VIDEOCR_CLI_NAME) for root in roots if root]
    on_path = shutil.which(os.path.splitext(host.VIDEOCR_CLI_NAME)[0])
    if on_path:
        candidates.append(on_path)
    unique = []
    for candidate in candidates:
        normalized = os.path.normcase(os.path.abspath(candidate))
        if normalized not in {os.path.normcase(item) for item in unique}:
            unique.append(os.path.abspath(candidate))
    return unique


def validate_videocr_path(value):
    """Return the absolute videocr-cli.exe for a chosen folder or file, or raise ValueError."""
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError("Đường dẫn VideOCR không hợp lệ.")
    path = os.path.expandvars(value.strip().strip('"'))
    if not os.path.isabs(path):
        raise ValueError("Đường dẫn VideOCR phải là đường dẫn tuyệt đối.")
    path = os.path.abspath(path)
    if os.path.isdir(path):
        path = os.path.join(path, host.VIDEOCR_CLI_NAME)
    if os.path.basename(path).lower() != host.VIDEOCR_CLI_NAME:
        raise ValueError(f"Hãy chọn thư mục cài VideOCR hoặc file {host.VIDEOCR_CLI_NAME}.")
    if not os.path.isfile(path):
        raise ValueError(f"Không tìm thấy {host.VIDEOCR_CLI_NAME} tại: {path}")
    return path


def resolve_videocr_cli(config=None):
    """Path of the VideOCR CLI to run: the saved choice, else the first install found.

    The result may not exist; callers report it in their "not found" message.
    """
    if host.VIDEOCR_CLI != host.DEFAULT_VIDEOCR_CLI:
        return host.VIDEOCR_CLI
    if config is None:
        try:
            config = host.load_app_config()
        except OSError:
            config = {}
    configured = str(config.get("videocr_path") or "")
    if configured and os.path.isfile(configured):
        return configured
    return next((path for path in host.videocr_candidate_paths() if os.path.isfile(path)), host.DEFAULT_VIDEOCR_CLI)


def videocr_settings_fields(config):
    resolved = host.resolve_videocr_cli(config)
    return {
        "videocr_path": str(config.get("videocr_path") or ""),
        "videocr_resolved_path": resolved,
        "videocr_found": os.path.isfile(resolved),
    }


def write_process_failure_tail(name, lines):
    # Per-line output only goes to the app console; the durable log keeps the
    # last lines of a failed run so earlier steps are not rotated out of the file.
    if not lines:
        return
    host.write_durable_log(f"[ERROR] {name}: {len(lines)} dòng output cuối trước khi dừng")
    for line in lines:
        host.write_durable_log(f"[OCR] {line}")


def execute_videocr_command(cmd, output_srt, *, allow_empty=False, timeout_seconds=None):
    if os.path.exists(output_srt):
        os.remove(output_srt)
    timeout_seconds = timeout_seconds or host.VIDEOCR_PROCESS_TIMEOUT_SECONDS
    process_started_at = time.time()
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="ignore",
        creationflags=host.NO_WINDOW_FLAGS,
    )
    host.register_active_process("VideOCR", proc)
    output_queue = Queue(maxsize=1_000)
    host.Thread(target=host.queue_process_output, args=(proc.stdout, output_queue), daemon=True).start()
    deadline = time.monotonic() + timeout_seconds
    recent_output = deque(maxlen=host.PROCESS_FAILURE_TAIL_LINES)

    def show_line(raw_line):
        line_str = raw_line.strip()
        if line_str:
            recent_output.append(line_str)
            host.log_to_app(line_str, "ocr", durable=False)
            fraction = host.videocr_progress(line_str)
            if fraction is not None:
                # A long video is scanned in segments; each one covers its own part of the step.
                start, end = getattr(host.workflow_context, "ocr_span", None) or (0.0, 1.0)
                host.report_step_progress(start + (end - start) * fraction, 1)
                # The resident OCR worker keeps the progress of a run made ahead of time.
                observer = getattr(host.workflow_context, "ocr_progress_observer", None)
                if observer is not None:
                    observer(start + (end - start) * fraction)

    completed = False
    try:
        while proc.poll() is None:
            host.check_cancel_requested()
            if time.monotonic() >= deadline:
                host.stop_process(proc, "VideOCR")
                raise TimeoutError(
                    f"VideOCR quá thời gian chờ ({math.ceil(timeout_seconds / 60)} phút) "
                    "cho đoạn video này."
                )
            try:
                show_line(output_queue.get(timeout=0.5))
            except Empty:
                pass

        while True:
            try:
                show_line(output_queue.get_nowait())
            except Empty:
                break

        host.check_cancel_requested()
        if proc.returncode != 0:
            raise host.VideoOCRProcessError(proc.returncode)
        completed = True
    except BaseException:
        # Includes WorkflowCancelled and KeyboardInterrupt (Ctrl+C in the CLI).
        host.stop_process(proc, "VideOCR")
        raise
    finally:
        host.unregister_active_process("VideOCR", proc)
        if not completed:
            host.write_process_failure_tail("VideOCR", list(recent_output))

    if not os.path.exists(output_srt):
        raise FileNotFoundError(f"Không tìm thấy file phụ đề sau quét: {output_srt}")
    if os.path.getmtime(output_srt) < process_started_at - 1:
        raise RuntimeError("VideOCR không tạo file phụ đề mới hợp lệ cho lượt chạy này.")
    if not allow_empty and os.path.getsize(output_srt) <= 0:
        raise RuntimeError("VideOCR không nhận được phụ đề nào từ video.")
    return output_srt


def transcode_videocr_chunk(
    video_path,
    output_path,
    start_seconds,
    end_seconds,
    *,
    normalized_crop,
    pixel_crop,
    resolution,
):
    ffmpeg_path = host.resolve_ffmpeg_executable()
    if not ffmpeg_path:
        raise FileNotFoundError(
            "VideOCR bị crash khi đọc video và không tìm thấy FFmpeg để tự sửa đoạn lỗi. "
            "Hãy cài FFmpeg rồi chạy lại từ bước OCR."
        )
    resolution = resolution or host.get_video_resolution(video_path)
    cmd = [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel", "warning",
        "-ss", f"{start_seconds:.3f}",
        "-i", video_path,
        "-t", f"{max(0.001, end_seconds - start_seconds):.3f}",
        "-map", "0:v:0",
        "-an",
    ]
    video_filter = host.build_videocr_normalization_filter(normalized_crop, pixel_crop, resolution)
    if video_filter:
        cmd += ["-vf", video_filter]
    cmd += [
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-crf", "18",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        "-y", output_path,
    ]
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="ignore",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
    )
    host.register_active_process("FFmpeg sửa đoạn video", proc)
    output_queue = Queue(maxsize=200)
    host.Thread(target=host.queue_process_output, args=(proc.stdout, output_queue), daemon=True).start()
    recent_output = []
    deadline = time.monotonic() + host.VIDEOCR_TRANSCODE_TIMEOUT_SECONDS
    try:
        while proc.poll() is None:
            host.check_cancel_requested()
            if time.monotonic() >= deadline:
                host.stop_process(proc, "FFmpeg sửa đoạn video")
                raise TimeoutError("FFmpeg quá thời gian chuẩn hoá đoạn video (15 phút).")
            try:
                line = output_queue.get(timeout=0.5).strip()
                if line:
                    recent_output.append(line)
                    recent_output = recent_output[-20:]
            except Empty:
                pass
        host.check_cancel_requested()
        if proc.returncode != 0:
            details = " | ".join(recent_output[-3:])
            suffix = f" Chi tiết: {details}" if details else ""
            raise RuntimeError(f"FFmpeg không chuẩn hoá được đoạn video (mã {proc.returncode}).{suffix}")
    except BaseException:
        # Includes WorkflowCancelled and KeyboardInterrupt (Ctrl+C in the CLI).
        host.stop_process(proc, "FFmpeg sửa đoạn video")
        raise
    finally:
        host.unregister_active_process("FFmpeg sửa đoạn video", proc)
    if not os.path.isfile(output_path) or os.path.getsize(output_path) <= 0:
        raise RuntimeError("FFmpeg không tạo được đoạn video thay thế hợp lệ.")
    return output_path


def read_videocr_srt_entries(srt_path, *, offset_milliseconds=0):
    with open(srt_path, "r", encoding="utf-8-sig") as source_file:
        content = source_file.read().strip()
    if not content:
        return []
    blocks = host.parse_srt_blocks(content)
    if not blocks:
        raise RuntimeError(f"VideOCR tạo file SRT không hợp lệ: {srt_path}")
    entries = []
    for _, timecode, text in blocks:
        match = host.SRT_TIMECODE_PATTERN.fullmatch(timecode)
        start = host.srt_timestamp_milliseconds(match.group(1)) + offset_milliseconds
        end = host.srt_timestamp_milliseconds(match.group(2)) + offset_milliseconds
        entries.append({"start": start, "end": end, "text": text.strip()})
    return entries


def write_merged_videocr_srt(entries, output_srt):
    merged = []
    for entry in sorted(entries, key=lambda item: (item["start"], item["end"])):
        if entry["end"] <= entry["start"] or not entry["text"]:
            continue
        if (
            merged
            and entry["text"] == merged[-1]["text"]
            and entry["start"] <= merged[-1]["end"] + 250
        ):
            merged[-1]["end"] = max(merged[-1]["end"], entry["end"])
            continue
        merged.append(dict(entry))
    if not merged:
        raise RuntimeError("VideOCR không nhận được phụ đề nào từ video.")
    content = "\n\n".join(
        f"{index}\n{host.format_srt_timestamp(entry['start'])} --> "
        f"{host.format_srt_timestamp(entry['end'])}\n{entry['text']}"
        for index, entry in enumerate(merged, 1)
    ) + "\n"
    fsio.write_text_atomic(output_srt, content, make_parents=False, **host.legacy_write_options(output_srt))
    return output_srt


#: Bytes read from each end of a video for the key of its OCR result.
KEY_SAMPLE_BYTES = 1024 * 1024


def plan_videocr(video_path, ocr_lang="ch", crop_coords=None, use_saved_crop=True, video_resolution=None):
    """Read once what one VideOCR run depends on: the CLI, crop, resolution, speed settings and duration.

    run_videocr executes exactly this plan, and the resident OCR worker compares the keys of
    plans (videocr_plan_key) to know whether a result made ahead of time still applies.
    """
    videocr_cli = host.resolve_videocr_cli()
    if not os.path.isfile(videocr_cli):
        raise FileNotFoundError(f"Không tìm thấy VideOCR CLI tại: {videocr_cli}")
    host.validate_ocr_lang(ocr_lang)
    host.log_to_app("Cấu hình toạ độ nhận diện chữ phụ đề...")
    coords = host.get_saved_crop_coords() if use_saved_crop else host.validate_crop_coords(crop_coords)
    res = host.validate_video_resolution(video_resolution) if video_resolution else host.get_video_resolution(video_path)
    pixel_crop = None
    if coords and res:
        width, height = res
        crop_x = int(coords["crop_x"] * width)
        crop_y = int(coords["crop_y"] * height)
        crop_width = int(coords["crop_width"] * width)
        crop_height = int(coords["crop_height"] * height)
        host.log_to_app(f"Tọa độ crop: x={crop_x}, y={crop_y}, w={crop_width}, h={crop_height}")
        pixel_crop = crop_x, crop_y, crop_width, crop_height
    else:
        host.log_to_app("Sử dụng cấu hình quét toàn màn hình mặc định.")

    # Defaults come from the VideOCR GUI settings when they are readable.
    videocr_settings = host.read_videocr_gui_settings()
    use_gpu = host.videocr_ini_flag(videocr_settings, "--use_gpu")
    use_server_model = host.videocr_ini_flag(videocr_settings, "--use_server_model")
    normalize_to_simplified = host.videocr_ini_flag(
        videocr_settings, "--normalize_to_simplified_chinese"
    )

    app_config = host.load_app_config()
    try:
        model_mode = host.validate_ocr_model_mode(app_config.get("ocr_model_mode"))
    except ValueError:
        model_mode = "auto"
    if model_mode == "fast":
        use_server_model = "false"
        host.log_to_app("Dùng model OCR nhanh (mobile) theo Thiết lập.")
    elif model_mode == "accurate":
        use_server_model = "true"
        host.log_to_app("Dùng model OCR chính xác (server) theo Thiết lập.")
    try:
        frames_to_skip = host.validate_ocr_frames_to_skip(app_config.get("ocr_frames_to_skip"))
    except ValueError:
        frames_to_skip = None
    if frames_to_skip is not None:
        host.log_to_app(f"OCR bỏ qua {frames_to_skip} khung hình giữa mỗi lần quét.")
    return {
        "video_path": video_path,
        "cli": videocr_cli,
        "ocr_lang": ocr_lang,
        "coords": copy.deepcopy(coords),
        "resolution": res,
        "pixel_crop": pixel_crop,
        "use_gpu": use_gpu,
        "use_server_model": use_server_model,
        "normalize_to_simplified": normalize_to_simplified,
        "frames_to_skip": frames_to_skip,
        "duration": host.get_video_duration_seconds(video_path),
    }


def videocr_plan_geometry(plan):
    """The crop and resolution a plan OCRs with, as the project records them."""
    res = plan["resolution"]
    return {
        "crop_coords": copy.deepcopy(plan["coords"]) if res else None,
        "video_resolution": {"width": res[0], "height": res[1]} if res else None,
    }


def videocr_plan_key(plan):
    """Identity of the subtitles a plan produces: the same key means the same inputs. Empty if unreadable."""
    try:
        with open(plan["video_path"], "rb") as video:
            size = os.fstat(video.fileno()).st_size
            sample = hashlib.sha256(video.read(KEY_SAMPLE_BYTES))
            if size > KEY_SAMPLE_BYTES:
                video.seek(max(KEY_SAMPLE_BYTES, size - KEY_SAMPLE_BYTES))
                sample.update(video.read(KEY_SAMPLE_BYTES))
        cli = os.stat(plan["cli"])
    except OSError:
        return ""
    identity = {
        **{name: value for name, value in plan.items() if name not in {"video_path", "cli"}},
        "video": [size, sample.hexdigest()],
        "cli": [os.path.normcase(os.path.abspath(plan["cli"])), cli.st_size, cli.st_mtime_ns],
        "segments": [host.VIDEOCR_CHUNK_THRESHOLD_SECONDS, host.VIDEOCR_CHUNK_SECONDS],
    }
    encoded = json.dumps(identity, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:32]


def _command_options(plan):
    return {
        "use_gpu": plan["use_gpu"],
        "use_server_model": plan["use_server_model"],
        "normalize_to_simplified": plan["normalize_to_simplified"],
        "frames_to_skip": plan["frames_to_skip"],
    }


def _run_videocr_segments(plan, output_srt):
    video_path, ocr_lang, duration = plan["video_path"], plan["ocr_lang"], plan["duration"]
    coords, res, pixel_crop = plan["coords"], plan["resolution"], plan["pixel_crop"]
    chunk_count = math.ceil(duration / host.VIDEOCR_CHUNK_SECONDS)
    host.log_to_app(
        f"Video dài {host.format_videocr_time(duration)}; chia thành {chunk_count} đoạn "
        "để tránh VideOCR tích quá nhiều frame rồi bị crash."
    )
    entries = []
    normalize_remaining_chunks = False
    # ignore_cleanup_errors: a segment still held by a dying process must not
    # replace the real error (cancel, timeout) with a PermissionError.
    with tempfile.TemporaryDirectory(
        prefix="VietSub-VideOCR-", ignore_cleanup_errors=True
    ) as temporary_dir:
        for chunk_index in range(chunk_count):
            host.check_cancel_requested()
            host.workflow_context.ocr_span = (chunk_index / chunk_count, (chunk_index + 1) / chunk_count)
            start_seconds = chunk_index * host.VIDEOCR_CHUNK_SECONDS
            end_seconds = min(duration, start_seconds + host.VIDEOCR_CHUNK_SECONDS)
            chunk_timeout = host.videocr_timeout_seconds(end_seconds - start_seconds)
            chunk_label = (
                f"{host.format_videocr_time(start_seconds)} - "
                f"{host.format_videocr_time(math.ceil(end_seconds))}"
            )
            host.log_to_app(f"OCR đoạn {chunk_index + 1}/{chunk_count} ({chunk_label})...")
            chunk_entries = None
            if not normalize_remaining_chunks:
                direct_srt = os.path.join(temporary_dir, f"chunk-{chunk_index + 1:03d}.srt")
                direct_cmd = host.build_videocr_command(
                    video_path,
                    direct_srt,
                    ocr_lang,
                    pixel_crop=pixel_crop,
                    **_command_options(plan),
                    time_start=start_seconds,
                    time_end=end_seconds,
                )
                try:
                    host.execute_videocr_command(
                        direct_cmd, direct_srt, allow_empty=True, timeout_seconds=chunk_timeout
                    )
                    chunk_entries = host.read_videocr_srt_entries(direct_srt)
                except host.VideoOCRProcessError as error:
                    normalize_remaining_chunks = True
                    host.log_to_app(
                        f"VideOCR đọc không ổn định đoạn {chunk_label} ({error}). "
                        "Video có thể đã đổi độ phân giải giữa chừng; các đoạn còn lại sẽ được "
                        "chuẩn hoá sang H.264 trước khi OCR.",
                        "error",
                    )
            if chunk_entries is None:
                normalized_video = os.path.join(
                    temporary_dir, f"chunk-{chunk_index + 1:03d}.normalized.mp4"
                )
                host.transcode_videocr_chunk(
                    video_path,
                    normalized_video,
                    start_seconds,
                    end_seconds,
                    normalized_crop=coords,
                    pixel_crop=pixel_crop,
                    resolution=res,
                )
                normalized_srt = os.path.join(
                    temporary_dir, f"chunk-{chunk_index + 1:03d}.normalized.srt"
                )
                normalized_cmd = host.build_videocr_command(
                    normalized_video,
                    normalized_srt,
                    ocr_lang,
                    pixel_crop=None,
                    **_command_options(plan),
                )
                try:
                    host.execute_videocr_command(
                        normalized_cmd,
                        normalized_srt,
                        allow_empty=True,
                        timeout_seconds=chunk_timeout,
                    )
                    chunk_entries = host.read_videocr_srt_entries(
                        normalized_srt,
                        offset_milliseconds=round(start_seconds * 1000),
                    )
                finally:
                    if os.path.exists(normalized_video):
                        try:
                            os.remove(normalized_video)
                        except OSError:
                            pass
            entries.extend(chunk_entries)
            host.log_to_app(f"Đã hoàn tất OCR đoạn {chunk_index + 1}/{chunk_count}.")
    host.write_merged_videocr_srt(entries, output_srt)


def execute_videocr_plan(plan, output_srt):
    """Run VideOCR for a plan into output_srt: once, or segment by segment for a long video."""
    duration = plan["duration"]
    if duration and duration > host.VIDEOCR_CHUNK_THRESHOLD_SECONDS:
        _run_videocr_segments(plan, output_srt)
        return output_srt
    host.log_to_app("Khởi động tiến trình VideOCR CLI...")
    cmd = host.build_videocr_command(
        plan["video_path"],
        output_srt,
        plan["ocr_lang"],
        pixel_crop=plan["pixel_crop"],
        **_command_options(plan),
    )
    # Without ffprobe the duration is unknown, so the generous 4-hour limit applies.
    host.execute_videocr_command(cmd, output_srt, timeout_seconds=host.videocr_timeout_seconds(duration))
    return output_srt


def run_videocr(
    video_path,
    ocr_lang="ch",
    output_srt=None,
    crop_coords=None,
    use_saved_crop=True,
    video_resolution=None,
):
    host.check_cancel_requested()
    host.workflow_context.ocr_span = None       # a cancelled segmented run must not leave its span behind
    plan = host.plan_videocr(video_path, ocr_lang, crop_coords, use_saved_crop, video_resolution)
    # Bind the exact geometry used by this OCR invocation to its workflow thread.
    # Reading Settings again after OCR could pick a different default crop.
    host.workflow_context.ocr_geometry = host.videocr_plan_geometry(plan)
    video_dir = os.path.dirname(video_path)
    video_name_no_ext = os.path.splitext(os.path.basename(video_path))[0]
    output_srt = output_srt or os.path.join(video_dir, video_name_no_ext + ".raw.srt")
    os.makedirs(os.path.dirname(os.path.abspath(output_srt)), exist_ok=True)
    if os.path.exists(output_srt):
        os.remove(output_srt)
    # The resident OCR worker may have OCRed this video while the previous job translated.
    with host.OCR_WORKER.foreground(
        lambda: host.videocr_plan_key(plan),
        check_cancel=host.check_cancel_requested,
        on_wait=lambda: host.log_to_app("Video này đang được OCR trước; chờ lượt OCR đó xong..."),
        on_progress=lambda fraction: host.report_step_progress(fraction, 1),
    ) as staged:
        if staged:
            with open(staged, "rb") as staged_file:
                staged_srt = staged_file.read()
            fsio.write_bytes_atomic(output_srt, staged_srt, make_parents=False, **host.legacy_write_options(output_srt))
            host.report_step_progress(1, 1)
            host.log_to_app("Dùng kết quả OCR đã chạy trước cho video này (cùng file video, cùng thiết lập OCR).")
        else:
            host.execute_videocr_plan(plan, output_srt)

    host.workflow_context.ocr_span = None
    host.log_to_app(f"Quét phụ đề thành công: {output_srt}")
    return output_srt
