"""Windows-ready local ONNX audio model registry, provider probing, and verified downloads.

Prioritizes ``CUDAExecutionProvider`` -> ``DmlExecutionProvider`` -> ``CPUExecutionProvider``
and cleanly degrades to ``"cpu_fallback"`` when ``onnxruntime`` is not installed.
"""
from __future__ import annotations

import hashlib
import http.client
import os
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import IO, Any, Literal, cast

from vietsub.v4.audio._dsp import (
    AudioPipelineError,
    check_cancel,
    notify_progress,
    resolve_within_dir,
    safe_model_filename,
    sha256_file,
    try_import,
)
from vietsub.v4.contracts.events import V4Event, V4EventBus
from vietsub.v4.interfaces.visual import ProgressFn

ModelCategory = Literal["vocal_separation", "speaker_embedding"]
PROVIDER_PRIORITY: tuple[str, ...] = (
    "CUDAExecutionProvider",
    "DmlExecutionProvider",
    "CPUExecutionProvider",
)
CPU_FALLBACK_PROVIDER = "cpu_fallback"
MAX_MODEL_DOWNLOAD_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB safety limit

DownloadProgressFn = Callable[[int, int], None]
DownloadFn = Callable[[str, Path, DownloadProgressFn, Event | None], None]


@dataclass(frozen=True)
class ModelSpec:
    """Descriptor for an optional downloadable local ONNX audio model."""

    model_id: str
    filename: str
    category: ModelCategory
    url: str
    sha256: str = ""
    size_bytes: int = 0
    description: str = ""
    recommended_providers: tuple[str, ...] = PROVIDER_PRIORITY


@dataclass(frozen=True)
class ProviderProbeResult:
    """Detected ONNX Runtime execution provider status on the current machine."""

    active_provider: str
    available_providers: tuple[str, ...]
    onnxruntime_installed: bool


DEFAULT_MODEL_REGISTRY: dict[str, ModelSpec] = {
    "uvr_mdx_inst_hq_3": ModelSpec(
        model_id="uvr_mdx_inst_hq_3",
        filename="UVR-MDX-NET-Inst_HQ_3.onnx",
        category="vocal_separation",
        url="https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/UVR-MDX-NET-Inst_HQ_3.onnx",
        sha256="",
        size_bytes=52_800_000,
        description="UVR MDX-NET Inst HQ 3 vocal/instrumental separation ONNX model.",
    ),
    "kim_vocal_2": ModelSpec(
        model_id="kim_vocal_2",
        filename="Kim_Vocal_2.onnx",
        category="vocal_separation",
        url="https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/Kim_Vocal_2.onnx",
        sha256="",
        size_bytes=66_900_000,
        description="Kim Vocal 2 MDX-NET vocal extraction ONNX model.",
    ),
    "mel_band_roformer": ModelSpec(
        model_id="mel_band_roformer",
        filename="mel_band_roformer_vocals.onnx",
        category="vocal_separation",
        url="https://huggingface.co/KimberleyJSN/melbandroformer/resolve/main/MelBandRoformer.ckpt",
        sha256="",
        size_bytes=228_000_000,
        description="Optional Mel-Band RoFormer high-fidelity vocal separator.",
    ),
    "wespeaker_resnet34": ModelSpec(
        model_id="wespeaker_resnet34",
        filename="wespeaker_voxceleb_resnet34_lm.onnx",
        category="speaker_embedding",
        url="https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34-LM/resolve/main/voxceleb_resnet34_LM.onnx",
        sha256="",
        size_bytes=26_500_000,
        description="WeSpeaker ResNet34-LM speaker embedding ONNX model.",
    ),
    "campplus_voxceleb": ModelSpec(
        model_id="campplus_voxceleb",
        filename="campplus_voxceleb.onnx",
        category="speaker_embedding",
        url="https://huggingface.co/Wespeaker/wespeaker-voxceleb-campplus-LM/resolve/main/voxceleb_CAM++_LM.onnx",
        sha256="",
        size_bytes=28_800_000,
        description="CAM++ VoxCeleb speaker verification embedding ONNX model.",
    ),
}


