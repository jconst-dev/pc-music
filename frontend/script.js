// State management
let cpuChart;
let cpuHistory = Array(30).fill(0);
let lastNetIO = null;
let lastCpuStats = null;
let lastUpdate = Date.now();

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
        document.getElementById('cpu-flow').innerText = `${(flow / 1000).toFixed(1)}k Op/s`;
        document.getElementById('cpu-flow-detail').innerText = `${Math.round(flow)} ops/sec`;
        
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

    // Fluxo de RAM (Simulado por atividade)
    document.getElementById('ram-flow-detail').innerText = `${(ram.percent * 0.8).toFixed(1)} GB/s (Estimado)`;
    const ramSpeed = Math.max(0.1, 2 - (ram.percent / 50));
    document.getElementById('ram-particle').style.animationDuration = `${ramSpeed}s`;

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
        document.getElementById('net-down').innerText = `${downSpeed.toFixed(2)} MB/s`;
        document.getElementById('net-up').innerText = `${upSpeed.toFixed(2)} MB/s`;
    }
    lastNetIO = net;
    document.getElementById('net-conn').innerText = data.network.connections_count;
}

function updateCpuChart(value) {
    cpuHistory.push(value);
    cpuHistory.shift();
    cpuChart.update();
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

// Initialize Chart.js
function initChart() {
    const ctx = document.getElementById('cpuChart').getContext('2d');
    cpuChart = new Chart(ctx, {
        type: 'line',
        data: {
            labels: Array(30).fill(''),
            datasets: [{
                label: 'CPU Usage',
                data: cpuHistory,
                borderColor: '#00f2ff',
                backgroundColor: 'rgba(0, 242, 255, 0.1)',
                borderWidth: 2,
                fill: true,
                tension: 0.4,
                pointRadius: 0
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { display: false } },
            scales: {
                x: { display: false },
                y: {
                    min: 0,
                    max: 100,
                    grid: { color: 'rgba(255, 255, 255, 0.05)' },
                    ticks: { display: false }
                }
            }
        }
    });
}

// Binary Stream Logic
function startBinaryStreams() {
    const consoles = {
        cpu: { el: document.getElementById('cpu-binary'), color: '#00ff88' },
        ram: { el: document.getElementById('ram-binary'), color: '#7000ff' },
        gpu: { el: document.getElementById('gpu-binary'), color: '#ff0055' }
    };

    Object.entries(consoles).forEach(([key, config]) => {
        setInterval(() => {
            const cpuTotal = parseFloat(document.getElementById('cpu-total').innerText) || 10;
            const ramPercent = parseFloat(document.getElementById('ram-percent').innerText) || 10;
            const gpuPercent = parseFloat(document.getElementById('gpu-util')?.innerText) || 10;
            
            // Determina velocidade baseada no componente
            let speedFactor = 1;
            if (key === 'cpu') speedFactor = cpuTotal;
            else if (key === 'ram') speedFactor = ramPercent;
            else if (key === 'gpu') speedFactor = gpuPercent;

            const interval = Math.max(50, 1000 - (speedFactor * 10));
            
            // Só gera se o elemento estiver visível
            if (config.el && config.el.offsetParent !== null) {
                const line = document.createElement('div');
                line.className = 'binary-line';
                line.style.color = config.color;
                
                let binary = '';
                for(let i = 0; i < 4; i++) {
                    const byte = Math.floor(Math.random() * 256).toString(2).padStart(8, '0');
                    binary += byte + ' ';
                }
                
                line.innerHTML = `[${key.toUpperCase()}] ${binary}`;
                config.el.appendChild(line);
                
                if (config.el.childNodes.length > 5) {
                    config.el.removeChild(config.el.firstChild);
                }
            }
        }, 150); // Tick base constante, mas com amostragem variável
    });
}

// Run
window.onload = () => {
    initChart();
    fetchStats();
    startBinaryStreams();
    setInterval(fetchStats, 1000);
};
