<?php

declare(strict_types=1);

namespace Ramat\Htzshop\Catalog;

final class DbCatalogSource implements CatalogSource
{
    public function search(string $query): array
    {
        throw new CatalogReadException('Database catalog source is not configured');
    }
}
