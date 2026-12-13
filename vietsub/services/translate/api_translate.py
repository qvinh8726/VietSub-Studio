"""Translating an SRT through a chat-completions API: parallel chunks, rate limits, retries, the resume cache."""
import contextlib
import hashlib
import json
import os
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from vietsub import glossary as translation_glossary
from vietsub.core.context import HOST as host
from vietsub.core.ratelimit import MAX_CONCURRENCY, RateLimit, RequestGate
from vietsub.sources import local as local_source

#: Per-thread workflow state that a translation worker takes over from the job's thread.
INHERITED_CONTEXT = ("cancel_event", "quiet", "detached")
#: Answers that ask the whole job to slow down, not only the request that got them.
SLOW_DOWN_STATUSES = frozenset({429, 503})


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
                continuity_context=runtime_config.get("continuity_context"),
            ),
        },
    ]
    # Shared by the chunks of one job that translate in parallel (see translate_pending_chunks).
    gate = runtime_config.get("request_gate")
    for attempt in range(1, host.TRANSLATION_API_MAX_ATTEMPTS + 1):
        host.check_cancel_requested()
        host.log_to_app(
            f"Gửi đoạn {chunk_index}/{chunk_count} tới {runtime_config['label']} "
            f"(lần thử {attempt}/{host.TRANSLATION_API_MAX_ATTEMPTS})..."
        )
        label = runtime_config["label"]
        try:
            with gate.slot(host.check_cancel_requested) if gate else contextlib.nullcontext():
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
            if gate is not None and (error.status in SLOW_DOWN_STATUSES or error.retry_after):
                # Every chunk of the job waits, and fewer run at once from now on.
                gate.back_off(delay)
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
    continuity_context = runtime_config.get("continuity_context") or ""
    # Hash the exact prompt templates so any wording change starts fresh parts.
    prompt_template = (
        host.build_translation_system_prompt(source_lang)
        + host.build_translation_prompt(
            "{SRT}",
            instructions,
            source_lang=source_lang,
            glossary=glossary if glossary_hash else None,
            continuity_context=continuity_context or None,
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


def read_cached_chunk(part_path, source_chunk, source_lang, chunk_index, chunk_count):
    """The translation of a chunk saved by an earlier run, or None when there is none or it no longer fits."""
    if not os.path.isfile(part_path):
        return None
    try:
        with open(part_path, "r", encoding="utf-8-sig") as cached_file:
            translated = host.normalize_translated_srt(source_chunk, cached_file.read().strip(), source_lang=source_lang)
    except (OSError, UnicodeError, ValueError):
        return None
    host.log_to_app(f"Dùng lại đoạn dịch đã lưu {chunk_index}/{chunk_count}.")
    return translated


def translate_chunks_in_parallel(indexes, translate_one, workers):
    """Yield (index, translation) as chunks finish, ``workers`` at a time.

    A failed chunk stops the chunks that have not started; the ones in flight finish and
    are saved, so a rerun resumes after them. The error raised is a cancellation if there
    was one, else the failure of the earliest chunk.
    """
    context = host.workflow_context
    inherited = {name: getattr(context, name) for name in INHERITED_CONTEXT if hasattr(context, name)}
    stopped = threading.Event()

    def run(index):
        if stopped.is_set():
            return None
        for name, value in inherited.items():
            setattr(host.workflow_context, name, value)
        try:
            return translate_one(index)
        except BaseException:
            stopped.set()
            raise

    errors = {}
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="vietsub-translate") as pool:
        futures = {pool.submit(run, index): index for index in indexes}
        try:
            for future in as_completed(futures):
                error = future.exception()
                if error is not None:
                    if not errors:
                        host.log_to_app(
                            f"Đoạn {futures[future]} dịch lỗi; chờ các đoạn đang gửi xong rồi dừng "
                            "(đoạn đã xong được giữ lại cho lần chạy sau).",
                            "error",
                        )
                    errors[futures[future]] = error
                elif (translated := future.result()) is not None:
                    yield futures[future], translated
        finally:
            stopped.set()
    if errors:
        cancelled = [error for error in errors.values() if isinstance(error, host.WorkflowCancelled)]
        raise cancelled[0] if cancelled else errors[min(errors)]


def translate_pending_chunks(runtime_config, indexes, translate_one):
    """Yield (index, translation) for each chunk of ``indexes``, in parallel when the provider allows it."""
    workers = max(1, min(int(runtime_config.get("max_concurrency") or 1), len(indexes), MAX_CONCURRENCY))
    per_minute = float(runtime_config.get("requests_per_minute") or 0)
    if workers > 1 or per_minute:
        runtime_config["request_gate"] = RequestGate(RateLimit(workers, per_minute))
    if workers == 1:
        for index in indexes:
            yield index, translate_one(index)
        return
    host.log_to_app(
        f"Dịch song song {len(indexes)} đoạn, tối đa {workers} request cùng lúc tới {runtime_config['label']}."
    )
    yield from host.translate_chunks_in_parallel(indexes, translate_one, workers)


def translate_srt_via_api(srt_path, runtime_config, output_srt=None, source_lang="ch"):
    host.check_cancel_requested()
    # A per-job copy: it carries the source language, the request gate shared by the
    # job's chunks and whether the gateway rejected streaming, without changing the
    # caller's settings dict.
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
    config_hash = host.translation_cache_fingerprint(runtime_config)
    chunk_count = len(translation_chunks)
    part_paths = [
        os.path.join(
            parts_dir,
            f"part-{chunk_index:04d}-{hashlib.sha256(source_chunk.encode('utf-8')).hexdigest()[:16]}-{config_hash}.srt",
        )
        for chunk_index, source_chunk in enumerate(translation_chunks, 1)
    ]

    def translate_one(chunk_index):
        translated = host.translate_api_chunk(runtime_config, translation_chunks[chunk_index - 1], chunk_index, chunk_count)
        host.write_text_atomic(part_paths[chunk_index - 1], translated)
        return translated

    try:
        translated_chunks = [
            host.read_cached_chunk(part_path, source_chunk, source_lang, chunk_index, chunk_count)
            for chunk_index, (part_path, source_chunk) in enumerate(zip(part_paths, translation_chunks), 1)
        ]
        pending = [chunk_index for chunk_index, chunk in enumerate(translated_chunks, 1) if chunk is None]
        done = chunk_count - len(pending)
        if done:
            host.report_step_progress(done, chunk_count)
        for chunk_index, translated in host.translate_pending_chunks(runtime_config, pending, translate_one):
            translated_chunks[chunk_index - 1] = translated
            done += 1
            host.report_step_progress(done, chunk_count)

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
