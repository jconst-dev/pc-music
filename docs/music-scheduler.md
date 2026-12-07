# Eventos, scheduler musical e compositor autônomo

## Unidade e contadores

O relógio musical usa beats de semínima. O compositor mantém subdivisão fixa de 4 passos por beat e compasso 4/4 (16 passos por compasso). Cada progressão atual possui quatro acordes, um por compasso; um ciclo de progressão corresponde a quatro compassos.

No modo legado, os campos do snapshot do compositor têm estes significados:

| Campo | Semântica |
|---|---|
| `steps_emitted` | passos que o compositor realmente processou e para os quais produziu uma lista de eventos; a lista pode estar vazia |
| `steps_skipped` | posições musicais vencidas que foram avançadas sem produzir eventos |
| `steps_processed` | soma das posições emitidas e saltadas; ancora a posição absoluta da música |
| `beats_completed` | beats inteiros completos na posição processada (`steps_processed // 4`) |
| `measures_completed` | compassos completos (`steps_processed // 16`) |
| `cycles_completed` | ciclos de progressão completos (`measures_completed // 4`) |
| `next_step_index` | próximo passo dentro do compasso, de 0 a 15 |
| `next_beat_position` | posição absoluta do próximo passo em beats |

O primeiro estado já é válido: progressão 0, acorde Cmaj9, índice de acorde 0, passo 0. A troca de acorde acontece ao começar o próximo compasso. Uma mudança aleatória de progressão só pode ocorrer na fronteira de ciclo e usa a instância `random.Random` inicializada com a seed opcional.

## Modelo dos eventos

`MusicalEvent` é imutável e representa uma nota com `event_id`, instrumento, `pitch` MIDI, `velocity`, `start_beat` e `duration_beats`. `end_beat` é calculado como início + duração. Os canais são fixos e explícitos: teclas 0, pad 1, baixo 2, lead 3 e percussão 9. Pitch aceita inteiros 0–127; velocity aceita 1–127; o beat inicial deve ser finito e não negativo; duração deve ser finita, maior que zero e limitada a 64 beats. Bool, texto, IDs vazios, instrumentos desconhecidos e valores fora dos limites são rejeitados.

O modo autônomo conserva esses mesmos campos, instrumentos e canais. Seu snapshot próprio inclui tonalidade, objetivo, motivo, memória limitada, dimensões/fontes, contagens de busca e passos pulados. Ele não mantém uma segunda representação de evento.

Cada papel do compositor fornece duração: teclas sustentadas por 3,70 beats, pads 4,0, baixo 1,75, bumbo/caixa 0,20, chimbal 0,08, notas curtas de teclado 0,50 e leads com 0,12/0,25/0,50 conforme o evento. As pequenas diferenças de início das notas de teclado e lead permanecem expressas em frações de beat.

## Scheduler e atraso

`MusicalScheduler` cria deadlines a partir de um par âncora (tempo monotônico, beat) e do BPM atual. Alterar BPM reancora a posição atual, recalcula os deadlines pendentes e evita deriva por somar a duração do processamento ao próximo passo. Cada evento reserva o note-on e o note-off em uma fila limitada, ordenada por deadline; em deadline igual, note-off antecede note-on. Notas simultâneas não exigem sleeps entre chamadas.

Política de atraso:

1. Um note-on com atraso superior a 75 ms (padrão configurável) é descartado.
2. Um note-on cuja duração já venceu também é descartado.
3. Um note-off atrasado é enviado imediatamente para liberar uma nota ativa.
4. Se o produtor perder uma ou mais posições, `CompositionSequencer` avança o compositor pelas posições obsoletas e agenda apenas o passo corrente. Não há catch-up em rajada.
5. Overflow da fila é reportado, não ocultado. Uma falha do backend marca o scheduler como falho e inicia a liberação/limpeza.

