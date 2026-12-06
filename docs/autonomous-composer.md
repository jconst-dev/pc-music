# Compositor autônomo — Fase 7

## Escopo e uso

O modo autônomo é uma opção explícita. `PC_MUSIC_COMPOSER_MODE` aceita `legacy` ou `autonomous`; o padrão continua sendo `legacy`. O compositor legado e seus eventos iniciais permanecem sem alteração. Para selecionar o motor novo:

```bash
PC_MUSIC_COMPOSER_MODE=autonomous \
PC_MUSIC_COMPOSER_SEED=17 \
hardware-pulse
```

Sem snapshot elegível do `MusicalTelemetryMapper`, o compositor usa a política musical neutra: mantém a tonalidade configurada, usa valores neutros para preferências ausentes e registra o motivo do fallback. Esses valores não são apresentados como telemetria.

O motor usa o contrato `MusicalEvent` já aceito pelo scheduler. Não consulta sensores, não persiste sessões e não depende de serviço externo, bibliotecas nativas ou novas dependências Python.

## Responsabilidades e fluxo

`music/composition/` separa leitura de intenção, contexto, geração harmônica, melódica, baixo, ritmo, motivos, memória, avaliação, seleção, planejamento e execução. A teoria reutilizada vem de `music/theory`; fórmulas de escala, acordes, função, condução de vozes e acentos não são duplicadas.

1. Runtime inicia o sampler e publica um primeiro mapeamento.
2. `AutonomousComposerEngine.start()` gera uma fila finita de frases antes do scheduler começar.
3. Um worker dedicado planeja frases futuras com limites de candidatos, voicings, nós de busca, buffer e memória.
4. `get_next_step()` somente retira os `MusicalEvent` prontos para o passo atual. Não cria acordes, melodias ou candidatos.
5. O scheduler continua responsável por ordenar e executar note-on/note-off.
6. Snapshot novo só muda decisões futuras. Após três snapshots distintos com mudança sustentada acima do limiar, frases ainda não iniciadas podem ser invalidadas e refeitas na próxima fronteira de frase.

Se o worker ficar atrás do sequenciador, passos sem plano ficam em silêncio. O compositor não fabrica atividade nem eventos de hardware para preencher o espaço. `planning_gaps`, `failures`, `planned_event_count` e os motivos de fallback ficam no snapshot imutável exposto em `/api/stats`.

## Contexto e dimensões

O compositor usa apenas dimensões com status `AVAILABLE`, valor normalizado finito, idade dentro do limite, confiança e qualidade mínimas, e fontes declaradas. Snapshot ou dimensão degradada, origem ausente, estado não disponível, timestamp futuro ou amostra vencida é recusado com razão própria. Em modo autônomo, `consumed_by_composer` informa que a dimensão é consumível pelo motor; o registro efetivo fica em `music.dimensions_used` e `music.dimension_sources`.

| Dimensão publicada | Uso musical no compositor autônomo |
|---|---|
| `energy` | Velocidade MIDI e intensidade geral de eventos. |
| `tension` | Tensão desejada e preferência de direção/cadência; não troca a tonalidade. |
| `rhythmic_density` | Quantidade de eventos e ocupação do baixo/percussão. |
| `melodic_activity` | Densidade de eventos de lead e disposição para movimento melódico. |
| `harmonic_complexity` | Escolha de estruturas diatônicas com três ou quatro vozes. |
| `texture_density` | Quantidade de vozes de teclado e presença do pad. |
| `brightness` | Faixa de registro da melodia. |
| `dynamics` | Velocidade dos eventos dentro dos limites MIDI. |
| `syncopation` | Síncopes no ritmo e notas de aproximação do baixo. |
| `stability` | Probabilidade de repetir um motivo reconhecível. |
| `novelty` | Probabilidade de transformação de motivo. |
| `transition_pressure` | Preferência por preparação dominante em posição estrutural apropriada. |

