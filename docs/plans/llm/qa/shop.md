# Shop QA

Automatic mode. Step 4 passed its test-writing gate. Step 5 passed the full local suite after one application fix round and browser test synchronization fixes. Final acceptance still needs browser-version coverage and a fresh dependency install check.

Run `bash tests/shop/run.sh` from the repository root. The runner rebuilds the frontend and starts disposable loopback PHP servers. It uses PHP with mbstring, Python, the frontend and Puppeteer dependencies, Chromium, Firefox, and ImageMagick's `compare`. Set `PUPPETEER_EXECUTABLE_PATH` and `FIREFOX_EXECUTABLE_PATH` to select existing browser executables. Screenshot comparisons use the ten baselines under `tests/shop/visual/baselines/`.

## Results

| Type | Passed | Failed | Skipped |
|---|---:|---:|---|
| Unit | 6 | 0 | 0 |
| Regression | 14 | 0 | 0 |
| Sanity | 5 | 0 | 0 |
| Syntax and type checking | 3 | 0 | 0 |
| Performance | 3 | 0 | 0 |
| Browser automation | 32 across Chromium and Firefox | 0 | 0 |
| Visual | 10 Chromium scenarios | 0 | 0 |
| API | 0 | 0 | Inapplicable. The shop serves HTML with embedded data. |

The final command exited 0 with 31 Python checks and 45 Node test entries, including three browser suite wrappers. Browser versions were Headless Chrome 153.0.8010.12 and Firefox 160.0.1. A separate run on installed Chrome 158.0.8127.88 passed all 16 automation scenarios.

The combined compressed assets measured 75,967 bytes against a 150,000-byte limit. Peak recorded response times were 8.2 ms for home and 13.4 ms for search over 1,000 rows, against limits of 200 ms and 500 ms.

## Acceptance evidence

| Criterion | Evidence |
|---|---|
| AC1 | Hebrew RTL shell and controls, header focus link, mixed-direction product names, and visual comparison with the design mockup. |
| AC2 | Screenshot and geometry assertions at 360, 768, 1024, and 1920 px check columns, overlap, overflow, and 44 px controls. |
| AC3 | Strict TypeScript check, production build, CSS and TypeScript review, and Browserslist targets for all four browser families. WebKitGTK 2.54.3 passed a JavaScriptCore syntax check and an offscreen software-rendering smoke test that opened the Hebrew RTL home page, submitted a search, and rendered a fixture product card. Full automation ran on the Chromium, Chrome, and Firefox versions above. Safari, Edge, and the remaining target versions are unverified. |
| AC4 | HTML response contains embedded data. Browsers make no fetch or XMLHttpRequest calls during search flows, and an API-shaped address returns HTML 404. |
| AC5 | Hebrew and English searches survive submission, direct open, reload, Back and Forward in both browsers. The configured base path and Hebrew 404 recovery also pass. |
| AC6 | Blank, padded, long, reserved-punctuation, dot-only and Unicode whitespace inputs pass. HTTP data checks verify angle brackets are escaped in embedded JSON. |
| AC7 | The clear button empties and refocuses the field at the same address. |
| AC8 | Catalog regression checks verify searchable fields, rank tiers, ID ties and the 24-product limit. |
| AC9 | Browser fixtures display prices in shekels and omit missing prices. The supplied catalog has no price data. |
| AC10 | Browsers verify lazy image requests on scroll, square stable frames, crop behavior, alt text, and fallback for a broken image. |
| AC11 | CSV path and source-selection checks pass. In an isolated copy, selecting a fixture implementation of the catalog interface rendered its query result without router or UI changes. A live DB remains deferred. |
| AC12 | A held navigation shows the loading state and Back restores the form. Tests cover no results, missing, unreadable and malformed catalogs, retry after a 503, BOM handling, and malformed row logging. |
| AC13 | Public route checks return HTML 404 for source, settings and the catalog. Errors return a generic 503 with details confined to logs. |
| AC14 | An isolated source copy with empty build output rebuilt, started under `/shop`, served CSS, and returned 16 Samsung products from the supplied CSV via `HTZSHOP_CSV_PATH`. The run reused installed npm dependencies. The lockfile now records the existing Browserslist resolution as a direct build dependency, matching the manifest. An offline `npm ci --dry-run --ignore-scripts` accepted the dependency graph in an empty temporary directory and created no `node_modules`. The orchestrator requires owner approval for a fresh install. |
| AC15 | Application files are under `src/`. Test and documentation files use the workflow paths in A9. Root Docker artifacts belong to the separate Docker work. |

## Findings resolved in step 5

1. **Medium, AC14.** A checkout without the ignored catalog returned 503 on search. The setup guide now explains where to place the supplied CSV and how to set `HTZSHOP_CSV_PATH`. The isolated startup verified the documented override.
2. **Medium, AC5 and AC6.** Submit a search for `.` or `..` from the results page. Both browsers previously resolved the period segment and returned home. The generated URL now carries an encoded trailing space, which PHP trims after decoding. Both browser scenarios pass.
3. **Medium, AC12.** Submit while the search response is held. The loading indicator must render and the submit button must be disabled. The app now commits that state before navigation and resets it on back-forward cache restoration. Both browsers pass the loading and restore check.
4. **Low, AC5 and AC6.** Wrap a query in U+0085 or U+FEFF. PHP and TypeScript previously disagreed on which value to trim. Both now use Unicode `White_Space` and preserve U+FEFF. Reintroducing client trimming in a scratch copy failed the U+FEFF check.

The first restricted run could not create loopback sockets. Running the suite with loopback access resolved that environment failure. Firefox WebDriver BiDi returned stale navigation metadata during history traversal. The test now waits for the document address and checks direct opening in a fresh tab. The held-navigation test captures the DOM state during form submission, then verifies that the request reaches the proxy before releasing it.

Earlier scratch checks showed that increasing the bundle to 219,761 bytes fails the size assertion and that changing the query cap, default driver or result limit fails the corresponding PHP check.
