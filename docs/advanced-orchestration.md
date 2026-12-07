# Fase 9 — Instrumentação e orquestração avançada

**Estado desta revisão:** implementação experimental, sem validação nativa ou auditiva.
**Data:** 2026-12-07.
**Modo padrão:** preservado; a orquestração continua desligada por padrão.

## Arquitetura

No modo autônomo, o adaptador `OrchestratedComposerEngine` recebe os eventos do
`AutonomousComposerEngine`, escolhe uma formação em fronteiras de frase e adapta
eventos antes que cheguem ao sequenciador. O compositor e seu planejador não foram
reescritos. A aplicação só ativa a camada quando
`PC_MUSIC_ORCHESTRATION_ENABLED=true` e o modo de composição é `autonomous`.

```text
coletores locais → TelemetrySampler → MusicalTelemetryMapper
  → AutonomousComposerEngine → OrchestratedComposerEngine
  → eventos MIDI tipados → MusicalScheduler → AudioEngine / PCM
```

`OrchestrationEngine` também pode ser exercitado independentemente do backend para
análise objetiva de eventos. O catálogo, os perfis e o allocator usam estruturas
imutáveis ou limitadas; o callback de áudio não faz planejamento. Seleções de
programa, control changes e notas dinâmicas são enfileiradas para o worker que já
é proprietário do FluidSynth.

## Catálogo GM e percussão

- `GM_PROGRAMS` contém os 128 nomes GM, com índice MIDI de 0 a 127 e número de
  apresentação humana de 1 a 128. O nome de programa não confirma que o SoundFont
  carregado contenha aquele preset.
- A percussão fica separada dos programas melódicos. O catálogo descreve as 47
  notas GM 35–81, usa o canal MIDI de índice 9 (canal humano 10) e deixa o kit
  efetivo dependente do SoundFont.
- O tratamento de hi-hat fechado/aberto registra uma regra convencional de
  compatibilidade, não suporte de choke confirmado pelo banco de som.
- A camada limita retriggers consecutivos do mesmo pitch de percussão pelo teto
  definido no perfil da nota GM (atualmente quatro hits por beat). O contador é
  observável e o limite não trata pitches distintos como incompatíveis.
- O backend consulta o preset efetivo de um canal quando `channel_info` está
  disponível. Estado `catalogued_preset_unverified` ou
  `soundfont_dependent_unverified` não é apresentado como disponibilidade real.
  Se a seleção dinâmica falha, o worker tenta o programa GM 0 e registra o
  fallback; se nem ele é confirmado, o note-on é suprimido.

## Perfis e papéis

Há um `InstrumentProfile` para cada programa, com família, faixa sugerida,
tessitura confortável, adequação de papel, polifonia sugerida, duração,
espaçamento entre ataques, faixa de velocity, sustentação e orientações de
execução. Esses valores são **heurísticas** baseadas em família GM e exceções
documentadas por programa. Não são medidas acústicas de presets do SoundFont.

O compositor atual ainda fornece cinco fontes, mapeadas para papéis de melodia
principal, acompanhamento harmônico, baixo, pad e percussão principal. A Fase 9
escolhe um programa para cada fonte existente; não cria novas linhas musicais nem
materializa os 17 tipos de papel do catálogo de perfis. O limite efetivo atual é,
portanto, cinco papéis, embora a configuração permita um teto arquitetural maior.

## Seleção procedural e telemetria

Em cada fronteira de frase, o seletor considera candidatos GM compatíveis com o
papel e as famílias permitidas. O score e as razões são expostos no snapshot.
Uma escolha aleatória limitada aos candidatos próximos do topo é determinística
para a mesma seed, frase e estado. Histerese e permanência mínima reduzem mudanças
frequentes; durante a permanência mínima, o seletor agora retém o programa anterior
se ele continuar elegível.

