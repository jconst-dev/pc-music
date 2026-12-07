// Safe DOM helpers: text is always assigned through textContent; nothing
// coming from the server is parsed as HTML.

export function el(tag, { className, text, attrs, title } = {}, children = []) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    if (title) node.title = String(title);
    if (attrs) {
        for (const [key, value] of Object.entries(attrs)) {
            if (value === false || value === null || value === undefined) continue;
            node.setAttribute(key, value === true ? '' : String(value));
        }
    }
    for (const child of children) if (child) node.append(child);
    return node;
}

export function setText(node, value) {
    const text = value === null || value === undefined ? '—' : String(value);
    if (node && node.textContent !== text) node.textContent = text;
}

export function byId(id) {
    return document.getElementById(id);
}

/** Two-column definition rows; values are text only. */
export function rows(container, entries) {
    const items = entries.map(([label, value, tone]) => el('div', { className: 'row' }, [
        el('span', { className: 'row-label', text: label }),
        el('span', { className: `row-value${tone ? ` tone-${tone}` : ''}`, text: value ?? '—' }),
    ]));
    container.replaceChildren(...items);
}

export function badge(status) {
    const value = status || 'UNKNOWN';
    return el('span', { className: `badge status-${String(value).toLowerCase()}`, text: value });
}

export function fmt(value, digits = 1, unit = '') {
    if (value === null || value === undefined || Number.isNaN(value)) return '—';
    if (typeof value !== 'number') return String(value);
    return `${value.toFixed(digits)}${unit}`;
}

export function fmtBytes(value) {
    if (typeof value !== 'number') return '—';
    const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB'];
    let index = 0;
    let scaled = value;
    while (Math.abs(scaled) >= 1024 && index < units.length - 1) {
        scaled /= 1024;
        index += 1;
    }
    return `${scaled.toFixed(index ? 1 : 0)} ${units[index]}`;
}

export function fmtRate(value) {
    return typeof value === 'number' ? `${fmtBytes(value)}/s` : '—';
}

export function pct(value, digits = 0) {
    return typeof value === 'number' ? `${(value * 100).toFixed(digits)}%` : '—';
}

/** Value of a metric sample, or a status word; never a fake zero. */
export function sampleText(sample, formatter = (v) => fmt(v)) {
    if (!sample) return 'sem amostra';
    if (sample.status !== 'AVAILABLE') return sample.status;
    if (sample.value === null || sample.value === undefined) return 'sem valor';
    return formatter(sample.value);
}

export function metricIndex(snapshot) {
    const index = new Map();
    for (const sample of snapshot?.metrics || []) {
        index.set(`${sample.name}\u0000${sample.device_id || ''}`, sample);
    }
    return index;
}

export function metric(index, name, device = '') {
    return index.get(`${name}\u0000${device || ''}`);
}

export function metricsByName(snapshot, name) {
    return (snapshot?.metrics || []).filter((sample) => sample.name === name);
}

export function button(label, onClick, { className = '', title, pressed } = {}) {
    const node = el('button', { className, text: label, title, attrs: { type: 'button' } });
    if (pressed !== undefined) node.setAttribute('aria-pressed', String(Boolean(pressed)));
    node.addEventListener('click', onClick);
    return node;
}

export function card(title, { id, subtitle } = {}, children = []) {
    const header = el('header', { className: 'card-header' }, [
        el('h3', { text: title }),
        subtitle ? el('span', { className: 'card-subtitle', text: subtitle }) : null,
    ]);
    const node = el('section', { className: 'card', attrs: { id } }, [header, ...children]);
    return node;
}

export function feedback(node, message, tone = 'info') {
    node.className = `feedback tone-${tone}`;
    node.textContent = message;
}
