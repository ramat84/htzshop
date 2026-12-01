# Design: Shop website

## Source

`docs/plans/llm/plans/shop.md` (user product: `docs/plans/user/product.md`, mockup: `docs/plans/user/assets/PastedGraphic-1.png`, data: `migration/catalog_no_prices.csv`, `migration/README.md`, composer config: `composer.json`). Replaces the earlier incomplete design in full.

## Overview

### Pattern

Single application with a layered PHP + React architecture served from one PHP front controller (`src/index.php`). No separate services, no JSON API endpoints, no browser `fetch()` requests, no containers, and no live database connection in this phase.

```
Browser
  │  GET /, /search/<encoded_query>, /assets/*
  ▼
[src/index.php] (Router & HTML Shell Renderer)
  ├── static GET /assets/* ──▶ [src/public/assets/*] (contained by realpath)
  ├── non-public path      ──▶ HTTP 404 Hebrew page
  └── page route (/, /search/*)
        ├── [ShopConfig] (reads HTZSHOP_BASE_PATH, HTZSHOP_CSV_PATH, HTZSHOP_CATALOG_SOURCE)
        ├── [QueryNormalizer] (trim, collapse spaces, max 200 UTF-8 chars, preserve special chars)
        └── [CatalogSource interface]
              ├── default (csv): [CsvCatalogSource] ──▶ CSV file (migration/catalog_no_prices.csv)
              └── future  (db):  [DbCatalogSource]  ──▶ stub for future mysqli implementation
  │
  ▼ returns HTML (<html lang="he" dir="rtl">)
    + <script id="initial-data" type="application/json">{page, query, products, error, base_path}</script>
    + <noscript> Hebrew fallback
    + built CSS/JS from src/public/assets/
  ▼
[React App (src/react/)] hydrates/mounts initial-data
  ├── Header (htzone + green dot logo -> home; "חיפוש מוצרים" -> focuses/scrolls to input)
  ├── Hero ("מה בא לכם למצוא?" + subtitle) + SearchBox (input, × clear, black "חיפוש" pill)
  └── State view: home (no results) | loading | results grid | no-results | error (503) | 404
```

### Data Flow

1. Browser requests `<base_path>/`, `<base_path>/search/<encoded_query>`, `<base_path>/assets/<file>`, or an unknown path.
2. `src/index.php` strips `HTZSHOP_BASE_PATH` from the raw request URI path (before any unencoded `?` query delimiter) without decoding `%2F` prematurely.
3. Static asset requests matching existing non-hidden, non-PHP files inside `realpath(src/public/)` are served with appropriate `Content-Type` headers; requests to `src/catalog/*`, `src/config/*`, `src/react/*`, `src/types/*`, `src/.env*`, `migration/*`, or any non-public file return HTTP 404.
4. For `/`, `src/index.php` emits HTTP 200 with `page: "home"`, `query: ""`, `products: []`, `error: null`. No catalog read is needed on home.
5. For `/search/<encoded_query>`, `src/index.php` extracts the raw segment after `/search/`, applies `rawurldecode()`, and normalizes the query via `QueryNormalizer`. If normalized query is `""`, `src/index.php` redirects (`302`) to `<base_path>/`. Otherwise it instantiates the configured `CatalogSource`, executes `search($query)`, and embeds up to 24 matching products into `<script id="initial-data" type="application/json">`. If `CatalogReadException` is thrown, `src/index.php` logs details to stderr (`error_log`), returns HTTP 503, and sets `page: "error"` with a generic Hebrew message.
6. Any other path returns HTTP 404 with `page: "not_found"`.
7. In the browser, React mounts `<App />` from `#initial-data`. Submitting the search box sets `isLoading = true` (showing the CSS loading state) and navigates via `window.location.assign()` to `<base_path>/search/<encodeURIComponent(normalized)>` (or `<base_path>/` when empty). Returning via browser Back/Forward triggers the `pageshow` listener, resetting `isLoading` to `false`.

## Technology

### Runtime and Toolchain Choices

| Choice | Pinned Version | Reason | Alternatives Rejected | Trade-off |
|---|---|---|---|---|
| PHP runtime | `8.5.x` (`declare(strict_types=1)`) | Matches project `Dockerfile` (`8.5.13`) and local runtime; supports typed properties, `str_starts_with`, `mbstring`, `fgetcsv(..., escape: '')` | PHP 8.4 (older), PHP 8.6 (not in project stack) | Requires `mbstring` extension for UTF-8 case-folding and 200-char slicing |
| React | `19.3.1` (`^19.0.0`) | Matches R6, modern JSX transform, clean DOM escaping | Plain DOM manipulation (harder component boundaries), React 18 (older) | Full page load per search means React mounts fresh per navigation |
| TypeScript | `5.9.3` (`^5.7.2`) | Strict compile-time checking (`strict: true`, `noEmit: true`) per R6 | JavaScript (violates R6), JSDoc-only types (weaker enforcement) | Requires Node/npm build step |
| CSS library | Tailwind CSS `4.3.5` (`tailwindcss` + `@tailwindcss/postcss` `4.3.5`) | Closest to mockup's minimalist RTL utility layout (see comparison below) | Bootstrap 5, plain CSS | Requires `@tailwindcss/postcss` and build step |
| PostCSS + Autoprefixer | `postcss` `8.5.34`, `autoprefixer` `10.7.1`, `browserslist` `4.29.6` | Enforces browser support targets (`last 2` Chrome/Firefox/Edge/Safari) across CSS output | Unprefixed CSS (risks vendor differences) | Extra PostCSS config file under `src/react/` |
| Build tool | Vite `6.4.6` (`^6.0.0`) + `@vitejs/plugin-react` `4.7.0` | Fast ESBuild/Rollup bundling, explicit `build.target` and `build.cssTarget`, deterministic asset filenames into `src/public/assets/` | Webpack (heavy config), `cdn.tailwindcss.com` (runtime CDN script, violates offline/pinned build & R7) | Requires Node build before serving; zero runtime Node process |

