# Dívida técnica — pendências para a Fase 14

Este documento consolida as ressalvas de áudio das Fases 8/8.1 e as validações
que a Fase 9 não consegue concluir sem ambiente nativo. Não substitui relatórios
históricos: consulte [audio-diagnostics-phase-8-1.md](audio-diagnostics-phase-8-1.md),
[audio-performance.md](audio-performance.md) e [validation.md](validation.md).

## Áudio e validação humana pendentes

1. Identificar tecnicamente a origem dos estalos associados ao papel Lead. O
   isolamento auditivo humano apontou para o Lead, mas não provou defeito de
   eventos, síntese ou preset.
2. Fazer comparação auditiva A/B controlada dos presets usados pelo Lead,
   preservando exatamente os mesmos eventos MIDI.
3. Executar a matriz de testes A–J com FluidSynth nativo, SoundFont identificado e
   dispositivo real; confirmar canal, programa, note-on/off, liberação, fallback,
   estado de efeitos e encerramento.
4. Validar no Windows o commit mais recente da Fase 8.1 e as alterações atuais,
   inclusive controles dinâmicos de canal.
5. Reavaliar os 127 underruns, 3 underflows, aproximadamente 1,47 s de silêncio
   de segurança, 209 ms de latência reportada, erro máximo de deadline de 190 ms e
   picos de síntese/DSP observados na sessão Windows histórica. São dados daquela
   sessão, não do estado atual.
6. Completar uma sessão integrada com áudio nativo por 30 minutos e avaliar
   estalos, clipping, notas presas, continuidade, latência e encerramento.
7. Verificar resposta musical perceptível à telemetria em computador ocioso e
   durante atividades reais. O benchmark headless verifica dimensões e decisões,
   mas não demonstra percepção auditiva nem causa carga artificial.
8. Validar sintaxe e interação do JavaScript do dashboard em navegador/Windows.
9. Confirmar procedência, licença e hashes upstream dos componentes FluidSynth
   nativos e de cada SoundFont usado. Não executar os binários do repositório que
   não têm origem autenticada.
10. Investigar as sessões prolongadas anteriores que terminaram sem relatórios
    incrementais recuperáveis e confirmar que futuras sessões preservam os
    checkpoints em caso de interrupção.

## Fase 9 — validações nativas e limitações

- O WSL2 usado nesta revisão não oferece FluidSynth, SoundFont licenciado,
  dispositivo PortAudio ou saída audível validados. Programas GM e presets
  continuam indisponíveis/não verificados até consulta a um SoundFont real.
- O catálogo lista programas padronizados; não mede se um preset existe, soa como
  esperado ou implementa determinada articulação no banco carregado.
- Os perfis de alcance, polifonia, attack/release e idiomatismo são heurísticas
  de família GM; requerem comparação com presets e escuta humana.
- A camada atual distribui somente os cinco papéis existentes. Não cria
  contramelodias ou papéis adicionais e não implementa transição por crossfade.
- Contraponto conta movimentos entre linhas já geradas e tenta ajustar registros;
  não gera contraponto autônomo.
- A execução realiza principalmente duração, velocity e CC de mixagem. Legato,
  vibrato, tremolo, pizzicato, strum, arpejo gestual, pitch bend, glissando e
  outras técnicas instrumentais permanecem sem execução específica.
- O benchmark headless usa dados reais do sampler local e um sink silencioso. Ele
  exercita coleta, mapeamento, composição, orquestração e scheduler, mas não mede
  síntese PCM, DSP, driver, latência audível ou sucesso de preset.
- A sintaxe JavaScript depende de Node/browser. A tentativa nesta sessão WSL foi
  bloqueada pelo erro de comunicação WSL/Windows; registrar o resultado real na
  documentação de validação ao final da sessão.

## Direção para a Fase 14

