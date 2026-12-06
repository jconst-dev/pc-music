# Pipeline PCM de áudio

## Fluxo e propriedade

O backend `pcm` converte eventos existentes em áudio sem mudar compositor, teoria musical, papéis ou scheduler:

```text
MusicalEvent em beats
  → MusicalScheduler monotônico
  → fila limitada de comandos MIDI
  → uma instância FluidSynth sem driver
  → amostras PCM signed int16
  → conversão para float32 estéreo
  → mix estéreo agregado do FluidSynth
  → DSP persistente e proteção de pico
  → fila limitada de blocos PCM
  → callback sounddevice/PortAudio
  → dispositivo de saída
```

Uma thread `hardware-pulse-pcm-producer` possui o sintetizador e a cadeia Pedalboard. O scheduler coloca comandos em uma fila limitada; o produtor aplica note-on, note-off, MIDI CC e all-notes-off entre blocos. O callback não sintetiza, não processa efeitos, não lê configuração nem registra logs: copia os bytes do próximo bloco ou deixa silêncio e incrementa os contadores. A fila de saída não cresce sem limite e descarta o bloco mais antigo em caso de overrun.

`PC_MUSIC_AUDIO_BACKEND=pcm` solicita saída real e exige FluidSynth, Pedalboard, sounddevice/PortAudio, um dispositivo estéreo compatível e `PC_MUSIC_SOUNDFONT`. `PC_MUSIC_AUDIO_BACKEND=disabled` permite execução explícita headless sem importar esses runtimes e sem fingir que há áudio.

## Contrato PCM

- Taxa inicial: 44.100 Hz; configuração permite 8.000–192.000 Hz, validada também pelo dispositivo.
- Canais: dois (estéreo); mono e multicanal são rejeitados nesta fase.
- Formato de saída: float32 nativo, intercalado `L, R, L, R…`, imutável dentro de `PCMBlock`.
- Escala: `-1.0` é amplitude negativa máxima e `+1.0` positiva. O limite numérico de saída é `±0.98`; valores fora desse teto são contados antes do clamp de segurança.
- Entrada do FluidSynth: signed int16 intercalado, convertido por `float32(sample) / 32768`.
- O bloco valida taxa, canais, quantidade de bytes, sequência, timestamp, finitude e intervalo. `AudioFormat` e `PCMBlock` não importam NumPy ou bibliotecas nativas.
- O tempo nominal de um bloco é `frames / sample_rate`. O default atual é 512 frames (11,61 ms a 44.100 Hz); quatro blocos limitam a fila do produtor a 46,44 ms nominais, além do bloco parcialmente consumido e da latência reportada pelo dispositivo.

## MIDI, temporização e limites

Os cinco papéis existentes permanecem: keys (canal 0, programa 4), pad (canal 1, programa 89), bass (canal 2, programa 35), lead (canal 3, programa 28) e drums (canal 9). A configuração atual não muda programas nem cria novas vozes.

O scheduler permanece a referência de BPM, pausa, retomada, cancelamento, durações e ordenação de note-off antes de retrigger. O backend PCM recebe deadline e instante de dispatch do scheduler. Como o binding Python não expõe o agendamento interno do FluidSynth com offset de frame e o scheduler chama o backend no deadline, o produtor aplica o comando no início do próximo bloco que ainda será sintetizado. Não há afirmação de precisão sample-accurate. Os diagnósticos medem o intervalo entre o envio do comando e a geração do próximo bloco e registram o maior erro em frames em relação ao deadline. A latência audível também inclui os frames já enfileirados e a latência do dispositivo; esses campos são separados e não equivalem a uma medição acústica.

O caminho não mantém duas saídas: FluidSynth não chama `.start()` nem abre driver próprio. Há somente o `OutputStream` do sounddevice/PortAudio. Dispositivo desconectado, formato rejeitado, SoundFont inválido e falha nativa encerram a inicialização com erro; não há áudio substituto silencioso no backend `pcm`.

## Mixagem e dimensão musical

O FluidSynth entrega um mix estéreo agregado. Master volume e mute são aplicados ao PCM com transição linear dentro de cada bloco. O volume de inicialização é conservador (`0.25`, limite configurável `0.5`). FluidSynth aceita CC7 (volume) e CC10 (pan) por canal; os métodos `set_channel_volume` e `set_channel_pan` operam nesse controle MIDI. Não existem faixas PCM independentes e os efeitos não são isolados por instrumento.

O compositor legado continua usando o controle de tensão já existente. Quando há `MappingSnapshot`, os controles de áudio usam somente `energy`, `tension`, `brightness` e `texture_density` com estado AVAILABLE, não degradado, confiança/qualidade mínimas e timestamp medido dentro da idade máxima do compositor. Dimensões ausentes ou rejeitadas ficam explicitamente neutras em `0.5`; não são preenchidas por telemetria simulada. Os alvos de DSP são suavizados por bloco no produtor, nunca mutados diretamente pela thread coletora.

