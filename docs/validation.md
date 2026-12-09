# Validação da Fase 1

**Data:** 2026-12-05

**Ambiente:** Ubuntu 24.04.3 em WSL2, x86-64, CPython 3.12.3.

## Escopo executado

- Configuração padrão e validação de valores, caminhos relativos independentes do CWD e mensagens para SoundFont inválido.
- Imports headless de áudio/telemetria sem importar FluidSynth, Pedalboard ou NVML.
- Tratamento de binding de áudio e NVML ausentes por dependência opcional.
- Seleção de registro de diretório DLL apenas em Windows, testada sem chamar bibliotecas nativas.
- Configuração default da API em `127.0.0.1`.
- Compatibilidade dos wrappers legados de import e da inicialização antiga da API com dois argumentos.

## Comandos e resultados

```bash
UV_CACHE_DIR=/tmp/pcmusic-uv-cache /tmp/uv-install/bin/uv sync --locked
.venv/bin/pytest -q
.venv/bin/ruff check .
UV_CACHE_DIR=/tmp/pcmusic-uv-cache /tmp/uv-install/bin/uv lock --check
git diff --check
```

Resultados observados nesta revisão:

- `uv sync --locked`: **aprovado**; resolução travada consistente, 22 pacotes conferidos no ambiente.
- `uv lock --check`: **aprovado**; 27 pacotes na resolução.
- `.venv/bin/pytest -q`: **aprovado**, 17 testes.
- `.venv/bin/ruff check .`: **aprovado**, sem violações.
- `git diff --check`: **aprovado**, sem erros de whitespace.
- Pytest mostrou um `DeprecationWarning` transitivo do módulo `opentelemetry._logs` importado pelo FastAPI instalado; não falhou teste.

## Critérios de aceite da Fase 1

| Critério | Estado | Evidência/limite |
|---|---|---|
| Instalação limpa documentada e reproduzível | **Atendido neste host** | `pyproject.toml`, `uv.lock`, instruções de setup e sincronização com lock aprovada em Python 3.12.3/WSL2. Windows nativo ainda não validado. |
| Configuração e falhas com mensagens claras | **Atendido** | Testes para limites/valores inválidos, caminhos e SoundFont ausente; imports opcionais produzem erros explicativos. |
| Nenhuma DLL desconhecida executada | **Atendido** | Nenhum binário foi executado; imports nativos permanecem sob inicialização explícita e condicionados a instalação/caminhos do usuário. |
| Organização gradual e caminhos independentes do CWD | **Atendido** | Pacote `src/hardware_pulse`, assets incluídos no pacote, wrappers de compatibilidade e teste de caminho relativo. |
| Interfaces entre coleta, composição e áudio | **Atendido** | `TelemetryCollector`, `CompositionEngine` e `AudioBackend` em `contracts.py` definem contratos estruturais; aplicação e API dependem deles sem exigir herança. |
| Seleção de DLL e SoundFont | **Parcialmente atendido** | Ordem de registro DLL e configuração de caminho foram inspecionadas/testadas isoladamente; caminho completo não foi validado em Windows. SoundFont exige arquivo configurado, sem asset não verificado embutido. |
| Compatibilidade de plataforma | **Parcialmente atendido** | Python 3.12.3 no WSL2 validado para pacote/testes. Windows, FluidSynth nativo, áudio e NVML reais seguem sem validação. |

Esta entrega conclui a fundação autorizada sem iniciar a Fase 2. As falhas musicais, o relógio e as durações de nota identificados no baseline permanecem para sua fase própria.

Os testes não usam telemetria real ou simulada como demonstração de execução normal. Fixtures locais limitam-se a caminhos temporários e módulos opcionais falsificados para validar tratamento de ausência. Nenhum teste abre dispositivo de áudio, inicia NVML ou carrega DLL/FluidSynth. O teste da API valida configuração loopback e compatibilidade da fábrica; não abre socket nem comprova firewall/rede.

## Ambiente validado e limites

Ambiente da sessão: Ubuntu 24.04.3 em WSL2, x86-64, Python 3.12.3. O manifesto declara apenas Python 3.12. As versões de upstream consultadas declaram suporte a Python 3.12, mas isso não valida Windows nativo, GPU NVIDIA, dispositivos de áudio ou compatibilidade de drivers.

A camada nativa FluidSynth não foi executada. Os binários legados do repositório não tiveram sua origem autenticada e não fazem parte da configuração automática. Não há SoundFont com licença confirmada no repositório. Assim, não há validação de playback, latência, CPU/RAM do aplicativo, jitter ou encerramento do driver em hardware real. A sincronização e os testes validam instalação do pacote Python no Python 3.12.3 deste WSL2, não uma instalação limpa de Windows nativo.

## Pendências mantidas da Fase 0

As medições dinâmicas de consumo do processo, tempo de coleta, jitter e erros do app continuam pendentes. Nenhum resultado headless desta fase as substitui. A compatibilidade completa com Windows nativo e áudio real também segue pendente de execução nesse host.

---

## Fase 2 — estabilização do motor existente

**Data:** 2026-12-05

**Ambiente:** o mesmo ambiente descrito acima: Ubuntu 24.04.3 em WSL2, x86-64, CPython 3.12.3. FluidSynth, SoundFont, dispositivo de áudio e NVML não foram inicializados.

### Validações executadas

```bash
UV_CACHE_DIR=/tmp/pcmusic-uv-cache /tmp/uv-install/bin/uv sync --locked
UV_CACHE_DIR=/tmp/pcmusic-uv-cache /tmp/uv-install/bin/uv lock --check
UV_CACHE_DIR=/tmp/pcmusic-uv-cache /tmp/uv-install/bin/uv run pytest -q
UV_CACHE_DIR=/tmp/pcmusic-uv-cache /tmp/uv-install/bin/uv run ruff check .
git diff --check
```

- `uv sync --locked`: aprovado; 27 pacotes resolvidos, 22 conferidos no ambiente.
- `uv lock --check`: aprovado; 27 pacotes na resolução travada.
- `uv run pytest -q`: **85 passed**, sem skips quando executado fora da restrição de socket do sandbox. O teste de servidor cria conexão somente em loopback e encerra sem thread órfã. Dentro do sandbox padrão, o mesmo teste é pulado porque `socket()` recebe `Operation not permitted`; o teste isolado e a suite completa foram então executados com a permissão de execução local.
- `uv run ruff check .`: aprovado, sem violações.
- `git diff --check`: aprovado, sem erros de whitespace.
- Pytest continua exibindo um `DeprecationWarning` transitivo de `opentelemetry._logs` importado pelo FastAPI instalado.

Os 17 testes preexistentes foram preservados. A suite total aumentou para 85 testes aprovados.

### Precisão lógica e medição monotônica

Os testes de relógio manual verificam note-on/off, ordenação de simultâneos, retrigger no mesmo canal/pitch, cancelamento, mudança de BPM, política de eventos vencidos, pausa/retomada e liberação no shutdown. O teste de deriva percorre 256 passos (16 compassos/64 beats virtuais a 80 BPM) com 50 ms simulados de atraso de produção por passo e confirma que o deadline absoluto seguinte não acumula esse atraso. Esse é um resultado determinístico de lógica, não uma medida do relógio real.

Uma execução separada de 60 segundos usou `time.monotonic()` real no scheduler e um sink sem áudio para que nenhuma biblioteca nativa ou dispositivo fosse aberto. Seed do compositor: 2026; BPM: 80; não houve callback de telemetria ou carga artificial. Observado:

| Medida | Resultado observado |
|---|---:|
| Tempo de parede da execução | 60,099147 s |
| Passos agendados / pulados | 321 / 0 |
| Note-ons / note-offs enviados ao sink | 146 / 146 |
| Note-ons atrasados descartados | 0 |
| Amostras de atraso de despacho | 146 |
| p95 / máximo de atraso de despacho | 0,000477029 s / 0,001681754 s |
| Notas ativas após shutdown / falha do scheduler | 0 / nenhuma |

Esses valores medem apenas despacho Python neste WSL2 com sink sem áudio e carga leve. Não medem CPU/RAM do aplicativo, custo de coleta, latência audível, jitter de driver, desempenho no Windows ou comportamento sob carga. Não são uma garantia de tempo real.

### Alterações validadas e critérios da Fase 2

| Critério | Estado | Evidência e limite |
|---|---|---|
| Progressões e voicings existentes coerentes | **Atendido estruturalmente** | Testes percorrem as quatro progressões e todos os acordes; Ebdim7 corrigido para Eb–Gb–A–C. A7alt usa b9/#5; C7alt usa b9/#9. Validação auditiva continua pendente. |
| Estado inicial, primeiro acorde, contadores e seed | **Atendido** | Cmaj9 e passo 0 disponíveis antes da primeira iteração; passos emitidos, pulados e processados separados; beats, compassos e ciclo derivam da posição processada; seeds repetíveis em testes. |
| Eventos musicais tipados e com limites | **Atendido** | `MusicalEvent` valida instrumentos/canais fixos, pitch 0–127, velocity 1–127, início finito não negativo e duração até 64 beats. |
| Deadlines monotônicos, BPM, duração e atraso | **Atendido logicamente** | Relógio injetável, note-on/off independente, simultâneos, mudança de tempo, fila limitada, pausa, cancelamento e política de atraso cobertos por testes; timing real headless medido acima. Não é hard real-time. |
| Retrigger, notas sobrepostas e liberação | **Atendido para o modelo MIDI atual** | Dono por canal/pitch, retrigger fecha a nota anterior, cancelamento fecha ativa, shutdown libera notas e envia CC 123. MIDI não distingue vozes simultâneas do mesmo pitch/canal; nessa colisão o retrigger encerra a anterior. |
| Ciclo de vida, API e segurança do dashboard | **Atendido em teste headless** | Exceção/interrupção/shutdown idempotente, threads sem órfãos no teste local loopback, snapshot musical único, erro 503 e atualização DOM sem `innerHTML`. Nenhum backend nativo foi aberto. |
| Sessão contínua de 30 min no host com áudio | **Pendente/bloqueado pelo ambiente** | Não existe SoundFont com licença/origem confirmada e FluidSynth/dispositivo de áudio nativos não foram validados; não executar binários antigos não verificados. A sessão headless de 60 s não substitui esse aceite. |
| Windows, áudio real, jitter de dispositivo e consumo sob carga | **Pendente** | Exige Windows nativo, dependências/banco de som verificados e reprodução real. Não foram inventadas métricas. |

Nenhum binário antigo, DLL, SoundFont ou dado de telemetria simulado foi executado/apresentado como sinal real. O sink vazio foi usado exclusivamente para cronometrar o scheduler headless; não representa um backend instalado nem reprodução.

---

## Fase 3 — motor de telemetria real

**Data:** 2026-12-05

**Ambiente:** Ubuntu 24.04.3 em WSL2, kernel `6.6.87.2-microsoft-standard-WSL2`, x86-64, CPython 3.12.3. Escopo identificado: `wsl_guest`; não containerizado.

### Validação e testes

Foram executados os coletores disponíveis no host, uma coleta contínua de 615,085 s (10,0 s somente sampler e 605,085 s com sampler, compositor e scheduler headless), e as verificações:

```bash
UV_CACHE_DIR=/tmp/pcmusic-uv-cache /tmp/uv-install/bin/uv sync --locked
UV_CACHE_DIR=/tmp/pcmusic-uv-cache /tmp/uv-install/bin/uv lock --check
UV_CACHE_DIR=/tmp/pcmusic-uv-cache /tmp/uv-install/bin/uv run pytest -q
UV_CACHE_DIR=/tmp/pcmusic-uv-cache /tmp/uv-install/bin/uv run ruff check .
git diff --check
```

- `uv sync --locked`: aprovado; 27 pacotes resolvidos, 22 conferidos no ambiente. Nenhuma dependência ou lockfile foi alterado.
- `uv lock --check`, Ruff e `git diff --check`: aprovados.
- Pytest: **131 passed, 1 skipped**. O teste que abre socket local foi ignorado porque o sandbox retorna `Operation not permitted`; a API foi validada por chamadas in-process. Houve um `DeprecationWarning` transitivo do `opentelemetry._logs` importado pelo FastAPI instalado.
- Os testes usam relógios controlados e provedores sintéticos apenas como fixtures; a sessão abaixo usou as APIs reais de telemetria do sistema.

### Sessão real de sampler e scheduler

O scheduler usou um backend silencioso sem áudio. Não foram carregados FluidSynth, Pedalboard, NVML ou dispositivos nativos. Não houve carga artificial. O observador leu snapshots publicados; duração e atraso são amostras do sampler, não latência de hardware.

| Coletor | Amostras / Hz efetivo | Duração média / p95 / máx. (ms) | Atraso médio / p95 / máx. (ms) | Falhas / deadlines perdidos |
|---|---:|---:|---:|---:|
| CPU | 2461 / 4,001 | 5,050 / 7,514 / 37,256 | 0,134 / 0,185 / 4,127 | 0 / 0 |
| Memória e swap | 1231 / 2,001 | 3,440 / 5,069 / 35,037 | 0,216 / 0,334 / 2,297 | 0 / 0 |
| Rede | 2461 / 4,001 | 1,561 / 3,718 / 32,644 | 0,262 / 0,613 / 4,144 | 0 / 0 |
| I/O de armazenamento | 2461 / 4,001 | 1,804 / 3,049 / 31,591 | 0,346 / 0,809 / 2,566 | 0 / 0 |
| GPU/NVML opcional | 1231 / 2,001 | 0,056 / 0,086 / 0,205 | 0,599 / 1,744 / 31,720 | 0 / 0 |
| Processo | 616 / 1,001 | 1,651 / 3,260 / 6,345 | 0,886 / 1,733 / 30,727 | 0 / 0 |
| Sensores | 308 / 0,501 | 1,924 / 3,210 / 8,030 | 0,867 / 1,857 / 28,604 | 0 / 0 |
| Bateria | 124 / 0,202 | 0,440 / 1,127 / 2,175 | 0,586 / 1,084 / 28,072 | 0 / 0 |
| Capacidade dos volumes | 21 / 0,034 | 1,397 / 2,221 / 7,082 | 0,153 / 0,407 / 0,985 | 0 / 0 |
| Inventário de RAM | 1, inicialização | 0,021 / 0,021 / 0,021 | <0,001 / <0,001 / <0,001 | 0 / 0 |
| Sistema/ambiente | 1, inicialização | 0,045 / 0,045 / 0,045 | <0,001 / <0,001 / <0,001 | 0 / 0 |

As frequências são contagem dividida pelos 615,085 s totais; inventários de inicialização não representam taxa periódica. Para todas as categorias, o observador capturou todas as amostras de duração disponíveis. Uma execução de coletor pode cruzar o limite entre snapshots, por isso a publicação é consistente, mas métricas mantêm seus timestamps próprios.

| Medida integrada | Resultado observado |
|---|---:|
| CPU global média durante 10 s de sampler sem compositor/scheduler | 1,338% (40 amostras) |
| CPU global média / máxima durante integração | 1,568% / 42,5% (2420 amostras) |
| CPU do processo, média / máxima, percentagem de um núcleo | 4,180% / 7,8% (615 amostras) |
| RSS na primeira / última amostra do processo | 17.956.864 / 33.161.216 bytes |
| Crescimento RSS entre essas amostras | 15.204.352 bytes |
| RSS observado pelo SO no início / fim | 17.825.792 / 33.161.216 bytes; crescimento de 15.335.424 bytes |
| Threads do processo na primeira / última amostra | 11 / 13; 13 no snapshot final |
| Maior idade / idade final do snapshot publicado | 0,2783 s / 0,0785 s |
| Snapshot / métricas no fim | id 10916 / 388 |

A maior idade de métrica, 615,077 s, corresponde a valores de inventário consultados uma vez na inicialização; esses dados têm janela de expiração configurada de 3600 s e não indicam que o snapshot estivesse velho. A medida de frescor do snapshot publicado ficou abaixo de 0,279 s durante a sessão. O crescimento de RSS é o observado durante essa sessão única, não prova de vazamento ou estabilização de longo prazo. A contagem de threads inclui os workers do sampler e as threads auxiliares do benchmark (observador e sequenciador).

