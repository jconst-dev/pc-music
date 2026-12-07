# Fase 10 — Gêneros musicais avançados

**Estado:** implementação experimental, opt-in, sem validação nativa ou auditiva.
**Data:** 2026-12-07. **Branch:** `feat/advanced-musical-genres` (base `develop` = `df4e135`).
**Padrão preservado:** modo `legacy`; o compositor autônomo (F7) e a orquestração (F9)
continuam disponíveis e inalterados.

## Ativação

```powershell
$env:PC_MUSIC_COMPOSER_MODE = 'autonomous'
$env:PC_MUSIC_GENRES_ENABLED = 'true'
$env:PC_MUSIC_GENRE = 'jazz'              # lofi|jazz|ambient|rock|metal|electronic|classical|orchestral
$env:PC_MUSIC_GENRE_MODE = 'manual'       # ou auto
$env:PC_MUSIC_GENRE_ALLOWED = 'jazz,lofi' # vazio = todos (modo auto)
$env:PC_MUSIC_GENRE_MIN_DWELL_PHRASES = '4'
$env:PC_MUSIC_GENRE_HYSTERESIS = '0.08'
$env:PC_MUSIC_GENRE_MAX_POLYPHONY = '32'
$env:PC_MUSIC_GENRE_METER = '7/8'         # opcional: fixa o compasso
$env:PC_MUSIC_GENRE_GROUPING = '2+2+3'    # opcional, exige METER
$env:PC_MUSIC_GENRE_BPM = '0'             # 0 = derivado do gênero/energia; senão BPM do pulso
```

`PC_MUSIC_GENRES_ENABLED` exige o modo `autonomous` e é **exclusivo** com
`PC_MUSIC_ORCHESTRATION_ENABLED` (o compositor de gêneros já atribui programas e
canais). Configuração inválida falha na inicialização com mensagem explícita.

## Arquitetura

```text
coletores → TelemetrySampler → MusicalTelemetryMapper
  → GenreComposerEngine (thread de planejamento, 1–2 frases à frente)
      GenreSelector → plan_genre_phrase:
        formação → esqueleto harmônico → bateria → melodia → reharmonização
        → baixo/acompanhamento/pad/contramelodia/arpejo/reforço/tímpano
        → articulação → humanização → limites
  → MusicalEvent (canal, programa GM, CC7/10/11) → CompositionSequencer
  → MusicalScheduler → AudioEngine (worker único FluidSynth) → PCM/DSP
```

Pacote `src/hardware_pulse/music/genres/`:

| Módulo | Responsabilidade |
|---|---|
| `timing.py` | `Meter`, ticks inteiros (960/semínima), acentos, pulsos, subdivisão, swing, quiálteras, polirritmia, conversões exatas |
| `profiles.py` | 8 `GenreProfile` tipados (linguagens harmônica, rítmica e melódica, papéis, formação, dinâmica, humanização, afinidade) |
| `harmony.py` | vocabulário de acordes sobre `theory.chords`, gramática funcional, dispositivos e reharmonização avaliada contra a melodia |
| `lines.py` | melodia, baixo, acompanhamento, pad, contramelodia, arpejo, reforço, tímpano e bateria |
| `formation.py` | política de formação (linhas ≠ densidade de notas) |
| `articulation.py` | realização de articulações, humanização determinística e limites de segurança |
| `selection.py` | seleção manual/automática com histerese, permanência mínima e histórico limitado |
| `planner.py` | orquestra uma frase completa e mede cada etapa |
| `engine.py` | contrato de compositor em tempo de execução e snapshots |

Reutilização: teoria F6 (`build_chord`, `add_chord`, `harmonize_scale`, `KeyContext`,
`TimeSignature`, `motion_type`), avaliação F7 (`evaluate_candidate`, `select_ranked`),
filtro de elegibilidade F7 (`intent_from_snapshot`), eventos/canais/programas F9,
sequenciador, scheduler e worker de áudio sem alteração.

## Tempo, métrica e despacho

- Posições são **inteiros** em 960 ticks por semínima (divisível por 2, 3, 4, 5, 8,
  16, 32): semínimas, colcheias, semicolcheias, tercinas, pontuadas, pausas,
  ligaduras (durações longas), antecipações e síncopes são exatas.
