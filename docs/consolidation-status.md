# Fase 12.1 — status persistente da consolidação

Ordem de trabalho: plano em `HARDWARE_PULSE_DEVELOPMENT_PLAN.md`, linha 98 em diante
("Ordem de execução integral"). Este arquivo é atualizado a cada frente e serve
para retomar o trabalho sem pedir aprovação intermediária.

## Base

- Branch: `fix/phase-12-1-consolidation`, criada de `develop` = `origin/develop` =
  `1e6955dc1fea1b0c3bc037f504e1dda1c6b147ea` (merge da F12).
- Árvore limpa, exceto arquivos do usuário não rastreados e preservados:
  `HARDWARE_PULSE_DEVELOPMENT_PLAN.md` e `docs/baseline-validation.md`.
- Baseline da suíte: 663 testes aprovados (F12).
- Ambiente: Ubuntu 24.04 / WSL2, CPython 3.12.3, `.venv` existente; `uv` fora do PATH.
- Nativo ausente neste host: libfluidsynth, PortAudio, dispositivo de áudio e
  SoundFont. `libs/fluidsynth/` e `fluidsynth.zip` contêm só DLLs Windows de origem
  não autenticada e **não são executadas**.

## Frentes

| Frente | Estado | Evidência / próximo passo |
|---|---|---|
| 12.1.0 Baseline e inventário | concluída (partes nativas bloqueadas) | uv 0.13.13 oficial (sha256 do PyPI conferido) em scratch; `uv lock --check` ok; `uv sync --locked --extra audio --group dev` ok; 663 passam via `uv run pytest` e via `.venv`; `uv.lock` inalterado. Defeito achado e corrigido: `tests/test_dashboard.py` importava `tests.*` e falhava com o executável `pytest` (DEF-12.1-01). |
| 12.1.1 Áudio e estalos | pendente | depende de Windows nativo para fechar |
| 12.1.2 Scheduler e desempenho | concluída no host Linux; nativo pendente | Lookahead 60 ms + correção da retenção de telemetria (causa do GC comprovada). Benchmarks 3×10 min antes/depois, 30 e 60 min abaixo. Pendência: cauda de lateness crescente em sessões longas (causa não comprovada). |
| 12.1.3 Contratos MIDI e articulações | implementada; falta suíte completa | `ControlPoint` tipado (CC1/5/11/64/65 + pitch bend), `MusicalEvent.controls`, scheduler com posse/reset por canal, `AudioEngine.send_control_at`, CC64 liberado em mute/all-off antes do CC123. Vibrato (rampa CC1), portamento (CC65+CC5), sustain (CC64) e nova articulação `bend` (rock/metal) realizadas de fato; controles aparecem em captura, timeline, prévia e replay (reescalonados). Testes: `tests/test_midi_controls.py` (17), `tests/test_genres.py` (+2). Resposta audível de cada preset a CC1/CC5/CC65 depende da SoundFont → escuta nativa pendente. |
| 12.1.4 Orquestração e mixagem | implementada; nativo pendente | Volume/pan do mixer agora imediatos no dono do synth (`AudioEngine.set_channel_mix_override`: CC7/CC10 na hora, inclusive notas sustentadas; controles por evento não desfazem o override; limpar volta aos últimos valores dos eventos). LineMixer escolhe rota: synth imediato (F10/F11 e legado), papel da F9 (canais dinâmicos) ou próximos eventos. Mute diagnóstico F8.1 estendido às nove linhas (via mute de canal). Programa efetivo: snapshot de gênero deixa de afirmar `program_verified: False` sem consulta; `/api/mixer` cruza programa pedido × confirmado (`effective_matches_request`, `None` quando desconhecido). Stems/PCM por linha: prova de conceito exige FluidSynth nativo (multicanal `audio-groups`) → bloqueado externamente. |
| 12.1.5 Gêneros | métricas medidas; escuta pendente | `tools/phase12_1_genre_metrics.py`, 8 gêneros × seeds 1–4: 0 notas MIDI inseguras, repetição melódica por compasso 0,0, repetição de esqueleto 0,02–0,12. Qualidade estética depende de escuta humana. |
| 12.1.6 Longform e teoria | implementada; escuta pendente | Períodos de 4 compassos (célula + cauda aberta | célula + cauda na tônica; caudas determinísticas por célula; também no retorno). Modulação: diminuto enarmônico (tônicas a 3/6/9 st), aumentado enarmônico (4/8 st), nota comum entre tônicas (mediantes cromáticas), acorde de entrada real na frase de transição + confirmação existente. Micro-timing agógico intra-compasso limitado (≤36 ticks, só melodia, sem drift). Troca de timbre persiste na seção e pode ocorrer no meio da seção em papéis de acompanhamento. Cânone estrito (oitava/quinta abaixo) com medida de dissonância e fallback para imitação registrado. Transição entre composições: ponte (díade sustentada no pad) ou silêncio (`PC_MUSIC_LONGFORM_TRANSITION`). Crossfade real exige dois caminhos de áudio → não implementado, registrado. |
| 12.1.7 Telemetria e adaptação | concluída com evidência | Sessão real rotulada (compilação observada; download não observado → DEF-12.1-03 corrigido → download observado). |
| 12.1.8 Dashboard, segurança e persistência | concluída (Firefox indisponível) | Middleware local em todas as rotas; preferências persistidas e reaplicadas no reinício (verificado com servidor real); `/api/stats?sections=` (painel: 546 KB → 65 KB); favicon 404 corrigido; Chromium 20/20. Token local: limitação intencional justificada (ver relatório). Firefox não disponível neste host. |
| 12.1.9 Aceite integrado | concluído no host Linux | 742 testes; ruff ok nos arquivos alterados; compileall ok; `git diff --check` ok; `uv lock --check` ok; `node --check` ok; navegador Chromium 20/20. Windows nativo: procedimento em `tools/windows/phase12_1_native.ps1`, não executado. |

