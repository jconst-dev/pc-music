// HTTP client and pollers: per-request timeout, no overlapping requests,
// exponential backoff on failure, paused while the tab is hidden.

const DEFAULT_TIMEOUT_MS = 4000;

export class ApiError extends Error {
    constructor(message, status) {
        super(message);
        this.status = status;
    }
}

export async function request(path, { method = 'GET', body, timeout = DEFAULT_TIMEOUT_MS } = {}) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeout);
    const options = { method, headers: { Accept: 'application/json' }, signal: controller.signal };
    if (body !== undefined) {
        options.headers['Content-Type'] = 'application/json';
        options.body = JSON.stringify(body);
    }
    try {
        const response = await fetch(path, options);
        const payload = await response.json().catch(() => ({}));
        if (!response.ok) {
            const detail = typeof payload.detail === 'string' ? payload.detail : `HTTP ${response.status}`;
            throw new ApiError(detail, response.status);
        }
        return payload;
    } catch (error) {
        if (error.name === 'AbortError') throw new ApiError(`tempo esgotado (${timeout} ms)`, 0);
        if (error instanceof ApiError) throw error;
        throw new ApiError(`servidor inacessível: ${error.message}`, 0);
    } finally {
        clearTimeout(timer);
    }
}

export const get = (path, timeout) => request(path, { timeout });
export const send = (path, method, body) => request(path, { method, body });

/**
 * Repeats ``fetcher`` every ``interval`` ms. A new request only starts after
 * the previous one settled; failures back off up to ``maxInterval``.
 */
export class Poller {
    constructor(name, fetcher, { interval, maxInterval = 30000, onData, onError, onlyWhen } = {}) {
        this.name = name;
        this.fetcher = fetcher;
        this.interval = interval;
        this.maxInterval = maxInterval;
        this.onData = onData;
        this.onError = onError;
        this.onlyWhen = onlyWhen;
        this.failures = 0;
        this.inFlight = false;
        this.timer = null;
        this.running = false;
        this.lastSuccess = null;
        this.lastDurationMs = null;
        this.requests = 0;
        this.skippedOverlap = 0;
    }

    start() {
        if (this.running) return;
        this.running = true;
        this.schedule(0);
    }

    stop() {
        this.running = false;
        clearTimeout(this.timer);
        this.timer = null;
    }

    setInterval(ms) {
        this.interval = ms;
        if (this.running) this.schedule(0);
    }

    nextDelay() {
        if (!this.failures) return this.interval;
        return Math.min(this.maxInterval, this.interval * 2 ** Math.min(this.failures, 5));
    }

    schedule(delay) {
        clearTimeout(this.timer);
        if (!this.running) return;
        this.timer = setTimeout(() => this.tick(), delay);
    }

    async tick() {
        if (!this.running) return;
        if (document.hidden || (this.onlyWhen && !this.onlyWhen())) {
            this.schedule(this.interval);
            return;
        }
        if (this.inFlight) {
            this.skippedOverlap += 1;
            this.schedule(this.interval);
            return;
        }
        this.inFlight = true;
        const started = performance.now();
        try {
            const data = await this.fetcher();
            this.failures = 0;
            this.lastSuccess = Date.now();
            this.onData?.(data);
        } catch (error) {
            this.failures += 1;
            this.onError?.(error, this.failures);
        } finally {
            this.requests += 1;
            this.lastDurationMs = performance.now() - started;
            this.inFlight = false;
            this.schedule(this.nextDelay());
        }
    }

    /** Run now (e.g. after a control action) without overlapping. */
    refresh() {
        if (this.running && !this.inFlight) this.schedule(0);
    }

    status() {
        return {
            name: this.name,
            interval: this.interval,
            failures: this.failures,
            inFlight: this.inFlight,
            lastSuccess: this.lastSuccess,
            lastDurationMs: this.lastDurationMs,
            requests: this.requests,
            skippedOverlap: this.skippedOverlap,
            nextDelay: this.nextDelay(),
        };
    }
}
