"""Plugin SDK for VietSub Studio: manifest validation, permission gates, and provider loading.

Third-party plugins live in their own folder with a ``vietsub-plugin.json`` manifest and a Python
entry point ``module:register``. The host controls which permissions a plugin may hold; a plugin
only receives a ``PluginContext`` scoped to its declared provider kinds and granted permissions,
and registers providers into the app's ``ProviderRegistry``.
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import re
import sys
import threading
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType, ModuleType
from typing import Any, Literal, cast, get_args
from urllib.parse import urlparse

from vietsub.core.providers import (
    PROVIDER_KINDS,
    OcrProvider,
    Provider,
    ProviderFactory,
    ProviderKind,
    ProviderRegistry,
    ProviderSpec,
    TranslationProvider,
)

SDK_API_VERSION = 1
MANIFEST_FILENAME = "vietsub-plugin.json"
MAX_MANIFEST_BYTES = 64 * 1024

PluginPermission = Literal["filesystem_read", "filesystem_write", "network", "subprocess", "secrets"]
PERMISSIONS: tuple[PluginPermission, ...] = get_args(PluginPermission)
#: Permissions granted when a host does not pass an explicit permission policy.
DEFAULT_ALLOWED_PERMISSIONS: frozenset[str] = frozenset({"filesystem_read", "filesystem_write"})

_PLUGIN_ID = re.compile(r"^[a-z][a-z0-9_-]{1,47}\Z")
_SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z][0-9A-Za-z.-]{0,31})?\Z")
_MODULE_SEGMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}\Z")
_MANIFEST_KEYS = frozenset({
    "id", "name", "version", "api_version", "entry_point", "provider_kinds",
    "permissions", "description", "author", "homepage", "min_app_version", "enabled_by_default",
})
_PROTOCOL_BY_KIND: Mapping[ProviderKind, type[Any]] = {
    "ocr": OcrProvider,
    "translation": TranslationProvider,
    "asr": ProviderFactory,
    "tts": ProviderFactory,
    "source": Provider,
    "publish": Provider,
}

SecretResolver = Callable[[str, str], str]
LogCallback = Callable[[str, str], None]
TeardownCallback = Callable[[], None]


class PluginError(RuntimeError):
    """Base error for plugin manifest, permission, and loading failures."""


class PluginManifestError(PluginError):
    """The plugin manifest is missing, unreadable, malformed, or incompatible."""


class PluginPermissionError(PluginError):
    """The plugin requested or attempted an action outside its granted permissions."""


class PluginLoadError(PluginError):
    """The plugin module could not be imported or its entry point failed."""


def _require_str(data: Mapping[str, Any], key: str, *, max_length: int, allow_empty: bool = False) -> str:
    value: object = data.get(key, "" if allow_empty else None)
    if not isinstance(value, str):
        raise PluginManifestError(f"Manifest field {key!r} must be a string.")
    cleaned = value.strip()
    if not allow_empty and not cleaned:
        raise PluginManifestError(f"Manifest field {key!r} is required and cannot be empty.")
    if len(cleaned) > max_length:
        raise PluginManifestError(f"Manifest field {key!r} exceeds {max_length} characters.")
    if any(ord(ch) < 32 and ch not in "\n\t" for ch in cleaned):
        raise PluginManifestError(f"Manifest field {key!r} contains control characters.")
    return cleaned


def _validate_entry_point(entry_point: str) -> tuple[tuple[str, ...], str]:
    if ":" not in entry_point or entry_point.count(":") != 1:
        raise PluginManifestError("Manifest 'entry_point' must use the form 'module:callable'.")
    module_part, callable_name = entry_point.split(":", 1)
    segments = tuple(module_part.split("."))
    if not segments or any(not _MODULE_SEGMENT.match(segment) for segment in segments):
        raise PluginManifestError(f"Invalid module path in entry_point: {entry_point!r}.")
    if not _MODULE_SEGMENT.match(callable_name):
        raise PluginManifestError(f"Invalid callable name in entry_point: {entry_point!r}.")
    return segments, callable_name


def _validate_homepage(homepage: str) -> str:
    if not homepage:
        return ""
    parsed = urlparse(homepage)
    if parsed.scheme != "https" or not parsed.netloc:
        raise PluginManifestError("Manifest 'homepage' must be an https:// URL.")
    return homepage


def _validate_kinds(raw: object) -> tuple[ProviderKind, ...]:
    if not isinstance(raw, list) or not raw:
        raise PluginManifestError("Manifest 'provider_kinds' must be a non-empty list.")
    items = cast(list[object], raw)
    kinds: list[ProviderKind] = []
    for item in items:
        if not isinstance(item, str) or item not in PROVIDER_KINDS:
            raise PluginManifestError(f"Unknown provider kind in manifest: {item!r}.")
        if item not in kinds:
            kinds.append(item)
    return tuple(kinds)


def _validate_permissions(raw: object) -> frozenset[str]:
    if raw is None:
        return frozenset()
    if not isinstance(raw, list):
        raise PluginManifestError("Manifest 'permissions' must be a list of permission names.")
    items = cast(list[object], raw)
    permissions: set[str] = set()
    for item in items:
        if not isinstance(item, str) or item not in PERMISSIONS:
            raise PluginManifestError(f"Unknown permission in manifest: {item!r}.")
        permissions.add(item)
    return frozenset(permissions)


@dataclass(frozen=True)
class PluginManifest:
    """Validated metadata and permission declaration from ``vietsub-plugin.json``."""

    id: str
    name: str
    version: str
    api_version: int
    entry_point: str
    provider_kinds: tuple[ProviderKind, ...]
    permissions: frozenset[str] = field(default_factory=frozenset[str])
    description: str = ""
    author: str = ""
    homepage: str = ""
    min_app_version: str = ""
    enabled_by_default: bool = True

    def __post_init__(self) -> None:
        if not _PLUGIN_ID.match(self.id):
            raise PluginManifestError(
                f"Plugin id {self.id!r} must start with a lower-case letter and use only a-z, 0-9, '_' or '-' (2-48 chars)."
            )
        if not self.name.strip() or len(self.name) > 80:
            raise PluginManifestError("Plugin 'name' must be 1-80 non-blank characters.")
        if not _SEMVER.match(self.version):
            raise PluginManifestError(f"Plugin 'version' must follow X.Y.Z semver, got {self.version!r}.")
        if type(self.api_version) is not int or self.api_version != SDK_API_VERSION:
            raise PluginManifestError(
                f"Unsupported plugin api_version {self.api_version!r}; this host supports API version {SDK_API_VERSION}."
            )
        _validate_entry_point(self.entry_point)
        if not self.provider_kinds or any(kind not in PROVIDER_KINDS for kind in self.provider_kinds):
            raise PluginManifestError("Plugin 'provider_kinds' must contain valid provider kinds.")
        invalid_permissions = set(self.permissions) - set(PERMISSIONS)
        if invalid_permissions:
            raise PluginManifestError(f"Unknown plugin permissions: {sorted(invalid_permissions)}.")
        _validate_homepage(self.homepage)
        if type(self.enabled_by_default) is not bool:
            raise PluginManifestError("Manifest 'enabled_by_default' must be a boolean.")
        object.__setattr__(self, "provider_kinds", tuple(dict.fromkeys(self.provider_kinds)))
        object.__setattr__(self, "permissions", frozenset(self.permissions))

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "version": self.version,
            "api_version": self.api_version,
            "entry_point": self.entry_point,
            "provider_kinds": list(self.provider_kinds),
            "permissions": sorted(self.permissions),
            "description": self.description,
            "author": self.author,
            "homepage": self.homepage,
            "min_app_version": self.min_app_version,
            "enabled_by_default": self.enabled_by_default,
        }


def parse_manifest(data: object) -> PluginManifest:
    """Validate a decoded JSON object into a ``PluginManifest``."""
    if not isinstance(data, Mapping):
        raise PluginManifestError("Plugin manifest must be a JSON object.")
    mapping = cast(Mapping[str, Any], data)
    unknown = sorted(set(mapping) - _MANIFEST_KEYS)
    if unknown:
        raise PluginManifestError(f"Unknown manifest field(s): {', '.join(unknown)}.")
    api_version = mapping.get("api_version")
    if type(api_version) is not int:
        raise PluginManifestError("Manifest 'api_version' must be an integer.")
    enabled = mapping.get("enabled_by_default", True)
    if type(enabled) is not bool:
        raise PluginManifestError("Manifest 'enabled_by_default' must be a boolean.")
    return PluginManifest(
        id=_require_str(mapping, "id", max_length=48),
        name=_require_str(mapping, "name", max_length=80),
        version=_require_str(mapping, "version", max_length=48),
        api_version=api_version,
        entry_point=_require_str(mapping, "entry_point", max_length=160),
        provider_kinds=_validate_kinds(mapping.get("provider_kinds")),
        permissions=_validate_permissions(mapping.get("permissions")),
        description=_require_str(mapping, "description", max_length=500, allow_empty=True),
        author=_require_str(mapping, "author", max_length=120, allow_empty=True),
        homepage=_validate_homepage(_require_str(mapping, "homepage", max_length=300, allow_empty=True)),
        min_app_version=_require_str(mapping, "min_app_version", max_length=32, allow_empty=True),
        enabled_by_default=enabled,
    )


def load_manifest(path: str | os.PathLike[str]) -> PluginManifest:
    """Read and validate ``vietsub-plugin.json`` from a plugin directory or manifest file path."""
    target = Path(path)
    manifest_path = target / MANIFEST_FILENAME if target.is_dir() else target
    if not manifest_path.is_file():
        raise PluginManifestError(f"Missing plugin manifest: {manifest_path.name}.")
    try:
        if manifest_path.stat().st_size > MAX_MANIFEST_BYTES:
            raise PluginManifestError(f"Manifest exceeds {MAX_MANIFEST_BYTES} bytes.")
        raw_text = manifest_path.read_text(encoding="utf-8-sig")
    except OSError as error:
        raise PluginManifestError(f"Could not read plugin manifest: {error}") from error
    try:
        decoded: object = json.loads(raw_text)
    except ValueError as error:
        raise PluginManifestError(f"Invalid JSON in {manifest_path.name}: {error}") from error
    return parse_manifest(decoded)


class PluginContext:
    """Scoped capability surface passed to a plugin's ``register(context)`` entry point."""

    def __init__(
        self,
        manifest: PluginManifest,
        plugin_dir: Path,
        *,
        granted_permissions: frozenset[str],
        register_callback: Callable[[Provider], None],
        settings: Mapping[str, Any] | None = None,
        secret_resolver: SecretResolver | None = None,
        logger: LogCallback | None = None,
    ) -> None:
        self.manifest = manifest
        self.plugin_dir = plugin_dir
        self.granted_permissions = frozenset(granted_permissions)
        self.settings: Mapping[str, Any] = MappingProxyType(dict(settings or {}))
        self._register_callback = register_callback
        self._secret_resolver = secret_resolver
        self._logger = logger
        self._teardowns: list[TeardownCallback] = []
        self._registered: list[ProviderSpec] = []

    def has_permission(self, permission: str) -> bool:
        return permission in self.granted_permissions

    def require_permission(self, permission: str) -> None:
        if permission not in PERMISSIONS:
            raise PluginPermissionError(f"Unknown permission {permission!r}.")
        if permission not in self.granted_permissions:
            raise PluginPermissionError(
                f"Plugin {self.manifest.id!r} lacks permission {permission!r}."
            )

    def get_secret(self, key: str) -> str:
        """Read a host-provided secret scoped to this plugin; requires the ``secrets`` permission."""
        self.require_permission("secrets")
        cleaned = key.strip()
        if not cleaned:
            raise ValueError("Secret key must be a non-empty string.")
        if self._secret_resolver is None:
            return ""
        return self._secret_resolver(self.manifest.id, cleaned)

    def log(self, message: str, level: str = "info") -> None:
        if self._logger is not None:
            self._logger(f"[plugin:{self.manifest.id}] {message}", level)

    def on_unload(self, callback: TeardownCallback) -> None:
        """Register a cleanup hook invoked when this plugin is unloaded."""
        if not callable(callback):
            raise TypeError("on_unload callback must be callable.")
        self._teardowns.append(callback)

    def register_provider(self, provider: Provider) -> ProviderSpec:
        """Validate kind declaration and protocol conformance, then register ``provider``."""
        spec = getattr(provider, "spec", None)
        if not isinstance(spec, ProviderSpec):
            raise TypeError("Provider must expose a ProviderSpec via its 'spec' attribute.")
        if spec.kind not in self.manifest.provider_kinds:
            raise PluginPermissionError(
                f"Plugin {self.manifest.id!r} tried to register {spec.kind!r} provider {spec.id!r}, "
                f"but its manifest only declares {list(self.manifest.provider_kinds)}."
            )
        expected_protocol = _PROTOCOL_BY_KIND[spec.kind]
        if not isinstance(provider, expected_protocol):
            raise TypeError(
                f"Plugin {self.manifest.id!r} provider {spec.id!r} ({spec.kind}) "
                f"must implement {expected_protocol.__name__}."
            )
        self._register_callback(provider)
        self._registered.append(spec)
        return spec

    @property
    def registered_specs(self) -> tuple[ProviderSpec, ...]:
        return tuple(self._registered)

    @property
    def teardown_hooks(self) -> tuple[TeardownCallback, ...]:
        return tuple(self._teardowns)


