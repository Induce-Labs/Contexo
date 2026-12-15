# Live public column inventory

**Snapshot:** 2026-12-14, Neon development branch `br-long-sun-bijxozpt`. Generated from `information_schema.columns`; all 234 public columns are listed.

## `anyapi_requests`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `id` | uuid | No | `gen_random_uuid()` | — |
| 2 | `extraction_id` | uuid | Yes | — | — |
| 3 | `sku` | text | No | — | — |
| 4 | `provider` | text | Yes | — | — |
| 5 | `cost_usd` | numeric | Yes | — | — |
| 6 | `succeeded` | boolean | No | — | — |
| 7 | `created_at` | timestamp with time zone | No | `now()` | — |

## `categories`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `id` | text | No | — | — |
| 2 | `name` | text | No | — | — |
| 3 | `sort_order` | integer | No | `0` | — |
| 4 | `created_at` | timestamp with time zone | No | `now()` | — |

## `connected_account_secrets`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `connected_account_id` | uuid | No | — | — |
| 2 | `encrypted_payload` | text | No | — | — |
| 3 | `updated_at` | timestamp with time zone | No | `now()` | — |

## `connected_accounts`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `id` | uuid | No | `gen_random_uuid()` | — |
| 2 | `user_id` | text | No | — | — |
| 3 | `provider` | text | No | — | — |
| 4 | `provider_account_id` | text | Yes | — | — |
| 5 | `status` | text | No | `'connected'::text` | — |
| 6 | `display_name` | text | Yes | — | — |
| 7 | `metadata` | jsonb | No | `'{}'::jsonb` | — |
| 8 | `connected_at` | timestamp with time zone | No | `now()` | — |
| 9 | `updated_at` | timestamp with time zone | No | `now()` | — |
| 10 | `disconnected_at` | timestamp with time zone | Yes | — | — |

## `document_extraction_results`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `extraction_id` | uuid | No | — | — |
| 2 | `filename` | text | No | — | — |
| 3 | `mime_type` | text | No | — | — |
| 4 | `data` | jsonb | No | — | — |
| 5 | `created_at` | timestamp with time zone | No | `now()` | — |
| 6 | `updated_at` | timestamp with time zone | No | `now()` | — |

## `folder_items`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `folder_id` | uuid | No | — | — |
| 2 | `item_id` | uuid | No | — | — |
| 3 | `added_at` | timestamp with time zone | No | `now()` | — |

## `folders`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `id` | uuid | No | `gen_random_uuid()` | — |
| 2 | `user_id` | text | No | — | — |
| 3 | `category_id` | text | No | — | — |
| 4 | `parent_folder_id` | uuid | Yes | — | — |
| 5 | `name` | text | No | — | — |
| 6 | `created_at` | timestamp with time zone | No | `now()` | — |
| 7 | `updated_at` | timestamp with time zone | No | `now()` | — |
| 8 | `system_format` | text | Yes | — | — |

## `import_jobs`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `id` | uuid | No | — | — |
| 2 | `user_id` | text | No | — | — |
| 3 | `provider` | text | No | — | — |
| 4 | `status` | text | No | `'queued'::text` | — |
| 5 | `payload` | jsonb | No | — | — |
| 6 | `progress` | jsonb | No | `'{}'::jsonb` | — |
| 7 | `cancel_requested` | boolean | No | `false` | — |
| 8 | `created_at` | timestamp with time zone | No | `now()` | — |
| 9 | `updated_at` | timestamp with time zone | No | `now()` | — |

## `import_suggestions`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `id` | uuid | No | `gen_random_uuid()` | — |
| 2 | `user_id` | text | No | — | — |
| 3 | `provider` | text | No | — | — |
| 4 | `change` | text | No | — | — |
| 5 | `external_id` | text | No | — | — |
| 6 | `kind` | text | No | — | — |
| 7 | `title` | text | No | `''::text` | — |
| 8 | `folder_id` | uuid | Yes | — | — |
| 9 | `parent_item_id` | uuid | Yes | — | — |
| 10 | `item_id` | uuid | Yes | — | — |
| 11 | `source_version` | text | Yes | — | — |
| 12 | `status` | text | No | `'pending'::text` | — |
| 13 | `created_at` | timestamp with time zone | No | `now()` | — |
| 14 | `updated_at` | timestamp with time zone | No | `now()` | — |

