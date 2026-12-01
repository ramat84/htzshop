# Shop website

Single-application Hebrew RTL product search website served by one PHP front controller (`src/index.php`) with a React + TypeScript frontend compiled into `src/public/assets/`. Runs locally without containers or a database.

## Prerequisites

- PHP 8.5 or later with the `mbstring` extension enabled
- Node.js and npm (for TypeScript checking and Vite/Tailwind CSS asset builds)

## Install, build, and start

Search requires a readable catalog CSV. The default catalog file is outside version control. Place the supplied `catalog_no_prices.csv` at `migration/catalog_no_prices.csv` under the repository root, creating the `migration/` directory if needed.

From a clean checkout, install frontend build dependencies, verify TypeScript types, and build the static CSS/JS bundles into `src/public/assets/`:

```bash
cd src/react
npm ci
npm run typecheck
npm run build
```

Start the PHP built-in development server from the repository root using `src/index.php` as the router script:

```bash
php -S localhost:8080 src/index.php
```

If you keep the CSV elsewhere, set `HTZSHOP_CSV_PATH` when starting the server.

```bash
HTZSHOP_CSV_PATH=/absolute/path/to/catalog_no_prices.csv php -S localhost:8080 src/index.php
```

To run under a custom base path (for example `/shop`):

```bash
HTZSHOP_BASE_PATH=/shop php -S localhost:8080 src/index.php
```

The built-in PHP server is for local development only.

## Settings

Settings are read from shell environment variables first, falling back to an optional untracked `src/.env` file, and then to built-in defaults. Copy `src/.env.example` to `src/.env` if you want local defaults in a file.

| Variable | Default | Meaning |
|---|---|---|
| `HTZSHOP_BASE_PATH` | `""` | URL mount prefix. Trailing slashes are stripped; `"/"` normalizes to `""`; non-empty values are prefixed with `/` (e.g. `"/shop"`). |
| `HTZSHOP_CSV_PATH` | `<repo_root>/migration/catalog_no_prices.csv` | Path to the product catalog CSV file. Relative paths resolve against the repository root. |
| `HTZSHOP_CATALOG_SOURCE` | `"csv"` | Active catalog implementation (`"csv"` for `CsvCatalogSource`, `"db"` for `DbCatalogSource`). Any other value throws `CatalogReadException`. |

## Architecture and interfaces

### Backend (`src/`)

- `src/index.php`: Front controller and router. Strips `HTZSHOP_BASE_PATH` from the raw request URI path before any unencoded `?` delimiter (preserving `%2F` and `.`), serves regular non-hidden, non-PHP files strictly within `realpath(src/public/)`, routes `/`, `/search/<query>`, and `404`, and renders `<html lang="he" dir="rtl">` with embedded JSON in `<script id="initial-data" type="application/json">` and a `<noscript>` Hebrew fallback. Errors suppress stack traces and return HTTP 503 with a generic Hebrew message while logging details via `error_log()`.
- `src/config/ShopConfig.php` (`Ramat\Htzshop\Config\ShopConfig`): Loads, validates, and exposes `getBasePath()`, `getCsvPath()`, and `getCatalogSource()`.
- `src/routing/QueryNormalizer.php` (`Ramat\Htzshop\Routing\QueryNormalizer`): `normalize(string $rawQuery): string` trims and collapses Unicode whitespace to a single ASCII space, truncates to `MAX_QUERY_LENGTH` (`200`) UTF-8 characters, and preserves special characters (`/ ? # % . " < > & ' +`). `splitWords(string $normalizedQuery): array` splits words on spaces.
- `src/catalog/CatalogSource.php` (`Ramat\Htzshop\Catalog\CatalogSource`): Single interface with `search(string $query): array`, returning up to 24 product associative arrays (`id`, `name`, `brand`, `category`, `subcategory`, `description`, `attributes`, `image_url`, optional `price` float).
- `src/catalog/CsvCatalogSource.php` (`Ramat\Htzshop\Catalog\CsvCatalogSource`): Streams the CSV file, strips optional UTF-8 BOM (`\xEF\xBB\xBF`), validates the 8-column header (plus optional 9th `price` column), skips and logs malformed rows, filters `image_url` to `http`/`https`, matches all query words case-insensitively across `name`, `brand`, `category`, `subcategory`, `description`, and `attributes`, and ranks exact name matches (tier 3), all-words-in-name matches (tier 2), and cross-field matches (tier 1) with ascending `id` tie-breaking.
- `src/catalog/DbCatalogSource.php` (`Ramat\Htzshop\Catalog\DbCatalogSource`): Placeholder implementation throwing `CatalogReadException` until MariaDB/`mysqli` integration is added.
- `src/catalog/CatalogReadException.php` (`Ramat\Htzshop\Catalog\CatalogReadException`): Exception mapped by `src/index.php` to HTTP 503.

### Frontend (`src/react/`, `src/types/`)

- `src/types/product.ts`: Shared TypeScript contracts (`PageKind`, `Product`, `InitialPageData`).
- `src/react/src/query.ts`: Client-side `normalizeQuery()`, `buildSearchUrl()`, and `isSafeHttpUrl()`. Query normalization in PHP and TypeScript uses the Unicode `White_Space` property and preserves `U+FEFF`. For searches consisting of `.` or `..`, the URL includes an encoded trailing space to keep the browser from resolving the query as a path segment. The server trims that space when normalizing the query.
- `src/react/src/main.tsx`, `src/react/App.tsx`, `src/react/SearchBox.tsx`, `src/react/ResultsGrid.tsx`, `src/react/ProductCard.tsx`: React 19 + strict TypeScript UI styled with Tailwind CSS v4 (`@tailwindcss/postcss`) and `autoprefixer`. Reads `#initial-data`, navigates on submit without `fetch()`, resets loading state on `pageshow`, lazy-loads square center-cropped images with an error placeholder, and hides prices when absent.
- Browser support policy is declared in `src/react/package.json` under `browserslist` (`last 2 Chrome versions`, `last 2 Firefox versions`, `last 2 Edge versions`, `last 2 Safari versions`) and enforced by PostCSS Autoprefixer and Vite `build.target` / `build.cssTarget`.

## Future web server and database integration contract

Future infrastructure and database tasks plug into this application without changing `src/index.php` routing logic or React components:

1. **Web server (`nginx` + `PHP-FPM`)**:
   - Set the public web root to `src/public/` so `<base_path>/assets/*` resolves directly to `src/public/assets/*`.
   - Block access to dotfiles (`~ /\.`) and ensure `src/catalog/`, `src/config/`, `src/routing/`, `src/react/`, `src/types/`, `src/.env*`, and `migration/` are never web-accessible.
   - Pass all non-asset page routes (`<base_path>/`, `<base_path>/search/...`, and unknown paths for PHP 404 rendering) to `src/index.php` via `fastcgi_pass`, forwarding the raw `REQUEST_URI` intact so encoded slashes (`%2F`) and dots (`.`) inside `<query>` are decoded by `src/index.php` rather than rejected or rewritten by the web server.
2. **Database (`DbCatalogSource` + `mysqli`)**:
   - Implement `Ramat\Htzshop\Catalog\CatalogSource::search(string $query): array` in `src/catalog/DbCatalogSource.php` using `mysqli` prepared statements against the `products` table, returning the same fields (`id`, `name`, `brand`, `category`, `subcategory`, `description`, `attributes`, `image_url`, and optional `price` float when present), applying all-word matching, 3-tier ranking + ascending `id` tie-break, and `LIMIT 24`.
   - Activate the database driver by setting `HTZSHOP_CATALOG_SOURCE=db`.
