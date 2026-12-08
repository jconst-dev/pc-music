# Fase 12.1 — Relatório de consolidação (revisão final)

Branch `fix/phase-12-1-consolidation`, criada de `develop` = `1e6955d`. **Nada foi
commitado, enviado ou mesclado.** A Fase 13 não foi iniciada.

O registro cronológico completo, com todos os números, está em
[consolidation-status.md](consolidation-status.md).

Ambiente de desenvolvimento: Ubuntu 24.04 em WSL2, CPython 3.12.3, 16 CPUs
lógicas. Não há FluidSynth nativo, PortAudio, dispositivo de áudio nem SoundFont.
Não há PowerShell neste host, então a sintaxe do roteiro Windows não pôde ser
verificada. Todas as medições usam telemetria real do host; nenhum valor foi
sintetizado. Valores de teste ("fixtures") aparecem apenas em testes
automatizados e estão identificados como tais.

**Como ler os estados.** "Resolvido com evidência" exige uma prova executada
aqui. Nenhum item de áudio foi declarado resolvido só com teste headless. Quando
a implementação está pronta mas a validação depende de Windows, áudio ou
ouvido, o item fica "parcialmente resolvido" ou "bloqueado externamente". O
motivo vem sempre explícito.

## 1. Resumo

### Revisão final (esta rodada)

Confrontei o plano (`HARDWARE_PULSE_DEVELOPMENT_PLAN.md`, da linha 98 em
diante) com o código. Implementei aqui tudo o que podia ser implementado e
testado no Linux:

- **Ciclo de vida dos eventos.** Contadores de aceito, descartado, despachado,
  suprimido, aplicado ao synth, renderizado e consumido pelo dispositivo,
  publicados em `/api/performance`.
- **Analisador objetivo de PCM** (`audio/pcm_analysis.py`). Mede
  descontinuidades e se elas caem na borda de bloco, clipping, dropouts e
  offset DC.
- **Gravador do PCM entregue ao dispositivo** (`audio/recorder.py`). Desligado
  por padrão; o callback só copia bytes sem bloquear, e o WAV continua válido
  mesmo se o processo for morto.
- **Prova da cadeia DSP real.** O Pedalboard processado em blocos de 128 a
  1024, com mudanças de volume, mute e bypass, produz 0 descontinuidades nas
  bordas de bloco e 0 clipping.
- **Roteiro Windows** (`phase12_1_native.ps1`). Corrigi cinco defeitos reais,
  verificados contra o código:
  1. As etapas `stability` e `sweep` ligavam os gêneros sem
     `PC_MUSIC_COMPOSER_MODE=autonomous`. O `config.py` rejeita essa combinação,
     então a aplicação não iniciaria.
  2. As variáveis de ambiente vazavam entre etapas: a `stability` herdava a taxa
     e o bloco da última combinação do `sweep`.
  3. Não havia como informar uma FluidSynth verificada (agora `-FluidSynthDir`).
  4. A função `Wait-Job` sombreava o cmdlet nativo de mesmo nome.
  5. `uv run` sem `--extra audio` sincroniza o ambiente e removeria os pacotes
     de áudio.

  Também criei `tools/phase12_1_native_summary.py`, que aplica os critérios
  objetivos, e a folha de escuta `tools/windows/listening_sheet.csv`.
- **Métricas de gênero** ampliadas: diversidade de progressões e motivos,
  cruzamento melodia/baixo, polifonia, frases de uma só linha e textura baixa.
- **Pisos de similaridade temática medidos.** Não discriminam. O de 0,3 aceita
  99,9 % de pares de temas sem relação, e o de 0,7 rejeitaria 100 % das
  diminuições legítimas. Os pisos foram mantidos e a limitação ficou registrada
  com os números (§4, item 42).
- **Testes de distinção tonal.** Tonicização e empréstimo modal nunca mudam a
  tonalidade; toda mudança de tonalidade corresponde a uma modulação
  registrada.
- **Dashboard no Chromium real: 24/24.** Os novos testes cobrem nomes
  acessíveis, regiões (nav, header, main), teclado (Tab e Enter) e reconexão
  sem recarregar a página. O status de conexão passou a ser anunciado a
  leitores de tela (`aria-live`).
- **Degradação em sessões longas investigada** com instrumentação por janela.
  Não há degradação progressiva de CPU, GC ou atraso depois de cerca de 5
  minutos de aquecimento, e o próprio ambiente não ficou mais lento. Há um
  crescimento lento de RSS, de cerca de 3 MB/h, cuja causa não foi comprovada
  (§3.4).
- **Benchmarks finais repetidos** com o código final, incluindo a correção de
  rede (§3.5).

### Rodadas anteriores (mantidas)

- Lookahead de 60 ms no sequenciador.
- Correção da retenção de telemetria que inflava o GC gen2.
- Controles MIDI realizados: vibrato, portamento, sustain e pitch bend.
- Mixer imediato no synth.
- Persistência de preferências.
- Política "somente local" em todas as rotas.
- `/api/stats` com seleção de seções.
- Forma longa:
  - períodos de 4 compassos;
  - modulações enarmônicas e por nota comum;
  - agógica intra-compasso;
  - troca de timbre no meio da seção;
  - cânone estrito;
  - ponte entre composições.
- Correção do agregado de rede, que ignorava a interface externa porque a
  loopback sempre existe (DEF-12.1-03).
- Correção do import circular (DEF-12.1-02).
- Correção do favicon (UI-1).

## 2. Defeitos encontrados e corrigidos (todas as rodadas)

| ID | Defeito | Prova | Correção | Teste |
|---|---|---|---|---|
| DEF-12.1-01 | `tests/test_dashboard.py` importava `tests.*` e quebrava com o executável `pytest` | reproduzido (12.1.0) | import local | suíte |
| DEF-12.1-02 | `import hardware_pulse.music.genres` falhava isoladamente; também ocorre no HEAD | traceback reproduzido no HEAD extraído | `AppConfig.genres` com `field(default_factory=GenreConfig)` | `test_genres_package_imports_standalone_without_circular_import` |
| DEF-12.1-03 | A rede nunca alimentava a música: o agregado exigia uma única interface e a `lo` sempre existe | sessão real: download de 1,07 GB sem efeito | seleção automática ignora loopback; duas externas continuam `UNAVAILABLE` | 3 testes + repetição ao vivo |
| DEF-12.1-04 | Roteiro Windows não iniciava nas etapas de gênero/longform (modo legado + gêneros) | leitura de `config.py:677-679` | `PC_MUSIC_COMPOSER_MODE=autonomous` explícito | sem PowerShell aqui; ver §5 |
| DEF-12.1-05 | Roteiro Windows vazava variáveis entre etapas | leitura do roteiro | `Start-App` restaura o ambiente após iniciar o filho | idem |
| DEF-12.1-06 | `uv run` sem extra removeria os pacotes de áudio a cada chamada | `uv sync --locked --dry-run` neste host: "Would uninstall 7 packages" | `--extra audio` em todas as chamadas | dry-run reproduzido |
| GC-1 | Telemetria retida inflava a varredura gen2 | censo: 70 % de 119 mil objetos; gen2 coletava 0 objetos | tuplas exatas não rastreadas, linhas compartilhadas | `tests/test_gc_pressure.py` |
| LA-1 | Com lookahead 0, 15,5 % dos eventos chegavam atrasados | baseline de 10 min | `CompositionSequencer(lookahead_seconds)`, 60 ms | `tests/test_sequencer.py` |
| UI-1 | 404 em `/favicon.ico` | Chromium 19/20 | ícone inline `data:,` | navegador |
| MET-1 | A métrica "frases de uma linha" ignorava o papel `drums` (erro meu, na própria ferramenta) | inspeção dos dados | corrigido antes de reportar | — |

## 3. Scheduler, GC e desempenho

### 3.1 Causas comprovadas (rodadas anteriores)
- **Lookahead 0:** eventos entregues no próprio prazo ou depois dele. Com 60 ms
  de lookahead, os eventos com folga negativa caíram de ~300 para 2 em 1971.
