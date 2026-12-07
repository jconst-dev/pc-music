# Guia do dashboard (Fase 12)

Abra `http://127.0.0.1:8321/` (ou a porta de `PC_MUSIC_PORT`) no mesmo
computador. O painel só aceita acesso local. Tudo que aparece vem do processo
em execução. Quando um dado não existe, o painel mostra o status
(`UNAVAILABLE`, `UNSUPPORTED`, `PERMISSION_DENIED`, `ERROR`, `WARMING_UP`,
`STALE`, "sem amostras") em vez de zero.

## Barra de controle (todas as áreas)

| Controle | O que faz | Quando vale |
|---|---|---|
| ▶ Tocar | `play`, ou `resume` se pausado | imediato; estado confirmado pelo backend |
| ❚❚ Pausar | congela o relógio de beats e solta as notas | imediato |
| ■ Parar | pausa e envia all-notes-off (não fecha a aplicação) | imediato |
| ✦ Nova composição | pede nova composição de longo prazo | na próxima fronteira; desabilitado sem longo prazo |
| Som/Mudo e volume | volume principal 0–0,5 e mudo do worker de áudio | imediato, temporário |
| Espaço | alterna tocar/pausar fora de campos de formulário | — |

O selo ao lado mostra o estado **lido do scheduler** (Tocando, Pausado,
Parado, Erro, Iniciando). O indicador `online`/`offline` reflete o poller de
estado. Em falha, ele mostra o número de tentativas, e o intervalo cresce até
30 s.

## Áreas

**Visão geral.** Estado do sistema e do áudio, música atual (gênero,
tonalidade, compasso, BPM, acorde, seção), blocos da forma da composição com a
seção atual destacada, resumo de hardware com CPU recente (histórico real do
sampler) e as 12 dimensões musicais com status.

**Monitor de hardware.** Snapshot e contagem por status, gráficos históricos
(CPU, memória, PSI, rede agregada, GPU) com lacunas sombreadas, e a lista
completa de métricas agrupada por subsistema, com filtro por texto e por
status. Métricas não disponíveis mostram só o status, sem valor.

**Estúdio de composição.**
- *Gênero:* modo manual ou automático, gênero, gêneros permitidos no
  automático. "Aplicar" vale na próxima fronteira de frase. "Cancelar
  transição" só funciona enquanto a troca está planejada ou em preparação; a
  frase não iniciada é retirada e o gênero de origem é mantido.
- *Longo prazo:* identidade (id, seed, tonalidade inicial e atual, compasso),
  seção, objetivos, progresso, forma em blocos (funciona com as nove formas:
  binary, ternary, ternary_expanded, rondo, variations, arc, cyclic,
  progressive, free), botão de nova composição.
- *Tensão:* estrutural e local por frase.
- *Tema principal:* piano roll do contorno do tema. Os onsets e intervalos são
  reais; a altura inicial é ilustrativa e está indicada na legenda.
- *Eventos MIDI:* piano roll com eventos despachados (cheios) e planejados
  (contorno) e o beat atual, mais uma tabela dos últimos eventos.
- *Configuração de longo prazo:* campos editáveis. Cada um informa quando passa
  a valer (próxima composição, próxima seção, próxima frase, fim da
  composição). As alterações não são persistidas.

**Mapeamento musical.** As 12 dimensões com valor e status; estatísticas do
mapeamento; quais dimensões o compositor está consumindo e quais estão em
fallback; e, por dimensão, as métricas de origem com valor de entrada, valor
normalizado, peso e transformação.

**Mixer de instrumentos.** Uma faixa por linha (`line:harmony`, `line:pad`,
`line:bass`, `line:melody`, `line:counter`, `line:arpeggio`,
`line:reinforcement`, `line:timpani`, `line:drums`), com função, canal,
programa pedido, preset efetivo quando o FluidSynth o reporta, notas ativas,
M (mute), S (solo), ↺ (volta ao mix do gênero) e sliders de volume (CC7) e
pan (CC10). Linhas fora da formação atual aparecem esmaecidas; linhas em
repouso, tracejadas; linhas silenciadas pelo mixer, riscadas. Mute e solo agem
no canal MIDI e soltam as notas que estão soando. Volume e pan valem para os
eventos despachados a partir do próximo passo. Não é mixagem PCM por stem. O
catálogo GM abaixo filtra os 128 programas por texto, família e papel
compatível, e lista a percussão GM do canal 10. A disponibilidade real de
preset só é conhecida para canais já carregados no FluidSynth.

**Motor de áudio.** Backend, dispositivo, formato, SoundFont, fila,
underruns, overruns, clipping, erros, tempos de síntese/DSP/callback, medidor
RMS/pico em dBFS, histórico de nível, forma de onda e espectro de blocos PCM
reais. Também mostra a semântica de latência (teórica, enfileirada,
reportada; acústica não medida). Em DSP, os efeitos são selecionados e
aplicados; desmarcar o limiter pede confirmação explícita.

**Diagnóstico.** Processo (CPU do processo em % de um núcleo, RSS, threads),
planejamento e scheduler (atraso de despacho, note-ons descartados, passos
pulados), saúde de cada poller do painel e o diagnóstico de áudio da Fase 8.1
preservado: mute por instrumento legado, captura real do Lead (60/90/120 s),
replay A/B, testes A–J, WAV offline, encerrar e restaurar, downloads do
relatório e do WAV. Esses controles só ficam ativos com
`PC_MUSIC_AUDIO_DIAGNOSTICS=true`.

**Configurações.** Configuração do servidor por categoria (geral, telemetria,
composição, gêneros, orquestração, áudio, DSP, interface, diagnósticos), com a
variável de ambiente correspondente e a indicação "requer reinício" ou o
controle em execução que a altera. O navegador não altera o ambiente. Em
"Atualização do painel", os intervalos de cada poller podem ser alterados e
ficam salvos só neste navegador.

## Configuração para usar o painel completo

```
PC_MUSIC_COMPOSER_MODE=autonomous
PC_MUSIC_GENRES_ENABLED=true
PC_MUSIC_LONGFORM_ENABLED=true      # forma, seções, nova composição, ajustes
PC_MUSIC_AUDIO_DIAGNOSTICS=true     # opcional: captura/replay/testes F8.1
```

Sem gêneros, o mixer usa os cinco instrumentos legados (`keys`, `pad`,
`bass`, `lead`, `drums`). Com orquestração F9, delega mute/solo por papel à F9.
