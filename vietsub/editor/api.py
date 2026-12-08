"""Flask adapter for Auto Edit. The legacy app remains the authority for projects."""
import copy
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import struct
import sys
import tempfile
from threading import Event, Thread
import time
import uuid
import zlib

from flask import Blueprint, jsonify, request, send_file

from vietsub import glossary as translation_glossary
from vietsub import manifest, publish, redaction, srt_utils, storage
from vietsub.core import fsio, srt_review, subtitle_ops
from vietsub.core.context import AppContext
from .jobs import EditorJobs, INTERRUPTED_ERROR, TERMINAL
from .options import BORDER_STYLES, CASE_MODES, DEFAULTS, FONTS, PRESETS, SUBTITLE_ANIMATIONS, normalize
from .providers import CREDENTIALS, TTS_PROVIDERS, describe, requires_key, tts_names, tts_spec
from . import renderer, runtime

ACTIONS = ("render", "tts", "extract_audio", "audio_preview", "asr")


def _png(data):
    if len(data) < 45 or len(data) > 8 * 1024 * 1024 or data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Watermark phải là PNG hợp lệ, tối đa 8 MiB.")
    offset = 8; header = False; pixels = False; ended = False
    while offset + 12 <= len(data):
        size = struct.unpack(">I", data[offset:offset+4])[0]
        kind = data[offset+4:offset+8]
        body = data[offset+8:offset+8+size]
        if size > 8 * 1024 * 1024 or offset+size+12 > len(data):
            raise ValueError("PNG bị cắt hoặc chunk quá lớn.")
        crc = struct.unpack(">I", data[offset+8+size:offset+12+size])[0]
        if zlib.crc32(kind + body) & 0xffffffff != crc:
            raise ValueError("PNG có CRC không hợp lệ.")
        if not header:
            if kind != b"IHDR" or size != 13:
                raise ValueError("PNG thiếu IHDR.")
            width, height = struct.unpack(">II", body[:8])
            if not 1 <= width <= 4096 or not 1 <= height <= 4096:
                raise ValueError("Ảnh PNG chỉ hỗ trợ tối đa 4096 × 4096.")
            header = True
        if kind == b"IDAT":
            pixels = pixels or size > 0
        if kind == b"IEND":
            ended = size == 0 and offset + size + 12 == len(data)
            break
        offset += size+12
    if not ended or not pixels:
        raise ValueError("PNG chưa đầy đủ dữ liệu ảnh.")


