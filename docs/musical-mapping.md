# Mapeamento musical da Fase 5

## Escopo e fluxo

`MusicalTelemetryMapper` consome snapshots imutáveis já publicados por `TelemetrySampler`. Ele não abre fontes do sistema, não acessa áudio e não altera eventos, acordes ou o scheduler.

```text
TelemetrySampler → snapshot real → MusicalTelemetryMapper
                 → elegibilidade → features temporais → normalização
                 → MappingSnapshot → ComposerEngine / /api/stats / dashboard
```

O runtime executa o mapeador em `hardware-pulse-musical-mapping`, separado dos workers de coleta, da API e do scheduler MIDI. No modo legado, o sequenciador lê o último `MappingSnapshot` pronto e aplica `energy`/`tension` depois de agendar o passo atual. No modo autônomo, esse worker entrega as dimensões elegíveis ao compositor; o sequenciador não revalida telemetria nem planeja frases. Em ambos os casos não há extração de estatísticas em note-on. O método antigo `update_composition_state(TelemetrySnapshot)` permanece para compatibilidade; o compositor autônomo o ignora e usa política neutra quando o mapeador está desativado ou indisponível.

`MappingSnapshot.consumed_by_composer` é configurado conforme a seleção explícita do motor: `energy`/`tension` para o legado e as 12 dimensões declaradas para o autônomo. Isso informa quais dimensões o motor pode consumir, não afirma que cada valor esteja elegível em todo snapshot. O snapshot musical do compositor registra separadamente `dimensions_used`, fontes e razões de fallback daquele plano.

O mapeamento é determinístico e declarativo. Não usa ML, LLM, serviço remoto, aleatoriedade, áudio ou telemetria simulada. As regras são hipóteses artísticas configuráveis; não afirmam que uso de hardware tenha significado musical universal.

## Matriz de elegibilidade padrão

Uma regra exige correspondência de nome, unidade, tipo, fonte, escopo de medição e escopo ambiental. Timestamp futuro, amostra vencida, valor não numérico, `NaN`/infinito, estado diferente de `AVAILABLE` e incompatibilidade de dispositivo são rejeitados com motivo observável. `WARMING_UP` nunca vira zero. Zero só entra quando a fonte publicou zero com `AVAILABLE`.

| Métrica aceita | Fonte · unidade · tipo | Escopo ambiental / de medição | Janela e transformação | Dimensões e hipótese |
|---|---|---|---|---|
| `cpu.utilization.total_percent` | `psutil` · percent · gauge | Guest/host do snapshot · `measurement_scope` ausente legado ou `system` · sem dispositivo | Percentual limitado por 0–100; horizonte curto | energia, tensão, densidade rítmica, dinâmica e transição |
| `memory.used_percent` | `psutil` · percent · gauge | Escopo do snapshot · ausente legado ou `system` · sem dispositivo | Percentual limitado por 0–100 | tensão e densidade de textura |
| `gpu.utilization_percent` | NVML · percent · gauge | Escopo do snapshot · `device` · `nvidia-N` | Média aritmética dos dispositivos disponíveis; nenhum valor de dispositivo é somado | energia, tensão, textura e brilho |
| `linux.pressure.cpu.some.avg10_percent` | `linux.proc_pressure` · percent · gauge | Escopo do snapshot Linux · `system` | Média PSI fornecida pelo kernel; janela mínima de 10 s | tensão, estabilidade e transição |
| `linux.pressure.memory.some.avg10_percent` | `linux.proc_pressure` · percent · gauge | Escopo do snapshot Linux · `system` | Média PSI fornecida pelo kernel; janela mínima de 10 s | tensão, complexidade harmônica e estabilidade |
| `memory.swap.sin`, `memory.swap.sout` | `psutil` · bytes cumulativos · counter | Escopo do snapshot · ausente legado ou `system` | Delta/tempo monotônico; baseline, reset e janela preservados; taxa recebe normalização logarítmica | pressão/paging para tensão e complexidade harmônica |
| `network.aggregate.bytes_sent_rate`, `network.aggregate.bytes_received_rate` | `psutil` · bytes/s · rate | Escopo do snapshot · `device`, alias agregado sem `device_id` | Taxa recebida do coletor sem derivar outra taxa; somente a interface agregada selecionada | atividade melódica e novidade |
| `storage.device.read_bytes_rate`, `storage.device.write_bytes_rate` | `psutil` · bytes/s · rate | Escopo do snapshot · `device_id` obrigatório · `measurement_scope` legado ausente ou `device` | Taxa recebida do coletor; média entre dispositivos visíveis ou seleção explícita | densidade rítmica e síncope |
| `storage.linux.average_queue_depth` | `linux.proc_diskstats` · requests · gauge | Escopo Linux do snapshot · `device` | Derivação do coletor com sua janela real; faixa linear configurável | síncope |
| `sensor.temperature_celsius` | `psutil` · °C · gauge | Escopo do snapshot · escopo legado ou `device` | Faixa de referência configurada, limitada a 20–90 °C | hipótese opcional para brilho e dinâmica |

