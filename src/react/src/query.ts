export const MAX_QUERY_LENGTH = 200;

export function normalizeQuery(rawQuery: string): string {
    const collapsed = rawQuery.replace(/\p{White_Space}+/gu, ' ').replace(/^ +| +$/g, '');
    if (collapsed === '') {
        return '';
    }

    const chars = Array.from(collapsed);
    if (chars.length <= MAX_QUERY_LENGTH) {
        return collapsed;
    }

    return chars.slice(0, MAX_QUERY_LENGTH).join('').replace(/ +$/, '');
}

export function buildSearchUrl(basePath: string, rawQuery: string): string {
    const cleanBase = basePath.replace(/\/+$/, '');
    const normalized = normalizeQuery(rawQuery);
    if (normalized === '') {
        return cleanBase === '' ? '/' : `${cleanBase}/`;
    }

    const segment = normalized === '.' || normalized === '..' ? `${normalized} ` : normalized;
    return `${cleanBase}/search/${encodeURIComponent(segment)}`;
}

export function isSafeHttpUrl(rawUrl: string): boolean {
    const trimmed = rawUrl.trim();
    if (!/^https?:\/\//i.test(trimmed)) {
        return false;
    }

    try {
        const parsed = new URL(trimmed);
        return parsed.protocol === 'http:' || parsed.protocol === 'https:';
    } catch {
        return false;
    }
}
