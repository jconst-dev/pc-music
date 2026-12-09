# Render offline (Fase 13)

O módulo `recording/renderer.py` renderiza para WAV o conteúdo do diário de uma
gravação.

## Isolamento

- Usa uma instância própria do `FluidSynthPCM`, sem driver de áudio, com o
  mesmo SoundFont configurado.
- A variante `processed` usa um `PCMProcessor` e um `StatefulEffects` próprios.
- O motor ao vivo não é tocado: o render pode rodar com a música tocando.
- O job roda na thread de trabalho do gerenciador, com fila limitada a quatro
  tarefas e uma tarefa de cada vez.

## Variantes

| Variante | Conteúdo | Fidelidade |
|---|---|---|
| `dry` | saída do FluidSynth × volume master, sem efeitos | fiel aos eventos e programas; não inclui a cadeia DSP |
| `processed` | FluidSynth seguido da cadeia DSP, com um conjunto **constante** de `AudioControls` | **aproximação** |

A variante `processed` é uma aproximação porque, ao vivo, a cadeia DSP é
dirigida por controles suavizados vindos da telemetria, e esses controles não
são gravados no diário. O relatório registra isso em `approximations`.

Para obter o som exato que foi ouvido, use o WAV ao vivo (`audio.wav`).

## Stems (`kind: "stems"`)

Cada stem é um render offline dos eventos de uma única linha.

- Os stems **não** são capturas independentes do PCM ao vivo. O motor ao vivo
  gera uma única mixagem.
- A soma dos stems `processed` não é igual à mixagem: os efeitos são não
  lineares e cada stem passa pelo próprio limitador.

As duas limitações aparecem em `stem_note` no manifesto.

- Todos os stems usam a origem da sessão inteira, então começam no mesmo
  instante da mixagem. Um stem cuja linha entra mais tarde começa com silêncio.
  Os comprimentos finais podem diferir (cada stem termina na sua cauda).
- Medição nativa (Windows, FluidSynth 2.6.3, MuseScore General, `dry`,
  float32, 6 linhas): a soma dos stems difere da mixagem por um resíduo de
  −44,9 dB RMS (pico 2,1·10⁻⁴). Não é bit-exato, e a causa residual não foi
  isolada. Antes da correção da origem, o resíduo era de −5,1 dB.

## Bateria (canal 9)

Depois de carregar o SoundFont, o FluidSynth 2.6.3 deixa o canal 9 no banco 128
sem preset associado. O `FluidSynthPCM` agora seleciona explicitamente o kit GM
padrão (banco 128, programa 0) ao iniciar. Isso vale para o render offline **e
para o motor ao vivo**, que usa a mesma classe.

## Algoritmo

1. Seleciona as notas conforme o modo (`performance` exclui notas descartadas,
   suprimidas e não despachadas).
2. Converte os beats em segundos pelo mapa de andamento (`TempoMap`) e depois
   em quadros.
3. Monta uma linha do tempo ordenada: programa, CC, pitch bend, note-off e
   note-on. Programas e CC7/10/11 entram quando mudam; os controles por nota
   recebem reset ao fim da nota.
4. Renderiza em blocos (padrão de 1024 quadros) até cada evento e grava de
   forma incremental com o `IncrementalWavWriter`. A memória fica limitada e o
   arquivo é publicado de forma atômica.
5. Cauda: continua renderizando até o sinal ficar abaixo de 1e-4 ou até 3 s.
   O release não é cortado.
6. No cancelamento, o render para no próximo bloco e o `.part` é removido.
   Nenhum arquivo parcial fica publicado.

## Formatos

- PCM 16 bits (TPDF), PCM 24 bits ou float 32.
- 44,1 ou 48 kHz.
- Mono (média L/R) ou estéreo.

Não há normalização. O relatório registra `peak` e `clipped_samples`.

## Velocidade

O relatório registra `speed_factor`, a razão entre a duração do áudio e o tempo
de relógio do render. O render roda tão rápido quanto possível. Não há
limitador de velocidade, porque o render é isolado do motor ao vivo; ele
apenas compete por CPU.

## Validação

- **Testes com sintetizador determinístico falso**
  (`test_offline_render_timing_bend_reset_and_exclusions`) verificam:
  - o tempo exato das notas a 120 BPM;
  - o pitch bend e o seu reset;
  - que a nota descartada não soa;
  - o WAV float consistente;
  - o encerramento do sintetizador.
- **Cancelamento:** `test_offline_render_cancel_leaves_no_file`.
- **FluidSynth real:** a validação foi feita no Windows (veja
  `docs/validation.md`, Fase 13). No Linux/WSL deste ambiente não há a
  biblioteca nativa, e nesse caso a tarefa falha com uma mensagem explícita.
  Nenhum arquivo falso é gerado.
