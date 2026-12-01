-- Split website domains on dots so "github" matches github.com, not only the full host token.

ALTER TABLE saved_items
    DROP COLUMN IF EXISTS search_vector;

ALTER TABLE saved_items
    ADD COLUMN search_vector tsvector
    GENERATED ALWAYS AS (
        setweight(to_tsvector('english', coalesce(title, '')), 'A')
        || setweight(to_tsvector('simple', coalesce(title, '')), 'A')
        || setweight(to_tsvector('simple', replace(coalesce(source_domain, ''), '.', ' ')), 'A')
        || setweight(to_tsvector('simple', coalesce(source_section, '')), 'A')
        || setweight(to_tsvector('english', coalesce(indexed_text, '')), 'B')
        || setweight(
            to_tsvector(
                'english',
                CASE
                    WHEN extracted_text ~* '^https?://' THEN ''
                    ELSE coalesce(extracted_text, '')
                END
            ),
            'B'
        )
    ) STORED;

CREATE INDEX IF NOT EXISTS saved_items_search_vector_gin_idx
    ON saved_items USING GIN (search_vector);

INSERT INTO schema_migrations (version)
VALUES ('004_search_domain_tokens')
ON CONFLICT (version) DO NOTHING;
