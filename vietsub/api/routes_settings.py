"""Settings endpoints: app settings, glossaries, channel presets, source sessions, translation test."""
import os
import time
from pathlib import Path

from flask import Blueprint, jsonify, request

from vietsub import channel_presets
from vietsub import glossary as translation_glossary
from vietsub import manifest as project_manifest
from vietsub.api.accepts import accepts
from vietsub.api.schema import Body, Field
from vietsub.core import fsio, ui_language
from vietsub.core.context import HOST as host
from vietsub.sources import browser as browser_source
from vietsub.sources import ytdlp_source

bp = Blueprint("settings", __name__)

# Shapes of the JSON bodies; see vietsub/api/schema.py. Rules that need the app's state stay in the routes.
SETTINGS_BODY = Body({
    "translation_provider": Field("string", nullable=True), "notebook_url": Field("string"),
    "translation_api_base_url": Field("string", nullable=True), "translation_api_model": Field("string", nullable=True),
    # null removes the stored key of the selected provider
    "translation_api_key": Field("string", nullable=True),
    "translation_instructions": Field("string", nullable=True), "ocr_lang": Field("string"),
    "ocr_model_mode": Field("string", nullable=True), "ocr_frames_to_skip": Field("any"),
    "output_dir": Field("string", nullable=True), "crop_coords": Field("object", nullable=True),
    "edge_background": Field("boolean"), "sakuga_vfx_enabled": Field("boolean"),
    "vfx_intensity": Field("string", choices=("full", "balanced", "minimal")),
    "workbench_layout": Field("object", nullable=True), "cookies_file": Field("string", nullable=True),
    "source_cookies": Field("object"), "check_updates_on_start": Field("boolean"),
    "update_include_prereleases": Field("boolean"), "ui_language": Field("string"),
    "auto_delete_source_video": Field("boolean"), "generate_publish_metadata": Field("boolean"),
    "auto_edit_after_translate": Field("boolean"), "auto_queue_publish": Field("boolean"),
    "browser_kind": Field("string", nullable=True), "browser_path": Field("string", nullable=True),
    "videocr_path": Field("string", nullable=True),
})
GLOSSARY_BODY = Body({"name": Field("string"), "entries": Field("array"), "style_note": Field("string"),
                      "activate": Field("boolean")})
GLOSSARY_EXCHANGE_BODY = Body({})
ACTIVE_ID_BODY = Body({"active_id": Field("string", required=True, nullable=True)}, closed=True,
                      message="JSON cần chứa đúng trường active_id.")
CHANNEL_PRESET_BODY = Body({
    "name": Field("string"), "description": Field("string", nullable=True), "glossary_id": Field("string", nullable=True),
    "editor_options": Field("object", nullable=True), "publish_defaults": Field("object", nullable=True),
    "activate": Field("boolean"),
})
APPLY_PRESET_BODY = Body({"job_id": Field("string", nullable=True), "activate": Field("boolean")})
MCP_BRIDGE_BODY = Body({
    "enabled": Field("boolean"),
    "port": Field("integer"),
    "rotate_token": Field("boolean"),
}, closed=True)
MCP_BRIDGE_SNIPPET_BODY = Body({}, closed=True)


def apply_vfx_settings(config, data):
    """Validate and persist Sakuga VFX toggle and intensity settings."""
    if "sakuga_vfx_enabled" in data:
        if type(data["sakuga_vfx_enabled"]) is not bool:
            raise ValueError("Tuỳ chọn hiệu ứng chuyển động phải là true hoặc false.")
        config["sakuga_vfx_enabled"] = data["sakuga_vfx_enabled"]
    if "vfx_intensity" in data:
        config["vfx_intensity"] = host.validate_vfx_intensity(data["vfx_intensity"])


def apply_videocr_setting(config, data):
    if "videocr_path" not in data:
        return
    value = data["videocr_path"]
    # An empty value clears the choice and returns to the automatic search.
    config["videocr_path"] = "" if value is None or (isinstance(value, str) and not value.strip()) else host.validate_videocr_path(value)


