# Instalação e execução

## Requisitos

- Python 3.12 de 64 bits. O projeto declara e valida somente Python `>=3.12,<3.13` nesta fase.
- Windows nativo e Linux com dispositivo acessível são os alvos do caminho PCM. WSL2 atende desenvolvimento e testes headless; WSL2 expõe recursos do guest e não constitui acesso integral ao Windows hospedeiro.
- SoundFont, runtime nativo FluidSynth e dispositivo são recursos externos. O projeto não inclui SoundFont padrão nem carrega os binários legados do repositório automaticamente.

## Ambiente reproduzível

O projeto mantém `uv.lock`; `uv sync --locked` instala a resolução fixada e falha se o manifesto divergir do lock. A versão do gerenciador prevista no projeto é `uv 0.13.13`. Instale essa ferramenta a partir do pacote oficial PyPI antes da sincronização.

### Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install uv==0.13.13
uv sync --locked
```

Para incluir a camada de áudio ou o adaptador NVIDIA, escolha explicitamente os extras:

```powershell
uv sync --locked --extra audio
uv sync --locked --extra telemetry-advanced
```

É possível combinar ambos. `uv sync` inclui o grupo `dev` para Pytest e Ruff.

### Linux / WSL2

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install uv==0.13.13
uv sync --locked
```

Os testes de configuração, contratos PCM e DSP offline não requerem dispositivo ou SoundFont. O extra opcional instala os bindings e plugins Python; o runtime FluidSynth e uma SoundFont com licença identificada continuam externos. Reprodução em dispositivo exige também PortAudio acessível no host.

## FluidSynth e SoundFont