## `imported_folder_items`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `folder_id` | uuid | No | — | — |
| 2 | `item_id` | uuid | No | — | — |

## `imported_folders`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `id` | uuid | No | `gen_random_uuid()` | — |
| 2 | `user_id` | text | No | — | — |
| 3 | `provider` | text | No | — | — |
| 4 | `external_id` | text | No | — | — |
| 5 | `name` | text | No | — | — |
| 6 | `created_at` | timestamp with time zone | No | `now()` | — |
| 7 | `updated_at` | timestamp with time zone | No | `now()` | — |
| 8 | `sync_baselined` | boolean | No | `false` | — |

## `item_extraction_items`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `extraction_id` | uuid | No | — | — |
| 2 | `item_id` | uuid | No | — | — |

## `item_extraction_jobs`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `id` | uuid | No | `gen_random_uuid()` | — |
| 2 | `extraction_id` | uuid | No | — | — |
| 3 | `status` | text | No | `'pending'::text` | — |
| 4 | `attempts` | integer | No | `0` | — |
| 5 | `available_at` | timestamp with time zone | No | `now()` | — |
| 6 | `lease_token` | uuid | Yes | — | — |
| 7 | `lease_expires_at` | timestamp with time zone | Yes | — | — |
| 8 | `last_error` | text | Yes | — | — |
| 9 | `created_at` | timestamp with time zone | No | `now()` | — |
| 10 | `updated_at` | timestamp with time zone | No | `now()` | — |

## `item_extractions`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `id` | uuid | No | `gen_random_uuid()` | — |
| 2 | `user_id` | text | No | — | — |
| 3 | `source_key` | text | No | — | — |
| 4 | `source_url` | text | Yes | — | — |
| 5 | `extraction_type` | text | No | — | — |
| 6 | `status` | text | No | `'pending'::text` | — |
| 7 | `data` | jsonb | Yes | — | — |
| 8 | `extracted_text` | text | Yes | — | — |
| 9 | `last_error` | text | Yes | — | — |
| 10 | `refreshed_at` | timestamp with time zone | Yes | — | — |
| 11 | `created_at` | timestamp with time zone | No | `now()` | — |
| 12 | `updated_at` | timestamp with time zone | No | `now()` | — |
| 13 | `stage` | text | No | `'queued'::text` | — |
| 14 | `posts_total` | integer | No | `0` | — |
| 15 | `posts_completed` | integer | No | `0` | — |
| 16 | `reels_total` | integer | No | `0` | — |
| 17 | `reels_completed` | integer | No | `0` | — |
| 18 | `pages_total` | integer | No | `0` | — |
| 19 | `pages_completed` | integer | No | `0` | — |
| 20 | `duration_ms` | integer | Yes | — | — |

## `notion_imported_pages`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `item_id` | uuid | No | — | — |
| 2 | `user_id` | text | No | — | — |
| 3 | `notion_id` | text | No | — | — |
| 4 | `parent_item_id` | uuid | Yes | — | — |
| 5 | `blocks` | jsonb | No | `'[]'::jsonb` | — |
| 6 | `properties` | jsonb | No | `'{}'::jsonb` | — |
| 7 | `warning` | text | Yes | — | — |
| 8 | `source_version` | text | Yes | — | — |
| 9 | `sync_baselined` | boolean | No | `false` | — |

## `notion_oauth_states`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `state_hash` | text | No | — | — |
| 2 | `user_id` | text | No | — | — |
| 3 | `expires_at` | timestamp with time zone | No | — | — |

## `notion_webhook_secret`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `id` | boolean | No | `true` | — |
| 2 | `encrypted_payload` | text | No | — | — |
| 3 | `created_at` | timestamp with time zone | No | `now()` | — |

## `profiles`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `user_id` | text | No | — | — |
| 2 | `display_name` | text | Yes | — | — |
| 3 | `email` | text | Yes | — | — |
| 4 | `created_at` | timestamp with time zone | No | `now()` | — |
| 5 | `updated_at` | timestamp with time zone | No | `now()` | — |

