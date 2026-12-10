# Hardware Pulse

[English](README.md) · **Português (Brasil)**

O Hardware Pulse compõe música em tempo real a partir da telemetria do próprio computador. Carga de CPU, pressão de memória e atividade de disco e de rede viram andamento, harmonia, densidade e instrumentação. A música é sintetizada localmente com o FluidSynth e um SoundFont General MIDI, e um painel web local permite acompanhar o hardware, conduzir o compositor e gravar o que se ouve.

A composição é procedural e baseada em regras: teoria musical, modelos de gênero e planejamento de longa duração. O projeto não usa aprendizado de máquina, modelos de linguagem nem serviços de rede.

![Visão geral do painel](docs/screenshots/ui/01-overview.png)

## Sumário

- [Funcionalidades](#funcionalidades)
- [Início rápido](#início-rápido)
- [Instalação](#instalação)
- [Uso](#uso)
- [Configuração](#configuração)
- [Testes](#testes)
- [Arquitetura](#arquitetura)
- [Estrutura do projeto](#estrutura-do-projeto)
- [Limitações](#limitações)
- [Documentação](#documentação)
- [Solução de problemas](#solução-de-problemas)
- [Roadmap](#roadmap)
- [Licença](#licença)
- [Autor](#autor)

## Funcionalidades

**Telemetria**
- CPU, memória, disco e rede via `psutil`.
- No Linux, também *pressure stall information*, memória comprometida, estatísticas por dispositivo de disco e contadores `perf_event_open` (opcionais).
- Métricas de GPU NVIDIA via NVML, com o extra opcional `telemetry-advanced`.

**Mapeamento**
- Dimensões normalizadas da telemetria controlam andamento, intensidade, densidade, registro e timbre.
- Suavização e histerese evitam oscilações bruscas na música.

**Composição**
- **Compositor autônomo**, com análise harmônica, memória de motivos e avaliação de candidatos.
- **16 perfis de gênero**: Lo-Fi, Jazz, Ambient, Rock, Hard Rock, Blues Rock, Progressive Rock, Alternative Rock, Pop Rock, Metal, Power Metal, Progressive Metal, Symphonic Metal, Electronic, Classical e Orchestral.
  - 11 deles têm motor especializado, com riffs, voicings e formas próprios.
  - A seleção automática, guiada pela telemetria, usa 8 deles. Os demais são escolhidos manualmente.
- **Composição de longa duração**: seções, temas e sua recapitulação, modulação e transição entre composições completas.

**Estúdio de composição**
- Instrumentação automática, personalizada por papel ou com um único instrumento solo.
- As linhas são adaptadas à extensão e às técnicas reais de cada instrumento.
- *Temas* reutilizáveis (gênero e instrumentação) e *playlists*, com uma fila que avança após um número definido de composições concluídas.

**Áudio**
- Síntese com FluidSynth e cadeia de efeitos opcional (`pedalboard`).
- Seleção de dispositivo, volume mestre e diagnóstico de áudio.
- Mixer por canal MIDI, com mudo e solo.

**Gravação e exportação**
- Gravação da sessão ao vivo.
- Exportação para MIDI com marcadores de seção e de tema, e renderização offline em WAV.

**Painel**
- Telas: visão geral, hardware, estúdio, mapeamento, mixer, áudio, gravações, diagnóstico e configurações.
- O painel aceita somente conexões locais.

## Início rápido

São necessários o Python 3.12, o [uv](https://docs.astral.sh/uv/), o runtime do FluidSynth e um SoundFont General MIDI.

**Linux (Ubuntu 24.04 / Debian)**
```sh
sudo apt install libfluidsynth3 libportaudio2 fluid-soundfont-gm
git clone https://github.com/jconst-dev/pc-music.git
cd pc-music
uv sync --locked --extra audio
PC_MUSIC_SOUNDFONT=/usr/share/sounds/sf2/FluidR3_GM.sf2 scripts/start.sh
```

**Windows (PowerShell)**: instale antes o FluidSynth e baixe um SoundFont, como descrito em [Windows](#windows).
```powershell
git clone https://github.com/jconst-dev/pc-music.git
cd pc-music
uv sync --locked --extra audio
$env:PC_MUSIC_SOUNDFONT = "C:\SoundFonts\MuseScore_General.sf2"
.\scripts\start.ps1
```

Abra **http://127.0.0.1:8321/** no navegador. Para encerrar, pressione <kbd>Ctrl</kbd>+<kbd>C</kbd> no terminal.

Para experimentar sem som (só composição, API e painel), use `scripts/start.sh --headless` ou `.\scripts\start.ps1 -Headless`.

## Instalação

### Requisitos

| Componente | Versão | Observações |
|---|---|---|
| Python | 3.12 (exatamente: `>=3.12,<3.13`) | O uv pode instalá-lo: `uv python install 3.12` |
| uv | 0.13.13 (fixado no `pyproject.toml`; outras versões são recusadas) | Instaladores abaixo; [documentação do uv](https://docs.astral.sh/uv/getting-started/installation/) |
| FluidSynth | Biblioteca compartilhada 2.x | Necessário apenas para áudio |
| PortAudio | 19.x | Apenas no Linux; os wheels do `sounddevice` para Windows e macOS já o incluem |
| SoundFont | Qualquer `.sf2` General MIDI | Não é distribuído com o projeto |

O uv cria o ambiente virtual sozinho, então o `python3 -m venv` do sistema não é necessário.

> [!NOTE]
> No Ubuntu padrão, `python3.12 -m venv` falha sem o pacote `python3.12-venv`. Isso não afeta o uv.

### Linux

```sh
# 1. Bibliotecas do sistema e um SoundFont GM livre (FluidR3_GM, licença MIT)
sudo apt install libfluidsynth3 libportaudio2 fluid-soundfont-gm

# 2. uv, na versão fixada pelo projeto
curl -LsSf https://astral.sh/uv/0.13.13/install.sh | sh

# 3. Projeto e dependências
git clone https://github.com/jconst-dev/pc-music.git
cd pc-music
uv sync --locked --extra audio
```

O pacote `fluid-soundfont-gm` instala `/usr/share/sounds/sf2/FluidR3_GM.sf2`. Em outras distribuições, instale os pacotes que fornecem `libfluidsynth.so.3` e `libportaudio.so.2`.

### WSL

No WSL2, siga os mesmos passos do Linux. O áudio passa pelo servidor PulseAudio do WSLg e depende da configuração do seu WSL.

Se não houver som, o painel, a composição e a gravação continuam funcionando no modo sem áudio (`scripts/start.sh --headless`), e você pode exportar para MIDI ou WAV.

A telemetria dentro do WSL descreve o convidado Linux, não o Windows anfitrião.

### Windows

1. Instale o [Git](https://git-scm.com/download/win) e o uv 0.13.13:
   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/0.13.13/install.ps1 | iex"
   ```
2. Instale o runtime do FluidSynth.
   - Baixe uma versão para Windows nas [releases oficiais do FluidSynth](https://github.com/FluidSynth/fluidsynth/releases) e extraia, por exemplo, em `C:\Tools\fluidsynth`.
   - Torne a pasta `bin` (a que contém `libfluidsynth-3.dll`) visível ao Hardware Pulse, adicionando-a ao `PATH` ou definindo `PC_MUSIC_NATIVE_LIBRARY_DIR`:
     ```powershell
     $env:PC_MUSIC_NATIVE_LIBRARY_DIR = "C:\Tools\fluidsynth\bin"
     ```
3. Baixe um SoundFont, por exemplo o **MuseScore_General.sf2**, no [espelho oficial do MuseScore](https://ftp.osuosl.org/pub/musescore/soundfont/MuseScore_General/). A licença é MIT; mantenha o arquivo `MuseScore_General_License.md` junto do SoundFont.
4. Clone o projeto e instale as dependências:
   ```powershell
   git clone https://github.com/jconst-dev/pc-music.git
   cd pc-music
   uv sync --locked --extra audio
   ```

5. Recomendado: use uma saída WASAPI a 48 kHz. Com o dispositivo padrão, foram medidos underruns de áudio recorrentes no Windows. Descubra o índice de uma saída `Windows WASAPI` com `uv run python -c "import sounddevice as sd; print(sd.query_devices())"` e defina `$env:PC_MUSIC_AUDIO_DEVICE = "<índice>"` e `$env:PC_MUSIC_SAMPLE_RATE = "48000"`. O `start.ps1` também aplica buffers de áudio maiores no Windows; veja [docs/installation.md](docs/installation.md#windows).

Se o PowerShell bloquear o script de inicialização, libere scripts locais só para a sessão atual: `Set-ExecutionPolicy -Scope Process RemoteSigned`.

Mais detalhes em [docs/installation.md](docs/installation.md). O que foi validado em cada plataforma está em [docs/platform-support.md](docs/platform-support.md). Esses documentos estão em inglês.

## Uso

### Iniciar

| | Linux / WSL | Windows (PowerShell) |
|---|---|---|
| Com áudio | `PC_MUSIC_SOUNDFONT=/caminho/arquivo.sf2 scripts/start.sh` | `$env:PC_MUSIC_SOUNDFONT="C:\caminho\arquivo.sf2"; .\scripts\start.ps1` |
| Sem áudio | `scripts/start.sh --headless` | `.\scripts\start.ps1 -Headless` |

Os scripts ativam o compositor autônomo, os motores de gênero e a composição de longa duração, e depois executam `uv run hardware-pulse`. Variáveis que você já tiver definido têm precedência sobre os valores dos scripts.

Também é possível executar `uv run hardware-pulse` diretamente, com suas próprias variáveis. Sem elas, o programa inicia no modo de compositor legado, mais simples.

### Tocar, alterar e parar

1. Abra **http://127.0.0.1:8321/**. A música começa assim que o servidor sobe.
2. No **Estúdio de composição**, escolha o gênero, altere a instrumentação (automática, personalizada ou solo), salve temas e monte playlists.
3. No **Mixer de instrumentos**, silencie ou destaque partes. No **Motor de áudio**, troque o dispositivo e o volume.
4. Em **Gravações**, grave a sessão e exporte para MIDI ou WAV.
5. Para parar, pressione <kbd>Ctrl</kbd>+<kbd>C</kbd> no terminal.

O [guia do usuário](docs/user-guide.md) (em inglês) descreve cada tela.

### Diagnóstico

```sh
uv run hardware-pulse-diagnostics --duration 10
```

O comando lista, em JSON, as fontes de telemetria disponíveis na máquina. Não precisa de áudio.

## Configuração

Toda a configuração é feita por variáveis de ambiente com o prefixo `PC_MUSIC_`. O programa não lê arquivo `.env`. As principais:

| Variável | Padrão | Função |
|---|---|---|
| `PC_MUSIC_SOUNDFONT` | nenhum | Caminho do SoundFont `.sf2` (obrigatório para áudio) |
| `PC_MUSIC_AUDIO_BACKEND` | `pcm` | `disabled` executa sem dispositivo de áudio |
| `PC_MUSIC_NATIVE_LIBRARY_DIR` | nenhum | Pasta da biblioteca do FluidSynth (Windows) |
| `PC_MUSIC_COMPOSER_MODE` | `legacy` | `autonomous` ativa o compositor completo (definido pelos scripts) |
| `PC_MUSIC_GENRES_ENABLED` | `false` | Ativa os motores de gênero (definido pelos scripts) |
| `PC_MUSIC_LONGFORM_ENABLED` | `false` | Ativa a composição de longa duração (definido pelos scripts) |
| `PC_MUSIC_GENRE_MODE` | `manual` | `manual` mantém o gênero escolhido; `auto` segue a telemetria |
| `PC_MUSIC_GENRE` | | Gênero inicial, por exemplo `jazz` ou `symphonic_metal` |
| `PC_MUSIC_HOST` / `PC_MUSIC_PORT` | `127.0.0.1` / `8321` | Endereço de escuta (somente loopback) |
| `PC_MUSIC_PREFERENCES_FILE` | diretório de estado do usuário | Preferências e biblioteca do Estúdio; `off` desativa a persistência |
| `PC_MUSIC_RECORDINGS_DIR` | diretório de dados do usuário | Destino das gravações; `off` desativa a gravação |
| `PC_MUSIC_LOG_LEVEL` | `INFO` | Nível de log |

Onde os dados ficam:
- **Windows**: preferências e gravações em `%LOCALAPPDATA%\hardware-pulse\`.
- **Demais sistemas**: preferências em `~/.local/state/hardware-pulse/` (ou em `$XDG_STATE_HOME`) e gravações em `~/.local/share/hardware-pulse/recordings/` (ou em `$XDG_DATA_HOME`).

A lista completa está em [docs/installation.md](docs/installation.md#environment-variables).

## Testes

```sh
uv sync --locked --extra audio      # as dependências de desenvolvimento são instaladas por padrão
PC_MUSIC_PREFERENCES_FILE=off uv run pytest
uv run ruff check
uv run ruff format --check src
```

No Windows PowerShell, defina a variável antes: `$env:PC_MUSIC_PREFERENCES_FILE="off"; uv run pytest`.

Os testes não precisam de SoundFont nem de dispositivo de áudio. Os testes que dependem do extra `audio` são ignorados quando ele não está instalado.

## Arquitetura

```mermaid
flowchart LR
    subgraph Telemetria
        S[Coletores<br/>psutil · PSI · diskstats · perf · NVML] --> H[Histórico de telemetria]
    end
    subgraph Música
        H --> M[Mapeamento musical<br/>dimensões → intenção]
        M --> C{Compositor}
        C -->|legado| L[Gerador por regras]
        C -->|autônomo| A[Compositor autônomo<br/>harmonia · memória · avaliação]
        A --> G[Motores de gênero + planejador]
        G --> LF[Diretor de longa duração<br/>seções · temas · transições]
        I[Instrumentação<br/>auto · personalizada · solo] --> G
        ST[Estúdio<br/>temas · playlists · fila] --> I
        L --> SQ
        LF --> SQ[Agendador / sequenciador]
    end
    subgraph Áudio
        SQ --> MX[Mixer MIDI] --> FS[FluidSynth + SoundFont] --> FX[Cadeia DSP] --> DEV[Dispositivo de áudio]
        SQ --> REC[Gravador] --> EXP[Exportação MIDI · WAV offline]
    end
    subgraph Interface
        API[FastAPI · somente loopback] --> WEB[Painel web]
        API <--> H
        API <--> ST
        API <--> MX
        API <--> REC
    end
```

Cada camada é descrita na [documentação de arquitetura](docs/architecture.md). O motor de composição está em [docs/music-engine.md](docs/music-engine.md). Ambos estão em inglês.

## Estrutura do projeto

```
src/hardware_pulse/
├── telemetry/        coletores, histórico e mapeamento telemetria → música
├── music/            compositor, motores de gênero, longa duração, teoria, instrumentos, mixer, agendador
├── audio/            backend FluidSynth, dispositivos, DSP, diagnóstico
├── recording/        gravação, exportação MIDI, renderização offline
├── api/              rotas FastAPI e política de acesso local
├── config.py         variáveis de ambiente
├── web/              painel (HTML, CSS, JavaScript puro)
├── studio.py         temas, playlists e fila
└── application.py    inicialização e montagem dos componentes
scripts/              start.sh, start.ps1
tests/                testes (pytest)
tools/                benchmarks e scripts de validação
docs/                 documentação
```

## Limitações

- **A validação por escuta está incompleta.** A identidade dos gêneros foi medida com métricas procedurais, não ajustada por escuta sistemática. Os estalos ocasionais relatados durante a reprodução ainda estão em investigação.
- **A qualidade da síntese depende do SoundFont.** Todo timbre é um preset General MIDI. Não há bibliotecas de samples nem trilhas de áudio separadas por instrumento.
- **Windows.** O Windows é a principal plataforma validada. A v1.0 passou por sessões nativas de 30 e 60 minutos com áudio ao vivo, gravação e exportação (veja [suporte a plataformas](docs/platform-support.md)). No Windows, a telemetria usa apenas o `psutil` (sem PDH nem ETW), e a saída de áudio tem cerca de 0,1 s de latência adicional, de propósito (veja [Windows](#windows)).
- **Áudio no Linux.** A validação da v1.0 no Linux foi feita sem áudio (WSL2). Os pacotes de áudio listados acima foram conferidos nas listas oficiais do Ubuntu, mas não foram exercitados com som real nessa validação.
- **Latência.** A latência mostrada no painel é a informada pelo software (buffer e fila), não a latência acústica medida.
- **Somente local.** O painel não tem autenticação; a única proteção é aceitar só conexões de loopback, então qualquer processo local consegue acessá-lo.
- **Um único usuário.** O painel consulta o servidor periodicamente (polling). Não há WebSocket nem suporte a vários usuários.

## Documentação

A documentação detalhada está em inglês.

| Documento | Conteúdo |
|---|---|
| [Instalação](docs/installation.md) | Configuração por plataforma, todas as variáveis de ambiente, solução de problemas |
| [Guia do usuário](docs/user-guide.md) | Telas do painel, Estúdio, gravação e exportação |
| [Arquitetura](docs/architecture.md) | Camadas, threads, pipeline de áudio |
| [Motor musical](docs/music-engine.md) | Compositor, gêneros, longa duração, instrumentação |
| [Pesquisa musical](docs/music-research.md) | Fontes de cada modelo de gênero |
| [API](docs/api.md) | Todos os endpoints HTTP |
| [Suporte a plataformas](docs/platform-support.md) | O que foi validado em cada plataforma |
| [Desenvolvimento](docs/development.md) | Testes, ferramentas, como adicionar um gênero |
| [Roadmap](docs/roadmap.md) | Trabalho planejado |
| [Changelog](CHANGELOG.md) · [Contribuição](CONTRIBUTING.md) · [Segurança](SECURITY.md) · [Avisos de terceiros](THIRD_PARTY_NOTICES.md) | |

## Solução de problemas

| Sintoma | Solução |
|---|---|
| `PC_MUSIC_SOUNDFONT is not set` | Aponte a variável para um `.sf2` existente ou use o modo sem áudio |
| Biblioteca do FluidSynth não encontrada | Linux: `sudo apt install libfluidsynth3`. Windows: aponte `PC_MUSIC_NATIVE_LIBRARY_DIR` para a pasta `bin` do FluidSynth |
| `PortAudio library not found` (Linux) | `sudo apt install libportaudio2` |
| Underruns no Windows | Use um dispositivo WASAPI a 48 kHz (veja [Windows](#windows), passo 5) |
| Sem som e sem erros | Verifique, no **Motor de áudio**, o dispositivo selecionado e o volume mestre, além do mixer do sistema. No WSL, use o modo sem áudio |
| Porta 8321 ocupada | Defina outra porta em `PC_MUSIC_PORT` |
| `uv sync` recusa a versão do uv | Instale o uv 0.13.13 (`uv self update 0.13.13`) |
| `403` ao abrir o painel | Acesse por `127.0.0.1` ou `localhost` na mesma máquina; o acesso remoto é bloqueado de propósito |

Mais casos em [docs/installation.md](docs/installation.md#troubleshooting).

## Roadmap

Os próximos passos incluem:
- calibrar os motores de gênero por escuta;
- investigar os estalos restantes na reprodução;
- telemetria nativa no Windows (PDH);
- novos gêneros.

Veja [docs/roadmap.md](docs/roadmap.md).

## Licença

O Hardware Pulse é distribuído sob a [Licença MIT](LICENSE). Componentes de terceiros mantêm suas próprias licenças; veja [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

O áudio ao vivo usa o pacote opcional [`pedalboard`](https://github.com/spotify/pedalboard), licenciado sob a GPL v3. Este repositório não o inclui nem o redistribui: o `uv sync --extra audio` o instala a partir do PyPI. Se você distribuir um pacote que junte o Hardware Pulse ao `pedalboard` (um executável empacotado ou uma imagem de contêiner, por exemplo), essa distribuição precisa cumprir os termos da GPL v3.

## Autor

**Alex Constantino** · [github.com/jconst-dev](https://github.com/jconst-dev)
