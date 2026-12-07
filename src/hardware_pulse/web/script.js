const cpuHistory = [];
let cpuCanvas;
let cpuContext;
let requestPending = false;
let diagnosticControlsReady = false;
let diagnosticSessionPending = false;
let orchestrationControlsReady = false;
let genreControlsReady = false;

const diagnosticRoles = ['keys', 'pad', 'bass', 'lead', 'drums'];
const diagnosticEffects = ['compressor', 'lowpass', 'distortion', 'bitcrusher', 'delay', 'reverb', 'limiter'];

function text(id, value) {
    const element = document.getElementById(id);
    if (element) element.textContent = String(value);
}

function makeElement(tag, className, label) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (label !== undefined) element.textContent = String(label);
    return element;
}

function metricIndex(snapshot) {
    const index = new Map();
    for (const sample of snapshot?.metrics || []) {
        index.set(`${sample.name}\u0000${sample.device_id || ''}`, sample);
    }
    return index;
}

function getMetric(index, name, deviceId = null) {
    return index.get(`${name}\u0000${deviceId || ''}`) || null;
}

function formatMetric(sample, formatter = (value) => String(value)) {
    if (!sample) return 'aguardando amostra';
    if (sample.status === 'AVAILABLE') return formatter(sample.value);
    if (sample.status === 'STALE' && sample.value !== null) {
        return `${formatter(sample.value)} (desatualizado)`;
    }
    return `indisponível (${sample.status.toLowerCase()})`;
}

function finiteValue(sample) {
    if (!sample || sample.status !== 'AVAILABLE' || typeof sample.value !== 'number') return null;
    return Number.isFinite(sample.value) ? sample.value : null;
}

function formatBytes(value) {
    if (typeof value !== 'number' || !Number.isFinite(value)) return 'indisponível';
    const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB'];
    let size = value;
    let unitIndex = 0;
    while (Math.abs(size) >= 1024 && unitIndex < units.length - 1) {
        size /= 1024;
        unitIndex += 1;
    }
    return `${size.toFixed(unitIndex === 0 ? 0 : 1)} ${units[unitIndex]}`;
}

function formatRate(sample) {
    return formatMetric(sample, (value) => `${formatBytes(value)}/s`);
}

function formatPercent(sample) {
    return formatMetric(sample, (value) => `${Number(value).toFixed(1)}%`);
}

function formatCounterRate(sample, unit = 'eventos/s') {
    return formatMetric(sample, (value) => `${Number(value).toFixed(1)} ${unit}`);
}

function renderRows(containerId, rows) {
    const container = document.getElementById(containerId);
    if (!container) return;
    container.replaceChildren(...rows.map(([label, value]) => {
        const row = makeElement('div', 'stat-item');
        row.append(makeElement('span', '', label), makeElement('span', '', value));
        return row;
    }));
}

function listDeviceIds(index, prefix, metricName) {
    const ids = [];
    for (const sample of index.values()) {
        if (sample.name === metricName && sample.device_id?.startsWith(prefix)) ids.push(sample.device_id);
    }
    return [...new Set(ids)].sort((left, right) => left.localeCompare(right, undefined, { numeric: true }));
}

function capability(snapshot, name) {
    return (snapshot?.capabilities || []).find((item) => item.collector === name) || null;
}

function formatCapability(value) {
    if (!value) return 'aguardando capacidade';
    const message = value.message ? `: ${value.message}` : '';
    return `${value.status.toLowerCase()}${message}`;
}

function updateUI(data) {
    const snapshot = data?.telemetry;
    if (!snapshot || !Array.isArray(snapshot.metrics)) throw new Error('Snapshot de telemetria inválido.');
    const index = metricIndex(snapshot);
    const age = Number(snapshot.age_seconds);
    text('uptime', data.initialized ? `Sampler ativo | escopo: ${snapshot.environment.scope}` : 'Sampler aguardando primeira coleta');
    text('last-update', Number.isFinite(age) ? `Snapshot ${snapshot.snapshot_id} | idade ${age.toFixed(2)} s` : 'Idade do snapshot indisponível');

    updateCpu(index);
    updateMemory(index);
    updateGpu(index, snapshot);
    updateStorage(index, snapshot);
    updateNetwork(index, snapshot);
    updateSensors(index);
    updateBattery(index);
    updateEnvironment(index, snapshot);
    updateMusic(data.music, data.musical_mapping);
    updateAdvancedTelemetry(snapshot);
    updateMusicalMapping(data.musical_mapping);
    updateOrchestration(data.orchestration);
    updateGenre(data.genre);
    updateLongForm(data.longform);
    updateAudioDiagnostics(
        data.audio_diagnostics, data.musical_events, data.scheduler, data.sequencer,
    );
}

function initializeOrchestrationControls() {
    if (orchestrationControlsReady) return;
    orchestrationControlsReady = true;
    const container = document.getElementById('orchestration-role-controls');
    for (const role of diagnosticRoles) {
        const group = makeElement('div', 'diagnostic-role-group');
        const mute = makeElement('button', 'diagnostic-role', `${role}: silenciar`);
        mute.type = 'button';
        mute.dataset.role = role;
        mute.dataset.action = 'mute';
        mute.addEventListener('click', () => {
            const muted = mute.getAttribute('aria-pressed') !== 'true';
            return sendOrchestrationRequest(`/api/orchestration/roles/${role}/mute`, { muted });
        });
        const solo = makeElement('button', 'diagnostic-role', `${role}: solo`);
        solo.type = 'button';
        solo.dataset.role = role;
        solo.dataset.action = 'solo';
        solo.addEventListener('click', () => sendOrchestrationRequest('/api/orchestration/solo', {
            role: solo.getAttribute('aria-pressed') === 'true' ? null : role,
        }));
        group.append(mute, solo);
        container.append(group);
    }
    document.getElementById('orchestration-solo-clear')?.addEventListener('click', () => (
        sendOrchestrationRequest('/api/orchestration/solo', { role: null })
    ));
    document.getElementById('orchestration-mix-apply')?.addEventListener('click', () => {
        const role = document.getElementById('orchestration-mix-role').value;
        const volume = Number(document.getElementById('orchestration-volume').value);
        const pan = Number(document.getElementById('orchestration-pan').value);
        return sendOrchestrationRequest(`/api/orchestration/roles/${role}/mix`, { volume, pan });
    });
}

