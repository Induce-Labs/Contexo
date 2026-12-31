# Release: turn on sharing of identical files

No migration, no web change, no new settings.

## What it fixes

The API decided whether an uploaded file could be shared by looking for Tesseract on its own machine. The hosted
API has none, although `extraction-processor` reads the files, so no upload was ever shared. The recipe now
declares `LOCAL_PROCESSING_VERSION` (in `extraction_identity.py`) instead.

`pypdf`, `pdfplumber` and `olefile` are pinned. Tesseract and Poppler come from the processor's system packages
and are not pinned: raise the version when they change.

## Deployment

1. All services build from `main`, so a merge may redeploy each of them. That is fine for this change.
2. Deploy `api`. This turns sharing on.
3. Redeploy `extraction-processor` if the merge did not, so it installs the pinned parsers. Do this before step 4.
4. Upload one new synthetic `.txt` and one `.png` twice each, into two Collections. Each pair should use one
   extraction job and both copies should show text. Delete one copy and check the other still does.

This is the first time the sharing path of migration 083 runs on the hosted app. Release it on its own.

## Behaviour after release

* One job serves every copy, so a failure shows on all of them.
* Existing duplicates are not merged. An older file or image added to a Collection again may be read once more.
* Saved text and web captures are not shared, by design.

## Rollback

Redeploy the previous `api` commit. New uploads stop being shared; copies already shared stay shared.
