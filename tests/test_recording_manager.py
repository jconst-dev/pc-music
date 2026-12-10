"""Recording manager, library safety, recovery, offline render and API."""

import io
import json
import os
import threading
import time
from types import SimpleNamespace

import mido
import numpy as np
import pytest

from hardware_pulse.music.controls import bend
from hardware_pulse.music.events import MusicalEvent
from hardware_pulse.recording.journal import read_journal
from hardware_pulse.recording.library import (
    AUDIO,
    JOURNAL,
    LibraryError,
    RecordingLibrary,
)
from hardware_pulse.recording.manager import RecordingManager, RecordingStateError
from hardware_pulse.recording.model import build_model
from hardware_pulse.recording.renderer import RenderCancelled, render_session
from hardware_pulse.recording.wavio import IncrementalWavWriter, inspect_wav


class Response:
    def __init__(self, status, headers, content):
        self.status_code = status
        self.headers = headers
        self.content = content

    def json(self):
        return json.loads(self.content)


class AsgiClient:
    """Minimal in-process ASGI client (httpx is not a project dependency)."""

    def __init__(self, app):
        self.app = app

    def request(self, method, url, json_body=None, headers=None):
        import asyncio
        from urllib.parse import urlsplit

        parts = urlsplit(url)
        body = b"" if json_body is None else json.dumps(json_body).encode()
        raw_headers = [(b"host", b"127.0.0.1:8321")]
        if json_body is not None:
            raw_headers += [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ]
        for key, value in (headers or {}).items():
            raw_headers.append((key.lower().encode(), value.encode()))
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": parts.path,
            "raw_path": parts.path.encode(),
            "query_string": parts.query.encode(),
            "headers": raw_headers,
            "client": ("127.0.0.1", 50000),
            "server": ("127.0.0.1", 8321),
            "root_path": "",
        }
        sent = {"status": None, "headers": {}, "body": b""}
        received = False

        async def receive():
            nonlocal received
            if not received:
                received = True
                return {"type": "http.request", "body": body, "more_body": False}
            await asyncio.Event().wait()  # client stays connected until the response ends

        async def send(message):
            if message["type"] == "http.response.start":
                sent["status"] = message["status"]
                sent["headers"] = {k.decode(): v.decode() for k, v in message["headers"]}
            elif message["type"] == "http.response.body":
                sent["body"] += message.get("body", b"")

        asyncio.run(self.app(scope, receive, send))
        return Response(sent["status"], sent["headers"], sent["body"])

    def get(self, url, **kw):
        return self.request("GET", url, **kw)

    def post(self, url, json=None, **kw):
        return self.request("POST", url, json_body=json, **kw)

    def put(self, url, json=None, **kw):
        return self.request("PUT", url, json_body=json, **kw)


class FakeScheduler:
    def __init__(self):
        self.anchor = (0.0, 1000.0, 120.0)

    def tempo_anchor(self):
        return self.anchor


