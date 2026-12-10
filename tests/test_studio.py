"""Instrument engines, instrumentation modes, themes, playlists and the queue."""

from __future__ import annotations

import asyncio
import json
import random
from dataclasses import dataclass

import pytest

from hardware_pulse.config import AppConfig, CompositionConfig, GenreConfig, LongFormConfig
from hardware_pulse.music.ensemble import Instrumentation
from hardware_pulse.music.genres import GENRE_NAMES, GENRES
from hardware_pulse.music.genres.planner import plan_genre_phrase
from hardware_pulse.music.instruments import adapt_line, catalog, fit_pitch, instrument
from hardware_pulse.music.longform.engine import LongFormComposerEngine
from hardware_pulse.music.theory import KeyContext, Note
from hardware_pulse.studio import StudioController, StudioError, StudioLibrary
from test_api import StubMonitor, make_api_request

DIMS = dict.fromkeys(
    (
        "energy",
        "tension",
        "rhythmic_density",
        "harmonic_complexity",
        "texture_density",
        "syncopation",
        "stability",
        "brightness",
    ),
    0.6,
)


@dataclass(frozen=True)
class N:
    pitch: int
    articulation: str


# ------------------------------------------------------------------ instruments
def test_instrument_catalog_covers_gm_with_ranges_and_techniques():
    items = catalog()
    assert len(items) == 128
    assert all(i.low < i.high and i.high - i.low >= 12 for i in items)
    assert instrument(73).name == "Flute" and (instrument(73).low, instrument(73).high) == (60, 96)
    assert instrument(30).supports("palm_mute") and not instrument(73).supports("palm_mute")
    with pytest.raises(ValueError):
        instrument(128)
    with pytest.raises(ValueError):
        instrument(True)


def test_adapt_line_moves_by_octaves_and_substitutes_techniques():
    line = [N(40, "palm_mute"), N(110, "bend"), N(72, "vibrato")]
    out, report = adapt_line(line, 73)  # flute 60..96
    assert [n.pitch for n in out] == [64, 86, 72]
    assert [n.articulation for n in out] == ["staccato", "normal", "vibrato"]
    assert report == {"octave_moves": 2, "technique_substitutions": 2}
    assert all(fit_pitch(p, 60, 96) % 12 == p % 12 for p in range(0, 128))


# ------------------------------------------------------------------ ensemble
def test_instrumentation_validation_and_round_trip():
    with pytest.raises(ValueError):
        Instrumentation("loud")
    with pytest.raises(ValueError):
        Instrumentation("custom")
    with pytest.raises(ValueError):
        Instrumentation("custom", (("drums", 3),))
    with pytest.raises(ValueError):
        Instrumentation("custom", (("melody", 1), ("melody", 2)))
    with pytest.raises(ValueError):
        Instrumentation("custom", (("violin", 40),))
    with pytest.raises(ValueError):
        Instrumentation("solo", program=None)
    data = {"mode": "custom", "roles": {"melody": 73, "drums": None}}
    item = Instrumentation.from_dict(data)
    assert Instrumentation.from_dict(item.to_dict()) == item
    assert Instrumentation("solo", program=0).as_dict()["instrument"] == "Acoustic Grand Piano"


def test_solo_roles_follow_the_instrument_nature():
    assert Instrumentation("solo", program=0).solo_roles() == ("melody", "harmony", "bass")
    assert Instrumentation("solo", program=46).solo_roles() == ("melody", "harmony", "bass")
    assert Instrumentation("solo", program=24).solo_roles() == ("melody", "harmony")
    assert Instrumentation("solo", program=73).solo_roles() == ("melody",)
    assert Instrumentation().ensemble(GENRES["rock"]) is None


def phrase(genre, ensemble, seed=1, index=0):
    profile = GENRES[genre]
    return plan_genre_phrase(
        genre=profile,
        key=KeyContext(Note.parse("C"), profile.modes[0][0]),
        meter=profile.meters[0][0],
        quarter_bpm=100,
        measures=4,
        dims=DIMS,
        neutral=False,
        programs={r.role: r.programs[0] for r in profile.roles},
        rng=random.Random(seed),
        humanize_seed=seed,
        phrase_index=index,
        ensemble=ensemble,
    )