O scheduler pode ser pausado e retomado. A pausa congela o beat, envia note-off para notas sustentadas e descarta a continuação dessas sustentações; eventos ainda pendentes têm deadlines deslocados pelo tempo parado. Não há endpoint HTTP para controle nesta fase.

Quando o backend expõe `play_note_at`/`stop_note_at`, o scheduler passa o deadline monotônico e o instante de dispatch junto com a chamada MIDI. O backend PCM usa isso para medir o tempo até o próximo bloco sintetizado e o erro de quantização em frames. FluidSynth recebe o comando entre chamadas de geração; nesta fase não há offset de frame interno nem declaração de precisão sample-accurate. Valores de fila e latência reportada pelo dispositivo são diagnósticos separados.

## Entrada do mapeador e compositor

Desde a Fase 5, `ApplicationRuntime` mantém um worker de `MusicalTelemetryMapper` que lê snapshots publicados no intervalo configurado. Ele executa elegibilidade, features, normalização e suavização fora do scheduler. A saída `MappingSnapshot` é imutável. No modo legado, `CompositionSequencer.after_step` lê esse último snapshot pronto e aplica `energy`/`tension`; no autônomo, o worker do mapeador entrega snapshots ao compositor fora do sequenciador, e só um worker do compositor faz planejamento limitado. O caminho de passo retira eventos preparados e atualiza os controles de áudio existentes. Nenhum modo deriva contadores ou calcula estatísticas no caminho de note-on.

O mapeador aceita somente amostras novas e `AVAILABLE` compatíveis. `WARMING_UP`, ausências e amostras stale não viram zero. Pesos são renormalizados sobre grupos presentes; sem uma dimensão válida, o estado aplicado é preservado, marcado como telemetria indisponível/stale e não anunciado como leitura nova. PSI mantém janela de 10 s; rates publicados não são divididos novamente; counters usam baseline/reset monotônico. `perf.thread.*`, métricas do processo do próprio programa, inventário e interface loopback padrão ficam fora das regras. A matriz completa está em [musical-mapping.md](musical-mapping.md) e as fórmulas em [signal-processing.md](signal-processing.md).

O `ComposerEngine.update_composition_state(TelemetrySnapshot)` permanece como método legado para consumidores e fallback configurável. No runtime padrão, `ComposerEngine.apply_mapping_snapshot` recebe as dimensões da Fase 5. O compositor e endpoint `/api/stats` leem snapshots já publicados e nenhum inicia coleta; passos HTTP/musicais não definem a frequência de amostragem. Veja o contrato detalhado em [telemetry.md](telemetry.md).

O compositor autônomo inicia com frases planejadas antes do scheduler, mantém um buffer de 2–3 frases e responde a mudanças persistentes em fronteiras musicais. `get_next_step()` só remove eventos prontos para o passo. Se o worker perder a janela, o intervalo fica em silêncio intencional. Fila, busca de candidatos, memória e voicings possuem limites; shutdown cancela e aguarda o worker. A configuração e detalhes do plano estão em [autonomous-composer.md](autonomous-composer.md).

Este é um scheduler Python de melhor esforço, não hard real-time. O snapshot do scheduler guarda uma janela limitada de até 8192 amostras de atraso de note-on e informa máximo, p95 e número acumulado de amostras. Esses valores descrevem despacho do scheduler no host e não latência ou jitter do dispositivo. O backend PCM mede separadamente o tempo até um bloco ser gerado; reprodução já enfileirada e caminho acústico não são incluídos nessa medida. Veja [audio-pipeline.md](audio-pipeline.md) e [audio-performance.md](audio-performance.md).

## Propriedade e liberação de notas

O scheduler identifica a nota ativa por (canal, pitch), compatível com o mapeamento MIDI. Repetir a mesma nota no mesmo canal libera a ocorrência anterior antes do novo note-on; o note-off antigo fica cancelado. Sobreposição de pitches diferentes no canal é permitida. Cancelar evento ativo envia note-off imediatamente. Encerramento libera notas conhecidas e envia CC 123 em cada canal explicitamente atribuído como emergência.

