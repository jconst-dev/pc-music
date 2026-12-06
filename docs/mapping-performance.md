# Desempenho do mapeador musical — Fase 5.1

## Escopo

A Fase 5.1 reduz o trabalho repetido de `MusicalTelemetryMapper` e preserva as fórmulas estatísticas exatas da Fase 5. A coleta continua a cargo do `TelemetrySampler`; o mapeador só recebe snapshots reais já publicados. Nenhuma métrica artificial, nova dependência, biblioteca nativa, worker adicional ou operação de áudio foi introduzida.

O comparativo histórico de 15 minutos por modo está preservado em [validation.md](validation.md). Ele registrou 29,018 ms de média e 38,910 ms de p95 do mapeador, 14,957% de CPU de processo por núcleo lógico, p95 de despacho do scheduler de 5,347 ms e dois note-ons tardios descartados. As sessões base e mapeada não controlaram carga externa; esses números são observações, não uma estimativa causal.

## Gargalo medido antes das alterações

Uma sessão real de 30 s foi instrumentada com `cProfile`; não houve áudio. O perfil contabilizou 13.423.741 chamadas em 29,843 s instrumentados:

| Caminho | Chamadas | Tempo cumulativo | Leitura |
|---|---:|---:|---|
| `process()` | 110 | 2,501 s | 22,733 ms por chamada perfilada |
| `_feature()` | 6.885 | 2,388 s | Extração repetida para séries disponíveis |
| `_calculate_horizon()` | 27.322 | 2,075 s | Varredura e cálculo dos quatro horizontes |
| `_percentile_sorted()` | 109.288 | 0,112 s | Ordenação de valores e desvios para mediana, p05/p95 e MAD |
| `_normalize()` | 6.885 | 0,065 s | Pequena parcela do tempo observado |
| `MappingSnapshot.to_dict()` | 1 | 0,001 s | Uma serialização final no diagnóstico |

O perfil isolou as janelas e percentis repetidos como o principal alvo. Normalização adaptativa e serialização não justificavam uma mudança própria. O diagnóstico não coletou tempo exclusivo por regra musical; os perfis por função não permitem atribuir subtempo confiável a cada nome de métrica.

Uma leitura separada com `perf_counter_ns`, TelemetrySampler real e uma thread leitora mediu 571 métricas, 64 séries elegíveis e 5.210 pontos de histórico em 35 s. `process()` teve média de 10,85 ms, p50 de 11,31 ms e p95 de 14,32 ms nessa sessão curta; o lock foi mantido por média de 7,13 ms e p95 de 13,98 ms, enquanto espera de `get_snapshot()` teve média de 0,185 ms e p95 de 0,243 ms. Esses números são uma sessão diagnóstica curta anterior à otimização e não substituem o comparativo prolongado.

## Alterações

### Cache de características por série e horizonte

Cada série `(nome da métrica, dispositivo)` mantém um resumo para cada janela efetiva. Os intervalos configuráveis são:

| Horizonte | Padrão | Frequência nominal |
|---|---:|---:|
| imediato | 0,25 s | 4 Hz |
| curto | 0,5 s | 2 Hz |
| médio | 1 s | 1 Hz |
| longo | 5 s | 0,2 Hz |

As variáveis são `PC_MUSIC_MAPPING_IMMEDIATE_FEATURE_INTERVAL`, `PC_MUSIC_MAPPING_SHORT_FEATURE_INTERVAL`, `PC_MUSIC_MAPPING_MEDIUM_FEATURE_INTERVAL` e `PC_MUSIC_MAPPING_LONG_FEATURE_INTERVAL`. Cada uma aceita de 0,05 a 60 s; `PC_MUSIC_MAPPING_UPDATE_INTERVAL` continua definindo a frequência do worker que publica snapshots.

Quando entra uma amostra nova, a normalização e o sinal atual são atualizados. Cada resumo temporal só é varrido e ordenado quando o respectivo prazo vence. Uma repetição exata de amostra reutiliza também o sinal normalizado e não acrescenta ponto ao histórico. Confiança é atualizada com o tempo em cada publicação.

Se várias janelas configuradas ou de origem resultarem na mesma duração, elas compartilham um único resumo exato, preservando o comportamento anterior. Nesse grupo, o recálculo usa a menor duração de refresh solicitada. Um horizonte sintético `mapping` continua disponível quando a regra precisa de uma duração que não coincide com as quatro janelas configuradas.

O resultado identifica separadamente o timestamp da amostra mais recente, o timestamp da amostra que entrou nas estatísticas, o instante de cálculo, a idade do cache e se cada horizonte foi reutilizado. Assim, uma estatística em cache não é apresentada como se tivesse sido recalculada a partir da observação mais recente.