## Registro

- Início: branch criada; inventário de dependências instaladas no `.venv`:
  numpy 2.5.5, pedalboard 0.9.26, pyfluidsynth 1.4.0, sounddevice 0.5.6,
  psutil 7.2.2, fastapi 0.165.1, uvicorn 0.55.0, pytest 9.2.0, ruff 0.17.6;
  nvidia-ml-py ausente.
- 12.1.0: licenças — numpy BSD-3 (+0BSD/MIT/Zlib/CC0), **pedalboard GPL-3.0**, pyfluidsynth MIT (binding;
  libfluidsynth upstream é LGPL-2.1), sounddevice MIT, psutil BSD-3, fastapi MIT, uvicorn BSD-3,
  starlette BSD-3, pydantic MIT. O projeto não tem licença declarada; a obrigação GPL do Pedalboard
  em redistribuição fica registrada para decisão do usuário (não escolhi licença).
- 12.1.0: binários Windows em `libs/fluidsynth/bin` sem hash upstream verificado → não executados.
- 12.1.3: `node` não está no PATH desta sessão; `node --check` e o teste de navegador ficam para o aceite (12.1.9), com o binário usado na F12.
- Probes: rodei testes curtos (<10 s) enquanto a baseline limpa rodava; registro isso como possível ruído leve, não como carga contínua.
- 12.1.2 baseline limpa (código original, lookahead 0, 10 min, telemetria real, modo auto, seed 0, sem carga paralela): 1971 note-ons, 0 descartes nesta execução (a execução contaminada anterior teve 2); headroom negativo em 306/1971 (15,5 %), headroom p50 20 ms; atraso de despacho p95 5,2 ms, p99 11,2 ms, máx 50,1 ms; GC gen2 n=9, p50 128 ms, máx 165 ms; gen1 máx 77 ms. Arquivo: scratchpad `probe/before_clean_10m.json`.
- Suíte completa após 12.1.2/12.1.3/12.1.8 parciais: **715 passam** (663 + 52 novos), 30 s.
- 12.1.2 sonda "after" (lookahead 60 ms, mesma configuração, 10 min): 1971 note-ons, 0 descartes; headroom negativo **3/1971 (0,15 %)** vs 306 (15,5 %); headroom p50 80 ms; atraso p95 4,4 ms, p99 **5,8 ms** (vs 11,2), máx 49,7 ms (inalterado → GC). GC gen2 n=12, p50 142 ms, máx 213 ms. Conclusão: lookahead resolve a causa 1 com evidência; a cauda máxima continua dominada por pausas gen2 (causa 2, próxima tarefa: censo do heap). Arquivo: scratchpad `probe/after_la60_10m.json`.
- 12.1.2 GC — causa comprovada (ferramenta `tools/phase12_1_gc_census.py`, perfil diagnóstico, não benchmark):
  - censo após 4 min: 119 085 objetos rastreados e crescendo ~17/s; **70 % eram telemetria retida**: 47 949 `MetricSample` (histórico de 600 snapshots do sampler) e 35 385 `_Point` (filas por métrica do mapeador, cap 2048 por série). Coletas gen2 com **0 objetos coletados** (puro custo de varredura) — p50 51 ms, máx 65 ms em 4 min; 2 notas > 10 ms atrasadas, **ambas sobrepostas a pausas gen2** (0 não explicadas por GC).
  - hipótese descartada: memória musical/planejadores/fila do scheduler (Note 260, RenderedNote 196, MusicalEvent 42 objetos vivos).
  - correção: pontos do mapeador viram tuplas exatas `(t, valor, sinal)`; histórico do sampler guarda linhas-tupla compactas compartilhadas entre snapshots enquanto a amostra não muda (mesmo compartilhamento que os `MetricSample` tinham). CPython deixa de rastrear tuplas exatas de valores atômicos → saem da varredura gen2. Valores idênticos; `get_history()` devolve visões leves com os campos usados pelo dashboard. Testes: `tests/test_gc_pressure.py`.
  - regressão encontrada e corrigida na própria correção: a 1ª versão recriava uma linha por métrica por snapshot (~593 métricas × 600) → +27 MB (tracemalloc `sampler.py:439`, 356 000 blocos). Compartilhando as linhas: RSS 37 MB vs 42,5 MB do original em 1 min.
  - censo 4 min depois: rastreados estáveis ~35–43 mil; gen2 p50 9,8 ms, máx 18 ms; atraso máx 5,6 ms; 0 notas > 10 ms.
  - limiar do GC **não alterado**; GC não desativado; limite de descarte (75 ms) não alterado.
