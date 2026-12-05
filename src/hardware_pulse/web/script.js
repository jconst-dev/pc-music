let cpuHistory = Array(30).fill(0);
let lastNetIO = null;
let lastCpuStats = null;
let lastUpdate = null;
let cpuCanvas;
let cpuContext;

function text(id, value) {
    const element = document.getElementById(id);
    if (element) element.textContent = String(value);
}

function numberOrNull(value) {
    if (value === null || value === undefined || value === '') return null;
    const number = Number(value);
    return Number.isFinite(number) ? number : null;
}

function percentage(value) {
    const number = numberOrNull(value);
    return number === null ? 0 : Math.max(0, Math.min(100, number));
}

function makeElement(tag, className, label) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (label !== undefined) element.textContent = String(label);
    return element;
}

async function fetchStats() {
    try {
        const response = await fetch('/api/stats', { headers: { Accept: 'application/json' } });
        if (!response.ok) {
            let detail = `HTTP ${response.status}`;
            try {
                const body = await response.json();
                if (body.detail) detail = body.detail;
            } catch (_) {
                // Keep the HTTP status when the response has no JSON body.
            }
            throw new Error(detail);
        }
        updateUI(await response.json());
    } catch (error) {
        console.error('Erro ao buscar estatísticas:', error);
        text('uptime', 'Status: Offline');
        text('last-update', `Dados indisponíveis: ${error.message}`);
    }
}

function updateUI(data) {
    if (!data || !data.cpu || !data.memory || !data.disk || !data.network) {
        throw new Error('A API retornou um snapshot incompleto.');
    }

    const music = data.music;
    text('last-update', music
        ? `Estado: ${music.state} | Acorde: ${music.current_chord}`
        : 'Estado musical indisponível');
    text('uptime', music
        ? `Status: Online | Tensão musical: ${Math.round(music.tension)}%`
        : 'Status: Online | Estado musical indisponível');

    const cpu = data.cpu;
    const cpuTotal = numberOrNull(cpu.total_percent);
    text('cpu-total', cpuTotal === null ? 'indisponível' : `${cpuTotal.toFixed(1)}%`);
    text('cpu-model', `Cores: ${cpu.count_logical ?? '--'} (L) / ${cpu.count_physical ?? '--'} (P)`);

    const now = performance.now();
    const elapsed = lastUpdate === null ? 0 : (now - lastUpdate) / 1000;
    const cpuStats = cpu.stats;
    if (lastCpuStats && cpuStats && elapsed > 0) {
        const contextCurrent = numberOrNull(cpuStats.ctx_switches);
        const contextPrevious = numberOrNull(lastCpuStats.ctx_switches);
        const interruptCurrent = numberOrNull(cpuStats.interrupts);
        const interruptPrevious = numberOrNull(lastCpuStats.interrupts);
        const validCounters = contextCurrent !== null && contextPrevious !== null
            && interruptCurrent !== null && interruptPrevious !== null;
        const contextDelta = validCounters ? contextCurrent - contextPrevious : null;
        const interruptDelta = validCounters ? interruptCurrent - interruptPrevious : null;
        const eventRate = (contextDelta + interruptDelta) / elapsed;
        const validRate = validCounters && Number.isFinite(eventRate)
            && contextDelta >= 0 && interruptDelta >= 0;
        text('cpu-flow', validRate ? `${(eventRate / 1000).toFixed(1)}k events/s` : 'indisponível');
        text('cpu-flow-detail', validRate ? `${Math.round(eventRate)} events/s` : 'indisponível');
        if (validRate) {
            const speed = Math.max(0.1, 2 - (eventRate / 500000));
            document.getElementById('cpu-particle').style.animationDuration = `${speed}s`;
        }
    } else {
        text('cpu-flow', 'indisponível');
        text('cpu-flow-detail', 'aguardando contadores');
    }
    lastCpuStats = cpuStats || null;
    lastUpdate = now;

    if (cpuTotal === null) {
        text('cpu-total', 'indisponível');
    } else {
        updateCpuChart(cpuTotal);
    }
    updateCpuCores(Array.isArray(cpu.per_core_percent) ? cpu.per_core_percent : []);

    const ram = data.memory.virtual;
    if (ram) {
        const ramPercent = numberOrNull(ram.percent);
        text('ram-percent', ramPercent === null ? 'indisponível' : `${Math.round(ramPercent)}%`);
        text('ram-used', formatBytes(ram.used));
        text('ram-available', formatBytes(ram.available));
        text('ram-total', formatBytes(ram.total));
        document.getElementById('ram-progress').style.strokeDasharray = `${percentage(ramPercent)}, 100`;
    }
    text('ram-flow-detail', 'indisponível: contador não coletado');
    updateRamSlots(data.memory.slots);

    updateGpu(data.gpu);
    updateDisks(data.disk.usage);
    updateNetwork(data.network.io_counters);
    text('net-conn', data.network.connections_count ?? 'indisponível');
}

function formatBytes(value) {
    const number = numberOrNull(value);
    return number === null ? 'indisponível' : `${(number / (1024 ** 3)).toFixed(1)} GB`;
}

function updateRamSlots(slots) {
    const container = document.getElementById('ram-slots-container');
    const items = [];
    if (Array.isArray(slots)) {
        slots.forEach((slot, index) => {
            const row = makeElement('div', 'stat-item ram-slot-item');
            const locator = makeElement('span', '', `Pente ${index + 1} (${slot.DeviceLocator ?? 'local não informado'})`);
            const capacity = numberOrNull(slot.Capacity);
            const speed = numberOrNull(slot.Speed);
            const details = capacity === null
                ? 'capacidade indisponível'
                : `${(capacity / (1024 ** 3)).toFixed(0)} GB${speed === null ? '' : ` @ ${speed} MHz`}`;
            row.append(locator, makeElement('span', '', details));
            items.push(row);
        });
    }
    container.replaceChildren(...items);
}

