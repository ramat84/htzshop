# Shop website

The shop serves the Hebrew RTL search page through a PHP front controller and a React frontend. Opening a search URL sends the normalized query from PHP to the LLM API. The rendered page includes the returned product cards as embedded JSON.

## Standalone development

Use PHP 8.5 with `curl` and `mbstring`. To check the TypeScript and rebuild the committed assets, use Node.js and npm from the repository root.

```bash
npm --prefix src/react ci
npm --prefix src/react run typecheck
npm --prefix src/react run build
```

Start the product and LLM APIs before launching the shop. The LLM API can run in keyword mode with the same catalog. [LLM API startup](llm-api.md)

```bash
php -S 127.0.0.1:8080 src/index.php
```

To mount the shop under a URL prefix or point it at a different local LLM port, set the environment before launching PHP.

```bash
HTZSHOP_BASE_PATH=/shop LLM_API_BASE_URL=http://127.0.0.1:8010 php -S 127.0.0.1:8080 src/index.php
```

The built-in PHP server is for local development. The containers run nginx and PHP-FPM. [Compose startup](docker-local.md)

## Configuration

Shell environment variables take precedence over the optional repository-root `.env` and built-in defaults.

| Variable | Standalone default | Meaning |
|---|---|---|
| `HTZSHOP_BASE_PATH` | Empty | URL mount prefix, such as `/shop`. A value of `/` also mounts at the root. |
| `LLM_API_BASE_URL` | `http://127.0.0.1:8010` | HTTP or HTTPS base URL for the LLM API. In Compose the default is `http://llm-api:8000`. |

## Search and routing

`HttpCatalogSource::search(string $query): array` sends one JSON POST to `/api/products/agent-search` with the string field `q`. PHP and React collapse Unicode whitespace and cap the query at 200 code points. The router decodes the raw path so searches can include encoded slashes and punctuation.

The shop accepts an LLM API success containing product ID, name, integer price and image URL. It converts the ID to a string for React and uses the card placeholder for missing or invalid image URLs. The LLM API's no-results and irrelevant outcomes show the empty search view. An optional agent `message` appears under the results heading, or replaces the generic hint in the empty view. A blank, non-string or over-300-character message, or one on an irrelevant outcome, counts as an invalid response. Configuration problems, upstream errors and invalid responses return the generic Hebrew 503 page. The HTTP client makes one attempt, uses a 65-second total deadline and limits the response body to 256 KiB.

nginx sends requests to the fixed PHP front controller with the original request URI and a 70-second FastCGI read timeout. The controller serves compiled assets from within `src/public/` only. Requests for source, settings and unknown pages receive the shop's 404 page.