- 12.1.2 lookahead × controles: pausa congela o relógio de beats (eventos adiantados esperam e tocam no beat certo ao retomar); `set_bpm` reconstrói a fila (eventos adiantados retemporizados); mute é aplicado no worker de áudio (independe da fila); volume/pan do mixer vão direto ao synth. Testes novos em `tests/test_sequencer.py` (pausa e andamento). Troca de gênero ocorre em fronteira de frase; o lookahead só antecipa ≤60 ms de eventos já decididos.
- Suíte antes dos benchmarks finais: **719 passam**.
- Benchmarks finais em fila (sem perfil): original 10 min ×2 (+1 já feito), final 10 min ×3, final 30 min, final 60 min — código congelado em scratch `probe/src_final`.

### Benchmarks 10 min (equivalentes: longform/lofi, seed 0, telemetria real, mesmo host WSL2, sem profiling)

| execução | lookahead | note-ons | drops | headroom<0 | lateness p95/p99/max (ms) | gen2 n / p50 / max (ms) | gen1 max | CPU % | RSS fim (MB) | tracked fim |
|---|---|---|---|---|---|---|---|---|---|---|
| original 1 | 0 | 1971 | 0 | 306 | 5.24 / 11.20 / 50.14 | 9 / 128.1 / 165.1 | 76.6 | — | — | — |
| original 2 | 0 | 1971 | 0 | 299 | 2.32 / 5.25 / 15.50 | 8 / 62.5 / 118.2 | 18.9 | 8.62 | 48.2 | 126126 |
| original 3 | 0 | 1970 | **1** | 299 | 0.63 / 5.18 / 8.74 | 9 / 61.5 / 85.8 | 13.3 | 8.53 | 48.3 | 126117 |
| final 1 | 60 | 1971 | 0 | 2 | 0.47 / 5.11 / 5.43 | 5 / 15.1 / 17.8 | 12.7 | 8.44 | 46.0 | 35695 |
| final 2 | 60 | 1971 | 0 | 2 | 1.47 / 5.25 / 6.30 | 5 / 12.1 / 24.5 | 21.1 | 8.33 | 43.2 | 35372 |
| final 3 | 60 | 1971 | 0 | 2 | 1.17 / 5.24 / 14.77 | 5 / 12.0 / 21.3 | 18.4 | 8.19 | 43.4 | 38178 |

