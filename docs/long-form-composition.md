# Fase 11 — Composição adaptativa e desenvolvimento musical de longo prazo

**Estado desta revisão:** implementação experimental, com validação apenas
headless (WSL2, sink silencioso). Não houve execução nativa no Windows nem
avaliação auditiva humana.
**Data:** 2026-12-07.
**Modo padrão:** inalterado. A composição de longo prazo só é ativada por
`PC_MUSIC_LONGFORM_ENABLED=true`, que exige o compositor de gêneros da Fase 10.

Este documento separa quatro níveis de evidência:
- **implementação**: o que o código faz;
- **heurística**: pesos e escolhas não calibrados por escuta;
- **teste controlado**: fixtures sintéticas rotuladas, usadas só em testes e benchmarks;
- **validação headless**: telemetria real, sem síntese de áudio.

Nenhum resultado aqui comprova qualidade sonora.

## 1. Revisão arquitetural F9 × F10

| Aspecto | F9 (`OrchestratedComposerEngine`) | F10 (`GenreComposerEngine`) |
|---|---|---|
| Fonte das notas | compositor autônomo F7 (uma linha de lead + papéis legados) | o próprio planejador escreve todas as linhas |
| Papel da camada | adaptador: reatribui canais, programas, oitavas, percussão e mixagem *depois* da composição | decide formação, canais e programas *durante* a composição |
| Canais | `MidiChannelAllocator` dinâmico | `ROLE_CHANNELS` fixo por papel (percussão no índice 9) |
| Programas | catálogo GM da F9 (`GM_PROGRAMS`) | índices GM fixos nos perfis de gênero |
| Percussão | `GM_PERCUSSION_NOTES` e regras de execução | constantes GM em `lines.py` |
| Articulações | duração, velocity e CC | duração, velocity, padrões de notas, preset e CC11 |
| Diagnósticos | snapshot de orquestração, programa efetivo via FluidSynth | snapshot de gênero, `program_verified: False` |
| Contrato com o sequenciador | idêntico (`get_next_step`, `bpm`, `skip_steps`…) | idêntico |

**Conclusão.** A exclusividade entre os dois modos é **legítima**. Ligar os dois
ao mesmo tempo criaria duas cadeias de decisão de instrumentação sobre o mesmo
material: a F9 reorquestraria linhas que a F10 já distribuiu entre papéis. Os dois
não são motores paralelos de composição: a F9 é um adaptador sobre o compositor
autônomo, e a F10 é um compositor multi-linha.

A fragmentação comprovada estava nos **dados de instrumentação**. Os perfis da
F10 usam índices GM e notas de percussão sem passar pelo catálogo da F9. Correções
feitas nesta fase:
- O snapshot de gênero passa a resolver nome e família de cada programa pelo
  catálogo da F9 (`get_program`), que vira a única fonte de nomes e famílias GM.
- Um teste (`test_genre_programs_and_drums_live_in_the_shared_gm_catalogue`)
  garante que todo programa dos perfis e toda nota de percussão gerada existem nos
  catálogos da F9.

Não houve reescrita. O allocator dinâmico e a confirmação do programa efetivo da
F9 não foram ligados à F10 (dívida registrada).

A F11 **não** cria um terceiro motor. `LongFormComposerEngine` herda de
`GenreComposerEngine` e substitui só duas coisas: o passo que planeja uma frase e
a fonte de BPM. Por composição existe uma única cadeia de decisão:

```text
TelemetrySampler → MusicalTelemetryMapper → LongFormDirector (estrutura)
  → PhraseDirective → plan_genre_phrase (F10: notas, acordes, ritmos, articulações)
  → MusicalEvent → CompositionSequencer → MusicalScheduler → AudioEngine
```

## 2. Planejamento hierárquico