@pytest.mark.parametrize("genre", ["rock", "jazz", "classical", "power_metal"])
def test_custom_instrumentation_sounds_only_the_chosen_instruments(genre):
    ensemble = Instrumentation("custom", (("melody", 73), ("bass", 32))).ensemble(GENRES[genre])
    for i in range(4):
        p = phrase(genre, ensemble, seed=i + 1, index=i)
        roles = {n.role for n in p.notes}
        assert roles <= {"melody", "bass"}
        assert set(p.formation.active_roles) <= {"melody", "bass"}
        assert p.programs.get("melody") == 73 and p.programs.get("bass") == 32
        flute = [n for n in p.notes if n.role == "melody"]
        assert all(60 <= n.pitch <= 96 for n in flute)
        assert all(instrument(73).supports(n.articulation) for n in flute)


def test_solo_piano_covers_melody_harmony_and_bass_on_one_program():
    ensemble = Instrumentation("solo", program=0).ensemble(GENRES["classical"])
    notes = []
    for i in range(6):
        p = phrase("classical", ensemble, seed=i + 3, index=i)
        assert set(p.programs.values()) == {0}
        notes.extend(p.notes)
    assert {n.role for n in notes} <= {"melody", "harmony", "bass"}
    assert notes and all(21 <= n.pitch <= 108 for n in notes)


def test_auto_mode_is_unchanged():
    a = phrase("rock", None, seed=7)
    b = phrase("rock", None, seed=7)
    assert [(n.tick, n.pitch, n.role) for n in a.notes] == [
        (n.tick, n.pitch, n.role) for n in b.notes
    ]
    assert len({n.role for n in a.notes}) >= 3


# ------------------------------------------------------------------ library
def test_library_persists_validates_and_quarantines(tmp_path):
    path = tmp_path / "studio.json"
    lib = StudioLibrary(path, GENRE_NAMES)
    lib.load()
    theme = lib.save_theme(
        {"name": " Noite ", "genre": "jazz", "instrumentation": {"mode": "solo", "program": 0}}
    )
    assert theme["name"] == "Noite"
    assert theme["instrumentation"] == {"mode": "solo", "program": 0}
    with pytest.raises(StudioError):
        lib.save_theme({"name": "x", "genre": "polka"})
    with pytest.raises(StudioError):
        lib.save_theme({"name": "", "genre": "jazz"})
    pl = lib.save_playlist({"name": "Set", "items": [{"theme": theme["id"], "compositions": 2}]})
    with pytest.raises(StudioError):
        lib.save_playlist({"name": "Bad", "items": [{"theme": "nope"}]})
    with pytest.raises(StudioError):
        lib.delete_theme(theme["id"])  # used by a playlist
    again = StudioLibrary(path, GENRE_NAMES)
    assert again.load()["status"] == "loaded"
    assert again.theme(theme["id"]) == theme and again.playlist(pl["id"]) == pl
    path.write_text("{broken", encoding="utf-8")
    third = StudioLibrary(path, GENRE_NAMES)
    report = third.load()
    assert report["status"] == "corrupt" and report["moved_to"] and third.themes() == []
    assert not path.exists()
    assert not list(tmp_path.glob(".studio.json.*.tmp"))


# ------------------------------------------------------------------ controller
def longform(genre="rock"):
    return LongFormComposerEngine(
        None,
        CompositionConfig(mode="autonomous"),
        GenreConfig(enabled=True, genre=genre),
        LongFormConfig(enabled=True, target_minutes=0.5),
        seed=4,
    )


def test_theme_applies_genre_and_instrumentation_to_the_composer():
    engine = longform()
    lib = StudioLibrary(None, GENRE_NAMES)
    theme = lib.save_theme(
        {
            "name": "Flauta",
            "genre": "classical",
            "instrumentation": {"mode": "custom", "roles": {"melody": 73, "bass": 42}},
        }
    )
    studio = StudioController(lib, engine)
    studio.apply_theme(theme["id"])
    for _ in range(12):
        engine._plan_one()
    late = [p.phrase for p in list(engine._phrases)[-3:]]
    assert all(p.genre == "classical" for p in late)
    assert all({n.role for n in p.notes} <= {"melody", "bass"} for p in late)
    snap = engine.get_instrumentation_snapshot()
    assert snap["mode"] == "custom" and snap["active_roles"] == ["bass", "melody"]


