# Gravação musical (Fase 13)

A gravação reaproveita os contratos existentes. Não há uma segunda arquitetura
musical nem um segundo gravador PCM.

## O que é gravado

Cada gravação produz dois registros independentes:

| Registro | Fonte | Conteúdo |
|---|---|---|
| `events.jsonl` (diário) | observadores já existentes do sequenciador, do scheduler e do renderizador | eventos planejados, note-ons despachados, note-ons descartados (com motivo), cortes antecipados, aplicação/supressão no sintetizador, âncoras de andamento e contexto musical (frase, compasso, tonalidade, gênero, composição, seção, modulação) |
| `audio.wav` (opcional) | `DeviceStreamRecorder` no callback do dispositivo | a mixagem final pós-DSP, exatamente o PCM entregue à placa |

O diário é a fonte das exportações MIDI e do render offline. O WAV ao vivo é a
única captura do som efetivamente reproduzido.

## Ciclo de vida de uma nota

O modelo (`recording/model.py`) mantém o estado de cada nota. Uma nota
descartada nunca é apresentada como tocada.

- `played`: despachada pelo scheduler e não suprimida.
- `cut`: despachada, mas solta antes do fim (retrigger da mesma altura, pausa ou encerramento). O fim real é preservado.
- `dropped`: recusada pelo scheduler por atraso ou expiração. O motivo é registrado.
- `suppressed`: silenciada pelo mixer antes do sintetizador.
- `planned_only`: aceita, mas ainda não despachada quando a gravação terminou.

## Escopos

| Escopo | Término |
|---|---|
| `session` | quando o usuário finaliza, ou no limite máximo (`max_minutes`, padrão 240) |
| `composition` | quando começa a composição seguinte |
| `compositions` (`count` = N) | quando começa a composição N+1 |
| `interval` (`seconds`) | quando o tempo decorrido sem pausas atinge o valor |

O escopo é apenas *detectado* na thread do sequenciador. A finalização
acontece na thread de controle do gerenciador.

## Threads e custo no caminho de tempo real

- Os observadores fazem um único `deque.append` de uma tupla. Não fazem I/O
  nem tomam locks compartilhados com o áudio.
- Sem gravação ativa, cada observador custa uma leitura de atributo.
- O diário é escrito por uma thread própria, com flush a cada 0,5 s e fsync a
  cada 5 s.
- O `offer()` do áudio copia o bloco para uma fila limitada (1024 blocos).
  Um escritor em thread própria converte o formato, aplica o dither e reescreve
  o cabeçalho a cada drenagem.
- Filas cheias são contadas como `overflow` no diário e como `dropped_blocks`
  no áudio. Essas contagens aparecem no manifesto como problema, nunca em
  silêncio.
- Os observadores do scheduler e do renderizador têm um único slot. O runtime
  usa um fan-out (`application._fan_out`) que repassa os eventos ao diagnóstico
  da Fase 8.1 e à gravação.

## Pausa

Pausar a gravação não pausa a música. Eventos ocorridos durante a pausa não
entram no diário, e o áudio dessa janela é pulado e contado em
`frames_skipped_paused`. Para pausar a música, use o transporte do painel.

## Formatos do WAV ao vivo

- PCM 16 bits, com dither TPDF de ±1 LSB.
- PCM 24 bits (padrão).
- float 32, com `cbSize` e chunk `fact`.

A taxa de amostragem e os canais são os do fluxo do dispositivo (44,1 ou
48 kHz, estéreo). Não há normalização: o pico e as amostras acima de 0 dBFS
são registrados.

## Recuperação após interrupção

Ao iniciar, `RecordingLibrary.recover_interrupted()` marca como `interrupted`
toda gravação que ficou nos estados `recording`, `paused` ou `finalizing`.

- **Diário:** linhas completas são preservadas. Uma última linha truncada é
  ignorada na leitura.
- **Áudio:** o `.part` é finalizado com os bytes que estão no disco, truncados
  para quadros inteiros. O cabeçalho é reescrito. Nada é preenchido ou
  inventado. O arquivo é marcado como `salvaged`.

O teste `test_recovery_after_crash_salvages_journal_and_audio` reproduz esse
cenário com um cabeçalho desatualizado e um quadro parcial.

## Armazenamento

`PC_MUSIC_RECORDINGS_DIR` define o diretório das gravações:

- se não for definido, usa `%LOCALAPPDATA%\hardware-pulse\recordings` no
  Windows ou `$XDG_DATA_HOME/hardware-pulse/recordings` (padrão
  `~/.local/share/...`) nos demais sistemas;
- com o valor `off`, a gravação fica desativada.

A estrutura no disco é:

```
<raiz>/rec-AAAAMMDD-HHMMSS-xxxxxx/
    manifest.json   (escrita atômica: tmp + fsync + os.replace)
    events.jsonl
    audio.wav       (.part enquanto grava)
    exports/
```

Proteções:

- identificadores e nomes são validados por expressão regular;
- caminhos resolvidos precisam ficar dentro da raiz;
- links simbólicos são recusados na leitura, no download e na exclusão;
- a exclusão remove apenas os nomes previstos e falha, preservando os dados,
  se encontrar algo inesperado;
- gravações ativas não podem ser excluídas;
- espaço livre mínimo: 512 MiB. Abaixo disso, a gravação não começa, e uma
  gravação em andamento é finalizada com o motivo registrado.

## Manifesto (versão 1)

O manifesto contém:

- `id`, `title`, `state`, `created_at`, `updated_at`, `stopped_at`,
  `stop_reason`;
- `scope`, `duration_seconds`, `compositions`;
- `counters`: `planned`, `dispatched`, `dropped`, `cut_early`, `applied`,
  `suppressed`, `overflow` e `complete`;
- `audio`: formato, quadros, pico, blocos perdidos, fila e se foi recuperado;
- `source`: versões de software, nome, tamanho e SHA-256 do SoundFont, taxa de
  amostragem, gênero, seed e BPM inicial;
- `exports[]`: arquivo, parâmetros e o relatório de cada exportação;
- `issues[]`: problemas legíveis.

O manifesto nunca grava caminhos absolutos nem dados pessoais.