| Nível | Onde | Decide |
|---|---|---|
| Composição | `LongFormDirector._new_composition` | identidade, forma, trajetória tonal, temas, programas |
| Seção | `_enter_section` | região tonal e modulação, compasso, ênfase instrumental |
| Subseção / período | posição da frase na seção (antecedente/consequente, última frase) | cadências, sequência do tema |
| Frase | `next_phrase` → `PhraseDirective` | dimensões estruturais, curvas de dinâmica e andamento, formação |
| Motivo | `_themes_for` → `ThemePlacement` | qual célula, transformação e transposição |
| Evento | planejador da F10 | notas, voicings, articulações, humanização |

O diretor roda na thread de planejamento que já existia; nada estrutural roda no
callback de áudio. `PhraseDirective()` vazio reproduz exatamente a F10, e há teste
para isso.

## 3. Identidade musical

`CompositionIdentity` (tipada) guarda:
- identificador, seed e gênero;
- tonalidade inicial e atual, modo, compasso inicial e atual, pulso;
- forma e trajetória tonal;
- tema principal (A) e secundários (B, C);
- traços rítmicos (swing, síncope, densidade);
- base de complexidade harmônica, perfil de formação e de dinâmica;
- contorno de tensão das seções e preferências de desenvolvimento;
- programas e histórico estrutural limitado (32 eventos).

Os temas são células de um compasso **geradas proceduralmente** a partir da
linguagem rítmica e melódica do gênero. Nenhuma música existente nem sequência
pronta é usada. Cada nova identidade é comparada com o arquivo de identidades
anteriores (até 4) e tenta até 4 vezes atingir novidade ≥ 0,25.

## 4. Formas

`binary`, `ternary`, `ternary_expanded`, `rondo` (ABACA), `variations`, `arc`
(introdução, exposição, desenvolvimento, clímax e resolução), `cyclic`,
`progressive` e `free`.

- As formas são gramáticas de papéis de seção, não peças armazenadas.
- A duração de cada seção é escalada para a duração-alvo
  (`PC_MUSIC_LONGFORM_MINUTES`), dentro dos limites de cada seção.
- `free` faz um passeio aleatório restrito por transições permitidas entre papéis
  e termina obrigatoriamente em resolução ou coda. Em 30 seeds, produziu pelo
  menos 5 sequências diferentes (teste).
- Cada gênero tem pesos de forma próprios (`GENRE_FORMS`), por exemplo cyclic no
  ambient, progressive no metal e ternary_expanded no classical. Os pesos são
  heurísticos.
- **Não** há suporte a forma-sonata completa, fuga ou cânone, e nada disso é
  declarado.

## 5. Seções

Os papéis de seção são introdução, exposição, desenvolvimento, contraste,
transição, reexposição, clímax, resolução, coda e variação. Cada um tem objetivos
próprios em `SectionGoals`:
- duração mínima e máxima em frases;
- tensão e dinâmica no início e no fim;
- densidade e fração da formação;
- complexidade harmônica;
- uso temático;
- cadência final;
- objetivos harmônico, melódico, rítmico e instrumental;
- fator de andamento;
- permissão de modular ou mudar compasso, pedal, modo de contraponto e pausa final.

**Transição de seção:** a seção termina quando cumpre o número de frases
planejado. A telemetria só pode encurtá-la depois de confirmar uma mudança
estrutural (seção 13). Seções nunca mudam a cada atualização da telemetria.

## 6. Memória temática

`ThemeMemory` tem capacidade padrão de 12 entradas (configurável de 3 a 32) e
guarda, por entrada:
- célula, contorno e intervalo característico;
- transformações recentes (até 8);
- contextos harmônicos (até 4);
- instrumentos e registros (até 4 cada);
- seções em que apareceu (até 8);
- usos e frases desde o último uso;
- similaridade realizada (até 8).

Políticas de retenção:
- **Temas primário e secundários:** ficam fixos durante a composição.
- **Células derivadas:** quando a memória enche, sai a de menor escore
  `importância × (1 + 0,2·usos) / (1 + 0,15·idade)`.
- **Quase duplicatas** (similaridade ≥ 0,97) substituem a entrada em vez de criar
  uma nova.
