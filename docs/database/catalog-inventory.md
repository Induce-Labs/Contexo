# Live catalog inventory

Read-only catalog snapshot for Neon development branch `br-long-sun-bijxozpt`, inspected 2026-12-14. This supplements [current schema audit](current-schema-audit.md). Definitions are read directly from PostgreSQL catalogs; it excludes system-generated NOT NULL constraints from the constraint list.

## anyapi_requests — constraints

- **anyapi_requests_extraction_id_fkey** (FK): FOREIGN KEY (extraction_id) REFERENCES item_extractions(id) ON DELETE SET NULL
- **anyapi_requests_pkey** (PK): PRIMARY KEY (id)

## categories — constraints

- **categories_pkey** (PK): PRIMARY KEY (id)

## connected_account_secrets — constraints

- **connected_account_secrets_connected_account_id_fkey** (FK): FOREIGN KEY (connected_account_id) REFERENCES connected_accounts(id) ON DELETE CASCADE
- **connected_account_secrets_pkey** (PK): PRIMARY KEY (connected_account_id)

## connected_accounts — constraints

- **connected_accounts_provider_check** (CHECK): CHECK (provider = ANY (ARRAY['google_drive'::text, 'notion'::text, 'dropbox'::text, 'onedrive'::text]))
- **connected_accounts_status_check** (CHECK): CHECK (status = ANY (ARRAY['connected'::text, 'disconnected'::text, 'error'::text]))
- **connected_accounts_pkey** (PK): PRIMARY KEY (id)
- **connected_accounts_user_id_provider_provider_account_id_key** (UNIQUE): UNIQUE (user_id, provider, provider_account_id)

## document_extraction_results — constraints

- **document_extraction_results_extraction_id_fkey** (FK): FOREIGN KEY (extraction_id) REFERENCES item_extractions(id) ON DELETE CASCADE
- **document_extraction_results_pkey** (PK): PRIMARY KEY (extraction_id)

## folder_items — constraints

- **folder_items_folder_id_fkey** (FK): FOREIGN KEY (folder_id) REFERENCES folders(id) ON DELETE CASCADE
- **folder_items_item_id_fkey** (FK): FOREIGN KEY (item_id) REFERENCES saved_items(id) ON DELETE CASCADE
- **folder_items_pkey** (PK): PRIMARY KEY (folder_id, item_id)

## folders — constraints

- **folders_name_not_blank** (CHECK): CHECK (length(TRIM(BOTH FROM name)) > 0)
- **folders_category_id_fkey** (FK): FOREIGN KEY (category_id) REFERENCES categories(id)
- **folders_parent_folder_id_fkey** (FK): FOREIGN KEY (parent_folder_id) REFERENCES folders(id) ON DELETE CASCADE
- **folders_pkey** (PK): PRIMARY KEY (id)

## import_jobs — constraints

- **import_jobs_provider_check** (CHECK): CHECK (provider = ANY (ARRAY['notion'::text, 'google_drive'::text]))
- **import_jobs_pkey** (PK): PRIMARY KEY (id)

## import_suggestions — constraints

- **import_suggestions_change_check** (CHECK): CHECK (change = ANY (ARRAY['new'::text, 'updated'::text]))
- **import_suggestions_kind_check** (CHECK): CHECK (kind = ANY (ARRAY['page'::text, 'file'::text]))
- **import_suggestions_provider_check** (CHECK): CHECK (provider = ANY (ARRAY['notion'::text, 'google_drive'::text]))
- **import_suggestions_status_check** (CHECK): CHECK (status = ANY (ARRAY['pending'::text, 'imported'::text, 'ignored'::text]))
- **import_suggestions_folder_id_fkey** (FK): FOREIGN KEY (folder_id) REFERENCES imported_folders(id) ON DELETE CASCADE
- **import_suggestions_item_id_fkey** (FK): FOREIGN KEY (item_id) REFERENCES saved_items(id) ON DELETE CASCADE
- **import_suggestions_parent_item_id_fkey** (FK): FOREIGN KEY (parent_item_id) REFERENCES saved_items(id) ON DELETE CASCADE
- **import_suggestions_pkey** (PK): PRIMARY KEY (id)
- **import_suggestions_user_id_provider_external_id_change_key** (UNIQUE): UNIQUE (user_id, provider, external_id, change)