As cadências abaixo são as configuradas nos coletores existentes; a amostra preserva o timestamp da própria leitura. No runtime padrão, CPU/rede/armazenamento atualizam a cada 250 ms, RAM/GPU a cada 500 ms, pressão PSI a cada 2 s e temperatura/sensores a cada 2 s. Uma taxa curta não reduz a janela que a origem já agregou: PSI `avg10` continua sendo média de 10 s. Cada amostra também deve estar `AVAILABLE`, não futura e dentro do menor prazo entre `maximum_sample_age_seconds` e `stale_after_seconds`.

`PC_MUSIC_MAPPING_STORAGE_DEVICE` limita regras por dispositivo de armazenamento. Sem seleção, leituras e escritas são normalizadas por família de métrica e promediadas entre os dispositivos visíveis; não se somam discos. A fila `diskstats` só alimenta síncope, enquanto taxas `psutil` só alimentam densidade/síncope em outra dimensão. O dashboard identifica a hipótese e a origem de cada contribuição.

O agregado de rede deve trazer a derivação de alias do coletor e uma amostra `network.interface.kind` correspondente. O mapeador rejeita tipo desconhecido e loopback. `lo` só é elegível se `PC_MUSIC_MAPPING_NETWORK_INTERFACE=lo` foi selecionada explicitamente; não se usa simultaneamente agregado e componentes por interface. Também ficam fora das regras: `process.*` (feedback do próprio programa), `perf.thread.*` (thread do coletor), inventário estático, temperaturas sem semântica numérica, payloads de rede, conexões, `gpu.power_watts`, frequência de CPU e contadores não listados. A rejeição aparece no snapshot de diagnóstico.

O campo `scope` ambiental (`wsl_guest`, `host_native`, `container`, etc.) não é misturado ao `measurement_scope` (`system`, `device`, `thread`, `process`). A regra exige que o scope da métrica coincida com o ambiente do snapshot. Assim, uma leitura PSI de WSL continua identificada como guest. Um futuro adaptador de outra plataforma precisa declarar regras próprias; não deve reinterpretar uma métrica de escopo diferente.

### Candidatas observáveis, mas não elegíveis por padrão

O sampler publica mais métricas que as 13 regras musicais acima. Prefixos nesta tabela descrevem exatamente o subconjunto considerado nesta fase; métricas sem regra não entram nos sinais. CPU global continua incluindo a atividade do próprio Hardware Pulse, pois seu escopo de sistema não permite subtraí-la com segurança.