Executar esta lista num Windows nativo com versão do código identificada, Python
3.12, distribuição FluidSynth autenticada, SoundFont e licença registrados,
PortAudio/dispositivo identificados e captura de relatórios. Para comparação A/B,
salvar uma única sequência de eventos e reproduzi-la sem alterar pitch, velocity,
duração, canal, andamento ou timing. Executar bypass DSP e cadeia normal separadamente.
Registrar cada execução em arquivo incremental, correlacionando datas, seed,
presets efetivos e métricas de áudio. A conclusão de que a música está agradável
requer avaliação auditiva humana; resultados headless não substituem essa etapa.

## Fase 10 — pendências registradas

- Validação auditiva e nativa dos oito gêneros (presets, equilíbrio, articulações
  por padrão de notas, tremolo/trinado/glissando) — separada do aceite funcional.
- Vibrato, portamento, pitch bend e CC64 não executados: o contrato `MusicalEvent`
  só carrega CC7/CC10/CC11. Exigiria estender o worker de áudio (fora do escopo F10).
- CC11 por evento afeta o canal inteiro; linhas que compartilhem canal não existem
  hoje, mas a regra deve ser mantida.
- Troca de gênero tem latência de até ~2 frases (sem replanejamento de frases já
  planejadas).
- Mute por papel do diagnóstico F8.1 cobre só os cinco nomes legados; linhas novas
  (counter, arpeggio, reinforcement, timpani) não têm mute dedicado.
- Afinidades de gênero e pesos de avaliação são heurísticas não calibradas por escuta.
- Verificação JS feita só sintaticamente (`node --check` do driver Playwright); a
  interação no navegador não foi testada.
- `uv` não estava disponível no PATH desta sessão WSL; comandos executados com o
  `.venv` existente (sem nova dependência; `uv.lock` não foi alterado).

## Fase 11 — pendências registradas

Nenhuma pendência anterior foi resolvida nesta fase. Continuam abertas:
- estalos associados ao Lead;
- comparação A/B dos presets;
- validação no Windows;
- underruns e underflows históricos;
- latência;
- qualidade auditiva e mixagem real;
- presets do SoundFont;
- vibrato e portamento;
- pedal de sustentação, CC1, CC5, CC65, CC64 e pitch bend;
- mute e solo das novas linhas (contracanto, arpejo, reforço, tímpano);
- validação funcional do dashboard (só `node --check` foi executado);
- validação das dependências com `uv` (não estava no PATH);
- testes nativos prolongados;
- procedência e licenças dos componentes nativos.

Pendências novas ou específicas da F11:
- **Heurísticas não calibradas por escuta:** formas, pesos de gênero, afinidades
  tonais, curvas de tensão e dinâmica, pisos de similaridade (0,3 para
  desenvolvimento e 0,7 para retorno) e horizontes de telemetria.
- **Temas de um compasso:** frases-tema mais longas, antecedente e consequente
  como unidade temática, não existem.
- **Modulação:** a reinterpretação harmônica se limita a acordes pivô diatônicos.
  Não há enarmonia de diminutos ou aumentados nem modulação por sequência
  cromática longa.
- **Contraponto:** só imitação limitada. Não há cânone, fuga ou contraponto
  invertível, e nada disso é declarado.
- **Rubato:** só por compasso (±1 BPM). Não existe micro-timing expressivo dentro
  do compasso, porque o scheduler trabalha com o BPM do compasso.
- **Troca de timbre dentro de uma composição:** só no início de seção e só para a
  melodia. Não há crossfade de programa.
- **Programa efetivo:** a F10/F11 não consulta o programa efetivo no FluidSynth
  (`program_verified: False`). O allocator dinâmico da F9 não é usado.
- **Custo de planejamento:** o planejamento por frase da F11 é mais caro que na
  F10 (formações maiores nas seções de clímax e contracanto imitativo), e o
  checkpoint por frase custa cerca de 1–2 ms. Os valores estão em
  `docs/validation.md`.
- **Pausa entre composições:** é silêncio total. Não há transição musical
  sobreposta entre composições.