## imported_folder_items — constraints

- **imported_folder_items_folder_id_fkey** (FK): FOREIGN KEY (folder_id) REFERENCES imported_folders(id) ON DELETE CASCADE
- **imported_folder_items_item_id_fkey** (FK): FOREIGN KEY (item_id) REFERENCES saved_items(id) ON DELETE CASCADE
- **imported_folder_items_pkey** (PK): PRIMARY KEY (folder_id, item_id)

## imported_folders — constraints

- **imported_folders_provider_check** (CHECK): CHECK (provider = ANY (ARRAY['google_drive'::text, 'onedrive'::text, 'notion'::text]))
- **imported_folders_pkey** (PK): PRIMARY KEY (id)
- **imported_folders_user_id_provider_external_id_key** (UNIQUE): UNIQUE (user_id, provider, external_id)

## item_extraction_items — constraints

- **item_extraction_items_extraction_id_fkey** (FK): FOREIGN KEY (extraction_id) REFERENCES item_extractions(id) ON DELETE CASCADE
- **item_extraction_items_item_id_fkey** (FK): FOREIGN KEY (item_id) REFERENCES saved_items(id) ON DELETE CASCADE
- **item_extraction_items_pkey** (PK): PRIMARY KEY (extraction_id, item_id)

## item_extraction_jobs — constraints

- **item_extraction_jobs_status_check** (CHECK): CHECK (status = ANY (ARRAY['pending'::text, 'running'::text, 'completed'::text, 'dead'::text]))
- **item_extraction_jobs_extraction_id_fkey** (FK): FOREIGN KEY (extraction_id) REFERENCES item_extractions(id) ON DELETE CASCADE
- **item_extraction_jobs_pkey** (PK): PRIMARY KEY (id)

## item_extractions — constraints

- **item_extractions_extraction_type_check** (CHECK): CHECK (extraction_type = ANY (ARRAY['webpage'::text, 'social_profile'::text, 'social_post'::text, 'document'::text, 'image'::text]))
- **item_extractions_status_check** (CHECK): CHECK (status = ANY (ARRAY['pending'::text, 'running'::text, 'completed'::text, 'partially_completed'::text, 'failed'::text]))
- **item_extractions_pkey** (PK): PRIMARY KEY (id)
- **item_extractions_user_id_source_key_extraction_type_key** (UNIQUE): UNIQUE (user_id, source_key, extraction_type)

## notion_imported_pages — constraints

- **notion_imported_pages_item_id_fkey** (FK): FOREIGN KEY (item_id) REFERENCES saved_items(id) ON DELETE CASCADE
- **notion_imported_pages_parent_item_id_fkey** (FK): FOREIGN KEY (parent_item_id) REFERENCES saved_items(id) ON DELETE SET NULL
- **notion_imported_pages_pkey** (PK): PRIMARY KEY (item_id)
- **notion_imported_pages_user_id_notion_id_key** (UNIQUE): UNIQUE (user_id, notion_id)

## notion_oauth_states — constraints

- **notion_oauth_states_pkey** (PK): PRIMARY KEY (state_hash)

## notion_webhook_secret — constraints

- **notion_webhook_secret_id_check** (CHECK): CHECK (id)
- **notion_webhook_secret_pkey** (PK): PRIMARY KEY (id)

## profiles — constraints

- **profiles_pkey** (PK): PRIMARY KEY (user_id)

## provider_oauth_states — constraints

- **provider_oauth_states_provider_check** (CHECK): CHECK (provider = ANY (ARRAY['google_drive'::text, 'onedrive'::text]))
- **provider_oauth_states_pkey** (PK): PRIMARY KEY (state_hash)

## provider_sync_jobs — constraints

- **provider_sync_jobs_attempts_check** (CHECK): CHECK (attempts >= 0)
- **provider_sync_jobs_check** (CHECK): CHECK (status = 'running'::text AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL OR status <> 'running'::text AND lease_token IS NULL AND lease_expires_at IS NULL)
- **provider_sync_jobs_status_check** (CHECK): CHECK (status = ANY (ARRAY['pending'::text, 'running'::text, 'completed'::text, 'dead'::text]))
- **provider_sync_jobs_connected_account_id_fkey** (FK): FOREIGN KEY (connected_account_id) REFERENCES connected_accounts(id) ON DELETE CASCADE
- **provider_sync_jobs_root_id_connected_account_id_fkey** (FK): FOREIGN KEY (root_id, connected_account_id) REFERENCES provider_sync_roots(id, connected_account_id) ON DELETE CASCADE
- **provider_sync_jobs_pkey** (PK): PRIMARY KEY (id)