class FakeComposer:
    bpm = 120
    seed = 7

    def __init__(self):
        self.composition = "comp-1"

    def recording_context(self, step):
        return {
            "phrase": step // 64,
            "phrase_start_beat": (step // 64) * 16.0,
            "bar_beats": 4.0,
            "meter": "4/4",
            "key_tonic": "A",
            "key_mode": "minor",
            "genre": "lofi",
            "composition": self.composition,
        }


class FakeAudio:
    """Stand-in PCM stream: attach_recorder feeds blocks on demand."""

    def __init__(self, pcm=True):
        self.pcm = pcm
        self.recorders = []

    def pcm_stream_format(self):
        return {"sample_rate": 48000, "channels": 2} if self.pcm else None

    def attach_recorder(self, recorder):
        if not self.pcm:
            return False
        self.recorders.append(recorder)
        return True

    def detach_recorder(self, recorder):
        self.recorders.remove(recorder)

    def feed(self, frames=480, value=0.1):
        data = np.full((frames, 2), value, dtype=np.float32).tobytes()
        for recorder in list(self.recorders):
            recorder.offer(data, frames)


def ev(i, *, role="melody", channel=3, beat=None, dur=0.5, controls=()):
    return MusicalEvent(
        event_id=f"{role}-{i}",
        instrument="lead",
        pitch=60 + i % 12,
        velocity=90,
        start_beat=float(i if beat is None else beat),
        duration_beats=dur,
        channel=channel,
        role=role,
        program_index_0_based=0 if channel != 9 else None,
        controls=controls,
    )


@pytest.fixture
def setup(tmp_path):
    library = RecordingLibrary(tmp_path / "recs", min_free_mb=0)
    audio = FakeAudio()
    composer = FakeComposer()
    manager = RecordingManager(
        library, audio=audio, composer=composer, config=SimpleNamespace(sample_rate=48000)
    )
    manager.scheduler = FakeScheduler()
    yield manager, audio, composer, library
    manager.shutdown()


def play(manager, events, *, step0=0, dispatch=True, drop=()):
    for offset, event in enumerate(events):
        step = step0 + offset * 4
        manager.observe_step((event,), step)
        if event.event_id in drop:
            manager.observe_scheduler("dropped_note_on", event, 0.0, 0.0, None, "expired")
        elif dispatch:
            manager.observe_scheduler("note_on", event, 0.0, 0.0)
            manager.observe_render("note_on", event.event_id, 0, 0.0)


def test_full_cycle_records_journal_audio_and_exports_midi(setup):
    manager, audio, _composer, library = setup
    status = manager.start(title="Sessão  de teste", wav_format="pcm16")
    rec_id = status["active"]["id"]
    events = [ev(i) for i in range(8)] + [ev(i, role="bass", channel=1) for i in range(4)]
    play(manager, events, drop={"melody-3"})
    audio.feed()
    manager.pause()
    manager.observe_step((ev(99),), 200)  # paused: must not be journaled
    audio.feed()  # paused audio is skipped, not written
    manager.resume()
    audio.feed()
    result = manager.stop()["recording"]
    assert result["state"] == "complete"
    assert result["title"] == "Sessão de teste"
    assert result["counters"]["planned"] == 12 and result["counters"]["dropped"] == 1
    assert result["audio"]["frames"] == 960 and result["audio"]["frames_skipped_paused"] == 480
    assert inspect_wav(library.recording_dir(rec_id) / AUDIO)["consistent"]
    model = manager.load_model(rec_id)
    assert "melody-99" not in {n.event_id for n in model.notes}
    assert model.counts()["dropped"] == 1

    job = manager.submit(rec_id, "midi", {"mode": "performance"})
    lines = manager.submit(rec_id, "midi_lines", {"midi_type": 0})
    deadline = time.time() + 10
    while time.time() < deadline and any(
        manager.job(j["id"])["state"] in ("queued", "running") for j in (job, lines)
    ):
        time.sleep(0.02)
    done = manager.job(job["id"])
    assert done["state"] == "done", done
    data = library.file_path(rec_id, done["files"][0]).read_bytes()
    midi = mido.MidiFile(file=io.BytesIO(data))
    ons = [m for t in midi.tracks for m in t if m.type == "note_on" and m.velocity > 0]
    assert len(ons) == 11  # the dropped note is not presented as played
    per_line = manager.job(lines["id"])
    assert per_line["state"] == "done" and len(per_line["files"]) == 2
    for name in per_line["files"]:
        assert (
            mido.MidiFile(file=io.BytesIO(library.file_path(rec_id, name).read_bytes())).type == 0
        )
    manifest = library.read(rec_id)
    assert len(manifest["exports"]) == 3
    assert "/" not in json.dumps(manifest["source"]).replace("\\/", "")  # no absolute paths


def test_state_errors_and_cancel_discards_audio(setup):
    manager, audio, _c, library = setup
    with pytest.raises(RecordingStateError):
        manager.stop()
    rec_id = manager.start()["active"]["id"]
    with pytest.raises(RecordingStateError):
        manager.start()
    with pytest.raises(RecordingStateError):
        manager.resume()
    audio.feed()
    with pytest.raises(RecordingStateError):
        manager.submit(rec_id, "midi", {})
    manager.cancel()
    manifest = library.read(rec_id)
    assert manifest["state"] == "cancelled" and manifest["audio"] is None
    assert not (library.recording_dir(rec_id) / (AUDIO + ".part")).exists()
    with pytest.raises(RecordingStateError):
        manager.submit(rec_id, "midi", {})


def test_without_pcm_stream_records_events_and_says_so(tmp_path):
    library = RecordingLibrary(tmp_path, min_free_mb=0)
    manager = RecordingManager(
        library, audio=FakeAudio(pcm=False), composer=FakeComposer(), config=None
    )
    manager.start()
    play(manager, [ev(0)])
    manifest = manager.stop()["recording"]
    assert manifest["audio"] is None
    assert any("apenas eventos" in issue for issue in manifest["issues"])
    manager.shutdown()


def test_composition_scope_stops_on_next_composition(setup):
    manager, _a, composer, library = setup
    rec_id = manager.start(scope="composition")["active"]["id"]
    play(manager, [ev(0), ev(1)])
    composer.composition = "comp-2"
    play(manager, [ev(2)], step0=8)
    deadline = time.time() + 5
    while time.time() < deadline and library.read(rec_id)["state"] != "complete":
        time.sleep(0.02)
    manifest = library.read(rec_id)
    assert manifest["state"] == "complete"
    assert "escopo" in manifest["stop_reason"]


def test_interval_scope_and_validation(setup):
    manager, *_ = setup
    with pytest.raises(LibraryError):
        manager.start(scope="interval", seconds=1)
    with pytest.raises(LibraryError):
        manager.start(scope="compositions", count=0)
    with pytest.raises(LibraryError):
        manager.start(scope="bogus")


def test_library_path_safety(tmp_path):
    library = RecordingLibrary(tmp_path / "recs", min_free_mb=0)
    rec_id, path = library.create(title="x", scope={}, header={})
    for bad in ("..", "../etc", "rec-1", "rec-20260101-000000-zzzzzz", "/abs"):
        with pytest.raises(LibraryError):
            library.recording_dir(bad)
    for bad in ("../manifest.json", "..mid", "a/b.mid", "x.exe", ""):
        with pytest.raises(LibraryError):
            library.file_path(rec_id, bad)
    library.update(rec_id, state="complete")
    (path / "exports" / "ok.mid").write_bytes(b"m")
    library.delete(rec_id)
    assert not path.exists()


def test_library_refuses_symlinks(tmp_path):
    library = RecordingLibrary(tmp_path / "recs", min_free_mb=0)
    rec_id, path = library.create(title="x", scope={}, header={})
    secret = tmp_path / "secret.mid"
    secret.write_bytes(b"x")
    try:
        os.symlink(secret, path / "exports" / "link.mid")
    except OSError as exc:  # Windows without Developer Mode/privilege
        pytest.skip(f"symlinks unavailable here: {exc}")
    with pytest.raises(LibraryError):
        library.file_path(rec_id, "link.mid")
    library.update(rec_id, state="complete")
    with pytest.raises(LibraryError):
        library.delete(rec_id)  # unexpected symlink: refuse, keep data
    assert secret.exists()
    (path / "exports" / "link.mid").unlink()
    (path / "exports" / "ok.mid").write_bytes(b"m")
    library.delete(rec_id)
    assert not path.exists() and secret.exists()


def test_cannot_delete_active_and_rename_validates(tmp_path):
    library = RecordingLibrary(tmp_path, min_free_mb=0)
    rec_id, _ = library.create(title="a", scope={}, header={})
    with pytest.raises(LibraryError):
        library.delete(rec_id)
    with pytest.raises(LibraryError):
        library.rename(rec_id, "   ")
    assert library.rename(rec_id, "  Novo\nnome ")["title"] == "Novo nome"


def test_disk_space_guard(tmp_path):
    library = RecordingLibrary(tmp_path, min_free_mb=10**12)
    with pytest.raises(OSError):
        library.create(title="a", scope={}, header={})


def test_recovery_after_crash_salvages_journal_and_audio(tmp_path):
    library = RecordingLibrary(tmp_path, min_free_mb=0)
    rec_id, path = library.create(title="crash", scope={}, header={})
    writer = IncrementalWavWriter(path / AUDIO, sample_rate=48000, channels=2, fmt="pcm24")
    writer.open()
    writer.write(np.full((1000, 2), 0.25, dtype=np.float32))
    writer.flush()
    writer.write(np.full((500, 2), 0.25, dtype=np.float32))  # header not updated: crash
    writer._handle.flush()
    with open(str(path / AUDIO) + ".part", "ab") as handle:
        handle.write(b"\x01\x02")  # torn partial frame
    writer._handle.close()
    writer._handle = None
    with open(path / JOURNAL, "w") as handle:
        handle.write(json.dumps({"t": "header", "version": 1}) + "\n")
        handle.write(
            json.dumps({"t": "anchor", "step": 0, "beat": 0, "mono": 0, "bpm": 100}) + "\n"
        )
        handle.write('{"t": "ev", "id": "torn"')  # torn last line
    manager = RecordingManager(library, config=None)
    assert manager.recovered == [rec_id]
    manifest = library.read(rec_id)
    assert manifest["state"] == "interrupted"
    info = inspect_wav(path / AUDIO)
    assert info["consistent"] and info["frames"] == 1500
    assert len(read_journal(path / JOURNAL)) == 2
    manager.shutdown()


class FakeSynth:
    """Deterministic stand-in: a held note outputs constant level per channel."""

    def __init__(self, *_):
        self.active = set()
        self.log = []

    def render_s16(self, frames):
        level = 1000 * len(self.active)
        return np.full(frames * 2, level, dtype=np.int16)

    def note_on(self, ch, pitch, vel):
        self.active.add((ch, pitch))
        self.log.append(("on", ch, pitch))

    def note_off(self, ch, pitch):
        self.active.discard((ch, pitch))
        self.log.append(("off", ch, pitch))

    def select_channel_program(self, ch, prog, bank):
        self.log.append(("program", ch, prog, bank))

    def control_change(self, ch, cc, value):
        self.log.append(("cc", ch, cc, value))

    def pitch_bend(self, ch, value):
        self.log.append(("bend", ch, value))

    def all_notes_off(self):
        self.active.clear()

    def shutdown(self):
        self.log.append(("shutdown",))


def _model_for_render():
    records = [
        {"t": "header", "version": 1},
        {"t": "anchor", "step": 0, "beat": 0.0, "mono": 0.0, "bpm": 120.0},
    ]
    from hardware_pulse.recording.journal import event_record

    e1 = ev(0, beat=0.0, dur=1.0, controls=(bend(0.5, 2048),))
    e2 = ev(1, beat=1.0, dur=1.0)
    e3 = ev(2, beat=2.0, dur=1.0)
    for e in (e1, e2, e3):
        records.append(event_record(e, int(e.start_beat * 4)))
    records += [{"t": "on", "id": e1.event_id, "deadline": 0, "mono": 0}]
    records += [{"t": "on", "id": e2.event_id, "deadline": 0, "mono": 0}]
    records += [{"t": "drop", "id": e3.event_id, "deadline": 0, "mono": 0, "reason": "expired"}]
    records.append({"t": "footer", "complete": True})
    return build_model(records)


def test_offline_render_timing_bend_reset_and_exclusions(tmp_path):
    synths = []

    def factory(*args):
        synths.append(FakeSynth())
        return synths[-1]

    out = tmp_path / "r.wav"
    report = render_session(
        _model_for_render(),
        out,
        soundfont=tmp_path / "x.sf2",
        sample_rate=48000,
        fmt="float32",
        synth_factory=factory,
        master_volume=1.0,
    )
    synth = synths[0]
    assert report.notes_rendered == 2 and report.notes_excluded == {"dropped": 1}
    assert ("bend", 3, 2048) in synth.log and ("bend", 3, 0) in synth.log
    assert synth.log[-1] == ("shutdown",)
    info = inspect_wav(out)
    assert info["consistent"] and info["format_tag"] == 3
    data = np.fromfile(out, dtype="<f4", offset=info["data_offset"], count=info["frames"] * 2)
    # 120 bpm: beat 1 = 0.5 s = 24000 frames; note 1 sounding in [0, 24000)
    assert data[2 * 100] == pytest.approx(1000 / 32768)
    assert data[2 * 30000] == pytest.approx(1000 / 32768)  # second note
    assert data[2 * 49000] == 0.0  # dropped third note never sounds
    assert report.speed_factor > 0


def test_offline_render_cancel_leaves_no_file(tmp_path):
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(RenderCancelled):
        render_session(
            _model_for_render(),
            tmp_path / "c.wav",
            soundfont=tmp_path / "x.sf2",
            synth_factory=lambda *a: FakeSynth(),
            cancel=cancel,
        )
    assert list(tmp_path.iterdir()) == []


def test_api_routes_are_local_and_validated(setup):
    from fastapi import FastAPI, HTTPException, Request

    from hardware_pulse.api.recordings import register_recording_routes

    manager, audio, composer, library = setup
    composer.recording_manager = manager
    app = FastAPI()
    app.state.composer = composer

    def require_local(request: Request):
        if request.headers.get("origin") == "http://evil.example":
            raise HTTPException(status_code=403, detail="Origin")

    register_recording_routes(app, require_local)
    client = AsgiClient(app)
    assert client.post("/api/recording/start", json={"x": 1}).status_code == 422
    assert (
        client.post("/api/recording/start", headers={"origin": "http://evil.example"}).status_code
        == 403
    )
    started = client.post("/api/recording/start", json={"title": "API", "wav_format": "pcm24"})
    assert started.status_code == 200
    rec_id = started.json()["active"]["id"]
    assert client.post("/api/recording/start").status_code == 409
    play(manager, [ev(0), ev(1)])
    audio.feed()
    assert client.post("/api/recording/stop").json()["recording"]["state"] == "complete"
    listing = client.get("/api/recordings").json()
    assert listing["recordings"][0]["id"] == rec_id
    assert (
        client.put(f"/api/recordings/{rec_id}/title", json={"title": "Novo"}).json()["title"]
        == "Novo"
    )
    assert client.get("/api/recordings/rec-x").status_code == 422
    job = client.post(
        f"/api/recordings/{rec_id}/exports", json={"kind": "midi", "mode": "planned"}
    ).json()
    assert (
        client.post(
            f"/api/recordings/{rec_id}/exports", json={"kind": "midi", "bogus": 1}
        ).status_code
        == 422
    )
    deadline = time.time() + 5
    while (
        time.time() < deadline
        and client.get(f"/api/recording-jobs/{job['id']}").json()["state"] != "done"
    ):
        time.sleep(0.02)
    name = client.get(f"/api/recording-jobs/{job['id']}").json()["files"][0]
    response = client.get(f"/api/recordings/{rec_id}/files/{name}?download=true")
    assert response.status_code == 200 and response.headers["content-type"] == "audio/midi"
    assert "attachment" in response.headers["content-disposition"]
    assert mido.MidiFile(file=io.BytesIO(response.content))
    wav = client.get(f"/api/recordings/{rec_id}/files/{AUDIO}")
    assert wav.status_code == 200 and wav.content[:4] == b"RIFF"
    assert client.get(f"/api/recordings/{rec_id}/files/..%2Fmanifest.json").status_code in (
        404,
        422,
    )
    # WAV render needs a SoundFont: honest 'failed' with explanation, not a fake file.
    failed = client.post(f"/api/recordings/{rec_id}/exports", json={"kind": "wav"}).json()
    deadline = time.time() + 5
    while time.time() < deadline and client.get(f"/api/recording-jobs/{failed['id']}").json()[
        "state"
    ] in ("queued", "running"):
        time.sleep(0.02)
    assert "SoundFont" in client.get(f"/api/recording-jobs/{failed['id']}").json()["error"]
    assert client.post(f"/api/recordings/{rec_id}/delete", json={}).status_code == 422
    assert (
        client.post(f"/api/recordings/{rec_id}/delete", json={"confirm": rec_id}).status_code == 200
    )
    assert client.get(f"/api/recordings/{rec_id}").status_code in (404, 422)


def test_journal_overflow_is_counted_and_reported(tmp_path):
    from hardware_pulse.recording.journal import PerformanceJournal

    journal = PerformanceJournal(tmp_path / "j.jsonl", header={}, max_pending=4)
    # Not started: the writer never drains, so the bounded queue must overflow.
    for i in range(10):
        journal.observe_step((ev(i),), i * 4, anchor=None, context=None)
    assert journal.overflow > 0
    assert journal.counters()["complete"] is False


def test_concurrent_recording_and_export_of_previous_session(setup):
    manager, audio, _c, library = setup
    first = manager.start()["active"]["id"]
    play(manager, [ev(i) for i in range(50)])
    manager.stop()
    manager.start()
    stop = threading.Event()

    def producer():
        i = 100
        while not stop.is_set():
            play(manager, [ev(i)], step0=i * 4)
            audio.feed()
            i += 1
            # ~1000 steps/s, about 60x the live scheduler rate. An unthrottled spin loop
            # outran the disk writer on a loaded host and overflowed the bounded queue by
            # design, making the zero-overflow assertion depend on machine load.
            time.sleep(0.001)

    thread = threading.Thread(target=producer)
    thread.start()
    jobs = [manager.submit(first, "midi", {"mode": m}) for m in ("performance", "planned")]
    deadline = time.time() + 10
    while time.time() < deadline and any(
        manager.job(j["id"])["state"] in ("queued", "running") for j in jobs
    ):
        time.sleep(0.02)
    stop.set()
    thread.join()
    result = manager.stop()["recording"]
    assert all(manager.job(j["id"])["state"] == "done" for j in jobs)
    assert result["counters"]["overflow"] == 0 and result["counters"]["planned"] > 0


def test_export_queue_is_bounded(setup):
    manager, _a, composer, library = setup
    rec = manager.start()["active"]["id"]
    play(manager, [ev(0)])
    manager.stop()
    idle = RecordingManager(library, composer=composer, config=None)
    idle._threads_started = True  # worker never runs: the queue cannot drain
    for _ in range(4):
        idle.submit(rec, "midi", {})
    with pytest.raises(RecordingStateError):
        idle.submit(rec, "midi", {})


def test_start_does_not_scan_package_metadata(setup, monkeypatch):
    # Regression (long benchmark): reading importlib.metadata inside start()
    # held the GIL ~70 ms and delayed the scheduler by 40-60 ms at record start.
    import hardware_pulse.recording.manager as manager_module

    manager, *_ = setup
    calls = []
    monkeypatch.setattr(manager_module, "_software_versions", lambda: calls.append(1) or {})
    manager.start()
    manager.stop()
    assert calls == []
    assert "python" in manager.library.read(manager.library.list()[0]["id"])["source"]["software"]


def test_stem_shares_session_origin_so_stems_align_with_the_mix(tmp_path):
    # Regression (native Windows validation): a stem whose first note is in bar 3 used its
    # own first bar as t=0, so stems were shifted against the mix (-5 dB sum residual).
    from hardware_pulse.recording.journal import event_record

    records = [
        {"t": "header", "version": 1},
        {"t": "anchor", "step": 0, "beat": 0.0, "mono": 0.0, "bpm": 120.0},
    ]
    events = (ev(0, beat=0.0, dur=1.0), ev(1, role="bass", channel=2, beat=8.0, dur=1.0))
    for e in events:
        records.append(event_record(e, int(e.start_beat * 4)))
        records.append({"t": "on", "id": e.event_id, "deadline": 0, "mono": 0})
    records.append({"t": "footer", "complete": True})
    model = build_model(records)
    out = tmp_path / "bass.wav"
    render_session(
        model,
        out,
        soundfont=tmp_path / "x.sf2",
        fmt="float32",
        roles=["bass"],
        synth_factory=lambda *a: FakeSynth(),
        master_volume=1.0,
    )
    info = inspect_wav(out)
    data = np.fromfile(out, dtype="<f4", offset=info["data_offset"], count=info["frames"] * 2)
    # 120 bpm: beat 8 = 4 s = frame 192000 in the session timeline
    assert data[2 * 191_000] == 0.0
    assert data[2 * 192_500] == pytest.approx(1000 / 32768)

    from hardware_pulse.recording.midi_export import export_midi

    _, report = export_midi(model, roles=["bass"])
    assert report.origin_beat == 0.0


def test_manifest_records_engine_provenance(setup):
    """The manifest lists which genre engine/version composed the take."""
    manager, _a, composer, library = setup
    original = composer.recording_context

    def with_engine(step):
        ctx = dict(original(step))
        ctx.update(
            engine="classic_rock",
            engine_version="0.2.0",
            engine_status="in_progress",
            engine_section="verse" if step < 8 else "chorus",
        )
        return ctx

    composer.recording_context = with_engine
    rec_id = manager.start()["active"]["id"]
    play(manager, [ev(0), ev(1)])
    play(manager, [ev(2)], step0=8)
    manager.stop()
    manifest = library.read(rec_id)
    assert manifest["engines"] == [
        {"engine": "classic_rock", "version": "0.2.0", "status": "in_progress"}
    ]