- **GC gen2:** percorria cerca de 85 mil objetos de telemetria retidos
  (`MetricSample` e `_Point`) e não liberava nada. As notas com atraso acima de
  10 ms coincidiram com essas pausas. Depois da correção, a mediana da gen2
  ficou em ~12 ms.
- Os limiares do GC não foram alterados, o GC não foi desligado e o limite de
  descarte (75 ms) não foi elevado.

### 3.2 Lookahead e latência dos controles
- A pausa congela o relógio de beats.
- `set_bpm` retemporiza os eventos já enfileirados.
- Mute, volume e pan agem no worker de áudio, fora da fila.
- A troca de gênero ocorre em fronteira de frase.

Tudo isso está coberto por testes. O lookahead só antecipa até 60 ms de eventos
já decididos. A latência acústica dos controles não foi medida: isso exige
captura externa.

### 3.3 Histórico (preservado)
As tabelas antes e depois da primeira rodada (3×10 min do original contra 3×10
min do final, mais 30 e 60 min) estão em `consolidation-status.md`. Esses
números são históricos: foram medidos com o código congelado antes da correção
de rede.

### 3.4 Investigação da degradação em sessões longas (esta rodada)

**Hipóteses em aberto** depois da primeira rodada:
- H1: o ambiente WSL2 fica mais lento.
- H2: algum componente da aplicação fica mais caro com o tempo.
- H3: alguma estrutura cresce em tamanho sem aumentar a contagem de objetos, o
  que deixaria a gen0 mais lenta.

**Método.** `phase12_1_scheduler_probe.py --windows 60` com o código atual
(correção de rede incluída), durante 60 minutos. Por janela de 60 s, registra:
- calibração: tempo mínimo de 3 execuções de um laço Python fixo;
- steal e CPU do host;
- CPU por thread;
- pausas de GC por geração;
- atraso de despacho.

A cada 5 minutos, varre também os maiores contêineres vivos. Depois rodei um
censo de 35 minutos com `tracemalloc`, tirando o snapshot base aos 10 minutos.

**Resultados.** 8112 note-ons, 0 descartes, atraso p95 de 1,89 ms e máximo de
13,8 ms.

| janela | calibração (ms) | CPU do processo % | thread de mapeamento % | steal % | gen0 p50 (ms) | atraso máx. (ms) | RSS (MB) | objetos rastreados |
|---|---|---|---|---|---|---|---|---|
| 1 min | 11,5 | 9,3 | 4,6 | 0,0 | 0,60 | 5,4 | 40,2 | — |
| 5 min | 11,0 | 11,1 | 6,0 | 0,0 | 1,16 | 10,3 | 44,6 | 35 959 |
| 15 min | 10,4 | 10,6 | 5,8 | 0,0 | 3,67 | 3,5 | 45,4 | 36 567 |
| 30 min | 10,9 | 10,3 | 5,6 | 0,0 | 2,13 | 5,3 | 46,1 | 36 557 |
| 45 min | 10,7 | 10,6 | 5,6 | 0,0 | 4,67 | 5,5 | 47,4 | — |
| 60 min | 12,0 | 10,2 | 5,6 | 0,0 | 2,64 | 5,2 | 47,8 | 36 797 |

**Conclusões:**
- **H1 refutada.** O laço de calibração fica estável (~10–12 ms, com picos
  isolados que não persistem) e o steal fica em 0,0 % em todas as janelas.
  Nada indica que o WSL2 ficou mais lento.
- **H2 refutada para CPU e atraso.**
  - A CPU sobe nos primeiros 5 minutos e depois fica plana (10,2–11,1 %).
  - O aquecimento vem da thread de mapeamento, que vai enchendo os históricos
    até 2048 pontos por série; o custo por ciclo então estabiliza. Isso foi
    comprovado pela CPU por thread.
  - O planejamento já tinha sido descartado offline (600 frases, p50 estável).
  - O atraso por janela não cresce.
  - A diferença "8,4 % (10 min) contra 11,9 % (60 min)" da rodada anterior
    vinha de comparar médias de duração diferente e de a rede ainda não estar
    ativa nos benchmarks de 10 minutos. Não era degradação contínua.
- **H3 parcialmente refutada.**
  - A mediana da gen0 sobe de 0,6 para 2–4 ms nos primeiros 15 minutos e depois
    oscila sem tendência; o máximo de gen2 fica entre 21 e 43 ms, sem tendência.
  - A contagem de objetos rastreados fica estável (36–43 mil).
  - Os maiores contêineres vivos são o histórico de 600 snapshots, filas de 590
    a 2048 itens e uma lista de 4203 itens: todos limitados.
- **Ponto em aberto: crescimento lento de RSS.** O RSS passa de 45,4 para
  47,8 MB entre os minutos 15 e 60, cerca de 3 MB/h e linear.
  - O `tracemalloc` (base aos 10 minutos) mostra crescimento Python pequeno: o
    maior item da aplicação é +140 KB em `collectors/counters.py:36`.
  - Os baselines de contadores não crescem: 7 instâncias com tamanhos fixos
    entre 20 e 110 s.
  - A deque de 8192 atrasos do scheduler enche em cerca de 60 minutos e
    explica parte do crescimento, mas é limitada.
  - O resto do RSS não foi atribuído. Hipóteses não comprovadas: fragmentação
    do alocador ou memória de extensões em C.
  - Procedimento para fechar: uma sessão de 3 horas ou mais para verificar se o
    RSS satura.
  - Estado: **não reproduzido como vazamento, com procedimento**.

### 3.5 Benchmarks finais (código final congelado, sem profiling)

Código congelado após as correções desta rodada, incluindo a rede e as duas regras a
mais do mapeador (impressão da árvore `eddcc0bd…`). Configuração: longform/lofi,
seed 0, telemetria real, lookahead de 60 ms, mesmo host, sem instrumentação por janela.

| execução | note-ons | drops | headroom < 0 | atraso p95 / p99 / máx (ms) | gen0 p50 / máx (ms) | gen2 n / p50 / máx (ms) | CPU % | RSS início → fim (MB) | objetos rastreados |
|---|---|---|---|---|---|---|---|---|---|
| 10 min #1 | 2026 | 0 | 2 | 1,00 / 5,22 / 7,59 | 0,70 / 5,2 | 6 / 11,7 / 13,7 | 8,75 | 33,1 → 47,1 | 33 424 |
| 10 min #2 | 2023 | 0 | 2 | 0,97 / 5,22 / 7,32 | 0,69 / 15,1 | 6 / 12,7 / 30,0 | 8,55 | 30,1 → 43,7 | 35 660 |
| 10 min #3 | 2023 | 0 | 2 | 0,47 / 5,20 / 9,24 | 0,68 / 5,0 | 6 / 10,3 / 17,6 | 8,66 | 29,5 → 43,6 | 36 168 |
| 30 min | 4453 | 0 | 2 | 0,65 / 5,18 / 12,3 | 0,94 / 15,6 | 10 / 12,7 / 18,8 | 8,68 | 29,8 → 44,1 | 35 668 |
| 60 min | 8105 | 0 | 2 | 0,60 / 5,22 / **23,1** | 1,31 / 19,4 | 16 / 14,7 / 29,6 | 8,96 | 29,8 → 44,8 | 36 368 |

- **Comparação com a primeira rodada** (código anterior, sem rede):
  - a CPU agora fica plana entre 10, 30 e 60 minutos (8,6–9,0 %), contra 8,4 → 11,2 → 11,9 % antes;
  - na sessão de 60 minutos, o máximo da gen2 caiu de 56,1 para 29,6 ms e o atraso máximo de 53,8 para 23,1 ms;
  - o p95 ficou entre 0,47 e 1,00 ms, atendendo a meta de ≤ 1 ms no probe.
- **Ressalva sobre a CPU de 10,4 % na investigação:** os ~10,4 % de CPU da
  investigação (§3.4) incluem a própria instrumentação por janela (calibração,
  CPU por thread e varreduras). Os benchmarks acima não têm essa instrumentação.
- **Atraso máximo de 23,1 ms em 60 minutos:** ocorreu uma vez, acima da meta
  informal de 10 ms, sem descarte (o limite é 75 ms). Não foi correlacionado,
  porque a bateria final não tem profiling.

