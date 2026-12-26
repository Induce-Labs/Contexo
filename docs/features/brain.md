# Brain

Brain shows everything a signed-in user has saved as one map: their Spaces, the items in them, and items shared
between Spaces. It reads saved data and calls no AI provider.

## What it includes

- One graph per user, grouped by Space. An item filed in several Spaces is one node with a link to each.
- Item details with the evidence behind them, taken from the result each Space has selected.
- Search, filters and progressive loading, on desktop and phone.
- Web search also matches the text inside saved PDFs, documents and pages (`GET /api/v1/items/search`), and opens
  results that have no source link at `/search/items/{id}`.

| Part | Where |
| --- | --- |
| Pages | `/brain`, `/search`, `/search/items/{id}` |
| API | `/api/v1/brain/*`, `/api/v1/brain/consent` |
| Visibility rule | SQL function `brain_visible()`; row-level security still applies |
| Migrations | 070 to 072 and 074 to 081 |

## Switches

| Setting | Where | Default | Effect |
| --- | --- | --- | --- |
| `BRAIN_UNIFIED_GRAPH` | API | off | Serves the graph endpoints |
| `NEXT_PUBLIC_BRAIN_UNIFIED_GRAPH` | Web build | off | Shows the unified graph at `/brain` |
| `BRAIN_PROVIDER_CALLS_ENABLED` | Brain worker | off | Lets the Brain worker start |
| `NEXT_PUBLIC_BRAIN_AI` | Web build | off | Offers AI topic processing to users |

Set the two graph switches together, after the migrations are applied. A web switch takes effect at build time.

## AI topics are off

Topic extraction is not part of the first release. Four things must all be true before any content is sent:

1. The worker is started with `BRAIN_PROVIDER_CALLS_ENABLED=true`.
2. `brain_settings` has processing enabled, a model, prices and daily limits. Migration 081 leaves all of them
   off, empty or zero.
3. The user is marked eligible.
4. The user has given consent. Only content extracted after that consent is covered.

Each call reserves its worst-case cost first and records the actual cost after. Consent changes, settings changes
and calls are written to an append-only audit table.

Brain shares `OPENROUTER_API_KEY` with indexing, semantic and hybrid search, and MCP, but not the permission to use
it. Those features do not depend on any switch above.

## Migrations and rollback

Apply 074 to 081 in order, before deploying the matching code. Roll back strictly in reverse order with the files in
`db/rollbacks`. A rollback refuses to run when it would lose data: 081 once spending is recorded, 080 once a shared
extraction has outlived the item that produced it. Rolling back 081 removes consent records.

## Tests

Most tests need no database. The rest need a throwaway PostgreSQL database with pgvector and every migration
applied, named by `CONTEXO_VERIFY_DATABASE` and confirmed by `CONTEXO_VERIFY_ENDPOINT`. Those that commit rows also
need `CONTEXO_VERIFY_COMMITS=1`. Never point them at an application database.
