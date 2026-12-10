"""Recording control: live sessions, scopes, and bounded export/render jobs.

Thread model:

* observer methods (``observe_step``/``observe_scheduler``/``observe_render``)
  run on the sequencer, scheduler and renderer threads; with no active
  recording they return after one attribute read; with one they delegate to
  the journal's O(1) append. Scope limits are only *detected* there — the stop
  itself happens on the manager's control thread;
* one control thread performs scope stops (no blocking work on music threads);
* one job worker runs exports/renders sequentially from a bounded queue.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hardware_pulse.recording.journal import PerformanceJournal, read_journal
from hardware_pulse.recording.library import (
    AUDIO,
    JOURNAL,
    LibraryError,
    RecordingLibrary,
    utc_now,
)

logger = logging.getLogger(__name__)

SCOPES = ("session", "composition", "compositions", "interval")
WAV_FORMATS = ("pcm16", "pcm24", "float32")
SAMPLE_RATES = (44_100, 48_000)
MAX_QUEUED_JOBS = 4
MAX_JOB_HISTORY = 32


class RecordingStateError(RuntimeError):
    """Operation not valid in the current state (HTTP 409)."""


@dataclass(slots=True)
class Job:
    id: str
    rec_id: str
    kind: str
    params: dict[str, Any]
    state: str = "queued"  # queued | running | done | failed | cancelled
    progress: float = 0.0
    created_at: str = field(default_factory=utc_now)
    finished_at: str | None = None
    files: list[str] = field(default_factory=list)
    report: dict[str, Any] | None = None
    error: str | None = None
    cancel: threading.Event = field(default_factory=threading.Event)

    def view(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "recording": self.rec_id,
            "kind": self.kind,
            "params": self.params,
            "state": self.state,
            "progress": round(self.progress, 3),
            "created_at": self.created_at,
            "finished_at": self.finished_at,
            "files": self.files,
            "report": self.report,
            "error": self.error,
        }


def _software_versions() -> dict[str, Any]:
    import platform
    from importlib import metadata

    versions: dict[str, Any] = {"python": platform.python_version()}
    for name in ("hardware-pulse", "pyfluidsynth", "pedalboard", "numpy"):
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = None
    return versions


def _soundfont_identity(path: Path | None) -> dict[str, Any] | None:
    """Name, size and SHA-256 of the SoundFont — never its absolute path."""
    if path is None or not Path(path).is_file():
        return None
    import hashlib

    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return {
        "name": Path(path).name,
        "bytes": Path(path).stat().st_size,
        "sha256": digest.hexdigest(),
    }


class RecordingManager:
    def __init__(
        self,
        library: RecordingLibrary,
        *,
        audio: Any = None,
        composer: Any = None,
        config: Any = None,
        max_minutes: float = 240.0,
        clock=time.monotonic,
    ) -> None:
        self.library = library
        self.audio = audio
        self.composer = composer
        self.config = config
        self.max_minutes = max_minutes
        self.clock = clock
        self.scheduler: Any = None
        self._lock = threading.RLock()
        self._journal: PerformanceJournal | None = None
        self._recorder: Any = None
        self._rec_id: str | None = None
        self._scope: dict[str, Any] = {}
        self._started_mono = 0.0
        self._paused_total = 0.0
        self._paused_at: float | None = None
        self._compositions_seen: list[str] = []
        self._stop_reason: str | None = None
        self._auto_stop = threading.Event()
        self._closed = threading.Event()
        # Provenance metadata is computed once, off the recording-start path:
        # importlib.metadata scanning holds the GIL for ~70 ms, which stalled
        # the scheduler thread when done inside start() (benchmark
        # finding). Versions are read here, at construction (before music
        # starts); the SoundFont hash (I/O + hashlib, GIL released) runs in a
        # background thread and start() only waits for it if still running.
        self._software = _software_versions()
        self._soundfont_cache: dict[str, Any] | None = None
        self._soundfont_ready = threading.Event()
        threading.Thread(
            target=self._hash_soundfont, name="hp-recording-provenance", daemon=True
        ).start()
        self._jobs: dict[str, Job] = {}
        self._job_queue: queue.Queue[Job] = queue.Queue(MAX_QUEUED_JOBS)
        self._control = threading.Thread(
            target=self._control_loop, name="hp-recording-control", daemon=True
        )
        self._worker = threading.Thread(
            target=self._job_loop, name="hp-recording-jobs", daemon=True
        )
        self._threads_started = False
        self.recovered = library.recover_interrupted()

    # ------------------------------------------------------------------ lifecycle
    def _ensure_threads(self) -> None:
        if not self._threads_started:
            self._threads_started = True
            self._control.start()
            self._worker.start()

    def shutdown(self) -> None:
        """Finalise an active recording (state ``complete`` with reason shutdown)."""
        if self._rec_id is not None:
            try:
                self.stop(reason="shutdown")
            except Exception:
                logger.exception("Falha ao finalizar a gravação no encerramento.")
        for job in list(self._jobs.values()):
            job.cancel.set()
        self._closed.set()
        self._auto_stop.set()

    # ------------------------------------------------------------------ observers
    def observe_step(self, events, absolute_step: int, snapshot=None) -> None:
        journal = self._journal
        if journal is None:
            return
        anchor = None
        scheduler = self.scheduler
        if scheduler is not None and hasattr(scheduler, "tempo_anchor"):
            anchor = scheduler.tempo_anchor()
        context = None
        getter = getattr(self.composer, "recording_context", None)
        if callable(getter):
            try:
                context = getter(absolute_step)
            except Exception:  # context is metadata; never break the sequencer
                context = None
        journal.observe_step(events, absolute_step, anchor=anchor, context=context)
        self._check_scope(context)

    def observe_scheduler(self, *args, **kwargs) -> None:
        journal = self._journal
        if journal is not None:
            journal.observe_scheduler(*args, **kwargs)

    def observe_render(self, *args, **kwargs) -> None:
        journal = self._journal
        if journal is not None:
            journal.observe_render(*args, **kwargs)

    def _check_scope(self, context: dict[str, Any] | None) -> None:
        if self._auto_stop.is_set():
            return
        kind = self._scope.get("kind")
        if kind in ("composition", "compositions") and context and context.get("composition"):
            composition = context["composition"]
            if composition not in self._compositions_seen:
                self._compositions_seen.append(composition)
            limit = 1 if kind == "composition" else int(self._scope.get("count", 1))
            if len(self._compositions_seen) > limit:
                self._stop_reason = f"escopo concluído: {limit} composição(ões)"
                self._auto_stop.set()
                return
        elapsed = self.elapsed_seconds()
        limit_seconds = (
            float(self._scope["seconds"]) if kind == "interval" else self.max_minutes * 60.0
        )
        if elapsed >= limit_seconds:
            self._stop_reason = (
                "escopo concluído: intervalo" if kind == "interval" else "limite máximo de duração"
            )
            self._auto_stop.set()

    def _control_loop(self) -> None:
        while not self._closed.is_set():
            self._auto_stop.wait(1.0)
            if self._closed.is_set():
                return
            if self._auto_stop.is_set():
                reason = self._stop_reason or "escopo concluído"
                try:
                    if self._rec_id is not None:
                        self.stop(reason=reason)
                except Exception:
                    logger.exception("Falha ao encerrar gravação por escopo.")
                self._auto_stop.clear()
                continue
            # Disk guard: stop cleanly before the disk fills.
            if self._rec_id is not None:
                try:
                    self.library.check_space()
                except OSError as exc:
                    self._stop_reason = f"interrompida por falta de espaço: {exc}"
                    self._auto_stop.set()

    # ------------------------------------------------------------------ control
    def elapsed_seconds(self) -> float:
        if self._rec_id is None:
            return 0.0
        now = self._paused_at if self._paused_at is not None else self.clock()
        return max(0.0, now - self._started_mono - self._paused_total)

    def start(
        self,
        *,
        title: str | None = None,
        scope: str = "session",
        count: int | None = None,
        seconds: float | None = None,
        audio: bool = True,
        wav_format: str = "pcm24",
    ) -> dict[str, Any]:
        if scope not in SCOPES:
            raise LibraryError(f"escopo deve ser um de {SCOPES}")
        if wav_format not in WAV_FORMATS:
            raise LibraryError(f"formato deve ser um de {WAV_FORMATS}")
        scope_info: dict[str, Any] = {"kind": scope}
        if scope == "compositions":
            if not isinstance(count, int) or not 1 <= count <= 50:
                raise LibraryError("count deve estar entre 1 e 50")
            scope_info["count"] = count
        if scope == "interval":
            if not isinstance(seconds, (int, float)) or not 5 <= seconds <= self.max_minutes * 60:
                raise LibraryError("seconds fora do intervalo permitido")
            scope_info["seconds"] = float(seconds)
        self._ensure_threads()
        with self._lock:
            if self._rec_id is not None:
                raise RecordingStateError("já existe uma gravação ativa")
            header = self._header()
            rec_id, path = self.library.create(
                title=title or time.strftime("Gravação %Y-%m-%d %H:%M"),
                scope=scope_info,
                header=header,
            )
            journal = PerformanceJournal(path / JOURNAL, header={"recording": rec_id, **header})
            journal.start()
            audio_info = None
            recorder = None
            stream = (
                self.audio.pcm_stream_format()
                if audio and self.audio is not None and hasattr(self.audio, "pcm_stream_format")
                else None
            )
            if audio and stream is not None:
                from hardware_pulse.audio.recorder import DeviceStreamRecorder

                recorder = DeviceStreamRecorder(
                    path / AUDIO,
                    stream["sample_rate"],
                    stream["channels"],
                    max_seconds=self.max_minutes * 60.0,
                    fmt=wav_format,
                    dither=wav_format == "pcm16",
                    atomic=True,
                )
                recorder.start()
                if not self.audio.attach_recorder(recorder):
                    recorder.cancel()
                    recorder = None
            if recorder is not None:
                audio_info = {
                    "file": AUDIO,
                    "source": "pcm_device_stream",
                    "format": wav_format,
                    "sample_rate": stream["sample_rate"],
                    "channels": stream["channels"],
                    "note": "mixagem final pós-DSP, exatamente o PCM entregue ao dispositivo",
                }
            issues = []
            if audio and recorder is None:
                issues.append(
                    "áudio ao vivo indisponível (backend sem fluxo PCM); apenas eventos gravados"
                )
            self.library.update(rec_id, audio=audio_info, issues=issues)
            self._journal = journal
            self._recorder = recorder
            self._rec_id = rec_id
            self._scope = scope_info
            self._started_mono = self.clock()
            self._paused_total = 0.0
            self._paused_at = None
            self._compositions_seen = []
            self._stop_reason = None
            self._auto_stop.clear()
        return self.status()

    def pause(self) -> dict[str, Any]:
        with self._lock:
            if self._rec_id is None or self._paused_at is not None:
                raise RecordingStateError("nenhuma gravação em andamento para pausar")
            self._paused_at = self.clock()
            self._journal.pause()
            if self._recorder is not None:
                self._recorder.pause()
            self.library.update(self._rec_id, state="paused")
        return self.status()

    def resume(self) -> dict[str, Any]:
        with self._lock:
            if self._rec_id is None or self._paused_at is None:
                raise RecordingStateError("nenhuma gravação pausada")
            self._paused_total += self.clock() - self._paused_at
            self._paused_at = None
            self._journal.resume()
            if self._recorder is not None:
                self._recorder.resume()
            self.library.update(self._rec_id, state="recording")
        return self.status()

    def stop(self, *, reason: str = "usuário") -> dict[str, Any]:
        return self._finish(cancel=False, reason=reason)

    def cancel(self) -> dict[str, Any]:
        return self._finish(cancel=True, reason="cancelada pelo usuário")

    def _finish(self, *, cancel: bool, reason: str) -> dict[str, Any]:
        with self._lock:
            rec_id = self._rec_id
            if rec_id is None:
                raise RecordingStateError("nenhuma gravação ativa")
            journal, recorder = self._journal, self._recorder
            elapsed = self.elapsed_seconds()
            # Detach first so observers stop feeding this journal immediately.
            self._journal = None
            self._recorder = None
            self._rec_id = None
            self.library.update(rec_id, state="finalizing")
        issues = list(self.library.read(rec_id).get("issues", []))
        audio_info = self.library.read(rec_id).get("audio")
        if recorder is not None:
            self.audio.detach_recorder(recorder)
            if cancel:
                recorder.cancel()
                audio_info = None
            else:
                try:
                    recorder.finalize()
                    snap = recorder.snapshot()
                    audio_info = {
                        **(audio_info or {}),
                        "frames": snap["frames_written"],
                        "seconds": round(snap["seconds_written"], 3),
                        "bytes": snap["bytes_written"],
                        "frames_skipped_paused": recorder.frames_skipped_paused,
                        **{
                            k: snap.get(k)
                            for k in (
                                "peak",
                                "clipped_samples",
                                "dropped_blocks",
                                "queue_high_water",
                                "queue_capacity",
                                "stopped_at_limit",
                                "dither",
                            )
                        },
                    }
                    if snap.get("stopped_at_limit"):
                        issues.append(
                            "áudio atingiu a duração máxima configurada e parou de gravar"
                        )
                    if snap.get("dropped_blocks"):
                        issues.append(
                            f"áudio: {snap['dropped_blocks']} bloco(s) PCM descartados por "
                            "fila cheia (o WAV tem lacunas nesses pontos)"
                        )
                except Exception as exc:
                    issues.append(f"falha ao finalizar o WAV: {exc}")
                    audio_info = None
        journal.stop(
            {
                "reason": reason,
                "cancelled": cancel,
                "elapsed_seconds": round(elapsed, 3),
                # the instant the recording window closed: undispatched notes due
                # after it are "outside_window", not lost
                "stop_mono": self.clock(),
            }
        )
        counters = journal.counters()
        if journal.overflow:
            issues.append(
                f"diário incompleto: {journal.overflow} registros descartados por fila cheia"
            )
        if journal.write_error:
            issues.append(f"erro de escrita do diário: {journal.write_error}")
        state = "cancelled" if cancel else "complete"
        manifest = self.library.update(
            rec_id,
            state=state,
            stopped_at=utc_now(),
            stop_reason=reason,
            duration_seconds=round(elapsed, 3),
            compositions=list(journal.composition_ids),
            engines=list(journal.engines),
            counters=counters,
            audio=audio_info,
            issues=issues,
        )
        return {"recording": manifest, "active": None}

    def status(self) -> dict[str, Any]:
        rec_id = self._rec_id
        if rec_id is None:
            return {"active": None, "recovered": self.recovered}
        journal = self._journal
        recorder = self._recorder
        active = {
            "id": rec_id,
            "state": "paused" if self._paused_at is not None else "recording",
            "scope": self._scope,
            "elapsed_seconds": round(self.elapsed_seconds(), 1),
            "compositions": list(self._compositions_seen),
            "counters": journal.counters() if journal else {},
            "journal_bytes": journal.bytes_written if journal else 0,
            "audio": (
                {k: v for k, v in recorder.snapshot().items() if k != "path"}
                if recorder is not None
                else None
            ),
        }
        return {"active": active, "recovered": self.recovered}

    def _hash_soundfont(self) -> None:
        try:
            self._soundfont_cache = (
                _soundfont_identity(getattr(self.config, "soundfont_path", None)) or {}
            )
        except OSError:
            self._soundfont_cache = {}
        finally:
            self._soundfont_ready.set()

    def _header(self) -> dict[str, Any]:
        config = self.config
        self._soundfont_ready.wait(30.0)
        composer = self.composer
        return {
            "software": self._software,
            "soundfont": self._soundfont_cache or None,
            "sample_rate": getattr(config, "sample_rate", None),
            "genre": getattr(getattr(composer, "genre", None), "id", None)
            or getattr(composer, "genre_id", None),
            "seed": getattr(composer, "seed", None),
            "bpm_at_start": getattr(composer, "bpm", None),
            "started_at": utc_now(),
        }

    # ------------------------------------------------------------------ jobs
    def jobs(self) -> list[dict[str, Any]]:
        return [job.view() for job in self._jobs.values()]

    def job(self, job_id: str) -> dict[str, Any]:
        job = self._jobs.get(job_id)
        if job is None:
            raise LibraryError("tarefa inexistente")
        return job.view()

    def cancel_job(self, job_id: str) -> dict[str, Any]:
        job = self._jobs.get(job_id)
        if job is None:
            raise LibraryError("tarefa inexistente")
        job.cancel.set()
        if job.state == "queued":
            job.state = "cancelled"
        return job.view()

    def submit(self, rec_id: str, kind: str, params: dict[str, Any]) -> dict[str, Any]:
        from hardware_pulse.recording import exports

        manifest = self.library.read(rec_id)
        if manifest.get("state") in ("recording", "paused", "finalizing"):
            raise RecordingStateError("finalize a gravação antes de exportar")
        if manifest.get("state") == "cancelled":
            raise RecordingStateError("gravação cancelada não tem dados exportáveis")
        clean = exports.validate(kind, params)
        self._ensure_threads()
        job = Job(id=uuid.uuid4().hex[:12], rec_id=rec_id, kind=kind, params=clean)
        try:
            self._job_queue.put_nowait(job)
        except queue.Full as exc:
            raise RecordingStateError("fila de exportação cheia; aguarde") from exc
        self._jobs[job.id] = job
        while len(self._jobs) > MAX_JOB_HISTORY:
            oldest = next(iter(self._jobs))
            if self._jobs[oldest].state in ("queued", "running"):
                break
            self._jobs.pop(oldest)
        return job.view()

    def _job_loop(self) -> None:
        from hardware_pulse.recording import exports

        while not self._closed.is_set():
            try:
                job = self._job_queue.get(timeout=1.0)
            except queue.Empty:
                continue
            if job.cancel.is_set():
                job.state = "cancelled"
                continue
            job.state = "running"
            try:
                exports.run_job(self, job)
                job.state = "cancelled" if job.cancel.is_set() else "done"
                job.progress = 1.0 if job.state == "done" else job.progress
            except exports.JobCancelled:
                job.state = "cancelled"
            except Exception as exc:
                logger.exception("Falha na exportação %s", job.id)
                job.state = "failed"
                job.error = f"{type(exc).__name__}: {exc}"
            finally:
                job.finished_at = utc_now()

    def load_model(self, rec_id: str):
        from hardware_pulse.recording.model import build_model

        path = self.library.recording_dir(rec_id) / JOURNAL
        if path.is_symlink() or not path.is_file():
            raise LibraryError("diário de eventos ausente")
        return build_model(read_journal(path))