**Servidor real, 15 minutos, com e sem dashboard** (`tools/phase12_session.py`,
sem áudio, preferências desligadas; o dashboard aberto no Chromium headless
alternou 45 vezes entre as 8 áreas e fez 2260 requisições, sem falhas nem erros de
console):

| | CPU média / p95 (%) | atraso p95 / máx (ms) | drops | planejamento p99 (ms) | RSS máx (MB) |
|---|---|---|---|---|---|
| sem dashboard | 9,0 / 9,7 | 1,27 / 26,3 | 0 | 15,1 | 74,6 |
| com dashboard | 11,4 / 17,5 | **3,92 / 71,5** | 0 | 11,3 | 110,6 |

- **Ponto em aberto (risco residual):** com o dashboard aberto, o p95 do atraso
  triplica e o máximo chega a 71,5 ms, perto do limite de descarte de 75 ms,
  ainda sem descarte. O p95 sem dashboard (1,27 ms) também passa um pouco da
  meta de 1 ms nesse modo de servidor.
- **Hipótese não comprovada:** a serialização das rotas da API no mesmo
  processo compete pelo GIL com o scheduler.
- **Procedimento para fechar:** medir o tempo por rota correlacionado ao atraso
  das notas, e repetir a comparação no Windows nativo (sessão integrada da etapa
  `stability`).
- **Estado:** parcialmente resolvido (item 49).

### 3.6 Rodada 3 — dashboard e similaridade temática

**Causa do atraso com o dashboard (item 49).** Medição por rota com o servidor
real (30 requisições cada, servidor aquecido):

| rota | antes p50 | depois p50 | resposta |
|---|---|---|---|
| `/api/telemetry/history` (Visão geral, a cada 5 s) | **347 ms** (máx 459) | **5,5 ms** | 43–91 KB |
| `/api/telemetry/current` | 4,2 ms | 4,5 ms | 235 KB |
| `/api/stats` (seções do dashboard) | 3,7 ms | 3,9 ms | 65 KB |
| demais rotas | 1,5–2,2 ms | igual | 1–88 KB |

`Sampler.get_history()` materializava um `HistorySample` por métrica de cada
uma das ~600 entradas a cada chamada (~480 mil objetos), segurando o GIL por
~350 ms e gerando lixo para o GC. Correção sem mudar a arquitetura:
`get_history_entries()` devolve as tuplas imutáveis já guardadas;
`telemetry_history` aplica o stride antes de ler linhas e lembra a posição de
cada série (e a ausência, invalidada quando o layout muda). Testes:
`tests/test_history_route_cost.py` (saída idêntica ao caminho antigo; leituras
limitadas).

Benchmark repetido (15 min cada, mesmo código, mesmas condições, uma após a
outra; `PC_MUSIC_PREFERENCES_FILE=off`; ambas com o estudo de memória rodando
em paralelo em outro processo):

| condição | p95 despacho | máx | drops | CPU % (1 núcleo) | RSS máx |
|---|---|---|---|---|---|
| sem dashboard (rodada 2) | 1,27 ms | 26,3 ms | 0 | 9,0 | 74,6 MB |
| com dashboard (rodada 2) | 3,92 ms | 71,5 ms | 0 | 11,4 | 110,6 MB |
| sem dashboard (rodada 3) | 1,22 ms | 11,8 ms | 0 | 9,6 | 76,0 MB |
| **com dashboard (rodada 3)** | **1,77 ms** | **38,4 ms** | **0** | 10,4 | 79,8 MB |

Margem até o limite de 75 ms: 36,6 ms no pior caso. **Meta p95 ≤ 1 ms não
atingida** no servidor completo — nem sem dashboard (1,22 ms): o servidor
(telemetria real, gêneros, longform, HTTP) tem custo de base acima da sonda
sem HTTP (0,47–1,0 ms). Resta +0,55 ms de p95 atribuível ao dashboard; as
próximas candidatas, por custo medido, são `/api/telemetry/current` (235 KB a
cada 2 s) e `/api/stats`. Não otimizadas nesta rodada (sem evidência de que
seriam a causa do resíduo).

**Similaridade temática (item 42).** Nova métrica procedural
`music/longform/thematic_similarity.py` (alinhamento semi-global de passos
`(intervalo, log2 IOI)`; relações direta, inversão, retrógrado,
retrógrado-inversão; busca explícita de escala de andamento; fusão 2→1 para
ornamento; extremidades livres para fragmento/extensão/repetição; `score` da
célula inteira e `containment`). Avaliação `tools/phase12_1_similarity_eval.py`:
gerador real, 8 gêneros × compassos, 30 temas por seed; calibração seeds 1–4,
validação seeds 101–104; 27 720 pares relacionados e 7 560 independentes em
cada conjunto. Houve **três versões**; v2 e v3 corrigiram defeitos de projeto
achados na avaliação e em testes (normalização pela mediana quebrava ornamento e
fragmento; retrógrado inverte durações, não IOIs) — nenhum limiar foi
ajustado para passar.

| métrica (seeds de validação) | AUC | aceita relacionados @ ~5 % FA | piso que mantém ≥ 99 % relacionados: aceita independentes |
|---|---|---|---|
| `similarity` (antiga, direta) | 0,69 | 26 % | 98 % |
| `related_similarity` (antiga) | 0,72 | 37 % | 94 % |
| `thematic.score` | 0,85 | 60 % | 76 % |
| **`thematic.containment`** | **0,988** | **90 %** (FA 1,8 %) | **19,8 %** |

AUC por transformação (containment): inversão 0,998, aumentação/diminuição/
fragmentação/extensão/deslocamento 0,998, ornamento 0,986, variações 0,98–0,99,
encadeadas 0,946, **retrógrado 0,979 mas só 68 % aceitos** (a duração do 1º
passo não é observável). Por tamanho: 3–4 notas 0,972; 5–6 0,996; 7–8 0,999.

Integração: o piso de desenvolvimento do diretor passou a
`DEVELOPMENT_CONTAINMENT_FLOOR = 0.86` pela regra declarada antes (valor que
mantém ≥ 99 % das transformações legítimas na calibração = 0,8625). O piso de
retorno (0,7, direto) **não mudou**. `similarity_log` registra a medida nova.
Custo: 0,8 ms típico, 3,5 ms pior caso por chamada.

**Memória — sessão de 190 min (item 45, rodada 3).** `phase12_1_scheduler_probe.py
--minutes 190 --telemetry real --mode auto --lookahead-ms 60 --memory-study 300`
(tracemalloc ativo; amostra a cada 5 min, diff do tracemalloc a cada 30 min,
relatório incremental `.memory.jsonl`). 26 054 note-ons, **0 descartes**.

| min | RSS MB | Python rastreado MB | objetos rastreados pelo GC | malloc em uso MB | livre retido pelo glibc MB | deque de atraso |
|---|---|---|---|---|---|---|
| 5 | 67,5 | 15,8 | 35 329 | 28,6 | 2,8 | 1 407 |
| 35 | 113,4 | 18,7 | 35 389 | 33,0 | 24,7 | 5 026 |
| 65 | 130,8 | 19,3 | 35 415 | 34,5 | 30,4 | 8 192 (cheia) |
| 125 | 166,5 | 20,8 | 37 497 | 37,8 | 41,7 | 8 192 |
| 190 | 178,0 | 22,3 | 37 098 | 40,9 | 44,5 | 8 192 |

Leitura:
- **Objetos rastreados pelo GC estáveis** (35–37 mil) por 3 h.
- **Estruturas limitadas da aplicação:** a deque de atraso do scheduler enche
  até 8192 em ~60 min e para; histórico do sampler fixo em 600; mapeamento
  ~40 mil pontos sem tendência.
- **Crescimento Python após 60 min (~1,4 MB/h)**: o diff do tracemalloc aponta,
  em todos os intervalos, as linhas 107/133/135 da **própria sonda** (listas
  sem limite de pausas de GC, folga e atraso; ~1 MB/h). Linhas da aplicação
  (`collectors/base.py:90`, `musical_mapping.py:961`) oscilam ±46 KB sem
  tendência; `scheduler.py:477` cresce só até a deque encher.