function updateOrchestration(orchestration) {
    const panel = document.getElementById('orchestration-panel');
    if (!panel) return;
    panel.hidden = !orchestration?.enabled;
    if (!orchestration?.enabled) return;
    initializeOrchestrationControls();
    const assignments = orchestration.assignments || [];
    text('orchestration-mode', `${orchestration.mode} · ${orchestration.formation_name}`);
    const summary = [
        ['Programas catalogados', `${orchestration.available_catalog_programs ?? 0}/128; disponibilidade SoundFont não presumida`],
        ['Limites', `${assignments.length} papéis ativos · polifonia lógica máx. ${orchestration.global_polyphony_limit} · notas projetadas ${orchestration.active_projected_notes}`],
        ['Seleção', `${orchestration.candidates_evaluated_total} candidatos avaliados · ${orchestration.candidates_rejected_total} rejeitados · ${orchestration.operations_total} verificações · planejamento p50/p95/p99 ${Number(orchestration.planning_time_percentiles_ms?.p50 || 0).toFixed(3)}/${Number(orchestration.planning_time_percentiles_ms?.p95 || 0).toFixed(3)}/${Number(orchestration.planning_time_percentiles_ms?.p99 || 0).toFixed(3)} ms`],
        ['Telemetria aceita / rejeitada', `${(orchestration.dimensions_used || []).join(', ') || 'nenhuma dimensão elegível'} · rejeições ${JSON.stringify(orchestration.dimensions_rejected || [])}`],
        ['Limites e eventos', `${orchestration.instruments_dropped_by_limit} instrumentos reduzidos · ${orchestration.events_dropped_by_limits} eventos descartados · duplicatas simultâneas ${orchestration.duplicate_pitch_drops} · retriggers de percussão ${orchestration.percussion_retrigger_drops} · faixa recomendada ${orchestration.profile_limit_hits} · polifonia por perfil ${orchestration.profile_polyphony_drops} · polifonia global ${orchestration.global_polyphony_drops} · espaçamento de ataque ${orchestration.attack_spacing_drops}`],
        ['Transições e fallback', `${orchestration.changes} mudanças · ${(orchestration.fallbacks || []).join('; ') || 'nenhum fallback registrado'}`],
        ['Contraponto', `cruzamentos remanescentes ${orchestration.voice_crossings_remaining ?? 0} · movimentos ${JSON.stringify(orchestration.counterpoint_motion_counts || {})}`],
    ];
    renderRows('orchestration-summary', summary);
    const muted = new Set(orchestration.muted_roles || []);
    for (const button of document.querySelectorAll('#orchestration-role-controls button')) {
        const isMuted = muted.has(button.dataset.role);
        const isSolo = orchestration.solo_role === button.dataset.role;
        button.setAttribute('aria-pressed', button.dataset.action === 'mute' ? String(isMuted) : String(isSolo));
    }
    const instrumentRows = assignments.map((item) => {
        const requested = item.program_index_0_based === null
            ? 'GM percussion / SoundFont-dependent'
            : `GM ${item.program_number_1_based} · índice ${item.program_index_0_based} · ${item.requested_program_name}`;
        const effective = item.preset_verified
            ? `${item.effective_preset_name || 'nome indisponível'} · programa ${item.effective_program_index_0_based} · SFID ${item.soundfont_id}`
            : `não verificado${item.effective_program_index_0_based === null ? '' : ` · índice ${item.effective_program_index_0_based}`}`;
        return [
            `${item.source_role} · ${item.musical_role}`,
            `${requested} · ${item.family || 'Percussion'} · canal ${item.channel_number_1_based} · ${item.availability} · preset efetivo: ${effective} · score ${Number(item.score).toFixed(3)} · ${item.reason.join(', ')}`,
        ];
    });
    renderRows('orchestration-instruments', instrumentRows);
}

function initializeGenreControls() {
    if (genreControlsReady) return;
    genreControlsReady = true;
    document.getElementById('genre-apply-manual')?.addEventListener('click', () => sendGenreRequest({
        mode: 'manual', genre: document.getElementById('genre-select').value,
    }));
    document.getElementById('genre-apply-auto')?.addEventListener('click', () => sendGenreRequest({
        mode: 'auto', allowed: [],
    }));
}

function updateGenre(genre) {
    const panel = document.getElementById('genre-panel');
    if (!panel) return;
    panel.hidden = !genre?.enabled;
    if (!genre?.enabled) return;
    initializeGenreControls();
    const phrase = genre.phrase;
    text('genre-mode', `${genre.mode} · ${genre.selected_genre}`);
    if (!phrase) {
        renderRows('genre-summary', [['Estado', 'aguardando primeira frase planejada']]);
        renderRows('genre-roles', []);
        return;
    }
    const chord = phrase.chord || {};
    const formation = phrase.formation || {};
    const planning = genre.planning?.total_seconds || {};
    const decision = (genre.recent_decisions || []).slice(-1)[0];
    renderRows('genre-summary', [
        ['Gênero tocando / permitidos', `${phrase.genre_label} · ${(genre.allowed || []).join(', ')}`],
        ['Tonalidade e compasso', `${phrase.key} · ${phrase.meter} (${phrase.grouping}, ${phrase.meter_kind}, ${phrase.subdivision})`],
        ['Andamento', `${Number(phrase.pulse_bpm).toFixed(1)} BPM em ${phrase.tempo_unit} = ${phrase.quarter_bpm} semínimas/min`],
        ['Ritmo', `swing ${phrase.swing} · polirritmia ${phrase.polyrhythm ?? 'nenhuma'}`],
        ['Acorde atual', `${chord.symbol} (${chord.roman}, ${chord.function}) · extensões ${(chord.extensions || []).join(', ') || 'nenhuma'} · recurso ${chord.device ?? 'diatônico'}`],
        ['Progressão da frase', (phrase.progression || []).join(' → ')],
        ['Formação', `${(formation.active_roles || []).join(', ')} · mín/pref/máx ${formation.minimum}/${formation.preferred}/${formation.maximum}${formation.solo ? ' · solo intencional' : ''}${formation.sparse ? ' · esparsa' : ''}`],
        ['Razões da formação', (formation.reasons || []).join('; ')],
        ['Decisão de gênero', decision ? decision.reasons.join('; ') : 'sem decisão registrada'],
        ['Articulações', Object.entries(phrase.articulations || {}).map(([k, v]) => `${k} ${v}`).join(' · ') || 'nenhuma'],
        ['Repetição e motivo', `transformação ${phrase.melody?.motif_transformation ?? 'n/d'} · ${JSON.stringify(phrase.line_stats || {})}`],
        ['Descartes por motivo', JSON.stringify(phrase.discards || {})],
        ['Telemetria', genre.telemetry_neutral ? 'sem dimensões elegíveis: política neutra explícita' : (genre.dimensions_used || []).join(', ')],
        ['Planejamento', `p50/p95/p99/máx ${planning.p50_ms ?? 0}/${planning.p95_ms ?? 0}/${planning.p99_ms ?? 0}/${planning.max_ms ?? 0} ms · falhas ${genre.failures} · lacunas ${genre.planning_gaps}`],
    ]);
    renderRows('genre-roles', (phrase.roles || []).map((role) => [
        `${role.role}${role.active ? '' : ' (inativo)'}`,
        `${role.function} · ${role.strategy} · canal ${role.channel_0_based + 1} · programa ${role.program_index_0_based ?? 'percussão GM'} (não verificado)`,
    ]));
}

let longFormControlsReady = false;