def apply_update_settings(config, data):
    """Validate and store update check and Beta (pre-release) channel settings."""
    prerelease_changed = False
    if "check_updates_on_start" in data:
        if not isinstance(data["check_updates_on_start"], bool):
            raise ValueError("Tuỳ chọn tự kiểm tra bản mới phải là true hoặc false.")
        config["check_updates_on_start"] = data["check_updates_on_start"]
    if "update_include_prereleases" in data:
        if type(data["update_include_prereleases"]) is not bool:
            raise ValueError("Tuỳ chọn nhận bản thử nghiệm (Beta) phải là true hoặc false.")
        prerelease_changed = config.get("update_include_prereleases", False) is not data["update_include_prereleases"]
        config["update_include_prereleases"] = data["update_include_prereleases"]
    return prerelease_changed


def apply_browser_settings(config, data):
    """Validate the automation browser choice; the custom kind needs an existing .exe."""
    if "browser_kind" not in data and "browser_path" not in data:
        return
    previous_kind = host.get_browser_kind(config)
    if "browser_kind" in data:
        config["browser_kind"] = browser_source.validate_kind(data["browser_kind"])
    if "browser_path" in data:
        value = data["browser_path"]
        if value is None or (isinstance(value, str) and not value.strip()):
            config["browser_path"] = ""
        else:
            config["browser_path"] = browser_source.validate_custom_executable(value)
    if host.get_browser_kind(config) == "custom":
        browser_source.validate_custom_executable(config.get("browser_path") or "")
    if host.get_browser_kind(config) != previous_kind:
        host.reset_browser_status_cache()


def browser_settings_fields(config):
    kind = host.get_browser_kind(config)
    return {
        "browser_kind": kind,
        "browser_path": str(config.get("browser_path") or ""),
        "browser_label": host.browser_label(kind),
        "browser_short_label": host.browser_label(kind, short=True),
        "browser_profile_dir": host.browser_profile_dir(kind),
        "browser_executable": host.resolve_browser_executable(config),
    }


def storage_settings_fields(config):
    return {key: config.get(key) is True for key in (
        "auto_delete_source_video", "generate_publish_metadata",
    )}


def pipeline_settings_fields(config):
    auto_edit = config.get("auto_edit_after_translate") is True
    auto_publish = auto_edit and config.get("auto_queue_publish") is True
    return {
        "auto_edit_after_translate": auto_edit,
        "auto_queue_publish": auto_publish,
    }


