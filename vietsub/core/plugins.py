"""Plugin SDK for VietSub Studio: manifest validation, permission gates, and provider loading.

Third-party plugins live in their own folder with a ``vietsub-plugin.json`` manifest and a Python
entry point ``module:register``. The host controls which permissions a plugin may hold; a plugin
only receives a ``PluginContext`` scoped to its declared provider kinds and granted permissions,
and registers providers into the app's ``ProviderRegistry``.
"""
from __future__ import annotations

import hashlib
import importlib.abc
import importlib.machinery
import importlib.util
import json
import os
import re
import stat
import sys
import threading
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType, ModuleType
from typing import Any, Literal, cast, get_args
from urllib.parse import urlparse
from weakref import WeakKeyDictionary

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
_FILE_ATTRIBUTE_REPARSE_POINT = 0x400
_PLUGIN_NAMESPACE_PREFIX = "_vietsub_plugin_"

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


def _is_symlink_or_reparse(path: Path) -> bool:
    """Return True when ``path`` is a symlink, NTFS junction, or Windows reparse point."""
    try:
        if path.is_symlink():
            return True
        isjunction = getattr(os.path, "isjunction", None)
        if callable(isjunction) and bool(isjunction(path)):
            return True
        info = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(info.st_mode):
        return True
    attrs = int(getattr(info, "st_file_attributes", 0))
    return bool(attrs & _FILE_ATTRIBUTE_REPARSE_POINT)


def _assert_not_symlink_or_reparse(path: Path, *, label: str) -> None:
    if _is_symlink_or_reparse(path):
        raise PluginManifestError(f"{label} cannot be a symlink or reparse point: {path.name}.")


def load_manifest(path: str | os.PathLike[str]) -> PluginManifest:
    """Read and validate ``vietsub-plugin.json`` from a plugin directory or manifest file path."""
    target = Path(path)
    _assert_not_symlink_or_reparse(target, label="Plugin path")
    if target.is_dir():
        resolved_folder = target.resolve()
        manifest_path = target / MANIFEST_FILENAME
        _assert_not_symlink_or_reparse(manifest_path, label="Plugin manifest")
    else:
        _assert_not_symlink_or_reparse(target.parent, label="Plugin directory")
        resolved_folder = target.parent.resolve()
        manifest_path = target
    if not manifest_path.is_file():
        raise PluginManifestError(f"Missing plugin manifest: {manifest_path.name}.")
    resolved_manifest = manifest_path.resolve()
    if not resolved_manifest.is_relative_to(resolved_folder):
        raise PluginManifestError(f"Plugin manifest escapes plugin directory: {manifest_path.name}.")
    try:
        info = os.lstat(manifest_path)
        if not stat.S_ISREG(info.st_mode):
            raise PluginManifestError(f"Plugin manifest must be a regular file: {manifest_path.name}.")
        if info.st_size > MAX_MANIFEST_BYTES:
            raise PluginManifestError(f"Manifest exceeds {MAX_MANIFEST_BYTES} bytes.")
        raw_text = resolved_manifest.read_text(encoding="utf-8-sig")
    except OSError as error:
        raise PluginManifestError(f"Could not read plugin manifest: {error}") from error
    try:
        decoded: object = json.loads(raw_text)
    except ValueError as error:
        raise PluginManifestError(f"Invalid JSON in {manifest_path.name}: {error}") from error
    return parse_manifest(decoded)


def _make_secret_getter(secret_resolver: SecretResolver, plugin_id: str) -> Callable[[str], str]:
    """Bind secret lookup to one fixed ``plugin_id`` so a plugin cannot query another plugin's bucket."""
    def _get_secret(key: str) -> str:
        return secret_resolver(plugin_id, key)

    return _get_secret