- **RSS 67 → 178 MB** cresce em degraus nos instantes dos snapshots do
  tracemalloc (35, 65, 95, 125 min) e acompanha a memória livre retida pelo
  glibc (2,8 → 44,5 MB): custo da instrumentação + retenção do alocador. Esta
  sessão instrumentada **não** mede o RSS da aplicação; a sessão de 60 min sem
  tracemalloc (rodada 2) teve 45,4 → 47,8 MB entre 15 e 60 min.
- **Conclusão:** nenhum crescimento atribuível a código da aplicação no nível
  Python; o "~3 MB/h" anterior é explicado em boa parte pelas listas da sonda e
  pelo preenchimento da deque. **Não** se declara ausência definitiva de
  vazamento nativo (FluidSynth/PortAudio não participam desta sonda; malloc em
  uso inclui o custo do próprio tracemalloc). Pendente: sessão longa nativa
  com áudio real (Windows), sem tracemalloc.

## 4. Matriz de fechamento

Os itens 1–38 são os da rodada anterior, revisados. Os itens 39–48 são novos
desta revisão. Em cada item:

- **Exigência:** o que o plano pede.
- **Problema:** o defeito ou limitação identificada.
- **Correção:** o que foi implementado.
- **Arquivos:** arquivos e funções envolvidos.
- **Testes:** testes realizados.
- **Evidência:** a prova obtida.
- **Estado.**
- **Justificativa:** por que o item ainda tem pendência, quando tem.
- **Dependência:** ambiente nativo ou avaliação humana necessária.

### Áudio (F8/8.1, frente 12.1.1)

**1. Estalos associados ao Lead**
- **Exigência:** reproduzir com DSP em bypass; isolar o Lead; analisar ataques, releases, retriggers, clipping, saltos de bloco e underruns; não trocar o timbre para mascarar o problema.
- **Problema:** não há áudio nativo neste host. A associação histórica com o Lead nunca foi uma prova de causa.
- **Correção:** ferramentas objetivas para distinguir as causas:
  - `pcm_analysis.analyze_pcm`: descontinuidades e alinhamento com a borda de bloco (defeito de processamento em bloco) contra não alinhadas (evento ou preset), clipping e dropouts;
  - `recorder.DeviceStreamRecorder`: o PCM exato entregue ao PortAudio, inclusive o silêncio de underrun;
  - o callback já registrava saltos entre blocos, falhas de sequência e underruns;
  - o roteiro grava cada etapa e analisa os WAVs.
- **Arquivos:** `audio/pcm_analysis.py`, `audio/recorder.py`, `audio/output.py` (`PCMOutputCallback.recorder`), `audio/audio_engine.py` (`_initialize_pcm`, `shutdown`, `device_recording`), `tools/phase12_1_pcm_check.py`, `tools/windows/phase12_1_native.ps1` (`ab`).
- **Testes:** `tests/test_pcm_analysis.py` (9) e `tests/test_device_recorder.py` (5).
- **Evidência:** a cadeia DSP real (Pedalboard) em blocos de 128, 256, 512 e 1024, com mudanças de volume, mute e bypass, produziu 0 descontinuidades e 0 clipping. Isso demonstra **ausência de descontinuidades nos cenários testados** (sinais sintéticos, blocos e transições listados); **não** exclui definitivamente o DSP nem a rampa de volume como causa de estalos na execução real, com SoundFont, síntese e dispositivo, que **não foram testados** aqui.
- **Estado:** bloqueado externamente.
- **Justificativa:** a FluidSynth e o dispositivo são necessários. O DSP isolado foi verificado aqui.
- **Dependência:** Windows nativo, SoundFont e escuta.

**2. Comparação A/B de presets do Lead**
- **Exigência:** repetir exatamente os mesmos eventos nos programas 28, 0, 24, 73 e 40, verificando banco, canal e preset efetivo.
- **Problema:** depende de FluidSynth e SoundFont.
- **Correção:**
  - a captura e o replay preservam os controles MIDI novos, reescalonados (12.1.3);
  - o roteiro faz o replay, os testes A–J e o render offline por programa, e analisa os WAVs;
  - o `/api/mixer` cruza programa pedido e efetivo.
- **Arquivos:** `audio/diagnostic_sessions.py` (`_rescaled_controls`, `render_captured_sequence_wav`), `music/lead_event_capture.py` e o roteiro.
- **Testes:** `tests/test_midi_controls.py` (ida e volta da captura e reescala).
- **Evidência:** só a parte headless (captura e reescala).
- **Estado:** bloqueado externamente.
- **Justificativa:** sem synth não há PCM nem preset efetivo.
- **Dependência:** nativa e escuta.

**3. Matriz de diagnóstico A–J**
- **Exigência:** rodar A–J no Muted Guitar e num instrumento sustentado.
- **Problema e correção:** a matriz existia desde a F8.1, mas o roteiro anterior não conseguiria rodar as etapas de gênero (DEF-12.1-04). O roteiro corrigido roda A–J nos 5 programas, incluindo o 28 (Muted Guitar) e o 73 (Flute, sustentado).
- **Arquivos:** `phase12_1_native.ps1` (`ab`) e `diagnostic_sessions.start_synth_tests`.
- **Testes:** os da F8.1, já existentes.
- **Evidência:** nenhuma nativa.
- **Estado:** bloqueado externamente.
- **Dependência:** nativa.

**4. Underruns, underflows e latência históricos** (127 underruns, 3 underflows, 1,47 s de silêncio, latência reportada de 209 ms)
- **Exigência:** medir de novo sem assumir que persistem; varrer blocos de 128 a 1024 e 44,1/48 kHz; não aumentar o buffer às cegas.
- **Correção:**
  - etapa `sweep` com 8 combinações de 3 minutos, todas gravadas e analisadas;
  - o resumo calcula os deltas de underruns, underflows, erros de callback e blocos descartados, além da latência reportada (bloco + fila + PortAudio), contra a meta de ≤ 50 ms.
- **Arquivos:** roteiro (`sweep`) e `phase12_1_native_summary.summarize_session`.
- **Testes:** `tests/test_native_summary.py`.
- **Evidência:** só a ferramenta foi validada, com dados de teste.
- **Estado:** bloqueado externamente.
- **Dependência:** nativa.

**5. Pipeline PCM e DSP**
- **Exigência:** validar efeitos e PCM reais, rampas, limiter e clipping final.
- **Correção:** teste da cadeia real em blocos, com controles mudando (ver item 1). O analisador objetivo agora está disponível para o PCM nativo.
- **Arquivos:** `audio/processor.py` (inalterado), `audio/effects.py` (inalterado) e os novos módulos de análise.
- **Testes:** `test_real_dsp_chain_is_continuous_across_blocks_and_control_changes[128|256|512|1024]` e os testes de DSP existentes.
- **Evidência:** a cadeia Pedalboard real, rodando no Linux, não tem descontinuidade de bloco nem clipping.
- **Estado:** parcialmente resolvido.
- **Justificativa:** o DSP foi provado aqui. A síntese e a saída no dispositivo dependem da plataforma nativa.
- **Dependência:** nativa.

**6. Sessão integrada de 30/60 min com áudio nativo**
- **Correção:** etapa `stability`, com 30 minutos de gênero e 60 minutos de longform com o dashboard aberto, gravada; o snapshot após o stop verifica notas presas.
- **Estado:** bloqueado externamente.
- **Dependência:** nativa e escuta.

### Controles MIDI e articulações (frente 12.1.3)

**13. Vibrato, portamento, CC1/5/11/64/65 e pitch bend** (este item reúne os tópicos 6 a 9 pedidos)
- **Exigência:** contrato tipado e retrocompatível de controles com tempo, ordem e validação; reset em troca de programa, mute, solo e stop; não declarar uma articulação executada só porque existe no enum.
- **Correção:**
  - **contrato:** `ControlPoint` (CC 1, 5, 11, 64 e 65, e pitch bend) e `MusicalEvent.controls`;
  - **scheduler:** posse dos controladores por canal (`_control_users`), reset quando o último usuário termina, liberação na pausa;
  - **motor de áudio:** `send_control_at`; CC64 = 0 antes do CC123 em mute e stop; a troca de programa envia CC64 = 0, CC123 e CC121 (reset de todos os controladores, inclusive bend) antes de selecionar.