class _HttpsRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Allow HTTPS-only redirects (e.g. GitHub Releases / HuggingFace CDN)."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: http.client.HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        if not newurl.startswith("https://"):
            raise AudioPipelineError("Refused non-HTTPS redirect during model download.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_HTTPS_OPENER = urllib.request.build_opener(_HttpsRedirectHandler())


def _default_https_download(
    url: str,
    dest_path: Path,
    report: DownloadProgressFn,
    cancel: Event | None,
) -> None:
    """Download ``url`` strictly over HTTPS with streaming progress and size bounds."""
    if not url.startswith("https://"):
        raise ValueError("Model download URL must use HTTPS.")
    req = urllib.request.Request(url, headers={"User-Agent": "VietSub-Studio/4.0"})
    downloaded = 0
    try:
        with _HTTPS_OPENER.open(req, timeout=60.0) as response, dest_path.open("wb") as out:
            content_len_raw = response.headers.get("Content-Length", "0")
            total = int(content_len_raw) if content_len_raw.isdigit() else 0
            while True:
                check_cancel(cancel)
                chunk = response.read(256 * 1024)
                if not chunk:
                    break
                downloaded += len(chunk)
                if downloaded > MAX_MODEL_DOWNLOAD_BYTES:
                    raise AudioPipelineError("Downloaded model exceeded 2 GiB safety limit.")
                out.write(chunk)
                report(downloaded, total)
            out.flush()
            os.fsync(out.fileno())
    except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
        raise AudioPipelineError(f"Failed to download model from {url}: {exc}") from exc


def _emit_model_event(
    *,
    event_bus: V4EventBus | None,
    on_event: Callable[[V4Event], None] | None,
    on_progress: ProgressFn | None,
    event_type: str,
    project_id: str,
    task_id: str,
    pct: float,
    message: str,
    payload: Mapping[str, Any],
) -> None:
    notify_progress(on_progress, pct, message)
    if event_bus is not None:
        event = event_bus.publish(
            event_type,
            project_id,
            task_id=task_id,
            stage="model_download",
            progress_pct=max(0.0, min(100.0, float(pct))),
            message=message,
            payload=payload,
        )
        if on_event is not None:
            on_event(event)
        return
    if on_event is not None:
        event = V4Event(
            seq=0,
            event_type=event_type,
            project_id=project_id,
            task_id=task_id,
            stage="model_download",
            progress_pct=max(0.0, min(100.0, float(pct))),
            message=message,
            payload=dict(payload),
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        )
        event.validate()
        on_event(event)


class AudioModelManager:
    """Manages local ONNX models, Windows execution providers, and SHA-256 verification."""

    def __init__(
        self,
        models_dir: str | os.PathLike[str],
        *,
        registry: Mapping[str, ModelSpec] | None = None,
        ort_module_loader: Callable[[], Any | None] | None = None,
    ) -> None:
        self._models_dir = Path(models_dir).resolve()
        self._registry: dict[str, ModelSpec] = dict(DEFAULT_MODEL_REGISTRY)
        if registry:
            for spec in registry.values():
                self.register_model(spec)
        self._ort_loader = ort_module_loader or (lambda: try_import("onnxruntime"))

    @property
    def models_dir(self) -> Path:
        return self._models_dir

    def register_model(self, spec: ModelSpec) -> None:
        """Register or override a model specification after validating filename and URL."""
        safe_model_filename(spec.filename)
        if spec.url and not spec.url.startswith("https://"):
            raise ValueError(f"Model URL must use HTTPS: {spec.url!r}")
        if spec.sha256 and (len(spec.sha256) != 64 or any(c not in "0123456789abcdefABCDEF" for c in spec.sha256)):
            raise ValueError(f"Model sha256 must be a 64-character hex digest: {spec.sha256!r}")
        self._registry[spec.model_id] = spec

    def list_models(self, category: ModelCategory | None = None) -> list[ModelSpec]:
        """Return registered model specifications, optionally filtered by category."""
        items = list(self._registry.values())
        if category is not None:
            return [spec for spec in items if spec.category == category]
        return items

    def resolve_spec(self, model_id_or_filename: str) -> ModelSpec | None:
        """Look up a registered model by ``model_id`` or plain ``filename``."""
        if model_id_or_filename in self._registry:
            return self._registry[model_id_or_filename]
        for spec in self._registry.values():
            if spec.filename == model_id_or_filename:
                return spec
        return None

    def get_model_path(self, model_id_or_filename: str) -> Path:
        """Resolve the safe local path inside ``models_dir`` for a model."""
        spec = self.resolve_spec(model_id_or_filename)
        filename = safe_model_filename(spec.filename if spec is not None else model_id_or_filename)
        self._models_dir.mkdir(parents=True, exist_ok=True)
        return resolve_within_dir(self._models_dir, filename)

    def is_model_installed(self, model_id_or_filename: str) -> bool:
        """Return True when the model file exists and is non-empty inside ``models_dir``."""
        try:
            path = self.get_model_path(model_id_or_filename)
            return path.is_file() and path.stat().st_size > 0
        except ValueError:
            return False

    def detect_execution_providers(self) -> ProviderProbeResult:
        """Probe ONNX Runtime providers: CUDA -> DirectML -> CPU -> ``cpu_fallback``."""
        ort = self._ort_loader()
        if ort is None:
            return ProviderProbeResult(
                active_provider=CPU_FALLBACK_PROVIDER,
                available_providers=(),
                onnxruntime_installed=False,
            )
        get_providers = getattr(ort, "get_available_providers", None)
        if not callable(get_providers):
            return ProviderProbeResult(
                active_provider=CPU_FALLBACK_PROVIDER,
                available_providers=(),
                onnxruntime_installed=False,
            )
        try:
            raw_list = cast("list[object]", get_providers())
        except Exception:  # noqa: BLE001 — broken GPU driver/ORT init degrades cleanly
            return ProviderProbeResult(
                active_provider=CPU_FALLBACK_PROVIDER,
                available_providers=(),
                onnxruntime_installed=False,
            )
        available = tuple(str(item) for item in raw_list if isinstance(item, str))
        ordered = tuple(p for p in PROVIDER_PRIORITY if p in available)
        active = ordered[0] if ordered else CPU_FALLBACK_PROVIDER
        return ProviderProbeResult(
            active_provider=active,
            available_providers=ordered if ordered else available,
            onnxruntime_installed=True,
        )

    def verify_sha256(self, path: str | os.PathLike[str], expected_sha256: str, *, cancel: Event | None = None) -> bool:
        """Verify ``path`` matches ``expected_sha256`` (case-insensitive hex)."""
        if not expected_sha256:
            return True
        actual = sha256_file(path, cancel=cancel)
        return actual.lower() == expected_sha256.strip().lower()

    def ensure_model(
        self,
        model_id_or_filename: str,
        *,
        allow_download: bool = False,
        expected_sha256: str | None = None,
        event_bus: V4EventBus | None = None,
        project_id: str = "",
        task_id: str = "",
        on_event: Callable[[V4Event], None] | None = None,
        on_progress: ProgressFn | None = None,
        cancel: Event | None = None,
        downloader: DownloadFn | None = None,
    ) -> Path:
        """Ensure a model exists locally, optionally downloading lazily with SHA-256 verification."""
        check_cancel(cancel)
        spec = self.resolve_spec(model_id_or_filename)
        target = self.get_model_path(model_id_or_filename)
        digest_to_check = expected_sha256 if expected_sha256 is not None else (spec.sha256 if spec else "")

        if target.is_file() and target.stat().st_size > 0:
            if not self.verify_sha256(target, digest_to_check, cancel=cancel):
                raise AudioPipelineError(
                    f"SHA-256 verification failed for cached model {target.name}."
                )
            _emit_model_event(
                event_bus=event_bus,
                on_event=on_event,
                on_progress=on_progress,
                event_type="v4.audio.completed",
                project_id=project_id,
                task_id=task_id,
                pct=100.0,
                message=f"Model ready: {target.name}",
                payload={"model": target.name, "cached": True, "path": str(target)},
            )
            return target

        if not allow_download:
            raise FileNotFoundError(
                f"Audio model {target.name} is not installed in {self._models_dir} and downloads are disabled."
            )
        if spec is None or not spec.url:
            raise AudioPipelineError(f"No download URL registered for model {model_id_or_filename!r}.")

        self._models_dir.mkdir(parents=True, exist_ok=True)
        download_fn = downloader or _default_https_download
        expected_size = spec.size_bytes

        def _report(done: int, total: int) -> None:
            denom = total if total > 0 else expected_size
            pct = min(95.0, (done * 95.0 / denom)) if denom > 0 else 50.0
            _emit_model_event(
                event_bus=event_bus,
                on_event=on_event,
                on_progress=on_progress,
                event_type="v4.audio.progress",
                project_id=project_id,
                task_id=task_id,
                pct=pct,
                message=f"Downloading {target.name} ({done} bytes)",
                payload={"model": target.name, "bytes_downloaded": done, "bytes_total": denom},
            )

        with tempfile.TemporaryDirectory(dir=self._models_dir, prefix=".v4-dl-") as tmp_dir:
            tmp_file = Path(tmp_dir) / target.name
            _emit_model_event(
                event_bus=event_bus,
                on_event=on_event,
                on_progress=on_progress,
                event_type="v4.audio.progress",
                project_id=project_id,
                task_id=task_id,
                pct=1.0,
                message=f"Starting download: {target.name}",
                payload={"model": target.name, "url": spec.url},
            )
            download_fn(spec.url, tmp_file, _report, cancel)
            check_cancel(cancel)
            if not tmp_file.is_file() or tmp_file.stat().st_size == 0:
                raise AudioPipelineError(f"Downloaded model {target.name} is empty.")
            actual_hash = sha256_file(tmp_file, cancel=cancel)
            if digest_to_check and actual_hash.lower() != digest_to_check.strip().lower():
                raise AudioPipelineError(
                    f"SHA-256 mismatch for {target.name}: expected {digest_to_check}, got {actual_hash}."
                )
            os.replace(tmp_file, target)

        _emit_model_event(
            event_bus=event_bus,
            on_event=on_event,
            on_progress=on_progress,
            event_type="v4.audio.completed",
            project_id=project_id,
            task_id=task_id,
            pct=100.0,
            message=f"Model downloaded and verified: {target.name}",
            payload={"model": target.name, "cached": False, "sha256": actual_hash, "path": str(target)},
        )
        return target

    def create_onnx_session(self, model_path: str | os.PathLike[str]) -> Any | None:
        """Create an ``onnxruntime.InferenceSession`` using prioritized providers, or ``None``."""
        probe = self.detect_execution_providers()
        if not probe.onnxruntime_installed or probe.active_provider == CPU_FALLBACK_PROVIDER:
            return None
        ort = self._ort_loader()
        if ort is None:
            return None
        session_cls = getattr(ort, "InferenceSession", None)
        if not callable(session_cls):
            return None
        providers = [p for p in PROVIDER_PRIORITY if p in probe.available_providers] or ["CPUExecutionProvider"]
        return session_cls(str(Path(model_path).resolve()), providers=providers)


def compute_bytes_sha256(data: bytes) -> str:
    """Helper returning the SHA-256 hex digest of an in-memory buffer."""
    return hashlib.sha256(data).hexdigest()


__all__ = [
    "CPU_FALLBACK_PROVIDER",
    "DEFAULT_MODEL_REGISTRY",
    "PROVIDER_PRIORITY",
    "AudioModelManager",
    "DownloadFn",
    "DownloadProgressFn",
    "ModelCategory",
    "ModelSpec",
    "ProviderProbeResult",
    "compute_bytes_sha256",
]