| Dimensão musical aceita | Uso nesta fase |
|---|---|
| `energy` | Ajusta afinidade entre energia e famílias de ataque mais ativo. |
| `tension` | Ajusta afinidade por famílias de caráter dramático. |
| `texture_density` | Escolhe quantos dos cinco papéis existentes entram na formação. |
| `rhythmic_density` | Ajusta afinidade por famílias de resposta rítmica. |
| `melodic_activity` | Favorece perfil melódico no papel de melodia. |
| `harmonic_complexity` | Favorece famílias com adequação harmônica no papel de teclas. |
| `brightness` | Ajusta a afinidade por famílias mais brilhantes. |
| `syncopation` | Ajusta a afinidade por famílias associadas a ataques rítmicos. |
| `novelty` | Aumenta a penalidade de uso recente e participa da decisão de troca. |
| `transition_pressure` | Permite considerar uma troca com maior prioridade quando alta. |
| `dynamics` | Modula velocity de forma limitada, sem deslocar o tempo dos eventos. |
| `stability` | Registrada pelo mapper, mas não usada diretamente pelo seletor atual. |

Uma dimensão só entra se estiver `AVAILABLE`, for consumida pelo compositor, não
estiver degradada, tiver valor, qualidade e confiança acima dos limites e não
estiver velha. Quando não existe dimensão elegível, a formação legada é explícita
(programas 4, 89, 35 e 28; percussão no canal GM 10), sem escolha aleatória de
instrumentos. Mudanças breves de telemetria não alteram a formação dentro de uma
frase.

## Canais, vozes e eventos

- `MidiChannelAllocator` gerencia no máximo 16 canais, reserva o canal 10 para
  percussão GM e impede compartilhar indevidamente um canal entre leases ativos.
- A mudança de programa é serializada no worker e recusada enquanto há nota ativa
  naquele canal. O note-on com programa esperado diferente do programa efetivo é
  suprimido e contabilizado.
- O ajuste de registro conserva a classe de altura. Uma passagem inicial por
  `score_voice_leading` reduz saltos dentro da tessitura confortável; o limite
  entre papéis tenta corrigir cruzamentos e conta os que permanecem.
- O compositor existente não recebe linhas novas. Os contadores de contraponto
  registram movimento paralelo, similar, contrário ou oblíquo entre as notas já
  existentes; são diagnóstico, não um gerador de contraponto independente.
- Polifonia global e limites de perfil são aplicados antes de emitir o evento.
  São contados descartes globais, polifonia por perfil, espaçamento de ataque,
  pitch fora da faixa recomendada, duplicatas simultâneas de channel/pitch e
  eventos descartados. Espaçamento mínimo é aplicado a retriggers do mesmo
  programa e pitch; notas diferentes de um acorde rolado não bloqueiam umas às
  outras. Um segundo note-on simultâneo no mesmo channel/pitch é descartado porque
  esse backend e o scheduler identificam uma voz por essa chave.
- A transformação preserva identificadores e calendário dos eventos-fonte, salvo
  duração/velocity explicitamente limitadas e notas rejeitadas pelos limites.

## Execução, articulação e mixagem

O motor marca staccato para eventos curtos e reduz sua duração a 72%, respeitando
o mínimo do perfil. Tenuto mantém a duração de origem; sustain só é marcado para
perfis que declaram essa capacidade heurística. A acentuação é feita por velocity
em downbeats selecionados e por shaping limitado da percussão. Não há jitter
aleatório de timing, pitch bend ou controle de envelope no backend.

**Não implementados no executor desta fase:** legato articulado, marcato, portato,
vibrato, tremolo, pizzicato, arpejo como gesto, glissando, portamento, trill,
ornamento, strum e pausa expressiva. A presença de uma orientação no perfil de
família não significa que o executor a produza. Efeitos sonoros específicos,
articulações e envelopes ainda dependem do preset e do SoundFont.

Volume e panorama por papel usam CC 7 e CC 10, aplicados pelo worker; expressão
CC 11 está disponível no contrato e é mantida no valor neutro 100 por padrão.
Mute e solo atuam nos cinco papéis existentes, sem reiniciar o stream. A mixagem
é por canal/voz MIDI; o pipeline continua produzindo uma saída PCM estéreo única,
sem stems separados ou DSP por instrumento.

