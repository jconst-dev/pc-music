import { badge, card, el, fmt, rows } from '../dom.js';
import { renderDimensions } from './overview.js';

export function createMapping() {
    const bars = el('div', { className: 'dimension-bars' });
    const info = el('div', { className: 'rows' });
    const detail = el('div', { className: 'dimension-detail' });
    const consumption = el('div', { className: 'rows' });
    let lastId = null;

    const root = el('div', { className: 'grid' }, [
        card('12 dimensões musicais', { subtitle: 'derivadas da telemetria real; status explícito quando ausente' }, [bars]),
        card('Mapeamento', {}, [info]),
        card('Consumo pelo compositor', {}, [consumption]),
        card('Origem de cada dimensão', { subtitle: 'métricas, pesos e transformações' }, [detail]),
    ]);

    function update(store) {
        const stats = store.music;
        const mapping = stats?.musical_mapping;
        renderDimensions(bars, mapping?.dimensions);
        if (!mapping) {
            rows(info, [['Mapeamento', 'indisponível ou desativado']]);
            return;
        }
        rows(info, [
            ['Snapshot', `#${mapping.snapshot_id} · telemetria #${mapping.telemetry_snapshot_id} · idade ${fmt(mapping.age_seconds, 2)} s`],
            ['Escopo', mapping.environment_scope],
            ['Degradado', mapping.degraded ? 'sim' : 'não', mapping.degraded ? 'warn' : null],
            ['Amostras aceitas / duplicadas / rejeitadas (total)', `${mapping.accepted_samples_total} / ${mapping.duplicate_samples_total} / ${mapping.rejected_samples_total}`],
            ['Dimensões recalculadas / reutilizadas', `${mapping.dimensions_recalculated} / ${mapping.dimensions_reused}`],
            ['Processamento', `${fmt((mapping.processing_duration_seconds ?? 0) * 1000, 2)} ms`],
            ['Features / sinais (resumo)', `${mapping.features_count ?? '—'} / ${mapping.normalized_signals_count ?? '—'} · rejeições ${mapping.rejections_count ?? '—'}`],
        ]);
        const music = stats.music || {};
        const genre = stats.genre || {};
        rows(consumption, [
            ['Usadas (compositor)', (genre.dimensions_used || music.dimensions_used || []).join(', ') || 'nenhuma'],
            ['Fallbacks', (genre.fallback_reasons || music.fallback_reasons || []).map((item) => Array.isArray(item) ? item.join(': ') : String(item)).join(' · ') || 'nenhum'],
            ['Telemetria neutra', genre.telemetry_neutral === undefined ? '—' : genre.telemetry_neutral ? 'sim (sem dados confiáveis)' : 'não'],
        ]);
        if (mapping.snapshot_id === lastId) return;
        lastId = mapping.snapshot_id;
        detail.replaceChildren(...mapping.dimensions.map((dimension) => el('details', {}, [
            el('summary', {}, [
                el('span', { text: `${dimension.name} ` }), badge(dimension.status),
                el('span', { className: 'muted', text: ` conf. ${fmt(dimension.confidence, 2)} · ${dimension.consumed_by_composer ? 'consumida' : 'não consumida'}` }),
            ]),
            el('div', { className: 'contrib-list' }, (dimension.contributions || []).length
                ? dimension.contributions.map((c) => el('div', { className: 'contrib' }, [
                    el('span', { className: 'metric-name', text: `${c.metric_name}${c.device_id ? ` [${c.device_id}]` : ''}` }),
                    el('span', { text: `entrada ${fmt(c.input_value, 2)} ${c.input_unit ?? ''} → ${fmt(c.normalized_value, 3)}` }),
                    el('span', { className: 'muted', text: `peso ${fmt(c.effective_weight, 2)} · ${c.transformation ?? ''}` }),
                ]))
                : [el('p', { className: 'muted', text: dimension.message || 'sem contribuições disponíveis' })]),
        ])));
    }

    return { root, update, title: 'Mapeamento musical' };
}
