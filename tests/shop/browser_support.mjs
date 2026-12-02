import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import net from 'node:net';
import { createServer } from 'node:http';
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import puppeteer from './node_modules/puppeteer/lib/esm/puppeteer/puppeteer.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
export const REPOSITORY = path.resolve(HERE, '../..');

export function findChromeExecutable() {
    if (process.env.PUPPETEER_EXECUTABLE_PATH && fs.existsSync(process.env.PUPPETEER_EXECUTABLE_PATH)) {
        return process.env.PUPPETEER_EXECUTABLE_PATH;
    }

    const home = os.homedir();
    const candidates = [
        path.join(home, '.cache/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-linux64/chrome-headless-shell'),
        path.join(home, '.cache/ms-playwright/chromium_headless_shell-1228/chrome-headless-shell-linux64/chrome-headless-shell'),
    ];

    for (const candidate of candidates) {
        if (fs.existsSync(candidate)) {
            return candidate;
        }
    }

    const pwDir = path.join(home, '.cache/ms-playwright');
    if (fs.existsSync(pwDir)) {
        for (const entry of fs.readdirSync(pwDir)) {
            if (entry.startsWith('chromium_headless_shell-')) {
                const bin = path.join(pwDir, entry, 'chrome-headless-shell-linux64/chrome-headless-shell');
                if (fs.existsSync(bin)) {
                    return bin;
                }
            }
        }
    }

    throw new Error('No headless Chromium executable found in cache');
}

export async function launchBrowser() {
    return puppeteer.launch({
        executablePath: findChromeExecutable(),
        headless: true,
        args: ['--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage'],
    });
}

export async function getFreePort() {
    return new Promise((resolve, reject) => {
        const srv = net.createServer();
        srv.listen(0, '127.0.0.1', () => {
            const addr = srv.address();
            const port = typeof addr === 'object' && addr ? addr.port : 0;
            srv.close(() => resolve(port));
        });
        srv.on('error', reject);
    });
}

export async function withPhpServer(envOverrides, callback) {
    const port = await getFreePort();
    const env = {};
    for (const [k, v] of Object.entries(process.env)) {
        if (!k.startsWith('HTZSHOP_') && k !== 'LLM_API_BASE_URL') {
            env[k] = v;
        }
    }
    Object.assign(env, envOverrides || {});

    const proc = spawn('php', ['-S', `127.0.0.1:${port}`, 'src/index.php'], {
        cwd: REPOSITORY,
        env,
        stdio: ['ignore', 'pipe', 'pipe'],
    });

    const baseUrl = `http://127.0.0.1:${port}`;
    try {
        await waitForPort('127.0.0.1', port, proc);
        return await callback(baseUrl, proc);
    } finally {
        if (!proc.killed) {
            proc.kill('SIGTERM');
            await new Promise((r) => setTimeout(r, 200));
            if (proc.exitCode === null) {
                proc.kill('SIGKILL');
            }
        }
    }
}

async function waitForPort(host, port, proc) {
    const deadline = Date.now() + 10000;
    while (Date.now() < deadline) {
        if (proc.exitCode !== null) {
            throw new Error(`PHP server exited early with code ${proc.exitCode}`);
        }
        const ok = await new Promise((resolve) => {
            const sock = net.createConnection({ host, port });
            sock.on('connect', () => {
                sock.end();
                resolve(true);
            });
            sock.on('error', () => resolve(false));
        });
        if (ok) {
            return;
        }
        await new Promise((r) => setTimeout(r, 50));
    }
    throw new Error(`Timed out waiting for PHP server on ${host}:${port}`);
}

export async function withAgentServer(reply, callback) {
    const server = createServer(async (request, response) => {
        if (request.method !== 'POST' || request.url !== '/api/products/agent-search') {
            response.writeHead(404).end();
            return;
        }

        try {
            const chunks = [];
            for await (const chunk of request) chunks.push(chunk);
            const body = JSON.parse(Buffer.concat(chunks).toString('utf8'));
            assert.deepEqual(Object.keys(body), ['q']);
            assert.equal(typeof body.q, 'string');
            const { status, products, message } = await reply(body.q);
            const statusText = {
                200: 'נמצאו תוצאות',
                404: 'לא נמצאו תוצאות: אין מוצרים שמתאימים לחיפוש.',
                503: 'השירות עמוס',
            };
            response.writeHead(status, { 'Content-Type': 'application/json' }).end(
                JSON.stringify({
                    status_code: status,
                    status_text: statusText[status],
                    ...(message === undefined ? {} : { message }),
                    results: products,
                }),
            );
        } catch {
            response.writeHead(500).end();
        }
    });
    try {
        await new Promise((resolve, reject) => {
            server.once('error', reject);
            server.listen(0, '127.0.0.1', resolve);
        });
        return await callback(`http://127.0.0.1:${server.address().port}`);
    } finally {
        server.closeAllConnections();
        await new Promise(resolve => server.close(resolve));
    }
}
