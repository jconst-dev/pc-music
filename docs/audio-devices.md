# Dispositivos de áudio

## Seleção e formato

O backend consulta dispositivos de saída somente quando `AudioEngine` é explicitamente construído. A função `enumerate_output_devices()` lista endpoints estéreo sem abrir stream. Na inicialização, `query_devices` e `check_output_settings` verificam canais e taxa; depois `OutputStream` é aberto com float32, dois canais, 44.100 Hz e `PC_MUSIC_BUFFER_SIZE` (padrão 512 frames). `PC_MUSIC_AUDIO_DEVICE` aceita nome ou índice conforme sounddevice; vazio escolhe o padrão do PortAudio.

| Variável | Padrão | Limites/efeito |
|---|---:|---|
| `PC_MUSIC_AUDIO_BACKEND` | `pcm` | `pcm` ou `disabled` headless. Não troca para silêncio automaticamente. |
| `PC_MUSIC_AUDIO_DEVICE` | padrão do host | Nome de saída ou índice inteiro não negativo; string numérica é interpretada como índice. |
| `PC_MUSIC_SAMPLE_RATE` | `44100` | 8000–192000 Hz; validado no endpoint. |
| `PC_MUSIC_AUDIO_CHANNELS` | `2` | Estéreo apenas. |
| `PC_MUSIC_BUFFER_SIZE` | `512` | Frames por bloco FluidSynth/stream. |
| `PC_MUSIC_AUDIO_QUEUE_BLOCKS` | `4` | 1–64 blocos PCM; buffer limitado. |
| `PC_MUSIC_AUDIO_MASTER_VOLUME` | `0.25` | 0–0.5, transição suavizada. |
| `PC_MUSIC_AUDIO_EFFECTS_ENABLED` | `true` | Habilita a cadeia DSP. |
| `PC_MUSIC_SOUNDFONT` | sem valor | Arquivo fornecido pelo usuário, existente e licenciado. |
| `PC_MUSIC_NATIVE_LIBRARY_DIR` | sem valor | DLL directory no Windows; use runtime FluidSynth oficial verificado. |

44,1 kHz e 512 frames preservam a configuração usada pelo backend anterior e são aceitos por muitos dispositivos, mas a aceitação é checada em runtime. O buffer teórico dura 11,61 ms. Quatro blocos equivalem a até 46,44 ms nominais na fila interna quando cheia; a latência que o driver reporta é apresentada separadamente. Nenhuma dessas estimativas é loopback medido.

## Instalação por plataforma

O projeto declara Python 3.12. O projeto sounddevice declara suporte a Windows e Linux; wheels Windows incluem PortAudio, enquanto Linux normalmente usa o PortAudio do sistema. Instale runtime FluidSynth de fonte oficial ou distribuição Linux identificada. O binding pyFluidSynth sozinho não inclui `libfluidsynth`.

- Windows nativo: instale Python 3.12 x64, `uv sync --locked --extra audio`, FluidSynth oficial compatível e um dispositivo Windows de saída. Use apenas o diretório `bin` da instalação verificada em `PC_MUSIC_NATIVE_LIBRARY_DIR`.
- Linux: instale `libfluidsynth3` e PortAudio do repositório da distribuição, depois `uv sync --locked --extra audio`.
- WSL2: o host inspecionado não tem runtime FluidSynth/PortAudio instalado e nenhuma saída foi validada. Não presuma que um dispositivo Windows é exposto ao guest nem altere permissões/configuração do host para contornar isso.

O stream reporta `latency` do PortAudio quando disponível. Falha de inicialização ou encerramento inesperado fica em `state`/`failure`; o backend não tenta reconectar ou escolher outro dispositivo silenciosamente. Nenhuma sessão auditiva foi validada nesta fase.

Referências: [sounddevice, instalação](https://github.com/spatialaudio/python-sounddevice/blob/master/doc/installation.rst), [documentação](https://python-sounddevice.readthedocs.io/), [callback PortAudio](https://portaudio.com/docs/v19-doxydocs-dev/portaudio_8h.html), [downloads FluidSynth](https://www.fluidsynth.org/download/).
