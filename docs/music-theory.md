# Motor de teoria musical — Fase 6

## Escopo e arquitetura

O pacote `hardware_pulse.music.theory` oferece modelos e operações puras para representar e analisar material musical. Ele não é importado pelo runtime de telemetria, compositor legado, scheduler, API ou backend de áudio. O compositor autônomo da Fase 7 reutiliza essas funções durante o planejamento antecipado; o motor teórico continua independente de telemetria e áudio.

Os modelos públicos são dataclasses congeladas, fórmulas são calculadas, e operações equivalentes produzem resultados determinísticos. O pacote usa somente a biblioteca padrão. Ele não acessa sensores, gera eventos por conta própria, escolhe progressões ou inicializa dispositivo/biblioteca nativa.

## Notas, grafia e MIDI

`Note(letter, accidental, octave)` preserva nome de letra, acidente de −2 a +2 e oitava opcional. `Note.parse()` aceita sustenido, bemol, duplo sustenido `##`/`x` e duplo bemol `bb`. Sem oitava, uma nota representa sua grafia/classe de altura; conversão para MIDI exige oitava.

- A convenção deste projeto fixa C4 em MIDI 60 e A4 em MIDI 69. O número MIDI é inequívoco; programas diferentes podem imprimir outra etiqueta de oitava para o mesmo número.
- Igualdade de `Note` compara a grafia completa. `same_pitch_class()` compara som na oitava abstrata; `same_sound()` compara som e registro quando ambos existem. C♯ e D♭ podem soar igual e continuam sendo grafias distintas.
- MIDI válido é 0–127. A frequência em temperamento igual é `A4 × 2^((midi − 69)/12)`; `A4=440 Hz` é padrão e pode ser substituído por referência positiva finita.
- `transpose_semitones()` faz transposição cromática e permite preferência de grafia por sustenidos/bemóis. `transpose_by_interval()` move também o nome de letra e a oitava para preservar a grafia diatônica.

## Intervalos

`Interval(number, quality, direction)` mantém número genérico, qualidade e direção. `interval_between()` primeiro conta as letras/oitavas e depois determina qualidade por semitons; portanto C♯–D♭ é uma segunda diminuta, apesar da distância sonora zero, e F♯–C é quinta diminuta enquanto C–F♯ é quarta aumentada. O pacote calcula intervalos simples e compostos, ascendente/descendente, inversão e transposição.

As qualidades implementadas são justo (`P`), maior (`M`), menor (`m`), aumentado (`A`) e diminuto (`d`). Qualidades duplas de intervalo não fazem parte do contrato atual; cálculos que exigiriam uma delas retornam erro explícito. A representação de notas, por sua vez, permite acidentes duplos.

## Escalas e modos

`build_scale(tonic, formula)` constrói uma coleção por offsets cromáticos em vez de guardar uma escala por tonalidade. Os nomes prontos estão em `SCALE_FORMULAS`:

| Estrutura | Fórmula em semitons desde a tônica |
|---|---|
| Maior / Jônio | 0, 2, 4, 5, 7, 9, 11 |
| Menor natural / Eólio | 0, 2, 3, 5, 7, 8, 10 |
| Menor harmônica | 0, 2, 3, 5, 7, 8, 11 |
| Menor melódica | 0, 2, 3, 5, 7, 9, 11 |
| Pentatônica maior | 0, 2, 4, 7, 9 |
| Pentatônica menor | 0, 3, 5, 7, 10 |
| Blues | 0, 3, 5, 6, 7, 10 |
| Cromática | 0–11 |
| Tons inteiros | 0, 2, 4, 6, 8, 10 |
| Octatônica meio-tom/tom | 0, 1, 3, 4, 6, 7, 9, 10 |
| Octatônica tom/meio-tom | 0, 2, 3, 5, 6, 8, 9, 11 |
| Dórico | 0, 2, 3, 5, 7, 9, 10 |
| Frígio | 0, 1, 3, 5, 7, 8, 10 |
| Lídio | 0, 2, 4, 6, 7, 9, 11 |
| Mixolídio | 0, 2, 4, 5, 7, 9, 10 |
| Lócrio | 0, 1, 3, 5, 6, 8, 10 |

`Scale` informa notas grafadas, pitch classes, padrão de passos, grau, pertencimento e notas que caem numa faixa MIDI. A construção usa o intervalo e o grau diatônico para escrever alterações coerentes; quando a fórmula não determina um grau diatônico único, aplica uma grafia convencional configurável.

Menor melódica explicita convenção: `convention="jazz"` usa a fórmula ascendente nos dois sentidos; `convention="classical", ascending=False` retorna a forma descendente natural. Isso representa duas convenções de análise, não afirma que toda música menor siga essas formas fixas.

## Tonalidade

`KeyContext` relaciona tônica e modo a uma coleção de graus. Isso é diferente de `Scale`, que descreve uma coleção, e de `pitch_classes`, que apenas enumera sons. Modos não são forçados a ter função tonal. Armaduras convencionais são apresentadas para tonalidades maior e menor natural com até sete acidentes; outros contextos retornam `None` em vez de inventar uma armadura.

