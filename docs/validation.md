# Validação da Fase 1

**Data:** 2026-12-05

**Ambiente:** Ubuntu 24.04.3 em WSL2, x86-64, CPython 3.12.3.

## Escopo executado

- Configuração padrão e validação de valores, caminhos relativos independentes do CWD e mensagens para SoundFont inválido.
- Imports headless de áudio/telemetria sem importar FluidSynth, Pedalboard ou NVML.
- Tratamento de binding de áudio e NVML ausentes por dependência opcional.
- Seleção de registro de diretório DLL apenas em Windows, testada sem chamar bibliotecas nativas.
- Configuração default da API em `127.0.0.1`.
- Compatibilidade dos wrappers legados de import e da inicialização antiga da API com dois argumentos.

## Comandos e resultados

```bash
UV_CACHE_DIR=/tmp/pcmusic-uv-cache /tmp/uv-install/bin/uv sync --locked
.venv/bin/pytest -q
.venv/bin/ruff check .
UV_CACHE_DIR=/tmp/pcmusic-uv-cache /tmp/uv-install/bin/uv lock --check
git diff --check
```

Resultados observados nesta revisão:

- `uv sync --locked`: **aprovado**; resolução travada consistente, 22 pacotes conferidos no ambiente.
- `uv lock --check`: **aprovado**; 27 pacotes na resolução.
- `.venv/bin/pytest -q`: **aprovado**, 17 testes.
- `.venv/bin/ruff check .`: **aprovado**, sem violações.
- `git diff --check`: **aprovado**, sem erros de whitespace.
- Pytest mostrou um `DeprecationWarning` transitivo do módulo `opentelemetry._logs` importado pelo FastAPI instalado; não falhou teste.

## Critérios de aceite da Fase 1

| Critério | Estado | Evidência/limite |
|---|---|---|
| Instalação limpa documentada e reproduzível | **Atendido neste host** | `pyproject.toml`, `uv.lock`, instruções de setup e sincronização com lock aprovada em Python 3.12.3/WSL2. Windows nativo ainda não validado. |
| Configuração e falhas com mensagens claras | **Atendido** | Testes para limites/valores inválidos, caminhos e SoundFont ausente; imports opcionais produzem erros explicativos. |
| Nenhuma DLL desconhecida executada | **Atendido** | Nenhum binário foi executado; imports nativos permanecem sob inicialização explícita e condicionados a instalação/caminhos do usuário. |
| Organização gradual e caminhos independentes do CWD | **Atendido** | Pacote `src/hardware_pulse`, assets incluídos no pacote, wrappers de compatibilidade e teste de caminho relativo. |
| Interfaces entre coleta, composição e áudio | **Atendido** | `TelemetryCollector`, `CompositionEngine` e `AudioBackend` em `contracts.py` definem contratos estruturais; aplicação e API dependem deles sem exigir herança. |
| Seleção de DLL e SoundFont | **Parcialmente atendido** | Ordem de registro DLL e configuração de caminho foram inspecionadas/testadas isoladamente; caminho completo não foi validado em Windows. SoundFont exige arquivo configurado, sem asset não verificado embutido. |
| Compatibilidade de plataforma | **Parcialmente atendido** | Python 3.12.3 no WSL2 validado para pacote/testes. Windows, FluidSynth nativo, áudio e NVML reais seguem sem validação. |

Esta entrega conclui a fundação autorizada sem iniciar a Fase 2. As falhas musicais, o relógio e as durações de nota identificados no baseline permanecem para sua fase própria.

Os testes não usam telemetria real ou simulada como demonstração de execução normal. Fixtures locais limitam-se a caminhos temporários e módulos opcionais falsificados para validar tratamento de ausência. Nenhum teste abre dispositivo de áudio, inicia NVML ou carrega DLL/FluidSynth. O teste da API valida configuração loopback e compatibilidade da fábrica; não abre socket nem comprova firewall/rede.

## Ambiente validado e limites

Ambiente da sessão: Ubuntu 24.04.3 em WSL2, x86-64, Python 3.12.3. O manifesto declara apenas Python 3.12. As versões de upstream consultadas declaram suporte a Python 3.12, mas isso não valida Windows nativo, GPU NVIDIA, dispositivos de áudio ou compatibilidade de drivers.

A camada nativa FluidSynth não foi executada. Os binários legados do repositório não tiveram sua origem autenticada e não fazem parte da configuração automática. Não há SoundFont com licença confirmada no repositório. Assim, não há validação de playback, latência, CPU/RAM do aplicativo, jitter ou encerramento do driver em hardware real. A sincronização e os testes validam instalação do pacote Python no Python 3.12.3 deste WSL2, não uma instalação limpa de Windows nativo.

## Pendências mantidas da Fase 0

As medições dinâmicas de consumo do processo, tempo de coleta, jitter e erros do app continuam pendentes. Nenhum resultado headless desta fase as substitui. A compatibilidade completa com Windows nativo e áudio real também segue pendente de execução nesse host.