O backend não recebe notas fora dos limites do evento. Não há varredura de todas as 128 notas durante execução normal nem fallback para canal 0. A cadeia PCM preserva os papéis, canais e programas existentes; FluidSynth não abre um driver paralelo. Dependências nativas e SoundFont permanecem externos e precisam de origem/licença verificadas.

## Decisões harmônicas

Os nomes são interpretados em pitch class e os pitches abaixo são MIDI. Registros duplicados (por exemplo, raiz no baixo e oitava superior) fazem parte do voicing. Extensões podem ser omitidas se o voicing mantém a função do acorde; acordes alterados têm mais de uma interpretação possível.

| Acorde | Pitches MIDI atuais | Leitura do voicing |
|---|---|---|
| Cmaj9 | 48, 60, 64, 67, 71, 74 | C, E, G, B, D |
| Am9 | 45, 57, 60, 64, 67, 71 | A, C, E, G, B |
| Dm9 | 50, 57, 60, 64, 65, 69 | D, A, C, E, F, A; a quinta A é duplicada, a sétima C não |
| Dm11 | 50, 57, 60, 64, 65, 67, 72 | D, A, C, E, F, G, C; inclui E como nona e G como 11ª |
| G13 | 43, 55, 59, 64, 65, 71 | G, B, E, F com duplicações; omite quinta/nona/11ª e mantém 3ª, 13ª e 7ª menor |
| Fmaj7 | 53, 65, 69, 72, 76 | F, A, C, E |
| Bb13 | 46, 58, 62, 65, 68, 79 | Bb, D, F, Ab, G; omite 9ª e 11ª e inclui 13ª |
| A7alt | 45, 57, 61, 67, 70, 77 | A, C#, G, Bb (b9), F (#5); dominante alterada com 3ª e 7ª |
| G7b13 | 43, 55, 59, 63, 65, 71 | G, B, Eb (b13), F; omite quinta e nona |
| Ebdim7 | 51, 63, 66, 69, 72 | Eb, Gb, A, C; correção de B natural (pitch 71), que não era a 7ª diminuta de Eb |
| Abmaj7 | 44, 56, 60, 63, 67 | Ab, C, Eb, G |
| Dbmaj7 | 49, 61, 65, 68, 72 | Db, F, Ab, C |
| Gm7b5 | 55, 67, 70, 73, 77 | G, Bb, Db, F |
| C7alt | 48, 60, 64, 70, 73, 75 | C, E, Bb, Db (b9), Eb (#9); 3ª e 7ª mantêm a função dominante |

As verificações percorrem todas as referências das quatro progressões e limitam os pitch classes a conjuntos compatíveis com os voicings declarados. Isto valida consistência estrutural do material existente, não substitui validação auditiva nem cria um motor geral de teoria musical.

## O que os testes temporais significam

Os testes com relógio manual verificam ordenação, deadlines, mudança de BPM, cancelamento, pausa, política de atraso e ausência de deriva lógica em 256 passos (16 compassos, 64 beats virtuais a 80 BPM). Eles não medem relógio do sistema operacional. A medição com relógio real é registrada em [validation.md](validation.md) e tampouco comprova playback ou latência do hardware.

## Contratos rítmicos da teoria musical (Fase 6)

`hardware_pulse.music.theory.rhythm` representa beats e durações teóricas por frações exatas e oferece fórmulas de compasso, agrupamentos, acentos, pausas, síncope, swing e quiálteras. Esses objetos são modelos de consulta/construção; não são consumidos pelo scheduler nesta fase. O contrato rítmico mantém um beat equivalente à semínima para ser compatível com a unidade musical existente. `MusicalEvent`, os deadlines monotônicos, o BPM, a subdivisão de quatro passos por beat e o relógio em produção não foram alterados. Nenhum cálculo de teoria é executado no caminho de note-on.