### Scheduler headless integrado

Em 605,085 s com callbacks do compositor lendo snapshots reais, a execução programou **3227 passos e pulou 0**. O sink recebeu 5656 note-ons e 5656 note-offs; houve 0 note-ons descartados por atraso, 0 eventos cancelados, nenhuma nota ativa ao encerrar e nenhuma falha do scheduler. O atraso de despacho foi p95 **0,000984899 s** e máximo **0,014274284 s** em 5656 amostras.

Comparação observacional com a Fase 2: naquela sessão de 60,099 s, sem sampler ou callback de telemetria, o scheduler reportou 321 passos, p95 de 0,000477029 s e máximo de 0,001681754 s em 146 note-ons. A janela integrada é dez vezes maior, processou mais eventos e manteve sampler e compositor ativos; essas condições são diferentes e não permitem atribuir causalidade ao sampler. Ambas são medições de despacho Python com sink sem áudio, não latência audível, jitter de dispositivo ou garantia de tempo real.

### Disponibilidade observada e limites da plataforma

O sampler real reportou `wsl_guest`. Num probe real separado de três segundos, havia 388 métricas: 358 `AVAILABLE`, 28 `UNAVAILABLE` e 2 `PERMISSION_DENIED`. As capabilities foram: CPU, memória, rede, I/O de armazenamento, processo, capacidade de volumes e sistema `AVAILABLE`; GPU/NVML, sensores, bateria e inventário de RAM `UNAVAILABLE`; GPU AMD/Intel `UNSUPPORTED`. O host expôs somente a interface `lo`; o contador de recebimento agregado mediu 0 B/s nessa janela. Isso é zero medido para loopback, não uma leitura da placa física nem prova de ausência de tráfego externo. O coletor marca o agregado como `UNAVAILABLE` quando há zero ou múltiplas interfaces visíveis, preservando métricas por interface em vez de somá-las potencialmente em duplicidade.

Como verificação independente de coerência, foram comparados os valores do snapshot com `/proc/meminfo`, a lista `cpuN` de `/proc/stat` e `/proc/net/dev`, primeiro em repouso e depois durante 10 s do scheduler headless. Nos dois pontos, coincidiram: RAM total **33.340.706.816 bytes**, **16** CPUs lógicas e bytes recebidos/enviados de `lo` **0/0**. Esta checagem valida esses contadores no namespace guest; não valida utilização de CPU contra um monitor visual, inventário físico do Windows ou dispositivos que não estejam expostos no WSL.

GPU NVIDIA/NVML, temperatura/ventoinhas e bateria não forneceram leituras utilizáveis neste guest; nenhum zero foi inferido para essas fontes. AMD/Intel permanecem `UNSUPPORTED` nesta implementação. O estado de interface via `net_if_stats()` pode ter permissão negada, independentemente dos contadores de interface que estejam acessíveis. Sensores, dimensões de RAM por CIM/PowerShell, Windows nativo, outros drivers e áudio real não foram validados. A rede e o armazenamento observados pertencem ao namespace WSL, não descrevem todos os dispositivos físicos do host Windows.

O teste do endpoint em processo confirmou que `/api/stats` lê o snapshot publicado sem chamar coletores, inclusive em requisições repetidas. A validação por servidor HTTP em socket local permanece limitada pela política de sockets deste sandbox.

### Critérios de aceite da Fase 3

| Critério | Estado | Evidência/limite |
|---|---|---|
| Contratos imutáveis, disponibilidade, escopo e JSON finito | **Atendido** | Snapshots/amostras tipados; estados distinguem ausência, erro, permissão, aquecimento e dado velho; testes de serialização e validação. |
| Coletores independentes com intervalos configuráveis e falhas isoladas | **Atendido neste WSL2** | Workers separados e testes de lifecycle; 615 s reais sem exceções ou deadlines perdidos. Compatibilidade não foi afirmada para plataformas não executadas. |
| Coleta de CPU, memória, rede, armazenamento e processo | **Atendido para fontes acessíveis no guest** | Contadores e gauges reais publicados; taxas usam deltas monotônicos. Contadores físicos do host não são expostos pelo guest. |
| GPU, sensores e bateria opcionais sem valores inventados | **Atendido quanto ao tratamento** | Ausência explícita e nenhuma inicialização nativa não verificada; não há dispositivo/fonte utilizável para validar leituras positivas. |
| Agregação de rede sem somar interfaces indiscriminadamente | **Atendido** | Alias seguro apenas para uma interface; indisponível para zero/múltiplas interfaces; testes cobrem lifecycle e o caso múltiplo. |
| Histórico limitado, snapshots consistentes e sem coleta por requisição/passo | **Atendido** | Limites testados; API e compositor consomem snapshots; teste in-process confirma ausência de coleta HTTP. |
| Integração do compositor sem zerar métricas ausentes | **Atendido** | Usa fontes `AVAILABLE`, renormaliza pesos e preserva o estado musical se nenhuma fonte elegível existir. |
| Dashboard com taxas, estados e sem atividade simulada | **Atendido por código e verificações estáticas** | Fontes de rede/disco do servidor, estados visíveis e nenhuma taxa calculada a partir de polling; navegador real não foi aberto neste ambiente. |
| Sessão real ≥10 min e scheduler headless integrado | **Atendido** | 615,085 s de sampler; 605,085 s integrados; resultados acima. Não valida backend/áudio. |
| Testes e verificações de qualidade | **Atendido com ressalva** | 131 passed; um teste de socket ignorado por bloqueio do sandbox; lock, Ruff e whitespace aprovados. |
| Windows nativo, GPU com leituras, áudio real e socket HTTP neste sandbox | **Pendente** | Dependem de ambientes/dispositivos não disponíveis ou permissão de socket; não foram substituídos por simulação. |

No registro original da Fase 3, a implementação ainda não estava commitada e a Fase 4 aguardava aprovação. **Atualização:** após autorização do usuário, a Fase 3 foi registrada em `848fb43` no branch `feat/platform-counters`; a Fase 4 foi autorizada e registrada no mesmo branch, conforme a seção seguinte.

---

## Fase 4 — contadores avançados de hardware

**Data:** 2026-12-05

**Ambiente:** Ubuntu 24.04.3 em WSL2, kernel `6.6.87.2-microsoft-standard-WSL2`, x86-64, CPython 3.12.3. UID 1000, `CapEff=0`, `perf_event_paranoid=2`. CPU reportada pelo guest: AMD Ryzen 7 5700G with Radeon Graphics, família 25/modelo 80/stepping 0. Esses campos são inventário do guest, não verificação do hardware físico.

### Fontes consultadas e provedor implementado

Antes da implementação foram consultadas fontes oficiais do kernel Linux para PSI, `perf_event_open` e estatísticas de I/O; da Microsoft para PDH, nomes de contadores em inglês e permissões de ETW; e de NVIDIA, AMD e Intel para NVML, AMD SMI/ADLX, Intel Level Zero, AMD uProf, Intel PCM e interfaces de energia. URLs e decisões estão em [platform-capabilities.md](platform-capabilities.md).

Nesta fase foram integrados ao sampler `linux_pressure`, `linux_diskstats`, `linux_perf` opt-in, classificação/seleção de interface, latências médias derivadas, inventário guest de CPU/DRM e CLI headless `hardware-pulse-diagnostics`. Sem dependência ou driver novo; `pyproject.toml` registra o entry point. `uv.lock` não foi alterado. O compositor, scheduler, teoria musical e áudio não foram modificados.

### Probes reais

`./.venv/bin/python -m hardware_pulse.diagnostics --duration 5 --advanced --compact` foi executado sem áudio. O JSON real de saída reportou os três provedores Linux como `AVAILABLE`. Entre as leituras observadas estavam PSI CPU `some avg10=0.0%`, `Committed_AS=5.239.808.000 bytes`, profundidade média de fila do guest, `perf.thread.cycles=6.761.333`, `perf.thread.instructions=12.899.022`, `IPC=2,2526`, razão de cache misses `17,1489%` e cobertura do grupo de cycles/instructions de 100%. As razões são derivadas de contadores da thread `linux_perf` na mesma janela, não do processo/computador. PSI totalizou leituras do arquivo do kernel; nenhum valor sintético foi usado. Os números variam entre execuções e documentam somente esse probe de cinco segundos.

O probe real confirma que `/proc/pressure`, `/proc/meminfo`, `/proc/diskstats` e eventos genéricos user-mode `perf_event_open` estão acessíveis no guest. A PMU abrange só a thread worker; `perf_event_paranoid=2` permaneceu inalterado. Não foi executado `perf`, não houve `sudo`, acesso raw a MSR, driver, sessão ETW, alteração de segurança ou stress test. `/sys/class/drm` não mostrou `cardN`; `/dev/dxg` e `/dev/kfd` ausentes; `powercap`/`hwmon` sem entradas. Logo nenhum contador GPU, potência, temperatura, fan ou bandwidth física foi demonstrado.

### Comparação de 60 segundos

As duas execuções usaram APIs reais do sistema, sem carga artificial. “Basic” desabilitou PSI/diskstats/perf avançados; “advanced” habilitou os três. CPU do sistema foi amostrada aproximadamente uma vez por segundo. Duração de coletor foi lida do gauge do sampler por um observador de 1 s, portanto é uma amostra parcial dessas durações, não todas as chamadas; a frequência vem da contagem completa do sampler.

| Observação | Básica, 60,018 s | Avançada, 60,024 s |
|---|---:|---:|
| CPU do sistema média / p95 observado / máxima | 1,46% / 4,4% / 10,0% | 1,518% / 5,4% / 13,0% |
| RSS inicial / pico / final | 20.185.088 / 37.748.736 / 37.748.736 bytes | 20.054.016 / 37.224.448 / 37.224.448 bytes |
| Threads observadas inicial / máximo / final | 12 / 12 / 10 | 13 / 13 / 13 |
| Workers do sampler ativos antes do shutdown | 9 | 12 |
| Índice de métricas / limite | 484 / 4096 | 583 / 4096 |
| Histórico / limite | 600 / 600 snapshots | 600 / 600 snapshots |
| Frequência CPU / memória / rede / storage I/O | 4,015 / 2,016 / 4,015 / 4,015 Hz | 4,015 / 2,016 / 4,015 / 4,015 Hz |
| Frequência PSI / diskstats / perf | desabilitados; uma publicação de estado | 0,516 / 1,016 / 1,016 Hz |
| Falhas / deadlines perdidos de todos os coletores | 0 / 0 | 0 / 0 |
| Snapshot mais velho durante amostragem do observador | 0,246 s | 0,248 s |

Nas durações amostradas pelo observador, CPU teve média/p95/máximo de 6,79/8,24/9,75 ms na execução básica (59 leituras observadas) e 7,88/11,80/17,50 ms na avançada (59); PSI avançada teve 1,48/6,10/7,98 ms (30 leituras), diskstats 0,80/1,25/2,19 ms (55) e perf 0,187/0,290/0,456 ms (55). Foram publicados respectivamente 241, 121, 241 e 241 samples de CPU/memória/rede/storage nas duas execuções; PSI/diskstats/perf publicaram 31/61/61 samples na execução avançada. As durações acima são as capturadas pelo observador de 1 s e incluem intervalo representativo parcial.

O RSS subiu de cerca de 20 MB para um pico de 37,7 MB na execução básica e 37,2 MB na avançada durante o primeiro minuto. Isso é uma observação curta; não é prova de vazamento ou de estabilidade de longo prazo. O estado medido atingiu os limites configurados de histórico (600) e permaneceu abaixo do limite de chaves métricas (4096).

### Sessão integrada prolongada

O perfil `integrated` durou **1.800,120 s** com os três provedores avançados habilitados, `ComposerEngine`, `CompositionSequencer` e `MusicalScheduler` ativos. A fonte de telemetria foi o sistema real no escopo `wsl_guest`; não houve stress test nem áudio inicializado. O sink de notas não produz som; serviu somente para observar despacho do scheduler. Os dados foram gravados em `/tmp/pcmusic-fase4-integrated-30m.json`.

| Observação | Resultado |
|---|---:|
| CPU visível ao guest, média / p95 / máximo | 1,583% / 4,9% / 15,7% |
| CPU do processo em um núcleo, média / p95 / máximo | 4,370% / 6,0% / 9,5% (1.645 amostras distintas do coletor) |
| RSS inicial | 20.316.160 bytes |
| RSS no ponto de 300 s | 38.141.952 bytes |
| RSS máximo e final | 39.845.888 bytes, pico em 1.688 s |
| RSS médio nos últimos 300 s | 39.726.176 bytes |
| Threads do processo, inicial / máximo / final observado | 15 / 15 / 15 |
| Histórico / capacidade; chaves de métrica / limite | 600 / 600; 583 / 4096 |
| Idade do snapshot, média / p95 / máxima | 19,4 / 37,9 / 247,4 ms |
| Falhas / deadlines perdidos entre todos os 14 coletores | 0 / 0 |
| Frequência CPU / RAM / rede / storage I/O / GPU | 4 / 2 / 4 / 4 / 2 Hz |
| Frequência PSI / diskstats / perf | 0,5 / 1 / 1 Hz |
| Frequência processo / sensores / bateria / capacidade de disco | 1 / 0,5 / 0,2 / 0,033 Hz |
| Passos musicais agendados / pulados | 9.601 / 0 |
| Note-on/off despachados / descartados por atraso | 16.900 / 0 |
| Atraso de despacho do scheduler, p95 / máximo | 1,339 / 36,615 ms |

O observador de 1 s recolheu amostras de duração dos workers, não todas as chamadas. Nas amostras observadas: CPU 9,11/17,03/44,13 ms (média/p95/máximo, 1.799 leituras); memória 5,91/13,85/63,68 ms (1.800); rede 5,93/14,38/67,59 ms (1.800); storage I/O 4,01/12,12/62,81 ms (1.800); PSI 3,27/8,78/37,08 ms (900); diskstats 1,36/4,10/31,13 ms (1.654); perf 0,382/1,076/31,12 ms (1.659). A frequência foi calculada das contagens completas, excluindo a publicação inicial, divididas pela duração. Frequências e CPU são as visíveis ao guest.

O RSS subiu cerca de 17,8 MB até o ponto de cinco minutos; o máximo de toda a sessão ficou cerca de 1,7 MB acima desse checkpoint. A média do último intervalo de cinco minutos ficou cerca de 120 kB abaixo do máximo global. Junto do histórico limitado a 600 snapshots, 583 chaves abaixo do limite de 4096 e contagem de threads sem crescimento, isso não mostra crescimento ilimitado nesta sessão. Não é prova contra vazamento de longo prazo: há somente um checkpoint intermediário de RSS. Uma verificação curta separada iniciou e encerrou o sampler e confirmou zero workers restantes após shutdown.

A métrica mais antiga no observador foi `memory.dimm_count`, com 1.799 s, mas seu estado era `UNAVAILABLE` e o valor era `null`; não representa dado antigo apresentado como medição disponível. Inventário estático disponível possui prazo explícito de expiração de 10.800 s; `TelemetrySampler.get_snapshot()` muda `AVAILABLE` para `STALE` após esse limite, e o compositor F3 só consome fontes `AVAILABLE`. Métricas rápidas usam prazos derivados de seus intervalos. A validade de um inventário parado além do prazo ainda precisa ser reavaliada em sessão superior a três horas.

O impacto musical foi observado somente no scheduler com sink sem áudio: p95 de despacho 1,339 ms, máximo 36,615 ms, zero passos pulados e zero note-ons descartados. Isso não mede latência de dispositivo/backend de áudio e não valida reprodução musical real.

### Testes e verificações da Fase 4

