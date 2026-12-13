## Critical Architecture Rule: Space-Triggered Deep Extraction

**Collection functionality must remain exactly as it currently is.** Do not modify its existing saving, uploading, categorization, organization or retrieval workflows.

### Spaces — Deep Processing Using AnyAPI

When a user adds an item to a Space, trigger the extraction pipeline.

Use **GetAnyAPI (https://getanyapi.com/)** as the primary external API provider for social media and website extraction.

Configure the API key using the server-side `ANYAPI_API_KEY` environment variable. Never expose it to the frontend.

Use the appropriate GetAnyAPI endpoints and verify their actual SKUs, input schemas and output schemas before implementation.

The Space-triggered pipeline should support:

- Full webpage extraction using GetAnyAPI.
- Social media profile extraction using GetAnyAPI.
- Latest 20 posts from saved profiles, including captions.
- Post engagement metrics (likes, comments, shares, views, etc.).
- Individual social media post extraction.
- Instagram Reel transcription using an appropriate transcription endpoint/provider.

### Processing Rules

1. Adding an item to multiple Spaces must not trigger duplicate extraction.
2. Reuse previously extracted content across Spaces.
3. Removing an item from a Space must not delete its extracted content.
4. Re-adding an item must reuse existing results unless explicitly refreshed.
5. Failed extraction must support retries.
6. Track GetAnyAPI requests and provider costs.
7. Run expensive operations asynchronously.
8. Preserve the original Collection item regardless of extraction success.
9. Support manual refresh.
10. Do not automatically re-scrape profiles on a recurring schedule.

**Important:** Do not change existing Collection functionality. Integrate GetAnyAPI specifically around Space membership and lifecycle events.