def _freeze_setting_value(value: Any, *, _seen: set[int] | None = None) -> Any:
    """Recursively wrap ``Mapping`` containers in read-only ``MappingProxyType`` proxies."""
    if not isinstance(value, Mapping):
        return value
    seen: set[int] = set() if _seen is None else _seen
    obj_id = id(cast(object, value))
    if obj_id in seen:
        raise ValueError("Plugin settings cannot contain cyclic references.")
    seen.add(obj_id)
    try:
        mapping = cast(Mapping[Any, Any], value)
        return MappingProxyType({k: _freeze_setting_value(v, _seen=seen) for k, v in mapping.items()})
    finally:
        seen.remove(obj_id)


def _validate_provider_for_manifest(manifest: PluginManifest, provider: object) -> ProviderSpec:
    """Verify ``provider`` exposes a declared ``ProviderSpec`` and satisfies its runtime protocol."""
    spec = getattr(provider, "spec", None)
    if not isinstance(spec, ProviderSpec):
        raise TypeError("Provider must expose a ProviderSpec via its 'spec' attribute.")
    if spec.kind not in manifest.provider_kinds:
        raise PluginPermissionError(
            f"Plugin {manifest.id!r} tried to register {spec.kind!r} provider {spec.id!r}, "
            f"but its manifest only declares {list(manifest.provider_kinds)}."
        )
    expected_protocol = _PROTOCOL_BY_KIND[spec.kind]
    if not isinstance(provider, expected_protocol):
        raise TypeError(
            f"Plugin {manifest.id!r} provider {spec.id!r} ({spec.kind}) "
            f"must implement {expected_protocol.__name__}."
        )
    return spec


@dataclass
class _ContextState:
    manifest: PluginManifest
    plugin_dir: Path
    granted_permissions: frozenset[str]
    settings: Mapping[str, Any]
    register_callback: Callable[[Provider], None]
    secret_getter: Callable[[str], str] | None
    logger: LogCallback | None
    teardowns: list[TeardownCallback] = field(default_factory=list[TeardownCallback])
    registered: list[ProviderSpec] = field(default_factory=list[ProviderSpec])
    registration_open: bool = True


_CONTEXT_STATE_LOCK = threading.RLock()
_CONTEXT_STATE: WeakKeyDictionary[PluginContext, _ContextState] = WeakKeyDictionary()


def _context_state(context: PluginContext) -> _ContextState:
    with _CONTEXT_STATE_LOCK:
        state = _CONTEXT_STATE.get(context)
    if state is None:
        raise RuntimeError("PluginContext was not initialized.")
    return state