function updateLongForm(longform) {
    const panel = document.getElementById('longform-panel');
    if (!panel) return;
    panel.hidden = !longform;
    if (!longform) return;
    if (!longFormControlsReady) {
        longFormControlsReady = true;
        document.getElementById('longform-new-composition')?.addEventListener('click', sendNewComposition);
    }
    const identity = longform.identity || {};
    const section = longform.section || {};
    const progress = longform.progress || {};
    const tension = longform.tension || {};
    const modulation = longform.modulation;
    const transition = longform.transition;
    const compositions = longform.compositions || {};
    const playing = longform.playing || {};
    const decision = (longform.adaptive_decisions || []).slice(-1)[0];
    const themes = (longform.themes?.entries || []).filter((entry) => entry.kind !== 'derived');
    text('longform-state', `${longform.state}${longform.in_rest ? ' · pausa' : ''}`);
    renderRows('longform-summary', [
        ['Composição', `${identity.composition_id ?? 'n/d'} · seed ${identity.seed ?? 'n/d'} · ${identity.genre ?? ''} · forma ${identity.form ?? 'n/d'}`],
        ['Seção atual', `${section.label ?? 'n/d'} · frase ${section.phrase ?? 0}/${section.phrases ?? 0} · tema ${section.theme ?? '-'}`],
        ['Progresso estrutural', `${progress.phrases_done ?? 0}/${progress.phrases_total ?? 0} frases (${Math.round((progress.fraction ?? 0) * 100)}%) · seções ${progress.sections_done ?? 0}/${progress.sections_total ?? 0}`],
        ['Tonalidade inicial / atual', `${identity.home_key ?? 'n/d'} / ${playing.key ?? identity.current_key ?? 'n/d'}`],
        ['Modulação', modulation ? `${modulation.source} → ${modulation.target} (${modulation.strategy}, ${modulation.stage ?? 'concluída'})` : 'nenhuma em andamento'],
        ['Compasso e BPM', `${playing.meter ?? identity.meter ?? 'n/d'} (${playing.grouping ?? ''}) · ${playing.quarter_bpm ?? 'n/d'} semínimas/min`],
        ['Formação', (playing.active_roles || []).join(', ') || 'n/d'],
        ['Tensão local / estrutural', `${tension.local ?? 'n/d'} / ${tension.structural ?? 'n/d'}`],
        ['Temas ativos', themes.map((t) => `${t.label} (${t.uses} usos)`).join(' · ') || 'nenhum'],
        ['Transição de gênero', transition ? `${transition.source} → ${transition.target}: ${transition.status}` : 'nenhuma'],
        ['Composições', `iniciadas ${compositions.started ?? 0} · concluídas ${compositions.completed ?? 0}`],
        ['Última decisão adaptativa', decision ? decision.detail : 'nenhuma'],
        ['Limites e fallbacks', `${JSON.stringify(longform.limits_hit || {})} · ${JSON.stringify(longform.fallbacks || {})}`],
    ]);
}