## provider_sync_roots — constraints

- **provider_sync_roots_status_check** (CHECK): CHECK (status = ANY (ARRAY['pending'::text, 'active'::text, 'paused'::text, 'needs_reconnect'::text, 'error'::text]))
- **provider_sync_roots_connected_account_id_fkey** (FK): FOREIGN KEY (connected_account_id) REFERENCES connected_accounts(id) ON DELETE CASCADE
- **provider_sync_roots_pkey** (PK): PRIMARY KEY (id)
- **provider_sync_roots_connected_account_id_root_external_id_key** (UNIQUE): UNIQUE (connected_account_id, root_external_id)
- **provider_sync_roots_id_connected_account_id_key** (UNIQUE): UNIQUE (id, connected_account_id)

## provider_synced_items — constraints

- **provider_synced_items_check** (CHECK): CHECK (removed_at IS NULL AND recover_until IS NULL OR removed_at IS NOT NULL AND recover_until IS NOT NULL AND recover_until >= removed_at)
- **provider_synced_items_item_id_fkey** (FK): FOREIGN KEY (item_id) REFERENCES saved_items(id) ON DELETE SET NULL
- **provider_synced_items_root_id_fkey** (FK): FOREIGN KEY (root_id) REFERENCES provider_sync_roots(id) ON DELETE CASCADE
- **provider_synced_items_pkey** (PK): PRIMARY KEY (root_id, external_id)

## saved_items — constraints

- **saved_items_content_type_check** (CHECK): CHECK (content_type = ANY (ARRAY['link'::text, 'image'::text, 'text'::text, 'pdf'::text, 'file'::text]))
- **saved_items_source_section_check** (CHECK): CHECK (source_section IS NULL OR (source_section = ANY (ARRAY['linkedin'::text, 'youtube'::text, 'x'::text, 'instagram'::text, 'websites'::text, 'others'::text])))
- **saved_items_category_id_fkey** (FK): FOREIGN KEY (category_id) REFERENCES categories(id)
- **saved_items_pkey** (PK): PRIMARY KEY (id)

## schema_migrations — constraints

- **schema_migrations_pkey** (PK): PRIMARY KEY (version)

## space_folders — constraints

- **space_folders_folder_id_fkey** (FK): FOREIGN KEY (folder_id) REFERENCES imported_folders(id) ON DELETE CASCADE
- **space_folders_space_id_fkey** (FK): FOREIGN KEY (space_id) REFERENCES spaces(id) ON DELETE CASCADE
- **space_folders_pkey** (PK): PRIMARY KEY (space_id, folder_id)

## space_item_extractions — constraints

- **space_item_extractions_status_check** (CHECK): CHECK (status = ANY (ARRAY['pending'::text, 'running'::text, 'completed'::text, 'partially_completed'::text, 'failed'::text]))
- **space_item_extractions_extraction_id_fkey** (FK): FOREIGN KEY (extraction_id) REFERENCES item_extractions(id) ON DELETE SET NULL
- **space_item_extractions_space_id_item_id_fkey** (FK): FOREIGN KEY (space_id, item_id) REFERENCES space_items(space_id, item_id) ON DELETE CASCADE
- **space_item_extractions_pkey** (PK): PRIMARY KEY (space_id, item_id)

## space_items — constraints

- **space_items_item_id_fkey** (FK): FOREIGN KEY (item_id) REFERENCES saved_items(id) ON DELETE CASCADE
- **space_items_space_id_fkey** (FK): FOREIGN KEY (space_id) REFERENCES spaces(id) ON DELETE CASCADE
- **space_items_pkey** (PK): PRIMARY KEY (space_id, item_id)

## spaces — constraints

- **spaces_name_check** (CHECK): CHECK (length(TRIM(BOTH FROM name)) > 0)
- **spaces_pkey** (PK): PRIMARY KEY (id)

## sync_selections — constraints