@dataclass(frozen=True)
class PluginDiscoveryItem:
    """One candidate folder found under a plugin directory."""

    path: Path
    manifest: PluginManifest | None = None
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.manifest is not None and not self.error


@dataclass(frozen=True)
class LoadedPlugin:
    """A plugin that passed validation, permission checks, and registration."""

    manifest: PluginManifest
    path: Path
    granted_permissions: frozenset[str]
    providers: tuple[ProviderSpec, ...]
    teardowns: tuple[TeardownCallback, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            **self.manifest.to_dict(),
            "path": str(self.path),
            "granted_permissions": sorted(self.granted_permissions),
            "providers": [
                {
                    "kind": spec.kind,
                    "id": spec.id,
                    "label": spec.label,
                    "capabilities": sorted(spec.capabilities),
                }
                for spec in self.providers
            ],
        }


@dataclass(frozen=True)
class PluginLoadReport:
    """Outcome of loading every plugin in a directory."""

    loaded: tuple[LoadedPlugin, ...] = ()
    skipped: tuple[tuple[str, str], ...] = ()
    errors: tuple[tuple[str, str], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "loaded": [item.to_dict() for item in self.loaded],
            "skipped": [{"plugin": name, "reason": reason} for name, reason in self.skipped],
            "errors": [{"plugin": name, "error": error} for name, error in self.errors],
        }


