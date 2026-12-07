"""Sample third-party translation plugin for VietSub Studio v3.

Demonstrates how to declare a ``ProviderSpec``, implement ``TranslationProvider``,
check permissions through ``PluginContext``, and write a validated SRT atomically.
"""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from vietsub.core import srt_utils
from vietsub.plugins import PluginContext, ProviderSpec, RateLimit


class SampleEchoTranslationProvider:
    """Offline demo translator that prefixes every subtitle cue with a configurable tag."""

    def __init__(self, context: PluginContext) -> None:
        self._context = context
        prefix = context.settings.get("prefix", "[VI]")
        self._prefix = str(prefix).strip() if isinstance(prefix, str) and prefix.strip() else "[VI]"
        self.spec = ProviderSpec(
            kind="translation",
            id="sample_echo",
            label="Sample Echo Translator",
            capabilities=frozenset({"offline", "sample"}),
            rate_limit=RateLimit(1),
            defaults={"prefix": self._prefix},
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
        raw_text = Path(srt_path).read_text(encoding="utf-8-sig")
        cues = srt_utils.parse_srt_text(raw_text)
        prefix = str(config.get("prefix") or self._prefix)
        translated = [
            {
                "index": cue["index"],
                "start_ms": cue["start_ms"],
                "end_ms": cue["end_ms"],
                "text": f"{prefix} {cue['text']}",
            }
            for cue in cues
        ]
        srt_utils.write_srt_atomic(Path(output_srt), translated, backup=False)
        self._context.log(f"Translated {len(translated)} cue(s) from {source_lang} into {Path(output_srt).name}.")
        return str(output_srt)


def register(context: PluginContext) -> None:
    """Plugin entry point called by ``PluginManager.load_plugin``."""
    context.register_provider(SampleEchoTranslationProvider(context))