- **sync_selections_resource_type_check** (CHECK): CHECK (resource_type = ANY (ARRAY['folder'::text, 'file'::text]))
- **sync_selections_connected_account_id_fkey** (FK): FOREIGN KEY (connected_account_id) REFERENCES connected_accounts(id) ON DELETE CASCADE
- **sync_selections_pkey** (PK): PRIMARY KEY (id)
- **sync_selections_connected_account_id_external_id_key** (UNIQUE): UNIQUE (connected_account_id, external_id)

## sync_states — constraints

- **sync_states_status_check** (CHECK): CHECK (status = ANY (ARRAY['active'::text, 'deleted'::text, 'error'::text]))
- **sync_states_connected_account_id_fkey** (FK): FOREIGN KEY (connected_account_id) REFERENCES connected_accounts(id) ON DELETE CASCADE
- **sync_states_item_id_fkey** (FK): FOREIGN KEY (item_id) REFERENCES saved_items(id) ON DELETE SET NULL
- **sync_states_selection_id_fkey** (FK): FOREIGN KEY (selection_id) REFERENCES sync_selections(id) ON DELETE SET NULL
- **sync_states_pkey** (PK): PRIMARY KEY (id)
- **sync_states_connected_account_id_external_id_key** (UNIQUE): UNIQUE (connected_account_id, external_id)

## uploaded_assets — constraints

- **uploaded_assets_byte_size_check** (CHECK): CHECK (byte_size IS NULL OR byte_size >= 0)
- **uploaded_assets_storage_key_not_blank** (CHECK): CHECK (length(TRIM(BOTH FROM storage_key)) > 0)
- **uploaded_assets_item_id_fkey** (FK): FOREIGN KEY (item_id) REFERENCES saved_items(id) ON DELETE SET NULL

# Indexes

## anyapi_requests

- **anyapi_requests_pkey** — CREATE UNIQUE INDEX anyapi_requests_pkey ON public.anyapi_requests USING btree (id)

## categories

- **categories_pkey** — CREATE UNIQUE INDEX categories_pkey ON public.categories USING btree (id)

## connected_account_secrets

- **connected_account_secrets_pkey** — CREATE UNIQUE INDEX connected_account_secrets_pkey ON public.connected_account_secrets USING btree (connected_account_id)

## connected_accounts

- **connected_accounts_pkey** — CREATE UNIQUE INDEX connected_accounts_pkey ON public.connected_accounts USING btree (id)
- **connected_accounts_user_id_provider_provider_account_id_key** — CREATE UNIQUE INDEX connected_accounts_user_id_provider_provider_account_id_key ON public.connected_accounts USING btree (user_id, provider, provider_account_id)
- **connected_accounts_user_provider_idx** — CREATE INDEX connected_accounts_user_provider_idx ON public.connected_accounts USING btree (user_id, provider)

## document_extraction_results

- **document_extraction_results_pkey** — CREATE UNIQUE INDEX document_extraction_results_pkey ON public.document_extraction_results USING btree (extraction_id)
- **document_extraction_results_search_idx** — CREATE INDEX document_extraction_results_search_idx ON public.document_extraction_results USING gin (to_tsvector('english'::regconfig, (data)::text))

## folder_items

- **folder_items_item_id_idx** — CREATE INDEX folder_items_item_id_idx ON public.folder_items USING btree (item_id)
- **folder_items_pkey** — CREATE UNIQUE INDEX folder_items_pkey ON public.folder_items USING btree (folder_id, item_id)

## folders

- **folders_pkey** — CREATE UNIQUE INDEX folders_pkey ON public.folders USING btree (id)
- **folders_user_category_parent_idx** — CREATE INDEX folders_user_category_parent_idx ON public.folders USING btree (user_id, category_id, parent_folder_id)
- **folders_user_system_format_idx** — CREATE UNIQUE INDEX folders_user_system_format_idx ON public.folders USING btree (user_id, system_format) WHERE (system_format IS NOT NULL)

## import_jobs

- **import_jobs_owner_created** — CREATE INDEX import_jobs_owner_created ON public.import_jobs USING btree (user_id, created_at DESC)
- **import_jobs_pkey** — CREATE UNIQUE INDEX import_jobs_pkey ON public.import_jobs USING btree (id)

## import_suggestions