def apply_settings_update(data):
    try:
        config = host.load_app_config(strict=True)
    except OSError as error:
        return host.api_error(f"Chưa đọc được file cấu hình hiện tại nên chưa lưu thay đổi: {error}", 503)
    try:
        # Bind a pre-v1.5.4 key to its provider before this request changes the provider.
        host.migrate_legacy_translation_api_key(config)
        if "translation_provider" in data:
            config["translation_provider"] = host.validate_translation_provider(
                data["translation_provider"]
            )
        translation_provider = host.validate_translation_provider(
            config.get("translation_provider")
        )
        if "notebook_url" in data:
            config["notebook_url"] = host.validate_notebook_url(
                data["notebook_url"], allow_empty=True
            )
        if translation_provider != "notebook":
            if "translation_api_base_url" in data:
                config["translation_api_base_url"] = host.validate_translation_api_base_url(
                    data["translation_api_base_url"],
                    translation_provider,
                )
            if "translation_api_model" in data:
                config["translation_api_model"] = host.validate_translation_api_model(
                    data["translation_api_model"],
                    translation_provider,
                )
        if "translation_api_key" in data:
            # Keys are stored per provider and base URL origin (after this request's
            # provider and URL changes), so switching provider never reuses a key.
            slot = host.configured_translation_api_slot(config)
            saved_keys = config.get("translation_api_keys_protected")
            keys = dict(saved_keys) if isinstance(saved_keys, dict) else {}
            if data["translation_api_key"] is None:
                keys.pop(slot, None)
            else:
                api_key = host.validate_translation_api_key(
                    data["translation_api_key"],
                    allow_empty=True,
                )
                if api_key:
                    if not slot:
                        raise ValueError("Hãy chọn nhà cung cấp API trước khi lưu API key.")
                    keys[slot] = host.protect_config_secret(api_key)
            config["translation_api_keys_protected"] = keys
        if "translation_instructions" in data:
            config["translation_instructions"] = host.validate_translation_instructions(
                data["translation_instructions"]
            )
        if "ocr_lang" in data:
            config["ocr_lang"] = host.validate_ocr_lang(data["ocr_lang"])
        if "ocr_model_mode" in data:
            config["ocr_model_mode"] = host.validate_ocr_model_mode(data["ocr_model_mode"])
        if "ocr_frames_to_skip" in data:
            config["ocr_frames_to_skip"] = host.validate_ocr_frames_to_skip(data["ocr_frames_to_skip"])
        if "output_dir" in data:
            config["output_dir"] = host.validate_output_dir(data["output_dir"])
        if "crop_coords" in data:
            config["crop_coords"] = host.validate_crop_coords(data["crop_coords"])
        if "edge_background" in data:
            if not isinstance(data["edge_background"], bool):
                raise ValueError("Tuỳ chọn chạy trình duyệt ẩn không hợp lệ.")
            config["edge_background"] = data["edge_background"]
        update_channel_changed = apply_update_settings(config, data)
        if "ui_language" in data:
            config["ui_language"] = ui_language.validate(data["ui_language"])
        apply_vfx_settings(config, data)
        if "workbench_layout" in data:
            config["workbench_layout"] = host.validate_workbench_layout(data["workbench_layout"])
        for key in host.storage_settings_fields(config):
            if key in data:
                if type(data[key]) is not bool:
                    raise ValueError(f"{key} phải là true hoặc false.")
                config[key] = data[key]
        for key in ("auto_edit_after_translate", "auto_queue_publish"):
            if key in data:
                if type(data[key]) is not bool:
                    raise ValueError(f"{key} phải là true hoặc false.")
                config[key] = data[key]
        if config.get("auto_edit_after_translate") is not True:
            config["auto_queue_publish"] = False
        host.apply_browser_settings(config, data)
        host.apply_videocr_setting(config, data)
        if "source_cookies" in data:
            host.apply_source_cookie_updates(config, data["source_cookies"])
        if "cookies_file" in data:
            config["cookies_file"] = host.validate_cookies_file_setting(data["cookies_file"])
        host.save_app_config(config)
        if update_channel_changed:
            host.reset_update_cache()
    except ValueError as e:
        return host.api_error(e, 400)
    except OSError as e:
        return host.api_error(f"Không thể lưu cấu hình: {e}", 503)
    try:
        api_key_set = bool(host.get_translation_api_key(config))
    except (OSError, UnicodeError, ValueError):
        api_key_set = False
    return jsonify({
        "ok": True,
        "translation_api_key_set": api_key_set,
        "source_cookies_set": host.source_cookies_set(config),
        "cookies_file": config.get("cookies_file") or "",
        **host.workbench_settings_fields(config),
        **host.storage_settings_fields(config),
        **host.pipeline_settings_fields(config),
        **host.browser_settings_fields(config),
        **host.videocr_settings_fields(config),
    })


