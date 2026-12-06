# Planejamento de composição

## Horizonte e formas geradas

O planejador gera uma frase de 2–8 compassos; o padrão é quatro compassos em 4/4. O runtime atual subdivide cada compasso em 16 passos e cada passo em uma semicolcheia. A composição converte `Fraction` e `RhythmicPattern` da teoria para `start_beat` e `duration_beats` de `MusicalEvent`. Suportar outros compassos requer um contrato novo do sequenciador e não faz parte desta fase.

Uma frase começa em função de tônica quando disponível no modo e termina em candidato de tônica. Entre as fronteiras, as alternativas vêm das possibilidades funcionais e dos acordes diatônicos calculados para a tonalidade. Não há tabela de progressões completas. O candidato é pontuado pelo objetivo funcional, notas comuns, preferências dimensionais e repetição recente. Dominantes secundárias, empréstimo modal e modulação permanecem recursos teóricos, não são aplicados automaticamente. Tensão não altera a tonalidade.

O horizonte não é a composição inteira. Somente eventos futuros ainda não iniciados podem ser invalidados. Eventos já entregues ao scheduler não são movidos ou substituídos. Um atraso de planejamento cria silêncio e um contador de lacuna.

## Candidatos, limites e decisão

Para cada compasso o planejador examina um conjunto truncado de graus funcionais, voicings, padrões rítmicos e continuações melódicas. A ordem de geração e seleção usa uma instância local de `random.Random`. Cada busca termina por limite de candidatos ou nós, não por uma meta artística sem fim. O produto cartesiano global entre todas as alternativas não é formado.

O orçamento é dividido pelos compassos e reservado em cada um para harmonia, ritmo, melodia e busca de voicing. O limite máximo de nós de voicing é passado diretamente a `generate_voicings()`. `operations_used` contabiliza candidatos examinados mais a reserva máxima de nós; portanto é um teto conservador reproduzível, não o número exato de instruções executadas. `candidates_visited`, `candidates_rejected` e `candidates_evaluated` ficam no plano.

As preferências de avaliação reconhecidas são:

| Critério | Papel |
|---|---|
| `coerência_harmônica` | função, classes de acorde e acentos estruturais |
| `continuidade_musical` | notas comuns, alcance e passos entre notas |
| `adequação_telemetria` | ajuste a dimensões elegíveis do mapper |
| `identidade_motívica` | semelhança com material apresentado |
| `desenvolvimento` | resolução, contorno e transformação contextual |
| `variedade` | reduzir repetição mecânica sem maximizar novidade |

Os pesos podem ser substituídos parcialmente pela configuração JSON e têm faixa 0–10. Restrições obrigatórias continuam independentes dos escores: instrumento existente, pitch MIDI 0–127, velocidade 1–127, início finito não negativo e duração finita positiva dentro do contrato `MusicalEvent`. Uma dissonância que passe essas verificações pode ser aceita como preferência/heurística contextual.

## Harmonia, melodia, baixo e ritmo

O campo harmônico é obtido de `harmonize_scale()` e `build_diatonic_chord()`. A função do acorde vem de `analyze_chord()` e candidatos sucessores respeitam `functional_possibilities()`. Estruturas podem ter três ou quatro vozes, conforme complexidade disponível; cada acorde escolhido recebe uma busca de voicing finita e reaproveita o voicing anterior para condução.

A melodia é criada na escala do contexto. Notas em posições de pulso favorecem as classes do acorde; posições fracas podem usar notas escalares. O candidato considera continuidade, motivo, registro e estrutura harmônica. Saltos maiores que uma oitava são evitados na geração, e a frase final busca classe pertencente ao acorde de cadência. O algoritmo permite pausas porque os padrões não ocupam todos os 16 slots.

O baixo combina fundamental e, conforme densidade, terceira ou quinta; em síncope alta pode inserir uma aproximação diatônica ao próximo acorde. A percussão mantém os instrumentos GM existentes e usa densidade/síncope agregadas. Não se convertem amostras individuais em notas.

Padrões são `RhythmicPattern` em `TimeSignature(4, 4)`, com `Beat`, `Duration`, `place_rhythmic_event()` e acentos métricos do pacote teórico. `RhythmicPattern.syncopated_events` participa da avaliação. A ausência de um onset é silêncio intencional.

## Integração com o scheduler

`start()` prepara a fila inicial fora do sequenciador. Um worker de composição mantém até o buffer configurado e só desperta quando resta no máximo uma frase. `get_next_step(step_index)` verifica a posição, retira o bucket pronto e sinaliza o worker; não executa busca musical. `skip_steps()` avança o cursor e descarta eventos expirados. Pause/resume continua sob controle do sequenciador e scheduler existentes; `stop()` sinaliza e aguarda o worker.

Se telemetria persistente mudar antes de uma fronteira, três snapshots distintos precisam confirmar mudança acima do limiar para substituir frases não executadas. Um snapshot repetido não conta como persistência. Mudança efêmera afeta propriedades locais apenas por planos ainda livres; a frase em andamento permanece coerente.

O scheduler continua best-effort e monotônico, não hard real-time. Filas MIDI existentes podem descartar eventos atrasados por sua política documentada; a fila de composição e a busca de candidato têm limites próprios.