- **import_suggestions_pending_idx** — CREATE INDEX import_suggestions_pending_idx ON public.import_suggestions USING btree (user_id, status) WHERE (status = 'pending'::text)
- **import_suggestions_pkey** — CREATE UNIQUE INDEX import_suggestions_pkey ON public.import_suggestions USING btree (id)
- **import_suggestions_user_id_provider_external_id_change_key** — CREATE UNIQUE INDEX import_suggestions_user_id_provider_external_id_change_key ON public.import_suggestions USING btree (user_id, provider, external_id, change)

## imported_folder_items

- **imported_folder_items_item_idx** — CREATE INDEX imported_folder_items_item_idx ON public.imported_folder_items USING btree (item_id)
- **imported_folder_items_pkey** — CREATE UNIQUE INDEX imported_folder_items_pkey ON public.imported_folder_items USING btree (folder_id, item_id)

## imported_folders

- **imported_folders_pkey** — CREATE UNIQUE INDEX imported_folders_pkey ON public.imported_folders USING btree (id)
- **imported_folders_user_id_provider_external_id_key** — CREATE UNIQUE INDEX imported_folders_user_id_provider_external_id_key ON public.imported_folders USING btree (user_id, provider, external_id)
- **imported_folders_user_updated_idx** — CREATE INDEX imported_folders_user_updated_idx ON public.imported_folders USING btree (user_id, updated_at DESC)

## item_extraction_items

- **item_extraction_items_item_idx** — CREATE INDEX item_extraction_items_item_idx ON public.item_extraction_items USING btree (item_id)
- **item_extraction_items_pkey** — CREATE UNIQUE INDEX item_extraction_items_pkey ON public.item_extraction_items USING btree (extraction_id, item_id)

## item_extraction_jobs

- **item_extraction_jobs_pending_idx** — CREATE UNIQUE INDEX item_extraction_jobs_pending_idx ON public.item_extraction_jobs USING btree (extraction_id) WHERE (status = 'pending'::text)
- **item_extraction_jobs_pkey** — CREATE UNIQUE INDEX item_extraction_jobs_pkey ON public.item_extraction_jobs USING btree (id)
- **item_extraction_jobs_ready_idx** — CREATE INDEX item_extraction_jobs_ready_idx ON public.item_extraction_jobs USING btree (available_at, created_at) WHERE (status = 'pending'::text)

## item_extractions

- **item_extractions_pkey** — CREATE UNIQUE INDEX item_extractions_pkey ON public.item_extractions USING btree (id)
- **item_extractions_user_id_source_key_extraction_type_key** — CREATE UNIQUE INDEX item_extractions_user_id_source_key_extraction_type_key ON public.item_extractions USING btree (user_id, source_key, extraction_type)

## notion_imported_pages

- **notion_imported_pages_parent_idx** — CREATE INDEX notion_imported_pages_parent_idx ON public.notion_imported_pages USING btree (user_id, parent_item_id)
- **notion_imported_pages_pkey** — CREATE UNIQUE INDEX notion_imported_pages_pkey ON public.notion_imported_pages USING btree (item_id)
- **notion_imported_pages_user_id_notion_id_key** — CREATE UNIQUE INDEX notion_imported_pages_user_id_notion_id_key ON public.notion_imported_pages USING btree (user_id, notion_id)

## notion_oauth_states

- **notion_oauth_states_expiry_idx** — CREATE INDEX notion_oauth_states_expiry_idx ON public.notion_oauth_states USING btree (expires_at)
- **notion_oauth_states_pkey** — CREATE UNIQUE INDEX notion_oauth_states_pkey ON public.notion_oauth_states USING btree (state_hash)

## notion_webhook_secret

- **notion_webhook_secret_pkey** — CREATE UNIQUE INDEX notion_webhook_secret_pkey ON public.notion_webhook_secret USING btree (id)

## profiles

- **profiles_pkey** — CREATE UNIQUE INDEX profiles_pkey ON public.profiles USING btree (user_id)

## provider_oauth_states

- **provider_oauth_states_expiry_idx** — CREATE INDEX provider_oauth_states_expiry_idx ON public.provider_oauth_states USING btree (expires_at)
- **provider_oauth_states_pkey** — CREATE UNIQUE INDEX provider_oauth_states_pkey ON public.provider_oauth_states USING btree (state_hash)