class PluginContext:
    """Scoped, read-only capability surface passed to a plugin's ``register(context)`` entry point."""

    __slots__ = ("__weakref__",)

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
        granted = frozenset(granted_permissions)
        secret_getter = (
            _make_secret_getter(secret_resolver, manifest.id)
            if "secrets" in granted and secret_resolver is not None
            else None
        )
        frozen_settings = cast(Mapping[str, Any], _freeze_setting_value(dict(settings or {})))
        state = _ContextState(
            manifest=manifest,
            plugin_dir=plugin_dir,
            granted_permissions=granted,
            settings=frozen_settings,
            register_callback=register_callback,
            secret_getter=secret_getter,
            logger=logger,
        )
        with _CONTEXT_STATE_LOCK:
            _CONTEXT_STATE[self] = state

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError(f"PluginContext is read-only; cannot set {name!r}.")

    def __delattr__(self, name: str) -> None:
        raise AttributeError(f"PluginContext is read-only; cannot delete {name!r}.")

    @property
    def _secret_getter(self) -> Callable[[str], str] | None:
        return _context_state(self).secret_getter

    @property
    def manifest(self) -> PluginManifest:
        return _context_state(self).manifest

    @property
    def plugin_dir(self) -> Path:
        return _context_state(self).plugin_dir

    @property
    def granted_permissions(self) -> frozenset[str]:
        return _context_state(self).granted_permissions

    @property
    def settings(self) -> Mapping[str, Any]:
        return _context_state(self).settings

    def close_registration(self) -> None:
        """Irreversibly lock provider registration once the load phase finishes or rolls back."""
        _context_state(self).registration_open = False

    def has_permission(self, permission: str) -> bool:
        return permission in _context_state(self).granted_permissions

    def require_permission(self, permission: str) -> None:
        if permission not in PERMISSIONS:
            raise PluginPermissionError(f"Unknown permission {permission!r}.")
        state = _context_state(self)
        if permission not in state.granted_permissions:
            raise PluginPermissionError(
                f"Plugin {state.manifest.id!r} lacks permission {permission!r}."
            )

    def get_secret(self, key: str) -> str:
        """Read a host-provided secret scoped to this plugin; requires the ``secrets`` permission."""
        self.require_permission("secrets")
        if not isinstance(cast(object, key), str):
            raise TypeError("Secret key must be a string.")
        cleaned = key.strip()
        if not cleaned:
            raise ValueError("Secret key must be a non-empty string.")
        getter = _context_state(self).secret_getter
        if getter is None:
            return ""
        return getter(cleaned)

    def log(self, message: str, level: str = "info") -> None:
        state = _context_state(self)
        if state.logger is not None:
            state.logger(f"[plugin:{state.manifest.id}] {message}", level)

    def on_unload(self, callback: TeardownCallback) -> None:
        """Register a cleanup hook invoked when this plugin is unloaded."""
        state = _context_state(self)
        if not state.registration_open:
            raise PluginLoadError(
                f"Plugin {state.manifest.id!r} cannot register unload hooks after loading has finished."
            )
        if not callable(callback):
            raise TypeError("on_unload callback must be callable.")
        state.teardowns.append(callback)

    def register_provider(self, provider: Provider) -> ProviderSpec:
        """Validate kind declaration and protocol conformance, then register ``provider``."""
        state = _context_state(self)
        if not state.registration_open:
            raise PluginLoadError(
                f"Plugin {state.manifest.id!r} cannot register providers after loading has finished."
            )
        spec = _validate_provider_for_manifest(state.manifest, provider)
        state.register_callback(provider)
        state.registered.append(spec)
        return spec

    @property
    def registered_specs(self) -> tuple[ProviderSpec, ...]:
        return tuple(_context_state(self).registered)

    @property
    def teardown_hooks(self) -> tuple[TeardownCallback, ...]:
        return tuple(_context_state(self).teardowns)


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


_PLUGIN_IMPORT_LOCK = threading.RLock()
_PLUGIN_ROOTS: dict[str, Path] = {}


def _plugin_namespace(plugin_id: str) -> str:
    """Build a collision-free synthetic root package name for ``plugin_id``."""
    safe_id = plugin_id.replace("-", "_")
    digest = hashlib.sha256(plugin_id.encode("utf-8")).hexdigest()[:8]
    return f"{_PLUGIN_NAMESPACE_PREFIX}{safe_id}_{digest}"


def _assert_contained_entry(path: Path, root: Path, *, label: str) -> Path:
    if _is_symlink_or_reparse(path):
        raise PluginLoadError(f"{label} cannot be a symlink or reparse point: {path.name}.")
    resolved = path.resolve()
    if not resolved.is_relative_to(root):
        raise PluginLoadError(f"{label} escapes plugin directory: {path.name}.")
    return resolved