Os testes adicionados cobrem parser PSI/meminfo, CPU `full` unsupported, memória comprometida, diskstats warmup/reset/fórmula/janela, parser/id de grupos perf, permissão negada, desligamento/default perf off, interface explícita, classificação, DRM vazio versus GPU observada em fixture, opções de configuração e import de diagnóstico sem módulos de áudio. Fixtures sintéticas existem apenas nos testes. A suíte existente também verifica expiração de uma amostra após o prazo.

`./.venv/bin/python -m hardware_pulse.diagnostics --duration 5 --advanced --compact` também foi repetido após a sessão longa. PSI, committed memory, diskstats e perf ficaram `AVAILABLE`; leituras desta repetição incluíram PSI CPU some avg10 de 0%, `Committed_AS=5.164.400.640 bytes`, profundidade de fila `sdd=0,0640`, ciclos `7.633.535`, instruções `12.888.866`, IPC `1,9543`, miss ratio `15,4189%` e cobertura de grupo de 100%. A janela de IPC/miss ratio foi aproximadamente 1 s e pertence à thread `linux_perf`. O levantamento de rede neste probe só expôs `lo`, classificada como loopback; o agregado foi um alias de `lo` com contador/taxa zero nessa leitura. Um levantamento estático anterior viu `eth0` e `lo`, então a interface disponível variou entre observações. Não foi validado tráfego de uma interface física.

**Critérios de aceite da Fase 4:**

| Critério | Estado | Evidência/limite |
|---|---|---|
| Matriz de capabilities com fonte, semântica, unidade, permissões, custo, compatibilidade e limitação | Atendido | `docs/platform-capabilities.md`; Windows nativo e hardware GPU seguem sem validação real. |
| PSI, memória committed, fila de disco e perf opcional usando fontes reais | Atendido neste WSL2 | Probes de 5 s, perfis de 60 s e sessão integrada de 30 min; perf escopa somente sua própria thread. |
| Estados de indisponibilidade e ausência não convertida em zero | Atendido | GPU, bateria, sensores e RAM inventory permanecem `UNAVAILABLE`/`null`; `cpu.full` é `UNSUPPORTED`. |
| Janela, unidade, origem, escopo e fórmula para dados derivados | Atendido | Metadados em `MetricSample`, JSON da API e seção de telemetria avançada. |
| Provedores avançados independentes e sampler com buffer/histórico limitado | Atendido | Perfis completos sem falhas/deadlines; 600/600 snapshots, 583/4096 chaves. |
| Idade de métricas expira no consumo | Atendido no código e teste | Snapshot promove valor vencido a `STALE`; inventário estático expira em 10.800 s. Uma sessão real acima de três horas não foi executada. |
| Casos automatizados solicitados para fontes e falhas multiplataforma | Parcial | Há cobertura Linux de parser, warmup/reset, permissões, razão com denominador zero, interface, GPU ausente e import headless; PDH/ETW/AMD/Intel, wraparound conhecido e certos caminhos de handle/isolamento continuam sem implementação ou teste. |
| Nenhuma alteração musical, áudio/DSP, ou telemetria sintética no runtime | Atendido | Mudanças limitadas à observabilidade, CLI headless, dashboard e documentação; o benchmark usou OS real e sink sem áudio. |
| Compatibilidade Windows, PDH, ETW, GPU avançada AMD/Intel e sensores/energia validados | Pendente | Este ambiente é WSL2 Linux sem dispositivo GPU/sensores; PDH/ETW foram documentados, não implementados. |
| Comparação com hardware NVIDIA/AMD/Intel suportado e tráfego de interface física | Pendente | Nenhum dispositivo ou interface física foi comprovado neste guest. |
| Teste HTTP com socket real | Pendente por sandbox | O teste segue ignorado devido a `Operation not permitted` ao abrir socket. |
| `uv sync --locked` e `uv lock --check` | Não executados | `uv` não está no `PATH`; o binário temporário em `/tmp` não foi executado por falta de procedência verificada. Nenhuma dependência mudou e `uv.lock` permanece intocado. |

`./.venv/bin/pytest -q`: **145 passed, 1 skipped**, em 1,49 s. O teste `tests/test_api.py:174` foi ignorado porque o sandbox retornou `Operation not permitted` ao abrir socket local. A execução reportou um `DeprecationWarning` de `opentelemetry._logs` vindo do pacote FastAPI instalado. `./.venv/bin/ruff check .` e `git diff --check` passaram. `uv sync --locked`/`uv lock --check` não foram executados: `uv` não está no `PATH`, e o binário temporário encontrado em `/tmp` não foi executado sem procedência verificada. Não houve alteração de dependências; `uv.lock` permanece intocado.

O trabalho da Fase 4 foi registrado no branch `feat/platform-counters`. Esta documentação registra a validação executada nesta fase; o estado de integração remota é acompanhado pelo Pull Request.

---

## Fase 5 — motor de mapeamento musical

**Data:** 2026-12-05

**Ambiente:** Ubuntu 24.04.3 em WSL2, x86-64, CPython 3.12.3; escopo das medições `wsl_guest`. As sessões headless não inicializaram FluidSynth, Pedalboard, SoundFont ou dispositivo de áudio. Nenhuma telemetria foi gerada artificialmente.

### Arquitetura e validação de fontes

`TelemetrySampler → MusicalTelemetryMapper → MappingSnapshot → ComposerEngine/API/dashboard`. O mapeador tem worker independente, históricos limitados por série/idade, deduplicação por fonte/dispositivo/timestamps e snapshots imutáveis. O compositor consome somente Energy e Tension `AVAILABLE`; as dez outras dimensões são diagnósticas. A API serializa o último snapshot, sem coletar nem executar cálculo estatístico por requisição. O sequenciador e o scheduler permanecem em workers separados.

A matriz de elegibilidade, unidades, fontes, escopos, frequências, restrições e risco de realimentação está em [musical-mapping.md](musical-mapping.md). As features, fórmulas temporais, escalas, suavização, confidência/qualidade e limites estão em [signal-processing.md](signal-processing.md). A matriz inclui candidatos de CPU, memória, GPU, rede, armazenamento, pressão, sensores, bateria, inventário e energia física, separando elegíveis de diagnósticos e fontes sem suporte.

CPU, pressão e paginação do guest, RAM, taxas e filas de armazenamento foram candidatas reais nesta validação. `process.*`, `perf.thread.*`, inventário estático e componentes individuais de rede não alimentam dimensões. O CPU global inclui a atividade do próprio Hardware Pulse e não é ajustado subtraindo percentuais de escopos/unidades diferentes. Rede `lo` foi rejeitada sem seleção explícita. GPU, sensores e bateria não forneceram leitura positiva neste guest; perf ficou desligado nos benchmarks e é opt-in. `Energy` é uma intenção musical normalizada, não energia elétrica.

### Diagnóstico headless real de 10 s

Executado como `./.venv/bin/python -m hardware_pulse.diagnostics --duration 10 --compact`. Duração observada: **10,031 s**; áudio não inicializado; 571 métricas no snapshot; fontes do sistema operacional real. Capabilities: CPU, memória, rede, I/O de armazenamento, PSI e diskstats `AVAILABLE`; GPU e sensores `UNAVAILABLE`; perf `UNAVAILABLE` porque foi intencionalmente desabilitado. A amostra final contou 28 aceites e 36 duplicatas; totais da sessão do diagnóstico: 1.470 aceites, 936 duplicatas e 2.588 rejeições. A dimensão não degradou.

Entre os sinais medidos nessa janela: CPU total **0,0%**, PSI CPU/memória `some avg10` **0,0%**, memória usada **7,7%**, taxas derivadas de swap **0 bytes/s** e taxas/profundidade média de armazenamento **0**. Esses zeros foram valores `AVAILABLE` lidos naquele instante, não substitutos de fontes ausentes. O sinal agregado de rede foi rejeitado por apontar para loopback não selecionado. Energy `0,0` e Tension `0,0272` ficaram `AVAILABLE` e foram as duas dimensões aplicadas. Melodic activity, Brightness e Novelty permaneceram `WARMING_UP`, porque não havia observações elegíveis suficientes. Texture density foi `0,077`; estabilidade `1,0`. Nenhum resultado descreve o host Windows físico.

Após separar unidades de entrada e normalizadas no contrato, um probe real de repetição durou **5,021 s**. Confirmou `memory.used_percent` com `input_unit=percent`, `memory.swap.sin/sout` derivados como `input_unit=bytes/s` e todos com `unit=normalized_0_to_1`; rates de storage também reportaram `input_unit=bytes/s`. Os snapshots publicados contiveram 571 métricas; totais do mapeador: 738 aceites, 452 duplicatas e 1.372 rejeições. Energy `0,0177` e Tension `0,0435` estavam `AVAILABLE`; Melodic activity, Brightness e Novelty ficaram `WARMING_UP`. O zero de taxa observado nesta repetição foi preservado como valor normalizado zero, com unidade e estado explícitos.

### Resposta a uma variação realmente observada

Uma observação separada, sem áudio, manteve o sampler e o mapeador reais durante 8 s antes da suíte, enquanto `pytest -q` executava e por 8 s após ela. A execução da suíte nessa observação terminou com 181 testes aprovados, 1 skip e 1 warning. As leituras de CPU global e as dimensões responderam assim:

| Fase | CPU global média / min–máx | Energy min–média–máx | Tension min–média–máx | Rhythmic density min–média–máx |
|---|---:|---:|---:|---:|
| Antes da suíte, 8 s | 2,67% / 0–16,6% (30 amostras disponíveis) | 0,000–0,0070–0,0264 | 0,0272 constante | 0,000 constante |
| Suíte em execução | 5,46% / 1–9% (11 amostras) | 0,0264–0,0547–0,0690 | 0,0272–0,0511–0,0600 | 0,000–0,0185–0,0254 |
| Repouso posterior, 8 s | 2,34% / 0,5–18,3% (30 amostras disponíveis) | 0,0174–0,0253–0,0690 | 0,0430–0,0447–0,0600 | 0,0125–0,0138–0,0254 |

Energy, Tension e Rhythmic density cresceram durante a execução local e começaram a cair no intervalo posterior; o repouso de 8 s não foi longo o bastante para afirmar retorno ao baseline. CPU global inclui o próprio coletor, mapeador e processo de teste. Isso demonstra resposta a atividade local real nesta janela, não separa contribuição de cada processo e não substitui carga externa ou validação no host nativo.

### Benchmark headless comparativo de 30 min

Duas sessões consecutivas de **900,103 s** cada, com os mesmos provedores reais, compositor/sequenciador, scheduler e sink sem áudio: primeiro sem o novo mapeador (comportamento legado), depois com o worker de mapeamento. Perf permaneceu desligado. A ordem não foi alternada e o ambiente externo não foi controlado; portanto, diferenças são observacionais e não um experimento causal. CPU global inclui o próprio aplicativo. CPU de processo é percentual de um núcleo lógico.

| Medida | Sem mapeamento | Mapeamento ativo |
|---|---:|---:|
| CPU global média / p95 / máximo | 1,311% / 7,1% / 38,5% | 2,164% / 8,8% / 32,2% |
| CPU do processo, média / p95 / máximo | 4,056% / 5,0% / 176,7% | 14,957% / 19,0% / 26,0% |
| RSS inicial / máximo / final | 20.054.016 / 38.141.952 / 38.141.952 bytes | 36.368.384 / 43.970.560 / 43.970.560 bytes |
| Threads inicial / máximo / pré-shutdown | 14 / 14 / 14 | 15 / 15 / 15 |
| Workers restantes após shutdown | 0 | 0 |
| Histórico máximo / chaves de métricas | 600 / 571 | 600 / 571 |
| Chamadas/frequência do mapeador | 0 / 0 Hz | 3.216 / 3,573 Hz efetivos |
| Tempo do mapeador médio / p95 / máximo | — | 29,018 / 38,910 / 117,870 ms |
| Pontos de histórico do mapeador no máximo | 0 | 42.774 no total entre séries, abaixo dos limites por série |
| Amostras aceitas / duplicadas / rejeitadas | 0 / 0 / 0 | 126.534 / 79.200 / 205.916 |
| Idade do último mapping ao fim | — | 166,7 ms |
| Idade do snapshot média / p95 / máxima | 114,901 / 228,382 / 246,043 ms | 110,112 / 230,007 / 251,513 ms |
| Falhas / deadlines perdidos dos coletores | 0 / 0 | 0 / 0 |
| Passos agendados / pulados | 4.801 / 0 | 4.801 / 0 |
| Note-ons / note-offs | 8.417 / 8.417 | 8.364 / 8.364 |
| Note-ons tardios descartados | 0 | 2 |
| Atraso de despacho do scheduler, p95 / máximo | 1,163 / 28,110 ms | 5,347 / 73,019 ms |

O worker de mapeamento adicionou uma thread e completou a sessão sem erro; o custo de CPU e o atraso do scheduler aumentaram, mesmo após otimizar a extração temporal. A sessão não pulou passos, mas os dois note-ons tardios e a diferença de p95 são limitações observadas e devem ser considerados antes de combinar o mapeador com áudio real. Os RSS iniciais diferem devido ao estado de inicialização/import das duas execuções separadas; não são uma comparação direta de memória incremental. O RSS integrado cresceu cerca de 7,66 MB entre sua amostra inicial e máxima. A amostragem do processo ocorreu aproximadamente uma vez por segundo; máximo e p95 descrevem a janela, não um limite garantido.

As duas sessões observaram CPU, memória, rede, storage I/O, PSI e diskstats `AVAILABLE`, e GPU/sensores/perf `UNAVAILABLE`. Não houve falhas nem deadlines perdidos em qualquer coletor. Não houve tráfego artificial, stress test, áudio ou acesso a hardware físico não exposto pelo guest.

### Testes, qualidade e dependências

Após os últimos ajustes, a suíte completa isolada `./.venv/bin/pytest -q` passou com **184 passed, 1 skipped, 1 warning**. A observação dinâmica separada acima executou a versão anterior da suíte enquanto coletava telemetria real (181 passed, 1 skipped). O único skip é `tests/test_api.py:194`: o sandbox não permite socket local (`Operation not permitted`); há validação in-process do endpoint. O warning é a depreciação transitiva `opentelemetry._logs` importada por FastAPI. `./.venv/bin/ruff check .` passou; `ruff format --check` passou nos dez arquivos Python da Fase 5 verificados. `uv` não está no `PATH`, portanto `uv sync --locked` e `uv lock --check` não foram executados. Nenhuma dependência ou lockfile foi alterado. `git diff --check` passou sem erros de whitespace.

### Critérios de aceite da Fase 5

| Critério | Estado | Evidência e limitação |
|---|---|---|
| Mapeador independente, imutável, com proveniência e snapshots finitos | **Atendido** | Módulo próprio, snapshots tipados, JSON finito, worker isolado e diagnóstico/API lendo o último resultado. |
| Elegibilidade por unidade, fonte, escopo, timestamp e estado | **Atendido no WSL2** | Regras declarativas e rejeições explícitas; WSL guest permanece distinto de host/processo/thread/device. |
| Exclusão de self-feedback, PMU da thread, inventário e loopback implícito | **Atendido** | Regras excluem `process.*`, `perf.thread.*`, inventário e partes por interface; `lo` exige configuração explícita. CPU global ainda inclui o programa, sem subtração enganosa. |
| Features temporais, normalização, limites, falta/retorno de fonte e suavização | **Atendido por código e testes** | Janelas monotônicas, taxa sem rediferença, baseline/reset de counters, percentis/MAD, limites, outlier cap, stale fade, renormalização, EMA, histerese, dwell e slew. |
| 12 dimensões, com aplicação progressiva | **Atendido nesta fase** | Todas publicadas; somente Energy/Tension são consumidas pelo compositor. As outras dez permanecem diagnósticas. |
| Configuração de pesos, direção, escalas, seleção de interface/disco e sensibilidade | **Atendido parcialmente** | Variáveis validadas e pares dimensão/métrica declarados configuráveis. Ainda não há perfis nomeados, lista completa de elegibilidade por usuário ou estratégia de normalização plugável. |
| Integração com API e dashboard sem coleta por request | **Atendido parcialmente** | Endpoint in-process publica snapshot e preserva envelope; dashboard diferencia medido/derivado/musical/aplicado por DOM seguro. Teste de socket foi bloqueado e navegador não foi aberto para inspeção visual. |
| Diagnóstico headless com dados reais e sem áudio | **Atendido neste WSL2** | Probe de 10 s com TelemetrySampler e MusicalTelemetryMapper; métricas ausentes permaneceram indisponíveis/warming, sem simulação. |
| Testes de ausência, extremos, temporalidade, concorrência, lifecycle e integração | **Atendido com ressalva** | 184 aprovados; um teste de socket ignorado pelo sandbox. Sem GPU/sensor/rede física positiva, esses cenários positivos não foram exercitados em hardware. |
| Comparação real idle/atividade e benchmarks | **Parcialmente atendido** | 30 min comparativos headless e observação real durante a suíte local; não houve carga externa controlada, reprodução de áudio ou validação no Windows host. Overhead e dois note-ons tardios continuam mensuráveis. |
| Windows/PDH/ETW, GPU/fabricante, sensores, energia e rede do host | **Pendente por plataforma** | Não expostos/validados neste WSL2; sem valor substituto. |

