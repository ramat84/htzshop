<?php

declare(strict_types=1);

namespace Ramat\Htzshop\Catalog;

final class HttpCatalogSource implements CatalogSource
{
    private const string ENDPOINT = '/api/products/agent-search';
    private const int TIMEOUT_SECONDS = 125;
    private const int MAX_BODY_BYTES = 262144;
    private const int MAX_RESULTS = 50;
    private const int MAX_MESSAGE_LENGTH = 300;
    private const string IRRELEVANT_STATUS_PREFIX = 'החיפוש לא מתאים:';
    private const string NO_RESULTS_STATUS_PREFIX = 'לא נמצאו תוצאות:';
    private const string ERROR_MESSAGE = 'LLM API catalog search failed.';

    public function __construct(private readonly string $baseUrl)
    {
    }

    public function search(string $query): array
    {
        $request = json_encode(['q' => $query], JSON_UNESCAPED_UNICODE);
        if ($request === false) {
            throw new CatalogReadException(self::ERROR_MESSAGE);
        }

        $body = '';
        $contentTypes = [];
        $encodings = [];
        $client = curl_init($this->baseUrl . self::ENDPOINT);
        if ($client === false) {
            throw new CatalogReadException(self::ERROR_MESSAGE);
        }

        $configured = curl_setopt_array($client, [
            CURLOPT_POST => true,
            CURLOPT_POSTFIELDS => $request,
            CURLOPT_HTTPHEADER => [
                'Content-Type: application/json',
                'Accept: application/json',
                'Accept-Encoding: identity',
            ],
            CURLOPT_PROTOCOLS_STR => 'HTTP,HTTPS',
            CURLOPT_FOLLOWLOCATION => false,
            CURLOPT_PROXY => '',
            CURLOPT_TIMEOUT => self::TIMEOUT_SECONDS,
            CURLOPT_HEADERFUNCTION => static function (\CurlHandle $client, string $line) use (
                &$contentTypes,
                &$encodings
            ): int {
                if (str_starts_with($line, 'HTTP/')) {
                    $contentTypes = [];
                    $encodings = [];
                } elseif (strncasecmp($line, 'Content-Type:', 13) === 0) {
                    $contentTypes[] = trim(substr($line, 13));
                } elseif (strncasecmp($line, 'Content-Encoding:', 17) === 0) {
                    $encodings[] = strtolower(trim(substr($line, 17)));
                }

                return strlen($line);
            },
            CURLOPT_WRITEFUNCTION => static function (\CurlHandle $client, string $chunk) use (&$body): int {
                $bytes = strlen($chunk);
                if (strlen($body) + $bytes > self::MAX_BODY_BYTES) {
                    return 0;
                }

                $body .= $chunk;
                return $bytes;
            },
        ]);

        if (!$configured || curl_exec($client) === false) {
            throw new CatalogReadException(self::ERROR_MESSAGE);
        }

        $status = curl_getinfo($client, CURLINFO_RESPONSE_CODE);
        if (
            !in_array($status, [200, 400, 404], true)
            || array_diff($encodings, ['identity']) !== []
            || count($contentTypes) !== 1
            || !preg_match('~^application/json(?:\s*;\s*charset\s*=\s*(?:utf-8|"utf-8"))?$~iD', $contentTypes[0])
        ) {
            throw new CatalogReadException(self::ERROR_MESSAGE);
        }

        return self::decodeAnswer($body, $status);
    }

    private static function decodeAnswer(string $body, int $status): array
    {
        $answer = json_decode($body, false, 32);
        $message = self::decodeMessage($answer, $status);
        if (
            !$answer instanceof \stdClass
            || count(get_object_vars($answer)) !== ($message === null ? 3 : 4)
            || ($answer->status_code ?? null) !== $status
            || !is_string($answer->status_text ?? null)
            || trim($answer->status_text) === ''
            || !is_array($answer->results ?? null)
            || count($answer->results) > self::MAX_RESULTS
        ) {
            throw new CatalogReadException(self::ERROR_MESSAGE);
        }

        if ($status !== 200) {
            $prefix = $status === 400 ? self::IRRELEVANT_STATUS_PREFIX : self::NO_RESULTS_STATUS_PREFIX;
            if ($answer->results !== [] || !str_starts_with($answer->status_text, $prefix)) {
                throw new CatalogReadException(self::ERROR_MESSAGE);
            }
            return ['products' => [], 'message' => $message];
        }

        if ($answer->results === []) {
            throw new CatalogReadException(self::ERROR_MESSAGE);
        }

        return ['products' => array_map(self::projectProduct(...), $answer->results), 'message' => $message];
    }

    private static function decodeMessage(mixed $answer, int $status): ?string
    {
        if (!$answer instanceof \stdClass || !property_exists($answer, 'message')) {
            return null;
        }

        $message = $answer->message;
        if (
            $status === 400
            || !is_string($message)
            || preg_match('/^\p{White_Space}*$/uD', $message)
            || mb_strlen($message, 'UTF-8') > self::MAX_MESSAGE_LENGTH
        ) {
            throw new CatalogReadException(self::ERROR_MESSAGE);
        }

        return $message;
    }

    private static function projectProduct(mixed $product): array
    {
        if (!$product instanceof \stdClass) {
            throw new CatalogReadException(self::ERROR_MESSAGE);
        }

        $id = $product->id ?? null;
        $name = $product->name ?? null;
        $price = $product->price ?? null;
        if (
            (!is_int($id) && (!is_string($id) || !preg_match('/^[A-Za-z0-9_-]{1,64}$/D', $id)))
            || !is_string($name)
            || preg_match('/^\p{White_Space}*$/uD', $name)
            || mb_strlen($name, 'UTF-8') > 200
            || !is_int($price)
        ) {
            throw new CatalogReadException(self::ERROR_MESSAGE);
        }

        $image = $product->image_url ?? '';
        if (!is_string($image)) {
            $image = '';
        } elseif (
            !preg_match('~^/uploads/[a-z0-9_-]+\.webp$~iD', $image)
            && (
                filter_var($image, FILTER_VALIDATE_URL) === false
                || !in_array(strtolower((string) parse_url($image, PHP_URL_SCHEME)), ['http', 'https'], true)
            )
        ) {
            $image = '';
        }

        return ['id' => (string) $id, 'name' => $name, 'price' => $price, 'image_url' => $image];
    }
}
