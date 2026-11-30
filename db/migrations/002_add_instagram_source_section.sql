-- Add Instagram as a fixed Links source section (system folder).

ALTER TABLE saved_items
    DROP CONSTRAINT IF EXISTS saved_items_source_section_check;

ALTER TABLE saved_items
    ADD CONSTRAINT saved_items_source_section_check
    CHECK (
        source_section IS NULL
        OR source_section IN (
            'linkedin',
            'youtube',
            'x',
            'instagram',
            'websites',
            'others'
        )
    );