- **Nova composição:** os temas primários vão para o arquivo e a memória é
  esvaziada.

A memória não guarda telemetria bruta e não usa banco de dados.

## 7. Desenvolvimento temático

- **Transformações de célula:** inversão, retrogradação, aumentação, diminuição,
  fragmentação, extensão, variação rítmica, variação melódica, deslocamento
  métrico e ornamentação. A combinação de motivos (cabeça de A com cauda de B)
  também opera sobre a célula.
- **Transformações de colocação**, aplicadas quando a célula entra na frase:
  - transposição diatônica (`degree_shift`) e cromática (`semitone_shift`);
  - sequenciação (a mesma célula no compasso seguinte, transposta);
  - mudança de registro (`octave_shift`);
  - mudança de instrumentação (programa alternativo da melodia);
  - variação harmônica (mais complexidade e reharmonização na variação).
- **Similaridade:**
  - a similaridade direta combina ritmo (Jaccard), contorno, tamanho dos
    intervalos e comprimento da célula;
  - a similaridade relacionada aceita espelhamentos (inversão e retrogradação) com
    peso de 0,9.
- **Piso de identidade:** um desenvolvimento só é aceito com similaridade
  relacionada ≥ 0,3. Abaixo disso, a tentativa é contada em
  `limits_hit.transformation_too_distant` e o diretor usa uma variação mais
  branda. Desenvolvimento não é repetição literal, e há teste garantindo que as
  transformações mudam a célula.

## 8. Exposição e retorno de temas

- **Exposição e contraste:** o tema A é exposto (e o B no contraste) no compasso 0
  e reapresentado no compasso 2 como período. Nas frases ímpares, a
  reapresentação é sequenciada.
- **Reexposição:** A retorna com o ritmo original. Nas frases seguintes, pode
  mudar de registro, de timbre (programa alternativo da melodia no início da
  seção) ou de harmonia, que é sempre replanejada.
- **Combinação de temas:** com contraponto `thematic`, o tema parceiro entra no
  contracanto.
- **Como o retorno é medido:** sobre a nota realmente escrita. A célula realizada
  é comparada com o tema original. Um retorno é "reconhecível" com similaridade
  direta ≥ 0,7.

## 9. Modulação e planejamento tonal

- **Trajetória tonal:** cada região (casa, contraste, desenvolvimento, clímax)
  recebe uma tonalidade escolhida por afinidade de relação com o gênero:
  relativa, paralela, dominante, subdominante, mediante, submediante, mediante
  cromática, mudança modal ou supertônica. O escore também pondera notas comuns,
  número de acordes pivô (`compare_keys` da F6) e distância desejada para a
  região. Reexposição, resolução e coda voltam à tonalidade de casa.
- **Estratégias de modulação:**
  - acorde pivô, registrado com `modulation_from_pivot`; a frase de transição
    começa no grau do pivô no destino;
  - notas comuns, com entrada pela dominante;
  - dominante preparatória;
  - transição cromática direta, só em metal, electronic, orchestral e jazz;
  - mudança de modo, quando a tônica é a mesma.
- **Estágios:** preparação (a última frase da seção anterior termina em cadência
  à dominante quando a próxima região modula), transição (cadência autêntica no
  destino) e confirmação (a frase seguinte também termina em cadência autêntica,
  contada em `modulations_confirmed`).
- **Quatro níveis tonais distintos:**
  - tonicização local e empréstimo modal são dispositivos da F10 dentro da frase,
    contados como `local_device_*`;
  - mudança de modo;
  - modulação estrutural.
- **Segurança das notas planejadas:** a tonalidade só muda em fronteira de frase,
  então nenhuma nota já planejada é invalidada.
- **Limitação:** "reinterpretação harmônica" está implementada só como acorde
  pivô. Não há enarmonia de acordes diminutos ou aumentados.

## 10. Harmonia estrutural e contraponto

- **Cadências:** a última frase da seção usa a cadência estrutural da seção
  (`cadence_forced`). A cadência deceptiva do clímax adia a resolução.
