# Fase 8.1 — diagnóstico de áudio e repetição musical

## Escopo e evidência

Este complemento preserva os registros históricos da Fase 8 em [audio-performance.md](audio-performance.md) e [validation.md](validation.md). A sessão Windows descrita abaixo foi informada pelo usuário; não foi reproduzida nem inspecionada independentemente neste host WSL2. A data e o build do Windows não foram fornecidos.

### Avaliação auditiva humana informada

| Aspecto | Observação do usuário |
|---|---|
| Continuidade | Sem cortes perceptíveis. |
| Qualidade instrumental | Razoável. |
| Coerência musical | A sequência parece repetitiva. |
| Diversidade musical | Muito repetitiva. |
| Estalos ou distorções | Frequentes. |
| Resposta à telemetria | Ainda não avaliada. |
| Timbre repetitivo | Parece uma única corda ou instrumento tocado repetidamente. |

A confirmação anterior de que o usuário estava ouvindo som comprova presença de saída audível. A avaliação posterior acrescenta as observações de continuidade e artefatos acima. Não se afirma que os 127 underruns tenham sido inaudíveis nem que sejam a origem dos estalos.

## 1. Causas investigadas e resultados

| Causa | Evidência disponível | Resultado nesta revisão |
|---|---|---|
| Repetição de uma mesma nota ou papel | A sessão não registrou eventos individuais. O compositor legado gera baixo a cada oito passos, bateria por padrão rítmico e lead em passos recorrentes nas seções GROOVE/PEAK. A busca da lead privilegia tons do acorde próximos à nota anterior, então repetição de pitch é possível. | A repetição musical é plausível e parcialmente intencional. A frequência real da sessão Windows não pode ser reconstruída sem os eventos que não foram gravados. |
| Repetição de instrumento | Os papéis têm canais próprios, mas o áudio é um único mix estéreo. | Ainda não identificada na sessão histórica. O novo mute por papel permite testá-la ao vivo. |
| Programa MIDI / som de “uma corda” | O código seleciona keys=4, pad=89, bass=35 e lead=28, IDs GM de base zero. O canal drums=9 não recebe `program_select` explícito. O snapshot Windows não incluiu `channel_info` nem o nome do preset consultado. | Lead=28 corresponde ao programa GM 29, Muted Guitar, um candidato plausível ao timbre percebido. Isso é hipótese, não identificação auditiva. Programa/preset efetivo da bateria segue desconhecido até a próxima captura nativa. |
| Note-on duplicado | O snapshot da Fase 8 não contém contagem de eventos MIDI por canal/pitch. | Não confirmado nem descartado para aquela sessão. O scheduler atual já garante IDs únicos enquanto eventos estão pendentes/ativos e agora conta rejeições de ID duplicado. |
| Note-off ausente ou atrasado | O scheduler sempre agenda note-off para cada evento aceito e envia all-notes-off no shutdown. A sessão não registrou note-ons/off por evento nem notas ativas ao encerrar. | A implementação tem liberação planejada e de emergência; não é evidência suficiente para descartar nota presa na sessão relatada. Agora há contadores de note-off residual e liberação forçada no shutdown. |
| Retrigger / sobreposição no mesmo canal e pitch | O scheduler detecta pitch ativo no mesmo canal, envia note-off antes do novo note-on e cancela o note-off antigo. | O tratamento está confirmado por código e teste automatizado. A sessão histórica não tem contagem de retriggers. O diagnóstico agora registra retriggers e sobreposições previstas nos eventos. |
| Duração e velocidade | O snapshot não guardou eventos nem distribuição. Os eventos usam durações diferentes para lead, baixo, acordes e bateria; velocidades são humanizadas pelo compositor legado. | Não há base para atribuir os estalos à duração ou velocidade da sessão. A instrumentação nova registra os valores emitidos. |
| Ataques/releases abruptos | O projeto não adiciona envelope por papel; usa o ataque/release do preset FluidSynth/SoundFont e note-off MIDI. | Não confirmado. O preset real do canal de bateria e envelopes efetivos ainda não foram capturados. |
| Seleção de programas | Quatro programas são selecionados explicitamente no código; drums fica no default do SoundFont/FluidSynth. | Os quatro IDs configurados são conhecidos. A revisão Windows não consultou o estado efetivo dos cinco canais; o backend passa a consultar e expor programa, banco e nome do preset quando o binding oferece essa informação. |
| Descontinuidade entre blocos PCM | A versão da sessão não contava diferenças de amostra entre blocos. | Não é possível concluir retrospectivamente. O callback passa a medir saltos grandes entre blocos contíguos e gaps no número de sequência. O limite de delta 0,5 é heurístico, não um limiar psicoacústico. |
| Underruns e underflows | 127 underruns inseriram 65.024 frames de silêncio (1,474 s) e ocorreram 3 underflows reportados pelo dispositivo em 17 min 17 s. | Confirmados como lacunas contadas pelo pipeline/dispositivo. O usuário não percebeu cortes, mas os contadores não provam que as lacunas causaram os estalos. |
| DSP, distortion e bitcrusher | `effects_enabled=false` no snapshot Windows. | O conjunto atual de efeitos estava em bypass nessa leitura; compressor, filtro, distortion, bitcrusher, delay e reverb não explicam os estalos daquela configuração. Isso não descarta síntese, conversão, dispositivo ou estado anterior do stream. |
| Delay/reverb e estado entre blocos | Os plugins são stateful, mas estavam fora do caminho no snapshot informado. A sessão não registrou a cadeia por plugin. | Delay/reverb não são causa provável para o estado observado com efeitos desabilitados. Agora cada efeito pode ser alternado individualmente, plugins removidos/reativados têm estado reiniciado e a mudança usa rampa linear de um bloco. A audição dessa correção depende de nova execução. |
| Clipping antes/depois do DSP | O campo antigo contou amostras acima do teto após ganho mestre, reportando zero; pico/RMS do bloco consultado foram 0,000668/0,000307. Não existia contagem separada de full-scale de entrada ou pico pós-DSP. | Clipping contado pela métrica antiga não foi observado nesse snapshot. Isso não descarta distorção em outra etapa nem clipping no dispositivo. A instrumentação nova separa full-scale int16, pico após DSP/pré-ganho e clipping final. |
| GIL e concorrência | Scheduler, mapeamento, telemetria, produtor PCM, callback Python e API usam threads. Os máximos de síntese e DSP excederam o prazo teórico, mas o snapshot não tinha profile de CPU, RSS ou espera da fila. | Contenção do GIL é possível em CPython, mas não foi confirmada. A sessão não permite atribuir os underruns a uma thread específica. Agora a espera da fila MIDI, o nível de pré-buffer e os deadlines têm campos próprios; uma nova sessão Windows é necessária para medir a contribuição deles. |

