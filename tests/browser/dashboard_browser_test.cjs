// Real-browser test of the Phase 12 dashboard (Chromium via playwright-core).
//
// Usage:
//   PLAYWRIGHT_CORE=/path/to/playwright-core CHROMIUM=/path/to/chrome \
//   BASE_URL=http://127.0.0.1:8399 SCREENSHOTS=docs/screenshots/phase12 \
//   node tests/browser/dashboard_browser_test.cjs
//
// The server must already be running. Nothing here mocks the backend: every
// assertion reads state confirmed by the running engines.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const BASE = process.env.BASE_URL || 'http://127.0.0.1:8399';
const OUT = process.env.SCREENSHOTS || '';
const VIEWS = ['overview', 'hardware', 'studio', 'mapping', 'mixer', 'audio', 'diagnostics', 'settings'];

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
    await page.screenshot({ path: path.join(OUT, `${name}.png`), fullPage: false });
}

(async () => {
    const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined });
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    const errors = [];
    const requests = [];
    page.on('console', (msg) => { if (msg.type() === 'error') errors.push(msg.text()); });
    page.on('pageerror', (error) => errors.push(`pageerror: ${error.message}`));
    page.on('request', (req) => requests.push(req.url()));

    await step('carrega o painel sem erros', async () => {
        await page.goto(`${BASE}/`, { waitUntil: 'domcontentloaded' });
        await page.waitForFunction(() => document.querySelector('#connection')?.textContent === 'online', null, { timeout: 15000 });
        await page.waitForFunction(() => document.querySelector('#engine-state')?.textContent !== '—');
    });

    for (const view of VIEWS) {
        await step(`área ${view} renderiza`, async () => {
            await page.click(`[data-view="${view}"]`);
            await page.waitForFunction((v) => document.querySelector(`[data-view="${v}"]`).getAttribute('aria-current') === 'page', view);
            await page.waitForTimeout(view === 'hardware' || view === 'studio' ? 3500 : 2000);
            const visibleCards = await page.$$eval('#views > .grid:not([hidden]) .card', (cards) => cards.length);
            assert.ok(visibleCards >= 2, `apenas ${visibleCards} cartões`);
            await shot(page, `${String(VIEWS.indexOf(view) + 1).padStart(2, '0')}-${view}`);
        });
    }

    await step('visão geral mostra 12 dimensões com status', async () => {
        await page.click('[data-view="overview"]');
        await page.waitForTimeout(2000);
        const count = await page.$$eval('#views > .grid:not([hidden]) .dimension', (n) => n.length);
        assert.equal(count, 12);
    });

    await step('monitor não mostra zero para métrica indisponível', async () => {
        await page.click('[data-view="hardware"]');
        await page.waitForTimeout(2500);
        const bad = await page.$$eval('.metric-row', (rows) => rows.filter((row) => {
            const status = row.querySelector('.badge')?.textContent;
            const value = row.querySelector('.metric-value')?.textContent;
            return status !== 'AVAILABLE' && value !== '';
        }).length);
        assert.equal(bad, 0, `${bad} linhas não disponíveis exibem valor`);
    });

    await step('pausa, retoma e para confirmados pelo backend', async () => {
        await page.click('#btn-pause');
        await page.waitForFunction(() => document.querySelector('#engine-state').textContent === 'Pausado', null, { timeout: 5000 });
        const api = await page.evaluate(() => fetch('/api/state').then((r) => r.json()));
        assert.equal(api.playback.state, 'paused');
        await page.click('#btn-play');
        await page.waitForFunction(() => document.querySelector('#engine-state').textContent === 'Tocando', null, { timeout: 5000 });
        await page.click('#btn-stop');
        await page.waitForFunction(() => document.querySelector('#engine-state').textContent === 'Parado', null, { timeout: 5000 });
        await page.click('#btn-play');
        await page.waitForFunction(() => document.querySelector('#engine-state').textContent === 'Tocando', null, { timeout: 5000 });
    });

    await step('volume principal e mute confirmados', async () => {
        await page.click('#btn-mute');
        await page.waitForFunction(() => document.querySelector('#btn-mute').getAttribute('aria-pressed') === 'true', null, { timeout: 5000 });
        await page.click('#btn-mute');
        await page.waitForFunction(() => document.querySelector('#btn-mute').getAttribute('aria-pressed') === 'false', null, { timeout: 5000 });
        await page.$eval('#master-volume', (input) => { input.value = '0.2'; input.dispatchEvent(new Event('change')); });
        await page.waitForFunction(() => document.querySelector('#control-feedback').textContent.includes('0.20'), null, { timeout: 5000 });
    });

    await step('mixer: solo e mute mudam canais reais', async () => {
        await page.click('[data-view="mixer"]');
        await page.waitForSelector('.strip[data-line="line:bass"]', { timeout: 6000 });
        await page.click('.strip[data-line="line:bass"] .solo');
        await page.waitForFunction(() => document.querySelector('.strip[data-line="line:bass"] .solo').getAttribute('aria-pressed') === 'true', null, { timeout: 5000 });
        const mixer = await page.evaluate(() => fetch('/api/mixer').then((r) => r.json()));
        assert.equal(mixer.solo, 'line:bass');
        const silenced = mixer.lines.filter((l) => !l.audible_by_mixer).map((l) => l.id);
        assert.ok(silenced.includes('line:melody'));
        await shot(page, '09-mixer-solo');
        await page.click('.strip[data-line="line:bass"] .solo');
        await page.waitForFunction(() => document.querySelector('.strip[data-line="line:bass"] .solo').getAttribute('aria-pressed') === 'false', null, { timeout: 5000 });
        await page.click('.strip[data-line="line:melody"] .mute');
        await page.waitForFunction(() => document.querySelector('.strip[data-line="line:melody"] .mute').getAttribute('aria-pressed') === 'true', null, { timeout: 5000 });
        await page.click('.strip[data-line="line:melody"] .mute');
        await page.waitForFunction(() => document.querySelector('.strip[data-line="line:melody"] .mute').getAttribute('aria-pressed') === 'false', null, { timeout: 5000 });
    });

    await step('catálogo filtra 128 programas e percussão', async () => {
        await page.selectOption('select[aria-label="Tipo"]', 'programs');
        await page.waitForTimeout(200);
        const programs = await page.$$eval('.catalog-item', (n) => n.length);
        assert.equal(programs, 128);
        await page.selectOption('select[aria-label="Tipo"]', 'percussion');
        await page.waitForTimeout(200);
        const percussion = await page.$$eval('.catalog-item.percussion', (n) => n.length);
        assert.ok(percussion >= 40, `percussão ${percussion}`);
        await page.selectOption('select[aria-label="Tipo"]', '');
        await page.selectOption('select[aria-label="Família"]', { index: 1 });
        await page.waitForTimeout(200);
        assert.equal(await page.$$eval('.catalog-item', (n) => n.length), 8);
    });

    await step('estúdio mostra eventos despachados', async () => {
        await page.click('[data-view="studio"]');
        await page.waitForFunction(() => document.querySelectorAll('.event-row:not(.head)').length > 0, null, { timeout: 8000 });
    });

    await step('remover limiter exige confirmação', async () => {
        await page.click('[data-view="audio"]');
        await page.waitForSelector('.chip.protected input', { timeout: 6000 });
        page.once('dialog', (dialog) => dialog.dismiss());
        const before = await page.evaluate(() => fetch('/api/audio/controls').then((r) => r.json()));
        await page.$eval('.chip.protected input', (input) => { input.checked = false; input.dispatchEvent(new Event('change', { bubbles: true })); });
        await page.click('text=Aplicar efeitos');
        await page.waitForTimeout(500);
        const after = await page.evaluate(() => fetch('/api/audio/controls').then((r) => r.json()));
        assert.deepEqual(after.effects_selected, before.effects_selected);
    });

    await step('nenhuma requisição externa', async () => {
        const external = requests.filter((url) => !url.startsWith(BASE));
        assert.deepEqual(external, []);
    });

    await step('layout estreito (390px) sem overflow horizontal', async () => {
        const mobile = await browser.newPage({ viewport: { width: 390, height: 844 } });
        await mobile.goto(`${BASE}/#mixer`, { waitUntil: 'domcontentloaded' });
        await mobile.waitForTimeout(2500);
        const overflow = await mobile.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        if (OUT) await mobile.screenshot({ path: path.join(OUT, '10-mobile-mixer.png') });
        await mobile.goto(`${BASE}/#overview`);
        await mobile.waitForTimeout(2000);
        if (OUT) await mobile.screenshot({ path: path.join(OUT, '11-mobile-overview.png') });
        await mobile.close();
        assert.ok(overflow <= 1, `overflow ${overflow}px`);
    });

    await step('sem erros de console', async () => {
        assert.deepEqual(errors, []);
    });

    // ---- Fase 12.1.8: teclado, nomes acessíveis, regiões e reconexão (Chromium real).
    await page.setViewportSize({ width: 1440, height: 900 });

    await step('todos os controles visíveis têm nome acessível', async () => {
        await page.click('[data-view="mixer"]');
        await page.waitForTimeout(1500);
        const unnamed = await page.evaluate(() => {
            const visible = (el) => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
            const named = (el) => {
                if ((el.getAttribute('aria-label') || '').trim()) return true;
                const by = el.getAttribute('aria-labelledby');
                if (by && by.split(/\s+/).some((id) => (document.getElementById(id)?.textContent || '').trim())) return true;
                if (el.labels && [...el.labels].some((l) => l.textContent.trim())) return true;
                if ((el.getAttribute('title') || '').trim()) return true;
                if (el.tagName === 'BUTTON' && el.textContent.trim()) return true;
                return false;
            };
            return [...document.querySelectorAll('button, input, select, textarea, [role="slider"], [role="tab"]')]
                .filter((el) => visible(el) && !named(el))
                .map((el) => el.outerHTML.slice(0, 120));
        });
        assert.deepEqual(unnamed, []);
    });

    await step('regiões navegáveis (nav, header, main) e status anunciado', async () => {
        const landmarks = await page.evaluate(() => ({
            nav: !!document.querySelector('nav[aria-label]'),
            header: !!document.querySelector('header[aria-label]'),
            main: !!document.querySelector('main'),
            connectionLive: document.querySelector('#connection')?.getAttribute('aria-live'),
        }));
        assert.deepEqual(landmarks, { nav: true, header: true, main: true, connectionLive: 'polite' });
    });

    await step('teclado: Tab alcança a navegação e Enter troca de área', async () => {
        await page.goto(`${BASE}/`, { waitUntil: 'domcontentloaded' });
        await page.waitForFunction(() => document.querySelector('#connection')?.textContent === 'online', null, { timeout: 15000 });
        let reached = null;
        for (let i = 0; i < 40 && !reached; i += 1) {
            await page.keyboard.press('Tab');
            reached = await page.evaluate(() => {
                const el = document.activeElement;
                return el?.dataset?.view === 'audio' ? 'audio' : null;
            });
        }
        assert.equal(reached, 'audio', 'Tab não alcançou o item "audio" da navegação');
        const outline = await page.evaluate(() => getComputedStyle(document.activeElement).outlineStyle);
        assert.notEqual(outline, 'none', 'foco sem indicador visível');
        await page.keyboard.press('Enter');
        await page.waitForFunction(() => document.querySelector('[data-view="audio"]').getAttribute('aria-current') === 'page');
    });

    await step('reconexão: indica offline e volta a online sem recarregar', async () => {
        await page.route('**/api/**', (route) => route.abort('connectionrefused'));
        await page.waitForFunction(() => (document.querySelector('#connection')?.textContent || '').startsWith('offline'), null, { timeout: 15000 });
        await shot(page, 'offline');
        await page.unroute('**/api/**');
        await page.waitForFunction(() => document.querySelector('#connection')?.textContent === 'online', null, { timeout: 20000 });
    });

    const polling = await page.evaluate(() => [...document.querySelectorAll('#views .rows .row')].length);
    await browser.close();
    const failed = results.filter((r) => !r.ok);
    console.log(JSON.stringify({ passed: results.length - failed.length, failed: failed.length, rows: polling }));
    process.exit(failed.length ? 1 : 0);
})().catch((error) => {
    console.error(error);
    process.exit(2);
});
