import { get, Poller, send } from './api.js';
import { byId, feedback, fmt, setText } from './dom.js';
import { HISTORY_CHARTS, createHardware } from './views/hardware.js';
import { createAudio } from './views/audio.js';
import { createDiagnostics } from './views/diagnostics.js';
import { createMapping } from './views/mapping.js';
import { createMixer } from './views/mixer.js';
import { createOverview } from './views/overview.js';
import { createSettings, loadPolling } from './views/settings.js';
import { createStudio } from './views/studio.js';
import { createRecordings } from './views/recordings.js';

const store = {
    connection: 'conectando',
    state: null,
    music: null,
    telemetry: null,
    history: null,
    mixer: null,
    events: null,
    scope: null,
    audioEngine: null,
    performance: null,
    settings: null,
    catalog: null,
    diagnosticSession: null,
};

const pollers = {};
const pollerStatus = () => Object.values(pollers).map((p) => p.status());
const refreshAll = () => Object.values(pollers).forEach((p) => p.refresh());
const getCatalog = () => store.catalog;

const views = {
    overview: createOverview(),
    hardware: createHardware({ requestHistory: () => pollers.history?.refresh() }),
    studio: createStudio({ refresh: refreshAll, getCatalog }),
    mapping: createMapping(),
    mixer: createMixer({ refresh: refreshAll, getCatalog }),
    audio: createAudio({ refresh: refreshAll }),
    recordings: createRecordings({ refresh: refreshAll }),
    diagnostics: createDiagnostics({ refresh: refreshAll, pollerStatus }),
    settings: createSettings({ applyPolling }),
};

let current = 'overview';
const visible = (...names) => () => names.includes(current);

function render() {
    try {
        views[current].update(store);
    } catch (error) {
        console.error(`Falha ao renderizar ${current}:`, error);
    }
    renderControlBar();
}

function show(name) {
    if (!views[name]) name = 'overview';
    current = name;
    for (const [key, view] of Object.entries(views)) view.root.hidden = key !== name;
    for (const link of document.querySelectorAll('[data-view]')) {
        if (link.dataset.view === name) link.setAttribute('aria-current', 'page');
        else link.removeAttribute('aria-current');
    }
    setText(byId('view-title'), views[name].title);
    document.title = `${views[name].title} · Hardware Pulse`;
    views[name].onShow?.();
    refreshAll();
    render();
}

// ---------------------------------------------------------------- control bar

const PLAYBACK_LABEL = { playing: 'Tocando', paused: 'Pausado', stopped: 'Parado', error: 'Erro', initializing: 'Iniciando' };

function renderControlBar() {
    const playback = store.state?.playback;
    const state = playback?.state ?? 'desconhecido';
    const badge = byId('engine-state');
    badge.className = `badge state-${state}`;
    setText(badge, PLAYBACK_LABEL[state] ?? state);
    byId('btn-play').disabled = !playback || state === 'playing';
    byId('btn-pause').disabled = !playback || state !== 'playing';
    byId('btn-stop').disabled = !playback || state === 'stopped';
    byId('btn-new').disabled = !store.state?.features?.longform;
    const controls = store.state?.audio_controls;
    const volume = byId('master-volume');
    if (controls && document.activeElement !== volume) {
        volume.max = controls.master_volume_range[1];
        volume.value = controls.master_volume;
        setText(byId('master-volume-value'), fmt(controls.master_volume, 2));
    }
    const mute = byId('btn-mute');
    mute.setAttribute('aria-pressed', String(Boolean(controls?.muted)));
    setText(mute, controls?.muted ? 'Mudo' : 'Som');
    mute.disabled = !controls;
    volume.disabled = !controls;
    const audio = store.state?.audio;
    setText(byId('audio-state'), audio ? `áudio ${audio.state}${audio.failure ? ` · ${audio.failure}` : ''}` : 'áudio —');
    const genre = store.state?.genre;
    setText(byId('now-playing'), genre?.label ? `${genre.label} · ${store.state.bpm ?? '—'} BPM` : `${store.state?.composition_mode ?? ''}`);
    const conn = byId('connection');
    conn.className = `connection ${store.connection === 'online' ? 'ok' : 'bad'}`;
    setText(conn, store.connection);
}

async function playback(action) {
    const out = byId('control-feedback');
    feedback(out, `${action}…`);
    try {
        const result = await send('/api/playback', 'POST', { action });
        store.state = { ...(store.state || {}), playback: result };
        feedback(out, `backend confirmou: ${PLAYBACK_LABEL[result.state] ?? result.state}`, 'ok');
        render();
        pollers.state.refresh();
    } catch (error) {
        feedback(out, `não aplicado: ${error.message}`, 'bad');
    }
}

