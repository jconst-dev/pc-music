# API de gravação e exportação (Fase 13)

Todas as rotas usam a mesma proteção local das demais rotas de controle:

- o par remoto precisa ser loopback;
- o `Host` precisa ser loopback, como defesa contra DNS rebinding;
- quando o `Origin` está presente, ele precisa ser loopback e igual ao `Host`.

As rotas que acessam o disco rodam no threadpool, fora do event loop.

| Método | Rota | Corpo / parâmetros | Resposta |
|---|---|---|---|
| GET | `/api/recording` | — | `{active, recovered}` |
| POST | `/api/recording/start` | `title?`, `scope` (`session` \| `composition` \| `compositions` \| `interval`), `count?` (1–50), `seconds?` (≥ 5), `audio?` (bool), `wav_format?` (`pcm16` \| `pcm24` \| `float32`) | estado ativo |
| POST | `/api/recording/pause` · `/resume` · `/stop` · `/cancel` | — | estado / manifesto final |
| GET | `/api/recordings` | — | `{recordings: [manifesto…], free_mb}` |
| GET | `/api/recordings/{id}` | — | manifesto |
| PUT | `/api/recordings/{id}/title` | `{title}` | manifesto |
| POST | `/api/recordings/{id}/delete` | `{confirm: id}` | `{deleted}` |
| POST | `/api/recordings/{id}/exports` | `kind` (`midi` \| `midi_lines` \| `wav` \| `stems`), `mode?`, `midi_type?`, `roles?`, `variant?`, `format?`, `sample_rate?`, `channels?` | tarefa |
| GET | `/api/recording-jobs` · `/api/recording-jobs/{job}` | — | tarefas, com `state`, `progress`, `files`, `error` |
| POST | `/api/recording-jobs/{job}/cancel` | — | tarefa |
| GET | `/api/recordings/{id}/files/{nome}` | `download=true` para anexo | arquivo em streaming |

## Códigos de erro

| Código | Situação |
|---|---|
| 400 | JSON inválido |
| 403 | violação da proteção local |
| 404 | gravação ou arquivo inexistente |
| 409 | estado inválido: já gravando, nada ativo, exportar durante a gravação, exportar uma gravação cancelada, fila cheia |
| 422 | campo desconhecido, valor fora do domínio, identificador ou nome inválido, exclusão sem confirmação |
| 503 | gravação desativada (`PC_MUSIC_RECORDINGS_DIR=off`) |
| 507 | espaço em disco insuficiente |

## Arquivos e downloads

- Os arquivos são servidos por `FileResponse`, em streaming, com
  `Content-Type` explícito: `audio/midi`, `audio/wav`, `application/json` ou
  `application/x-ndjson`.
- Os cabeçalhos incluem `X-Content-Type-Options: nosniff` e
  `Cache-Control: no-store`.
- Os nomes aceitos são `audio.wav`, `events.jsonl` ou um nome de
  exportação no padrão `[A-Za-z0-9][A-Za-z0-9._-]*.(mid|wav|json)`.
- Links simbólicos e caminhos fora da gravação são recusados.

## Exemplo

```sh
curl -s -X POST http://127.0.0.1:8321/api/recording/start \
     -H 'Content-Type: application/json' -d '{"scope":"composition"}'
curl -s -X POST http://127.0.0.1:8321/api/recording/stop
curl -s -X POST http://127.0.0.1:8321/api/recordings/<id>/exports \
     -H 'Content-Type: application/json' -d '{"kind":"midi","mode":"performance"}'
curl -s http://127.0.0.1:8321/api/recording-jobs
curl -OJ 'http://127.0.0.1:8321/api/recordings/<id>/files/<arquivo>.mid?download=true'
```
