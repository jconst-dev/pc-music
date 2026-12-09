"""Lazy, offline FluidSynth wrapper; it never opens an audio driver."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

from hardware_pulse.music.events import CHANNEL_FOR_INSTRUMENT
from hardware_pulse.music.orchestration.catalog import GM_PROGRAMS


class SynthesizerError(RuntimeError):
    """Native synthesizer setup or rendering failed."""


PROGRAMS = {"keys": 4, "pad": 89, "bass": 35, "lead": 28}
DRUM_BANK = 128
DRUM_KIT_PROGRAM = 0

GM_PROGRAM_NAMES = {item.index_0_based: item.name for item in GM_PROGRAMS}

DIAGNOSTIC_PROGRAMS = {
    28: "Muted Guitar",
    0: "Acoustic Grand Piano",
    24: "Nylon Guitar",
    73: "Flute",
    40: "Violin",
}


class FluidSynthPCM:
    """Own FluidSynth's MIDI state and return interleaved signed-16-bit stereo frames."""

    def __init__(
        self,
        sample_rate: int,
        soundfont_path: Path,
        native_library_path: Path | None = None,
    ) -> None:
        if not soundfont_path.is_file():
            raise SynthesizerError(f"SoundFont não encontrado: {soundfont_path}")
        self._dll_directory_handle: Any | None = None
        self.synth: Any | None = None
        self._soundfont_id: int | None = None
        self._channel_programs: dict[str, dict[str, Any]] = {}
        try:
            if native_library_path is not None:
                from hardware_pulse.audio.audio_engine import add_native_library_search_path

                self._dll_directory_handle = add_native_library_search_path(native_library_path)
            fluidsynth = importlib.import_module("fluidsynth")
            self.synth = fluidsynth.Synth(samplerate=sample_rate, gain=0.2)
            soundfont_id = self.synth.sfload(str(soundfont_path))
            if (
                isinstance(soundfont_id, bool)
                or not isinstance(soundfont_id, int)
                or soundfont_id < 0
            ):
                raise SynthesizerError(f"FluidSynth não carregou {soundfont_path}.")
            self._soundfont_id = soundfont_id
            for instrument, program in PROGRAMS.items():
                result = self.synth.program_select(
                    CHANNEL_FOR_INSTRUMENT[instrument], soundfont_id, 0, program
                )
                if isinstance(result, int) and result < 0:
                    raise SynthesizerError(f"FluidSynth rejeitou o programa MIDI de {instrument}.")
            # Regression (Phase 13 native validation): a fresh FluidSynth leaves channel 9 on
            # bank 128 with no preset bound after sfload, so every percussion note was silent
            # (peak 1 LSB). Bind the GM standard kit explicitly; a SoundFont without drums
            # simply keeps the channel unbound instead of aborting startup.
            self.synth.program_select(
                CHANNEL_FOR_INSTRUMENT["drums"], soundfont_id, DRUM_BANK, DRUM_KIT_PROGRAM
            )
            self._channel_programs = self._read_channel_programs()
        except SynthesizerError:
            self.shutdown()
            raise
        except (ImportError, OSError) as exc:
            self.shutdown()
            raise SynthesizerError(
                "FluidSynth indisponível. Instale o extra `audio` e a biblioteca nativa oficial "
                "compatível."
            ) from exc
        except (RuntimeError, TypeError, ValueError) as exc:
            self.shutdown()
            raise SynthesizerError(
                f"Falha ao iniciar FluidSynth sem driver de áudio: {exc}"
            ) from exc

    def note_on(self, channel: int, pitch: int, velocity: int) -> None:
        self._require_synth().noteon(channel, pitch, velocity)

    def note_off(self, channel: int, pitch: int) -> None:
        self._require_synth().noteoff(channel, pitch)

    def all_notes_off(self) -> None:
        synth = self.synth
        if synth is None:
            return
        self.all_notes_off_on(synth)

    def get_channel_programs(self) -> dict[str, dict[str, Any]]:
        """Return cached FluidSynth preset selections without crossing thread ownership."""
        return {name: details.copy() for name, details in self._channel_programs.items()}

    def select_program(self, instrument: str, program: int, bank: int = 0) -> dict[str, Any]:
        """Select a zero-based General MIDI program on the synth-owner thread."""
        if instrument not in CHANNEL_FOR_INSTRUMENT:
            raise ValueError(f"Instrumento MIDI desconhecido: {instrument}")
        if isinstance(program, bool) or not isinstance(program, int) or not 0 <= program <= 127:
            raise ValueError("program deve ser um índice MIDI entre 0 e 127.")
        if isinstance(bank, bool) or not isinstance(bank, int) or not 0 <= bank <= 16_383:
            raise ValueError("bank deve estar entre 0 e 16383.")
        if self._soundfont_id is None:
            raise SynthesizerError("Nenhum SoundFont está carregado.")
        channel = CHANNEL_FOR_INSTRUMENT[instrument]
        return self.select_channel_program(channel, program, bank, instrument_id=instrument)

    def select_channel_program(
        self,
        channel: int,
        program: int,
        bank: int = 0,
        *,
        instrument_id: str | None = None,
    ) -> dict[str, Any]:
        """Select and query a program on any conventional channel without opening a driver."""
        if isinstance(channel, bool) or not isinstance(channel, int) or not 0 <= channel <= 15:
            raise ValueError("channel deve estar entre 0 e 15.")
        if isinstance(program, bool) or not isinstance(program, int) or not 0 <= program <= 127:
            raise ValueError("program deve ser um índice MIDI entre 0 e 127.")
        if isinstance(bank, bool) or not isinstance(bank, int) or not 0 <= bank <= 16_383:
            raise ValueError("bank deve estar entre 0 e 16383.")
        if instrument_id is not None and (not isinstance(instrument_id, str) or not instrument_id):
            raise ValueError("instrument_id precisa ser texto não vazio.")
        if self._soundfont_id is None:
            raise SynthesizerError("Nenhum SoundFont está carregado.")
        result = self._require_synth().program_select(channel, self._soundfont_id, bank, program)
        if isinstance(result, int) and result < 0:
            raise SynthesizerError("FluidSynth rejeitou a seleção de programa.")
        name = instrument_id or f"channel:{channel}"
        details = self._read_channel_info(
            channel,
            instrument_id=name,
            requested_program=program,
            requested_bank=bank,
        )
        programs = getattr(self, "_channel_programs", {})
        programs[name] = details
        self._channel_programs = programs
        return details.copy()

    def _read_channel_programs(
        self,
        *,
        requested_overrides: dict[str, tuple[int, int]] | None = None,
    ) -> dict[str, dict[str, Any]]:
        synth = self._require_synth()
        channel_info = getattr(synth, "channel_info", None)
        requested_overrides = requested_overrides or {}
        result: dict[str, dict[str, Any]] = {}
        for instrument, channel in CHANNEL_FOR_INSTRUMENT.items():
            details: dict[str, Any] = {
                "channel": channel,
                "available": False,
                "program": None,
                "program_index_0_based": None,
                "gm_program": None,
                "gm_name": None,
                "bank": None,
                "soundfont_id": None,
                "soundfont_preset": None,
                "verified": False,
                "selection_source": "soundfont_default",
            }
            selected, requested_bank = requested_overrides.get(
                instrument, (PROGRAMS.get(instrument), 0)
            )
            details.update(
                requested_program_index_0_based=selected,
                requested_gm_program_1_based=None if selected is None else selected + 1,
                requested_bank=requested_bank if selected is not None else None,
                requested_soundfont_id=getattr(self, "_soundfont_id", None),
            )
            if selected is not None:
                details.update(
                    available=True,
                    program=selected,
                    program_index_0_based=selected,
                    gm_program=selected + 1,
                    gm_name=GM_PROGRAM_NAMES.get(selected),
                    bank=requested_bank,
                    selection_source=(
                        "program_select"
                        if instrument in requested_overrides
                        or (selected is not None and instrument != "drums")
                        else "soundfont_default"
                    ),
                )
            if callable(channel_info):
                details = self._read_channel_info(
                    channel,
                    instrument_id=instrument,
                    requested_program=selected,
                    requested_bank=requested_bank if selected is not None else None,
                    details=details,
                )
            result[instrument] = details
        return result

    def _read_channel_info(
        self,
        channel: int,
        *,
        instrument_id: str,
        requested_program: int | None,
        requested_bank: int | None,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        result = dict(details or {})
        result.update(
            channel=channel,
            available=requested_program is not None,
            program=requested_program,
            program_index_0_based=requested_program,
            gm_program=None if requested_program is None else requested_program + 1,
            gm_name=GM_PROGRAM_NAMES.get(requested_program),
            bank=requested_bank,
            soundfont_id=None,
            soundfont_preset=None,
            verified=False,
            requested_program_index_0_based=requested_program,
            requested_gm_program_1_based=(
                None if requested_program is None else requested_program + 1
            ),
            requested_bank=requested_bank,
            requested_soundfont_id=getattr(self, "_soundfont_id", None),
            instrument_id=instrument_id,
            selection_source="program_select"
            if requested_program is not None
            else "soundfont_default",
        )
        channel_info = getattr(self._require_synth(), "channel_info", None)
        if not callable(channel_info):
            return result
        try:
            info = channel_info(channel)
            if isinstance(info, dict):
                soundfont_id = info.get("sfont_id", info.get("sfid"))
                bank = info.get("bank_num", info.get("bank"))
                program = info.get("prog_num", info.get("program"))
                preset_name = info.get("preset_name", info.get("name"))
            elif isinstance(info, (tuple, list)) and len(info) >= 4:
                soundfont_id, bank, program, preset_name = info[:4]
            else:
                return result
            if isinstance(program, int) and 0 <= program <= 127:
                if isinstance(preset_name, bytes):
                    preset_name = preset_name.decode("utf-8", errors="replace")
                result.update(
                    available=True,
                    program=program,
                    program_index_0_based=program,
                    gm_program=program + 1,
                    gm_name=GM_PROGRAM_NAMES.get(program),
                    bank=bank,
                    soundfont_id=soundfont_id,
                    verified=True,
                    soundfont_preset=str(preset_name) if preset_name is not None else None,
                    selection_source=(
                        "program_select" if requested_program is not None else "soundfont_default"
                    ),
                )
        except Exception:
            # Requested values remain visible; they are not promoted to verified presets.
            pass
        return result

    def release_channel_controls(self, channel: int) -> None:
        release_expressive_controls(self._require_synth(), channel)

    def control_change(self, channel: int, controller: int, value: int) -> None:
        self._require_synth().cc(channel, controller, value)

    def render_s16(self, frames: int) -> Any:
        if isinstance(frames, bool) or not isinstance(frames, int) or frames < 1:
            raise ValueError("frames deve ser um inteiro positivo.")
        samples = self._require_synth().get_samples(frames)
        if len(samples) != frames * 2:
            raise SynthesizerError("FluidSynth retornou quantidade inesperada de amostras estéreo.")
        return samples

    def shutdown(self) -> None:
        synth, self.synth = self.synth, None
        if synth is not None:
            try:
                self.all_notes_off_on(synth)
            except Exception:
                pass
            try:
                synth.delete()
            except Exception:
                pass
        self._soundfont_id = None
        if self._dll_directory_handle is not None:
            try:
                self._dll_directory_handle.close()
            except Exception:
                pass
            self._dll_directory_handle = None

    def all_notes_off_on(self, synth: Any) -> None:
        """Release every note, including notes held by the sustain pedal.

        CC123 alone leaves sustained notes sounding while CC64 is down, so the
        pedal, portamento, modulation and pitch bend are reset first.
        """
        for channel in range(16):
            release_expressive_controls(synth, channel)
            synth.cc(channel, 123, 0)

    def pitch_bend(self, channel: int, value: int) -> None:
        self._require_synth().pitch_bend(channel, value)

    def _require_synth(self) -> Any:
        if self.synth is None:
            raise SynthesizerError("FluidSynth já foi encerrado.")
        return self.synth


def release_expressive_controls(synth: Any, channel: int) -> None:
    """CC64/CC65/CC1 to rest and pitch bend to centre (pyfluidsynth: 0 = centre)."""
    synth.cc(channel, 64, 0)
    synth.cc(channel, 65, 0)
    synth.cc(channel, 1, 0)
    bend = getattr(synth, "pitch_bend", None)
    if callable(bend):
        bend(channel, 0)
