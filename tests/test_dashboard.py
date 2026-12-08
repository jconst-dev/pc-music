"""Phase 12 dashboard: API contracts, controls, mixer, security and bounded buffers."""

import asyncio
import json
import math
import time
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi import HTTPException
from starlette.requests import Request

import hardware_pulse.audio.audio_engine as audio_engine_module
from hardware_pulse.api.dashboard import (
    MAX_BODY_BYTES,
    MAX_HISTORY_POINTS,
    describe_settings,
    pcm_analysis,
    telemetry_history,
)
from hardware_pulse.api.server import create_app
from hardware_pulse.config import (
    AppConfig,
    CompositionConfig,
    GenreConfig,
    LongFormConfig,
    MusicConfig,
)
from hardware_pulse.music.event_timeline import EventTimeline
from hardware_pulse.music.events import MusicalEvent
from hardware_pulse.music.genres import GenreComposerEngine
from hardware_pulse.music.genres.profiles import ROLE_CHANNELS
from hardware_pulse.music.longform import LongFormComposerEngine
from hardware_pulse.music.mixer import LineMixer, MixerError
from hardware_pulse.music.playback import PlaybackController
from hardware_pulse.telemetry.models import MetricStatus
from test_api import StubMonitor
from test_audio_runtime import (
    FakeEffects,
    FakeNativeSynth,
    FakeProcessor,
    FakeSoundDevice,
)

# --------------------------------------------------------------------------- helpers


def request(
    method, path, body=None, *, query="", headers=None, client=("127.0.0.1", 9000), raw=None
):
    payload = raw if raw is not None else (b"" if body is None else json.dumps(body).encode())
    headers = dict(headers or {})
    host = headers.pop("host", "127.0.0.1:8321")
    request_headers = [(b"host", host.encode())]
    if payload:
        request_headers.append((b"content-type", b"application/json"))
        request_headers.append((b"content-length", str(len(payload)).encode()))
    for name, value in (headers or {}).items():
        request_headers.append((name.lower().encode(), value.encode()))

    async def receive():
        return {"type": "http.request", "body": payload, "more_body": False}

    return Request(
        {
            "type": "http",
            "method": method,
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": query.encode(),
            "headers": request_headers,
            "client": client,
            "server": ("127.0.0.1", 8321),
        },
        receive,
    )


def endpoint(app, path, method="GET"):
    return next(
        route.endpoint
        for route in app.routes
        if getattr(route, "path", None) == path and method in getattr(route, "methods", ())
    )


def call(app, method, path, body=None, *, query="", path_params=None, **kwargs):
    handler = endpoint(app, path, method)
    req = request(method, path, body, query=query, **kwargs)
    if path_params:
        return asyncio.run(handler(request=req, **path_params))
    return asyncio.run(handler(req))


class RecordingAudio:
    """Audio backend double that records channel commands (no synthesis)."""

    def __init__(self):
        self.channel_mutes: list[tuple[int, bool]] = []
        self.master = 0.25
        self.muted = False
        self.effects = ["limiter"]
        self.all_off = 0

    def set_channel_muted(self, channel, muted):
        self.channel_mutes.append((channel, muted))

    def muted_channels(self):
        state = {}
        for channel, muted in self.channel_mutes:
            state[channel] = muted
        return {channel for channel, muted in state.items() if muted}

    def active_notes_by_channel(self):
        return {}

    def channel_program_details(self):
        return {}

    def all_notes_off(self):
        self.all_off += 1

    def set_master_volume(self, volume):
        if (
            isinstance(volume, bool)
            or not isinstance(volume, (int, float))
            or not 0 <= volume <= 0.5
        ):
            raise ValueError("volume fora do intervalo.")
        self.master = float(volume)

    def set_muted(self, muted):
        if not isinstance(muted, bool):
            raise ValueError("muted precisa ser booleano.")
        self.muted = muted

    def set_effect_selection(self, effects):
        self.effects = list(effects)

    def current_controls(self):
        return {
            "master_volume": self.master,
            "master_volume_range": [0.0, 0.5],
            "muted": self.muted,
            "effects_enabled": True,
            "effects_selected": list(self.effects),
            "effects_available": ["limiter"],
        }


