import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { test } from 'node:test';
import { setTimeout as delay } from 'node:timers/promises';
import puppeteer from 'puppeteer';
import { launchBrowser, withAgentServer, withPhpServer } from '../browser_support.mjs';

const INPUT = '#search-input';
const SUBMIT = 'button[type=submit]';
const FIRST_NAME = 'מכונת Coffee Pro';
const PRODUCT_NAMES = Array.from({ length: 24 }, (_, index) => (
    index === 0 ? FIRST_NAME : `Coffee אביזר ${String(index).padStart(2, '0')}`
));

const FOUND_MESSAGE = 'לא מצאתי מכונת אספרסו, אבל הנה מכונת קפה שאולי תתאים לך.';
const EMPTY_MESSAGE = 'לא נמצאו תוצאות לחיפוש. אולי כדאי לחפש: קפה, Coffee.';

async function withShop(browser, callback, { base = '', broken = false } = {}) {
    const imageRequests = new Set();
    const imageServer = createServer((request, response) => {
        imageRequests.add(request.url);
        if (request.url === '/1.svg') {
            response.writeHead(404).end();
            return;
        }
        response.writeHead(200, { 'Content-Type': 'image/svg+xml' }).end(
            '<svg xmlns="http://www.w3.org/2000/svg" width="80" height="40"><rect width="80" height="40" fill="#365e59"/><rect x="20" width="40" height="40" fill="#bdd9b8"/></svg>',
        );
    });
    try {
        await new Promise((resolve, reject) => {
            imageServer.once('error', reject);
            imageServer.listen(0, '127.0.0.1', resolve);
        });
        const imageOrigin = `http://127.0.0.1:${imageServer.address().port}`;
        const products = PRODUCT_NAMES.map((name, index) => ({
            id: index + 100,
            name,
            price: index === 0 ? 49 : 0,
            image_url: `${imageOrigin}/${index}.svg`,
        }));
        let unavailable = broken;
        let beforeReply = async () => {};
        const reply = async query => {
            await beforeReply();
            if (unavailable) return { status: 503, products: [] };
            if (query === 'Coffee' || query === 'קפה' || query === 'קפה Coffee') {
                return { status: 200, products };
            }
            if (query === 'אספרסו') {
                return { status: 200, products: products.slice(0, 1), message: FOUND_MESSAGE };
            }
            if (query === 'תה') {
                return { status: 404, products: [], message: EMPTY_MESSAGE };
            }
            return { status: 404, products: [] };
        };
        await withAgentServer(reply, async agentUrl => {
            await withPhpServer({ LLM_API_BASE_URL: agentUrl, HTZSHOP_BASE_PATH: base }, async (origin, server) => {
                server.stderr.resume();
                const context = await browser.createBrowserContext();
                try {
                    const page = await context.newPage();
                    page.setDefaultTimeout(7000);
                    const controls = {
                        recover: () => { unavailable = false; },
                        beforeReply: (handler) => { beforeReply = handler; },
                    };
                    await callback(page, origin + base, imageRequests, controls);
                } finally {
                    await context.close();
                }
            });
        });
    } finally {
        imageServer.closeAllConnections();
        await new Promise((resolve) => imageServer.close(resolve));
    }
}

async function home(page, baseUrl) {
    await page.goto(`${baseUrl}/`);
    await page.waitForSelector(INPUT);
}

async function enterQuery(page, value) {
    await page.$eval(INPUT, (input, text) => {
        input.focus();
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, text);
        input.dispatchEvent(new InputEvent('input', { bubbles: true, data: text, inputType: 'insertText' }));
    }, value);
}

async function submit(page, value) {
    await enterQuery(page, value);
    return Promise.all([page.waitForNavigation(), page.click(SUBMIT)]);
}

async function results(page, baseUrl, query) {
    const response = await page.goto(`${baseUrl}/search/${encodeURIComponent(query)}`);
    await page.waitForSelector(INPUT);
    return response;
}

async function inputValue(page) {
    return page.$eval(INPUT, (input) => input.value);
}