- **Realizações:**
  - **vibrato:** rampa de CC1 (24, 44, 60 e 72) na segunda metade da nota, para notas de pelo menos 240 ticks;
  - **portamento:** CC65 = 127 e CC5 = 40, com duração em legato;
  - **sustain:** CC64 = 127 no ataque, liberado no fim;
  - **pitch bend:** scoop de −4096 até o centro no primeiro quarto da nota (rock e metal).
- **Arquivos:** `music/controls.py`, `music/events.py`, `music/scheduler.py` (`_send_control`, `_release_controls`), `audio/audio_engine.py`, `music/genres/articulation.py` (`control_points`) e `music/genres/engine.py` (`_note_controls`).
- **Testes:** `tests/test_midi_controls.py` (~20) e `tests/test_genres.py`.
- **Evidência:** comandos MIDI corretos verificados em testes, inclusive limites, ordem, replay e liberação.
- **Estado:** parcialmente resolvido.
- **Justificativa:** a resposta audível de cada preset a CC1, CC5 e CC65 depende da SoundFont. O pitch bend é contado como aplicado ou não suportado pelo backend.
- **Dependência:** escuta nativa.

**10. Articulações instrumentais**
- **Exigência:** legato, expressão, ornamentação e técnicas pertinentes, com fallback explícito.
- **Situação:**
  - `REALIZATION` documenta como cada articulação é realizada de fato: por duração e velocity (legato, staccato, tenuto, marcato, accent, palm mute), por padrão de notas (strum, tremolo, trill, glissando, ornament), por preset (pizzicato → GM 45 em cordas) ou por controle (sustain, vibrato, portamento, bend, expression);
  - a agógica intra-compasso é nova nesta fase;
  - **não implementei swell intra-nota de CC11.**
- **Por que não o swell:** o CC11 já pertence ao mix por evento (`channel_expression`), que o motor de áudio guarda em cache por canal. Um controle por nota restauraria o CC11 para 127 no fim da nota, e o cache não reenviaria o valor do mix; o canal ficaria mais alto do que o pedido. A dinâmica de frase continua por velocity (crescendo até o clímax, decrescendo na cadência; `articulation.py`, perto da linha 273).
- **Testes:** `tests/test_genres.py` (controles, agógica).
- **Estado:** parcialmente resolvido. O swell é uma limitação intencional e justificada.
- **Dependência:** escuta, para saber se a articulação é percebida.

### Orquestração e mixagem (frente 12.1.4)

**11. Perfis dos 128 instrumentos**
- **Exigência:** refinar os perfis das 16 famílias GM e da percussão; consultar o preset efetivo; separar heurística de propriedade acústica.
- **Situação:**
  - o catálogo com 128 programas e percussão foi verificado no navegador (filtro de família);
  - o snapshot de gênero deixou de afirmar `program_verified: False` sem consulta;
  - o `/api/mixer` informa `effective_matches_request`, que é `None` quando não se sabe;
  - os perfis de alcance, polifonia e idiomatismo continuam sendo heurísticas de família.
- **Estado:** parcialmente resolvido.
- **Justificativa:** sem SoundFont não dá para medir a resposta acústica de cada preset. Calibrar os perfis exige escuta.
- **Dependência:** nativa e escuta.

**12. Orquestração**
- **Exigência:** uma única cadeia de decisões; corrigir cruzamentos e polifonia; evitar solo involuntário com textura baixa.
- **Evidência medida** (`phase12_1_genre_metrics.py`, 8 gêneros × 4 seeds, textura média e baixa):
  - cruzamento melodia/baixo de 0 a 0,4 % (rock 0,4 %, metal 0,2 %);
  - polifonia máxima de 7 a 12;
  - 0 notas MIDI fora da faixa segura.
- **Textura baixa:** com textura baixa, a formação usa o mínimo de linhas do gênero em ordem de prioridade. Metal fica com riff de guitarra (harmonia) e bateria; electronic, com baixo e bateria. É política documentada em `genres/formation.py` ("acompanhamento esparso, não solo"); não há solo melódico involuntário.
- **Estado:** parcialmente resolvido.
- **Justificativa:** a estrutura foi verificada. O equilíbrio e a adequação dependem de escuta.

**15. Mixer só aplicava volume/pan no próximo evento**
- **Correção:** `AudioEngine.set_channel_mix_override` envia CC7/CC10 na hora (inclusive com notas sustentadas). Controles por evento não desfazem o override, e limpar o override devolve os últimos valores dos eventos.
- **Testes:** `tests/test_midi_controls.py`.
- **Estado:** resolvido com evidência no nível de comando MIDI.
- **Dependência:** escuta, para confirmar a percepção.

**16. Mixer com F9 (canais dinâmicos)**
- **Correção:** rota `orchestration_role`.
- **Estado:** resolvido com evidência (testes).

**17. Mute diagnóstico só nos 5 nomes legados**
- **Correção:** as nove linhas passam pelo LineMixer (`server.py`, rota de mute diagnóstico).
- **Testes:** `tests/test_local_policy.py`.
- **Estado:** resolvido com evidência.

**18. Mixagem PCM independente (stems)**
- **Exigência:** avaliar com prova de conceito e benchmark; não impor vários sintetizadores sem necessidade.
- **Viabilidade:** depende da FluidSynth com saída multicanal (`audio-groups`) ou de várias instâncias do synth, além de medir CPU e latência. Nada disso pode ser executado aqui.
- **Situação:** o mixer segue rotulado como mixer MIDI por canal, e o crossfade real não foi simulado com troca de programa.
- **Estado:** bloqueado externamente.
- **Justificativa:** é expansão opcional e depende de benchmark nativo.
- **Dependência:** nativa.

### Gêneros, teoria e forma longa (frentes 12.1.5 e 12.1.6)

**34. Refinamento dos oito gêneros (heurísticas não calibradas)**
- **Medido** (8 × 4 seeds, 24 frases, textura média; detalhes por gênero em `consolidation-status.md`):
  - repetição de melodia por compasso: 0,0;
  - progressões distintas: 42 % (electronic) a 83 % (rock);
  - compassos de melodia distintos: 96 a 100 %;
  - cadências por gênero, por exemplo: metal com frígia, modal e autêntica; jazz com autêntica e meia cadência; ambient com aberta e plagal.
- **Estado:** bloqueado externamente.
- **Justificativa:** o plano exige calibrar com escuta, e não só com métricas.
- **Dependência:** escuta por gênero.

**15b. Harmonia avançada**
- **Situação:** dominantes secundárias, tonicização, substituições, empréstimo modal, aproximação cromática e diminuto de passagem já existiam (F10) e são limitados (no máximo 45 % de acordes cromáticos).
- **Novo nesta fase:** acorde de entrada real na modulação (`plan_skeleton(entry_chord=...)`) e testes de distinção tonal (item 43).
- **Estado:** parcialmente resolvido.
- **Justificativa:** a qualidade da harmonia depende de escuta.

**30. Contraponto**
- **Correção:**
  - cânone estrito (oitava ou quinta abaixo), com proporção de dissonâncias em tempo forte de até 1/3 e fallback registrado para imitação;
  - pedido apenas em classical e orchestral, na seção de imitação (`lines.compose_canon`, `planner.py`, `director.py`).
- **Testes:** os testes de cânone em `tests/test_longform.py`.
- **Estado:** parcialmente resolvido.
- **Justificativa:** não é contraponto livre, e fuga não é requisito.
- **Dependência:** escuta.

**28. Temas de um compasso / desenvolvimento temático**
- **Correção:** períodos de 4 compassos (antecedente aberto e consequente fechado), também no retorno (`themes.period_tails`, `director.py`, `lines.place_theme`).
- **Testes:** os testes de período.
- **Estado:** resolvido com evidência no nível estrutural.
- **Dependência:** escuta para a qualidade.