@dataclass
class FakeSchedulerSnapshot:
    paused: bool


class FakeScheduler:
    def __init__(self):
        self.paused = False

    def snapshot(self):
        return FakeSchedulerSnapshot(self.paused)

    def beat_at_time(self, _instant):
        return 4.0


@dataclass
class FakeSequencerSnapshot:
    steps_scheduled: int = 0
    steps_skipped: int = 0
    next_step: int = 0


class FakeSequencer:
    def __init__(self):
        self.scheduler = FakeScheduler()

    def snapshot(self):
        return FakeSequencerSnapshot()

    def pause(self):
        self.scheduler.paused = True

    def resume(self):
        self.scheduler.paused = False


def make_genre_engine(genre="jazz"):
    return GenreComposerEngine(
        MusicConfig(),
        CompositionConfig(mode="autonomous", seed=5),
        GenreConfig(enabled=True, genre=genre),
    )


def wire(app, composer, audio):
    composer.event_timeline = EventTimeline(capacity=64)
    composer.line_mixer = LineMixer(composer, audio)
    composer.playback_controller = PlaybackController(audio)
    composer.playback_controller.attach(FakeSequencer())
    app.state.engine = audio


@pytest.fixture
def genre_app():
    composer = make_genre_engine()
    composer.start()
    audio = RecordingAudio()
    config = AppConfig(
        composition=CompositionConfig(mode="autonomous"), genres=GenreConfig(enabled=True)
    )
    app = create_app(engine=audio, composer=composer, monitor=StubMonitor(), config=config)
    wire(app, composer, audio)
    try:
        yield app, composer, audio
    finally:
        composer.stop()


def event(index, *, role="melody", channel=3):
    return MusicalEvent(
        event_id=f"e{index}",
        instrument="lead",
        pitch=60 + index % 12,
        velocity=80,
        start_beat=float(index),
        duration_beats=0.5,
        channel=channel,
        role=role,
    )


# --------------------------------------------------------------------------- pure helpers


def snapshot_with(value, status=MetricStatus.AVAILABLE, created=0.0):
    sample = SimpleNamespace(
        name="cpu.utilization.total_percent",
        device_id=None,
        unit="percent",
        value=value,
        status=status,
    )
    return SimpleNamespace(
        created_monotonic=created, metrics=() if value == "absent" else (sample,)
    )


def test_history_keeps_gaps_as_null_and_never_interpolates() -> None:
    history = (
        snapshot_with(10.0, created=1.0),
        snapshot_with(None, MetricStatus.UNAVAILABLE, created=2.0),
        snapshot_with("absent", created=3.0),
        snapshot_with(55.0, MetricStatus.STALE, created=3.5),
        snapshot_with(30.0, created=4.0),
    )
    result = telemetry_history(history, ["cpu.utilization.total_percent"], 100, now=4.0)
    points = result["series"]["cpu.utilization.total_percent"]["points"]
    # A stale value is not shown as if it were current.
    assert [p["v"] for p in points] == [10.0, None, None, None, 30.0]
    assert [p["s"] for p in points] == [
        "AVAILABLE",
        "UNAVAILABLE",
        "MISSING",
        "STALE",
        "AVAILABLE",
    ]
    assert points[-1]["t"] == 0.0


def test_history_is_bounded_and_downsampled() -> None:
    history = tuple(snapshot_with(float(i), created=float(i)) for i in range(2000))
    result = telemetry_history(history, ["cpu.utilization.total_percent"], 10_000, now=1999.0)
    points = result["series"]["cpu.utilization.total_percent"]["points"]
    assert len(points) <= MAX_HISTORY_POINTS
    assert points[-1]["v"] == 1999.0  # most recent sample is always kept
    assert result["stride"] >= 4


def test_pcm_analysis_reports_unavailable_without_rendered_blocks() -> None:
    result = pcm_analysis({"sample_rate": 44100, "blocks": (), "levels": (), "clipped_samples": 0})
    assert result["available"] is False
    assert "reason" in result
    assert "waveform" not in result and "spectrum" not in result


