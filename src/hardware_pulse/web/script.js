// State management
let cpuHistory = Array(30).fill(0);
let lastNetIO = null;
let lastCpuStats = null;
let lastUpdate = Date.now();
let cpuCanvas;
let cpuContext;

async function fetchStats() {
    try {
        const response = await fetch('/api/stats');
        const data = await response.json();
        updateUI(data);
    } catch (error) {
        console.error("Erro ao buscar estatísticas:", error);
        document.getElementById('uptime').innerText = "Status: Offline";
    }
}

function updateUI(data) {
    // Update Header
    const music = data.music || { state: 'OFFLINE', chord: '--', tension: 0 };
    document.getElementById('last-update').innerText = `Mood: ${music.state} | Acorde: ${music.chord}`;
    document.getElementById('uptime').innerText = `Tensão Musical: ${Math.round(music.tension)}%`;

    // CPU Section
    const cpuTotal = data.cpu.total_percent;
    document.getElementById('cpu-total').innerText = `${cpuTotal.toFixed(1)}%`;
    document.getElementById('cpu-model').innerText = `Cores: ${data.cpu.count_logical} (L) / ${data.cpu.count_physical} (P)`;

    // Cálculo de Fluxo de Processamento (Context Switches + Interrupts)
    const now = Date.now();
    const dt = (now - lastUpdate) / 1000;
    if (lastCpuStats && dt > 0) {
        const dCtx = data.cpu.stats.ctx_switches - lastCpuStats.ctx_switches;
        const dInt = data.cpu.stats.interrupts - lastCpuStats.interrupts;
        const flow = (dCtx + dInt) / dt;
        const hasCounters = Number.isFinite(flow) && flow >= 0;
        document.getElementById('cpu-flow').innerText = hasCounters
            ? `${(flow / 1000).toFixed(1)}k events/s`
            : 'indisponível';
        document.getElementById('cpu-flow-detail').innerText = hasCounters
            ? `${Math.round(flow)} events/sec`
            : 'indisponível';
        
        // Ajusta velocidade da animação baseada no fluxo
        const speed = Math.max(0.1, 2 - (flow / 500000)); 
        document.getElementById('cpu-particle').style.animationDuration = `${speed}s`;
    }
    lastCpuStats = data.cpu.stats;
    lastUpdate = now;

    updateCpuChart(cpuTotal);
    updateCpuCores(data.cpu.per_core_percent);

    // RAM Section
    const ram = data.memory.virtual;
    document.getElementById('ram-percent').innerText = `${Math.round(ram.percent)}%`;
    document.getElementById('ram-used').innerText = `${(ram.used / (1024**3)).toFixed(1)} GB`;
    document.getElementById('ram-available').innerText = `${(ram.available / (1024**3)).toFixed(1)} GB`;
    document.getElementById('ram-total').innerText = `${(ram.total / (1024**3)).toFixed(1)} GB`;
    
    const circle = document.getElementById('ram-progress');
    circle.style.strokeDasharray = `${ram.percent}, 100`;

    // O coletor atual não mede largura de banda da memória.

    // RAM Slots
    const slotsContainer = document.getElementById('ram-slots-container');
    slotsContainer.innerHTML = '';
    if (data.memory.slots && data.memory.slots.length > 0) {
        data.memory.slots.forEach((slot, index) => {
            const sizeGB = (slot.Capacity / (1024**3)).toFixed(0);
            slotsContainer.innerHTML += `
                <div class="stat-item" style="border-bottom: 1px dashed rgba(255,255,255,0.1); color: var(--accent-blue);">
                    <span>Pente ${index + 1} (${slot.DeviceLocator})</span>
                    <span>${sizeGB}GB @ ${slot.Speed}MHz</span>
                </div>
            `;
        });
    }

    // GPU Section
    const gpuSection = document.getElementById('gpu-section');
    if (data.gpu && data.gpu.length > 0) {
        gpuSection.style.display = 'block';
        const gpu = data.gpu[0];
        document.getElementById('gpu-name').innerText = gpu.name;
        document.getElementById('gpu-util').innerText = `${gpu.utilization.gpu}%`;
        document.getElementById('gpu-temp').innerText = `${gpu.temperature}°C`;
        
        const vramUsed = (gpu.memory.used / (1024**3)).toFixed(1);
        const vramTotal = (gpu.memory.total / (1024**3)).toFixed(1);
        document.getElementById('vram-used').innerText = `${vramUsed} GB`;
        document.getElementById('vram-total').innerText = `${vramTotal} GB`;
        document.getElementById('vram-fill').style.width = `${(gpu.memory.used / gpu.memory.total) * 100}%`;
    } else {
        gpuSection.style.display = 'none';
    }

    // Disk Section
    const diskList = document.getElementById('disk-list');
    diskList.innerHTML = '';
    Object.entries(data.disk.usage).forEach(([mount, usage]) => {
        const percent = usage.percent;
        const used = (usage.used / (1024**3)).toFixed(0);
        const total = (usage.total / (1024**3)).toFixed(0);
        
        diskList.innerHTML += `
            <div class="disk-item">
                <div class="disk-info">
                    <span>${mount}</span>
                    <span>${used}GB / ${total}GB</span>
                </div>
                <div class="progress-bar">
                    <div class="progress-fill" style="width: ${percent}%"></div>
                </div>
            </div>
        `;
    });

    // Network Section
    const net = data.network.io_counters;
    if (lastNetIO) {
        const downSpeed = (net.bytes_recv - lastNetIO.bytes_recv) / 1024 / 1024;
        const upSpeed = (net.bytes_sent - lastNetIO.bytes_sent) / 1024 / 1024;
        document.getElementById('net-down').innerText = Number.isFinite(downSpeed) && downSpeed >= 0
            ? `${downSpeed.toFixed(2)} MB entre atualizações`
            : 'indisponível (contador reiniciado)';
        document.getElementById('net-up').innerText = Number.isFinite(upSpeed) && upSpeed >= 0
            ? `${upSpeed.toFixed(2)} MB entre atualizações`
            : 'indisponível (contador reiniciado)';
    }
    lastNetIO = net;
    document.getElementById('net-conn').innerText = data.network.connections_count;
}

function updateCpuChart(value) {
    cpuHistory.push(value);
    cpuHistory.shift();
    drawCpuChart();
}

function updateCpuCores(cores) {
    const container = document.getElementById('cpu-cores');
    container.innerHTML = '';
    cores.forEach(percent => {
        container.innerHTML += `
            <div class="core-bar">
                <div class="core-fill" style="height: ${percent}%"></div>
            </div>
        `;
    });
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
        y: bounds.height - (Math.max(0, Math.min(100, value)) / 100) * bounds.height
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

// Run
window.onload = () => {
    initChart();
    fetchStats();
    setInterval(fetchStats, 1000);
};

window.addEventListener('resize', drawCpuChart);