@bp.route('/api/settings', methods=['GET', 'POST'])
@accepts(SETTINGS_BODY)
def handle_settings():
    if request.method == 'POST':
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "JSON body is required"}), 400
        # Serialize read-modify-write so concurrent saves cannot drop each other's fields.
        with host.config_write_lock:
            return host.apply_settings_update(data)
    else:
        # GET request
        config = host.load_app_config()
        try:
            ocr_model_mode = host.validate_ocr_model_mode(config.get("ocr_model_mode"))
        except ValueError:
            ocr_model_mode = "auto"
        try:
            ocr_frames_to_skip = host.validate_ocr_frames_to_skip(config.get("ocr_frames_to_skip"))
        except ValueError:
            ocr_frames_to_skip = None
        try:
            translation_provider = host.validate_translation_provider(
                config.get("translation_provider")
            )
        except ValueError:
            translation_provider = "notebook"
        preset = host.TRANSLATION_PROVIDER_PRESETS.get(translation_provider, {})
        raw_api_base_url = config.get("translation_api_base_url", "")
        raw_api_model = config.get("translation_api_model", "")
        if translation_provider == "notebook":
            translation_api_base_url = raw_api_base_url if isinstance(raw_api_base_url, str) else ""
            translation_api_model = raw_api_model if isinstance(raw_api_model, str) else ""
        else:
            try:
                translation_api_base_url = host.validate_translation_api_base_url(
                    raw_api_base_url,
                    translation_provider,
                )
            except ValueError:
                translation_api_base_url = preset.get("base_url", "")
            try:
                translation_api_model = host.validate_translation_api_model(
                    raw_api_model,
                    translation_provider,
                )
            except ValueError:
                translation_api_model = preset.get("model", "")
        try:
            translation_api_key_set = bool(host.get_translation_api_key(config))
        except (OSError, UnicodeError, ValueError):
            translation_api_key_set = False
        try:
            translation_instructions = host.validate_translation_instructions(
                config.get("translation_instructions")
            )
        except ValueError:
            translation_instructions = host.TRANSLATION_DEFAULT_INSTRUCTIONS
        crop = host.get_saved_crop_coords()
        try:
            effective_output_dir = host.validate_output_dir(config.get("output_dir", ""))
        except ValueError:
            effective_output_dir = ""
        effective_output_dir = effective_output_dir or host.get_default_output_directory()
        shortcut_supported = host.is_packaged_app()
        shortcut_exists = False
        if shortcut_supported:
            try:
                shortcut_exists = os.path.isfile(host.desktop_shortcut_path())
            except (OSError, RuntimeError):
                pass
        return jsonify({
            "crop_coords": crop,
            "notebook_url": config.get("notebook_url"),
            "translation_provider": translation_provider,
            "translation_api_base_url": translation_api_base_url,
            "translation_api_model": translation_api_model,
            "translation_api_key_set": translation_api_key_set,
            "translation_instructions": translation_instructions,
            "translation_default_instructions": host.TRANSLATION_DEFAULT_INSTRUCTIONS,
            "translation_instruction_presets": {
                key: {"label": value["label"], "instructions": value["instructions"]}
                for key, value in host.TRANSLATION_INSTRUCTION_PRESETS.items()
            },
            "translation_provider_presets": {
                key: {
                    "base_url": value["base_url"],
                    "model": value["model"],
                }
                for key, value in host.TRANSLATION_PROVIDER_PRESETS.items()
            },
            "ocr_lang": config.get("ocr_lang"),
            "ocr_model_mode": ocr_model_mode,
            "ocr_frames_to_skip": ocr_frames_to_skip,
            "output_dir": config.get("output_dir", ""),
            "default_output_dir": host.get_default_output_directory(),
            "output_dir_synced": host.is_cloud_synced_path(effective_output_dir),
            **host.videocr_settings_fields(config),
            "edge_background": bool(config.get("edge_background", True)),
            "check_updates_on_start": host.update_check_enabled(config),
            "update_include_prereleases": host.update_prereleases_enabled(config),
            "ui_language": ui_language.saved(config),
            **host.workbench_settings_fields(config),
            **host.storage_settings_fields(config),
            **host.pipeline_settings_fields(config),
            **host.browser_settings_fields(config),
            "desktop_shortcut_supported": shortcut_supported,
            "desktop_shortcut_exists": shortcut_exists,
            "source_cookies_set": host.source_cookies_set(config),
            "source_session_sites": [
                {"key": site.key, "label": site.label} for site in host.SESSION_SITES.values()
            ],
            "cookies_file": config.get("cookies_file") or "",
            "download_cache_dir": host.get_download_cache_dir(config),
            "ytdlp_version": ytdlp_source.ytdlp_version(),
        })


