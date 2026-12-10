"""Musical forms as data: section sequences with harmonic and formal roles.

Universal catalog that genre engines instantiate (an engine chooses forms,
lengths and repeats; the core only states what each form *is*).

Sources (docs/music-research.md §Teoria): Open Music Theory parts "Form"
(binary, ternary, rondo, sonata, theme & variations, strophic, AABA 32-bar,
verse–chorus, 12-bar blues) and "Popular music form"; jazz "head–solos–head"
practice; electronic dance music build/drop structure (Butler, *Unlocking
the Groove*, 2006 — cited from the literature, not re-read in this session).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FormSection:
    label: str  # e.g. "A", "verse", "exposition"
    function: str  # intro | statement | restatement | contrast | development |
    # transition | climax | solo | recapitulation | ending | build | drop | breakdown
    bars: int
    harmony: str = ""  # tonal plan hint: "I", "V", "relative", "free", "blues12", ...
    thematic: str = ""  # which material: "A", "B", "A'", "new", "solo"


@dataclass(frozen=True, slots=True)
class Form:
    name: str
    sections: tuple[FormSection, ...]
    family: str  # classical | popular | jazz | blues | electronic | free
    notes: str = ""

    @property
    def bars(self) -> int:
        return sum(s.bars for s in self.sections)

    def labels(self) -> tuple[str, ...]:
        return tuple(s.label for s in self.sections)


S = FormSection

FORMS: dict[str, Form] = {
    f.name: f
    for f in (
        Form(
            "binary",
            (S("A", "statement", 8, "I→V", "A"), S("B", "contrast", 8, "V→I", "B")),
            "classical",
            "AB; a primeira parte modula à dominante/relativa, a segunda volta",
        ),
        Form(
            "rounded_binary",
            (
                S("A", "statement", 8, "I→V", "A"),
                S("B", "development", 4, "V", "B"),
                S("A'", "recapitulation", 4, "I", "A"),
            ),
            "classical",
        ),
        Form(
            "ternary",
            (
                S("A", "statement", 8, "I", "A"),
                S("B", "contrast", 8, "relative", "B"),
                S("A", "recapitulation", 8, "I", "A"),
            ),
            "classical",
        ),
        Form(
            "rondo",
            (
                S("A", "statement", 8, "I", "A"),
                S("B", "contrast", 8, "V", "B"),
                S("A", "restatement", 8, "I", "A"),
                S("C", "contrast", 8, "iv", "C"),
                S("A", "recapitulation", 8, "I", "A"),
            ),
            "classical",
            "ABACA",
        ),
        Form(
            "sonata",
            (
                S("exposition_p", "statement", 8, "I", "A"),
                S("transition", "transition", 4, "I→V", "new"),
                S("exposition_s", "contrast", 8, "V", "B"),
                S("development", "development", 12, "free", "A"),
                S("recap_p", "recapitulation", 8, "I", "A"),
                S("recap_s", "recapitulation", 8, "I", "B"),
                S("coda", "ending", 4, "I", "A"),
            ),
            "classical",
            "tema principal na tônica, secundário na dominante; "
            "recapitulação resolve ambos na tônica",
        ),
        Form(
            "theme_variations",
            tuple(
                [S("theme", "statement", 8, "I", "A")]
                + [S(f"var{i}", "development", 8, "I", f"A{i}") for i in range(1, 5)]
            ),
            "classical",
        ),
        Form(
            "strophic",
            tuple(S(f"verse{i}", "statement", 8, "I", "A") for i in range(1, 4)),
            "popular",
        ),
        Form(
            "aaba_32",
            (
                S("A1", "statement", 8, "I", "A"),
                S("A2", "restatement", 8, "I", "A"),
                S("B", "contrast", 8, "IV/relative", "B"),
                S("A3", "recapitulation", 8, "I", "A"),
            ),
            "popular",
            "forma-canção de 32 compassos (Tin Pan Alley, standards de jazz)",
        ),
        Form(
            "verse_chorus",
            (
                S("intro", "intro", 4, "I", "new"),
                S("verse1", "statement", 8, "I", "A"),
                S("chorus1", "climax", 8, "I", "B"),
                S("verse2", "restatement", 8, "I", "A"),
                S("chorus2", "climax", 8, "I", "B"),
                S("bridge", "contrast", 8, "IV/vi", "C"),
                S("chorus3", "climax", 8, "I", "B"),
                S("outro", "ending", 4, "I", "B"),
            ),
            "popular",
        ),
        Form(
            "verse_chorus_solo",
            (
                S("intro", "intro", 4, "I", "riff"),
                S("verse1", "statement", 8, "I", "A"),
                S("chorus1", "climax", 8, "I", "B"),
                S("verse2", "restatement", 8, "I", "A"),
                S("chorus2", "climax", 8, "I", "B"),
                S("solo", "solo", 8, "I", "solo"),
                S("chorus3", "climax", 8, "I", "B"),
                S("outro", "ending", 4, "I", "riff"),
            ),
            "popular",
        ),
        Form(
            "blues_12",
            (
                S("line1", "statement", 4, "I", "a"),
                S("line2", "restatement", 4, "IV→I", "a"),
                S("line3", "contrast", 4, "V→IV→I", "b"),
            ),
            "blues",
            "AAB lírico sobre 12 compassos",
        ),
        Form(
            "head_solos_head",
            (
                S("intro", "intro", 4, "I", "new"),
                S("head", "statement", 32, "changes", "A"),
                S("solo1", "solo", 32, "changes", "solo"),
                S("solo2", "solo", 32, "changes", "solo"),
                S("trading", "solo", 16, "changes", "solo"),
                S("head_out", "recapitulation", 32, "changes", "A"),
                S("tag", "ending", 4, "I", "A"),
            ),
            "jazz",
        ),
        Form(
            "edm_build_drop",
            (
                S("intro", "intro", 16, "loop", "groove"),
                S("build1", "build", 8, "loop", "riser"),
                S("drop1", "drop", 16, "loop", "hook"),
                S("breakdown", "breakdown", 16, "loop", "pad"),
                S("build2", "build", 8, "loop", "riser"),
                S("drop2", "drop", 16, "loop", "hook'"),
                S("outro", "ending", 16, "loop", "groove"),
            ),
            "electronic",
        ),
        Form(
            "through_composed", tuple(S(x, "development", 8, "free", "new") for x in "ABCD"), "free"
        ),
        Form(
            "arch",
            (
                S("A", "statement", 8, "I", "A"),
                S("B", "contrast", 8, "V", "B"),
                S("C", "climax", 8, "free", "C"),
                S("B'", "restatement", 8, "V", "B"),
                S("A'", "ending", 8, "I", "A"),
            ),
            "free",
            "ABCBA",
        ),
    )
}


#: 12-bar blues harmonic templates (degrees relative to the tonic, per bar)
BLUES_12 = {
    "basic": ("I", "I", "I", "I", "IV", "IV", "I", "I", "V", "IV", "I", "V"),
    "quick_change": ("I", "IV", "I", "I", "IV", "IV", "I", "I", "V", "IV", "I", "V"),
    "jazz": ("I", "IV", "I", "v-I", "IV", "#iv°", "I", "VI", "ii", "V", "I-VI", "ii-V"),
    "minor": ("i", "i", "i", "i", "iv", "iv", "i", "i", "bVI", "V", "i", "V"),
}

#: rhythm changes A section (I Got Rhythm contrafact practice), two chords per bar
RHYTHM_CHANGES_A = ("I-vi", "ii-V", "I-vi", "ii-V", "I-I7", "IV-#iv°", "I-V", "I")

DEGREE_OFFSETS = {
    "I": 0,
    "i": 0,
    "bII": 1,
    "II": 2,
    "ii": 2,
    "bIII": 3,
    "III": 4,
    "iii": 4,
    "IV": 5,
    "iv": 5,
    "#iv°": 6,
    "V": 7,
    "v": 7,
    "bVI": 8,
    "VI": 9,
    "vi": 9,
    "bVII": 10,
    "VII": 11,
}


def degree_root(degree: str, tonic: int) -> int:
    return (tonic + DEGREE_OFFSETS[degree]) % 12


def form_for(family: str) -> tuple[Form, ...]:
    return tuple(f for f in FORMS.values() if f.family == family)
