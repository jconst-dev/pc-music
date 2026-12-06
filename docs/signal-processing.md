# Processamento temporal de sinais da Fase 5

Este documento descreve cálculo de features e normalização no `MusicalTelemetryMapper`. A entrada são somente amostras reais de `TelemetrySnapshot`; fixtures existem nos testes, sem serem usadas no runtime/diagnóstico.

## Seleção e identidade temporal

Cada métrica candidata é validada por nome/unidade/tipo/fonte/escopos e estado. O relógio monotônico define idade, janelas, deltas, regressão temporal, EMA, dwell e slew; UTC é preservado para identificação e diagnóstico. `timestamp_monotonic` posterior ao snapshot ou ao instante de processamento é inválido. Idade acima do menor entre `maximum_sample_age_seconds` e `stale_after_seconds` rejeita o valor.

O mapeador mantém no máximo 2048 observações por série e 256 séries por padrão, expira pontos com mais de 300 s e não guarda um snapshot por request. Series são identificadas por `(name, device_id)`. A assinatura de ingestão inclui fonte e os timestamps monotônico/UTC; snapshots sucessivos que apenas repetem uma leitura não alteram histórico, contador, tendência ou picos. Dispositivos removidos/antigos perdem seu histórico pelos limites de idade/capacidade.

### Tipos de contador

- `GAUGE`: usa o valor numérico publicado, como CPU/RAM/pressão.
- `RATE`: usa diretamente a taxa publicada pelo coletor, sem calcular `delta(rate)` nem dividir novamente por tempo.
- `COUNTER`: mantém último par `(timestamp, valor)`. Baseline inicial, tempo não positivo ou valor decrescente não gera sinal; queda limpa o baseline e a amostra posterior inicia nova taxa válida. Fórmula para par válido: `(valor_atual − valor_anterior)/(t_atual − t_anterior)`.
- `DELTA`, `INVENTORY`, booleanos/texto, valores não finitos e métricas sem regra ficam fora dos sinais musicais.

Uma amostra `STALE` pode continuar visível na telemetria, mas não é inserida de novo na história e não contribui para dimensão. Um zero `AVAILABLE` é uma observação legítima. `WARMING_UP` não produz valor substituto.

## Horizontes e features

Cada `MetricFeature` publica quatro resumos, guiados pelo timestamp real e limitados ao histórico presente:

| Nome | Padrão | Faixa validada |
|---|---:|---:|
| imediato | 0,5 s | 0,25–1 s |
| curto | 5 s | 2–10 s |
| médio | 30 s | 15–60 s |
| longo | 180 s | 60–300 s |

Janela efetiva é `max(horizonte configurado, window_seconds da fonte)`. Portanto `linux.pressure.*avg10_percent` tem no mínimo 10 s em todos os horizontes; o nome do campo PSI indica ainda a janela média definida pelo kernel, não uma leitura instantânea. Uma fonte que atualiza a cada 2 s não cria observações artificiais nos espaços intermediários.

| Feature | Cálculo |
|---|---|
| atual/mínimo/máximo | Valores válidos dentro do horizonte efetivo; atual é a observação mais recente. |
| média | Média trapezoidal ponderada pela duração monotônica entre pontos irregulares; com um ponto, usa esse valor. |
| mediana / p05 / p95 | Percentis empíricos dos pontos reais no horizonte, não interpolação de tempo nem estimativa populacional. |
| MAD | `median(abs(x − median(x)))`; dispersão robusta diagnóstica. |
| tendência | Inclinação de mínimos quadrados `cov(t,x)/var(t)` usando instantes monotônicos, por unidade/segundo. |
| volatilidade | Raiz da variância temporal trapezoidal; valor zero para um único ponto/constância. |
| picos | Contagem de valores acima de `mediana + 3 × max(MAD, |mediana| × 0,01, 1e-9)`. |
| persistência | Fração de pontos acima da deadzone. |
| duração ativa | Soma de intervalos entre pontos consecutivos ativos, truncados à janela; não interpola cruzamentos entre amostras. |
| intensidade relativa | `(atual − mínimo)/(máximo − mínimo)` limitada a 0–1; constante ou denominador efetivamente zero resulta em 0. |
| confiança/qualidade | `clamp(max(min(n/4,1)×0,5, cobertura) × frescor × qualidade_da_janela_da_fonte)`, limitada a 0–1. Cobertura é intervalo entre primeiro/último ponto dividido pelo horizonte. |

As features aparecem em `/api/stats.musical_mapping.features`, com contagem, horizonte e derivação. `unit` permanece a unidade do valor bruto; `signal_unit` identifica a unidade após derivação (por exemplo, bytes/s para delta de contador). Estatísticas de percentis descrevem a janela observada; não representam uma distribuição estável do computador.

## Normalização por semântica

Todas as entradas publicadas a dimensões são limitadas a 0–1. A deadzone normalizada padrão é 0,015. Valores de percentual e pressões PSI usam `clamp(percent/100)`; CPU/GPU/RAM não são reescaladas por extremos vistos na sessão. Fila usa `clamp(requests/PC_MUSIC_MAPPING_STORAGE_QUEUE_SCALE)`, padrão quatro requests. Sensor térmico usa `clamp((°C−20)/(90−20))`; essa faixa é hipótese e não aplicada se não houver amostra elegível.

Taxas de bytes e rates derivados de swap usam:

```text
base = clamp(log1p(max(0, taxa)) / log1p(escala_em_unidade_por_segundo))
```

Escalas iniciais: 10.000.000 bytes/s para rede e 50.000.000 bytes/s para armazenamento/paging. Os limites podem ser ajustados por ambiente; o teto não afirma capacidade física. `scale` original e `normalizer_ceiling` efetivo são publicados com cada `NormalizedSignal`.