- Compassos: 2/4, 3/4, 4/4, 5/4 (3+2, 2+3), 7/8 (2+2+3, 2+3+2, 3+2+2), 6/8, 9/8, 12/8.
- **Unidade de BPM:** compassos simples contam a unidade do denominador (semínima);
  compostos (6/8, 9/8, 12/8) contam a semínima pontuada; 7/8 conta a colcheia. O
  scheduler continua em semínimas/min; `Meter.quarter_bpm()` converte. 6/8 a 60
  equivale a 90 semínimas/min; 3/4 a 60 equivale a 60. O snapshot expõe ambos.
- 6/8 ≠ 3/4: mesma duração de compasso, mas acentos (0 e 1440 vs 0/960/1920),
  subdivisão (ternária vs binária) e unidade de pulso diferentes.
- O laço de 16 passos do sequenciador virou **grade de despacho** (240 ticks). Compassos
  e frases vêm do `Meter`; 7/8 tem 14 passos, 5/4 tem 20, 12/8 tem 24. Cada evento é
  convertido uma única vez de um tick absoluto inteiro → sem drift acumulado
  (testado em 10 000 compassos com `Fraction`). O caminho legado permanece intacto.
- Swing desloca apenas a segunda colcheia de cada par (Lo-Fi 3/5, Jazz 2/3) e só em
  subdivisão binária. Quiálteras substituem pulsos inteiros. Polirritmias 3:2 e 4:3
  coincidem no início do ciclo (testado).
- Mudança de andamento só ocorre na troca de gênero (fronteira de frase). Mudanças
  de métrica entre seções e forma ficam para a F11.

## Os oito gêneros (diferenças estruturais, não só BPM/timbre)

| Gênero | Harmonia | Ritmo/métrica | Melodia | Baixo / acompanhamento | Percussão |
|---|---|---|---|---|---|
| Lo-Fi | maj7, 6/9, maj9, m7–m11, 9/13; aproximação cromática, empréstimo, deceptiva | 4/4, swing 3/5, laid-back | relaxada, pausas, antecipações | econômico com antecipação; teclado com strum | bumbo/side-stick suaves |
| Jazz | ii–V–I, extensões, 7b9/7alt/7#11, trítono, tonicização, dim de passagem | 4/4 ou 3/4, swing 2/3, tercinas, 3:2 | improvisação com aproximações cromáticas/enclosure | walking bass; comping com shells evitando ataques da melodia | ride/hi-hat de pedal, comping de caixa |
| Ambient | add9, maj7#11, m9/m11, sus; modal (lídio/dórico), pedais | 4/4, 3/4, 6/8; 3:2 e 4:3 | notas longas, poucos ataques | pedal sustentado; pad aberto/quartal; shimmer polirrítmico | opcional, esparsa |
| Rock | power chords, tríades, add9; mixolídio/eólio, empréstimo | 4/4 (12/8 shuffle) | riff repetido com variação; glissando | baixo travado no bumbo; power chords marcato | backbeat, crash, viradas |
| Metal | power, pedal na tônica, frígio/eólio/harmônico, sensível secundária | 4/4, 7/8, 5/4, 12/8; 16 avos; 3:2, 4:3 | riff, tremolo, trinado | palm mute em semicolcheias com acentos nos agrupamentos | bumbo duplo limitado, ride |
| Electronic | tríades/add9/m7, sus, empréstimo, pedal | 4/4 “four on the floor”, 3:2 | hook curto repetido/transformado | synth bass em ostinato; arpejo (hemíola); stabs | bumbo em todos os pulsos, clap, claves polirrítmicas |
| Classical | tríades e 7ª funcionais; dominantes secundárias, sensíveis, tonicização | 4/4, 3/4, 6/8, 2/4 | lírica, antecedente/consequente, suspensões, apojaturas, trinados | baixo funcional com inversões e notas de passagem; Alberti | nenhuma |
| Orchestral | add9/madd9, empréstimo modal, deceptiva, pedal | 4/4, 3/4, 6/8, 9/8 | lírica com clímax | cordas (sustain/tremolo/pizzicato), contrabaixo, harpa, metais e tímpano seletivos | gran cassa/pratos em clímax e cadência |