O círculo das quintas calcula distância e `KeyContext.relative()`/`parallel()` relacionam tonalidades maior/menor natural. Relativo/paralelo não é definido automaticamente para qualquer modo. Uma grafia enarmônica pode levar a armadura fora da tabela convencional; nesse caso a propriedade retorna `None`.

## Acordes

`build_chord(root, quality, extensions=(), alterations=(), omissions=(), bass=None)` constrói uma estrutura abstrata. Qualidades: tríades maior, menor, diminuta e aumentada; suspensos `sus2`/`sus4`; maj7, dominante7, m7, mMaj7, meio-diminuto, diminuto7 e aumentado7. `m7b5`, `dim7`, `aug7`, `major7`, `minor7`, `minor_major7` e `7` são aliases.

Extensões aceitas: 6, 9, 11 e 13. Uma extensão 9/11/13 em acorde com sétima inclui as extensões intermediárias da pilha de terças. Em tríades maior/menor, a extensão cria a sétima convencional correspondente. `add_chord("C", "major", 9)` adiciona apenas D ao acorde C–E–G; `build_chord("C", "maj7", extensions=(9,))` constrói C–E–G–B–D. Suspensos não acrescentam terceira: substituem sua função por segunda ou quarta.

Alterações reconhecidas: `b5`, `#5`, `b9`, `#9`, `#11`, `b13`. A fórmula `dominant7 + b9 + #9`, por exemplo, mantém as duas nonas alteradas. b5 e #5 simultâneos são rejeitados; alterações/omissões inválidas e remoção da fundamental também são rejeitadas. O símbolo “alt” não define sozinho uma fórmula universal.

`ChordStructure` preserva graus e grafias sem registro MIDI. `realize(root_midi, inversion=..., bass_midi=..., doublings=...)` escolhe registro, inversão, baixo e duplicações explícitas. O resultado `ChordVoicing` valida limite MIDI, ordem e classes presentes. Omissões explícitas constroem voicings incompletos; extensões teóricas completas não são impostas ao compositor legado.

## Harmonia e funções

`build_diatonic_chord(scale, degree, voices=3|4)` empilha terças por graus numa escala heptatônica. A operação é recusada para coleções de cinco, seis, oito ou doze notas. `harmonize_scale()` gera os sete graus como estruturas, e `analyze_chord()` devolve grau, numeral romano e classificação funcional introdutória.

Em contexto maior, a aproximação inicial agrupa I/vi como tônica, ii/IV como predominante, V como dominante, vii° como dominante quando a qualidade sustenta essa leitura e iii como prolongamento. Em menor, i/III/VI são tônicos, ii°/iv predominantes e V/vii° podem ser dominantes quando sua qualidade cria a sensível. Menor natural não recebe dominante forte automaticamente. Modos diferentes de maior/menor retornam função ambígua/contextual.

`secondary_dominant()` cria a dominante do grau escolhido; `borrowed_chords()` compara harmonizações de modos paralelos maior/menor; `tritone_substitute()` calcula substituta de trítono para acorde dominante. `dominant_tendency_resolutions()` sugere movimentos convencionais de sensível e sétima. São possibilidades explicadas, não escolha automática de progressão. Para C maior, V/ii é A7; sua substituta por trítono é E♭7.

Limites e exemplos ampliados estão em [harmonic-analysis.md](harmonic-analysis.md). Em música modal, cromática ou não tonal, uma análise por numerais/funcões tonais pode ser ambígua ou inadequada.

## Cadências

`identify_cadence()` reconhece candidatos autêntico V–I/i, plagal IV/iv–I/i, semicadência em V, deceptiva V–vi/VI e sequência ii–V–I. A saída separa `local_resolution`, `phrase_end` e `context_sufficient`. Dois acordes podem mostrar um gesto V–I local, mas não bastam para provar conclusão formal; a fronteira de frase é informada externamente. O identificador não infere forma, métrica, melodia, posição estrutural nem estilo.

## Condução de vozes e contraponto

`score_voice_leading()` divulga movimento agregado e por voz, classes comuns, saltos, cruzamentos, espaçamentos e resoluções configuradas. `generate_voicings()` cruza classes do acorde com `VoiceRange` por voz e aplica um limite máximo de vozes, candidatos e nós de busca. Seu resultado é determinístico e ordenado pelo escore configurável. Penalidades podem ser ajustadas; cruzamento e saltos não são proibições universais. Resoluções de tendência são pares de pitch class informados pelo chamador.

`analyze_counterpoint()` informa movimento paralelo/similar/contrário/oblíquo, consonâncias por classe de altura, dissonâncias, cruzamento, saltos e uma razão descritiva de movimentos contrários/oblíquos. Sua representação atual recebe pitches MIDI sem grafia; logo a classificação de movimento paralelo usa tamanho cromático, e consonância é uma heurística tonal por pitch class. `CounterpointRuleSet` permite ativar restrições de quintas/oitavas paralelas, cruzamento, dissonância em posições fortes e resolução por grau conjunto. O padrão é exploratório, não impõe regras acadêmicas a outros estilos e não afirma implementar espécies completas.

## Modulação