def _resolve_submodule_target(
    plugin_root: Path,
    segments: tuple[str, ...],
) -> tuple[Path, Literal["module", "package", "namespace"]] | None:
    current = plugin_root
    for part in segments[:-1]:
        current = current / part
        if _is_symlink_or_reparse(current):
            raise PluginLoadError(f"Plugin submodule path cannot use a symlink or reparse point: {part!r}.")
        if not current.is_dir():
            return None
        if not current.resolve().is_relative_to(plugin_root):
            raise PluginLoadError(f"Plugin submodule path escapes plugin directory: {part!r}.")
    leaf = segments[-1]
    pkg_dir = current / leaf
    pkg_init = pkg_dir / "__init__.py"
    mod_file = current / f"{leaf}.py"
    if _is_symlink_or_reparse(pkg_dir):
        raise PluginLoadError(f"Plugin submodule directory cannot be a symlink or reparse point: {leaf!r}.")
    if _is_symlink_or_reparse(pkg_init):
        raise PluginLoadError(f"Plugin submodule file cannot be a symlink or reparse point: {pkg_init.name}.")
    if _is_symlink_or_reparse(mod_file):
        raise PluginLoadError(f"Plugin submodule file cannot be a symlink or reparse point: {mod_file.name}.")
    if pkg_dir.is_dir():
        resolved_dir = _assert_contained_entry(pkg_dir, plugin_root, label="Plugin submodule directory")
        if pkg_init.is_file():
            resolved_init = _assert_contained_entry(pkg_init, plugin_root, label="Plugin submodule")
            return resolved_init, "package"
        return resolved_dir, "namespace"
    if mod_file.is_file():
        resolved_mod = _assert_contained_entry(mod_file, plugin_root, label="Plugin submodule")
        return resolved_mod, "module"
    return None


class _PluginSubmoduleFinder(importlib.abc.MetaPathFinder):
    """Contain relative submodule imports under ``_vietsub_plugin_*`` inside each plugin directory."""

    def find_spec(
        self,
        fullname: str,
        path: Sequence[str] | None,
        target: ModuleType | None = None,
    ) -> importlib.machinery.ModuleSpec | None:
        del target
        if not fullname.startswith(_PLUGIN_NAMESPACE_PREFIX):
            return None
        root_pkg, sep, remainder = fullname.partition(".")
        with _PLUGIN_IMPORT_LOCK:
            plugin_root = _PLUGIN_ROOTS.get(root_pkg)
        if plugin_root is None or not sep or not remainder:
            return None
        segments = tuple(remainder.split("."))
        if any(not _MODULE_SEGMENT.match(segment) for segment in segments):
            raise PluginLoadError(f"Invalid plugin submodule name: {fullname!r}.")
        if path:
            for entry in path:
                entry_path = Path(entry)
                if _is_symlink_or_reparse(entry_path) or not entry_path.resolve().is_relative_to(plugin_root):
                    raise PluginLoadError(f"Plugin module search path escapes plugin directory: {entry!r}.")
        located = _resolve_submodule_target(plugin_root, segments)
        if located is None:
            return None
        resolved_target, kind = located
        if kind == "namespace":
            spec = importlib.machinery.ModuleSpec(fullname, loader=None, is_package=True)
            spec.submodule_search_locations = []
            return spec
        is_package = kind == "package"
        loader = importlib.machinery.SourceFileLoader(fullname, str(resolved_target))
        return importlib.util.spec_from_file_location(
            fullname,
            str(resolved_target),
            loader=loader,
            submodule_search_locations=[] if is_package else None,
        )


_PLUGIN_FINDER = _PluginSubmoduleFinder()


def _ensure_plugin_finder() -> None:
    with _PLUGIN_IMPORT_LOCK:
        if _PLUGIN_FINDER not in sys.meta_path:
            sys.meta_path.insert(0, _PLUGIN_FINDER)


def _purge_plugin_modules(root_pkg: str) -> None:
    """Remove ``root_pkg``, every loaded submodule beneath it, and its finder registration."""
    with _PLUGIN_IMPORT_LOCK:
        _PLUGIN_ROOTS.pop(root_pkg, None)
    prefix = root_pkg + "."
    for name in [mod for mod in list(sys.modules) if mod == root_pkg or mod.startswith(prefix)]:
        sys.modules.pop(name, None)