@bp.route('/api/glossaries', methods=['GET', 'POST'])
@accepts(GLOSSARY_BODY)
def handle_glossaries():
    if request.method == 'GET':
        return jsonify(translation_glossary.list_glossaries(host.CONFIG_DIR))
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or set(data) - {"name", "style_note", "entries", "activate"} or "name" not in data:
        return host.api_error("JSON tạo bộ từ điển không hợp lệ (cần name; tuỳ chọn style_note, entries, activate).", 400)
    activate = data.get("activate", False)
    if type(activate) is not bool:
        return host.api_error("Trường activate phải là boolean.", 400)
    try:
        profile = translation_glossary.create_glossary(
            host.CONFIG_DIR,
            name=data["name"],
            style_note=data.get("style_note", ""),
            entries=data.get("entries", []),
        )
        if activate:
            store = translation_glossary.set_active_glossary(host.CONFIG_DIR, profile["id"])
        else:
            store = translation_glossary.list_glossaries(host.CONFIG_DIR)
        return jsonify({"profile": profile, **store}), 201
    except ValueError as error:
        return host.api_error(error, 400)
    except OSError as error:
        return host.api_error(f"Không thể lưu từ điển: {error}", 503)


@bp.route('/api/glossaries/export', methods=['POST'])
@accepts(GLOSSARY_EXCHANGE_BODY)
def export_glossaries_route():
    """Write every glossary that has content into one JSON file in the config folder."""
    data = request.get_json(silent=True)
    if data != {}:
        return host.api_error("Yêu cầu xuất từ điển không nhận tham số.", 400)
    bundle = translation_glossary.export_profiles(host.CONFIG_DIR)
    if not bundle["profiles"]:
        return host.api_error("Chưa có bộ từ điển nào có nội dung để xuất.", 400)
    target = Path(host.CONFIG_DIR) / "exports" / f"glossaries-{time.strftime('%Y%m%d-%H%M%S')}.json"
    try:
        fsio.write_json_atomic(target, bundle, trailing_newline=True)
    except OSError as error:
        return host.api_error(f"Không ghi được file xuất từ điển: {error}", 503)
    return jsonify({"path": str(target), "profiles": len(bundle["profiles"])})


@bp.route('/api/glossaries/import', methods=['POST'])
@accepts(GLOSSARY_EXCHANGE_BODY)
def import_glossaries_route():
    """Add the glossaries of an exported file as new profiles; existing ones are never changed."""
    try:
        created = translation_glossary.import_profiles(host.CONFIG_DIR, request.get_json(silent=True))
    except ValueError as error:
        return host.api_error(error, 400)
    except OSError as error:
        return host.api_error(f"Không thể lưu từ điển đã nhập: {error}", 503)
    return jsonify({
        "imported": [{"id": profile["id"], "name": profile["name"], "entries": len(profile["entries"])} for profile in created],
        "glossaries": translation_glossary.list_glossaries(host.CONFIG_DIR),
    })


@bp.route('/api/glossaries/active', methods=['POST'])
@accepts(ACTIVE_ID_BODY)
def set_active_glossary_route():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or set(data) != {"active_id"}:
        return host.api_error("JSON cần chứa đúng trường active_id.", 400)
    try:
        store = translation_glossary.set_active_glossary(host.CONFIG_DIR, data["active_id"])
        return jsonify(store)
    except KeyError as error:
        return host.api_error(error.args[0] if error.args else error, 404)
    except ValueError as error:
        return host.api_error(error, 400)
    except OSError as error:
        return host.api_error(f"Không thể lưu từ điển đang chọn: {error}", 503)


@bp.route('/api/glossaries/<glossary_id>', methods=['PUT', 'DELETE'])
@accepts(GLOSSARY_BODY, methods=("PUT",))
def handle_glossary_item(glossary_id):
    if request.method == 'DELETE':
        try:
            store = translation_glossary.delete_glossary(host.CONFIG_DIR, glossary_id)
            return jsonify(store)
        except KeyError as error:
            return host.api_error(error.args[0] if error.args else error, 404)
        except ValueError as error:
            return host.api_error(error, 400)
        except OSError as error:
            return host.api_error(f"Không thể xoá bộ từ điển: {error}", 503)

    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data or set(data) - {"name", "style_note", "entries"}:
        return host.api_error("JSON cập nhật từ điển không hợp lệ (chỉ gồm name, style_note, entries).", 400)
    try:
        profile = translation_glossary.update_glossary(
            host.CONFIG_DIR,
            glossary_id,
            name=data.get("name"),
            style_note=data.get("style_note"),
            entries=data.get("entries"),
        )
        store = translation_glossary.list_glossaries(host.CONFIG_DIR)
        return jsonify({"profile": profile, **store})
    except KeyError as error:
        return host.api_error(error.args[0] if error.args else error, 404)
    except ValueError as error:
        return host.api_error(error, 400)
    except OSError as error:
        return host.api_error(f"Không thể cập nhật từ điển: {error}", 503)