### Agregação de dimensões

Pesos, direções, grupos e dependências são preparados uma vez na criação do mapeador. Cada uma das 12 dimensões armazena o alvo e as contribuições calculadas junto com uma impressão digital das fontes e sinais dos quais depende. Se a impressão digital não muda, o alvo e as contribuições são reutilizados; a confiança é atualizada a partir dos sinais atuais.

Suavização, dwell, histerese, slew, fade de fonte ausente, timestamps de publicação e degradação continuam a ser avaliados a cada atualização. O cache acelera a agregação; ele não congela a dimensão. Apenas Energy e Tension continuam conectadas ao compositor.

### Limites de memória e limpeza

O número de caches de série não excede `maximum_metric_series`; cada entrada contém no máximo os quatro horizontes configurados e, quando necessário, um horizonte `mapping`. O cache de agregados tem no máximo 12 entradas. Expiração, eviction por limite e mudança de escopo removem ou limpam histórico, baseline de contador, normalizador e cache da série. A troca de identificador de dispositivo mantém séries independentes, sujeitas aos mesmos limites e prazos de expiração.

Complexidade por recálculo continua dependente do número `n` de pontos na janela: varredura `O(n)` e ordenações exatas `O(n log n)`. Entre atualizações de horizonte, reutilizar resumo custa `O(1)` por série/horizonte; duplicatas também evitam reingestão. A agregação de uma dimensão alterada é `O(s)` nas fontes elegíveis dessa dimensão; quando a impressão digital não muda, a agregação é reutilizada, mas a suavização temporal prossegue.

Não foram substituídos percentis, mediana, MAD, tendência ou variância por aproximações. As transformações, limiares, estatísticas e saída continuam usando as fórmulas exatas da Fase 5 quando o resumo é recalculado. A diferença é que horizontes mais lentos podem deliberadamente representar uma janela estatística calculada antes da última amostra; a proveniência e a confiança expõem essa idade.

## Perfil após a otimização

Uma segunda sessão real de 35 s foi perfilada separadamente com `cProfile` e o mesmo diagnóstico headless sem áudio: 13.552.144 chamadas em 34,640 s instrumentados, 571 métricas publicadas e 64 features na serialização final.

| Caminho | Chamadas | Tempo cumulativo | Leitura |
|---|---:|---:|---|
| `process()` | 129 | 2,570 s | 19,926 ms por chamada perfilada |
| `_feature()` | 4.947 | 1,767 s | Menos extrações no conjunto observado |
| `_calculate_horizon()` | 10.151 | 0,715 s | Cerca de 2,05 cálculos por feature, ante 3,97 no perfil Fase 5 |
| `_percentile_sorted()` | 40.604 | 0,043 s | 8,21 chamadas por feature, ante 15,88 no perfil Fase 5 |
| `_normalize()` | 4.947 | 0,063 s | Sem otimização dedicada |
| `_aggregate_dimension()` | 1.548 | 0,106 s | Cache mantém agregados inalterados |
| `MappingSnapshot.to_dict()` | 1 | 0,001 s | Continua fora do worker musical |

As sessões instrumentadas não têm a mesma duração, número de chamadas de `process()` nem mix temporal de fontes; esses perfis localizam trabalho e demonstram menos cálculos de horizonte por feature no conjunto observado. Eles não são uma comparação controlada de latência ou CPU. O benchmark integrado prolongado e sua comparação com A/B estão em [validation.md](validation.md).

## Perfil por regra e contenção após a otimização

Uma sessão real separada de 35 s instrumentou métodos com `perf_counter_ns`, usou 571 métricas e adicionou um leitor a cada 0,5 s que chamava `get_snapshot()` e serializava o resultado. Essa execução mede o custo de leitura/serialização deliberadamente; não entra na sessão integrada de 30 min.

| Categoria | Chamadas / mean / p95 / máximo |
|---|---:|
| `process()` | 135 / 8,979 / 13,797 / 22,257 ms |
| `_calculate_horizon()` imediato | 5.150 / 0,0207 / 0,0345 / 0,360 ms |
| `_calculate_horizon()` curto | 3.155 / 0,0263 / 0,0417 / 0,358 ms |
| `_calculate_horizon()` médio | 1.988 / 0,0462 / 0,0999 / 0,545 ms |
| `_calculate_horizon()` longo | 416 / 0,0367 / 0,0759 / 0,290 ms |
| `get_snapshot()`/lock: espera | 204 / 0,0192 / 0,0027 / 3,620 ms |
| lock: retenção | 204 / 5,922 / 12,319 / 22,208 ms |
| `MappingSnapshot.to_dict()` sob leitura | 69 / 0,735 / 0,969 / 1,066 ms |

