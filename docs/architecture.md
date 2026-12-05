# Arquitetura atual após a fundação

## Estrutura

```text
src/hardware_pulse/
├── application.py             # startup, loop legado e shutdown coordenado
├── config.py                  # AppConfig e MusicConfig validadas
├── contracts.py               # protocolos estruturais entre os componentes
├── api/server.py              # fábrica FastAPI e servidor Uvicorn
├── audio/audio_engine.py      # backend MIDI legado, dependências lazy
├── music/composer_engine.py   # compositor legado, sem novo motor teórico
├── telemetry/system_monitor.py # coletor legado e lifecycle opcional de NVML
└── web/                       # HTML, JavaScript e CSS servidos pelo pacote
```

Os módulos de compatibilidade do diretório raiz preservam imports/execução antigos enquanto o pacote `src` passa a ser a implementação. A UI faz parte do wheel como package data, então não depende do CWD.

## Fronteiras

- **Configuração:** `AppConfig.from_env()` converte `PC_MUSIC_*`, valida faixas e resolve caminhos a partir de um diretório estável. Nenhum `.env` é carregado implicitamente.
- **Telemetria:** `SystemMonitor.start()` tenta carregar NVML explicitamente; a ausência do pacote/driver não impede o módulo de importar. O método de coleta permanece o legado síncrono nesta fase.
- **Música:** `ComposerEngine` recebe `MusicConfig`, preservando BPM inicial 80, progressões, padrões e aleatoriedade atuais.
- **Áudio:** `AudioEngine` só importa `fluidsynth`/Pedalboard quando é explicitamente construído. Um SoundFont configurado é obrigatório. No Windows, a pasta DLL é registrada antes do import binding.
- **API:** `create_app()` monta o dashboard instalado e recebe dependências por argumento; não cria áudio nem inicia NVML durante import. O host padrão é loopback.
- **Aplicação:** o entry point carrega configuração, inicia monitor/áudio, executa a API e encerra áudio/NVML em `finally`.
- **Contratos:** `TelemetryCollector`, `CompositionEngine` e `AudioBackend` declaram os métodos trocados entre módulos; as classes atuais satisfazem esses protocolos sem herança ou acoplamento adicional.

## Fluxo presente

```mermaid
flowchart LR
    C[AppConfig] --> A[Application]
    A --> T[SystemMonitor]
    A --> M[ComposerEngine]
    A --> S[AudioEngine MIDI]
    A --> API[FastAPI / Uvicorn]
    API --> T
    API --> W[HTML/CSS/JS do pacote]
```

O endpoint `/api/stats` ainda dispara coleta síncrona por requisição, e o loop legado também coleta em cada passo. A configuração já expõe `telemetry_interval_seconds`, mas ela ainda não é aplicada; o sampler compartilhado, timestamps e snapshots pertencem à Fase 3. O áudio ainda usa driver direto, chamadas MIDI e sleeps existentes; PCM, DSP em amostras e scheduler de frames pertencem a fases posteriores.

## Delimitação

Esta fundação não corrige as progressões, a contagem de compassos, o note-off por instrumento ou o relógio musical. Não adiciona algoritmo musical, sensores novos, banco de dados, serviços ou framework de frontend. Essas limitações continuam registradas para as fases próprias.