def _resolve_entry_file(plugin_dir: Path, segments: tuple[str, ...]) -> tuple[Path, bool]:
    """Locate the Python file for ``segments`` inside ``plugin_dir``, blocking path escape."""
    root = plugin_dir.resolve()
    module_file = root.joinpath(*segments[:-1], f"{segments[-1]}.py")
    package_init = root.joinpath(*segments, "__init__.py")
    candidate = package_init if package_init.is_file() else module_file
    if not candidate.is_file():
        raise PluginLoadError(f"Plugin entry module '{'.'.join(segments)}' not found inside {plugin_dir.name}.")
    resolved = candidate.resolve()
    if not resolved.is_relative_to(root):
        raise PluginLoadError(f"Plugin entry module escapes plugin directory: {candidate.name}.")
    return resolved, candidate == package_init


def _import_plugin_module(plugin_id: str, plugin_dir: Path, segments: tuple[str, ...]) -> ModuleType:
    """Import the plugin's module under a private namespace without mutating ``sys.path``."""
    entry_file, is_package = _resolve_entry_file(plugin_dir, segments)
    safe_id = plugin_id.replace("-", "_")
    root_pkg = f"_vietsub_plugin_{safe_id}"
    loaded_names: list[str] = []
    try:
        # Ensure parent synthetic packages exist so relative imports inside the plugin work.
        pkg_dir = plugin_dir.resolve()
        if root_pkg not in sys.modules:
            pkg = ModuleType(root_pkg)
            pkg.__path__ = [str(pkg_dir)]
            pkg.__package__ = root_pkg
            sys.modules[root_pkg] = pkg
            loaded_names.append(root_pkg)
        current_name = root_pkg
        current_dir = pkg_dir
        for part in segments[:-1]:
            current_name = f"{current_name}.{part}"
            current_dir = current_dir / part
            if current_name not in sys.modules:
                sub = ModuleType(current_name)
                sub.__path__ = [str(current_dir)]
                sub.__package__ = current_name
                sys.modules[current_name] = sub
                loaded_names.append(current_name)
        full_name = f"{root_pkg}.{'.'.join(segments)}"
        sub_locations = [str(entry_file.parent)] if is_package else None
        loader = importlib.machinery.SourceFileLoader(full_name, str(entry_file))
        spec = importlib.util.spec_from_file_location(
            full_name, str(entry_file), loader=loader, submodule_search_locations=sub_locations
        )
        if spec is None or spec.loader is None:
            raise PluginLoadError(f"Could not construct module spec for {entry_file.name}.")
        module = importlib.util.module_from_spec(spec)
        sys.modules[full_name] = module
        loaded_names.append(full_name)
        spec.loader.exec_module(module)
        return module
    except PluginError:
        for name in reversed(loaded_names):
            sys.modules.pop(name, None)
        raise
    except Exception as error:
        for name in reversed(loaded_names):
            sys.modules.pop(name, None)
        raise PluginLoadError(f"Failed to import plugin {plugin_id!r}: {error}") from error


