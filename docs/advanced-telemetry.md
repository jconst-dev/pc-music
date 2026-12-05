# Telemetria avançada — Fase 4

Os provedores da Fase 4 ampliam `TelemetrySampler` e mantêm coleta fora do caminho musical e das requisições HTTP. Cada fonte tem worker/intervalo próprios; fontes de maior custo ou dependentes de PMU são opcionais. Na Fase 4 o compositor da Fase 3 ainda usava exclusivamente CPU, RAM usada e GPUs conforme o contrato existente. A Fase 5 documenta o mapeamento para dimensões musicais em [musical-mapping.md](musical-mapping.md), sem tornar `perf.thread.*` uma métrica global.

## Provedores e configurações

| Provedor | Padrão | Fonte/dependência | Inicialização e encerramento |
|---|---|---|---|
| `linux_pressure` | Ligado; 2 s | `/proc/pressure/{cpu,memory,io}` e `/proc/meminfo`; biblioteca padrão | Lê arquivos curtos e somente leitura em seu próprio worker. Ausência, permissão e erro são classificados sem invalidar outros coletores. |
| `linux_diskstats` | Ligado; 1 s | `/proc/diskstats`; biblioteca padrão | Mantém baseline por dispositivo, reinicia baseline em remoção/reset e descarta dispositivos que deixam de aparecer. |
| `linux_perf` | **Desligado**; 1 s quando opt-in | `perf_event_open`, API genérica Linux; `ctypes`/`fcntl` da biblioteca padrão | Abre grupos no início do worker, no TID do próprio coletor; user-only, sem herança. Leitura por FD; ioctl desabilita grupos e shutdown fecha descritores. Falha num grupo não encerra os demais. |
| `network` | Existing interval; 250 ms | `psutil` e, em Linux, metadados `/sys/class/net` | Contadores continuam individuais. Agregado pode apontar a interface escolhida explicitamente ou uma única interface visível. Nunca soma interfaces. |
| `system` | Uma vez no início | `platform`, `/proc/cpuinfo`, `/sys/class/drm` | Inventário guest sem inicialização nativa. Contagem de cores permanece no coletor CPU existente. |

`TelemetryPlatformOptions` controla esses intervalos independentemente; `AppConfig.from_env` aceita:

| Variável | Padrão | Faixa/semântica |
|---|---:|---|
| `PC_MUSIC_TELEMETRY_LINUX_PRESSURE_ENABLED` | `true` | Booleano (`true/false`, `yes/no`, `on/off`, `1/0`). |
| `PC_MUSIC_TELEMETRY_LINUX_PRESSURE_INTERVAL` | `2.0` | 0.1 a 3600 s. |
| `PC_MUSIC_TELEMETRY_LINUX_DISKSTATS_ENABLED` | `true` | Booleano. |
| `PC_MUSIC_TELEMETRY_LINUX_DISKSTATS_INTERVAL` | `1.0` | 0.1 a 3600 s. |
| `PC_MUSIC_TELEMETRY_LINUX_PERF_ENABLED` | `false` | Opt-in; não muda privilégios nem política do kernel. |
| `PC_MUSIC_TELEMETRY_LINUX_PERF_INTERVAL` | `1.0` | 0.1 a 3600 s. |
| `PC_MUSIC_TELEMETRY_NETWORK_AGGREGATE_INTERFACE` | vazio | Interface explícita; se não existir no namespace atual, agregado é `UNAVAILABLE`. |

Com opção desligada o sampler publica estado `UNAVAILABLE` explicando que a fonte foi desabilitada. Em plataforma não Linux, as interfaces `/proc` e perf são `UNSUPPORTED`; elas não viram zero.

## Métricas publicadas

`scope` continua a representar o ambiente (`wsl_guest`, `host_native`, etc.). `measurement_scope` descreve o objeto da medição (`system`, `thread` ou `device`). `source`, `unit`, timestamps, disponibilidade, `window_seconds` e `derivation` seguem em cada `MetricSample`; os novos campos são serializados junto do envelope atual de `/api/stats`.

### Pressão e memória comprometida

