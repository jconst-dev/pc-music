import { get, send } from '../api.js';
import { button, card, el, feedback, rows } from '../dom.js';

const ROLES = ['melody', 'harmony', 'bass', 'counter', 'pad', 'drums'];
const ROLE_LABEL = {
    melody: 'Melodia', harmony: 'Harmonia', bass: 'Baixo', counter: 'Contracanto', pad: 'Pad', drums: 'Bateria',
};
const MODE_LABEL = { auto: 'Automática (o gênero escolhe)', custom: 'Personalizada', solo: 'Solo (um instrumento)' };

function instrumentSelect(instruments, label, value) {
    const groups = new Map();
    for (const item of instruments) {
        if (!groups.has(item.family)) groups.set(item.family, []);
        groups.get(item.family).push(item);
    }
    const select = el('select', { attrs: { 'aria-label': label } }, [...groups].map(([family, items]) => el('optgroup', { attrs: { label: family } },
        items.map((item) => el('option', { text: `${item.program} · ${item.name}`, attrs: { value: item.program } })))));
    if (value !== undefined && value !== null) select.value = String(value);
    return select;
}

/** Instrumentation, themes and playlists of the Composition Studio. */
export function createLibrary({ refresh, getCatalog }) {
    let instruments = [];
    let loaded = false;
    let state = null;

    // ---- instrumentation
    const mode = el('select', { attrs: { 'aria-label': 'Modo de instrumentação' } },
        Object.entries(MODE_LABEL).map(([value, text]) => el('option', { text, attrs: { value } })));
    const customBox = el('div', { className: 'role-grid', attrs: { role: 'group', 'aria-label': 'Instrumentos por papel' } });
    const soloBox = el('div', { className: 'toolbar' });
    const insInfo = el('div', { className: 'rows' });
    const insFeedback = el('p', { className: 'feedback', attrs: { 'aria-live': 'polite' } });
    const customInputs = {};
    let soloSelect = null;

    function buildInstrumentControls() {
        customBox.replaceChildren(...ROLES.map((role) => {
            const check = el('input', { attrs: { type: 'checkbox', id: `ins-${role}`, value: role } });
            const select = role === 'drums' ? null : instrumentSelect(instruments, `Instrumento: ${ROLE_LABEL[role]}`);
            customInputs[role] = { check, select };
            return el('div', { className: 'role-row' }, [
                el('label', { attrs: { for: `ins-${role}` } }, [check, el('span', { text: ` ${ROLE_LABEL[role]}` })]),
                select ?? el('span', { className: 'muted', text: 'kit GM' }),
            ]);
        }));
        soloSelect = instrumentSelect(instruments, 'Instrumento solo', 0);
        soloBox.replaceChildren(el('span', { text: 'Instrumento:' }), soloSelect);
    }

    function currentInstrumentation() {
        if (mode.value === 'solo') return { mode: 'solo', program: Number(soloSelect.value) };
        if (mode.value === 'custom') {
            const roles = {};
            for (const [role, { check, select }] of Object.entries(customInputs)) {
                if (check.checked) roles[role] = select ? Number(select.value) : null;
            }
            return { mode: 'custom', roles };
        }
        return { mode: 'auto' };
    }

    function showMode() {
        customBox.hidden = mode.value !== 'custom';
        soloBox.hidden = mode.value !== 'solo';
    }
    mode.addEventListener('change', showMode);

    async function applyInstrumentation() {
        feedback(insFeedback, 'enviando…');
        try {
            const result = await send('/api/instrumentation', 'PUT', currentInstrumentation());
            feedback(insFeedback, `aplicada a partir da próxima frase (${MODE_LABEL[result.mode]})`, 'ok');
            refreshLibrary();
        } catch (error) {
            feedback(insFeedback, `rejeitada: ${error.message}`, 'bad');
        }
    }

    // ---- themes
    const themeName = el('input', { attrs: { type: 'text', maxlength: 60, 'aria-label': 'Nome do tema', placeholder: 'Nome do tema' } });
    const themeGenre = el('select', { attrs: { 'aria-label': 'Gênero do tema' } });
    const themeList = el('ul', { className: 'item-list' });
    const themeFeedback = el('p', { className: 'feedback', attrs: { 'aria-live': 'polite' } });

    async function saveTheme() {
        feedback(themeFeedback, 'salvando…');
        try {
            const theme = await send('/api/studio/themes', 'POST', {
                name: themeName.value, genre: themeGenre.value, instrumentation: currentInstrumentation(),
            });
            themeName.value = '';
            feedback(themeFeedback, `tema “${theme.name}” salvo`, 'ok');
            refreshLibrary();
        } catch (error) {
            feedback(themeFeedback, `não salvo: ${error.message}`, 'bad');
        }
    }

    async function themeAction(theme, action) {
        try {
            if (action === 'apply') {
                await send(`/api/studio/themes/${theme.id}/apply`, 'POST');
                feedback(themeFeedback, `tema “${theme.name}” aplicado: ${theme.genre}`, 'ok');
                refresh();
            } else if (window.confirm(`Excluir o tema “${theme.name}”?`)) {
                await send(`/api/studio/themes/${theme.id}`, 'DELETE');
                feedback(themeFeedback, `tema “${theme.name}” excluído`, 'ok');
            }
            refreshLibrary();
        } catch (error) {
            feedback(themeFeedback, `falha: ${error.message}`, 'bad');
        }
    }

    // ---- playlists
    const plName = el('input', { attrs: { type: 'text', maxlength: 60, 'aria-label': 'Nome da playlist', placeholder: 'Nome da playlist' } });
    const plLoop = el('input', { attrs: { type: 'checkbox', id: 'pl-loop' } });
    const plItems = el('div', { className: 'role-grid', attrs: { role: 'group', 'aria-label': 'Temas da playlist e composições por tema' } });
    const plList = el('ul', { className: 'item-list' });
    const queueRows = el('div', { className: 'rows' });
    const plFeedback = el('p', { className: 'feedback', attrs: { 'aria-live': 'polite' } });

    async function savePlaylist() {
        const items = [...plItems.querySelectorAll('.role-row')]
            .filter((row) => row.querySelector('input[type=checkbox]').checked)
            .map((row) => ({ theme: row.dataset.theme, compositions: Number(row.querySelector('input[type=number]').value) }));
        feedback(plFeedback, 'salvando…');
        try {
            const playlist = await send('/api/studio/playlists', 'POST', { name: plName.value, items, loop: plLoop.checked });
            plName.value = '';
            feedback(plFeedback, `playlist “${playlist.name}” salva (${playlist.items.length} temas)`, 'ok');
            refreshLibrary();
        } catch (error) {
            feedback(plFeedback, `não salva: ${error.message}`, 'bad');
        }
    }

    async function queue(path, body, message) {
        try {
            await send(path, 'POST', body);
            feedback(plFeedback, message, 'ok');
            refresh();
            refreshLibrary();
        } catch (error) {
            feedback(plFeedback, `falha: ${error.message}`, 'bad');
        }
    }

    async function deletePlaylist(playlist) {
        if (!window.confirm(`Excluir a playlist “${playlist.name}”?`)) return;
        try {
            await send(`/api/studio/playlists/${playlist.id}`, 'DELETE');
            feedback(plFeedback, `playlist “${playlist.name}” excluída`, 'ok');
            refreshLibrary();
        } catch (error) {
            feedback(plFeedback, `falha: ${error.message}`, 'bad');
        }
    }

    const cards = [
        card('Instrumentação', { subtitle: 'automática, personalizada ou solo · vale a partir da próxima frase' }, [
            insInfo,
            el('div', { className: 'toolbar' }, [mode, button('Aplicar', applyInstrumentation, { className: 'primary' })]),
            customBox, soloBox, insFeedback,
        ]),
        card('Temas', { subtitle: 'gênero + instrumentação atual do formulário acima' }, [
            el('div', { className: 'toolbar' }, [themeName, themeGenre, button('Salvar tema', saveTheme, { className: 'primary' })]),
            themeList, themeFeedback,
        ]),
        card('Playlists e fila', { subtitle: 'cada tema toca o número de composições indicado' }, [
            queueRows,
            el('div', { className: 'toolbar' }, [
                button('Próximo tema', () => queue('/api/studio/queue/next', undefined, 'avançou para o próximo tema')),
                button('Parar fila', () => queue('/api/studio/queue/stop', undefined, 'fila parada; o tema atual continua')),
            ]),
            plList,
            el('p', { className: 'muted', text: 'Nova playlist — marque os temas e as composições de cada um:' }),
            plItems,
            el('div', { className: 'toolbar' }, [
                plName,
                el('label', { attrs: { for: 'pl-loop' } }, [plLoop, el('span', { text: ' repetir' })]),
                button('Salvar playlist', savePlaylist, { className: 'primary' }),
            ]),
            plFeedback,
        ]),
    ];

    async function refreshLibrary() {
        try {
            const [studio, instrumentation] = await Promise.all([get('/api/studio'), get('/api/instrumentation')]);
            state = { studio, instrumentation, error: null };
        } catch (error) {
            state = { error: error.message };
        }
        render();
    }

    async function load() {
        if (loaded) return;
        loaded = true;
        try {
            instruments = (await get('/api/instruments')).instruments;
        } catch (error) {
            state = { error: error.message };
            render();
            return;
        }
        buildInstrumentControls();
        showMode();
        await refreshLibrary();
    }

    function render() {
        const catalog = getCatalog();
        if (catalog && !themeGenre.options.length) {
            themeGenre.replaceChildren(...Object.keys(catalog.genre_roles).map((name) => el('option', { text: name, attrs: { value: name } })));
        }
        if (!state) return;
        if (state.error) {
            rows(insInfo, [['Studio', `indisponível: ${state.error}`]]);
            for (const node of cards) node.querySelectorAll('button, input, select').forEach((c) => { c.disabled = true; });
            return;
        }
        const { studio, instrumentation } = state;
        rows(insInfo, [
            ['Modo atual', MODE_LABEL[instrumentation.mode] ?? instrumentation.mode],
            ['Papéis ativos', (instrumentation.active_roles || []).map((r) => ROLE_LABEL[r] ?? r).join(', ') || '—'],
            ['Instrumento solo', instrumentation.instrument ?? '—'],
        ]);
        const themes = studio.themes;
        const byId = Object.fromEntries(themes.map((t) => [t.id, t]));
        themeList.replaceChildren(...themes.map((theme) => el('li', { className: theme.id === studio.active_theme ? 'active' : '' }, [
            el('span', { text: `${theme.name} · ${theme.genre} · ${theme.instrumentation.mode}` }),
            button('Aplicar', () => themeAction(theme, 'apply')),
            button('Excluir', () => themeAction(theme, 'delete')),
        ])));
        if (!themes.length) themeList.append(el('li', { className: 'muted', text: 'nenhum tema salvo' }));
        const known = new Set([...plItems.children].map((row) => row.dataset.theme));
        if (themes.length !== known.size || themes.some((t) => !known.has(t.id))) {
            plItems.replaceChildren(...themes.map((theme) => {
                const row = el('div', { className: 'role-row' }, [
                    el('label', {}, [el('input', { attrs: { type: 'checkbox' } }), el('span', { text: ` ${theme.name}` })]),
                    el('input', { attrs: { type: 'number', min: 1, max: 20, value: 1, 'aria-label': `Composições de ${theme.name}` } }),
                ]);
                row.dataset.theme = theme.id;
                return row;
            }));
        }
        plList.replaceChildren(...studio.playlists.map((playlist) => el('li', {}, [
            el('span', { text: `${playlist.name} · ${playlist.items.map((i) => `${byId[i.theme]?.name ?? '?'}×${i.compositions}`).join(' → ')}${playlist.loop ? ' · repete' : ''}` }),
            button('Tocar', () => queue(`/api/studio/playlists/${playlist.id}/play`, {}, `playlist “${playlist.name}” iniciada`)),
            button('Excluir', () => deletePlaylist(playlist)),
        ])));
        if (!studio.playlists.length) plList.append(el('li', { className: 'muted', text: 'nenhuma playlist salva' }));
        const q = studio.queue;
        rows(queueRows, q ? [
            ['Fila', `${q.name} · tema ${q.position + 1}/${q.length}${q.loop ? ' · repete' : ''}`],
            ['Tema atual', `${byId[q.item.theme]?.name ?? '—'} · ${q.compositions_played ?? '—'}/${q.item.compositions} composições`],
            ['Avanço', studio.auto_advance ? 'automático ao concluir as composições' : 'manual (composição de longo prazo desativada)'],
        ] : [['Fila', 'parada'], ['Tema ativo', byId[studio.active_theme]?.name ?? 'nenhum']]);
    }

    return { cards, load, refreshLibrary };
}
