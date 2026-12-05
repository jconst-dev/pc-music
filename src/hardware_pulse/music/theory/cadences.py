"""Conservative cadence candidates, distinct from formal phrase closure."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Sequence

from hardware_pulse.music.theory.harmony import ChordAnalysis


class CadenceType(str, Enum):
    AUTHENTIC = "authentic"
    PLAGAL = "plagal"
    HALF = "half"
    DECEPTIVE = "deceptive"
    II_V_I = "ii_v_i"


@dataclass(frozen=True, slots=True)
class CadenceAnalysis:
    kind: CadenceType | None
    local_resolution: bool
    phrase_end: bool
    context_sufficient: bool
    explanation: str


def identify_cadence(
    chords: Sequence[ChordAnalysis], *, phrase_end: bool = False
) -> CadenceAnalysis:
    if not chords:
        return CadenceAnalysis(None, False, phrase_end, False, "Nenhum acorde foi fornecido.")
    if any(not isinstance(chord, ChordAnalysis) for chord in chords):
        raise TypeError("A análise de cadência recebe itens ChordAnalysis.")
    recent = chords[-3:]
    if any(item.key != recent[-1].key for item in recent):
        return CadenceAnalysis(
            None,
            False,
            phrase_end,
            False,
            "A sequência atravessa contextos tonais; não há base para classificar uma cadência.",
        )
    roman = [item.roman_numeral.replace("maj7", "").replace("7", "") for item in recent]
    normalized = [value.replace("°", "").replace("ø", "").replace("+", "") for value in roman]
    key = recent[-1].key
    minor = key.mode_name in {"natural_minor", "harmonic_minor", "melodic_minor"}
    tonic = "i" if minor else "I"
    dominant = "V"
    predominant_minor = "ii"

    if len(normalized) >= 3 and normalized[-3:] == [predominant_minor, dominant, tonic]:
        kind, local = CadenceType.II_V_I, True
        explanation = "Padrão ii–V–I local; a função formal ainda depende da frase e do estilo."
    elif len(normalized) >= 2 and normalized[-2:] == [dominant, tonic]:
        kind, local = CadenceType.AUTHENTIC, True
        explanation = "Movimento V–I local compatível com resolução autêntica."
    elif len(normalized) >= 2 and normalized[-2:] in (["IV", "I"], ["iv", "i"]):
        kind, local = CadenceType.PLAGAL, True
        explanation = "Movimento IV–I local compatível com resolução plagal."
    elif len(normalized) >= 2 and normalized[-2] == dominant and normalized[-1] in {"vi", "VI"}:
        kind, local = CadenceType.DECEPTIVE, True
        explanation = "Resolução V–vi/VI compatível com cadência deceptiva local."
    elif normalized[-1] == dominant:
        kind, local = CadenceType.HALF, True
        explanation = "O último acorde é V; só é semicadência se a fronteira formal for confirmada."
    else:
        kind, local = None, False
        explanation = "O sufixo harmônico não corresponde a um dos padrões reconhecidos."

    enough = phrase_end and len(chords) >= 3
    if len(chords) < 3:
        explanation += (
            " Dois acordes identificam no máximo um gesto local, não provam cadência formal."
        )
    if not phrase_end:
        explanation += " Não foi informado fim de frase; conclusão formal permanece indeterminada."
    return CadenceAnalysis(kind, local, phrase_end, enough, explanation)