**Conclusão de escopo:** a Fase 5 implementa o motor configurável e sua integração mínima com Energy/Tension, com resultados reais disponíveis no guest. O custo medido no scheduler permanece registrado como risco; nenhuma decisão musical perceptiva foi validada. A Fase 6 não foi iniciada. O estado atual do commit e da branch, após autorização e registro da Fase 5, consta na seção de Git da Fase 5.1 abaixo. Os arquivos históricos não rastreados `HARDWARE_PULSE_DEVELOPMENT_PLAN.md` e `docs/baseline-validation.md` foram preservados e não serão incluídos automaticamente.

## Fase 5.1 — otimização do mapeador

### Perfil antes/depois

Os perfis instrumentados usam `cProfile` em execuções headless com TelemetrySampler real, sem compositor, sink de áudio ou bibliotecas de áudio. A carga externa não foi controlada; cProfile também distorce durações. Os dados abaixo servem para localizar trabalho e não substituem o benchmark integrado.

| Função | Fase 5: chamadas / tempo cumulativo | Fase 5.1: chamadas / tempo cumulativo | Observação |
|---|---:|---:|---|
| `MusicalTelemetryMapper.process()` | 110 / 2,501 s | 129 / 2,570 s | 22,733 / 19,926 ms por chamada perfilada; sessões diferem em mix de amostras e duração |
| `_feature()` | 6.885 / 2,388 s | 4.947 / 1,767 s | A chamada inteira fica abaixo de `process()` e não equivale a uma regra |
| `_calculate_horizon()` | 27.322 / 2,075 s | 10.151 / 0,715 s | Aproximadamente 3,97 para 2,05 cálculos por feature no conjunto perfilado |
| `_percentile_sorted()` | 109.288 / 0,112 s | 40.604 / 0,043 s | Aproximadamente 15,88 para 8,21 chamadas por feature |
| `_normalize()` | 6.885 / 0,065 s | 4.947 / 0,063 s | Confirma que a normalização não era o gargalo que valia otimizar primeiro |
| `MappingSnapshot.to_dict()` | 1 / 0,001 s | 1 / 0,001 s | Uma serialização final do diagnóstico; permanece fora do caminho do worker |

Um perfil anterior separado mediu `process()` em média de 10,85 ms e p95 de 14,32 ms em uma sessão diagnóstica curta com reader concorrente. A espera por snapshot teve média de 0,185 ms e p95 de 0,243 ms; o lock do mapeador foi mantido por média de 7,13 ms e p95 de 13,98 ms. Essas medidas são anteriores à Fase 5.1. Os novos caches evitam trabalho de agregação e varreduras repetidas, mas `process()` ainda mantém o mesmo lock durante a atualização inteira; leitores podem esperar esse período. O perfil posterior e a contenção observada estão documentados em [mapping-performance.md](mapping-performance.md).

### Verificações e teste de equivalência

A suíte completa após as alterações passou com **189 passed, 1 skipped, 1 warning**. O skip continua sendo o teste de socket local bloqueado pelo sandbox (`Operation not permitted`); o warning continua sendo a depreciação transitiva do OpenTelemetry. Os testes adicionados com fixtures exclusivamente de teste comparam os resultados estatísticos exatos da fórmula da Fase 5 em timestamps irregulares e cobrem cache por frequência, janelas coincidentes, duplicatas, proveniência, recomputação parcial das dimensões, reset de counter, mudança de escopo/dispositivo, expiração e limpeza de cache.

`ruff check .` passou. Os quatro arquivos Python alterados passaram `ruff format --check`. A verificação de formatação de todo o repositório ainda reporta seis arquivos não formatados, todos fora das alterações desta fase; não foram formatados para evitar diff alheio. `git diff --check` passou. `uv` não foi encontrado no `PATH`, então `uv lock --check` não foi executado; nenhum binário temporário de origem não verificada foi iniciado.

### Sessão integrada prolongada

Sessão C realizada por **1.800,104 s** em Ubuntu 24.04.3 / WSL2 x86-64, usando snapshots reais dos coletores, `MusicalTelemetryMapper`, compositor, sequenciador, scheduler e sink sem áudio. Perf ficou desabilitado. A CPU de sistema e processo foi amostrada por segundo; CPU de processo representa percentual de um núcleo lógico. O RSS foi amostrado por segundo; o histórico do scheduler usa uma janela limitada de até 8.192 atrasos para p95.

#### Comparação A/B/C

| Medida | A: sampler + scheduler, sem mapeador | B: mapeador original Fase 5 | C: mapeador otimizado Fase 5.1 |
|---|---:|---:|---:|
| Duração | 900,103 s | 900,103 s | 1.800,104 s |
| CPU do sistema média / p95 / máximo | 1,311% / 7,1% / 38,5% | 2,164% / 8,8% / 32,2% | 1,754% / 5,1% / 12,1% |
| CPU do processo média / p95 / máximo | 4,056% / 5,0% / 176,7% | 14,957% / 19,0% / 26,0% | 8,549% / 11,0% / 19,0% |
| Tempo do mapeador média / p95 / máximo | — | 29,018 / 38,910 / 117,870 ms | 11,014 / 22,721 / 89,644 ms |
| Frequência efetiva do worker de mapeamento | — | 3,573 Hz | 3,816 Hz |
| Atraso p95 / máximo do scheduler | 1,163 / 28,110 ms | 5,347 / 73,019 ms | 3,211 / 83,457 ms |
| Passos programados / pulados | 4.801 / 0 | 4.801 / 0 | 9.601 / 0 |
| Note-ons descartados por atraso | 0 | 2 | 4 |

A e B são as sessões históricas de 15 minutos documentadas acima; C durou 30 minutos. A ordem e a carga externa não foram controladas, então a diferença não comprova causalidade. A média e o p95 de C melhoraram em relação à observação B, mas continuam acima das metas iniciais. O scheduler também teve p95 maior que B, quatro note-ons tardios e nenhum passo pulado.

#### CPU, memória, cache e ciclo de vida da sessão C

| Medida C | Resultado |
|---|---:|
| RSS inicial / meio / máximo / final | 20.574.208 / 44.691.456 / 44.953.600 / 44.953.600 bytes |
| Threads inicial / máximo / após shutdown | 15 / 15 / 1 processo |
| Workers próprios restantes após shutdown | 0 |
| Séries / pontos de histórico máximos do mapeador | 64 / 44.451 |
| Entradas máximas no cache de features | 64 |
| Features recalculadas / reutilizadas | 265.766 / 173.758 |
| Horizontes recalculados / reutilizados | 550.618 / 1.193.740 |
| Dimensões agregadas recalculadas / reutilizadas | 49.321 / 33.107 |
| Amostras aceitas / duplicatas | 265.766 / 173.760 |
| Amostras rejeitadas acumuladas | 439.831 |
| Idade máxima de feature / horizonte longo | 2,013 s no snapshot final / 5,934 s observados |
| Falhas de mapeamento / falhas de coletores / deadlines perdidos | 0 / 0 / 0 |
| Note-ons / note-offs do sink headless | 16.762 / 16.762 |
| Notas ativas após shutdown e all-notes-off | 0 |

O RSS cresceu cerca de 24,38 MB entre a amostra inicial e o máximo; a amostra de meio já estava a 0,25 MB do máximo, e final e máximo coincidiram. Isso é compatível com aquecimento e alocações limitadas nesta sessão; não prova comportamento de memória em todas as durações ou plataformas. Os 44.451 pontos ficaram abaixo do limite teórico combinado de 64 séries × 2.048 pontos. Cache de horizonte continua condicionado à chegada de amostra válida; a idade máxima observada superou o intervalo nominal em fontes de atualização mais lenta.

Frequência média de atualização por série, calculada das features reais observadas: imediato **2,307 Hz** (intervalo médio 0,433 s), curto **1,434 Hz** (0,697 s), médio **0,873 Hz** (1,145 s) e longo **0,181 Hz** (5,520 s). O worker inteiro publicou a 3,816 Hz efetivos. Essas frequências dependem do ritmo de coleta de cada fonte, de snapshots repetidos e da duração medida; não são garantias.

As idades máximas do cache no relatório foram 1,938 s para imediato, curto e médio, e 5,934 s para longo. Métricas de origem com intervalos mais lentos explicam idade acima da cadência nominal; todos esses tempos e a amostra estatística de origem ficam explícitos no snapshot.

As contagens dos workers corresponderam a aproximadamente 4 Hz para CPU/rede/storage I/O, 2 Hz para memória/GPU, 1 Hz para processo/diskstats, 0,5 Hz para sensores/PSI, 0,2 Hz para bateria e 0,034 Hz para capacidade de storage. São publicações de batches: as 3.601 execuções do coletor GPU não significam 3.601 leituras de GPU disponíveis; a GPU permaneceu indisponível no guest. Inventários de sistema/RAM executaram uma vez e perf permaneceu desabilitado.

O sink não inicializou dispositivo, FluidSynth, SoundFont ou backend de áudio. As medidas de despacho não representam latência audível. Resultados de sessão têm custo de observação de CPU/RSS a cada segundo e não incluem API/dashboard.

#### Metas de desempenho

| Meta | Medição C | Estado |
|---|---:|---|
| Média do mapeador ≤ 5 ms | 11,014 ms | Pendente |
| p95 do mapeador ≤ 10 ms | 22,721 ms | Pendente |
| CPU média do processo ≤ 8% de um núcleo | 8,549% | Pendente |
| p95 de atraso do scheduler ≤ 2 ms | 3,211 ms | Pendente |
| Zero passos pulados | 0 | Atendida |
| Zero note-ons descartados | 4 | Pendente |
| Sem regressão funcional | 189 passed, 1 skip | Atendida com ressalva do socket bloqueado pelo sandbox |

A diferença de duração e a ausência de carga externa controlada impedem atribuir a melhora observada somente às caches. O perfil por função aponta menos varreduras e ordenações repetidas; as metas de latência e CPU seguem pendentes, e os quatro descartes tardios deixam o atraso do scheduler como risco antes de adicionar carga musical na Fase 6.

### Git

A implementação funcional da Fase 5 foi registrada separadamente no commit `b9abcee` (`feat: implement telemetry-driven musical mapping engine`). A branch local atual é `perf/musical-mapping-engine`, apontada para esse commit antes das alterações Fase 5.1. Os arquivos históricos `HARDWARE_PULSE_DEVELOPMENT_PLAN.md` e `docs/baseline-validation.md` continuam fora do commit. A otimização permanece sem commit; nenhum MR, push, merge ou trabalho da Fase 6 foi iniciado.

## Validação da Fase 6 — Motor de teoria musical

**Data:** 2026-12-05

**Ambiente:** Ubuntu 24.04.3 em WSL2, x86-64, CPython 3.12.3.

Esta seção registra a implementação local da Fase 6. O estado de Git descrito na seção histórica da Fase 5.1 acima é o estado daquela entrega; o trabalho atual está na branch `feat/music-theory`, sobre o commit da Fase 5.1 `65675bd`. A Fase 6 permanece sem commit.

### Verificações executadas

| Verificação | Resultado observado |
|---|---|
| `.venv/bin/pytest -q` | **385 passed, 1 skipped, 1 warning** em 1,76 s. O skip é `tests/test_api.py:194`: o sandbox bloqueia socket local (`Operation not permitted`). O warning é depreciação transitiva `opentelemetry._logs` importada pelo FastAPI. |
| `.venv/bin/ruff check .` | **Passou**, sem violações. |
| Ruff format nos novos módulos de teoria, testes da Fase 6 e benchmark | **20 arquivos já formatados**. |
| `.venv/bin/ruff format --check .` | **Pendente no repositório completo:** seis arquivos legados, fora desta alteração, não seguem o formatter: `src/hardware_pulse/telemetry/collectors/{linux_advanced,network,storage,system}.py`, `tests/test_advanced_telemetry.py` e `tests/test_telemetry_collectors.py`. Os arquivos Python da Fase 6 passaram a verificação direcionada. |
| `git diff --check` e busca de whitespace nos arquivos novos | **Passaram**, sem erros encontrados. |
| Import headless de `hardware_pulse.music.theory` | **Passou**; a verificação de `sys.modules` não encontrou `hardware_pulse.audio`, `hardware_pulse.telemetry`, `pynvml`, `pedalboard` ou `fluidsynth` carregados. |
| `uv sync --locked` / `uv lock --check` | **Não executados:** `uv` não está no `PATH`. Nenhum instalador ou binário temporário foi executado. `pyproject.toml` e `uv.lock` não têm alterações. |

### Benchmark isolado

Executado com `.venv/bin/python benchmarks/music_theory.py --iterations 100`. Cada linha corresponde a 100 execuções do caso descrito; os casos “all pitch classes” constroem os doze exemplos por chamada. Tempos incluem instrumentação `tracemalloc` e não representam scheduler, áudio, telemetria ou comparação com uma meta em produção.

| Caso | Média observada por chamada | Pico `tracemalloc` no lote |
|---|---:|---:|
| Escalas maiores nas 12 classes | 932,17 µs | 24.864 B |
| Acordes maj9 em 12 fundamentais | 1.828,47 µs | 30.120 B |
| Harmonização maior nas 12 classes | 5.176,58 µs | 219.672 B |
| Busca limitada de voicings (8 resultados, até 2.000 nós) | 10.651,65 µs | 1.737.211 B |
| Escore de voice leading | 50,46 µs | 1.312 B |
| Avaliação de transição | 145,97 µs | 29.580 B |
| Candidato de cadência | 12,44 µs | 504 B |
| Comparação tonal e pivôs | 1.091,77 µs | 45.002 B |

O maior custo deste conjunto foi a enumeração limitada de voicings; ela é uma consulta explícita e não está ligada ao scheduler. Cada execução iniciou a mesma busca com o acorde e faixas configuradas no script, limite de oito resultados e 2.000 nós. O limite de pesquisa impede busca ilimitada; os valores de memória são picos alocados pelo Python durante o lote instrumentado, não RSS do processo.

Uma medição separada de sete subprocessos novos importando `hardware_pulse.music.theory` teve mediana de **63,158 ms** de tempo de parede. Esse número inclui inicialização do interpretador e subprocesso; não isola o custo do import e não deve ser lido como duração pura do pacote.

### Critérios de aceite da Fase 6

