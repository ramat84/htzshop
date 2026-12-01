<?php

declare(strict_types=1);

namespace Ramat\Htzshop\Catalog;

use Ramat\Htzshop\Routing\QueryNormalizer;

final class CsvCatalogSource implements CatalogSource
{
    public const int MAX_RESULTS = 24;
    public const array EXPECTED_COLUMNS = [
        'id',
        'name',
        'brand',
        'category',
        'subcategory',
        'description',
        'attributes',
        'image_url',
    ];

    private string $csvPath;

    public function __construct(string $csvPath)
    {
        $this->csvPath = $csvPath;
    }

    public function search(string $query): array
    {
        if ($this->csvPath === '' || !is_file($this->csvPath) || !is_readable($this->csvPath)) {
            error_log('Catalog CSV file is missing or unreadable');
            throw new CatalogReadException('Catalog CSV file is unavailable');
        }

        $handle = fopen($this->csvPath, 'rb');
        if ($handle === false) {
            error_log('Failed to open catalog CSV file');
            throw new CatalogReadException('Catalog CSV file is unavailable');
        }

        try {
            $bom = fread($handle, 3);
            if ($bom !== "\xEF\xBB\xBF") {
                rewind($handle);
            }

            $header = fgetcsv($handle, 0, ',', '"', '');
            $expectedWithPrice = [...self::EXPECTED_COLUMNS, 'price'];
            if ($header !== self::EXPECTED_COLUMNS && $header !== $expectedWithPrice) {
                error_log('Catalog CSV file has missing or invalid header');
                throw new CatalogReadException('Catalog CSV header is invalid');
            }

            $normalizedQuery = QueryNormalizer::normalize($query);
            if ($normalizedQuery === '') {
                return [];
            }

            $words = QueryNormalizer::splitWords($normalizedQuery);
            if ($words === []) {
                return [];
            }

            $lowerQuery = mb_strtolower($normalizedQuery, 'UTF-8');
            $lowerWords = array_map(
                static fn (string $word): string => mb_strtolower($word, 'UTF-8'),
                $words
            );

            $expectedCount = count($header);
            $hasPriceColumn = $expectedCount === 9;
            $matches = [];
            $rowNumber = 1;

            while (($fields = fgetcsv($handle, 0, ',', '"', '')) !== false) {
                $rowNumber++;

                if ($fields === [null]) {
                    continue;
                }

                if (count($fields) !== $expectedCount) {
                    error_log("CSV row {$rowNumber}: invalid column count");
                    continue;
                }

                $id = trim((string) ($fields[0] ?? ''));
                $name = trim((string) ($fields[1] ?? ''));
                if ($id === '' || $name === '') {
                    error_log("CSV row {$rowNumber}: missing id or name");
                    continue;
                }

                $brand = trim((string) ($fields[2] ?? ''));
                $category = trim((string) ($fields[3] ?? ''));
                $subcategory = trim((string) ($fields[4] ?? ''));
                $description = trim((string) ($fields[5] ?? ''));
                $attributes = trim((string) ($fields[6] ?? ''));
                $imageUrl = self::sanitizeImageUrl(trim((string) ($fields[7] ?? '')));

                $lowerName = mb_strtolower($name, 'UTF-8');
                $searchableFields = [
                    $lowerName,
                    mb_strtolower($brand, 'UTF-8'),
                    mb_strtolower($category, 'UTF-8'),
                    mb_strtolower($subcategory, 'UTF-8'),
                    mb_strtolower($description, 'UTF-8'),
                    mb_strtolower($attributes, 'UTF-8'),
                ];

                if (!self::matchesAllWords($lowerWords, $searchableFields)) {
                    continue;
                }

                $product = [
                    'id' => $id,
                    'name' => $name,
                    'brand' => $brand,
                    'category' => $category,
                    'subcategory' => $subcategory,
                    'description' => $description,
                    'attributes' => $attributes,
                    'image_url' => $imageUrl,
                ];

                if ($hasPriceColumn) {
                    $rawPrice = trim((string) ($fields[8] ?? ''));
                    if ($rawPrice !== '') {
                        if (is_numeric($rawPrice)) {
                            $price = (float) $rawPrice;
                            if (is_finite($price) && $price >= 0.0) {
                                $product['price'] = $price;
                            } else {
                                error_log("CSV row {$rowNumber}: invalid price");
                            }
                        } else {
                            error_log("CSV row {$rowNumber}: invalid price");
                        }
                    }
                }

                $rank = self::computeRank($lowerQuery, $lowerWords, $lowerName);
                $matches[] = [
                    'rank' => $rank,
                    'product' => $product,
                ];
            }
        } finally {
            fclose($handle);
        }

        usort(
            $matches,
            static function (array $a, array $b): int {
                if ($a['rank'] !== $b['rank']) {
                    return $b['rank'] <=> $a['rank'];
                }

                return strcmp($a['product']['id'], $b['product']['id']);
            }
        );

        $topMatches = array_slice($matches, 0, self::MAX_RESULTS);

        return array_map(
            static fn (array $entry): array => $entry['product'],
            $topMatches
        );
    }

    private static function matchesAllWords(array $lowerWords, array $searchableFields): bool
    {
        foreach ($lowerWords as $word) {
            $found = false;
            foreach ($searchableFields as $fieldValue) {
                if (str_contains($fieldValue, $word)) {
                    $found = true;
                    break;
                }
            }

            if (!$found) {
                return false;
            }
        }

        return true;
    }

    private static function computeRank(string $lowerQuery, array $lowerWords, string $lowerName): int
    {
        if ($lowerName === $lowerQuery) {
            return 3;
        }

        foreach ($lowerWords as $word) {
            if (!str_contains($lowerName, $word)) {
                return 1;
            }
        }

        return 2;
    }

    private static function sanitizeImageUrl(string $rawUrl): string
    {
        if ($rawUrl === '') {
            return '';
        }

        if (filter_var($rawUrl, FILTER_VALIDATE_URL) === false) {
            return '';
        }

        $scheme = parse_url($rawUrl, PHP_URL_SCHEME);
        if (!is_string($scheme)) {
            return '';
        }

        $lowerScheme = strtolower($scheme);
        if ($lowerScheme !== 'http' && $lowerScheme !== 'https') {
            return '';
        }

        return $rawUrl;
    }
}
