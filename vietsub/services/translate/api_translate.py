"""Translating an SRT through a chat-completions API: chunks, retries, validation and the resume cache."""
import hashlib
import json
import os
import shutil
import time

from vietsub import glossary as translation_glossary
from vietsub.core.context import HOST as host
from vietsub.sources import local as local_source


def infer_translation_video_path(srt_path):
    directory = os.path.dirname(srt_path)
    base_name = os.path.splitext(os.path.basename(srt_path))[0]
    if base_name.endswith(".raw"):
        base_name = base_name[:-4]
    for extension in local_source.LOCAL_VIDEO_EXTENSIONS:
        candidate = os.path.join(directory, base_name + extension)
        if os.path.isfile(candidate):
            return candidate
    return os.path.join(directory, base_name + ".mp4")


def translation_output_path(srt_path, output_srt=None):
    if output_srt:
        return output_srt
    directory = os.path.dirname(srt_path)
    base_name = os.path.splitext(os.path.basename(srt_path))[0]
    if base_name.endswith(".raw"):
        base_name = base_name[:-4]
    return os.path.join(directory, base_name + ".vi.srt")


def translate_api_chunk(runtime_config, source_srt, chunk_index, chunk_count):
    source_lang = runtime_config.get("source_lang") or "ch"
    messages = [
        {
            "role": "system",
            "content": host.build_translation_system_prompt(source_lang),
        },
        {
            "role": "user",
            "content": host.build_translation_prompt(
                source_srt,
                runtime_config.get("translation_instructions"),
                source_lang=source_lang,
                glossary=runtime_config.get("glossary"),
            ),
        },
    ]
    for attempt in range(1, host.TRANSLATION_API_MAX_ATTEMPTS + 1):
        host.check_cancel_requested()
        host.log_to_app(
            f"Gửi đoạn {chunk_index}/{chunk_count} tới {runtime_config['label']} "
            f"(lần thử {attempt}/{host.TRANSLATION_API_MAX_ATTEMPTS})..."
        )
        label = runtime_config["label"]
        try:
            use_stream = not runtime_config.get("stream_unsupported")
            try:
                response = host.request_translation_completion(runtime_config, messages, stream=use_stream)
            except host.TranslationApiError as error:
                if not (use_stream and error.stream_unsupported):
                    raise
                # Remember the rejection so later chunks of this job go straight to JSON.
                runtime_config["stream_unsupported"] = True
                host.log_to_app(f"{label} không hỗ trợ streaming; chuyển sang JSON đầy đủ.", "error")
                response = host.request_translation_completion(runtime_config, messages, stream=False)
            translated = host.extract_api_translated_srt(response, source_srt, source_lang=source_lang)
            host.log_to_app(f"Đã dịch xong đoạn {chunk_index}/{chunk_count}.")
            return translated
        except host.TranslationApiError as error:
            if not error.retryable or attempt >= host.TRANSLATION_API_MAX_ATTEMPTS:
                raise host.TranslationApiError(
                    f"Dịch đoạn {chunk_index}/{chunk_count} qua {label} thất bại: {error}",
                    status=error.status,
                ) from error
            planned_delay = host.TRANSLATION_API_RETRY_DELAYS[
                min(attempt - 1, len(host.TRANSLATION_API_RETRY_DELAYS) - 1)
            ]
            delay = max(planned_delay, error.retry_after or 0)
            host.log_to_app(
                f"API lỗi ở đoạn {chunk_index}/{chunk_count}; thử lại sau {delay} giây: {error}",
                "error",
            )
        except ValueError as error:
            # The model answered, but the SRT failed validation (missing blocks, changed
            # timestamps, Chinese or bilingual echo); the same request rarely does better.
            raise RuntimeError(
                f"Dịch đoạn {chunk_index}/{chunk_count} qua {label} thất bại: {error}"
            ) from error
        for _ in range(int(delay)):
            host.check_cancel_requested()
            time.sleep(1)
    raise RuntimeError("Không thể dịch đoạn phụ đề qua API.")


