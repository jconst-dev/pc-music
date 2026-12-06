# Desempenho do pipeline de áudio

## Métricas e interpretação

O produtor mantém janelas limitadas de 4096 observações de síntese, DSP e callback. O snapshot informa média, p95 e máximo. Frames produzidos/consumidos, ocupação e overrun/underrun têm contadores cumulativos. `command_to_render_*` mede o intervalo do envio pelo scheduler até o bloco PCM subsequente ser gerado; `maximum_quantization_error_frames` compara a geração do bloco com o deadline do comando. Isso não inclui reprodução acústica já enfileirada.

- `theoretical_block_latency_ms`: `block_frames / sample_rate`.
- `nominal_queued_audio_ms`: frames que ainda estão no callback ou na fila interna, divididos pela taxa.
- `device_reported_latency_seconds`: valor do stream/PortAudio, se disponível.
- Não há medição de loopback, transdutor, latência ponta a ponta nem avaliação auditiva.
- Callback PortAudio em Python não tem garantia hard real-time; só copia bytes ou preenche silêncio. I/O, síntese, DSP, busca de dados e logging ficam fora do callback.

## Benchmark offline

Execute com `uv run --extra audio python benchmarks/audio_pipeline.py --duration-seconds 2 --block-sizes 128 256 512 1024`. O script gera um seno matemático de 440 Hz, roda apenas DSP e callback Python, e mede CPU de processo e RSS. Ele não usa FluidSynth, SoundFont, dispositivo ou telemetria. O campo synthesis fica `null`; não substitua por estimativa. Compare DSP/tempo total p95 ao orçamento de cada bloco.

### Execução local registrada

Execução no WSL2, CPython 3.12.3, NumPy 2.5.5 e Pedalboard 0.9.26, com 1 s por tamanho de bloco, 44.100 Hz, sem pacing. A entrada foi um seno matemático; a taxa de CPU próxima de 100% reflete o loop offline deliberadamente não limitado pelo relógio de áudio, não o custo esperado de uma reprodução em tempo real. RSS é o valor do processo observado no fim de cada caso. Os tempos são por bloco.

| Frames | Orçamento teórico (ms) | Blocos | DSP média / p95 / máx. (ms) | Callback média / p95 / máx. (ms) | Total média / p95 / máx. (ms) | CPU de um núcleo | RSS (bytes) | Underrun / overrun / clipping |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 128 | 2,902 | 9.053 | 0,090 / 0,141 / 0,648 | 0,005 / 0,007 / 0,213 | 0,110 / 0,173 / 0,758 | 99,991% | 46.399.488 | 0 / 0 / 0 |
| 256 | 5,805 | 7.193 | 0,118 / 0,172 / 0,778 | 0,005 / 0,007 / 0,132 | 0,139 / 0,201 / 0,803 | 100,000% | 47.579.136 | 0 / 0 / 0 |
| 512 | 11,610 | 5.202 | 0,171 / 0,228 / 0,586 | 0,005 / 0,007 / 0,081 | 0,192 / 0,257 / 0,887 | 100,001% | 47.579.136 | 0 / 0 / 0 |
| 1.024 | 23,220 | 3.066 | 0,301 / 0,426 / 0,797 | 0,006 / 0,010 / 0,364 | 0,326 / 0,467 / 1,192 | 99,997% | 57.802.752 | 0 / 0 / 0 |

Todos os p95 de DSP e total por bloco ficaram abaixo do orçamento teórico nesta execução offline. Isso valida apenas o caminho Python DSP/callback exercitado pelo script; `synthesis_ms` permaneceu `null`. O callback foi chamado em processo, não por PortAudio. Esses valores não validam síntese, fila em reprodução contínua, driver, latência de dispositivo, integração com telemetria ou áudio audível. A janela de callback é limitada às últimas 4.096 observações, conforme implementação.

### Sessão real em Windows informada pelo usuário

