# Contexo --- Upload Functionality TODO

**Goal:** Implement working file uploads in Contexo for common document
formats and organize uploaded files into format-specific folders under
the existing **Other formats** category.

**Scope boundary:** This task is only for selecting, uploading, storing,
and displaying files in Contexo. OCR, text extraction, parsing,
chunking, embeddings, full-text indexing, and the broader ingestion
pipeline are separate tasks and must not be implemented as part of this
TODO.

## 1. Category and navigation

-   [x] Rename the existing top-level **PDFs** category to **Other
    formats** everywhere it appears in the dashboard.
-   [x] Update its description to: **"PDFs, documents, text files,
    spreadsheets, presentations, and other supported file formats."**
-   [x] Preserve the existing category card design and navigation.
-   [x] When the user opens **Other formats**, show these system-managed
    format folders:
    -   [x] **PDFs**
    -   [x] **Documents**
    -   [x] **Text files**
    -   [x] **Spreadsheets**
    -   [x] **Presentations**
    -   [x] **Other**
-   [x] Show the number of uploaded items in each format folder.
-   [x] Show an empty state and an upload action when a format folder
    has no files.
-   [x] Keep system format folders non-renamable and non-deletable by
    users.
-   [x] Preserve existing PDF items and their IDs; show them under
    **Other formats → PDFs** without duplicating the underlying records
    or breaking existing references.
-   [x] Do not move or alter unrelated user-created folders or
    Collection items.

## 2. Supported formats

Implement a clear initial allowlist:

  Format folder   Extensions
  --------------- ---------------------------------
  PDFs            `.pdf`
  Documents       `.doc`, `.docx`, `.odt`
  Text files      `.txt`, `.md`, `.rtf`
  Spreadsheets    `.xls`, `.xlsx`, `.csv`, `.ods`
  Presentations   `.ppt`, `.pptx`, `.odp`
  Other           `.epub`, `.html`, `.htm`

-   [x] Confirm the initial allowlist and display supported formats in
    the upload UI.
-   [x] Detect the file format on the backend; do not rely only on the
    filename extension or browser-provided MIME type.
-   [x] Reject unsupported file types with a clear, basic error message.
-   [x] Set a reasonable maximum file size for the first release and
    enforce it on the backend.
-   [x] Do not support archives, executables, or arbitrary binary
    formats in this first upload task.

## 3. Upload experience

-   [x] Add an **Upload files** action inside **Other formats**.
-   [x] Add an **Upload files** action inside each format folder.
-   [x] Allow the user to select one or multiple files from their
    device.
-   [x] Support drag-and-drop if it fits the existing dashboard upload
    interaction.
-   [x] When uploading from **Other formats**, automatically place each
    file into its matching format folder based on backend-validated
    type.
-   [x] When uploading from a specific format folder, validate that the
    selected files belong to that format; show a clear message if they
    do not.
-   [x] Upload the selected files and show a simple success or failure
    result.
-   [x] Keep the interaction consistent with the existing Contexo
    dashboard.


## 3. Image uploads

- [x] Add an **Upload images** action inside the existing **Images** category.
- [x] Allow users to select one or multiple images from their device.
- [x] Support drag-and-drop if it fits the existing dashboard upload interaction.
- [x] Support common image formats: `.jpg`, `.jpeg`, `.png`, `.webp`, and `.gif`.
- [x] Support `.svg` only if the existing image display and storage flow can handle it safely; otherwise reject it with a clear message for the first release.
- [x] Validate the detected image type on the backend; do not rely only on the filename extension or browser-provided MIME type.
- [x] Set and enforce a reasonable maximum image file size.
- [x] Store uploaded image files in the existing private object-storage bucket.
- [x] Save the basic metadata needed to display and manage each image: owner, item ID, original filename, detected MIME type, file size, storage key, and upload timestamp.
- [x] Add uploaded images to the existing **Images** category, not **Other formats**.
- [x] Display uploaded images using the existing Images category layout and thumbnail/card treatment.
- [x] Allow users to open or download the original image through the existing authorized Contexo flow.
- [x] Ensure uploaded images appear in **Recents** because the user explicitly uploaded them.
- [x] Preserve existing image items and avoid creating duplicate Collection records.
- [x] Reject unsupported image formats with a clear message.
- [x] Do not implement image OCR, image understanding, image captioning, resizing pipelines, or other image processing as part of this upload task.

