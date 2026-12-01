<?php

declare(strict_types=1);

ini_set('display_errors', '0');

require_once __DIR__ . '/routing/QueryNormalizer.php';
require_once __DIR__ . '/catalog/CatalogReadException.php';
require_once __DIR__ . '/catalog/CatalogSource.php';
require_once __DIR__ . '/catalog/CsvCatalogSource.php';
require_once __DIR__ . '/catalog/DbCatalogSource.php';
require_once __DIR__ . '/config/ShopConfig.php';

use Ramat\Htzshop\Catalog\CatalogReadException;
use Ramat\Htzshop\Catalog\CatalogSource;
use Ramat\Htzshop\Catalog\CsvCatalogSource;
use Ramat\Htzshop\Catalog\DbCatalogSource;
use Ramat\Htzshop\Config\ShopConfig;
use Ramat\Htzshop\Routing\QueryNormalizer;

function htzshopEscapeHtml(string $value): string
{
    return htmlspecialchars($value, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
}

function htzshopMimeType(string $filePath): string
{
    $extension = strtolower(pathinfo($filePath, PATHINFO_EXTENSION));

    return match ($extension) {
        'css' => 'text/css; charset=utf-8',
        'js', 'mjs' => 'application/javascript; charset=utf-8',
        'json', 'map' => 'application/json; charset=utf-8',
        'svg' => 'image/svg+xml',
        'png' => 'image/png',
        'jpg', 'jpeg' => 'image/jpeg',
        'webp' => 'image/webp',
        'ico' => 'image/x-icon',
        'woff2' => 'font/woff2',
        default => 'application/octet-stream',
    };
}

function htzshopTryServeStatic(string $routePath, string $method): bool
{
    if ($method !== 'GET' && $method !== 'HEAD') {
        return false;
    }

    if ($routePath === '/' || $routePath === '/search' || str_starts_with($routePath, '/search/')) {
        return false;
    }

    $decodedPath = rawurldecode($routePath);
    if ($decodedPath === '' || str_contains($decodedPath, "\0")) {
        return false;
    }

    $segments = explode('/', ltrim($decodedPath, '/'));
    foreach ($segments as $segment) {
        if ($segment === '' || str_starts_with($segment, '.')) {
            return false;
        }
    }

    $publicRoot = realpath(__DIR__ . '/public');
    if ($publicRoot === false) {
        return false;
    }

    $candidate = realpath($publicRoot . '/' . ltrim($decodedPath, '/'));
    if ($candidate === false || !is_file($candidate) || !is_readable($candidate)) {
        return false;
    }

    if (!str_starts_with($candidate, $publicRoot . DIRECTORY_SEPARATOR)) {
        return false;
    }

    $filename = basename($candidate);
    if (str_starts_with($filename, '.')) {
        return false;
    }

    if (strtolower(pathinfo($candidate, PATHINFO_EXTENSION)) === 'php') {
        return false;
    }

    $size = filesize($candidate);
    http_response_code(200);
    header('Content-Type: ' . htzshopMimeType($candidate));
    header('X-Content-Type-Options: nosniff');
    if ($size !== false) {
        header('Content-Length: ' . (string) $size);
    }

    if ($method === 'GET') {
        readfile($candidate);
    }

    return true;
}

function htzshopBuildCatalogSource(ShopConfig $config): CatalogSource
{
    return match ($config->getCatalogSource()) {
        'csv' => new CsvCatalogSource($config->getCsvPath()),
        'db' => new DbCatalogSource(),
        default => throw new CatalogReadException('Unsupported catalog source'),
    };
}

function htzshopRenderHtml(int $statusCode, array $payload, string $method): void
{
    http_response_code($statusCode);
    header('Content-Type: text/html; charset=utf-8');
    header('X-Content-Type-Options: nosniff');
    header('X-Frame-Options: SAMEORIGIN');
    header('Referrer-Policy: strict-origin-when-cross-origin');

    if ($method === 'HEAD') {
        return;
    }

    $page = (string) ($payload['page'] ?? 'home');
    $query = (string) ($payload['query'] ?? '');
    $basePath = (string) ($payload['base_path'] ?? '');

    $title = match ($page) {
        'search' => $query . ' - htzone',
        'error' => 'שגיאה בטעינת הקטלוג - htzone',
        'not_found' => 'העמוד לא נמצא - htzone',
        default => 'htzone - חיפוש מוצרים',
    };

    $cssHref = htzshopEscapeHtml($basePath . '/assets/app.css');
    $jsSrc = htzshopEscapeHtml($basePath . '/assets/app.js');
    $escapedTitle = htzshopEscapeHtml($title);
    $encodedPayload = json_encode(
        $payload,
        JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT | JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR
    );

    echo '<!doctype html>' . "\n";
    echo '<html lang="he" dir="rtl">' . "\n";
    echo '<head>' . "\n";
    echo '    <meta charset="utf-8">' . "\n";
    echo '    <meta name="viewport" content="width=device-width, initial-scale=1.0">' . "\n";
    echo '    <title>' . $escapedTitle . '</title>' . "\n";
    echo '    <link rel="stylesheet" href="' . $cssHref . '">' . "\n";
    echo '</head>' . "\n";
    echo '<body>' . "\n";
    echo '    <div id="root"></div>' . "\n";
    echo '    <noscript>' . "\n";
    echo '        <div dir="rtl" lang="he" style="max-width:40rem;margin:2rem auto;padding:1.5rem;font-family:sans-serif;text-align:center;">' . "\n";
    echo '            <h1>נדרש JavaScript להפעלת האתר</h1>' . "\n";
    echo '            <p>אנא הפעילו JavaScript בדפדפן וטענו את העמוד מחדש.</p>' . "\n";
    echo '        </div>' . "\n";
    echo '    </noscript>' . "\n";
    echo '    <script id="initial-data" type="application/json">' . $encodedPayload . '</script>' . "\n";
    echo '    <script type="module" src="' . $jsSrc . '"></script>' . "\n";
    echo '</body>' . "\n";
    echo '</html>' . "\n";
}

function htzshopHandleRequest(): void
{
    $method = strtoupper((string) ($_SERVER['REQUEST_METHOD'] ?? 'GET'));
    $rawRequestUri = (string) ($_SERVER['REQUEST_URI'] ?? '/');
    $queryDelimiterPos = strpos($rawRequestUri, '?');
    $rawPath = $queryDelimiterPos === false
        ? $rawRequestUri
        : substr($rawRequestUri, 0, $queryDelimiterPos);

    if ($rawPath === '') {
        $rawPath = '/';
    }

    $config = null;
    $configError = false;
    try {
        $config = ShopConfig::fromEnvironment();
        $basePath = $config->getBasePath();
    } catch (CatalogReadException $exception) {
        error_log($exception->getMessage());
        $configError = true;
        $rawBase = getenv('HTZSHOP_BASE_PATH');
        $trimmedBase = $rawBase !== false ? rtrim(trim($rawBase), '/') : '';
        $basePath = $trimmedBase === '' ? '' : '/' . ltrim($trimmedBase, '/');
    }

    $routePath = null;
    if ($basePath === '') {
        $routePath = $rawPath;
    } elseif ($rawPath === $basePath) {
        $routePath = '/';
    } elseif (str_starts_with($rawPath, $basePath . '/')) {
        $routePath = substr($rawPath, strlen($basePath));
    }

    if ($routePath === null) {
        htzshopRenderHtml(404, [
            'page' => 'not_found',
            'query' => '',
            'products' => [],
            'error' => null,
            'base_path' => $basePath,
        ], $method);
        return;
    }

    if (htzshopTryServeStatic($routePath, $method)) {
        return;
    }

    if ($method !== 'GET' && $method !== 'HEAD') {
        htzshopRenderHtml(404, [
            'page' => 'not_found',
            'query' => '',
            'products' => [],
            'error' => null,
            'base_path' => $basePath,
        ], $method);
        return;
    }

    if ($routePath === '/' || $routePath === '') {
        if ($configError) {
            htzshopRenderHtml(503, [
                'page' => 'error',
                'query' => '',
                'products' => [],
                'error' => 'לא ניתן לטעון את קטלוג המוצרים כרגע. נסו שוב בעוד מספר רגעים.',
                'base_path' => $basePath,
            ], $method);
            return;
        }

        htzshopRenderHtml(200, [
            'page' => 'home',
            'query' => '',
            'products' => [],
            'error' => null,
            'base_path' => $basePath,
        ], $method);
        return;
    }

    if (str_starts_with($routePath, '/search/')) {
        $rawSegment = substr($routePath, strlen('/search/'));
        $decodedSegment = rawurldecode($rawSegment);
        $normalizedQuery = QueryNormalizer::normalize($decodedSegment);

        if ($normalizedQuery === '') {
            $homeLocation = $basePath === '' ? '/' : $basePath . '/';
            http_response_code(302);
            header('Location: ' . $homeLocation);
            return;
        }

        if ($configError || $config === null) {
            htzshopRenderHtml(503, [
                'page' => 'error',
                'query' => $normalizedQuery,
                'products' => [],
                'error' => 'לא ניתן לטעון את קטלוג המוצרים כרגע. נסו שוב בעוד מספר רגעים.',
                'base_path' => $basePath,
            ], $method);
            return;
        }

        try {
            $catalogSource = htzshopBuildCatalogSource($config);
            $products = $catalogSource->search($normalizedQuery);
            htzshopRenderHtml(200, [
                'page' => 'search',
                'query' => $normalizedQuery,
                'products' => $products,
                'error' => null,
                'base_path' => $basePath,
            ], $method);
        } catch (CatalogReadException $exception) {
            error_log($exception->getMessage());
            htzshopRenderHtml(503, [
                'page' => 'error',
                'query' => $normalizedQuery,
                'products' => [],
                'error' => 'לא ניתן לטעון את קטלוג המוצרים כרגע. נסו שוב בעוד מספר רגעים.',
                'base_path' => $basePath,
            ], $method);
        }

        return;
    }

    htzshopRenderHtml(404, [
        'page' => 'not_found',
        'query' => '',
        'products' => [],
        'error' => null,
        'base_path' => $basePath,
    ], $method);
}

htzshopHandleRequest();
