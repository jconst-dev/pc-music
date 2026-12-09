from hardware_pulse.audio.synthesizer import FluidSynthPCM


class ChannelInfoSynth:
    def channel_info(self, channel):
        return (3, 0, {0: 4, 1: 89, 2: 35, 3: 28, 9: 10}[channel], f"Preset {channel}")


class SynthWithoutChannelInfo:
    pass


class MutableChannelInfoSynth:
    def __init__(self):
        self.selected = {0: 4, 1: 89, 2: 35, 3: 28, 9: 10}
        self.selections = []

    def channel_info(self, channel):
        return (7, 0, self.selected[channel], f"Preset {self.selected[channel]}")

    def program_select(self, channel, soundfont_id, bank, program):
        self.selections.append((channel, soundfont_id, bank, program))
        self.selected[channel] = program
        return 0


def test_program_diagnostics_report_selected_and_soundfont_default_channel_programs() -> None:
    adapter = object.__new__(FluidSynthPCM)
    adapter.synth = ChannelInfoSynth()
    programs = adapter._read_channel_programs()

    assert programs["keys"]["program"] == 4
    assert programs["keys"]["selection_source"] == "program_select"
    assert programs["keys"]["soundfont_preset"] == "Preset 0"
    assert programs["drums"]["program"] == 10
    assert programs["drums"]["selection_source"] == "soundfont_default"
    assert programs["drums"]["soundfont_preset"] == "Preset 9"


def test_program_diagnostics_do_not_guess_default_drum_program_when_unqueryable() -> None:
    adapter = object.__new__(FluidSynthPCM)
    adapter.synth = SynthWithoutChannelInfo()
    programs = adapter._read_channel_programs()

    assert programs["lead"]["program"] == 28
    assert programs["drums"]["available"] is False
    assert programs["drums"]["program"] is None


def test_program_select_uses_zero_based_index_and_reports_effective_preset() -> None:
    adapter = object.__new__(FluidSynthPCM)
    adapter.synth = MutableChannelInfoSynth()
    adapter._soundfont_id = 7

    details = adapter.select_program("lead", 28, 0)

    assert adapter.synth.selections == [(3, 7, 0, 28)]
    assert details["requested_program_index_0_based"] == 28
    assert details["requested_gm_program_1_based"] == 29
    assert details["program_index_0_based"] == 28
    assert details["soundfont_preset"] == "Preset 28"
    assert details["verified"] is True


def test_init_binds_gm_drum_kit_on_percussion_channel(monkeypatch, tmp_path) -> None:
    # Regression (Phase 13 native validation): after sfload FluidSynth 2.6.3 left channel 9
    # on bank 128 with no preset, so drums were silent live and in offline renders.
    import importlib
    import types

    calls = []

    class FakeSynth:
        def __init__(self, **kwargs):
            pass

        def sfload(self, path):
            return 1

        def program_select(self, channel, soundfont_id, bank, program):
            calls.append((channel, soundfont_id, bank, program))
            return 0

        def delete(self):
            pass

    fake = types.SimpleNamespace(Synth=FakeSynth)
    real_import = importlib.import_module
    monkeypatch.setattr(
        importlib,
        "import_module",
        lambda name, *a: fake if name == "fluidsynth" else real_import(name, *a),
    )
    soundfont = tmp_path / "kit.sf2"
    soundfont.write_bytes(b"x")
    FluidSynthPCM(48000, soundfont)

    assert (9, 1, 128, 0) in calls
