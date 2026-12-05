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

Esta entrega conclui somente a Fase 3. A implementação não foi commitada; a Fase 4 aguarda aprovação explícita.
