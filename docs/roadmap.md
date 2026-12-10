# Roadmap

Open work and known gaps, as of v1.0.0. Nothing here is promised; it is what is known to be
missing or unverified.

## Validation

- **Listening validation.** No genre or engine is `auditively_validated`. Mix balance, master
  level, genre calibration, preset choices and the response of each preset to MIDI controls
  (vibrato, pitch bend, sustain, expression) need human listening. Two fixes changed the live
  sound and have not been listened to since: melody velocities (previously almost inaudible) and
  binding the GM drum kit on channel 9 (drums were previously silent with FluidSynth 2.6.3).
- **Listening to the native Windows samples.** The v1.0 sessions on native Windows produced
  matched excerpts recorded before and after the audio-buffer fix (see
  [platform support](platform-support.md#native-windows-sessions-v10-2026-12-0910)). They still
  need to be heard, to confirm that the measured gaps were the audible clicks. The older scripted
  procedure in `tools/windows/` was not re-run for v1.0.
- **Clicks investigation.** Clicks were heard during an earlier native session. Two candidate
  causes remain:
  - Short device-side gaps with PortAudio's low-latency default. These were measured in v1.0
    (≈ 0.7 % of the time) and removed by the Windows audio defaults in `scripts/start.ps1`.
  - The timbre of GM program 28 (muted guitar) on the legacy lead.

  Which one, if either, was audible has to be settled by listening.
- **Telemetry → music perception.** Headless benchmarks verify dimensions and decisions; whether
  the music audibly responds to real activity has not been evaluated by ear.
- **Browsers.** Firefox, WebKit/Safari and screen readers are untested.

## Audio and timing

- Windows dispatch p95 of ~15 ms: evaluate high-resolution timers (`timeBeginPeriod` or
  high-resolution waits) with before/after measurements.
- Expose the instant of audio anomalies (underruns) in the API so isolated underruns can be
  attributed.
- Unexplained isolated scheduler delays in long headless runs (e.g. one 29.6 ms delay without an
  overlapping GC pause); a native leak has not been excluded for slow RSS growth seen in very long
  probes.
- Garbage-collector pauses (47–75 ms) when the recording model is built at finalization; harmless
  after the music ends, unmeasured if a following composition plays meanwhile.
- Stem sum vs dry mix leaves a −44.9 dB residual (not bit-exact, cause not isolated); stems are
  not padded to the mix length.
- The `processed` offline render uses constant DSP controls; live controls are not journaled.
- Offline onset offset of 3.56 ms not separated between sample attack and detector threshold.
- Acoustic latency has never been measured.
- No live per-line PCM stems or per-line meters: the synthesizer produces one stereo mix.

## Music

- Heuristics not calibrated by listening: forms, genre weights and affinities, tension and
  dynamics curves, thematic similarity floors, telemetry horizons, orchestration profiles.
- Thematic similarity: retrograde transformations are weakly recognized.
- Counterpoint is limited to imitation and strict canon; no fugue or invertible counterpoint.
- Program changes inside a composition have no crossfade.
- Mixer volume/pan apply from the next events of a channel, not to notes already sounding.

## Genres not implemented

The engine registry (`music/engines/registry.py`) catalogs 43 styles. Eleven have dedicated
engines (Classic Rock, Hard Rock, Progressive Rock, Alternative Rock, Blues Rock, Pop Rock, Heavy
Metal, Power Metal, Progressive Metal, Symphonic Metal, Jazz). Lo-Fi, Ambient, Electronic,
Classical and Orchestral are playable through the shared genre generators but have no dedicated
engine. The remaining styles are planned and not playable:

- Metal: Thrash Metal.
- Jazz: Smooth Jazz, Bebop, Swing, Jazz Fusion.
- Brazilian: Samba, Pagode, Bossa Nova, Choro, Forró, MPB (research on their rhythmic timelines
  could not yet be confirmed from sources).
- Pop: Pop, Synthpop, Indie Pop.
- Electronic: House, Techno, Trance, Drum and Bass, Synthwave.
- Classical: Baroque, Romantic, Cinematic.
- Atmospheric: Chillout.
- Others: Blues, Reggae, Funk, Soul.

Open research questions per family are in [music-research.md](music-research.md).

## Platform

- Windows PDH telemetry provider (CPU, committed memory, disks, interfaces, GPU engine/adapter
  memory), validated against Performance Monitor; ETW deliberately deferred.
- AMD and Intel GPU metrics (AMD SMI / ADLX, Intel Level Zero Sysman).
- NVML validation on a supported NVIDIA GPU.

## Project

- License: the project has no declared license yet; Pedalboard is GPL-3.0 and the pyFluidSynth
  license metadata is inconsistent between PyPI and upstream, so redistribution needs a decision.
- Provenance (hashes, licenses) of the native FluidSynth build and SoundFont used for validation
  should be recorded with each validation run.