def test_pcm_analysis_measures_real_samples() -> None:
    rate = 44100
    t = np.arange(2048) / rate
    tone = (0.5 * np.sin(2 * math.pi * 1000 * t)).astype(np.float32)
    stereo = np.repeat(tone, 2).astype(np.float32).tobytes()
    result = pcm_analysis(
        {
            "sample_rate": rate,
            "blocks": ((time.monotonic(), stereo, 2),),
            "levels": ((1.0, 0.5, 0.35),),
            "clipped_samples": 0,
        }
    )
    assert result["available"] is True
    assert result["peak"] == pytest.approx(0.5, abs=0.01)
    assert result["rms_dbfs"] == pytest.approx(20 * math.log10(0.5 / math.sqrt(2)), abs=0.5)
    loudest = max((b for b in result["spectrum"] if b["db"] is not None), key=lambda b: b["db"])
    assert loudest["low_hz"] <= 1000 < loudest["high_hz"]
    assert len(result["waveform"]["min"]) == len(result["waveform"]["max"])


def test_settings_are_categorised_read_only_and_hide_paths(tmp_path: Path) -> None:
    soundfont = tmp_path / "private-dir" / "font.sf2"
    soundfont.parent.mkdir()
    soundfont.touch()
    described = describe_settings(AppConfig(soundfont_path=soundfont))
    text = json.dumps(described)
    assert "private-dir" not in text and "font.sf2" in text
    assert set(described["categories"]) >= {"geral", "telemetria", "composicao", "audio", "dsp"}
    for items in described["categories"].values():
        for item in items:
            assert {"name", "value", "restart_required", "runtime_control"} <= set(item)


# --------------------------------------------------------------------------- timeline


def test_event_timeline_is_bounded_and_cursor_based() -> None:
    timeline = EventTimeline(capacity=16)
    timeline.observe(tuple(event(i) for i in range(40)), absolute_step=7)
    snapshot = timeline.snapshot(after=0, limit=1000)
    assert len(snapshot["events"]) == 16
    assert snapshot["total_dispatched"] == 40
    assert snapshot["events"][-1]["sequence"] == 40
    assert all(item["status"] == "dispatched" for item in snapshot["events"])
    newer = timeline.snapshot(after=38)
    assert [item["sequence"] for item in newer["events"]] == [39, 40]
    with pytest.raises(ValueError):
        EventTimeline(capacity=4)


# --------------------------------------------------------------------------- mixer


def test_mixer_ids_are_stable_across_formations_and_genres() -> None:
    maps = []
    for genre in ("jazz", "metal", "classical"):
        engine = make_genre_engine(genre)
        maps.append(LineMixer(engine, RecordingAudio()).channel_map())
    assert maps[0] == maps[1] == maps[2]
    assert maps[0] == {f"line:{role}": channel for role, channel in ROLE_CHANNELS.items()}


def test_mixer_solo_and_mute_send_only_changed_channels() -> None:
    audio = RecordingAudio()
    mixer = LineMixer(make_genre_engine(), audio)
    result = mixer.set_solo("line:bass")
    muted = {change["channel_0_based"] for change in result["changed"]}
    assert muted == set(ROLE_CHANNELS.values()) - {ROLE_CHANNELS["bass"]}
    assert audio.muted_channels() == muted

    sent = len(audio.channel_mutes)
    assert mixer.set_solo("line:bass")["changed"] == []  # idempotent
    assert len(audio.channel_mutes) == sent

    mixer.set_muted("line:bass", True)
    assert ROLE_CHANNELS["bass"] in audio.muted_channels()
    mixer.set_solo(None)
    mixer.set_muted("line:bass", False)
    assert audio.muted_channels() == set()


def test_mixer_rejects_unknown_lines_and_invalid_values() -> None:
    mixer = LineMixer(make_genre_engine(), RecordingAudio())
    with pytest.raises(MixerError):
        mixer.set_muted("line:kazoo", True)
    with pytest.raises(MixerError):
        mixer.set_muted("line:bass", "yes")
    with pytest.raises(MixerError):
        mixer.set_mix("line:bass", volume=200)
    with pytest.raises(MixerError):
        mixer.set_mix("line:bass", pan=True)


