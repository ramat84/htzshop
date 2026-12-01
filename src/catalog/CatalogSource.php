<?php

declare(strict_types=1);

namespace Ramat\Htzshop\Catalog;

interface CatalogSource
{
    public function search(string $query): array;
}
