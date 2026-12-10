# User guide

Start Hardware Pulse with `scripts/start.sh` (or `.\scripts\start.ps1` on Windows; see
[installation.md](installation.md)) and open <http://127.0.0.1:8321/> on the same computer. The
dashboard only accepts local access. The interface text is in Portuguese; the Portuguese labels
are given below in quotes.

Everything shown comes from the running process. When a value does not exist, the dashboard shows
its status (`UNAVAILABLE`, `UNSUPPORTED`, `PERMISSION_DENIED`, `ERROR`, `WARMING_UP`, `STALE`, or
"no samples") instead of zero.

![Overview](screenshots/ui/01-overview.png)

## Control bar

Present on every view:

| Control | Effect |
|---|---|
| ▶ Play | Plays, or resumes if paused. |
| ❚❚ Pause | Freezes the beat clock and releases notes. |
| ■ Stop | Pauses and sends all-notes-off (the application keeps running). |
| ✦ New composition | Requests a new long-form composition at the next boundary (long-form only). |
| Sound/Mute and volume | Master volume (0–0.5) and mute. |
| Space | Toggles play/pause outside form fields. |

The badge shows the playback state as read from the scheduler (playing, paused, stopped, error,
starting). The online/offline indicator reflects the state poller; on failure it backs off up to
30 s and shows the retry count.

## Views

### Overview ("Visão geral")

System and audio state; current music (genre, key, meter, BPM, chord, section); the composition's
form as blocks with the current section highlighted; a hardware summary with recent CPU history;
the 12 musical dimensions with their status.

### Hardware monitor ("Monitor de hardware")

![Hardware monitor](screenshots/ui/02-hardware.png)

Snapshot and counts per status, history charts (CPU, memory, pressure, aggregate network, GPU)
with gaps shaded, and the full metric list grouped by subsystem with text and status filters.

### Composition studio ("Estúdio de composição")

![Composition studio](screenshots/ui/03-studio.png)

- **Genre**: manual or automatic mode, the genre, and the genres automatic mode may choose.
  "Apply" takes effect at the next phrase boundary. "Cancel transition" works only while a change
  is planned or being prepared; the genre in progress is kept.
- **Instrumentation** ("Instrumentação"), from the next phrase:
  - *automatic* — the genre chooses roles and instruments;
  - *custom* — pick which roles sound (melody, harmony, bass, counter-melody, pad, drums) and the
    GM instrument for each; only the chosen roles play;
  - *solo* — a single instrument. Keyboards and harp cover melody, harmony and bass; guitars cover
    melody and harmony; any other instrument plays the melody alone.

  Lines are adapted to the chosen instrument: notes are moved by octaves into its playable range
  and techniques it cannot perform become the nearest idiomatic equivalent.
- **Themes** ("Temas"): a theme stores a genre plus the instrumentation currently in the form.
  Applying a theme sets both; while a theme is active, only an explicit request or the queue
  changes the genre.
- **Playlists and queue** ("Playlists e fila"): a playlist is an ordered list of themes, each held
  for a number of complete compositions (1–20). With long-form composition the queue advances by
  itself when that many compositions finish; "Next" advances manually; "Stop" ends the queue.
  Themes and playlists are saved in `studio.json` next to the preferences file.
- **Long-form composition**: identity (id, seed, initial and current key, meter), current
  section and phrase, goals, progress, the form as blocks, and the new-composition button.
- **Tension**: structural and local tension per phrase.
- **Main theme**: piano roll of the theme's contour. Onsets and intervals are real; the vertical
  starting pitch is illustrative.
- **MIDI events**: piano roll of dispatched events (filled) and planned events (outlined) with the
  current beat, plus a table of the latest events. "Dispatched" means delivered to the scheduler,
  not confirmed as rendered.
- **Long-form settings**: editable fields, each stating when it applies (next composition, next
  section, next phrase, end of composition). Changes are saved in the preferences.

### Genres

Sixteen runtime genres are available:

| Genre id | Label | Character |
|---|---|---|
| `lofi` | Lo-Fi | maj7/m7/9 chords, moderate swing, soft beat, economical bass. |
| `jazz` | Jazz | ii–V–I, extensions and altered dominants, tritone substitution, walking bass, comping. |
| `ambient` | Ambient | sustain, few attacks, open voicings, modal harmony, pedals. |
| `rock` | Rock | power chords, procedural riffs, bass locked to the kick, backbeat. |
| `metal` | Metal | pedal-tone riffs, palm mute, fast subdivisions, irregular meters. |
| `electronic` | Electronic | arpeggios, ostinatos, synth bass, layers with transformed repetition. |
| `classical` | Classical | functional harmony, antecedent/consequent, counterpoint, chamber texture. |
| `orchestral` | Orchestral | string, woodwind, brass and percussion families with selective doubling. |
| `hard_rock` | Hard Rock | blues-scale riffs, power chords, optional shuffle, boogie bass, solos with bends. |
| `progressive_rock` | Progressive Rock | suite in movements, returning transformed themes, odd meters, polymetric ostinato, organ and Mellotron-style pad. |
| `alternative_rock` | Alternative Rock | restrained verses, loud choruses with distorted guitars, non-functional loops, melodic bass, jangle arpeggios. |
| `blues_rock` | Blues Rock | 12-, 8- and 16-bar blues forms, AAB lines answered by guitar, boogie and walking bass, multi-chorus solos. |
| `pop_rock` | Pop Rock | functional major harmony, verse/pre-chorus/hooked chorus, middle eight, backing vocals, gear change, fade-out. |
| `power_metal` | Power Metal | anthems in major or harmonic minor, gallop palm mute, double-kick sixteenths, high choral choruses, sweep solos. |
| `progressive_metal` | Progressive Metal | polymetric riffs over a 4/4 core, odd-meter sections, hemiola and metric modulation, clean sections with extended chords. |
| `symphonic_metal` | Symphonic Metal | operatic soprano over orchestra and choir, simple band parts, minor verses, major fanfare choruses with fast strings. |