**29. Modulações**
- **Correção:** diminuto enarmônico, aumentado enarmônico, nota comum, acorde de entrada e confirmação (`longform/tonal.py`).
- **Testes:**
  - os testes de modulação;
  - **novos:** `test_local_tonicization_and_borrowing_never_change_the_key_without_modulation` e `test_every_key_change_is_backed_by_a_recorded_modulation`.
- **Estado:** resolvido com evidência no nível estrutural.

**31. Rubato e micro-timing**
- **Correção:** agógica intra-compasso, limitada a 36 ticks, só na melodia e sem deriva (`articulation.agogic_shaping`), e o lookahead do scheduler.
- **Testes:** teste de agógica e os testes de deriva preservados (960 ticks por semínima).
- **Estado:** resolvido com evidência no nível de eventos.
- **Dependência:** escuta.

**32. Timbre só no início da seção**
- **Correção:** troca de timbre no meio da seção, em papéis de acompanhamento, mantida até o fim da seção (`director.section_programs`).
- **Estado:** resolvido com evidência.

**33. Pausa silenciosa entre composições**
- **Correção:** ponte (díade sustentada no pad) ou silêncio, configurável (`PC_MUSIC_LONGFORM_TRANSITION`).
- **Estado:** parcialmente resolvido.
- **Justificativa:** o crossfade real exige dois caminhos de áudio (item 18).

### Telemetria e adaptação (frente 12.1.7)

**7. Adaptação estrutural à telemetria real**
- **Evidência:** sessões reais rotuladas, executadas por mim como atividades controladas:
  - **compilação real:** `energy` +0,34, `tension` +0,16, +9 BPM;
  - **download real** (1 GB), depois do DEF-12.1-03: `melodic_activity` subiu de 0,085 para 0,94, e o BPM de 76 para 84,5;
  - **retorno ao repouso** observado.
- **Não feito:**
  - jogo ou atividade gráfica, porque não há GPU no WSL2 (dimensões de GPU indisponíveis, não tratadas como zero);
  - adaptação persistente em horizontes longos (mais de 30 minutos), não exercitada.
- **Estado:** parcialmente resolvido.
- **Justificativa:** a parte local e estrutural foi comprovada. A atividade gráfica e a percepção auditiva ficam para a sessão nativa integrada.
- **Dependência:** nativa e escuta.

**36. A rede não influenciava a música (DEF-12.1-03)**
- **Estado:** resolvido com evidência.

### Dashboard, segurança e persistência (frente 12.1.8)

**20. Segurança das rotas** (cliente/Host local em `/` e `/api/stats`)
- **Correção:**
  - `LocalOnlyMiddleware` em todas as rotas: estáticos, telemetria, OpenAPI e operações antigas;
  - verifica cliente loopback (IPv4 e IPv6), Host loopback ou `localhost` e Origin;
  - corpo limitado a 4096 B (413).
- **Testes:** `tests/test_local_policy.py` (matriz de violações, 5 rotas, middleware instalado).
- **Estado:** resolvido com evidência.

**21. Sem autenticação (token local)**
- **Estado:** limitação intencional justificada.
- **Justificativa:** o servidor escuta só em loopback, com Host e Origin verificados contra DNS rebinding. O atacante restante é um processo local do mesmo usuário, que conseguiria ler um token no mesmo perfil. O token não acrescentaria isolamento real, e não há administração remota.

**19. Persistência de configurações**
- **Correção:** `preferences.py` versionado, com validação, escrita atômica, quarentena para arquivo corrompido ou de versão incompatível, reset e precedência config < arquivo < execução. Não persiste reprodução, solo, segredos nem telemetria.
- **Testes:** `tests/test_preferences.py` (9).
- **Evidência:** o servidor real gravou as preferências e as reaplicou depois de reiniciar (`applied_at_start` com `audio.master_volume`).
- **Estado:** resolvido com evidência.

**22. `/api/stats` pesado**
- **Evidência:** a consulta do painel caiu de 302 179 para 65 325 bytes; o contrato padrão foi preservado; uma seção inválida devolve 422.
- **Estado:** resolvido com evidência.

**23. Diagnósticos**
- **Correção:**
  - semântica explícita dos contadores em `/api/performance.event_counters`: accepted, dropped_late, cancelled, dispatched, suppressed, applied_to_synth, rendered e consumed_by_device;
  - o planejado está em `/api/studio`;
  - `device_recording` em `/api/audio/engine`.
- **Testes:** `tests/test_event_lifecycle.py` (3) e `tests/test_dashboard.py`.
- **Evidência:** no servidor real, accepted 326 = dispatched 324 + dropped_late 2.
- **Estado:** parcialmente resolvido.
- **Justificativa:** sem synth, aplicado e renderizado ficam em 0, e consumido fica `None`. Validar esses contadores exige áudio nativo.

**24 a 26. Espectro, "despachado" e altura do tema**
- Análise por canal com correlação L/R: resolvido com evidência.
- "Despachado" ≠ "renderizado": agora há contadores reais quando houver áudio (ver item 23).
- Altura do tema rotulada como contorno relativo: limitação intencional justificada.

**25 e 27. Compatibilidade entre navegadores**
- **Evidência no Chromium 1248 real: 24/24.** Os quatro testes novos cobrem:
  - nome acessível em todos os controles visíveis;
  - regiões nav, header e main, e status anunciado (`aria-live`);
  - Tab alcança a navegação com foco visível, e Enter troca de área;
  - reconexão: a API cai, o painel mostra "offline" e volta a "online" sem recarregar.

  Mais `node --check` e capturas de tela.
- **Não testado:** Firefox e Safari, ausentes neste host (não baixados); leitor de tela real (NVDA ou Narrator).
- **Estado:** parcialmente resolvido.
- **Dependência:** o usuário, no Windows (Edge, Firefox e NVDA).

### Infraestrutura e licenças (frentes 12.1.0 e 12.1.9)

**9 e 35. Licenças e dependências**
- **Situação:**
  - uv 0.13.13 oficial, com sha256 conferido no PyPI;
  - `uv lock --check` passa;
  - `sync --locked --extra audio --group dev` passa;
  - licenças levantadas: **pedalboard é GPL-3.0**, registrado para a sua decisão (nenhuma licença foi escolhida para o projeto); libfluidsynth é LGPL-2.1;
  - as DLLs de `libs/fluidsynth` não têm hash de origem e **não foram executadas**; o roteiro exige `-FluidSynthDir` de uma distribuição verificada.
- **Estado:** parcialmente resolvido.
- **Justificativa:** a procedência da FluidSynth e da SoundFont é confirmada no Windows (etapa `env` grava os hashes).

**10. Checkpoints incrementais**
- **Situação:** as ferramentas gravam JSONL linha a linha; o roteiro grava a sessão a cada 10 s; o WAV de diagnóstico continua válido se o processo for morto.
- **Estado:** resolvido com evidência (teste `test_wav_header_is_valid_before_stop`).

**11b. Regressão de atraso e drops da F11**
- **Estado:** parcialmente resolvido.
- **Evidência:** no probe (sem servidor), 0 drops em 3×10 + 30 + 60 minutos e p95 de 0,47 a 1,00 ms (§3.5).
- **Pendência:** com o servidor e o dashboard aberto, o p95 sobe para 3,9 ms e o máximo para 71,5 ms (item 49).
- **Dependência:** Windows nativo.

**12b. Custo de planejamento por frase**
- **Estado:** não reproduzido com procedimento (600 frases offline, estável).

**37. GC gen2 (GC-1)**
- **Estado:** resolvido com evidência.

**38. Cauda e pausas crescentes em sessões longas**
- **Estado:** não reproduzido com procedimento (§3.4: CPU, GC e atraso estáveis depois do aquecimento; calibração plana; steal 0).

### Itens novos desta revisão