def _uploader_profiles_for_presets():
    uploader = host.uploader_api
    if uploader is None:
        return None
    try:
        return uploader.services()[0].list()
    except Exception:
        return None


def _channel_presets_response(store):
    uploader_profiles = host._uploader_profiles_for_presets()
    resolved_warnings = {}
    for preset in store.get("presets", []):
        resolved = channel_presets.resolve_preset(host.CONFIG_DIR, preset, uploader_profiles=uploader_profiles)
        if resolved["warnings"]:
            resolved_warnings[preset["id"]] = resolved["warnings"]
    return {**store, "resolved_warnings": resolved_warnings}


@bp.route('/api/channel-presets', methods=['GET', 'POST'])
@accepts(CHANNEL_PRESET_BODY)
def handle_channel_presets():
    if request.method == 'GET':
        return jsonify(host._channel_presets_response(channel_presets.list_presets(host.CONFIG_DIR)))
    data = request.get_json(silent=True)
    allowed = {"name", "description", "glossary_id", "editor_options", "publish_defaults", "activate"}
    if not isinstance(data, dict) or set(data) - allowed or "name" not in data:
        return host.api_error("JSON tạo hồ sơ kênh không hợp lệ (cần name; tuỳ chọn description, glossary_id, editor_options, publish_defaults, activate).", 400)
    try:
        preset, store = channel_presets.create_preset(
            host.CONFIG_DIR,
            name=data["name"],
            description=data.get("description", ""),
            glossary_id=data.get("glossary_id", translation_glossary.DEFAULT_PROFILE_ID),
            editor_options=data.get("editor_options"),
            publish_defaults=data.get("publish_defaults"),
            activate=data.get("activate", False),
        )
        return jsonify({"preset": preset, **host._channel_presets_response(store)}), 201
    except ValueError as error:
        return host.api_error(error, 400)
    except OSError as error:
        return host.api_error(f"Không thể lưu hồ sơ kênh: {error}", 503)


@bp.route('/api/channel-presets/active', methods=['POST'])
@accepts(ACTIVE_ID_BODY)
def set_active_channel_preset_route():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or set(data) != {"active_id"}:
        return host.api_error("JSON cần chứa đúng trường active_id.", 400)
    try:
        store = channel_presets.set_active_preset(host.CONFIG_DIR, data["active_id"])
        payload = host._channel_presets_response(store)
        active_id = store.get("active_id") or ""
        if active_id:
            preset = channel_presets.get_preset(host.CONFIG_DIR, active_id)
            if preset:
                resolved = channel_presets.resolve_preset(
                    host.CONFIG_DIR, preset, uploader_profiles=host._uploader_profiles_for_presets()
                )
                payload["glossary_store"] = translation_glossary.set_active_glossary(
                    host.CONFIG_DIR, resolved["glossary_id"]
                )
        return jsonify(payload)
    except KeyError as error:
        return host.api_error(error.args[0] if error.args else error, 404)
    except ValueError as error:
        return host.api_error(error, 400)
    except OSError as error:
        return host.api_error(f"Không thể lưu hồ sơ kênh đang chọn: {error}", 503)


