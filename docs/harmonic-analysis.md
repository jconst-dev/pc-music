# Análise harmônica e recursos tonais — Fase 6

## O que uma classificação representa

O motor separa três níveis:

1. **Estrutura:** notas grafadas, graus e classes de altura de escala/acorde.
2. **Relação contextual:** grau/numeral em uma `KeyContext`, notas de tendência e classes comuns.
3. **Leitura heurística:** função introdutória, candidato a cadência e avaliação de tensão/estabilidade.

Uma estrutura pode ser calculada sem tonalidade. Uma escala é uma coleção; uma tonalidade associa tônica, modo, graus e expectativas. Funções e cadências só fazem sentido dentro de estilos/contextos nos quais essas expectativas se aplicam. O resultado modal do analisador é marcado ambíguo em vez de assumir maior/menor funcional.

## Campo harmônico por terças

`harmonize_scale(scale, voices=3|4)` só recebe escala heptatônica. Cada acorde começa no grau indicado e empilha graus alternados. Exemplos das tríades em C maior:

| Grau | Acorde | Qualidade/função introdutória |
|---|---|---|
| I | C–E–G | maior, tônica |
| ii | D–F–A | menor, predominante |
| iii | E–G–B | menor, prolongamento/contextual |
| IV | F–A–C | maior, predominante |
| V | G–B–D | maior, dominante |
| vi | A–C–E | menor, tônica |
| vii° | B–D–F | diminuto, dominante contextual |

Em menor natural (A–B–C–D–E–F–G), o acorde do quinto grau E–G–B é menor. Em menor harmônica (A–B–C–D–E–F–G♯), o quinto grau E–G♯–B é maior e inclui a sensível; isso oferece uma leitura dominante tonal mais forte. A menor melódica ascendente altera também o sexto grau. As coleções são geradas pela mesma operação, não por uma lista de tonalidades.

Uma coleção não heptatônica, como tons inteiros ou pentatônica, recebe erro se solicitarem empilhamento diatônico por terças. Isso evita atribuir significado heptatônico a uma coleção que não tem os mesmos graus.

## Numerais e funções

`analyze_chord(chord, key)` usa pitch classes para localizar a fundamental e a grafia para mostrar alterações no numeral quando possível. Qualidade, inversão e baixo não mudam o grau da fundamental nesta análise. A função é uma regra introdutória comum, não uma afirmação sobre toda ocorrência.

| Contexto maior | Graus/funções usados como ponto de partida |
|---|---|
| Tônica | I, vi |
| Predominante | ii, IV |
| Dominante | V; vii°/viiø quando sua qualidade de sensível diminuta estiver presente |
| Prolongamento | iii |
| Contextual | Qualidades/graus que não sustentam a classificação acima |

| Contexto menor | Graus/funções usados como ponto de partida |
|---|---|
| Tônica | i, III, VI |
| Predominante | ii°, iv |
| Dominante | V com terça maior/sensível; vii° quando presente |
| Prolongamento | Outros graus sem tendência dominante clara |
| Contextual | VII natural ou leitura sem contexto suficiente |

Tônica/predominante/dominante são categorias de expectativa. `functional_possibilities()` lista graus associados a funções que podem seguir; não escolhe a sequência seguinte. Um mesmo acorde pode desempenhar função distinta conforme estilo, baixo, melodia, frase e progressão.

## Dominantes aplicadas, mistura modal e substituição por trítono

- `secondary_dominant(key, target_degree)` constrói V ou V7 do grau alvo. Em C maior, V/ii é A7, que pode apontar a D menor.
- `borrowed_chords(key)` harmoniza a tonalidade paralela maior/menor e oferece estruturas cujas notas não são idênticas às tríades do contexto atual. Em C maior, F menor é uma possibilidade emprestada de C menor.
- `tritone_substitute(dominant7)` desloca a fundamental por trítono grafado diatonicamente. A7 pode ser substituído por E♭7; A7/E♭7 compartilham o trítono enarmônico entre C♯/D♭ e G.
- `dominant_tendency_resolutions(chord, key)` apresenta pares de resolução como C♯→D e G→F♯ para A7 resolvendo em D maior. O compositor futuro poderá considerar essas tendências; a Fase 6 só as expõe.