- **Complexidade:** varia por seção com `complexity_offset` + 0,2·(tensão − 0,5),
  em vez de maximizar sempre.
- **Pedais:** introdução e coda usam pedal de tônica.
- **Contraponto:**
  - modo `imitation`: o contracanto responde à melodia um compasso depois, uma
    oitava abaixo e ajustado à escala, e descarta notas que formariam quintas ou
    oitavas paralelas ou uníssono;
  - modo `thematic`: o contracanto apresenta o tema parceiro;
  - os modos `contrary`, `response` e `guide_tones` da F10 continuam ativos.
  - **Não** é gerador de cânone nem de fuga.

## 11. Ritmo, métrica e andamento

- **Mudança de compasso:** só em fronteira de seção, nas seções que permitem
  (contraste, desenvolvimento, variação; a variação métrica tem probabilidade
  maior). A reexposição volta ao compasso de casa.
- **Política de pulso:** a mudança preserva a duração da unidade de pulso. O
  pulso em BPM da unidade (semínima, semínima pontuada ou colcheia no 7/8) se
  mantém, e o BPM em semínimas é recalculado e arredondado para inteiro. O erro
  de arredondamento fica abaixo de 6% (teste).
- **Swing:** seções de contraste em gêneros com swing podem tocar reto
  (`rhythm:straight_contrast`), sempre em subdivisão binária.
- **Andamento:**
  - mapa por compasso (`tempo_curve`), com variação máxima de 2% por compasso;
  - o alvo da seção é pulso base × fator da seção × (1 + 0,04·desvio persistente
    de energia), limitado à faixa do gênero;
  - há ritardando final de 8%;
  - rubato limitado de ±1 BPM alternado, só em classical, ambient, orchestral e
    jazz, e só em introdução, resolução e coda.
- **Segurança no scheduler:** `bpm` devolve o BPM do compasso sob o cursor e o
  sequenciador chama `set_bpm`, que reancora o relógio monotônico. Os eventos
  continuam posicionados em ticks inteiros absolutos, sem drift (teste com
  posições contínuas).
- **Não confundir:** picos de CPU não alteram o BPM diretamente.

## 12. Dinâmica, expressão e orquestração

- **Grandezas separadas:**

  | Grandeza | Como é controlada |
  |---|---|
  | Velocity | curva de velocity da frase (crescendo e decrescendo) |
  | Expressão CC11 | curva própria de expressão |
  | Volume CC7 | mix fixo por papel |
  | Densidade de notas | dimensão `melodic_activity` |
  | Densidade instrumental | limites de formação por seção |
  | Tensão harmônica | complexidade |

- **Limites:** a curva de velocity fica em 0,3–1,5, a de expressão em 20–127, e
  os valores finais são limitados a 1–127.
- **Formação por seção:** cada seção limita a formação a uma fração do intervalo
  do gênero. A introdução e a coda são reduzidas, o clímax é tutti e a resolução
  reduz.
- **Ênfase de família:** contracanto ou arpejo no contraste, contracanto no
  desenvolvimento.
- **Troca de timbre:** só no início de seção (reexposição, contraste, variação
  instrumental), evitando trocar programa com notas soando.
- **Solos:** só podem ocorrer em variação e desenvolvimento.
- **Limite global:** `PC_MUSIC_LONGFORM_MAX_ROLES`, com contagem em `limits_hit`.

## 13. Telemetria em horizontes

`HorizonState` separa quatro horizontes:
- **local:** dimensões da frase;
- **intermediário:** EMA com α = 0,6;
- **persistente:** EMA com α = 0,15, confirmado por 3 frases quando o desvio
  médio em energia, tensão, textura e dinâmica passa de 0,18;
- **estrutural:** desvio acima de 0,30 por 6 frases.

O que cada horizonte faz:
- **Persistente:** ajusta a intensidade da seção em passos de ±0,05, até ±0,15.
- **Estrutural:** encerra a seção atual nesta frase. Nunca na primeira ou última
  frase da seção, nunca durante uma modulação e nunca na seção final.
