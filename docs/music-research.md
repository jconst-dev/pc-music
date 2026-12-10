# Music research

This file records the sources consulted for the music theory core
(`src/hardware_pulse/music/theory`) and the genre engines
(`src/hardware_pulse/music/engines`). A rule is implemented only where a source
supported it; rules without a source are listed as design decisions.

Only sources that were actually consulted are listed. The **Access** column gives
the level of consultation:

- **search:** excerpts and summaries returned by a web search;
- **read:** the text was opened and read.

Nothing was copied. Each concept becomes an original computational rule, with a
test. Commercial books (Levine, Adler, Schoenberg and others) **were not
accessed** and are not cited.

## Theory (Teoria) — universal core

Sources located by search (access: search result; the full text was not read
unless stated):

- Open Music Theory (Gotham et al.), part "Chromaticism" — N6, augmented sixths
  (It/Fr/Ger), modal mixture, common-tone chords, Neo-Riemannian theory:
  https://viva.pressbooks.pub/openmusictheory/part/chromaticism/ ;
  https://human.libretexts.org/Bookshelves/Music/Music_Theory/Open_Music_Theory_2e_(Gotham_et_al.)/05%3A_Chromaticism
- Toussaint, "A Mathematical Analysis of African, Brazilian, and Cuban Clave
  Rhythms" (Bridges 2002): https://archive.bridgesmathart.org/2002/bridges2002-157.html ;
  review of *The Geometry of Musical Rhythm* (MTO 19.2):
  https://mtosmt.org/issues/mto.13.19.2/mto.13.19.2.gotham.php — son clave
  [3-3-4-2-4], tresillo = E(3,8).
- Krumhansl–Kessler (profiles) and the K–S algorithm: AMADS
  https://music-computing.github.io/amads/ (module `amads.pitch.key.profiles`; the original
  per-module page is no longer online) ;
  MTO 10.2 (Aarden & von Hippel):
  https://mtosmt.org/issues/mto.04.10.2/mto.04.10.2.aarden_hippel_6.2.1.php ;
  Essentia: https://essentia.upf.edu/reference/std_Key.html
- Jazz voicings (rootless A/B, shell, drop-2): Keller, HMC
  https://www.cs.hmc.edu/courses/2002/fall/mus84/rootless.pdf ;
  https://www.learnjazzstandards.com/blog/drop-2-voicings/ ;
  https://pianowithjonny.com/piano-lessons/rootless-voicings/
- Swing and ensemble timing: Friberg & Sundström (2002), *Music Perception*
  19(3):333–349, record https://cir.nii.ac.jp/crid/1362262943521999744 ;
  KTH https://www.speech.kth.se/music/performance/Texts/ensemble_swing.htm ;
  Honing & de Haas (2008) https://mcg.uva.nl/mcg-2023/papers/honing-haas-2008.pdf
- Samba/partido-alto (for Brazilian genres; positions NOT confirmed):
  https://www.teses.usp.br/teses/disponiveis/27/27157/tde-16082023-100957/publico/IgordeBruynFerrazVC.pdf ;
  https://econtents.sbu.unicamp.br/inpec/index.php/muspop/article/view/19941 ;
  https://www.unirio.br/cla%3B/ivl/cursos/marioseve.pdf

Reference knowledge cited without being re-read: Fux, *Gradus ad Parnassum*
(1st/2nd species rules); Caplin (sentence/period); Todd (1992) phrase-arc model;
Longuet-Higgins & Lee (syncopation); Butler (2006) form in EDM.

## Rock (engine `classic_rock`)

| Source | Access | Concept | Derived rule | Test |
|---|---|---|---|---|
| Drumeo, "A drummer's guide to rock" — https://www.drumeo.com/beat/a-drummers-guide-to-rock/ | search | snare on beats 2 and 4 (backbeat); a fill signals a transition | backbeat mandatory in 4/4; fill at the end of the phrase | `test_rock_keeps_backbeat_and_power_chords_at_every_energy` |
| LANDR, "Backbeat" — https://blog.landr.com/backbeat | search | backbeat = emphasis on 2 and 4 in 4/4 | same | same |
| Drumeo (half-time); Rock Guitar For Dummies, "Using half and double time" — https://www.dummies.com/article/academics-the-arts/music/instruments/guitar/using-half-and-double-time-when-playing-guitar-144864 | search | half-time: snare on beat 3, same tempo | `halftime` groove, more likely at low energy | analyzer accepts snare on 2, 3 or 4 |
| Gear4Music, "Basic drum beats" — https://www.gear4music.com/blog/?p=43811 | search | ghost notes on weak sixteenths, softer than the backbeat | ghost notes with velocity 18–28 on off-beat sixteenths, rate ∝ complexity | `ghost_notes` counter |
| Osborn, "Switching the backbeat" (MTO) — https://mtosmt.org/ojs/index.php/mto/article/view/808/180 | search | the backbeat is a convention, not a law; half-time switches create metric ambiguity | half-time is a weighted option, not fixed | — |
| Wikipedia "Power chord"; Guitar.com "Chord Clinic: Powerchords"; Hooktheory "Power chords" — https://en.wikipedia.org/wiki/Power_chord · https://www.guitar.com/lessons/chord-clinic-two-note-tricks/ · https://www.hooktheory.com/blog/power-chords/ | search | power chord = root + fifth (+ octave), no third; the third gets muddy with distortion | rock rhythm guitar **never** sounds the third; doubled octave at energy > 0.35 | `harmony_thirds == 0` |

