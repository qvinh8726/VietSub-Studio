"""Application wiring of the speech providers: which exist, how each is built and with which credentials.

TTS providers are built for each task (they carry its cancel token, progress and key), so
they are registered as factories in their own ``ProviderRegistry`` when this module loads:
the Auto Edit option schema needs their ids before the app starts. Credential values stay
in memory. The caller decrypts the key of the provider it uses and passes it in
``config["_tts_credentials"]``, a copy of the settings that is never saved. Nothing imports
optional providers until called.
"""
import os

from vietsub.core.providers import (
    Factory,
    ProviderFactory,
    ProviderRegistry,
    ProviderSpec,
)
from vietsub.services.tts import azure_speech, elevenlabs

CREDENTIALS = "_tts_credentials"
TTS_PROVIDERS = ProviderRegistry()


def _capcut(*, config, cancel, progress, **_):
    from .capcut_tts import CapCutClient
    headers = {}
    # Read only explicit operator credentials, never browser/CapCut databases.
    cookie = os.environ.get("VIETSUB_CAPCUT_COOKIE", "")
    bearer = os.environ.get("VIETSUB_CAPCUT_BEARER", "")
    if cookie:
        headers["Cookie"] = cookie
    if bearer:
        headers["Authorization"] = bearer if bearer.lower().startswith("bearer ") else "Bearer " + bearer
    signer = None
    if config.get("editor_capcut_compat", True) is True:
        from .compat_signer import experimental_payload_signer
        signer = experimental_payload_signer
    return CapCutClient(payload_signer=signer, headers=headers, cancel=cancel, progress=progress)


def _edge(*, runtime_python, cancel, **_):
    from .tts import EdgeProvider
    return EdgeProvider(runtime_python=runtime_python, cancel=cancel)


def _elevenlabs(*, config, credential, cancel, progress, **_):
    from vietsub.services.tts import settings
    return elevenlabs.ElevenLabsProvider(api_key=credential, model=settings.elevenlabs_model(config),
                                         language=settings.elevenlabs_language(config), cancel=cancel, progress=progress)


def _azure(*, config, credential, cancel, progress, **_):
    from vietsub.services.tts import settings
    return azure_speech.AzureSpeechProvider(api_key=credential, region=settings.azure_region(config),
                                            cancel=cancel, progress=progress)


def _spec(provider, label, *, official, requires_key, workers, max_workers, setting):
    return ProviderSpec(kind="tts", id=provider, label=label, capabilities=frozenset({"official"} if official else ()),
                        defaults={"requires_key": requires_key, "workers": workers, "max_workers": max_workers,
                                  "workers_setting": setting})


for _spec_value, _build in (
    (_spec("capcut_internal", "CapCut", official=False, requires_key=False, workers=3, max_workers=6,
           setting="editor_tts_capcut_workers"), _capcut),
    (_spec("edge_tts", "Edge TTS", official=False, requires_key=False, workers=5, max_workers=8,
           setting="editor_tts_edge_workers"), _edge),
    (_spec(elevenlabs.PROVIDER, elevenlabs.LABEL, official=True, requires_key=True, workers=elevenlabs.DEFAULT_WORKERS,
           max_workers=elevenlabs.MAX_WORKERS, setting="editor_tts_elevenlabs_workers"), _elevenlabs),
    (_spec(azure_speech.PROVIDER, azure_speech.LABEL, official=True, requires_key=True,
           workers=azure_speech.DEFAULT_WORKERS, max_workers=azure_speech.MAX_WORKERS,
           setting="editor_tts_azure_workers"), _azure),
):
    TTS_PROVIDERS.register(Factory(_spec_value, _build))


def tts_names():
    return TTS_PROVIDERS.ids("tts")


def tts_spec(provider):
    return TTS_PROVIDERS.spec("tts", provider)


def requires_key(spec):
    return spec.defaults.get("requires_key") is True


def max_workers(spec):
    value = spec.defaults.get("max_workers", 2)
    return value if type(value) is int and value >= 1 else 2


def configured_workers(spec, config):
    """The provider's worker setting (1..max_workers); a bad setting is refused, never clamped."""
    maximum = max_workers(spec)
    default_workers = spec.defaults.get("workers", 1)
    if type(default_workers) is not int or not 1 <= default_workers <= maximum:
        default_workers = 1
    key = spec.defaults.get("workers_setting")
    if not key:
        return default_workers
    value = config.get(key, default_workers)
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f"{key} phải là số nguyên từ 1 đến {maximum}.")
    return value


def describe(spec):
    return {"name": spec.id, "label": spec.label, "official": "official" in spec.capabilities, "local": False,
            "requires_key": requires_key(spec), "max_workers": max_workers(spec)}


def describe_all():
    return [describe(spec) for spec in TTS_PROVIDERS.specs("tts")]


def create(provider, **options):
    return TTS_PROVIDERS.get("tts", provider, ProviderFactory).create(**options)


def service(ffmpeg, ffprobe, cache_dir, *, runtime_python=None, cancel=None, progress=None, config=None):
    from .tts import TTSService
    value = TTSService(ffmpeg or "", ffprobe or "", cache_dir, runtime_python=runtime_python or None, cancel=cancel, progress=progress)
    config = config or {}
    # Deployment-only tuning; never accept arbitrary worker counts from a cue.
    for spec in TTS_PROVIDERS.specs("tts"):
        value.workers[spec.id] = configured_workers(spec, config)
    batch = config.get("editor_tts_batch_size", 25)
    if type(batch) is not int or not 1 <= batch <= 30:
        raise ValueError("editor_tts_batch_size phải là số nguyên từ 1 đến 30.")
    value.batch_size = batch
    credentials = config.get(CREDENTIALS) or {}
    for name in tts_names():
        value.register(name, create(name, config=config, credential=credentials.get(name, ""),
                                    runtime_python=runtime_python or None, cancel=cancel, progress=progress))
    return value