| # | Item | Estado | Evidência / justificativa |
|---|---|---|---|
| 39 | Semântica dos contadores de eventos | parcialmente resolvido | implementado e testado; aplicado, renderizado e consumido só se validam com áudio nativo |
| 40 | Detecção objetiva de estalos e dropouts + gravação do dispositivo | parcialmente resolvido | 14 testes; a cadeia DSP real está limpa; synth e dispositivo pendentes |
| 41 | Defeitos do roteiro Windows (DEF-12.1-04/05/06) | parcialmente resolvido | rodada 3: árvore de processos, porta, isolamento `PC_MUSIC_*`, `-LiteralPath`, disco, `-Resume`, etapa `genres` (8 gêneros); parser oficial OK; **execução nativa adiada pelo usuário** (ambiente preparado em `C:\Users\alexc\hp-validation`) |
| 42 | Pisos de similaridade temática (0,3 e 0,7) | resolvido com evidência (rodada 3); retrógrado e retorno parciais | nova métrica por alinhamento, §3.6: AUC 0,72 → 0,988; piso de desenvolvimento 0,86 por regra declarada (99,1 % mantidos, 19,8 % independentes aceitos contra 94 %); piso de retorno mantido. Anterior: | medido: 0,3 aceita 99,9 % de pares sem relação; 0,7 rejeitaria 100 % das diminuições e aceita 31 % de pares sem relação. A métrica penaliza aumento e diminuição (grade rítmica). Pisos mantidos: subi-los rejeitaria transformações legítimas. A identidade vem da construção (variantes derivadas). Uma métrica com escala temporal e sua calibração exigem escuta (`tools/phase12_1_similarity_calibration.py`) |
| 43 | Distinção entre tonicização, empréstimo e modulação | resolvido com evidência | 2 testes novos |
| 44 | Acessibilidade, teclado e reconexão | parcialmente resolvido | Chromium 24/24; leitor de tela real pendente |
| 45 | Crescimento lento de RSS (~3 MB/h) | parcialmente resolvido (rodada 3) | sessão de 190 min (§3.6): objetos do GC estáveis, estruturas da aplicação limitadas; crescimento Python restante é da própria sonda; RSS dominado por tracemalloc + retenção do glibc. Vazamento nativo não excluído (sem áudio real) |
| 46 | Textura baixa: metal (harmonia + bateria) e electronic (baixo + bateria) | limitação intencional justificada | política de formação documentada; escuta |
| 47 | Swell CC11 intra-nota | limitação intencional justificada | conflito com o CC11 do mix por evento (item 10) |
| 48 | Sintaxe do roteiro PowerShell | resolvido com evidência (rodada 3) | parser oficial do PowerShell 7.4.6 nativo do Windows (zip oficial, SHA-256 conferido): PARSE OK; 18 parâmetros declarados |
| 49 | Atraso de despacho com o dashboard aberto | parcialmente resolvido (rodada 3) | causa comprovada e corrigida: rota de histórico 347 → 5,5 ms (§3.6); com dashboard p95 3,92 → 1,77 ms, máx 71,5 → 38,4 ms, 0 drops; meta p95 ≤ 1 ms não atingida nem sem dashboard (1,22 ms) |

## 5. Validação nativa no Windows — procedimento completo

