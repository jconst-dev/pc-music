import { card, el, fmt, fmtBytes, metric, metricIndex, pct, rows, sampleText, setText } from '../dom.js';
import { drawLines, SeriesBuffer } from '../charts.js';

export function createOverview() {
    const status = el('div', { className: 'rows' });
    const music = el('div', { className: 'rows' });
    const hardware = el('div', { className: 'rows' });
    const dims = el('div', { className: 'dimension-bars' });
    const form = el('div', { className: 'form-strip', attrs: { 'aria-label': 'Seções da forma' } });
    const formLabel = el('p', { className: 'muted' });
    const cpuCanvas = el('canvas', { className: 'chart', attrs: { height: 120, 'aria-label': 'CPU total recente' } });
    const cpu = new SeriesBuffer(300);

    const root = el('div', { className: 'grid' }, [
        card('Estado do sistema', {}, [status]),
        card('Música agora', {}, [music]),
        card('Forma da composição', {}, [form, formLabel]),
        card('Hardware (resumo)', {}, [hardware, cpuCanvas]),
        card('Dimensões musicais', { subtitle: 'valor normalizado · status real' }, [dims]),
    ]);

    function update(store) {
        const state = store.state;
        const stats = store.music;
        const playback = state?.playback;
        rows(status, [
            ['Reprodução', playback?.state ?? 'desconhecido', playback?.state === 'error' ? 'bad' : null],
            ['Áudio', state?.audio ? `${state.audio.backend} · ${state.audio.state}` : 'sem diagnóstico'],
            ['Falha de áudio', state?.audio?.failure || 'nenhuma'],
            ['Volume principal', state?.audio_controls
                ? `${fmt(state.audio_controls.master_volume, 2)}${state.audio_controls.muted ? ' · mudo' : ''}` : '—'],
            ['Modo de composição', state?.composition_mode],
            ['Conexão', store.connection],
        ]);
        const phrase = stats?.genre?.phrase;
        const longform = stats?.longform;
        const playing = longform?.playing;
        rows(music, [
            ['Gênero', phrase?.genre_label ?? stats?.music?.mode ?? '—'],
            ['Tonalidade', playing?.key ?? phrase?.key ?? stats?.music?.key],
            ['Compasso', playing?.meter ?? phrase?.meter],
            ['BPM (semínima)', playing?.quarter_bpm ?? phrase?.quarter_bpm ?? stats?.music?.bpm],
            ['Acorde', phrase?.chord?.symbol ?? stats?.music?.current_chord],
            ['Seção', playing?.section ?? longform?.section?.label ?? '—'],
            ['Composição', longform?.identity?.composition_id ?? '—'],
        ]);
        renderForm(form, formLabel, longform);

        const telemetry = store.telemetry;
        if (telemetry) {
            const index = metricIndex(telemetry);
            const cpuSample = metric(index, 'cpu.utilization.total_percent');
            const memory = metric(index, 'memory.used_percent');
            rows(hardware, [
                ['CPU total', sampleText(cpuSample, (v) => fmt(v, 1, '%'))],
                ['Memória usada', sampleText(memory, (v) => fmt(v, 1, '%'))],
                ['Memória disponível', sampleText(metric(index, 'memory.available_bytes'), fmtBytes)],
                ['GPU', sampleText(metric(index, 'gpu.utilization_percent'), (v) => fmt(v, 0, '%'))],
                ['Escopo', telemetry.environment?.scope ?? '—'],
            ]);
            // Real server-side history (sampler ring buffer); gaps stay gaps.
            const series = store.history?.series?.['cpu.utilization.total_percent'];
            if (series) cpu.replace(series.points);
            drawLines(cpuCanvas, [{ label: 'CPU', buffer: cpu }], { max: 100, unit: '%', span: Math.max(10, store.history?.span_seconds || 10) });
        }
        renderDimensions(dims, stats?.musical_mapping?.dimensions);
    }

    return { root, update, title: 'Visão geral' };
}

export function renderForm(container, label, longform) {
    const sections = longform?.identity?.sections || [];
    const current = longform?.section?.label;
    const done = longform?.progress?.sections_done ?? 0;
    const items = sections.map((name, index) => {
        const state = name === current ? 'current' : index < done ? 'done' : 'future';
        return el('div', { className: `form-block ${state}`, text: name, attrs: { 'aria-current': state === 'current' ? 'step' : null } });
    });
    container.replaceChildren(...items);
    if (!longform) {
        setText(label, 'composição de longo prazo desativada');
        return;
    }
    const progress = longform.progress;
    setText(label, `forma ${longform.identity?.form ?? '—'} · ${progress?.phrases_done ?? '—'}/${progress?.phrases_total ?? '—'} frases · ${pct(progress?.fraction)}${longform.in_rest ? ' · em pausa entre composições' : ''}`);
}

export function renderDimensions(container, dimensions) {
    if (!dimensions) {
        container.replaceChildren(el('p', { className: 'muted', text: 'mapeamento indisponível' }));
        return;
    }
    container.replaceChildren(...dimensions.map((dimension) => {
        const available = dimension.status === 'AVAILABLE' && typeof dimension.value === 'number';
        const bar = el('div', { className: 'bar-track' }, [
            el('div', { className: `bar-fill${available ? '' : ' missing'}`, attrs: { style: `width:${available ? Math.round(dimension.value * 100) : 0}%` } }),
        ]);
        return el('div', { className: 'dimension', title: `confiança ${fmt(dimension.confidence, 2)}` }, [
            el('span', { className: 'dimension-name', text: dimension.name }),
            bar,
            el('span', { className: `dimension-value status-${dimension.status.toLowerCase()}`, text: available ? fmt(dimension.value, 2) : dimension.status }),
        ]);
    }));
}
