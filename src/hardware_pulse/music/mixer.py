"""Dynamic line mixer: stable line ids, channel-level mute/solo and mix overrides.

Lines are identified by ``line:<role>``. In the Phase 10/11 genre composers each
role owns a fixed MIDI channel (``ROLE_CHANNELS``), so a formation change can
never move a control to another channel. Mute/solo use the audio backend's
channel mute, which runs on the synth owner thread and releases every sounding
note of the channel (no stuck notes). Volume/pan overrides (Phase 12.1.4) go to
the audio backend's synth owner and are sent immediately as CC7/CC10 — notes
already sounding change too — and every later per-event channel control keeps
the override. Phase 9 orchestration allocates channels dynamically, so there
the mix is delegated to its role controls. This is MIDI CC per channel, not an
independent PCM mix or stems.
"""

from __future__ import annotations

import threading
from typing import Any

from hardware_pulse.music.events import CHANNEL_FOR_INSTRUMENT
from hardware_pulse.music.genres.profiles import ROLE_CHANNELS

LEGACY_FUNCTION = {
    "keys": "harmonia (legado)",
    "pad": "pad (legado)",
    "bass": "baixo (legado)",
    "lead": "melodia (legado)",
    "drums": "percussão (legado)",
}


def _matches(info: dict | None, program: dict | None) -> bool | None:
    """Requested GM program == program the synth owner confirmed loading?

    ``None`` when either side is unknown (no phrase yet, legacy source, or no
    synth report) — never a guessed ``True``.
    """
    if not info or program is None or info.get("program_index_0_based") is None:
        return None
    if not program.get("verified") or not program.get("available"):
        return False
    return program.get("program_index_0_based") == info.get("program_index_0_based")


class MixerError(ValueError):
    """Invalid mixer request (unknown line or value out of range)."""


