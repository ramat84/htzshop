# Product Search

A small web app for searching a product catalog. Users can find a product by its exact name or by describing what they need.

## Goals

- Return relevant results quickly.
- Understand intent, not just keywords: "a gift for someone who loves to cook" should surface cookware.
- Work in Hebrew, English, or a mix of both in a single query.

## Search Behavior

| Query type | Example | Expected result |
|---|---|---|
| Exact product name | `iPhone 16` | That model first |
| Generic category | "vacuum cleaner" | Vacuums in the catalog |
| Cross-language | "אייפון" | iPhones, despite the Hebrew spelling |
| Need-based | "something to clean dog hair off the couch" | Lint rollers, pet-hair vacuums, brushes |


## User Experience

- A single search box with a results grid.
- Each result shows an image, name and price.
- Clear loading, no-results and error states.
- Full RTL support for Hebrew.

## Architecture

- **Data:** catalog imported from the provided CSV into a database, stored persistently.
- **Backend:** PHP preferred, not required. Database and search approach are open.
- **Hosting:** deployed publicly, so it can be tested without a local setup.
- **Source control:** GitHub repository with full history.
- **Secrets:** API keys and passwords live in environment config, never in the repo.

## Out of Scope

Accounts, shopping cart, checkout, admin panel and chat.

## Constraints

- Visual design follows the reference mockup loosely; an exact match isn't required.