@bp.route('/api/channel-presets/<preset_id>', methods=['PUT', 'DELETE'])
@accepts(CHANNEL_PRESET_BODY, methods=("PUT",))
def handle_channel_preset_item(preset_id):
    if request.method == 'DELETE':
        try:
            store = channel_presets.delete_preset(host.CONFIG_DIR, preset_id)
            return jsonify(host._channel_presets_response(store))
        except KeyError as error:
            return host.api_error(error.args[0] if error.args else error, 404)
        except ValueError as error:
            return host.api_error(error, 400)
        except OSError as error:
            return host.api_error(f"Không thể xoá hồ sơ kênh: {error}", 503)

    data = request.get_json(silent=True)
    allowed = {"name", "description", "glossary_id", "editor_options", "publish_defaults"}
    if not isinstance(data, dict) or not data or set(data) - allowed:
        return host.api_error("JSON cập nhật hồ sơ kênh không hợp lệ.", 400)
    try:
        preset, store = channel_presets.update_preset(
            host.CONFIG_DIR,
            preset_id,
            name=data.get("name"),
            description=data.get("description"),
            glossary_id=data.get("glossary_id"),
            editor_options=data.get("editor_options"),
            publish_defaults=data.get("publish_defaults"),
        )
        return jsonify({"preset": preset, **host._channel_presets_response(store)})
    except KeyError as error:
        return host.api_error(error.args[0] if error.args else error, 404)
    except ValueError as error:
        return host.api_error(error, 400)
    except OSError as error:
        return host.api_error(f"Không thể cập nhật hồ sơ kênh: {error}", 503)


@bp.route('/api/channel-presets/<preset_id>/watermark', methods=['POST'], endpoint='channel_preset_watermark')
def upload_channel_preset_watermark(preset_id):
    image = request.files.get("image")
    if image is None:
        return host.api_error("Hãy chọn ảnh logo PNG cho hồ sơ kênh.", 400)
    data = image.stream.read(8 * 1024 * 1024 + 1)
    try:
        preset, store = channel_presets.save_preset_watermark(host.CONFIG_DIR, preset_id, data)
        return jsonify({"preset": preset, "watermark_path": preset["editor_options"]["watermark_path"], **host._channel_presets_response(store)})
    except KeyError as error:
        return host.api_error(error.args[0] if error.args else error, 404)
    except ValueError as error:
        return host.api_error(error, 400)
    except OSError as error:
        return host.api_error(f"Không thể lưu logo PNG cho hồ sơ kênh: {error}", 503)


@bp.route('/api/channel-presets/<preset_id>/apply', methods=['POST'])
@accepts(APPLY_PRESET_BODY)
def apply_channel_preset_route(preset_id):
    data = request.get_json(silent=True)
    if data is None:
        data = {}
    if not isinstance(data, dict) or set(data) - {"job_id", "activate"}:
        return host.api_error("JSON áp dụng hồ sơ kênh chỉ nhận job_id và activate.", 400)
    activate = data.get("activate", True)
    if type(activate) is not bool:
        return host.api_error("Trường activate phải là boolean.", 400)
    job_id = data.get("job_id") or ""
    if job_id and (not isinstance(job_id, str) or len(job_id) > 256):
        return host.api_error("job_id không hợp lệ.", 400)
    try:
        preset = channel_presets.get_preset(host.CONFIG_DIR, preset_id)
        uploader_profiles = host._uploader_profiles_for_presets()
        if job_id:
            with host.operation_admission_lock, host.queue_state_lock, project_manifest.LOCK:
                if job_id in {host.current_job_id, host.prefetch_job_id} or (host.editor_api and host.editor_api.jobs.active(job_id)):
                    raise RuntimeError("Dự án đang chạy VietSub hoặc Auto Edit; không thể áp dụng hồ sơ kênh ngay lúc này.")
                job, result = host.project_for_job(job_id)
                snap = project_manifest.snapshot(result, status=job.get("status") or "error", geometry_fallback=host.project_geometry_fallback(job))
                project_dir = result.get("project_dir")
                inherited_crop = snap.get("crop_box")
            # Resolve preset (including up to 8 MiB PNG validation/copy) outside global admission/queue/manifest locks.
            resolved = channel_presets.resolve_preset(
                host.CONFIG_DIR,
                preset,
                uploader_profiles=uploader_profiles,
                project_dir=project_dir,
                inherited_crop=inherited_crop,
            )
            if resolved["editor_options"].get("watermark_path"):
                with host.operation_admission_lock, host.queue_state_lock, project_manifest.LOCK:
                    if job_id in {host.current_job_id, host.prefetch_job_id} or (host.editor_api and host.editor_api.jobs.active(job_id)):
                        raise RuntimeError("Dự án đang chạy VietSub hoặc Auto Edit; không thể ghi logo hồ sơ kênh.")
                    job, result = host.project_for_job(job_id)
                    snap = project_manifest.snapshot(result, status=job.get("status") or "error", geometry_fallback=host.project_geometry_fallback(job))
                    if not isinstance(snap.get("editor_options"), dict):
                        snap["editor_options"] = {}
                    snap["editor_options"]["watermark_path"] = resolved["editor_options"]["watermark_path"]
                    project_manifest.write_atomic(project_manifest.path_for(result), snap)
        else:
            resolved = channel_presets.resolve_preset(
                host.CONFIG_DIR,
                preset,
                uploader_profiles=uploader_profiles,
            )
        # Mutate global active states only after all validations & project manifest writes succeeded.
        glossary_store = translation_glossary.set_active_glossary(host.CONFIG_DIR, resolved["glossary_id"])
        if activate:
            channel_presets.set_active_preset(host.CONFIG_DIR, preset_id)
        return jsonify({
            **resolved,
            "glossary_store": glossary_store,
            "presets_store": host._channel_presets_response(channel_presets.list_presets(host.CONFIG_DIR)),
        })
    except KeyError as error:
        return host.api_error(error.args[0] if error.args else error, 404)
    except ValueError as error:
        return host.api_error(error, 400)
    except (RuntimeError, OSError) as error:
        return host.api_error(error, 409)