function setupControlBar() {
    byId('btn-play').addEventListener('click', () => playback(store.state?.playback?.state === 'paused' ? 'resume' : 'play'));
    byId('btn-pause').addEventListener('click', () => playback('pause'));
    byId('btn-stop').addEventListener('click', () => playback('stop'));
    byId('btn-new').addEventListener('click', async () => {
        const out = byId('control-feedback');
        try {
            const result = await send('/api/longform/new-composition', 'POST');
            feedback(out, `nova composição a partir do passo ${result.applies_from_step ?? '—'}`, 'ok');
            refreshAll();
        } catch (error) {
            feedback(out, `não aplicado: ${error.message}`, 'bad');
        }
    });
    const volume = byId('master-volume');
    volume.addEventListener('input', () => setText(byId('master-volume-value'), Number(volume.value).toFixed(2)));
    volume.addEventListener('change', () => master({ volume: Number(volume.value) }));
    byId('btn-mute').addEventListener('click', () => master({ muted: !store.state?.audio_controls?.muted }));
    for (const link of document.querySelectorAll('[data-view]')) {
        link.addEventListener('click', (event) => {
            event.preventDefault();
            window.location.hash = link.dataset.view;
        });
    }
    window.addEventListener('hashchange', () => show(window.location.hash.slice(1)));
    document.addEventListener('keydown', (event) => {
        if (event.target.closest('input, select, textarea')) return;
        if (event.code === 'Space' && !event.target.closest('button, a')) {
            event.preventDefault();
            const state = store.state?.playback?.state;
            playback(state === 'playing' ? 'pause' : state === 'paused' ? 'resume' : 'play');
        }
    });
}

async function master(body) {
    const out = byId('control-feedback');
    try {
        const controls = await send('/api/audio/master', 'PUT', body);
        store.state = { ...(store.state || {}), audio_controls: controls };
        feedback(out, `volume ${fmt(controls.master_volume, 2)}${controls.muted ? ' · mudo' : ''} (confirmado)`, 'ok');
        render();
    } catch (error) {
        feedback(out, `volume não aplicado: ${error.message}`, 'bad');
    }
}

// ---------------------------------------------------------------- pollers

function poller(name, fetcher, key, interval, onlyWhen) {
    pollers[name] = new Poller(name, fetcher, {
        interval,
        onlyWhen,
        onData: (data) => {
            store[key] = data;
            if (name === 'state') store.connection = 'online';
            render();
        },
        onError: (error, failures) => {
            if (name === 'state') {
                store.connection = error.status === 0 ? `offline (tentativa ${failures})` : `erro: ${error.message}`;
                render();
            }
        },
    });
}

function applyPolling(intervals) {
    for (const [name, ms] of Object.entries(intervals)) pollers[name]?.setInterval(ms);
}

function setupPollers() {
    const ms = loadPolling();
    const historyMetrics = [...new Set(HISTORY_CHARTS.flatMap((c) => c.metrics))].join(',');
    poller('state', () => get('/api/state'), 'state', ms.state);
    poller('music', () => get('/api/stats?telemetry=false&compact=true&sections=music,genre,longform,musical_mapping,audio_diagnostics', 6000), 'music', ms.music, visible('overview', 'studio', 'mapping', 'diagnostics'));
    poller('telemetry', () => get('/api/telemetry/current'), 'telemetry', ms.telemetry, visible('overview', 'hardware'));
    poller('history', () => get(`/api/telemetry/history?metrics=${encodeURIComponent(historyMetrics)}&points=300`), 'history', ms.history, visible('hardware', 'overview'));
    poller('mixer', () => get('/api/mixer'), 'mixer', ms.mixer, visible('mixer'));
    poller('events', () => get('/api/events?limit=256'), 'events', ms.events, visible('studio'));
    poller('scope', () => get('/api/audio/scope'), 'scope', ms.scope, visible('audio'));
    poller('audioEngine', () => get('/api/audio/engine'), 'audioEngine', ms.performance, visible('audio'));
    poller('performance', () => get('/api/performance'), 'performance', ms.performance, visible('diagnostics'));
    poller('diagnostics', () => get('/api/audio/diagnostics/session'), 'diagnosticSession', ms.diagnostics,
        () => current === 'diagnostics' && Boolean(store.state?.features?.audio_diagnostics));
    for (const p of Object.values(pollers)) p.start();
    get('/api/catalog', 8000).then((data) => { store.catalog = data; render(); }).catch((error) => console.warn('catálogo indisponível', error));
    get('/api/settings').then((data) => { store.settings = data; render(); }).catch((error) => console.warn('configuração indisponível', error));
}

function mount() {
    const main = byId('views');
    for (const view of Object.values(views)) {
        view.root.hidden = true;
        main.append(view.root);
    }
    setupControlBar();
    setupPollers();
    show(window.location.hash.slice(1) || 'overview');
}

mount();