### 5.1 Pré-requisitos
- **Sistema:** Windows 10 ou 11, 64 bits, nativo (não WSL). Plano de energia "Alto desempenho". Feche navegadores, jogos e sincronizadores durante as medições, exceto onde o roteiro pede atividade.
- **PowerShell 7 ou superior.** Instale com `winget install Microsoft.PowerShell`; isso é feito por você, o roteiro não instala nada.
- **Git** e uma cópia do repositório no branch `fix/phase-12-1-consolidation`.
- **uv 0.13.13** (oficial, <https://docs.astral.sh/uv/>). Se não estiver no PATH, passe `-Uv C:\caminho\uv.exe`.
- **Python 3.12**, obtido pelo uv a partir do `pyproject.toml`.
- **FluidSynth 2.x para Windows x64**, de origem verificável (release oficial em <https://github.com/FluidSynth/fluidsynth/releases>). Confira o SHA-256 contra a página da release e anote. **Não use `libs/fluidsynth` do repositório**: a origem dessas DLLs não está autenticada.
- **SoundFont GM** com licença conhecida, por exemplo GeneralUser GS (licença do autor) ou FluidR3_GM (MIT). A etapa `env` registra o SHA-256.
- **Dispositivo:** saída estéreo (onboard ou interface USB) e fones fechados ou monitores. Desative "melhorias de áudio" do Windows no dispositivo e anote a taxa configurada (Painel de Som → Avançado).

### 5.2 Preparação

```powershell
cd C:\caminho\pc-music
git fetch
git switch fix/phase-12-1-consolidation
git status               # deve mostrar só as alterações em revisão
uv --version             # 0.13.13
uv sync --locked --extra audio --group dev
uv run --locked --extra audio python -c "import fluidsynth, sounddevice; print('ok')"
uv run --locked --extra audio python -m sounddevice   # lista dispositivos; anote o nome ou índice
```

### 5.3 Execução (comando exato)

```powershell
pwsh -File tools/windows/phase12_1_native.ps1 `
    -SoundFont 'D:\sf\GeneralUser-GS.sf2' `
    -FluidSynthDir 'D:\fluidsynth-2.4.x-win10-x64\bin' `
    -AudioDevice 'Alto-falantes (Realtek(R) Audio)' `
    -Step all
```

**Parâmetros opcionais:**
- `-OutDir`: pasta de saída.
- `-BlockSize 256`, `-SampleRate 48000`: bloco e taxa das etapas `ab` e `stability`.
- `-BufferSizes 128,256,512,1024` e `-SampleRates 44100,48000`: combinações do `sweep`.
- `-SweepMinutes 3`, `-GenreMinutes 3`, `-StabilityMinutes 30`, `-IntegratedMinutes 60`, `-ProbeRuns 3`: durações.
- `-NoRecord`: não gravar o WAV do dispositivo. A sessão de 60 minutos em 48 kHz estéreo e 16 bits gera cerca de 690 MB.
- `-Resume` (com o mesmo `-OutDir`): retoma depois de uma interrupção; unidades com `done_<tag>.json` são puladas, as incompletas recomeçam.

Cada etapa pode ser rodada isoladamente com `-Step env|ab|sweep|genres|stability|probe|summary`.

**Antes da primeira execução**, confira a sintaxe (não foi possível neste host; ver item 48):

```powershell
$e=$null; [System.Management.Automation.Language.Parser]::ParseFile((Resolve-Path tools/windows/phase12_1_native.ps1), [ref]$null, [ref]$e) | Out-Null; $e
```

Saída vazia = sem erros de sintaxe.

**Salvaguardas do roteiro (revisão desta rodada):**
- caminhos resolvidos com `-LiteralPath` (colchetes e curingas não são interpretados); SoundFont precisa existir e ser `.sf2`/`.sf3`; a pasta da FluidSynth precisa conter `libfluidsynth*.dll` e é recusada se estiver em `libs/` do repositório;
- isolamento: todas as `PC_MUSIC_*` herdadas do seu ambiente são removidas só para o processo filho e restauradas em seguida; a configuração efetiva e o `git HEAD` vão para `config_<etapa>.json`;
- a porta precisa estar livre antes de cada etapa (senão o roteiro mediria uma instância antiga) e precisa parar de responder depois do encerramento;
- encerramento da **árvore** de processos (`uv` → `python`), filhos primeiro; antes era só o PID do `uv`, o que podia deixar o servidor órfão segurando a porta e o dispositivo;
- espaço em disco: estimativa do PCM gravado (+50 %) comparada com o espaço livre antes de começar; aborta se faltar;
- limite da gravação ajustado à etapa mais longa (`PC_MUSIC_AUDIO_RECORD_MAX_SECONDS`);
- `transcript.txt` sempre fechado (`try/finally`); a folha de escuta é copiada para `-OutDir` só se ainda não existir (a retomada não apaga anotações).

**Configuração efetiva por etapa** (nomes conferidos em `src/hardware_pulse/config.py`; gravada em `config_<etapa>.json`):

| etapa | variáveis |
|---|---|
| todas | `PC_MUSIC_SOUNDFONT`, `PC_MUSIC_NATIVE_LIBRARY_DIR`, `PC_MUSIC_AUDIO_DEVICE`, `PC_MUSIC_AUDIO_BACKEND=pcm`, `PC_MUSIC_AUDIO_DIAGNOSTICS_ENABLED=true`, `PC_MUSIC_PREFERENCES_FILE=off`, `PC_MUSIC_SAMPLE_RATE`, `PC_MUSIC_BUFFER_SIZE`, `PC_MUSIC_AUDIO_RECORD_PATH` |
| ab | `PC_MUSIC_COMPOSER_MODE=legacy` (o Lead da F8.1) |
| sweep | `PC_MUSIC_COMPOSER_MODE=autonomous`, `PC_MUSIC_COMPOSER_SEED=7`, mais a taxa e o bloco de cada combinação |
| genres | `PC_MUSIC_COMPOSER_MODE=autonomous`, `PC_MUSIC_GENRES_ENABLED=true`, `PC_MUSIC_GENRE_MODE=manual`; os 8 gêneros selecionados em sequência por `PUT /api/genre` (resposta em `genre_select_<g>.json`) |
| stability | `PC_MUSIC_COMPOSER_MODE=autonomous`, `PC_MUSIC_GENRES_ENABLED=true`, `PC_MUSIC_GENRE_MODE=auto`; na sessão integrada também `PC_MUSIC_LONGFORM_ENABLED=true` |

### 5.4 Tempo estimado (relógio)

| etapa | tempo |
|---|---|
| env | ~2 min |
| ab | ~25–40 min (captura de 1,5 min + 5 programas × replay, A–J e render, mais 2 min de DSP) |
| sweep | ~30 min (8 × 3 min mais reinícios) |
| genres | ~25 min (8 × 3 min) |
| stability | ~95 min |
| probe | ~31 min |
| summary | menos de 1 min |
| **total** | **~3 h 30 – 3 h 45** |

Espaço em disco com gravação: ~1,9 GB (estimativa do roteiro, já com folga).

### 5.5 Arquivos de resultado (em `-OutDir`)

| arquivo | conteúdo |
|---|---|
| `environment.json` | Git, uv, Python, pacotes, hashes da SoundFont e das DLLs, CPU, RAM, plano de energia, dispositivos e host APIs |
| `config_<etapa>.json` | configuração efetiva de cada execução |
| `app_<etapa>.log`, `.err` | logs da aplicação |
| `transcript.txt` | transcrição do roteiro |
| `capture_report.json` | captura do Lead |
| `replay_<p>.json`, `synth_tests_<p>.json`, `offline_<p>.json`, `offline_<p>.wav` | A/B e A–J por programa |
| `done_<tag>.json` | marcador de unidade concluída (retomada) |
| `genre_select_<g>.json` | confirmação da troca de gênero |
| `listening_sheet.csv` | folha de escuta desta execução |
| `session_<etapa>.json` | snapshot a cada 10 s de `/api/audio/engine`, `/api/performance`, `/api/audio/diagnostics` e `/api/mixer`; incremental |
| `after_stop_<etapa>.json` | estado depois do stop (notas presas) |
| `device_<etapa>.wav` | PCM entregue ao dispositivo |
| `pcm_<etapa>.json` | análise objetiva dos WAVs |
| `probe_10m_<i>.json` | scheduler sem dispositivo |
| `summary.json`, `summary.md` | vereditos objetivos |

### 5.6 Avaliação auditiva

Preencha `listening_sheet.csv` dentro de `-OutDir` (copiada no início), anotando
o horário. O roteiro avisa em amarelo quando é hora de ouvir. Use fones e
**não mude o volume** durante a execução; anote o volume do sistema.

1. **Replay A/B (cinco programas).** Estalos de 0 a 3 e onde ocorrem: ataque, release, meio ou aleatório.
   - Estalo em todos os programas e no bypass: evento ou synth.
   - Só em um programa: preset.
   - Só com a cadeia: DSP.
2. **DSP em bypass contra cadeia normal** (60 s cada): compare.
3. **Controles:** vibrato perceptível na segunda metade de notas longas; portamento ligando notas; sustain sem notas presas depois de stop ou mute; bend subindo até a nota.
4. **Oito gêneros (3 min cada, etapa `genres`):** uma linha por gênero: timbre, equilíbrio, dinâmica, estalos, transição para o próximo. Critério: qualidade musical satisfatória em **todos** os 8.
5. **Sessão de gênero automático de 30 minutos:** timbre, equilíbrio, dinâmica e variedade.
6. **Sessão integrada de 60 minutos com o dashboard aberto:** use o PC normalmente e anote atividades e horários (compilar, baixar, jogar ou rodar algo gráfico, ficar ocioso). Avalie se a música responde e volta ao repouso, a identidade temática, as transições entre composições (ponte) e as modulações.
7. **Encerramento manual:** ao final, em outro terminal, rode `uv run --locked --extra audio hardware-pulse` e encerre com **Ctrl+C**. Anote se o encerramento é limpo, sem nota presa ou estalo. O roteiro encerra a árvore de processos, o que não é ordenado.
8. **Navegadores:** abra `http://127.0.0.1:8321` no Edge e no Firefox. Teste Tab e Enter, a navegação e, se possível, o NVDA ou o Narrator.

### 5.7 Critérios objetivos de aprovação

Calculados por `summary.md`, por sessão estável:
- deltas de underruns, underflows de dispositivo, erros de callback e blocos descartados iguais a **0**;
- `clipped_samples` final igual a **0**;
- **0** notas descartadas;
- **0** notas ativas depois do stop;
- latência reportada (bloco + fila + PortAudio) de **≤ 50 ms**; se não for possível, justificar com o sweep;
- p95 do scheduler de **≤ 1 ms**.

Na análise PCM: clipping 0, dropouts 0 e **0 descontinuidades alinhadas ao bloco**. Candidatas não alinhadas não reprovam; compare-as entre os renders dos programas e entre bypass e cadeia.

Um item de áudio só fecha com **as duas coisas**: o resumo objetivo aprovado e a folha de escuta sem estalos indesejados perceptíveis.

### 5.8 Como enviar os resultados

Compacte a pasta de saída. Se ficar grande, exclua os `device_*.wav` da
sessão de 60 minutos, mas mantenha `summary.*`, `session_*.json`, `pcm_*.json`,
`offline_*.wav` e `environment.json`. Envie junto a folha de escuta preenchida.
Analiso a partir de `summary.json` e dos JSON brutos, sem reprocessar
manualmente.

## 6. Testes e comandos executados (estado final)

Executado depois da última alteração de código (os documentos foram alterados depois):

| comando | resultado |
|---|---|
| `.venv/bin/python -m pytest -q` | **774 passaram** (763 na rodada 2; 663 na baseline) |
| `ruff check` nos arquivos Python alterados ou novos | ok |
| `ruff format --check` | ok nos arquivos que já estavam formatados no HEAD; `audio/output.py`, `collectors/network.py` e `tests/test_telemetry_collectors.py` já estavam fora do formato no HEAD e não foram reformatados (código alheio) |
| `python -m compileall -q src tools` | ok |
| `git diff --check` | ok |
| `uv lock --check` (uv 0.13.13) | ok; `uv.lock` inalterado |
| `node --check` (`main.js`, `studio.js`, teste de navegador) | ok |
| teste de navegador, Chromium 1248 | 24/24 |
| `phase12_1_genre_metrics.py` (textura média e baixa), `phase12_1_similarity_calibration.py` | ver §4 |
| benchmarks finais | §3.5 |

Estado do Git: commit único na branch `fix/phase-12-1-consolidation` (ver
mensagem do commit), publicado só nessa branch; sem merge na `develop`.

## 7. O que não foi feito (por restrição)

- Commit e push autorizados apenas para `fix/phase-12-1-consolidation`; não houve PR nem merge.
- A validação nativa no Windows foi **adiada pelo usuário**; o ambiente está preparado e as ferramentas verificadas (SHA-256), mas áudio real, estalos, latência e escuta seguem **não verificados**.
- Não houve instalação privilegiada nem mudança de driver.
- Os binários de `libs/fluidsynth` não foram executados.
- Nenhuma licença foi escolhida para o projeto.
- A Fase 13 não foi iniciada.
- As pendências não foram transferidas para a Fase 14.
- Os arquivos do usuário `HARDWARE_PULSE_DEVELOPMENT_PLAN.md` e
  `docs/baseline-validation.md` foram preservados.
