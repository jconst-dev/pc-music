# Arquitetura após a Fase 4

## Organização

```text
src/hardware_pulse/
├── application.py               # inicialização e encerramento coordenado
├── config.py                    # configuração validada por categoria/plataforma
├── contracts.py                 # interfaces de telemetria, composição e áudio
├── api/server.py                # FastAPI lê snapshots já publicados
├── audio/audio_engine.py        # backend MIDI FluidSynth opcional
├── diagnostics.py               # CLI JSON headless sem inicialização de áudio
├── music/
│   ├── composer_engine.py        # compositor procedural legado, alimentado por snapshots
│   ├── events.py                 # evento MIDI validado e baseado em beats
│   ├── scheduler.py              # deadlines monotônicos, note-on/off e cancelamento
│   └── sequencer.py              # produtor de passos sem sleeps acumulativos
├── telemetry/
│   ├── models.py                 # amostras, estados, capabilities e snapshots imutáveis
│   ├── sampler.py                # workers independentes, histórico e lifecycle
│   ├── system_monitor.py         # fachada de compatibilidade sobre o sampler
│   └── collectors/               # coletores por subsistema, sem inicialização em import
│       └── linux_advanced.py      # PSI, diskstats e perf_event_open opcional
└── web/                          # dashboard local e offline
```

Os wrappers no diretório raiz preservam imports de versões anteriores. `src/` é a implementação oficial.

## Fluxo e responsabilidades

```mermaid
flowchart LR
    C[Configuração] --> R[ApplicationRuntime]
    R --> T[TelemetrySampler]
    T --> CPU[CPU / memória / rede / disco]
    T --> DEV[GPU / sensores / bateria / sistema / processo]
    T --> LINUX[PSI / diskstats / perf por thread]
    CPU --> S[Snapshots imutáveis e histórico limitado]
    DEV --> S
    LINUX --> S
    S --> M[ComposerEngine]
    S --> API[FastAPI]
    M --> Q[MusicalEvent em beats]
    Q --> SEQ[CompositionSequencer]
    SEQ --> SCH[MusicalScheduler monotônico]
    SCH --> A[AudioEngine MIDI]
    API --> W[Dashboard local]
```

- **Sampler:** inicia explicitamente com o runtime. Cada coletor tem no máximo um worker e uma coleta em andamento; atrasos pulam deadlines vencidos sem rajadas. Erros de um coletor não encerram os demais. Chamadas de sistema síncronas não podem ser interrompidas de forma portátil; o shutdown usa prazo de join e registra workers que permaneçam bloqueados.
- **Snapshots:** cada publicação é uma visão consistente e imutável do conjunto de medições conhecidas. Métricas preservam seus próprios timestamps, fonte, unidade, escopo, dispositivo e estado. O histórico padrão limita-se a 600 snapshots e não há banco de dados.
- **Composição:** o compositor recebe somente `TelemetrySnapshot`, no início e na atualização dos passos. Considera métricas percentuais com estado `AVAILABLE`, renormaliza os pesos entre CPU, memória e média das GPUs disponíveis. Se nenhuma delas estiver disponível, preserva estado, tensão e seção anteriores, marca telemetria como indisponível e não introduz zeros.
- **API:** `/api/stats` lê uma vez `TelemetrySampler.get_snapshot()` e serializa valores, estados, fontes, unidades, timestamps, idade e escopo. Não chama coletores. Antes da primeira publicação, responde com `initialized: false`, capacidades em aquecimento e lista de métricas vazia. A API continua em loopback por padrão.
- **Dashboard:** consome o contrato de snapshots, mostra taxas coletadas pelo sampler, escopo e estado de cada leitura. Não calcula taxas de rede no navegador, não enumera conexões, não usa linhas ou pontos artificiais como medições e permanece local/offline.
- **Provedores Linux avançados:** `linux_pressure` lê PSI/memória comprometida; `linux_diskstats` calcula fila por dispositivo guest; `linux_perf` é opt-in e mede só sua própria thread user-mode com eventos genéricos. Há workers e capabilities independentes. PDH/ETW Windows e provedores de fabricante não estão implementados nesta fase.
- **Diagnóstico headless:** `hardware-pulse-diagnostics` cria somente o sampler, serializa o snapshot e encerra os workers. Não instancia compositor, áudio, FluidSynth, Pedalboard ou SoundFont.
- **Monitor legado:** `SystemMonitor` é apenas uma fachada de compatibilidade; sua serialização não inicia coleta. A função de compatibilidade de uso único inicia o sampler explicitamente e espera pela primeira publicação por até dois segundos.
- **Música e áudio:** progressões, voicings, eventos, scheduler, backend MIDI e semântica de encerramento da Fase 2 permanecem. O compositor não ganha ainda teoria musical geral, mapeamento avançado ou novas estruturas.

## Ciclo de vida

`ApplicationRuntime` inicia o sampler, lê seu snapshot inicial, sobe o servidor e inicia scheduler/sequenciador. No encerramento, sinaliza o runtime, para o scheduler, solicita parada do servidor, libera notas, fecha o backend de áudio e encerra os coletores. Threads próprias não são daemon e recebem join limitado. NVML é importado/inicializado somente no início do seu coletor; seus erros de inicialização e encerramento não são propagados para os demais coletores. FluidSynth e Pedalboard continuam sob inicialização explícita do backend de áudio.

O conjunto tem 14 categorias de coletor e no máximo um worker ativo por categoria; inventários de intervalo único encerram seus workers após a coleta, e perf desabilitado publica somente o estado da opção. O coletor do processo mede a CPU, RSS, memória virtual e threads do próprio Hardware Pulse; CPU de processo é percentual de um núcleo lógico e pode exceder 100% em execução multicore. Os FDs perf pertencem ao worker e são fechados no shutdown; esse coletor não mede a CPU inteira.

## Limites e segurança

- O bind padrão continua em `127.0.0.1`; não há autenticação nem comandos HTTP de controle musical.
- A coleta usa contadores e sensores agregados. Não lê payloads, conexões, conteúdo de RAM de outros processos, teclas ou credenciais. Partições repetidas são deduplicadas para capacidade, e mountpoints não entram no snapshot.
- WSL2 é identificado como `wsl_guest`. Leituras `/proc`, sysfs, rede, armazenamento, PSI e PMU representam o guest. PMU genérica de uma thread não é apresentada como contador do host. Não há ponte para Windows; ETW e PDH permanecem sem implementação.
- Falta de `pynvml` ou driver NVIDIA é representada como indisponibilidade; capacidades AMD e Intel ficam explicitamente `UNSUPPORTED`. Nenhum valor substituto é gerado.
- A coleta de métricas e o sequenciador são best-effort Python. O scheduler não é hard real-time; a execução sem driver não comprova playback, latência de dispositivo ou qualidade audível.
- A única plataforma executada nesta fase continua Ubuntu 24.04.3 em WSL2, x86-64 e CPython 3.12.3. Windows nativo, outros Linux e áudio real não foram validados.

Os contratos e métricas estão em [telemetry.md](telemetry.md); provedores e limites por plataforma estão em [advanced-telemetry.md](advanced-telemetry.md) e [platform-capabilities.md](platform-capabilities.md). A temporização musical está em [music-scheduler.md](music-scheduler.md); resultados de teste e benchmark estão em [validation.md](validation.md).