@bp.route('/api/sources/sessions')
def source_sessions():
    return jsonify(host.get_source_session_status())


@bp.route('/api/sources/<site_key>/open', methods=['POST'])
def open_source_login(site_key):
    if site_key not in host.SESSION_SITES:
        return jsonify({"error": "Nền tảng này không có phiên đăng nhập trong trình duyệt tự động hoá."}), 404
    try:
        host.open_source_in_browser(site_key)
    except (RuntimeError, OSError) as error:
        return host.api_error(error, 400)
    except Exception as error:
        return host.api_error(f"Không mở được {host.browser_label(short=True)}: {error}", 400)
    return jsonify({"ok": True})


@bp.route('/api/translation/test', methods=['POST'])
def test_translation_connection():
    try:
        runtime_config = host.get_translation_runtime_config(require_ready=True)
        if runtime_config["provider"] == "notebook":
            raise ValueError("Chế độ Gemini Notebook không dùng API để kiểm tra.")
        content = host.call_openai_compatible_api(
            runtime_config,
            [
                {
                    "role": "user",
                    "content": "Chỉ trả lời đúng một từ: OK",
                }
            ],
            max_tokens=16,
        )
    except (OSError, RuntimeError, UnicodeError, ValueError) as error:
        return host.api_error(error, 400)
    return jsonify({
        "ok": True,
        "provider": runtime_config["label"],
        "model": runtime_config["model"],
        "response": content[:100],
    })


@bp.route('/api/mcp/bridge', methods=['GET', 'POST'])
@accepts(MCP_BRIDGE_BODY, methods=("POST",))
def handle_mcp_bridge():
    """Inspect or toggle the opt-in loopback Local MCP Bridge."""
    if request.method == 'GET':
        return jsonify(host.get_mcp_bridge_status())
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data:
        return host.api_error("Cần truyền ít nhất một trường: enabled, port hoặc rotate_token.", 400)
    try:
        status = host.update_mcp_bridge(
            enabled=data.get("enabled"),
            port=data.get("port"),
            rotate_token=data.get("rotate_token", False),
        )
        return jsonify(status)
    except ValueError as error:
        return host.api_error(error, 400)
    except RuntimeError as error:
        return host.api_error(error, 409)
    except OSError as error:
        return host.api_error(f"Không thể lưu cấu hình MCP Bridge: {error}", 503)


@bp.route('/api/mcp/bridge/config-snippet', methods=['POST'])
@accepts(MCP_BRIDGE_SNIPPET_BODY)
def mcp_bridge_config_snippet():
    """Return copy-pasteable MCP HTTP and stdio client JSON snippets for the active Local MCP Bridge."""
    try:
        return jsonify(host.get_mcp_bridge_client_snippets())
    except ValueError as error:
        return host.api_error(error, 400)
    except (OSError, RuntimeError) as error:
        return host.api_error(f"Chưa tạo được cấu hình MCP: {error}", 503)
