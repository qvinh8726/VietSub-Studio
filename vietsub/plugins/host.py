"""Host wiring between the Plugin SDK and VietSub Studio's live provider registries."""
from __future__ import annotations

import os
from collections.abc import Collection, Iterable, Mapping
from pathlib import Path
from typing import Any, cast

from vietsub.core.plugins import (
    DEFAULT_ALLOWED_PERMISSIONS,
    LoadedPlugin,
    PluginDiscoveryItem,
    PluginLoadReport,
    PluginManager,
)
from vietsub.core.providers import (
    PROVIDER_KINDS,
    ProviderKind,
    ProviderRegistry,
    ProviderSpec,
)
from vietsub.services import providers as builtin_providers
from vietsub.services.asr import registry as asr_registry

PLUGINS_DIRNAME = "plugins"


def default_plugins_dir(config_dir: str | os.PathLike[str]) -> Path:
    """Standard folder where user-installed third-party plugins live."""
    return Path(config_dir) / PLUGINS_DIRNAME


def _tts_registry() -> ProviderRegistry:
    from vietsub.editor.providers import TTS_PROVIDERS
    return TTS_PROVIDERS


def sync_host_provider_tables(app_module: Any) -> None:
    """Refresh the host module's derived translation provider tables after loading/unloading plugins."""
    registry: ProviderRegistry = app_module.PROVIDERS
    supported: set[str] = app_module.SUPPORTED_TRANSLATION_PROVIDERS
    supported.clear()
    supported.update(registry.ids("translation"))
    presets: dict[str, dict[str, Any]] = app_module.TRANSLATION_PROVIDER_PRESETS
    presets.clear()
    presets.update(builtin_providers.translation_presets(registry))


def create_host_manager(
    app_module: Any,
    *,
    allowed_permissions: Iterable[str] = DEFAULT_ALLOWED_PERMISSIONS,
    include_asr: bool = True,
    include_tts: bool = True,
    quiet: bool = False,
) -> PluginManager:
    """Create a ``PluginManager`` connected to VietSub Studio's live provider registries."""
    registries: dict[ProviderKind, ProviderRegistry] = {}
    if include_asr:
        registries["asr"] = asr_registry.ASR_PROVIDERS
    if include_tts:
        registries["tts"] = _tts_registry()

    def _log(message: str, level: str) -> None:
        log_fn = getattr(app_module, "log_to_app", None)
        if callable(log_fn):
            log_fn(message, "error" if level == "error" else "system")

    def _resolve_secret(plugin_id: str, key: str) -> str:
        if not isinstance(cast(object, plugin_id), str) or not isinstance(cast(object, key), str):
            return ""
        cleaned_plugin = plugin_id.strip()
        cleaned_key = key.strip()
        if not cleaned_plugin or not cleaned_key:
            return ""
        config_loader = getattr(app_module, "load_app_config", None)
        unprotect = getattr(app_module, "unprotect_config_secret", None)
        if not callable(config_loader) or not callable(unprotect):
            return ""
        raw_config: object = config_loader()
        if not isinstance(raw_config, dict):
            return ""
        config = cast(Mapping[str, Any], raw_config)
        raw_protected: object = config.get("plugin_secrets_protected")
        if not isinstance(raw_protected, dict):
            return ""
        protected_map = cast(Mapping[str, Any], raw_protected)
        raw_bucket: object = protected_map.get(cleaned_plugin)
        if not isinstance(raw_bucket, dict):
            return ""
        plugin_bucket = cast(Mapping[str, Any], raw_bucket)
        raw: object = plugin_bucket.get(cleaned_key)
        if not isinstance(raw, str) or not raw:
            return ""
        decrypted: object = unprotect(raw)
        return decrypted if isinstance(decrypted, str) else ""

    return PluginManager(
        app_module.PROVIDERS,
        registries=registries,
        allowed_permissions=allowed_permissions,
        secret_resolver=_resolve_secret,
        logger=None if quiet else _log,
    )


def load_host_plugins(
    app_module: Any,
    *,
    plugins_dir: str | os.PathLike[str] | None = None,
    allowed_permissions: Iterable[str] = DEFAULT_ALLOWED_PERMISSIONS,
    enabled_ids: Collection[str] | None = None,
    settings_by_plugin: Mapping[str, Mapping[str, Any]] | None = None,
    quiet: bool = False,
) -> tuple[PluginManager, PluginLoadReport]:
    """Discover and load plugins into the host's live registries, then refresh derived tables."""
    manager = create_host_manager(app_module, allowed_permissions=allowed_permissions, quiet=quiet)
    target = Path(plugins_dir) if plugins_dir is not None else default_plugins_dir(app_module.CONFIG_DIR)
    report = manager.load_directory(
        target,
        enabled_ids=enabled_ids,
        allow_permissions=allowed_permissions,
        settings_by_plugin=settings_by_plugin,
    )
    sync_host_provider_tables(app_module)
    return manager, report


def discover_host_plugins(
    app_module: Any,
    *,
    plugins_dir: str | os.PathLike[str] | None = None,
) -> list[PluginDiscoveryItem]:
    """List plugins found in ``plugins_dir`` without executing any plugin code."""
    manager = create_host_manager(app_module)
    target = Path(plugins_dir) if plugins_dir is not None else default_plugins_dir(app_module.CONFIG_DIR)
    return manager.discover(target)


def list_all_providers(
    app_module: Any,
    *,
    kind: ProviderKind | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Snapshot of all registered providers across VietSub Studio's registries."""
    registries: dict[ProviderKind, ProviderRegistry] = {
        "source": app_module.PROVIDERS,
        "ocr": app_module.PROVIDERS,
        "asr": asr_registry.ASR_PROVIDERS,
        "translation": app_module.PROVIDERS,
        "tts": _tts_registry(),
        "publish": app_module.PROVIDERS,
    }
    kinds: tuple[ProviderKind, ...] = (kind,) if kind is not None else PROVIDER_KINDS
    result: dict[str, list[dict[str, Any]]] = {}
    for entry_kind in kinds:
        specs: tuple[ProviderSpec, ...] = registries[entry_kind].specs(entry_kind)
        result[entry_kind] = [
            {
                "id": spec.id,
                "label": spec.label,
                "capabilities": sorted(spec.capabilities),
                "rate_limit": {
                    "max_concurrency": spec.rate_limit.max_concurrency,
                    "requests_per_minute": spec.rate_limit.requests_per_minute,
                },
                "defaults": dict(spec.defaults),
            }
            for spec in specs
        ]
    return result


def unload_host_plugin(app_module: Any, manager: PluginManager, plugin_id: str) -> bool:
    """Unload a plugin from the live registries and resync the host's derived tables."""
    removed = manager.unload(plugin_id)
    if removed:
        sync_host_provider_tables(app_module)
    return removed


def unload_all_host_plugins(app_module: Any, manager: PluginManager) -> int:
    """Unload every plugin owned by ``manager`` and resync the host's derived tables."""
    removed = 0
    for loaded in reversed(manager.list_loaded()):
        if manager.unload(loaded.manifest.id):
            removed += 1
    if removed:
        sync_host_provider_tables(app_module)
    return removed


def describe_loaded(manager: PluginManager | None) -> list[dict[str, Any]]:
    if manager is None:
        return []
    loaded: tuple[LoadedPlugin, ...] = manager.list_loaded()
    return [item.to_dict() for item in loaded]