| Candidata e unidade/tipo | Fonte; ambiente/medição; cadência/validade | Uso possível e decisão atual | Restrição / risco de realimentação |
|---|---|---|---|
| `cpu.frequency.*_mhz`, `cpu.time.*_seconds`, `cpu.time.*_seconds_per_second`, `cpu.context_switches.*`, `cpu.interrupts.*`, `cpu.soft_interrupts.*` · MHz, s, s/s, events ou events/s | `psutil`; escopo do snapshot/guest e sistema; CPU a 250 ms; gauges ou counters/taxas com timestamp do coletor | Candidatas a tendência/estabilidade; somente `cpu.utilization.total_percent` foi escolhida nesta versão | Frequência é reportada pela API e pode ser nominal/indisponível; contadores/categorias são correlacionados à utilização e poderiam contá-la duas vezes. |
| `memory.available_bytes`, `memory.used_bytes`, `memory.page_faults.*`, `memory.major_page_faults.*`, `memory.commit.*` · bytes/events/percent; gauges ou counters | `psutil`/`/proc`; system no guest; memória a 500 ms, committed/PSI a 2 s; janela/fonte preservada | Disponibilidade, faults e committed poderiam indicar pressão; nesta versão são usados `memory.used_percent`, swap e PSI memory, evitando sobreposição | `Committed_AS`/`CommitLimit` é contabilidade de overcommit, não RAM física; faults não equivalem a I/O físico. |
| `network.interface.*` (bytes/s, packets/s, contadores e `speed_mbps`) · device/interface | `psutil` e `/sys/class/net`; ambiente do snapshot, medição device; 250 ms para tráfego, inventário/velocidade reportada em janela lenta | Taxas poderiam indicar atividade, mas as regras usam só `network.aggregate.*` de um alias selecionado | Componentes podem duplicar bridge/veth; `speed_mbps` é velocidade nominal reportada, não tráfego. Loopback só pode alimentar o agregado após seleção explícita; não representa tráfego externo. |
| `gpu.memory_utilization_percent`, `gpu.vram.used_bytes`, `gpu.temperature_celsius`, `gpu.clock.*_mhz`, `gpu.power_watts` · percent/bytes/°C/MHz/W | NVML; guest e medição por dispositivo; 500 ms; valores individuais do device | Utilização GPU é elegível quando disponível; VRAM/temperatura/clock/potência permanecem sem regra nesta fase | Medidas por dispositivo; correlacionam-se com utilização e não se somam ao nível de sistema. Sem GPU positiva validada neste WSL2. Watts de GPU não representam energia/potência total do computador. |
| `sensor.fan_rpm`, limites de temperatura e `battery.*` · RPM/°C/percent/seconds/boolean | APIs `psutil`; escopo reportado pelo OS/dispositivo; sensores 2 s, bateria 5 s | Temperatura atual é candidata limitada a brilho/dinâmica; fan e bateria não têm regra musical | A lista de sensores pode não expor origem física consistente; estado de bateria é discreto, não carga musical. Nenhuma leitura positiva validada neste guest. |
| `process.*` · percent de um núcleo/bytes/threads/seconds; `sampler.collector.*` · seconds/counts | `psutil.Process(current)` e relógio do sampler; medição `process`/coletor; processo 1 s, diagnósticos próprios | Exclusivamente diagnóstico de overhead; não elegíveis como input musical | Alto risco de realimentação: sampler, scheduler, compositor e futuro sintetizador afetam essas leituras. CPU global continua incluindo o app; não é subtraída. |
| `perf.thread.*` · cycles/instructions/events/ns; `system.*`, `cpu.*_count`, `gpu.device_count`, DIMM/VRAM total · contadores/inventário | `perf_event_open` opt-in por thread/1 s; inventário do guest na inicialização; escopo thread ou sistema/device | Restritos a diagnóstico; inventário estático não representa atividade | `perf.thread.*` mede exclusivamente o worker coletor, não sistema/compositor; modelo/vendor/contagem não viram atividade. |
| energia física total e largura de banda DRAM · W/J ou bytes/s | Não há provedor de energia total ou controlador DRAM validado neste ambiente; powercap/hwmon não expostos | Não elegíveis; `Energy` no contrato é intenção musical normalizada, não energia elétrica | Não estimamos watts, joules ou largura de banda com CPU, temperatura, frequência nominal ou RAM ocupada. |

Os nomes sem correspondência a regra são inelegíveis mesmo quando `AVAILABLE`. O diagnóstico identifica prefixos internos conhecidos (processo próprio, PMU da thread, inventário e componentes de interface); uma capability indisponível não cria um valor zero nem uma linha musical.

## Composição de dimensões

Dimensões têm faixa `0–1`, unidade `normalized_0_to_1`, estado, qualidade/confiança, janela, instante da última medição, fontes, transformações, pesos e contribuições por métrica. `energy` e `tension` são as únicas dimensões aplicadas ao `ComposerEngine` nesta fase. As outras dez são diagnóstico, não controlam notas, progressões, densidade de eventos ou instrumentos.

