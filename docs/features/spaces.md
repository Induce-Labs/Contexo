# Spaces

Spaces group existing saved items by purpose. The `spaces` table stores owner-scoped metadata; `space_items` stores unique references to saved items and the time each reference was added. Deleting a Space or removing a reference leaves saved items intact. Deleting a saved item removes its references.

Apply `db/migrations/008_spaces.sql` to the development database before using Spaces. The authenticated API exposes `/spaces`, `/spaces/{id}`, and `/spaces/{id}/items`. Item queries support `limit`, `offset`, `q`, `content_type`, `source_section`, and `sort` (`added`, `updated`, `name_asc`, or `name_desc`). The API checks ownership of both Space and items before insertion.

In Collection, use Add to Space on an item or right-click it to choose Spaces. Space pages provide search, filters, sorting, and page navigation.