| Critério | Estado | Evidência e limite |
|---|---|---|
| Representação de notas e grafia musical | Atendido | Notas naturais/acidentadas, duplos acidentes, grafia enarmônica e conversão MIDI. |
| Intervalos e transposição | Atendido | Intervalos escritos, simples/compostos, ascendentes/descendentes, qualidades convencionais, inversão e transposição. Qualidades duplas de intervalo não são suportadas e produzem erro explícito. |
| Escalas e modos | Atendido | Fórmulas algorítmicas e construção nas doze classes, incluindo os modos diatônicos solicitados. |
| Tonalidades e relações tonais | Atendido | Contexto tonal, graus, armaduras convencionais, relativas/paralelas maior/menor natural e círculo de quintas. |
| Construção algorítmica de acordes | Atendido | Estruturas abstratas independentes de registro e de voicing MIDI. |
| Extensões e alterações | Atendido | Extensões 6/9/11/13, add9, suspensões, alterações, omissões e validação. A fórmula `7alt` permanece explicitamente não universal. |
| Campos harmônicos | Atendido | Harmonização por terças apenas para coleções heptatônicas e análise de maior/menor natural, harmônica e melódica. |
| Harmonia funcional | Atendido | Graus, possibilidades, dominantes secundárias, empréstimos modais, substituição por trítono e tendências de resolução com ressalvas contextuais. |
| Cadências | Atendido | Candidatos autêntico, plagal, semicadência, deceptivo e ii–V–I; resolução local é separada de fechamento formal. |
| Condução de vozes | Atendido | Escore configurável e busca limitada de voicings; não proíbe paralelas como regra universal. |
| Modulação | Atendido | Comparação, notas/acordes comuns, pivôs, tonicização e registro de proposta de modulação; sem decisão autônoma. |
| Fundamentos de contraponto | Atendido | Tipos de movimento e verificações configuráveis; não implementa integralmente espécies tradicionais. |
| Teoria rítmica | Atendido | Frações exatas, métrica simples/composta/assimétrica, acentos, síncope, swing e quiálteras; sem alterar o relógio existente. |
| Análise e avaliação musical | Atendido | Contagens estruturais e heurísticas explicáveis, com pesos configuráveis e ressalva de não universalidade perceptiva. |
| Compatibilidade com compositor existente | Atendido | Teste compara os 14 rótulos/voicings e sequência inicial do compositor; implementação legada não foi substituída. |
| Testes automatizados | Atendido com limitação ambiental | Suíte completa: 385 aprovados; o teste de socket local foi ignorado por bloqueio do sandbox. |
| Benchmarks | Atendido | Benchmark isolado reproduzível inclui escalas, acordes, harmonização, voicings, análises, cadência e pivôs tonais. |
| Documentação técnica | Atendido | Foram criados `docs/music-theory.md` e `docs/harmonic-analysis.md`; arquitetura, scheduler, dependências e este relatório foram atualizados. |

### Estado e limites após a validação

- O pacote é determinístico, sem dependências novas, e isolado do fluxo de execução. Os únicos pontos de contato com o compositor legado são testes de compatibilidade.
- Não foram executados dispositivos, APIs externas, coletores, telemetria real ou simulada, bibliotecas nativas, FluidSynth, Pedalboard, NVML ou binários do repositório.
- `ComposerEngine`, seed, voicings, ordem/duração de eventos, scheduler, relógio, API, dashboard e áudio não receberam integração ou alteração nesta fase.
- A suíte headless não valida instalação limpa com `uv`, sockets/rede, Windows nativo, drivers, reprodução de áudio, latência percebida ou comportamento musical auditivo.
- Busca de voicings tem limites explícitos de vozes, candidatos e nós; portanto encontra candidatos entre os visitados, não necessariamente um ótimo global.
- As heurísticas tonais e de contraponto são convenções documentadas. Não estabelecem regras universais nem determinam composição.

**Situação da fase:** código, testes e documentação estão presentes na branch de trabalho; não foi criado commit, push, MR ou merge da Fase 6. A Fase 7 não foi iniciada e aguarda aprovação separada.

**Atualização posterior:** após esse registro, o usuário autorizou o commit da Fase 6. A entrega foi registrada em `10b5dd2` (`feat: implement independent music theory and harmonic analysis engine`) na branch `feat/autonomous-composer`; a Fase 7 foi aprovada em seguida.

---

## Fase 7 — compositor autônomo

**Data:** 2026-12-05
**Ambiente:** Ubuntu 24.04.3 em WSL2, x86-64, CPython 3.12.3; escopo real de telemetria `wsl_guest`.

### Verificações locais

| Verificação | Resultado |
|---|---|
| `.venv/bin/pytest -q` | **419 passed, 1 skipped**, 2,62 s. O skip é `tests/test_api.py:211`: o sandbox bloqueia socket local (`Operation not permitted`). Houve um warning transitivo de depreciação `opentelemetry._logs` importado pelo FastAPI. |
| `.venv/bin/ruff check .` | Aprovado, sem violações. |
| Ruff format nos 24 arquivos Python alterados da Fase 7 | Aprovado, todos formatados. |
| `git diff --check` | Aprovado, sem whitespace inválido. |
| `uv sync --locked` / `uv lock --check` | Não executados: `uv` não está instalado nem disponível no `PATH`. Nenhum instalador foi executado; `pyproject.toml` e `uv.lock` não foram alterados. |

### Benchmark isolado

Comando: `PYTHONPATH=src ./.venv/bin/python benchmarks/autonomous_composer.py --iterations 100`. O benchmark usa a política musical neutra explícita, não lê telemetria e não inicializa áudio. Tempos em microssegundos por chamada:

| Operação | Média | p50 | p95 | Máximo |
|---|---:|---:|---:|---:|
| Geração harmônica e seleção | 398,83 | 374,02 | 493,64 | 1.390,95 |
| Geração/avaliação/seleção rítmica | 2.190,04 | 2.123,18 | 2.751,97 | 3.304,33 |
| Geração/avaliação/seleção melódica | 471,25 | 452,55 | 556,44 | 1.023,22 |
| Busca de voicing | 110,83 | 91,75 | 168,54 | 343,29 |
| Avaliação de candidato | 2,43 | 1,80 | 3,32 | 11,64 |
| Seleção de candidato | 6,43 | 5,79 | 9,42 | 36,64 |
| Transformação de motivo | 10,37 | 10,23 | 10,52 | 23,12 |
| Planejamento de frase de quatro compassos | 17.212,26 | 16.723,32 | 21.217,69 | 28.350,39 |

Esses números são medições Python isoladas deste WSL2, sem telemetria e sem instrumentação `tracemalloc`; não são tempo real nem desempenho de áudio.

### Piloto com telemetria real e sink silencioso

Comando: `PYTHONPATH=src ./.venv/bin/python benchmarks/autonomous_session.py --duration-seconds 10 --startup-timeout-seconds 20`. O sampler e o `MusicalTelemetryMapper` consumiram fontes reais do guest. O `SilentSink` contou chamadas sem emitir som; nenhuma biblioteca nativa, driver ou dispositivo de áudio foi aberto.

| Medida | Resultado observado |
|---|---:|
| Tempo integrado / duração solicitada | 10,000633 / 10 s |
| Dimensões elegíveis vistas | 9 de 12: dynamics, energy, harmonic_complexity, rhythmic_density, stability, syncopation, tension, texture_density, transition_pressure |
| Fontes vistas | `psutil`, `linux.proc_pressure`, `linux.proc_diskstats` |
| CPU global média / p95 / máximo | 1,72% / 5,4% / 5,4% |
| CPU do processo média / p95 / máximo (um núcleo lógico) | 6,99% / 8,0% / 8,0% |
| RSS média / p95 / máximo | 27.707.801,6 / 30.224.384 / 30.224.384 bytes |
| RSS primeira / última amostra, diferença | 25.243.648 / 30.224.384 / +4.980.736 bytes |
| Mapeamentos: amostras, média / p95 / máximo | 48; 7,111 / 10,627 / 11,205 ms |
| Passos / pulados / eventos fornecidos | 54 / 0 / 41 |
| Candidatos visitados / avaliados / rejeitados | 231 / 231 / 0 |
| Operações contabilizadas / planos | 999 / 3 |
| Planejamento de frase: média / p95 / máximo | 13,683 / 14,888 / 14,888 ms, 3 planos |
| Limite observado da memória de eventos / do buffer | 89 / 89 eventos |
| Note-ons / note-offs no sink | 41 / 41 |
| Descartes por atraso / passos perdidos / falhas | 0 / 0 / 0 |
| Atraso de despacho p95 / máximo | 1,860 / 5,239 ms |
| Fila / notas ativas depois do shutdown | 0 / 0 |
| Threads de coletor, mapeador, sequenciador, compositor e scheduler após shutdown | todas encerradas |

No piloto, `brightness`, `melodic_activity` e `novelty` não se tornaram elegíveis. Warming-up e confiança abaixo do limite produziram fallbacks explícitos; ausência não foi transformada em zero. Uma observação de plano teve tonalidade configurada C major e arco funcional `tonic → predominant → dominant → tonic`, usando as nove dimensões e fontes acima. O snapshot preservou pitches e slots rítmicos gerados para diagnóstico; isso não é uma gravação nem uma afirmação de qualidade auditiva.

### Sessão autônoma prolongada de referência

Comando executado: `PYTHONPATH=src ./.venv/bin/python benchmarks/autonomous_session.py --duration-seconds 1800 --startup-timeout-seconds 20`. O processo retornou `result=completed`, duração solicitada de 1.800 s e 1.800 amostras de CPU do sistema e do processo. Essa execução usou sampler/mapeador reais em `wsl_guest`, `AutonomousComposerEngine`, sequenciador, scheduler e `SilentSink`; não abriu áudio. O script daquela execução não expunha `integrated_elapsed_seconds` nem crescimento inicial/final de RSS.

| Medida | Resultado observado |
|---|---:|
| Dimensões elegíveis vistas | 9 de 12: dynamics, energy, harmonic_complexity, rhythmic_density, stability, syncopation, tension, texture_density, transition_pressure |
| Fontes observadas | `psutil`, `linux.proc_pressure`, `linux.proc_diskstats` |
| CPU global média / p95 / máximo | 1,804% / 5,0% / 15,7% |
| CPU do processo média / p95 / máximo (um núcleo lógico) | 8,419% / 11,0% / 20,0% |
| RSS média / p95 / máximo | 46.216.552 / 47.149.056 / 47.149.056 bytes |
| Mapeamentos: amostras / média / p95 / máximo | 6.866 / 11,352 / 23,450 / 110,271 ms; 0 erros |
| Passos processados / pulados | 9.601 / 0 |
| Eventos fornecidos ao scheduler | 4.806 |
| Candidatos visitados / avaliados / rejeitados | 12.046 / 12.046 / 0 |
| Operações contabilizadas / planos | 51.214 / 153 |
| Planejamento, últimas 64 frases: média / p95 / máximo | 14,661 / 20,673 / 27,598 ms |
| Memória musical no snapshot final: eventos / frases / motivos | 128 / 8 / 8; capacidades configuradas de eventos/frases/motivos: 128 / 8 / 8 |
| Replanejamentos / lacunas / falhas | 1 / 0 / 0 |
| Note-ons / note-offs contados pelo sink | 4.806 / 4.806 |
| Descartes por atraso / eventos cancelados | 0 / 0 |
| Atraso de despacho p95 / máximo | 0,808 / 64,173 ms |
| Fila do scheduler / notas ativas após shutdown | 0 / 0 |
| Erros de sequenciador; workers de sampler, mapeador, sequenciador e compositor após shutdown | nenhum; todos encerrados |

O máximo de despacho de 64,173 ms ficou abaixo do limiar configurado de descarte de note-on de 75 ms nessa execução, mas isso não constitui garantia temporal. O snapshot final manteve 59 eventos planejados no buffer do compositor; a revisão posterior passou a limpar esse buffer e a memória no shutdown, verificada no piloto final de 10 s acima, em que ambos terminaram em zero.

Essa sessão completa foi executada antes de três refinamentos da revisão final: continuidade de pitch entre frases, aplicação do mapeamento autônomo pelo worker dedicado (sem revalidar o snapshot no `after_step`) e limpeza explícita da memória/buffer no shutdown. A versão final passou 419 testes e o piloto real de 10 s. Uma tentativa de repetir a sessão longa sobre a versão final não produziu relatório recuperável: o comando terminou sem JSON e o arquivo de captura ficou vazio; ela não é contada como sessão completa da versão final. Portanto, a sessão de 30 min é evidência válida do motor autônomo e da integração real de referência, mas não verifica por 30 min as três correções finais.

### Critérios de aceite da Fase 7

| Critério | Estado | Evidência e limite |
|---|---|---|
| Planejamento antecipado de frases | Atendido | Buffer de 2–3 frases; busca fora do sequenciador; frases de 2–8 compassos. |
| Progressões harmônicas algorítmicas | Atendido | Campo harmônico/funções da teoria F6, candidatos e cadência em contexto; sem catálogo de progressões completas. |
| Geração melódica, baixo e ritmo contextual | Atendido estruturalmente | Escala/acorde, continuidade, linhas de baixo e padrões com pausas; validação auditiva pendente. |
| Transformação de motivos e memória limitada | Atendido | Operações testadas, memória em deques limitados e limpa no shutdown final; sessão de referência atingiu as capacidades configuradas. |
| Geração, avaliação explicável e seleção | Atendido | Alternativas harmônicas, rítmicas e melódicas com componentes, explicação e seleção marcada em snapshot. |
| Integração de dimensões musicais reais | Parcial | 9 de 12 dimensões se tornaram elegíveis no WSL2; brightness, melodic_activity e novelty ficaram em fallback. Nenhuma ausência virou zero. |
| Determinismo e diversidade | Atendido em condições controladas | Seed local; testes com mesma seed e seeds diferentes; sessão ao vivo não é determinística. |
| Scheduler e compositor legado | Atendido estruturalmente | Mesmo `MusicalEvent`, instrumentos e canais; legacy continua padrão; busca não ocorre no caminho de note-on. |
| Limites de busca, memória e buffer | Atendido | Testes de orçamento e milhares de eventos; referência dinâmica observou 128 eventos e buffer limitado. |
| Sessão prolongada, benchmarks e testes | Parcial | Benchmark isolado e uma sessão de referência completa de 1.800 s; falta repetição de 30 min sobre a revisão final e comparação A/B equivalente. 419 testes passaram, 1 teste de socket foi bloqueado pelo sandbox. |
| Documentação | Atendido | Arquitetura, geração, memória, mapeamento, scheduler, limites e resultados registrados; áudio e Windows seguem pendentes. |

O benchmark isolado usou política neutra explicitamente identificada e não representa telemetria real. As sessões integradas acima usam fontes reais; o sink não gera som.

---

## Fase 8 — pipeline PCM e DSP

**Data:** 2026-12-06

**Ambiente:** Ubuntu 24.04.3 em WSL2, x86-64, CPython 3.12.3. Branch local `feat/audio-pipeline`, baseada no `develop` que já contém a Fase 7 (`f2acb7f`). A Fase 8 não foi commitada, enviada, aberta como MR ou mergeada.

### Revalidação da sessão longa da Fase 7

Foi tentado novamente o comando `PYTHONPATH=src ./.venv/bin/python benchmarks/autonomous_session.py --duration-seconds 1800 --startup-timeout-seconds 20` sobre a revisão disponível no início desta fase, que continha a Fase 7 integrada. O processo permaneceu ativo por mais de 30 minutos sem emitir o JSON final previsto pelo script; a execução foi interrompida. Não foi recuperado relatório parcial. Portanto, **não há medições novas reportáveis** de CPU, RSS, tempo de planejamento, eventos, fallbacks, passos pulados, descartes ou estado dos workers para essa tentativa. Ela é inconclusiva e não substitui a sessão histórica completa da Fase 7; tampouco deve ser apresentada como validação prolongada da revisão final.

### Verificações automatizadas

