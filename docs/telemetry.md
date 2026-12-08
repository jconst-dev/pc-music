# Telemetria real

## Arquitetura e contratos

`TelemetrySampler` executa os coletores fora do sequenciador e do servidor HTTP. O conjunto padrão possui um worker por coletor: `cpu`, `memory`, `network`, `storage_io`, `gpu`, `process`, `sensors`, `battery`, `storage_capacity`, `ram_inventory`, `system`, `linux_pressure`, `linux_diskstats` e `linux_perf`. Os workers não se sobrepõem dentro da mesma categoria; um coletor lento não bloqueia os outros e seus deadlines vencidos são pulados, sem catch-up em rajada. Chamadas de SO síncronas que bloqueiem indefinidamente não podem ser terminadas portavelmente; o shutdown espera até cinco segundos no total e registra workers ainda ativos.

`MetricSample` é imutável e tem nome estável, valor escalar JSON ou `None`, unidade, tipo (`gauge`, `counter`, `rate`, `delta` ou `inventory`), estado, fonte, tempo monotônico, timestamp UTC, escopo, id opcional de dispositivo e mensagem de diagnóstico sem texto arbitrário da exceção. Desde a Fase 4, quando necessário também registra `measurement_scope` (`system`, `thread` ou `device`), `window_seconds` e `derivation`; estes campos detalham o alvo e o cálculo sem substituir o escopo ambiental (`wsl_guest`, `host_native`, etc.). `TelemetrySnapshot` contém uma publicação consistente, o ambiente de execução, capabilities por coletor e tuplas imutáveis. Cada métrica conserva seu timestamp próprio: um snapshot não afirma que todos os contadores foram medidos no mesmo instante.

Estados disponíveis:

| Estado | Significado |
|---|---|
| `AVAILABLE` | Valor medido pela fonte. Zero é permitido quando medido. |
| `UNSUPPORTED` | Fonte/plataforma não oferece aquela métrica neste coletor. |
| `UNAVAILABLE` | Não há leitura atual ou dispositivo visível; não equivale a zero. |
| `PERMISSION_DENIED` | O sistema negou a consulta. |
| `ERROR` | Falha de leitura ou valor inválido. |
| `WARMING_UP` | Primeira amostra ou intervalo insuficiente para uma taxa confiável. |
| `STALE` | Último valor medido foi preservado, mas ultrapassou três intervalos sem atualização. |

Campos indisponíveis usam `value: null`; `NaN`, infinito e valores não escalares são rejeitados. Os coletores classificam erros por métrica quando possível para que, por exemplo, uma temperatura sem suporte não invalide a utilização da GPU.

## Intervalos e cálculos

| Categoria | Padrão candidato | Coleta |
|---|---:|---|
| CPU | 250 ms | utilização total/núcleos, frequência, tempos e contadores |
| Rede | 250 ms | contadores por interface; agregado seguro quando há exatamente uma interface visível |
| I/O de armazenamento | 250 ms | contadores por dispositivo de bloco |
| RAM e swap | 500 ms | capacidade, uso, disponibilidade, swap e paginação |
| GPU/NVML | 500 ms | utilização, VRAM, clocks, temperatura e potência |
| Processo Hardware Pulse | 1 s | CPU, RSS, memória virtual, threads e uptime |
| Temperaturas/ventoinhas | 2 s | APIs de sensores do `psutil` |
| Bateria | 5 s | API de bateria do `psutil` |
| Capacidade de volumes | 30 s | partições deduplicadas e `disk_usage` |
| Inventário de RAM e sistema | início | consulta única; DIMMs somente em Windows nativo |
| Pressão PSI e memória comprometida | 2 s | `/proc/pressure` e `/proc/meminfo`, Linux |
| Estatísticas avançadas de armazenamento | 1 s | `/proc/diskstats`, Linux; sem somar dispositivos |
| PMU/eventos de software por thread | 1 s, opt-in | `perf_event_open`; somente a thread `linux_perf`, eventos genéricos user-mode |

