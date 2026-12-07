// Canvas charts. Buffers are bounded; missing values are drawn as gaps
// (never interpolated or replaced by zero).

const COLORS = {
    grid: 'rgba(148, 163, 184, 0.14)',
    axis: '#64748b',
    text: '#94a3b8',
    gap: 'rgba(248, 113, 113, 0.10)',
};

export const PALETTE = ['#38bdf8', '#a78bfa', '#34d399', '#fbbf24', '#f472b6', '#fb923c', '#2dd4bf', '#e879f9'];

function prepare(canvas) {
    const ratio = window.devicePixelRatio || 1;
    const width = canvas.clientWidth || canvas.width;
    const height = canvas.clientHeight || canvas.height;
    if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
        canvas.width = Math.round(width * ratio);
        canvas.height = Math.round(height * ratio);
    }
    const context = canvas.getContext('2d');
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.clearRect(0, 0, width, height);
    return { context, width, height };
}

/** Fixed-capacity ring of {t, v} points (v may be null). */
export class SeriesBuffer {
    constructor(capacity = 300) {
        this.capacity = capacity;
        this.points = [];
    }

    push(t, v) {
        this.points.push({ t, v: typeof v === 'number' && Number.isFinite(v) ? v : null });
        if (this.points.length > this.capacity) this.points.splice(0, this.points.length - this.capacity);
    }

    replace(points) {
        this.points = points.slice(-this.capacity).map((p) => ({
            t: p.t, v: typeof p.v === 'number' && Number.isFinite(p.v) ? p.v : null,
        }));
    }
}

/**
 * Line chart. ``series`` = [{label, buffer, color}], x is seconds relative to
 * now (negative). Nulls break the line and shade the gap.
 */
export function drawLines(canvas, series, { min = 0, max, unit = '', span } = {}) {
    const { context, width, height } = prepare(canvas);
    const pad = { l: 40, r: 8, t: 8, b: 18 };
    const all = series.flatMap((s) => s.buffer.points);
    const values = all.map((p) => p.v).filter((v) => v !== null);
    const ts = all.map((p) => p.t);
    const top = max ?? (values.length ? Math.max(...values, min + 1e-9) * 1.1 : 1);
    const tMin = span ? -span : (ts.length ? Math.min(...ts) : -60);
    const tMax = 0;
    const x = (t) => pad.l + ((t - tMin) / Math.max(1e-9, tMax - tMin)) * (width - pad.l - pad.r);
    const y = (v) => height - pad.b - ((v - min) / Math.max(1e-9, top - min)) * (height - pad.t - pad.b);

    context.font = '10px system-ui, sans-serif';
    context.fillStyle = COLORS.text;
    context.strokeStyle = COLORS.grid;
    for (let i = 0; i <= 4; i += 1) {
        const value = min + ((top - min) * i) / 4;
        const py = y(value);
        context.beginPath();
        context.moveTo(pad.l, py);
        context.lineTo(width - pad.r, py);
        context.stroke();
        context.fillText(`${formatTick(value)}${unit}`, 2, py + 3);
    }
    context.fillText(`${Math.round(tMin)} s`, pad.l, height - 4);
    context.fillText('agora', width - pad.r - 30, height - 4);

    if (!values.length) {
        context.fillStyle = COLORS.text;
        context.fillText('sem amostras disponíveis', width / 2 - 60, height / 2);
        return;
    }
    for (const [index, item] of series.entries()) {
        const color = item.color || PALETTE[index % PALETTE.length];
        context.strokeStyle = color;
        context.lineWidth = 1.6;
        let drawing = false;
        let gapStart = null;
        context.beginPath();
        for (const point of item.buffer.points) {
            if (point.t < tMin) continue;
            if (point.v === null) {
                if (drawing) context.stroke();
                drawing = false;
                if (gapStart === null) gapStart = point.t;
                continue;
            }
            if (gapStart !== null) {
                context.save();
                context.fillStyle = COLORS.gap;
                context.fillRect(x(gapStart), pad.t, Math.max(1, x(point.t) - x(gapStart)), height - pad.t - pad.b);
                context.restore();
                gapStart = null;
            }
            if (!drawing) {
                context.beginPath();
                context.moveTo(x(point.t), y(point.v));
                drawing = true;
            } else {
                context.lineTo(x(point.t), y(point.v));
            }
        }
        if (drawing) context.stroke();
    }
}

