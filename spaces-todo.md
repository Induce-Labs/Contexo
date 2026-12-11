# Contexo — Spaces TODO (Phase 2)

## What is the Spaces tab?

The **Spaces** tab lets users create their own purpose-specific spaces to bring together selected information from their Contexo Collection. For example, a user can create a *Major Project Research* Space or a *Content Creation* Space and add relevant saved links, images, PDFs, text, and documents from Collection. A Space is a curated view of selected items—not a separate copy of the content. Items remain in Collection, can belong to multiple Spaces, and can be removed from a Space without deleting the original item.

Spaces are kept separate from **Collection**: Collection remains the central library of everything saved or uploaded, while Spaces group selected items around a project or purpose.

> **Purpose:** Build user-created Spaces as focused collections of existing Contexo items.
>
> **Core principle:** Collection remains the source of truth for saved content. Spaces store associations to Collection items; they do not duplicate or independently own the underlying content.

## 1. Navigation and layout

- [x] Add a separate **Spaces** section/tab to the sidebar.
- [x] Rename the existing **Categories** navigation label/section to **Collection** throughout the app (sidebar, page headings, breadcrumbs, empty states, and related UI copy), while preserving the existing category structure, content-type organization, sources, and folders.
- [x] Keep **Recents** and **Connections** as separate navigation sections.
- [x] Display the user's Spaces in the sidebar or Spaces landing page.
- [x] Add a **Create Space** button.
- [x] Open a dedicated page when a user selects a Space.
- [ ] Highlight the currently selected Space.
- [ ] Make the layout responsive.

## 2. Create and manage Spaces

- [x] Add a Create Space dialog.
- [x] Require a Space name.
- [x] Make the description optional.
- [x] Validate that the name is not empty.
- [x] Create and persist the Space.
- [x] Show the new Space in the Spaces navigation/list.
- [x] Allow users to rename a Space.
- [x] Allow users to edit its description.
- [x] Add a Space options menu.
- [x] Allow users to delete a Space.
- [x] Require confirmation before deletion.
- [x] Deleting a Space must delete its item associations, not the underlying Collection items.
- [x] Allow empty Spaces.

## 3. Add Collection items to Spaces

- [x] Add right-click/context-menu support to items in Collection.
- [x] Add an **Add to Space** context-menu action.
- [x] Fetch and list the user's existing Spaces.
- [x] Allow the user to select one or more Spaces.
- [x] Add the selected Collection item to each selected Space.
- [x] Show confirmation after successful addition.
- [x] Prevent duplicate associations.
- [x] Support mixed content types in the same Space.
- [x] Allow one item to belong to multiple Spaces.
- [x] Keep the original item in Collection.
- [x] Do not duplicate the underlying item or file when associating it with a Space.

## 4. Remove items from Spaces

- [x] Add an item context menu inside a Space.
- [x] Add a **Remove from Space** action.
- [x] Remove only the association between the item and the current Space.
- [x] Do not delete the underlying Collection item.
- [x] Preserve the item's associations with other Spaces.
- [x] Update the Space UI after removal.

## 5. Space content interface

- [x] Display all items associated with the selected Space.
- [x] Support mixed formats already supported by Collection (links, images, PDFs, text, documents, and other supported types).
- [x] Reuse existing Collection item cards/components where practical.
- [x] Support Grid view.
- [x] Support List view.
- [x] Show an empty state when a Space has no items.
- [x] Display the Space name and description.
- [x] Provide Space actions for rename, edit description, and delete.
- [x] Provide navigation back to Collection.

## 6. Search, filters, and sorting

- [x] Add search scoped to the currently selected Space.
- [x] Search item titles and available indexed content.
- [x] Ensure results contain only items associated with the current Space.
- [x] Add content-type filters.
- [x] Add source filters (for example, LinkedIn, YouTube, and websites).
- [x] Add sorting by when an item was added to the Space.
- [x] Add sorting by recently updated.
- [x] Add sorting by name (A–Z and Z–A).
- [x] Make search, filters, and sorting work in Grid and List views.

