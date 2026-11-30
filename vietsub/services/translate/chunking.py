"""Split a long SRT into chunks a model can translate in one request."""
import math

from vietsub.core import srt_utils

SRT_TIMECODE_PATTERN = srt_utils.TIMECODE_PATTERN
format_srt_blocks = srt_utils.format_blocks
parse_srt_blocks = srt_utils.parse_blocks
srt_timestamp_milliseconds = srt_utils.timecode_ms
validate_srt_structure = srt_utils.validate_blocks

TRANSLATION_CHUNK_THRESHOLD_SECONDS = 45 * 60

TRANSLATION_CHUNK_TARGET_SECONDS = 30 * 60

TRANSLATION_CHUNK_MAX_BLOCKS = 400

TRANSLATION_CHUNK_MAX_CHARS = 24_000


def split_srt_for_translation(srt_content, video_duration_seconds=None):
    blocks = parse_srt_blocks(srt_content)
    if not blocks:
        raise ValueError("SRT gốc không có cấu trúc block hợp lệ.")
    validate_srt_structure(srt_content, "SRT gốc")
    end_milliseconds = max(
        srt_timestamp_milliseconds(SRT_TIMECODE_PATTERN.fullmatch(timecode).group(2))
        for _, timecode, _ in blocks
    )
    try:
        declared_duration = float(video_duration_seconds)
    except (TypeError, ValueError):
        declared_duration = None
    if declared_duration is None or not math.isfinite(declared_duration) or declared_duration <= 0:
        declared_duration = end_milliseconds / 1000
    # Size limits apply to every video so a dense SRT never exceeds one request's
    # output budget; the 30-minute time boundary only applies to long videos.
    use_time_boundaries = declared_duration > TRANSLATION_CHUNK_THRESHOLD_SECONDS
    if not use_time_boundaries and (
        len(blocks) <= TRANSLATION_CHUNK_MAX_BLOCKS
        and len(format_srt_blocks(blocks)) <= TRANSLATION_CHUNK_MAX_CHARS
    ):
        return [srt_content], False

    chunks = []
    current = []
    current_chars = 0
    chunk_start_milliseconds = None
    next_time_boundary = None
    target_chunk_milliseconds = TRANSLATION_CHUNK_TARGET_SECONDS * 1000

    for block in blocks:
        _, timecode, text = block
        start_milliseconds = srt_timestamp_milliseconds(
            SRT_TIMECODE_PATTERN.fullmatch(timecode).group(1)
        )
        # Count the blank-line separator too, so a joined chunk stays within the limit.
        block_chars = len(format_srt_blocks([block])) + 1
        reached_time_boundary = (
            current
            and next_time_boundary is not None
            and start_milliseconds >= next_time_boundary
        )
        reached_size_boundary = current and (
            len(current) >= TRANSLATION_CHUNK_MAX_BLOCKS
            or current_chars + block_chars > TRANSLATION_CHUNK_MAX_CHARS
        )
        if reached_time_boundary or reached_size_boundary:
            chunks.append(format_srt_blocks(current))
            current = []
            current_chars = 0
            chunk_start_milliseconds = None
            next_time_boundary = None

        if chunk_start_milliseconds is None:
            chunk_start_milliseconds = start_milliseconds
            if use_time_boundaries:
                next_time_boundary = chunk_start_milliseconds + target_chunk_milliseconds
        current.append(block)
        current_chars += block_chars

    if current:
        chunks.append(format_srt_blocks(current))
    return chunks, True