O app permaneceu ativo por **17 min 17 s** (15:13:31–15:30:48, horário de Brasília; data/build do Windows não informados). O usuário confirmou que está ouvindo o som, portanto há confirmação auditiva da presença de áudio. Não informou o tempo efetivamente ouvido nem se percebeu estalos ou cortes. A API reportou backend `fluidsynth-pcm`, estado `running`, worker vivo e sem falha. O dispositivo completo obtido pela enumeração foi **Headphones (High Definition Audio Device)**, estéreo, 44.100 Hz; o nome na API está truncado. Efeitos estavam desabilitados. O SoundFont informado foi `MuseScore_General.sf2`, versão da licença espelhada 0.2; a licença local foi relatada como salva ao lado do arquivo. A documentação e o arquivo de licença do espelho OSUOSL identificam MIT e exigem preservar avisos/atribuições, mas o hash do arquivo local não foi comparado nesta revisão ([licença do arquivo no espelho](https://ftp.osuosl.org/pub/musescore/soundfont/MuseScore_General/MuseScore_General_License.md), [diretório e artefatos](https://ftp.osuosl.org/pub/musescore/soundfont/MuseScore_General/), [documentação MuseScore](https://musescore.org/en/handbook/2/soundfonts-and-sfz-files)).

| Campo reportado | Valor |
|---|---:|
| Frames produzidos / consumidos | 45.560.832 / 45.560.320 |
| Síntese média / p95 / máximo | 0,180 / 0,281 / 30,648 ms |
| DSP médio / p95 / máximo | 0,258 / 0,427 / 15,181 ms |
| Callback médio / p95 / máximo | 0,022 / 0,056 / 1,323 ms |
| Latência reportada pelo dispositivo | 208,980 ms |
| Comando até render: média / p95 / máximo | 15,218 / 32 / 93 ms |
| Erro máximo reportado | 8.379 frames = 190 ms |
| Underruns / silêncio inserido | 127 / 65.024 frames = 1,474 s |
| Underflows do dispositivo | 3 |
| Overruns / blocos descartados / erros do callback | 0 / 0 / 0 |
| Clipping contado | 0 amostras |
| Pico / RMS no snapshot consultado | 0,000668 / 0,000307 |

Os 65.024 frames de silêncio correspondem a 127 blocos de 512 frames, aproximadamente 0,143% de `frames_consumed + silence_frames_from_underrun`. Portanto, houve continuidade operacional do stream e consumo de PCM, mas também lacunas documentadas; não se conclui que elas foram inaudíveis. Os tempos p95 de síntese e DSP ficaram abaixo do orçamento nominal de 11,61 ms por bloco, mas os máximos individuais o excederam. Não há medida de CPU/RSS da sessão.

O campo `maximum_quantization_error_frames` compara o instante de geração com o deadline musical e pode incluir atraso do scheduler/produtor além da quantização de um bloco. O valor de 8.379 frames é maior que o bloco configurado de 512 frames; deve ser tratado como atraso total observado em relação ao deadline, não como erro causado somente pelo limite de bloco. A semântica e o atraso máximo precisam ser investigados antes de aceitar a precisão temporal.

## Limites desta validação

O host disponível é WSL2 sem `libfluidsynth`, PortAudio de sistema, SoundFont verificado ou endpoint de áudio validado. O extra Python `audio` foi instalado do PyPI oficial conforme `uv.lock` para os testes offline; isso não fornece os runtimes nativos que faltam. Por isso, nenhum resultado desta máquina deve ser chamado de benchmark de síntese nativa ou de dispositivo. A reprodução integrada depende de runtime oficial, SoundFont permitido e endpoint estéreo acessível. Use os diagnósticos de `/api/stats` em um host habilitado para obter medições reais; preserve separadamente o resultado offline deste script.

### Complemento da avaliação humana e instrumentação da Fase 8.1

Depois do registro histórico acima, o usuário forneceu uma avaliação auditiva: continuidade sem cortes perceptíveis, qualidade instrumental razoável, coerência e diversidade muito repetitivas, estalos/distorções frequentes e timbre semelhante a uma única corda repetida. A resposta à telemetria não foi avaliada. Esses achados complementam o registro anterior; não alteram os valores medidos da sessão Windows de 17 min 17 s. O detalhamento das hipóteses, resultado humano, limites e novo protocolo está em [audio-diagnostics-phase-8-1.md](audio-diagnostics-phase-8-1.md).

Interpretação adicional dos campos antigos: o `effects_enabled=false` daquele snapshot indica bypass do conjunto DSP. Assim, os efeitos atuais não explicam os estalos naquela leitura, embora a causa permaneça desconhecida. `maximum_quantization_error_frames=8379` refletia diferença entre o começo do bloco gerado e o deadline musical e podia incluir atrasos de scheduler/fila/worker; não era apenas quantização do bloco. A instrumentação da Fase 8.1 acrescenta `maximum_render_deadline_lateness_frames`, espera de fila, pré-buffer, full-scale de entrada, pico pós-DSP, clipping final e saltos/gaps de bloco. Nenhuma dessas métricas novas foi colhida em sessão real até agora.
