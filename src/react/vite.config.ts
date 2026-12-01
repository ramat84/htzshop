import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import browserslist from 'browserslist';

function resolveEsbuildTargets(): string[] {
    const entries = browserslist(undefined, { path: import.meta.dirname });
    const supported = new Set(['chrome', 'firefox', 'edge', 'safari']);
    const minVersions = new Map<string, { raw: string; numeric: number }>();

    for (const entry of entries) {
        const [browser, rawRange] = entry.split(' ');
        if (!browser || !rawRange || !supported.has(browser)) {
            continue;
        }
        const lowerBound = rawRange.split('-')[0] ?? '';
        if (!/^\d+(\.\d+)?$/.test(lowerBound)) {
            continue;
        }
        const numeric = Number.parseFloat(lowerBound);
        const existing = minVersions.get(browser);
        if (!existing || numeric < existing.numeric) {
            minVersions.set(browser, { raw: lowerBound, numeric });
        }
    }

    const targets: string[] = [];
    for (const [browser, version] of minVersions.entries()) {
        targets.push(`${browser}${version.raw}`);
    }

    return targets.length > 0 ? targets : ['chrome120', 'firefox120', 'edge120', 'safari17'];
}

const buildTargets = resolveEsbuildTargets();

export default defineConfig({
    plugins: [react()],
    build: {
        outDir: '../public/assets',
        emptyOutDir: true,
        target: buildTargets,
        cssTarget: buildTargets,
        cssCodeSplit: false,
        rollupOptions: {
            input: './src/main.tsx',
            output: {
                entryFileNames: 'app.js',
                chunkFileNames: 'app-[name].js',
                assetFileNames: (assetInfo) => {
                    const names = assetInfo.names ?? (assetInfo.name ? [assetInfo.name] : []);
                    if (names.some((name) => name.endsWith('.css'))) {
                        return 'app.css';
                    }
                    return '[name][extname]';
                },
            },
        },
    },
});
