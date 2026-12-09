# Exportação MIDI (Fase 13)

As exportações são geradas a partir do diário de eventos da gravação, nunca de
dados de exemplo. O escritor SMF é próprio e usa apenas a biblioteca padrão
(`recording/smf.py`). Os testes leem os arquivos gerados com um leitor
independente, o `mido` (MIT, dependência apenas de desenvolvimento).

## Tipos de exportação

| `kind` | Saída |
|---|---|
| `midi` | um arquivo SMF de tipo 1 (padrão) ou tipo 0 com todas as linhas, ou apenas as linhas em `roles` |
| `midi_lines` | um arquivo por linha musical |

Os dois modos de conteúdo são:

- **`performance`** (padrão): somente notas `played` e `cut`, com o fim real
  quando a nota foi cortada. As notas descartadas, suprimidas e não
  despachadas ficam fora, e a quantidade de cada uma é registrada em
  `notes_excluded` no relatório.
- **`planned`**: todas as notas aceitas pelo scheduler, nas posições e
  durações planejadas. Esse modo inclui notas que depois foram descartadas ou
  silenciadas, e o relatório deixa isso explícito.

## Estrutura do SMF tipo 1

A resolução é de 960 PPQ. Cada tick é calculado a partir do beat absoluto do
evento, sem acumular arredondamentos. Micro-timing, humanização, swing e
polirritmia já estão no `start_beat` de cada evento e são preservados sem
requantização.

- **Faixa 0 (regência):**
  - nome da composição e texto informativo;
  - mapa de andamento a partir das âncoras do scheduler;
  - fórmulas de compasso (compostas x/8 usam 36 clocks por pulso);
  - armaduras de clave;
  - marcadores de composição, seção, gênero, modulação e pausa.
- **Faixas 1..n:** uma por par (papel, canal), com nome legível do catálogo
  GM. Cada faixa contém:
  - bank select (CC0/CC32) e program change (não enviados no canal 10);
  - CC7, CC10 e CC11, apenas quando mudam;
  - os controles de cada nota (CC1, CC5, CC11, CC64, CC65 e pitch bend) nos
    seus offsets, com reset ao fim da nota, como o scheduler faz ao vivo.
- A origem é alinhada ao compasso da frase em que cai a primeira nota **da sessão**
  (`session_origin`), não do subconjunto exportado. Assim, os arquivos de "MIDI por
  linha" e os stems WAV começam todos no mesmo instante e se alinham entre si e com
  a mixagem.

No modo `planned`, notas sobrepostas da mesma altura no mesmo canal são
truncadas, pois o MIDI não as representa. O total aparece em
`overlaps_truncated`.

O tipo 0 contém os mesmos eventos fundidos em uma única faixa.

## O que o MIDI não representa e onde isso fica registrado

| Informação | Tratamento |
|---|---|
| Modos não maior/menor (dórico, lídio etc.) | armadura da escala maior relativa, mais um texto com o modo real; listado em `modes_not_representable` |
| Efeitos DSP (filtro, reverb, distorção, bitcrusher, limitador) | não exportados; o MIDI tem apenas eventos e o som depende do SoundFont |
| Notas descartadas no modo `performance` | excluídas e contadas em `notes_excluded` |
| Programas diferentes no mesmo canal ao mesmo tempo | contados em `channel_program_conflicts` |
| Rubato | representado pelo mapa de andamento do scheduler, e não como deslocamento de notas |

O relatório de cada exportação fica em `manifest.json → exports[].report`.
Quando o diário está incompleto (gravação interrompida ou fila com descarte),
a exportação recebe `journal_complete: false` e um aviso.

## Validação executada

`tools/phase13_genre_exports.py` exercita o pipeline real
(`LongFormComposerEngine → CompositionSequencer → MusicalScheduler`) com um
relógio simulado e a gravação real. Cada MIDI exportado é relido com o `mido`
e comparado com o diário. As verificações são:

- número de note-ons por modo, comparado com o modelo;
- pares note-on/note-off fechados;
- tipo do arquivo;
- metas presentes.

Resultado: 8 gêneros × 3 seeds × 10 min simulados = 24 execuções e 4 MIDIs por
execução (`performance`/`planned` × tipo 1/0). Foram 0 divergências e 0
lacunas de planejamento.

Limite do método: o relógio simulado tem temporização perfeita, então essa
validação não mede descartes por atraso. Atrasos e descartes sob carga real
são medidos nos benchmarks (`docs/validation.md`, Fase 13). A validação
confirma a correção dos eventos e do arquivo, não a qualidade musical.