## 4. Backend upload and storage

- [x] Use the same authenticated upload and private-storage approach for both **Other formats** files and **Images** uploads.

-   [x] Review and reuse the existing Phase 1 upload implementation, API
    endpoints, database models, and storage helpers wherever possible.
-   [x] Implement or update the FastAPI upload endpoint to accept the
    supported file types.
-   [x] Store uploaded file bytes in the existing private object-storage
    bucket.
-   [x] Store the basic file metadata required to display and manage
    each uploaded item: owner, item ID, original filename, detected file
    type, file size, storage key, and upload timestamp.
-   [x] Reuse the existing Collection item and folder relationships; do
    not create duplicate item records just to represent format folders.
-   [x] Automatically associate each uploaded item with the matching
    system format folder.
-   [x] Keep storage credentials and privileged storage operations on
    the backend.
-   [x] Ensure uploaded files are not made publicly accessible by
    default.
-   [x] Use the existing authenticated Contexo upload flow and ownership
    model; do not build a new authentication or authorization system for
    this task.

## 5. Display and basic file actions

-   [x] Display uploaded files in the appropriate format folder using
    the existing Grid/List views.
-   [x] Show the filename and useful basic metadata such as file type
    and size.
-   [x] Allow the user to open or download the original uploaded file
    through the existing authorized Contexo flow.
-   [x] Ensure uploaded files appear in **Recents** because the user
    explicitly uploaded them.
-   [x] Ensure each uploaded file is represented once in Collection and
    can continue to use the existing folder-association behavior.
-   [x] Do not implement file-content preview or text extraction in this
    task.

## 6. Basic acceptance checks

-   [x] Upload one PDF and confirm it appears under **Other formats →
    PDFs**.
-   [x] Upload DOC/DOCX/ODT files and confirm they appear under
    **Documents**.
-   [x] Upload TXT/MD/RTF files and confirm they appear under **Text
    files**.
-   [x] Upload XLS/XLSX/CSV/ODS files and confirm they appear under
    **Spreadsheets**.
-   [x] Upload PPT/PPTX/ODP files and confirm they appear under
    **Presentations**.
-   [x] Upload an enabled EPUB/HTML file and confirm it appears under
    **Other**.
-   [ ] Upload multiple supported formats together from **Other
    formats** and confirm each is routed to the correct folder.
-   [x] Confirm an unsupported file type is rejected with a clear
    message.
-   [x] Confirm a file uploaded from a specific format folder cannot be
    silently placed in the wrong folder.
-   [x] Confirm existing PDFs remain visible and are not duplicated
    after the category rename.
-   [x] Confirm uploaded files appear in Recents and can be
    opened/downloaded.

## 7. Documentation

-   [x] Document the **Other formats** category and its system-managed
    format folders.
-   [x] Document the supported file extensions and upload size limit.
-   [x] Document the upload API and storage flow.
-   [x] Update the relevant feature, API, and schema documentation in
    `docs/`.

## Explicitly deferred --- separate future tasks

Do not implement these as part of the current upload task:

-   OCR for scanned PDFs or images.
-   PDF text extraction or document parsing for DOC/DOCX/ODT.
-   TXT/Markdown/RTF content extraction.
-   Spreadsheet or presentation content extraction.
-   HTML sanitization for ingestion or content processing beyond safe
    file storage.
-   Chunking, embeddings, vector search, or PostgreSQL full-text
    indexing.
-   Any other ingestion-pipeline processing.
-   Advanced upload progress, resumable uploads, retry orchestration,
    and duplicate-content detection.
-   Expanded security hardening, security audit, and comprehensive
    automated test suite beyond the existing application's basic
    authenticated/private upload path.

These should be planned and implemented under their own
ingestion-pipeline and hardening tasks.

## Definition of done

A user can select supported files from their device, upload them into
Contexo, and see each file stored in the correct format folder under
**Other formats**. Existing PDFs remain available without duplication.
Users can open or download their uploaded originals. No OCR, extraction,
indexing, embeddings, or other ingestion-pipeline functionality is
included.
