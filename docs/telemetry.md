# Telemetria real

## Arquitetura e contratos

`TelemetrySampler` executa os coletores fora do sequenciador e do servidor HTTP. O conjunto padrão possui um worker por coletor: `cpu`, `memory`, `network`, `storage_io`, `gpu`, `process`, `sensors`, `battery`, `storage_capacity`, `ram_inventory` e `system`. Os workers não se sobrepõem dentro da mesma categoria; um coletor lento não bloqueia os outros e seus deadlines vencidos são pulados, sem catch-up em rajada. Chamadas de SO síncronas que bloqueiem indefinidamente não podem ser terminadas portavelmente; o shutdown espera até cinco segundos no total e registra workers ainda ativos.

`MetricSample` é imutável e tem nome estável, valor escalar JSON ou `None`, unidade, tipo (`gauge`, `counter`, `rate`, `delta` ou `inventory`), estado, fonte, tempo monotônico, timestamp UTC, escopo, id opcional de dispositivo e mensagem de diagnóstico sem texto arbitrário da exceção. `TelemetrySnapshot` contém uma publicação consistente, o ambiente de execução, capabilities por coletor e tuplas imutáveis. Cada métrica conserva seu timestamp próprio: um snapshot não afirma que todos os contadores foram medidos no mesmo instante.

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

São intervalos configuráveis por `PC_MUSIC_TELEMETRY_<CATEGORIA>_INTERVAL`, com faixa validada de 0,05 a 3600 segundos. A variável antiga `PC_MUSIC_TELEMETRY_INTERVAL`, se definida, é fallback comum para categorias sem ajuste específico. A frequência real pode ficar abaixo da configurada por escalonamento do SO, custo da API ou execução lenta; o sampler publica duração, atraso e deadlines perdidos.

Para contador cumulativo `C`, a taxa entre leituras válidas é `(C₂ − C₁) / (t₂ − t₁)`, onde `t` é monotônico. A primeira leitura fica em aquecimento; intervalo não positivo, reset/decréscimo ou mudança no conjunto de campos não produz taxa. A próxima leitura estabelece novo baseline. Variação de RAM usada é `used₂ − used₁` em bytes por amostra, não largura de banda.

## Métricas e fontes

| Prefixo / exemplos | Fonte | Unidade e semântica |
|---|---|---|
| `cpu.utilization.*`, `cpu.frequency.*`, `cpu.time.*` | `psutil` CPU | percentuais, MHz reportados, segundos cumulativos e s/s. Frequência é a reportada pela API, não medição independente de clock físico. |
| `cpu.context_switches.*`, `cpu.interrupts.*`, `cpu.soft_interrupts.*` | `psutil.cpu_stats()` | contagem cumulativa e eventos/s; não são instruções executadas. |
| `cpu.logical_core_count`, `cpu.physical_core_count` | `psutil.cpu_count()` | inventário de núcleos lógicos/físicos. |
| `memory.*`, `memory.swap.*`, `memory.page_faults.*` | `psutil`, `/proc/vmstat` POSIX | bytes, percentuais, faults e faults/s; `used_delta_bytes` é delta por amostra. |
| `memory.dimm.*` | Windows CIM/PowerShell, uma vez | capacidade, MHz e rótulos/fabricante reportados pelo CIM. Não é consultado no caminho rápido. |
| `network.aggregate.*` | `psutil.net_io_counters(pernic=True)` | alias dos contadores da única interface visível, com taxas calculadas por relógio monotônico. Com zero ou múltiplas interfaces, fica `UNAVAILABLE`, pois somar interfaces pode contar tráfego virtual/bridge duas vezes. |
| `network.interface.*` | `psutil.net_io_counters(pernic=True)`, `net_if_stats()` | contadores/taxas por interface; estado e velocidade nominal quando expostos. As interfaces permanecem individualmente disponíveis mesmo quando o agregado seguro não pode ser derivado. |
| `storage.device.*` | `psutil.disk_io_counters(perdisk=True)` | bytes, operações e milissegundos cumulativos; bytes/s, operações/s e ms/s por dispositivo de bloco. Dispositivos `ramN` são excluídos. |
| `storage.volume.*` | `psutil.disk_partitions()` e `disk_usage()` | bytes/percentual por volume deduplicado por origem e tipo de filesystem. O snapshot não publica mountpoints; volume não é tratado como dispositivo físico. |
| `gpu.*` | `pynvml`/NVML opcional | valores por GPU NVIDIA identificada por `nvidia-N`; chamadas são isoladas por dispositivo e métrica. |
| `sensor.*`, `battery.*` | APIs `psutil` | Celsius, RPM, percentual, estado conectado e segundos restantes se o SO os expuser. |
| `process.*` | `psutil.Process()` do próprio PID | CPU em percentual de um núcleo lógico (pode superar 100% multicore), RSS/VMS em bytes, threads e uptime do coletor. Não enumera outros processos. |
| `sampler.collector.*` | relógio monotônico e contador do sampler | duração/atraso em segundos, número de tentativas, falhas lançadas e deadlines pulados. `failure_count` conta exceções propagadas pelo coletor, não cada estado `UNAVAILABLE` reportado normalmente. |

