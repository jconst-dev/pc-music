import { badge, card, el, fmt, fmtBytes, fmtRate, setText } from '../dom.js';
import { drawLines, SeriesBuffer } from '../charts.js';

// Real metric names (Phase 2/7 sampler). Device-scoped series use name@device.
const GROUPS = [
    ['CPU', 'cpu.'],
    ['Memória', 'memory.'],
    ['GPU', 'gpu.'],
    ['Armazenamento', 'storage.'],
    ['Rede', 'network.'],
    ['Sensores', 'sensor.'],
    ['Bateria', 'battery.'],
    ['Pressão (PSI)', 'linux.pressure.'],
    ['Processo', 'process.'],
    ['Contadores perf', 'perf.'],
    ['Coletores', 'sampler.'],
];

export const HISTORY_CHARTS = [
    { id: 'cpu', title: 'CPU total', metrics: ['cpu.utilization.total_percent'], max: 100, unit: '%' },
    { id: 'memory', title: 'Memória usada', metrics: ['memory.used_percent'], max: 100, unit: '%' },
    { id: 'pressure', title: 'Pressão PSI (some avg10)', metrics: ['linux.pressure.cpu.some.avg10_percent', 'linux.pressure.memory.some.avg10_percent', 'linux.pressure.io.some.avg10_percent'], unit: '%' },
    { id: 'network', title: 'Rede agregada (bytes/s)', metrics: ['network.aggregate.bytes_received_rate', 'network.aggregate.bytes_sent_rate'] },
    { id: 'gpu', title: 'GPU', metrics: ['gpu.utilization_percent'], max: 100, unit: '%' },
];

function formatSample(sample) {
    if (sample.status !== 'AVAILABLE') return null;
    const { value, unit } = sample;
    if (value === null || value === undefined) return 'sem valor';
    if (typeof value !== 'number') return String(value);
    if (unit === 'bytes') return fmtBytes(value);
    if (unit === 'bytes_per_second') return fmtRate(value);
    if (unit === 'percent') return fmt(value, 1, '%');
    return `${fmt(value, Math.abs(value) < 10 ? 3 : 1)}${unit ? ` ${unit}` : ''}`;
}

export function createHardware({ requestHistory }) {
    const summary = el('div', { className: 'rows' });
    const filter = el('input', { attrs: { type: 'search', placeholder: 'filtrar métricas (nome, dispositivo, status)', 'aria-label': 'Filtrar métricas' } });
    const statusFilter = el('select', { attrs: { 'aria-label': 'Filtrar por status' } }, [
        el('option', { text: 'todos os status', attrs: { value: '' } }),
        ...['AVAILABLE', 'WARMING_UP', 'STALE', 'UNAVAILABLE', 'UNSUPPORTED', 'PERMISSION_DENIED', 'ERROR']
            .map((s) => el('option', { text: s, attrs: { value: s } })),
    ]);
    const groups = el('div', { className: 'metric-groups' });
    const charts = new Map();
    const chartCards = HISTORY_CHARTS.map((spec) => {
        const canvas = el('canvas', { className: 'chart', attrs: { height: 140, 'aria-label': spec.title } });
        const legend = el('div', { className: 'legend' });
        charts.set(spec.id, { spec, canvas, legend });
        return card(spec.title, { subtitle: 'histórico real · lacunas não interpoladas' }, [canvas, legend]);
    });
    const historyInfo = el('p', { className: 'muted' });
    let lastTelemetryId = null;
    let filterText = '';
    const openGroups = new Map();
    filter.addEventListener('input', () => { filterText = filter.value.trim().toLowerCase(); lastTelemetryId = null; });
    statusFilter.addEventListener('change', () => { lastTelemetryId = null; });

    const root = el('div', { className: 'grid' }, [
        card('Coleta', {}, [summary, historyInfo]),
        ...chartCards,
        card('Todas as métricas', { subtitle: 'agrupadas por subsistema' }, [
            el('div', { className: 'toolbar' }, [filter, statusFilter]), groups,
        ]),
    ]);
    root.classList.add('wide-last');

    function updateCharts(history) {
        if (!history) return;
        setText(historyInfo, `histórico: ${history.history_length} snapshots · passo ${history.stride} · janela ${fmt(history.span_seconds, 0)} s`);
        for (const { spec, canvas, legend } of charts.values()) {
            const series = spec.metrics.map((name, index) => {
                const data = history.series[name];
                const buffer = new SeriesBuffer(600);
                buffer.replace(data?.points || []);
                const last = data?.points?.at(-1);
                return { label: name, buffer, status: last?.s, unit: data?.unit, index };
            });
            drawLines(canvas, series, { max: spec.max, unit: spec.unit || '', span: history.span_seconds || 60 });
            legend.replaceChildren(...series.map((s) => el('span', { className: `legend-item series-${s.index}` }, [
                el('span', { className: 'swatch' }), el('span', { text: s.label }), badge(s.status || 'MISSING'),
            ])));
        }
    }

    function update(store) {
        const telemetry = store.telemetry;
        if (store.history) updateCharts(store.history);
        if (!telemetry || telemetry.snapshot_id === lastTelemetryId) return;
        lastTelemetryId = telemetry.snapshot_id;
        const counts = {};
        for (const sample of telemetry.metrics) counts[sample.status] = (counts[sample.status] || 0) + 1;
        const env = telemetry.environment || {};
        summary.replaceChildren(...[
            ['Snapshot', `#${telemetry.snapshot_id} · idade ${fmt(telemetry.age_seconds, 2)} s`],
            ['Ambiente', `${env.scope ?? '—'} · ${env.platform ?? env.system ?? ''}`],
            ['Métricas', `${telemetry.metrics.length} · ${Object.entries(counts).map(([k, v]) => `${k} ${v}`).join(' · ')}`],
        ].map(([label, value]) => el('div', { className: 'row' }, [
            el('span', { className: 'row-label', text: label }), el('span', { className: 'row-value', text: value }),
        ])));

        const wanted = statusFilter.value;
        const blocks = [];
        for (const [title, prefix] of GROUPS) {
            const samples = telemetry.metrics.filter((s) => s.name.startsWith(prefix)
                && (!wanted || s.status === wanted)
                && (!filterText || `${s.name} ${s.device_id || ''} ${s.status}`.toLowerCase().includes(filterText)));
            if (!samples.length) continue;
            const shown = samples.slice(0, 120);
            const list = el('div', { className: 'metric-list' }, shown.map((sample) => {
                const value = formatSample(sample);
                return el('div', { className: 'metric-row', title: sample.message || sample.source || '' }, [
                    el('span', { className: 'metric-name', text: sample.device_id ? `${sample.name} [${sample.device_id}]` : sample.name }),
                    el('span', { className: 'metric-value', text: value ?? '' }),
                    badge(sample.status),
                ]);
            }));
            const isOpen = openGroups.has(title) ? openGroups.get(title) : ['CPU', 'Memória', 'GPU'].includes(title);
            const details = el('details', { attrs: { open: isOpen || Boolean(filterText) } }, [
                el('summary', { text: `${title} (${samples.length}${samples.length > shown.length ? `, mostrando ${shown.length}` : ''})` }),
                list,
            ]);
            details.addEventListener('toggle', () => openGroups.set(title, details.open));
            blocks.push(details);
        }
        groups.replaceChildren(...(blocks.length ? blocks : [el('p', { className: 'muted', text: 'nenhuma métrica corresponde ao filtro' })]));
    }

    return { root, update, title: 'Monitor de hardware', onShow: requestHistory };
}