### CSS Library Comparison (R4)

| Option | RTL Support | Closeness to Mockup | Bundle & JS Footprint | Decision & Trade-off |
|---|---|---|---|---|
| **Tailwind CSS v4** (`tailwindcss` + `@tailwindcss/postcss`) | Native logical utilities (`ms-`, `me-`, `ps-`, `pe-`, `start-`, `end-`) and `dir="rtl"` handling | Matches mockup's airy neutral surface, full-pill search bar, black pill CTA button, `htzone` lime dot, and clean 4-col card grid directly without theme overrides | Purged CSS only (~5–15 KB); zero runtime JS | **Selected.** Requires `@tailwindcss/postcss` in `src/react/postcss.config.js` and emits modern CSS (`@layer`, `oklch`) supported by all target browsers |
| **Bootstrap 5** (`bootstrap.rtl.min.css`) | Supported via separate RTL CSS build | Default rectangular form inputs, blue focus rings, and heavy component styling diverge from mockup; needs extensive overrides | Larger CSS payload; optional JS components unnecessary | **Rejected.** Less faithful to mockup without heavy customization |
| **Plain custom CSS** | Manual logical properties | Exact if hand-authored, but violates R4 requirement to use one CSS library | Smallest if handwritten, high boilerplate | **Rejected.** Does not satisfy R4 |

### Browser Support Targets (R7)

Target policy: **last 2 major versions of Chrome, Firefox, Edge, and Safari**.

- Configured in `src/react/package.json` under `"browserslist": ["last 2 Chrome versions", "last 2 Firefox versions", "last 2 Edge versions", "last 2 Safari versions"]`.
- Enforced on CSS by `autoprefixer` via `src/react/postcss.config.js`.
- Enforced on JS and CSS minification/downleveling in `src/react/vite.config.ts` by resolving `browserslist` entries into esbuild `build.target` and `build.cssTarget` browser tokens.
- Verified compatibility: CSS Grid, `aspect-ratio`, `object-fit: cover`, `loading="lazy"`, `unicode-bidi: plaintext`, `@layer`, and `oklch` are all supported in the last two major releases of all four browsers.

## Structure

All application source, build configs, settings examples, and built assets live strictly under `src/`. Workflow documentation lives in `docs/code/shop.md` and tests in `tests/shop/`. Stray root artifacts from the earlier incomplete run must be deleted.

| Path | Single Responsibility | Action |
|---|---|---|
| `public/` (repo root) | Stray build output from prior incomplete run | delete |
| `tailwind.config.js` (repo root) | Stray Tailwind v3 config at repo root | delete |
| `postcss.config.js` (repo root) | Stray PostCSS config at repo root | delete |
| `src/.env.example` | Document shop environment variables (`HTZSHOP_*`) | create |
| `src/index.php` | Single PHP front controller, static `src/public/` server, router, HTML shell renderer | create |
| `src/config/ShopConfig.php` | Load and normalize `HTZSHOP_BASE_PATH`, `HTZSHOP_CSV_PATH`, `HTZSHOP_CATALOG_SOURCE` | create |
| `src/routing/QueryNormalizer.php` | Normalize search query (trim, collapse whitespace, max 200 UTF-8 chars, preserve special chars) | create |
| `src/catalog/CatalogSource.php` | PHP interface defining `search(string $query): array` | create |
| `src/catalog/CatalogReadException.php` | Exception thrown when catalog source cannot be read/parsed (maps to HTTP 503) | create |
| `src/catalog/CsvCatalogSource.php` | CSV implementation of `CatalogSource` with BOM handling, row validation, word matching, ranking | create |
| `src/catalog/DbCatalogSource.php` | Stub implementation of `CatalogSource` documenting future `mysqli` prepared-statement integration | create |
| `src/catalog/src.php` | Legacy broken class file | delete |
| `src/catalog/db.php` | Legacy broken stub file | delete |
| `src/types/product.ts` | Shared TypeScript interfaces (`Product`, `PageKind`, `InitialPageData`) | replace |
| `src/react/package.json` | Frontend dependencies, build/typecheck scripts, and `browserslist` config | replace |
| `src/react/postcss.config.js` | PostCSS plugins (`@tailwindcss/postcss`, `autoprefixer`) | create |
| `src/react/tsconfig.json` | Strict TypeScript config covering `src/**/*`, `*.tsx`, and `../types/**/*.ts` | replace |
| `src/react/vite.config.ts` | Vite config building `src/main.tsx` to `src/public/assets/app.{js,css}` with `browserslist` targets | replace |
| `src/react/index.html` | Legacy standalone HTML containing `cdn.tailwindcss.com` | delete |
| `src/react/src/index.css` | Tailwind v4 `@import "tailwindcss";`, `@theme`, RTL & `unicode-bidi: plaintext`, CSS spinner | replace |
| `src/react/src/query.ts` | Client-side `normalizeQuery()`, `buildSearchUrl()`, and `isSafeHttpUrl()` | create |
| `src/react/src/main.tsx` | Parse `#initial-data` JSON script tag and mount `<App />` | replace |
| `src/react/App.tsx` | Root layout shell (header, hero, `SearchBox`, state views, `pageshow` reset) | replace |
| `src/react/SearchBox.tsx` | Rounded search input with `×` clear/focus control and black `חיפוש` pill button | replace |
| `src/react/ResultsGrid.tsx` | Results heading `"מצאנו מוצרים בשבילכם"` and responsive 1/2/3/4-column CSS grid | replace |
| `src/react/ProductCard.tsx` | Product card with fixed `aspect-square` lazy-loaded image, `onError` placeholder, name, optional `₪` price | replace |
| `src/public/assets/app.js` | Built frontend JS bundle (generated by Vite build) | create (build) |
| `src/public/assets/app.css` | Built frontend CSS bundle (generated by Vite build) | create (build) |
| `src/public/css/styles.css` | Legacy unbuilt CSS file | delete (via `emptyOutDir`) |
| `src/public/js/styles.css` | Legacy build artifact | delete (via `emptyOutDir`) |
| `docs/code/shop.md` | Install, build, start commands (no containers), settings, and future nginx/php-fpm/DB contract | create |
| `tests/shop/` | Automated test suite (created by test-writer) | external (test-writer) |

