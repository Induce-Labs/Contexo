# Notion and Google Drive import optimization

Microsoft OneDrive optimization is deferred.

## Tasks

### 1. Improve import speed

- [ ] Reduce the time spent fetching Notion pages, nested pages, Google Drive files, and their contents.
- [ ] Reuse network and database connections where practical and avoid unnecessary requests.
- [ ] Process independent items concurrently with limits appropriate for each provider.
- [ ] Respect provider rate limits and retry temporary failures safely.
- [ ] Preserve Notion page hierarchy and the contents of imported Drive folders.

### 2. Allow multiple imports

- [ ] Let users start another Notion or Google Drive import while an existing import is running.
- [ ] Show each import separately, including its progress and outcome.
- [ ] Prevent overlapping imports and retries from creating duplicates.

### 3. Run imports in the background

- [ ] Move import execution and progress tracking to persistent server-side jobs.
- [ ] Allow users to switch tabs, navigate within the app, or refresh without interrupting an import.
- [ ] Resume interrupted jobs after a worker restart and preserve already imported items.
- [ ] Show progress from anywhere in the app, including completed, failed, and skipped items.

### 4. Fix first-load errors

- [ ] Investigate and fix errors that appear when opening a folder or collection for the first time and disappear after refresh.
- [ ] Handle temporary authentication, network, and database failures gracefully.
- [ ] Show a useful retry state when loading fails instead of presenting the collection as empty.

### 5. Check connections quietly

- [ ] Show the last known connection status immediately when returning to Connections.
- [ ] Verify the status in the background without repeatedly showing “Checking…”.
- [ ] Update the display when the actual status changes and make it clear if the latest check failed.
- [ ] Ensure cached status does not cause the app to incorrectly claim that an account is disconnected or allow actions to rely on an unverified connection.

### 6. Cancel imports

- [ ] Provide a cancel action for each active or queued import.
- [ ] Stop processing remaining items after cancellation and show the final status clearly.
- [ ] Keep items already imported and avoid leaving incomplete or duplicate records.

## Verification

- [ ] Compare import times for representative Notion pages and Drive folders before and after optimization.
- [ ] Run multiple imports at once, switch tabs, navigate away, and refresh while they run.
- [ ] Restart the worker during an import and confirm recovery without duplicates.
- [ ] Cancel queued and running imports and confirm already completed items remain available.
- [ ] Open folders and collections repeatedly, including after temporary connection failures.
- [ ] Reopen Connections, disconnect or reconnect an account, and confirm the displayed status follows the actual state.
