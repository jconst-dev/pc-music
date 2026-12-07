// Phase 8.1 audio diagnostics (preserved) plus runtime/performance and
// dashboard polling health.
import { send } from '../api.js';
import { button, card, el, feedback, fmt, fmtBytes, rows, setText } from '../dom.js';

const PROGRAMS = [
    [28, '28 · GM 29 · Muted Guitar'],
    [0, '0 · GM 1 · Acoustic Grand Piano'],
    [24, '24 · GM 25 · Nylon Guitar'],
    [73, '73 · GM 74 · Flute'],
    [40, '40 · GM 41 · Violin'],
];
const LEGACY_ROLES = ['keys', 'pad', 'bass', 'lead', 'drums'];

function pairs(object) {
    return Object.entries(object || {}).map(([k, v]) => `${k}×${v}`).join(', ');
}

export function createDiagnostics({ refresh, pollerStatus }) {
    const perfRows = el('div', { className: 'rows' });
    const planningRows = el('div', { className: 'rows' });
    const pollRows = el('div', { className: 'rows' });
    const diagStatus = el('p', { className: 'muted' });
    const captureRows = el('div', { className: 'rows' });
    const sessionRows = el('div', { className: 'rows' });
    const diagFeedback = el('p', { className: 'feedback', attrs: { 'aria-live': 'polite' } });
    const duration = el('select', { attrs: { 'aria-label': 'Duração da captura' } }, [60, 90, 120].map((s) => el('option', { text: `${s} segundos`, attrs: { value: s } })));
    const program = el('select', { attrs: { 'aria-label': 'Preset de comparação' } }, PROGRAMS.map(([v, label]) => el('option', { text: label, attrs: { value: v } })));
    const report = el('a', { className: 'download', text: 'Baixar eventos capturados (JSON)', attrs: { href: '/api/audio/diagnostics/capture/report', download: 'pc-music-lead-capture.json', hidden: true } });
    const wav = el('a', { className: 'download', text: 'Ouvir/baixar último WAV', attrs: { href: '/api/audio/diagnostics/offline-render.wav', hidden: true } });
    const roleButtons = el('div', { className: 'chips' });

    async function session(path, method, body) {
        feedback(diagFeedback, 'solicitação diagnóstica em andamento…');
        try {
            const result = await send(path, method, body);
            feedback(diagFeedback, result.restored === true ? 'configuração anterior restaurada' : 'solicitação aceita', 'ok');
            refresh();
        } catch (error) {
            feedback(diagFeedback, `falha no diagnóstico: ${error.message}`, 'bad');
        }
    }
    const withProgram = (path) => session(path, 'POST', { program_index_0_based: Number(program.value) });
    const buttons = {
        start: button('Capturar Lead', () => session('/api/audio/diagnostics/capture', 'POST', { duration_seconds: Number(duration.value) }), { className: 'primary' }),
        stop: button('Encerrar captura', () => session('/api/audio/diagnostics/capture/stop', 'PUT')),
        replay: button('Reproduzir captura', () => withProgram('/api/audio/diagnostics/replay')),
        tests: button('Testes A–J', () => withProgram('/api/audio/diagnostics/synth-tests')),
        render: button('Renderizar WAV offline', () => withProgram('/api/audio/diagnostics/offline-render')),
        jobStop: button('Encerrar diagnóstico', () => session('/api/audio/diagnostics/job/stop', 'PUT')),
        restore: button('Restaurar configuração original', () => session('/api/audio/diagnostics/restore', 'POST')),
    };
    for (const role of LEGACY_ROLES) {
        const node = button(role, async () => {
            const muted = node.getAttribute('aria-pressed') !== 'true';
            await session(`/api/audio/diagnostics/roles/${role}`, 'PUT', { muted });
        }, { className: 'toggle', pressed: false, title: `Mute diagnóstico do instrumento ${role}` });
        node.dataset.instrument = role;
        roleButtons.append(node);
    }

    const diagCard = card('Diagnóstico de áudio (Fase 8.1)', { subtitle: 'captura real do Lead, replay A/B, testes A–J, WAV offline' }, [
        diagStatus,
        el('p', { className: 'muted', text: 'Mute diagnóstico por instrumento legado (canal MIDI):' }), roleButtons,
        el('div', { className: 'toolbar' }, [duration, buttons.start, buttons.stop]),
        el('div', { className: 'toolbar' }, [program, buttons.replay, buttons.tests, buttons.render]),
        el('div', { className: 'toolbar' }, [buttons.jobStop, buttons.restore, report, wav]),
        captureRows, sessionRows, diagFeedback,
    ]);

    const root = el('div', { className: 'grid' }, [
        card('Processo', {}, [perfRows]),
        card('Planejamento e scheduler', {}, [planningRows]),
        card('Saúde do dashboard (polling)', { subtitle: 'sem sobreposição; backoff exponencial em falha' }, [pollRows]),
        diagCard,
    ]);

    function update(store) {
        const perf = store.performance;
        if (perf) {
            const p = perf.process;
            rows(perfRows, [
                ['CPU do processo', p.cpu_percent_one_core === null ? p.cpu_status : `${fmt(p.cpu_percent_one_core, 1)}% de um núcleo`],
                ['CPUs lógicas', p.logical_cpus],
                ['RSS', fmtBytes(p.rss_bytes)],
                ['Threads', p.threads],
            ]);
            const planning = perf.planning || {};
            const phrase = planning.phrase || {};
            const sched = perf.scheduler || {};
            const seq = perf.sequencer || {};
            const timing = (key) => phrase[key] ? `${fmt(phrase[key].p50_ms, 2)} / ${fmt(phrase[key].p95_ms, 2)} / ${fmt(phrase[key].max_ms, 2)} ms (${phrase[key].samples})` : '—';
            rows(planningRows, [
                ['Planejamento de frase total (p50/p95/máx)', timing('total_seconds')],
                ['Esqueleto harmônico', timing('harmony_skeleton_seconds')],
                ['Lacunas de planejamento / falhas', `${planning.planning_gaps ?? '—'} / ${planning.failures ?? '—'}`],
                ['Scheduler', sched.bpm === undefined ? '—' : `${sched.paused ? 'pausado' : 'tocando'} · ${fmt(sched.bpm, 0)} BPM · fila ${sched.pending_items} · notas ativas ${sched.active_notes}`],
                ['Atraso de despacho (p95/máx)', sched.bpm === undefined ? '—' : `${fmt(sched.p95_dispatch_lateness_seconds * 1000, 2)} / ${fmt(sched.max_dispatch_lateness_seconds * 1000, 2)} ms (${sched.dispatch_lateness_sample_count} amostras)`],
                ['Note-ons atrasados descartados', sched.late_note_ons_dropped ?? '—', sched.late_note_ons_dropped ? 'warn' : null],
                ['Sequenciador', seq.steps_scheduled === undefined ? '—' : `${seq.steps_scheduled} passos agendados · ${seq.steps_skipped} pulados`, seq.steps_skipped ? 'warn' : null],
            ]);
        }
        rows(pollRows, pollerStatus().map((s) => [s.name, `${s.interval} ms · ${s.requests} req · última ${s.lastDurationMs === null ? '—' : `${fmt(s.lastDurationMs, 0)} ms`}${s.failures ? ` · ${s.failures} falhas (próxima em ${s.nextDelay} ms)` : ''}${s.skippedOverlap ? ` · ${s.skippedOverlap} sobreposições evitadas` : ''}`, s.failures ? 'warn' : null]));
        updateDiagnostics(store);
    }

    function updateDiagnostics(store) {
        const enabled = store.state?.features?.audio_diagnostics;
        diagCard.classList.toggle('disabled', !enabled);
        for (const node of diagCard.querySelectorAll('button, select')) node.disabled = !enabled;
        if (!enabled) {
            setText(diagStatus, 'modo diagnóstico desligado (PC_MUSIC_AUDIO_DIAGNOSTICS=true + reinício para habilitar)');
            return;
        }
        const roles = store.music?.audio_diagnostics?.roles || {};
        roleButtons.querySelectorAll('button').forEach((node) => node.setAttribute('aria-pressed', String(Boolean(roles[node.dataset.instrument]?.muted))));
        const sessionData = store.diagnosticSession;
        if (!sessionData) return;
        const capture = sessionData.capture || {};
        const stats = capture.statistics || {};
        const job = sessionData.job || {};
        const running = ['starting', 'running'].includes(job.state);
        const capturing = ['capturing', 'closing'].includes(capture.state);
        const ready = capture.state === 'ready' && capture.event_count > 0;
        const state = {
            start: !running && !capturing, stop: capturing, replay: !running && ready, tests: !running && !capturing,
            render: !running && ready, jobStop: running, restore: !running && Boolean(sessionData.restore_available),
        };
        for (const [key, value] of Object.entries(state)) buttons[key].disabled = !value;
        wav.hidden = !sessionData.offline_render_available;
        report.hidden = !(['ready', 'incomplete'].includes(capture.state) && capture.event_count > 0);
        setText(diagStatus, `captura ${capture.state || 'indisponível'} · sessão ${job.state || 'idle'}`);
        rows(captureRows, [
            ['Estado da captura', `${capture.state || 'idle'} · ${fmt(capture.observed_duration_seconds ?? 0, 1)}/${capture.duration_seconds || 0} s · ${capture.event_count || 0}/${capture.event_capacity || 8192} eventos${capture.truncated ? ' · limite atingido' : ''}`],
            ['Planejados / agendados / enviados / aplicados', `${stats.total_notes ?? capture.event_count ?? 0} · ${stats.scheduled_notes ?? 0} · ${stats.effective_note_ons ?? 0} · ${stats.rendered_note_ons ?? 0}`],
            ['Pitches planejados / renderizados', `${stats.distinct_pitches ?? 0}/${stats.rendered_distinct_pitches ?? 0} distintos`],
            ['Distribuição planejada', pairs(stats.pitch_distribution) || 'sem notas'],
            ['Eventos MIDI', `retriggers ${stats.retrigger_events ?? 0} · sobreposições ${stats.overlap_pairs ?? 0} · note-offs ausentes ${stats.missing_rendered_note_offs ?? 0}`],
            ['Dimensões consumidas', pairs(stats.dimensions_consumed) || 'nenhuma registrada'],
        ]);
        const effective = job.effective_preset || {};
        const result = job.result || {};
        const jobRows = [
            ['Execução', `${job.mode || 'nenhuma'} · ${job.state || 'idle'}${job.current_case ? ` · teste ${job.current_case.id}: ${job.current_case.name}` : ''}`],
            ['Programa solicitado / efetivo', `índice ${job.program_index_0_based ?? '—'} · ${effective.soundfont_preset || effective.gm_name || job.requested_program_name || 'não consultado'}${effective.verified === false ? ' · não verificado' : ''}`],
            ['Erro', job.error || 'nenhum'],
        ];
        if (result.completed_cases) jobRows.push(['Testes A–J concluídos', `${result.completed_cases.join(', ') || 'nenhum'} (${result.completed_cases.length}/10)`]);
        if (result.duration_seconds !== undefined) jobRows.push(['WAV offline', `${fmt(result.duration_seconds, 2)} s · clipping ${result.scaled_clipped_samples}`]);
        rows(sessionRows, jobRows);
    }

    return { root, update, title: 'Diagnóstico' };
}
