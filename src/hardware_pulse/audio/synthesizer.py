"""Lazy, offline FluidSynth wrapper; it never opens an audio driver."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

from hardware_pulse.music.events import CHANNEL_FOR_INSTRUMENT


class SynthesizerError(RuntimeError):
    """Native synthesizer setup or rendering failed."""


PROGRAMS = {"keys": 4, "pad": 89, "bass": 35, "lead": 28}

GM_PROGRAM_NAMES = {
    0: "Acoustic Grand Piano",
    24: "Nylon Guitar",
    4: "Electric Piano 1",
    28: "Muted Guitar",
    35: "Slap Bass 1",
    40: "Violin",
    73: "Flute",
    89: "Pad 2 (warm)",
}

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
        for channel in sorted(set(CHANNEL_FOR_INSTRUMENT.values())):
            synth.cc(channel, 123, 0)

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
        result = self._require_synth().program_select(
            channel, self._soundfont_id, bank, program
        )
        if isinstance(result, int) and result < 0:
            raise SynthesizerError("FluidSynth rejeitou a seleção de programa.")
        self._channel_programs = self._read_channel_programs(
            requested_overrides={instrument: (program, bank)}
        )
        return self._channel_programs[instrument].copy()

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
                    selection_source="program_select",
                )
            if callable(channel_info):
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
                        continue
                    if isinstance(program, int) and 0 <= program <= 127:
                        if isinstance(preset_name, bytes):
                            preset_name = preset_name.decode("utf-8", errors="replace")
                        details.update(
                            available=True,
                            program=program,
                            program_index_0_based=program,
                            gm_program=program + 1,
                            gm_name=GM_PROGRAM_NAMES.get(program),
                            bank=bank,
                            soundfont_id=soundfont_id,
                            verified=True,
                            soundfont_preset=(
                                str(preset_name) if preset_name is not None else None
                            ),
                            selection_source=(
                                "program_select" if instrument in PROGRAMS else "soundfont_default"
                            ),
                        )
                except Exception:
                    # Keep the explicit program_select evidence if querying the binding fails.
                    pass
            result[instrument] = details
        return result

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
        for channel in sorted(set(CHANNEL_FOR_INSTRUMENT.values())):
            synth.cc(channel, 123, 0)

    def _require_synth(self) -> Any:
        if self.synth is None:
            raise SynthesizerError("FluidSynth já foi encerrado.")
        return self.synth
