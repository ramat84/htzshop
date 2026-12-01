# Cache: shop

## Questions

| Question | Answer | Who |
|---|---|---|
| Run mode? | Automatic | user |
| The repository has no Dockerfile or Compose file, which "run in the WEB container" and the DB build need. Where do the containers come from? | "Build it using no containers, and do not connect it to a real DB yet" | user |
| What does that defer? | WEB container, MariaDB build and import, `mysqli` connection; no schema or import files | you |
| Where do products come from meanwhile? | The CSV in `migration/`, behind a replaceable interface | you |
| "Do not create the database" against "Build the mariadb database" | Contradiction in the requirement; settled for now by the user's decision. Needs the owner before the database task | requirement, user, you |
| The CSV has no prices; product and mockup show them | Optional price, hidden when absent; invent nothing | you |
| How does the website get results without an API backend? | PHP puts them inside each page | you |
| How is search done now? | Keyword matching in PHP; intent search belongs to the APIs | you |
| What are "custom URL addresses"? | Readable, shareable page addresses and a configurable base path | you |
| How are images cropped? | On display, by CSS | requirement, you |
| What does the home page show? | Heading and search box only | you |
| Where can files be written? | Feature code, configs and built assets only under `src/` and `docs/plans/llm/`; standard workflow outputs in `docs/code/` and `tests/shop/` | requirement, you |

## Web calls

None.