Observações: original 1 foi medido antes da instrumentação de CPU/RSS. O máximo de 14.8 ms em final 3 não foi correlacionado (sem profiling na bateria final); permanece acima do alvo de 10 ms em 1 de 3 execuções. Thresholds de GC (700,10,10) e limite de drop inalterados.

### Sessões longas (código final, lookahead 60, mesmas condições)

| sessão | note-ons | drops | headroom<0 | lateness p95/p99/max (ms) | gen0 p50/max | gen1 p50/max | gen2 n / p50 / max | CPU % | RSS início→fim (MB) | tracked fim | planejamento p50/p99/max (ms) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 30 min | 4441 | 0 | 2 | 2.46 / 5.33 / 20.9 | 1.6 / 29.8 | 6.2 / 46.4 | 9 / 22.5 / 43.6 | 11.2 | 29.5→43.9 | 34090 | 6.6 / 19.8 / 20.1 |
| 60 min | 8041 | 0 | 2 | 2.43 / 5.37 / 53.8 | 2.9 / 47.5 | 10.1 / 40.6 | 16 / 33.1 / 56.1 | 11.9 | 29.5→44.5 | 37948 | 7.4 / 24.4 / 31.5 |

**Achado em aberto (não resolvido):** o número de objetos rastreados e o RSS ficam estáveis (sem vazamento detectável), mas a duração das pausas de GC — inclusive gen0 — o CPU médio (8.4 → 11.9 %) e o tempo de planejamento crescem com a duração da sessão. Como a contagem de objetos rastreados não cresce, a hipótese de heap maior não explica; hipóteses não verificadas: estrutura que cresce linearmente no planejamento/memória musical (custo de CPU, não de objetos), ou contenção do host WSL2 durante a sessão. Requer census de longa duração com profiling (fora da bateria final). O máximo de 53.8 ms de lateness em 60 min não gerou drop, mas está acima do alvo.

**Verificação da hipótese de planejamento (offline, sem tempo real):** 600 frases longform/lofi seed 0 (≈2× o número de frases da sessão de 60 min), com drenagem de eventos: p50 por janela de 100 frases = 14.4 / 14.1 / 13.7 / 13.7 / 14.2 / 13.3 ms; objetos rastreados constantes (39476→39477). **Hipótese refutada**: o planejamento/memória musical não fica mais caro com o número de frases. Como gen0 (que não depende do tamanho do heap) também ficou mais lento, a explicação restante é desaceleração do ambiente (host WSL2) ou de outro componente em tempo real (coletores de telemetria) — **não comprovada**; fica como pendência com procedimento (repetir 60 min no Windows nativo, `phase12_1_native.ps1 -Step stability`, e census de 60 min).

### Correção adicional
- DEF-12.1-02 — import circular pré-existente (`import hardware_pulse.music.genres` falhava isoladamente; reproduzido no HEAD 1e6955d): `AppConfig.genres` instanciava `GenreConfig()` na definição da classe. Corrigido com `field(default_factory=GenreConfig)`; teste de regressão em `tests/test_local_policy.py`. Suíte: 739 testes.

### 12.1.7 Sessão de adaptação com atividades reais (executadas pelo agente, controladas e rotuladas)

Ferramenta `tools/phase12_1_adaptation_session.py` (sampler + mapeador + longform reais, sink silencioso), amostra a cada 2 s, seed 0. Atividades reais: repouso 3 min → compilação real 3 min (16 compilações gcc -O2 paralelas + `compileall -f` do fastapi, 318 rodadas) → download real 3 min (tarball oficial do CPython em python.org, limitado a 5 MB/s, 1,07 GB) → repouso 4 min.

- 1ª tentativa **descartada**: erro no meu script (`wait` sem PID esperava a própria ferramenta), a fase "compilação" teve CPU ~1 % e o download ocorreu depois da coleta. Arquivo preservado como `session_invalid_wait_bug.jsonl`.