## Dependências, licenças e SoundFont

O extra opcional `audio` usa NumPy para buffers numéricos, Pedalboard para DSP stateful, pyFluidSynth como binding, e sounddevice com PortAudio para saída. Pedalboard é GPL-3.0; o projeto não declara licença própria, então uma redistribuição que inclua essa dependência requer análise de compatibilidade. O metadata do PyPI de pyFluidSynth 1.4.0 e seu README/upstream apresentam identificadores de licença diferentes; não se presume uma licença única até reconciliar o pacote publicado e o código fonte. FluidSynth nativo é LGPL-2.1-or-later. Consulte [docs/dependencies.md](dependencies.md).

O projeto não embute SoundFont. A versão General MIDI do FreePats publicada em 2022 declara GPL-3.0-or-later com exceção explícita para composições produzidas com o banco; a página também indica que esses termos foram descontinuados para contribuições futuras, e o banco não é completo. Só use a versão exata fornecida sob esses termos, preserve seus avisos e confirme a licença do arquivo baixado. Referências: [banco GM do FreePats](https://freepats.zenvoid.org/SoundSets/general-midi.html) e [licenças/exceção de composição](https://freepats.zenvoid.org/licenses.html). Não copie o `Merlin.sf2` legado cuja origem/licença não foi identificada.

FluidSynth upstream publica releases e código sob LGPL-2.1-or-later ([downloads oficiais](https://www.fluidsynth.org/download/), [licença](https://github.com/FluidSynth/fluidsynth/blob/master/LICENSE)). Não carregue `libs/fluidsynth` deste repositório: os arquivos locais identificam uma versão, mas sua procedência não foi verificada.

## Observabilidade

`/api/stats` inclui os diagnósticos do áudio quando o backend oferece esse contrato: backend/estado/dispositivo, taxa, bloco, frames produzidos/consumidos, ocupação, tempo teórico do bloco, ocupação nominal, latência reportada pelo dispositivo, síntese, DSP, callback, comandos até render, erros de quantização em frames, underrun/silêncio, overrun, amostras cortadas, pico, RMS, dimensões aceitas e estado do worker.

O tempo teórico e a latência anunciada pelo PortAudio não são medições de ponta a ponta. Sem loopback físico, nenhum campo representa latência acústica ou qualidade auditiva. Python não oferece garantia hard real-time.

## Complemento da Fase 8.1

Com `PC_MUSIC_AUDIO_DIAGNOSTICS_ENABLED=true`, a API local registra estatísticas limitadas dos eventos efetivamente emitidos pelo sequenciador e habilita os controles de diagnóstico do dashboard. Os controles podem silenciar/reativar cada papel MIDI sem reiniciar FluidSynth e selecionar bypass, efeitos individuais ou a cadeia completa. As trocas de seleção DSP usam uma rampa linear de um bloco; plugins que saem/entram da seleção têm seu estado reiniciado. As rotas de alteração aceitam apenas cliente loopback e Origin de mesma origem, quando enviado. Com a opção desativada, as rotas de controle não existem.

Os programas efetivos e nomes de preset são consultados por canal através de `channel_info` quando o binding fornece essa chamada. O canal drums não recebe seleção explícita no código; não se presume seu programa default. O diagnóstico ainda é do mix estéreo do FluidSynth, não de faixas independentes. Veja [o relatório Fase 8.1](audio-diagnostics-phase-8-1.md) para os passos de isolamento e limites da evidência Windows.

O diagnóstico de PCM separa full-scale signed int16 na entrada, pico após DSP/pré-ganho, clipping final, saltos grandes entre blocos e gaps de sequência. Um salto maior que 0,5 é um indicador instrumental de descontinuidade, não prova de estalo audível. `maximum_render_deadline_lateness_frames` mede o prazo musical até o começo do próximo bloco gerado; o campo anterior `maximum_quantization_error_frames` permanece por compatibilidade e não mede só quantização.

`PC_MUSIC_AUDIO_PREBUFFER_BLOCKS` define quantos blocos já presentes a inicialização exige antes de abrir o stream, de 1 até `PC_MUSIC_AUDIO_QUEUE_BLOCKS`. O producer espera o stream iniciar antes de produzir além desse pré-buffer. Aumentar um bloco acrescenta `buffer_size / sample_rate` segundos ao PCM inicial; a capacidade total da fila não muda. Não há ainda sessão Windows Fase 8.1 medindo estabilidade ou o custo de latência desta opção.