| Verificação | Resultado observado |
|---|---|
| `UV_CACHE_DIR=/tmp/pcmusic-uv-cache /tmp/pcmusic-uv/bin/uv lock --check` | Aprovado; resolução do lock consistente com o manifesto. |
| `uv sync --locked` | Aprovado com o cache temporário. Instalação base; o comando pode remover extras opcionais do ambiente. |
| `uv sync --locked --extra audio` | Aprovado a partir do PyPI oficial, com hashes do lock; instalados NumPy 2.5.5, Pedalboard 0.9.26, pyFluidSynth 1.4.0, sounddevice 0.5.6, cffi 2.1.1 e pycparser 3.12. |
| Testes direcionados do pipeline, backend, imports opcionais, aplicação e scheduler | **46 passaram** antes da inclusão dos dois testes de parsing de índice de dispositivo. A suíte completa final abaixo cobre o tree final. Sinais matemáticos são usados apenas como entradas de teste/offline. |
| `.venv/bin/pytest -q` | **435 passed, 1 skipped, 1 warning**, 3,21 s. O skip é `tests/test_api.py:233`, bloqueado por socket local no sandbox. |
| `.venv/bin/ruff check .` | Aprovado, sem violações. |
| `.venv/bin/ruff format --check` nos 21 arquivos Python alterados | Aprovado; todos já formatados. |
| `git diff --check` | Aprovado, sem whitespace inválido nos arquivos rastreados alterados. |

O skip histórico da suíte completa é `tests/test_api.py`, bloqueado pela política do sandbox ao abrir socket local (`Operation not permitted`). O aviso observado anteriormente provém de importação transitiva depreciada de `opentelemetry._logs` pelo FastAPI; ele não foi atribuído ao código de áudio.

### Benchmark offline de DSP e callback

O benchmark em `benchmarks/audio_pipeline.py` usou seno matemático de 440 Hz, DSP Pedalboard, processador PCM e callback Python em processo. Cada tamanho de bloco foi medido por 1 s sem pacing. Não foram utilizados FluidSynth, SoundFont, dispositivo, sampler ou telemetria. O benchmark não produz nem fornece áudio sintético como fallback de runtime.

| Frames a 44.100 Hz | Orçamento teórico | Blocos | DSP média / p95 / máximo | Callback média / p95 / máximo | Total média / p95 / máximo | CPU de um núcleo | RSS | Underrun / overrun / clipping |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 128 | 2,902 ms | 9.053 | 0,090 / 0,141 / 0,648 ms | 0,005 / 0,007 / 0,213 ms | 0,110 / 0,173 / 0,758 ms | 99,991% | 46.399.488 B | 0 / 0 / 0 |
| 256 | 5,805 ms | 7.193 | 0,118 / 0,172 / 0,778 ms | 0,005 / 0,007 / 0,132 ms | 0,139 / 0,201 / 0,803 ms | 100,000% | 47.579.136 B | 0 / 0 / 0 |
| 512 | 11,610 ms | 5.202 | 0,171 / 0,228 / 0,586 ms | 0,005 / 0,007 / 0,081 ms | 0,192 / 0,257 / 0,887 ms | 100,001% | 47.579.136 B | 0 / 0 / 0 |
| 1.024 | 23,220 ms | 3.066 | 0,301 / 0,426 / 0,797 ms | 0,006 / 0,010 / 0,364 ms | 0,326 / 0,467 / 1,192 ms | 99,997% | 57.802.752 B | 0 / 0 / 0 |

Os p95 de DSP e tempo total por bloco ficaram abaixo do orçamento teórico nesta execução offline. CPU próxima de 100% corresponde ao loop não limitado, não a uma estimativa da carga de reprodução contínua. RSS é observação no fim de cada caso. A janela do callback registra no máximo 4.096 valores. Esses resultados não medem custo de síntese, áudio no callback PortAudio real, dispositivo, telemetria, latência ponta a ponta ou qualidade auditiva.

### Estado de execução e critérios da Fase 8

| Critério | Estado | Evidência e limite |
|---|---|---|
| Contratos PCM estéreo float32, comandos MIDI e buffer limitado | Implementado; testes automatizados e ciclo real exercitado | Validação de finitude, limites e formato; a sessão Windows reportou produção e consumo de frames, embora com underruns. |
| Síntese FluidSynth PCM e propriedade única do sintetizador | Atendido estruturalmente e exercitado no Windows; métricas com ressalva | Sessão real informada de 17 min 17 s; API reportou `fluidsynth-pcm`, worker vivo, sem falha, 45.560.832 frames produzidos e 45.560.320 consumidos. O SoundFont informado foi MuseScore_General.sf2; a cópia local não foi verificada por hash nesta revisão. |
| DSP stateful, bypass, efeitos e proteção de saída | Testes offline aprovados | Testes matemáticos cobrem efeito, continuidade entre blocos, saída finita e teto. Não mede som reproduzido. |
| Integração do scheduler com os blocos PCM | Exercitada com ressalvas de temporização | Comandos são aplicados ao gerar bloco; deslocamento sample-accurate não é oferecido. A sessão reportou atraso máximo de 190 ms relativo ao deadline; offsets e duração musical precisam de validação mais isolada. |
| Mixagem e cinco canais existentes | Parcial | Volume, mute, controles MIDI por canal e saída estéreo agregada. Não há faixas PCM separadas nem efeitos isolados por papel. |
| Saída PortAudio, seleção/validação de endpoint e falhas | Exercitada em Windows com ressalvas | API reportou o endpoint estéreo Headphones (High Definition Audio Device), estado `running`, 44.100 Hz e latência reportada de 208,980 ms. Versão/build do Windows não informados. |
| Concorrência, fila, underruns/overruns e encerramento | Parcial na sessão real | Em 17 min 17 s: 127 underruns (1,474 s de silêncio inserido), 3 underflows do dispositivo, 0 overrun, 0 bloco descartado, 0 overflow da fila de comandos, 0 erro de callback. O stream estava vivo no snapshot; encerramento final não foi descrito. |
| Diagnósticos na API | Implementados e consultados no Windows | `/api/stats` retornou diagnóstico de backend/dispositivo em execução na sessão do usuário. O teste de socket local no sandbox continua ignorado por política de permissões. |
| Benchmark dos tamanhos 128/256/512/1024 | Atendido para DSP/callback offline | Métricas registradas acima; síntese e hardware são `null`/não medidos. |
| Sessão de áudio real prolongada | Parcial | Reprodução integrada real informada por 17 min 17 s. Há underruns e underflows; a tentativa de repetir a sessão longa da Fase 7 segue inconclusiva e não teve medições reportáveis. |
| Validação auditiva | Parcial | O usuário confirmou que está ouvindo som. Não informou o tempo efetivamente ouvido nem se percebeu estalos/cortes. Os 127 underruns e o contador de clipping zero não bastam para concluir qualidade ou continuidade sem falhas. |
| Suíte completa, Ruff, formatação e whitespace | Atendido com ressalva ambiental | 435 testes passaram; o teste que exige socket local foi ignorado por restrição do sandbox. Ruff, formato dos 21 arquivos Python da alteração e `git diff --check` passaram. |

Não foram usados valores de telemetria simulados, sinais de benchmark no runtime, SoundFonts sem licença identificada nem binários nativos de procedência desconhecida. A sessão Windows e a confirmação auditiva são relatos do usuário, não verificados independentemente nesta máquina. O aceite integral da Fase 8 permanece pendente da investigação dos 127 underruns, dos 3 underflows, do atraso máximo de 190 ms e da avaliação de continuidade/artefatos audíveis. A Fase 9 não foi iniciada.

### Complemento da avaliação auditiva e Fase 8.1

Após esse registro, o usuário informou continuidade sem cortes perceptíveis, qualidade razoável, repetição musical muito alta e estalos/distorções frequentes. Essa avaliação é preservada e analisada em [audio-diagnostics-phase-8-1.md](audio-diagnostics-phase-8-1.md), junto com os limites de causalidade e o novo modo de diagnóstico. Os dados da sessão original não foram reescritos nem usados para fabricar estatísticas de eventos que não foram capturados.

---

## Fase 9 — validação da orquestração

**Data:** 2026-12-07. **Branch:** `feat/advanced-orchestration`. **Ambiente:** WSL2 Linux x86-64, CPython 3.12.3.
**Estado:** sessão integrada headless concluída; ainda não substitui validação de áudio nativo.

### Verificações concluídas nesta revisão

- `.venv/bin/pytest -q`: **486 passed, 1 skipped**. O único skip é a rota de teste
  que cria socket loopback; o sandbox retorna `Operation not permitted`. Há um
  `DeprecationWarning` transitivo de `opentelemetry._logs` no FastAPI instalado.
- `/tmp/pcmusic-uv/bin/uv lock --check`: aprovado (`uv 0.13.13`).
- `uv sync --locked`: aprovado; removeu temporariamente os seis extras de áudio.
- `uv sync --locked --extra audio`: aprovado e restaurou NumPy 2.5.5,
  Pedalboard 0.9.26, pyFluidSynth 1.4.0, sounddevice 0.5.6, cffi 2.1.1 e
  pycparser 3.12 conforme o lock. Como cache e ambiente estavam em filesystems
  diferentes, o `uv` usou cópia integral após falhar o hardlink.
- `.venv/bin/ruff check src tests tools`: aprovado.
- `.venv/bin/ruff format --check` nos arquivos Python alterados da Fase 9:
  aprovado, 22 arquivos já formatados.
- `.venv/bin/python -m compileall -q src tools`: aprovado.
- `git diff --check`: aprovado.
- Não foi adicionado ou alterado pacote em `pyproject.toml`/`uv.lock`.

FluidSynth, bibliotecas nativas FluidSynth/PortAudio, SoundFont e dispositivo
real não estão disponíveis neste shell. Nenhum deles foi executado. O Node do
Windows foi identificado em `/mnt/c/Program Files/nodejs/node.exe`, mas a
execução via WSL falhou com `UtilBindVsockAnyPort: socket failed`; não havia
parser JavaScript Python instalado. A sintaxe JS e as interações da interface
ficam pendentes para Windows/browser nativo.

### Comparação objetiva controlada em WSL2

Um smoke benchmark de aproximadamente 1 s usou snapshot real do
`TelemetrySampler`/`MusicalTelemetryMapper` do WSL2, seed 2026 e os mesmos eventos
de origem para a formação legada e para a camada avançada. O aquecimento durou
0,827 s e o comparador encontrou seis dimensões aceitas: `dynamics`, `energy`,
`rhythmic_density`, `syncopation`, `tension` e `transition_pressure`. As
atribuições escolhidas foram Lead GM 70/Bassoon, Keys GM 19/Church Organ, Bass
GM 36/Slap Bass 1, Pad GM 94/Pad 7 (halo) e percussão no canal 10. Todos os
presets aparecem como não verificados pelo SoundFont deste host.

| Medida da frase controlada | Formação legada | Orquestração |
|---|---:|---:|
| Eventos de origem / emitidos | 28 | 27 |
| Keys | 16 | 15 |
| Bass | 8 | 8 |
| Pad | 4 | 4 |
| Índices de programas observados | 4/35/89 legados | 19/36/94 selecionados |
| Dimensões usadas pelo seletor | — | 6 |
| Eventos descartados | — | 1 retrigger próximo do mesmo pitch |
| Descartes por polifonia global/perfil | — | 0 / 0 |

O resultado incluiu 11 pitches MIDI distintos em Keys após ajuste de tessitura,
quatro em Bass e três em Pad. O único evento rejeitado foi um retrigger de Keys
do mesmo pitch em intervalo abaixo do perfil; a intenção musical desse evento
precisa de avaliação auditiva. Os nomes GM solicitados não são presets
confirmados em SoundFont. O smoke benchmark não reproduz áudio nem avalia
qualidade musical.

#### Sessão integrada headless de 30 minutos

Concluída em `/tmp/phase9-integrated-30min-complete.jsonl`, com 180 checkpoints
sincronizados a cada 10 s, além dos registros de início, comparação controlada e
encerramento. A duração observada foi **1.800,99 s** e `target_reached=true`. O
processo utilizou coletores reais do escopo WSL2, composição autônoma,
orquestração, sequenciador e scheduler. O sink silencioso contou eventos e não
abriu FluidSynth, DSP, PortAudio ou dispositivo; não houve áudio audível nem
avaliação humana.

| Medida integrada | Resultado observado | Limite |
|---|---:|---|
| Passos agendados / ignorados | 9.547 / 0 | Sessão headless, relógio monotônico |
| Eventos note-on / note-off | 1.803 / 1.803 | 4 note-ons tardios foram descartados |
| Atraso p95 / máximo de despacho | 6,40 ms / 129,80 ms | O máximo superou o ritmo de um passo; sem áudio não mede estalo audível |
| Estado ao fim | 0 notas ativas, 0 pendentes | 1 note-off foi forçado no encerramento para liberar voz ativa |
| Falhas do compositor / sequenciador | 0 / nenhuma | Nenhum erro registrado |
| Polifonia máxima observada no sink | 6 notas | Limite configurado de 24; não é polifonia do sintetizador |
| Planejamento p50 / p95 / p99 / máximo | 0,924 / 1,436 / 2,533 / 3,758 ms | 151 amostras reportadas |
| Candidatos avaliados / operações | 13.462 / 20.096 | Totais do motor nesta sessão |
| CPU do processo, média / p95 / máximo | 12,78% / 15,39% / 15,90% de um núcleo | Amostragem do processo, não custo de áudio em tempo real |
| RSS, inicial / média / máximo | 25.821.184 / 47.990.556 / 48.889.856 bytes | Cresceu durante o aquecimento e permaneceu estável no trecho final |
| Threads do processo | 16 em todos os checkpoints | Observação no WSL2 |

Foram registradas 1.803 notas: Lead 1.755, Drums 24, Keys 12, Bass 8 e Pad 4;
18 pitches distintos para Lead, 398 repetições consecutivas e sequência máxima
de 7 pitches iguais. O relatório contém também intervalos, durações e
velocities. O compositor chegou à frase 149; nos snapshots amostrados, foram
observados graus de acorde 1, 2, 4, 5, 6 e 7 e 11 rótulos de transformação de
motivo. O último snapshot mostrava a sequência de pitches `[67, 64, 64, 64]`,
intervalos `[-3, 0, 0]`, durações de 4 passos e quatro transformações recentes
`repeat`. Os snapshots de motivos se sobrepõem e não equivalem a uma contagem
exata de motivos únicos durante toda a sessão.

A seleção terminou em Solo. Dos 180 checkpoints, 177 registraram Solo, 2 uma
formação de cinco papéis e 1 uma formação vazia durante o início, antes do
aquecimento. A dimensão `texture_density` ficou baixa no WSL2; isso não demonstra
resposta auditivamente perceptível nem comportamento sob carga pesada. A camada
acumulou 2.967 eventos descartados pelos limites. Os contadores específicos
registraram zero descartes por polifonia, espaçamento ou retrigger de percussão
e 4 duplicatas simultâneas de channel/pitch.

Após o aquecimento, as dimensões musicais aceitas incluíram energia, dinâmica,
densidades rítmica e textural, síncope, tensão, complexidade harmônica,
estabilidade e pressão de transição. CPU, memória, processo, sistema, rede,
`linux_diskstats`, `linux_pressure`, capacidade e I/O de armazenamento estavam
disponíveis pelo ambiente convidado. GPU, bateria, sensores, inventário de RAM e
Linux perf estavam indisponíveis; os backends AMD e Intel foram marcados como
não suportados. `brightness`, `melodic_activity` e `novelty` permaneceram em
aquecimento e não entraram no seletor. Esses contadores pertencem ao WSL2, não
ao Windows nativo.

#### Comparação controlada de eventos

A comparação usou seed 2026, os mesmos 28 eventos-fonte e o mesmo snapshot real
do mapper. O modo legado produziu 28 eventos; a camada avançada emitiu 27,
limitando um retrigger próximo do mesmo pitch. Não houve descarte por polifonia.
Ela escolheu índices GM 70 (Bassoon) para Lead, 19 (Church Organ) para Keys, 36
(Slap Bass 1) para Bass, 94 (Pad 7/halo) para Pad e canal GM 10 para percussão.
Na frase, houve 11 pitches distintos em Keys, 4 em Bass e 3 em Pad. Todos os
programas aparecem como catalogados, porém não verificados por SoundFont; não
são evidência de presets efetivamente carregados ou de som.

O JSONL guarda acordes, objetivos, motivos, formações, dimensões, scheduler,
eventos e recursos. O note-off forçado no encerramento foi seguido por zero
notas ativas e zero itens pendentes; o estado foi liberado, embora o encerramento
não tenha sido totalmente natural.

