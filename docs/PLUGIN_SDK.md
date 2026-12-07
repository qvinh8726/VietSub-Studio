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
  "enabled_by_default": true
}
```

### Required fields
- `id`: lowercase slug (`^[a-z][a-z0-9_-]{1,47}$`).
- `name`: display label (1–80 chars).
- `version`: semver `X.Y.Z` (optional pre-release suffix).
- `api_version`: must be `1` (`vietsub.plugins.SDK_API_VERSION`).
- `entry_point`: `module:callable` inside the plugin directory (for example `plugin:register` or `pkg.entry:register`).
- `provider_kinds`: non-empty list from `["source", "ocr", "asr", "translation", "tts", "publish"]`. A plugin can **only** register providers whose `spec.kind` is declared here.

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