Não existe agregado manual para operações de disco ou para GPU. O agregado de rede também não soma interfaces: ele só é exposto quando equivale a uma única interface visível. A identificação e escopo de cada amostra permanecem visíveis; dados coletados em WSL2 têm escopo `wsl_guest`, não `host_native`.

## Snapshots, histórico, API e dashboard

O histórico é uma `deque` thread-safe com limite padrão de 600 snapshots. O índice de métricas também tem limite de 4096 chaves; métricas indisponíveis/removidas mais antigas são descartadas primeiro, depois as mais antigas, para limitar crescimento em trocas repetidas de dispositivos. Esses limites são configuráveis no construtor de `TelemetrySampler`, sem banco de dados. Consumidores obtêm tuplas e amostras congeladas, não copiam o histórico inteiro.

`GET /api/stats` lê um snapshot sem executar coletores. A resposta contém `initialized`, `telemetry` (id, timestamps, idade, ambiente, métricas e capabilities) e, quando disponível, `music`. `initialized: false` representa sampler ainda sem publicação. Uma leitura velha mantém valor e informa `STALE` e `age_seconds`; indisponibilidade sem valor aparece como `null` e seu estado explícito. Falha ao obter ou serializar o snapshot resulta em HTTP 503. O binding continua em loopback por padrão.

O dashboard exibe unidades e estados e recebe taxas do servidor. Não calcula deltas entre requisições, não mostra contagem de conexões, não converte indisponibilidade em zero e não contém fluxo animado usado como sinal de atividade. O histórico visual de CPU só recebe pontos de amostras `AVAILABLE` recebidas.

## Adaptação musical atual

O compositor consome somente o snapshot publicado e usa CPU (peso 0,4), RAM usada (0,3) e média aritmética das GPUs disponíveis (0,3), normalizando os pesos apenas entre fontes em estado `AVAILABLE` com unidade percentual. O valor composto é limitado ao intervalo musical 0–100. Com ao menos uma das três fontes válidas, a média ponderada ajusta a tensão pelo comportamento existente. Sem nenhuma fonte válida, estado, tensão e seção são preservados; o snapshot musical expõe `telemetry_available=false` e as fontes usadas. Esse contrato conserva o compositor procedural atual e não é o mapeamento de tendências/histerese da Fase 5.

## Privacidade e suporte medido

A coleta usa contadores agregados, capacidades, métricas do próprio processo e sensores. Não lê memória de outros processos, conteúdo/payloads de rede, conexões, teclas ou credenciais. Textos de erro não são enviados; mensagens usam categorias seguras (por exemplo, classe da exceção). Nomes de interface e ids genéricos de dispositivos podem aparecer porque identificam a origem da métrica. Mountpoints e caminhos de erro não aparecem.

No ambiente validado (Ubuntu 24.04.3 em WSL2, x86-64, CPython 3.12.3), um probe real de três segundos publicou 388 métricas: 358 `AVAILABLE`, 28 `UNAVAILABLE` e 2 `PERMISSION_DENIED`. CPU, memória, rede, I/O de armazenamento, processo, capacidade de volumes e sistema tiveram capability `AVAILABLE`; GPU/NVML, sensores, bateria e inventário de RAM ficaram `UNAVAILABLE`; GPU AMD/Intel ficaram `UNSUPPORTED`. A única interface visível foi `lo`, portanto o agregado seguro refletiu loopback e não o tráfego de uma interface física. O estado de interface via `net_if_stats()` pode ser negado mesmo quando os contadores podem ser lidos. `pynvml` e `/dev/dxg` não estavam disponíveis. As leituras de disco e rede representam o namespace WSL, não o hardware físico completo do Windows. Os resultados do sampler contínuo e do scheduler integrado estão em [validation.md](validation.md).

NVML, PowerShell/CIM, contadores de Windows nativo e sensores de outros fabricantes não foram executados nesta plataforma. Não há coletores ETW, PMU, AMD ou Intel. Nenhum binário FluidSynth, driver ou dispositivo de áudio é necessário ou carregado pelo sampler.