| fase | amostras | CPU total % | energy | tension | rhythmic_density | dynamics | bpm médio | papéis | mudança |
|---|---|---|---|---|---|---|---|---|---|
| repouso | 89 | 2.9 | 0.017 | 0.055 | 0.018 | 0.017 | 76.0 | 3.78 | — |
| compilação | 86 | 36.5 | 0.358 | 0.217 | 0.157 | 0.358 | 85.3 | 3.29 | **observada** (+0.34 energy/dynamics, +0.16 tension, +0.14 densidade rítmica, +9 bpm) |
| download | 88 | 3.3 | 0.024 | 0.057 | 0.016 | 0.024 | 69.4 | 3.17 | **não observada** |
| repouso (retorno) | 127 | 2.5 | 0.015 | 0.051 | 0.018 | 0.015 | 61.7 | 3.65 | volta ao nível de repouso |

**Defeito comprovado pelo download (DEF-12.1-03):** `melodic_activity` e `novelty` (as dimensões alimentadas pela rede) ficaram `WARMING_UP`, sem fontes, nos 13 min. Causa: `network.aggregate.*` só era publicado quando havia **uma única interface**; como `lo` sempre existe (aqui `lo` + `eth0`), o agregado era sempre `UNAVAILABLE` e a rede nunca chegava à música na configuração padrão. Correção: a seleção automática ignora loopback (sysfs `type` 772, ou nome `lo`/`lo0`/`Loopback Pseudo-Interface` sem sysfs); com duas interfaces externas continua `UNAVAILABLE` (proteção contra dupla contagem preservada). 3 testes novos em `tests/test_telemetry_collectors.py`; verificado ao vivo (agregado `AVAILABLE`, alias de `eth0`). Observação: os benchmarks de 10/30/60 min usaram o código congelado antes desta correção.

### 12.1.7 (repetição após DEF-12.1-03) — sessão de 8 min: repouso 3 min → download real 3 min (1,04 GB, 5 MB/s) → repouso 2 min
| fase | melodic_activity | novelty | bpm médio | papéis |
|---|---|---|---|---|
| repouso | 0.085 | 0.085 | 76.0 | 3.78 |
| download | **0.940** | **0.940** | 84.5 | 3.23 |
| repouso (retorno) | 0.047 | 0.047 | 69.0 | 3.48 |

### 12.1.8/12.1.9 finais
- `/api/stats` (servidor real, longform, sem áudio): completo 546 407 B; `compact=true` 302 179 B; poller do painel (`compact` + 5 seções) **65 325 B** (−78 % vs compact); seção inválida → 422.
- Navegador: Chromium 1248 headless, `tests/browser/dashboard_browser_test.cjs` 19/20 → falha real: 2× 404 em `/favicon.ico` (o painel não declara ícone). Corrigido com `<link rel="icon" href="data:,">` (sem requisição) → **20/20**.
- Preferências: arquivo gravado pelo painel durante o teste; após reiniciar o servidor `applied_at_start` contém `audio.master_volume`.
- `uv sync --locked --dry-run` sem extras removeria os pacotes de áudio opcionais (esperado: o ambiente usa `--extra audio --group dev`, validado na 12.1.0). Não executado para não alterar o `.venv`.
- `ruff format`: `collectors/network.py` e `tests/test_telemetry_collectors.py` já estavam fora do formato no HEAD; não reformatei código alheio.

## Revisão final (rodada 2) — pedida após aprovação preliminar

