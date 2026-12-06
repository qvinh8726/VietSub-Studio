"""Application wiring of the speech providers: which exist, how each is built and with which credentials.

Credential values stay in memory. The caller decrypts the key of the provider it uses and
passes it in ``config["_tts_credentials"]``, a copy of the settings that is never saved.
Nothing imports optional providers until called.
"""
import os

from vietsub.core.providers import ProviderRegistry, ProviderSpec
from vietsub.services.tts import azure_speech, elevenlabs

CREDENTIALS = "_tts_credentials"
TTS_PROVIDERS = ProviderRegistry("TTS")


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


for _spec, _factory in (
    (ProviderSpec("capcut_internal", "CapCut", official=False, local=False, requires_key=False,
                  default_workers=3, max_workers=6, workers_setting="editor_tts_capcut_workers"), _capcut),
    (ProviderSpec("edge_tts", "Edge TTS", official=False, local=False, requires_key=False,
                  default_workers=5, max_workers=8, workers_setting="editor_tts_edge_workers"), _edge),
    (ProviderSpec(elevenlabs.PROVIDER, elevenlabs.LABEL, official=True, local=False, requires_key=True,
                  default_workers=elevenlabs.DEFAULT_WORKERS, max_workers=elevenlabs.MAX_WORKERS,
                  workers_setting="editor_tts_elevenlabs_workers"), _elevenlabs),
    (ProviderSpec(azure_speech.PROVIDER, azure_speech.LABEL, official=True, local=False, requires_key=True,
                  default_workers=azure_speech.DEFAULT_WORKERS, max_workers=azure_speech.MAX_WORKERS,
                  workers_setting="editor_tts_azure_workers"), _azure),
):
    TTS_PROVIDERS.register(_spec, _factory)


def service(ffmpeg, ffprobe, cache_dir, *, runtime_python=None, cancel=None, progress=None, config=None):
    from .tts import TTSService
    value = TTSService(ffmpeg or "", ffprobe or "", cache_dir, runtime_python=runtime_python or None, cancel=cancel, progress=progress)
    config = config or {}
    # Deployment-only tuning; never accept arbitrary worker counts from a cue.
    for spec in TTS_PROVIDERS.specs():
        value.workers[spec.name] = spec.workers(config)
    batch = config.get("editor_tts_batch_size", 25)
    if type(batch) is not int or not 1 <= batch <= 30:
        raise ValueError("editor_tts_batch_size phải là số nguyên từ 1 đến 30.")
    value.batch_size = batch
    credentials = config.get(CREDENTIALS) or {}
    for name in TTS_PROVIDERS.names():
        value.register(name, TTS_PROVIDERS.create(name, config=config, credential=credentials.get(name, ""),
                                                  runtime_python=runtime_python or None, cancel=cancel, progress=progress))
    return value