## Harmonia e reharmonização

1. **Esqueleto:** até 6 candidatos gerados por gramática ponderada do gênero com
   cadência (autêntica, meia, plagal, deceptiva, modal, frígia, aberta); avaliados por
   coerência de cadência, notas comuns, tensão-alvo e variedade vs. frase anterior
   (tolerância a repetição maior em Rock/Metal/Electronic). Frases alternam papel
   antecedente/consequente (antecedente favorece meia cadência).
2. **Qualidades:** cada grau diatônico vira uma especificação do vocabulário do gênero;
   `harmonic_complexity` desloca a escolha de simples→rica. Grafia validada pelo motor
   de teoria; raízes de bII/bIII/bVI/bVII usam bemóis; falha de grafia cai para tríade
   com motivo registrado. Extensões não são todas tocadas: voicings omitem a quinta
   primeiro e shells usam 3ª/7ª/tensão.
3. **Dispositivos propostos por slot:** dominante secundária, sensível secundária
   (dim7), tonicização (ii/x–V/x), substituição de trítono, aproximação cromática,
   dim de passagem, empréstimo modal, cadência deceptiva, acorde suspenso, pedal
   (slash chords). Tonicização é local; a tonalidade da frase não muda (modulação = F11).
4. **Reharmonização após a melodia:** cada alternativa é pontuada pela
   compatibilidade com as notas da melodia sobre o slot (nota do acorde 1,0;
   tensão disponível 0,65; nota a evitar 0 em tempo forte). Alternativas com
   compatibilidade < 0,55 são rejeitadas. Limites: tônica de abertura preservada,
   orçamento de 12–45% dos slots por frase conforme complexidade, e porta de
   afinidade do gênero. Cada decisão fica no snapshot (`reharmonization`).

## Melodia e improvisação procedural

Ritmo por compasso a partir de densidade/atividade e síncope do gênero, com tercinas
opcionais; riffs/hooks repetem compassos de forma legítima (contada em
`melody_repeated_bars`); Classical reaproveita o ritmo do antecedente no consequente.
Passo 1 escolhe **notas estruturais** (tempos fortes, início de acorde, nota final)
entre notas do acorde, guiadas por contorno (arco com clímax em ~62%, onda, riff, hook)
e motivo anterior transformado (repetição, transposição, inversão, retrógrado).
Passo 2 preenche com **notas classificadas**: passagem, bordadura, aproximação
cromática, antecipação, suspensão (com resolução descendente por grau), apojatura,
ou passo diatônico. Quatro candidatos são avaliados (encaixe harmônico em tempos
fortes, grau conjunto vs. preferência, recuperação de salto, clímax único, repetição,
identidade motívica). Repetições involuntárias acima do limite do gênero são
quebradas e contadas (`melody_repetition_breaks`).

## Linhas independentes e contraponto

Cada linha tem função GM (`MusicalRole` F9), registro, ritmo e canal próprios:
contramelodia (`contrary`), condução de notas-guia (`guide_tones`, Jazz), resposta
nas pausas da melodia (`response`, inversão do fragmento), acompanhamento complementar
(comping evita ataques da melodia), arpejo/ostinato, pad/textura, reforço seletivo de
metais (só no compasso do clímax e na cadência), tímpano (tônica/dominante) e
percussão complementar. A contramelodia escolhe notas do acorde abaixo da melodia
minimizando custo de movimento (contrário 0, oblíquo 0,6, similar 1,6, paralelo 3,0;
quintas/oitavas paralelas +6) e preferindo terças/sextas. Movimentos são contados
(`counter_motion_*`).

## Formação