def _validate_midi(name: str, value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 127:
        raise MixerError(f"{name} deve ser inteiro entre 0 e 127.")
    return value


class LineMixer:
    def __init__(self, composer: Any, audio: Any) -> None:
        self.composer = composer
        self.audio = audio
        self._lock = threading.RLock()
        self._muted: set[str] = set()
        self._solo: str | None = None
        self._overrides: dict[str, tuple[int | None, int | None]] = {}
        self._applied: dict[int, bool] = {}
        self.commands_sent = 0

    # ------------------------------------------------------------------ model

    @property
    def source(self) -> str:
        if callable(getattr(type(self.composer), "get_genre_snapshot", None)):
            return "genre"
        if callable(getattr(self.composer, "get_orchestration_snapshot", None)):
            return "orchestration"
        return "legacy"

    def channel_map(self) -> dict[str, int]:
        if self.source == "genre":
            return {f"line:{role}": channel for role, channel in ROLE_CHANNELS.items()}
        return {f"line:{role}": channel for role, channel in CHANNEL_FOR_INSTRUMENT.items()}

    def _audio_call(self, name: str, default: Any) -> Any:
        method = getattr(self.audio, name, None)
        if not callable(method):
            return default
        try:
            return method()
        except Exception:
            return default

    def lines(self) -> dict[str, Any]:
        channels = self.channel_map()
        active_notes = self._audio_call("active_notes_by_channel", None)
        programs = self._audio_call("channel_program_details", None)
        muted_channels = self._audio_call("muted_channels", None)
        roles: dict[str, dict[str, Any]] = {}
        genre_label = None
        if self.source == "genre":
            snapshot = self.composer.get_genre_snapshot()
            phrase = snapshot.get("phrase") or {}
            genre_label = phrase.get("genre_label")
            for role in phrase.get("roles", []):
                roles[f"line:{role['role']}"] = role
        with self._lock:
            result = []
            for line_id, channel in channels.items():
                role = line_id.split(":", 1)[1]
                info = roles.get(line_id)
                program = None if programs is None else programs.get(channel)
                override = self._overrides.get(line_id, (None, None))
                result.append(
                    {
                        "id": line_id,
                        "role": role,
                        "present": info is not None if self.source == "genre" else True,
                        "active": bool(info and info.get("active")),
                        "function": info.get("function") if info else LEGACY_FUNCTION.get(role),
                        "strategy": info.get("strategy") if info else None,
                        "channel_0_based": channel,
                        "percussion": channel == 9,
                        "requested_program": info.get("program_index_0_based") if info else None,
                        "requested_program_name": info.get("program_name") if info else None,
                        "family": info.get("program_family") if info else None,
                        "effective_program": None
                        if program is None
                        else {
                            "program_index_0_based": program.get("program_index_0_based"),
                            "gm_name": program.get("gm_name"),
                            "soundfont_preset": program.get("soundfont_preset"),
                            "verified": program.get("verified"),
                            "available": program.get("available"),
                            "selection_status": program.get("selection_status"),
                        },
                        "effective_matches_request": _matches(info, program),
                        "muted": line_id in self._muted,
                        "soloed": self._solo == line_id,
                        "audible_by_mixer": self._audible(line_id),
                        "channel_muted_in_backend": None
                        if muted_channels is None
                        else channel in muted_channels,
                        "volume_override": override[0],
                        "pan_override": override[1],
                        "default_mix": self._default_mix(role),
                        "active_notes": None
                        if active_notes is None
                        else active_notes.get(channel, 0),
                    }
                )
            return {
                "source": self.source,
                "genre": genre_label,
                "solo": self._solo,
                "mix_overrides_supported": self._mix_route() is not None,
                "mix_override_route": self._mix_route(),
                "backend_reports_active_notes": active_notes is not None,
                "backend_reports_programs": programs is not None,
                "control_semantics": "MIDI por canal (CC7/CC10 e mute de canal); não é mixagem "
                "PCM independente nem stems.",
                "commands_sent": self.commands_sent,
                "lines": result,
            }

    @staticmethod
    def _default_mix(role: str) -> list[int] | None:
        from hardware_pulse.music.genres.engine import ROLE_MIX

        mix = ROLE_MIX.get(role)
        return None if mix is None else list(mix)

    def _audible(self, line_id: str) -> bool:
        if line_id in self._muted:
            return False
        return self._solo is None or self._solo == line_id

    # ------------------------------------------------------------------ controls

    def _require(self, line_id: str) -> int:
        channel = self.channel_map().get(line_id)
        if channel is None:
            raise MixerError(f"Linha desconhecida: {line_id}.")
        return channel

    def set_muted(self, line_id: str, muted: bool) -> dict[str, Any]:
        if not isinstance(muted, bool):
            raise MixerError("muted precisa ser booleano.")
        with self._lock:
            self._require(line_id)
            if muted:
                self._muted.add(line_id)
            else:
                self._muted.discard(line_id)
            return self._apply()

    def set_solo(self, line_id: str | None) -> dict[str, Any]:
        with self._lock:
            if line_id is not None:
                self._require(line_id)
            self._solo = line_id
            return self._apply()

    def _mix_route(self) -> str | None:
        if self.source == "orchestration":
            return (
                "orchestration_role"
                if callable(getattr(self.composer, "set_role_mix", None))
                else None
            )
        if callable(getattr(self.audio, "set_channel_mix_override", None)):
            return "synth_immediate"
        if callable(getattr(self.composer, "set_channel_mix_override", None)):
            return "next_events"
        return None

    def _send_mix(self, line_id: str, channel: int, volume, pan) -> str:
        route = self._mix_route()
        if route is None:
            raise MixerError("O compositor/backend ativo não aceita mixagem por linha.")
        if route == "orchestration_role":
            role = line_id.split(":", 1)[1]
            try:
                self.composer.set_role_mix(role, volume=volume, pan=pan)
            except ValueError as exc:
                raise MixerError(str(exc)) from exc
            return "papel da orquestração (canais dinâmicos)"
        composer_setter = getattr(self.composer, "set_channel_mix_override", None)
        if callable(composer_setter):
            composer_setter(channel, volume, pan)  # keeps event records consistent
        if route == "synth_immediate":
            self.audio.set_channel_mix_override(channel, volume, pan)
            return "imediato no synth (CC7/CC10), inclusive notas sustentadas"
        return "eventos despachados a partir do próximo passo"

    def set_mix(self, line_id: str, *, volume: Any = None, pan: Any = None) -> dict[str, Any]:
        volume = _validate_midi("volume", volume)
        pan = _validate_midi("pan", pan)
        with self._lock:
            channel = self._require(line_id)
            current = self._overrides.get(line_id, (None, None))
            merged = (
                volume if volume is not None else current[0],
                pan if pan is not None else current[1],
            )
            applies = self._send_mix(line_id, channel, *merged)
            self._overrides[line_id] = merged
            self.commands_sent += 1
            return {"line": line_id, "volume": merged[0], "pan": merged[1], "applies": applies}

    def reset_mix(self, line_id: str) -> dict[str, Any]:
        with self._lock:
            channel = self._require(line_id)
            self._overrides.pop(line_id, None)
            if self._mix_route() is not None:
                self._send_mix(line_id, channel, None, None)
            return {"line": line_id, "volume": None, "pan": None}

    def _apply(self) -> dict[str, Any]:
        """Send only channel mute changes; audio releases notes of muted channels."""
        if self.source == "orchestration":
            # Phase 9 allocates channels dynamically: delegate to its role controls.
            role_mute = getattr(self.composer, "set_role_muted", None)
            solo = getattr(self.composer, "set_solo", None)
            if not callable(role_mute) or not callable(solo):
                raise MixerError("A orquestração ativa não oferece mute/solo por papel.")
            for line_id in self.channel_map():
                role_mute(line_id.split(":", 1)[1], line_id in self._muted)
            solo(None if self._solo is None else self._solo.split(":", 1)[1])
            self.commands_sent += 1
            return {
                "solo": self._solo,
                "muted": sorted(self._muted),
                "changed": [],
                "delegated_to": "orchestration",
            }
        muter = getattr(self.audio, "set_channel_muted", None)
        if not callable(muter):
            raise MixerError("O backend de áudio não oferece mute por canal.")
        changed = []
        for line_id, channel in self.channel_map().items():
            desired = not self._audible(line_id)
            if self._applied.get(channel, False) != desired:
                muter(channel, desired)
                self._applied[channel] = desired
                self.commands_sent += 1
                changed.append({"line": line_id, "channel_0_based": channel, "muted": desired})
        return {"solo": self._solo, "muted": sorted(self._muted), "changed": changed}

    def release_all(self) -> None:
        """Restore every channel this mixer muted (used on shutdown/reset)."""
        with self._lock:
            self._muted.clear()
            self._solo = None
            self._apply()
