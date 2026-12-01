<?php

declare(strict_types=1);

namespace Ramat\Htzshop\Config;

use Ramat\Htzshop\Catalog\CatalogReadException;

final class ShopConfig
{
    public const string DEFAULT_LLM_API_BASE_URL = 'http://127.0.0.1:8010';

    private string $basePath;

    public function __construct(
        string $basePath,
        private readonly string $llmApiBaseUrl = self::DEFAULT_LLM_API_BASE_URL
    ) {
        $this->basePath = self::normalizeBasePath($basePath);
    }

    public static function fromEnvironment(?string $projectRoot = null): self
    {
        $root = $projectRoot !== null && $projectRoot !== ''
            ? rtrim($projectRoot, '/\\')
            : dirname(__DIR__, 2);

        $dotEnv = self::parseDotEnv($root . '/.env');

        return new self(
            self::readSetting('HTZSHOP_BASE_PATH', $dotEnv) ?? '',
            self::readSetting('LLM_API_BASE_URL', $dotEnv) ?? self::DEFAULT_LLM_API_BASE_URL
        );
    }

    public function getBasePath(): string
    {
        return $this->basePath;
    }

    public function getLlmApiBaseUrl(): string
    {
        $url = trim($this->llmApiBaseUrl);
        $parts = parse_url($url);
        if (
            filter_var($url, FILTER_VALIDATE_URL) === false
            || !is_array($parts)
            || !in_array(strtolower($parts['scheme'] ?? ''), ['http', 'https'], true)
            || !isset($parts['host'])
            || isset($parts['user']) || isset($parts['pass'])
            || isset($parts['query']) || isset($parts['fragment'])
            || str_contains($url, '\\')
        ) {
            throw new CatalogReadException('Invalid LLM_API_BASE_URL configuration.');
        }

        return rtrim($url, '/');
    }

    private static function normalizeBasePath(string $basePath): string
    {
        $trimmed = rtrim(trim($basePath), '/');
        if ($trimmed === '') {
            return '';
        }

        return '/' . ltrim($trimmed, '/');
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
