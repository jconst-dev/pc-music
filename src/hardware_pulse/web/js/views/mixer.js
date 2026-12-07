import { send } from '../api.js';
import { button, card, el, feedback, setText } from '../dom.js';

export function createMixer({ refresh, getCatalog }) {
    const strips = el('div', { className: 'strips' });
    const info = el('p', { className: 'muted' });
    const status = el('p', { className: 'feedback', attrs: { 'aria-live': 'polite' } });
    const stripNodes = new Map();

    // ---- catalog
    const search = el('input', { attrs: { type: 'search', placeholder: 'buscar instrumento', 'aria-label': 'Buscar instrumento' } });
    const family = el('select', { attrs: { 'aria-label': 'Família' } });
    const role = el('select', { attrs: { 'aria-label': 'Papel compatível' } });
    const kind = el('select', { attrs: { 'aria-label': 'Tipo' } }, [
        el('option', { text: 'melódico e percussão', attrs: { value: '' } }),
        el('option', { text: 'somente programas', attrs: { value: 'programs' } }),
        el('option', { text: 'somente percussão (canal 10)', attrs: { value: 'percussion' } }),
    ]);
    const list = el('div', { className: 'catalog-list', attrs: { role: 'list' } });
    const catalogInfo = el('p', { className: 'muted' });
    let catalogReady = false;
    for (const input of [search, family, role, kind]) input.addEventListener('input', renderCatalog);

    const root = el('div', { className: 'grid' }, [
        card('Mixer de linhas', { subtitle: 'ids estáveis line:<papel>' }, [
            info,
            el('div', { className: 'toolbar' }, [button('Limpar solo', () => solo(null))]),
            strips, status,
        ]),
        card('Catálogo General MIDI', { subtitle: '128 programas · 16 famílias · percussão' }, [
            el('div', { className: 'toolbar' }, [search, family, role, kind]), catalogInfo, list,
        ]),
    ]);
    root.classList.add('single-column');

    async function act(path, body, label) {
        feedback(status, `${label}…`);
        try {
            const result = await send(path, 'PUT', body);
            const changed = result.changed?.length ?? result.mute?.changed?.length;
            feedback(status, `${label}: confirmado pelo backend${changed !== undefined ? ` (${changed} canais alterados)` : ''}`, 'ok');
            refresh();
        } catch (error) {
            feedback(status, `${label}: ${error.message}`, 'bad');
        }
    }

    const solo = (line) => act('/api/mixer/solo', { line }, line ? `solo ${line}` : 'solo limpo');

    function makeStrip(line) {
        const name = el('strong', { className: 'strip-name' });
        const meta = el('span', { className: 'strip-meta' });
        const program = el('span', { className: 'strip-program' });
        const notes = el('span', { className: 'strip-notes' });
        const mute = button('M', () => act(`/api/mixer/lines/${encodeURIComponent(line.id)}`, { muted: mute.getAttribute('aria-pressed') !== 'true' }, `mute ${line.id}`), { className: 'toggle mute', title: 'Mute (canal MIDI)', pressed: false });
        const soloButton = button('S', () => solo(soloButton.getAttribute('aria-pressed') === 'true' ? null : line.id), { className: 'toggle solo', title: 'Solo', pressed: false });
        const volume = el('input', { attrs: { type: 'range', min: 0, max: 127, 'aria-label': `Volume MIDI (CC7) de ${line.role}` } });
        const pan = el('input', { attrs: { type: 'range', min: 0, max: 127, 'aria-label': `Pan MIDI (CC10) de ${line.role}` } });
        const volumeValue = el('output');
        const panValue = el('output');
        let editing = false;
        for (const [input, key, output] of [[volume, 'volume', volumeValue], [pan, 'pan', panValue]]) {
            input.addEventListener('input', () => { editing = true; output.textContent = input.value; });
            input.addEventListener('change', async () => {
                await act(`/api/mixer/lines/${encodeURIComponent(line.id)}`, { [key]: Number(input.value) }, `${key} ${line.id}`);
                editing = false;
            });
        }
        const reset = button('↺', () => act(`/api/mixer/lines/${encodeURIComponent(line.id)}`, { reset: true }, `mix padrão ${line.id}`), { title: 'Voltar ao mix do gênero' });
        const node = el('div', { className: 'strip', attrs: { 'data-line': line.id } }, [
            name, meta, program, notes,
            el('div', { className: 'strip-buttons' }, [mute, soloButton, reset]),
            el('label', { className: 'slider' }, [el('span', { text: 'vol' }), volume, volumeValue]),
            el('label', { className: 'slider' }, [el('span', { text: 'pan' }), pan, panValue]),
        ]);
        return { node, name, meta, program, notes, mute, soloButton, volume, pan, volumeValue, panValue, isEditing: () => editing };
    }

    function update(store) {
        const mixer = store.mixer;
        if (!mixer) return;
        setText(info, `fonte: ${mixer.source}${mixer.genre ? ` · ${mixer.genre}` : ''} · ${mixer.control_semantics} · comandos enviados: ${mixer.commands_sent}`);
        const seen = new Set();
        for (const line of mixer.lines) {
            seen.add(line.id);
            let strip = stripNodes.get(line.id);
            if (!strip) {
                strip = makeStrip(line);
                stripNodes.set(line.id, strip);
                strips.append(strip.node);
            }
            strip.node.classList.toggle('absent', !line.present);
            strip.node.classList.toggle('inactive', line.present && !line.active);
            strip.node.classList.toggle('silenced', !line.audible_by_mixer);
            setText(strip.name, line.role);
            setText(strip.meta, `${line.function ?? '—'} · canal ${line.channel_0_based + 1}${line.percussion ? ' (percussão)' : ''}${line.present ? (line.active ? '' : ' · em repouso') : ' · fora da formação'}`);
            const effective = line.effective_program;
            const requested = line.requested_program_name ? `${line.requested_program_name} (GM ${line.requested_program + 1})` : 'sem programa';
            const real = effective?.soundfont_preset ? ` → ${effective.soundfont_preset}${effective.verified ? '' : ' (não verificado)'}` : '';
            setText(strip.program, `${requested}${real}`);
            setText(strip.notes, line.active_notes === null ? 'notas: —' : `notas ativas: ${line.active_notes}`);
            strip.mute.setAttribute('aria-pressed', String(line.muted));
            strip.soloButton.setAttribute('aria-pressed', String(line.soloed));
            if (!strip.isEditing()) {
                const defaults = line.default_mix || [100, 64];
                strip.volume.value = line.volume_override ?? defaults[0];
                strip.pan.value = line.pan_override ?? defaults[1];
                strip.volumeValue.textContent = `${strip.volume.value}${line.volume_override === null ? '' : '*'}`;
                strip.panValue.textContent = `${strip.pan.value}${line.pan_override === null ? '' : '*'}`;
            }
            strip.volume.disabled = !mixer.mix_overrides_supported;
            strip.pan.disabled = !mixer.mix_overrides_supported;
        }
        for (const [id, strip] of stripNodes) {
            if (!seen.has(id)) {
                strip.node.remove();
                stripNodes.delete(id);
            }
        }
        if (!catalogReady && getCatalog()) setupCatalog(getCatalog());
    }

    function setupCatalog(catalog) {
        catalogReady = true;
        family.replaceChildren(el('option', { text: 'todas as famílias', attrs: { value: '' } }), ...catalog.families.map((f) => el('option', { text: f, attrs: { value: f } })));
        const roles = new Set();
        for (const profile of Object.values(catalog.profiles)) for (const r of profile.roles) roles.add(r);
        role.replaceChildren(el('option', { text: 'qualquer papel', attrs: { value: '' } }), ...[...roles].sort().map((r) => el('option', { text: r, attrs: { value: r } })));
        renderCatalog();
    }

    function renderCatalog() {
        const catalog = getCatalog();
        if (!catalog) return;
        const query = search.value.trim().toLowerCase();
        const items = [];
        if (kind.value !== 'percussion') {
            for (const program of catalog.programs) {
                const profile = catalog.profiles[String(program.index_0_based)] || {};
                if (family.value && program.family !== family.value) continue;
                if (role.value && !(profile.roles || []).includes(role.value)) continue;
                if (query && !`${program.name} ${program.family}`.toLowerCase().includes(query)) continue;
                items.push(el('div', { className: 'catalog-item', attrs: { role: 'listitem' } }, [
                    el('strong', { text: `${program.number_1_based}. ${program.name}` }),
                    el('span', { className: 'muted', text: `${program.family} · índice ${program.index_0_based} · tessitura ${profile.range?.join('–') ?? '—'}` }),
                    el('span', { className: 'muted', text: `${(profile.roles || []).join(', ')}${profile.sustains ? ' · sustenta' : ''}` }),
                ]));
            }
        }
        if (kind.value !== 'programs' && !family.value && !role.value) {
            for (const note of catalog.percussion) {
                if (query && !`${note.name} percussão ${note.function}`.toLowerCase().includes(query)) continue;
                items.push(el('div', { className: 'catalog-item percussion', attrs: { role: 'listitem' } }, [
                    el('strong', { text: `nota ${note.pitch} · ${note.name}` }),
                    el('span', { className: 'muted', text: `percussão GM (canal 10) · ${note.function ?? ''}` }),
                ]));
            }
        }
        setText(catalogInfo, `${items.length} itens · ${catalog.availability_semantics}`);
        list.replaceChildren(...items);
    }

    return { root, update, title: 'Mixer de instrumentos' };
}