function formatTick(value) {
    const abs = Math.abs(value);
    if (abs >= 1e9) return `${(value / 1e9).toFixed(1)}G`;
    if (abs >= 1e6) return `${(value / 1e6).toFixed(1)}M`;
    if (abs >= 1e3) return `${(value / 1e3).toFixed(1)}k`;
    return abs < 10 ? value.toFixed(2) : value.toFixed(0);
}

export function drawWaveform(canvas, waveform) {
    const { context, width, height } = prepare(canvas);
    const mid = height / 2;
    context.strokeStyle = COLORS.grid;
    context.beginPath();
    context.moveTo(0, mid);
    context.lineTo(width, mid);
    context.stroke();
    if (!waveform) return;
    const count = waveform.min.length;
    context.fillStyle = '#38bdf8';
    for (let i = 0; i < count; i += 1) {
        const px = (i / count) * width;
        const top = mid - waveform.max[i] * mid;
        const bottom = mid - waveform.min[i] * mid;
        context.fillRect(px, top, Math.max(1, width / count), Math.max(1, bottom - top));
    }
}

export function drawSpectrum(canvas, bands, { floor = -100 } = {}) {
    const { context, width, height } = prepare(canvas);
    if (!bands?.length) return;
    const barWidth = width / bands.length;
    context.font = '9px system-ui, sans-serif';
    for (const [index, band] of bands.entries()) {
        if (band.db === null) continue;
        const level = Math.max(0, Math.min(1, (band.db - floor) / -floor));
        const barHeight = level * (height - 14);
        context.fillStyle = `hsl(${200 - level * 160}, 80%, 55%)`;
        context.fillRect(index * barWidth + 1, height - 12 - barHeight, barWidth - 2, barHeight);
    }
    context.fillStyle = COLORS.text;
    context.fillText(`${Math.round(bands[0].low_hz)} Hz`, 2, height - 2);
    context.fillText(`${Math.round(bands.at(-1).high_hz / 1000)} kHz`, width - 36, height - 2);
}

/** Horizontal level meter with peak tick; dB scale from floor to 0 dBFS. */
export function drawMeter(canvas, rmsDb, peakDb, { floor = -60 } = {}) {
    const { context, width, height } = prepare(canvas);
    context.fillStyle = '#1e293b';
    context.fillRect(0, 0, width, height);
    const scale = (db) => Math.max(0, Math.min(1, (db - floor) / -floor)) * width;
    if (typeof rmsDb === 'number') {
        const gradient = context.createLinearGradient(0, 0, width, 0);
        gradient.addColorStop(0, '#22c55e');
        gradient.addColorStop(0.75, '#eab308');
        gradient.addColorStop(1, '#ef4444');
        context.fillStyle = gradient;
        context.fillRect(0, 0, scale(rmsDb), height);
    }
    if (typeof peakDb === 'number') {
        context.fillStyle = '#f8fafc';
        context.fillRect(scale(peakDb) - 1, 0, 2, height);
    }
}

/** Piano roll of events {pitch, start, duration, color, outline}. */
export function drawPianoRoll(canvas, notes, { beatsVisible = 16, startBeat = 0, nowBeat = null } = {}) {
    const { context, width, height } = prepare(canvas);
    const pitches = notes.map((n) => n.pitch);
    const low = pitches.length ? Math.min(...pitches) - 2 : 48;
    const high = pitches.length ? Math.max(...pitches) + 2 : 84;
    const rowHeight = height / Math.max(1, high - low + 1);
    const x = (beat) => ((beat - startBeat) / beatsVisible) * width;
    context.strokeStyle = COLORS.grid;
    for (let beat = Math.ceil(startBeat); beat <= startBeat + beatsVisible; beat += 1) {
        context.beginPath();
        context.moveTo(x(beat), 0);
        context.lineTo(x(beat), height);
        context.stroke();
    }
    for (const note of notes) {
        const px = x(note.start);
        const w = Math.max(2, x(note.start + note.duration) - px);
        const py = height - (note.pitch - low + 1) * rowHeight;
        if (note.outline) {
            context.strokeStyle = note.color;
            context.strokeRect(px, py, w, Math.max(2, rowHeight - 1));
        } else {
            context.fillStyle = note.color;
            context.fillRect(px, py, w, Math.max(2, rowHeight - 1));
        }
    }
    if (nowBeat !== null) {
        context.strokeStyle = '#f8fafc';
        context.beginPath();
        context.moveTo(x(nowBeat), 0);
        context.lineTo(x(nowBeat), height);
        context.stroke();
    }
}
