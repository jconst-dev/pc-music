# Arquitetura após a Fase 8

## Organização

```text
src/hardware_pulse/
├── application.py               # inicialização e encerramento coordenado
├── config.py                    # configuração de telemetria, composição, mapeamento e áudio
├── contracts.py                 # interfaces de telemetria, composição e áudio
├── api/server.py                # FastAPI lê snapshots já publicados
├── audio/
│   ├── audio_engine.py          # backend PCM, ciclo de vida e adaptação MIDI
│   ├── synthesizer.py            # FluidSynth offline e programas MIDI existentes
│   ├── pcm.py                    # formato estéreo float32 e contratos imutáveis
│   ├── processor.py              # ganho, proteção, níveis e blocos PCM
│   ├── effects.py                # cadeia DSP stateful Pedalboard
│   ├── buffer.py                 # fila PCM limitada
│   ├── output.py                 # callback PortAudio e enumeração
│   ├── devices.py                # validação de endpoint/taxa/canais
│   └── diagnostics.py            # medições e snapshot de áudio
├── diagnostics.py               # CLI JSON headless sem inicialização de áudio
├── music/
│   ├── composer_engine.py        # compositor procedural, consome Energy/Tension publicados
│   ├── composition/              # planejamento autônomo, memória e geração de frases limitada
│   ├── events.py                 # evento MIDI validado e baseado em beats
│   ├── scheduler.py              # deadlines monotônicos, note-on/off e cancelamento
│   ├── sequencer.py              # produtor de passos sem sleeps acumulativos
│   ├── orchestration/            # catálogo GM, perfis e seleção opt-in de formação
│   └── theory/                   # teoria/análise musical determinística e independente
│       ├── notes.py / intervals.py / scales.py / keys.py
│       ├── chords.py / harmony.py / cadences.py
│       ├── voice_leading.py / modulation.py / counterpoint.py
│       └── rhythm.py / analysis.py
├── telemetry/
│   ├── models.py                 # amostras, estados, capabilities e snapshots imutáveis
│   ├── sampler.py                # workers independentes, histórico e lifecycle
│   ├── musical_mapping.py        # elegibilidade, features, normalização e dimensões musicais
│   ├── system_monitor.py         # fachada de compatibilidade sobre o sampler
│   └── collectors/               # coletores por subsistema, sem inicialização em import
│       └── linux_advanced.py      # PSI, diskstats e perf_event_open opcional
└── web/                          # dashboard local e offline
```

## Extensão experimental da Fase 9

O ramo `feat/advanced-orchestration` adiciona
`music/orchestration/` como camada opt-in entre o compositor autônomo e os eventos
do sequenciador. O pacote separa catálogo GM, perfis heuristicamente descritos,
alocação limitada de canais, percussão e seleção de formação. A aplicação envolve
o compositor existente com `OrchestratedComposerEngine` somente quando a
orquestração está habilitada; o modo padrão e a formação de cinco papéis
permanecem inalterados.

Os eventos preservam IDs e papéis de origem, podendo carregar programa, canal,
articulação e control changes. O worker existente do FluidSynth continua sendo o
único proprietário do estado nativo e recebe seleção de programa, mixagem e notas
em ordem FIFO. O callback de áudio não executa seleção nem planejamento.

O contrato de preset separa catálogo GM de preset efetivamente verificado pelo
SoundFont. Composição, telemetria, API e web continuam no mesmo processo; não
foram introduzidos serviços, bancos de dados ou dependências. A descrição e as
limitações desta extensão estão em [advanced-orchestration.md](advanced-orchestration.md).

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
    S --> MAP[MusicalTelemetryMapper worker]
    MAP --> FE[Features e sinais normalizados]
    FE --> MS[MappingSnapshot imutável]
    MS --> M{Modo selecionado}
    M -->|legacy| LEG[ComposerEngine: Energy / Tension]
    M -->|autonomous| ACP[Worker autônomo: dimensões elegíveis]
    MS --> API
    S --> API[FastAPI]
    LEG --> Q[MusicalEvent em beats]
    ACP --> Q
    Q --> SEQ[CompositionSequencer]
    SEQ --> SCH[MusicalScheduler monotônico]
    SCH --> SY[FluidSynth PCM offline]
    SY --> MX[Mix estéreo agregado]
    MX --> DSP[Pedalboard stateful]
    DSP --> SAFE[Proteção e níveis]
    SAFE --> BUF[Fila PCM limitada]
    BUF --> OUT[Callback PortAudio]
    OUT --> DEVOUT[Dispositivo estéreo]
    DEVOUT --> AD[Diagnósticos de áudio]
    AD --> API
    API --> W[Dashboard local]