Após oito pontos no horizonte principal, a taxa usa ainda estatística robusta e adaptação lenta:

1. transforma mediana, p95 e MAD para o mesmo espaço logarítmico;
2. define teto-alvo `clamp(max(0.25, p95, mediana + 3×MAD_normalizado))`;
3. move o teto anterior para o alvo com `alpha = 1 − exp(−Δt/adaptation_seconds)`, padrão de adaptação 60 s;
4. quando a observação excede `mediana + 6×max(MAD_normalizado, 0,005)`, limita temporariamente a saída a `outlier_cap` (0,2 padrão);
5. divide a base pelo teto, com teto mínimo de 0,25, e limita a saída final a 1.

O piso e `outlier_cap` impedem que pequena dispersão em repouso vire escala musical extrema; o teto inicial 1, constante com MAD zero e `log1p` evitam divisão por zero. A saída é uma heurística com adaptação gradual, não um detector universal de anomalia. Percentuais permanecem em suas faixas físicas; valores acima do máximo saturam em 1. Limites, MAD, p05/p95, escala e teto adaptativo ficam visíveis no diagnóstico.

Para Energy, Rhythmic density e Dynamics, a contribuição de CPU também considera a tendência assinada em pontos percentuais por segundo: `clamp(sinal_cpu_normalizado + tendência_cpu / PC_MUSIC_MAPPING_CPU_TREND_SCALE)`, com escala padrão de 100 p.p./s e faixa configurável de 1–1000. Essa característica combina nível e movimento numa contribuição só, não em duas fontes/pesos independentes. `transition_pressure` usa `clamp(abs(tendência_cpu)/20 p.p./s)`. Os limites de dimensão, deadzone, histerese, dwell e slew continuam restringindo mudanças súbitas. A dimensão `Energy` é intenção musical normalizada; não representa energia elétrica.

## Suavização e perda de fonte

Para um alvo de dimensão novo `target` e valor anterior `previous`, a EMA dependente do tempo usa `alpha = 1 − exp(−Δt/τ)`, com `τ` de ataque configurável (2 s) quando sobe e de recuperação (4 s) quando desce. O mapeador exige dwell padrão de 0,5 s para um alvo que persista, ignora diferenças menores que a histerese 0,02 e limita variação normalizada a `slew_per_second × Δt` (0,25/s padrão). A deadzone é aplicada ao sinal antes da média; os valores finais ficam limitados a 0–1.

Quando algumas fontes de uma dimensão deixam de ser elegíveis, os grupos ainda disponíveis são renormalizados e a contribuição preserva fonte/janela/tempo. Quando todas desaparecem, a dimensão vira `STALE` e seu último valor é atenuado linearmente por `stale_hold_seconds` (5 s padrão), a partir do último instante medido. O compositor só aceita `AVAILABLE`, então um valor `STALE` serve à observabilidade e não a uma nova mudança musical. Ao recuperar uma fonte com amostra válida nova, a dimensão volta a `AVAILABLE` e a suavização retoma.

## Custo, limites e validação

O mapeador executa no worker a cada `PC_MUSIC_MAPPING_UPDATE_INTERVAL` (250 ms padrão). Janelas são percorridas da observação mais recente para trás e param no corte temporal; horizontes que se resolvem na mesma duração reutilizam o mesmo resumo. Históricos e séries têm limites independentes configuráveis. Na comparação final de 15 min por modo, o worker completou 3.216 atualizações (3,57 Hz efetivos), com processamento médio de 29,02 ms, p95 de 38,91 ms e máximo de 117,87 ms. O processo marcou 14,96% de um núcleo em média na sessão integrada, contra 4,06% sem mapeamento; o custo é relevante e permanece visível nos resultados em [validation.md](validation.md). O scheduler manteve zero passos pulados, mas registrou dois note-ons tardios e teve p95 de 5,35 ms, contra 1,16 ms na sessão base. O scheduler permanece best-effort Python; isso não é hard real-time e não valida reprodução de áudio.

## Atualização independente das janelas — Fase 5.1

Cada feature mantém quatro resumos com intervalos próprios: imediato 0,25 s, curto 0,5 s, médio 1 s e longo 5 s por padrão (nominais de 4, 2, 1 e 0,2 Hz). Os intervalos são configuráveis independentemente da publicação do mapeador. Se a duração solicitada pela métrica fizer várias janelas coincidirem, um único resumo estatístico exato é compartilhado na cadência mais rápida entre elas.

Entre recálculos, o valor atual e a normalização da observação nova continuam sendo publicados, mas mediana, p05/p95, MAD, tendência, variância, picos, persistência e intensidade correspondem à última amostra incluída no cálculo do horizonte. `computed_at_monotonic`, `statistics_last_sample_monotonic`, `last_timestamp_monotonic`, `cache_age_seconds` e `reused` distinguem esses tempos. A confiança é atualizada por frescor a cada publicação, sem transformar estatística em cache numa observação nova.

A redução de varreduras e ordenações, medições instrumentadas e evidências integradas da Fase 5.1 estão em [mapping-performance.md](mapping-performance.md) e [validation.md](validation.md). Os resultados históricos da Fase 5 acima continuam registrados como foram medidos.

Testes cobrem timestamps irregulares, suppressão de duplicatas, baseline/reset de counter, janela PSI, percentis/MAD/tendência/volatilidade, saturação/outlier, constante, deadzone, finitude/limites, perda de fontes, dwell/slew, limites de série e JSON sem `NaN`/infinito. Fixtures servem apenas aos testes. Evidência de funcionamento real vem dos diagnósticos e sessões descritos em [validation.md](validation.md), contra o sampler e o sistema local.
