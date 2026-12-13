"""Crash-resilient Batch Render Orchestrator with per-stage atomic checkpoints.

Supports processing open project tabs (``tab_ids``) or ingesting an entire folder of
videos (``folder_path`` + ``series_profile_id``), persisting every stage
(``ingest -> audio -> visual -> mux -> qc -> continuity``) atomically via
``BatchCheckpointStore`` and emitting ``V4Event`` progress onto ``V4EventBus``.
"""
from __future__ import annotations

import copy
import inspect
import os
import re
import threading
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, cast

from vietsub.v4.contracts import common
from vietsub.v4.contracts.common import ContractValidationError
from vietsub.v4.contracts.events import V4EventBus
from vietsub.v4.contracts.project import ProjectV4, RenderState
from vietsub.v4.contracts.series import SeriesProfileV4
from vietsub.v4.interfaces.storage import IProjectV4Repository, ISeriesProfileRepository
from vietsub.v4.mocks.providers import V4ServiceRegistry
from vietsub.v4.qc_mcp.auto_fixer import QcAutoFixer
from vietsub.v4.qc_mcp.continuity import ContinuityMemoryService
from vietsub.v4.qc_mcp.providers import (
    AudioProvider,
    LlmProvider,
    RegistryAudioProvider,
    RegistryVisualProvider,
    VisualProvider,
    now_iso,
)
from vietsub.v4.qc_mcp.qc_guard import QcGuardEngine
from vietsub.v4.qc_mcp.storage import BatchCheckpointStore

BATCH_STAGES: tuple[str, ...] = ("ingest", "audio", "visual", "mux", "qc", "continuity")
VIDEO_EXTENSIONS: frozenset[str] = frozenset({".mp4", ".mkv", ".mov", ".avi", ".webm", ".ts"})

ItemStatus = Literal["pending", "running", "completed", "failed", "cancelled"]
JobStatus = Literal["queued", "running", "completed", "failed", "cancelled"]

_EP_NUMBER_RE = re.compile(r"(?:tập|tap|ep|episode|e)[_\s.-]*(\d{1,5})\b", flags=re.IGNORECASE)
_ANY_NUMBER_RE = re.compile(r"(\d{1,5})")
_NAT_SPLIT_RE = re.compile(r"(\d+)")
_ID_SAFE_RE = re.compile(r"[^A-Za-z0-9_.:-]+")


@dataclass
class BatchItemState:
    """Checkpoint state for a single episode/project inside a batch render job."""

    project_id: str
    source_video_path: str = ""
    episode_number: int | None = None
    title: str = ""
    output_path: str = ""
    status: ItemStatus = "pending"
    current_stage: str = ""
    completed_stages: list[str] = field(default_factory=list[str])
    qc_score: float | None = None
    qc_passed: bool | None = None
    error: str = ""
    updated_at: str = ""

    def progress_pct(self) -> float:
        if self.status == "completed":
            return 100.0
        done = sum(1 for stage in BATCH_STAGES if stage in self.completed_stages)
        return round((done / len(BATCH_STAGES)) * 100.0, 1)

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "source_video_path": self.source_video_path,
            "episode_number": self.episode_number,
            "title": self.title,
            "output_path": self.output_path,
            "status": self.status,
            "current_stage": self.current_stage,
            "completed_stages": list(self.completed_stages),
            "progress_pct": self.progress_pct(),
            "qc_score": self.qc_score,
            "qc_passed": self.qc_passed,
            "error": self.error,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> BatchItemState:
        raw_stages = data.get("completed_stages")
        stages = (
            [str(s) for s in cast("list[object]", raw_stages) if str(s) in BATCH_STAGES]
            if isinstance(raw_stages, list)
            else []
        )
        raw_status = str(data.get("status") or "pending")
        status: ItemStatus = (
            raw_status
            if raw_status in ("pending", "running", "completed", "failed", "cancelled")
            else "pending"
        )
        raw_ep = data.get("episode_number")
        episode_number = raw_ep if type(raw_ep) is int else None
        raw_score = data.get("qc_score")
        qc_score = float(raw_score) if isinstance(raw_score, (int, float)) and not isinstance(raw_score, bool) else None
        raw_passed = data.get("qc_passed")
        qc_passed = raw_passed if type(raw_passed) is bool else None
        return cls(
            project_id=common.require_id(data.get("project_id"), "item.project_id"),
            source_video_path=str(data.get("source_video_path") or ""),
            episode_number=episode_number,
            title=str(data.get("title") or ""),
            output_path=str(data.get("output_path") or ""),
            status=status,
            current_stage=str(data.get("current_stage") or ""),
            completed_stages=stages,
            qc_score=qc_score,
            qc_passed=qc_passed,
            error=str(data.get("error") or ""),
            updated_at=str(data.get("updated_at") or ""),
        )