- Novos: contadores de ciclo de vida (`/api/performance.event_counters`, `tests/test_event_lifecycle.py`); `audio/pcm_analysis.py` + `tools/phase12_1_pcm_check.py` (`tests/test_pcm_analysis.py`, inclui cadeia DSP real em blocos 128–1024: 0 descontinuidades, 0 clipping); `audio/recorder.py` (`PC_MUSIC_AUDIO_RECORD_PATH`, `tests/test_device_recorder.py`); `tools/phase12_1_native_summary.py` (`tests/test_native_summary.py`); `tools/windows/listening_sheet.csv`.
- Roteiro Windows: DEF-12.1-04 (gêneros sem modo autônomo → app não iniciaria), DEF-12.1-05 (vazamento de env entre etapas), DEF-12.1-06 (`uv run` sem extra removeria pacotes de áudio), `-FluidSynthDir`/`-AudioDevice`/`-Uv`, `Wait-Job` renomeado, gravação + análise PCM, resumo. Sintaxe não verificável (sem `pwsh`).
- Métricas de gênero ampliadas (progressões, motivos, cruzamento, polifonia, textura baixa): textura média — cruzamento melodia/baixo 0–0,4 %, polifonia máx 7–12, 0 notas inseguras; textura baixa — metal = harmonia+bateria, electronic = baixo+bateria nas 4 seeds (política de formação, não defeito).
- Pisos de similaridade (`tools/phase12_1_similarity_calibration.py`, 8 gêneros × 4 seeds × 40 temas): piso 0,3 aceita 100 % das transformações e 99,9 % dos pares sem relação; piso 0,7 (direto) aceita 73,6 % das variações leves e 21,8 % dos pares sem relação; com 0,7 a diminuição teria 0 % de aceitação. Pisos mantidos; limitação registrada.
- Testes de distinção tonal (2) em `tests/test_longform.py`.
- Navegador: 4 testes novos (nomes acessíveis, regiões, teclado, reconexão) → Chromium 24/24; `#connection` com `role=status aria-live=polite`.
- Investigação de degradação (60 min, janelas de 60 s): calibração plana, steal 0, CPU por thread plana após ~5 min (aquecimento do mapeador), lateness por janela estável, 8112 note-ons/0 drops; RSS +2,4 MB entre 15 e 60 min com objetos rastreados estáveis. tracemalloc 35 min (base aos 10 min): crescimento Python pequeno, estruturas limitadas enchendo; restante do RSS sem causa comprovada.
- Suíte antes do congelamento: 763 testes. Código congelado em scratch `probe/final2` (impressão `eddcc0bd…`); benchmarks da rodada 2 em execução.
- Benchmarks rodada 2 (código final congelado): 10 min ×3 — 0 drops, p95 0,47–1,00 ms, máx 7,3–9,2 ms, gen2 máx 13,7–30,0 ms, CPU 8,55–8,75 %; 30 min — máx 12,3 ms, CPU 8,68 %; 60 min — 8105 note-ons, 0 drops, p95 0,60, máx 23,1 ms, gen2 máx 29,6 ms, CPU 8,96 %, RSS 29,8→44,8 MB. Servidor 15 min: sem dashboard p95 1,27 / máx 26,3 ms, CPU 9,0 %; com dashboard p95 3,92 / máx 71,5 ms, CPU 11,4 %, 0 drops — item 49 (aberto).
- Verificações finais: 763 testes, ruff, compileall, diff --check, uv lock --check, node --check ok; navegador 24/24.

## Rodada 3 — itens resolvidos no Linux antes do commit

- **Dashboard (item 49):** causa comprovada — `/api/telemetry/history` materializava ~480 mil objetos por chamada (347 ms, GIL). Corrigido (5,5 ms). Com dashboard: p95 3,92 → 1,77 ms, máx 71,5 → 38,4 ms, 0 drops. Meta p95 ≤ 1 ms **não atingida** (servidor sem dashboard: 1,22 ms). Parcial.
- **Similaridade temática (item 42):** métrica procedural por alinhamento (`thematic_similarity.py`); AUC 0,72 → 0,988 em seeds de validação; piso de desenvolvimento 0,86 por regra declarada (mantém 99,1 % das transformações, aceita 19,8 % de temas independentes contra 94 %). Piso de retorno mantido. Retrógrado ainda fraco (68 % aceitos).
- **Memória (item 45):** sessão de 190 min; objetos do GC estáveis; crescimento Python restante é da própria sonda; RSS dominado por tracemalloc + retenção do glibc. Vazamento nativo não excluído.
- **Roteiro Windows (itens 41/48):** endurecido (árvore de processos, porta, isolamento, caminhos literais, disco, `-Resume`, etapa `genres`); parser oficial do PowerShell 7.4.6: OK.
- **Validação nativa:** ambiente preparado em `C:\Users\alexc\hp-validation` (uv 0.13.13, FluidSynth 2.6.3, PowerShell 7.4.6 com SHA-256 conferido; MuseScore General MIT; WASAPI índice 20). **Execução adiada pelo usuário.** Hipótese registrada: os "estalos" descritos como "corda mi abafada" podem ser o timbre do programa GM 28 (guitarra abafada) do Lead legado — não confirmada.
- Testes: 774 passaram; Chromium 24/24.
