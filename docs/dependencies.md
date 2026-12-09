# Dependências, nativos e licenças

## Dependências Python

O `pyproject.toml` é o manifesto. As faixas declaram compatibilidade; `uv.lock` fixa a resolução transitive e os hashes das distribuições para instalação reproduzível com `uv sync --locked`.

| Grupo | Dependência | Uso | Compatibilidade/licença consultada |
|---|---|---|---|
| Principal | FastAPI `>=0.115,<1` | API HTTP usada pelo dashboard | PyPI declara Python 3.12; MIT. |
| Principal | Uvicorn `>=0.34,<1` | Servidor da API | PyPI declara Python 3.12; BSD-3-Clause. O extra `standard` não foi incluído. |
| Principal | psutil `>=7,<8` | Fonte principal dos coletores independentes de CPU, memória, rede, disco, processo, sensores e bateria | PyPI declara Python `>=3.6`; BSD-3-Clause. |
| `audio` | NumPy `>=2.2,<3` | Buffers float32 e operações vetorizadas do DSP | NumPy 2.5.5 fornece wheels Python 3.12 para Windows/Linux; BSD-3-Clause e avisos de componentes empacotados. |
| `audio` | Pedalboard `>=0.9,<1` | Compressor, filtros, distorção, bitcrusher, delay, reverb e limiter stateful | Versão 0.9.26 oferece wheels Windows/Linux e declara teste em Python 3.12; GPL-3.0. É opcional e pode ter implicações em redistribuições que a incluam. |
| `audio` | pyFluidSynth `>=1.4,<2` | Binding Python para a biblioteca nativa | Versão 1.4.0 declara Python 3.12; PyPI mostra licença MIT, enquanto README/upstream identifica LGPL-2.1-or-later. Essa divergência requer revisão do pacote exato antes de redistribuir. Não inclui o runtime FluidSynth. |
| `audio` | sounddevice `>=0.5.2,<1` | Stream de saída e callback para PortAudio | Projeto declara Windows/Linux e Python 3.12; MIT. Em Windows o wheel inclui PortAudio; Linux normalmente precisa do runtime da distribuição. |
| `audio` nativo | FluidSynth 2.x | Síntese PCM offline por `get_samples` | Runtime C LGPL-2.1-or-later; usar instalador/repositório oficial. Não abrir o driver interno do FluidSynth. |
| `audio` nativo | PortAudio | Saída PCM via sounddevice | MIT; distribuído no wheel Windows de sounddevice ou pacote do sistema Linux. |
| `telemetry-advanced` | nvidia-ml-py `>=13.590,<14` | Importa o módulo `pynvml` para sensores NVIDIA | Publicado pela NVIDIA; BSD. Requer driver/dispositivo compatível e não fornece suporte a GPU AMD/Intel. |
| Desenvolvimento | Pytest `>=9,<10` | Testes headless | PyPI declara Python 3.12; MIT. |
| Desenvolvimento | Ruff `>=0.17,<0.18` | Lint | Ferramenta de desenvolvimento, não é dependência runtime. |

SCAMP não é dependência do projeto. Ele só era importado para localizar `Merlin.sf2`; a configuração agora recebe um caminho explícito. NumPy e sounddevice foram adicionados ao extra `audio` porque os contratos PCM usam float32 vetorizado e o dispositivo é atendido por callback PortAudio. Nenhum deles é importado pelo caminho headless.

O projeto não declara uma licença própria. Nenhuma licença foi criada ou presumida. Licenças das dependências são informações dos respectivos distribuidores e devem ser incluídas em uma futura revisão de redistribuição, não como licença geral do PC Music.

### Provedores avançados da Fase 4

Não foi adicionada dependência Python ou nativa. PSI, `/proc/diskstats`, `/proc/meminfo`, `platform`, `ctypes`, `os`, `struct` e `threading` usam a biblioteca padrão e interfaces do kernel Linux. O módulo `fcntl` é importado dentro do provedor perf em Linux e não é carregado durante import em Windows. `perf_event_open` só inicia quando explicitamente habilitado. O lockfile permanece inalterado.

PDH, ETW, AMD ADLX/SMI, Intel Level Zero Sysman, Intel PCM e AMD uProf foram avaliados como fontes possíveis, mas não foram adicionados como dependências ou binários: exigem plataforma/hardware/driver ou permissões não verificadas aqui. A matriz, licenças e limitações por provedor estão em [platform-capabilities.md](platform-capabilities.md). Nenhum driver, ferramenta de monitoramento, biblioteca proprietária ou pacote foi instalado nesta fase.

### Mapeamento musical da Fase 5

Não foi adicionada dependência Python, nativa ou de frontend. Elegibilidade, tipos imutáveis, features, estatística, percentis/MAD, normalização logarítmica, suavização e serialização usam a biblioteca padrão (`dataclasses`, `collections`, `math`, `statistics`, `threading`, `time`, `json`). O lockfile não mudou. O módulo de mapeamento importa contratos/modelos do próprio projeto, não inicializa áudio, e o diagnóstico continua sem FluidSynth, Pedalboard e SoundFont.

### Teoria musical da Fase 6

O pacote `hardware_pulse.music.theory` usa apenas a biblioteca padrão (`dataclasses`, `fractions`, `itertools`, `math` e coleções/tipos padrão). Não foi adicionada dependência Python ou nativa, incluindo music21 ou NumPy; `pyproject.toml` e `uv.lock` não foram alterados. Importar os modelos teóricos não importa FluidSynth, Pedalboard, NVML nem inicializa dispositivo de áudio ou coletor.

### Orquestração da Fase 9