## 2. Análise da repetição musical

Não foi capturado um trace da sessão histórica. Portanto, não são inventados números de notas, histogramas, acordes, progressões ou motivos para aquela sessão. A repetição relatada pelo usuário é real como percepção humana; sua causa musical versus técnica ainda não foi isolada.

O modo diagnóstico agrega os eventos efetivamente emitidos pelo sequenciador, por papel. O snapshot em `/api/stats` inclui:

- quantidade de notas, pitches distintos e histograma de pitch;
- repetições consecutivas, maior sequência idêntica e intervalos em semitons;
- resumo e histogramas de duração e velocidade;
- sobreposições previstas para o mesmo canal/pitch;
- diversidade de acordes, transições e janelas de quatro acordes;
- repetição exata de frases por papel em janelas de 64 passos, com histórico recente limitado;
- assinaturas, reuso e transformações de motivos quando o compositor as expõe;
- dimensões de telemetria elegíveis/consumidas, métricas-fonte e faixa dos valores normalizados observados.

Os contadores não classificam ostinatos, notas repetidas, pedais harmônicos, linhas de baixo ou padrões rítmicos como defeitos. Uma repetição só é descrita; decidir se é intencional exige contexto musical. No compositor legado, transformações explícitas de motivos não existem e aparecem como não suportadas, em vez de inferidas. A influência causal da telemetria precisa de comparação controlada; correlação e presença de dimensões consumidas não comprovam causalidade.

## 3. Latência, prazos, filas e continuidade

Valores fornecidos da sessão Windows:

| Medida | Valor | Interpretação limitada |
|---|---:|---|
| Bloco / prazo nominal | 512 frames / 11,610 ms | 44.100 Hz estéreo. |
| Latência reportada pelo dispositivo | 208,980 ms | Aproximadamente 18 blocos nominais; não é latência acústica ponta a ponta. |
| Ocupação nominal no snapshot | 1 bloco / 11,610 ms | Uma leitura pontual; não fornece histórico da fila. |
| Síntese média / p95 / máx. | 0,180 / 0,281 / 30,648 ms | O máximo informado excede o prazo nominal; p95 ficou abaixo. |
| DSP média / p95 / máx. | 0,258 / 0,427 / 15,181 ms | O máximo informado excede o prazo nominal; p95 ficou abaixo. |
| Callback média / p95 / máx. | 0,022 / 0,056 / 1,323 ms | A janela consultada não descreve todos os blocos da sessão. |
| Comando até render: média / p95 / máx. | 15,218 / 32 / 93 ms | Espera observada até bloco subsequente; não é exclusivamente quantização. |
| Campo antigo de erro máximo | 8.379 frames / 190 ms | O código calculava `max(0, generated_at - deadline) * sample_rate`; pode incluir scheduler, fila, despertar do worker e fronteira do bloco. Não representa só a quantização de 512 frames. |
| Underruns / silêncio inserido | 127 / 65.024 frames / 1,474 s | Contadores do pipeline. |
| Underflows de dispositivo | 3 | Contador de status PortAudio reportado. |

