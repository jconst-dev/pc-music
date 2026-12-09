import { get, send } from '../api.js';
import { button, card, el, feedback, fmt, fmtBytes, rows, setText } from '../dom.js';

// Recordings area (Phase 13): live recording controls, history and exports.
// Every state shown here comes from the backend; actions report the backend's
// confirmation or its error, never an optimistic success.

const STATE_LABEL = {
    recording: 'gravando', paused: 'pausada', finalizing: 'finalizando', complete: 'concluída',
    cancelled: 'cancelada', interrupted: 'interrompida', failed: 'falhou',
};
const JOB_LABEL = { queued: 'na fila', running: 'em andamento', done: 'concluída', failed: 'falhou', cancelled: 'cancelada' };

function fmtDuration(seconds) {
    if (typeof seconds !== 'number') return '—';
    const s = Math.floor(seconds);
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

function fileUrl(recId, name, download = false) {
    return `/api/recordings/${encodeURIComponent(recId)}/files/${encodeURIComponent(name)}${download ? '?download=true' : ''}`;
}

export function createRecordings({ refresh }) {
    const out = el('p', { className: 'feedback', attrs: { 'aria-live': 'polite' } });
    const liveRows = el('div', { className: 'rows' });

    // ---- start form
    const title = el('input', { attrs: { type: 'text', id: 'rec-title', maxlength: 120, placeholder: 'título (opcional)' } });
    const scope = el('select', { attrs: { id: 'rec-scope' } }, [
        el('option', { text: 'Sessão (até parar)', attrs: { value: 'session' } }),
        el('option', { text: 'Composição atual', attrs: { value: 'composition' } }),
        el('option', { text: 'N composições consecutivas', attrs: { value: 'compositions' } }),
        el('option', { text: 'Intervalo (segundos)', attrs: { value: 'interval' } }),
    ]);
    const amount = el('input', { attrs: { type: 'number', id: 'rec-amount', min: 1, value: 2, 'aria-label': 'quantidade (composições ou segundos)' } });
    const audio = el('input', { attrs: { type: 'checkbox', id: 'rec-audio', checked: true } });
    const wavFormat = el('select', { attrs: { id: 'rec-format', 'aria-label': 'formato do WAV ao vivo' } }, [
        el('option', { text: 'WAV 24-bit', attrs: { value: 'pcm24' } }),
        el('option', { text: 'WAV 16-bit (dither TPDF)', attrs: { value: 'pcm16' } }),
        el('option', { text: 'WAV float 32', attrs: { value: 'float32' } }),
    ]);
    const startBtn = button('● Gravar', () => act('start'), { className: 'primary' });
    const pauseBtn = button('❚❚ Pausar gravação', () => act('pause'));
    const resumeBtn = button('▶ Retomar gravação', () => act('resume'));
    const stopBtn = button('■ Finalizar', () => act('stop'));
    const cancelBtn = button('✕ Cancelar (descarta)', () => {
        if (window.confirm('Cancelar a gravação? O áudio ao vivo será descartado.')) act('cancel');
    });
    const form = el('div', { className: 'recording-form' }, [
        el('label', { className: 'field', attrs: { for: 'rec-title' } }, [el('span', { text: 'Título' }), title]),
        el('label', { className: 'field', attrs: { for: 'rec-scope' } }, [el('span', { text: 'Escopo' }), scope]),
        el('label', { className: 'field', attrs: { for: 'rec-amount' } }, [el('span', { text: 'Quantidade' }), amount]),
        el('label', { className: 'field inline', attrs: { for: 'rec-audio' } }, [audio, el('span', { text: 'gravar áudio ao vivo (PCM pós-DSP)' })]),
        el('label', { className: 'field', attrs: { for: 'rec-format' } }, [el('span', { text: 'Formato' }), wavFormat]),
        el('div', { className: 'transport', attrs: { role: 'group', 'aria-label': 'Controle da gravação' } }, [startBtn, pauseBtn, resumeBtn, stopBtn, cancelBtn]),
    ]);

    // ---- history
    const list = el('div', { className: 'recording-list' });
    const listNote = el('p', { className: 'muted' });
    const jobsBox = el('div', { className: 'recording-jobs' });
    const player = el('audio', { attrs: { controls: true, preload: 'none', id: 'rec-player' } });
    const playerLabel = el('p', { className: 'muted', text: 'nenhum áudio selecionado' });

    const root = el('div', { className: 'grid' }, [
        card('Gravação ao vivo', { subtitle: 'diário de eventos + áudio do dispositivo' }, [form, out, liveRows]),
        card('Reprodução', { subtitle: 'arquivo servido localmente' }, [playerLabel, player]),
        card('Exportações em andamento', { subtitle: 'fila limitada' }, [jobsBox]),
        card('Histórico', { subtitle: 'gravações salvas neste computador' }, [listNote, list]),
    ]);

    let status = null;
    let recordings = [];
    let jobs = [];
    let listTimer = null;
    let listSignature = '';
    const openIds = new Set();

    async function act(action) {
        feedback(out, `${action}…`);
        try {
            let body;
            if (action === 'start') {
                body = { scope: scope.value, audio: audio.checked, wav_format: wavFormat.value };
                if (title.value.trim()) body.title = title.value.trim();
                if (scope.value === 'compositions') body.count = Number(amount.value);
                if (scope.value === 'interval') body.seconds = Number(amount.value);
            }
            const result = await send(`/api/recording/${action}`, 'POST', body);
            status = result.active !== undefined ? result : status;
            // Reflect the confirmed state at once; loadAll() below can take a while (listing,
            // disk space) and the transport buttons must not stay stale meanwhile.
            renderLive();
            feedback(out, action === 'stop' || action === 'cancel'
                ? `backend confirmou: ${STATE_LABEL[result.recording?.state] ?? 'ok'}`
                : `backend confirmou: ${STATE_LABEL[result.active?.state] ?? 'ok'}`, 'ok');
            await loadAll();
        } catch (error) {
            feedback(out, `não aplicado: ${error.message}`, 'bad');
        }
    }

    async function exportAs(recId, kind, params, label) {
        try {
            const job = await send(`/api/recordings/${encodeURIComponent(recId)}/exports`, 'POST', { kind, ...params });
            feedback(out, `exportação ${label} enfileirada (${job.id})`, 'ok');
            await loadAll();
        } catch (error) {
            feedback(out, `exportação não aceita: ${error.message}`, 'bad');
        }
    }

    function renderLive() {
        const active = status?.active;
        const recording = Boolean(active);
        startBtn.disabled = recording;
        pauseBtn.disabled = !recording || active.state !== 'recording';
        resumeBtn.disabled = !recording || active.state !== 'paused';
        stopBtn.disabled = !recording;
        cancelBtn.disabled = !recording;
        amount.disabled = !['compositions', 'interval'].includes(scope.value);
        if (!active) {
            rows(liveRows, [['Estado', status ? 'sem gravação ativa' : 'carregando…']]);
            return;
        }
        const c = active.counters || {};
        const a = active.audio;
        rows(liveRows, [
            ['Estado', STATE_LABEL[active.state] ?? active.state, active.state === 'recording' ? 'ok' : 'warn'],
            ['Duração', fmtDuration(active.elapsed_seconds)],
            ['Escopo', active.scope?.kind],
            ['Composições', String(active.compositions?.length ?? 0)],
            ['Notas planejadas / tocadas', `${c.planned ?? 0} / ${c.dispatched ?? 0}`],
            ['Notas descartadas', String(c.dropped ?? 0), c.dropped ? 'warn' : undefined],
            ['Diário', fmtBytes(active.journal_bytes)],
            ['Áudio', a ? `${fmtDuration(a.seconds_written)} · ${fmtBytes(a.bytes_written)} · pico ${fmt(a.peak, 3)}` : 'não gravado'],
            ['Blocos de áudio perdidos', a ? String(a.dropped_blocks) : '—', a?.dropped_blocks ? 'bad' : undefined],
        ]);
    }

    function exportButtons(rec) {
        const id = rec.id;
        return el('div', { className: 'transport', attrs: { role: 'group', 'aria-label': `Exportar ${rec.title}` } }, [
            button('MIDI (tocado)', () => exportAs(id, 'midi', { mode: 'performance', midi_type: 1 }, 'MIDI'), { title: 'MIDI tipo 1 com o que foi efetivamente tocado' }),
            button('MIDI (planejado)', () => exportAs(id, 'midi', { mode: 'planned', midi_type: 1 }, 'MIDI planejado'), { title: 'todas as notas aceitas, inclusive as descartadas' }),
            button('MIDI tipo 0', () => exportAs(id, 'midi', { mode: 'performance', midi_type: 0 }, 'MIDI tipo 0')),
            button('MIDI por linha', () => exportAs(id, 'midi_lines', { mode: 'performance', midi_type: 1 }, 'MIDI por linha')),
            button('WAV offline (seco)', () => exportAs(id, 'wav', { variant: 'dry', format: 'pcm24', sample_rate: 48000 }, 'WAV seco'), { title: 'render FluidSynth isolado, sem efeitos' }),
            button('WAV offline (processado)', () => exportAs(id, 'wav', { variant: 'processed', format: 'pcm24', sample_rate: 48000 }, 'WAV processado'), { title: 'DSP offline com controles constantes: aproximação da cadeia ao vivo' }),
            button('Stems (secos)', () => exportAs(id, 'stems', { variant: 'dry', format: 'pcm24', sample_rate: 48000 }, 'stems')),
        ]);
    }

    function fileLinks(rec) {
        const files = [];
        if (rec.audio?.file) files.push({ file: rec.audio.file, label: `áudio ao vivo${rec.audio.salvaged ? ' (recuperado)' : ''}` });
        for (const exp of rec.exports || []) files.push({ file: exp.file, label: exp.file, warning: exp.warning || exp.stem_note || (exp.report?.approximations || []).join('; ') });
        return el('ul', { className: 'file-list' }, files.map((item) => el('li', {}, [
            el('span', { text: item.label }),
            item.file.endsWith('.wav') ? button('ouvir', () => {
                player.src = fileUrl(rec.id, item.file);
                setText(playerLabel, `${rec.title} · ${item.label}`);
                player.play().catch((error) => setText(playerLabel, `não foi possível tocar: ${error.message}`));
            }) : null,
            el('a', { text: 'baixar', attrs: { href: fileUrl(rec.id, item.file, true), download: '' } }),
            item.warning ? el('span', { className: 'muted', text: ` — ${item.warning}` }) : null,
        ])));
    }

    function renderList() {
        // Rebuild only when the data changed, and keep expanded items open, so a
        // periodic refresh never collapses what the user is working on.
        const signature = JSON.stringify(recordings);
        if (signature === listSignature) return;
        if (list.contains(document.activeElement) && document.activeElement.tagName === 'INPUT') return;
        listSignature = signature;
        list.replaceChildren(...recordings.map((rec) => {
            const nameInput = el('input', { attrs: { type: 'text', value: rec.title ?? rec.id, maxlength: 120, 'aria-label': `título de ${rec.id}` } });
            const rename = button('renomear', async () => {
                try {
                    await send(`/api/recordings/${encodeURIComponent(rec.id)}/title`, 'PUT', { title: nameInput.value });
                    feedback(out, 'título salvo', 'ok');
                    await loadAll();
                } catch (error) {
                    feedback(out, `não renomeado: ${error.message}`, 'bad');
                }
            });
            const remove = button('excluir', async () => {
                if (!window.confirm(`Excluir definitivamente "${rec.title}" e todos os seus arquivos?`)) return;
                try {
                    await send(`/api/recordings/${encodeURIComponent(rec.id)}/delete`, 'POST', { confirm: rec.id });
                    feedback(out, 'gravação excluída', 'ok');
                    await loadAll();
                } catch (error) {
                    feedback(out, `não excluída: ${error.message}`, 'bad');
                }
            }, { className: 'danger' });
            const c = rec.counters || {};
            const active = ['recording', 'paused', 'finalizing'].includes(rec.state);
            const item = el('details', { className: 'recording-item', attrs: { open: openIds.has(rec.id), 'data-id': rec.id } }, [
                el('summary', {}, [
                    el('strong', { text: rec.title ?? rec.id }),
                    el('span', { className: `tag ${rec.state === 'complete' ? 'ok' : 'warn'}`, text: STATE_LABEL[rec.state] ?? rec.state }),
                    el('span', { className: 'muted', text: ` ${rec.created_at ?? ''} · ${fmtDuration(rec.duration_seconds)}` }),
                ]),
                el('p', { className: 'muted', text: `notas: ${c.planned ?? '—'} planejadas, ${c.dispatched ?? '—'} tocadas, ${c.dropped ?? 0} descartadas · composições: ${(rec.compositions || []).length}` }),
                ...(rec.issues || []).map((issue) => el('p', { className: 'tone-warn', text: issue })),
                active ? el('p', { className: 'muted', text: 'gravação ativa: exporte após finalizar' }) : exportButtons(rec),
                fileLinks(rec),
                el('div', { className: 'transport' }, [nameInput, rename, active ? null : remove]),
            ]);
            item.addEventListener('toggle', () => (item.open ? openIds.add(rec.id) : openIds.delete(rec.id)));
            return item;
        }));
        if (!recordings.length) list.replaceChildren(el('p', { className: 'muted', text: 'nenhuma gravação ainda' }));
    }

    function renderJobs() {
        const visible = jobs.slice(-8).reverse();
        jobsBox.replaceChildren(...(visible.length ? visible.map((job) => el('div', { className: 'row' }, [
            el('span', { className: 'row-label', text: `${job.kind} · ${job.params?.mode ?? ''} ${job.params?.variant ?? ''}` }),
            el('span', { className: 'row-value', text: `${JOB_LABEL[job.state] ?? job.state} ${job.state === 'running' ? `${Math.round(job.progress * 100)}%` : ''}${job.error ? ` — ${job.error}` : ''}` }),
            ['queued', 'running'].includes(job.state) ? button('cancelar', async () => {
                await send(`/api/recording-jobs/${encodeURIComponent(job.id)}/cancel`, 'POST').catch(() => {});
                loadAll();
            }) : null,
        ])) : [el('p', { className: 'muted', text: 'nenhuma exportação recente' })]));
    }

    async function loadAll() {
        try {
            const [s, l, j] = await Promise.all([get('/api/recording'), get('/api/recordings', 8000), get('/api/recording-jobs')]);
            status = s;
            recordings = l.recordings;
            jobs = j.jobs;
            setText(listNote, `${recordings.length} gravação(ões) · ${l.free_mb} MiB livres no disco${s.recovered?.length ? ` · ${s.recovered.length} recuperada(s) após interrupção` : ''}`);
            renderLive();
            renderList();
            renderJobs();
        } catch (error) {
            feedback(out, error.status === 503 ? error.message : `gravações indisponíveis: ${error.message}`, 'bad');
            startBtn.disabled = true;
        }
    }

    scope.addEventListener('change', renderLive);

    function schedule() {
        clearTimeout(listTimer);
        if (root.hidden) return;
        const busy = status?.active || jobs.some((job) => ['queued', 'running'].includes(job.state));
        listTimer = setTimeout(async () => {
            if (!document.hidden && !root.hidden) await loadAll();
            schedule();
        }, busy ? 1000 : 5000);
    }

    return {
        root,
        title: 'Gravações',
        onShow() {
            loadAll().then(schedule);
        },
        update() {},
    };
}
