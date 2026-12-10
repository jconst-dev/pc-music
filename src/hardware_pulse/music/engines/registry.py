"""Genre engine registry.

The catalog lists 43 styles. Each entry is honest
about its state:

- ``planned``: no specialized engine yet. If ``runtime_genre`` is set the style
  is *not* offered as itself; it only names the legacy profile closest to it.
- ``in_progress``: a specialized engine exists for some lines (see
  ``specialized_roles``); the rest uses the generic genre generators.
- ``blocked``: a real external impediment, documented in the status file.
- ``technically_complete``: every applicable requirement has functional
  evidence; ``auditively_validated``: after human listening — none yet.

Runtime selection still goes through the existing genre ids (``rock``,
``jazz`` …) so every existing feature keeps working; ``engine_for`` maps a
runtime genre to its current specialized engine, or to the generic base.
"""

from __future__ import annotations

from collections.abc import Callable

from hardware_pulse.music.engines.contracts import EngineInfo, EngineStatus, GenreEngine

_P = EngineStatus.PLANNED

# (style_id, label, family, closest legacy runtime genre or None)
_CATALOG: tuple[tuple[str, str, str, str | None], ...] = (
    ("classic_rock", "Classic Rock", "rock", "rock"),
    ("hard_rock", "Hard Rock", "rock", "hard_rock"),
    ("progressive_rock", "Progressive Rock", "rock", "progressive_rock"),
    ("alternative_rock", "Alternative Rock", "rock", "alternative_rock"),
    ("blues_rock", "Blues Rock", "rock", "blues_rock"),
    ("pop_rock", "Pop Rock", "rock", "pop_rock"),
    ("heavy_metal", "Heavy Metal", "metal", "metal"),
    ("power_metal", "Power Metal", "metal", "power_metal"),
    ("progressive_metal", "Progressive Metal", "metal", "progressive_metal"),
    ("symphonic_metal", "Symphonic Metal", "metal", "symphonic_metal"),
    ("thrash_metal", "Thrash Metal", "metal", None),
    ("jazz", "Jazz", "jazz", "jazz"),
    ("smooth_jazz", "Smooth Jazz", "jazz", None),
    ("bebop", "Bebop", "jazz", None),
    ("swing", "Swing", "jazz", None),
    ("jazz_fusion", "Jazz Fusion", "jazz", None),
    ("samba", "Samba", "brazilian", None),
    ("pagode", "Pagode", "brazilian", None),
    ("bossa_nova", "Bossa Nova", "brazilian", None),
    ("choro", "Choro", "brazilian", None),
    ("forro", "Forró", "brazilian", None),
    ("mpb", "MPB", "brazilian", None),
    ("pop", "Pop", "pop", None),
    ("synthpop", "Synthpop", "pop", None),
    ("indie_pop", "Indie Pop", "pop", None),
    ("electronic", "Electronic", "electronic", "electronic"),
    ("house", "House", "electronic", None),
    ("techno", "Techno", "electronic", None),
    ("trance", "Trance", "electronic", None),
    ("drum_and_bass", "Drum and Bass", "electronic", None),
    ("synthwave", "Synthwave", "electronic", None),
    ("baroque", "Barroca", "classical", None),
    ("classical", "Clássica", "classical", "classical"),
    ("romantic", "Romântica", "classical", None),
    ("orchestral", "Orquestral", "classical", "orchestral"),
    ("cinematic", "Cinematográfica", "classical", None),
    ("ambient", "Ambient", "atmospheric", "ambient"),
    ("lofi", "Lo-Fi", "atmospheric", "lofi"),
    ("chillout", "Chillout", "atmospheric", None),
    ("blues", "Blues", "blues", None),
    ("reggae", "Reggae", "reggae", None),
    ("funk", "Funk", "funk", None),
    ("soul", "Soul", "soul", None),
)


def _engines() -> dict[str, Callable[[], GenreEngine]]:
    from hardware_pulse.music.engines.alternative_rock import AlternativeRockEngine
    from hardware_pulse.music.engines.blues_rock import BluesRockEngine
    from hardware_pulse.music.engines.hard_rock import HardRockEngine
    from hardware_pulse.music.engines.jazz import JazzEngine
    from hardware_pulse.music.engines.metal import HeavyMetalEngine
    from hardware_pulse.music.engines.pop_rock import PopRockEngine
    from hardware_pulse.music.engines.power_metal import PowerMetalEngine
    from hardware_pulse.music.engines.progressive_metal import ProgressiveMetalEngine
    from hardware_pulse.music.engines.progressive_rock import ProgressiveRockEngine
    from hardware_pulse.music.engines.rock import ClassicRockEngine
    from hardware_pulse.music.engines.symphonic_metal import SymphonicMetalEngine

    return {
        "classic_rock": ClassicRockEngine,
        "hard_rock": HardRockEngine,
        "progressive_rock": ProgressiveRockEngine,
        "alternative_rock": AlternativeRockEngine,
        "blues_rock": BluesRockEngine,
        "pop_rock": PopRockEngine,
        "power_metal": PowerMetalEngine,
        "progressive_metal": ProgressiveMetalEngine,
        "symphonic_metal": SymphonicMetalEngine,
        "jazz": JazzEngine,
        "heavy_metal": HeavyMetalEngine,
    }


def catalog() -> tuple[EngineInfo, ...]:
    engines = _engines()
    infos = []
    for style_id, label, family, runtime in _CATALOG:
        factory = engines.get(style_id)
        if factory is not None:
            infos.append(factory.info)
        else:
            infos.append(
                EngineInfo(
                    style_id=style_id,
                    label=label,
                    family=family,
                    version="0.0.0",
                    status=_P,
                    runtime_genre=runtime,
                    limitations=(
                        "motor especializado ainda não implementado"
                        + (f"; toca hoje pelo perfil legado '{runtime}'" if runtime else ""),
                    ),
                )
            )
    return tuple(infos)


def engine_for(runtime_genre: str) -> GenreEngine:
    """Fresh engine instance (own bounded memory) for a runtime genre id."""
    engines = _engines()
    for info in catalog():
        if info.runtime_genre == runtime_genre and info.style_id in engines:
            return engines[info.style_id]()
    base = GenreEngine(
        EngineInfo(
            style_id=runtime_genre,
            label=runtime_genre,
            family="legacy",
            version="0.0.0",
            status=_P,
            runtime_genre=runtime_genre,
            limitations=("geradores genéricos de gênero",),
        )
    )
    return base


def summary() -> dict[str, object]:
    infos = catalog()
    counts: dict[str, int] = {}
    for info in infos:
        counts[info.status.value] = counts.get(info.status.value, 0) + 1
    return {"total": len(infos), "by_status": counts, "styles": [i.as_dict() for i in infos]}
