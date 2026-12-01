<?php

declare(strict_types=1);

namespace Ramat\Htzshop\Routing;

final class QueryNormalizer
{
    public const int MAX_QUERY_LENGTH = 200;

    public static function normalize(string $rawQuery): string
    {
        $clean = mb_check_encoding($rawQuery, 'UTF-8') ? $rawQuery : mb_scrub($rawQuery, 'UTF-8');
        $collapsed = preg_replace('/\p{White_Space}+/u', ' ', $clean) ?? $clean;

        $trimmed = trim($collapsed, ' ');
        if ($trimmed === '') {
            return '';
        }

        if (mb_strlen($trimmed, 'UTF-8') > self::MAX_QUERY_LENGTH) {
            $trimmed = mb_substr($trimmed, 0, self::MAX_QUERY_LENGTH, 'UTF-8');
            $trimmed = rtrim($trimmed, ' ');
        }

        return $trimmed;
    }

    public static function splitWords(string $normalizedQuery): array
    {
        $normalized = self::normalize($normalizedQuery);
        if ($normalized === '') {
            return [];
        }

        return explode(' ', $normalized);
    }
}