@dataclass
class BatchJobCheckpoint:
    """Atomic checkpoint record representing an entire batch render job."""

    job_id: str
    series_profile_id: str | None = None
    output_dir: str = ""
    folder_path: str = ""
    status: JobStatus = "queued"
    auto_fix_qc: bool = True
    max_qc_rounds: int = 2
    update_continuity: bool = True
    items: list[BatchItemState] = field(default_factory=list[BatchItemState])
    created_at: str = ""
    updated_at: str = ""
    error: str = ""

    def progress_pct(self) -> float:
        if not self.items:
            return 100.0 if self.status == "completed" else 0.0
        total = sum(item.progress_pct() for item in self.items)
        return round(total / len(self.items), 1)

    def to_dict(self) -> dict[str, Any]:
        completed_count = sum(1 for item in self.items if item.status == "completed")
        failed_count = sum(1 for item in self.items if item.status == "failed")
        return {
            "job_id": self.job_id,
            "series_profile_id": self.series_profile_id,
            "output_dir": self.output_dir,
            "folder_path": self.folder_path,
            "status": self.status,
            "auto_fix_qc": self.auto_fix_qc,
            "max_qc_rounds": self.max_qc_rounds,
            "update_continuity": self.update_continuity,
            "progress_pct": self.progress_pct(),
            "total_items": len(self.items),
            "completed_items": completed_count,
            "failed_items": failed_count,
            "items": [item.to_dict() for item in self.items],
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> BatchJobCheckpoint:
        raw_status = str(data.get("status") or "queued")
        status: JobStatus = (
            raw_status
            if raw_status in ("queued", "running", "completed", "failed", "cancelled")
            else "queued"
        )
        raw_items = data.get("items")
        items = (
            [BatchItemState.from_dict(cast("Mapping[str, Any]", entry)) for entry in cast("list[object]", raw_items) if isinstance(entry, Mapping)]
            if isinstance(raw_items, list)
            else []
        )
        raw_series = data.get("series_profile_id")
        series_id = str(raw_series) if isinstance(raw_series, str) and raw_series.strip() else None
        raw_rounds = data.get("max_qc_rounds", 2)
        max_rounds = raw_rounds if type(raw_rounds) is int and 1 <= raw_rounds <= 5 else 2
        return cls(
            job_id=common.require_id(data.get("job_id"), "job_id"),
            series_profile_id=series_id,
            output_dir=str(data.get("output_dir") or ""),
            folder_path=str(data.get("folder_path") or ""),
            status=status,
            auto_fix_qc=bool(data.get("auto_fix_qc", True)),
            max_qc_rounds=max_rounds,
            update_continuity=bool(data.get("update_continuity", True)),
            items=items,
            created_at=str(data.get("created_at") or ""),
            updated_at=str(data.get("updated_at") or ""),
            error=str(data.get("error") or ""),
        )


StageHook = Callable[[str, BatchItemState, str], None]


def _natural_sort_key(path: Path) -> list[tuple[int, int | str]]:
    tokens: list[tuple[int, int | str]] = []
    for part in _NAT_SPLIT_RE.split(path.name.casefold()):
        if part.isdigit():
            tokens.append((0, int(part)))
        elif part:
            tokens.append((1, part))
    return tokens


def extract_episode_number(filename: str, fallback: int) -> int:
    """Extract episode number from filenames like ``Ep02.mp4`` or ``Tap_10.mkv``."""
    stem = Path(filename).stem
    match = _EP_NUMBER_RE.search(stem)
    if match is not None:
        return int(match.group(1))
    numbers = _ANY_NUMBER_RE.findall(stem)
    if numbers:
        return int(numbers[-1])
    return fallback


def discover_folder_videos(folder_path: str | os.PathLike[str]) -> list[Path]:
    """Return naturally sorted video files inside ``folder_path`` while refusing symlinks."""
    folder = Path(folder_path)
    common.refuse_links(folder)
    if not folder.is_dir():
        raise ContractValidationError("folder_path does not exist or is not a directory", str(folder))
    videos: list[Path] = []
    for entry in folder.iterdir():
        if entry.is_symlink() or not entry.is_file():
            continue
        isjunction = getattr(os.path, "isjunction", None)
        if callable(isjunction) and bool(isjunction(entry)):
            continue
        if entry.suffix.lower() in VIDEO_EXTENSIONS:
            videos.append(entry)
    videos.sort(key=_natural_sort_key)
    return videos


def build_unique_output_path(
    output_dir: Path,
    series_profile: SeriesProfileV4 | None,
    project: ProjectV4,
    reserved_lower: set[str],
) -> str:
    """Format a collision-free, Windows-safe output filename from ``SeriesProfileV4`` template."""
    title = project.project_name or Path(project.source_video_path).stem or project.project_id
    if series_profile is not None:
        filename = series_profile.render_output_filename(project.episode_number, title)
    else:
        fallback_profile = SeriesProfileV4(profile_id="default", series_name="VietSub")
        filename = fallback_profile.render_output_filename(project.episode_number, title)

    dot = filename.rfind(".")
    stem, suffix = (filename[:dot], filename[dot:]) if dot > 0 else (filename, ".mp4")
    candidate = output_dir / filename
    counter = 2
    while str(candidate).casefold() in reserved_lower or candidate.exists():
        candidate = output_dir / f"{stem}_{counter}{suffix}"
        counter += 1
    reserved_lower.add(str(candidate).casefold())
    return str(candidate)


def _safe_project_id(prefix: str, stem: str, index: int) -> str:
    cleaned = _ID_SAFE_RE.sub("_", stem).strip("_.:-")
    raw = f"{prefix}_{cleaned}" if cleaned else f"{prefix}_ep{index:02d}"
    if not raw[0].isalnum():
        raw = f"p_{raw}"
    return raw[:100]


def _apply_series_defaults(project: ProjectV4, profile: SeriesProfileV4 | None) -> ProjectV4:
    if profile is None:
        return project
    project.series_profile_id = profile.profile_id
    if not project.ocr_zones and profile.ocr_zones:
        project.ocr_zones = copy.deepcopy(profile.ocr_zones)
    if not project.blur_zones and profile.blur_zones:
        project.blur_zones = copy.deepcopy(profile.blur_zones)
    if not project.voice_cast and profile.voice_cast:
        project.voice_cast = copy.deepcopy(profile.voice_cast)
    project.subtitle_style_preset = copy.deepcopy(profile.subtitle_style_preset)
    project.audio_config = copy.deepcopy(profile.audio_config)
    return project


class BatchRenderOrchestrator:
    """Non-blocking, checkpoint-backed batch render queue across tabs or video folders."""

    def __init__(
        self,
        *,
        projects: IProjectV4Repository,
        series_profiles: ISeriesProfileRepository,
        event_bus: V4EventBus,
        checkpoint_store: BatchCheckpointStore,
        visual_provider: VisualProvider,
        audio_provider: AudioProvider,
        qc_analyzer: QcGuardEngine,
        qc_fixer: QcAutoFixer,
        continuity_service: ContinuityMemoryService,
        stage_hook: StageHook | None = None,
    ) -> None:
        self._projects = projects
        self._series_profiles = series_profiles
        self._event_bus = event_bus
        self._checkpoints = checkpoint_store
        self._visual = visual_provider
        self._audio = audio_provider
        self._qc = qc_analyzer
        self._fixer = qc_fixer
        self._continuity = continuity_service
        self._stage_hook = stage_hook
        self._lock = threading.RLock()
        self._cancel_events: dict[str, threading.Event] = {}
        self._threads: dict[str, threading.Thread] = {}

    @classmethod
    def from_registry(
        cls,
        registry: V4ServiceRegistry,
        *,
        checkpoint_store: BatchCheckpointStore,
        llm_provider: LlmProvider | None = None,
        qc_analyzer: QcGuardEngine | None = None,
        qc_fixer: QcAutoFixer | None = None,
        continuity_service: ContinuityMemoryService | None = None,
        stage_hook: StageHook | None = None,
        verify_tts_files: bool = False,
    ) -> BatchRenderOrchestrator:
        analyzer = qc_analyzer if qc_analyzer is not None else QcGuardEngine(verify_tts_files=verify_tts_files)
        continuity = continuity_service if continuity_service is not None else ContinuityMemoryService(llm_provider=llm_provider)
        visual = RegistryVisualProvider.from_registry(registry)
        audio = RegistryAudioProvider.from_registry(registry)
        fixer = (
            qc_fixer
            if qc_fixer is not None
            else QcAutoFixer(
                analyzer=analyzer,
                llm_provider=llm_provider,
                audio_provider=audio,
                visual_provider=visual,
                continuity_service=continuity,
            )
        )
        return cls(
            projects=registry.projects,
            series_profiles=registry.series_profiles,
            event_bus=registry.event_bus,
            checkpoint_store=checkpoint_store,
            visual_provider=visual,
            audio_provider=audio,
            qc_analyzer=analyzer,
            qc_fixer=fixer,
            continuity_service=continuity,
            stage_hook=stage_hook,
        )

    def _save_checkpoint(self, job: BatchJobCheckpoint) -> None:
        job.updated_at = now_iso()
        self._checkpoints.save(job.job_id, job.to_dict())

    def _load_checkpoint(self, job_id: str) -> BatchJobCheckpoint:
        raw = self._checkpoints.load(job_id)
        if raw is None:
            raise KeyError(f"Batch job {job_id!r} not found.")
        return BatchJobCheckpoint.from_dict(raw)

    def _prepare_items_from_tabs(
        self,
        tab_ids: Sequence[str],
        series_profile: SeriesProfileV4 | None,
        output_dir: Path,
    ) -> list[BatchItemState]:
        reserved: set[str] = set()
        items: list[BatchItemState] = []
        for idx, tab_id in enumerate(tab_ids, start=1):
            project = self._projects.get(tab_id)
            if project is None:
                raise KeyError(f"Project tab {tab_id!r} not found.")
            effective_profile = series_profile
            if effective_profile is None and project.series_profile_id:
                effective_profile = self._series_profiles.get(project.series_profile_id)
            if project.episode_number is None:
                project.episode_number = idx
                self._projects.save(project)
            out_path = build_unique_output_path(output_dir, effective_profile, project, reserved)
            items.append(
                BatchItemState(
                    project_id=project.project_id,
                    source_video_path=project.source_video_path,
                    episode_number=project.episode_number,
                    title=project.project_name or project.project_id,
                    output_path=out_path,
                    updated_at=now_iso(),
                )
            )
        return items

    def _prepare_items_from_folder(
        self,
        folder_path: str,
        series_profile: SeriesProfileV4 | None,
        output_dir: Path,
    ) -> list[BatchItemState]:
        videos = discover_folder_videos(folder_path)
        if not videos:
            raise ContractValidationError("no supported video files found in folder_path", folder_path)
        reserved: set[str] = set()
        prefix = series_profile.profile_id if series_profile is not None else "batch"
        items: list[BatchItemState] = []
        for idx, video in enumerate(videos, start=1):
            ep_num = extract_episode_number(video.name, idx)
            project_id = _safe_project_id(prefix, f"ep{ep_num:02d}_{video.stem}", idx)
            existing = self._projects.get(project_id)
            if existing is None:
                project = ProjectV4(
                    project_id=project_id,
                    series_profile_id=series_profile.profile_id if series_profile is not None else None,
                    episode_number=ep_num,
                    source_video_path=str(video),
                    project_name=video.stem[:200],
                    created_at=now_iso(),
                    updated_at=now_iso(),
                )
                project = _apply_series_defaults(project, series_profile)
                project = self._projects.save(project)
            else:
                project = existing
            out_path = build_unique_output_path(output_dir, series_profile, project, reserved)
            items.append(
                BatchItemState(
                    project_id=project.project_id,
                    source_video_path=project.source_video_path,
                    episode_number=project.episode_number,
                    title=project.project_name or video.stem,
                    output_path=out_path,
                    updated_at=now_iso(),
                )
            )
        return items

    def start_batch(
        self,
        *,
        tab_ids: Sequence[str] | None = None,
        folder_path: str | None = None,
        series_profile_id: str | None = None,
        output_dir: str | None = None,
        resume_job_id: str | None = None,
        auto_fix_qc: bool = True,
        max_qc_rounds: int = 2,
        update_continuity: bool = True,
        run_async: bool = True,
    ) -> dict[str, Any]:
        """Create or resume a batch render job; returns job metadata immediately when ``run_async=True``."""
        if resume_job_id:
            return self.resume_batch(resume_job_id, run_async=run_async)

        if not tab_ids and not folder_path:
            raise ContractValidationError("provide either tab_ids, folder_path, or resume_job_id", "batch")

        series_profile: SeriesProfileV4 | None = None
        if series_profile_id:
            series_profile = self._series_profiles.get(series_profile_id)
            if series_profile is None:
                raise KeyError(f"Series profile {series_profile_id!r} not found.")

        resolved_output = Path(output_dir) if output_dir else (
            Path(folder_path) / "vietsub_exports" if folder_path else self._checkpoints.root_dir / "exports"
        )
        common.refuse_links(resolved_output)
        resolved_output.mkdir(parents=True, exist_ok=True)

        items = (
            self._prepare_items_from_folder(folder_path, series_profile, resolved_output)
            if folder_path
            else self._prepare_items_from_tabs(tab_ids or (), series_profile, resolved_output)
        )
        stamp = now_iso()
        job = BatchJobCheckpoint(
            job_id=f"batch_{uuid.uuid4().hex[:12]}",
            series_profile_id=series_profile.profile_id if series_profile is not None else None,
            output_dir=str(resolved_output),
            folder_path=str(folder_path or ""),
            status="queued",
            auto_fix_qc=bool(auto_fix_qc),
            max_qc_rounds=max(1, min(5, int(max_qc_rounds))),
            update_continuity=bool(update_continuity),
            items=items,
            created_at=stamp,
            updated_at=stamp,
        )
        self._save_checkpoint(job)
        return self._launch(job, run_async=run_async)

    def resume_batch(self, job_id: str, *, run_async: bool = True) -> dict[str, Any]:
        """Resume a crashed, failed, or interrupted batch job from its last atomic stage checkpoint."""
        job = self._load_checkpoint(job_id)
        if job.status == "completed":
            return job.to_dict()
        with self._lock:
            existing_thread = self._threads.get(job_id)
            if existing_thread is not None and existing_thread.is_alive():
                return job.to_dict()
        job.status = "queued"
        job.error = ""
        for item in job.items:
            if item.status != "completed":
                item.status = "pending"
                item.error = ""
        self._save_checkpoint(job)
        return self._launch(job, run_async=run_async)

    def _launch(self, job: BatchJobCheckpoint, *, run_async: bool) -> dict[str, Any]:
        cancel = threading.Event()
        with self._lock:
            self._cancel_events[job.job_id] = cancel
            if run_async:
                thread = threading.Thread(
                    target=self._execute_job,
                    args=(job.job_id, cancel),
                    name=f"v4-batch-{job.job_id}",
                    daemon=True,
                )
                self._threads[job.job_id] = thread
                thread.start()
                return job.to_dict()
        self._execute_job(job.job_id, cancel)
        return self.get_job_status(job.job_id)

    def get_job_status(self, job_id: str) -> dict[str, Any]:
        return self._load_checkpoint(job_id).to_dict()

    def list_jobs(self) -> list[dict[str, Any]]:
        return [BatchJobCheckpoint.from_dict(record).to_dict() for record in self._checkpoints.list_all()]

    def cancel_job(self, job_id: str) -> dict[str, Any]:
        job = self._load_checkpoint(job_id)
        with self._lock:
            cancel = self._cancel_events.get(job_id)
            if cancel is not None:
                cancel.set()
        if job.status in ("queued", "running"):
            job.status = "cancelled"
            for item in job.items:
                if item.status in ("pending", "running"):
                    item.status = "cancelled"
            self._save_checkpoint(job)
            self._event_bus.publish(
                "v4.error",
                job.items[0].project_id if job.items else job.job_id,
                task_id=job.job_id,
                stage="batch",
                progress_pct=job.progress_pct(),
                message=f"Batch job {job.job_id} cancelled",
            )
        return job.to_dict()

    def wait_for_job(self, job_id: str, timeout: float = 30.0) -> dict[str, Any]:
        with self._lock:
            thread = self._threads.get(job_id)
        if thread is not None:
            thread.join(timeout=timeout)
        return self.get_job_status(job_id)

    def _execute_job(self, job_id: str, cancel: threading.Event) -> None:
        job = self._load_checkpoint(job_id)
        job.status = "running"
        job.error = ""
        self._save_checkpoint(job)

        for item in job.items:
            if item.status == "completed":
                continue
            if cancel.is_set():
                self._mark_cancelled(job, item)
                return
            succeeded = self._execute_item(job, item, cancel)
            if not succeeded:
                return

        job.status = "completed"
        job.error = ""
        self._save_checkpoint(job)
        last_project = job.items[-1].project_id if job.items else job.job_id
        self._event_bus.publish(
            "v4.render.completed",
            last_project,
            task_id=job.job_id,
            stage="batch",
            progress_pct=100.0,
            message=f"Batch {job.job_id} completed ({len(job.items)}/{len(job.items)})",
            payload={"job_id": job.job_id, "total_items": len(job.items)},
        )

    def _mark_cancelled(self, job: BatchJobCheckpoint, active_item: BatchItemState) -> None:
        active_item.status = "cancelled"
        active_item.updated_at = now_iso()
        for pending in job.items:
            if pending.status in ("pending", "running"):
                pending.status = "cancelled"
        job.status = "cancelled"
        self._save_checkpoint(job)
        self._event_bus.publish(
            "v4.error",
            active_item.project_id,
            task_id=job.job_id,
            stage=active_item.current_stage or "batch",
            progress_pct=job.progress_pct(),
            message=f"Batch {job.job_id} cancelled",
        )

    def _execute_item(self, job: BatchJobCheckpoint, item: BatchItemState, cancel: threading.Event) -> bool:
        item.status = "running"
        item.error = ""
        item.updated_at = now_iso()
        self._save_checkpoint(job)

        for stage in BATCH_STAGES:
            if stage in item.completed_stages:
                continue
            if cancel.is_set():
                self._mark_cancelled(job, item)
                return False
            item.current_stage = stage
            item.updated_at = now_iso()
            self._save_checkpoint(job)
            try:
                if self._stage_hook is not None:
                    self._stage_hook(job.job_id, item, stage)
                self._run_stage(job, item, stage, cancel)
            except Exception as exc:  # noqa: BLE001 — checkpoint failure atomically before stopping
                item.status = "failed"
                item.error = str(exc)
                item.updated_at = now_iso()
                job.status = "failed"
                job.error = f"{item.project_id}@{stage}: {exc}"
                self._save_checkpoint(job)
                self._event_bus.publish(
                    "v4.error",
                    item.project_id,
                    task_id=job.job_id,
                    stage=stage,
                    progress_pct=job.progress_pct(),
                    message=job.error,
                )
                return False
            item.completed_stages.append(stage)
            item.updated_at = now_iso()
            self._save_checkpoint(job)

        item.status = "completed"
        item.current_stage = "done"
        item.updated_at = now_iso()
        self._save_checkpoint(job)
        self._event_bus.publish(
            "v4.render.completed",
            item.project_id,
            task_id=job.job_id,
            stage="episode",
            progress_pct=job.progress_pct(),
            message=f"Completed {item.project_id} -> {Path(item.output_path).name}",
            payload={"output_path": item.output_path, "qc_score": item.qc_score},
        )
        return True

    def _active_series(self, job: BatchJobCheckpoint, project: ProjectV4) -> SeriesProfileV4 | None:
        profile_id = job.series_profile_id or project.series_profile_id
        return self._series_profiles.get(profile_id) if profile_id else None

    def _run_stage(
        self,
        job: BatchJobCheckpoint,
        item: BatchItemState,
        stage: str,
        cancel: threading.Event,
    ) -> None:
        project = self._projects.get(item.project_id)
        if project is None:
            raise KeyError(f"Project {item.project_id!r} missing during stage {stage!r}.")
        profile = self._active_series(job, project)
        if stage == "ingest":
            self._stage_ingest(job, project, profile, cancel)
        elif stage == "audio":
            self._stage_audio(job, project, cancel)
        elif stage == "visual":
            self._stage_visual(job, project, profile)
        elif stage == "mux":
            self._stage_mux(job, item, project, cancel)
        elif stage == "qc":
            self._stage_qc(job, item, project, profile)
        elif stage == "continuity":
            self._stage_continuity(job, project, profile)

    def _stage_ingest(
        self,
        job: BatchJobCheckpoint,
        project: ProjectV4,
        profile: SeriesProfileV4 | None,
        cancel: threading.Event,
    ) -> None:
        _apply_series_defaults(project, profile)
        if not project.cues and project.source_video_path:
            project.cues = self._visual.extract_cues(
                project.source_video_path,
                project.ocr_zones,
                cancel=cancel,
            )
        project.updated_at = now_iso()
        self._projects.save(project)
        self._event_bus.publish(
            "v4.visual.progress",
            project.project_id,
            task_id=job.job_id,
            stage="ingest",
            progress_pct=100.0,
            message=f"Ingested {len(project.cues)} cues",
        )

    def _stage_audio(
        self,
        job: BatchJobCheckpoint,
        project: ProjectV4,
        cancel: threading.Event,
    ) -> None:
        work_dir = Path(job.output_dir) / ".v4_work" / project.project_id
        if project.audio_config.diarization_enabled:
            project.cues = self._audio.diarize(project.source_video_path, project.cues, cancel=cancel)
        instrumental_path: str | None = None
        if project.audio_config.vocal_isolation_enabled:
            stems = self._audio.isolate(
                project.source_video_path,
                str(work_dir / "stems"),
                project.audio_config,
                cancel=cancel,
            )
            instrumental_path = stems.instrumental_path
        if project.audio_config.tts_enabled:
            project.cues = self._audio.synthesize_cues(
                project.cues,
                project.voice_cast,
                project.audio_config,
                str(work_dir / "tts"),
                cancel=cancel,
            )
        mix_result = self._audio.mix_tracks(
            project.source_video_path,
            instrumental_path,
            project.cues,
            project.audio_config,
            str(work_dir / "mixed.wav"),
            cancel=cancel,
        )
        project.qc_report.measured_lufs = mix_result.measured_lufs
        project.qc_report.true_peak_dbtp = mix_result.peak_dbfs
        project.updated_at = now_iso()
        self._projects.save(project)
        self._event_bus.publish(
            "v4.audio.completed",
            project.project_id,
            task_id=job.job_id,
            stage="audio",
            progress_pct=100.0,
            message=f"Audio stage complete ({mix_result.measured_lufs:.1f} LUFS)",
        )

    def _stage_visual(
        self,
        job: BatchJobCheckpoint,
        project: ProjectV4,
        profile: SeriesProfileV4 | None,
    ) -> None:
        glossary = profile.glossary if profile is not None else ()
        project.cues = self._visual.format_cues(project.cues, project.subtitle_style_preset, glossary=glossary)
        self._visual.build_mask_filtergraph(project.video_meta, project.blur_zones, project.cues)
        project.updated_at = now_iso()
        self._projects.save(project)
        self._event_bus.publish(
            "v4.visual.completed",
            project.project_id,
            task_id=job.job_id,
            stage="visual",
            progress_pct=100.0,
            message="Visual subtitle formatting & masking ready",
        )

    def _stage_mux(
        self,
        job: BatchJobCheckpoint,
        item: BatchItemState,
        project: ProjectV4,
        cancel: threading.Event,
    ) -> None:
        def _on_progress(pct: float, msg: str) -> None:
            self._event_bus.publish(
                "v4.render.progress",
                project.project_id,
                task_id=job.job_id,
                stage="mux",
                progress_pct=pct,
                message=msg,
            )

        mixed_wav = Path(job.output_dir) / ".v4_work" / project.project_id / "mixed.wav"
        extra_audio = str(mixed_wav) if mixed_wav.is_file() else None
        if extra_audio is not None and "extra_audio_path" in inspect.signature(self._visual.render_video).parameters:
            visual_any: Any = self._visual
            state: RenderState = visual_any.render_video(
                project,
                item.output_path,
                extra_audio_path=extra_audio,
                cancel=cancel,
                on_progress=_on_progress,
            )
        else:
            state = self._visual.render_video(project, item.output_path, cancel=cancel, on_progress=_on_progress)
        state.task_id = job.job_id
        project.render_state = state
        project.updated_at = now_iso()
        self._projects.save(project)

    def _stage_qc(
        self,
        job: BatchJobCheckpoint,
        item: BatchItemState,
        project: ProjectV4,
        profile: SeriesProfileV4 | None,
    ) -> None:
        report = self._qc.analyze(project, series_profile=profile)
        if job.auto_fix_qc and (not report.passed or any(issue.auto_fixable for issue in report.issues)):
            fix_report = self._fixer.auto_fix_qc(project, series_profile=profile, max_rounds=job.max_qc_rounds)
            project = fix_report.project
            report = fix_report.after_report
        project.qc_report = report
        project.updated_at = now_iso()
        self._projects.save(project)
        item.qc_score = report.score
        item.qc_passed = report.passed
        self._event_bus.publish(
            "v4.qc.completed",
            project.project_id,
            task_id=job.job_id,
            stage="qc",
            progress_pct=100.0,
            message=f"QC score {report.score:.1f} (passed={report.passed})",
            payload=report.to_dict(),
        )

    def _stage_continuity(
        self,
        job: BatchJobCheckpoint,
        project: ProjectV4,
        profile: SeriesProfileV4 | None,
    ) -> None:
        if job.update_continuity and profile is not None:
            fresh_profile = self._series_profiles.get(profile.profile_id) or profile
            updated = self._continuity.update_memory_from_episode(fresh_profile, project)
            self._series_profiles.save(updated)
        self._event_bus.publish(
            "v4.project.updated",
            project.project_id,
            task_id=job.job_id,
            stage="continuity",
            progress_pct=100.0,
            message="Series continuity memory updated",
        )


__all__ = [
    "BATCH_STAGES",
    "VIDEO_EXTENSIONS",
    "BatchItemState",
    "BatchJobCheckpoint",
    "BatchRenderOrchestrator",
    "StageHook",
    "build_unique_output_path",
    "discover_folder_videos",
    "extract_episode_number",
]
