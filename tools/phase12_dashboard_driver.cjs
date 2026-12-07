// Keeps the real dashboard open in headless Chromium for MINUTES, rotating
// through the eight areas every 20 s. Records console errors, JS heap size and
// the dashboard's own poller health. Used by tools/phase12_session.py.
const fs = require('node:fs');
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const BASE = process.env.BASE_URL;
const MINUTES = Number(process.env.MINUTES || 30);
const OUT = process.env.OUT;
const VIEWS = ['overview', 'hardware', 'studio', 'mapping', 'mixer', 'audio', 'diagnostics', 'settings'];

let stop = false;
process.on('SIGINT', () => { stop = true; });

(async () => {
    const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined, args: ['--enable-precise-memory-info'], handleSIGINT: false, handleSIGTERM: false });
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    const errors = [];
    let requests = 0;
    let failedRequests = 0;
    page.on('console', (msg) => { if (msg.type() === 'error') errors.push(msg.text()); });
    page.on('pageerror', (error) => errors.push(`pageerror: ${error.message}`));
    page.on('requestfinished', () => { requests += 1; });
    page.on('requestfailed', () => { failedRequests += 1; });
    await page.goto(`${BASE}/`);
    const heap = [];
    const started = Date.now();
    let index = 0;
    while (!stop && Date.now() - started < MINUTES * 60000) {
        await page.click(`[data-view="${VIEWS[index % VIEWS.length]}"]`).catch(() => {});
        index += 1;
        for (let waited = 0; waited < 20 && !stop; waited += 1) await page.waitForTimeout(1000);
        const used = await page.evaluate(() => performance.memory?.usedJSHeapSize ?? null).catch(() => null);
        heap.push({ t: Math.round((Date.now() - started) / 1000), used });
        const domNodes = await page.evaluate(() => document.getElementsByTagName('*').length).catch(() => null);
        heap[heap.length - 1].dom_nodes = domNodes;
    }
    const result = {
        duration_s: Math.round((Date.now() - started) / 1000),
        view_switches: index,
        requests,
        failed_requests: failedRequests,
        console_errors: errors.slice(0, 20),
        console_error_count: errors.length,
        heap_first: heap[0] ?? null,
        heap_max: heap.reduce((m, h) => Math.max(m, h.used ?? 0), 0),
        heap_last: heap.at(-1) ?? null,
        dom_nodes_max: heap.reduce((m, h) => Math.max(m, h.dom_nodes ?? 0), 0),
        heap_samples: heap,
    };
    fs.writeFileSync(OUT, JSON.stringify(result, null, 2));
    await browser.close();
})().catch((error) => {
    fs.writeFileSync(OUT, JSON.stringify({ error: error.message }));
    process.exit(1);
});