**Limitation:** the rock sources are largely didactic and popular. The derived
rules are widely described conventions, and none of them depends on a single
source.

## Rock — harmony (harmonia), modulation and form

Access: search result (abstracts/slides); full text not read unless stated.

- de Clercq & Temperley (2011), "A corpus analysis of rock harmony",
  *Popular Music* 30(1):47–70 — https://rockcorpus.midside.com/2011_paper/declercq_temperley_2011.pdf ;
  2010 slides: https://www.midside.com/presentations/declercq_2010_nemcog_slides.pdf
  (most frequent chords I, IV, V, ♭VII, VI; IV > V; no strong asymmetry of
  fifth motion).
- Temperley (2011), "The Cadential IV in Rock", MTO 17.1 —
  https://www.mtosmt.org/issues/mto.11.17.1/mto.11.17.1.temperley.php
- Everett (2004), "Making Sense of Rock's Tonal Systems", MTO 10.4 —
  https://www.mtosmt.org/issues/mto.04.10.4/mto.04.10.4.w_everett.php ;
  Biamonte (modal/pentatonic patterns, double-plagal and Aeolian, cited via
  search).
- "Truck driver" modulation: Open Music Theory, "Modulation" —
  https://human.libretexts.org/Bookshelves/Music/Open_Music_Theory_1e/03:_Harmony/3.10:_Modulation ;
  Griffiths (2015), "Elevating form and elevating modulation", *Popular Music* —
  https://www.cambridge.org/core/journals/popular-music/article/elevating-form-and-elevating-modulation/07B39A90769518DFF1A5BA6C13687311
- Covach (2005), "Form in Rock Music: A Primer" (verse/chorus contrast) — cited
  from the literature, not re-read.

## Jazz (engine `jazz`)

Access levels: **full** = whole page read (the text; tables and examples given
as images are not readable and are marked); **search** = only the search result
excerpt. Sources that were first consulted only by search and later read in full
appear in the second table; those that could not be read are listed under
"Inaccessible".

### Search-level sources

| Source | Access | Concept | Derived rule | Test |
|---|---|---|---|---|
| Music Theory for the 21st-Century Classroom, "Jazz chord voicings" — https://musictheory.pugetsound.edu/mt21c/JazzChordVoicings.html | search | guide tones = 3rd and 7th; in progressions by fifths they move by step | every voicing contains the 3rd and 7th (or 4th/6th as substitutes) | `test_jazz_comping_states_guide_tones` |
| UNCW (R. Russell), "Using shell voicings" — https://people.uncw.edu/russellr/ShellVoicings.html | search | shell = 2–3 essential notes | `shell` (3rd + 7th) at complexity < 0.35 | `voicing_shell` counter |
| Harvey Mudd College (MUS 84), "Rootless voicings" — https://www.cs.hmc.edu/courses/2002/fall/mus84/rootless.pdf; The Jazz Piano Site — https://www.thejazzpianosite.com/jazz-piano-lessons/jazz-chord-voicings/rootless-voicings/ | search | voicings without the root (the bassist plays the root); A/B forms | A = 3-5-7-9; B = 7-9-3-5; pick the form with the least total voice movement | `voicing_A`/`voicing_B` counters |
| Guitar World, "Five steps to walking basslines" — https://www.guitarworld.com/lessons/jazz-guitar-corner-five-steps-walking-basslines-guitar; Yamaha Hub, "How to construct walking basslines" — https://hub.yamaha.com/guitars/bass/how-to-construct-walking-basslines; jazzguitar.be — https://www.jazzguitar.be/blog/walking-bass-lines/ | search | beat 1 = chord tone (root); beat 4 approaches the next root: chromatic (½ step above/below), dominant (5th above) or diatonic | each beat has a function; the last beat before a change picks below (45 %), above (30 %) or fifth (25 %) | `test_jazz_bass_walks_and_approaches_the_next_root` |
| UNCW, "Quarter-note lines" — https://people.uncw.edu/russellr/QuarterNoteLines2.html | search | quarter-note lines | density of 1 note per beat; optional *two-feel* at low energy | `walking` analyzer |

### Sources read in full

