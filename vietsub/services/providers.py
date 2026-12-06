"""The providers built into VietSub Studio: VideOCR, Gemini Notebook and three chat-completions APIs."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from vietsub.core.context import HOST as host
from vietsub.core.providers import ProviderRegistry, ProviderSpec
from vietsub.core.ratelimit import RateLimit

VIDEOCR = ProviderSpec(kind="ocr", id="videocr", label="VideOCR", capabilities=frozenset({"hard_subtitles", "gpu"}))
NOTEBOOK = ProviderSpec(kind="translation", id="notebook", label="Gemini Notebook", capabilities=frozenset({"browser"}))
# Paid DeepSeek and OpenRouter models have no per-minute limit for one user (DeepSeek allows
# 500 requests in flight per account; OpenRouter only rejects very large bursts). Four at a
# time translates a long video about four times faster and is nowhere near a burst.
DEEPSEEK = ProviderSpec(
    kind="translation", id="deepseek", label="DeepSeek API", capabilities=frozenset({"chat_completions"}),
    rate_limit=RateLimit(4),
    defaults={"base_url": "https://api.deepseek.com", "model": "deepseek-v4-pro", "requires_key": True},
)
OPENROUTER = ProviderSpec(
    kind="translation", id="openrouter", label="OpenRouter", capabilities=frozenset({"chat_completions"}),
    rate_limit=RateLimit(4),
    defaults={"base_url": "https://openrouter.ai/api/v1", "model": "deepseek/deepseek-chat", "requires_key": True},
)
CUSTOM = ProviderSpec(
    kind="translation", id="custom", label="API OpenAI-compatible khác", capabilities=frozenset({"chat_completions"}),
    rate_limit=RateLimit(2),
    defaults={"base_url": "", "model": "", "requires_key": False},
)
# OpenRouter caps every ":free" model at 20 requests per minute.
OPENROUTER_FREE_LIMIT = RateLimit(2, 20)
# A model server on this machine (Ollama, LM Studio...) usually answers one request at a time.
LOCAL_SERVER_LIMIT = RateLimit(1)
LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


@dataclass(frozen=True)
class VideocrOcr:
    spec: ProviderSpec = VIDEOCR

    def recognize(self, video_path: str, *, ocr_lang: str, output_srt: str, crop_coords: Any,
                  use_saved_crop: bool, video_resolution: Any) -> str:
        return host.run_videocr(video_path, ocr_lang=ocr_lang, output_srt=output_srt, crop_coords=crop_coords,
                                use_saved_crop=use_saved_crop, video_resolution=video_resolution)


@dataclass(frozen=True)
class NotebookTranslation:
    spec: ProviderSpec = NOTEBOOK

    def translate_srt(self, srt_path: str, config: Mapping[str, Any], *, output_srt: str, source_lang: str) -> str:
        options: dict[str, Any] = {
            "output_srt": output_srt,
            "translation_instructions": config["translation_instructions"],
            "source_lang": source_lang,
        }
        if config.get("glossary_hash"):
            options["glossary"] = config.get("glossary")
        return host.translate_srt_via_gemini_edge(srt_path, config.get("notebook_url", ""), **options)


@dataclass(frozen=True)
class ChatCompletionsTranslation:
    spec: ProviderSpec

    def translate_srt(self, srt_path: str, config: Mapping[str, Any], *, output_srt: str, source_lang: str) -> str:
        return host.translate_srt_via_api(srt_path, config, output_srt=output_srt, source_lang=source_lang)


def register_builtin(registry: ProviderRegistry) -> ProviderRegistry:
    registry.register(VideocrOcr())
    registry.register(NotebookTranslation())
    for spec in (DEEPSEEK, OPENROUTER, CUSTOM):
        registry.register(ChatCompletionsTranslation(spec))
    return registry


def translation_presets(registry: ProviderRegistry) -> dict[str, dict[str, Any]]:
    """Label, default base URL and model, and whether a key is needed, of each API provider (shown in Settings)."""
    return {
        spec.id: {"label": spec.label, **spec.defaults}
        for spec in registry.specs("translation")
        if "chat_completions" in spec.capabilities
    }


def translation_rate_limit(spec: ProviderSpec, base_url: str, model: str) -> RateLimit:
    """The limit one job uses for this provider, base URL and model."""
    if (urlparse(base_url).hostname or "").lower() in LOCAL_HOSTS:
        return LOCAL_SERVER_LIMIT
    if spec.id == "openrouter" and model.endswith(":free"):
        return OPENROUTER_FREE_LIMIT
    return spec.rate_limit
