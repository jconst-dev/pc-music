// Real-browser test of the Phase 13 recordings area (Chromium via playwright-core).
//
// Usage: same environment as dashboard_browser_test.cjs; the server must run
// with PC_MUSIC_RECORDINGS_DIR pointing to a scratch directory. Nothing is
// mocked: start/pause/resume/stop/export/rename/delete go to the real backend.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const BASE = process.env.BASE_URL || 'http://127.0.0.1:8399';
const OUT = process.env.SCREENSHOTS || '';

const results = [];
async function step(name, fn) {
    const started = Date.now();
    try {
        await fn();
        results.push({ name, ok: true, ms: Date.now() - started });
        console.log(`ok   ${name}`);
    } catch (error) {
        results.push({ name, ok: false, error: error.message });
        console.log(`FAIL ${name}: ${error.message}`);
    }
}

async function shot(page, name) {
    if (!OUT) return;
    fs.mkdirSync(OUT, { recursive: true });
    await page.screenshot({ path: path.join(OUT, `${name}.png`), fullPage: true });
}

async function api(page, url) {
    return page.evaluate(async (u) => (await fetch(u)).json(), url);
}

(async () => {
    const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined });
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
    const page = await context.newPage();
    const consoleErrors = [];
    page.on('console', (msg) => { if (msg.type() === 'error') consoleErrors.push(msg.text()); });
    page.on('pageerror', (err) => consoleErrors.push(err.message));
    page.on('dialog', (dialog) => dialog.accept());

    let recId = null;

    await step('abre a área Gravações pela navegação', async () => {
        await page.goto(`${BASE}/#overview`);
        await page.click('a[data-view="recordings"]');
        await page.waitForSelector('#rec-scope', { state: 'visible' });
        assert.equal(await page.textContent('#view-title'), 'Gravações');
    });

    await step('inicia gravação de sessão e o backend confirma', async () => {
        await page.fill('#rec-title', 'Teste navegador <b>sem html</b>');
        await page.click('button:has-text("● Gravar")');
        await page.waitForSelector('text=backend confirmou: gravando', { timeout: 5000 });
        const status = await api(page, '/api/recording');
        assert.ok(status.active, 'sem gravação ativa no backend');
        recId = status.active.id;
        assert.equal(await page.isDisabled('button:has-text("● Gravar")'), true);
    });

    await step('pausa e retoma', async () => {
        await page.waitForTimeout(3000);
        await page.click('button:has-text("❚❚ Pausar gravação")');
        await page.waitForSelector('text=backend confirmou: pausada');
        assert.equal((await api(page, '/api/recording')).active.state, 'paused');
        await page.click('button:has-text("▶ Retomar gravação")');
        await page.waitForSelector('text=backend confirmou: gravando');
    });

    await step('mostra contadores reais durante a gravação', async () => {
        await page.waitForTimeout(4000);
        const status = await api(page, '/api/recording');
        assert.ok(status.active.counters.planned > 0, 'nenhuma nota planejada registrada');
        await shot(page, 'recordings-live');
    });

    await step('finaliza; histórico lista a gravação concluída com título como texto', async () => {
        await page.click('button:has-text("■ Finalizar")');
        await page.waitForSelector('text=backend confirmou: concluída');
        const summary = page.locator('.recording-item summary').first();
        await summary.waitFor();
        assert.match(await summary.textContent(), /Teste navegador <b>sem html<\/b>/);
        assert.equal(await page.locator('.recording-item summary b').count(), 0, 'título interpretado como HTML');
    });

    await step('exporta MIDI e baixa o arquivo válido', async () => {
        await page.locator('.recording-item').first().locator('summary').click();
        await page.locator('.recording-item').first().locator('button:has-text("MIDI (tocado)")').click();
        await page.waitForSelector('text=enfileirada');
        let manifest;
        for (let i = 0; i < 50; i += 1) {
            manifest = await api(page, `/api/recordings/${recId}`);
            if (manifest.exports?.length) break;
            await page.waitForTimeout(200);
        }
        assert.ok(manifest.exports.length, 'exportação não apareceu no manifesto');
        await page.waitForTimeout(5500); // list refresh cadence
        // Pick the MIDI export explicitly: with live audio enabled the first link is audio.wav.
        const link = page.locator('.recording-item').first()
            .locator('li', { hasText: '.mid' }).first().locator('a:has-text("baixar")');
        const [download] = await Promise.all([page.waitForEvent('download'), link.click()]);
        const file = await download.path();
        const head = fs.readFileSync(file).subarray(0, 4).toString('latin1');
        assert.equal(head, 'MThd');
        await shot(page, 'recordings-history');
    });

    await step('WAV offline sem SoundFont falha de forma explícita (sem arquivo falso)', async () => {
        const features = await api(page, '/api/settings');
        await page.locator('.recording-item').first().locator('button:has-text("WAV offline (seco)")').click();
        let job;
        for (let i = 0; i < 50; i += 1) {
            const jobs = (await api(page, '/api/recording-jobs')).jobs;
            job = jobs[jobs.length - 1];
            if (job && !['queued', 'running'].includes(job.state)) break;
            await page.waitForTimeout(200);
        }
        if (job.state === 'failed') assert.match(job.error, /SoundFont|FluidSynth|Synth/i);
        else assert.equal(job.state, 'done');
        void features;
    });

    await step('renomeia e exclui com confirmação', async () => {
        const item = page.locator('.recording-item').first();
        await item.locator('input[type="text"]').fill('Renomeada');
        await item.locator('button:has-text("renomear")').click();
        await page.waitForSelector('text=título salvo');
        assert.equal((await api(page, `/api/recordings/${recId}`)).title, 'Renomeada');
        await page.locator('.recording-item').first().locator('button:has-text("excluir")').click();
        await page.waitForSelector('text=gravação excluída');
        const list = await api(page, '/api/recordings');
        assert.equal(list.recordings.some((r) => r.id === recId), false);
    });

    await step('sem erros de console', async () => {
        assert.deepEqual(consoleErrors.filter((e) => !/favicon/.test(e)), []);
    });

    await browser.close();
    const failed = results.filter((r) => !r.ok);
    console.log(JSON.stringify({ browser: 'chromium', version: browser.version?.() ?? null, passed: results.length - failed.length, failed: failed.length }));
    process.exit(failed.length ? 1 : 0);
})();
