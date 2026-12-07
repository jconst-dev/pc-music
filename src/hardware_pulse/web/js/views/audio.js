import { send } from '../api.js';
import { button, card, el, feedback, fmt, rows, setText } from '../dom.js';
import { drawLines, drawMeter, drawSpectrum, drawWaveform, SeriesBuffer } from '../charts.js';

const EFFECT_LABELS = {
    compressor: 'Compressor', lowpass: 'Passa-baixas', distortion: 'Distorção', bitcrusher: 'Bitcrusher',
    delay: 'Delay', reverb: 'Reverb', limiter: 'Limiter (proteção)',
};

export function createAudio({ refresh }) {
    const engineRows = el('div', { className: 'rows' });
    const timingRows = el('div', { className: 'rows' });
    const meterCanvas = el('canvas', { className: 'meter', attrs: { height: 18, 'aria-label': 'Medidor RMS e pico (dBFS)' } });
    const meterText = el('p', { className: 'muted', attrs: { 'aria-live': 'off' } });
    const waveCanvas = el('canvas', { className: 'chart', attrs: { height: 120, 'aria-label': 'Forma de onda recente' } });
    const spectrumCanvas = el('canvas', { className: 'chart', attrs: { height: 140, 'aria-label': 'Espectro recente' } });
    const levelCanvas = el('canvas', { className: 'chart', attrs: { height: 110, 'aria-label': 'Histórico de nível' } });
    const scopeInfo = el('p', { className: 'muted' });
    const effectsBox = el('div', { className: 'chips', attrs: { role: 'group', 'aria-label': 'Efeitos DSP ativos' } });
    const effectsFeedback = el('p', { className: 'feedback', attrs: { 'aria-live': 'polite' } });
    const latencyRows = el('div', { className: 'rows' });
    let effectsReady = false;
    let effectsDirty = false;

    async function applyEffects() {
        const selected = [...effectsBox.querySelectorAll('input:checked')].map((i) => i.value);
        const body = { effects: selected };
        if (!selected.includes('limiter')) {
            const ok = window.confirm('Remover o limiter desprotege a saída contra clipping. Confirmar?');
            if (!ok) return;
            body.confirm_limiter_off = true;
        }
        feedback(effectsFeedback, 'enviando ao worker de áudio…');
        try {
            const result = await send('/api/audio/effects', 'PUT', body);
            effectsDirty = false;
            feedback(effectsFeedback, `aplicado: ${(result.effects_selected || []).join(', ') || 'bypass total'}`, 'ok');
            refresh();
        } catch (error) {
            feedback(effectsFeedback, `rejeitado: ${error.message}`, 'bad');
        }
    }

    const root = el('div', { className: 'grid' }, [
        card('Motor de áudio', {}, [engineRows]),
        card('Nível de saída', { subtitle: 'PCM real pós-DSP, antes do dispositivo' }, [meterCanvas, meterText, levelCanvas]),
        card('Forma de onda', {}, [waveCanvas, scopeInfo]),
        card('Espectro', { subtitle: 'FFT no servidor fora do callback de áudio' }, [spectrumCanvas]),
        card('DSP', { subtitle: 'temporário; o limiter exige confirmação para sair' }, [
            effectsBox,
            el('div', { className: 'toolbar' }, [button('Aplicar efeitos', applyEffects, { className: 'primary' })]),
            effectsFeedback,
        ]),
        card('Tempos de processamento', {}, [timingRows]),
        card('Latência (semântica)', {}, [latencyRows]),
    ]);

    function update(store) {
        const engine = store.audioEngine?.snapshot;
        const controls = store.state?.audio_controls;
        if (engine) {
            rows(engineRows, [
                ['Backend / estado', `${engine.backend} · ${engine.state}`, engine.state === 'failed' ? 'bad' : null],
                ['Dispositivo', engine.device ?? 'nenhum'],
                ['Formato', `${engine.sample_rate} Hz · ${engine.channels} canais · bloco ${engine.block_frames} frames`],
                ['SoundFont', store.audioEngine.soundfont ?? 'não configurada'],
                ['Fila', `${engine.queue_occupancy_blocks}/${engine.queue_capacity_blocks} blocos`],
                ['Underruns / underflows', `${engine.underruns} / ${engine.device_underflows}`, engine.underruns ? 'warn' : null],
                ['Overruns / blocos descartados', `${engine.buffer_overruns} / ${engine.dropped_blocks}`],
                ['Clipping (amostras)', engine.clipped_samples, engine.clipped_samples ? 'warn' : null],
                ['Erros de callback', engine.callback_errors, engine.callback_errors ? 'bad' : null],
                ['Produtor ativo', engine.producer_alive ? 'sim' : 'não'],
                ['Falha', engine.failure ?? 'nenhuma'],
            ]);
            const timing = (prefix, digits = 3) => (engine[`${prefix}_count`] || engine[`${prefix}_timing_count`])
                ? `${fmt(engine[`${prefix}_mean_ms`], digits)} / ${fmt(engine[`${prefix}_p95_ms`], digits)} / ${fmt(engine[`${prefix}_max_ms`], digits)} ms`
                : 'sem amostras (nenhum bloco renderizado)';
            rows(timingRows, [
                ['Síntese (média/p95/máx)', timing('synthesis')],
                ['DSP (média/p95/máx)', timing('dsp')],
                ['Callback (média/p95/máx)', timing('callback')],
                ['Comando → render (média/p95/máx)', timing('command_to_render', 2)],
            ]);
            const semantics = store.audioEngine.latency_semantics || {};
            rows(latencyRows, [
                ['Bloco teórico', `${fmt(engine.theoretical_block_latency_ms, 2)} ms — ${semantics.theoretical_block_latency_ms ?? ''}`],
                ['Áudio enfileirado nominal', `${fmt(engine.nominal_queued_audio_ms, 2)} ms — ${semantics.nominal_queued_audio_ms ?? ''}`],
                ['Reportada pelo dispositivo', `${engine.device_reported_latency_seconds === null ? '—' : fmt(engine.device_reported_latency_seconds * 1000, 2)} ms — ${semantics.device_reported_latency_seconds ?? ''}`],
                ['Acústica', semantics.acoustic_latency ?? 'não medida'],
            ]);
        }
        if (controls && !effectsReady) {
            effectsReady = true;
            effectsBox.replaceChildren(...controls.effects_available.map((name) => el('label', { className: `chip${name === 'limiter' ? ' protected' : ''}` }, [
                el('input', { attrs: { type: 'checkbox', value: name } }), el('span', { text: EFFECT_LABELS[name] ?? name }),
            ])));
            effectsBox.addEventListener('change', () => { effectsDirty = true; });
        }
        if (controls && !effectsDirty) {
            const selected = new Set(controls.effects_selected || []);
            effectsBox.querySelectorAll('input').forEach((input) => { input.checked = selected.has(input.value); });
        }
        updateScope(store.scope);
    }

    function updateScope(scope) {
        if (!scope) return;
        if (!scope.available) {
            drawMeter(meterCanvas, null, null);
            drawWaveform(waveCanvas, null);
            drawSpectrum(spectrumCanvas, null);
            setText(meterText, `sem sinal medido: ${scope.reason ?? 'indisponível'}`);
            setText(scopeInfo, scope.source ?? '');
        } else {
            drawMeter(meterCanvas, scope.rms_dbfs, scope.peak_dbfs);
            setText(meterText, `RMS ${fmt(scope.rms_dbfs, 1)} dBFS · pico ${fmt(scope.peak_dbfs, 1)} dBFS · clipping acumulado ${scope.clipped_samples ?? '—'}`);
            drawWaveform(waveCanvas, scope.waveform);
            drawSpectrum(spectrumCanvas, scope.spectrum);
            setText(scopeInfo, `${scope.window_samples} amostras (${fmt(scope.window_ms, 1)} ms) · idade do bloco ${fmt(scope.block_age_seconds, 3)} s · ${scope.source}`);
        }
        const levels = scope.levels || [];
        const last = levels.at(-1)?.t ?? 0;
        const rms = new SeriesBuffer(300);
        const peak = new SeriesBuffer(300);
        for (const item of levels) {
            rms.push(item.t - last, item.rms);
            peak.push(item.t - last, item.peak);
        }
        drawLines(levelCanvas, [{ buffer: rms }, { buffer: peak }], { max: 1, span: Math.max(1, -(levels[0]?.t ?? 0) + last) });
    }

    return { root, update, title: 'Motor de áudio' };
}
