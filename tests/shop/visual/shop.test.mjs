import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { copyFile, mkdir, mkdtemp, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { launchBrowser, withPhpServer } from '../browser_support.mjs';

const compare = promisify(execFile);
const BASELINES = fileURLToPath(new URL('./baselines/', import.meta.url));
const HEIGHT = 950;
const UPDATE_BASELINES = process.env.HTZSHOP_UPDATE_VISUAL_BASELINES === '1';

const catalog = [
    'id,name,brand,category,subcategory,description,attributes,image_url,price',
    '1,מכונת Coffee Pro,Fixture,Coffee,,,,,49.50',
    '2,Coffee אביזר,Fixture,Coffee,,,,,',
    '3,מארז Coffee,Fixture,Coffee,,,,,0',
    '4,מטחנת Coffee,Fixture,Coffee,,,,,',
    '5,קומקום Coffee,Fixture,Coffee,,,,,89',
    '6,Coffee מסנן,Fixture,Coffee,,,,,',
    '7,כוס Coffee,Fixture,Coffee,,,,,',
    '8,Coffee כלי מדידה,Fixture,Coffee,,,,,',
].join('\n');

const sizes = [
    { width: 360, columns: [1, 2] },
    { width: 768, columns: [2, 3] },
    { width: 1024, columns: [4] },
    { width: 1920, columns: [4] },
];

const routes = sizes.flatMap(({ width, columns }) => [
    { width, columns, name: 'home', path: '/', ready: 'form' },
    { width, columns, name: 'results', path: '/search/Coffee', ready: 'article' },
]);

routes.push(
    { width: 360, name: 'no-results', path: '/search/MatchNever', ready: 'form' },
    { width: 360, name: 'not-found', path: '/unknown', ready: 'main a' },
);

async function compareScreenshot(page, name, width, actualDirectory) {
    const actual = join(actualDirectory, `${name}.png`);
    const baseline = join(BASELINES, `${name}.png`);
    await page.screenshot({ path: actual, animations: 'disabled' });
    if (UPDATE_BASELINES) {
        await copyFile(actual, baseline);
        return;
    }
    try {
        await compare('compare', ['-metric', 'AE', '-fuzz', '5%', baseline, actual, 'null:']);
    } catch (error) {
        const changed = Number(error.stderr?.trim());
        if (error.code !== 1 || !Number.isFinite(changed)) throw error;
        assert.ok(changed / (width * HEIGHT) <= 0.005, `${name}: ${changed} pixels differ from the stored baseline`);
    }
}

async function checkLayout(page, columns) {
    const layout = await page.evaluate(() => {
        const toRect = (element) => {
            const { left, top, right, bottom, width, height } = element.getBoundingClientRect();
            return { left, top, right, bottom, width, height };
        };
        const controls = Array.from(document.querySelectorAll('header a, main a, button, input'), toRect);
        const cards = Array.from(document.querySelectorAll('article'), toRect);
        const overlaps = (rects) => rects.some((a, index) => rects.slice(index + 1).some((b) => (
            a.right > b.left + 1 && b.right > a.left + 1 && a.bottom > b.top + 1 && b.bottom > a.top + 1
        )));
        return {
            direction: document.documentElement.dir,
            overflow: document.documentElement.scrollWidth - innerWidth,
            columns: cards.filter((card) => Math.abs(card.top - cards[0].top) < 1).length,
            controlsOverlap: overlaps(controls),
            cardsOverlap: overlaps(cards),
            undersizedControls: controls.filter((rect) => rect.width < 44 || rect.height < 44),
        };
    });
    assert.equal(layout.direction, 'rtl');
    assert.ok(layout.overflow <= 0, `document overflows by ${layout.overflow}px`);
    assert.equal(layout.controlsOverlap, false, 'two interactive controls overlap');
    assert.equal(layout.cardsOverlap, false, 'two product cards overlap');
    assert.deepEqual(layout.undersizedControls, [], 'interactive controls must measure at least 44px × 44px');
    assert.ok(columns.includes(layout.columns), `expected ${columns.join(' or ')} columns, found ${layout.columns}`);
}

test('Chromium shop RTL layout and screenshots', async (suite) => {
    const directory = await mkdtemp(join(tmpdir(), 'htzshop-visual-'));
    suite.after(() => rm(directory, { recursive: true, force: true }));
    const csvPath = join(directory, 'catalog.csv');
    await writeFile(csvPath, catalog);
    if (UPDATE_BASELINES) await mkdir(BASELINES, { recursive: true });
    const browser = await launchBrowser();
    suite.after(() => browser.close());
    suite.diagnostic(await browser.version());

    await withPhpServer({ HTZSHOP_CSV_PATH: csvPath, HTZSHOP_CATALOG_SOURCE: 'csv' }, async (origin, server) => {
        server.stderr.resume();
        for (const { width, columns, name, path, ready } of routes) {
            await suite.test(`${name} at ${width}px agrees with the RTL screenshot and layout contract`, async () => {
                const page = await browser.newPage();
                try {
                    await page.setViewport({ width, height: HEIGHT, deviceScaleFactor: 1 });
                    await page.goto(origin + path);
                    await page.waitForSelector(ready);
                    await page.evaluate(() => document.fonts.ready);
                    await compareScreenshot(page, `${name}-${width}`, width, directory);
                    await checkLayout(page, name === 'results' ? columns : [0]);
                } finally {
                    await page.close();
                }
            });
        }
    });
});