São intervalos configuráveis por `PC_MUSIC_TELEMETRY_<CATEGORIA>_INTERVAL`, com faixa validada de 0,05 a 3600 segundos. A variável antiga `PC_MUSIC_TELEMETRY_INTERVAL`, se definida, é fallback comum para categorias sem ajuste específico. A frequência real pode ficar abaixo da configurada por escalonamento do SO, custo da API ou execução lenta; o sampler publica duração, atraso e deadlines perdidos.

Os provedores Linux usam controles independentes `PC_MUSIC_TELEMETRY_LINUX_PRESSURE_*`, `PC_MUSIC_TELEMETRY_LINUX_DISKSTATS_*` e `PC_MUSIC_TELEMETRY_LINUX_PERF_*`; ver [setup.md](setup.md). Perf começa desligado. `PC_MUSIC_TELEMETRY_NETWORK_AGGREGATE_INTERFACE` faz `network.aggregate.*` apontar para uma interface específica; se ela não estiver visível, o agregado fica `UNAVAILABLE`. Sem seleção, o agregado só existe quando há exatamente uma interface **não loopback** (a loopback é ignorada: seu tráfego nunca sai da máquina, então excluí-la não gera dupla contagem; antes da Fase 12.1 a regra exigia uma única interface no total, o que nunca acontece porque `lo` sempre existe).

Para contador cumulativo `C`, a taxa entre leituras válidas é `(C₂ − C₁) / (t₂ − t₁)`, onde `t` é monotônico. A primeira leitura fica em aquecimento; intervalo não positivo, reset/decréscimo ou mudança no conjunto de campos não produz taxa. A próxima leitura estabelece novo baseline. Variação de RAM usada é `used₂ − used₁` em bytes por amostra, não largura de banda.

## Métricas e fontes