Os máximos individuais de síntese e DSP podem pertencer a blocos diferentes; o snapshot não permite somá-los nem identificar qual causou cada underrun. Não foram fornecidos CPU/RSS do processo, ocupação histórica do buffer, espera de cada comando, tempo de inicialização do pré-buffer, prioridade de threads ou perfil GIL. O callback mede a duração da própria cópia Python, mas essa métrica não isola o scheduling do sistema operacional.

Correções de observabilidade/coordenação nesta fase:

- o produtor espera sinal de espaço do callback em vez de acordar a cada 2 ms quando o buffer está cheio;
- a geração aguarda o stream iniciar depois de preencher exatamente o pré-buffer configurado; a capacidade do buffer não aumentou;
- `PC_MUSIC_AUDIO_PREBUFFER_BLOCKS` escolhe de 1 até a capacidade já configurada; cada bloco extra acrescenta `buffer_size / sample_rate` segundos ao PCM inicial e troca essa reserva por latência potencial;
- `command_queue.wait_*`, ocupação/pico da fila, deadline até render e contadores do sequenciador ficam separados;
- `maximum_render_deadline_lateness_frames` explicita a semântica do atraso. `maximum_quantization_error_frames` permanece por compatibilidade histórica, mas não deve ser interpretado como apenas quantização.

Essas mudanças ainda não foram medidas no Windows. Não há resultado “antes/depois” de underruns nem prova de redução de CPU ou de GIL. A próxima sessão deve comparar uma variável por vez com o mesmo dispositivo, carga de sistema, BPM, seed e configuração; registre a latência que foi trocada por estabilidade.

## 4. Modo diagnóstico local

Ative `PC_MUSIC_AUDIO_DIAGNOSTICS_ENABLED=true` no processo nativo Windows. Isso ativa captura limitada de eventos, endpoints de controle locais e controles na seção **DIAGNÓSTICO DE ÁUDIO** do dashboard. As rotas de alteração verificam cliente loopback e, se enviado, Origin de mesma origem. Com a opção desativada, as rotas não são registradas.

Cinco botões de papel enviam mute/rearme para `keys` (canal 0), `pad` (1), `bass` (2), `lead` (3) e `drums` (9), sem reiniciar o stream. O comando é executado pelo worker dono do FluidSynth. Ao mutar, notas ativas recebem note-off e note-ons seguintes desse canal são suprimidos até reativar. Não há faixas PCM separadas; a mixagem continua estéreo.

O estado do canal inclui programa GM e preset real consultados por `channel_info` quando disponíveis. IDs explicitamente selecionados pelo código são 4, 89, 35 e 28 (base zero); a bateria fica no default do SoundFont e deve ser consultada em runtime. O diagnóstico não adiciona nem altera o catálogo instrumental da Fase 9.

Rotas disponíveis somente no modo diagnóstico:

| Método e caminho | Corpo | Ação |
|---|---|---|
| `GET /api/audio/diagnostics` | — | Canais/programas, mute, DSP, buffer, fila, deadline e métricas PCM. |
| `PUT /api/audio/diagnostics/roles/{papel}` | `{"muted": true}` | Silencia ou reativa um papel existente. |
| `PUT /api/audio/diagnostics/effects` | `{"effects": []}` | Bypass completo. |
| mesmo endpoint | `{"effects": ["reverb"]}` | Um efeito individual; nomes aceitos: `compressor`, `lowpass`, `distortion`, `bitcrusher`, `delay`, `reverb`, `limiter`. |
| mesmo endpoint | lista com os sete nomes | Cadeia completa na ordem DSP configurada. |

Seleção de efeito altera somente DSP; não altera eventos nem seed durante a sessão atual. Para reiniciar uma execução legado em modo diagnóstico, `PC_MUSIC_COMPOSER_SEED` é aplicado ao compositor. A sequência reproduzida entre processos só será idêntica se os snapshots de telemetria/estado também forem equivalentes; não se afirma determinismo sobre telemetria que muda. A troca durante a música compara trechos diferentes da sequência, não a mesma forma de onda.

