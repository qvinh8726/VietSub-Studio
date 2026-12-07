# VietSub Studio Plugin SDK (v3, API v1)

VietSub Studio v3 exposes a manifest-and-permission Plugin SDK built directly on `vietsub.core.providers.ProviderRegistry`. Third-party packages can add custom providers for `translation`, `ocr`, `asr`, `tts`, `source`, or `publish` without modifying core application files.

## Directory Layout

Install each plugin in its own subdirectory under `<CONFIG_DIR>/plugins/<plugin-id>/` (or load any folder explicitly with `PluginManager`):

```text
<CONFIG_DIR>/plugins/
└── my_translator/
    ├── vietsub-plugin.json
    └── plugin.py
```

Plugins are imported under a private synthetic namespace (`_vietsub_plugin_<id>.*`) without mutating `sys.path`, and entry-point resolution blocks symlinks or paths that escape the plugin folder.

## Manifest (`vietsub-plugin.json`)

```json
{
  "id": "my_translator",
  "name": "My Translator",
  "version": "1.0.0",
  "api_version": 1,
  "entry_point": "plugin:register",
  "provider_kinds": ["translation"],
  "permissions": ["filesystem_read", "filesystem_write", "network"],
  "description": "Short description of what this plugin provides.",
  "author": "Your Name",
  "homepage": "https://example.com/my-translator",
  "min_app_version": "3.0.0",
  "enabled_by_default": true
}
```

### Manifest fields

| Field | Type | Required | Validation / Notes |
|---|---|---|---|
| `id` | `string` | Yes | Lowercase slug matching `^[a-z][a-z0-9_-]{1,47}$` |
| `name` | `string` | Yes | Display label (1–80 non-blank characters) |
| `version` | `string` | Yes | SemVer `X.Y.Z` (optional pre-release suffix) |
| `api_version` | `integer` | Yes | Must equal `1` (`vietsub.plugins.SDK_API_VERSION`) |
| `entry_point` | `string` | Yes | `module:callable` inside the plugin directory (e.g. `plugin:register`, `pkg.entry:register`) |
| `provider_kinds` | `string[]` | Yes | Non-empty subset of `["source", "ocr", "asr", "translation", "tts", "publish"]`; a plugin can only register declared kinds |
| `permissions` | `string[]` | No | Declared host permissions (default `[]`; unknown names are rejected) |
| `description` | `string` | No | Short summary (max 500 characters) |
| `author` | `string` | No | Author or publisher name (max 120 characters) |
| `homepage` | `string` | No | `https://` URL (max 300 characters) |
| `min_app_version` | `string` | No | Optional minimum VietSub Studio version string (max 32 characters, e.g. `"3.0.0"`) |
| `enabled_by_default` | `boolean` | No | Whether `load_directory()` loads the plugin when `enabled_ids` is not supplied (default `true`) |

Unknown fields in `vietsub-plugin.json` are rejected.

### Security Model (*Trust-on-Install*)

Third-party plugins execute **in-process** as Python code inside the VietSub Studio host process — there is no OS-level, container, or VM sandbox restricting imported Python modules. Consequently, the Plugin SDK follows a **trust-on-install** boundary: **only install plugins from trusted authors after reviewing their source code**.

Within that trust-on-install boundary, the host enforces manifest validation, private synthetic module namespaces (`_vietsub_plugin_<id>.*`, without mutating `sys.path`), symlink/path-escape rejection during discovery and entry-point resolution, provider protocol & kind checks on `ProviderRegistry`, atomic provider rollback on registration failure, and **cooperative permission gates** on `PluginContext` (including scoping `context.get_secret()` to the plugin's own DPAPI-protected `plugin_secrets_protected[plugin_id]` bucket). Because Python code runs in-process, permission declarations are an explicit policy and audit contract rather than a hard sandbox against malicious code.

### Permissions
Every elevated capability must be declared in `permissions` **and** allowed by the host policy:

| Permission | Purpose | Granted by default? |
|---|---|---|
| `filesystem_read` | Read media/SRT input files passed by the host | Yes |
| `filesystem_write` | Write SRT/audio output files requested by the host | Yes |
| `network` | Outbound network calls (external APIs) | No (explicit grant required) |
| `subprocess` | Spawn local CLI workers/binaries | No (explicit grant required) |
| `secrets` | Call `context.get_secret(key)` for this plugin's own secret bucket | No (explicit grant required) |

## Implementing a Provider

Import public SDK symbols from `vietsub.plugins`:

```python
from collections.abc import Mapping
from typing import Any
from vietsub.plugins import PluginContext, ProviderSpec, RateLimit


class MyTranslator:
    def __init__(self, context: PluginContext) -> None:
        self._context = context
        self.spec = ProviderSpec(
            kind="translation",
            id="my_translator",
            label="My Translator",
            capabilities=frozenset({"offline"}),
            rate_limit=RateLimit(2),
        )

    def translate_srt(
        self,
        srt_path: str,
        config: Mapping[str, Any],
        *,
        output_srt: str,
        source_lang: str,
    ) -> str:
        self._context.require_permission("filesystem_read")
        self._context.require_permission("filesystem_write")
        ...
        return output_srt


def register(context: PluginContext) -> None:
    context.register_provider(MyTranslator(context))
    context.on_unload(lambda: context.log("Unloading plugin"))
```

### Protocol summary by kind
- `translation`: implement `TranslationProvider` (`spec` + `translate_srt(srt_path, config, *, output_srt, source_lang) -> str`).
- `ocr`: implement `OcrProvider` (`spec` + `recognize(video_path, *, ocr_lang, output_srt, crop_coords, use_saved_crop, video_resolution) -> str`).
- `asr` / `tts`: register a `Factory(ProviderSpec(...), build_fn)` (`ProviderFactory`) so the host builds one engine instance per task with that task's cancel token, progress callback, and settings.
- `source` / `publish`: expose `spec: ProviderSpec` (`Provider`).

If `register(context)` raises an error after registering some providers, `PluginManager` atomically rolls back all providers already registered by that plugin.

## Sample Plugin & CLI Verification

A complete working sample plugin lives in [`docs/examples/plugins/sample_echo_translator/`](examples/plugins/sample_echo_translator/plugin.py).

Validate or dry-run load a plugin from the command line:

```powershell
python automate.py plugins inspect docs/examples/plugins/sample_echo_translator --load
python automate.py plugins list --dir docs/examples/plugins
python automate.py plugins providers --json
```