| Source (URL) | Access | Knowledge | Implemented rule | Test |
|---|---|---|---|---|
| thejazzpianosite.com — Available Tensions (https://thejazzpianosite.com/?p=325) | full (non-dominant table is an image) | non-dominant: a note ½ step above a chord tone = avoid; a whole step above = available tension; dominant: only ½ step above the 3rd and the 7th is avoid | `theory/tensions.tone_class` | `test_tension_rules_follow_the_documented_avoid_note_rule` |
| thejazzpianosite.com — Avoid Notes (…/jazz-improvisation/avoid-notes/) | full | avoid notes may be passing notes, without "sitting" on them; they must resolve | `resolve_avoid_notes` (head and solos) | `avoid_notes_resolved` counter; diagnostic 1.2 % |
| thejazzpianosite.com — Passing Notes (…/jazz-improvisation/passing-notes/) | full | targets = chord tones (guide tones), tensions or melody notes; diatonic or chromatic passing, shorter than the target | targets on strong beats; connectors on weak beats (improviser) | improviser tests |
| JMI — How to solo on a jazz blues, pt. 3 (https://jmi.edu.au/how-to-solo-on-a-jazz-blues-part-3-of-4/) | full (examples are images) | chord tones on the beats, passing notes on the off-beats; the 7th falls ½ step to the 3rd of the next chord; enclosures above–below, one above–two below, two above–one below | 2- and 3-note enclosures; guide-tone line | `test_solos_develop_ideas_across_phrases_and_use_enclosure_types` |
| LearnJazzStandards — guide tones (…/use-guide-tones-navigate-chord-changes/) | full (examples are images) | 3rd and 7th define the quality; guide-tone line moves by step | `guide_tone_motion`; guide-tone backgrounds; smoothness criterion for reharmonization | `test_jazz_horn_backgrounds_are_guide_tones`, `test_reharmonization_is_rule_based_melody_safe_and_smooth` |
| thejazzpianosite.com — How to reharmonize a song (…/how-to-reharmonize-a-song/) | full | acceptable harmony = guide tones + available tensions; "key melody note" (long, first, on the beat) | a substitution is accepted only if the head's key notes remain available (`melody_fits`) | same |
| thejazzpianosite.com — Passing Chords (…/jazz-chords/passing-chords/) | full | passing chord of ¼–½ bar; diminished ½ step below the next chord; chromatic slide on a held chord | `passing_diminished`, `side_slip` | same |
| thejazzpianosite.com — Chord Substitution (…/jazz-chords/chord-substitution/) | full | a substitute must contain the 3rd and 7th; iii for I; ii–V7 for V7; tritone | `diatonic_substitution`, `ii_v_insertion`, `tritone_substitution` | same |
| thejazzpianosite.com — Secondary Chords (…/jazz-chords/secondary-chords/) | full | only non-tonic diatonic chords are tonicized (not vii°) | precondition of `secondary_dominant` / `secondary_ii_v` | same |
| thejazzpianosite.com — Borrowed Chords (…/jazz-chords/borrowed-chords/) | full | minor iv, ♭VII7 (backdoor), minor ii–V (ii°–V7♭9) | `modal_interchange`, `backdoor`, V7♭9 to a minor target | same |
| thejazzpianosite.com — Tadd Dameron turnaround (…/turnarounds-the-tadd-dameron-turnaround/) | full (turnaround table is an image) | 1–2 bar turnaround when repeating the form; Dameron: minors → secondary dominants → tritone → maj7 | `turnaround_VI7`, `turnaround_dameron` (only at the end of the form) | same |
| thejazzpianosite.com — Melodic Minor Modes / Altered (…/melodic-minor-modes/) | full | altered scale over V7alt (or plain V7) | `altered_dominant` → altered scale in the improviser | same |
| Evan Rogers — Solos & Backgrounds (https://www.evanrogersmusic.com/blog-contents/big-band-arranging/solos-and-backgrounds) | full | backgrounds start on the 2nd pass through the A; unison; at the climax, stabs leaving space for the soloist; trading after the solos | backgrounds only after the chorus's 1st A; stabs in the final 8 bars at high intensity; trading in the last solo chorus | `test_jazz_horn_backgrounds_are_guide_tones`, `background_stabs` counter |
| Evan Rogers — Form and Structure (…/form-and-structure) | full | AABA, ABAC, 12-bar blues; B contrasts; last A equal to the second, more intense; energy rises after ~16 bars | AABA head with A3 = A2; contrasting B; per-section curves | `test_head_is_a_period_with_literal_a_sections_and_one_climax_in_the_bridge` |
| Evan Rogers — Jazz Harmony (…/jazz-harmony) | full | approach notes ½ step above/below, usually on the weak beat; an anticipation belongs to the next chord; "melodies use chord tones, tensions and approach notes" | head key notes = chord tone/tension; anticipation adjusted to the next chord | same |
| MT21C — Sentence, Period, Double Period, AABA, Motive, Melodic Alteration (musictheory.pugetsound.edu/mt21c/…) | full (figures unreadable) | sentence = idea + repetition/sequence + continuation → cadence; period = antecedent (weak cadence) + consequent (more conclusive), parallel when they start the same; 8-bar AABA; motive alterations (inversion, augmentation, fragment…) | `HeadComposer`: parallel period per A, sequence, fragmentation, open/closed ending; B by inversion + augmentation; solo development across phrases | head tests and `test_solos_develop_ideas_*` |
| Soundbrenner — Jazz waltz (https://www.soundbrenner.com/blogs/articles/jazz-waltz) | full | swung 3/4; ride "1, 2-and, 3-and" (practice, "not a rule"), variants stressing the and-of-2 or 2 and 3; bass walks in three, one-feel, or alternates; syncopated comping leaving space; two-bar groupings | `_bass_waltz`, `_drums_waltz`, `two_three` comping | `test_jazz_waltz_is_specialized_in_three` |

**Inaccessible (not used as a basis):** Open Music Theory (viva.pressbooks.pub
and pressbooks.nebraska.edu) — HTTP 403 on every page, including the jazz,
sentence and period chapters; Modern Drummer "bass drum comping in 3/4" —
paywall (introduction only); LJS 150 (enclosures) — examples only as images.
Citations of Broze & Shanahan and Open Music Theory that came from search only
were removed from the docstrings.

**Limitations:**
- Open Music Theory, jazz unit: only the table of contents was confirmed. The
  chapters have not been read and are not cited as a basis.
- Ride "spang-a-lang", hi-hat on 2 and 4 and conversational drum comping are
  widely known convention, but **no specific source was consulted** for them.

**Design decisions (not from a source):** hi-hat foot on beat 2 (and 3 at high
energy) in the jazz waltz; instrument comfort ranges and phrasing profiles
(breathing, density, articulation); energy thresholds of the 3/4 bass feels;
number of choruses and probabilities of intro/piano/trading; dynamic curve
levels; reharmonization budget by complexity (≈ 1 every 8 bars at 0, 1 every 3
at 1); guide-tone smoothness tolerance (+2 semitones; +4 for backdoor and
chromatic slide); key change between tunes in a set.

### Jazz — theme (tema)

The head (theme) rules come from the MT21C pages (sentence, period, AABA,
motive alteration) and from Evan Rogers (Form and Structure; Jazz Harmony),
listed in the table above: parallel period per A, literal A3 = A2, contrasting
B by inversion and augmentation, key notes as chord tones or tensions.

### Jazz — tensions (tensões)

The tension rules come from thejazzpianosite.com (Available Tensions, Avoid
Notes, Passing Notes) and the reharmonization pages listed in the table above:
½ step above a chord tone is an avoid note (on dominants only above the 3rd and
the 7th), avoid notes must resolve, and substitutions must keep the head's key
notes available.

## Metal (engine `heavy_metal`)

Access levels: **full** (the whole page was read), **search** (search excerpts
only), **partial** (only the indicated sections were read), **inaccessible**
(could not be opened; not cited as a basis).

### Search-level sources

| Source | Access | Concept | Derived rule | Test |
|---|---|---|---|---|
| Wikipedia "Heavy metal gallop" — https://en.wikipedia.org/wiki/Heavy_metal_gallop; Guitar World, "Gallop rhythms for heavy metal guitar" parts 1 and 2 — https://www.guitarworld.com/lessons/gallop-rhythms-heavy-metal-guitar-part-1 | search | gallop = eighth + two sixteenths; reverse gallop; sounds "metal" with palm mute | `gallop` and `reverse_gallop` figures in the riff vocabulary, on muted pedal notes | `test_metal_riff_fills_every_bar_of_every_meter_and_repeats_as_a_riff` |
| Guitar World, "How to use an open-string pedal tone to build heavy single-note riffs" — https://guitarworld.com/lessons/metal-life-how-use-open-string-pedal-tone-build-heavy-single-note-riffs; Premier Guitar, "Master heavy metal rhythms" — https://www.premierguitar.com/lessons/rock/master-heavy-metal-rhythms | search | repeated low pedal tone, with a Phrygian line on top; accents by releasing the mute | pedal = tonic, palm-muted; accented stabs on b2, b3, 4, b5, 5 and b7 over the pedal | `test_metal_low_energy_stays_heavy_and_riff_based` |
| Wikipedia "Heavy metal drumming" — https://en.wikipedia.org/wiki/Heavy_metal_drumming; "Blast beat" — https://en.wikipedia.org/wiki/Blast_beat | search | double kick; skank beat = fast 2/4 (alternating kick and snare); thrash alternates half-time, normal time and double time | `double_kick`, `thrash` (skank, simple meter only), `riff_unison` and `half_time_heavy` feels, chosen by energy | `metal_feel_*` counters |

### Sources read in full or in part

| Source | Access | What was learned | Engine rule | Test | Limitation |
|---|---|---|---|---|---|
| Hudson, "Compound AABA form and style distinction in heavy metal", MTO 27.1 | full up to §5.3 | buildup intro; pre-verse 46.7 %; verse/chorus rotation; B bridge with solo and (almost always) breakdown; re-intro 56.7 %; altered A′ reprise; compound AABA 59.5 %; second bridge ~13 %; AAB ending 9.7 %; riff modules ×2/4/8; end of buildup marked by full backbeat or blast | `METAL_FORMS`, `_riff_key` (re-intro = intro, reprise = altered verse), `_buildup_end` | `test_metal_song_follows_hudson_compound_form`, `test_metal_returning_sections_*`, `test_metal_breakdown_is_half_time_and_buildup_is_marked` | optional bridge lift (+1/+2 st, prepared by ♭II→i, returning at the re-intro/reprise); the interval is a design decision — Hudson describes the lift, not the interval |
| Garza, "Transcending time (not) in a moment", MTO 27.1 | full | six riff types; timekeeping cymbals; feels defined by kick/snare alternation (normal, half, double, blast); breakdown = slow feel, low palm mute, crash/china | `SECTION_FEELS`, `blast` feel, breakdown in `half_time_heavy` with china | `test_metal_feels_follow_sections`, `test_metal_blast_pattern_in_drums` | the cymbal taxonomies were not implemented one by one |
| Wikipedia "Heavy metal music", wikitext of §Harmony and §Typical harmonic structures (cites Walser 1993 and Lilja 2009) | partial (literal in those sections) | Aeolian and Phrygian modes; I–♭VI–♭VII, I–♭VII–(♭VI), I–♭VI–IV–♭VII; I–♭II–I, I–♭II–III, I–♭II–VII; tritone and chromatic relations; pedal point; short palm-muted figures | `PROGRESSIONS`, `SECTION_FAMILY` | `test_metal_owns_modal_power_chord_progressions` | no frequency data; the per-section loop choice is a design decision |
| Wikipedia "Power chord" | full | power chord = root + 5th (+ octave), harmonically indeterminate | `power` spec; the metric reads the dyad as indeterminate (`identity._fill_power`) | coherence metric | — |
| Wikipedia: "Heavy metal drumming", "Blast beat", "Heavy metal gallop"; MusicRadar; Guitar World (gallop); Guitar Chalk | full | traditional blast (alternating kick/snare), skank = half-time blast; gallop and reverse gallop | riff figures; `blast`, `thrash` | riff and drum tests | — |
| Pages on Phrygian dominant and harmonic minor; twin guitars in diatonic thirds | full | solo colour; harmonization in thirds | `metal_scale` (solo); `counter` | `test_metal_solo_scale_colours_mode` | — |
| Lilja, *Theory and Analysis of Classic Heavy Metal Harmony* (HELDA 10138/19430) | **inaccessible** (anti-bot block) | — | cited only via Wikipedia | — | — |
| Review by Hainaut (core.ac.uk) | **inaccessible** (403) | — | — | — | — |

**Limitation:** palm mute is approximated by a short note and lower velocity,
because GM has no dedicated muted sample.

**Design decisions without a specific source:**
- the progression family assigned to each section;
- per-section development plans (`TREATMENTS`) and source riffs
  (`RIFF_SOURCE`); question/answer between guitars; b7, 9 and 4 over a power
  chord treated as pentatonic tensions in the metric (the source only says
  "pentatonic and blues-derived features");
- blast only at energy ≥ 0.92 (classic heavy metal, not extreme metal);
- fifths pad only in the intro, bridge, re-intro and outro;
- the director's cadence as ♭VII–i or ♭II–i.

## Hard Rock (engine `hard_rock`)

Access levels: **full**, **partial** (only the indicated sections) and
**inaccessible**.

| Source | Access | What was learned | Engine rule | Test |
|---|---|---|---|---|
| Wikipedia "Hard rock" (wikitext) | full (in two readings) | riffs "outline chord progressions" (≠ metal: "stand-alone melodies", "no swing"); "some swing in the back beat"; drums "driving rhythms, strong bass drum and a backbeat on snare, sometimes using cymbals for emphasis"; bass "occasionally playing riffs, but usually providing a backing"; "string-bending blues-scale guitar solos", power chords; more "exuberant, good-time" than metal | riff relative to each bar's root; optional shuffle; feels; supporting bass with occasional unison | `test_riffs_outline_the_chord_progression`, `test_shuffle_*`, `test_bass_*` |
| Wikipedia "Riff" | full | riff = "short, repeated, memorable" and pitched low; "main hook"; "call and response often holds the song together" | 2-bar riff (call in power chords, answer in low notes); verse with voice and riff alternating | `test_verse_voice_and_riff_answer_each_other` |
| Wikipedia "Swing time" (target of "Shuffle rhythm") | full | 2:1 swing = triplet feel; shuffle | off-beat on the 3rd triplet (640 ticks) | `test_shuffle_*` |
| Wikipedia "Blues scale" | full | minor pentatonic + b5; the same scale is used over every chord of the 12-bar blues | riff answer and solo in the blues scale | `test_solo_scale_*` |
| Wikipedia "Guitar solo" | full | solo "between the second chorus and third verse"; rarely after the 1st chorus; extended solo in the outro; harmonized dual solos | 4 form templates; countermelody in thirds during the solo | `test_dual_lead_*` |
| Wikipedia "Power chord" | full | middle register, within an octave; distortion | power chords in the middle register | — |
| Wikipedia "Mixolydian mode" | full | I–♭VII–IV–V; ♭VII subtonic; use in rock | Mixolydian loops | `test_progressions_*` |
| Wikipedia "Chord progression" | full | I–♭VII–IV–I; I–IV–V; "no chord changes, remaining always upon the key-chord" (observed in hard rock); ascending i–♭III–IV–♭VI; I–VII–VI | families `rock_and_roll`, `monochord`, `pentatonic_ascent`, `aeolian` | same |
| Wikipedia "Beat (music)" (target of "Backbeat") | full | backbeat on 2 and 4; double backbeat; delayed backbeat (rock from the late 60s to the mid 70s) | `double_backbeat`, `delayed_backbeat` feels | `test_backbeat_*` |
| Wikipedia "Twelve-bar blues" | full | I–IV–V; the third line V–IV–I–I | solo = one 12-bar blues chorus | `test_solo_is_a_twelve_bar_blues_*` |
| Wikipedia "Boogie rock" | full | one-chord riff; 5th/6th alternation over the root; boogie/shuffle contrasting with straight eighths | `boogie` riff (only with shuffle and one chord) | `riff_kind_boogie` counter |
| Biamonte, *Music Theory Spectrum* 32/2 (2010) | partial: abstract only (paywalled text) | mentions "double-plagal and Aeolian progressions" | `double_plagal` family (♭VII–IV–I) supported only by the name in the abstract | — |
| Biamonte / Everett (MTO) | inaccessible (redirects to an error page) | — | — | — |

**Not found in the sources read:** modulation practice in hard rock, typical
tempos, kick and fill patterns, cowbell, specific bend, vibrato or double-stop
licks. Consequently the engine does not modulate on its own, and fills and
energy thresholds are design decisions.

**Design decisions without a source:**
- shuffle probability 0.35;
- progression families per section;
- call and acceleration cells;
- per-section development plans;
- intro with guitar only in the first 2 bars;
- crash on the pushes;
- longform forms and key relations for `hard_rock`;
- Hard Rock is manual-mode only (excluded from automatic selection).

## Progressive Rock (engine `progressive_rock`)

Sources read by a web-reading agent (Wikipedia), with access level:

| Source | Access | Use in the engine |
|---|---|---|
| Progressive rock | partial (≈80k of 106k characters) | "frequent" odd meters, multi-part suites, thematic unity, long solos, "jazz-style chords", "disjunctive key and modal shifts", drums with off-beat accents, Mellotron/Hammond/synthesizers |
| Time signature | full | odd and mixed meters; 2+2+3, 3+2 groupings |
| Metre (music) | full | polymeter: "bar sizes differ, beat remains constant" (ostinato cycle ≠ bar) |
| Mellotron | full | sustained strings/choir pad |
| Hammond organ | full | chords and solo lines on organ |
| Concept album; Rock opera | full | work in movements with recurring themes |
| Modulation (music) | full | common chord (pivot), common tone/chromatic, direct (phrase), truck driver |
| Ostinato | full | ostinatos/vamps establish the modal centre |
| Leitmotif | full | the theme "retain its identity if modified" → transformed return |

Not found in the sources read: pedals, tempo contrast within the suite, bass as
soloist, and a modulation practice specific to prog. The engine therefore uses
the generic types from "Modulation (music)" and keeps the tempo constant.

## Alternative Rock (engine `alternative_rock`)

### Genre sources

Sources read by a web-reading agent (Wikipedia), with access level:

| Source | Access | Usable findings |
|---|---|---|
| Alternative rock | partial (~20% literal, rest summary) | power chords, "chiming" riffs, fuzz and feedback; "no set musical style" |
| Grunge | partial (~14% literal) | more dissonant harmonies; soft/loud alternation as a convention ("stop-start"); slow, "sludgy" tempos; "ponderous" bass; down-tuning |
| Loud quiet loud | failed (HTTP 404) | — |
| Jangle pop | full | clean, bright arpeggios (12-string); 60s pop melodies |
| Drop D tuning | full | D5 on open strings, drone, fast power-chord changes |
| Shoegaze | partial (~23%) | layers of guitar with reverb/delay/chorus ("wash"); vocals low in the mix |
| Noise pop | full | dissonance and feedback over pop songwriting |

These genre sources did not cover chord types (add9, sus), named progressions,
modal harmony, modulation, verse/chorus structure or drum patterns, so the
academic sources below were consulted for harmony and form.

### Academic sources

| Source | Access | Findings used |
|---|---|---|
| Everett, "Making Sense of Rock's Tonal Systems" (MTO 10.4, 2004) | partial (~45% literal) | non-functional roots of major triads on I, ♭III, IV, ♭VI ("Smells Like Teen Spirit"); ♭VI–♭VII–I cadence; double plagal; I–♭VII–I neighbour over a tonic pedal; "thoroughly melodic" patterns; tonic asserted by metre; choruses in successively higher keys, by a half or whole step |
| Temperley (MTO 13.3); de Clercq & Temperley (MTO 17.3); Osborn (MTO 23.3) | failed (redirect to an error page) | — |
| Chromatic mediant; Neo-Riemannian theory (Wikipedia) | full | roots a third apart, with one common tone; L/P/R transformations |
| Doolittle (album) (Wikipedia) | partial (~32%) | "quiet verse / loud chorus"; verses over bass and drum patterns; the peak comes from the entry of distorted guitars; loud verse with gradual crescendo ("Gouge Away"); "beat-beat-beat-bang"; extended coda; C♯ pedal; 7♯9 chord ("Tame"); three-note bass; down-picked eighths |
| Post-punk; Indie rock (Wikipedia) | partial (~15–19%) | melodic bass; angular guitars; steady drums; jangle |

**Research vs. design.** The form, harmony, bass and modulation rules above come
from these sources. Design decisions, without a source: sus2/add9 in the verses,
the "feedback" drone in the countermelody, the semitone filter on the
pentatonic, and the probabilities.

## Blues Rock (engine `blues_rock`)

Sources read by a web-reading agent, with access level:

| Source | Access | Findings used |
|---|---|---|
| Blues rock (Wikipedia) | full | 12- and 16-bar blues structures; "straight eighth-note or rock rhythm instead of triplets"; heavy riffs; solos with bends; long jams; faster and more aggressive |
| Twelve-bar blues | full | I I I I IV IV I I V IV I V; standard V–IV–I–I; quick change (IV in bar 2); dominant sevenths "generally used throughout"; minor blues i7 … ♭VI7 V7 i7 |
| Eight-bar blues | full | I V7 IV7 IV7 I V7–IV7 I V7; the IV arrives in bar 3 |
| Sixteen-bar blues | full (page flagged "needs more citations") | 16 bars by extending bars 1–4 |
| Blue note | full | ♭3, ♭5, ♭7; sliding between notes is "essential"; dissonant clash with major chords |
| Blues scale | full | minor pentatonic + ♭5; one scale over all the changes |
| Turnaround (music) | full (jazz focus) | bar 12 may end on the dominant |
| Swing time (redirected from "Shuffle rhythm") | partial (~52%) | shuffle: the first note of the pair lasts twice as long |
| Call and response | partial (~78%) | phrases alternating between musicians |
| Blues | partial (~29%) | AAB in three 4-bar phrases; minor pentatonic with blue notes; backbeat on 2 and 4; walking bass |
| Everett (MTO 10.4) | partial (~45%) | major structure with a minor pentatonic melody; bass/piano boogie in major mode |

Not found: tempos in BPM, stop-time, drum patterns, placement of guitar fills,
solo development across choruses, modulation.

## Pop Rock (engine `pop_rock`)

| Source | Access | Findings used |
|---|---|---|
| Pop rock (Wikipedia) | partial (~54%) | emphasis on songwriting and recording |
| Power pop | partial (~34%) | melodic hooks, bell-like guitars, vocal harmonies, double backbeat |
| Soft rock | partial (~45%) | simple, melodic songs, "lush" production |
| I–V–vi–IV progression | partial (~33%) | I–V–vi–IV and rotations; I–V–♭VII–IV |
| '50s progression | partial (~44%) | I–vi–IV–V and variants, borrowed iv, half-bar harmonic rhythm, bass descending in thirds |
| Verse–chorus form | full | the chorus contrasts and has more dynamics and instrumentation |
| Song structure | partial (~51%) | standard form; verse prolongs the tonic (iii/vi); pre-chorus on IV/ii with a secondary dominant; chorus prolongs the tonic; middle eight after the 2nd chorus, ending on the dominant; outro with no new material and a fade; solo may use the melody; backing vocals |
| Hook (music) | full | the hook sits in the chorus |
| Thirty-two bar form (redirected from Middle eight) | full | 8-bar bridge |
| Modulation (music) (redirected from Truck driver's gear change) | partial (~59%) | phrase modulation at the end, without transition |
| Jangle pop | full | clean arpeggiated guitar (not used; already in Alternative Rock) |
| Everett (MTO 10.4) | partial (~45%) | common-practice tonal norms in 50s–60s pop; ♭VI–♭VII mixture; double plagal |

Not found: melodic range, chorus higher than the verse, verse vs. chorus
harmonic rhythm, guitar, keyboard, bass and drum parts, and tempo in BPM.

## Power Metal (engine `power_metal`)

| Source | Access | Findings used |
|---|---|---|
| Power metal (Wikipedia) | partial (~56%) | major and circle-of-fifths progressions; harmonic rhythm "once per measure or slower"; constant sixteenth-note double kick with snare accents; bursts of 3 to 6 strokes; bass on the roots; high clean tenor voice; layered vocals ("choral effect"); anthemic choruses; twin melodies; keyboards; fast solos |
| Speed metal | partial | contrast of speed and aggressiveness with heavy metal |
| Neoclassical metal | partial (~72%) | harmonic minor; diminished seventh chord as a "useful tool for modulation" |
| Bass drum (redirected from Double bass drumming) | partial | backbeat on 2 and 4 |
| Gallop (music) | failed (404); fallback Heavy metal gallop read in full | eighth + 2 sixteenths, palm-muted power chords |
| Harmonic minor scale | full | leading tone; use over V7 |
| Phrygian dominant scale | full | not used (no source links the scale to power metal) |
| Sweep picking | full | fast arpeggios of stacked triads over 1–2 octaves |
| Heavy metal music | partial (~14%) | context only |
| Helloween; Keeper of the Seven Keys I | partial / full | historical context; no form or key data |

Not found: BPM, form, modulation in the final chorus, thirds in the twin
guitars, neoclassical sequences.

## Progressive Metal (engine `progressive_metal`)

| Source | Access | Findings used |
|---|---|---|
| Progressive metal (Wikipedia) | partial (~48% literal) | "complex rhythms with frequent meter changes and intense syncopation"; "unorthodox harmonies", "dissonance"; aggression vs. "cerebral or quasi-classical" side; "trading solos"; clean/acoustic passages |
| Djent | full (body) | "heavily distorted, palm-muted guitar chords, syncopated riffs"; "polymetric groove"; "extended range guitars"; clean sections ("clean channel"); "virtuosic solos" |
| Polyrhythm | partial (~46%) | "3 evenly spaced notes against 2 (3:2) … hemiola"; "4:3" as dotted eighths against quarters |
| Metre (music) (redirected from Polymeter) | partial (~39%); Polymetre section only in summary [not verified] | "rhythm figures cycling over a 4/4 base"; "bar sizes differ, but the beat remains constant" |
| Metric modulation | full | "a change in pulse rate (tempo) and/or pulse grouping" from a value heard before |
| Meshuggah | partial (~26%); musical style only in summary [not verified] | "complex, polymetered song structures" (lead, literal); "4/4 core" and 4/4 × 23/16 (summary) |
| Dream Theater; Tool | partial (~17%; ~20%) | Tool "Schism": "multi-sectioned, odd-metered structure"; long forms |
| Seven-string guitar | partial (~64%) | low B; low riffs "preserving the full upper range … for solos" |

Design decisions (no source for intervals): riff vocabulary (pedal on the root
with b2, b5, b6), extended clean voicings, snare on 3 (half-time), return of the
main riff, cycle lengths 5–13. Not found: explicit 13/8, typical BPM,
guitar/bass/keyboard unison (page not read), specific scales (Phrygian/Locrian)
tied to the genre.

## Symphonic Metal (engine `symphonic_metal`)

| Source | Access | Findings used |
|---|---|---|
| Symphonic metal (Wikipedia) | partial (~55%) | "symphonic instruments, choirs and sometimes a full orchestra"; band with "relatively simple parts"; "simpler, catchier melodies"; soprano and "operatic lead vocals"; backing choir; "major-key fanfares"; "intense double bass sections" (death branch); long songs; film-score influence |
| Soprano | full | lyric soprano C4–D6 |
| Orchestration | partial (~36%) | polyphonic strings; melody in the first violins; strings in unison; cellos accompanying |
| Within Temptation | partial (~26%) | "Rapid orchestral strings move to the forefront on the chorus" |
| Gothic metal | partial (~25%) | "minor-key sounds"; "beauty and the beast" |
| Nightwish; Epica | partial (~19%; ~41%); style only in summary [not verified] | context; choir and strings in Epica's line-up |
| Film score | partial (~34%) | context (orchestral scores) |

Design decisions: chord loops, orchestral opening and interlude, chorus reprise
by the strings, forms. Not found: specific progressions, BPM, string ostinatos,
role of the brass, orchestral introductions.

## Open research questions

- Samba, forró and choro: the ANPPOM and USP/IEB articles were located by
  search but have not been read. Brazilian rules will be added only after
  reading them.
- Official MIDI documentation (RPN 0 / pitch bend) and FluidSynth: a local
  empirical test is needed before promising bends wider than 2 semitones.
- Chord-scale improvisation: depends on the OMT chapters, which were
  inaccessible.
- Jazz drums (ride "spang-a-lang", hi-hat on 2 and 4, conversational comping):
  a specific source is still needed.
- Alternative Rock harmony beyond the academic sources above (e.g. analyses of
  grunge/indie progressions).