Os valores de dimensão são agregados e suavizados pelo mapeador. Não se converte cada operação de CPU, disco ou rede em nota. As alterações harmônicas ocorrem na escala de frases, nunca em resposta instantânea a um pico.

## Preferências e orçamento

`CompositionConfig` é congelado e validado. A seed local alimenta somente `random.Random`; não se consulta o estado aleatório global. Com a mesma seed, configuração e sequência equivalente de snapshots aceitos, os eventos planejados são reproduzíveis. Tempos de parede e sessões ao vivo não fazem parte dessa garantia.

| Variável | Padrão | Limite |
|---|---:|---:|
| `PC_MUSIC_COMPOSER_MODE` | `legacy` | `legacy` ou `autonomous` |
| `PC_MUSIC_COMPOSER_SEED` | `0` | inteiro |
| `PC_MUSIC_COMPOSER_KEY` / `SCALE` | `C` / `major` | tonalidade e modo suportado |
| `PC_MUSIC_COMPOSER_PHRASE_MEASURES` | 4 | 2–8 compassos |
| `PC_MUSIC_COMPOSER_CANDIDATES` | 8 | 1–16 por decisão |
| `PC_MUSIC_COMPOSER_OPERATION_BUDGET` | 1024 | 64–100.000 unidades limitadas |
| `PC_MUSIC_COMPOSER_BUFFER_PHRASES` | 2 | 2–3 frases |
| `PC_MUSIC_COMPOSER_DIMENSION_MAX_AGE` | 10 s | 0,1–3600 s |
| `PC_MUSIC_COMPOSER_MIN_CONFIDENCE` / `MIN_QUALITY` | 0,2 / 0,2 | 0–1 |
| `PC_MUSIC_COMPOSER_MAX_VOICINGS` | 4 | 1–16; busca de voicings também limita nós |
| `PC_MUSIC_COMPOSER_MEMORY_EVENTS` | 128 | 16–4096 |
| `PC_MUSIC_COMPOSER_MEMORY_PHRASES` / `MEMORY_MOTIFS` | 8 / 8 | 1–128 |
| `PC_MUSIC_COMPOSER_EVALUATION_WEIGHTS` | pesos internos | objeto JSON com os seis nomes documentados em `composition-planning.md`, valores 0–10 |

O orçamento de operações conta candidatos visitados e reserva determinística para o limite máximo de nós de busca de voicings. O contador é um limite conservador por plano, não uma contagem de instruções de CPU nem uma garantia temporal. Os nós de voicing ficam limitados em cada compasso, não são recalculados a cada passo do scheduler. A latência efetiva depende do processador, GIL, carga concorrente e ambiente.

O perfil inicial configurável cobre BPM (`PC_MUSIC_BPM` existente), tonalidade, modo, seed, horizonte, limites de busca e pesos de avaliação. Densidade, síncope, complexidade, registro, dinâmica e repetição são orientados pelas dimensões reais do mapeador; sem elas, a política neutra usa 0,5 e registra fallback. Perfis estilísticos próprios, faixa variável de BPM e probabilidade de ornamentação não foram implementados nesta fase e ficam para a evolução posterior do núcleo.

## Observabilidade e qualidade

O snapshot de composição informa tonalidade, acorde, frase/compasso, objetivo, motivo, dimensões e fontes consumidas, as últimas 64 avaliações no máximo com o candidato selecionado marcado, contagens de busca, tempo da última geração, memória, passos, eventos planejados, replanejamentos, lacunas e falhas. A pontuação é uma heurística local e explicável, não uma nota universal de qualidade artística.

Os testes verificam estrutura, bounds, memória, mudanças de contexto, fallback, determinismo e diferenças possíveis entre seeds. Eles não demonstram sensores reais, audição ou qualidade do playback. Resultados dinâmicos medidos nesta fase e limitações do ambiente estão registrados em [validation.md](validation.md).