As listas não modelam estilo, duração, voicing, acento, linha melódica ou preparação. Em blues, rock, modal, jazz e música não tonal, esses acordes podem desempenhar papéis diferentes.

## Cadências: gesto local e fechamento formal

`identify_cadence()` reconhece padrões no final da sequência fornecida:

| Tipo | Padrão básico reconhecido | Leitura produzida |
|---|---|---|
| Autêntica | V–I/i | Resolução local dominante→tônica |
| Plagal | IV/iv–I/i | Movimento local predominante/subdominante→tônica |
| Semicadência | sequência termina em V | Candidato que depende de V estar numa fronteira de frase |
| Deceptiva | V–vi/VI | Dominante desviada da tônica esperada |
| ii–V–I | ii/ii°–V–I/i | Sequência de preparação/dominante/tônica |

O resultado mantém campos independentes para padrão local, fronteira de frase informada e suficiência mínima de contexto. Duas cifras V–I podem ocorrer no meio da frase; a sequência isolada não comprova encerramento formal. O motor não inspeciona melodia, duração, baixo, métrica ou forma para decidir se a música terminou.

## Voice leading

`score_voice_leading(previous, current)` requer igual quantidade de vozes MIDI e explica movimento por voz, distância total, notas comuns, saltos acima de um limiar, cruzamentos, espaçamentos amplos e resoluções de tendência configuradas. `VoiceLeadingWeights` muda os custos sem tornar paralelas, quintas ou saltos automaticamente ilegais.

`generate_voicings(chord, ranges, previous=..., max_candidates=..., max_search_nodes=...)` enumera notas do acorde em cada tessitura e limita vozes a oito, candidatos a 4096 e nós a um milhão. A pesquisa considera duplicações; uma configuração de baixo slash pode restringir a voz mais grave. Os candidatos são ordenados por escore e pitch tuple, tornando execuções repetíveis. O limite de busca pode encerrar a enumeração antes de cobrir todo espaço possível; o resultado significa “melhores entre os candidatos visitados”, não solução global ótima.

## Modulação e tonicização

`compare_keys()` fornece distância no círculo de quintas, notas comuns e tríades com conjuntos de pitch class idênticos nos dois contextos. Isso produz possibilidades de acorde pivô. `nearby_keys()` ordena uma lista finita já fornecida e limita a quantidade de resultados.

`Tonicization` representa uma visita temporária a uma tonalidade-alvo; `Modulation` registra mudança e pivô propostos. O motor não tem evidência temporal/formal para declarar que uma sequência realmente estabeleceu uma nova tônica. A distinção final exige permanência, cadências, melodia e fraseado.

## Contraponto e consonância

`analyze_counterpoint()` compara linhas alinhadas. As categorias de movimento descrevem sentidos e magnitudes cromáticas; sem grafias, a função não distingue uma quarta aumentada de quinta diminuta. Consonância em MIDI é uma aproximação por classe tonal ({0, 3, 4, 7, 8, 9} semitons), não uma avaliação acústica universal.

Por padrão o relatório é descritivo. Regras opcionais sinalizam paralelas perfeitas, cruzamento, saltos acima do limite, dissonância em posições declaradas fortes e dissonância que não chega a consonância com movimento por grau conjunto. A política pode variar por gênero. O pacote não implementa todas as espécies nem converte uma prática acadêmica em lei para jazz, rock ou música eletrônica.

## Métricas de análise

Pertencimento à escala, classes comuns, número de notas externas, movimento de pitch e complexidade estrutural são contagens/relações reproduzíveis dado o modelo. `evaluate_transition()` publica contribuições nomeadas e pesos para notas comuns, movimento, aderência à escala, função e cardinalidade. O campo `tension_heuristic` é somente um escore normalizado desta heurística; não mede tensão percebida por ouvintes. `stability_heuristic` é o complemento desse mesmo escore, não uma observação independente.

Referências para convenções, limitações de estilo e definições estão listadas em [music-theory.md](music-theory.md).