| Dimensão | Regras e pesos padrão por fonte/grupo | Leitura musical proposta |
|---|---|---|
| `energy` | CPU 0,65; GPU média 0,35 | utilização CPU com tendência assinada em conjunto, e utilização GPU |
| `tension` | CPU 0,4; memória ocupada 0,3; GPU 0,3; pressão/paging agrupados 0,15 | carga e contenção do guest; pesos renormalizados entre grupos presentes |
| `rhythmic_density` | CPU 0,35; leitura e escrita de armazenamento 0,30 cada | utilização/tendência de CPU e I/O como hipótese de densidade |
| `melodic_activity` | rede enviada 0,5; recebida 0,5 | taxa agregada de bytes como intensidade de movimento |
| `harmonic_complexity` | pressão de memória 0,45; swap-in/out 0,45 cada, agrupados como pressão/paging | contenção de memória como hipótese de complexidade |
| `texture_density` | RAM usada 0,70; GPU 0,30 | ocupação e renderização como textura |
| `brightness` | GPU 0,30; temperatura de sensor 0,20 | hipótese dependente de hardware e escala |
| `dynamics` | CPU 0,55; temperatura de sensor 0,20 | utilização/tendência de CPU e temperatura opcional como dinâmica |
| `syncopation` | escrita em disco 0,45; fila média 0,55 | I/O e fila como hipótese de deslocamento |
| `stability` | inverso da pressão PSI CPU/memória, mesma família de pressão | menos contenção implica maior estabilidade |
| `novelty` | rede enviada/recebida, 0,35 cada | atividade de rede como hipótese de novidade, sem inspeção de conteúdo |
| `transition_pressure` | magnitude da tendência de CPU por 20 pontos percentuais/s | mudança rápida como pressão de transição |

Para uma dimensão e uma família de fontes presentes, o valor é a média ponderada dos sinais normalizados. Valores multi-dispositivo são primeiro promediados dentro da família. Depois os pesos disponíveis são renormalizados; estados ausentes não entram como zero. Em Energy, Rhythmic density e Dynamics, a contribuição da CPU combina `clamp(utilização_percent/100 + tendência_p.p._por_s/CPU_TREND_SCALE)`; o valor é limitado a 0–1 antes do peso. `transition_pressure` usa separadamente `clamp(abs(tendência_p.p._por_s)/20)`. Tendência zero mantém o sinal no nível atual; valor atual zero só gera contribuição adicional quando uma subida foi realmente observada. Tensão mantém os pesos tradicionais CPU/RAM/GPU e agrega PSI/swap numa única família para reduzir dupla contagem correlacionada. Com só CPU disponível, por exemplo, o peso restante é renormalizado para CPU. Pressão/paging ausente não cria atividade.

O `ComposerEngine` converte `tension` para a escala legada 0–100 e mantém os limites de estado/seção existentes. Energia participa dos limiares de atividade; tensão mantém as decisões de seção. Se tensão estiver indisponível e energia disponível, energia pode determinar atividade, mas a tensão armazenada permanece preservada. Se ambas estiverem ausentes, nenhum controle é atualizado. O snapshot musical expõe as dimensões aplicadas e o estado de degradação.

## Estados e perda de fonte

- Uma amostra só é ingerida uma vez por identidade `(métrica, device_id, fonte, timestamp_monotonic, timestamp_utc)`. Um snapshot sucessivo pode repetir a mesma amostra; essa repetição não amplia histórico.
- Uma entrada válida nova com zero continua disponível. `RATE` conserva o valor por segundo do coletor. `COUNTER` requer baseline e usa `(C₂−C₁)/(t₂−t₁)`; reset ou instante não crescente restabelece baseline e não produz valor musical.
- `STALE`, `UNAVAILABLE`, `ERROR`, `PERMISSION_DENIED`, `UNSUPPORTED` e `WARMING_UP` não atualizam o histórico nem geram atividade.
- Se uma dimensão perde todas as fontes, seu valor anterior fica `STALE` e é atenuado linearmente desde a última medição pelo prazo `stale_hold_seconds`. O compositor só aplica `AVAILABLE`; portanto valor preservado nunca é anunciado como nova medição.
- Se algumas fontes permanecem, a dimensão é recalculada e renormaliza os pesos disponíveis. Rejeições e `degraded` indicam perda/incompatibilidade de fonte que já havia sido aceita. A primeira indisponibilidade opcional de uma GPU sem histórico não degrada CPU/RAM.

## Configuração

Todas as variáveis são lidas por `AppConfig.from_env`; os valores também podem ser definidos por `MusicalMappingConfig`.