| Nome | Fonte original e unidade | Escopo | Fórmula/janela | Permissões e compatibilidade | Limites e validação |
|---|---|---|---|---|---|
| `linux.pressure.{cpu,memory,io}.{some,full}.avg{10,60,300}_percent` | Arquivo PSI; percent | `system` no guest | Valor de média do kernel, janela codificada no sufixo; não é uso instantâneo | Leitura de `/proc`; Linux/kernel que exponha o campo; padrão 2 s | Leitura real em WSL2. `cpu.full.*` é `UNSUPPORTED` pela semântica PSI; métricas ausentes têm `null`. |
| `linux.pressure.{cpu,memory,io}.{some,full}.total_microseconds` | PSI `total`; µs cumulativos desde o início da contabilidade | `system` no guest | Contador direto do kernel, sem conversão além da unidade | Idem PSI | Não representa tempo por processo; baseline de boot/kernel. `cpu.full` permanece `UNSUPPORTED`. |
| `memory.commit.committed_bytes` | `/proc/meminfo` `Committed_AS`; bytes | `system` no guest | `kB × 1024` | Leitura de `/proc`; Linux | Contabilidade de overcommit, não bytes de RAM ocupada nem tráfego físico. Validado por leitura real. |
| `memory.commit.limit_bytes` | `/proc/meminfo` `CommitLimit`; bytes | `system` no guest | `kB × 1024` | Idem | Limite contábil reportado pelo kernel. Validado por leitura real. |
| `memory.commit.percent_of_limit` | Os dois campos anteriores; percent | `system` no guest | `Committed_AS / CommitLimit × 100` | Idem | `UNAVAILABLE` se o limite é zero; validado com saída real. |