## Configuração e API

Exemplo PowerShell (em outra execução, mantenha a variável restrita à sessão):

```powershell
$env:PC_MUSIC_COMPOSER_MODE = 'autonomous'
$env:PC_MUSIC_ORCHESTRATION_ENABLED = 'true'
$env:PC_MUSIC_ORCHESTRATION_MAX_INSTRUMENTS = '5'
$env:PC_MUSIC_ORCHESTRATION_MAX_POLYPHONY = '24'
$env:PC_MUSIC_ORCHESTRATION_MIN_DWELL_PHRASES = '2'
```

Para voltar à formação anterior, defina `PC_MUSIC_ORCHESTRATION_ENABLED=false` ou
remova a variável e reinicie o processo. A lista de famílias usa
`PC_MUSIC_ORCHESTRATION_ALLOWED_FAMILIES`, separada por vírgulas; vazia permite
todas as famílias elegíveis. Os limites de confiança, qualidade, idade e histerese
também têm variáveis `PC_MUSIC_ORCHESTRATION_*`, documentadas na configuração.

Quando a feature está ativa, a API local expõe:

- `GET /api/orchestration` para formação, papéis, canais, programas solicitados e
  efetivos, motivos, dimensões usadas/rejeitadas, limites e contadores.
- `PUT /api/orchestration/roles/{role}/mute` com `{"muted": true|false}`.
- `PUT /api/orchestration/solo` com `{"role": "lead"}` ou `{"role": null}`.
- `PUT /api/orchestration/roles/{role}/mix` com `volume` e/ou `pan` inteiros 0–127.

Os controles requerem origem local validada pela API. O host padrão continua em
`127.0.0.1`. O dashboard existente apresenta presets solicitados e efetivos sem
supor que o catálogo seja o conteúdo do SoundFont; não houve redesign.

## Diagnóstico, memória e limites

O estado inclui até 128 perfis, no máximo 16 canais, 16 formações recentes,
até 1024 durações de planejamento e um histórico limitado de fallbacks. A API
reporta mediana, p95, p99 e máximo das últimas amostras de planejamento, candidatos,
operações, atribuições, memória lógica de notas e descartes. O benchmark
`tools/phase9_benchmark.py` reporta também RSS, CPU e threads observadas pelo SO.
Esses diagnósticos não incluem nome de processo de terceiros, conteúdo de arquivos,
pacotes de rede, ou identificadores de interface no arquivo de resultado.

Presets efetivos, áudio, latência do sintetizador e SoundFont não foram validados
no WSL. A validação auditiva, comportamento dos presets e dívida das Fases 8/8.1
continuam pendentes para a Fase 14, conforme [dívida técnica](technical-debt.md).

## Benchmark headless integrado

O executor `tools/phase9_benchmark.py` usa os coletores padrão reais do host,
`MusicalTelemetryMapper`, compositor autônomo, orquestrador, sequenciador e
scheduler em tempo monotônico. O backend é um sink silencioso de contagem: não
carrega FluidSynth, não abre PortAudio e não produz áudio audível. O relatório
JSONL é sincronizado em disco a cada linha para sobreviver a interrupções.

```bash
.venv/bin/python tools/phase9_benchmark.py \
  --duration-seconds 1800 \
  --report-interval-seconds 10 \
  --output /tmp/phase9-integrated-30min.jsonl
```

Antes da sessão, o benchmark também compara a formação anterior com a camada de
orquestração usando os mesmos eventos e a mesma seed, mais o mesmo snapshot real
do mapeador. O relatório inclui acordes, objetivos e motivos do compositor,
intervalos e distribuições de pitch/duração/velocity, dimensões aceitas e os
limites de execução atingidos. O comparativo marca dimensões elegíveis e descartes
por limite; não interpreta diversidade como qualidade musical. Veja o resultado da sessão em
[validation.md](validation.md) quando concluída.
