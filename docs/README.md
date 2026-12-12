# Contexo documentation

| Doc | Description |
|-----|-------------|
| [architecture.md](./architecture.md) | Frontend / API / extension boundaries and request flow |
| [architecture/category-modules.md](./architecture/category-modules.md) | Links / Images / Texts / PDFs module ownership and checklist |
| [setup.md](./setup.md) | Local development setup |
| [database-schema.md](./database-schema.md) | Phase 1 schema, indexes, deletion behaviour |
| [api.md](./api.md) | FastAPI endpoint and authorization reference |
| [features/foundation.md](./features/foundation.md) | Foundation scaffold feature notes |
| [features/neon-schema.md](./features/neon-schema.md) | Neon project link, migrations, DB readiness |
| [features/authentication.md](./features/authentication.md) | Neon Auth, dashboard protection, FastAPI JWT |
| [features/storage-and-extension-linking.md](./features/storage-and-extension-linking.md) | Neon Object Storage wiring, extension account linking, authz tests |
| [features/extension-auth.md](./features/extension-auth.md) | Extension Chrome Identity sign-in via web `/auth/extension` bridge |
| [features/authorization.md](./features/authorization.md) | Ownership model, protected APIs, isolation tests |
| [features/categories-folders.md](./features/categories-folders.md) | Categories, source sections, folders, uploads, organisation |
| [features/uploads.md](./features/uploads.md) | Supported uploads, private storage, and format folders |
| [features/nango-google-drive.md](./features/nango-google-drive.md) | Initial Nango Google Drive connection flow |
| [features/extension-capture.md](./features/extension-capture.md) | Extension page/selection capture and save feedback |
| [features/dashboard-ui.md](./features/dashboard-ui.md) | Dashboard shell, Categories cards, category-detail layout |
| [features/search.md](./features/search.md) | Full-text search across the signed-in user's saved items |
| [features/dark-mode.md](./features/dark-mode.md) | Light/dark theme toggle, dark sidebar/dashboard colors |
| [features/branding.md](./features/branding.md) | Logo, favicon, and extension icon pipeline |
| [security-secrets.md](./security-secrets.md) | Secret inventory names, storage rules, rotation |
| [features/provider-connections.md](./features/provider-connections.md) | Google Drive and OneDrive OAuth, account lifecycle, and current limits |
| [phase2-oauth-setup.md](./phase2-oauth-setup.md) | OAuth app registration, scopes, callback URLs, and lifecycle defaults |
| [phase2-lifecycle-decisions.md](./phase2-lifecycle-decisions.md) | Selection, deletion, disconnect, and revoked-access defaults |
| [phase2-provider-research.md](./phase2-provider-research.md) | Provider capability and API research |

Product sources of truth outside `docs/`:

- `contexo_v1_phase1_prd.md` — Phase 1 requirements
- `design.md` — Dashboard UI guidance
- `todo.md` — Implementation checklist

## Documentation convention

Whenever a feature is implemented or changed:

1. Add or update a feature doc under `docs/features/`
2. Update architecture, setup, schema, or API docs if they are affected
3. Link new docs from this index and the root README when relevant
4. Do not mark the feature complete until documentation is updated