| Prefixo / exemplos | Fonte | Unidade e semântica |
|---|---|---|
| `cpu.utilization.*`, `cpu.frequency.*`, `cpu.time.*` | `psutil` CPU | percentuais, MHz reportados, segundos cumulativos e s/s. Frequência é a reportada pela API, não medição independente de clock físico. |
| `cpu.context_switches.*`, `cpu.interrupts.*`, `cpu.soft_interrupts.*` | `psutil.cpu_stats()` | contagem cumulativa e eventos/s; não são instruções executadas. |
| `cpu.logical_core_count`, `cpu.physical_core_count` | `psutil.cpu_count()` | inventário de núcleos lógicos/físicos. |
| `memory.*`, `memory.swap.*`, `memory.page_faults.*` | `psutil`, `/proc/vmstat` POSIX | bytes, percentuais, faults e faults/s; `used_delta_bytes` é delta por amostra. |
| `memory.dimm.*` | Windows CIM/PowerShell, uma vez | capacidade, MHz e rótulos/fabricante reportados pelo CIM. Não é consultado no caminho rápido. |
| `network.aggregate.*` | `psutil.net_io_counters(pernic=True)` | alias dos contadores da única interface não loopback visível (loopback detectada por `type` 772 no sysfs ou, sem sysfs, pelo nome `lo`/`lo0`/`Loopback Pseudo-Interface`), com taxas calculadas por relógio monotônico. Com zero ou múltiplas interfaces externas, fica `UNAVAILABLE`, pois somar interfaces pode contar tráfego virtual/bridge duas vezes. |
| `network.interface.*` | `psutil.net_io_counters(pernic=True)`, `net_if_stats()` | contadores/taxas por interface; estado e velocidade nominal quando expostos. As interfaces permanecem individualmente disponíveis mesmo quando o agregado seguro não pode ser derivado. |
| `network.interface.kind` | `/sys/class/net/<if>/{type,device}` em Linux | categoria observada: `loopback`, `device_backed` ou `virtual_or_unknown`. `device_backed` não prova interface física. |
| `storage.device.*` | `psutil.disk_io_counters(perdisk=True)` | bytes, operações e milissegundos cumulativos; bytes/s, operações/s e ms/s por dispositivo de bloco. Dispositivos `ramN` são excluídos. |
| `storage.device.{read,write}_average_latency_ms` | `psutil.disk_io_counters(perdisk=True)` | `delta(time_ms) / delta(operações)`, ms/op na mesma janela monotônica. Média agregada, não latência individual; sem operações não publica valor. |
| `storage.linux.*` | `/proc/diskstats` | requests em progresso, weighted I/O time e profundidade de fila média por dispositivo do guest; primeira amostra/reset em aquecimento. Ver [advanced-telemetry.md](advanced-telemetry.md). |
| `linux.pressure.*` | `/proc/pressure/{cpu,memory,io}` | médias PSI em percentuais `avg10/60/300`, totais em µs. Escopo system do namespace Linux; `cpu.full` é `UNSUPPORTED`. |
| `memory.commit.*` | `/proc/meminfo` | `Committed_AS`, `CommitLimit` em bytes e percentual derivado; contabilidade Linux, não largura de banda RAM nem métrica Windows. |
| `perf.thread.*` | `perf_event_open`, eventos genéricos Linux | contadores somente da thread do worker; IPC/miss ratios usam grupo e janela compatíveis. Contagens não são escaladas; cobertura de multiplex fica em `perf.thread.group.*`. Opt-in, não é CPU de sistema. |
| `system.cpu.*`, `system.gpu.*` | `/proc/cpuinfo`, `/sys/class/drm` em Linux | inventário reportado pelo guest. Sem GPU DRM visível: `UNAVAILABLE`/`null`, sem afirmar ausência no host físico. |
| `storage.volume.*` | `psutil.disk_partitions()` e `disk_usage()` | bytes/percentual por volume deduplicado por origem e tipo de filesystem. O snapshot não publica mountpoints; volume não é tratado como dispositivo físico. |
| `gpu.*` | `pynvml`/NVML opcional | valores por GPU NVIDIA identificada por `nvidia-N`; chamadas são isoladas por dispositivo e métrica. |
| `sensor.*`, `battery.*` | APIs `psutil` | Celsius, RPM, percentual, estado conectado e segundos restantes se o SO os expuser. |
| `process.*` | `psutil.Process()` do próprio PID | CPU em percentual de um núcleo lógico (pode superar 100% multicore), RSS/VMS em bytes, threads e uptime do coletor. Não enumera outros processos. |
| `sampler.collector.*` | relógio monotônico e contador do sampler | duração/atraso em segundos, número de tentativas, falhas lançadas e deadlines pulados. `failure_count` conta exceções propagadas pelo coletor, não cada estado `UNAVAILABLE` reportado normalmente. |

Não existe agregado manual para operações de disco ou para GPU. O agregado de rede também não soma interfaces: ele só é exposto quando equivale a uma única interface visível. A identificação e escopo de cada amostra permanecem visíveis; dados coletados em WSL2 têm escopo `wsl_guest`, não `host_native`.

## Snapshots, histórico, API e dashboard

O histórico é uma `deque` thread-safe com limite padrão de 600 snapshots. O índice de métricas também tem limite de 4096 chaves; métricas indisponíveis/removidas mais antigas são descartadas primeiro, depois as mais antigas, para limitar crescimento em trocas repetidas de dispositivos. Esses limites são configuráveis no construtor de `TelemetrySampler`, sem banco de dados. Consumidores obtêm tuplas e amostras congeladas, não copiam o histórico inteiro.

`GET /api/stats` lê snapshots sem executar coletores ou cálculo de features. A resposta preserva `initialized`, `telemetry` (id, timestamps, idade, ambiente, métricas e capabilities), `music` e, quando o compositor publicar o contrato Fase 5, `musical_mapping`. O mapping inclui dimensões, features e rejeições imutáveis. `initialized: false` representa sampler ainda sem publicação. Uma leitura velha mantém valor e informa `STALE` e `age_seconds`; indisponibilidade sem valor aparece como `null` e seu estado explícito. Falha ao obter ou serializar snapshot resulta em HTTP 503. O binding continua em loopback por padrão.