- **Mistura:** as dimensões estruturais pesam 65% e a telemetria 35%.
- **Troca automática de gênero:** só na última frase de uma seção e com dados
  válidos.

Qualidade, confiança, idade, validade e procedência continuam sendo filtradas
por `intent_from_snapshot` (F7). Sem telemetria válida, o fallback é explícito:
`fallbacks.telemetry_unavailable` é contado e os horizontes decaem para 0,5. O
fallback nunca inventa atividade.

## 14. Tensão e resolução

- **Tensão estrutural:** curva planejada por seção.
- **Tensão local:** medida em cada frase planejada, com estes pesos:

  | Componente | Peso |
  |---|---|
  | Harmônica (funções D/PD, dispositivos cromáticos, extensões) | 0,25 |
  | Melódica (saltos) | 0,15 |
  | Rítmica (ataques fora de tempo forte) | 0,15 |
  | Densidade | 0,15 |
  | Registro | 0,10 |
  | Dinâmica | 0,10 |
  | Instabilidade tonal (modulação em curso) | 0,10 |

As duas são registradas separadamente. Uma frase pode resolver localmente
enquanto a estrutura sobe.

## 15. Transições de gênero

Estados: `requested → planned → (preparing) → effective → confirmed`.

- **Compatibilidade** em seis dimensões: tonal, métrica, andamento,
  instrumentação, vocabulário harmônico e dinâmica. Com total ≥ 0,6, a troca vai
  para a próxima fronteira de frase. Abaixo disso, há uma frase de preparação no
  gênero antigo: decrescendo, cadência autêntica e formação reduzida.
- **Latência:** ao receber o pedido, o motor descarta a frase planejada que ainda
  não começou. Os eventos dela nunca foram entregues ao scheduler, e o estado
  (RNG, diretor, continuidade e contadores) é restaurado de um checkpoint. Isso
  reduz a latência de cerca de 2 frases (F10) para no máximo o restante da frase
  atual, mais a frase de preparação quando houver. Frases já iniciadas nunca são
  descartadas.
- **Na troca efetiva:**
  - mantém a tônica e o modo, se o novo gênero aceitar o modo;
  - mantém o compasso, se o gênero o aceitar;
  - ajusta o pulso à faixa do novo gênero;
  - mantém os temas, que viram os motivos compartilhados entre os gêneros.
- **Confirmação:** depois de uma frase completa no novo gênero.
- **Modo manual:** é preservado entre composições.

## 16. Continuidade e ciclo de vida

- **Continuidade:**
  - as notas não ultrapassam a frase (`enforce_limits` da F10);
  - os IDs de evento são únicos;
  - as posições são monotônicas;
  - a continuidade melódica e do baixo é mantida pelas variáveis `_previous_*`;
  - as trocas de programa só ocorrem no início de seção;
  - o andamento é contínuo, com o pulso preservado na troca de compasso.
- **Ciclo de vida:**
  - `STARTING → DEVELOPING → CONCLUDED`;
  - ao concluir, há uma pausa explícita de `max(pausa da seção,
    PC_MUSIC_LONGFORM_REST_BARS)` compassos sem eventos;
  - depois começa nova composição sem reiniciar o programa, com seed derivada,
    tônica diferente das 3 anteriores, forma diferente da anterior quando possível
    e temas novos com verificação de novidade.
- **Modo contínuo** (`PC_MUSIC_LONGFORM_CONTINUOUS`): em vez de concluir, acrescenta
  um novo ciclo de seções com tema B ou C e mantém só a cauda ativa da forma.
- **Nova composição pela API:** `POST /api/longform/new-composition`.

## 17. Limites de memória e de computação

