# Contratos da API do dashboard (Fase 12)

Rotas registradas por `hardware_pulse.api.dashboard.register_dashboard_routes`
dentro de `create_app`. As rotas anteriores (`/api/stats`, `/api/genre`,
`/api/longform`, `/api/orchestration/*`, `/api/audio/diagnostics/*`) continuam
iguais. A única mudança nelas: `/api/stats` aceita `telemetry=false` (omite o
bloco de telemetria) e `compact=true` (troca `features`, `normalized_signals` e
`rejections` do mapeamento por contagens). O padrão continua sendo a resposta
completa.

## Segurança comum

- **Somente local:** todas as rotas novas, inclusive as de leitura, passam por
  `require_local_control_request`. O cliente precisa ser loopback e, se houver
  cabeçalho `Origin`, ele precisa ser loopback e igual ao host da requisição.
  Caso contrário, 403.
- **Corpo:** máximo de 4096 bytes (413), JSON objeto (400), chaves
  desconhecidas rejeitadas (422), tipos e faixas validados (422).
- **Sem efeitos parciais:** validação acontece antes da aplicação, e requisição
  rejeitada não altera estado (testado).
- Nenhuma rota escreve arquivo, executa comando, altera variável de ambiente
  ou expõe caminho absoluto (o SoundFont aparece só pelo nome do arquivo).

## Rotas

| Método | Rota | Corpo / query | Resposta |
|---|---|---|---|
| GET | `/api/state` | — | `playback`, `audio` (backend/estado/falha), `audio_controls`, `features`, `genre`, `bpm` |
| POST | `/api/playback` | `{"action": "play"\|"pause"\|"resume"\|"stop"}` | estado lido do scheduler após a ação (422 ação inválida, 409 sequenciador ausente) |
| GET | `/api/audio/controls` | — | `master_volume`, `master_volume_range`, `muted`, `effects_*` |
| PUT | `/api/audio/master` | `{"volume"?: 0–0.5, "muted"?: bool}` | controles confirmados |
| PUT | `/api/audio/effects` | `{"effects": [...], "confirm_limiter_off"?: bool}` | controles confirmados; sem `limiter` e sem confirmação → 409 |
| GET | `/api/audio/scope` | — | `available`, `levels` (≤300), `waveform` (min/max, 256 pontos), `spectrum` (48 bandas log), `peak/rms` e dBFS, `clipped_samples`, `reason` quando indisponível |
| GET | `/api/audio/engine` | — | `snapshot` (AudioDiagnosticsSnapshot), `detail`, `latency_semantics`, `soundfont` (nome) |
| GET | `/api/mixer` | — | `source`, `genre`, `solo`, `lines[]`, `control_semantics`, `commands_sent` |
| PUT | `/api/mixer/lines/{line_id}` | `{"muted"?, "volume"?, "pan"?, "reset"?}` | resultado de mute/mix |
| PUT | `/api/mixer/solo` | `{"line": "line:<papel>" \| null}` | canais alterados |
| GET | `/api/events` | `after`, `limit` | `events` despachados (cursor `sequence`), `planned`, `current_beat`, `by_role`, `total_dispatched` |
| GET | `/api/telemetry/current` | `prefixes` (opcional) | snapshot atual, opcionalmente filtrado por prefixo |
| GET | `/api/telemetry/history` | `metrics` (1–12, `nome` ou `nome@device`), `points` (2–600) | séries `{t, v, s}` com `v=null` quando ausente |
| GET | `/api/catalog` | — | 128 programas, 16 famílias, perfis resumidos, percussão GM, papéis por gênero, disponibilidade efetiva por canal |
| GET | `/api/performance` | — | CPU do processo (% de um núcleo; primeira leitura `WARMING_UP`), RSS, threads, planejamento, scheduler, sequenciador, áudio |
| GET | `/api/settings` | — | configuração categorizada somente leitura + ajustes de longo prazo em execução |
| PUT | `/api/longform/settings` | subconjunto de `form`, `target_minutes`, `section_min_phrases`, `section_max_phrases`, `seed`, `allow_modulation`, `allow_meter_change`, `allow_genre_change`, `maximum_roles`, `continuous`, `new_compositions`, `rest_bars` | `applied`, `applies_from` por campo, `settings` (não persistente) |
| POST | `/api/genre/cancel` | — | `cancelled` e motivo; só cancela transição ainda planejada ou em preparação |

As duas últimas só existem com `PC_MUSIC_LONGFORM_ENABLED=true`.

## Semântica

- **Reprodução:** `pause`/`resume` usam o sequenciador (congela o relógio de
  beats e solta notas). `stop` pausa e envia all-notes-off; não encerra a
  aplicação. `play` e `resume` retomam. O estado é derivado de
  `scheduler.snapshot().paused` e do estado do áudio (`failed` → `error`).
- **Mixer:** ids estáveis `line:<papel>`. Na F10/F11 cada papel tem canal fixo
  (`ROLE_CHANNELS`), então trocar de gênero ou formação não move um controle
  para outro canal. Mute e solo usam `AudioEngine.set_channel_muted`, executado
  na thread dona do sintetizador, que solta todas as notas do canal (sem notas
  presas). Só canais cuja situação mudou recebem comando. Volume e pan são
  overrides de CC7/CC10 aplicados pelo compositor aos eventos despachados a
  partir do próximo passo. É controle MIDI por canal, **não** mixagem PCM
  independente nem stems. Com orquestração F9 (canais dinâmicos), o mixer
  delega a `set_role_muted`/`set_solo` da F9.
- **Eventos:** "despachado" significa entregue pelo sequenciador ao scheduler
  naquele passo. Não prova que o sintetizador renderizou a nota; essa
  confirmação só existe na captura do Lead da F8.1. "Planejado" é material
  ainda no buffer do compositor e pode ser retirado em troca de gênero.
- **PCM:** o produtor guarda os 8 últimos blocos pós-DSP e um histórico de
  1200 pares (pico, RMS) em `deque` limitados, sem cálculo extra no produtor.
  FFT, envelope e dBFS são calculados na thread da requisição HTTP, nunca no
  callback do dispositivo nem no produtor.
- **Telemetria:** histórico vem do ring buffer do sampler (600 snapshots).
  Amostra ausente → `s: "MISSING"`; métrica com status diferente de
  `AVAILABLE` → `v: null` com o status real. Não há interpolação.
- **Configuração:** somente leitura. A persistência continua sendo ambiente/
  `.env` + reinício. Os únicos ajustes em execução são temporários (volume,
  DSP, gênero, longo prazo, mixer) e a resposta diz quando cada um passa a
  valer.
