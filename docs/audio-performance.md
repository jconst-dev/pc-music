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

## Limites desta validação

O host disponível é WSL2 sem `libfluidsynth`, PortAudio de sistema, SoundFont verificado ou endpoint de áudio validado. O extra Python `audio` foi instalado do PyPI oficial conforme `uv.lock` para os testes offline; isso não fornece os runtimes nativos que faltam. Por isso, nenhum resultado desta máquina deve ser chamado de benchmark de síntese nativa ou de dispositivo. A reprodução integrada depende de runtime oficial, SoundFont permitido e endpoint estéreo acessível. Use os diagnósticos de `/api/stats` em um host habilitado para obter medições reais; preserve separadamente o resultado offline deste script.
