# Memória musical limitada

## Estado e limites

`MusicalMemory` usa deques em memória, sem escrita em disco, sessão persistente ou retenção de telemetria. A configuração limita eventos recentes (padrão 128), frases (8), motivos (8), graus harmônicos e resumo de tensão. Ao atingir a capacidade, entram os itens novos e os mais antigos expiram pelo comportamento de `deque(maxlen=...)`.

| Horizonte | Conteúdo e uso |
|---|---|
| Curto | Eventos recentes, último grau e voicing para continuidade de voz/baixo. |
| Médio | Motivos e frases recentes, para repetição e transformação reconhecível. |
| Longo, resumido | Contexto tonal configurado e uma janela limitada de graus e tensão; não é histórico integral nem aprendizado. |

O estado imutável `MusicalMemorySnapshot` publica contagens, até 16 pitches de lead recentes, seus intervalos, posições rítmicas, durações, motivos, graus harmônicos e uma janela curta de tensão. As estruturas guardadas são pequenos objetos musicais; snapshots de telemetria, contribuições e valores de sensores não entram na memória.

## Motivos

Um motivo inicial contém pitches escalares no registro de lead e durações em passos de semicolcheia. O gerador usa a seed local. Transformações suportadas: repetição, transposição diatônica, transposição cromática, inversão intervalar, retrogradação, aumentação, diminuição, fragmentação, extensão e variação rítmica.

Transposição cromática mantém o deslocamento de semitons e pode gerar pitches fora da escala. Adaptação diatônica é uma operação separada que projeta pitches ao grau mais próximo da escala e é usada apenas quando escolhida pela estratégia. As duas operações não são confundidas. Cada transformação volta a validar limites de MIDI e durações.

Repetição preserva identidade. `stability` aumenta sua probabilidade; `novelty` aumenta a seleção de transformações. Nenhuma frase precisa empregar todas as operações. Não se guardam melodias externas nem loops gravados.

## Expiração e segurança

A memória é criada com o compositor e descartada no shutdown. A memória de evento é limitada mesmo quando a composição prossegue indefinidamente. Não se registram processos, métricas brutas, nomes de aplicação, payloads, identificadores pessoais ou amostras de hardware. O snapshot só expõe estado musical agregado/configurado.