*Note on PHP file loading:* Because `composer.json` maps `Ramat\Htzshop\` to `src/` while feature directory names under `src/` (`catalog/`, `config/`, `routing/`) are lowercase, `src/index.php` loads PHP classes explicitly via `require_once` without requiring `vendor/autoload.php`.

## Components

### 1. Configuration (`src/config/ShopConfig.php`)

- **Responsibility:** Read shop environment configuration (`getenv` / `$_ENV` and optional `src/.env` file, with shell environment variables taking precedence over `src/.env`), validate values, and expose typed accessors.
- **Dependencies:** PHP standard library only.
- **Configuration Keys:**

| Env Var | Default | Meaning & Normalization |
|---|---|---|
| `HTZSHOP_BASE_PATH` | `""` | URL prefix where the app is mounted. Normalized by stripping trailing `/`; `"/"` becomes `""`; non-empty values get a leading `/` (e.g. `"/shop"`). |
| `HTZSHOP_CSV_PATH` | `<repo_root>/migration/catalog_no_prices.csv` | Path to catalog CSV file. Relative paths resolve against repository root (`dirname(__DIR__, 2)`). |
| `HTZSHOP_CATALOG_SOURCE` | `"csv"` | Active catalog driver: `"csv"` (`CsvCatalogSource`) or `"db"` (`DbCatalogSource`). Any unknown value throws `CatalogReadException`. |

- **Interface Signature:**
  ```php
  namespace Ramat\Htzshop\Config;

  final class ShopConfig
  {
      public function __construct(
          string $basePath,
          string $csvPath,
          string $catalogSource
      );

      public static function fromEnvironment(?string $projectRoot = null): self;
      public function getBasePath(): string;
      public function getCsvPath(): string;
      public function getCatalogSource(): string;
  }
  ```

### 2. Query Normalizer (`src/routing/QueryNormalizer.php` & `src/react/src/query.ts`)

- **Responsibility:** Enforce identical query normalization on PHP and TypeScript without stripping `/ ? # % . " < >`.
- **Dependencies:** `mbstring` extension in PHP; standard ES2022 `Array.from` in TypeScript.
- **Rules:**
  1. Trim leading and trailing Unicode whitespace.
  2. Collapse one or more consecutive whitespace characters (`\s+`) into a single ASCII space `' '`.
  3. Truncate to at most 200 Unicode characters (`mb_substr(..., 0, 200, 'UTF-8')` / `Array.from(...).slice(0, 200).join('')`), trimming any trailing space left at the cut boundary.
  4. Preserve all non-whitespace characters verbatim, including `/`, `?`, `#`, `%`, `.`, `"`, `<`, `>`, `&`, `'`, `+`, Hebrew, and English.
- **Interface Signatures:**
  ```php
  namespace Ramat\Htzshop\Routing;

  final class QueryNormalizer
  {
      public const MAX_QUERY_LENGTH = 200;

      public static function normalize(string $rawQuery): string;
      /** @return list<string> */
      public static function splitWords(string $normalizedQuery): array;
  }
  ```
  ```ts
  export const MAX_QUERY_LENGTH = 200;
  export function normalizeQuery(rawQuery: string): string;
  export function buildSearchUrl(basePath: string, rawQuery: string): string;
  export function isSafeHttpUrl(rawUrl: string): boolean;
  ```

### 3. Catalog Interface & Implementations (`src/catalog/`)