## 5. Comparação de efeitos e papéis no Windows

1. Atualize para a branch/revisão da Fase 8.1 quando ela estiver disponível e mantenha o SoundFont e o runtime nativo já usados pela Fase 8.
2. Configure `PC_MUSIC_AUDIO_DIAGNOSTICS_ENABLED=true`, `PC_MUSIC_AUDIO_BACKEND=pcm`, `PC_MUSIC_AUDIO_EFFECTS_ENABLED=false`, `PC_MUSIC_AUDIO_QUEUE_BLOCKS=4`, `PC_MUSIC_AUDIO_PREBUFFER_BLOCKS=1` e um `PC_MUSIC_COMPOSER_SEED` fixo. Não substitua telemetria real por valores artificiais.
3. Inicie a sessão e salve localmente uma cópia de `/api/stats` antes de testar; contém métricas reais de hardware e nomes de dispositivos.
4. Na seção de áudio do dashboard, mute/rearme um papel por vez. Anote se o som de corda/estalo desaparece e confira `roles.*.midi_program`. Dê tempo ao release antes de avaliar o papel silenciado.
5. Compare `effects: []` (bypass), cada efeito individual e a lista completa. Use os mesmos parâmetros e BPM; faça os testes na mesma execução para manter o fluxo de eventos inalterado, anotando o acorde/seção no momento. Como a música continua avançando, isso não é comparação de amostras idênticas.
6. Baixe `/api/stats` após cada condição. Preserve `musical_events`, `scheduler`, `sequencer`, `audio` e `audio_diagnostics`; não publique nomes de interface ou dados de telemetria sem revisar privacidade.
7. Para estabilidade, faça uma sessão de referência de 30 minutos em carga e dispositivo normais. Exporte snapshots no início e fim; registre underflows, underruns, silêncio, gaps de sequência, clipping em cada estágio, saltos de fronteira, atraso, CPU/RSS e avaliação auditiva humana. Zero contador não substitui escuta.
8. Compare primeiro o baseline `512 frames / queue 4 / prebuffer 1` com `512 / queue 4 / prebuffer 2`. A segunda condição acrescenta um bloco de PCM ao início; registre o custo de latência. Só depois avalie outro tamanho de bloco, mantendo explícita a maior latência por bloco e a capacidade nominal total. Não aumente a fila sem medir o compromisso.

No PowerShell, a captura pode ser salva localmente com:

```powershell
Invoke-RestMethod http://127.0.0.1:8321/api/stats |
  ConvertTo-Json -Depth 20 |
  Set-Content -Encoding utf8 .\pc-music-audio-start.json
```

Exemplo de isolamento do canal lead:

```powershell
Invoke-RestMethod -Method Put `
  -Uri http://127.0.0.1:8321/api/audio/diagnostics/roles/lead `
  -ContentType application/json -Body '{"muted":true}'
