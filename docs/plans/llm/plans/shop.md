# Plan: Shop website

## Source

`docs/plans/user/requirements/shop.md`, `docs/plans/user/product.md`, the mockup `docs/plans/user/assets/PastedGraphic-1.png`, the data `migration/catalog_no_prices.csv` and `migration/README.md`. The owner's later decision, "build it using no containers, and do not connect it to a real DB yet", overrides the requirement where they differ.

## Problem and intent

Shoppers need to find a product in the catalog from a Hebrew website that works on phones, tablets and desktops. This task builds that website: a search box and a results grid that look close to the mockup. The intelligent search, the APIs, the containers and the database come later, so the website must accept them without being rebuilt.

## Goals

- A Hebrew, right-to-left search website that follows the mockup loosely.
- Every page has its own address that can be opened, shared and reloaded.
- Runs without containers and without a database.
- A later task can switch to MariaDB through `mysqli` by replacing one part.

## Scope

In scope: the pages (home, search results, not found), their styles and TypeScript, the PHP that serves them, basic keyword search over the CSV, tests and short documentation.

Deferred by the owner's decision:

| Requirement item | Status |
|---|---|
| Run in the WEB container | Deferred: no containers |
| Build the MariaDB database from the product design and CSV, in the DB container | Deferred: no containers, no real database. No schema or import is written |
| Importing the migration data when the DB container is built | Deferred with the above |
| Connect the website to the DB using `mysqli` | Deferred. R15 provides the place where it plugs in |

Non-goals:

| Non-goal | Reason |
|---|---|
| API backends, including any JSON endpoint of the website | Prohibited |
| Creating a database | Prohibited under "Non tasks" and deferred by the owner |
| nginx, php-fpm or other infrastructure configuration | Prohibited |
| Search by intent, by need or across languages | Belongs to the API backends |
| Prices for catalog products | The data has none; none are made up |
| Product pages, category browsing, pagination, filters | Not in the requirement, product or mockup |
| Accounts, cart, checkout, admin panel, chat | Out of scope in the product |
| Public deployment | Needs the infrastructure |

## User scenarios

- **Shopper:** opens the site, types a product name or category, and sees matching products with image and name.
- **Shopper with a link:** opens a shared search address and sees the same results.
- **Developer:** starts the site locally with a documented command, and later replaces the catalog source with a database source.

## Constraints

- No containers and no connection to a real database, in the product, development and tests.
- Do not create the API backends, the database, or infrastructure configuration such as nginx and php-fpm.
- PHP backend, React frontend, logic in TypeScript.
- As little TypeScript as possible; design and effects mostly through HTML and CSS. Effects use CSS, not JavaScript.
- No feature that is unsupported in either of the two latest major releases of Chrome, Firefox, Edge and Safari.
- Website in Hebrew, right-to-left, friendly to mobile and tablet.
- A CSS library, the one closest to the design.
- Images are cropped automatically and lazy-loaded on scroll.
- Custom URL addresses are supported.
- Application source, build configuration, settings examples and built assets are written only under `src/` and `docs/plans/llm/` (see A9 for workflow documentation and tests).

## Requirements

### Presentation

- **R1** Every page declares Hebrew and right-to-left, all interface text is Hebrew, and mixed Hebrew and English product text reads correctly.
- **R2** The layout follows the mockup loosely: header with the "htzone" logo and its green dot and a "חיפוש מוצרים" link with an icon that moves the user to the search box; heading "מה בא לכם למצוא?" and subtitle "תארו מה אתם מחפשים, אנחנו נמצא מוצרים מתאימים"; rounded search box with a clear (×) control and a black "חיפוש" button; results heading "מצאנו מוצרים בשבילכם"; grid of cards with image, name and price.
- **R3** From 360 px to 1920 px wide nothing overflows horizontally or overlaps. The grid shows 1 or 2 columns on phones, 2 or 3 on tablets and 4 on desktop. Touch targets are at least 44 px.
- **R4** One CSS library, supporting right-to-left, chosen for closeness to the mockup; the design records the comparison.
- **R5** Layout, hover, focus, transitions and loading effects are done in CSS. No JavaScript animation or layout calculation.
- **R6** The frontend is React with strict type checking and no hand-written JavaScript logic. TypeScript is limited to rendering the page data and to behavior HTML and CSS cannot provide.
- **R7** Built scripts and styles use only features supported by the browsers in the constraints; the supported versions are set in the build and documented.

