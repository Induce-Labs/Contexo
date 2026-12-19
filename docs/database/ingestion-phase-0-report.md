# Ingestion Phase 0 report

**Current status (19 December 2026):** Phase 0 audit exit criteria have been verified on the disposable Neon branch, including pgvector installation, authenticated MCP transport, webpage reuse, failed-refresh retention and restricted sync/import integration. Development rollout remains pending manual acceptance and the documented provenance decisions. The earlier investigation below records what was known at each milestone.

## Inspected

The ingestion TODO, existing audit, Space membership and extraction services, worker and event code, upload and object-storage flow, API authentication/database connection helpers, migrations 032–038, the development migration ledger and extension catalog, and official FastMCP documentation were inspected.

## Verified

- Development's latest recorded migration is 038. Vector 0.8.7 is available but not installed.
- Existing extraction identities, input bindings, jobs, attempts, immutable results, manifests and content versions provide the foundation. Space events are delivered in-process.
- The API uses a verified Neon Auth subject and transaction-local RLS context. The worker role has cross-owner queue access. Its inability to read other owners' data therefore cannot be claimed.
- Provider-fetched content remains unverified. Verified fingerprint and recipe matching govern safe extraction reuse.
- FastMCP HTTP authentication must be configured explicitly. Mounting into FastAPI does not itself secure the endpoint.

## Open and blocked

- No real extraction job was safely executed end to end using restricted worker credentials during this audit. The earlier empty-queue iteration did not validate input access, result persistence or retries.
- The cross-owner worker policy conflicts with the requested isolation check and requires a design decision and verification.
- Pgvector installation, migrations and rollback have not been tested on a disposable development-derived branch. No database changes were made during this audit.
- MCP/Neon Auth token compatibility, same-owner webpage reuse, URL changes and failed-refresh retention require integration tests.
- Complete the live constraint and grant inventory, choose the embedding provider, and validate the proposed tool contracts with the selected FastMCP release.

## Proposed first slice

Reuse existing extraction jobs and results, add owner-scoped versioned parent/child chunk sets and model-specific embeddings, then implement membership-authorized hybrid retrieval and a small FastMCP adapter. The fuller proposed contracts and test plan are in `ingestion-audit.md`.

Before implementation begins, resolve the worker trust boundary and complete the isolated-branch and authentication checks above. Do not treat these proposals as completed functionality.

## Worker trust boundary investigation

**PARTIAL IMPLEMENTATION:** Migration 040 and a legacy claim predicate were added and tested against legacy rows on the disposable branch. A constraint prevents scoped activation, and scoped functions and security tests remain absent. API tests: 131 passed, 2 skipped. Worker security remains unresolved.

**IMPLEMENTATION STARTED:** Additive migration 039 is applied only to disposable branch `codex-scoped-lease-implementation` and its inactive guard was checked. Scoped claim/processing functions, mode fencing and real security tests are absent. The shared worker remains cross-owner and Phase 0 remains incomplete.

**SCOPED LEASE MILESTONE — audit only:** Disposable branch `codex-scoped-lease-milestone` was created from development and deleted after read-only schema and function inspection. Existing UUID lease-token constraints require a staged compatibility design, and PUBLIC execution of eight owner-owned trigger functions remains under review. No new migration, functions or two-owner security tests exist. Worker isolation remains unresolved.

**VERIFIED:** On disposable development-derived branch `codex-dispatch-identity-verification`, separate no-membership dispatcher and processor logins retained distinct session/current identities through concurrent pooled transactions, rollback and reconnect. Both were denied direct tenant/queue reads and saved-item writes and could not assume the shared worker role. Roles were dropped and the branch deleted. **BLOCKED:** Queue claiming, scoped processing and two-owner fixture tests require the not-yet-implemented capability functions. The current extraction worker remains broad and Phase 0 remains incomplete.

**IMPLEMENTED:** Separate extraction credential configuration and fail-closed URL selection are prepared, but unused by the existing worker. **VERIFIED:** 21 focused configuration and regression unit tests passed. **BLOCKED:** Role grants, session identity through pooling and isolated end-to-end worker execution are unverified; the active shared worker remains cross-owner. No migration was created or applied.

**PROPOSED:** Phase 0 worker design decisions are documented in `worker-security-design.md` and the ordered handoff is `phase-1-implementation-plan.md`. Each processor has its own restricted login, identity derives from PostgreSQL `session_user`, assignments use private mTLS, and a separate broker signs only lease-authorized object GETs. Existing sync/import grants remain until separately verified. **BLOCKED:** these controls are not implemented or tested.

### Phase 0 exit checklist

- [x] Architecture direction, role separation, lease lifecycle and initial function contracts documented as proposals.
- [x] Workload separation and ordered implementation handoff documented.
- [x] Verify processor login identity through Neon connection pooling and test mTLS assignment delivery.
- [x] Execute two-owner restricted-role claim, lease and result tests, plus real broker download checks on a disposable development-derived branch.
- [x] Verify provider-fetched webpage reuse and failed refresh behavior, pgvector installation and MCP authentication.
- [x] Confirm sync/import behavior with current grants before extraction role changes.

**Design status:** The initial worker architecture and implementation order are specified. **Verification status:** incomplete. Overall Phase 0 remains NOT COMPLETE; no production security guarantee is asserted.

**PROPOSED:** `worker-security-design.md` recommends separate dispatcher and processor credentials, lease-scoped database functions, authenticated capability delivery and a storage broker. It identifies unresolved transport, processor identity and storage authorization decisions. **BLOCKED:** no restricted-role end-to-end security tests have been run. The security boundary is not implemented.

**VERIFIED:** Live policies grant the existing shared worker cross-owner access to saved items, extraction inputs and queue records. It claims jobs with row locks and a lease, derives owner and binding from database rows, and loads content through worker-role queries and object storage. The worker is trusted across owners today. Cross-owner queue discovery is needed for a shared queue; unrestricted access to unrelated tenant records is not inherently required.

**PROPOSED:** Replace direct tenant-table access with narrowly granted claim and lease-validating job-operation functions, plus scoped object access. Use immutable job-derived ownership, strict function execution grants, lease expiry and fencing. Evaluate separating dispatcher and processor credentials if a shared credential can otherwise obtain or observe capabilities. Audit sync and import workers before changing shared grants.

**BLOCKED:** No restricted-role end-to-end job or two-owner attack tests were run. A disposable branch with restricted credentials, synthetic fixtures and controlled provider/storage responses is required. The security issue remains open and Phase 0 remains **NOT COMPLETE**.

The subsequent Phase 1 disposable-branch work passed two-owner scoped lease checks, including concurrent claims, expiry and retry fencing, and legacy-role RLS exclusion. Migrations 039–047, real broker downloads, independent mTLS worker processes, mixed-mode execution and the scoped browser completion check are recorded in [worker-security-design.md](worker-security-design.md). Later migrations 048–061 and the final real webpage vertical slice verified failed-refresh retention, membership reuse, pgvector indexing, authenticated MCP retrieval and the existing sync/import flows. The Phase 0 audit exit criteria are complete. Provider-input identity and independent broker attestation remain later rollout decisions.