## `provider_oauth_states`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `state_hash` | text | No | — | — |
| 2 | `user_id` | text | No | — | — |
| 3 | `provider` | text | No | — | — |
| 4 | `encrypted_payload` | text | No | — | — |
| 5 | `created_at` | timestamp with time zone | No | `now()` | — |
| 6 | `expires_at` | timestamp with time zone | No | — | — |

## `provider_sync_jobs`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `id` | uuid | No | `gen_random_uuid()` | — |
| 2 | `connected_account_id` | uuid | No | — | — |
| 3 | `root_id` | uuid | No | — | — |
| 4 | `status` | text | No | `'pending'::text` | — |
| 5 | `attempts` | integer | No | `0` | — |
| 6 | `available_at` | timestamp with time zone | No | `now()` | — |
| 7 | `lease_token` | uuid | Yes | — | — |
| 8 | `lease_expires_at` | timestamp with time zone | Yes | — | — |
| 9 | `last_error` | text | Yes | — | — |
| 10 | `created_at` | timestamp with time zone | No | `now()` | — |
| 11 | `updated_at` | timestamp with time zone | No | `now()` | — |

## `provider_sync_roots`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `id` | uuid | No | `gen_random_uuid()` | — |
| 2 | `connected_account_id` | uuid | No | — | — |
| 3 | `root_external_id` | text | No | — | — |
| 4 | `cursor` | text | Yes | — | — |
| 5 | `subscription_id` | text | Yes | — | — |
| 6 | `subscription_expires_at` | timestamp with time zone | Yes | — | — |
| 7 | `last_synced_at` | timestamp with time zone | Yes | — | — |
| 8 | `status` | text | No | `'pending'::text` | — |
| 9 | `last_error` | text | Yes | — | — |
| 10 | `created_at` | timestamp with time zone | No | `now()` | — |
| 11 | `updated_at` | timestamp with time zone | No | `now()` | — |
| 12 | `subscription_secret_hash` | text | Yes | — | — |
| 13 | `subscription_resource_id` | text | Yes | — | — |

## `provider_synced_items`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `root_id` | uuid | No | — | — |
| 2 | `external_id` | text | No | — | — |
| 3 | `item_id` | uuid | Yes | — | — |
| 4 | `parent_external_id` | text | Yes | — | — |
| 5 | `external_version` | text | Yes | — | — |
| 6 | `modified_at` | timestamp with time zone | Yes | — | — |
| 7 | `removed_at` | timestamp with time zone | Yes | — | — |
| 8 | `recover_until` | timestamp with time zone | Yes | — | — |

## `saved_items`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `id` | uuid | No | `gen_random_uuid()` | — |
| 2 | `user_id` | text | No | — | — |
| 3 | `category_id` | text | No | — | — |
| 4 | `content_type` | text | No | — | — |
| 5 | `title` | text | Yes | — | — |
| 6 | `source_url` | text | Yes | — | — |
| 7 | `source_domain` | text | Yes | — | — |
| 8 | `source_section` | text | Yes | — | — |
| 9 | `extracted_text` | text | Yes | — | — |
| 11 | `metadata` | jsonb | No | `'{}'::jsonb` | — |
| 12 | `created_at` | timestamp with time zone | No | `now()` | — |
| 13 | `updated_at` | timestamp with time zone | No | `now()` | — |
| 14 | `indexed_text` | text | Yes | — | — |
| 16 | `search_vector` | tsvector | Yes | — | ALWAYS (`(((((setweight(to_tsvector('english'::regconfig, COALESCE(title, ''::text)), 'A'::"char") || setweight(to_tsvector('simple'::regconfig, COALESCE(title, ''::text)), 'A'::"char")) || setweight(to_tsvector('simple'::regconfig, replace(COALESCE(source_domain, ''::text), '.'::text, ' '::text)), 'A'::"char")) || setweight(to_tsvector('simple'::regconfig, COALESCE(source_section, ''::text)), 'A'::"char")) || setweight(to_tsvector('english'::regconfig, COALESCE(indexed_text, ''::text)), 'B'::"char")) || setweight(to_tsvector('english'::regconfig,
CASE
    WHEN (extracted_text ~* '^https?://'::text) THEN ''::text
    ELSE COALESCE(extracted_text, ''::text)
END), 'B'::"char"))`) |
| 17 | `activity_at` | timestamp with time zone | Yes | — | — |