class PluginManager:
    """Discovers, validates, loads, and unloads VietSub Studio plugins."""

    def __init__(
        self,
        registry: ProviderRegistry,
        *,
        registries: Mapping[ProviderKind, ProviderRegistry] | None = None,
        allowed_permissions: Iterable[str] = DEFAULT_ALLOWED_PERMISSIONS,
        secret_resolver: SecretResolver | None = None,
        logger: LogCallback | None = None,
    ) -> None:
        self._default_registry = registry
        self._registries: dict[ProviderKind, ProviderRegistry] = dict(registries or {})
        self.allowed_permissions: frozenset[str] = frozenset(allowed_permissions)
        self._secret_resolver = secret_resolver
        self._logger = logger
        self._lock = threading.RLock()
        self._loaded: dict[str, LoadedPlugin] = {}

    def _registry_for(self, kind: ProviderKind) -> ProviderRegistry:
        return self._registries.get(kind, self._default_registry)

    def discover(self, directory: str | os.PathLike[str]) -> list[PluginDiscoveryItem]:
        """Inspect immediate subdirectories of ``directory`` for ``vietsub-plugin.json``."""
        root = Path(directory)
        if not root.is_dir():
            return []
        resolved_root = root.resolve()
        items: list[PluginDiscoveryItem] = []
        for entry in sorted(root.iterdir(), key=lambda p: p.name.casefold()):
            if entry.name.startswith((".", "_")) or not entry.is_dir():
                continue
            resolved_entry = entry.resolve()
            if not resolved_entry.is_relative_to(resolved_root):
                items.append(PluginDiscoveryItem(entry, error="Plugin directory escapes plugins root via symlink."))
                continue
            if not (entry / MANIFEST_FILENAME).is_file():
                continue
            try:
                manifest = load_manifest(entry)
                items.append(PluginDiscoveryItem(resolved_entry, manifest=manifest))
            except PluginManifestError as error:
                items.append(PluginDiscoveryItem(resolved_entry, error=str(error)))
        return items

    def _check_permissions(self, manifest: PluginManifest, allowed: frozenset[str]) -> frozenset[str]:
        denied = sorted(manifest.permissions - allowed)
        if denied:
            raise PluginPermissionError(
                f"Plugin {manifest.id!r} requests ungranted permission(s): {', '.join(denied)}."
            )
        return manifest.permissions

    def _rollback(self, specs: Iterable[ProviderSpec]) -> None:
        for spec in reversed(tuple(specs)):
            self._registry_for(spec.kind).unregister(spec.kind, spec.id)

    def load_plugin(
        self,
        plugin_dir: str | os.PathLike[str],
        *,
        allow_permissions: Iterable[str] | None = None,
        settings: Mapping[str, Any] | None = None,
    ) -> LoadedPlugin:
        """Validate, permission-check, import, and register one plugin directory."""
        folder = Path(plugin_dir)
        if not folder.is_dir():
            raise PluginManifestError(f"Plugin directory does not exist: {folder}")
        resolved_folder = folder.resolve()
        manifest = load_manifest(resolved_folder)
        effective_allowed = (
            self.allowed_permissions if allow_permissions is None else frozenset(allow_permissions)
        )
        granted = self._check_permissions(manifest, effective_allowed)
        segments, callable_name = _validate_entry_point(manifest.entry_point)

        with self._lock:
            if manifest.id in self._loaded:
                raise PluginLoadError(f"Plugin {manifest.id!r} is already loaded.")
            module = _import_plugin_module(manifest.id, resolved_folder, segments)
            entry_callable = getattr(module, callable_name, None)
            if not callable(entry_callable):
                raise PluginLoadError(
                    f"Plugin {manifest.id!r} entry_point {manifest.entry_point!r} is missing or not callable."
                )
            registered_specs: list[ProviderSpec] = []

            def _do_register(provider: Provider) -> None:
                target = self._registry_for(provider.spec.kind)
                target.register(provider)
                registered_specs.append(provider.spec)

            context = PluginContext(
                manifest,
                resolved_folder,
                granted_permissions=granted,
                register_callback=_do_register,
                settings=settings,
                secret_resolver=self._secret_resolver,
                logger=self._logger,
            )
            try:
                returned = entry_callable(context)
                if callable(returned):
                    context.on_unload(cast(TeardownCallback, returned))
                if not registered_specs:
                    raise PluginLoadError(
                        f"Plugin {manifest.id!r} did not register any providers."
                    )
            except PluginError:
                self._rollback(registered_specs)
                raise
            except Exception as error:
                self._rollback(registered_specs)
                raise PluginLoadError(f"Plugin {manifest.id!r} registration failed: {error}") from error

            record = LoadedPlugin(
                manifest=manifest,
                path=resolved_folder,
                granted_permissions=granted,
                providers=tuple(registered_specs),
                teardowns=context.teardown_hooks,
            )
            self._loaded[manifest.id] = record
            context.log(f"Loaded {len(record.providers)} provider(s): {', '.join(s.id for s in record.providers)}")
            return record

    def load_directory(
        self,
        directory: str | os.PathLike[str],
        *,
        enabled_ids: Collection[str] | None = None,
        allow_permissions: Iterable[str] | None = None,
        settings_by_plugin: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> PluginLoadReport:
        """Discover and load every eligible plugin in ``directory`` without crashing on one bad plugin."""
        loaded: list[LoadedPlugin] = []
        skipped: list[tuple[str, str]] = []
        errors: list[tuple[str, str]] = []
        for item in self.discover(directory):
            if not item.ok or item.manifest is None:
                errors.append((item.path.name, item.error or "Invalid manifest."))
                continue
            manifest = item.manifest
            if enabled_ids is not None:
                if manifest.id not in enabled_ids:
                    skipped.append((manifest.id, "disabled"))
                    continue
            elif not manifest.enabled_by_default:
                skipped.append((manifest.id, "disabled by default"))
                continue
            plugin_settings = (settings_by_plugin or {}).get(manifest.id)
            try:
                record = self.load_plugin(
                    item.path,
                    allow_permissions=allow_permissions,
                    settings=plugin_settings,
                )
                loaded.append(record)
            except PluginError as error:
                errors.append((manifest.id, str(error)))
        return PluginLoadReport(tuple(loaded), tuple(skipped), tuple(errors))

    def unload(self, plugin_id: str) -> bool:
        """Run teardown hooks and remove every provider registered by ``plugin_id``."""
        with self._lock:
            record = self._loaded.pop(plugin_id, None)
            if record is None:
                return False
            self._rollback(record.providers)
            for teardown in reversed(record.teardowns):
                try:
                    teardown()
                except Exception as error:  # noqa: BLE001 - third-party teardown must not abort unload cleanup
                    if self._logger is not None:
                        self._logger(f"[plugin:{plugin_id}] teardown error: {error}", "error")
            prefix = f"_vietsub_plugin_{plugin_id.replace('-', '_')}"
            for name in [mod for mod in sys.modules if mod == prefix or mod.startswith(prefix + ".")]:
                sys.modules.pop(name, None)
            return True

    def get(self, plugin_id: str) -> LoadedPlugin | None:
        with self._lock:
            return self._loaded.get(plugin_id)

    def list_loaded(self) -> tuple[LoadedPlugin, ...]:
        with self._lock:
            return tuple(self._loaded.values())

    def describe(self) -> list[dict[str, Any]]:
        return [record.to_dict() for record in self.list_loaded()]