def translation_cache_fingerprint(runtime_config):
    """Separate resumable chunks whenever the translation configuration changes."""
    source_lang = runtime_config.get("source_lang") or "ch"
    instructions = host.validate_translation_instructions(runtime_config.get("translation_instructions"))
    glossary = runtime_config.get("glossary")
    glossary_hash = str(runtime_config.get("glossary_hash") or translation_glossary.fingerprint(glossary))
    # Hash the exact prompt templates so any wording change starts fresh parts.
    prompt_template = (
        host.build_translation_system_prompt(source_lang)
        + host.build_translation_prompt(
            "{SRT}",
            instructions,
            source_lang=source_lang,
            glossary=glossary if glossary_hash else None,
        )
    )
    identity = {
        "provider": str(runtime_config.get("provider") or ""),
        "base_url": str(runtime_config.get("base_url") or ""),
        "model": str(runtime_config.get("model") or ""),
        "prompt_version": host.TRANSLATION_PROMPT_VERSION,
        "source_lang": source_lang,
        "prompt_template": hashlib.sha256(prompt_template.encode("utf-8")).hexdigest(),
        "translation_instructions": instructions,
    }
    if glossary_hash:
        identity["glossary_hash"] = glossary_hash
    encoded = json.dumps(identity, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:12]


def translate_srt_via_api(srt_path, runtime_config, output_srt=None, source_lang="ch"):
    host.check_cancel_requested()
    # A per-job copy: it carries the source language and remembers whether the
    # gateway rejected streaming, without changing the caller's settings dict.
    runtime_config = {**runtime_config, "source_lang": source_lang or "ch"}
    with open(srt_path, "r", encoding="utf-8-sig") as source_file:
        srt_content = source_file.read().strip()
    if not srt_content:
        raise ValueError("File phụ đề trống. Không có gì để dịch.")

    video_path = host.infer_translation_video_path(srt_path)
    video_duration = host.get_video_duration_seconds(video_path) if os.path.isfile(video_path) else None
    translation_chunks, is_chunked = host.split_srt_for_translation(
        srt_content,
        video_duration_seconds=video_duration,
    )
    if is_chunked:
        host.log_to_app(
            f"SRT dài hoặc dày; chia thành {len(translation_chunks)} đoạn để dịch qua "
            f"{runtime_config['label']}."
        )
    else:
        host.log_to_app(f"SRT nằm trong giới hạn một request; gửi một lần qua {runtime_config['label']}.")

    output_translated_srt = host.translation_output_path(srt_path, output_srt)
    parts_dir = output_translated_srt + ".parts"
    os.makedirs(parts_dir, exist_ok=True)
    translated_chunks = []
    config_hash = host.translation_cache_fingerprint(runtime_config)
    try:
        for chunk_index, source_chunk in enumerate(translation_chunks, 1):
            source_hash = hashlib.sha256(source_chunk.encode("utf-8")).hexdigest()[:16]
            part_path = os.path.join(
                parts_dir,
                f"part-{chunk_index:04d}-{source_hash}-{config_hash}.srt",
            )
            translated = None
            if os.path.isfile(part_path):
                try:
                    with open(part_path, "r", encoding="utf-8-sig") as cached_file:
                        translated = host.normalize_translated_srt(
                            source_chunk, cached_file.read().strip(), source_lang=source_lang
                        )
                    host.log_to_app(f"Dùng lại đoạn dịch đã lưu {chunk_index}/{len(translation_chunks)}.")
                except (OSError, UnicodeError, ValueError):
                    translated = None
            if translated is None:
                translated = host.translate_api_chunk(
                    runtime_config,
                    source_chunk,
                    chunk_index,
                    len(translation_chunks),
                )
                host.write_text_atomic(part_path, translated)
            translated_chunks.append(translated)
            host.report_step_progress(chunk_index, len(translation_chunks))

        translated_srt = host.normalize_translated_srt(
            srt_content,
            "\n\n".join(chunk.strip() for chunk in translated_chunks),
            source_lang=source_lang,
        )
        host.write_text_atomic(output_translated_srt, translated_srt)
    except Exception:
        host.log_to_app(
            f"Các đoạn dịch tạm được giữ tại: {parts_dir}; lần chạy lại sẽ tiếp tục từ đoạn đã xong.",
            "error",
        )
        raise
    else:
        shutil.rmtree(parts_dir, ignore_errors=True)

    host.log_to_app(f"Đã tạo file phụ đề dịch thành công: {output_translated_srt}")
    return output_translated_srt