## 7. Database and backend

- [x] Create a `spaces` table with Space ID, owner/user ID, name, optional description, and created/updated timestamps.
- [x] Create a `space_items` junction table linking Space IDs to existing Collection item IDs.
- [x] Store the timestamp when an item is added to a Space.
- [x] Add a unique constraint on `(space_id, item_id)`.
- [x] Add appropriate indexes for owner lookup, Space item lookup, and sorting.
- [x] Ensure users can access only their own Spaces.
- [x] Validate ownership of both the Space and Collection item before creating an association.
- [x] Implement create, list, get, update, and delete Space endpoints.
- [x] Implement add and remove item association endpoints.
- [x] Implement a Space items endpoint with pagination, search, filters, and sorting.
- [x] Use transactions where needed for association and deletion operations.
- [x] Follow the existing Contexo schema, naming, authentication, and authorization conventions.

### Suggested API surface

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/spaces` | Create a Space |
| `GET` | `/spaces` | List the current user's Spaces |
| `GET` | `/spaces/{space_id}` | Get Space details |
| `PATCH` | `/spaces/{space_id}` | Rename or update description |
| `DELETE` | `/spaces/{space_id}` | Delete Space and its associations |
| `GET` | `/spaces/{space_id}/items` | List items in a Space |
| `POST` | `/spaces/{space_id}/items` | Add item(s) to a Space |
| `DELETE` | `/spaces/{space_id}/items/{item_id}` | Remove an item from a Space |

The exact routes and payloads should follow the existing API conventions. Consider supporting batch item association in the `POST` endpoint.

## 8. Testing and security

- [ ] Test Space creation, listing, editing, and deletion.
- [x] Test adding one item to multiple Spaces.
- [x] Test duplicate association prevention.
- [x] Test removing an item without deleting it from Collection.
- [x] Test deleting a Space without deleting its Collection items.
- [x] Test that associations with other Spaces remain intact.
- [ ] Test cross-user access prevention for Spaces and items.
- [ ] Test that a user cannot associate another user's Collection item.
- [ ] Test that Space search returns only items in that Space.
- [ ] Test filters, sorting, pagination, and empty states.
- [ ] Test context-menu interactions for supported Collection item types.
- [ ] Test Grid and List views.
- [ ] Test responsive layout.
- [ ] Ensure errors and logs do not expose secrets or sensitive content.
- [x] Update project documentation and relevant development instructions.

## 9. Explicitly out of scope for this version

- [ ] AI-generated Spaces or automatic Space creation.
- [ ] AI-powered automatic assignment or Space suggestions.
- [ ] Nested folders or subfolders inside Spaces.
- [ ] Separate file storage or duplicate content records for Spaces.
- [ ] Browser-extension save-directly-to-Space workflow.
- [ ] Space sharing and collaboration.
- [ ] MCP context retrieval and agent integrations.
- [ ] Space templates.
- [ ] Space-specific permissions beyond the owner's access control.

## 10. Recommended implementation order

1. Database schema, relationships, authorization, and backend endpoints.
2. Spaces navigation, listing, creation, editing, and deletion.
3. Collection context menu: **right-click → Add to Space**.
4. Space item removal and association-safety behaviour.
5. Space content page with mixed items, Grid/List views, and empty state.
6. Space-scoped search, filters, sorting, and pagination.
7. Security, regression tests, responsive checks, and documentation.

## Implementation notes

- Treat `spaces` as user-owned metadata and `space_items` as a many-to-many association.
- Do not copy files, extracted text, or item records when adding an item to a Space.
- Use the existing Collection item model and rendering components wherever possible.
- Removing an item from a Space must not remove it from Collection or any other Space.
- Deleting a Space must cascade only to its `space_items` associations, never to Collection items.
- Enforce ownership in backend queries and authorization checks; foreign keys alone do not provide user-level access control.
- Adapt table names, user references, and endpoint conventions to the actual existing Contexo codebase before implementation.