```

Não existe ainda uma nova avaliação auditiva Windows da revisão F8.1; portanto, nenhum teste acima está declarado como executado.

## 6. Correções e estado antes/depois

| Área | Antes na evidência histórica | Implementação da Fase 8.1 | Resultado medido depois |
|---|---|---|---|
| Isolamento | Sem mute por papel e sem preset consultável na API. | Mute MIDI por papel sem reinício, consulta de programa/preset por canal, dashboard/rotas locais. | Não medido auditivamente no Windows. |
| Efeitos | Somente bypass global/chain configurada. | Bypass, seleção por efeito e cadeia completa; reset de estado e rampa de um bloco ao alternar. | Testes automatizados offline aprovam formato, finitude e transição; não há comparação auditiva real. |
| Repetição | Sem observador estatístico de eventos reais. | Estatísticas por papel e janelas de frases, sem classificar repetição intencional como bug. | Captura começa ao iniciar a nova revisão; sessão histórica não pode ser reconstituída. |
| MIDI/scheduler | Retrigger era tratado, sem contador no snapshot. | Contadores de mesmo pitch, IDs duplicados rejeitados, note-offs residuais e liberações forçadas. | Testes determinísticos aprovam o caminho de retrigger. |
| PCM/clipping | Clipping só era contado após master; sem saltos de fronteira nem full-scale de entrada. | Pico/full-scale em estágios separados, clipping final e delta/gaps de bloco. | Métricas serão produzidas apenas em nova reprodução real. |
| Concorrência/início | Worker sondava buffer cheio a cada 2 ms e pré-buffer inicial não era fixo. | Espera por evento do callback e prefill configurável exato antes de start. | Efeito em underruns/CPU/latência ainda não medido no Windows. |

## 7. Testes e limitações

Validação automatizada desta revisão no WSL2:

- testes direcionados do áudio, DSP, scheduler, sequenciador, configuração, API e novos diagnósticos: **93 passaram, 1 skipped**, com 1 aviso de depreciação transitivo do FastAPI;
- suíte completa final: **445 passaram, 1 skipped**, com o mesmo aviso transitivo;
- o skip é `tests/test_api.py:234`, que tenta abrir socket local e é bloqueado pela política do sandbox; os endpoints diagnósticos foram exercitados diretamente com requests ASGI in-process, sem telemetria ou sinal de áudio e sem alegar dispositivo real;
- Ruff aprovou o repositório e `git diff --check` passou;
- a verificação sintática JavaScript não foi executada: `node`/`nodejs` não estão instalados neste ambiente;
- não foram carregados FluidSynth, PortAudio nem SoundFont neste host para uma sessão de saída; os testes de síntese usam doubles de teste e não demonstram áudio Windows.

Não há resultados dinâmicos de CPU/RSS, GIL, underruns, underflows, clipping real ou encerramento de uma sessão F8.1 no Windows. Zero estalos perceptíveis, zero clipping, zero notas presas, zero underflows e zero underruns em 30 minutos permanecem critérios pendentes.

## 8. Estado do Git e aceite

No momento deste relatório, a branch ativa é `feat/audio-diagnostics-8-1`, baseada na branch `feat/audio-pipeline`. A Fase 8 continua sem merge em `develop`. As alterações da Fase 8.1 ainda não foram commitadas nem enviadas; nenhum merge foi realizado. Os documentos históricos `HARDWARE_PULSE_DEVELOPMENT_PLAN.md` e `docs/baseline-validation.md` permanecem arquivos não rastreados e não foram alterados.

| Critério F8.1 | Estado |
|---|---|
| Causas separadas e evidência da sessão registrada sem substituir histórico | Parcial; avaliação humana e counters preservados, causa dos estalos não identificada. |
| Isolar cinco papéis e consultar programas MIDI | Implementado/testado em API e doubles; confirmação dos programas/preset reais exige captura nativa Windows. |
| Comparar bypass, cada efeito e cadeia completa | Implementado e testado offline; resultado auditivo permanece pendente. |
| Estatísticas de eventos musicais sem remover repetições legítimas | Implementado com histórico limitado e teste determinístico; faltam os dados reais da próxima sessão. |
| Instrumentar underrun, deadline, GIL/concorrência, buffer, prefill e fronteiras | Parcial; fila, prefill, tempos e contadores instrumentados. GIL/CPU/RSS não foram perfilados e desempenho Windows não foi revalidado. |
| Zero estalos, clipping, notas presas, underflows e underruns por 30 min | Pendente; não há nova avaliação de áudio real. |
| Encerramento limpo e latência documentada | Código e métricas foram preparados; encerramento/latência da nova revisão precisam de sessão Windows. |
| Suíte sem regressões | Parcial: 445 passaram e 1 teste de socket local foi bloqueado pelo sandbox; a validação sintática JavaScript também não foi executada porque Node não está instalado. |
| Merge da Fase 8.1 | Bloqueado pela aprovação final do usuário; aguardar aprovação. |

A Fase 9 não foi iniciada.

## 9. Atualização após validação no Windows — 2026-12-06

As observações auditivas e os resultados de comandos Windows abaixo foram relatados pelo usuário; não foram capturados diretamente por este host WSL2.

### Isolamento auditivo

| Condição relatada | Resultado |
|---|---|
| Efeitos desligados; Lead mutado | Os estalos desapareceram. |
| Efeitos desligados; Lead reativado | Os estalos voltaram. |
| Keys, Pad, Bass ou Drums mutados individualmente | Não houve mudança percebida nos estalos. |
| Preset efetivo do Lead | `Muted Guitar / Palm Muted Guitar`, conforme informado pelo usuário. |
| Estado ao final da observação | Efeitos desligados e todos os papéis reativados. |

Isso confirma uma associação auditiva forte com o papel Lead e o preset informado naquela sessão. Ainda não distingue defeito de eventos MIDI, retrigger/liberação, envelope/transiente do preset ou outro comportamento específico da voz; portanto, a causa técnica interna permanece aberta. A origem por papel, porém, está identificada para a configuração avaliada.

### Testes Windows e correções locais

O usuário informou que `uv sync --locked --extra audio` e Ruff passaram no Windows. Pytest reportou **445 aprovados e 1 falha** em `memory.page_faults.per_second`: o teste fornece um `vmstat` temporário, mas o coletor ignorava esse arquivo fora de POSIX devido à verificação de `os.name`.

Nesta cópia, o coletor agora usa a presença do arquivo sob `proc_root` para decidir se consegue ler o fixture. Sem `vmstat` — como no Windows nativo sem `/proc` — os contadores continuam marcados como não suportados. A suíte completa WSL2 após essa correção passou: **445 passaram, 1 ignorado** (socket local bloqueado pelo sandbox), com um aviso transitivo de depreciação. Ruff e `git diff --check` passaram. A correção ainda precisa ser puxada e executada no Windows para confirmar o resultado nativo.

O usuário também relatou uma correção local para as rotas de diagnóstico HTTP. Nesta cópia, `Request` e `HTMLResponse` foram importados no escopo do módulo, e o teste verifica que as operações OpenAPI não exponham um parâmetro de consulta `request`. O teste direcionado passou e a suíte completa WSL2 passou. A reprodução real das chamadas HTTP e do controle de mute no Windows após essa alteração ainda está pendente.

### Cenários ainda não avaliados

- A amostra inicial marcou CPU em 70%; não foi considerada uma janela ociosa válida.
- A pergunta sobre atividade pesada no computador segue sem resposta; não foi inferida nem simulada.
- Compilação, download, jogo e retorno ao ócio não foram observados nesta validação.
- A resposta musical à telemetria permanece não avaliada.
- A sessão integrada de 30 minutos e seus contadores antes/depois não foram fornecidos.

### Estado desta atualização

Na cópia WSL2, a branch permanece `feat/audio-diagnostics-8-1`, originada do commit `a2ecb4c`. As correções de API, teste e coletor estão locais e sem commit; a atualização deste relatório também está sem commit. Os arquivos históricos não rastreados `HARDWARE_PULSE_DEVELOPMENT_PLAN.md` e `docs/baseline-validation.md` não foram alterados. Nenhum merge foi feito e a Fase 9 não foi iniciada.

| Critério F8.1 | Estado atualizado |
|---|---|
| Identificar o papel associado aos estalos | Parcialmente atendido: Lead/preset correlacionados por avaliação auditiva relatada; mecanismo técnico específico ainda não isolado. |
| Pytest sem falhas no Windows | Pendente de nova execução Windows após a correção do coletor. |
| Rotas de diagnóstico HTTP funcionais no Windows | Correção e regressão adicionadas nesta cópia; nova execução nativa ainda pendente. |
| Isolar efeitos e comparar auditivamente | Bypass estava ativo durante o isolamento dos papéis; comparação individual de efeitos não foi relatada. |
| Resposta à telemetria | Pendente. |
| Sessão de referência de 30 minutos, zero underruns/underflows e encerramento limpo | Pendente. |
| Aprovação e merge da Fase 8.1 | Pendente de aprovação explícita; nenhum merge realizado. |

## 10. Continuação A/B determinística — implementação local

Este complemento acrescenta ferramentas para a próxima validação prática. O código foi alterado localmente na branch `feat/audio-diagnostics-8-1`, partindo de `1931ade`. Esta seção não substitui os dados históricos acima. Os resultados Windows continuam pendentes; não foram gerados áudio, dados de telemetria ou medições Windows neste WSL2.

### Numeração e seleção de preset

A inspeção estática confirma `PROGRAMS["lead"] == 28`, no canal MIDI 3, banco 0. O worker seleciona o programa por `program_select(channel, soundfont_id, bank, program)`, usando o índice de 0 a 127 do FluidSynth. Portanto, índice 28 equivale ao programa GM 29 em numeração humana de 1 a 128. Não há índice 29 no código para o Lead. A lista diagnóstica usa estes valores:

| Índice FluidSynth | Número GM humano | Programa solicitado |
|---:|---:|---|
| 28 | 29 | Muted Guitar |
| 0 | 1 | Acoustic Grand Piano |
| 24 | 25 | Nylon Guitar |
| 73 | 74 | Flute |
| 40 | 41 | Violin |

A captura e cada job registram canal, banco, SoundFont ID, índice solicitado, número GM e, se `channel_info` estiver disponível, índice e nome do preset retornados pelo FluidSynth. O campo `verified` separa uma consulta real do preset de uma seleção apenas solicitada. Nenhum preset efetivo destes cinco instrumentos foi consultado neste host; isso exige a execução nativa.

### Captura, análise e replay

O dashboard permite capturar 60, 90 ou 120 segundos somente quando `AudioDiagnosticsSnapshot` indica o backend real `fluidsynth-pcm`, estado `running` e worker ativo. A captura também recusa Lead silenciado. Ela guarda no máximo 8.192 eventos do papel Lead, sem guardar valores brutos de telemetria. Para cada evento associa o identificador, canal, programa, pitch, velocity, início/fim planejados, deadlines, dispatch do scheduler, aplicação no worker FluidSynth, frames produzidos, motivo de note-off, dimensões musicais consumidas e IDs de frase/motivo disponíveis.

O endpoint de polling `/api/audio/diagnostics/session` entrega contagem e estatísticas resumidas sem reenviar o array de eventos a cada segundo. Depois que o estado for `ready` ou `incomplete`, o link **Baixar eventos capturados (JSON)** consulta `/api/audio/diagnostics/capture/report` com o trace MIDI completo e os snapshots PCM. O limite do histórico de anomalias PCM é 16.384 eventos; o relatório indica truncamento se mais eventos que esse limite ocorrerem durante a captura.

As estatísticas distinguem eventos planejados, agendados, enviados pelo scheduler e aplicados em frames PCM. Incluem distribuição e sequência máxima de pitches planejados e renderizados, intervalos, duração planejada e efetiva PCM, velocity, intervals entre ataques, overlaps, retriggers, note-offs ausentes/atrasados/não aplicados, supressões por mute, IDs duplicados, frases repetidas, reuso de motivos entre frases e dimensões consumidas. Repetições são descritas; não são removidas nem classificadas automaticamente como defeito. A semelhança de contorno intervalar entre frases é apenas candidata a transformação, não prova de intenção composicional.

O replay converte os frames note-on/note-off efetivamente capturados em deadlines monotônicos relativos. Ele pausa o compositor, remove temporariamente os eventos futuros do scheduler e os recoloca ao restaurar o estado; o relógio musical do scheduler fica congelado durante o replay. Os comandos MIDI de diagnóstico vão ao worker de áudio e não abrem caminho para novas decisões do compositor. O programa é a variável principal alterada. Bypass, volume, sample rate, tamanho e capacidade de fila permanecem registrados; volume não é normalizado entre presets. O job informa o preset efetivo e snapshots/deltas PCM de tempo real.

### Testes de síntese e PCM offline

Os testes explícitos A–J cobrem nota isolada, sustentação, repetição lenta/rápida, alternância de pitches, retrigger antes do release natural, três velocities, durações diferentes, sobreposição de pitches e encerramento com all-notes-off. O seletor aceita somente os cinco programas da tabela. Para a comparação pedida, executar os casos A–J separadamente com Muted Guitar (28) e depois Flute (73) ou Violin (40). Todos os jobs live guardam as configurações anteriores, silenciam o restante da composição, usam DSP em bypass e tentam restaurar programa, mute e efeitos ao terminar ou cancelar. Há também a ação **Restaurar configuração original**.

O render offline instancia `FluidSynthPCM` com o SoundFont verificado/configurado, aplica os mesmos eventos e frames relativos, taxa de amostragem e volume mestre, sem Pedalboard e sem PortAudio. O WAV é temporário em `%TEMP%\hardware-pulse-phase8-1-diagnostics\` e pode ser reproduzido/baixado pelo dashboard. Não há funcionalidade de exportação geral. O resultado registra preset consultado, frames, duração, picos/full-scale antes e depois do volume, clipping após escala e saltos de amostra entre blocos da configuração de referência. O delta das métricas de tempo real durante o render é reportado à parte; render offline não é apresentado como saída do dispositivo.

O callback PCM registra, em buffer limitado, underflow do dispositivo, underrun e frames de silêncio, erro de callback, gap de sequência e saltos de fronteira acima de 0,5. Cada registro tem timestamp monotônico e frames já consumidos. O comando MIDI tem timestamp monotônico de aplicação e frame produzido. O relatório conta aproximações temporais numa janela de `latência reportada + PCM enfileirado + um bloco`, quando esses valores estão disponíveis. São estágios diferentes do pipeline: proximidade temporal não prova que uma nota causou um estalo. O limite de delta 0,5 também não classifica um transiente como audível.

Não foi identificado nem corrigido nesta implementação um defeito de síntese, duração, velocity, retrigger, note-off ou PCM que esteja comprovadamente causando o estalo. A evidência humana confirma a associação com Lead/Mute Guitar naquela sessão; a causa interna continua aberta. Nenhuma alteração foi feita no compositor, na harmonia ou nos programas permanentes; nenhuma dependência foi adicionada.

### Rotas e execução nativa Windows

Com `PC_MUSIC_AUDIO_DIAGNOSTICS_ENABLED=true`, as rotas de sessão, captura, relatório, replay, testes, render WAV, cancelamento e restauração permanecem restritas a cliente loopback. O relatório completo só é enviado por requisição explícita. A página reutiliza o card existente de diagnóstico.

Quando esta revisão estiver publicada em `origin/feat/audio-diagnostics-8-1`, no PowerShell dentro do repositório Windows:

```powershell
git status --short --branch
git fetch origin
git switch feat/audio-diagnostics-8-1
git pull --ff-only origin feat/audio-diagnostics-8-1
uv sync --locked --extra audio
uv run pytest -q
uv run ruff check .
```

Configure o mesmo SoundFont e a pasta `bin` do FluidSynth verificado usados na execução Windows anterior. Preserve taxa, bloco, capacidade, dispositivo e master volume para comparar:

```powershell
$env:PC_MUSIC_AUDIO_DIAGNOSTICS_ENABLED = "true"
$env:PC_MUSIC_AUDIO_BACKEND = "pcm"
$env:PC_MUSIC_AUDIO_EFFECTS_ENABLED = "false"
$env:PC_MUSIC_AUDIO_QUEUE_BLOCKS = "4"
$env:PC_MUSIC_AUDIO_PREBUFFER_BLOCKS = "1"
$env:PC_MUSIC_AUDIO_MASTER_VOLUME = "0.25"
uv run hardware-pulse
```

No dashboard, aguarde o primeiro snapshot real do computador e confira o preset do Lead. Inicie a captura e mantenha o app aberto por 60 segundos; aguarde `ready` antes de baixar o JSON. Para A/B, use a mesma captura, escolha os índices `28`, `0`, `24`, `73` e `40`, e acione **Reproduzir captura** em cada execução. Não capture novamente entre esses cinco replays. Para comparar áudio offline, renderize a mesma captura para cada índice e baixe/reproduza cada WAV antes do próximo render.

Execute **Testes A–J** com índice 28 e depois 73 (ou 40). O DSP fica em bypass em cada job. O teste não é de composição autônoma. Use **Restaurar configuração original** ao final se o dashboard indicar que há uma configuração salva.

Salve o relatório e o estado final reais localmente no PowerShell:

```powershell
Invoke-RestMethod http://127.0.0.1:8321/api/audio/diagnostics/capture/report |
  ConvertTo-Json -Depth 50 |
  Set-Content -Encoding utf8 .\pc-music-lead-capture.json