O dashboard exibe unidades e estados e recebe taxas do servidor. A seção musical separa medição de hardware, sinal derivado, dimensão musical e dimensão aplicada; mostra confiança, idade/janela, contribuição e motivo de rejeição. Não calcula deltas entre requisições, não mostra contagem de conexões, não converte indisponibilidade em zero e não contém fluxo animado usado como sinal de atividade. O histórico visual de CPU só recebe pontos de amostras `AVAILABLE` recebidas.

## Mapeamento musical da Fase 5

O runtime passa snapshots reais ao `MusicalTelemetryMapper` em worker próprio. O mapeador valida fonte, tipo, unidade, escopo ambiental/de medição, estado, timestamp e seleção de dispositivo; não transforma `perf.thread.*`, `process.*`, inventário ou componentes de rede em controles musicais. `RATE` é consumida como publicada; counters só viram taxa após baseline monotônico. Loopback é rejeitado salvo interface explicitamente selecionada.

O `MappingSnapshot` expõe features por quatro horizontes, sinais normalizados, dimensões `0–1`, confiança, qualidade, fontes, contribuições, pesos, tempo/janela, teto adaptativo do normalizador, duplicatas, rejeições e degradação. CPU/RAM/GPU/PSI percentuais usam semântica de faixa; taxas de bytes usam log e estatística robusta; armazenamento, paging e temperaturas têm escalas documentadas. Históricos têm limite por série/idade e limite total de séries.

Só `energy` e `tension` são aplicadas ao `ComposerEngine`. Ambas precisam estar `AVAILABLE`; estado antigo pode ser preservado para continuidade, mas não recebe status de leitura atual. Se uma dimensão perde todas as fontes, fica `STALE`, é atenuada e não é aplicada como novo controle. As outras dimensões ficam no dashboard/diagnóstico como hipóteses artísticas da Fase 5. Regras, pesos, fontes e limites estão em [musical-mapping.md](musical-mapping.md); fórmulas de feature/normalização estão em [signal-processing.md](signal-processing.md).

O método legado `ComposerEngine.update_composition_state(TelemetrySnapshot)` ainda existe para chamadas de compatibilidade e fallback explicitamente desabilitado; o runtime padrão e `music_loop` passam pelo mapeador. A API nunca recalcula mapping nem inicia coleta por request. O diagnóstico headless executa o sampler/mapeador reais e não inicializa áudio.

## Privacidade e suporte medido

A coleta usa contadores agregados, capacidades, métricas do próprio processo e sensores. Não lê memória de outros processos, conteúdo/payloads de rede, conexões, teclas ou credenciais. Textos de erro não são enviados; mensagens usam categorias seguras (por exemplo, classe da exceção). Nomes de interface e ids genéricos de dispositivos podem aparecer porque identificam a origem da métrica. Mountpoints e caminhos de erro não aparecem.

No ambiente validado da Fase 3, um probe real de três segundos publicou 388 métricas: 358 `AVAILABLE`, 28 `UNAVAILABLE` e 2 `PERMISSION_DENIED`; esses resultados históricos permanecem em [validation.md](validation.md). Na Fase 4, um probe real de cinco segundos confirmou `linux_pressure`, `linux_diskstats` e `linux_perf` disponíveis, todos no guest. A inspeção atual observou `eth0` e `lo`; `lo` foi classificada como loopback e `eth0` como interface com metadados de device, sem inferir hardware físico. `perf_event_paranoid=2`, sem capabilities; grupos genéricos user-mode por thread funcionaram, mas não medem o computador todo. `/sys/class/drm` não expôs `cardN`, `/dev/dxg` não existe e `pynvml` não está disponível. Potência, temperatura, fans e banda física RAM não são inferidas. Os benchmarks da Fase 4 estão em [validation.md](validation.md).

NVML, PowerShell/CIM, contadores de Windows nativo e sensores de outros fabricantes não foram executados nesta plataforma. O provedor PMU Linux mede somente sua própria thread; não há provedor de PMU de sistema, ETW, PDH ou contador específico de fabricante. Nenhum binário FluidSynth, driver ou dispositivo de áudio é necessário ou carregado pelo sampler.