def test_mix_override_changes_only_events_dispatched_after_it() -> None:
    engine = make_genre_engine("lofi")
    engine.start()
    try:
        mixer = LineMixer(engine, RecordingAudio())
        mixer.set_mix("line:bass", volume=33, pan=20)
        events = []
        for step in range(64):
            deadline = time.monotonic() + 5
            while engine._planned_until_step <= step and time.monotonic() < deadline:
                time.sleep(0.005)
            events.extend(engine.get_next_step(step % 16))
        bass = [e for e in events if e.channel == ROLE_CHANNELS["bass"]]
        others = [e for e in events if e.channel != ROLE_CHANNELS["bass"]]
        assert bass and all(e.channel_volume == 33 and e.channel_pan == 20 for e in bass)
        assert all(e.channel_volume != 33 or e.channel_pan != 20 for e in others)
        mixer.reset_mix("line:bass")
        assert engine._mix_overrides == {}
    finally:
        engine.stop()


def test_channel_mute_on_real_audio_engine_releases_notes_and_blocks_new_ones(
    tmp_path, monkeypatch
) -> None:
    soundfont = tmp_path / "test.sf2"
    soundfont.touch()
    native = FakeNativeSynth(44_100, soundfont)
    monkeypatch.setattr(audio_engine_module, "FluidSynthPCM", lambda *args: native)
    monkeypatch.setattr(audio_engine_module, "StatefulEffects", lambda rate: FakeEffects())
    monkeypatch.setattr(audio_engine_module, "PCMProcessor", FakeProcessor)
    monkeypatch.setattr(audio_engine_module, "load_sounddevice", lambda: FakeSoundDevice())
    monkeypatch.setattr(
        audio_engine_module,
        "validate_output_device",
        lambda sounddevice, device, audio_format: ({"max_output_channels": 2}, "test", 1),
    )
    audio = audio_engine_module.AudioEngine(
        AppConfig(
            soundfont_path=soundfont,
            audio_prebuffer_blocks=1,
            audio_queue_blocks=2,
            buffer_size=128,
        )
    )
    try:
        audio.play_note("bass", 40, 90)

        def wait(predicate):
            deadline = time.monotonic() + 1.0
            while not predicate() and time.monotonic() < deadline:
                time.sleep(0.002)
            return predicate()

        assert wait(lambda: ("on", 2, 40, 90) in native.calls)
        assert wait(lambda: audio.active_notes_by_channel().get(2) == 1)

        mixer = LineMixer(make_genre_engine(), audio)
        mixer.set_solo("line:melody")
        assert wait(lambda: ("off", 2, 40) in native.calls), "nota presa no canal silenciado"
        assert wait(lambda: 2 in audio.muted_channels())
        assert audio.active_notes_by_channel().get(2, 0) == 0

        before = len(native.calls)
        audio.play_note("bass", 43, 90)
        time.sleep(0.05)
        assert not any(c[0] == "on" and c[1] == 2 for c in native.calls[before:])

        mixer.set_solo(None)
        assert wait(lambda: 2 not in audio.muted_channels())
        observation = audio.get_pcm_observation()
        assert observation["sample_rate"] == 44_100
        assert len(observation["blocks"]) <= 8
        assert len(observation["levels"]) <= 1200
    finally:
        audio.shutdown()


# --------------------------------------------------------------------------- playback


def test_playback_state_is_read_back_from_the_scheduler() -> None:
    audio = RecordingAudio()
    playback = PlaybackController(audio)
    assert playback.state()["state"] == "initializing"
    with pytest.raises(RuntimeError):
        playback.apply("pause")
    playback.attach(FakeSequencer())
    assert playback.apply("pause")["state"] == "paused"
    assert playback.apply("resume")["state"] == "playing"
    assert playback.apply("stop")["state"] == "stopped"
    assert audio.all_off == 1
    assert playback.apply("play")["state"] == "playing"
    with pytest.raises(ValueError):
        playback.apply("rewind")


# --------------------------------------------------------------------------- API