PSI descreve tempo de espera por CPU/memória/I/O e não volume de dados ou uso percentual de RAM. `Committed_AS` também não equivale à memória committed do Windows. Referência da semântica: [Pressure Stall Information do kernel](https://docs.kernel.org/accounting/psi.html).

### PMU e eventos de software por thread

| Nome | Fonte original e unidade | Escopo | Janela/fórmula | Permissões/compatibilidade | Limites e validação |
|---|---|---|---|---|---|
| `perf.thread.cycles` | Evento genérico `PERF_COUNT_HW_CPU_CYCLES`; cycles | Thread do worker `linux_perf` | Cumulativo desde abrir o grupo | Linux x86-64; syscall 298 e generic PMU acessível ao usuário. `perf_event_paranoid=2` basta para a leitura user-only observada; não são usados kernel/hypervisor. Padrão desligado. | Não é frequência nominal e não cobre outras threads. Leitura real observada no WSL guest. |
| `perf.thread.instructions` | `PERF_COUNT_HW_INSTRUCTIONS`; instruções aposentadas | Mesma thread | Cumulativo desde abrir o grupo | Mesmo grupo/permissão de `cycles` | Não inclui toda micro-operação interna. Leitura real observada. |
| `perf.thread.ipc` | Razão calculada do grupo cycles/instructions; instruções/cycle | Mesma thread | `Δinstructions / Δcycles`, no mesmo grupo e janela real; primeira amostra `WARMING_UP` | Os dois eventos precisam abrir e retornar IDs no mesmo grupo | Denominador zero/reset/janela inválida não publica valor. Não é IPC do processo, computador ou compositor. Realmente derivada de amostras do provedor no probe de 5 s. |
| `perf.thread.cache_references`, `perf.thread.cache_misses` | Eventos genéricos de cache; events | Mesma thread | Cumulativos, mesmo grupo | Depende do suporte do PMU genérico pelo kernel/guest | Não é separado em L1/L2/LLC. Eventos inacessíveis ficam indisponíveis por grupo. Realmente lidos nesta sessão. |
| `perf.thread.cache_miss_ratio_percent` | Par genérico de cache; percent | Mesma thread | `Δcache_misses / Δcache_references × 100` no mesmo grupo/janela | Idem | Sem referências no intervalo fica `UNAVAILABLE`; dados não são escalados na multiplexação. |
| `perf.thread.branch_instructions`, `perf.thread.branch_misses` | Eventos genéricos de branch; instruções/events | Mesma thread | Cumulativos, mesmo grupo | Depende do PMU genérico | Não identifica tipo de branch/microarquitetura. Realmente lidos nesta sessão. |
| `perf.thread.branch_miss_ratio_percent` | Par genérico branch; percent | Mesma thread | `Δbranch_misses / Δbranch_instructions × 100`, mesmo grupo/janela | Idem | Sem denominador positivo fica `UNAVAILABLE`. |
| `perf.thread.task_clock_ns` | Evento software `PERF_COUNT_SW_TASK_CLOCK`; ns de tempo de CPU da thread | Mesma thread | Cumulativo | Evento software Linux; pode estar sujeito à mesma política perf | Não é tempo de parede e não mede atividade de outras threads. Realmente lido no probe. |
| `perf.thread.page_faults`, `minor_page_faults`, `major_page_faults` | Eventos software Linux; faults | Mesma thread | Contadores cumulativos por thread | Idem | “Major” é a classificação do kernel para a fault; não é contagem direta de operações físicas de disco. Realmente lidos no probe. |
| `perf.thread.context_switches` | Evento software Linux; switches | Mesma thread | Contador cumulativo | Idem | Não se soma com contadores de CPU do sistema. Realmente lido no probe. |
| `perf.thread.group.{name}.time_enabled_seconds`, `.time_running_seconds` | `PERF_FORMAT_TOTAL_TIME_ENABLED/RUNNING`; segundos | Grupo/thread | Contadores cumulativos desde abertura | Linux `perf_event_open` | Valores recebidos do kernel. Realmente lidos no probe. |
| `perf.thread.group.{name}.coverage_percent` | Tempos enabled/running; percent | Grupo/thread | `time_running / time_enabled × 100` | Idem | É cobertura cumulativa observada. Se multiplexar, contagens raw não são escaladas; cobertura mostra a fração de execução. Probe observado: grupos disponíveis e cobertura de 100% nessa janela medida. |

O leitor de grupo valida quantidade, payload e IDs retornados. Se `time_running` for menor que `time_enabled`, a implementação mantém os contadores brutos e informa cobertura; não estima totais. O tamanho de grupo reduz a chance de multiplexar pares usados nas razões. O syscall é restrito a `pid=current TID`, `cpu=-1`, exclui kernel/hypervisor e não herda para processos filhos. O modelo não afirma que eventos do guest correspondam a contadores físicos sem virtualização.

Não há eventos raw codificados de Intel/AMD, uncore, largura de banda DRAM, referência de clock, temperatura ou energia. Linux descreve generic events e `time_enabled/time_running` em [`perf_event_open(2)`](https://man7.org/linux/man-pages/man2/perf_event_open.2.html).

### Armazenamento e rede

| Nome | Fonte/unidade | Escopo | Fórmula/janela | Compatibilidade/permissões | Limites e validação |
|---|---|---|---|---|---|
| `storage.linux.in_progress` | `/proc/diskstats`, requests | Dispositivo de bloco guest | Gauge no instante da leitura | Linux; leitura de `/proc`; 1 s | Campo 9 da estatística do dispositivo; valores por device, sem soma. Validado em WSL2. |
| `storage.linux.weighted_io_time_ms` | `/proc/diskstats`, ms cumulativos | Dispositivo guest | Contador direto, campo weighted time | Linux; campo depende de versão/interface de bloco | Não é latência. Validado em WSL2. |
| `storage.linux.average_queue_depth` | Derivada do tempo ponderado, requests médios | Dispositivo guest | `Δweighted_ms / Δelapsed_ms`, equivalente a `weighted_ms/s / 1000` | Linux; requer duas leituras monotônicas válidas | Gauge da janela, primeira amostra/reset `WARMING_UP`; não soma discos. Validado em WSL2. |
| `storage.device.read_average_latency_ms`, `write_average_latency_ms` | Campos de tempo/operação de `psutil.disk_io_counters`; ms/op | Dispositivo exposto pelo SO | `Δread_time_ms / Δread_operations` e equivalente escrita; mesma janela de CounterBaselines | Plataformas que expõem ambos os contadores; sem nova dependência | Média agregada derivada, não percentil nem latência de cada requisição. Sem operações fica indisponível. |
| `network.interface.kind` | `/sys/class/net/<if>/type` e presença de `device`; categoria | Interface | `772 → loopback`; tipo não-loopback com `device → device_backed`; senão `virtual_or_unknown` | Linux/sysfs; leitura de metadados | Não se chama “física” porque symlink de device não prova caminho físico. Real probe observou `lo` como loopback. |
| `network.aggregate.*` | Aliases dos contadores `psutil` de interface; bytes, packets e rates | Uma interface selecionada | Contador/taxa igual à interface explícita ou, sem seleção, à única interface visível | `PC_MUSIC_TELEMETRY_NETWORK_AGGREGATE_INTERFACE`; sem permissões extras | Interface ausente ou múltiplas sem seleção: `UNAVAILABLE`; nenhum somatório/double count. Testes cobrem seleção explícita. Um inventário anterior viu `eth0`/`lo`; o probe final só expôs `lo`, classificada como loopback, e o agregado refletiu somente loopback. |

O formato de `/proc/diskstats` e a semântica do weighted I/O time seguem a [documentação do kernel](https://docs.kernel.org/admin-guide/iostats.html). Métricas de rede permanecem contadores de interfaces, nunca payloads.

### Inventário CPU/GPU

| Nome | Fonte/unidade | Escopo e disponibilidade | Limite |
|---|---|---|---|
| `system.cpu.vendor_id`, `system.cpu.model`, `system.cpu.family` | `/proc/cpuinfo`; identificador/texto | Sistema guest; medidos e reportados pelo guest Linux | Não prova fabricante/modelo físico real do host em ambiente virtualizado. Núcleos lógicos/físicos já vêm de `psutil.cpu_count`. |
| `system.gpu.visible_count`, `system.gpu.vendor` | `/sys/class/drm/cardN/device/{class,vendor}`; dispositivos/texto | GPU enumerada pelo DRM no guest; `UNAVAILABLE` e `null` sem `cardN` | Inventário, não utilização. Ausência no guest não é ausência de GPU no host. Positivo real não validado. |
| `gpu.*` NVML existente | API NVML; unidade conforme métrica por dispositivo | NVIDIA com driver/NVML | Implementação F3 preservada; nenhum dispositivo NVIDIA disponível nesta validação. Nenhum zero substituto. |

## Capabilities por sessão

- **Probe básico real:** Fase 4, duração 60 s; novos provedores PSI, diskstats e perf estavam desabilitados intencionalmente. Os três anunciaram `UNAVAILABLE` com a causa de desabilitação.
- **Probe avançado real:** duração de 5 s; `linux_pressure`, `linux_diskstats` e `linux_perf` ficaram `AVAILABLE`. Foram observados `linux.pressure.cpu.some.avg10_percent=0.0%`, committed memory, fila média real do guest e valores de cycles/instructions/IPC/miss ratio da thread do coletor. O zero de PSI é um valor lido naquele instante, sem extrapolação. Métricas PMU não descrevem o host inteiro.
- **Probe de perfis de 60 s:** fontes avançadas ligadas completaram sem falha de coletor ou deadline perdido. Veja os valores e limites em `docs/validation.md`.
- **Sessão integrada real:** 30 min com sampler e scheduler headless; os três provedores avançados disponíveis, sem falhas/deadlines perdidos; histórico limitado a 600 e 583 chaves. Foram observados 0% de pressão PSI em uma amostra, profundidade de fila `sdd=0,0640` e PMU da thread worker; nenhum desses valores representa carga geral do host. O probe final só viu `lo`, sem interface de rede física confirmada.
- **Nenhuma fonte avançada disponível:** não é o caso deste WSL2 após implementação; PMU genérica de uma thread, PSI e diskstats foram acessíveis. Fontes Windows/GPU/power continuam sem validação no hardware correspondente.

## Segurança, concorrência e custo

`perf_event_open` adiciona no máximo 11 FDs e quatro grupos por coletor opt-in; só esse worker lê os FDs, no período configurado. Erros são isolados por grupo. O sampler mantém um worker não sobreposto por categoria, deadlines vencidos não disparam catch-up e shutdown faz join pelos prazos existentes, depois `LinuxPerfCollector.shutdown()` desabilita e fecha handles. Como outras chamadas síncronas do SO, abertura/leitura não têm timeout portátil; não declaramos que possam ser interrompidas à força.

Não há subprocessos no caminho de coleta avançado, escrita em sysfs, acesso direto a registradores MSR, instalação de drivers, gravação de evento bruto, tráfego de rede, leitura de memória de terceiros ou valores aleatórios. Tests usam fixtures apenas para testar parsers e erros. O comando de diagnóstico abaixo só imprime a telemetria lida.

## Diagnóstico sem áudio

Depois de instalar o pacote, use:

```bash
uv run hardware-pulse-diagnostics --duration 5
uv run hardware-pulse-diagnostics --duration 5 --advanced
```

O comando inicializa `TelemetrySampler`, espera o intervalo, serializa capabilities/métricas em JSON e encerra o sampler. Não importa `AudioEngine`, FluidSynth, Pedalboard ou SoundFont. `--advanced` tenta `perf_event_open` no Linux; em Windows, PDH ainda não está implementado. A classe de dados usada na sessão também pode ser consultada via `python -m hardware_pulse.diagnostics`.

O dashboard da Fase 4 ganhou seção compacta de PSI, commit, fila/latência e PMU; cada linha mostra valor/estado, origem, unidade e escopo. A API mantém `/api/stats` e acrescenta metadados ao item de cada métrica. Na Fase 4 o compositor, teoria, scheduler, áudio, PCM e DSP não mudaram. A seção nova de dimensões musicais é da Fase 5 e tem critérios em [musical-mapping.md](musical-mapping.md).