### Pages and search

- **R8** PHP serves each page with its data inside the page. The browser makes no data request, and no endpoint returns JSON.
- **R9** Addresses: `/` is home (heading and search box, no results); `/search/<query>` shows the results for that query, Hebrew included. Opening, reloading, sharing, back and forward give the matching page. Any other address returns status 404 with a Hebrew page linking home. A configurable base path lets the site live under another address without code changes.
- **R10** Submitting the search box leads to the query's `/search/` address. The query is trimmed and repeated spaces are joined. An empty query leads home. A query longer than 200 characters is cut to 200. Any other characters, including `/ ? # % . " < >`, give a working page showing the same query.
- **R11** The × control empties the search box and keeps focus in it, without leaving the page.
- **R12** A product matches when every word of the query appears, ignoring letter case, in its name, brand, category, subcategory, description or attributes. Order: name equal to the query, then names containing all words, then the other matches; ties by product id. At most 24 products are shown.

### Results and states

- **R13** A card shows the product's image and name, and its price in shekels as in the mockup when the product has one. Without a price, nothing is shown in its place.
- **R14** Images load lazily as the user scrolls, are center-cropped to a fixed frame by CSS without distortion, and cause no layout shift. An image that fails to load leaves a neutral placeholder. Each image has the product name as alternative text.
- **R15** The website reads products through one PHP interface. The implementation now reads the CSV from a configurable path. A database implementation can replace it by changing only that implementation and its selection. A product has the CSV's fields and an optional price.
- **R16** States: loading, shown from submitting until the next page appears and gone when the user returns with back; no results, with a Hebrew message that names the query; error, when the catalog cannot be read, with status 503, a Hebrew message and a way to retry.

### Safety and operation

- **R17** Query and catalog text can never run as HTML or script. Image addresses other than `http` and `https` are not used. Errors show no paths or traces to the user and are logged. Source files, settings and the CSV cannot be fetched by URL.
- **R18** A row without an id or name, or with the wrong number of fields, is skipped and logged. A missing, unreadable or wrongly headed CSV gives the error state. The CSV file's byte order mark is handled.
- **R19** Documentation gives the commands to install, build and start the site without containers, its settings, and what the future web server and database tasks must provide: routing of all page addresses to PHP, the public directory, and the catalog interface.

## Decisions

| Choice | Reason | Trade-off |
|---|---|---|
| CSV file as the catalog source (rejected: made-up sample data; mysqli code that cannot be run) | Real data, no database | Search reads a file; the `mysqli` requirement stays open |
| Each search is a new page with data inside it (rejected: a JSON endpoint called by React; PHP pages without React) | No API backend, shareable addresses, least TypeScript | A full page load per search |
| Basic keyword search in PHP | The website needs results; the product's smart search needs the APIs | Need-based and cross-language queries find nothing or little |
| All words must match | Predictable results | Long descriptive queries often find nothing |
| Cropping and lazy loading by native HTML and CSS | Least TypeScript | Cropping is from the center only |
| Price optional and hidden when absent (rejected: placeholder or invented prices) | The data has no prices | Cards differ from the mockup until prices exist |
| Home shows no products | The product describes search; nothing defines featured products | An empty first screen below the search box |

## Assumptions