def test_queue_advances_after_the_item_compositions_and_loops():
    engine = longform()
    lib = StudioLibrary(None, GENRE_NAMES)
    a = lib.save_theme({"name": "A", "genre": "rock"})
    b = lib.save_theme({"name": "B", "genre": "jazz"})
    pl = lib.save_playlist(
        {
            "name": "AB",
            "items": [{"theme": a["id"], "compositions": 1}, {"theme": b["id"]}],
            "loop": True,
        }
    )
    studio = StudioController(lib, engine)
    state = studio.play_playlist(pl["id"])
    assert state["queue"]["position"] == 0 and state["active_theme"] == a["id"]
    assert not studio.poll()
    engine.director.compositions_completed += 1
    assert studio.poll() and studio.snapshot()["active_theme"] == b["id"]
    engine.director.compositions_completed += 1
    assert studio.poll() and studio.snapshot()["queue"]["position"] == 0  # loop
    studio.stop_playlist()
    assert studio.snapshot()["queue"] is None
    with pytest.raises(StudioError):
        studio.next()


def test_queue_without_loop_ends_and_manual_next():
    engine = longform()
    lib = StudioLibrary(None, GENRE_NAMES)
    a = lib.save_theme({"name": "A", "genre": "rock"})
    pl = lib.save_playlist({"name": "1", "items": [{"theme": a["id"]}]})
    studio = StudioController(lib, engine)
    studio.play_playlist(pl["id"])
    assert studio.next()["queue"] is None


# ------------------------------------------------------------------ API
def test_studio_api_routes(tmp_path):
    from fastapi import HTTPException

    from hardware_pulse.api.server import create_app

    engine = longform()
    lib = StudioLibrary(tmp_path / "studio.json", GENRE_NAMES)
    engine.studio = StudioController(lib, engine)
    config = AppConfig(
        composition=CompositionConfig(mode="autonomous"),
        genres=GenreConfig(enabled=True),
        longform=LongFormConfig(enabled=True),
    )
    app = create_app(composer=engine, monitor=StubMonitor(), config=config)

    def route(path, method):
        return next(
            r.endpoint
            for r in app.routes
            if getattr(r, "path", None) == path and method in getattr(r, "methods", ())
        )

    def call(method, path, body=None, **params):
        template = path
        for k, v in params.items():
            path = path.replace("{" + k + "}", v)
        return asyncio.run(
            route(template, method)(request=make_api_request(method, path, body), **params)
        )

    assert len(call("GET", "/api/instruments")["instruments"]) == 128
    assert call("PUT", "/api/instrumentation", {"mode": "solo", "program": 0})["mode"] == "solo"
    with pytest.raises(HTTPException) as err:
        call("PUT", "/api/instrumentation", {"mode": "solo", "program": 999})
    assert err.value.status_code == 422
    theme = call("POST", "/api/studio/themes", {"name": "T", "genre": "lofi"})
    with pytest.raises(HTTPException) as err:
        call("POST", "/api/studio/themes", {"name": "T", "genre": "lofi", "evil": 1})
    assert err.value.status_code == 422
    applied = call("POST", "/api/studio/themes/{theme_id}/apply", theme_id=theme["id"])
    assert applied["theme"]["genre"] == "lofi"
    pl = call("POST", "/api/studio/playlists", {"name": "P", "items": [{"theme": theme["id"]}]})
    state = call("POST", "/api/studio/playlists/{playlist_id}/play", {}, playlist_id=pl["id"])
    assert state["queue"]["playlist"] == pl["id"]
    assert call("GET", "/api/studio")["themes"][0]["id"] == theme["id"]
    with pytest.raises(HTTPException) as err:
        call("DELETE", "/api/studio/themes/{theme_id}", theme_id="missing")
    assert err.value.status_code == 404
    big = make_api_request("POST", "/api/studio/themes", {"name": "x" * 70_000, "genre": "lofi"})
    with pytest.raises(HTTPException) as err:
        asyncio.run(route("/api/studio/themes", "POST")(request=big))
    assert err.value.status_code == 413
    saved = json.loads((tmp_path / "studio.json").read_text())
    assert saved["version"] == 1 and len(saved["playlists"]) == 1


@pytest.mark.parametrize("genre", ["metal", "symphonic_metal", "jazz"])
def test_monophonic_solo_never_falls_silent_for_whole_phrases(genre):
    engine = longform(genre)
    engine.set_instrumentation(Instrumentation("solo", program=73))
    for _ in range(24):
        engine._plan_one()
    phrases = [p.phrase for p in engine._phrases]
    assert all(p.notes for p in phrases)
    assert all(n.role == "melody" and 60 <= n.pitch <= 96 for p in phrases for n in p.notes)