Automatic mode chooses among the first eight from the telemetry. The eight newer styles are
manual-only. Eleven styles have dedicated genre engines; the others use the shared genre
generators. None has been validated by listening yet. Details are in
[music-engine.md](music-engine.md#7-genre-composer).

### Musical mapping ("Mapeamento musical")

![Musical mapping](screenshots/ui/04-mapping.png)

The 12 dimensions with value and status, mapping statistics, which dimensions the composer is
consuming and which are in fallback, and, per dimension, the source metrics with input value,
normalized value, weight and transformation.

### Instrument mixer ("Mixer de instrumentos")

![Mixer](screenshots/ui/05-mixer.png)

One strip per line (`line:harmony`, `line:pad`, `line:bass`, `line:melody`, `line:counter`,
`line:arpeggio`, `line:reinforcement`, `line:timpani`, `line:drums`) with function, channel,
requested program, the preset FluidSynth actually resolved (when reported), active notes, mute
(M), solo (S), reset (↺) and volume (CC7) / pan (CC10) sliders. Lines outside the current
formation are dimmed, resting lines dashed, muted lines struck through. Mute and solo act on the
MIDI channel and release sounding notes. This is MIDI mixing, not per-stem PCM mixing. Below, the
GM catalog filters the 128 programs by text, family and compatible role, and lists GM percussion.


### Audio engine ("Motor de áudio")

![Audio engine](screenshots/ui/06-audio.png)

Backend, device, format, SoundFont, queue, underruns, overruns, clipping, errors, synthesis / DSP /
callback timing, RMS/peak meters in dBFS, level history, waveform and spectrum of real PCM blocks,
and the latency semantics (theoretical, queued, device-reported; acoustic not measured). The DSP
section selects effects; turning off the limiter asks for confirmation.

### Recordings ("Gravações")

![Recordings](screenshots/ui/07-recordings.png)

- **Live recording**: title, scope (whole session, current composition, N compositions, or an
  interval in seconds), whether to capture device audio and its WAV format (16-bit, 24-bit,
  32-bit float). Pause, resume, stop or cancel (cancel discards).
- **History**: recordings saved on this computer with free disk space; rename, delete (with
  confirmation), play files in the browser and download them.
- **Exports**, queued and cancellable:
  - MIDI type 1 or 0 of what was actually played ("performance") or of every accepted note
    including dropped ones ("planned"), for the whole mix or per line;
  - offline WAV, dry (FluidSynth only) or processed (DSP with constant controls, an
    approximation of the live chain), 44.1 or 48 kHz, mono or stereo;
  - stems: one offline render per line, aligned with the mix.

  For the exact sound you heard, use the live `audio.wav`.

### Diagnostics ("Diagnóstico")

![Diagnostics](screenshots/ui/08-diagnostics.png)

Process CPU (% of one core), RSS and threads; planning and scheduler health (dispatch delay,
dropped note-ons, skipped steps); the health of each dashboard poller. With
`PC_MUSIC_AUDIO_DIAGNOSTICS_ENABLED=true`, the audio diagnostic tools are also available: mute per
line, lead-line capture, A/B replay with another program, controlled synth tests, offline WAV of
the capture, and restore.

### Settings ("Configurações")

![Settings](screenshots/ui/09-settings.png)

The server configuration by category with the environment variable behind each value and whether
it needs a restart or which runtime control changes it. The browser does not change the
environment. "Dashboard refresh" sets each poller's interval, saved in this browser only.

## Mobile layout

The dashboard adapts to narrow screens:

![Mobile overview](screenshots/ui/10-mobile-overview.png)

## What persists

Master volume, DSP selection, mixer line overrides and long-form settings are saved and restored
at start-up; mute and solo are not, and playback never auto-resumes. `DELETE /api/preferences`
(see [api.md](api.md)) resets them. Themes and playlists persist in the Studio library.
Recordings persist in the recordings directory.

The screenshots show v1.0 running in headless mode (audio disabled), which is why the audio
status reads "disabled".