async function sendNewComposition() {
    const feedback = document.getElementById('longform-feedback');
    if (feedback) feedback.textContent = 'Solicitando nova composição…';
    try {
        const response = await fetch('/api/longform/new-composition', {
            method: 'POST',
            headers: { Accept: 'application/json' },
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.detail || `HTTP ${response.status}`);
        if (feedback) feedback.textContent = `Aceito; nova composição a partir do passo ${result.applies_from_step}.`;
    } catch (error) {
        console.error('Falha ao solicitar nova composição:', error);
        if (feedback) feedback.textContent = `Não aplicado: ${error.message}`;
    }
}

async function sendGenreRequest(payload) {
    const feedback = document.getElementById('genre-feedback');
    if (feedback) feedback.textContent = 'Enviando seleção…';
    try {
        const response = await fetch('/api/genre', {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
            body: JSON.stringify(payload),
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.detail || `HTTP ${response.status}`);
        if (feedback) feedback.textContent = `Seleção aceita; vale a partir do passo ${result.applies_from_step}.`;
        return result;
    } catch (error) {
        console.error('Falha na seleção de gênero:', error);
        if (feedback) feedback.textContent = `Seleção não aplicada: ${error.message}`;
        return null;
    }
}

async function sendOrchestrationRequest(path, payload) {
    const feedback = document.getElementById('orchestration-feedback');
    if (feedback) feedback.textContent = 'Aplicando controle MIDI…';
    try {
        const response = await fetch(path, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
            body: JSON.stringify(payload),
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.detail || `HTTP ${response.status}`);
        if (feedback) feedback.textContent = 'Controle aplicado à formação atual.';
        return result;
    } catch (error) {
        console.error('Falha no controle de orquestração:', error);
        if (feedback) feedback.textContent = `Controle não aplicado: ${error.message}`;
        return null;
    }
}

function initializeAudioDiagnosticControls() {
    if (diagnosticControlsReady) return;
    diagnosticControlsReady = true;
    const roleContainer = document.getElementById('audio-role-controls');
    for (const role of diagnosticRoles) {
        const button = makeElement('button', 'diagnostic-role');
        button.type = 'button';
        button.dataset.instrument = role;
        button.addEventListener('click', async () => {
            const muted = button.getAttribute('aria-pressed') !== 'true';
            await sendAudioDiagnostic(`/api/audio/diagnostics/roles/${role}`, { muted });
        });
        roleContainer.append(button);
    }

    const effectContainer = document.getElementById('audio-effect-controls');
    for (const effect of diagnosticEffects) {
        const label = makeElement('label', 'diagnostic-effect');
        const checkbox = document.createElement('input');
        checkbox.type = 'checkbox';
        checkbox.value = effect;
        checkbox.dataset.effect = effect;
        label.append(checkbox, makeElement('span', '', effect));
        effectContainer.append(label);
    }
    document.getElementById('audio-effects-apply').addEventListener('click', () => {
        const selected = [...effectContainer.querySelectorAll('input:checked')]
            .map((input) => input.dataset.effect);
        return sendAudioDiagnostic('/api/audio/diagnostics/effects', { effects: selected });
    });
    document.getElementById('audio-effects-bypass').addEventListener('click', () => {
        effectContainer.querySelectorAll('input').forEach((input) => { input.checked = false; });
        return sendAudioDiagnostic('/api/audio/diagnostics/effects', { effects: [] });
    });
    document.getElementById('audio-effects-full').addEventListener('click', () => {
        effectContainer.querySelectorAll('input').forEach((input) => { input.checked = true; });
        return sendAudioDiagnostic('/api/audio/diagnostics/effects', { effects: diagnosticEffects });
    });

    document.getElementById('audio-capture-start').addEventListener('click', () => {
        const duration = Number(document.getElementById('audio-capture-duration').value);
        return sendDiagnosticSession('/api/audio/diagnostics/capture', 'POST', {
            duration_seconds: duration,
        });
    });
    document.getElementById('audio-capture-stop').addEventListener('click', () => (
        sendDiagnosticSession('/api/audio/diagnostics/capture/stop', 'PUT')
    ));
    document.getElementById('audio-capture-replay').addEventListener('click', () => (
        sendSelectedDiagnosticProgram('/api/audio/diagnostics/replay')
    ));
    document.getElementById('audio-synth-tests').addEventListener('click', () => (
        sendSelectedDiagnosticProgram('/api/audio/diagnostics/synth-tests')
    ));
    document.getElementById('audio-offline-render').addEventListener('click', () => (
        sendSelectedDiagnosticProgram('/api/audio/diagnostics/offline-render')
    ));
    document.getElementById('audio-diagnostic-stop').addEventListener('click', () => (
        sendDiagnosticSession('/api/audio/diagnostics/job/stop', 'PUT')
    ));
    document.getElementById('audio-diagnostic-restore').addEventListener('click', () => (
        sendDiagnosticSession('/api/audio/diagnostics/restore', 'POST')
    ));
}

function sendSelectedDiagnosticProgram(path) {
    const program = Number(document.getElementById('audio-diagnostic-program').value);
    return sendDiagnosticSession(path, 'POST', { program_index_0_based: program });
}

async function sendAudioDiagnostic(path, body) {
    const feedback = document.getElementById('audio-diagnostic-feedback');
    feedback.textContent = 'Aplicando alteração…';
    try {
        const response = await fetch(path, {
            method: 'PUT',
            headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        feedback.textContent = 'Alteração enviada ao worker de áudio.';
        return await response.json();
    } catch (error) {
        feedback.textContent = `Falha ao aplicar diagnóstico: ${error.message}`;
        return null;
    }
}

async function sendDiagnosticSession(path, method, body = undefined) {
    const feedback = document.getElementById('audio-diagnostic-feedback');
    feedback.textContent = 'Solicitação diagnóstica em andamento…';
    try {
        const options = {
            method,
            headers: { Accept: 'application/json' },
        };
        if (body !== undefined) {
            options.headers['Content-Type'] = 'application/json';
            options.body = JSON.stringify(body);
        }
        const response = await fetch(path, options);
        const payload = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(payload.detail || `HTTP ${response.status}`);
        feedback.textContent = payload.restored === true
            ? 'Configuração anterior do diagnóstico restaurada.'
            : 'Solicitação diagnóstica aceita.';
        await fetchDiagnosticSession();
        return payload;
    } catch (error) {
        feedback.textContent = `Falha no diagnóstico: ${error.message}`;
        return null;
    }
}

async function fetchDiagnosticSession() {
    if (diagnosticSessionPending) return;
    diagnosticSessionPending = true;
    try {
        const response = await fetch('/api/audio/diagnostics/session', {
            headers: { Accept: 'application/json' },
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        renderDiagnosticSession(await response.json());
    } catch (error) {
        text('audio-session-summary', `Estado das sessões indisponível: ${error.message}`);
    } finally {
        diagnosticSessionPending = false;
    }
}

function renderDiagnosticSession(session) {
    const capture = session.capture || {};
    const stats = capture.statistics || {};
    const job = session.job || {};
    const running = ['starting', 'running'].includes(job.state);
    const capturing = ['capturing', 'closing'].includes(capture.state);
    const isReady = capture.state === 'ready';
    const buttons = {
        'audio-capture-start': !running && !capturing,
        'audio-capture-stop': capturing,
        'audio-capture-replay': !running && isReady && capture.event_count > 0,
        'audio-synth-tests': !running && !capturing,
        'audio-offline-render': !running && isReady && capture.event_count > 0,
        'audio-diagnostic-stop': running,
        'audio-diagnostic-restore': !running && Boolean(session.restore_available),
    };
    for (const [id, enabled] of Object.entries(buttons)) {
        const button = document.getElementById(id);
        if (button) button.disabled = !enabled;
    }
    const download = document.getElementById('audio-offline-download');
    download.hidden = !session.offline_render_available;
    const captureReport = document.getElementById('audio-capture-report-download');
    captureReport.hidden = !(['ready', 'incomplete'].includes(capture.state) && capture.event_count > 0);
    text('audio-diagnostic-status', `captura ${capture.state || 'indisponível'} · sessão ${job.state || 'idle'}`);

    const program = capture.program_at_capture || {};
    const captureProgram = program.gm_name
        ? `GM ${program.gm_program} ${program.gm_name}${program.soundfont_preset ? ` · ${program.soundfont_preset}` : ''}`
        : program.soundfont_preset
            ? program.soundfont_preset
        : program.requested_program_index_0_based !== undefined
            ? `índice ${program.requested_program_index_0_based} · preset efetivo não consultável`
            : 'não consultado';
    const distribution = Object.entries(stats.pitch_distribution || {})
        .map(([pitch, count]) => `${pitch}×${count}`).join(', ') || 'sem notas';
    renderRows('audio-capture-summary', [
        ['Estado da captura', `${capture.state || 'idle'} · ${Number(capture.observed_duration_seconds || 0).toFixed(1)}/${capture.duration_seconds || 0} s · ${capture.event_count || 0}/${capture.event_capacity || 8192} eventos${capture.truncated ? ' · limite atingido' : ''}`],
        ['Eventos capturados / scheduler / render PCM', `${stats.total_notes ?? capture.event_count ?? 0} planejados · ${stats.scheduled_notes ?? 0} agendados · ${stats.effective_note_ons ?? 0} note-ons enviados · ${stats.rendered_note_ons ?? 0} note-ons aplicados`],
        ['Programa efetivo durante a captura', captureProgram],
        ['Pitches planejados / renderizados', `${stats.distinct_pitches ?? 0}/${stats.rendered_distinct_pitches ?? 0} distintos · repetição máxima ${stats.maximum_identical_pitch_run ?? 0}/${stats.rendered_maximum_identical_pitch_run ?? 0}`],
        ['Distribuição planejada / renderizada', `${distribution} · render: ${Object.entries(stats.rendered_pitch_distribution || {}).map(([pitch, count]) => `${pitch}×${count}`).join(', ') || 'sem notas aplicadas'}`],
        ['Tempo e dinâmica', `duração planejada média ${Number(stats.planned_duration_seconds?.mean || 0).toFixed(3)} s · efetiva PCM média ${Number(stats.effective_pcm_duration_seconds?.mean || 0).toFixed(3)} s · velocidade média ${Number(stats.velocity?.mean || 0).toFixed(1)}`],
        ['Eventos MIDI', `retriggers ${stats.retrigger_events ?? 0} · sobreposições ${stats.overlap_pairs ?? 0} · note-offs ausentes no render ${stats.missing_rendered_note_offs ?? 0} · note-ons suprimidos ${stats.suppressed_note_ons ?? 0}`],
        ['Frases e motivos', `${stats.distinct_phrases ?? 0} frases · assinaturas repetidas ${stats.exact_repeated_phrase_signatures ?? 0} · reuso de motivos entre frases ${stats.motif_id_reuses_across_phrases ?? 0} · pares com forma intervalar igual ${stats.candidate_transformed_phrase_pairs_by_interval_shape ?? 0}`],
        ['Dimensões consumidas', Object.entries(stats.dimensions_consumed || {})
            .map(([dimension, count]) => `${dimension} (${count} eventos)`).join(', ') || 'nenhuma registrada'],
        ['PCM / correlação temporal', stats.pcm_temporal_correlation
            ? `${stats.pcm_temporal_correlation.anomalies_in_capture_window} anomalias na janela · ${stats.pcm_temporal_correlation.nearby_midi_event_associations} associações temporais (não causais) · janela ±${Number(stats.pcm_temporal_correlation.correlation_window_seconds || 0).toFixed(3)} s`
            : 'aguardando encerramento da captura'],
    ]);

    const effective = job.effective_preset || {};
    const effectivePreset = effective.soundfont_preset
        || effective.gm_name
        || job.requested_program_name
        || 'não consultado';
    const environment = session.audio_environment || {};
    const jobRows = [
        ['Execução diagnóstica', `${job.mode || 'nenhuma'} · ${job.state || 'idle'}${job.current_case ? ` · teste ${job.current_case.id}: ${job.current_case.name}` : ''}`],
        ['Programa solicitado / efetivo', `índice ${job.program_index_0_based ?? '—'} (GM ${job.gm_number_1_based ?? '—'}) · ${effectivePreset}${effective.verified === false ? ' · não verificado pelo FluidSynth' : ''}`],
        ['Ambiente mantido', `${environment.sample_rate || '—'} Hz · bloco ${environment.block_frames || '—'} frames · fila ${environment.queue_capacity_blocks || '—'} blocos · volume ${environment.volume ?? '—'} · SoundFont ${environment.soundfont_basename || 'não informado'}`],
        ['Erro', job.error || 'nenhum'],
    ];
    const result = job.result || {};
    if (result.sequence_event_count !== undefined) {
        jobRows.push(['Replay A/B', `${result.sequence_event_count} eventos · sequência capturada preservada: ${result.same_captured_event_sequence ? 'sim' : 'não'}`]);
    }
    if (result.completed_cases) {
        jobRows.push(['Testes A–J concluídos', `${result.completed_cases.join(', ') || 'nenhum'} (${result.completed_cases.length}/10)`]);
    }
    if (result.duration_seconds !== undefined) {
        jobRows.push(['WAV offline', `${Number(result.duration_seconds).toFixed(2)} s · pico final ${result.scaled_peak_int16} · clipping ${result.scaled_clipped_samples} · saltos grandes entre blocos ${result.large_boundary_count_over_half_scale}`]);
        jobRows.push(['Arquivo WAV temporário', result.wav_path || 'indisponível']);
    }
    const pcmDelta = result.realtime_pcm_delta || {};
    if (Object.keys(pcmDelta).length) {
        jobRows.push(['Mudanças PCM em tempo real durante o job', `underruns +${pcmDelta.underruns || 0} · underflows +${pcmDelta.device_underflows || 0} · clipping +${pcmDelta.clipped_samples || 0} · silêncio +${pcmDelta.silence_frames_from_underrun || 0} frames`]);
    }
    renderRows('audio-session-summary', jobRows);
}

function updateAudioDiagnostics(audio, events, scheduler, sequencer) {
    const section = document.getElementById('audio-diagnostics');
    if (!audio?.enabled) return;
    section.hidden = false;
    initializeAudioDiagnosticControls();

    const roles = audio.roles || {};
    for (const role of diagnosticRoles) {
        const state = roles[role] || {};
        const button = document.querySelector(`[data-instrument="${role}"]`);
        const program = state.midi_program || {};
        const programLabel = program.available
            ? ` · GM ${program.gm_program} ${program.gm_name || ''}${program.soundfont_preset ? ` · ${program.soundfont_preset}` : ''}`
            : ' · programa não consultável';
        button.textContent = `${state.muted ? 'Reativar' : 'Mutar'} ${role}${programLabel}`;
        button.setAttribute('aria-pressed', String(Boolean(state.muted)));
    }

    const selected = new Set(audio.effects?.selected || []);
    for (const input of document.querySelectorAll('#audio-effect-controls input')) {
        input.checked = selected.has(input.dataset.effect);
    }

    const pcm = audio.pcm || {};
    const timing = audio.render_timing || {};
    const prebuffer = audio.prebuffer || {};
    const commandQueue = audio.command_queue || {};
    const rows = [
        ['Pré-buffer na abertura', `${prebuffer.blocks_at_stream_start ?? 0}/${prebuffer.target_blocks ?? 0} blocos · ${Number(prebuffer.added_startup_latency_ms || 0).toFixed(2)} ms acrescentados`],
        ['Espera na fila de comandos', `média ${Number(commandQueue.wait_mean_ms || 0).toFixed(3)} ms · p95 ${Number(commandQueue.wait_p95_ms || 0).toFixed(3)} ms · máximo ${Number(commandQueue.wait_max_ms || 0).toFixed(3)} ms`],
        ['Atraso máximo até render', `${Number(timing.maximum_deadline_lateness_ms || 0).toFixed(2)} ms (${timing.maximum_deadline_lateness_frames || 0} frames)`],
        ['PCM de entrada', `pico ${Number(pcm.input_peak || 0).toFixed(5)} · amostras int16 em full scale ${pcm.input_full_scale_samples || 0}`],
        ['Após DSP, antes do ganho mestre', `pico ${Number(pcm.post_dsp_peak_before_master_gain || 0).toFixed(5)} · acima do teto ${pcm.post_dsp_over_safety_ceiling_samples || 0}`],
        ['Saída e fronteiras PCM', `clipping final ${pcm.final_clipped_samples || 0} · saltos > 0,5 ${pcm.block_boundary_large_delta_count || 0} · gaps de sequência ${pcm.block_sequence_gaps || 0}`],
    ];
    if (scheduler) {
        rows.push(['Notas e retriggers do scheduler', `on ${scheduler.note_ons} · off ${scheduler.note_offs} · mesmo pitch ${scheduler.same_pitch_retriggers} · notas ativas ${scheduler.active_notes} · note-offs residuais ${scheduler.stale_note_offs}`]);
    }
    if (sequencer) {
        rows.push(['Precisão do sequenciador', `${sequencer.steps_scheduled} passos emitidos · ${sequencer.steps_skipped} passos pulados · próximo passo ${sequencer.next_step}`]);
    }
    if (events?.instruments) {
        for (const role of diagnosticRoles) {
            const stats = events.instruments[role];
            if (!stats) continue;
            rows.push([`Eventos ${role}`, `${stats.note_count} notas · ${stats.distinct_pitches} pitches · ${stats.consecutive_repeats} repetições consecutivas · maior sequência ${stats.maximum_identical_note_run} · sobreposições/retrigger ${stats.retrigger_overlap_count}`]);
        }
        rows.push(['Amostras de duração e velocidade', 'médias e distribuições completas estão em /api/stats → musical_events.instruments']);
    }
    renderRows('audio-diagnostic-summary', rows);
    void fetchDiagnosticSession();
}

function updateCpu(index) {
    const total = getMetric(index, 'cpu.utilization.total_percent');
    text('cpu-total', formatPercent(total));
    const logical = getMetric(index, 'cpu.logical_core_count');
    const physical = getMetric(index, 'cpu.physical_core_count');
    const model = getMetric(index, 'system.cpu.model');
    text('cpu-model', `${formatMetric(model)} | núcleos lógicos: ${formatMetric(logical)} | físicos: ${formatMetric(physical)}`);
    text('cpu-context', formatCounterRate(getMetric(index, 'cpu.context_switches.per_second'), 'trocas/s'));
    text('cpu-interrupts', formatCounterRate(getMetric(index, 'cpu.interrupts.per_second'), 'interrupções/s'));
    renderRows('cpu-details', [
        ['Frequência atual', formatMetric(getMetric(index, 'cpu.frequency.current_mhz'), (value) => `${Number(value).toFixed(0)} MHz`)],
        ['Tempo de usuário', formatMetric(getMetric(index, 'cpu.time.user_seconds'), (value) => `${Number(value).toFixed(1)} s acumulados`)],
        ['Tempo de kernel', formatMetric(getMetric(index, 'cpu.time.system_seconds'), (value) => `${Number(value).toFixed(1)} s acumulados`)],
        ['Tempo ocioso', formatMetric(getMetric(index, 'cpu.time.idle_seconds'), (value) => `${Number(value).toFixed(1)} s acumulados`)],
        ['Soft interrupts', formatCounterRate(getMetric(index, 'cpu.soft_interrupts.per_second'), 'eventos/s')],
    ]);

    const cores = [];
    for (const sample of index.values()) {
        if (sample.name === 'cpu.utilization.logical_core_percent' && sample.device_id) cores.push(sample);
    }
    cores.sort((left, right) => left.device_id.localeCompare(right.device_id, undefined, { numeric: true }));
    const coreContainer = document.getElementById('cpu-cores');
    const bars = cores.map((sample) => {
        const bar = makeElement('div', 'core-bar');
        const value = finiteValue(sample);
        const fill = makeElement('div', `core-fill${value === null ? ' unavailable' : ''}`);
        if (value !== null) fill.style.height = `${Math.max(0, Math.min(100, value))}%`;
        fill.title = `${sample.device_id}: ${formatPercent(sample)}`;
        bar.append(fill);
        return bar;
    });
    coreContainer.replaceChildren(...bars);

    const value = finiteValue(total);
    if (value !== null) {
        cpuHistory.push(Math.max(0, Math.min(100, value)));
        if (cpuHistory.length > 30) cpuHistory.shift();
        drawCpuChart();
    }
}

function updateMemory(index) {
    const percent = getMetric(index, 'memory.used_percent');
    const used = getMetric(index, 'memory.used_bytes');
    const available = getMetric(index, 'memory.available_bytes');
    const total = getMetric(index, 'memory.total_bytes');
    const delta = getMetric(index, 'memory.used_delta_bytes');
    const swapUsed = getMetric(index, 'memory.swap.used');
    const swapTotal = getMetric(index, 'memory.swap.total');
    text('ram-percent', formatMetric(percent, (value) => `${Number(value).toFixed(0)}%`));
    text('ram-used', formatMetric(used, formatBytes));
    text('ram-available', formatMetric(available, formatBytes));
    text('ram-total', formatMetric(total, formatBytes));
    text('memory-delta', `Variação por amostra: ${formatMetric(delta, (value) => `${formatBytes(value)} `)}`);
    text('swap-used', `${formatMetric(swapUsed, formatBytes)} / ${formatMetric(swapTotal, formatBytes)}`);

    const numericPercent = finiteValue(percent);
    const progress = document.getElementById('ram-progress');
    if (numericPercent === null) {
        progress.style.visibility = 'hidden';
    } else {
        progress.style.visibility = 'visible';
        progress.style.strokeDasharray = `${Math.max(0, Math.min(100, numericPercent))}, 100`;
    }
}

function updateGpu(index, snapshot) {
    text('gpu-capability', formatCapability(capability(snapshot, 'gpu')));
    const deviceIds = listDeviceIds(index, 'nvidia-', 'gpu.name');
    const rows = [];
    for (const deviceId of deviceIds) {
        rows.push([`${deviceId} · nome`, formatMetric(getMetric(index, 'gpu.name', deviceId))]);
        rows.push([`${deviceId} · utilização`, formatPercent(getMetric(index, 'gpu.utilization_percent', deviceId))]);
        rows.push([`${deviceId} · VRAM usada`, formatMetric(getMetric(index, 'gpu.vram.used_bytes', deviceId), formatBytes)]);
        rows.push([`${deviceId} · VRAM total`, formatMetric(getMetric(index, 'gpu.vram.total_bytes', deviceId), formatBytes)]);
        rows.push([`${deviceId} · temperatura`, formatMetric(getMetric(index, 'gpu.temperature_celsius', deviceId), (value) => `${value} °C`)]);
        rows.push([`${deviceId} · potência`, formatMetric(getMetric(index, 'gpu.power_watts', deviceId), (value) => `${Number(value).toFixed(1)} W`)]);
    }
    if (deviceIds.length === 0) {
        rows.push(['Métricas NVML', formatMetric(getMetric(index, 'gpu.utilization_percent'))]);
    }
    const amd = capability(snapshot, 'gpu_amd');
    const intel = capability(snapshot, 'gpu_intel');
    if (amd) rows.push(['GPU AMD', formatCapability(amd)]);
    if (intel) rows.push(['GPU Intel', formatCapability(intel)]);
    renderRows('gpu-list', rows);
}

function updateStorage(index, snapshot) {
    text('storage-capacity-capability', formatCapability(capability(snapshot, 'storage_capacity')));
    text('storage-io-capability', formatCapability(capability(snapshot, 'storage_io')));
    const volumeIds = listDeviceIds(index, 'volume-', 'storage.volume.used_bytes');
    const diskRows = volumeIds.map((deviceId) => {
        const filesystem = formatMetric(getMetric(index, 'storage.volume.filesystem', deviceId));
        const used = formatMetric(getMetric(index, 'storage.volume.used_bytes', deviceId), formatBytes);
        const total = formatMetric(getMetric(index, 'storage.volume.capacity_bytes', deviceId), formatBytes);
        const percent = formatMetric(getMetric(index, 'storage.volume.used_percent', deviceId), (value) => `${Number(value).toFixed(1)}%`);
        return [`${deviceId} · ${filesystem}`, `${used} / ${total} · ${percent}`];
    });
    renderRows('disk-list', diskRows.length ? diskRows : [['Volumes', 'aguardando capacidade']]);

    const ioIds = listDeviceIds(index, '', 'storage.device.read_bytes_rate');
    const ioRows = ioIds.flatMap((deviceId) => [
        [`${deviceId} · leitura`, formatRate(getMetric(index, 'storage.device.read_bytes_rate', deviceId))],
        [`${deviceId} · escrita`, formatRate(getMetric(index, 'storage.device.write_bytes_rate', deviceId))],
        [`${deviceId} · operações leitura`, formatCounterRate(getMetric(index, 'storage.device.read_operations_rate', deviceId), 'op/s')],
        [`${deviceId} · operações escrita`, formatCounterRate(getMetric(index, 'storage.device.write_operations_rate', deviceId), 'op/s')],
    ]);
    renderRows('disk-io-list', ioRows.length ? ioRows : [['I/O', 'aguardando contadores']]);
}

function updateNetwork(index, snapshot) {
    text('network-capability', formatCapability(capability(snapshot, 'network')));
    text('net-down', formatRate(getMetric(index, 'network.aggregate.bytes_received_rate')));
    text('net-up', formatRate(getMetric(index, 'network.aggregate.bytes_sent_rate')));
    const interfaceIds = listDeviceIds(index, '','network.interface.is_up');
    const rows = interfaceIds.map((deviceId) => {
        const state = formatMetric(getMetric(index, 'network.interface.is_up', deviceId));
        const kind = formatMetric(getMetric(index, 'network.interface.kind', deviceId));
        const receive = formatRate(getMetric(index, 'network.interface.bytes_received_rate', deviceId));
        const send = formatRate(getMetric(index, 'network.interface.bytes_sent_rate', deviceId));
        return [`${deviceId} · ${kind} · ativa: ${state}`, `recebida ${receive} | enviada ${send}`];
    });
    renderRows('network-interfaces', rows.length ? rows : [['Interfaces', 'indisponíveis neste escopo']]);
}

function updateSensors(index) {
    const ids = new Set([
        ...listDeviceIds(index, '', 'sensor.temperature_celsius'),
        ...listDeviceIds(index, '', 'sensor.fan_rpm'),
    ]);
    const rows = [];
    for (const id of ids) {
        rows.push([`${id} · temperatura`, formatMetric(getMetric(index, 'sensor.temperature_celsius', id), (value) => `${value} °C`)]);
        rows.push([`${id} · ventoinha`, formatMetric(getMetric(index, 'sensor.fan_rpm', id), (value) => `${value} RPM`)]);
    }
    if (rows.length === 0) {
        rows.push(['Temperaturas', formatMetric(getMetric(index, 'sensor.temperature_celsius'))]);
        rows.push(['Ventoinhas', formatMetric(getMetric(index, 'sensor.fan_rpm'))]);
    }
    renderRows('sensor-list', rows);
}

function updateBattery(index) {
    renderRows('battery-list', [
        ['Carga', formatPercent(getMetric(index, 'battery.charge_percent'))],
        ['Conectada à energia', formatMetric(getMetric(index, 'battery.plugged_in'))],
        ['Tempo restante', formatMetric(getMetric(index, 'battery.time_remaining_seconds'), (value) => `${Number(value).toFixed(0)} s`)],
    ]);
}

function updateEnvironment(index, snapshot) {
    renderRows('environment-list', [
        ['Sistema', formatMetric(getMetric(index, 'system.os.name'))],
        ['Versão', formatMetric(getMetric(index, 'system.os.release'))],
        ['Arquitetura', formatMetric(getMetric(index, 'system.architecture'))],
        ['Fabricante reportado da CPU', formatMetric(getMetric(index, 'system.cpu.vendor_id'))],
        ['GPU visível neste ambiente', formatMetric(getMetric(index, 'system.gpu.visible_count'))],
        ['Escopo', snapshot.environment.scope],
        ['Python', formatMetric(getMetric(index, 'system.python.version'))],
    ]);
    renderRows('process-list', [
        ['CPU (um núcleo lógico)', formatMetric(getMetric(index, 'process.cpu_percent_one_core'), (value) => `${Number(value).toFixed(1)}%`)],
        ['RSS', formatMetric(getMetric(index, 'process.memory.rss_bytes'), formatBytes)],
        ['Memória virtual', formatMetric(getMetric(index, 'process.memory.vms_bytes'), formatBytes)],
        ['Threads', formatMetric(getMetric(index, 'process.thread_count'))],
        ['Uptime do coletor', formatMetric(getMetric(index, 'process.uptime_seconds'), (value) => `${Number(value).toFixed(0)} s`)],
    ]);
}

function updateAdvancedTelemetry(snapshot) {
    const samples = (snapshot.metrics || [])
        .filter((sample) => {
            const name = sample.name;
            return name.startsWith('memory.commit.')
                || /^linux\.pressure\.(cpu\.some|memory\.(some|full)|io\.(some|full))\.avg10_percent$/.test(name)
                || name === 'storage.linux.average_queue_depth'
                || name.endsWith('_average_latency_ms')
                || name === 'network.interface.kind'
                || /^perf\.thread\.(cycles|instructions|ipc|cache_references|cache_misses|cache_miss_ratio_percent|branch_instructions|branch_misses|branch_miss_ratio_percent|task_clock_ns|major_page_faults|context_switches)$/.test(name)
                || /^perf\.thread\.group\..*\.coverage_percent$/.test(name);
        })
        .sort((left, right) => left.name.localeCompare(right.name));
    const rows = samples.map((sample) => {
        const value = formatMetric(sample, (raw) => String(raw));
        const unit = sample.status === 'AVAILABLE' || sample.status === 'STALE'
            ? ` ${sample.unit}` : '';
        const source = sample.source || 'origem desconhecida';
        const scope = sample.measurement_scope || sample.scope || 'escopo desconhecido';
        const window = sample.window_seconds ? ` · janela ${Number(sample.window_seconds).toFixed(2)} s` : '';
        const device = sample.device_id ? ` · ${sample.device_id}` : '';
        return [sample.name, `${value}${unit} · ${source} · ${scope}${device}${window}`];
    });
    renderRows('advanced-telemetry', rows.length ? rows : [['Métricas avançadas', 'aguardando snapshot']]);
}

function updateMusic(music, mapping) {
    if (!music) {
        renderRows('music-list', [['Estado musical', 'indisponível']]);
        return;
    }
    if (music.mode === 'autonomous') {
        const objective = music.objective || {};
        const motif = music.active_motif || {};
        const dimensions = music.dimensions_used || [];
        const sources = [...new Set((music.dimension_sources || [])
            .flatMap(([, values]) => values || []))];
        const fallbacks = (music.fallback_reasons || [])
            .map(([name, reason]) => `${name}: ${reason}`);
        const recentEvaluations = music.recent_evaluations || [];
        const selectedEvaluations = recentEvaluations
            .filter((item) => item.selected)
            .slice(-8)
            .map((item) => `${item.candidate} ${Number(item.score).toFixed(2)}`);
        const evaluations = recentEvaluations
            .slice(-5)
            .map((item) => `${item.candidate} ${Number(item.score).toFixed(2)} · ${(item.explanation || []).join(', ')}`);
        const durations = [...(music.planning_duration_history || [])]
            .map(Number)
            .filter(Number.isFinite)
            .sort((left, right) => left - right);
        const p95 = durations.length
            ? durations[Math.min(durations.length - 1, Math.floor(durations.length * 0.95))]
            : null;
        renderRows('music-list', [
            ['Modo / estado', `autônomo · ${music.state}`],
            ['Tonalidade / acorde', `${music.key} · ${music.current_chord}`],
            ['Frase / objetivo', `#${music.phrase_index} · compasso ${music.phrase_measure + 1} · tensão ${objective.desired_tension === undefined
                ? 'indisponível' : `${(Number(objective.desired_tension) * 100).toFixed(1)}%`} · ${(objective.function_arc || []).join(' → ') || 'aguardando plano'}`],
            ['Motivo / transformações', `${motif.transformation || 'aguardando plano'} · ${(music.motif_transformations || []).join(', ') || 'sem variações ainda'}`],
            ['Dimensões / fontes', `${dimensions.join(', ') || 'política musical neutra'} · ${sources.join(', ') || 'nenhuma fonte elegível'}`],
            ['Fallbacks', fallbacks.join('; ') || 'nenhum'],
            ['Busca / seleção', `${music.candidates_visited} visitados · ${music.candidates_evaluated} avaliados · ${music.candidates_rejected} rejeitados · ${music.operations_used} operações · ${selectedEvaluations.join('; ') || 'aguardando plano'}`],
            ['Avaliações recentes', evaluations.join('; ') || 'aguardando plano'],
            ['Planejamento', `${music.planning_samples} planos · p95 / último ${p95 === null
                ? 'sem amostras'
                : `${(p95 * 1000).toFixed(2)} / ${(Number(music.planning_duration_seconds) * 1000).toFixed(2)} ms`}`],
            ['Passos / eventos', `${music.steps_emitted} emitidos · ${music.steps_skipped} pulados · ${music.events_emitted} fornecidos · ${music.planned_event_count} planejados`],
            ['Replanejamentos / lacunas / falhas', `${music.replans} / ${music.planning_gaps} / ${music.failures}`],
            ['Memória musical', `${music.memory?.recent_event_count ?? 0} eventos · ${music.memory?.phrase_count ?? 0} frases · ${music.memory?.motif_count ?? 0} motivos · intervalos ${(music.memory?.recent_melodic_intervals || []).join(', ') || '—'} · slots ${(music.memory?.recent_rhythm_slots || []).join(', ') || '—'}`],
        ]);
        return;
    }
    const telemetryLabel = music.telemetry_available
        ? (music.telemetry_metrics_used || []).join(', ')
        : 'indisponível; estado musical preservado';
    renderRows('music-list', [
        ['Estado', music.state],
        ['Acorde', music.current_chord],
        ['Seção', music.section],
        ['Tensão', `${Number(music.tension).toFixed(1)}%`],
        ['Energia musical', `${(Number(music.energy) * 100).toFixed(1)}%`],
        ['Fontes de telemetria', telemetryLabel],
        ['Dimensões aplicadas', (music.mapping_dimensions_consumed || []).join(', ') || 'nenhuma dimensão AVAILABLE'],
        ['Mapeamento degradado', music.mapping_degraded ? 'sim' : 'não'],
        ['Passos processados', String(music.steps_processed)],
    ]);
}

function updateMusicalMapping(mapping) {
    if (!mapping) {
        renderRows('mapping-summary', [['Mapeador', 'aguardando primeiro snapshot']]);
        renderRows('mapping-derived', []);
        renderRows('mapping-dimensions', []);
        renderRows('mapping-rejections', []);
        return;
    }
    const dimensions = Array.isArray(mapping.dimensions) ? mapping.dimensions : [];
    renderRows('mapping-summary', [
        ['Snapshot do mapeamento', `${mapping.snapshot_id} · telemetria ${mapping.telemetry_snapshot_id} · ${mapping.environment_scope}`],
        ['Amostras aceitas nesta atualização', String(mapping.accepted_samples)],
        ['Amostras aceitas na sessão', String(mapping.accepted_samples_total)],
        ['Amostras repetidas ignoradas', String(mapping.duplicate_samples)],
        ['Repetições ignoradas na sessão', String(mapping.duplicate_samples_total)],
        ['Rejeições por elegibilidade/estado', String((mapping.rejections || []).length)],
        ['Rejeições na sessão', String(mapping.rejected_samples_total)],
        ['Degradação', mapping.degraded ? 'fontes ausentes ou incompatíveis' : 'nenhuma fonte ativa perdida'],
    ]);
    const featuresByKey = new Map((mapping.features || []).map((feature) => [
        `${feature.metric_name}\u0000${feature.device_id || ''}`,
        feature,
    ]));
    const derivedRows = [];
    for (const signal of (mapping.normalized_signals || []).slice(0, 8)) {
        const key = `${signal.metric_name}\u0000${signal.device_id || ''}`;
        const feature = featuresByKey.get(key);
        const signalAge = Math.max(0, Number(mapping.created_monotonic) - Number(signal.timestamp_monotonic));
        if (feature) {
            derivedRows.push([
                `Característica derivada · ${signal.metric_name}`,
                `atual ${Number(feature.current).toPrecision(4)} ${feature.unit} · tendência ${Number(feature.trend_per_second).toPrecision(3)}/s · volatilidade ${Number(feature.volatility).toPrecision(3)} · n=${feature.sample_count} · ${Number(feature.window_seconds).toFixed(1)} s`,
            ]);
        }
        derivedRows.push([
            `Sinal normalizado · ${signal.metric_name}`,
            `${(Number(signal.value) * 100).toFixed(1)}% · ${signal.status.toLowerCase()} · ${signal.source} · idade ${signalAge.toFixed(2)} s · confiança ${Number(signal.confidence).toFixed(2)}`,
        ]);
    }
    renderRows('mapping-derived', derivedRows.length ? derivedRows : [['Características e sinais', 'aguardando fonte AVAILABLE']]);

    const dimensionRows = dimensions.map((dimension) => {
        const label = `${dimension.name} · dimensão musical · ${String(dimension.status).toLowerCase()}`;
        const value = dimension.value === null
            ? 'sem valor'
            : `${(Number(dimension.value) * 100).toFixed(1)}%`;
        const sources = [...new Set((dimension.contributions || []).map((item) => item.metric_name))];
        const sourceLabel = sources.length ? sources.join(', ') : 'sem fonte elegível';
        const applied = dimension.consumed_by_composer
            ? (dimension.status === 'AVAILABLE' ? 'aplicado ao compositor' : 'não aplicado nesta atualização')
            : 'diagnóstico, ainda não consumido';
        const freshness = dimension.age_seconds === null
            ? 'sem medição'
            : `medida há ${Number(dimension.age_seconds).toFixed(2)} s`;
        const window = dimension.window_seconds
            ? ` · janela efetiva ${Number(dimension.window_seconds).toFixed(1)} s`
            : '';
        return [label, `${value} · confiança ${Number(dimension.confidence).toFixed(2)} · ${applied} · ${freshness}${window} · ${sourceLabel}`];
    });
    renderRows('mapping-dimensions', dimensionRows.length ? dimensionRows : [['Dimensões', 'aguardando']]);

    const reasons = new Map();
    for (const rejection of mapping.rejections || []) {
        reasons.set(rejection.reason, (reasons.get(rejection.reason) || 0) + 1);
    }
    const rejectionRows = [...reasons.entries()].map(([reason, count]) => [
        `Elegibilidade · ${reason}`,
        `${count} amostra(s) descartada(s); nenhum zero substituto foi criado`,
    ]);
    renderRows('mapping-rejections', rejectionRows.slice(0, 12));
}

async function fetchStats() {
    if (requestPending) return;
    requestPending = true;
    try {
        const response = await fetch('/api/stats', { headers: { Accept: 'application/json' } });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        updateUI(await response.json());
    } catch (error) {
        console.error('Erro ao buscar snapshots:', error);
        text('uptime', 'API indisponível');
        text('last-update', `Dados indisponíveis: ${error.message}`);
    } finally {
        requestPending = false;
    }
}

function initChart() {
    cpuCanvas = document.getElementById('cpuChart');
    cpuContext = cpuCanvas.getContext('2d');
    drawCpuChart();
}

function drawCpuChart() {
    if (!cpuCanvas || !cpuContext) return;
    const bounds = cpuCanvas.getBoundingClientRect();
    if (!bounds.width || !bounds.height) return;
    const pixelRatio = window.devicePixelRatio || 1;
    cpuCanvas.width = Math.round(bounds.width * pixelRatio);
    cpuCanvas.height = Math.round(bounds.height * pixelRatio);
    cpuContext.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0);
    cpuContext.clearRect(0, 0, bounds.width, bounds.height);
    cpuContext.strokeStyle = 'rgba(255, 255, 255, 0.08)';
    [0.25, 0.5, 0.75].forEach((fraction) => {
        const y = bounds.height * fraction;
        cpuContext.beginPath();
        cpuContext.moveTo(0, y);
        cpuContext.lineTo(bounds.width, y);
        cpuContext.stroke();
    });
    if (cpuHistory.length === 0) return;
    cpuContext.beginPath();
    cpuHistory.forEach((value, index) => {
        const x = (index / Math.max(1, cpuHistory.length - 1)) * bounds.width;
        const y = bounds.height - (value / 100) * bounds.height;
        if (index === 0) cpuContext.moveTo(x, y);
        else cpuContext.lineTo(x, y);
    });
    cpuContext.strokeStyle = '#00f2ff';
    cpuContext.lineWidth = 2;
    cpuContext.stroke();
}

window.onload = () => {
    initChart();
    fetchStats();
    window.setInterval(fetchStats, 1000);
};

window.addEventListener('resize', drawCpuChart);