FluidSynth não é instalado pelo pacote Python `pyfluidsynth`: esse pacote é o binding; o runtime nativo precisa estar instalado separadamente. Consulte a [página oficial de downloads do FluidSynth](https://www.fluidsynth.org/download/) e use uma distribuição oficial compatível com a arquitetura do Python. O FluidSynth upstream publica código sob LGPL-2.1-or-later; a release 2.6.3 estava listada durante a revisão. O runtime oficial de Ubuntu 24.04 é disponibilizado como `libfluidsynth3` (2.3.4-1build3); para desenvolvimento nativo, `libfluidsynth-dev` também está disponível.

No Windows, configure a pasta `bin` da instalação nativa verificada, não a pasta legada incluída neste repositório:

```powershell
$env:PC_MUSIC_NATIVE_LIBRARY_DIR = "C:\Program Files\FluidSynth\bin"
$env:PC_MUSIC_SOUNDFONT = "C:\SoundFonts\GM-licensed.sf2"
uv run hardware-pulse
```

No Ubuntu, o runtime do FluidSynth pode ser instalado pelo repositório oficial da distribuição:

```bash
sudo apt install libfluidsynth3
```

Para o pacote de desenvolvimento C:

```bash
sudo apt install libfluidsynth-dev
```

`Merlin.sf2` não está incluído no projeto, e a licença específica desse arquivo não foi confirmada. A General MIDI do FreePats publicada em 2022 tem GPL-3.0-or-later com exceção de composição, mas é incompleta; confira o arquivo exato, os avisos e a licença antes de usá-lo. Consulte [docs/audio-pipeline.md](audio-pipeline.md). Informe o SoundFont escolhido por `PC_MUSIC_SOUNDFONT`; a configuração não procura uma alternativa silenciosa.

## Configuração

As variáveis de ambiente reconhecidas são:

| Variável | Padrão | Validação/uso |
|---|---:|---|
| `PC_MUSIC_HOST` | `127.0.0.1` | Interface local por padrão. |
| `PC_MUSIC_PORT` | `8321` | Inteiro entre 1 e 65535. |
| `PC_MUSIC_SOUNDFONT` | sem valor | Caminho para arquivo existente e licenciado. |
| `PC_MUSIC_NATIVE_LIBRARY_DIR` | sem valor | Diretório verificado; registrado antes do binding no Windows. |
| `PC_MUSIC_AUDIO_BACKEND` | `pcm` | `pcm` ou `disabled` (execução headless explícita). |
| `PC_MUSIC_AUDIO_DEVICE` | dispositivo padrão | Nome ou índice inteiro PortAudio não negativo para saída estéreo; string numérica é índice. |
| `PC_MUSIC_AUDIO_CHANNELS` | `2` | O pipeline atual aceita apenas estéreo. |
| `PC_MUSIC_AUDIO_QUEUE_BLOCKS` | `4` | Capacidade interna, 1–64 blocos. |
| `PC_MUSIC_AUDIO_MASTER_VOLUME` | `0.25` | Volume conservador, 0–0.5. |
| `PC_MUSIC_AUDIO_EFFECTS_ENABLED` | `true` | Habilita/bypassa a cadeia DSP. |
| `PC_MUSIC_AUDIO_DRIVER` | sem uso no PCM | Campo legado preservado; a saída agora usa PortAudio, não driver FluidSynth. |
| `PC_MUSIC_SAMPLE_RATE` | `44100` | 8000 a 192000 Hz. |
| `PC_MUSIC_BUFFER_SIZE` | `512` | 64 a 8192 frames (limites documentados pelo FluidSynth). |
| `PC_MUSIC_TELEMETRY_CPU_INTERVAL` | `0.25` | Intervalo do coletor CPU em segundos; faixa comum 0.05 a 3600 s. |
| `PC_MUSIC_TELEMETRY_MEMORY_INTERVAL` | `0.5` | Intervalo de RAM e swap. |
| `PC_MUSIC_TELEMETRY_NETWORK_INTERVAL` | `0.25` | Intervalo dos contadores de rede. |
| `PC_MUSIC_TELEMETRY_STORAGE_IO_INTERVAL` | `0.25` | Intervalo dos contadores de I/O. |
| `PC_MUSIC_TELEMETRY_GPU_INTERVAL` | `0.5` | Intervalo de GPU/NVML. |
| `PC_MUSIC_TELEMETRY_PROCESS_INTERVAL` | `1.0` | Intervalo de CPU/RSS/threads do Hardware Pulse. |
| `PC_MUSIC_TELEMETRY_SENSORS_INTERVAL` | `2.0` | Intervalo de temperatura e ventoinhas. |
| `PC_MUSIC_TELEMETRY_BATTERY_INTERVAL` | `5.0` | Intervalo da bateria. |
| `PC_MUSIC_TELEMETRY_STORAGE_CAPACITY_INTERVAL` | `30.0` | Intervalo de capacidade dos volumes. |
| `PC_MUSIC_TELEMETRY_INTERVAL` | sem valor | Compatibilidade: se definido, aplica o intervalo a cada categoria que não tenha uma variável específica. |
| `PC_MUSIC_TELEMETRY_LINUX_PRESSURE_ENABLED` | `true` | Liga/desliga PSI e contabilidade de memória Linux; sem efeito em Windows. |
| `PC_MUSIC_TELEMETRY_LINUX_PRESSURE_INTERVAL` | `2.0` | Intervalo PSI/mem commit em segundos; faixa 0.1 a 3600. |
| `PC_MUSIC_TELEMETRY_LINUX_DISKSTATS_ENABLED` | `true` | Liga/desliga fila avançada `/proc/diskstats`; sem efeito em Windows. |
| `PC_MUSIC_TELEMETRY_LINUX_DISKSTATS_INTERVAL` | `1.0` | Intervalo de diskstats em segundos; faixa 0.1 a 3600. |
| `PC_MUSIC_TELEMETRY_LINUX_PERF_ENABLED` | `false` | Opt-in do grupo de eventos PMU/software user-mode no worker do sampler Linux. |
| `PC_MUSIC_TELEMETRY_LINUX_PERF_INTERVAL` | `1.0` | Intervalo perf em segundos; faixa 0.1 a 3600. Não altera `perf_event_paranoid`. |
| `PC_MUSIC_TELEMETRY_NETWORK_AGGREGATE_INTERFACE` | sem valor | Seleciona uma interface explícita para `network.aggregate.*`; mantém contadores individuais. |
| `PC_MUSIC_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` ou `CRITICAL`. |
| `PC_MUSIC_BPM` | `80` | 1 a 300; valor musical legado. |
| `PC_MUSIC_RESOURCE_ROOT` | diretório do pacote | Base estável para caminhos relativos; não depende do CWD. |

Não há carregamento automático de arquivo `.env`; não coloque segredos no repositório. Caminhos relativos são resolvidos a partir de `PC_MUSIC_RESOURCE_ROOT` (ou do diretório do pacote se não definido).

### Mapeamento musical da Fase 5

O runtime usa um worker de mapeamento separado. `PC_MUSIC_MAPPING_ENABLED=false` reverte para o método compositor legado. `PC_MUSIC_MAPPING_UPDATE_INTERVAL` controla a frequência; `PC_MUSIC_MAPPING_*_HORIZON`, `HISTORY_SECONDS`, `HISTORY_CAPACITY` e `MAXIMUM_METRIC_SERIES` controlam janelas/memória. `CPU_WEIGHT`, `MEMORY_WEIGHT`, `GPU_WEIGHT` e `PRESSURE_WEIGHT` controlam grupos de tensão. `PC_MUSIC_MAPPING_DIMENSION_WEIGHTS` e `PC_MUSIC_MAPPING_DIMENSION_DIRECTIONS` recebem objetos JSON para sobrescrever peso (0–10) ou direção (`1`/`-1`) de pares dimensão/métrica declarados. `PC_MUSIC_MAPPING_CPU_TREND_SCALE` define a escala da tendência de CPU em pontos percentuais por segundo. `DEADZONE`, `HYSTERESIS`, `DWELL_SECONDS`, `SMOOTHING_SECONDS`, `RECOVERY_SECONDS`, `SLEW_PER_SECOND`, `STALE_HOLD_SECONDS`, `NORMALIZER_ADAPTATION_SECONDS` e `OUTLIER_CAP` definem sensibilidade e resposta. Referências de escala log/linear estão em `NETWORK_RATE_SCALE`, `STORAGE_RATE_SCALE` e `STORAGE_QUEUE_SCALE`.

`PC_MUSIC_MAPPING_NETWORK_INTERFACE` seleciona explicitamente o agregado de rede e configura o coletor. Sem seleção, um alias só é aceito se for o agregado visível único e não for loopback. `PC_MUSIC_MAPPING_STORAGE_DEVICE` pode limitar as fontes de disco a um device id conhecido no snapshot. Valores, faixas, defaults e fórmulas estão em [musical-mapping.md](musical-mapping.md) e [signal-processing.md](signal-processing.md).

O comando `hardware-pulse` inicia os coletores independentes. A API não inicia nem dispara coletas por requisição. A função legada `get_detailed_stats()` é uma leitura de compatibilidade do snapshot do sampler; no runtime normal a aplicação consome `TelemetrySnapshot` diretamente. Os intervalos candidatos e seus custos observados estão em [telemetry.md](telemetry.md).

## Funcionamento sem internet

Depois de instalar as dependências e recursos nativos necessários, o servidor e o dashboard não consultam CDNs. Chart.js foi substituído por Canvas nativo e as fontes usam fontes de sistema. `uv sync --locked` pode operar sem rede se as distribuições estiverem no cache local de `uv`; uma máquina isolada precisa receber previamente as wheels apropriadas para seu sistema/Python e o runtime nativo verificado.

## Diagnóstico

- `uv run pytest`: testes headless, sem abrir dispositivos de áudio ou acessar sensores reais.
- `uv run ruff check .`: lint.
- `uv run hardware-pulse-diagnostics --duration 5`: snapshot headless JSON sem FluidSynth, SoundFont ou dispositivo de áudio.
- `uv run hardware-pulse-diagnostics --duration 5 --advanced`: também opta pela tentativa Linux de `perf_event_open`; Windows PDH não é implementado nesta fase.
- `uv run hardware-pulse-diagnostics --duration 10 --network-interface eth0 --storage-device sdd`: executa sampler e mapeador reais por vários ciclos e mostra elegibilidade, estatísticas, dimensões e exclusões, ainda sem áudio.
- Se FluidSynth não carregar, confira a instalação nativa, a arquitetura 64 bits e `PC_MUSIC_NATIVE_LIBRARY_DIR` no Windows.
- Para execução explicitamente headless use `PC_MUSIC_AUDIO_BACKEND=disabled`; isso não valida áudio.
- Se o áudio não inicializar em WSL2, registre isso como limitação do ambiente; não substitua por áudio ou telemetria simulados.

Para validação manual em Windows nativo, compare o JSON de `hardware-pulse-diagnostics` com Performance Monitor durante a mesma janela e anote Windows build, hardware, instâncias, unidades, primeiras amostras e permissões. O provedor PDH não está implementado ainda; o diagnóstico não valida contadores PDH. O procedimento completo está em [platform-capabilities.md](platform-capabilities.md).

O caminho PCM, DSP e limites de dispositivo estão em [audio-pipeline.md](audio-pipeline.md), [digital-signal-processing.md](digital-signal-processing.md), [audio-devices.md](audio-devices.md) e [audio-performance.md](audio-performance.md).