- **Responsibility:** Abstract product search behind one PHP interface (`CatalogSource`), provide the CSV implementation (`CsvCatalogSource`), and provide the DB placeholder stub (`DbCatalogSource`).
- **Dependencies:** `QueryNormalizer`, `CatalogReadException`.
- **Interface Signatures:**
  ```php
  namespace Ramat\Htzshop\Catalog;

  interface CatalogSource
  {
      /**
       * @return list<array{
       *     id: string,
       *     name: string,
       *     brand: string,
       *     category: string,
       *     subcategory: string,
       *     description: string,
       *     attributes: string,
       *     image_url: string,
       *     price?: float
       * }>
       * @throws CatalogReadException When the underlying catalog cannot be read or is malformed.
       */
      public function search(string $query): array;
  }
  ```
  ```php
  namespace Ramat\Htzshop\Catalog;

  final class CatalogReadException extends \RuntimeException {}
  ```
  ```php
  namespace Ramat\Htzshop\Catalog;

  final class CsvCatalogSource implements CatalogSource
  {
      public const MAX_RESULTS = 24;
      public const EXPECTED_COLUMNS = [
          'id', 'name', 'brand', 'category', 'subcategory', 'description', 'attributes', 'image_url',
      ];

      public function __construct(string $csvPath);
      public function search(string $query): array;
  }
  ```
  ```php
  namespace Ramat\Htzshop\Catalog;

  final class DbCatalogSource implements CatalogSource
  {
      public function search(string $query): array; // Throws CatalogReadException("Database catalog source is not configured") until mysqli is wired
  }
  ```
- **CsvCatalogSource Behavior (R12, R17, R18):**
  - On `search($query)`: normalize `$query`. Even if normalized query is empty (`""`), still validate/load CSV or return `[]`? Note: home `/` does not call `search()`, and `/search/` with empty query redirects to `/`, so `search()` always receives a non-empty normalized query (and if called directly with `""` in unit tests, validates CSV accessibility first and returns `[]`).
  - Open CSV file (`is_file`, `is_readable`, `fopen`); failure throws `CatalogReadException` (logged without leaking path to user).
  - Read first 3 bytes: if `"\xEF\xBB\xBF"`, keep position at byte 3 (BOM stripped); otherwise `rewind()`.
  - Parse header with `fgetcsv($handle, 0, ',', '"', '')`. Must match `EXPECTED_COLUMNS` (8 cols) or `EXPECTED_COLUMNS` + `['price']` (9 cols); empty file or mismatched header throws `CatalogReadException`.
  - Loop data rows with `fgetcsv($handle, 0, ',', '"', '')`. Skip completely blank lines (`[null]`).
  - If `count($fields) !== count($header)`: `error_log("CSV row {$rowNumber}: invalid column count")` and `continue`.
  - Trim `id` and `name`. If `id === ''` or `name === ''`: `error_log("CSV row {$rowNumber}: missing id or name")` and `continue`.
  - Validate `image_url`: only `http` or `https` schemes (`filter_var` + `parse_url($url, PHP_URL_SCHEME)` in `['http', 'https']`); invalid or other schemes become `""`.
  - Optional `price` (when 9th `price` column exists): if trimmed value is `""`, omit `'price'` key; if valid non-negative finite numeric string, cast to `float`; otherwise log via `error_log` and omit `'price'`.
  - Matching & Ranking:
    - Split normalized query into lowercase UTF-8 words (`mb_strtolower($word, 'UTF-8')`).
    - A product matches iff **every** query word appears (`mb_stripos` / `str_contains` on `mb_strtolower(..., 'UTF-8')`) in at least one of the 6 fields: `name`, `brand`, `category`, `subcategory`, `description`, `attributes` (words may match across different fields).
    - Tier 3 (`rank = 3`): exact match `mb_strtolower(trim($product['name']), 'UTF-8') === $lowerNormalizedQuery`.
    - Tier 2 (`rank = 2`): every query word appears in `mb_strtolower($product['name'], 'UTF-8')`.
    - Tier 1 (`rank = 1`): matched across the 6 fields.
    - Sort descending by `rank`, tie-break ascending by `strcmp($a['id'], $b['id'])`.
    - Return `array_slice($rankedProducts, 0, self::MAX_RESULTS)`.

### 4. Front Controller & Router (`src/index.php`)

- **Responsibility:** Act as the single PHP entry point (compatible with `php -S localhost:8080 src/index.php` and nginx/PHP-FPM), serve static files strictly from `src/public/`, route `/`, `/search/<encoded_query>`, and 404, invoke `CatalogSource`, and render the complete HTML document with embedded JSON payload.
- **Dependencies:** `ShopConfig`, `QueryNormalizer`, `CatalogSource`, `CsvCatalogSource`, `DbCatalogSource`, `CatalogReadException`.
- **Routing & HTTP Contract:**

| Request URI (after stripping `HTZSHOP_BASE_PATH`) | Method | Behavior & Response |
|---|---|---|
| `/assets/<subpath>` (or file inside `src/public/`) | `GET`, `HEAD` | Verify `realpath` is a regular file inside `realpath(__DIR__ . '/public')`, filename does not start with `.`, and extension is not `.php`. Serve with MIME type (`text/css; charset=utf-8`, `application/javascript; charset=utf-8`, etc.) and `X-Content-Type-Options: nosniff`. Otherwise HTTP 404. Never `return false;`. |
| `/` or `""` | `GET`, `HEAD` | HTTP 200 HTML; `page: "home"`, `query: ""`, `products: []`, `error: null`. |
| `/search/<raw_segment>` | `GET`, `HEAD` | Extract raw substring after `/search/` from path (before unencoded `?`), `rawurldecode()`, `QueryNormalizer::normalize()`. If `""` -> HTTP 302 `Location: <base_path>/`. Otherwise call `CatalogSource::search($query)`: on success HTTP 200 HTML with `page: "search"`, `query`, `products`, `error: null`; on `CatalogReadException` log via `error_log`, return HTTP 503 HTML with `page: "error"`, `query`, `products: []`, `error: "לא ניתן לטעון את קטלוג המוצרים כרגע. נסו שוב בעוד מספר רגעים."`. |
| Any other path (including `/src/*`, `/catalog/*`, `/config/*`, `/react/*`, `/types/*`, `/.env*`, `/migration/*`, `/search`) | Any | HTTP 404 HTML with `page: "not_found"`, `query: ""`, `products: []`, `error: null`. |

