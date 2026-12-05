# Arquitetura após a Fase 2

## Organização

```text
src/hardware_pulse/
├── application.py               # inicialização e encerramento coordenado
├── config.py                    # AppConfig e MusicConfig validadas
├── contracts.py                 # contratos estruturais existentes
├── api/server.py                # fábrica FastAPI e servidor Uvicorn
├── audio/audio_engine.py        # backend MIDI FluidSynth opcional
├── music/
│   ├── composer_engine.py        # compositor procedural legado, corrigido
│   ├── events.py                 # evento MIDI validado e baseado em beats
│   ├── scheduler.py              # deadlines monotônicos, note-on/off e cancelamento
│   └── sequencer.py              # produtor de passos sem sleeps acumulativos
├── telemetry/system_monitor.py   # coletor legado com ciclo NVML explícito
└── web/                          # dashboard empacotado
```

Os wrappers no diretório raiz preservam os imports e a inicialização antigos. O layout `src/` continua sendo a implementação oficial.

## Fluxo e responsabilidades

```mermaid
flowchart LR
    C[Configuração] --> R[ApplicationRuntime]
    R --> T[SystemMonitor]
    R --> M[ComposerEngine]
    R --> A[AudioEngine MIDI]
    R --> API[FastAPI / Uvicorn]
    M --> Q[MusicalEvent em beats]
    Q --> S[CompositionSequencer]
    S --> D[MusicalScheduler monotônico]
    D --> A
    API --> T
    API -->|snapshot musical coerente| M
    API --> W[Dashboard local]
```

- **Configuração:** `AppConfig.from_env()` continua responsável por host/porta loopback, dispositivo e parâmetros de áudio, SoundFont e logging. Os parâmetros musicais existentes são entregues ao compositor.
- **Composição:** `ComposerEngine` mantém as quatro progressões e os padrões existentes. A seed opcional torna a sequência reprodutível para o mesmo padrão de passos e de saltos.
- **Eventos:** `MusicalEvent` valida identificador, instrumento/canal atribuído, pitch MIDI, velocity e posição/duração positivas em beats antes do envio ao scheduler.
- **Sequenciamento:** `CompositionSequencer` emite passos de semicolcheia contra deadlines absolutos. Quando o produtor perde passos antigos, avança a posição harmônica e descarta a execução musical vencida em vez de gerar uma rajada.
- **Agendamento:** `MusicalScheduler` converte beats em instantes pelo BPM e relógio monotônico, envia note-on e note-off em uma única fila ordenada e limita note-ons atrasados. O backend MIDI é chamado por uma thread worker quando o scheduler está em modo normal.
- **Áudio:** `AudioEngine` mantém o driver MIDI legado, associa cada papel a um canal fixo e oferece CC 123 como liberação de emergência. A cadeia Pedalboard herdada ainda não processa blocos PCM neste projeto; esta fase não implementa esse pipeline.
- **Telemetria:** `SystemMonitor` continua síncrono. A aplicação atualiza o compositor após cada passo e `/api/stats` ainda consulta o monitor por requisição. O sampler compartilhado e desacoplado do sequenciador permanecem para a Fase 3.
- **API/UI:** o endpoint inclui um snapshot imutável do compositor, responde 503 quando a coleta/serialização falha e o dashboard insere textos externos por `textContent`/construção de nós, sem `innerHTML`.

## Ciclo de vida

`ApplicationRuntime` inicializa o monitor, obtém um estado inicial, sobe o servidor e inicia o scheduler/sequenciador. No encerramento, sinaliza cancelamento, para o scheduler, solicita parada do servidor, libera notas, encerra o backend de áudio e chama `SystemMonitor.shutdown()`. A limpeza é idempotente e também ocorre após exceções e `KeyboardInterrupt`. As threads do servidor e do scheduler são não-daemon e recebem join com limite; uma biblioteca nativa bloqueada além do prazo ainda pode impedir o encerramento completo.

O monitor e o runtime chamam `start()` em sequência, mas `SystemMonitor.start()` é idempotente. NVML só é importado/inicializado nesse método. O driver FluidSynth/Pedalboard só é importado ao construir `AudioEngine`.

## Limites e segurança

- O bind padrão da API permanece em `127.0.0.1`; não há autenticação nem proteção para exposição remota. A API não adiciona comandos de controle musical.
- O dashboard não transforma strings vindas do ambiente ou da API em HTML executável.
- Coleta por requisição e atualização musical síncrona podem atrasar o produtor. O scheduler descarta eventos vencidos e não oferece garantia hard real-time.
- Nenhuma biblioteca nativa, DLL, SoundFont ou dispositivo de áudio foi carregado nesta validação. Não se afirma playback, latência do dispositivo ou eficácia audível dos efeitos.
- A matriz de compatibilidade efetivamente validada continua restrita a Ubuntu 24.04.3 em WSL2, x86-64, CPython 3.12.3, headless. Windows nativo e áudio real seguem pendentes.

O modelo de beats, deadlines, política de atrasos, contagem e voicings está em [music-scheduler.md](music-scheduler.md). Evidências e comandos de validação estão em [validation.md](validation.md).
