"""Pure helpers for driving the VideOCR command line: option checks, crop maths and timeouts."""

import math
import re

SUPPORTED_OCR_LANGS = {"ch", "en", "ja", "ko", "vi"}

SUPPORTED_OCR_MODEL_MODES = {"auto", "fast", "accurate"}

MAX_OCR_FRAMES_TO_SKIP = 10

# Minimum wall-clock limit for one VideOCR process; longer spans get more time.
VIDEOCR_PROCESS_TIMEOUT_SECONDS = 30 * 60

VIDEOCR_UNKNOWN_SPAN_TIMEOUT_SECONDS = 4 * 60 * 60


def validate_ocr_lang(value):
    if not isinstance(value, str) or value not in SUPPORTED_OCR_LANGS:
        raise ValueError("Ngôn ngữ OCR này chưa được hỗ trợ.")
    return value


def validate_ocr_model_mode(value):
    if value in (None, ""):
        return "auto"
    if not isinstance(value, str) or value not in SUPPORTED_OCR_MODEL_MODES:
        raise ValueError("Chế độ model OCR không hợp lệ.")
    return value


def validate_ocr_frames_to_skip(value):
    if value in (None, ""):
        return None
    if isinstance(value, bool):
        raise ValueError("Số khung hình bỏ qua phải là số nguyên.")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValueError("Số khung hình bỏ qua phải là số nguyên.")
    if not 0 <= number <= MAX_OCR_FRAMES_TO_SKIP:
        raise ValueError(f"Số khung hình bỏ qua phải từ 0 đến {MAX_OCR_FRAMES_TO_SKIP}.")
    return number


def validate_crop_coords(value, allow_none=True):
    if value is None and allow_none:
        return None
    if not isinstance(value, dict):
        raise ValueError("Vùng OCR không hợp lệ.")
    required = ("crop_x", "crop_y", "crop_width", "crop_height")
    try:
        coords = {key: round(float(value[key]), 6) for key in required}
    except (KeyError, TypeError, ValueError):
        raise ValueError("Vùng OCR phải có đủ tọa độ x, y, rộng và cao.")
    if not (
        0 <= coords["crop_x"] < 1
        and 0 <= coords["crop_y"] < 1
        and 0 < coords["crop_width"] <= 1 - coords["crop_x"] + 1e-6
        and 0 < coords["crop_height"] <= 1 - coords["crop_y"] + 1e-6
    ):
        raise ValueError("Vùng OCR phải nằm hoàn toàn bên trong khung video.")
    return coords


def videocr_ini_flag(settings, key, default="true"):
    value = str(settings.get(key, default)).strip().lower()
    return value if value in {"true", "false"} else default


def format_videocr_time(seconds):
    total_seconds = max(0, int(seconds))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def align_crop_for_h264(pixel_crop, resolution):
    if not pixel_crop or not resolution:
        return None
    crop_x, crop_y, crop_width, crop_height = pixel_crop
    frame_width, frame_height = resolution
    left = max(0, crop_x - (crop_x % 2))
    top = max(0, crop_y - (crop_y % 2))
    right = min(frame_width, crop_x + crop_width)
    bottom = min(frame_height, crop_y + crop_height)
    right -= right % 2
    bottom -= bottom % 2
    if right - left < 2 or bottom - top < 2:
        return None
    return left, top, right - left, bottom - top


def build_videocr_normalization_filter(normalized_crop, pixel_crop, resolution):
    if normalized_crop and pixel_crop and resolution:
        target_crop = align_crop_for_h264(pixel_crop, resolution)
        if target_crop:
            _, _, target_width, target_height = target_crop
            crop_x = normalized_crop["crop_x"]
            crop_y = normalized_crop["crop_y"]
            crop_width = normalized_crop["crop_width"]
            crop_height = normalized_crop["crop_height"]
            return (
                f"crop=w='max(2,trunc(iw*{crop_width:.9f}/2)*2)'"
                f":h='max(2,trunc(ih*{crop_height:.9f}/2)*2)'"
                f":x='trunc(iw*{crop_x:.9f}/2)*2'"
                f":y='trunc(ih*{crop_y:.9f}/2)*2',"
                f"scale={target_width}:{target_height}:flags=bilinear,setsar=1"
            )
    if resolution:
        target_width = resolution[0] - (resolution[0] % 2)
        target_height = resolution[1] - (resolution[1] % 2)
        return (
            f"scale={target_width}:{target_height}:force_original_aspect_ratio=decrease:flags=bilinear,"
            f"pad={target_width}:{target_height}:(ow-iw)/2:(oh-ih)/2,setsar=1"
        )
    return ""


def videocr_timeout_seconds(span_seconds):
    """Wall-clock limit for one VideOCR run that scans span_seconds of video.

    CPU-only machines OCR slower than real time, so the limit grows with the span
    (3x plus 10 minutes of model start-up) and never drops below 30 minutes.
    """
    try:
        span = float(span_seconds)
    except (TypeError, ValueError):
        span = 0.0
    if not math.isfinite(span) or span <= 0:
        return VIDEOCR_UNKNOWN_SPAN_TIMEOUT_SECONDS
    return max(VIDEOCR_PROCESS_TIMEOUT_SECONDS, math.ceil(span * 3) + 600)


# What VideOCR prints while it works (recorded from the CLI: tests/fixtures/videocr/).
_PROGRESS_TIME = re.compile(r"Step 1/3: Processing video\.\.\. Current: (\d+):(\d+):(\d+) / (\d+):(\d+):(\d+)")
_PROGRESS_IMAGE = re.compile(r"Step ([23])/3: Performing .+ on image (\d+) of (\d+)")
#: The part of one VideOCR run each of its three steps covers.
_PROGRESS_SPANS = {1: (0.0, 0.45), 2: (0.45, 0.55), 3: (0.55, 1.0)}


def videocr_progress(line):
    """How far one VideOCR run is (0..1) according to a line of its output; None for any other line."""
    match = _PROGRESS_TIME.search(line)
    if match:
        hours, minutes, seconds, total_hours, total_minutes, total_seconds = (int(part) for part in match.groups())
        step, done = 1, hours * 3600 + minutes * 60 + seconds
        total = total_hours * 3600 + total_minutes * 60 + total_seconds
    else:
        match = _PROGRESS_IMAGE.search(line)
        if not match:
            return None
        step, done, total = (int(part) for part in match.groups())
    if total <= 0:
        return None
    start, end = _PROGRESS_SPANS[step]
    return start + (end - start) * min(1.0, done / total)
