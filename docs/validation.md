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
