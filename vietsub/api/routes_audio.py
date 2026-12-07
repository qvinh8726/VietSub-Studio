"""Speech settings and status: speech recognition (ASR) and the official TTS providers.

``GET /api/audio/settings`` never returns an API key, only whether one is saved.
``POST`` saves any subset of the fields; one invalid field saves nothing.
``GET /api/asr/status`` starts the Python runtime once to see whether faster-whisper is installed.
"""
from flask import Blueprint, jsonify, request

from vietsub.api.accepts import accepts
from vietsub.api.schema import Body, Field
from vietsub.core.context import HOST as host
from vietsub.services.asr import registry as asr_registry
from vietsub.services.asr import settings as asr_settings
from vietsub.services.tts import settings as tts_settings

bp = Blueprint("audio", __name__)

AUDIO_SETTINGS_BODY = Body({
    "subtitle_source": Field("string", choices=asr_settings.SOURCES),
    "asr_model": Field("string", max_length=1024),
    "asr_language": Field("string", max_length=3),
    "asr_device": Field("string", choices=asr_settings.DEVICES),
    "asr_compute_type": Field("string", choices=asr_settings.COMPUTE_TYPES),
    "asr_beam_size": Field("integer"),
    "asr_vad_filter": Field("boolean"),
    "asr_model_dir": Field("string", max_length=1024),
    "asr_local_files_only": Field("boolean"),
    "elevenlabs_api_key": Field("string", nullable=True, max_length=256),
    "elevenlabs_model": Field("string", max_length=64),
    "elevenlabs_language": Field("string", max_length=2),
    "elevenlabs_voice_id": Field("string", max_length=64),
    "elevenlabs_workers": Field("integer"),
    "azure_speech_api_key": Field("string", nullable=True, max_length=256),
    "azure_speech_region": Field("string", max_length=40),
    "azure_speech_voice": Field("string", max_length=120),
    "azure_speech_workers": Field("integer"),
}, closed=True)


def _view(config):
    from vietsub.editor.providers import describe_all
    return {"asr": {**asr_settings.view(config), "providers": asr_registry.describe()},
            "tts": {**tts_settings.view(config), "providers": describe_all()}}


@bp.route("/api/audio/settings", methods=["GET", "POST"])
@accepts(AUDIO_SETTINGS_BODY)
def audio_settings():
    """Speech recognition and official TTS settings."""
    if request.method == "GET":
        return jsonify(_view(host.load_app_config()))
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "JSON body is required"}), 400
    with host.config_write_lock:
        try:
            config = host.load_app_config(strict=True)
        except OSError as error:
            return host.api_error(f"Chưa đọc được file cấu hình hiện tại nên chưa lưu thay đổi: {error}", 503)
        try:
            updated = dict(config)
            asr_settings.apply_update(updated, data)
            tts_settings.apply_update(updated, data, protect=host.protect_text_secret)
            host.save_app_config(updated)
        except ValueError as error:
            return host.api_error(error, 400)
        except OSError as error:
            return host.api_error(f"Không thể lưu cấu hình: {error}", 503)
    return jsonify({"ok": True, **_view(updated)})


@bp.get("/api/asr/status")
def asr_status():
    """Whether the selected Python runtime has faster-whisper, and the speech recognition settings."""
    config = host.load_app_config()
    engine = asr_registry.create(asr_registry.DEFAULT_PROVIDER, settings=asr_settings.from_config(config),
                                 runtime_python=config.get("editor_runtime_python") or None)
    return jsonify({**engine.availability(), "settings": asr_settings.view(config)})