def test_state_and_playback_routes(genre_app) -> None:
    app, _composer, _audio = genre_app
    state = call(app, "GET", "/api/state")
    assert state["playback"]["state"] == "playing"
    assert state["features"]["mixer"] and state["features"]["events"]
    assert state["genre"]["selected"] == "jazz"
    paused = call(app, "POST", "/api/playback", {"action": "pause"})
    assert paused["state"] == "paused"
    assert call(app, "GET", "/api/state")["playback"]["state"] == "paused"
    with pytest.raises(HTTPException) as error:
        call(app, "POST", "/api/playback", {"action": "explode"})
    assert error.value.status_code == 422


def test_master_volume_validates_and_returns_confirmed_controls(genre_app) -> None:
    app, _composer, audio = genre_app
    result = call(app, "PUT", "/api/audio/master", {"volume": 0.4, "muted": True})
    assert result["master_volume"] == 0.4 and result["muted"] is True
    assert audio.master == 0.4
    for bad in ({"volume": 2}, {"volume": "x"}, {"muted": "no"}, {}, {"gain": 1}):
        with pytest.raises(HTTPException) as error:
            call(app, "PUT", "/api/audio/master", bad)
        assert error.value.status_code == 422


def test_effects_route_protects_limiter(genre_app) -> None:
    app, _composer, audio = genre_app
    with pytest.raises(HTTPException) as error:
        call(app, "PUT", "/api/audio/effects", {"effects": ["reverb"]})
    assert error.value.status_code == 409
    assert audio.effects == ["limiter"]
    call(app, "PUT", "/api/audio/effects", {"effects": [], "confirm_limiter_off": True})
    assert audio.effects == []
    with pytest.raises(HTTPException) as error:
        call(app, "PUT", "/api/audio/effects", {"effects": "limiter"})
    assert error.value.status_code == 422


def test_mixer_routes(genre_app) -> None:
    app, _composer, audio = genre_app
    mixer = call(app, "GET", "/api/mixer")
    assert mixer["source"] == "genre"
    assert "não é mixagem PCM" in mixer["control_semantics"]
    assert {line["id"] for line in mixer["lines"]} == {f"line:{r}" for r in ROLE_CHANNELS}
    call(app, "PUT", "/api/mixer/solo", {"line": "line:melody"})
    assert ROLE_CHANNELS["melody"] not in audio.muted_channels()
    assert ROLE_CHANNELS["bass"] in audio.muted_channels()
    call(app, "PUT", "/api/mixer/solo", {"line": None})
    assert audio.muted_channels() == set()
    result = call(
        app,
        "PUT",
        "/api/mixer/lines/{line_id}",
        {"volume": 50},
        path_params={"line_id": "line:pad"},
    )
    assert result["mix"]["volume"] == 50
    for body, params in (
        ({"muted": True}, {"line_id": "line:nope"}),
        ({"volume": 999}, {"line_id": "line:pad"}),
        ({"bogus": 1}, {"line_id": "line:pad"}),
    ):
        with pytest.raises(HTTPException) as error:
            call(app, "PUT", "/api/mixer/lines/{line_id}", body, path_params=params)
        assert error.value.status_code == 422
    with pytest.raises(HTTPException) as error:
        call(app, "PUT", "/api/mixer/solo", {})
    assert error.value.status_code == 422


def test_events_route_separates_dispatched_and_planned(genre_app) -> None:
    app, composer, _audio = genre_app
    composer.event_timeline.observe((event(1), event(2)), absolute_step=3)
    result = call(app, "GET", "/api/events", query="after=1&limit=10")
    assert [item["sequence"] for item in result["events"]] == [2]
    assert all(item["status"] == "dispatched" for item in result["events"])
    assert all(item["status"] == "planned" for item in result["planned"])
    assert result["current_beat"] == 4.0
    with pytest.raises(HTTPException):
        call(app, "GET", "/api/events", query="after=abc")


def test_catalog_route_lists_gm_programs_families_and_percussion(genre_app) -> None:
    app, _composer, _audio = genre_app
    catalog = call(app, "GET", "/api/catalog")
    assert len(catalog["programs"]) == 128
    assert len(catalog["families"]) == 16
    assert len(catalog["percussion"]) >= 40
    assert set(catalog["genre_roles"]) >= {"jazz", "metal", "classical"}
    json.dumps(catalog)  # JSON-safe (no frozensets/enums)