- A1 "The website part" is the search website: home, results and states. APIs and database belong to other work.
- A2 "No containers, no real DB yet" defers every database item, including schema and import files.
- A3 "Custom URL addresses" means readable, shareable page addresses and a configurable base path.
- A4 "Auto crop images" means cropping on display, not producing new image files.
- A5 The 200-character limit, 24-result limit, column counts, 44 px targets and 360 to 1920 px range are chosen here.
- A6 The website runs locally with PHP's built-in server, which is for development only.
- A7 JavaScript is required; without it the page says so in Hebrew.
- A8 Third-party packages needed to build and test are installed only with the owner's approval.
- A9 The requirement's path limitation (`src/` and `docs/plans/llm/`) governs all feature code, configs and built assets; the orchestrator workflow's own deliverables (`docs/code/` and `tests/shop/`) use their standard workflow directories.

## Risks and open questions

| Risk | Impact | Mitigation |
|---|---|---|
| The data has no prices, but product and mockup show them | The requested card cannot be shown in full | R13; the owner must supply prices before release |
| All catalog images point to a third-party placeholder service | Cards show placeholders; the site depends on that service | R14 placeholder; real images needed before release |
| The mockup's example query, a gift for a coffee lover, needs intent search | It looks broken in a demo | Documented; the LLM API task replaces the search |
| Without the infrastructure, nginx and php-fpm behavior is unproven | Addresses may fail behind the web server, especially with encoded slashes or file-like endings | R19 states what routing must do; verify with the container task |
| Database source added later may need a different interface | Rework | R15 passes the query to the source, so it can search in SQL |
| A newer CSS or script feature slips in through the library | Breaks the browser constraint | R4, R7; check the library's supported versions |
| Not all four browsers can be automated (Safari and Edge) | Support is only partly proven | Test the available engines and report the rest unverified |
| The deferred items are forgotten | Requirement seen as done | Report the feature as not complete for the requirement |

## Done when

Checked locally, without containers or a database.

| # | Given, when, then | Covers |
|---|---|---|
| AC1 | Given any page, when loaded, then it is Hebrew and right-to-left with the mockup's elements and texts, and mixed-language names read correctly | R1, R2 |
| AC2 | Given widths 360, 768, 1024 and 1920 px, when home and results are viewed, then there is no horizontal overflow or overlap, columns follow R3 and touch targets are large enough | R3 |
| AC3 | Given the source and build output, when inspected, then one CSS library is used with a recorded reason, effects are CSS, TypeScript passes strict checks and does only what R6 allows, and browser targets are set and respected | R4, R5, R6, R7 |
| AC4 | Given a search, when the page loads, then results are inside the page, no data request is made and no address returns JSON | R8 |
| AC5 | Given a Hebrew and an English query, when submitted, opened by address, reloaded and revisited with back and forward, then the same results show; an unknown address gives 404; the site works under a base path | R9, R10 |
| AC6 | Given queries that are empty, padded, over 200 characters or full of special characters, when submitted, then R10 holds and nothing runs as script | R10, R17 |
| AC7 | Given text in the box, when × is used, then the box is empty and focused and the address is unchanged | R11 |
| AC8 | Given an exact name, a category and several words, when searched, then matching, order and the limit follow R12 | R12 |
| AC9 | Given products with and without a price, when shown, then price appears only where one exists | R13 |
| AC10 | Given a long result list, when loaded and scrolled, then off-screen images load later, frames crop without distortion or shift, and a broken image shows the placeholder | R14 |
| AC11 | Given another implementation of the catalog interface, when selected, then the pages work with no other change; the CSV path is configurable | R15 |
| AC12 | Given a submitted search, no matches, and an unreadable or malformed CSV, when viewed, then the loading, no-results and error states and row skipping behave as stated | R16, R18 |
| AC13 | Given the running site, when source, settings and CSV addresses are requested, or an error occurs, then no file or internal detail is exposed | R17 |
| AC14 | Given a clean checkout, when the documentation is followed, then the site builds and starts without containers or a database | R19 |
| AC15 | Given the repository changes, when inspected, then they contain no container file, database script or connection, API backend or web server configuration, and feature files exist only under `src/` and `docs/plans/llm/` (plus workflow `docs/code/` and `tests/shop/`) | R8, R19, constraints |