## provider_sync_jobs

- **provider_sync_jobs_pending_root_idx** — CREATE UNIQUE INDEX provider_sync_jobs_pending_root_idx ON public.provider_sync_jobs USING btree (root_id) WHERE (status = 'pending'::text)
- **provider_sync_jobs_pkey** — CREATE UNIQUE INDEX provider_sync_jobs_pkey ON public.provider_sync_jobs USING btree (id)
- **provider_sync_jobs_ready_idx** — CREATE INDEX provider_sync_jobs_ready_idx ON public.provider_sync_jobs USING btree (available_at, created_at) WHERE (status = 'pending'::text)
- **provider_sync_jobs_running_account_idx** — CREATE UNIQUE INDEX provider_sync_jobs_running_account_idx ON public.provider_sync_jobs USING btree (connected_account_id) WHERE (status = 'running'::text)

## provider_sync_roots

- **provider_sync_roots_connected_account_id_root_external_id_key** — CREATE UNIQUE INDEX provider_sync_roots_connected_account_id_root_external_id_key ON public.provider_sync_roots USING btree (connected_account_id, root_external_id)
- **provider_sync_roots_id_connected_account_id_key** — CREATE UNIQUE INDEX provider_sync_roots_id_connected_account_id_key ON public.provider_sync_roots USING btree (id, connected_account_id)
- **provider_sync_roots_pkey** — CREATE UNIQUE INDEX provider_sync_roots_pkey ON public.provider_sync_roots USING btree (id)
- **provider_sync_roots_subscription_idx** — CREATE INDEX provider_sync_roots_subscription_idx ON public.provider_sync_roots USING btree (subscription_id) WHERE (subscription_id IS NOT NULL)

## provider_synced_items

- **provider_synced_items_item_idx** — CREATE INDEX provider_synced_items_item_idx ON public.provider_synced_items USING btree (item_id)
- **provider_synced_items_pkey** — CREATE UNIQUE INDEX provider_synced_items_pkey ON public.provider_synced_items USING btree (root_id, external_id)
- **provider_synced_items_recovery_idx** — CREATE INDEX provider_synced_items_recovery_idx ON public.provider_synced_items USING btree (recover_until) WHERE (removed_at IS NOT NULL)

## saved_items

- **saved_items_pkey** — CREATE UNIQUE INDEX saved_items_pkey ON public.saved_items USING btree (id)
- **saved_items_search_vector_gin_idx** — CREATE INDEX saved_items_search_vector_gin_idx ON public.saved_items USING gin (search_vector)
- **saved_items_user_activity_at_idx** — CREATE INDEX saved_items_user_activity_at_idx ON public.saved_items USING btree (user_id, activity_at DESC, created_at DESC)
- **saved_items_user_category_created_at_idx** — CREATE INDEX saved_items_user_category_created_at_idx ON public.saved_items USING btree (user_id, category_id, created_at DESC)
- **saved_items_user_category_source_section_idx** — CREATE INDEX saved_items_user_category_source_section_idx ON public.saved_items USING btree (user_id, category_id, source_section)
- **saved_items_user_created_at_idx** — CREATE INDEX saved_items_user_created_at_idx ON public.saved_items USING btree (user_id, created_at DESC)

## schema_migrations

- **schema_migrations_pkey** — CREATE UNIQUE INDEX schema_migrations_pkey ON public.schema_migrations USING btree (version)

## space_folders

- **space_folders_folder_idx** — CREATE INDEX space_folders_folder_idx ON public.space_folders USING btree (folder_id)
- **space_folders_pkey** — CREATE UNIQUE INDEX space_folders_pkey ON public.space_folders USING btree (space_id, folder_id)

## space_item_extractions

- **space_item_extractions_pkey** — CREATE UNIQUE INDEX space_item_extractions_pkey ON public.space_item_extractions USING btree (space_id, item_id)
- **space_item_extractions_status_idx** — CREATE INDEX space_item_extractions_status_idx ON public.space_item_extractions USING btree (space_id, status, updated_at DESC)

## space_items