def test_telemetry_routes_validate_inputs(genre_app) -> None:
    app, _composer, _audio = genre_app
    for query in ("", "metrics=" + ",".join(f"m{i}" for i in range(20)), "metrics=a&points=x"):
        with pytest.raises(HTTPException) as error:
            call(app, "GET", "/api/telemetry/history", query=query)
        assert error.value.status_code in {422, 503}
    current = call(app, "GET", "/api/telemetry/current", query="prefixes=cpu.")
    assert all(m["name"].startswith("cpu.") for m in current["metrics"])


def test_stats_can_omit_telemetry_and_compact_mapping(genre_app) -> None:
    app, _composer, _audio = genre_app
    handler = endpoint(app, "/api/stats")
    stats = asyncio.run(handler(telemetry=False, compact=True))
    assert stats["telemetry"] is None
    assert "genre" in stats and "music" in stats


def test_scope_route_reports_unavailable_instead_of_zero(genre_app) -> None:
    app, _composer, _audio = genre_app
    scope = call(app, "GET", "/api/audio/scope")
    assert scope["available"] is False


def test_mutating_routes_reject_foreign_origin_remote_client_and_big_bodies(genre_app) -> None:
    app, _composer, audio = genre_app
    mutating = [
        ("POST", "/api/playback", {"action": "pause"}),
        ("PUT", "/api/audio/master", {"volume": 0.1}),
        ("PUT", "/api/audio/effects", {"effects": ["limiter"]}),
        ("PUT", "/api/mixer/solo", {"line": None}),
    ]
    for method, path, body in mutating:
        with pytest.raises(HTTPException) as error:
            call(app, method, path, body, headers={"origin": "http://evil.example"})
        assert error.value.status_code == 403
        with pytest.raises(HTTPException) as error:
            call(app, method, path, body, client=("203.0.113.9", 4000))
        assert error.value.status_code == 403
    huge = b'{"action": "' + b"a" * (MAX_BODY_BYTES + 10) + b'"}'
    with pytest.raises(HTTPException) as error:
        asyncio.run(
            endpoint(app, "/api/playback", "POST")(request("POST", "/api/playback", raw=huge))
        )
    assert error.value.status_code == 413
    with pytest.raises(HTTPException) as error:
        asyncio.run(
            endpoint(app, "/api/playback", "POST")(request("POST", "/api/playback", raw=b"[1, 2]"))
        )
    assert error.value.status_code == 400
    assert audio.master == 0.25  # nothing applied by rejected requests


def test_routes_reject_dns_rebinding_host(genre_app) -> None:
    app, _composer, _audio = genre_app
    for method, path, body in (
        ("GET", "/api/state", None),
        ("GET", "/api/mixer", None),
        ("POST", "/api/playback", {"action": "pause"}),
    ):
        with pytest.raises(HTTPException) as error:
            call(app, method, path, body, headers={"host": "attacker.example:8321"})
        assert error.value.status_code == 403
    assert call(app, "GET", "/api/state", headers={"host": "localhost:8321"})["playback"]


def test_read_routes_are_local_only(genre_app) -> None:
    app, _composer, _audio = genre_app
    for path in ("/api/state", "/api/mixer", "/api/catalog", "/api/settings", "/api/performance"):
        with pytest.raises(HTTPException) as error:
            call(app, "GET", path, client=("198.51.100.4", 5000))
        assert error.value.status_code == 403


def test_performance_route_marks_first_cpu_reading_as_warming_up(genre_app) -> None:
    app, _composer, _audio = genre_app
    first = call(app, "GET", "/api/performance")
    assert first["process"]["cpu_status"] == "WARMING_UP"
    assert first["process"]["cpu_percent_one_core"] is None
    second = call(app, "GET", "/api/performance")
    assert second["process"]["cpu_status"] == "AVAILABLE"
    assert second["process"]["rss_bytes"] > 0
    assert set(second["event_counters"]) >= {
        "accepted",
        "dropped_late",
        "dispatched",
        "applied_to_synth",
        "rendered",
        "consumed_by_device",
        "semantics",
    }