Tentativas preparatórias anteriores foram encerradas para completar os diagnósticos
de limite de retrigger de percussão e as estatísticas de acordes/motivos. Os arquivos
parciais `/tmp/phase9-integrated-30min.jsonl` (checkpoints até 160,58 s) e
`/tmp/phase9-integrated-30min-final.jsonl` (checkpoints até 20,9 s) não têm
`session_end` e não contam como o benchmark de 30 minutos. A sessão registrada
acima usa a implementação e o formato de relatório finais.

### Critérios de aceite da Fase 9

| Critério | Situação nesta revisão |
|---|---|
| Catálogo GM 0–127 e catálogo separado de percussão 35–81 | Implementado e coberto pelos testes; disponibilidade real depende do SoundFont |
| Perfis tipados para os 128 programas | Implementados como heurísticas de família/programa, não como medições acústicas |
| Seleção procedural e uso de telemetria elegível | Exercitados com dados reais do WSL2; resposta sob cargas reais variadas e percepção auditiva pendentes |
| Formações dinâmicas e novos papéis | Parcial: seleciona entre as cinco fontes existentes; não gera contramelodias ou linhas independentes adicionais |
| Gerenciamento seguro de canais e programas | Coberto por testes/headless; seleção efetiva de preset e CC ainda requer FluidSynth/SoundFont nativos |
| Vozes, contraponto e redução de cruzamentos | Parcial: ajuste de tessitura/voice leading e contadores; não gera contraponto; o comparativo controlado manteve 2 cruzamentos |
| Articulação, expressão e mixagem | Parcial: duração, velocity e CC por canal; gestos avançados e DSP/stems por papel não implementados |
| Compatibilidade com o compositor anterior e modo opt-in | Atendido pelos testes; feature permanece desligada por padrão |
| API e dashboard de diagnóstico | Rotas cobertas pela suíte; sintaxe/interação JavaScript pendente de navegador nativo |
| Testes automatizados e benchmark objetivo | 486 passaram, 1 skip ambiental; smoke controlado e sessão integrada headless de 30 min concluídos |
| Sessão sem atrasos | Não atendido: 4 note-ons tardios descartados, máximo 129,80 ms; áudio real não foi exercitado |
| Validação nativa e auditiva | Bloqueada neste WSL2; deve ocorrer em Windows nativo e as pendências históricas permanecem na Fase 14 |

Assim, a implementação de software e a sessão headless estão documentadas, mas
**o aceite integral da Fase 9 permanece pendente** de revisão humana, validação
nativa e decisão sobre a expansão real dos papéis musicais. Nenhuma Fase 10 foi
iniciada.

## Fase 10 — gêneros musicais avançados

**Data:** 2026-12-07. **Ambiente:** WSL2, Python 3.12.3, `.venv` existente (`uv` ausente
do PATH nesta sessão; nenhuma dependência adicionada; `uv.lock` inalterado).
**Base:** `develop` = `df4e135` (contém F8 `8a80dd0`, F8.1 `23d5203`, F9 `fc85cec`;
conteúdo idêntico à ponta da F9). **Branch:** `feat/advanced-musical-genres`, sem commit.

### Verificações

| Comando | Resultado |
|---|---|
| `pytest -q` (baseline antes da F10) | 487 passed, 0 skip (o teste de socket antes pulado passou) |
| `pytest -q` (final) | 551 passed (64 novos em `tests/test_genres.py`) |
| `ruff check .` | sem erros |
| `ruff format --check` nos arquivos alterados | OK |
| `compileall src tools` | OK |
| `git diff --check` | OK |
| `node --check web/script.js` (Node 24.22.1 do driver Playwright) | OK, somente sintaxe |

### Comparação controlada (fixtures rotulados, não telemetria)

`tools/phase10_benchmark.py compare --seeds 6 --phrases 4`: 8 gêneros × 3 níveis fixos
× 6 seeds × 4 frases. Resultado (nível médio) mostrou diferenças além de BPM/timbre:
vocabulário (Lo-Fi 6/9·m9·m11, ext. 76%; Jazz 7·m9·7b9, ext. 54%, dominantes
secundárias/tonicização/trítono; Rock power/maj, ext. 9%; Metal power/min, ext. 2%;
Classical tríades/7ª, ext. 0%), métricas (Metal 4/4, 7/8, 5/4, 12/8; Classical/Orchestral
compostos), swing (Lo-Fi 3/5, Jazz 2/3), polirritmia (Ambient/Metal 3:2 e 4:3,
Electronic 3:2), articulações (palm mute Metal, tremolo/glissando Orchestral,
trinado/ornamento Classical, vibrato/portamento contados como indisponíveis),
cruzamentos melodia/contramelodia 0. Planejamento p95 7–14 ms, máx. 23 ms.
Diversidade estatística não é afirmação de qualidade auditiva.

### Sessão headless de 30 min, telemetria real, modo automático

Coletores reais, mapeador, `GenreComposerEngine`, sequenciador e scheduler; sink
silencioso (sem FluidSynth/PortAudio). 1803 s, 180 checkpoints, alvo atingido;
falhas 0, lacunas 0; note-ons/offs 1905/1905; tardios descartados 0; retriggers 0;
IDs duplicados 0; ativas após stop 0; 4 note-offs forçados no shutdown.
Scheduler p95 0,94 ms, máx. 20,9 ms. CPU (um núcleo) média 9,31%, p95 11,7%,
máx. 22,0%; RSS máx. 49,7 MB, crescimento 16,8 MB; 16 threads; fila máx. 44
eventos. Planejamento total p50/p95/p99/máx 4,89/8,14/11,45/12,90 ms (harmonia
p95 6,65; melodia 0,88; reharmonização 0,14; orquestração 0,10; articulação 0,41).

Host ocioso ⇒ seletor ficou em Ambient (110 de 113 frases), formação de 2 linhas em
178/180 checkpoints, 0 solos; distribuição pad 67,9%, melodia 27,9%. Comparado à F9
(Lead 97,34%, 177/180 Solo), há acompanhamento esparso em vez de solo; porém esta
sessão **não valida os oito gêneros**.

### Sessões curtas por gênero (120 s cada, manual, telemetria real)

| Gênero | Compasso | ♩/min | Note-ons=offs | Tardios | Sched máx (ms) | CPU % | Plan p95 (ms) | Papéis com notas |
|---|---|---|---|---|---|---|---|---|
| Lo-Fi | 4/4 | 69 | 279 | 0 | 5,3 | 8,5 | 10,1 | harmony, melody, bass |
| Jazz | 4/4 | 145 | 747 | 0 | 8,6 | 8,5 | 12,4 | melody, bass, harmony |
| Ambient | 3/4 | 56 | 157 | 0 | 20,3 | 8,0 | 5,4 | pad, melody, bass |
| Rock | 4/4 | 100 | 1371 | 0 | 10,3 | 8,8 | 18,7 | harmony, melody, drums |
| Metal | 5/4 (3+2) | 121 | 1658 | 0 | 35,1 | 9,2 | 11,1 | drums, harmony, bass |
| Electronic | 4/4 | 117 | 1199 | 0 | 35,0 | 8,4 | 6,7 | drums, bass, arpeggio, melody |
| Classical | 6/8 | 108 | 437 | 0 | 12,4 | 8,6 | 10,1 | melody, bass, harmony |
| Orchestral | 6/8 | 130 | 663 | 0 | 61,8 | 8,2 | 9,5 | harmony, melody, bass, counter |

Todas sem falhas nem lacunas. Sessões curtas e de uma seed; não equivalem a 30 min
por gênero. Áudio nativo, presets e escuta: não validados (F14).

### Critérios de aceite F10

| Critério | Estado |
|---|---|
| 8 gêneros distintos executados | atendido (headless/estrutural) |
| Harmonia avançada e reharmonização por melodia | atendido |
| 8 métricas, agrupamentos, BPM composto, sem drift | atendido |
| Swing, tercinas, polirritmia 3:2/4:3 | atendido |
| Linhas independentes, contraponto, formação contextual | atendido; validação auditiva pendente |
| Articulações | parcial: vibrato/portamento/pitch bend/CC64 indisponíveis (fallback explícito) |
| Humanização determinística limitada | atendido |
| Telemetria real/fallback, compatibilidade, diagnósticos preservados | atendido |
| Validação nativa/auditiva | não realizada (F14) |

## Fase 11 — composição de longo prazo

**Escopo:** validação headless em WSL2, com o sink silencioso da F9. Não houve
síntese, dispositivo de áudio, Windows nativo nem escuta humana. **Nada abaixo
comprova qualidade sonora.** As comparações com a F10 não são A/B: carga,
gêneros e configuração diferem.

### Verificações

| Verificação | Resultado |
|---|---|
| `pytest` | 635 passed (551 da F10 + 84 novos em `tests/test_longform.py`), 0 skip |
| `ruff check` (src, tests, tools) | sem erros |
| `ruff format` | aplicado só aos arquivos alterados |
| `compileall` | OK |
| `git diff --check` | OK |
| `node --check` do `script.js` (Node do Playwright) | OK; só sintaxe, sem teste de interação |
| `uv sync --locked`, `uv lock --check` | não executados: `uv` ausente no PATH; nenhuma dependência nova e `uv.lock` intocado |

### Avaliação objetiva controlada

Comando: `tools/phase11_benchmark.py evaluate --seeds 4 --phrases 48 --minutes 3`.

**Condições:** 8 gêneros × 4 seeds = 32 execuções de 48 frases. As seeds pares
rodaram sem telemetria (fallback neutro explícito) e as ímpares com uma fixture
rotulada calma/agitada. A última seed de cada gênero recebeu uma troca manual de
gênero no meio da execução.

**Resultados:**
- 119 composições iniciadas e 91 concluídas.
- Formas usadas: arc 26, progressive 16, cyclic 15, ternary 14, free 13, rondo
  11, variations 10, ternary_expanded 8, binary 6.
- Seções produzidas: exposição 109, contraste 82, variação 61, reexposição 56,
  desenvolvimento 42, introdução 40, resolução 39, clímax 32, coda 23,
  transição 8.
- Houve modulação ou mudança de modo nas 32 execuções, e mudança de compasso em
  22.
- Similaridade do retorno temático (célula realizada contra o tema): mediana das
  medianas por execução 0,986. O tema é escrito literalmente e depois ajustado à
  escala; esse valor mede identidade, não qualidade.
- Melodia: no máximo 28,7% das notas em qualquer execução (na F9 eram 97,34%).
- 0 falhas.
- Tempos do planejamento:

  | Etapa | p95 máximo entre execuções | Máximo |
  |---|---|---|
  | Frase completa | 24,0 ms | 39,2 ms |
  | Diretor por frase | 6,1 ms | 11,9 ms |
  | Planejamento estrutural (por composição) | — | 11,8 ms |
  | Seção | 0,65 ms | 1,7 ms |
  | Desenvolvimento temático | 0,19 ms | 1,5 ms |

  O checkpoint (cópia do diretor) custou p50 1,37 ms e p95 2,09 ms em 60 frases
  orchestral.

### Sessão integrada de 60 min, telemetria real, modo automático

Seed 0, 6 minutos-alvo por composição, checkpoints JSONL a cada 10 s.

| Métrica | Resultado |
|---|---|
| Duração | 3.604,9 s (alvo atingido), 360 checkpoints |
| Falhas / lacunas / falhas do sequenciador | 0 / 0 / nenhuma |
| Note-ons / note-offs | 8.087 / 8.087; 0 notas ativas após parar |
| Note-ons atrasados descartados | **3** |
| Atraso de despacho | p95 2,72 ms, **máximo 160,2 ms** |
| CPU (um núcleo) | média 11,6%, p95 17,1%, máximo 19,5% |
| RSS | máximo 49,5 MB; cresceu 17,4 MB no total e 0,25 MB na segunda metade |
| Eventos pendentes no motor | p50 38, p95 85, máximo 158 |
| Planejamento por frase | p50 7,1 ms, p95 16,7 ms, p99 27,6 ms, máximo 39,2 ms |
| Diretor | p95 3,7 ms, máximo 11,4 ms |
| Planejamento estrutural | p95 10,5 ms (17 amostras) |
| Composições | 17 iniciadas, 16 concluídas, todas sem reiniciar a aplicação |
| Gêneros | lofi → ambient (1 troca automática); depois ambient |
| Seções concluídas | 87 |
| Modulações | 16 estruturais (pivô) e 27 mudanças de modo; 43 confirmadas |
| Mudanças de compasso | 14 |
| Mudanças de andamento | 83 |
| Retornos temáticos | 67 de 67 reconhecíveis (≥ 0,7) |
| Transformações | combinação 16, variação melódica 14, aumentação 7, inversão 7, ornamentação 7, deslocamento 7, diminuição 6, extensão 5, variação rítmica 5, fragmentação 3, retrogradação 2 |
| Participação das notas | pad 35,6%, melodia 25,0%, arpejo 14,4%, baixo 10,8%, harmonia 10,5%, bateria 3,5%, contracanto 0,16% |
| Horizonte de telemetria | "local" em todos os 360 checkpoints: com o PC ocioso, nenhuma mudança persistente nem estrutural foi confirmada, e as adaptações estruturais não foram exercitadas com telemetria real |

**Possível regressão.** Durante essa sessão eu rodei em paralelo a suíte de
testes (com `nice`), o Ruff, compileall e uma busca de disco que interrompi.
Para separar as causas, rodei a sessão de controle abaixo sem carga paralela, e
ela não teve descartes. O p95 continua acima do da F10 (0,94 ms) e a causa não
foi isolada; fica registrado como possível regressão.

### Sessão de controle de 10 min, sem carga paralela, modo automático

| Métrica | Resultado |
|---|---|
| Duração | 601 s |
| Falhas / lacunas | 0 / 0 |
| Note-ons / note-offs | 1.477 / 1.477 |
| Note-ons atrasados descartados | 0 |
| Atraso de despacho | p95 2,76 ms, máximo 12,4 ms |
| CPU | média 8,9% |
| RSS | máximo 48,5 MB |
| Planejamento por frase | p95 9,7 ms |
| Composições | 4 iniciadas, 3 concluídas |
| Modulações confirmadas / mudanças de compasso | 8 / 4 |

### Sessões curtas por gênero (90 s, modo manual, telemetria real, seed 2, 1 minuto-alvo)

| Gênero | Note-ons = note-offs | Descartados | Atraso p95 / máx (ms) | CPU % | Plano p95 (ms) | Melodia | Composições iniciadas / concluídas |
|---|---|---|---|---|---|---|---|
| lofi | 545 | 0 | 0,57 / 9,4 | 8,7 | 14,7 | 17,4% | 1 / 1 |
| jazz | 829 | 0 | 1,23 / 9,6 | 8,9 | 12,3 | 28,9% | 2 / 1 |
| ambient | 185 | 0 | 0,72 / 5,3 | 8,6 | 6,7 | 29,9% | 1 / 1 |
| rock | 1.962 | 0 | 0,67 / 13,1 | 9,4 | 17,2 | 12,6% | 2 / 1 |
| metal | 1.628 | 0 | 1,05 / 15,8 | 9,2 | 23,2 | 19,8% | 1 / 1 |
| electronic | 1.743 | 0 | 1,58 / 54,2 | 9,2 | 10,7 | 10,3% | 2 / 1 |
| classical | 477 | 0 | 2,28 / 10,6 | 10,1 | 15,2 | 34,0% | 2 / 1 |
| orchestral | 1.097 | 0 | 1,01 / 10,2 | 9,4 | 17,0 | 11,1% | 2 / 1 |

Todas tiveram 0 falhas e 0 lacunas. As sessões são curtas, com uma única seed, e
não validam qualidade auditiva.

### Comparação histórica com a F10 (não é A/B)

