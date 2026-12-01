<?php

declare(strict_types=1);

namespace Ramat\Htzshop\Config;

use Ramat\Htzshop\Catalog\CatalogReadException;

final class ShopConfig
{
    public const string DEFAULT_CATALOG_SOURCE = 'csv';
    public const array ALLOWED_CATALOG_SOURCES = ['csv', 'db'];

    private string $basePath;
    private string $csvPath;
    private string $catalogSource;

    public function __construct(
        string $basePath,
        string $csvPath,
        string $catalogSource
    ) {
        $normalizedSource = strtolower(trim($catalogSource));
        if (!in_array($normalizedSource, self::ALLOWED_CATALOG_SOURCES, true)) {
            throw new CatalogReadException('Invalid catalog source configuration.');
        }

        $this->basePath = self::normalizeBasePath($basePath);
        $this->csvPath = $csvPath;
        $this->catalogSource = $normalizedSource;
    }

    public static function fromEnvironment(?string $projectRoot = null): self
    {
        $root = $projectRoot !== null && $projectRoot !== ''
            ? rtrim($projectRoot, '/\\')
            : dirname(__DIR__, 2);

        $dotEnv = self::parseDotEnv($root . '/src/.env');

        $rawBasePath = self::readSetting('HTZSHOP_BASE_PATH', $dotEnv) ?? '';
        $rawCsvPath = self::readSetting('HTZSHOP_CSV_PATH', $dotEnv);
        $rawCatalogSource = self::readSetting('HTZSHOP_CATALOG_SOURCE', $dotEnv);

        $resolvedCsvPath = ($rawCsvPath !== null && trim($rawCsvPath) !== '')
            ? self::resolvePath(trim($rawCsvPath), $root)
            : $root . '/migration/catalog_no_prices.csv';

        $catalogSource = ($rawCatalogSource !== null && trim($rawCatalogSource) !== '')
            ? $rawCatalogSource
            : self::DEFAULT_CATALOG_SOURCE;

        return new self($rawBasePath, $resolvedCsvPath, $catalogSource);
    }

    public function getBasePath(): string
    {
        return $this->basePath;
    }

    public function getCsvPath(): string
    {
        return $this->csvPath;
    }

    public function getCatalogSource(): string
    {
        return $this->catalogSource;
    }

    private static function normalizeBasePath(string $basePath): string
    {
        $trimmed = rtrim(trim($basePath), '/');
        if ($trimmed === '') {
            return '';
        }

        return '/' . ltrim($trimmed, '/');
    }

    private static function resolvePath(string $path, string $root): string
    {
        if (str_starts_with($path, '/') || preg_match('/^[A-Za-z]:[\/\\\\]/', $path) === 1) {
            return $path;
        }

        return $root . '/' . ltrim($path, '/');
    }

    private static function parseDotEnv(string $filePath): array
    {
        if (!is_file($filePath) || !is_readable($filePath)) {
            return [];
        }

        $lines = file($filePath, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES);
        if ($lines === false) {
            return [];
        }

        $values = [];
        foreach ($lines as $line) {
            $trimmed = trim($line);
            if ($trimmed === '' || str_starts_with($trimmed, '#')) {
                continue;
            }

            if (str_starts_with($trimmed, 'export ')) {
                $trimmed = trim(substr($trimmed, 7));
            }

            $equalsPos = strpos($trimmed, '=');
            if ($equalsPos === false) {
                continue;
            }

            $key = trim(substr($trimmed, 0, $equalsPos));
            if ($key === '') {
                continue;
            }

            $value = trim(substr($trimmed, $equalsPos + 1));
            $len = strlen($value);
            if ($len >= 2) {
                $first = $value[0];
                $last = $value[$len - 1];
                if (($first === '"' && $last === '"') || ($first === "'" && $last === "'")) {
                    $value = substr($value, 1, -1);
                }
            }

            $values[$key] = $value;
        }

        return $values;
    }

    private static function readSetting(string $key, array $dotEnv): ?string
    {
        $envValue = getenv($key);
        if ($envValue !== false) {
            return $envValue;
        }

        if (array_key_exists($key, $_ENV)) {
            return (string) $_ENV[$key];
        }

        if (array_key_exists($key, $dotEnv)) {
            return $dotEnv[$key];
        }

        return null;
    }
}