# --------------------------------------------------------------------------- long form


def make_longform():
    return LongFormComposerEngine(
        None,
        CompositionConfig(mode="autonomous"),
        GenreConfig(enabled=True, genre="classical"),
        LongFormConfig(enabled=True, target_minutes=1.5),
        seed=11,
    )


def test_longform_settings_report_when_each_change_applies() -> None:
    engine = make_longform()
    settings = engine.get_longform_settings()
    assert settings["persistent"] is False
    result = engine.update_longform_settings(
        {"form": "rondo", "allow_modulation": False, "seed": 99}
    )
    scopes = LongFormComposerEngine.SETTING_SCOPES
    assert result["applies_from"] == {
        name: scopes[name] for name in ("form", "allow_modulation", "seed")
    }
    assert scopes["form"] == "próxima composição"
    assert "próxima seção" in scopes["allow_modulation"]
    assert engine.get_longform_settings()["form"] == "rondo"
    assert engine.director.base_seed == 99
    for bad in ({"form": "sonata"}, {"target_minutes": -1}, {"unknown": 1}):
        with pytest.raises((ValueError, TypeError)):
            engine.update_longform_settings(bad)
    assert engine.get_longform_settings()["form"] == "rondo"


def test_cancel_genre_transition_without_pending_transition() -> None:
    engine = make_longform()
    result = engine.cancel_genre_transition()
    assert result["cancelled"] is False


def test_longform_routes(genre_app) -> None:
    composer = make_longform()
    config = AppConfig(
        composition=CompositionConfig(mode="autonomous"),
        genres=GenreConfig(enabled=True),
        longform=LongFormConfig(enabled=True),
    )
    audio = RecordingAudio()
    app = create_app(engine=audio, composer=composer, monitor=StubMonitor(), config=config)
    wire(app, composer, audio)
    result = call(app, "PUT", "/api/longform/settings", {"rest_bars": 4})
    assert result["applies_from"]["rest_bars"]
    with pytest.raises(HTTPException) as error:
        call(app, "PUT", "/api/longform/settings", {"form": "sonata"})
    assert error.value.status_code == 422
    assert call(app, "POST", "/api/genre/cancel")["cancelled"] is False
    settings = call(app, "GET", "/api/settings")
    assert settings["longform_runtime"]["rest_bars"] == 4


def test_pcm_analysis_does_not_cancel_anti_phase_stereo() -> None:
    import numpy as np

    rate = 44100
    t = np.arange(2048) / rate
    tone = (0.5 * np.sin(2 * np.pi * 1000 * t)).astype(np.float32)
    anti = np.column_stack([tone, -tone]).astype(np.float32).tobytes()
    result = pcm_analysis(
        {"sample_rate": rate, "blocks": ((0.0, anti, 2),), "levels": (), "clipped_samples": 0}
    )
    assert result["available"] is True
    assert result["channels"] == 2
    assert result["peak"] == pytest.approx(0.5, abs=0.01)
    assert result["rms"] == pytest.approx(0.5 / np.sqrt(2), abs=0.01)
    assert result["stereo_correlation"] == pytest.approx(-1.0, abs=1e-3)
    loudest = max(result["spectrum"], key=lambda band: band["db"] or -999)
    assert loudest["low_hz"] <= 1000 < loudest["high_hz"]
    assert loudest["db"] > -20
    assert max(result["waveform"]["max"]) == pytest.approx(0.5, abs=0.01)


def test_mixer_joins_effective_program_without_guessing() -> None:
    from hardware_pulse.music.mixer import _matches

    requested = {"program_index_0_based": 33}
    assert _matches(None, {"program_index_0_based": 33}) is None
    assert _matches(requested, None) is None
    assert _matches(requested, {"program_index_0_based": 33, "verified": True, "available": True})
    assert (
        _matches(requested, {"program_index_0_based": 0, "verified": True, "available": True})
        is False
    )
    assert (
        _matches(requested, {"program_index_0_based": 33, "verified": False, "available": True})
        is False
    )