Número de linhas segue `0,6·textura + 0,25·energia + 0,15·dinâmica` entre os limites
mínimo/preferencial/máximo do gênero e a ordem de entrada (`entry_order`); a densidade
de notas de cada linha segue `rhythmic_density`. Textura baixa ⇒ **acompanhamento
esparso** (ex.: melodia + teclado), não solo; a formação mínima inclui a linha
principal em Lo-Fi, Jazz, Ambient, Classical e Orchestral. Mudança máxima de duas
linhas por frase. Solo intencional só em Jazz (12%) e Classical (6%) com atividade
melódica > 0,6, rotulado. Sem telemetria elegível: formação preferencial explícita.
Dimensão ausente usa 0,5 com motivo explícito.

## Articulação e humanização

| Articulação | Realização | Observação |
|---|---|---|
| normal, legato, staccato, tenuto, marcato, accent, sustain, palm mute | duração/velocity | legato conecta sem sobrepor; sustain não usa CC64 (fora do contrato) |
| strum, tremolo, trinado, glissando, ornamento | padrão de notas | tremolo medido (semicolcheias em acordes, fusas em linha), limitado |
| pizzicato | preset (GM 45) | só se o papel usa cordas; senão nota curta, contada como fallback |
| expressão | CC11 por evento | afeta o canal inteiro |
| vibrato, portamento | **indisponível** | `MusicalEvent` não carrega CC1/CC5/CC65/pitch bend; fallback explícito e contado |

Nenhum suporte nativo é declarado sem teste; o efeito audível depende do SoundFont.
Humanização determinística (`seed·1 000 003 + frase`): deslocamento limitado ±N ticks
por gênero + laid-back no Lo-Fi, bumbo/caixa em tempo inteiro ancorados, arco de
dinâmica (crescendo até o clímax, decrescendo na cadência), jitter de velocity e CC11.
Tudo é aplicado a ticks absolutos e limitado à frase.

## Segurança de runtime

- Todas as notas terminam até o fim da frase → troca de programa na fronteira é segura.
- Mesmo canal/pitch: duplicata simultânea descartada; sobreposição aparada.
- Limite por papel (baixo monofônico etc.) apara a voz mais antiga antes de descartar.
- Polifonia global (padrão 32): papéis de menor prioridade cedem primeiro.
- Percussão restrita a GM 35–81 no canal 10; programas por canal fixos durante o gênero.
- Descartes por motivo (`polyphony_role`, `polyphony_global`, `duplicate_channel_pitch`,
  `overlap_same_channel_pitch`, `outside_phrase`, …) separados de ajustes
  (`clipped_at_phrase_end`, `overlap_trimmed`).
- Melody/harmony/pad/bass/drums mantêm os nomes e canais legados (`lead`=3, `keys`=0,
  `pad`=1, `bass`=2, `drums`=9) para preservar mute por papel, captura do Lead e
  diagnósticos F8.1. Novas linhas usam canais 4–7.
- Planejamento fora do callback; filas por passo limitadas; histórico de tempos 1024
  amostras; decisões 16; frases 8. Falha de planejamento vira silêncio contado.

## API e dashboard

- `GET /api/genre` — gênero, modo, permitidos, compasso/agrupamento/subdivisão,
  BPM do pulso e semínimas, formação e razões, papéis/canais/programas (não
  verificados), acorde/função/extensões/recurso, progressão, reharmonização,
  articulações, ritmo, repetição, descartes, telemetria usada e tempos de planejamento.
- `PUT /api/genre` — `{"mode":"manual","genre":"jazz"}` ou
  `{"mode":"auto","allowed":["lofi","jazz"]}`; somente loopback/origem local; vale a
  partir da próxima frase não planejada.
- `/api/stats` inclui `genre`. O dashboard ganhou o painel “Gênero e estrutura”, sem
  redesign (F12).

## Limitações conhecidas

- Sem validação auditiva/nativa: presets, articulações reais e equilíbrio de mixagem
  dependem do SoundFont; escuta humana fica separada (F14).
- Vibrato/portamento/pitch bend/CC64 não executados (contrato de eventos).
- Mudança de gênero aplicada com latência de até ~2 frases (frases já planejadas não
  são refeitas).
- Tonalidade fixa pela configuração; modo escolhido por gênero; modulação estrutural,
  forma e métrica entre seções = F11.
- Heurísticas de afinidade de gênero e de compatibilidade melódica não são medidas
  de qualidade artística.