| Variável | Padrão | Limite ou uso |
|---|---:|---|
| `PC_MUSIC_MAPPING_ENABLED` | `true` | Desativa o mapeador e permite fallback legado. |
| `PC_MUSIC_MAPPING_UPDATE_INTERVAL` | 0,25 s | 0,05–60 s; worker independente. |
| `PC_MUSIC_MAPPING_IMMEDIATE_HORIZON` | 0,5 s | 0,25–1 s. |
| `PC_MUSIC_MAPPING_SHORT_HORIZON` | 5 s | 2–10 s; horizonte principal das regras. |
| `PC_MUSIC_MAPPING_MEDIUM_HORIZON` | 30 s | 15–60 s. |
| `PC_MUSIC_MAPPING_LONG_HORIZON` | 180 s | 60–300 s. |
| `PC_MUSIC_MAPPING_HISTORY_SECONDS` | 300 s | 1–3600 s e deve cobrir o horizonte longo. |
| `PC_MUSIC_MAPPING_HISTORY_CAPACITY` | 2048 | 2–100.000 pontos por série. |
| `PC_MUSIC_MAPPING_MAXIMUM_METRIC_SERIES` | 256 | 1–100.000 séries; limita troca de dispositivos. |
| `PC_MUSIC_MAPPING_MAXIMUM_SAMPLE_AGE` | 10 s | 0,1–3600 s; o prazo da amostra ainda pode ser menor. |
| `PC_MUSIC_MAPPING_NETWORK_INTERFACE` | vazio | Seleção explícita do agregado; também configura o coletor. |
| `PC_MUSIC_MAPPING_STORAGE_DEVICE` | vazio | Limita as métricas de disco ao dispositivo indicado. |
| `PC_MUSIC_MAPPING_CPU_WEIGHT`, `MEMORY_WEIGHT`, `GPU_WEIGHT`, `PRESSURE_WEIGHT` | 0,4 / 0,3 / 0,3 / 0,15 | Pesos não negativos, renormalizados por disponibilidade. |
| `PC_MUSIC_MAPPING_DIMENSION_WEIGHTS` | vazio | JSON com override de pesos por chave `"dimensão:nome_da_métrica"`, limitado a pares de regras declaradas. |
| `PC_MUSIC_MAPPING_DIMENSION_DIRECTIONS` | vazio | JSON com direção `1` direta ou `-1` inversa para pares dimensão/métrica declarados. |
| `PC_MUSIC_MAPPING_CPU_TREND_SCALE` | 100 pontos percentuais/s | Escala positiva 1–1000 p.p./s usada no termo de tendência para Energy, Rhythmic density e Dynamics. |
| `PC_MUSIC_MAPPING_NETWORK_RATE_SCALE` | 10.000.000 bytes/s | Referência logarítmica de rede. |
| `PC_MUSIC_MAPPING_STORAGE_RATE_SCALE` | 50.000.000 bytes/s | Referência logarítmica de disco e paging. |
| `PC_MUSIC_MAPPING_STORAGE_QUEUE_SCALE` | 4 requests | Referência linear de fila. |
| `PC_MUSIC_MAPPING_DEADZONE` | 0,015 | Ignora normalizados iguais/abaixo do limite. |
| `PC_MUSIC_MAPPING_HYSTERESIS` | 0,02 | Faixa para reter o alvo anterior. |
| `PC_MUSIC_MAPPING_DWELL_SECONDS` | 0,5 s | Tempo mínimo de alvo antes da mudança. |
| `PC_MUSIC_MAPPING_SMOOTHING_SECONDS` / `RECOVERY_SECONDS` | 2 / 4 s | EMA temporal de ataque e recuperação. |
| `PC_MUSIC_MAPPING_SLEW_PER_SECOND` | 0,25 | Limite de variação normalizada por segundo. |
| `PC_MUSIC_MAPPING_STALE_HOLD_SECONDS` | 5 s | Prazo de atenuação para dimensão sem fonte. |
| `PC_MUSIC_MAPPING_NORMALIZER_ADAPTATION_SECONDS` | 60 s | Adaptação lenta do teto robusto de taxas. |
| `PC_MUSIC_MAPPING_OUTLIER_CAP` | 0,2 | Teto provisório de amostra log-rate isolada detectada após aquecimento. |