Invoke-RestMethod http://127.0.0.1:8321/api/audio/diagnostics/session |
  ConvertTo-Json -Depth 30 |
  Set-Content -Encoding utf8 .\pc-music-audio-session.json
```

O coletor `memory.page_faults.per_second` corrigido em `1931ade` passou nos testes deste host via fixture portátil `proc_root`; isso não substitui a execução `uv run pytest -q` no Windows nativo. Não declarar aprovação Windows sem esse comando e sem ouvir a saída.

### Validação e estado desta implementação

Validação local WSL2 após a implementação: `.venv/bin/ruff check .` passou; `.venv/bin/python -m pytest -q` resultou em **455 aprovados, 1 ignorado e 1 aviso**. O teste ignorado usa socket local, bloqueado pelo sandbox; o aviso é uma depreciação transitiva do FastAPI. `git diff --check` passou. A suíte não carrega FluidSynth, PortAudio nem SoundFont. Node.js não está instalado, portanto a sintaxe do JavaScript não foi validada por Node. Testes com dublês validam contratos e análise, não saída sonora real.

O commit base era `1931ade`; esta continuação foi registrada em `ed78180` (`feat: add deterministic lead audio diagnostics`) e publicada em `origin/feat/audio-diagnostics-8-1` para validação no Windows. Os arquivos históricos `HARDWARE_PULSE_DEVELOPMENT_PLAN.md` e `docs/baseline-validation.md` seguem não rastreados e fora deste trabalho. `develop` continua em `f2acb7f`. Nenhum merge foi feito e a Fase 9 não foi iniciada. A avaliação auditiva A/B da captura, nomes efetivos dos presets no SoundFont do Windows, testes A–J ao vivo, WAV renderizado com FluidSynth nativo, contadores Windows e sessão de 30 minutos continuam pendentes. A associação auditiva reportada com Lead/Mute Guitar está registrada; não há causa técnica confirmada nem correção de áudio comprovada.
