# TODO: Document Extraction, Text Parsing & OCR Pipeline

## Objective

Implement a robust document and image extraction pipeline in Contexo that extracts meaningful content from all file formats currently supported by the application and converts it into a consistent, structured representation. The goal is to make uploaded documents, PDFs, and images searchable and useful as context within Spaces.

## 1. [x] Inspect the Existing Implementation

Before making changes:

- Inspect the existing Collection and Spaces architecture.
- Identify all currently supported upload formats, MIME types, and file extensions.
- Inspect how files are uploaded, stored, referenced, and associated with Spaces.
- Identify existing extraction utilities or dependencies.
- Reuse the existing storage and database architecture wherever possible.

**Important:** Do not remove existing formats or change the existing Collection upload and saving workflows.

## 2. [x] Supported File Extraction

Implement extraction for every file format currently supported by Contexo. Evaluate and support the following wherever applicable:

- **PDF:** Text, page numbers, headings, paragraphs, tables, and document metadata.
- **DOC/DOCX:** Paragraphs, headings, tables, lists, and document metadata.
- **TXT/MD:** Text while preserving meaningful structure, headings, and formatting.
- **Images:** OCR for PNG, JPG, JPEG, WEBP, and other currently supported image formats.
- **CSV/XLSX:** Tabular data, sheet names, column headers, and rows if currently supported.
- **PPT/PPTX:** Slide titles, text, tables, and slide numbers if currently supported.

Do not assume every format is already supported. Verify existing upload capabilities and extend them without breaking backward compatibility.

Legacy binary Office (`.doc`, `.xls`, `.ppt`) uses OLE text recovery; representative fixtures are still needed to validate table and layout fidelity.

## 3. [x] Structured Content Extraction

Do not store extracted content as one large plain-text string. Convert each document into a normalized structured representation.

Preserve, where available:

- Document title and filename.
- File type and MIME type.
- Author and creation date.
- Page numbers or slide numbers.
- Headings and subheadings.
- Paragraphs and text blocks.
- Lists and bullet points.
- Tables with rows and columns.
- Extracted image text.
- Source references identifying the original page, slide, or image.
- Extraction status and timestamps.

Use a consistent schema across formats while retaining format-specific metadata.

Example conceptual structure (adapt it to the existing database and application architecture):

```json
{
  "document": {
    "title": "Research Report",
    "filename": "research-report.pdf",
    "format": "pdf",
    "metadata": {
      "author": null,
      "created_at": null
    }
  },
  "content": [
    {
      "type": "heading",
      "text": "Introduction",
      "page": 1
    },
    {
      "type": "paragraph",
      "text": "Extracted document content...",
      "page": 1
    },
    {
      "type": "table",
      "page": 2,
      "headers": ["Metric", "Value"],
      "rows": [["Revenue", "100"]]
    }
  ],
  "extraction": {
    "status": "completed",
    "pages_processed": 2
  }
}
```

## 4. [x] OCR and Image Text Extraction

Implement OCR for uploaded images and image-based PDFs.

- Detect whether a PDF contains selectable text or scanned pages.
- Extract embedded text directly wherever possible.
- Use OCR for scanned pages and image-based content.
- Extract text from standalone uploaded images.
- Preserve page or image references for extracted text.
- Handle multiple images and pages.
- Support mixed PDFs containing both selectable text and scanned pages.
- Avoid running OCR unnecessarily when usable text is already available.

Evaluate suitable OCR libraries or services based on accuracy, cost, processing speed, and ease of integration. Keep provider credentials server-side if an external service is used.

## 5. [x] Space-Triggered Processing

Follow the existing Space-triggered processing architecture:

- Trigger deep document extraction when an item is added to a Space.
- Do not trigger expensive extraction during the normal Collection save workflow.
- Reuse extracted results if the same item is added to multiple Spaces.
- Removing an item from a Space must not delete its extracted content.
- Re-adding an item should reuse existing results unless refreshed.
- Support manual reprocessing.
- Preserve the original uploaded file regardless of extraction success.

## 6. [x] Processing Pipeline & Progress

Integrate document extraction into the existing Space-level pipeline progress indicator.

Display meaningful stages, for example:

`Queued → Downloading File → Detecting Format → Extracting Text → Running OCR (if needed) → Structuring Content → Completed`

Show:

- Current processing stage.
- Pages, slides, or images processed against the total where measurable.
- Overall progress.
- Processing status: Queued, In Progress, Completed, Partially Completed, or Failed.
- Errors and retry options.

Update progress automatically without requiring a page refresh.

## 7. [x] Reliability & Performance

- Run large document extraction jobs asynchronously.
- Avoid blocking the main application or upload workflow.
- Handle large PDFs and documents without loading entire files into memory unnecessarily.
- Implement retries for transient failures.
- Handle password-protected, corrupted, empty, and unsupported files gracefully.
- Avoid duplicate extraction jobs.
- Track extraction duration, failures, and external provider costs where applicable.
- Make extraction idempotent so retries do not create duplicate results.

## 8. [x] Database & Storage

Inspect the existing Neon PostgreSQL schema before introducing new tables or columns.

Design a suitable structure for:

- Extraction jobs and statuses.
- Extracted document metadata.
- Normalized structured content.
- Page/slide-level content references.
- OCR output.
- Processing timestamps and errors.

Keep original files in the existing storage system. Store extracted content separately and associate it with the original Collection item. Avoid duplicating document content for every Space association.

## 9. Testing & Validation

Validated locally:

- [x] Text, scanned, and mixed PDFs; DOCX; TXT/Markdown; HTML/RTF; CSV; XLSX; PPTX; ODT/ODS/ODP; EPUB; PNG OCR.

Still needs representative fixtures:

- [ ] Legacy DOC/XLS/PPT, multi-region images, large documents, corrupted files, and transient storage retry behavior.

Verify that extracted text is accurate, page references are preserved, structured output is consistent, and retries work correctly.

## Important Constraints

1. Do not break or modify existing Collection functionality.
2. Do not duplicate extraction when an item belongs to multiple Spaces.
3. Do not delete original files after extraction.
4. Do not assume a particular OCR provider or library without evaluating the existing stack.
5. Do not introduce unnecessary infrastructure.
6. Keep the extraction architecture modular so additional file formats and OCR providers can be added later.

**Expected outcome:** Every supported document and image added to a Space should be processed into a consistent, structured representation, with text extraction, OCR where necessary, and visible processing progress.

## Architectural Recommendation

Keep the original uploaded file and its extracted structured content separate. This lets Contexo reprocess a document with a better extraction engine later without requiring the user to upload it again.