Os valores de espera têm uma cauda rara de até 3,620 ms; por isso a média (0,0192 ms) supera o p95 (0,0027 ms). A janela do profile associou maior custo total a métricas de armazenamento com muitas séries: `storage.device.read_bytes_rate` teve 1.876 extrações, média de 0,140 ms e p95 de 0,253 ms; escrita teve 1.876, 0,133/0,238 ms; fila média Linux teve 1.020, 0,146/0,200 ms. O custo do percentil/MAD por cálculo ficou abaixo do custo total de montar cada feature.

Entre agregações de dimensão, `rhythmic_density` teve média de 0,194 ms e p95 de 0,389 ms; `syncopation`, média de 0,175 ms e p95 de 0,245 ms. Essas dimensões agregam várias séries de dispositivos. A normalização observada foi menor, por exemplo 0,0066 ms por leitura de storage e 0,0013 ms para profundidade de fila. A serialização teve menos de 1,1 ms de máximo nesta amostra e ocorre no leitor/API, fora do worker musical.

O lock ainda cobre a atualização completa; durante esta medição leitores esperaram em média 0,019 ms, mas com máximo de 3,620 ms. Não foi isolada uma fração de atraso atribuível ao GIL: as medições são de processos Python concorrentes em um guest WSL2. O scheduler integrado ficou abaixo do perfil sem instrumentação em parte dos percentis, mas manteve quatro descartes tardios na sessão longa. Não é possível atribuir esses eventos somente ao GIL ou ao mapeador.

## Benchmark integrado C

Na sessão prolongada de 1.800,104 s, o mapeador teve média de **11,014 ms**, p50 **9,657 ms**, p95 **22,721 ms** e máximo **89,644 ms** em 6.869 chamadas (3,816 Hz efetivos). A CPU média do processo foi **8,549% de um núcleo**, p95 11% e máximo 19%. CPU global do guest teve média 1,754%, p95 5,1% e máximo 12,1%.

O worker aceitou 265.766 amostras e identificou 173.760 duplicatas. Foram recalculadas 265.766 features e reutilizadas 173.758; os horizontes contabilizaram 550.618 recálculos e 1.193.740 reutilizações; agregações de dimensão tiveram 49.321 recálculos e 33.107 reutilizações. O cache chegou a 64 entradas para 64 séries, com 44.451 pontos no histórico. Nenhum worker próprio ficou vivo após shutdown.

As frequências medidas por série foram 2,307 Hz para imediato, 1,434 Hz para curto, 0,873 Hz para médio e 0,181 Hz para longo, contra os nominais 4, 2, 1 e 0,2 Hz. A taxa efetiva do worker e as frequências de coleta por série limitam as taxas mais rápidas. A idade máxima do resumo longo foi 5,934 s; o estado de cache expõe esse atraso ao diagnóstico.

Em relação à sessão histórica da Fase 5, C teve média e p95 do mapeador menores e CPU média menor. A sessão C foi duas vezes mais longa e não compartilhou controle de carga com A/B, então as diferenças são observacionais. Scheduler de C reportou p95 de 3,211 ms, máximo de 83,457 ms, quatro note-ons descartados e zero passos pulados. As metas de média/p95 do mapeador, CPU de processo, p95 do scheduler e zero descartes continuam pendentes; resultados completos, RSS e limitações estão em [validation.md](validation.md).

O maior consumo identificado segue em atributos por série e múltiplas séries de armazenamento, atualização do estado de dimensão e contenção durante a publicação/read do snapshot. Uma próxima rodada poderia reduzir objetos transitórios por feature e evitar recálculo de confiança por contribuição com um agregado de dependências compacto, mas isso deve manter proveniência e ser revalidado por benchmark. O worker não deve migrar cálculo estatístico para o scheduler.

## Validação e limitações

Os testes de equivalência usam fixtures exclusivamente dentro dos testes. Um oráculo baseado nas fórmulas da Fase 5 compara mediana, percentis, MAD, tendência linear, variância, picos, duração ativa, persistência, intensidade relativa e confiança em timestamps irregulares. Há testes de janelas coincidentes, atualização independente, duplicatas e proveniência, dimensões dependentes, expiração, reset de counter, mudança de escopo e remoção de série.

A frequência nominal é um limite-alvo de atualização por horizonte. A frequência efetiva depende de snapshots novos, validade da fonte, colisão de janelas, prazos do worker e carga do host. O scheduler Python continua best-effort; métricas de despacho headless não medem latência audível nem garantem playback. A execução prolongada é somente do ambiente WSL2 observado em `validation.md`; não valida Windows nativo ou áudio real.