Não foram adicionadas dependências Python ou nativas e não foram alterados
`pyproject.toml` ou `uv.lock`. Catálogo, perfis, seleção, limites, agendamento
headless e relatório JSONL usam a biblioteca padrão. O benchmark reutiliza
`psutil`, já declarado no grupo principal, e os coletores reais do projeto. GM,
FluidSynth, SoundFont e capacidades dos presets não são dependências instaladas
automaticamente; a disponibilidade nativa continua específica do ambiente.

## Resolução e instalação reproduzível

- `requires-python` fixa a plataforma validada como candidata: Python 3.12 (`>=3.12,<3.13`). PyPI declara suporte a 3.12 para FastAPI, Uvicorn, pyFluidSynth, Pedalboard, Pytest e psutil; isso confirma compatibilidade declarada por upstream, não execução real em Windows.
- As dependências opcionais ficam em extras separados: `audio` e `telemetry-advanced`.
- `uv.lock` registra versões e hashes da resolução. Nesta Fase 8, `uv lock --check`, `uv sync --locked` e `uv sync --locked --extra audio` passaram com uv 0.13.13 e cache temporário. Isso valida a resolução/install das distribuições Python; não valida runtimes nativos ou dispositivos.
- Os binários nativos do FluidSynth e o SoundFont não entram no lock Python. A instalação desses recursos é específica por plataforma e deve vir de distribuição identificada.

## FluidSynth empacotado no repositório

O cabeçalho `libs/fluidsynth/include/fluidsynth/version.h`, `fluidsynth.pc` e os arquivos CMake indicam versão **2.3.4**. `file` identifica o executável e as DLLs como PE32+ x86-64 para Windows. A configuração do pacote registra também um caminho de build `D:/a/1/a` e dependências MinGW.

Isso identifica versão e arquitetura declaradas pelos arquivos, mas não comprova quem produziu os binários. Não há assinatura, atestado de build, checksum upstream coincidente nem arquivo de licença no conjunto inspecionado. Os hashes SHA-256 locais registrados no baseline só identificam as cópias atuais; não provam autenticidade. O código não os carrega por padrão e eles não foram executados.

O projeto FluidSynth upstream publica o código sob LGPL-2.1-or-later e mantém releases oficiais. A release oficial da série 2.3.4 coincide com a versão indicada pelos headers, mas a origem exata dos artefatos locais continua **não verificada**. A página oficial lista atualmente a release 2.6.3. Para execução completa, instale uma distribuição oficial compatível e confirme sua arquitetura e material de licença. Não redistribua a pasta local antes de conferir origem e obrigações LGPL.

Os arquivos estão preservados. Uma comparação somente de leitura dos 57 arquivos do ZIP com os caminhos correspondentes na árvore encontrou 15 correspondências byte a byte e 42 correspondências após normalizar CRLF/LF; não faltam arquivos nem há outras diferenças. O CRC interno do ZIP passou. Isso mostra que o ZIP é outra embalagem do conteúdo presente, mas não autentica a origem nem resolve a licença. Não foi feita exclusão. Proposta para aprovação: remover `fluidsynth.zip` e manter a árvore extraída, que já contém todos os arquivos correspondentes; manter também os binários nativos até resolver sua proveniência, ou removê-los em decisão explícita se não puderem ser validados.

## SoundFont Merlin

O repositório não contém `Merlin.sf2`; o legado espera encontrá-lo dentro do pacote SCAMP. A documentação oficial do SCAMP menciona uma SoundFont General MIDI incluída e o nome de configuração `Merlin.sf2`, mas a licença específica desse arquivo não ficou estabelecida nas fontes consultadas. O projeto SCAMP é GPL-3.0-only, outra razão para não adicionar a dependência apenas como localizador de asset.

Não foi copiado nem instalado nenhum SoundFont. A aplicação agora exige que o usuário informe `PC_MUSIC_SOUNDFONT` para ativar áudio e explica o erro se não houver caminho. A seleção e a licença do banco ficam a cargo do usuário até haver um asset autorizado e aprovado para distribuição.

## Arquivos rastreados candidatos a remoção

- Quatro `__pycache__/*.cpython-314.pyc`: artefatos gerados, não necessários ao pacote, e ignorados daqui em diante. Proposta: remover do índice em revisão aprovada; não foram apagados nesta fase.
- `fluidsynth.zip`: pacote redundante em relação a `libs/fluidsynth/` (15 arquivos idênticos e 42 com diferenças apenas de fim de linha). Proposta: remover o ZIP após aprovação; ele não foi apagado nesta fase.
- `libs/fluidsynth/bin/libinstpatch-2.pdb`: símbolo de depuração sem uso no runtime Python aparente; manter até confirmar que não é necessário para investigar/provar a procedência do pacote.

## Fase 13 — mido (somente desenvolvimento)

- **Versão:** `mido` 1.3.3.
- **Licença:** MIT.
- **Dependência de runtime:** apenas `packaging`.
- **Uso:** entra só no grupo `dev`, como **leitor independente** nos testes e
  na ferramenta `tools/phase13_genre_exports.py`, para validar os arquivos MIDI
  que o projeto gera.
- **Por que não é usado em produção:** a exportação MIDI usa um escritor SMF
  próprio, com a biblioteca padrão (`recording/smf.py`). Validar o arquivo com
  o mesmo código que o escreve não provaria nada.
- **Portas MIDI:** o `mido` não abre portas MIDI nos testes, e os extras
  `ports-*` não são instalados.

A Fase 13 não adicionou outras dependências. A gravação WAV usa
`struct`/`numpy` (já presentes) e o render offline usa o FluidSynth e o
Pedalboard já existentes. A questão de licença do Pedalboard registrada nas
fases anteriores continua **em aberto**.