## API, dashboard e diagnóstico

`GET /api/stats` preserva `initialized`, `telemetry`, `music` e os campos existentes. Acrescenta `musical_mapping` com `MappingSnapshot`, dimensões, features por horizonte, sinais normalizados, ceiling adaptativo, timestamps/janelas, contribuições, rejeições, duplicatas, aceites totais/por atualização e degradação. `MetricFeature.unit` identifica o valor bruto da fonte; `signal_unit` identifica o sinal derivado (por exemplo, contador em bytes convertido para bytes/s). `NormalizedSignal.input_unit` é a unidade física/derivada de entrada e `unit` é sempre `normalized_0_to_1`; contribuições declaram unidade de entrada e de saída normalizada. As rejeições de série são limitadas a 512 itens por snapshot. Métricas sem regra declarada são inelegíveis; razões explícitas aparecem para feedback do processo/perf, inventário, interfaces componentes e incompatibilidades de candidatas. A rota só serializa snapshots: não coleta nem mapeia durante a requisição.

O dashboard distingue as métricas medidas na seção de telemetria, sinais derivados e dimensões musicais; identifica status/confiança/fonte/janela e informa se cada dimensão está habilitada para o motor selecionado. Elegibilidade efetiva no plano aparece no snapshot musical. Nenhum valor decorativo representa atividade física.

```bash
./.venv/bin/python -m hardware_pulse.diagnostics --duration 5
./.venv/bin/python -m hardware_pulse.diagnostics --duration 5 --advanced
./.venv/bin/python -m hardware_pulse.diagnostics --duration 10 --network-interface eth0 --storage-device sdd
```

O diagnóstico usa o `TelemetrySampler` e o `MusicalTelemetryMapper` reais por vários ciclos, sem criar compositor, backend de áudio, FluidSynth, Pedalboard ou SoundFont. Publica o contrato de regras, capabilities, features, normalizadores, dimensões e rejeições. `--advanced` só tenta a fonte perf opt-in, sem elevar privilégios. `--network-interface` seleciona explicitamente um alias; sem a opção, loopback é rejeitado.

## Limites desta fase

Os nomes e pesos são hipóteses, não afirmações de que CPU, tráfego ou I/O tenham uma relação musical causal. Não houve avaliação de qualidade perceptiva ou playback. Neste ambiente WSL2, PSI/diskstats estão disponíveis; o inventário GPU no guest não demonstrou dispositivo compatível com NVML; sensor positivo e rede externa não foram validados. `perf.thread.*`, processo próprio, bandwidth física e atividade do host permanecem excluídos. Windows nativo, PDH/ETW, controladores AMD/Intel, energia e drivers não são implementados por esta fase.

## Cache incremental da Fase 5.1

Cada série mantém features exatas por horizonte. Por padrão, imediato recalcula a cada 0,25 s, curto a cada 0,5 s, médio a cada 1 s e longo a cada 5 s. Os quatro intervalos são configuráveis por variáveis `PC_MUSIC_MAPPING_*_FEATURE_INTERVAL`; a cadência do worker continua controlada separadamente por `PC_MUSIC_MAPPING_UPDATE_INTERVAL`.

Uma amostra nova atualiza seu valor atual e a normalização. Percentis, mediana, MAD, tendência, variância e demais estatísticas de cada horizonte só são recalculados quando esse horizonte vence. Snapshot repetido reutiliza o feature inteiro sem inserir amostra. Se durações diferentes configuradas colidirem na mesma janela efetiva, compartilham o cálculo exato no intervalo mais rápido do grupo.

`MappingSnapshot` expõe os contadores de features, horizontes e agregações recalculados/reutilizados. Cada feature registra a amostra mais recente e, em separado, a última amostra considerada pelas estatísticas, o instante de cálculo e a idade do cache. `reused=true` marca estatística reutilizada; a confiança ainda é recalculada por frescor.

A agregação de uma dimensão é reutilizada enquanto a impressão digital das fontes, valores, normalizações e tendências de que depende permanecer igual. Isso não interrompe a atualização de suavização, dwell, histerese, slew, degradação ou atenuação de fontes perdidas. Eviction, expiração e mudança de escopo limpam o cache associado à série. Os resultados de perfil, testes e limites estão em [mapping-performance.md](mapping-performance.md).
