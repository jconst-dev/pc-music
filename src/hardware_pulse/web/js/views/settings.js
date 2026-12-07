import { card, el, setText } from '../dom.js';

export const POLL_DEFAULTS = { state: 1000, music: 1500, telemetry: 2000, history: 5000, mixer: 1000, events: 500, scope: 250, performance: 2000, diagnostics: 2000 };
const STORAGE_KEY = 'hardware-pulse.dashboard.polling';
const LIMITS = [100, 60000];

export function loadPolling() {
    try {
        const raw = JSON.parse(window.localStorage.getItem(STORAGE_KEY) || '{}');
        const result = { ...POLL_DEFAULTS };
        for (const [key, value] of Object.entries(raw)) {
            if (key in POLL_DEFAULTS && Number.isFinite(value)) result[key] = Math.min(LIMITS[1], Math.max(LIMITS[0], value));
        }
        return result;
    } catch {
        return { ...POLL_DEFAULTS };
    }
}

export function createSettings({ applyPolling }) {
    const categories = el('div', { className: 'settings-categories' });
    const note = el('p', { className: 'muted' });
    const pollForm = el('form', { className: 'settings-form', attrs: { 'aria-label': 'Intervalos de atualização do painel' } });
    const pollFeedback = el('p', { className: 'feedback', attrs: { 'aria-live': 'polite' } });
    const current = loadPolling();
    const inputs = {};
    for (const [key, value] of Object.entries(current)) {
        const input = el('input', { attrs: { type: 'number', min: LIMITS[0], max: LIMITS[1], step: 50, id: `poll-${key}`, value } });
        inputs[key] = input;
        pollForm.append(el('label', { className: 'field', attrs: { for: input.id } }, [el('span', { text: `${key} (ms)` }), input]));
    }
    pollForm.append(el('button', { text: 'Salvar no navegador', className: 'primary', attrs: { type: 'submit' } }));
    pollForm.addEventListener('submit', (event) => {
        event.preventDefault();
        const values = {};
        for (const [key, input] of Object.entries(inputs)) {
            const number = Number(input.value);
            values[key] = Number.isFinite(number) ? Math.min(LIMITS[1], Math.max(LIMITS[0], number)) : POLL_DEFAULTS[key];
            input.value = values[key];
        }
        window.localStorage.setItem(STORAGE_KEY, JSON.stringify(values));
        applyPolling(values);
        pollFeedback.textContent = 'intervalos aplicados e salvos neste navegador (localStorage)';
    });
    let rendered = false;

    const root = el('div', { className: 'grid' }, [
        card('Configuração do servidor', { subtitle: 'somente leitura · alterações via ambiente + reinício' }, [note, categories]),
        card('Atualização do painel', { subtitle: 'por categoria, local ao navegador' }, [pollForm, pollFeedback]),
    ]);

    function update(store) {
        const settings = store.settings;
        if (!settings || rendered) return;
        rendered = true;
        setText(note, settings.persistence);
        categories.replaceChildren(...Object.entries(settings.categories).map(([name, items]) => el('details', { attrs: { open: true } }, [
            el('summary', { text: name }),
            el('div', { className: 'setting-table', attrs: { role: 'table', 'aria-label': `Configuração: ${name}` } }, items.map((item) => el('div', { className: 'setting-row', attrs: { role: 'row' } }, [
                el('span', { className: 'metric-name', text: item.name, attrs: { role: 'cell' } }),
                el('span', { text: Array.isArray(item.value) ? item.value.join(', ') : String(item.value ?? '—'), attrs: { role: 'cell' } }),
                el('span', { className: 'muted', text: item.env ?? '', attrs: { role: 'cell' } }),
                el('span', { className: item.restart_required ? 'tag warn' : 'tag ok', text: item.restart_required ? 'requer reinício' : (item.runtime_control ?? 'em execução'), attrs: { role: 'cell' } }),
            ]))),
        ])));
    }

    return { root, update, title: 'Configurações' };
}