`compare_keys()` conta sons comuns e acordes de tríade por classes idênticas que podem funcionar como pivôs. `nearby_keys()` ordena possibilidades pelo círculo de quintas e quantidade de pivôs, com limite de resultados. `Tonicization` representa uma tonicização de duração temporária; `Modulation` registra uma mudança efetiva proposta e possível acorde pivô. O pacote não decide quando uma peça modulou: isso depende de persistência, ênfase, frase, melodia e contexto estilístico não representados aqui.

## Ritmo

`Beat` e `Duration` guardam frações `Fraction`, enquanto o scheduler existente continua contando beats como semínimas. `TimeSignature` dá comprimento de compasso em beats de semínima, agrupamento e acento. Estão cobertos compassos simples, compostos e assimétricos como 2/4, 3/4, 4/4, 6/8, 9/8, 12/8, 5/4 e 7/8. O agrupamento assimétrico pode ser explícito, por exemplo 7/8 = 2+2+3.

`RhythmicEvent` representa início, duração, pausa e acento; `place_rhythmic_event()` obtém o acento da métrica. `RhythmicPattern` detecta notas que começam em posição fraca e atravessam acento mais forte. `Swing` representa a razão de deslocamento da segunda subdivisão em uma dupla; `Tuplet` calcula duração exata por razão, como três notas no tempo de duas. Esses contratos não dirigem o sequenciador nem geram padrões rítmicos nesta fase.

## Análise, desempenho e integração

As contagens de pertencimento, classes comuns, notas fora da escala, intervalos consonantes segundo a aproximação escolhida e distâncias são estruturais/descritivas. `evaluate_transition()` combina contribuições explicadas (notas comuns, movimento, aderência à escala, função e cardinalidade) em heurísticas de tensão/estabilidade normalizadas. Esses valores não medem percepção humana universal; pesos são configuráveis.

O benchmark isolado, sem sampler ou áudio, está em `benchmarks/music_theory.py`. Execute com `PYTHONPATH=src .venv/bin/python benchmarks/music_theory.py --iterations 100`. Mede construção de escalas, acordes, harmonização, busca limitada de voicings, avaliação de transição, cadência e comparação tonal. Os resultados desta validação estão em [validation.md](validation.md). Não há cache: resultados dessa medição devem demonstrar necessidade antes de qualquer otimização.

Os testes validam propriedades em doze classes de altura, conversões MIDI, fórmulas, estruturas, limites, comportamento determinístico e compatibilidade dos catorze rótulos/voicings da tabela legada. O motor teórico valida essa tabela sem substituí-la. `ComposerEngine`, eventos, seed, ordem de eventos, duração, scheduler e backend permanecem sem integração de composição nesta fase.

## Referências musicais

- Open Music Theory, [pitches e equivalência enarmônica](https://open-musictheory.github.io/docs/fundamentals/pitches/), [intervalos](https://open-musictheory.github.io/docs/fundamentals/intervals/) e [escalas/graus](https://open-musictheory.github.io/docs/fundamentals/scales/).
- Open Music Theory, [armaduras e círculo das quintas](https://open-musictheory.github.io/docs/fundamentals/key-signatures/) e [tríades/sétimas](https://open-musictheory.github.io/docs/fundamentals/triads/).
- Open Music Theory, [funções harmônicas](https://open-musictheory.github.io/docs/harmony/harmonicFunctions/), [movimentos contrapontísticos](https://open-musictheory.github.io/docs/fundamentals/motion-types/) e [espécie de contraponto](https://open-musictheory.github.io/vi/docs/voice-leading-and-model-composition/strict-two-voice-composition-species-counterpoint/first-species/).
- Open Music Theory, [métrica](https://open-musictheory.github.io/docs/fundamentals/meter/) e [valores rítmicos/pausas](https://open-musictheory.github.io/docs/fundamentals/rhythmic-values/).
- Puget Sound, Music Theory, [definições pedagógicas de cadências](https://musictheory.pugetsound.edu/mt21c/cadences.html); Open Music Theory, [tonicização e modulação com acordes pivô](https://viva.pressbooks.pub/openmusictheory/chapter/extended-tonicization-and-modulation-to-closely-related-keys/).
- MIDI Field Guide, [números de nota e referência A4](https://midi.community/docs/notes/); Miller Puckette, [The Theory and Technique of Electronic Music, frequência](https://msp.ucsd.edu/techniques/latest/book.pdf).

Essas fontes apresentam convenções ocidentais específicas. As regras implementadas são um subconjunto documentado e não definem uma teoria universal para toda música.

## Uso pelo compositor autônomo — Fase 7

O pacote `music/composition` usa `KeyContext`, `harmonize_scale()`, `build_diatonic_chord()`, `analyze_chord()`, `functional_possibilities()`, `generate_voicings()`, `TimeSignature`, `RhythmicPattern` e `place_rhythmic_event()`. A composição escolhe estruturas geradas em tempo de planejamento; não altera o contrato puro dessas operações, não duplica fórmulas e não chama teoria no caminho de note-on. Limites, pesos e resultados estão em [autonomous-composer.md](autonomous-composer.md) e [composition-planning.md](composition-planning.md).