## `schema_migrations`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `version` | text | No | — | — |
| 2 | `applied_at` | timestamp with time zone | No | `now()` | — |

## `space_folders`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `space_id` | uuid | No | — | — |
| 2 | `folder_id` | uuid | No | — | — |
| 3 | `added_at` | timestamp with time zone | No | `now()` | — |

## `space_item_extractions`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `space_id` | uuid | No | — | — |
| 2 | `item_id` | uuid | No | — | — |
| 3 | `extraction_id` | uuid | Yes | — | — |
| 4 | `status` | text | No | `'pending'::text` | — |
| 5 | `data` | jsonb | Yes | — | — |
| 6 | `extracted_text` | text | Yes | — | — |
| 7 | `last_error` | text | Yes | — | — |
| 8 | `extracted_at` | timestamp with time zone | Yes | — | — |
| 9 | `updated_at` | timestamp with time zone | No | `now()` | — |
| 10 | `stage` | text | No | `'queued'::text` | — |
| 11 | `posts_total` | integer | No | `0` | — |
| 12 | `posts_completed` | integer | No | `0` | — |
| 13 | `reels_total` | integer | No | `0` | — |
| 14 | `reels_completed` | integer | No | `0` | — |
| 15 | `pages_total` | integer | No | `0` | — |
| 16 | `pages_completed` | integer | No | `0` | — |
| 17 | `duration_ms` | integer | Yes | — | — |

## `space_items`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `space_id` | uuid | No | — | — |
| 2 | `item_id` | uuid | No | — | — |
| 3 | `added_at` | timestamp with time zone | No | `now()` | — |

## `spaces`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `id` | uuid | No | `gen_random_uuid()` | — |
| 2 | `user_id` | text | No | — | — |
| 3 | `name` | text | No | — | — |
| 4 | `description` | text | Yes | — | — |
| 5 | `created_at` | timestamp with time zone | No | `now()` | — |
| 6 | `updated_at` | timestamp with time zone | No | `now()` | — |

## `sync_selections`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `id` | uuid | No | `gen_random_uuid()` | — |
| 2 | `connected_account_id` | uuid | No | — | — |
| 3 | `external_id` | text | No | — | — |
| 4 | `external_path` | text | Yes | — | — |
| 5 | `resource_type` | text | No | — | — |
| 6 | `metadata` | jsonb | No | `'{}'::jsonb` | — |
| 7 | `created_at` | timestamp with time zone | No | `now()` | — |

## `sync_states`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `id` | uuid | No | `gen_random_uuid()` | — |
| 2 | `connected_account_id` | uuid | No | — | — |
| 3 | `selection_id` | uuid | Yes | — | — |
| 4 | `external_id` | text | No | — | — |
| 5 | `item_id` | uuid | Yes | — | — |
| 6 | `external_version` | text | Yes | — | — |
| 7 | `status` | text | No | `'active'::text` | — |
| 8 | `last_synced_at` | timestamp with time zone | Yes | — | — |
| 9 | `metadata` | jsonb | No | `'{}'::jsonb` | — |

## `uploaded_assets`

| # | Column | Type | Nullable | Default | Generated |
|---:|---|---|:---:|---|---|
| 1 | `id` | uuid | No | `gen_random_uuid()` | — |
| 2 | `user_id` | text | No | — | — |
| 3 | `item_id` | uuid | Yes | — | — |
| 4 | `storage_key` | text | No | — | — |
| 5 | `mime_type` | text | Yes | — | — |
| 6 | `byte_size` | bigint | Yes | — | — |
| 7 | `metadata` | jsonb | No | `'{}'::jsonb` | — |
| 8 | `created_at` | timestamp with time zone | No | `now()` | — |