| Estrutura | Limite |
|---|---|
| Frases planejadas no motor | 8 |
| Planos de frase (observabilidade) | 8 |
| Pausas | 8 |
| Temas | 12 (configurável de 3 a 32) |
| Arquivo de identidades | 4 |
| Log de seções | 24 |
| Decisões | 24 |
| Tensão e similaridade | 64 cada |
| Tempo | 128 |
| Composições recentes | 8 |
| Histórico da identidade | 32 |
| Transições | 8 |
| Tempos de planejamento | 512 a 1024 amostras |

- **Candidatos:** são os da F10, mais no máximo 10 tentativas de transformação
  por frase.
- **Modo contínuo:** a forma é cortada para a cauda ativa.
- **Checkpoint:** uma cópia profunda do diretor por frase planejada. Medido com
  60 frases orchestral: p50 1,37 ms, p95 2,09 ms, máximo 2,39 ms.

## 18. Configuração

Todos os padrões abaixo foram validados em `LongFormConfig`.

| Variável | Padrão | Faixa |
|---|---|---|
| `PC_MUSIC_LONGFORM_ENABLED` | `false` | exige `PC_MUSIC_GENRES_ENABLED=true` |
| `PC_MUSIC_LONGFORM_FORM` | `auto` | `auto` ou uma das 9 formas |
| `PC_MUSIC_LONGFORM_MINUTES` | 6 | 0,5–120 (duração aproximada por composição) |
| `PC_MUSIC_LONGFORM_SECTION_MIN_PHRASES` / `_MAX_PHRASES` | 1 / 6 | 1 ≤ mín ≤ máx ≤ 16 |
| `PC_MUSIC_LONGFORM_MODULATION` | `true` | booleano |
| `PC_MUSIC_LONGFORM_METER_CHANGE` | `true` | booleano |
| `PC_MUSIC_LONGFORM_GENRE_CHANGE` | `true` | booleano (troca automática só no modo `auto`) |
| `PC_MUSIC_LONGFORM_MAX_ROLES` | 0 (limite do gênero) | 0–9 |
| `PC_MUSIC_LONGFORM_SEED` | seed da composição | 0–2³²−1 |
| `PC_MUSIC_LONGFORM_CONTINUOUS` | `false` | booleano |
| `PC_MUSIC_LONGFORM_NEW_COMPOSITIONS` | `true` | se `false`, a composição continua de forma contínua ao concluir |
| `PC_MUSIC_LONGFORM_REST_BARS` | 2 | 0–8 |
| `PC_MUSIC_LONGFORM_THEME_CAPACITY` | 12 | 3–32 |

As variáveis da F10 (`PC_MUSIC_GENRE*`) continuam valendo: gênero, modo
manual/automático, compasso e BPM fixos. Compasso e BPM fixos também desativam a
mudança métrica e o ajuste de pulso.

## 19. API e observabilidade

- `GET /api/longform`, só local, devolve:
  - identidade completa, forma, seção atual com objetivos e progresso;
  - frase tocando: tonalidade, compasso, BPM, mapa de andamento, formação e
    cadência;
  - tonalidade inicial e atual, modulação planejada e estágio;
  - tensão local e estrutural, memória temática e similaridades medidas;
  - transição de gênero, horizontes de telemetria e decisões adaptativas;
  - limites atingidos, fallbacks, métricas, log de seções, composições e
    tempos de planejamento;
  - nenhum dado pessoal ou nome do computador.
- `POST /api/longform/new-composition`, só local.
- `/api/stats` inclui `longform`.
- O dashboard tem um painel mínimo de validação. O redesign completo fica para a
  Fase 12.

## 20. Diagnósticos preservados

Os seguintes recursos não foram alterados:
- scheduler, worker de áudio e DSP;
- captura de eventos do Lead, replay e comparação A/B;
- testes A–J, PCM, underruns, clipping e notas ativas.

O motor da F11 mantém o contrato do compositor, então o sequenciador e os
observadores de eventos funcionam sem mudança.

## 21. Desempenho e validação

Resultados em `docs/validation.md`, seção "Fase 11".

As comparações com a F10 **não** são A/B: carga, gênero e configuração diferem
entre as sessões.