async function navigateHistory(page, offset, address) {
    await page.evaluate((delta) => setTimeout(() => history.go(delta), 0), offset);
    const deadline = Date.now() + 7000;
    let observed;
    while (Date.now() < deadline) {
        try {
            observed = await page.evaluate(() => ({
                address: location.href,
                ready: document.readyState === 'complete',
            }));
        } catch (error) {
            if (!/context|realm|execution/i.test(error.message)) throw error;
        }
        if (observed?.address === address && observed.ready) return;
        await delay(25);
    }
    assert.fail(`History did not load ${address}, last observed ${observed?.address}`);
}

async function articleNames(page) {
    return page.$$eval('article h3', (headings) => headings.map((heading) => heading.textContent));
}

const engines = [
    ['Chromium', launchBrowser],
    ['Firefox', () => puppeteer.launch({
        browser: 'firefox', executablePath: process.env.FIREFOX_EXECUTABLE_PATH || '/usr/bin/firefox',
        headless: true,
    })],
];
const selectedEngine = process.env.HTZSHOP_TEST_BROWSER;
if (selectedEngine && !engines.some(([name]) => name === selectedEngine)) {
    throw new Error(`Unknown browser: ${selectedEngine}`);
}

for (const [engine, launch] of engines) {
    if (selectedEngine && engine !== selectedEngine) continue;

    test(engine, async (suite) => {
        const browser = await launch();
        suite.after(() => browser.close());
        suite.diagnostic(await browser.version());
        const scenario = (name, callback, options) => (
            suite.test(name, () => withShop(browser, callback, options))
        );

        await scenario('home displays Hebrew RTL search and the header link focuses the input', async (page, url) => {
            await home(page, url);
            await page.click('header a[href$="#search-input"]');
            const ui = await page.evaluate(() => ({
                locale: [document.documentElement.lang, document.documentElement.dir],
                heading: document.querySelector('h1').textContent,
                subtitle: document.querySelector('main section > p').textContent,
                logo: document.querySelector('header a').textContent,
                link: document.querySelector('header a[href$="#search-input"]').textContent,
                button: document.querySelector('button[type=submit]').textContent,
                focused: document.activeElement.id,
            }));
            assert.deepEqual(ui, {
                locale: ['he', 'rtl'],
                heading: 'מה בא לכם למצוא?',
                subtitle: 'תארו מה אתם מחפשים, אנחנו נמצא מוצרים מתאימים',
                logo: 'htzone', link: 'חיפוש מוצרים', button: 'חיפוש', focused: 'search-input',
            });
            assert.deepEqual(await articleNames(page), []);
        });

        for (const query of ['קפה', 'Coffee']) {
            await scenario(`search for ${query} survives submit, direct open, reload and history navigation`, async (page, url) => {
                await home(page, url);
                const [response] = await submit(page, query);
                assert.equal(response.status(), 200);
                const searchUrl = `${url}/search/${encodeURIComponent(query)}`;
                const checkSearch = async (view) => {
                    await view.waitForSelector('article');
                    assert.equal(await view.evaluate(() => location.href), searchUrl);
                    assert.equal(await inputValue(view), query);
                    assert.deepEqual(await articleNames(view), PRODUCT_NAMES);
                    assert.deepEqual(await view.evaluate(() => performance.getEntriesByType('resource')
                        .filter((entry) => ['fetch', 'xmlhttprequest'].includes(entry.initiatorType))
                        .map((entry) => entry.name)), []);
                };
                await checkSearch(page);
                await page.reload();
                await checkSearch(page);
                await navigateHistory(page, -1, `${url}/`);
                await page.waitForSelector(INPUT);
                assert.equal(await page.evaluate(() => location.href), `${url}/`);
                assert.equal(await inputValue(page), '');
                assert.equal(await page.$('[role=status]'), null);
                await navigateHistory(page, 1, searchUrl);
                await checkSearch(page);
                const directPage = await page.browserContext().newPage();
                try {
                    await directPage.goto(searchUrl);
                    await checkSearch(directPage);
                } finally {
                    await directPage.close();
                }
            });
        }

        for (const [label, raw, normalized] of [
            ['blank', '   ', ''],
            ['padded', '  קפה   Coffee  ', 'קפה Coffee'],
            ['over 200 Unicode characters', 'א'.repeat(201), 'א'.repeat(200)],
            ['reserved punctuation', '/ ? # % . " < >', '/ ? # % . " < >'],
            ['a single period', '.', '.'],
            ['two periods', '..', '..'],
        ]) {
            await scenario(`submitting ${label} preserves the intended query and URL`, async (page, url) => {
                await results(page, url, 'Coffee');
                const [response] = await submit(page, raw);
                assert.equal(response.status(), 200);
                await page.waitForSelector(INPUT);
                const expected = normalized ? `${url}/search/${encodeURIComponent(normalized)}` : `${url}/`;
                if (normalized === '.' || normalized === '..') {
                    assert.ok(page.url().startsWith(`${url}/search/`), `search path lost: ${page.url()}`);
                } else {
                    assert.equal(page.url(), expected);
                }
                assert.equal(await inputValue(page), normalized);
            });
        }

        await scenario('clear on a results page empties and refocuses the search field without navigation', async (page, url) => {
            await results(page, url, 'Coffee');
            const address = page.url();
            await page.click('button[aria-label="נקה חיפוש"]');
            assert.equal(await inputValue(page), '');
            assert.equal(await page.evaluate(() => document.activeElement.id), 'search-input');
            assert.equal(page.url(), address);
        });

        await scenario('prefixed shop keeps its prefix on form submission and 404 recovery', async (page, url) => {
            await home(page, url);
            await submit(page, 'קפה');
            await page.waitForSelector('article');
            assert.equal(page.url(), `${url}/search/${encodeURIComponent('קפה')}`);
            const response = await page.goto(`${url}/unknown`);
            assert.equal(response.status(), 404);
            await page.waitForSelector('main a');
            assert.equal(await page.$eval('h1', (element) => element.textContent), 'העמוד שחיפשתם לא נמצא');
            await Promise.all([page.waitForNavigation(), page.click('main a')]);
            assert.equal(page.url(), `${url}/`);
        }, { base: '/shop' });

        await scenario('an unmatched query appears literally in the Hebrew no-results message', async (page, url) => {
            const query = 'חדש <XL> / 42';
            await results(page, url, query);
            assert.match(await page.$eval('main', (main) => main.textContent), /לא נמצאו מוצרים עבור "חדש <XL> \/ 42"/);
            assert.deepEqual(await articleNames(page), []);
        });

        await scenario('the agent message explains results and replaces the generic no-results hint', async (page, url) => {
            await results(page, url, 'אספרסו');
            await page.waitForSelector('article');
            assert.equal(await page.$eval('[data-testid=search-message]', (element) => element.textContent), FOUND_MESSAGE);
            assert.deepEqual(await articleNames(page), [FIRST_NAME]);

            await results(page, url, 'תה');
            assert.equal(await page.$eval('[data-testid=search-message]', (element) => element.textContent), EMPTY_MESSAGE);
            assert.doesNotMatch(await page.$eval('main', (main) => main.textContent), /נסו לחפש מילות מפתח אחרות/);

            await results(page, url, 'xyz');
            assert.equal(await page.$('[data-testid=search-message]'), null);
            assert.match(await page.$eval('main', (main) => main.textContent), /נסו לחפש מילות מפתח אחרות/);
        });

        await scenario('retry shows progress and reloads a 503 search after the agent becomes available', async (page, url, _, { recover }) => {
            assert.equal((await results(page, url, 'Coffee')).status(), 503);
            await page.waitForSelector('[role=alert]');
            assert.match(await page.$eval('[role=alert]', (alert) => alert.textContent), /לא ניתן לטעון את קטלוג המוצרים/);
            recover();
            const [response, loading] = await Promise.all([
                page.waitForNavigation(),
                page.$eval('[role=alert] button', (button, submitSelector) => {
                    button.click();
                    return {
                        status: document.querySelector('[role=status]')?.textContent,
                        disabled: document.querySelector(submitSelector).disabled,
                        retryVisible: document.contains(button),
                    };
                }, SUBMIT),
            ]);
            assert.deepEqual(loading, { status: 'מנסים שוב...', disabled: true, retryVisible: false });
            assert.equal(response.status(), 200);
            await page.waitForSelector('article');
            assert.deepEqual(await articleNames(page), PRODUCT_NAMES);
        }, { broken: true });

        await scenario('mixed names, integer prices and image fallback render on the results page', async (page, url) => {
            await results(page, url, 'Coffee');
            await page.waitForSelector('article [role=img]');
            const rendered = await page.$$eval('article', (cards) => {
                const [first, second] = cards;
                const heading = first.querySelector('h3');
                const image = first.querySelector('img');
                const frame = image.parentElement.getBoundingClientRect();
                return {
                    heading: heading.textContent,
                    direction: heading.dir,
                    bidi: getComputedStyle(heading).unicodeBidi,
                    price: first.querySelector('p')?.textContent,
                    zeroPrice: second.querySelector('p')?.textContent,
                    alt: image.alt,
                    loading: image.loading,
                    fit: getComputedStyle(image).objectFit,
                    position: getComputedStyle(image).objectPosition,
                    square: Math.abs(frame.width - frame.height) < 1,
                    placeholder: second.querySelector('[role=img]')?.getAttribute('aria-label'),
                };
            });
            assert.deepEqual(rendered, {
                heading: FIRST_NAME, direction: 'auto', bidi: 'plaintext',
                price: '₪49', zeroPrice: '₪0', alt: FIRST_NAME,
                loading: 'lazy', fit: 'cover', position: '50% 50%', square: true,
                placeholder: PRODUCT_NAMES[1],
            });
        });

        await scenario('a far-offscreen image loads only after scrolling and keeps its frame size', async (page, url, imageRequests) => {
            await page.setViewport({ width: 360, height: 640 });
            await results(page, url, 'Coffee');
            await page.waitForFunction(() => document.querySelector('article img')?.naturalWidth > 0);
            const lastPath = '/23.svg';
            assert.equal(imageRequests.has(lastPath), false, 'last image requested before scrolling');
            const measure = () => page.$eval('article:last-child img', (img) => {
                const { width, height } = img.parentElement.getBoundingClientRect();
                return { width, height };
            });
            const before = await measure();
            await page.$eval('article:last-child', (card) => card.scrollIntoView({ behavior: 'instant' }));
            await page.waitForFunction(() => document.querySelector('article:last-child img')?.naturalWidth > 0);
            assert.equal(imageRequests.has(lastPath), true);
            assert.deepEqual(await measure(), before);
        });

        await scenario('a pending submission rotates its loading message and history restores the form', async (page, url, _, { beforeReply }) => {
            let release;
            let markRequested;
            const held = new Promise((resolve) => { release = resolve; });
            const requested = new Promise((resolve) => { markRequested = resolve; });
            beforeReply(async () => {
                markRequested();
                await held;
            });
            await home(page, url);
            await enterQuery(page, 'Coffee');
            const messageSelector = '[role=status] + p[aria-hidden=true]';
            const updates = [];
            await page.exposeFunction('recordLoadingMessage', (message) => { updates.push(message); });
            const navigation = page.waitForNavigation();
            try {
                const state = await page.evaluate((submitSelector, messageSelector) => {
                    const button = document.querySelector(submitSelector);
                    button.form.requestSubmit(button);
                    const message = document.querySelector(messageSelector);
                    if (message) {
                        new MutationObserver(() => window.recordLoadingMessage(message.textContent))
                            .observe(message, { childList: true, characterData: true, subtree: true });
                    }
                    return {
                        status: document.querySelector('[role=status]')?.textContent,
                        message: message?.textContent,
                        disabled: button.disabled,
                    };
                }, SUBMIT, messageSelector);
                await Promise.race([
                    requested,
                    navigation.then(() => assert.fail('Search finished before the agent stand-in received the request')),
                ]);
                assert.deepEqual(state, {
                    status: 'מחפשים מוצרים...',
                    message: 'יצאנו לסיבוב בין המדפים 🛒',
                    disabled: true,
                });
                const deadline = Date.now() + 5000;
                while (updates.length === 0 && Date.now() < deadline) await delay(50);
                assert.equal(updates[0], 'בודקים גם במדף הגבוה. הבאנו שרפרף 🪜');
            } finally {
                release();
                await navigation;
            }
            await navigateHistory(page, -1, `${url}/`);
            await page.waitForSelector(INPUT);
            assert.equal(await page.$('[role=status]'), null);
            assert.equal(await inputValue(page), '');
        });
    });
}
