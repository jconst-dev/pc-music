from hardware_pulse.audio.synthesizer import FluidSynthPCM


class ChannelInfoSynth:
    def channel_info(self, channel):
        return (3, 0, {0: 4, 1: 89, 2: 35, 3: 28, 9: 10}[channel], f"Preset {channel}")


class SynthWithoutChannelInfo:
    pass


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
