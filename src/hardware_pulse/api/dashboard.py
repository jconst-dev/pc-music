"""Dashboard routes: state, playback, mixer, events, PCM meters, catalog.

All routes are local-only (loopback client and same-origin when an Origin is
sent). Mutating routes validate types/ranges and bound the request body. Every
value is read from the running engines; when a source is missing the response
says so explicitly instead of returning zeros.
"""

from __future__ import annotations

import math
import os
import threading
import time
from dataclasses import asdict
from typing import Any

from starlette.requests import Request

from hardware_pulse.config import AppConfig

MAX_BODY_BYTES = 4096
MAX_HISTORY_METRICS = 12
MAX_HISTORY_POINTS = 600
SPECTRUM_BANDS = 48
WAVEFORM_POINTS = 256


def _plain(value: Any) -> Any:
    """JSON-safe copy: sets become sorted lists, enums their values."""
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (set, frozenset)):
        return sorted(_plain(v) for v in value)
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return getattr(value, "value", value)


def pcm_analysis(observation: dict[str, Any]) -> dict[str, Any]:
    """Waveform (min/max envelope) and log-band spectrum of recent real PCM.

    Runs on the API request thread with numpy; never on the producer or the
    device callback. Returns ``available: False`` when nothing was rendered.
    """
    blocks = observation.get("blocks") or ()
    levels = observation.get("levels") or ()
    sample_rate = observation.get("sample_rate") or 0
    result: dict[str, Any] = {
        "available": False,
        "source": "PCM pós-DSP, antes do dispositivo (blocos renderizados pelo produtor)",
        "sample_rate": sample_rate,
        "levels": [
            {"t": round(t, 4), "peak": round(peak, 5), "rms": round(rms, 5)}
            for t, peak, rms in list(levels)[-300:]
        ],
        "clipped_samples": observation.get("clipped_samples"),
    }
    if not blocks or not sample_rate:
        result["reason"] = "nenhum bloco PCM renderizado (áudio desativado, falho ou parado)"
        return result
    try:
        import numpy as np
    except ImportError:  # pragma: no cover - numpy ships with the audio extra
        result["reason"] = "numpy indisponível"
        return result
    # Channels are analysed separately (frames × channels). Averaging L and R
    # into mono would cancel anti-phase content and under-report peaks.
    arrays = []
    for _t, data, channels in blocks[-4:]:
        samples = np.frombuffer(data, dtype=np.float32)
        arrays.append(samples.reshape(-1, max(1, channels)))
    widths = {array.shape[1] for array in arrays}
    if len(widths) != 1:
        arrays = [array[:, :1] for array in arrays]
    frames = np.concatenate(arrays)
    if frames.shape[0] < 64:
        result["reason"] = "amostras insuficientes"
        return result
    count = frames.shape[0]
    chunk = max(1, count // WAVEFORM_POINTS)
    usable = frames[: chunk * (count // chunk)]
    usable_min = usable.min(axis=1).reshape(-1, chunk)
    usable_max = usable.max(axis=1).reshape(-1, chunk)
    window = np.hanning(count)
    per_channel = np.abs(np.fft.rfft(frames * window[:, None], axis=0))
    # Power sum across channels: anti-phase L/R stays visible in the spectrum.
    spectrum = np.sqrt(np.mean(per_channel**2, axis=1)) / max(1.0, window.sum() / 2)
    freqs = np.fft.rfftfreq(count, 1.0 / sample_rate)
    stereo_correlation = None
    if frames.shape[1] == 2:
        left = frames[:, 0].astype(np.float64)
        right = frames[:, 1].astype(np.float64)
        denominator = math.sqrt(float(np.dot(left, left)) * float(np.dot(right, right)))
        if denominator > 1e-12:
            stereo_correlation = round(float(np.dot(left, right)) / denominator, 4)
    edges = np.geomspace(30.0, sample_rate / 2, SPECTRUM_BANDS + 1)
    bands = []
    for low, high in zip(edges[:-1], edges[1:]):
        mask = (freqs >= low) & (freqs < high)
        if not mask.any():
            bands.append(
                {"low_hz": round(float(low), 1), "high_hz": round(float(high), 1), "db": None}
            )
            continue
        level = float(spectrum[mask].max())
        bands.append(
            {
                "low_hz": round(float(low), 1),
                "high_hz": round(float(high), 1),
                "db": round(20 * math.log10(max(level, 1e-9)), 2),
            }
        )
    peak = float(np.max(np.abs(frames)))
    rms = float(np.sqrt(np.mean(frames.astype(np.float64) ** 2)))
    result.update(
        available=True,
        analysis="por canal: pico/RMS sobre todos os canais; espectro = soma de potência",
        channels=int(frames.shape[1]),
        stereo_correlation=stereo_correlation,
        window_samples=int(count),
        window_ms=round(count / sample_rate * 1000, 2),
        block_age_seconds=round(time.monotonic() - blocks[-1][0], 3),
        waveform={
            "min": [round(float(v), 4) for v in usable_min.min(axis=1)],
            "max": [round(float(v), 4) for v in usable_max.max(axis=1)],
        },
        spectrum=bands,
        peak=round(peak, 5),
        peak_dbfs=round(20 * math.log10(max(peak, 1e-9)), 2),
        rms=round(rms, 5),
        rms_dbfs=round(20 * math.log10(max(rms, 1e-9)), 2),
    )
    return result


def telemetry_history(history: tuple, names: list[str], points: int, now: float) -> dict:
    """Series of real samples; missing values stay ``null`` (no interpolation).

    ``history`` holds raw ``(snapshot_id, created_monotonic, rows)`` entries
    (``rows`` = ``(name, device_id, unit, status, value)`` tuples) or views
    with ``created_monotonic``/``metrics``. The stride is applied before any row
    is read, and each series remembers the row position where it was last
    found, so the usual cost is O(selected snapshots x requested series) rather
    than O(snapshots x all metrics). A value is only returned when the sample
    status is AVAILABLE.
    """
    points = max(2, min(MAX_HISTORY_POINTS, points))
    stride = max(1, math.ceil(len(history) / points))
    selected = history[::-1][::stride][::-1]
    targets = []
    for key in names:
        name, _, device = key.partition("@")
        targets.append((key, name, device or None))
    series: dict[str, dict[str, Any]] = {key: {"unit": None, "points": []} for key in names}
    positions: dict[str, int] = {}
    # Rows follow the sampler's insertion order: a new metric is appended and a
    # removal shortens the tuple, so (length, last key) changes whenever a
    # missing series could have appeared.
    absent: dict[str, tuple[int, Any]] = {}

    def matches(row: Any, name: str, device: str | None) -> bool:
        return row[0] == name and (device is None or row[1] == device)

    for entry in selected:
        if isinstance(entry, tuple) and len(entry) == 3 and not hasattr(entry, "metrics"):
            created, rows = entry[1], entry[2]
        else:
            created = entry.created_monotonic
            rows = tuple(
                (m.name, m.device_id, m.unit, getattr(m.status, "value", m.status), m.value)
                for m in entry.metrics
            )
        t = round(created - now, 2)
        for key, name, device in targets:
            row = None
            index = positions.get(key)
            layout = (len(rows), rows[-1][:2] if rows else None)
            if index is not None and index < len(rows) and matches(rows[index], name, device):
                row = rows[index]
            elif absent.get(key) == layout:
                row = None
            else:
                for index, candidate in enumerate(rows):
                    if matches(candidate, name, device):
                        row = candidate
                        positions[key] = index
                        break
                else:
                    absent[key] = layout
            if row is None:
                series[key]["points"].append({"t": t, "v": None, "s": "MISSING"})
                continue
            _, _, unit, status, value = row
            series[key]["unit"] = series[key]["unit"] or unit
            status = getattr(status, "value", status)
            numeric = isinstance(value, (int, float)) and not isinstance(value, bool)
            series[key]["points"].append(
                {"t": t, "v": value if numeric and status == "AVAILABLE" else None, "s": status}
            )
    first = selected[0] if selected else None
    first_created = (
        None
        if first is None
        else (
            first[1]
            if isinstance(first, tuple) and not hasattr(first, "metrics")
            else first.created_monotonic
        )
    )
    return {
        "history_length": len(history),
        "stride": stride,
        "span_seconds": None if first_created is None else round(now - first_created, 1),
        "series": series,
    }


def describe_settings(settings: AppConfig) -> dict[str, Any]:
    """Read-only, categorised configuration; edits happen through env vars + restart."""

    def item(name, value, *, env=None, runtime=None, restart=True):
        return {
            "name": name,
            "value": value,
            "env": env,
            "restart_required": restart,
            "runtime_control": runtime,
        }

    genres = settings.genres
    longform = settings.longform
    return {
        "persistence": "variáveis de ambiente / .env; o navegador não altera o ambiente",
        "categories": {
            "geral": [
                item("host", settings.host, env="PC_MUSIC_HOST"),
                item("port", settings.port, env="PC_MUSIC_PORT"),
                item("logging_level", settings.logging_level, env="PC_MUSIC_LOG_LEVEL"),
            ],
            "telemetria": [
                item(
                    "telemetry_interval_seconds",
                    settings.telemetry_interval_seconds,
                    env="PC_MUSIC_TELEMETRY_INTERVAL",
                ),
                item("mapping_enabled", settings.musical_mapping.enabled),
                item(
                    "mapping_update_interval_seconds",
                    settings.musical_mapping.update_interval_seconds,
                ),
            ],
            "composicao": [
                item("mode", settings.composition.mode, env="PC_MUSIC_COMPOSER_MODE"),
                item("key", settings.composition.key),
                item("phrase_measures", settings.composition.phrase_measures),
                item("seed", settings.composition.seed),
                item("bpm", settings.music.bpm, env="PC_MUSIC_BPM"),
                item("longform_enabled", longform.enabled, env="PC_MUSIC_LONGFORM_ENABLED"),
                item(
                    "longform_form",
                    longform.form,
                    env="PC_MUSIC_LONGFORM_FORM",
                    runtime="PUT /api/longform/settings (próxima composição)",
                    restart=False,
                ),
                item(
                    "longform_minutes",
                    longform.target_minutes,
                    env="PC_MUSIC_LONGFORM_MINUTES",
                    runtime="PUT /api/longform/settings (próxima composição)",
                    restart=False,
                ),
                item(
                    "longform_continuous",
                    longform.continuous,
                    env="PC_MUSIC_LONGFORM_CONTINUOUS",
                    runtime="PUT /api/longform/settings (fim da composição)",
                    restart=False,
                ),
            ],
            "generos": [
                item("genres_enabled", genres.enabled, env="PC_MUSIC_GENRES_ENABLED"),
                item(
                    "genre",
                    genres.genre,
                    env="PC_MUSIC_GENRE",
                    runtime="PUT /api/genre (próxima fronteira de frase)",
                    restart=False,
                ),
                item(
                    "genre_mode",
                    genres.mode,
                    env="PC_MUSIC_GENRE_MODE",
                    runtime="PUT /api/genre",
                    restart=False,
                ),
                item(
                    "allowed",
                    list(genres.allowed),
                    env="PC_MUSIC_GENRE_ALLOWED",
                    runtime="PUT /api/genre (modo auto)",
                    restart=False,
                ),
                item("meter", genres.meter or "automático", env="PC_MUSIC_GENRE_METER"),
                item("pulse_bpm", genres.pulse_bpm or "automático", env="PC_MUSIC_GENRE_BPM"),
            ],
            "orquestracao": [
                item(
                    "orchestration_enabled",
                    settings.orchestration.enabled,
                    env="PC_MUSIC_ORCHESTRATION_ENABLED",
                ),
            ],
            "audio": [
                item("audio_backend", settings.audio_backend, env="PC_MUSIC_AUDIO_BACKEND"),
                item("sample_rate", settings.sample_rate, env="PC_MUSIC_SAMPLE_RATE"),
                item("buffer_size", settings.buffer_size, env="PC_MUSIC_BUFFER_SIZE"),
                item("audio_queue_blocks", settings.audio_queue_blocks),
                item("audio_prebuffer_blocks", settings.audio_prebuffer_blocks),
                item(
                    "audio_master_volume",
                    settings.audio_master_volume,
                    env="PC_MUSIC_AUDIO_MASTER_VOLUME",
                    runtime="PUT /api/audio/master (imediato, temporário)",
                    restart=False,
                ),
                item(
                    "soundfont",
                    None if settings.soundfont_path is None else settings.soundfont_path.name,
                    env="PC_MUSIC_SOUNDFONT",
                ),
            ],
            "dsp": [
                item(
                    "audio_effects_enabled",
                    settings.audio_effects_enabled,
                    env="PC_MUSIC_AUDIO_EFFECTS_ENABLED",
                    runtime="PUT /api/audio/effects (imediato, temporário)",
                    restart=False,
                ),
            ],
            "interface": [
                item(
                    "dashboard_polling",
                    "por categoria no navegador (local)",
                    restart=False,
                    runtime="localStorage do navegador",
                ),
            ],
            "diagnosticos": [
                item(
                    "audio_diagnostics_enabled",
                    settings.audio_diagnostics_enabled,
                    env="PC_MUSIC_AUDIO_DIAGNOSTICS_ENABLED",
                ),
            ],
        },
    }


def register_dashboard_routes(app: Any, settings: AppConfig, require_local) -> None:
    from fastapi import HTTPException

    process_lock = threading.Lock()
    process_state: dict[str, Any] = {"process": None, "primed": False}

    async def read_body(request: Request) -> dict[str, Any]:
        length = request.headers.get("content-length")
        if length is not None and (not length.isdigit() or int(length) > MAX_BODY_BYTES):
            raise HTTPException(status_code=413, detail="Corpo da requisição grande demais.")
        raw = await request.body()
        if len(raw) > MAX_BODY_BYTES:
            raise HTTPException(status_code=413, detail="Corpo da requisição grande demais.")
        if not raw:
            return {}
        try:
            import json

            body = json.loads(raw)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="JSON inválido.") from exc
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="O corpo deve ser um objeto JSON.")
        return body

    def composer_attr(name: str) -> Any:
        return getattr(app.state.composer, name, None)

    def require_attr(name: str, message: str) -> Any:
        value = composer_attr(name)
        if value is None:
            raise HTTPException(status_code=503, detail=message)
        return value

    def remember(section: str, key: str | None, value: Any) -> dict[str, Any] | None:
        """Persist an accepted change; failures are reported in the response."""
        store = composer_attr("preferences_store")
        if store is None:
            return None
        try:
            store.update(section, key, value)
            return {"persisted": True}
        except (ValueError, OSError) as exc:
            return {"persisted": False, "reason": str(exc)}

    @app.get("/api/preferences")
    async def get_preferences(request: Request) -> dict[str, Any]:
        require_local(request)
        store = composer_attr("preferences_store")
        if store is None:
            return {"enabled": False, "reason": "PC_MUSIC_PREFERENCES_FILE=off ou sem aplicação"}
        return {
            "enabled": True,
            **store.snapshot(),
            "applied_at_start": composer_attr("preferences_applied"),
        }

    @app.delete("/api/preferences")
    async def reset_preferences(request: Request) -> dict[str, Any]:
        require_local(request)
        store = require_attr("preferences_store", "Persistência de preferências desativada.")
        try:
            result = store.reset()
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"Falha ao remover: {exc}") from exc
        result["note"] = "valores em execução permanecem até reiniciar"
        return result

    # ------------------------------------------------------------------ state

    @app.get("/api/state")
    async def get_state(request: Request) -> dict[str, Any]:
        require_local(request)
        composer = app.state.composer
        playback = composer_attr("playback_controller")
        audio = app.state.engine
        audio_summary = None
        diagnostics = getattr(audio, "get_diagnostics", None)
        if callable(diagnostics):
            snapshot = diagnostics()
            audio_summary = {
                "backend": snapshot.backend,
                "state": snapshot.state,
                "device": snapshot.device,
                "failure": snapshot.failure,
                "producer_alive": snapshot.producer_alive,
            }
        controls = getattr(audio, "current_controls", None)
        genre = None
        if callable(getattr(type(composer), "get_genre_snapshot", None)):
            genre_snapshot = composer.get_genre_snapshot()
            phrase = genre_snapshot.get("phrase") or {}
            genre = {
                "mode": genre_snapshot.get("mode"),
                "selected": genre_snapshot.get("selected_genre"),
                "playing": phrase.get("genre"),
                "label": phrase.get("genre_label"),
                "allowed": genre_snapshot.get("allowed"),
            }
        composer_state = None
        state_getter = getattr(composer, "state", None)
        if isinstance(state_getter, str):
            composer_state = state_getter
        return {
            "server_monotonic": time.monotonic(),
            "playback": None if playback is None else playback.state(),
            "audio": audio_summary,
            "audio_controls": controls() if callable(controls) else None,
            "composer_state": composer_state,
            "composition_mode": settings.composition.mode,
            "features": {
                "genres": settings.genres.enabled,
                "longform": settings.longform.enabled,
                "orchestration": settings.orchestration.enabled,
                "audio_diagnostics": settings.audio_diagnostics_enabled,
                "mixer": composer_attr("line_mixer") is not None,
                "events": composer_attr("event_timeline") is not None,
                "pcm_observation": callable(getattr(audio, "get_pcm_observation", None)),
            },
            "genre": genre,
            "bpm": getattr(composer, "bpm", None),
        }

    # ------------------------------------------------------------------ playback & master

    @app.post("/api/playback")
    async def control_playback(request: Request) -> dict[str, Any]:
        require_local(request)
        body = await read_body(request)
        action = body.get("action")
        playback = require_attr("playback_controller", "Controle de reprodução indisponível.")
        try:
            return playback.apply(action)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.get("/api/audio/controls")
    async def get_audio_controls(request: Request) -> dict[str, Any]:
        require_local(request)
        getter = getattr(app.state.engine, "current_controls", None)
        if not callable(getter):
            raise HTTPException(status_code=503, detail="Backend de áudio sem controles.")
        return getter()

    @app.put("/api/audio/master")
    async def set_master(request: Request) -> dict[str, Any]:
        require_local(request)
        body = await read_body(request)
        if set(body) - {"volume", "muted"} or not body:
            raise HTTPException(status_code=422, detail="Use volume e/ou muted.")
        audio = app.state.engine
        try:
            if "volume" in body:
                audio.set_master_volume(body["volume"])
            if "muted" in body:
                audio.set_muted(body["muted"])
        except AttributeError as exc:
            raise HTTPException(status_code=503, detail="Backend sem volume principal.") from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        result = audio.current_controls()
        if "volume" in body:
            # Mute is not persisted: start-up silence would look like a fault.
            result["preferences"] = remember("audio", "master_volume", body["volume"])
        return result

    @app.put("/api/audio/effects")
    async def set_effects(request: Request) -> dict[str, Any]:
        require_local(request)
        body = await read_body(request)
        effects = body.get("effects")
        confirm = body.get("confirm_limiter_off", False)
        if not isinstance(effects, list) or any(not isinstance(e, str) for e in effects):
            raise HTTPException(status_code=422, detail="effects precisa ser lista de nomes.")
        if not isinstance(confirm, bool):
            raise HTTPException(status_code=422, detail="confirm_limiter_off deve ser booleano.")
        if "limiter" not in effects and not confirm:
            raise HTTPException(
                status_code=409,
                detail="Remover o limiter exige confirm_limiter_off=true (proteção de saída).",
            )
        setter = getattr(app.state.engine, "set_effect_selection", None)
        if not callable(setter):
            raise HTTPException(status_code=503, detail="Backend sem seleção de efeitos.")
        try:
            setter(effects)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        result = app.state.engine.current_controls()
        # A selection without the limiter is refused by the store (never restored
        # at start-up without confirmation); the response says so.
        result["preferences"] = remember("audio", "effects", effects)
        return result

    @app.get("/api/audio/scope")
    async def get_scope(request: Request) -> dict[str, Any]:
        require_local(request)
        getter = getattr(app.state.engine, "get_pcm_observation", None)
        if not callable(getter):
            return {"available": False, "reason": "backend não expõe PCM", "levels": []}
        return pcm_analysis(getter())

    @app.get("/api/audio/engine")
    async def get_audio_engine(request: Request) -> dict[str, Any]:
        require_local(request)
        diagnostics = getattr(app.state.engine, "get_diagnostics", None)
        if not callable(diagnostics):
            raise HTTPException(status_code=503, detail="Backend de áudio indisponível.")
        snapshot = asdict(diagnostics())
        detail = getattr(app.state.engine, "get_diagnostic_state", None)
        extra = None
        if callable(detail):
            try:
                extra = detail()
            except Exception:
                extra = None
        return {
            "snapshot": snapshot,
            "detail": None
            if extra is None
            else {
                key: extra.get(key)
                for key in ("prebuffer", "command_queue", "render_timing", "pcm", "effects")
            },
            "latency_semantics": {
                "theoretical_block_latency_ms": "estimativa: um bloco / taxa de amostragem",
                "nominal_queued_audio_ms": "estimativa: áudio enfileirado no buffer",
                "device_reported_latency_seconds": "reportada pelo PortAudio (não medida)",
                "acoustic_latency": "não medida (exige captura acústica externa)",
            },
            "soundfont": None if settings.soundfont_path is None else settings.soundfont_path.name,
            "host_api": None,
            "device_recording": (
                app.state.engine.device_recording()
                if callable(getattr(app.state.engine, "device_recording", None))
                else None
            ),
        }

    # ------------------------------------------------------------------ mixer

    @app.get("/api/mixer")
    async def get_mixer(request: Request) -> dict[str, Any]:
        require_local(request)
        return require_attr("line_mixer", "Mixer indisponível.").lines()

    @app.put("/api/mixer/lines/{line_id}")
    async def set_mixer_line(line_id: str, request: Request) -> dict[str, Any]:
        require_local(request)
        mixer = require_attr("line_mixer", "Mixer indisponível.")
        body = await read_body(request)
        if not body or set(body) - {"muted", "volume", "pan", "reset"}:
            raise HTTPException(status_code=422, detail="Use muted, volume, pan ou reset.")
        from hardware_pulse.music.mixer import MixerError

        try:
            result: dict[str, Any] = {"line": line_id}
            if body.get("reset") is True:
                result["mix"] = mixer.reset_mix(line_id)
            if "muted" in body:
                result["mute"] = mixer.set_muted(line_id, body["muted"])
            if "volume" in body or "pan" in body:
                result["mix"] = mixer.set_mix(
                    line_id, volume=body.get("volume"), pan=body.get("pan")
                )
            change: dict[str, Any] = {}
            if body.get("reset") is True:
                change.update(volume=None, pan=None)
            change.update({k: body[k] for k in ("volume", "pan", "muted") if k in body})
            result["preferences"] = remember("mixer_line", line_id, change)
            return result
        except MixerError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.put("/api/mixer/solo")
    async def set_mixer_solo(request: Request) -> dict[str, Any]:
        require_local(request)
        mixer = require_attr("line_mixer", "Mixer indisponível.")
        body = await read_body(request)
        line = body.get("line")
        if "line" not in body or (line is not None and not isinstance(line, str)):
            raise HTTPException(status_code=422, detail="Informe line (id ou null).")
        from hardware_pulse.music.mixer import MixerError

        try:
            return mixer.set_solo(line)
        except MixerError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    # ------------------------------------------------------------------ events

    @app.get("/api/events")
    async def get_events(request: Request) -> dict[str, Any]:
        require_local(request)
        timeline = require_attr("event_timeline", "Registro de eventos indisponível.")
        try:
            after = int(request.query_params.get("after", "0"))
            limit = int(request.query_params.get("limit", "256"))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="after/limit inteiros.") from exc
        result = timeline.snapshot(after=max(0, after), limit=limit)
        peek = getattr(app.state.composer, "peek_planned", None)
        result["planned"] = peek(steps=32, limit=128) if callable(peek) else None
        result["planned_semantics"] = (
            "eventos planejados ainda não despachados; podem ser retirados em trocas de gênero"
        )
        scheduler = getattr(
            getattr(composer_attr("playback_controller"), "sequencer", None), "scheduler", None
        )
        result["current_beat"] = None
        if scheduler is not None:
            try:
                result["current_beat"] = scheduler.beat_at_time(time.monotonic())
            except Exception:
                result["current_beat"] = None
        return result

    # ------------------------------------------------------------------ telemetry

    @app.get("/api/telemetry/current")
    async def get_current_telemetry(request: Request) -> dict[str, Any]:
        require_local(request)
        monitor = app.state.monitor
        snapshot = monitor.get_snapshot()
        now = max(getattr(monitor, "clock", time.monotonic)(), snapshot.created_monotonic)
        data = snapshot.to_dict(now)
        prefixes = [p for p in request.query_params.get("prefixes", "").split(",") if p]
        if prefixes:
            data["metrics"] = [
                m for m in data["metrics"] if any(m["name"].startswith(p) for p in prefixes)
            ]
        return data

    @app.get("/api/telemetry/history")
    async def get_telemetry_history(request: Request) -> dict[str, Any]:
        require_local(request)
        getter = getattr(app.state.monitor, "get_history", None)
        if not callable(getter):
            raise HTTPException(status_code=503, detail="Histórico de telemetria indisponível.")
        names = [n for n in request.query_params.get("metrics", "").split(",") if n]
        if not names or len(names) > MAX_HISTORY_METRICS:
            raise HTTPException(
                status_code=422, detail=f"Informe de 1 a {MAX_HISTORY_METRICS} métricas."
            )
        try:
            points = int(request.query_params.get("points", "120"))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="points inteiro.") from exc
        now = getattr(app.state.monitor, "clock", time.monotonic)()
        raw = getattr(app.state.monitor, "get_history_entries", None)
        history = raw() if callable(raw) else getter()
        if history:
            last = history[-1]
            last_created = last[1] if callable(raw) else last.created_monotonic
            now = max(now, last_created)
        return telemetry_history(history, names, points, now)

    # ------------------------------------------------------------------ catalog

    @app.get("/api/catalog")
    async def get_catalog(request: Request) -> dict[str, Any]:
        require_local(request)
        from hardware_pulse.music.genres.profiles import GENRES
        from hardware_pulse.music.orchestration.catalog import (
            FAMILY_ORDER,
            GM_PERCUSSION_NOTES,
            GM_PROGRAMS,
        )
        from hardware_pulse.music.orchestration.profiles import INSTRUMENT_PROFILES

        profiles = {
            str(p.program_index_0_based): {
                "range": list(p.recommended_range),
                "register": list(p.preferred_register),
                "melodic": p.melodic,
                "harmonic": p.harmonic,
                "rhythmic": p.rhythmic,
                "sustains": p.sustains,
                "polyphony": p.recommended_polyphony,
                "roles": _plain(p.compatible_roles),
                "articulations": sorted({_plain(a.articulation) for a in p.articulations}),
                "heuristic": p.values_are_heuristics,
            }
            for p in INSTRUMENT_PROFILES
        }
        programs_detail = getattr(app.state.engine, "channel_program_details", None)
        effective = {}
        if callable(programs_detail):
            for channel, item in programs_detail().items():
                effective[str(channel)] = {
                    "requested": item.get("requested_program_index_0_based"),
                    "effective": item.get("program_index_0_based"),
                    "verified": item.get("verified"),
                    "preset": item.get("soundfont_preset"),
                    "status": item.get("selection_status"),
                }
        return {
            "families": [family.value for family in FAMILY_ORDER],
            "programs": [
                {
                    "index_0_based": p.index_0_based,
                    "number_1_based": p.number_1_based,
                    "name": p.name,
                    "family": p.family.value,
                }
                for p in GM_PROGRAMS
            ],
            "profiles": profiles,
            "percussion": [
                {k: (v.value if hasattr(v, "value") else v) for k, v in asdict(n).items()}
                for n in GM_PERCUSSION_NOTES
            ],
            "genre_roles": {
                name: [
                    {
                        "role": r.role,
                        "function": r.function,
                        "strategy": r.strategy,
                        "channel_0_based": r.channel,
                        "programs": list(r.programs),
                        "register": list(r.register),
                        "articulations": list(r.articulations),
                        "percussion": r.percussion,
                    }
                    for r in profile.roles
                ]
                for name, profile in GENRES.items()
            },
            "soundfont_availability": effective,
            "availability_semantics": (
                "catálogo teórico GM; disponibilidade real só para canais já carregados no "
                "FluidSynth (verified)"
            ),
        }

    # ------------------------------------------------------------------ performance

    @app.get("/api/performance")
    async def get_performance(request: Request) -> dict[str, Any]:
        require_local(request)
        import psutil

        with process_lock:
            if process_state["process"] is None:
                process_state["process"] = psutil.Process(os.getpid())
            process = process_state["process"]
            cpu = process.cpu_percent(None)
            warming = not process_state["primed"]
            process_state["primed"] = True
            memory = process.memory_info().rss
            threads = process.num_threads()
        composer = app.state.composer
        planning = None
        if callable(getattr(type(composer), "get_longform_snapshot", None)):
            snapshot = composer.get_longform_snapshot()
            planning = {
                "phrase": snapshot["engine"]["planning"],
                "director": snapshot["engine"]["director_planning"],
                "planning_gaps": snapshot["engine"]["planning_gaps"],
                "failures": snapshot["engine"]["failures"],
            }
        elif callable(getattr(type(composer), "get_genre_snapshot", None)):
            snapshot = composer.get_genre_snapshot()
            planning = {
                "phrase": snapshot["planning"],
                "planning_gaps": snapshot["planning_gaps"],
                "failures": snapshot["failures"],
            }
        sequencer = getattr(composer_attr("playback_controller"), "sequencer", None)
        scheduler = getattr(sequencer, "scheduler", None)
        audio = getattr(app.state.engine, "get_diagnostics", None)
        lifecycle = getattr(app.state.engine, "event_lifecycle_counters", None)
        sched = None if scheduler is None else scheduler.snapshot()
        engine_counts = lifecycle() if callable(lifecycle) else {}
        event_counters = {
            "accepted": getattr(sched, "events_accepted", None),
            "dropped_late": getattr(sched, "late_note_ons_dropped", None),
            "cancelled": getattr(sched, "cancelled_events", None),
            "dispatched": getattr(sched, "note_ons", None),
            "suppressed": getattr(app.state.engine, "_suppressed_note_ons", None),
            "applied_to_synth": engine_counts.get("note_ons_applied"),
            "rendered": engine_counts.get("note_ons_rendered"),
            "consumed_by_device": engine_counts.get("note_ons_consumed"),
            "semantics": (
                "accepted: eventos aceitos na fila do scheduler; dropped_late: note-ons "
                "descartados por atraso (nunca contados como despachados); dispatched: "
                "note-ons entregues ao backend; suppressed: recusados no synth (mute/"
                "programa); applied_to_synth: note-ons executados no FluidSynth; rendered: "
                "incluídos num bloco PCM sintetizado; consumed_by_device: bloco já lido pelo "
                "callback do dispositivo (None sem saída de áudio). O planejado está em "
                "/api/studio (planned)."
            ),
        }
        return {
            "event_counters": event_counters,
            "process": {
                "cpu_percent_one_core": None if warming else cpu,
                "cpu_status": "WARMING_UP" if warming else "AVAILABLE",
                "logical_cpus": psutil.cpu_count(),
                "rss_bytes": memory,
                "threads": threads,
                "semantics": "CPU do processo em % de um núcleo (pode passar de 100%)",
            },
            "planning": planning,
            "scheduler": None if sched is None else asdict(sched),
            "sequencer": None if sequencer is None else asdict(sequencer.snapshot()),
            "audio": None if not callable(audio) else asdict(audio()),
        }

    # ------------------------------------------------------------------ settings

    @app.get("/api/settings")
    async def get_settings(request: Request) -> dict[str, Any]:
        require_local(request)
        result = describe_settings(settings)
        getter = getattr(app.state.composer, "get_longform_settings", None)
        result["longform_runtime"] = getter() if callable(getter) else None
        return result

    if settings.longform.enabled:

        @app.put("/api/longform/settings")
        async def update_longform_settings(request: Request) -> dict[str, Any]:
            require_local(request)
            updater = getattr(app.state.composer, "update_longform_settings", None)
            if not callable(updater):
                raise HTTPException(status_code=409, detail="Composição de longo prazo inativa.")
            body = await read_body(request)
            if not body:
                raise HTTPException(status_code=422, detail="Nenhuma alteração informada.")
            try:
                result = updater(body)
            except (ValueError, TypeError) as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            if isinstance(result, dict):
                result = {**result, "preferences": remember("longform", None, body)}
            return result

        @app.post("/api/genre/cancel")
        async def cancel_genre(request: Request) -> dict[str, Any]:
            require_local(request)
            cancel = getattr(app.state.composer, "cancel_genre_transition", None)
            if not callable(cancel):
                raise HTTPException(status_code=409, detail="Cancelamento não suportado.")
            return cancel()
