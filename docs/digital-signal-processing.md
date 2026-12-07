# Processamento digital de sinais

## Cadeia

O produtor aplica a cadeia a arrays float32 `(2, frames)` e mantém estado de plug-in entre chamadas (`reset=False`):

1. Compressor (threshold inicial -18 dB, ratio 3:1).
2. Passa-baixa (700 Hz a 45% da taxa de amostragem; brightness disponível pode elevar o cutoff até 15.700 Hz, respeitando Nyquist).
3. Distortion (drive controlado por tensão, limitado a 4 dB).
4. Bitcrusher (16 a 8 bits, controlado por tensão).
5. Delay (0,25 s, feedback 0,15, mix até 8%).
6. Reverberação (wet inicial 5%, até 23%).
7. Limiter Pedalboard (threshold -1 dB, release 50 ms).
8. Fader master suavizado e teto numérico de segurança `±0.98`.

O fader inicia em zero e interpola até o volume configurado ao longo do primeiro bloco. Mute interpola o ganho até zero, em vez de cortar o sinal instantaneamente. Ao sair do processamento de efeitos, `PC_MUSIC_AUDIO_EFFECTS_ENABLED=false` faz bypass integral. A cadeia é de mix estéreo; seus parâmetros não representam efeitos individuais por canal MIDI.

O limiter é o processador de dinâmica. O clamp final é uma proteção numérica distinta, não é descrito como limiter transparente; cada amostra que excede o teto é contada em `clipped_samples`. Na ocorrência, há distorção audível possível e o diagnóstico deve ser investigado.

## Controles musicais

Os alvos são limitados a `[0,1]` e suavizados com constante de 250 ms no produtor. `brightness` ajusta o cutoff; `energy` ajusta o threshold do compressor; `tension` ajusta drive e bit depth; `texture_density` controla o mix de delay e reverb. Um snapshot só é aceito se a dimensão estiver AVAILABLE, não degradada, tiver timestamp de medição, idade dentro de `PC_MUSIC_COMPOSER_DIMENSION_MAX_AGE`, e confiança/qualidade acima dos limites do compositor. A falta de dimensão deixa o alvo neutro em `0.5`.

## Validação matemática

Os testes usam senos de frequência conhecida, impulsos, silêncio, ganho calculado em dB e amplitude máxima. Eles verificam atenuação do passa-baixa, razão linear de ganho, cauda de delay/reverb entre blocos, alteração do PCM, ausência de não finitos e teto de saída. Esses sinais são entradas matemáticas de áudio, não telemetria e não são usados pelo runtime.

`benchmarks/audio_pipeline.py` mede DSP e callback Python offline, em blocos 128/256/512/1024 e compara o p95 ao orçamento `frames / sample_rate`. O script identifica explicitamente que usa um seno matemático e não mede FluidSynth, hardware, dispositivo, telemetria ou percepção auditiva. Síntese e saída de hardware aparecem somente em diagnósticos de uma execução real do backend.