- **space_items_added_idx** — CREATE INDEX space_items_added_idx ON public.space_items USING btree (space_id, added_at DESC)
- **space_items_item_idx** — CREATE INDEX space_items_item_idx ON public.space_items USING btree (item_id)
- **space_items_pkey** — CREATE UNIQUE INDEX space_items_pkey ON public.space_items USING btree (space_id, item_id)

## spaces

- **spaces_pkey** — CREATE UNIQUE INDEX spaces_pkey ON public.spaces USING btree (id)
- **spaces_user_updated_idx** — CREATE INDEX spaces_user_updated_idx ON public.spaces USING btree (user_id, updated_at DESC)

## sync_selections

- **sync_selections_account_idx** — CREATE INDEX sync_selections_account_idx ON public.sync_selections USING btree (connected_account_id)
- **sync_selections_connected_account_id_external_id_key** — CREATE UNIQUE INDEX sync_selections_connected_account_id_external_id_key ON public.sync_selections USING btree (connected_account_id, external_id)
- **sync_selections_pkey** — CREATE UNIQUE INDEX sync_selections_pkey ON public.sync_selections USING btree (id)

## sync_states

- **sync_states_account_status_idx** — CREATE INDEX sync_states_account_status_idx ON public.sync_states USING btree (connected_account_id, status)
- **sync_states_connected_account_id_external_id_key** — CREATE UNIQUE INDEX sync_states_connected_account_id_external_id_key ON public.sync_states USING btree (connected_account_id, external_id)
- **sync_states_item_id_idx** — CREATE INDEX sync_states_item_id_idx ON public.sync_states USING btree (item_id)
- **sync_states_pkey** — CREATE UNIQUE INDEX sync_states_pkey ON public.sync_states USING btree (id)

## uploaded_assets

- **uploaded_assets_item_id_idx** — CREATE INDEX uploaded_assets_item_id_idx ON public.uploaded_assets USING btree (item_id)
- **uploaded_assets_pkey** — CREATE UNIQUE INDEX uploaded_assets_pkey ON public.uploaded_assets USING btree (id)
- **uploaded_assets_user_created_at_idx** — CREATE INDEX uploaded_assets_user_created_at_idx ON public.uploaded_assets USING btree (user_id, created_at DESC)

# Applied migration ledger

- 001_phase1_core_schema — 2026-11-27 17:51:47.652408+00
- 003_search_index — 2026-12-01 09:26:27.673585+00
- 004_search_domain_tokens — 2026-12-01 09:27:21.749618+00
- 005_recent_activity — 2026-12-08 14:07:56.860115+00
- 006_recent_activity_optional — 2026-12-08 14:10:46.233049+00
- 007_provider_oauth_state — 2026-12-08 15:40:18.562549+00
- 008_spaces — 2026-12-09 16:39:30.616389+00
- 009_uploaded_file_type — 2026-12-11 10:21:52.66065+00
- 010_system_format_folders — 2026-12-11 10:30:11.073925+00
- 011_imported_folders — 2026-12-11 18:32:14.244012+00
- 012_notion_imports — 2026-12-11 18:54:04.825885+00
- 013_provider_sync_foundation — 2026-12-12 18:32:08.505067+00
- 014_notion_oauth_state — 2026-12-12 18:36:28.777862+00
- 015_sync_webhook_secrets — 2026-12-12 18:59:21.671516+00
- 016_notion_webhook_secret — 2026-12-12 19:02:53.394569+00
- 017_direct_import_identifiers — 2026-12-12 19:12:37.743961+00
- 018_space_extractions — 2026-12-13 05:57:31.361197+00
- 019_space_item_extractions — 2026-12-13 06:06:02.472148+00
- 021_extraction_progress — 2026-12-13 09:59:13.904739+00
- 022_partial_extractions — 2026-12-13 10:10:16.110492+00
- 018_import_jobs — 2026-12-13 11:22:12.174131+00
- 023_document_extractions — 2026-12-13 13:05:21.51945+00
- 024_space_folders — 2026-12-13 13:10:20.798735+00
- 024_document_extraction_search — 2026-12-13 13:15:12.277136+00
- 025_backfill_space_documents — 2026-12-13 13:18:19.90663+00
- 026_image_extractions — 2026-12-13 13:55:33.815952+00
- 029_import_suggestions — 2026-12-14 16:29:37.046382+00
- 030_sync_baseline — 2026-12-14 16:54:10.001+00