- **Security Headers:** Every HTML response sends `Content-Type: text/html; charset=utf-8`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, and `Referrer-Policy: strict-origin-when-cross-origin`. No PHP error stack traces or file paths are ever rendered (`display_errors` suppressed in output).

### 5. React Shell & State Controller (`src/react/src/main.tsx`, `src/react/App.tsx`)

- **Responsibility:** Parse `#initial-data`, render the RTL page shell matching the mockup, handle search submission navigation, reset loading state on `pageshow`, and switch between home, loading, results, no-results, 503 error, and 404 views.
- **Dependencies:** `SearchBox`, `ResultsGrid`, `query.ts`, `product.ts`.
- **Props / State:**
  - `AppProps`: `{ initialData: InitialPageData }`
  - Local state: `inputQuery: string` (initialized from `initialData.query`), `isLoading: boolean` (initially `false`).
  - `useEffect` subscribes to `window` `'pageshow'` event to set `isLoading = false` and resync `inputQuery` to `initialData.query` (ensuring browser Back/Forward from bfcache clears the loading spinner).
  - Header:
    - Brand logo link (`<a href={homeUrl}>`): bold `htzone` + lime-green dot (`●`), `min-h-[44px]`.
    - Search anchor link (`<a href={`${homeUrl}#search-input`}>`): search SVG icon + `חיפוש מוצרים`, `min-h-[44px]`. When clicked on a page where `#search-input` is present, prevents default jump, calls `searchInputRef.current?.focus()`, and `scrollIntoView({ block: 'center' })` (smooth scrolling handled by CSS `scroll-behavior: smooth`).
  - Hero & SearchBox (shown on `home`, `search`, and `error` pages):
    - `<h1>`: `מה בא לכם למצוא?`
    - `<p>`: `תארו מה אתם מחפשים, אנחנו נמצא מוצרים מתאימים`
    - `<SearchBox />`
  - State views below SearchBox:
    - `isLoading === true`: CSS spinner + `"מחפשים מוצרים..."` (`role="status"`, `aria-live="polite"`).
    - `initialData.page === 'error'`: Alert panel displaying generic Hebrew message (`initialData.error`) + `"נסו שוב"` button (`min-h-[44px]`, calls `window.location.reload()`).
    - `initialData.page === 'search'` and `products.length === 0`: Hebrew message `לא נמצאו מוצרים עבור "{initialData.query}"` (React JSX text interpolation).
    - `initialData.page === 'search'` and `products.length > 0`: `<ResultsGrid products={initialData.products} />`.
    - `initialData.page === 'not_found'`: Hebrew 404 heading/message `"העמוד שחיפשתם לא נמצא"` + link `<a href={homeUrl}>חזרה לדף הבית</a>` (`min-h-[44px]`).

### 6. SearchBox (`src/react/SearchBox.tsx`)

- **Responsibility:** Render the rounded search pill with text input, `×` clear button, and black `חיפוש` submit button.
- **Props Signature:**
  ```ts
  export interface SearchBoxProps {
      query: string;
      inputRef: React.RefObject<HTMLInputElement | null>;
      isSubmitting: boolean;
      onQueryChange: (nextQuery: string) => void;
      onSubmit: () => void;
  }
  ```
- **Behavior:**
  - `<input id="search-input" type="text" dir="auto" ...>` styled with `unicode-bidi: plaintext` and `min-h-[44px]`.
  - `×` clear button (`type="button"`, `aria-label="נקה חיפוש"`, `min-w-[44px] min-h-[44px]`, rendered when `query.length > 0`): calls `onQueryChange('')` and `inputRef.current?.focus()`, without navigating or altering the URL.
  - Submit button (`type="submit"`, black pill `bg-neutral-950 text-white rounded-full min-h-[44px]`): search SVG icon + `חיפוש`.

### 7. ResultsGrid (`src/react/ResultsGrid.tsx`)

- **Responsibility:** Render the results section heading (`מצאנו מוצרים בשבילכם`) and responsive CSS Grid of `ProductCard` components.
- **Props Signature:**
  ```ts
  export interface ResultsGridProps {
      products: Product[];
  }
  ```
- **Layout Breakpoints (R3):**
  - Grid container: `grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-5 sm:gap-6`
  - Mobile (`360px`): 1 column (and 2 columns at `>=640px`), zero overflow (`min-w-0`).
  - Tablet (`768px`): 3 columns (`md:grid-cols-3`, within R3's 2–3 tablet rule).
  - Desktop (`1024px–1920px`): 4 columns (`lg:grid-cols-4`), centered inside `max-w-7xl mx-auto px-4 sm:px-6 lg:px-8`.

### 8. ProductCard (`src/react/ProductCard.tsx`)

- **Responsibility:** Render a single product card with fixed square image container, center-cropped lazy-loaded image, `onError` neutral placeholder, mixed-language-safe product name, and optional price in shekels (`₪`).
- **Props Signature:**
  ```ts
  export interface ProductCardProps {
      product: Product;
  }
  ```
- **Behavior (R1, R13, R14, R17):**
  - Image frame (`w-full aspect-square bg-neutral-100 overflow-hidden`) ALWAYS renders regardless of whether `price` is defined.
  - Only if `isSafeHttpUrl(product.image_url)` and `!imageFailed`: render `<img src={product.image_url} alt={product.name} loading="lazy" className="w-full h-full object-cover object-center block" onError={() => setImageFailed(true)} />`.
  - Otherwise render neutral placeholder `<div>` (`role="img"`, `aria-label={product.name}`) filling the `aspect-square` box cleanly with zero layout shift.
  - Product name (`<h3>`): `dir="auto"` and CSS `unicode-bidi: plaintext`, `min-w-0`, clean wrapping (`line-clamp-2`).
  - Price (`<p>`): rendered ONLY when `typeof product.price === 'number' && Number.isFinite(product.price)`. Formatted in shekels (`₪` + integer or 2-decimal number, e.g., `₪699` / `₪699.90`). When `price` is absent, nothing is rendered in its place.

## Data Model

### Product (CSV & JSON Representation)

| Field | Type | Required | Constraints / Notes |
|---|---|---|---|
| `id` | `string` | Yes | Trimmed non-empty unique identifier (e.g., `P0001`). Used as tie-breaker in search ranking. |
| `name` | `string` | Yes | Trimmed non-empty product title; may mix Hebrew and English. |
| `brand` | `string` | Yes | Brand string (may be empty `""`). |
| `category` | `string` | Yes | Top-level category string. |
| `subcategory` | `string` | Yes | Subcategory string. |
| `description` | `string` | Yes | Product description (may contain quotes/newlines in CSV). |
| `attributes` | `string` | Yes | Pipe-separated `key: value` string. |
| `image_url` | `string` | Yes | Validated `http://` or `https://` URL, or `""` if invalid/unsafe. |
| `price` | `number` (`float`) | No | Optional non-negative float. Omitted from JSON when absent in CSV. |

### InitialPageData (Embedded JSON Payload in `#initial-data`)

```ts
export type PageKind = 'home' | 'search' | 'error' | 'not_found';

export interface Product {
    id: string;
    name: string;
    brand: string;
    category: string;
    subcategory: string;
    description: string;
    attributes: string;
    image_url: string;
    price?: number;
}

export interface InitialPageData {
    page: PageKind;
    query: string;
    products: Product[];
    error: string | null;
    base_path: string;
}
```

### Access Patterns

- **Home (`/`):** No catalog read. `page = "home"`, `products = []`.
- **Search (`/search/<query>`):** Single pass over CSV in `CsvCatalogSource::search($query)` matching all query words across the 6 text fields (`name`, `brand`, `category`, `subcategory`, `description`, `attributes`), ranking into 3 tiers + `id` tie-break, capped at 24 products.
- **Future DB migration (deferred):** `DbCatalogSource` will query `products` table via `mysqli` prepared statements (`SELECT id, name, brand, category, subcategory, description, attributes, image_url, price ... LIMIT 24`).

## Security

### Trust Boundaries

| Boundary | Threat | Protection |
|---|---|---|
| URL path / query -> HTML `<title>`, `<noscript>` | Reflected XSS | `htmlspecialchars($val, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8')` |
| URL path / CSV data -> `<script id="initial-data">` | Script breakout (`</script>`), XSS | `json_encode($payload, JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT | JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR)` |
| `InitialPageData` -> React DOM | XSS via special chars (`< > " ' / ? # % .`) | React JSX automatic escaping only; no `dangerouslySetInnerHTML`, no `innerHTML`, no manual `escapeHtml()` helper |
| CSV `image_url` -> `<img src>` | `javascript:`, `data:`, `file:` scheme injection | Server validates `http`/`https` via `filter_var` + `parse_url`; client re-checks `^https?:\/\/` before rendering `<img>` |
| HTTP requests -> filesystem | Source, `.env`, CSV disclosure or path traversal | `src/index.php` never returns `false`; static serving strictly enforces `realpath` containment inside `realpath(src/public/)`, blocks dotfiles and `.php` |
| Catalog errors -> HTTP 503 response | Internal path/trace disclosure | User sees fixed generic Hebrew message; full reason logged only via `error_log` to stderr |

### Input & CSV Validation

- **Query normalization:** Preserves `/ ? # % . " < >` (no stripping!). Trims, collapses whitespace, caps at 200 UTF-8 characters. Client encodes with `encodeURIComponent()`; server parses raw `REQUEST_URI` path after `/search/` and decodes with `rawurldecode()`.
- **CSV parsing:** Strips UTF-8 BOM (`\xEF\xBB\xBF`), requires exact header match (`id,name,brand,category,subcategory,description,attributes,image_url` with optional 9th `price`), uses `fgetcsv(..., ',', '"', '')` to handle quoted multi-line fields safely, skips & logs rows with wrong field count or empty `id`/`name`.

### Secrets & Environment Configuration

- All runtime config read from environment variables (`HTZSHOP_*`) or local untracked `src/.env` (shell overrides `src/.env`).
- `src/.env.example` committed with non-secret defaults only; `.env` remains gitignored.

## Operations

### Local Development (No Containers, No Database)

1. Install frontend build dependencies and build assets under `src/react/` (outputs to `src/public/assets/`):
   ```bash
   cd src/react
   npm ci   # or npm install (subject to owner approval per A8)
   npm run typecheck
   npm run build
   ```
2. Start PHP's built-in development server from the repository root using `src/index.php` as the router script:
   ```bash
   php -S localhost:8080 src/index.php
   ```
   Optional base path test:
   ```bash
   HTZSHOP_BASE_PATH=/shop php -S localhost:8080 src/index.php
   ```

### Logging

- Errors (invalid CSV rows, unreadable/missing/bad-header CSV, invalid `HTZSHOP_CATALOG_SOURCE`) are written via PHP `error_log()` (stderr under `php -S` / PHP-FPM).
- Row error logs include row number and failure category only, never full row data or secrets.

### Future Integration Contract (R19 — nginx / PHP-FPM / MariaDB)

Documented in `docs/code/shop.md` for future infrastructure and database tasks (no infra or DB files are modified in this task):
1. **Web server (`nginx`):**
   - Serve static assets directly from `src/public/` (URL path `<base_path>/assets/*` -> `src/public/assets/*`).
   - Deny dotfiles (`~ /\.`) and never expose `src/catalog/`, `src/config/`, `src/react/`, `src/types/`, `src/.env*`, or `migration/`.
   - Route all application paths (`<base_path>/`, `<base_path>/search/...`, and unknown paths for 404 handling) to `src/index.php` via `fastcgi_pass` (PHP-FPM), preserving raw URI encoding (`REQUEST_URI`) so `%2F` and `.` in `<query>` reach PHP intact (e.g. `try_files $uri /index.php$is_args$args;` with `root` pointing to `src/public` and a location/fastcgi alias or entry script passing to `src/index.php`).
2. **Database (`DbCatalogSource` + `mysqli`):**
   - Implement `Ramat\Htzshop\Catalog\CatalogSource::search(string $query): array` in `src/catalog/DbCatalogSource.php` using `mysqli` prepared statements over the `products` table (same 9 fields, optional `price`, 3-tier ranking + `id` tie-break, limit 24).
   - Switch active driver via `HTZSHOP_CATALOG_SOURCE=db` with zero changes to `src/index.php` or React components.

## Tasks

Tasks are ordered by dependency so the implementor can execute and verify each step sequentially:

| # | Task | Files | Requirements / AC | Verification |
|---|---|---|---|---|
| 1 | Remove stray repo-root frontend/public artifacts and obsolete PHP/HTML stubs | Delete `public/`, `tailwind.config.js`, `postcss.config.js`, `src/catalog/src.php`, `src/catalog/db.php`, `src/react/index.html` | R4, R7, AC3, AC15 | `test ! -e public && test ! -e tailwind.config.js && test ! -e postcss.config.js` |
| 2 | Create shop configuration and environment example | `src/.env.example`, `src/config/ShopConfig.php` | R9, R15, R17, AC5, AC11, AC13 | `php -l src/config/ShopConfig.php` |
| 3 | Implement PHP query normalizer preserving special characters | `src/routing/QueryNormalizer.php` | R10, R17, AC6 | `php -l src/routing/QueryNormalizer.php` + CLI check with padded, 250-char, Hebrew, and `/ ? # % . " < >` strings |
| 4 | Implement `CatalogSource` interface, `CatalogReadException`, `CsvCatalogSource`, and `DbCatalogSource` stub | `src/catalog/CatalogSource.php`, `src/catalog/CatalogReadException.php`, `src/catalog/CsvCatalogSource.php`, `src/catalog/DbCatalogSource.php` | R12, R13, R15, R17, R18, AC8, AC9, AC11, AC12 | `php -l src/catalog/*.php` + CLI check against `migration/catalog_no_prices.csv` (BOM, multi-word cross-field match, ranking, 24 limit, invalid-row skip, missing-file `CatalogReadException`) |
| 5 | Implement `src/index.php` front controller, static `src/public/` server, routing, and HTML shell | `src/index.php` | R1, R8, R9, R10, R16, R17, AC1, AC4, AC5, AC6, AC12, AC13 | `php -l src/index.php` |
| 6 | Update frontend build configuration (`package.json`, `postcss.config.js`, `tsconfig.json`, `vite.config.ts`) and `src/types/product.ts` | `src/react/package.json`, `src/react/postcss.config.js`, `src/react/tsconfig.json`, `src/react/vite.config.ts`, `src/types/product.ts` | R4, R6, R7, AC3 | In `src/react/`: install `@tailwindcss/postcss` (per A8) and check `npx browserslist` |
| 7 | Implement CSS styles (`index.css`) and TypeScript query/URL helpers (`query.ts`) | `src/react/src/index.css`, `src/react/src/query.ts` | R1, R3, R4, R5, R6, R10, R17, AC1, AC2, AC3, AC6 | `cd src/react && npx tsc --noEmit` |
| 8 | Implement React components (`ProductCard`, `ResultsGrid`, `SearchBox`, `App`, `main.tsx`) | `src/react/ProductCard.tsx`, `src/react/ResultsGrid.tsx`, `src/react/SearchBox.tsx`, `src/react/App.tsx`, `src/react/src/main.tsx` | R1–R6, R8, R10, R11, R13, R14, R16, R17, AC1–AC4, AC7, AC9, AC10, AC12 | `cd src/react && npx tsc --noEmit` |
| 9 | Build frontend assets into `src/public/assets/` | `src/public/assets/app.js`, `src/public/assets/app.css` | R4, R5, R7, AC3, AC15 | `cd src/react && npm run build && ls -lh ../public/assets/` |
| 10 | Write workflow and integration documentation | `docs/code/shop.md` | R19, AC14, AC15 | Verify commands in `docs/code/shop.md` build & start server cleanly from checkout |
| 11 | End-to-end smoke check of running site (`php -S localhost:8080 src/index.php`) | All `src/` runtime files | R1–R18, AC1–AC15 | Start `php -S localhost:8080 src/index.php`; curl `/`, `/search/...` (Hebrew, special chars, empty, 503 via bad `HTZSHOP_CSV_PATH`), `/unknown` (404), `/src/catalog/CsvCatalogSource.php` (404), `/migration/catalog_no_prices.csv` (404) |

## Test Notes

### Running the System for Tests

```bash
cd src/react && npm run typecheck && npm run build
cd ../.. && php -S localhost:8080 src/index.php
```

### Required Test Coverage (`tests/shop/`)

1. **PHP unit/integration tests:**
   - `QueryNormalizer`: whitespace trimming/collapsing, 200-char UTF-8 truncation, preservation of `/ ? # % . " < >`.
   - `CsvCatalogSource`: UTF-8 BOM stripping (`migration/catalog_no_prices.csv`), header validation, quoted multi-line fields, skipping & logging rows missing `id`/`name` or wrong column count, `CatalogReadException` on missing/unreadable/bad-header CSV, `http`/`https` image URL filtering, optional `price` handling, word-across-6-fields matching, 3-tier ranking + `id` tie-break, max 24 results.
   - `ShopConfig` & `CatalogSource` switching (`HTZSHOP_CATALOG_SOURCE=csv` vs `db`, `HTZSHOP_CSV_PATH`, `HTZSHOP_BASE_PATH`).
   - HTTP router (`src/index.php`): `/` (200, no products), `/search/<encoded>` (200, Hebrew & special chars including `%2F`, `?`, `#`, `%`, `.`, `"`, `<`, `>`, JSON inside `#initial-data` with `JSON_HEX_*`, zero JSON endpoints), `/search/` & `/search/%20` (302 home), unknown paths (404 Hebrew page), static assets under `/assets/` (200), blocked paths (`/src/catalog/*`, `/config/*`, `/react/*`, `/types/*`, `/.env*`, `/migration/*`, `..` traversal -> 404), unreadable CSV (503, no paths/traces leaked), `<noscript>` Hebrew fallback.
2. **Frontend / headless browser tests (Chromium + Firefox; Safari/Edge reported if unavailable):**
   - Exact Hebrew RTL markup (`lang="he" dir="rtl"`), mockup elements (`htzone` + dot, `חיפוש מוצרים` focus/scroll, hero title/subtitle, `×` clear & focus staying on page, `חיפוש` button, `מצאנו מוצרים בשבילכם`), `dir="auto"` / `unicode-bidi: plaintext` mixed Hebrew/English names.
   - Responsive viewports (`360px`, `768px`, `1024px`, `1920px`): zero horizontal overflow (`scrollWidth <= innerWidth`), column counts (1–2 mobile, 2–3 tablet, 4 desktop), touch targets `>= 44px`.
   - Zero `fetch()` / XHR calls during load or navigation; loading state visible on submit and cleared on `pageshow` (Back/Forward); no-results message naming query; 503 error retry control; lazy loading (`loading="lazy"`), `aspect-square` + `object-cover`, `onError` neutral placeholder, price hidden when absent and shown in `₪` when present.
   - Static checks: `tsc --noEmit`, no `cdn.tailwindcss.com`, no containers/DB/nginx files modified, feature files confined to `src/` and `docs/plans/llm/` (plus `docs/code/shop.md` and `tests/shop/`).

### Performance Targets

| Metric | Target | Notes |
|---|---|---|
| Home initial response | < 200 ms | No CSV read on `/` |
| Search response (1,000-row CSV) | < 500 ms | Single-pass `fgetcsv` scan |
| Built JS + CSS bundle | < 150 KB gzipped | React + purged Tailwind v4 utilities |

## Risks

| Risk | Impact | Mitigation |
|---|---|---|
| `@tailwindcss/postcss` is not yet listed in `src/react/package.json` | Tailwind v4 utilities fail to compile into `app.css` | Task 6 adds `@tailwindcss/postcss` `4.3.5` (subject to owner approval per A8); Task 9 verifies generated `app.css` size and classes |
| Built-in `php -S` behavior with dots in `/search/foo.bar` | Returning `false` from router exposes files or 404s | `src/index.php` never returns `false` and serves files exclusively from `realpath(src/public/)` |
| Unencoded `%2F` or `.` behind future nginx + PHP-FPM | Search URLs containing `/` or `.` could 404 in nginx | `docs/code/shop.md` (R19) documents passing raw `REQUEST_URI` for `/search/` routes to `src/index.php` |
| Catalog CSV lacks prices and uses `placehold.co` URLs | Cards show no price and depend on placeholder image host | `ProductCard` omits price when absent (R13) and shows neutral placeholder on `onError` (R14) |
| Safari and Edge cannot be automated on Linux host | Browser support only partially verified locally | Automated tests verify Chromium and Firefox; `browserslist` + `autoprefixer` + Vite `cssTarget` enforce compatibility; Safari/Edge reported per plan risk |