function updateGpu(gpus) {
    const section = document.getElementById('gpu-section');
    section.style.display = 'block';
    if (!Array.isArray(gpus) || gpus.length === 0) {
        text('gpu-name', 'Indisponível');
        text('gpu-util', '--');
        text('gpu-temp', '--');
        text('vram-used', '--');
        text('vram-total', '--');
        document.getElementById('vram-fill').style.width = '0%';
        return;
    }

    const gpu = gpus[0];
    const utilization = numberOrNull(gpu.utilization?.gpu);
    const temperature = numberOrNull(gpu.temperature);
    const used = numberOrNull(gpu.memory?.used);
    const total = numberOrNull(gpu.memory?.total);
    text('gpu-name', gpu.name ?? 'Nome indisponível');
    text('gpu-util', utilization === null ? 'indisponível' : `${utilization}%`);
    text('gpu-temp', temperature === null ? 'indisponível' : `${temperature}°C`);
    text('vram-used', formatBytes(used));
    text('vram-total', formatBytes(total));
    const fill = total && used !== null ? percentage((used / total) * 100) : 0;
    document.getElementById('vram-fill').style.width = `${fill}%`;
}

function updateDisks(usage) {
    const container = document.getElementById('disk-list');
    const rows = [];
    if (usage && typeof usage === 'object') {
        Object.entries(usage).forEach(([mount, disk]) => {
            const item = makeElement('div', 'disk-item');
            const info = makeElement('div', 'disk-info');
            const used = numberOrNull(disk.used);
            const total = numberOrNull(disk.total);
            const usedText = used === null ? 'indisponível' : `${(used / (1024 ** 3)).toFixed(0)} GB`;
            const totalText = total === null ? 'indisponível' : `${(total / (1024 ** 3)).toFixed(0)} GB`;
            info.append(makeElement('span', '', mount), makeElement('span', '', `${usedText} / ${totalText}`));

            const progress = makeElement('div', 'progress-bar');
            const fill = makeElement('div', 'progress-fill');
            fill.style.width = `${percentage(disk.percent)}%`;
            progress.append(fill);
            item.append(info, progress);
            rows.push(item);
        });
    }
    container.replaceChildren(...rows);
}

function updateNetwork(network) {
    const received = numberOrNull(network?.bytes_recv);
    const sent = numberOrNull(network?.bytes_sent);
    if (!lastNetIO || received === null || sent === null) {
        text('net-down', 'indisponível');
        text('net-up', 'indisponível');
    } else {
        const receivedDelta = received - lastNetIO.bytes_recv;
        const sentDelta = sent - lastNetIO.bytes_sent;
        const valid = receivedDelta >= 0 && sentDelta >= 0;
        text('net-down', valid ? `${(receivedDelta / (1024 ** 2)).toFixed(2)} MB entre atualizações` : 'indisponível (contador reiniciado)');
        text('net-up', valid ? `${(sentDelta / (1024 ** 2)).toFixed(2)} MB entre atualizações` : 'indisponível (contador reiniciado)');
    }
    lastNetIO = received === null || sent === null ? null : { bytes_recv: received, bytes_sent: sent };
}

function updateCpuChart(value) {
    cpuHistory.push(percentage(value));
    cpuHistory.shift();
    drawCpuChart();
}

function updateCpuCores(cores) {
    const container = document.getElementById('cpu-cores');
    const bars = cores.map((value) => {
        const bar = makeElement('div', 'core-bar');
        const fill = makeElement('div', 'core-fill');
        fill.style.height = `${percentage(value)}%`;
        bar.append(fill);
        return bar;
    });
    container.replaceChildren(...bars);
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
    cpuContext.strokeStyle = 'rgba(255, 255, 255, 0.06)';
    cpuContext.lineWidth = 1;
    [0.25, 0.5, 0.75].forEach((fraction) => {
        const y = bounds.height * fraction;
        cpuContext.beginPath();
        cpuContext.moveTo(0, y);
        cpuContext.lineTo(bounds.width, y);
        cpuContext.stroke();
    });

    const points = cpuHistory.map((value, index) => ({
        x: (index / (cpuHistory.length - 1)) * bounds.width,
        y: bounds.height - (percentage(value) / 100) * bounds.height,
    }));
    const fill = cpuContext.createLinearGradient(0, 0, 0, bounds.height);
    fill.addColorStop(0, 'rgba(0, 242, 255, 0.2)');
    fill.addColorStop(1, 'rgba(0, 242, 255, 0)');

    cpuContext.beginPath();
    cpuContext.moveTo(points[0].x, bounds.height);
    points.forEach((point) => cpuContext.lineTo(point.x, point.y));
    cpuContext.lineTo(points[points.length - 1].x, bounds.height);
    cpuContext.closePath();
    cpuContext.fillStyle = fill;
    cpuContext.fill();

    cpuContext.beginPath();
    points.forEach((point, index) => {
        if (index === 0) cpuContext.moveTo(point.x, point.y);
        else cpuContext.lineTo(point.x, point.y);
    });
    cpuContext.strokeStyle = '#00f2ff';
    cpuContext.lineWidth = 2;
    cpuContext.stroke();
}

window.onload = () => {
    initChart();
    fetchStats();
    setInterval(fetchStats, 1000);
};

window.addEventListener('resize', drawCpuChart);