def _resolve_entry_file(plugin_dir: Path, segments: tuple[str, ...]) -> tuple[Path, bool]:
    """Locate the Python file for ``segments`` inside ``plugin_dir``, blocking path escape."""
    if _is_symlink_or_reparse(plugin_dir):
        raise PluginLoadError(f"Plugin directory cannot be a symlink or reparse point: {plugin_dir.name}.")
    root = plugin_dir.resolve()
    located = _resolve_submodule_target(root, segments)
    if located is None or located[1] == "namespace":
        raise PluginLoadError(f"Plugin entry module '{'.'.join(segments)}' not found inside {plugin_dir.name}.")
    resolved, kind = located
    return resolved, kind == "package"


def _import_plugin_module(plugin_id: str, plugin_dir: Path, segments: tuple[str, ...]) -> ModuleType:
    """Import the plugin's module under a private namespace without mutating ``sys.path``."""
    entry_file, is_package = _resolve_entry_file(plugin_dir, segments)
    root_pkg = _plugin_namespace(plugin_id)
    pkg_dir = plugin_dir.resolve()
    _ensure_plugin_finder()
    with _PLUGIN_IMPORT_LOCK:
        _PLUGIN_ROOTS[root_pkg] = pkg_dir
    try:
        # Ensure parent synthetic packages exist so relative imports inside the plugin work
        # while delegating all submodule resolution through _PluginSubmoduleFinder.
        if root_pkg not in sys.modules:
            pkg = ModuleType(root_pkg)
            pkg.__path__ = []
            pkg.__package__ = root_pkg
            sys.modules[root_pkg] = pkg
        current_name = root_pkg
        for part in segments[:-1]:
            current_name = f"{current_name}.{part}"
            if current_name not in sys.modules:
                sub = ModuleType(current_name)
                sub.__path__ = []
                sub.__package__ = current_name
                sys.modules[current_name] = sub
        full_name = f"{root_pkg}.{'.'.join(segments)}"
        sub_locations: list[str] | None = [] if is_package else None
        loader = importlib.machinery.SourceFileLoader(full_name, str(entry_file))
        spec = importlib.util.spec_from_file_location(
            full_name, str(entry_file), loader=loader, submodule_search_locations=sub_locations
        )
        if spec is None or spec.loader is None:
            raise PluginLoadError(f"Could not construct module spec for {entry_file.name}.")
        module = importlib.util.module_from_spec(spec)
        sys.modules[full_name] = module
        spec.loader.exec_module(module)
        return module
    except PluginError:
        _purge_plugin_modules(root_pkg)
        raise
    except Exception as error:
        _purge_plugin_modules(root_pkg)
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
        if _is_symlink_or_reparse(root):
            return [PluginDiscoveryItem(root, error="Plugins root cannot be a symlink or reparse point.")]
        if not root.is_dir():
            return []
        resolved_root = root.resolve()
        items: list[PluginDiscoveryItem] = []
        for entry in sorted(root.iterdir(), key=lambda p: p.name.casefold()):
            if entry.name.startswith((".", "_")):
                continue
            if _is_symlink_or_reparse(entry):
                items.append(
                    PluginDiscoveryItem(entry, error="Plugin directory cannot be a symlink or reparse point.")
                )
                continue
            if not entry.is_dir():
                continue
            resolved_entry = entry.resolve()
            if not resolved_entry.is_relative_to(resolved_root):
                items.append(PluginDiscoveryItem(entry, error="Plugin directory escapes plugins root via symlink."))
                continue
            manifest_path = entry / MANIFEST_FILENAME
            if _is_symlink_or_reparse(manifest_path):
                items.append(
                    PluginDiscoveryItem(resolved_entry, error="Plugin manifest cannot be a symlink or reparse point.")
                )
                continue
            if not manifest_path.is_file():
                continue
            if not manifest_path.resolve().is_relative_to(resolved_entry):
                items.append(
                    PluginDiscoveryItem(resolved_entry, error="Plugin manifest escapes plugin directory.")
                )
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

    def _run_teardowns(self, plugin_id: str, teardowns: Iterable[TeardownCallback]) -> None:
        for teardown in reversed(tuple(teardowns)):
            try:
                teardown()
            except Exception as error:  # noqa: BLE001 - third-party teardown must not abort cleanup
                if self._logger is not None:
                    self._logger(f"[plugin:{plugin_id}] teardown error: {error}", "error")

    def load_plugin(
        self,
        plugin_dir: str | os.PathLike[str],
        *,
        allow_permissions: Iterable[str] | None = None,
        settings: Mapping[str, Any] | None = None,
    ) -> LoadedPlugin:
        """Validate, permission-check, import, and register one plugin directory."""
        folder = Path(plugin_dir)
        _assert_not_symlink_or_reparse(folder, label="Plugin directory")
        if not folder.is_dir():
            raise PluginManifestError(f"Plugin directory does not exist: {folder}")
        manifest = load_manifest(folder)
        resolved_folder = folder.resolve()
        effective_allowed = (
            self.allowed_permissions if allow_permissions is None else frozenset(allow_permissions)
        )
        granted = self._check_permissions(manifest, effective_allowed)
        segments, callable_name = _validate_entry_point(manifest.entry_point)

        with self._lock:
            if manifest.id in self._loaded:
                raise PluginLoadError(f"Plugin {manifest.id!r} is already loaded.")
            root_pkg = _plugin_namespace(manifest.id)
            registered_specs: list[ProviderSpec] = []
            context: PluginContext | None = None
            registration_open = True
            succeeded = False
            try:
                module = _import_plugin_module(manifest.id, resolved_folder, segments)
                entry_callable = getattr(module, callable_name, None)
                if not callable(entry_callable):
                    raise PluginLoadError(
                        f"Plugin {manifest.id!r} entry_point {manifest.entry_point!r} is missing or not callable."
                    )

                def _do_register(provider: Provider) -> None:
                    if not registration_open:
                        raise PluginLoadError(
                            f"Plugin {manifest.id!r} cannot register providers after loading has finished."
                        )
                    spec = _validate_provider_for_manifest(manifest, provider)
                    target = self._registry_for(spec.kind)
                    target.register(provider)
                    registered_specs.append(spec)

                context = PluginContext(
                    manifest,
                    resolved_folder,
                    granted_permissions=granted,
                    register_callback=_do_register,
                    settings=settings,
                    secret_resolver=self._secret_resolver if "secrets" in granted else None,
                    logger=self._logger,
                )
                returned = entry_callable(context)
                if callable(returned):
                    context.on_unload(cast(TeardownCallback, returned))
                if not registered_specs:
                    raise PluginLoadError(
                        f"Plugin {manifest.id!r} did not register any providers."
                    )
                record = LoadedPlugin(
                    manifest=manifest,
                    path=resolved_folder,
                    granted_permissions=granted,
                    providers=tuple(registered_specs),
                    teardowns=context.teardown_hooks,
                )
                self._loaded[manifest.id] = record
                succeeded = True
                context.log(f"Loaded {len(record.providers)} provider(s): {', '.join(s.id for s in record.providers)}")
                return record
            except PluginError:
                raise
            except Exception as error:
                raise PluginLoadError(f"Plugin {manifest.id!r} registration failed: {error}") from error
            finally:
                registration_open = False
                if context is not None:
                    context.close_registration()
                if not succeeded:
                    self._rollback(registered_specs)
                    if context is not None:
                        self._run_teardowns(manifest.id, context.teardown_hooks)
                    _purge_plugin_modules(root_pkg)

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
            self._run_teardowns(plugin_id, record.teardowns)
            _purge_plugin_modules(_plugin_namespace(plugin_id))
            return True

    def get(self, plugin_id: str) -> LoadedPlugin | None:
        with self._lock:
            return self._loaded.get(plugin_id)

    def list_loaded(self) -> tuple[LoadedPlugin, ...]:
        with self._lock:
            return tuple(self._loaded.values())

    def describe(self) -> list[dict[str, Any]]:
        return [record.to_dict() for record in self.list_loaded()]
