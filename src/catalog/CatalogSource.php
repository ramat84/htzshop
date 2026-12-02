<?php

declare(strict_types=1);

namespace Ramat\Htzshop\Catalog;

interface CatalogSource
{
    /**
     * @return array{products: list<array{id: string, name: string, price: int, image_url: string}>, message: ?string}
     */
    public function search(string $query): array;
}