| Indicador | F10 (30 min) | F11 (60 min) | F11 controle (10 min) |
|---|---|---|---|
| CPU média | 9,3% | 11,6% | 8,9% |
| RSS máximo | 49,7 MB | 49,5 MB | 48,5 MB |
| Planejamento p95 | 8,1 ms | 16,7 ms (regressão) | 9,7 ms |
| Scheduler p95 | 0,94 ms | 2,72 ms (regressão) | 2,76 ms (regressão) |
| Scheduler máximo | 20,9 ms | 160,2 ms (com carga paralela) | 12,4 ms |
| Note-ons descartados | 0 | 3 (com carga paralela) | 0 |

### Critérios de aceite da F11 (estado honesto)

- **Atendidos com evidência de teste e headless:**
  - planejamento hierárquico, identidade, nove formas procedurais e seções com
    objetivos;
  - memória temática limitada;
  - desenvolvimento e retorno temático medidos;
  - modulação contextual com preparação, transição e confirmação;
  - cadências estruturais;
  - mudança métrica com pulso preservado;
  - andamento por compasso;
  - dinâmica com velocity e expressão separadas;
  - formação por seção;
  - transições de gênero com retração segura;
  - ciclo de vida com novas composições sem reiniciar;
  - limites de memória;
  - compatibilidade e preservação de diagnósticos.
- **Parciais:**
  - contraponto: só imitação limitada, sem cânone ou fuga;
  - rubato: só por compasso;
  - reinterpretação harmônica: só por pivô;
  - adaptação persistente e estrutural por telemetria: só em teste controlado,
    porque não ocorreu com o PC ocioso.
- **Não atendidos nesta fase:** validação auditiva e nativa, e validação com
  `uv`.
- **Regressões registradas:** planejamento por frase e atraso p95 do scheduler,
  ambos com causa não isolada.

## Fase 12 — dashboard, controles e experiência do usuário

Ambiente: Ubuntu 24.04 em WSL2, CPython 3.12, `.venv` do projeto (`uv` ausente do
PATH). Navegador: Chromium headless shell 1248 via playwright-core 1.57 (Node do
driver Playwright). O áudio ficou **desativado** (`PC_MUSIC_AUDIO_BACKEND=disabled`)
porque não há dispositivo validado no WSL. Medidores, forma de onda e espectro
foram verificados só por teste unitário com bloco PCM sintético e pelo estado
"indisponível" no navegador. Não houve validação com áudio real.

### Testes automatizados

| Verificação | Resultado |
|---|---|
| `pytest` (suíte inteira) | 663 passaram |
| `tests/test_dashboard.py` | contratos, validação, segurança (origem, cliente remoto, Host/DNS rebinding, corpo grande), mixer (ids estáveis, só canais alterados, mute em `AudioEngine` real com synth falso solta a nota e bloqueia novas), playback, histórico sem interpolação, PCM, linha do tempo limitada, ajustes de longo prazo |
| `tests/browser/dashboard_browser_test.cjs` | 20/20 em Chromium real: 8 áreas, 12 dimensões, nenhum valor exibido para métrica não disponível, pausa/retomada/parada confirmadas pela API, volume e mudo, solo/mute do mixer conferidos em `/api/mixer`, catálogo (128 programas, percussão, filtro de família = 8), eventos despachados, limiter protegido, nenhuma requisição externa, 390 px sem overflow, nenhum erro de console |
| Capturas | `docs/screenshots/phase12/` (geradas pelo teste de navegador contra o servidor real) |

### Sessões de 30 min, telemetria real, gêneros automáticos + longo prazo

As duas sessões rodaram em sequência, sem carga paralela. CPU e RSS foram lidos
de `/proc` fora do servidor. As duas fizeram uma requisição a `/api/performance`
a cada 10 s. Na sessão "com dashboard", um Chromium headless manteve o painel
aberto e trocou de área a cada 20 s (89 trocas), exercitando todos os pollers.

| Métrica | Sem dashboard | Com dashboard |
|---|---|---|
| Duração / amostras | 1.800,9 s / 180 | 1.800,8 s / 180 |
| CPU do processo (% de um núcleo) média / p95 / máx | 10,61 / 12,49 / 14,39 | 11,32 / 12,70 / 13,89 |
| RSS inicial → máximo | 62,6 → 81,0 MB | 65,8 → 84,3 MB |
| Crescimento de RSS na 2ª metade | 0,39 MB | 0,26 MB |
| Note-ons / note-offs (5 ativas ao fim) | 4.588 / 4.583 | 4.592 / 4.587 |
| Note-ons atrasados descartados | **4** | **4** |
| Atraso de despacho p95 / máx | 1,96 / 96,7 ms | 2,64 / 115,5 ms |
| Passos agendados / pulados | 7.901 / 0 | 7.902 / 0 |
| Planejamento por frase p50 / p95 / máx | 6,6 / 15,8 / 28,1 ms | 6,3 / 12,4 / 23,8 ms |
| Lacunas / falhas de planejamento | 0 / 0 | 0 / 0 |
| Composições iniciadas / concluídas | 9 / 8 | 9 / 8 |
| `/api/performance` p95 | 8,4 ms | 9,5 ms |
| Navegador: requisições / falhas / erros de console | — | 4.492 / 0 / 0 |
| Navegador: heap JS primeiro → último | — | 9,5 → 4,7 MB (sem crescimento) |
| Navegador: nós DOM máx | — | 4.015 |

Leitura:
- O painel aberto custou cerca de **+0,7 ponto percentual** de CPU de um núcleo
  em média, e o RSS teve o mesmo perfil (o deslocamento de ~3 MB está presente
  desde o início). Não houve crescimento de memória na segunda metade em
  nenhum dos dois casos.
- Os **4 note-ons descartados e máximos de ~100 ms aparecem também sem o
  dashboard**, portanto não são causados por ele. Isso confirma que a possível
  regressão de atraso registrada na F11 continua presente sem carga paralela.
  A causa segue não isolada.
- O p95 de atraso foi um pouco maior com o painel (2,64 contra 1,96 ms). Com
  uma única execução de cada, isso não distingue efeito do painel de variação
  entre execuções.

Ferramentas: `tools/phase12_session.py` e `tools/phase12_dashboard_driver.cjs`.

## Fase 13 — gravação, exportação e render offline

Ambiente nativo: Windows 11, Python 3.12.10, FluidSynth 2.6.3 (binário oficial),
MuseScore General, WASAPI (índice 20), 48 kHz, bloco de 1024. Linux: WSL2,
Python 3.12, `AUDIO_BACKEND=disabled`, salvo indicação em contrário.

### Testes automatizados

- Suíte: **825 passaram, 1 ignorado** (`metal` não tem melodia principal nas
  frases amostradas). Antes da fase eram 812.
- `ruff check`: limpo. `ruff format --check`: 8 arquivos fora do padrão, os
  mesmos 8 do HEAD (pré-existente, fora do escopo da fase).
- Navegador, área Gravações (`tests/browser/recordings_browser_test.cjs`):
  - Chromium 156 no Linux: 9/9;
  - **Edge 158 no Windows contra o servidor nativo: 9/9**. Nesse servidor há
    SoundFont, então o passo de WAV offline concluiu um render real.
  - Firefox e WebKit: não testados.

### Benchmarks do scheduler (WSL2, headless, sonda com estruturas limitadas)

| Execução | p50 | p95 | p99 | máx | CPU | RSS após 2 min | gen2 durante a música |
|---|---|---|---|---|---|---|---|
| A2, limpo, sem gravação (30 min) | 0,138 ms | 0,237 ms | 0,314 ms | 2,7 ms | 0,46 % | +1,12 MB | 11,5 ms |
| B2, diário (30 min) | 0,182 ms | 0,375 ms | 0,532 ms | 39 ms¹ | 0,96 % | +1,62 MB | 18 ms |
| C2, diário + WAV (60 min) | 0,204 ms | 0,421 ms | 0,579 ms | 59 ms¹ | 4,14 % | +1,75 MB em 58 min | 29 ms |

- 0 notas descartadas nas três execuções.
- Overhead da gravação no p95: +0,14 ms (diário) e +0,18 ms (diário + WAV).
- CPU: +0,5 ponto (diário) e +3,7 pontos (WAV).
- C2: WAV de 3600,17 s, consistente, 0 blocos perdidos, fila com máximo de
  2/1024. `offer()` p50 80 µs, p99 205 µs.
- ¹ Máximos de B2/C2 no início: em parte, o cálculo de proveniência dentro do
  `start()` (~72 ms de GIL, **corrigido**: agora roda numa thread) e, em
  parte, um artefato de ordem na sonda (corrigido). A primeira execução A, com
  interferência da suíte de testes, foi descartada e preservada.
- B2 tem um atraso de 29,6 ms em t = 1562 s **sem GC sobreposto: causa não
  identificada.**
- As maiores pausas de GC (47–75 ms, gen2) ocorrem **depois** do fim da
  música, na montagem do modelo. Correlação pausa ↔ atraso feita com
  `correlate()`. Os limiares do GC não foram alterados.

### Memória

- Diagnóstico com tracemalloc + censo (não usado como referência de
  desempenho): o degrau de RSS em ~780 s veio da própria lista do censo e da
  retenção do alocador (de 2,5 para 7,2 MB livres retidos). Memória Python
  rastreada: ~9,6 MB.
- A/B controlado (40 min simulados): a gravação adiciona uma constante de
  ~1,9 MB rastreados (~22 mil objetos); o platô é igual ao da execução sem
  gravação. O crescimento nos dois casos vem do deque do scheduler, limitado a
  8192. O mapa `_ids` do diário é limitado.
- A gravação incremental mantém a memória limitada: WAV e diário vão para o
  disco em blocos, e as filas são limitadas.

### Exportação MIDI por gênero

- 24 execuções (8 gêneros × 3 seeds, relógio simulado com espera pelo
  planejador): 0 problemas.
- Checagens:
  - toda note-on tem a sua note-off;
  - os ticks não derivam;
  - os programas conferem;
  - leitura independente com `mido`.

### Nativo (Windows): API ao vivo

Executado **antes** das correções de bateria e de melodia, portanto com
bateria muda e melodia quase inaudível; os níveis abaixo refletem isso.

- Três sessões de ~40 s com o áudio do dispositivo em pcm16 (TPDF), pcm24 e
  float32, todas com pausa:
  - quadros pausados contados e omitidos;
  - 0 blocos perdidos e 0 amostras em fundo de escala;
  - maior salto entre amostras ≤ 0,0153;
  - WAV consistente.
- Cancelamento descarta o áudio. Erros:
  - 409 ao parar sem gravação ativa;
  - 422 para escopo inválido;
  - 422 para travessia de caminho.
- Exportações concluídas: MIDI tipo 1, tipo 0, planejado e por linha (todos
  `MThd`); WAV seco 24 bits; WAV processado float; WAV 44,1 kHz mono 16 bits;
  6 stems. Cancelamento de job: `cancelled`.
- **Defeitos encontrados aqui:** o stem de percussão saiu mudo (pico 0,0) e o
  de melodia, quase mudo (pico 0,0003). Ver "Correções" abaixo.

### Nativo (Windows): recuperação após falha

O servidor foi encerrado à força (`Stop-Process -Force`) com a gravação
`rec-20261208-224031-68b4c1` ativa e depois reiniciado.

- Gravação listada como `interrupted`, com os dois avisos.
- Áudio recuperado até o último bloco gravado em disco: 721,37 s em pcm24,
  consistente, pico 0,080, 0 amostras em fundo de escala, maior salto 0,0153.
- O diário terminou numa linha completa.
- A exportação MIDI após a falha concluiu, com o aviso "diário incompleto".

### Nativo (Windows): render offline (`tools/phase13_native_render_check.py`)

Executado com as correções de bateria e de melodia.

- **Tempo:** sonda de 16 notas, erro de onset de **3,56 ms constante** em todas
  as notas. Isso é um deslocamento fixo (ataque do sample/limiar do detector),
  sem deriva.
- **Seis gêneros** (lofi, orchestral, metal, rock, jazz, ambient), 2 min cada,
  cada um em três variantes:
  - seco 48 kHz pcm24;
  - processado 48 kHz pcm24;
  - seco 44,1 kHz pcm16 mono.
- Resultados nas 18 renderizações:
  - **0 amostras em clipping** e WAV consistente;
  - caudas entre 0,09 e 2,1 s;
  - velocidade de 20× a 140× o tempo real.
- A percussão soa nos stems (por exemplo, lofi: pico 0,017; metal: 0,043).
- **Soma dos stems × mixagem** (seco, float32, 6 linhas):
  - resíduo de −44,9 dB RMS e pico de 2,1·10⁻⁴;
  - antes da correção da origem: −5,1 dB;
  - não é bit-exato, e a causa residual não foi isolada.
- **Render concorrente com a música tocando:** stems de uma gravação de 721 s
  levaram 53,5 s, com **0 underruns novos**.

### Nativo (Windows): latências (sessão de ~20 min, diagnóstico de áudio ligado)

Cada camada mede uma coisa diferente:

| Camada | Medida | Valor |
|---|---|---|
| Despacho (scheduler → fila) | atraso em relação ao deadline | p95 15,1 ms, máx 58,1 ms, 0 descartes |
| Aplicação no synth (fila → bloco PCM) | `command_to_render` | p95 16,0 ms, máx 63,0 ms |
| Bloco teórico | 1024 / 48000 | 21,3 ms |
| Áudio enfileirado | nominal | 64–85 ms (3–4 blocos) |
| Dispositivo | reportada pelo PortAudio | 42,7 ms (não medida) |
| Acústica | — | **não medida** (exige captura externa) |

- Underruns: **1** (1024 quadros) na sessão; **causa não atribuída**, porque a
  API não expõe o instante.
- O p95 de despacho de ~15 ms no Windows, contra ~0,2 ms no WSL, é compatível
  com a granularidade do temporizador do Windows (~15,6 ms). **Não
  comprovado.**

### Correções feitas durante a validação (apresentadas antes de qualquer commit)

1. **Fase 12.1, tipo MIME de JS/CSS/SVG** (`api/server.py`): validado
   nativamente.
2. **Fase 12.1, busca da DLL do FluidSynth** (`audio_engine.py`): validado
   nativamente. O servidor sobe sem o contorno de PATH no launcher.
3. **Proveniência fora do `start()`** (`recording/manager.py`): pico de
   ~72 ms de GIL na partida. Regressão `test_start_does_not_scan_package_metadata`.
4. **Velocidade da melodia** (`music/genres/lines.py`): pré-existente desde a
   F10. Melodia e afirmações temáticas tinham velocidade 0 e saíam com
   velocidade 1–13. Agora as medianas ficam em 53–102.
   **Muda o som ao vivo; precisa de escuta.** Regressão `tests/test_melody_velocity.py`.
5. **Kit de bateria no canal 9** (`audio/synthesizer.py`): pré-existente.
   Após o `sfload`, o FluidSynth 2.6.3 deixava o canal 9 sem preset (pico de
   1 LSB); com banco 128/programa 0, o pico vai a 2215. Afeta **o motor ao
   vivo e o render offline**. **Muda o som ao vivo; precisa de escuta.**
   Regressão `test_init_binds_gm_drum_kit_on_percussion_channel`.
6. **Origem comum dos stems e do MIDI por linha** (`recording/midi_export.py`,
   `renderer.py`): regressão `test_stem_shares_session_origin_so_stems_align_with_the_mix`.
7. **Botões da área Gravações** (`web/js/views/recordings.js`): atualizados
   logo após a confirmação do backend, e não só depois do `loadAll()`.
8. **Testes e ferramentas:**
   - o teste de navegador agora escolhe o link `.mid`;
   - teste de concorrência com produtor limitado (~60× a taxa real; o laço
     sem pausa dependia da carga da máquina);
   - JSON das ferramentas gravado em UTF-8 (no Windows saía em cp1252).

### Não declarado

- Escuta humana do resultado das correções 4 e 5. Elas mudam o som ao vivo.
- Validação nativa prolongada (30/60 min) **com** gravação.
- Latência acústica.
- Origem do underrun único.
- Atraso de 29,6 ms do B2.
- Firefox e WebKit.
- Calibração auditiva dos gêneros.
- Stems PCM em tempo real: os stems são renders offline.
