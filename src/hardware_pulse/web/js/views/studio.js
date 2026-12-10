import { send } from '../api.js';
import { button, card, el, feedback, fmt, rows, setText } from '../dom.js';
import { drawLines, drawPianoRoll, PALETTE, SeriesBuffer } from '../charts.js';
import { renderForm } from './overview.js';
import { createLibrary } from './library.js';

const FORMS = ['auto', 'binary', 'ternary', 'ternary_expanded', 'rondo', 'variations', 'arc', 'cyclic', 'progressive', 'free'];
const TICKS_PER_BEAT = 960;

const ROLE_COLORS = {};
function roleColor(role) {
    if (!ROLE_COLORS[role]) ROLE_COLORS[role] = PALETTE[Object.keys(ROLE_COLORS).length % PALETTE.length];
    return ROLE_COLORS[role];
}

export function createStudio({ refresh, getCatalog }) {
    const library = createLibrary({ refresh, getCatalog });
    let libraryRefreshed = 0;
    // ---- genre controls
    const genreMode = el('select', { attrs: { 'aria-label': 'Modo de gênero' } }, [
        el('option', { text: 'manual', attrs: { value: 'manual' } }),
        el('option', { text: 'automático', attrs: { value: 'auto' } }),
    ]);
    const genreSelect = el('select', { attrs: { 'aria-label': 'Gênero' } });
    const allowedBox = el('div', { className: 'chips', attrs: { role: 'group', 'aria-label': 'Gêneros permitidos no modo automático' } });
    const genreFeedback = el('p', { className: 'feedback', attrs: { 'aria-live': 'polite' } });
    const genreRows = el('div', { className: 'rows' });
    let genresReady = false;

    async function applyGenre() {
        const allowed = [...allowedBox.querySelectorAll('input:checked')].map((input) => input.value);
        const body = genreMode.value === 'manual'
            ? { mode: 'manual', genre: genreSelect.value }
            : { mode: 'auto', allowed };
        feedback(genreFeedback, 'enviando…');
        try {
            const result = await send('/api/genre', 'PUT', body);
            const transition = result.transition ? ` · transição ${result.transition.status ?? 'solicitada'}` : '';
            feedback(genreFeedback, `aceito pelo backend: modo ${result.mode}${transition} (aplica na próxima fronteira de frase)`, 'ok');
            refresh();
        } catch (error) {
            feedback(genreFeedback, `rejeitado: ${error.message}`, 'bad');
        }
    }

    async function cancelTransition() {
        feedback(genreFeedback, 'cancelando…');
        try {
            const result = await send('/api/genre/cancel', 'POST');
            feedback(genreFeedback, result.cancelled ? `transição cancelada; gênero mantido: ${result.genre ?? ''}` : `não cancelada: ${result.reason ?? 'sem transição cancelável'}`, result.cancelled ? 'ok' : 'warn');
            refresh();
        } catch (error) {
            feedback(genreFeedback, `falha: ${error.message}`, 'bad');
        }
    }

    // ---- long form
    const identityRows = el('div', { className: 'rows' });
    const formStrip = el('div', { className: 'form-strip' });
    const formLabel = el('p', { className: 'muted' });
    const tensionCanvas = el('canvas', { className: 'chart', attrs: { height: 110, 'aria-label': 'Tensão estrutural e local' } });
    const themeCanvas = el('canvas', { className: 'chart', attrs: { height: 110, 'aria-label': 'Tema principal: contorno relativo (altura inicial ilustrativa, não a nota tocada)' } });
    const themeInfo = el('p', { className: 'muted' });
    const transitions = el('ol', { className: 'log' });
    const lfFeedback = el('p', { className: 'feedback', attrs: { 'aria-live': 'polite' } });
    const newComposition = button('Nova composição', async () => {
        feedback(lfFeedback, 'solicitando…');
        try {
            const result = await send('/api/longform/new-composition', 'POST');
            feedback(lfFeedback, `aceito: nova composição a partir do passo ${result.applies_from_step ?? '—'}${result.retracted_unstarted_phrase ? ' (frase não iniciada retirada)' : ''}`, 'ok');
            refresh();
        } catch (error) {
            feedback(lfFeedback, `rejeitado: ${error.message}`, 'bad');
        }
    }, { className: 'primary' });

    const settingsForm = el('form', { className: 'settings-form', attrs: { 'aria-label': 'Configuração de longo prazo' } });
    const fields = {
        form: el('select', {}, FORMS.map((f) => el('option', { text: f, attrs: { value: f } }))),
        target_minutes: el('input', { attrs: { type: 'number', min: 1, max: 60, step: 0.5 } }),
        section_min_phrases: el('input', { attrs: { type: 'number', min: 1, max: 16 } }),
        section_max_phrases: el('input', { attrs: { type: 'number', min: 1, max: 16 } }),
        maximum_roles: el('input', { attrs: { type: 'number', min: 0, max: 9 } }),
        rest_bars: el('input', { attrs: { type: 'number', min: 0, max: 16 } }),
        seed: el('input', { attrs: { type: 'number', min: 0, step: 1 } }),
        allow_modulation: el('input', { attrs: { type: 'checkbox' } }),
        allow_meter_change: el('input', { attrs: { type: 'checkbox' } }),
        allow_genre_change: el('input', { attrs: { type: 'checkbox' } }),
        continuous: el('input', { attrs: { type: 'checkbox' } }),
        new_compositions: el('input', { attrs: { type: 'checkbox' } }),
    };
    const scopes = {};
    for (const [name, input] of Object.entries(fields)) {
        input.name = name;
        input.id = `lf-${name}`;
        scopes[name] = el('small', { className: 'muted' });
        settingsForm.append(el('label', { className: 'field', attrs: { for: input.id } }, [
            el('span', { text: name.replaceAll('_', ' ') }), input, scopes[name],
        ]));
    }
    const dirty = new Set();
    for (const [name, input] of Object.entries(fields)) input.addEventListener('change', () => dirty.add(name));
    settingsForm.append(el('button', { text: 'Aplicar alterações', className: 'primary', attrs: { type: 'submit' } }));
    settingsForm.addEventListener('submit', async (event) => {
        event.preventDefault();
        if (!dirty.size) {
            feedback(lfFeedback, 'nada alterado', 'warn');
            return;
        }
        const body = {};
        for (const name of dirty) {
            const input = fields[name];
            body[name] = input.type === 'checkbox' ? input.checked
                : input.tagName === 'SELECT' ? input.value : Number(input.value);
        }
        feedback(lfFeedback, 'enviando…');
        try {
            const result = await send('/api/longform/settings', 'PUT', body);
            dirty.clear();
            const when = Object.entries(result.applies_from || {}).map(([k, v]) => `${k}: ${v}`).join(' · ');
            feedback(lfFeedback, `aplicado (não persistente) — ${when}`, 'ok');
            loadSettings(result.settings);
        } catch (error) {
            feedback(lfFeedback, `rejeitado: ${error.message}`, 'bad');
        }
    });

    function loadSettings(settings) {
        if (!settings) return;
        const scopeMap = settings.scopes;
        for (const [name, input] of Object.entries(fields)) {
            if (dirty.has(name) || !(name in settings)) continue;
            if (input.type === 'checkbox') input.checked = Boolean(settings[name]);
            else input.value = settings[name];
            if (scopeMap?.[name]) setText(scopes[name], `aplica: ${scopeMap[name]}`);
        }
    }

    // ---- events
    const rollCanvas = el('canvas', { className: 'chart tall', attrs: { height: 220, 'aria-label': 'Eventos MIDI: entregues ao scheduler (cheios) e planejados (contorno)' } });
    const rollLegend = el('div', { className: 'legend' });
    const eventRows = el('div', { className: 'event-table', attrs: { role: 'table', 'aria-label': 'Últimos eventos despachados' } });
    const eventInfo = el('p', { className: 'muted' });

    const lfCard = card('Composição de longo prazo', { subtitle: 'identidade, forma e progresso' }, [
        identityRows, formStrip, formLabel, el('div', { className: 'actions' }, [newComposition]),
    ]);
    const root = el('div', { className: 'grid' }, [
        ...library.cards,
        card('Gênero', { subtitle: 'troca na próxima fronteira de frase' }, [
            genreRows,
            el('div', { className: 'toolbar' }, [genreMode, genreSelect, button('Aplicar', applyGenre, { className: 'primary' }), button('Cancelar transição', cancelTransition)]),
            el('p', { className: 'muted', text: 'Gêneros permitidos no modo automático:' }), allowedBox, genreFeedback,
        ]),
        lfCard,
        card('Tensão', { subtitle: 'estrutural (azul) e local (roxo) por frase' }, [tensionCanvas]),
        card('Tema principal', { subtitle: 'contorno relativo · eixo vertical não é a altura tocada' }, [themeCanvas, themeInfo]),
        card('Eventos MIDI', { subtitle: 'contorno = planejado pelo compositor · cheio = entregue ao scheduler (não confirma renderização; ver Áudio)' }, [rollCanvas, rollLegend, eventInfo, eventRows]),
        card('Configuração de longo prazo', { subtitle: 'temporária; cada campo informa quando passa a valer' }, [settingsForm, lfFeedback]),
        card('Transições recentes', {}, [transitions]),
    ]);

    function ensureGenres(stats) {
        if (genresReady) return;
        const catalog = getCatalog();
        const names = catalog ? Object.keys(catalog.genre_roles) : stats?.genre?.allowed;
        if (!names?.length) return;
        genresReady = true;
        genreSelect.replaceChildren(...names.map((name) => el('option', { text: name, attrs: { value: name } })));
        allowedBox.replaceChildren(...names.map((name) => el('label', { className: 'chip' }, [
            el('input', { attrs: { type: 'checkbox', value: name } }), el('span', { text: name }),
        ])));
        const allowed = new Set(stats?.genre?.allowed || []);
        allowedBox.querySelectorAll('input').forEach((input) => { input.checked = allowed.has(input.value); });
        if (stats?.genre?.mode) genreMode.value = stats.genre.mode;
        if (stats?.genre?.selected_genre) genreSelect.value = stats.genre.selected_genre;
    }

    function update(store) {
        if (Date.now() - libraryRefreshed > 5000) {
            libraryRefreshed = Date.now();
            library.load().then(() => library.refreshLibrary());
        }
        const stats = store.music;
        const genre = stats?.genre;
        const longform = stats?.longform;
        ensureGenres(stats);
        if (!genre) {
            rows(genreRows, [['Gêneros', 'desativados nesta configuração']]);
        } else {
            const phrase = genre.phrase || {};
            const transition = longform?.transition;
            rows(genreRows, [
                ['Modo / selecionado', `${genre.mode} · ${genre.selected_genre ?? '—'}`],
                ['Tocando', `${phrase.genre_label ?? '—'} · ${phrase.key ?? ''} · ${phrase.meter ?? ''} (${phrase.grouping ?? ''})`],
                ['Pulso', `${fmt(phrase.pulse_bpm, 0)} ${phrase.tempo_unit ?? ''} · semínima ${phrase.quarter_bpm ?? '—'} BPM${phrase.swing ? ` · swing ${phrase.swing}` : ''}`],
                ['Harmonia', `${phrase.chord?.symbol ?? '—'} (${phrase.chord?.roman ?? ''}) · cadência ${phrase.harmony?.cadence ?? '—'}`],
                ['Progressão', (phrase.progression || []).join(' → ') || '—'],
                ['Transição', transition ? `${transition.source ?? ''} → ${transition.target ?? ''} · ${transition.status ?? ''}` : 'nenhuma'],
            ]);
        }
        if (longform) {
            const id = longform.identity || {};
            rows(identityRows, [
                ['Composição', `${id.composition_id ?? '—'} · #${id.index ?? '—'} · seed ${id.seed ?? '—'}`],
                ['Estado', `${longform.state}${longform.in_rest ? ' (pausa)' : ''}`],
                ['Tonalidade', `${id.home_key ?? '—'} → atual ${id.current_key ?? '—'} (${id.mode ?? ''})`],
                ['Compasso', `${id.meter ?? '—'} · ${id.grouping ?? ''} · ${id.pulse_bpm ?? '—'} BPM`],
                ['Seção atual', `${longform.section?.label ?? '—'} · frase ${longform.section?.phrase ?? '—'}/${longform.section?.phrases ?? '—'}`],
                ['Objetivos', longform.section?.goals ? `${longform.section.goals.harmonic} · ${longform.section.goals.melodic}` : '—'],
                ['Novidade vs anterior', fmt(id.novelty_vs_previous, 2)],
                ['Composições', `${longform.compositions?.started ?? 0} iniciadas · ${longform.compositions?.completed ?? 0} concluídas`],
            ]);
            renderForm(formStrip, formLabel, longform);
            const structural = new SeriesBuffer(64);
            const local = new SeriesBuffer(64);
            const recent = longform.tension?.recent || [];
            const lastPhrase = recent.at(-1)?.phrase ?? 0;
            for (const item of recent) {
                structural.push(item.phrase - lastPhrase, item.structural);
                local.push(item.phrase - lastPhrase, item.local);
            }
            drawLines(tensionCanvas, [{ buffer: structural }, { buffer: local }], { max: 1, span: Math.max(4, recent.length) });
            drawTheme(id.main_theme);
            transitions.replaceChildren(...(longform.recent_transitions || []).slice(-8).reverse().map((t) => el('li', { text: describeTransition(t) })));
            if (!transitions.children.length) transitions.append(el('li', { className: 'muted', text: 'nenhuma transição registrada' }));
        } else {
            rows(identityRows, [['Longo prazo', 'desativado (PC_MUSIC_LONGFORM_ENABLED)']]);
        }
        if (store.settings?.longform_runtime) loadSettings(store.settings.longform_runtime);
        updateEvents(store.events);
    }

    function drawTheme(theme) {
        if (!theme?.onsets?.length) {
            setText(themeInfo, 'tema indisponível');
            return;
        }
        let pitch = 60;
        const notes = theme.onsets.map((onset, index) => {
            if (index > 0) pitch += theme.intervals[index - 1] ?? 0;
            const next = theme.onsets[index + 1] ?? onset + TICKS_PER_BEAT;
            return { pitch, start: onset / TICKS_PER_BEAT, duration: Math.max(0.1, (next - onset) / TICKS_PER_BEAT), color: '#a78bfa' };
        });
        const length = Math.max(4, Math.ceil(notes.at(-1).start + notes.at(-1).duration));
        drawPianoRoll(themeCanvas, notes, { beatsVisible: length });
        setText(themeInfo, `onsets (ticks) ${theme.onsets.join(', ')} · intervalos ${theme.intervals.join(', ')} (contorno relativo; altura inicial ilustrativa)`);
    }

    function updateEvents(events) {
        if (!events) return;
        const now = events.current_beat;
        const dispatched = events.events.map((e) => ({ pitch: e.pitch, start: e.start_beat, duration: e.duration_beats, color: roleColor(e.role) }));
        const planned = (events.planned || []).map((e) => ({ pitch: e.pitch, start: e.start_beat, duration: e.duration_beats, color: roleColor(e.role), outline: true }));
        const anchor = now ?? events.events.at(-1)?.start_beat ?? 0;
        drawPianoRoll(rollCanvas, [...dispatched, ...planned], { startBeat: anchor - 12, beatsVisible: 20, nowBeat: now });
        rollLegend.replaceChildren(...Object.entries(events.by_role).map(([role, count]) => el('span', { className: 'legend-item' }, [
            el('span', { className: 'swatch', attrs: { style: `background:${roleColor(role)}` } }), el('span', { text: `${role} (${count})` }),
        ])));
        setText(eventInfo, `${events.total_dispatched} despachados no total · buffer ${events.events.length}/${events.capacity} · ${planned.length} planejados visíveis · ${events.planned_semantics}`);
        const latest = events.events.slice(-14).reverse();
        eventRows.replaceChildren(
            el('div', { className: 'event-row head', attrs: { role: 'row' } }, ['seq', 'papel', 'canal', 'nota', 'vel', 'início', 'dur', 'artic.'].map((h) => el('span', { text: h, attrs: { role: 'columnheader' } }))),
            ...latest.map((e) => el('div', { className: 'event-row', attrs: { role: 'row' } }, [
                e.sequence, e.role, e.channel, e.pitch, e.velocity, fmt(e.start_beat, 2), fmt(e.duration_beats, 2), e.articulation ?? '—',
            ].map((v) => el('span', { text: v, attrs: { role: 'cell' } })))),
        );
    }

    return { root, update, title: 'Estúdio de composição', onShow: () => library.load() };
}

// One readable line per genre transition (the raw record stays in /api/stats).
function describeTransition(t) {
    const total = t.compatibility && typeof t.compatibility.total === 'number'
        ? ` · compatibilidade ${t.compatibility.total.toFixed(2)}` : '';
    const phrase = t.confirmed_phrase ?? t.effective_phrase ?? t.boundary_phrase;
    const at = phrase != null ? ` · frase ${phrase}` : '';
    const last = (t.history || []).at(-1);
    return `${t.source ?? '?'} → ${t.target ?? '?'} · ${t.status ?? ''}${at}${total}${last ? ` — ${last}` : ''}`;
}