class EditorAPI:
    def __init__(self, context: AppContext):
        self.ctx = context
        self.jobs = EditorJobs()
        self.blueprint = Blueprint("editor", __name__)
        self._routes()

    def config(self):
        return self.ctx.load_config()

    def _project(self, job_id, *, require_ready=False):
        job, result = self.ctx.project_for_job(job_id)
        if require_ready:
            if (job.get("status") != "success" or not job.get("result_ready")
                    or job_id in {self.ctx.current_job_id, self.ctx.prefetch_job_id}):
                raise RuntimeError("Chỉ Auto Edit dự án VietSub đã hoàn tất và không còn xử lý.")
            self.ctx.validate_project_result(result)
        value = manifest.snapshot(result, video_id=job.get("video_id") or "", source_url=job.get("source_url") or "",
                                  status=job.get("status") or "error", geometry_fallback=self.ctx.project_geometry_fallback(job))
        if require_ready:
            for key in ("video", "translated_srt"):
                if not value["assets"][key] or not storage.safe_regular(value["assets"][key]):
                    raise RuntimeError("Video hoặc SRT không còn khả dụng; không thể Auto Edit.")
        return job, result, value

    def _options(self, value, submitted=None):
        options = normalize(submitted, base=value.get("editor_options"), inherited_crop=value.get("crop_box"))
        # HTTP paths are never trusted: only a PNG registered via this project's
        # upload endpoint may be used by FFmpeg, not a random local/network file.
        if options["watermark_path"]:
            known = value.get("editor_options", {}).get("watermark_path", "")
            if options["watermark_path"] != known or (options["watermark_enabled"] and not storage.safe_regular(known)):
                raise ValueError("Watermark chưa được đăng ký cho dự án; hãy tải ảnh PNG lại.")
        return options

    def _tts_config(self, config, provider):
        """The settings plus the decrypted key of an official provider, for one task: never saved."""
        spec = tts_spec(provider)
        if not requires_key(spec):
            return config
        from vietsub.services.tts import settings as tts_settings
        key = tts_settings.credential(config, provider, self.ctx.unprotect_secret)
        if not key:
            raise ValueError(f"Chưa nhập API key {spec.label} trong Thiết lập.")
        if provider == "azure_speech" and not tts_settings.azure_region(config):
            raise ValueError(f"Chưa nhập region {spec.label} trong Thiết lập.")
        return {**config, CREDENTIALS: {provider: key}}

    def _tts_providers(self, config):
        from vietsub.services.tts import settings as tts_settings
        saved = tts_settings.saved_keys(config)
        azure_region = tts_settings.azure_region(config)
        return [{**describe(spec),
                 "configured": (
                     not requires_key(spec)
                     or (spec.id in saved and (spec.id != "azure_speech" or bool(azure_region)))
                 ),
                 "default_voice": tts_settings.default_voice(config, spec.id)}
                for spec in TTS_PROVIDERS.specs("tts")]

    def _signed(self, task):
        task = copy.deepcopy(task)
        task.pop("assets", None)
        task.pop("_protected_paths", None)
        path = task.get("output_path") or ""
        if task.get("status") == "success" and path and storage.safe_regular(path):
            text = f"editor|{task['id']}|{path}".encode("utf-8")
            signature = hmac.new(self.ctx.api_token.encode("ascii"), text, hashlib.sha256).hexdigest()
            task["output_url"] = f"/api/editor/jobs/{task['id']}/output?signature={signature}"
        else:
            task["output_url"] = ""
        return task

    def _progress_update(self, identifier, update):
        """Bridge worker diagnostics to the same live log used by the Nhật ký tab."""
        last_message = None
        def report(**values):
            nonlocal last_message
            update(**values)
            message = values.get("message")
            if message and message != last_message:
                level = "error" if values.get("level") in {"error", "warning"} else "system"
                self.ctx.log(f"[Auto Edit {identifier[:8]}] {message}", level)
                last_message = message
        return report

    def _finish(self, result, manifest_path, task, state):
        with manifest.LOCK:
            value = manifest.snapshot(result)
            stage = {"status": state, "task_id": task["id"], "action": task["action"],
                     "updated_at": int(time.time()), "error": task.get("error", ""),
                     "warnings": task.get("warnings", []), "percent": task.get("percent", 0),
                     "output_path": task.get("output_path", ""), "output_kind": task.get("output_kind", "")}
            for key in ("duration", "preview_source"):
                if key in task:
                    stage[key] = task[key]
            value["stages"]["editor"] = stage
            if state == "success":
                value["assets"].update(task.get("assets", {}))
                stale = dict(value.get("srt_stale_assets") or {})
                if task.get("action") == "render":
                    value["last_editor_render"] = copy.deepcopy(stage)
                    stale["edited_video"] = False
                    if (task.get("assets") or {}).get("tts_audio"):
                        stale["tts_audio"] = False
                elif task.get("action") == "tts":
                    stale["tts_audio"] = False
                if stale:
                    value["srt_stale_assets"] = stale
            value["updated_at"] = int(time.time())
            manifest.write_atomic(manifest_path, value)
        if state == "success" and task["action"] == "audio_preview":
            # Preview WAVs are a bounded cache, not durable rendered assets.
            # Retain the newest eight (including the just-published result).
            directory = Path(result["project_dir"]) / ".vietsub-editor-previews"
            try:
                manifest._safe_path(str(directory))
                paths = [str(path) for path in directory.glob("*.wav")
                         if len(path.stem) == 32 and all(c in "0123456789abcdef" for c in path.stem)
                         and str(path) != task.get("output_path")]
                inventory = storage.inventory(paths)
                stale = sorted(inventory, key=lambda path: inventory[path].st_mtime_ns, reverse=True)[7:]
                storage.delete_inventory({path: inventory[path] for path in stale})
            except (OSError, ValueError):
                pass  # A cache cleanup failure must not invalidate a committed result.
        self.ctx.log(f"[Auto Edit] {task['action']}: {state}" + (f" · {task.get('error')}" if state == "error" else ""),
                            "error" if state == "error" else "system")

    def _restored_task(self, job_id, result, value):
        current = self.jobs.for_project(job_id)
        if current:
            return current
        stage = value.get("stages", {}).get("editor", {})
        identifier = stage.get("task_id", "")
        if not isinstance(identifier, str) or len(identifier) != 32 or any(c not in '0123456789abcdef' for c in identifier):
            return None
        status = stage.get("status")
        interrupted = status in {"queued", "running"}
        if status not in TERMINAL and not interrupted:
            return None
        output = stage.get("output_path", "")
        if output:
            try:
                Path(output).resolve().relative_to(Path(result["project_dir"]).resolve())
            except (ValueError, TypeError):
                output = ""
        task = {"id": identifier, "job_id": job_id, "action": stage.get("action", "render"),
                "status": "error" if interrupted else status, "phase": "interrupted" if interrupted else status,
                "percent": 100 if status == "success" else 0, "fps": 0,
                "error": INTERRUPTED_ERROR if interrupted else stage.get("error", ""),
                "warnings": stage.get("warnings", []), "output_path": output,
                "output_kind": stage.get("output_kind", ""), "restored": True}
        for key in ("duration", "preview_source"):
            if key in stage:
                task[key] = stage[key]
        self.jobs.restore(task)
        return task

    def _last_render(self, job_id, result, value):
        stage = value.get('last_editor_render') or {}
        if not isinstance(stage, dict):
            raise ValueError("Thông tin kết quả editor đã lưu không hợp lệ; giữ nguyên manifest để khôi phục.")
        path = value.get('assets', {}).get('edited_video') or ''
        if not path or not storage.safe_regular(path):
            return None
        try:
            Path(path).resolve().relative_to(Path(result['project_dir']).resolve())
        except ValueError:
            return None
        identifier = stage.get('task_id') or hashlib.sha256((job_id+'|'+path).encode('utf-8')).hexdigest()[:32]
        if not isinstance(identifier, str) or len(identifier) != 32 or any(c not in '0123456789abcdef' for c in identifier):
            return None
        task = {'id': identifier, 'job_id': job_id, 'action': 'render', 'status': 'success', 'phase': 'done',
                'percent': 100, 'fps': 0, 'error': '', 'warnings': stage.get('warnings', []),
                'output_path': path, 'output_kind': 'video', 'restored': True, '_historical': True}
        self.jobs.restore(task)
        return self._signed(task)

    def _body(self, fields, required=()):
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or set(data) - set(fields) or any(key not in data for key in required):
            raise ValueError("JSON Auto Edit không hợp lệ hoặc có trường không hỗ trợ.")
        return data

    def _srt_paths(self, result, value):
        project_dir = Path(result["project_dir"]).resolve()
        translated_srt = value["assets"].get("translated_srt") or ""
        if not translated_srt or not storage.safe_regular(translated_srt):
            raise RuntimeError("File phụ đề Việt không còn khả dụng.")
        try:
            Path(translated_srt).resolve().relative_to(project_dir)
        except ValueError as error:
            raise RuntimeError("File phụ đề Việt nằm ngoài thư mục dự án.") from error
        raw_srt = value["assets"].get("raw_srt") or ""
        if raw_srt:
            try:
                if not storage.safe_regular(raw_srt):
                    raw_srt = ""
                else:
                    Path(raw_srt).resolve().relative_to(project_dir)
            except ValueError:
                raw_srt = ""
        return translated_srt, raw_srt

    def _srt_lock_reason(self, job_id, translated_srt):
        if self.jobs.active(job_id):
            return "Không thể sửa phụ đề trong khi Auto Edit đang chạy tác vụ cho dự án này."
        if job_id in {self.ctx.current_job_id, self.ctx.prefetch_job_id}:
            return "Không thể sửa phụ đề trong khi VietSub đang xử lý dự án này."
        uploader = self.ctx.uploader_api
        if uploader is not None:
            protected = {storage.canonical(path) for path in uploader.protected_paths() if path}
            if storage.canonical(translated_srt) in protected:
                return "Không thể sửa phụ đề trong khi Publish Hub đang sử dụng file SRT này."
        return ""

    def _attach_raw(self, cues, raw_srt):
        raw_cues = []
        if raw_srt:
            try:
                raw_cues = srt_utils.read_srt_file(raw_srt, allow_empty=True)
            except (OSError, ValueError):
                raw_cues = []
        matched = srt_utils.match_raw_cues(cues, raw_cues)
        enriched = [{**cue, "raw_text": raw_text} for cue, raw_text in zip(cues, matched)]
        return enriched, bool(raw_cues)

    def _check_admission_open(self):
        if self.ctx.shutdown_event.is_set():
            raise RuntimeError("App đang đóng.")
        update_lock = self.ctx.update_install_lock
        if update_lock is not None and update_lock.locked():
            raise RuntimeError("App đang chuẩn bị cài đặt bản cập nhật; hãy thử lại sau.")

    def _write_srt_and_manifest(self, result, value, translated_srt, write_fn):
        """Write SRT + manifest consistently; roll back SRT bytes if manifest commit fails."""
        manifest_path = manifest.path_for(result)
        manifest._safe_path(manifest_path)
        prior_bytes = None
        if storage.safe_regular(translated_srt):
            try:
                with open(translated_srt, "rb") as handle:
                    prior_bytes = handle.read(srt_utils.MAX_SRT_BYTES + 1)
            except OSError:
                prior_bytes = None
        saved_cues = write_fn()
        now = int(time.time())
        value["srt_manually_edited"] = True
        value["srt_updated_at"] = now
        value["updated_at"] = now
        assets = value.get("assets") if isinstance(value.get("assets"), dict) else {}
        value["srt_stale_assets"] = {
            "edited_video": bool(assets.get("edited_video")),
            "tts_audio": bool(assets.get("tts_audio")),
        }
        try:
            manifest.write_atomic(manifest_path, value)
        except Exception:
            if prior_bytes is not None:
                try:
                    tmp = None
                    with tempfile.NamedTemporaryFile(
                        mode="wb", delete=False, prefix=".srt-rb-", suffix=".tmp",
                        dir=os.path.dirname(os.path.abspath(translated_srt)),
                    ) as handle:
                        tmp = handle.name
                        handle.write(prior_bytes)
                        handle.flush()
                        os.fsync(handle.fileno())
                    os.replace(tmp, translated_srt)
                except OSError:
                    pass
            raise
        return saved_cues

    def _prune_global_previews(self, keep_output_path=""):
        directory = Path(self.ctx.config_dir) / "editor-previews"
        try:
            manifest._safe_path(str(directory))
            if not directory.is_dir():
                return
            protected = self.jobs.protected_paths()
            cutoff = time.time() - 86400
            paths = [
                str(path) for path in directory.glob("*.wav")
                if len(path.stem) == 32 and all(c in "0123456789abcdef" for c in path.stem)
                and str(path) != keep_output_path
                and os.path.normcase(os.path.abspath(str(path))) not in protected
            ]
            inventory = storage.inventory(paths)
            ordered = sorted(inventory, key=lambda p: inventory[p].st_mtime_ns, reverse=True)
            stale = [p for idx, p in enumerate(ordered) if idx >= 15 or inventory[p].st_mtime < cutoff]
            if stale:
                storage.delete_inventory({p: inventory[p] for p in stale})
        except (OSError, ValueError):
            pass

    def enqueue_project_task(
        self,
        job_id,
        action,
        submitted_options=None,
        *,
        allow_preset_watermark=False,
        pipeline_meta=None,
        after_terminal=None,
    ):
        """Admit, reserve in manifest, and enqueue an Auto Edit task (shared by HTTP and Auto Pipeline)."""
        if not isinstance(job_id, str) or not isinstance(action, str) or action not in ACTIONS:
            raise ValueError("Job ID/action Auto Edit không hợp lệ.")
        checked_runtime_python = None
        for _attempt in range(2):
            runtime_probe_python = None
            with self.ctx.operation_admission_lock, self.ctx.queue_state_lock, manifest.LOCK:
                self._check_admission_open()
                _, result, value = self._project(job_id, require_ready=True)
                if allow_preset_watermark and isinstance(submitted_options, dict):
                    candidate_wm = submitted_options.get("watermark_path") or ""
                    if candidate_wm and storage.safe_regular(candidate_wm):
                        assets_root = (Path(result["project_dir"]) / ".vietsub-assets").resolve()
                        try:
                            Path(candidate_wm).resolve().relative_to(assets_root)
                            if not isinstance(value.get("editor_options"), dict):
                                value["editor_options"] = {}
                            value["editor_options"]["watermark_path"] = candidate_wm
                        except ValueError:
                            pass
                options = self._options(value, submitted_options if submitted_options is not None else {})
                if action == "tts" and not options["tts_voice"].strip():
                    raise ValueError("Hãy chọn giọng TTS trước khi tạo audio.")
                ffmpeg, ffprobe = self.ctx.ffmpeg(), self.ctx.ffprobe()
                if not ffmpeg or not ffprobe:
                    raise RuntimeError("Auto Edit cần FFmpeg và FFprobe trong PATH.")
                config = self.config()
                if action == "tts" or (action in ("render", "audio_preview") and options["tts_enabled"]):
                    config = self._tts_config(config, options["tts_provider"])
                if action == "render" and options["audio_mode"] == "instrumental":
                    model_dir = config.get("editor_separation_model_dir") or ""
                    filename = config.get("editor_separation_model") or "UVR-MDX-NET-Inst_HQ_3.onnx"
                    if not model_dir or not os.path.isfile(os.path.join(model_dir, filename)):
                        raise RuntimeError("Hãy cài model tách giọng và chọn thư mục model trong Runtime; app không tự tải model.")
                    rt_py = config.get("editor_runtime_python") or ""
                    if checked_runtime_python != rt_py:
                        runtime_probe_python = rt_py
                if runtime_probe_python is None:
                    directory = os.path.abspath(result["project_dir"])
                    manifest._safe_path(directory)
                    task_project = copy.deepcopy(value)
                    task_project["project_dir"] = directory

                    def execute(identifier, cancel, update):
                        return renderer.execute(
                            identifier, task_project, options, action, ffmpeg=ffmpeg, ffprobe=ffprobe,
                            fonts_dir=os.path.join(self.ctx.resource_dir, "static", "fonts"),
                            cancel=cancel, update=self._progress_update(identifier, update),
                            runtime_python=config.get("editor_runtime_python"),
                            capcut_config={
                                **config,
                                "separation_model_dir": config.get("editor_separation_model_dir"),
                                "separation_model": config.get("editor_separation_model") or "UVR-MDX-NET-Inst_HQ_3.onnx",
                            },
                        )

                    target = manifest.path_for(result)
                    value["editor_options"] = options
                    identifier = uuid.uuid4().hex
                    now = int(time.time())
                    value["stages"]["editor"] = {"status": "queued", "action": action, "task_id": identifier, "updated_at": now}
                    if isinstance(pipeline_meta, dict):
                        stage_pipeline = copy.deepcopy(pipeline_meta)
                        stage_pipeline.update(editor_task_id=identifier, auto_edit="queued", updated_at=now)
                        value["stages"]["pipeline"] = stage_pipeline
                    if self.jobs.active(job_id):
                        raise RuntimeError("Dự án đã có tác vụ Auto Edit.")
                    return self.jobs.submit(
                        job_id, action, execute, identifier=identifier,
                        prepare=lambda task: manifest.write_atomic(target, value),
                        finish=lambda task, state: self._finish(result, target, task, state),
                        after_terminal=after_terminal,
                        protected_paths=[*task_project["assets"].values(), options.get("watermark_path")],
                    )
            # Run external subprocess probe outside all global admission/queue/manifest locks.
            if not runtime.availability(runtime_probe_python or None)["audio_separator"]["available"]:
                raise RuntimeError("Chưa có audio-separator trong runtime đã chọn; FFmpeg thuần vẫn khả dụng.")
            checked_runtime_python = runtime_probe_python
        raise RuntimeError("Cấu hình runtime thay đổi liên tục; hãy thử lại.")

    def _run_ai_api_call(
        self,
        runtime_config,
        messages,
        *,
        max_tokens=512,
        deadline_seconds=60.0,
        label="Gợi ý Hook AI",
        thread_name="editor-suggest-hooks",
    ):
        """Bounded synchronous OpenAI-compatible API call isolated from workflow_lock with light retry."""
        import inspect

        deadline = time.monotonic() + float(deadline_seconds)
        timeout_msg = f"{label} quá thời gian chờ ({round(deadline_seconds)} giây)."
        api_fn = self.ctx.call_translation_api
        try:
            sig = inspect.signature(api_fn)
            accepts_timeout = "timeout" in sig.parameters or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
            )
        except (TypeError, ValueError):
            accepts_timeout = False

        max_attempts = 2
        for attempt in range(max_attempts):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(timeout_msg)
            state = {"response": None, "aborted": False}
            outcome = {}
            done = Event()

            def remember_response(resp):
                state["response"] = resp
                if state["aborted"]:
                    self.ctx.close_quietly(resp)

            call_kwargs = {"max_tokens": int(max_tokens), "stream": False, "response_hook": remember_response}
            if accepts_timeout:
                call_kwargs["timeout"] = max(5.0, min(float(deadline_seconds), remaining))

            def worker():
                try:
                    outcome["value"] = api_fn(runtime_config, messages, **call_kwargs)
                except BaseException as error:
                    outcome["error"] = error
                finally:
                    done.set()

            Thread(target=worker, name=thread_name, daemon=True).start()
            while not done.wait(0.25):
                if self.ctx.shutdown_event.is_set() or time.monotonic() >= deadline:
                    state["aborted"] = True
                    self.ctx.close_in_background(state["response"])
                    if self.ctx.shutdown_event.is_set():
                        raise RuntimeError(f"Ứng dụng đang đóng; đã huỷ {label}.")
                    raise TimeoutError(timeout_msg)
            if "error" not in outcome:
                return outcome.get("value")
            err = outcome["error"]
            retryable = isinstance(err, self.ctx.translation_api_error) and (
                getattr(err, "retryable", False)
                or getattr(err, "status_code", None) in {429, 500, 502, 503, 504}
                or getattr(err, "status", None) in {429, 500, 502, 503, 504}
                or any(code in str(err) for code in ("429", "500", "502", "503", "504", "timed out", "timeout"))
            )
            if attempt + 1 < max_attempts and retryable and (deadline - time.monotonic()) > 6.0:
                backoff_end = time.monotonic() + 1.2
                while time.monotonic() < backoff_end:
                    if self.ctx.shutdown_event.is_set():
                        raise RuntimeError(f"Ứng dụng đang đóng; đã huỷ {label}.")
                    time.sleep(0.1)
                continue
            raise err
        raise TimeoutError(timeout_msg)

    def _run_hook_api_call(self, runtime_config, messages, *, deadline_seconds=60.0):
        return self._run_ai_api_call(
            runtime_config,
            messages,
            max_tokens=512,
            deadline_seconds=deadline_seconds,
            label="Gợi ý Hook AI",
            thread_name="editor-suggest-hooks",
        )

    def _resolve_ai_runtime_config(self, pinned_preset_id, *, feature_label):
        override_glossary_id = None
        if pinned_preset_id:
            try:
                from vietsub import channel_presets as preset_store
                preset = preset_store.get_active_preset(self.ctx.config_dir, override_id=pinned_preset_id)
                if preset is not None:
                    override_glossary_id = preset_store.resolve_preset(self.ctx.config_dir, preset)["glossary_id"]
            except (OSError, ValueError, RuntimeError, KeyError):
                override_glossary_id = None
        try:
            runtime_config = (
                self.ctx.translation_runtime_config(require_ready=True, glossary_id=override_glossary_id)
                if override_glossary_id else self.ctx.translation_runtime_config(require_ready=True)
            )
        except TypeError:
            runtime_config = self.ctx.translation_runtime_config(require_ready=True)
        if runtime_config.get("provider") == "notebook":
            raise ValueError(
                f"{feature_label} hiện chỉ hỗ trợ bộ dịch API (DeepSeek / OpenRouter / OpenAI-compatible). "
                "Hãy chọn API dịch trong Thiết lập → Dịch thuật để sử dụng tính năng này."
            )
        return runtime_config

    def _validate_review_options(self, data):
        use_ai = data.get("use_ai", False)
        capitalize_start = data.get("capitalize_start", True)
        save = data.get("save", False)
        if type(use_ai) is not bool or type(capitalize_start) is not bool or type(save) is not bool:
            raise ValueError("Các tham số use_ai, capitalize_start và save phải là boolean.")
        context_note = data.get("context_note", "")
        if not isinstance(context_note, str) or len(context_note) > 1000:
            raise ValueError("context_note phải là chuỗi tối đa 1000 ký tự.")
        pronoun_map = data.get("pronoun_map")
        clean_pronouns = {}
        if pronoun_map is not None:
            if not isinstance(pronoun_map, dict) or len(pronoun_map) > 50:
                raise ValueError("pronoun_map phải là đối tượng tối đa 50 mục.")
            for raw_k, raw_v in pronoun_map.items():
                if type(raw_k) is not str or type(raw_v) is not str:
                    raise ValueError("Mỗi mục trong pronoun_map phải là cặp chuỗi.")
                key, val = raw_k.strip(), raw_v.strip()
                if not key or not val or len(key) > 80 or len(val) > 80:
                    raise ValueError("Từ khóa và từ thay thế trong pronoun_map phải từ 1 đến 80 ký tự.")
                clean_pronouns[key] = val
        return {
            "use_ai": use_ai,
            "capitalize_start": capitalize_start,
            "save": save,
            "context_note": context_note.strip(),
            "pronoun_map": clean_pronouns or None,
        }

    def _probe_video_duration_ms(self, video_path):
        if not video_path or not storage.safe_regular(video_path):
            return None
        ffprobe = self.ctx.ffprobe()
        if not ffprobe:
            return None
        try:
            info = renderer.probe_media(video_path, ffprobe)
            duration = float(info.get("duration") or 0)
            return round(duration * 1000) if duration > 0 else None
        except (OSError, ValueError, RuntimeError, KeyError, TypeError):
            return None

    def review_project_srt(self, job_id, data):
        """Normalize, diagnose, and optionally AI-review project SRT (dry-run by default)."""
        opts = self._validate_review_options(data)
        with self.ctx.operation_admission_lock, self.ctx.queue_state_lock, manifest.LOCK:
            self._check_admission_open()
            job, result, value = self._project(job_id)
            translated_srt, raw_srt = self._srt_paths(result, value)
            if "cues" in data and data["cues"] is not None:
                base_cues = srt_utils.validate_cues(data["cues"])
            else:
                base_cues = srt_utils.read_srt_file(translated_srt)
            raw_cues = []
            if raw_srt:
                try:
                    raw_cues = srt_utils.read_srt_file(raw_srt, allow_empty=True)
                except (OSError, ValueError):
                    raw_cues = []
            video_path = value.get("assets", {}).get("video") or ""
            pinned_preset_id = job.get("channel_preset_id") if isinstance(job.get("channel_preset_id"), str) else ""

        video_duration_ms = self._probe_video_duration_ms(video_path)
        provider_label = ""
        model_name = ""
        if opts["use_ai"]:
            runtime_config = self._resolve_ai_runtime_config(pinned_preset_id, feature_label="AI rà soát SRT")
            provider_label = runtime_config.get("label", "")
            model_name = runtime_config.get("model", "")
            active_glossary = runtime_config.get("glossary") if isinstance(runtime_config.get("glossary"), dict) else {}

            def call_api(messages):
                return self._run_ai_api_call(
                    runtime_config,
                    messages,
                    max_tokens=4096,
                    deadline_seconds=90.0,
                    label="AI rà soát SRT",
                    thread_name="editor-srt-review",
                )

            try:
                outcome = srt_review.review_cues_with_ai(
                    base_cues,
                    call_api,
                    raw_cues=raw_cues or None,
                    video_duration_ms=video_duration_ms,
                    context_note=opts["context_note"],
                    style_note=active_glossary.get("style_note", ""),
                    capitalize_start=opts["capitalize_start"],
                    pronoun_map=opts["pronoun_map"],
                )
            except TimeoutError as error:
                return {"error": redaction.redact_error(error)}, 504
            except (self.ctx.translation_api_error, ValueError) as error:
                return {"error": redaction.redact_error(error)}, 502
            updated_cues = outcome["cues"]
            changes = outcome["changes"]
            appended = outcome["appended"]
            notes = outcome["notes"]
            diagnostics = outcome["diagnostics"]
        else:
            updated_cues, changes = srt_review.normalize_cues(
                base_cues,
                capitalize_start=opts["capitalize_start"],
                fix_spacing=True,
                pronoun_map=opts["pronoun_map"],
            )
            appended = []
            notes = []
            diagnostics = srt_review.analyze_dialogue(
                updated_cues,
                video_duration_ms=video_duration_ms,
                raw_cues=raw_cues or None,
            )

        with self.ctx.operation_admission_lock, self.ctx.queue_state_lock, manifest.LOCK:
            _, result, value = self._project(job_id)
            translated_srt, raw_srt = self._srt_paths(result, value)
            if opts["save"]:
                lock_reason = self._srt_lock_reason(job_id, translated_srt)
                if lock_reason:
                    raise RuntimeError(lock_reason)
                updated_cues = self._write_srt_and_manifest(
                    result,
                    value,
                    translated_srt,
                    lambda: srt_utils.write_srt_atomic(translated_srt, updated_cues, backup=True),
                )
                mode_tag = "AI rà soát" if opts["use_ai"] else "chuẩn hóa"
                self.ctx.log(
                    f"[Auto Edit] Đã {mode_tag} và lưu phụ đề SRT ({len(changes)} sửa, {len(appended)} bổ sung) cho {value['project_name']}."
                )
            enriched, has_raw = self._attach_raw(updated_cues, raw_srt)
            has_backup = storage.safe_regular(srt_utils.backup_path_for(translated_srt))
            stale = value.get("srt_stale_assets", {})

        return {
            "job_id": job_id,
            "cues": enriched,
            "has_raw": has_raw,
            "has_backup": has_backup,
            "saved": opts["save"],
            "dry_run": not opts["save"],
            "used_ai": opts["use_ai"],
            "changes": changes,
            "appended": appended,
            "notes": notes,
            "diagnostics": diagnostics,
            "provider": provider_label,
            "model": model_name,
            "srt_stale_assets": stale,
        }, 200

    def capabilities_snapshot(self):
        config = self.config()
        ffmpeg, ffprobe = self.ctx.ffmpeg(), self.ctx.ffprobe()
        return {
            "ffmpeg": bool(ffmpeg), "ffprobe": bool(ffprobe),
            "encoders": renderer.detect_encoders(ffmpeg),
            "optional": runtime.availability(config.get("editor_runtime_python")),
            "runtime_python": config.get("editor_runtime_python") or "",
            "separation_model_dir": config.get("editor_separation_model_dir") or "",
            "separation_model": config.get("editor_separation_model") or "UVR-MDX-NET-Inst_HQ_3.onnx",
            "capcut_compat": config.get("editor_capcut_compat", True) is True,
            "capcut": {
                "compatibility_enabled": config.get("editor_capcut_compat", True) is True,
                "available": config.get("editor_capcut_compat", True) is True, "service_verified": False,
                "detail": "CapCut common-task tương thích nội bộ; đã smoke-test câu mẫu 2026-11-19, không bảo đảm mọi giọng/tài khoản/region. Chỉ gửi text khi bạn yêu cầu; Edge fallback là tùy chọn.",
            },
            "presets": list(PRESETS), "fonts": list(FONTS),
            "case_modes": list(CASE_MODES), "border_styles": list(BORDER_STYLES),
            "subtitle_animations": list(SUBTITLE_ANIMATIONS),
            "tts_providers": self._tts_providers(config),
        }

    def get_project_state(self, job_id):
        with self.ctx.operation_admission_lock, self.ctx.queue_state_lock, manifest.LOCK:
            job, result, value = self._project(job_id)
            task = self._restored_task(job_id, result, value)
            return {
                "snapshot": self.ctx.project_handoff_payload(job, result, value, "editor"),
                "options": self._options(value),
                "last_render": self._last_render(job_id, result, value),
                "active_task": self._signed(task) if task else None,
            }

    def update_project_options(self, job_id, submitted_options):
        with self.ctx.operation_admission_lock, self.ctx.queue_state_lock, manifest.LOCK:
            job, result, value = self._project(job_id)
            if self.jobs.active(job_id):
                raise RuntimeError("Không đổi cấu hình dự án trong khi Auto Edit đang chạy.")
            value["editor_options"] = self._options(value, submitted_options)
            manifest.write_atomic(manifest.path_for(result), value)
            task = self._restored_task(job_id, result, value)
            return {
                "snapshot": self.ctx.project_handoff_payload(job, result, value, "editor"),
                "options": self._options(value),
                "last_render": self._last_render(job_id, result, value),
                "active_task": self._signed(task) if task else None,
            }

    def get_project_srt(self, job_id):
        with self.ctx.operation_admission_lock, self.ctx.queue_state_lock, manifest.LOCK:
            _, result, value = self._project(job_id)
            translated_srt, raw_srt = self._srt_paths(result, value)
            lock_reason = self._srt_lock_reason(job_id, translated_srt)
            cues = srt_utils.read_srt_file(translated_srt)
            enriched, has_raw = self._attach_raw(cues, raw_srt)
            has_backup = storage.safe_regular(srt_utils.backup_path_for(translated_srt))
            return {
                "job_id": job_id,
                "cues": enriched,
                "has_raw": has_raw,
                "has_backup": has_backup,
                "locked": bool(lock_reason),
                "lock_reason": lock_reason,
                "srt_manually_edited": value.get("srt_manually_edited") is True,
            }

    def update_project_srt(self, job_id, cues):
        with self.ctx.operation_admission_lock, self.ctx.queue_state_lock, manifest.LOCK:
            _, result, value = self._project(job_id)
            translated_srt, raw_srt = self._srt_paths(result, value)
            lock_reason = self._srt_lock_reason(job_id, translated_srt)
            if lock_reason:
                raise RuntimeError(lock_reason)
            saved = self._write_srt_and_manifest(
                result, value, translated_srt,
                lambda: srt_utils.write_srt_atomic(translated_srt, cues, backup=True),
            )
            enriched, has_raw = self._attach_raw(saved, raw_srt)
            has_backup = storage.safe_regular(srt_utils.backup_path_for(translated_srt))
            self.ctx.log(f"[Auto Edit] Đã lưu phụ đề SRT thủ công ({len(saved)} câu) cho {value['project_name']}.")
            return {
                "job_id": job_id,
                "cues": enriched,
                "has_raw": has_raw,
                "has_backup": has_backup,
                "locked": False,
                "lock_reason": "",
                "srt_manually_edited": True,
                "srt_stale_assets": value.get("srt_stale_assets", {}),
            }

    def task_snapshot(self, identifier):
        return self._signed(self.jobs.snapshot(identifier))

    def cancel_task(self, identifier):
        self.jobs.cancel(identifier)
        return self._signed(self.jobs.snapshot(identifier))

    def _routes(self):
        bp = self.blueprint

        @bp.errorhandler(ValueError)
        def invalid(error):
            return jsonify({"error": redaction.redact_error(error)}), 400

        @bp.errorhandler(KeyError)
        def missing(error):
            return jsonify({"error": redaction.redact_error(error.args[0] if error.args else error)}), 404

        @bp.errorhandler(RuntimeError)
        @bp.errorhandler(OSError)
        def conflict(error):
            return jsonify({"error": redaction.redact_error(error)}), 409

        @bp.get("/api/editor/capabilities")
        def capabilities():
            return jsonify(self.capabilities_snapshot())

        @bp.post("/api/editor/runtime")
        def configure_runtime():
            data = self._body(("python_path", "model_dir", "model_filename", "capcut_compat"))
            if not data:
                raise ValueError("Chưa có thiết lập runtime để lưu.")
            with self.ctx.config_write_lock:
                config = self.ctx.load_config(strict=True)
                if "python_path" in data:
                    if not isinstance(data["python_path"], str):
                        raise ValueError("Runtime path phải là chuỗi.")
                    config["editor_runtime_python"] = runtime.interpreter(data["python_path"]) if data["python_path"] else ""
                if "model_dir" in data:
                    directory = data["model_dir"]
                    if not isinstance(directory, str) or (directory and (not os.path.isabs(directory) or not os.path.isdir(directory))):
                        raise ValueError("Thư mục model phải là đường dẫn tuyệt đối đã tồn tại.")
                    config["editor_separation_model_dir"] = directory
                if "model_filename" in data:
                    filename = data["model_filename"]
                    if (not isinstance(filename, str) or not filename or len(filename) > 200
                            or Path(filename).name != filename or any(char in filename for char in "/\\:\x00")):
                        raise ValueError("Tên model không hợp lệ.")
                    config["editor_separation_model"] = filename
                if "capcut_compat" in data:
                    if type(data["capcut_compat"]) is not bool:
                        raise ValueError("Tuỳ chọn CapCut phải là boolean.")
                    config["editor_capcut_compat"] = data["capcut_compat"]
                self.ctx.save_config(config)
            return jsonify({"optional": runtime.availability(config.get("editor_runtime_python")),
                            "runtime_python": config.get("editor_runtime_python") or "",
                            "capcut_compat": config.get("editor_capcut_compat") is True})

        @bp.route("/api/editor/projects/<job_id>", methods=["GET", "POST"])
        def project_options(job_id):
            if request.method == "POST":
                data = self._body(("options",), ("options",))
                return jsonify(self.update_project_options(job_id, data["options"]))
            return jsonify(self.get_project_state(job_id))

        @bp.route("/api/editor/projects/<job_id>/srt", methods=["GET", "PUT"])
        def project_srt(job_id):
            if request.method == "PUT":
                data = self._body(("cues",), ("cues",))
                return jsonify(self.update_project_srt(job_id, data["cues"]))
            return jsonify(self.get_project_srt(job_id))

        @bp.post("/api/editor/projects/<job_id>/srt/export")
        def export_project_srt(job_id):
            """Write the saved subtitles in another format next to the Vietnamese SRT."""
            data = self._body(("format",), ("format",))
            if data["format"] not in ("vtt", "bilingual"):
                raise ValueError("Định dạng xuất phải là vtt hoặc bilingual.")
            with self.ctx.operation_admission_lock, self.ctx.queue_state_lock, manifest.LOCK:
                _, result, value = self._project(job_id)
                translated_srt, raw_srt = self._srt_paths(result, value)
                cues = srt_utils.read_srt_file(translated_srt)
                source = Path(translated_srt)
                if data["format"] == "vtt":
                    target, text = source.with_suffix(".vtt"), subtitle_ops.to_webvtt(cues)
                else:
                    enriched, has_raw = self._attach_raw(cues, raw_srt)
                    if not has_raw:
                        raise RuntimeError("Dự án không còn phụ đề gốc nên không xuất được bản song ngữ.")
                    merged = subtitle_ops.to_bilingual(cues, [item["raw_text"] for item in enriched])
                    target, text = source.with_name(source.stem + ".bilingual.srt"), srt_utils.serialize_srt(merged)
                # The target is a sibling of the SRT, which _srt_paths has confined to the project folder.
                fsio.write_text_atomic(target, text, guard=manifest._safe_path)
            self.ctx.log(f"[Auto Edit] Đã xuất phụ đề {data['format']} ({len(cues)} câu) cho {value['project_name']}.")
            return jsonify({"job_id": job_id, "format": data["format"], "path": str(target), "cues": len(cues)})

        def _request_cues(job_id, data):
            """Cues from the request (unsaved edits) or, without them, the saved Vietnamese SRT."""
            with self.ctx.operation_admission_lock, self.ctx.queue_state_lock, manifest.LOCK:
                _, result, value = self._project(job_id)
                if "cues" in data:
                    return srt_utils.validate_cues(data["cues"])
                translated_srt, _ = self._srt_paths(result, value)
                return srt_utils.read_srt_file(translated_srt)

        def _number(data, key, low, high, default, *, kinds=(int, float)):
            value = data.get(key, default)
            if isinstance(value, bool) or not isinstance(value, kinds) or not low <= value <= high:
                raise ValueError(f"{key} phải là số {'nguyên ' if kinds == (int,) else ''}từ {low} đến {high}.")
            return value

        def _integer(data, key, low, high, default):
            return _number(data, key, low, high, default, kinds=(int,))

        @bp.post("/api/editor/projects/<job_id>/srt/check")
        def check_project_srt(job_id):
            """Readability report: cues that are too fast, too long or badly timed."""
            data = self._body(("cues", "max_cps", "max_line_chars"))
            limits = {"max_cps": _number(data, "max_cps", 5, 60, 20), "max_line_chars": _number(data, "max_line_chars", 20, 120, 42)}
            cues = _request_cues(job_id, data)
            issues = subtitle_ops.analyze(cues, **limits)
            return jsonify({"job_id": job_id, "cues": len(cues), "problems": len(issues), "issues": issues, "limits": limits})

        @bp.post("/api/editor/projects/<job_id>/srt/transform")
        def transform_project_srt(job_id):
            """Apply one editing operation and return the new cues. Nothing is saved: the editor decides."""
            data = self._body(("cues", "operation", "offset_ms", "first", "last", "position", "text_offset", "at_ms",
                               "count", "separator", "max_cps"), ("operation",))
            cues = _request_cues(job_id, data)
            operation = data["operation"]
            if operation == "shift":
                changed = subtitle_ops.shift(cues, _integer(data, "offset_ms", -86_400_000, 86_400_000, None),
                                             first=_integer(data, "first", 0, len(cues) - 1, 0),
                                             last=_integer(data, "last", 0, len(cues) - 1, len(cues) - 1))
            elif operation == "split":
                changed = subtitle_ops.split_cue(cues, _integer(data, "position", 0, len(cues) - 1, None),
                                                 _integer(data, "text_offset", 1, srt_utils.MAX_CUE_CHARS, None),
                                                 at_ms=None if data.get("at_ms") is None
                                                 else _integer(data, "at_ms", 0, 86_400_000, None))
            elif operation == "merge":
                changed = subtitle_ops.merge_cues(cues, _integer(data, "position", 0, len(cues) - 1, None),
                                                  _integer(data, "count", 2, max(2, len(cues)), 2),
                                                  separator=data.get("separator", " "))
            elif operation == "extend":
                changed = subtitle_ops.extend_for_reading_speed(cues, max_cps=_number(data, "max_cps", 5, 60, 20))
            else:
                raise ValueError("operation phải là shift, split, merge hoặc extend.")
            changed = srt_utils.validate_cues(changed)
            modified = sum(1 for before, after in zip(cues, changed) if before != after) + abs(len(changed) - len(cues))
            return jsonify({"job_id": job_id, "operation": operation, "cues": changed, "changed_cues": modified})

        @bp.post("/api/editor/projects/<job_id>/srt/review")
        def review_project_srt_route(job_id):
            data = self._body(("cues", "use_ai", "capitalize_start", "context_note", "pronoun_map", "save"))
            payload, status = self.review_project_srt(job_id, data)
            return jsonify(payload), status

        @bp.post("/api/editor/projects/<job_id>/srt/apply-glossary")
        def apply_glossary_srt(job_id):
            data = self._body(("glossary_id", "cues", "save"))
            save = data.get("save", False)
            if type(save) is not bool:
                raise ValueError("Tham số save phải là boolean.")
            glossary_id = data.get("glossary_id")
            if glossary_id:
                profile = translation_glossary.get_glossary(self.ctx.config_dir, glossary_id)
            else:
                profile = translation_glossary.get_active_glossary(self.ctx.config_dir)
            with self.ctx.operation_admission_lock, self.ctx.queue_state_lock, manifest.LOCK:
                _, result, value = self._project(job_id)
                translated_srt, raw_srt = self._srt_paths(result, value)
                if "cues" in data and data["cues"] is not None:
                    base_cues = srt_utils.validate_cues(data["cues"])
                else:
                    base_cues = srt_utils.read_srt_file(translated_srt)
                updated_cues, stats = translation_glossary.apply_glossary_to_cues(base_cues, profile)
                if save:
                    lock_reason = self._srt_lock_reason(job_id, translated_srt)
                    if lock_reason:
                        raise RuntimeError(lock_reason)
                    updated_cues = self._write_srt_and_manifest(
                        result, value, translated_srt,
                        lambda: srt_utils.write_srt_atomic(translated_srt, updated_cues, backup=True),
                    )
                enriched, has_raw = self._attach_raw(updated_cues, raw_srt)
                has_backup = storage.safe_regular(srt_utils.backup_path_for(translated_srt))
                return jsonify({
                    "job_id": job_id,
                    "cues": enriched,
                    "has_raw": has_raw,
                    "has_backup": has_backup,
                    "saved": save,
                    "srt_stale_assets": value.get("srt_stale_assets", {}),
                    **stats,
                })

        @bp.post("/api/editor/projects/<job_id>/srt/restore-backup")
        def restore_srt_backup_route(job_id):
            self._body(())
            with self.ctx.operation_admission_lock, self.ctx.queue_state_lock, manifest.LOCK:
                _, result, value = self._project(job_id)
                translated_srt, raw_srt = self._srt_paths(result, value)
                lock_reason = self._srt_lock_reason(job_id, translated_srt)
                if lock_reason:
                    raise RuntimeError(lock_reason)
                try:
                    restored = self._write_srt_and_manifest(
                        result, value, translated_srt,
                        lambda: srt_utils.restore_srt_backup(translated_srt),
                    )
                except FileNotFoundError as error:
                    raise KeyError(str(error)) from error
                enriched, has_raw = self._attach_raw(restored, raw_srt)
                has_backup = storage.safe_regular(srt_utils.backup_path_for(translated_srt))
                self.ctx.log(f"[Auto Edit] Đã hoàn tác phụ đề SRT từ bản sao lưu .bak cho {value['project_name']}.")
                return jsonify({
                    "job_id": job_id,
                    "cues": enriched,
                    "has_raw": has_raw,
                    "has_backup": has_backup,
                    "locked": False,
                    "lock_reason": "",
                    "srt_manually_edited": True,
                    "srt_stale_assets": value.get("srt_stale_assets", {}),
                })

        @bp.post("/api/editor/projects/<job_id>/watermark")
        def upload_watermark(job_id):
            image = request.files.get("image")
            if image is None:
                raise ValueError("Hãy chọn ảnh PNG.")
            data = image.stream.read(8 * 1024 * 1024 + 1)
            _png(data)
            with self.ctx.operation_admission_lock, self.ctx.queue_state_lock, manifest.LOCK:
                _, result, value = self._project(job_id, require_ready=True)
                if self.jobs.active(job_id):
                    raise RuntimeError("Hãy chờ Auto Edit xong trước khi thay watermark.")
                directory = Path(result["project_dir"]) / ".vietsub-assets"
                manifest._safe_path(str(directory))
                directory.mkdir(exist_ok=True)
                target = directory / f"watermark-{uuid.uuid4().hex}.png"
                target.write_bytes(data)
                options = normalize({}, base=value.get("editor_options"), inherited_crop=value.get("crop_box"))
                options.update(watermark_path=str(target), watermark_enabled=True)
                value["editor_options"] = options
                manifest.write_atomic(manifest.path_for(result), value)
                return jsonify({"watermark_path": str(target), "options": options})

        @bp.post("/api/editor/projects/<job_id>/suggest-hooks")
        def suggest_hooks(job_id):
            data = self._body(("max_chars",))
            max_chars = data.get("max_chars", publish.DEFAULT_HOOK_MAX_CHARS)
            if isinstance(max_chars, bool) or not isinstance(max_chars, int) or not 20 <= max_chars <= 100:
                raise ValueError("max_chars phải là số nguyên từ 20 đến 100.")
            with self.ctx.operation_admission_lock, self.ctx.queue_state_lock, manifest.LOCK:
                self._check_admission_open()
                job, result, value = self._project(job_id)
                translated_srt, _ = self._srt_paths(result, value)
                cues = srt_utils.read_srt_file(translated_srt)
                project_name = value.get("project_name") or result.get("project_name") or ""
                pinned_preset_id = job.get("channel_preset_id") if isinstance(job.get("channel_preset_id"), str) else ""
            srt_text = srt_utils.serialize_srt(cues)
            override_glossary_id = None
            if pinned_preset_id:
                try:
                    from vietsub import channel_presets as preset_store
                    preset = preset_store.get_active_preset(self.ctx.config_dir, override_id=pinned_preset_id)
                    if preset is not None:
                        override_glossary_id = preset_store.resolve_preset(self.ctx.config_dir, preset)["glossary_id"]
                except Exception:
                    override_glossary_id = None
            try:
                runtime_config = (
                    self.ctx.translation_runtime_config(require_ready=True, glossary_id=override_glossary_id)
                    if override_glossary_id else self.ctx.translation_runtime_config(require_ready=True)
                )
            except TypeError:
                runtime_config = self.ctx.translation_runtime_config(require_ready=True)
            if runtime_config.get("provider") == "notebook":
                raise ValueError(
                    "Gợi ý Hook AI nhanh hiện chỉ hỗ trợ bộ dịch API (DeepSeek / OpenRouter / OpenAI-compatible). "
                    "Hãy chọn API dịch trong Thiết lập → Dịch thuật để sử dụng tính năng này."
                )
            active_glossary = runtime_config.get("glossary") if isinstance(runtime_config.get("glossary"), dict) else {}
            prompt = publish.build_hooks_prompt(
                srt_text,
                project_name,
                style_note=active_glossary.get("style_note", ""),
                max_chars=max_chars,
            )
            messages = [
                {"role": "system", "content": "Bạn là biên tập viên video ngắn tiếng Việt chuyên viết câu Hook Top Banner. Chỉ trả về JSON hợp lệ."},
                {"role": "user", "content": prompt},
            ]
            try:
                raw_response = self._run_hook_api_call(runtime_config, messages, deadline_seconds=60.0)
            except TimeoutError as error:
                return jsonify({"error": redaction.redact_error(error)}), 504
            except self.ctx.translation_api_error as error:
                return jsonify({"error": redaction.redact_error(error)}), 502
            try:
                hooks = publish.parse_hooks_response(raw_response, max_chars=max_chars)
            except ValueError as error:
                return jsonify({"error": redaction.redact_error(error)}), 502
            return jsonify({
                "job_id": job_id,
                "hooks": hooks,
                "provider": runtime_config.get("label", ""),
                "model": runtime_config.get("model", ""),
            })

        @bp.post("/api/editor/jobs")
        @bp.post("/api/editor/projects/<job_id>/audio-preview")
        def start_task(job_id=None):
            if job_id is not None:
                data = self._body(("options",))
                action = "audio_preview"
            else:
                data = self._body(("job_id", "action", "options"), ("job_id", "action"))
                job_id, action = data["job_id"], data["action"]
            task = self.enqueue_project_task(job_id, action, data.get("options", {}))
            return jsonify(self._signed(task)), 202

        @bp.get("/api/editor/history")
        def task_history():
            """Recent Auto Edit tasks across projects, newest first; survives restarts. No file paths."""
            page = {}
            for name, default, maximum in (("limit", 50, 200), ("offset", 0, 1_000_000)):
                raw = request.args.get(name, str(default))
                if not raw.isascii() or not raw.isdigit() or int(raw) > maximum:
                    raise ValueError(f"Tham số {name} phải là số nguyên từ 0 đến {maximum}.")
                page[name] = int(raw)
            if page["limit"] < 1:
                raise ValueError("Tham số limit phải từ 1 trở lên.")
            return jsonify(self.jobs.history(**page))

        @bp.get("/api/editor/jobs/<identifier>")
        def task_status(identifier):
            return jsonify(self.task_snapshot(identifier))

        @bp.post("/api/editor/jobs/<identifier>/cancel")
        def cancel_task(identifier):
            self._body(())
            return jsonify(self.cancel_task(identifier))

        @bp.get("/api/editor/jobs/<identifier>/output")
        def stream_output(identifier):
            task = self.jobs.snapshot(identifier)
            expected = self._signed(task).get("output_url", "").partition("signature=")[2]
            supplied = request.args.get("signature", "")
            if not expected or not secrets.compare_digest(expected.encode("ascii"), supplied.encode("utf-8")):
                return jsonify({"error": "Liên kết output không hợp lệ hoặc file chưa sẵn sàng."}), 403
            path = task["output_path"]
            if task['output_kind'] in ('archive', 'subtitle'):
                return send_file(path, conditional=True, as_attachment=True, download_name=Path(path).name,
                                 mimetype='application/zip' if task['output_kind'] == 'archive' else 'application/x-subrip')
            mimetype = "video/mp4" if task["output_kind"] == "video" else "audio/mpeg" if path.endswith(".mp3") else "audio/wav"
            return send_file(path, conditional=True, mimetype=mimetype)

        @bp.get("/api/editor/voices")
        def voices():
            from .providers import service as create_tts_service
            provider = request.args.get("provider", "capcut_internal")
            if provider not in tts_names():
                raise ValueError("TTS provider không hợp lệ.")
            language = request.args.get("language", "vi")
            if provider == "capcut_internal":
                from .capcut_tts import catalog_voices
                return jsonify({"voices": catalog_voices(language), "warnings": [
                    "Danh sách giọng CapCut là catalog offline; không xác nhận quyền dùng giọng hoặc dịch vụ live."]})
            config = self._tts_config(self.config(), provider)
            service = create_tts_service(self.ctx.ffmpeg() or "", self.ctx.ffprobe() or "",
                                         os.path.join(self.ctx.config_dir, "editor-tts-cache"),
                                         runtime_python=config.get("editor_runtime_python"), config=config)
            return jsonify({"voices": service.voices(provider=provider, language=language), "warnings": []})

        @bp.post("/api/editor/tts/preview")
        def preview_tts():
            data = self._body(("text", "voice", "provider", "speed", "pitch", "allow_fallback"), ("text", "voice"))
            text = data["text"]
            if not isinstance(text, str) or not text.strip() or len(text) > 250:
                raise ValueError("Nghe thử cần một câu từ 1 đến 250 ký tự.")
            options = normalize({"tts_voice": data["voice"], "tts_provider": data.get("provider", "capcut_internal"),
                                 "tts_speed": data.get("speed", 1), "pitch_semitones": data.get("pitch", 0),
                                 "tts_fallback": data.get("allow_fallback", True)})
            config = self._tts_config(self.config(), options["tts_provider"])
            ffmpeg, ffprobe = self.ctx.ffmpeg(), self.ctx.ffprobe()
            if not ffmpeg or not ffprobe:
                raise RuntimeError("Nghe thử cần FFmpeg/FFprobe để xử lý tốc độ và cao độ.")
            def execute(identifier, cancel, update):
                from .providers import service as create_tts_service
                output = Path(self.ctx.config_dir) / "editor-previews" / f"{identifier}.wav"
                output.parent.mkdir(parents=True, exist_ok=True)
                service = create_tts_service(ffmpeg, ffprobe, os.path.join(self.ctx.config_dir, "editor-tts-cache"),
                                             runtime_python=config.get("editor_runtime_python"), cancel=cancel, config=config,
                                             progress=renderer.tts_progress(self._progress_update(identifier, update)))
                result = service.preview(text, options["tts_voice"], str(output), provider=options["tts_provider"],
                                             speed=options["tts_speed"], pitch=options["pitch_semitones"], allow_fallback=options["tts_fallback"])
                return {"output_path": str(output), "output_kind": "audio", "warnings": result.get("warnings", [])}
            with self.ctx.operation_admission_lock:
                self._check_admission_open()
                task = self.jobs.submit(
                    "", "tts_preview", execute,
                    finish=lambda t, st: self._prune_global_previews(t.get("output_path", "")) if st == "success" else None,
                )
            return jsonify(self._signed(task)), 202


def register(context: AppContext):
    adapter = EditorAPI(context)
    context.flask_app.register_blueprint(adapter.blueprint)
    return adapter
