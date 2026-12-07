# Arquitetura do frontend (Fase 12)

O painel é uma aplicação estática servida pelo próprio FastAPI em `/static`.
Usa ES modules nativos do navegador, sem framework, bundler, CDN ou dependência
de terceiros. Um framework (React/Vue/Next) traria build, `node_modules` e
cadeia de suprimentos sem resolver um problema real: o painel tem oito áreas,
estado vindo de polling e atualização de dados tabulares e canvas, o que a API
de DOM resolve diretamente.

## Arquivos

```
src/hardware_pulse/web/
├── index.html            casca: barra lateral, barra de controle, <main id="views">
├── css/dashboard.css     tema escuro, grade responsiva, estados (status/estado)
└── js/
    ├── main.js           store, pollers, roteamento por hash, barra de controle
    ├── api.js            fetch com timeout, Poller (sem sobreposição, backoff)
    ├── dom.js            helpers seguros (textContent/replaceChildren), formatação
    ├── charts.js         canvas: linhas com lacunas, forma de onda, espectro,
    │                     medidor, piano roll; buffers limitados
    └── views/
        ├── overview.js   Visão geral
        ├── hardware.js   Monitor de hardware
        ├── studio.js     Estúdio de composição
        ├── mapping.js    Mapeamento musical
        ├── mixer.js      Mixer de instrumentos + catálogo GM
        ├── audio.js      Motor de áudio (medidores, onda, espectro, DSP)
        ├── diagnostics.js Diagnóstico (F8.1 preservado, processo, polling)
        └── settings.js   Configurações (somente leitura + polling local)
```

Os arquivos antigos `web/script.js` e `web/style.css` foram removidos; as
funcionalidades deles foram portadas (telemetria, mapeamento, gênero, longo
prazo, diagnósticos F8.1). O `package-data` do `pyproject.toml` passou a
incluir `web/js/*.js`, `web/js/views/*.js` e `web/css/*.css`.

## Fluxo de dados

1. `main.js` mantém um `store` único (`state`, `music`, `telemetry`, `history`,
   `mixer`, `events`, `scope`, `audioEngine`, `performance`, `settings`,
   `catalog`, `diagnosticSession`).
2. Cada categoria tem um `Poller` com intervalo próprio e uma condição de
   visibilidade (`onlyWhen`). Pollers de áreas ocultas não fazem requisições;
   com a aba do navegador oculta (`document.hidden`) nenhum poller faz.
3. Ao receber dados, o poller grava no `store` e chama `render()`, que só
   atualiza a área visível e a barra de controle.
4. Cada view expõe `{ root, update(store), title, onShow? }`. A estrutura DOM é
   criada uma vez; as atualizações trocam texto, atributos e filhos com
   `replaceChildren`. Faixas do mixer são reaproveitadas por id de linha.
5. Ações (tocar, mute, solo, gênero…) chamam a API e, na resposta, mostram o
   estado **confirmado pelo backend** e pedem `refresh()` aos pollers. A UI
   nunca assume que a ação funcionou antes da resposta.

| Poller | Rota | Padrão | Ativo em |
|---|---|---|---|
| state | `/api/state` | 1000 ms | sempre |
| music | `/api/stats?telemetry=false&compact=true` | 1500 ms | visão geral, estúdio, mapeamento, diagnóstico |
| telemetry | `/api/telemetry/current` | 2000 ms | visão geral, hardware |
| history | `/api/telemetry/history` | 5000 ms | visão geral, hardware |
| mixer | `/api/mixer` | 1000 ms | mixer |
| events | `/api/events` | 500 ms | estúdio |
| scope | `/api/audio/scope` | 250 ms | motor de áudio |
| audioEngine | `/api/audio/engine` | 2000 ms | motor de áudio |
| performance | `/api/performance` | 2000 ms | diagnóstico |
| diagnostics | `/api/audio/diagnostics/session` | 2000 ms | diagnóstico (se habilitado) |

Os intervalos podem ser ajustados em Configurações (100–60000 ms) e ficam só
no `localStorage` do navegador.

## Poller

- Uma requisição por vez: o próximo ciclo só é agendado quando a anterior
  termina, com sucesso ou falha. Um `tick` que encontra requisição pendente
  conta `skippedOverlap` e reagenda.
- Timeout por requisição via `AbortController` (4 s padrão; 6 s para `music`,
  8 s para o catálogo).
- Backoff exponencial em falha: `intervalo × 2^min(falhas, 5)`, limitado a 30 s.
  Volta ao intervalo normal no primeiro sucesso.
- A área Diagnóstico mostra, por poller, intervalo, requisições, duração da
  última, falhas, próximo atraso e sobreposições evitadas.

## Gráficos

- `SeriesBuffer` tem capacidade fixa (300–600 pontos). Os gráficos de
  hardware e de CPU da visão geral são redesenhados a partir do histórico do
  servidor (`TelemetrySampler.get_history()`, até 600 snapshots), e não de
  acumulação no navegador.
- `null` interrompe a linha e o intervalo é sombreado. Não há interpolação nem
  substituição por zero. Sem nenhuma amostra, o gráfico escreve
  "sem amostras disponíveis".
- Forma de onda, espectro e medidores usam dados calculados no servidor a
  partir de blocos PCM reais (ver [dashboard-api.md](dashboard-api.md)). Com
  áudio desativado, os gráficos ficam vazios com o motivo escrito.
- O piano roll de eventos desenha eventos despachados como retângulos cheios e
  planejados como contorno, no mesmo eixo de beat absoluto do scheduler, com a
  linha do beat atual (`scheduler.beat_at_time`).

## Segurança no cliente

- Nenhum `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`,
  `eval` ou `new Function`. Todo texto vindo do servidor entra por
  `textContent`. O teste `test_dashboard_uses_safe_dom_apis_for_environment_strings`
  verifica isso em todos os módulos.
- Nenhuma URL externa em JS, HTML ou CSS (verificado pelo mesmo teste e pelo
  teste de navegador, que falha se houver requisição para outra origem).
- IDs de linha do mixer vão em path com `encodeURIComponent`.

## Acessibilidade e responsividade

- Navegação por `<nav>` com `aria-current="page"`, link "Pular para o conteúdo",
  `:focus-visible` em todos os controles, `aria-pressed` em mute/solo/mudo,
  `aria-live` nas mensagens de retorno e no estado do motor, `aria-label` em
  canvases e controles sem rótulo visível, tabelas de eventos/configuração com
  `role="table"`.
- Atalho: barra de espaço alterna tocar/pausar fora de campos de formulário.
- Abaixo de 900 px a barra lateral vira faixa horizontal rolável e a grade
  passa a uma coluna. O teste de navegador verifica ausência de overflow
  horizontal em 390 px.
- `prefers-reduced-motion` desliga transições.