```

- **Sampler:** inicia explicitamente com o runtime. Cada coletor tem no máximo um worker e uma coleta em andamento; atrasos pulam deadlines vencidos sem rajadas. Erros de um coletor não encerram os demais. Chamadas de sistema síncronas não podem ser interrompidas de forma portátil; o shutdown usa prazo de join e registra workers que permaneçam bloqueados.
- **Snapshots:** cada publicação é uma visão consistente e imutável do conjunto de medições conhecidas. Métricas preservam seus próprios timestamps, fonte, unidade, escopo, dispositivo e estado. O histórico padrão limita-se a 600 snapshots e não há banco de dados.
- **Mapeamento:** um worker independente processa snapshots pela matriz declarativa da Fase 5, deduplica timestamps e mantém histórico por idade/capacidade. Na Fase 5.1, estatísticas têm caches por série e horizonte com intervalos independentes; agregados de dimensão só são reconstruídos quando suas fontes mudam. Proveniência e idade do resumo permanecem no `MappingSnapshot`; smoothing e degradação continuam atualizando em cada ciclo. Nenhum cálculo ocorre no note-on nem na requisição HTTP.
- **Composição:** a escolha explícita `legacy` mantém `ComposerEngine` e aplica `energy`/`tension`. `autonomous` consome dimensões elegíveis do `MappingSnapshot` (estado, frescor, confiança, qualidade e fonte), prepara frases limitadas fora do caminho de dispatch e devolve apenas eventos prontos ao sequenciador. Dimensões ausentes usam política neutra identificada; snapshots degradados não se tornam atividade. Mudanças persistentes só substituem planos futuros em fronteiras, sem modulação por pico.
- **API:** `/api/stats` lê uma vez os snapshots publicados de telemetria e composição/mapeamento e serializa estado, fontes, unidades, timestamps, janelas, confiança, contribuições, idade e escopo. Não chama coletores nem o mapeador. Antes da primeira publicação, responde com `initialized: false`, capacidades em aquecimento e lista de métricas vazia. A API continua em loopback por padrão.
- **Dashboard:** consome o contrato de snapshots, mostra taxas coletadas pelo sampler, escopo e estado de cada leitura. Não calcula taxas de rede no navegador, não enumera conexões, não usa linhas ou pontos artificiais como medições e permanece local/offline.
- **Provedores Linux avançados:** `linux_pressure` lê PSI/memória comprometida; `linux_diskstats` calcula fila por dispositivo guest; `linux_perf` é opt-in e mede só sua própria thread user-mode com eventos genéricos. Há workers e capabilities independentes. PDH/ETW Windows e provedores de fabricante não estão implementados nesta fase.
- **Diagnóstico headless:** `hardware-pulse-diagnostics` cria sampler e mapeador, serializa snapshots reais/capabilities/regras/features/dimensões/rejeições e encerra os workers. Não instancia compositor, áudio, FluidSynth, Pedalboard ou SoundFont.
- **Monitor legado:** `SystemMonitor` é apenas uma fachada de compatibilidade; sua serialização não inicia coleta. A função de compatibilidade de uso único inicia o sampler explicitamente e espera pela primeira publicação por até dois segundos.
- **Música e áudio:** `ComposerEngine` permanece como alternativa e referência; o modo autônomo reutiliza `music/theory` sem duplicar escalas, acordes, funções, voicings ou contratos de ritmo. `MusicalEvent`, scheduler e cinco papéis MIDI são preservados. FluidSynth gera PCM sem driver; uma thread produtora aplica DSP e alimenta uma fila limitada; o callback apenas copia blocos ou fornece silêncio contado. O mix estéreo é agregado e efeitos não são isolados por instrumento. O scheduler continua best-effort e os comandos são alinhados a blocos, com erro medido e sem garantia sample-accurate.

## Ciclo de vida

`ApplicationRuntime` inicia o sampler, calcula um primeiro mapping, inicia o worker de mapeamento, prepara o buffer inicial do compositor selecionado e sobe API/scheduler/sequenciador. O worker autônomo planeja frases em uma thread limitada; o caminho de passo somente lê eventos prontos. O callback de saída começa após o produtor preparar blocos PCM. No encerramento, sinaliza o runtime, para o scheduler, libera notas, solicita mute suavizado, encerra produtor e stream e fecha os coletores. Threads próprias recebem join limitado. FluidSynth, NumPy, Pedalboard e sounddevice continuam sob inicialização explícita do backend de áudio.

Os caches da Fase 5.1 são limitados pelo limite de séries configurado e por um conjunto fixo de horizontes e dimensões. Expiração/eviction remove histórico, baseline de contador, estado do normalizador e feature cache da série; mudança do escopo do ambiente limpa caches e estado musical temporal. A API serializa o snapshot imutável quando solicitado; o worker não cria dicionários JSON nem serializa features no caminho de atualização.

O conjunto tem 14 categorias de coletor e no máximo um worker ativo por categoria; inventários de intervalo único encerram seus workers após a coleta, e perf desabilitado publica somente o estado da opção. O coletor do processo mede a CPU, RSS, memória virtual e threads do próprio Hardware Pulse; CPU de processo é percentual de um núcleo lógico e pode exceder 100% em execução multicore. Os FDs perf pertencem ao worker e são fechados no shutdown; esse coletor não mede a CPU inteira.

## Limites e segurança

- O bind padrão continua em `127.0.0.1`; não há autenticação nem comandos HTTP de controle musical.
- A coleta usa contadores e sensores agregados. Não lê payloads, conexões, conteúdo de RAM de outros processos, teclas ou credenciais. Partições repetidas são deduplicadas para capacidade, e mountpoints não entram no snapshot.
- WSL2 é identificado como `wsl_guest`. Leituras `/proc`, sysfs, rede, armazenamento, PSI e PMU representam o guest. PMU genérica de uma thread não é apresentada como contador do host. Não há ponte para Windows; ETW e PDH permanecem sem implementação.
- Falta de `pynvml` ou driver NVIDIA é representada como indisponibilidade; capacidades AMD e Intel ficam explicitamente `UNSUPPORTED`. Nenhum valor substituto é gerado.
- A coleta de métricas, scheduler e callback Python são best-effort e não hard real-time; nenhuma precisão sample-accurate é declarada.
- A única plataforma executada continua Ubuntu 24.04.3 em WSL2, x86-64 e CPython 3.12.3. O host não tem FluidSynth, PortAudio, SoundFont verificado ou dispositivo validado; reprodução real não foi comprovada.

Os contratos e métricas estão em [telemetry.md](telemetry.md); regras de elegibilidade e dimensões estão em [musical-mapping.md](musical-mapping.md), e janelas/normalização estão em [signal-processing.md](signal-processing.md). Provedores e limites por plataforma estão em [advanced-telemetry.md](advanced-telemetry.md) e [platform-capabilities.md](platform-capabilities.md). A temporização musical está em [music-scheduler.md](music-scheduler.md); o pipeline de áudio está em [audio-pipeline.md](audio-pipeline.md), DSP em [digital-signal-processing.md](digital-signal-processing.md), dispositivos em [audio-devices.md](audio-devices.md), desempenho em [audio-performance.md](audio-performance.md), e resultados em [validation.md](validation.md).

## Fase 10 — compositor de gêneros (opt-in)

Com `PC_MUSIC_COMPOSER_MODE=autonomous` e `PC_MUSIC_GENRES_ENABLED=true`, `main()`
instancia `GenreComposerEngine` no lugar do `AutonomousComposerEngine` (exclusivo com a
orquestração F9). O engine respeita o mesmo contrato do compositor (`start/stop`,
`apply_mapping_snapshot`, `get_next_step`, `skip_steps`, `bpm`, `get_state_snapshot`),
planeja frases inteiras numa thread própria e entrega eventos já posicionados em ticks
absolutos. O sequenciador de 16 passos passa a ser apenas grade de despacho (240
ticks); compasso e frase vêm do `Meter`. Scheduler, worker de áudio, DSP, captura e
diagnósticos não foram alterados. Detalhes em [musical-genres.md](musical-genres.md).

## Fase 11 — composição de longo prazo (opt-in)

`LongFormComposerEngine` (`music/longform/`) herda o `GenreComposerEngine` e
substitui só o passo que planeja uma frase e a fonte de BPM. Ele não é um motor
paralelo: o `LongFormDirector` toma as decisões estruturais (identidade, forma,
seções, regiões tonais, compasso, andamento, dinâmica, formação, temas e
transições) e as entrega por `PhraseDirective` ao `plan_genre_phrase` da F10, que
continua responsável pelas decisões locais. O sequenciador, o scheduler, o worker
de áudio e os diagnósticos não mudaram. A F9 continua exclusiva com F10/F11; a
análise que justifica isso está em `docs/long-form-composition.md` §1. Módulos:
`identity`, `forms`, `themes`, `tonal`, `tension`, `director` e `engine`.

## Fase 12 — dashboard, controles e experiência do usuário

O painel passou a ser um frontend modular (ES modules nativos, sem framework,
sem CDN) com oito áreas: visão geral, monitor de hardware, estúdio de
composição, mapeamento musical, mixer de instrumentos, motor de áudio,
diagnóstico e configurações. Detalhes em
[frontend-architecture.md](frontend-architecture.md), contratos em
[dashboard-api.md](dashboard-api.md) e uso em
[dashboard-guide.md](dashboard-guide.md).

Serviços novos no backend, todos montados por `ApplicationRuntime` e presos ao
compositor como atributos (`event_timeline`, `line_mixer`,
`playback_controller`):

- `music/event_timeline.py` — `EventTimeline`: registro limitado (600) dos
  eventos entregues pelo sequenciador ao scheduler. O `event_observer` do
  sequenciador agora sempre existe; ele alimenta a linha do tempo e, se
  habilitado, o diagnóstico de eventos da F8.1.
- `music/mixer.py` — `LineMixer`: ids estáveis `line:<papel>`, mute/solo por
  canal MIDI via `AudioEngine.set_channel_muted` (thread dona do
  sintetizador, solta as notas do canal), overrides de CC7/CC10 aplicados pelo
  compositor a partir do próximo passo. Com F9, delega à orquestração.
- `music/playback.py` — `PlaybackController`: play/pause/resume/stop sobre o
  sequenciador; o estado é sempre lido do scheduler e do áudio.
- `AudioEngine`: guarda os 8 últimos blocos PCM pós-DSP e 1200 pares
  (pico, RMS) em `deque` limitados no produtor; expõe
  `get_pcm_observation`, `active_notes_by_channel`, `channel_program_details`,
  `muted_channels` e `current_controls`. FFT e envelope são calculados na
  requisição HTTP, nunca no callback.
- `GenreComposerEngine`: `set_channel_mix_override` e `peek_planned`
  (eventos planejados ainda não despachados).
- `LongFormComposerEngine`: `get_longform_settings`/`update_longform_settings`
  com o momento de aplicação de cada campo, e `cancel_genre_transition`.
- `api/dashboard.py`: as rotas novas, todas locais (cliente loopback, `Host`
  loopback contra DNS rebinding, `Origin` igual ao host quando presente),
  com corpo limitado e validação antes de aplicar.

Scheduler, sequenciador, worker de áudio, DSP e captura F8.1 mantêm os mesmos
contratos. Uma única thread continua dona do FluidSynth.

## Fase 13 — gravação, exportação e render offline

O pacote `hardware_pulse.recording` reaproveita os pontos de observação que já
existiam. Ele não cria uma segunda arquitetura musical nem um segundo gravador
PCM.

```
CompositionSequencer.event_observer ─┐
MusicalScheduler.event_observer ─────┼─ fan-out ─→ RecordingManager ─→ PerformanceJournal ─→ events.jsonl
AudioEngine midi_event_observer ─────┘    (+ LeadEventCapture da 8.1)
AudioEngine callback ─→ extra_recorders ─→ DeviceStreamRecorder ─→ IncrementalWavWriter ─→ audio.wav

events.jsonl ─→ build_model ─→ export_midi  ─→ exports/*.mid
                            └→ render_session (FluidSynthPCM + PCMProcessor próprios) ─→ exports/*.wav
```

- **`smf.py`:** escritor e leitor SMF, somente com a biblioteca padrão.
- **`journal.py`:** diário incremental limitado.
- **`model.py`:** ciclo de vida de cada nota.
- **`midi_export.py`:** exportação SMF tipo 1 e tipo 0.
- **`wavio.py`:** WAV incremental e atômico, inspeção e recuperação de arquivos
  parciais.
- **`renderer.py`:** render offline.
- **`library.py`:** diretórios, manifesto, recuperação e segurança de caminhos.
- **`manager.py`:** controle, escopos e fila de tarefas.
- **`exports.py`:** execução das tarefas.

A API fica em `api/recordings.py` e a interface do painel em
`web/js/views/recordings.js`.

Os compositores expõem `recording_context(step)`, que é uma consulta curta sob
o lock do motor. O scheduler expõe `tempo_anchor()`.

Detalhes em `music-recording.md`, `music-export.md`, `offline-rendering.md` e
`export-api.md`.
