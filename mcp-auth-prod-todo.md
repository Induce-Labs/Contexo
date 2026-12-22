# Contexo --- Production Hosting, MCP OAuth & External Client Verification TODO

## Objective

Prepare Contexo for a secure, publicly reachable deployment and complete
the external MCP connection experience for ChatGPT and Claude.

This TODO combines: 1. Production-oriented hosting for the Next.js
frontend, FastAPI backend, FastMCP endpoint, and background workers. 2.
Public HTTPS access to the MCP endpoint. 3. OAuth authentication for
external MCP clients without manually supplied Contexo bearer tokens. 4.
Space-specific authorization and revocation. 5. End-to-end testing with
ChatGPT and Claude.

**Execution rule:** Implement and verify on staging using a disposable
Neon branch first. Do not point staging at production data or
credentials. Promote to production only after all staging acceptance
criteria pass.

**Approved execution order:** repository and infrastructure audit;
isolated staging provisioning; public HTTPS MCP hosting; Neon OAuth
discovery, authentication and consent; Contexo Space grants, refresh
and revocation; real ChatGPT and Claude integration tests; security and
regression testing; explicit approval before production deployment.
Complete the audit and obtain the user's approval of the proposed staging
topology before provisioning or modifying any infrastructure.

**Verification tracking:** Record evidence and distinguish planned,
implemented, locally tested, staging verified, and production verified.
Check an acceptance box only when its stated verification has passed.
For all staging work, the only authorized Neon branch is the existing
`codex-scoped-lease-implementation` branch. This applies to provisioning
plans, schema changes, OAuth configuration, and integration testing.

------------------------------------------------------------------------

### Self-hosted Better Auth staging prototype

- [x] Deploy the staging issuer under `contexo-staging.vercel.app/api/auth-prototype`.
  Live discovery and the staging MCP resource advertise that issuer. Both
  published client identities route to the staging sign-in page.
- [x] Verify the Google callback and sign-in from the teammate's affected network.
  The Google callback returns to the staging Vercel host. A fresh Google user
  reached the dashboard and has zero inherited Spaces.
- [x] Verify live ChatGPT consent and empty-Space discovery for a fresh Google
  account. The reported result matches the staging grant and refresh token records.
- [x] Verify the staging save API using a synthetic account. Sign-in and the
  restricted API succeeded, item creation returned 201, and Collection returned
  the saved item. The staging-only browser extension build compiled.
- [x] Verify a new Google account can create its own Space and add items.
  The disposable database shows one new owner, one Space and two saved items.
  The saved text completed extraction and indexing. The scoped worker fence
  now enrolls verified new Google owners.
- [x] Restore the existing MCP inventory and direct source reader to staging.
  API deployment succeeded, 19 focused tests passed, and the restricted
  owner-scoped database query returned two sources with one indexed source
  and one readable text block. The LinkedIn personalized feed URL failed
  provider extraction; it remains a saved, unsearchable source.
- [x] Repeat the inventory and direct source read in ChatGPT and Claude after
  the staging API update. The teammate reported both clients worked with her
  `helloo` Space after redeployment. Staging confirms active grants and valid
  refresh-token records for both clients on that owner. The restricted
  database verification independently confirmed both saved items and the
  readable indexed text. Client replies are user-reported.
- [x] Preserve the approved existing Google user's staging owner ID and its
  four Space associations when seeding the isolated auth schema.
- [x] Complete live Claude sign-in, consent, and Space discovery in Claude.
  The teammate reported successful retrieval and the disposable branch
  contains the corresponding live Claude grant and refresh token.
- [x] Confirm the previously used Google account opens its four Spaces in the
  staging browser. The user reported success; the staging database confirms a
  current migrated-account session and four preserved Space associations.
- [ ] Confirm the migrated account retrieves its original content in both clients.
- [x] Verify a browser extension handoff and save on the teammate's machine.
  The user reported the browser test succeeded.
- [ ] Verify new email/password registration with email verification. The
  prototype currently supports Google for new staging accounts. The user
  confirmed there is no SMTP or transactional email provider configured and
  explicitly deferred new email/password registration until development.
- [x] Retest OAuth refresh, revocation, reconnection and cross-account isolation.
  The user reported these checks passed on the self-hosted staging prototype.
- [ ] Record a signed wrong-issuer negative test specifically against the
  self-hosted issuer.
- [ ] Rehearse development account migration for all existing account types
  and document rollback before replacing the development issuer.

The auth runtime role is restricted to `contexo_auth_prototype` in the disposable
staging branch. The role cannot read application Spaces or managed Auth users.
The staging web and API targets use the prototype.

### Live self-hosted Auth migration

- [x] Audit the production-facing development database and retain the managed
  identity records for rollback.
- [x] Copy all eight existing identities with the same IDs and verify both
  credential hashes match. The database retained 10 application owners,
  nine Spaces and 204 saved items. Seven Spaces belong to the migrated identities.
- [x] Restrict the new runtime role to the auth schema, with no read privileges
  on application Spaces or managed Auth users.
- [x] Verify the new Google callback, OAuth discovery and Ed25519 signing keys
  on the additive live Vercel deployment. Both clients and Claude's alternate
  confidential client redirect to the Vercel-hosted login route.
- [x] Run the live-configuration synthetic OAuth/password rehearsal and
  19 focused API tests, including signed wrong-issuer and wrong-audience rejection.
- [x] Verify live issuer cutover and browser sign-in on `contexo-seven.vercel.app`.
  Vercel was promoted after the API issuer switch. A subsequent API rebuild
  resolved the initial HTTP 401. A synthetic self-hosted credential returned
  HTTP 200 from the live current-user endpoint and zero inherited Spaces.
  The user confirmed Google sign-in, original content and production extension
  sign-in worked with the same account. The synthetic credential was disabled
  and its sessions expired after verification.
- [x] Build the production extension with the verified auth request timeout and
  confirm its manifest and API target use the live deployment.
- [ ] Confirm existing email/password user sign-in in a browser.
- [ ] Verify a new save via the live production extension.
- [ ] Verify live OAuth consent and retrieval in both ChatGPT and Claude.
- [ ] Configure email delivery and enable verified new email/password signup.

------------------------------------------------------------------------

## 1. Existing architecture and audit findings

The existing implementation includes: - Next.js frontend. - FastAPI
backend. - FastMCP integrated with FastAPI. - Streamable HTTP
transport. - MCP endpoint: `/knowledge/mcp`. - Health endpoint:
`/knowledge/health`. - Readiness endpoint: `/knowledge/ready`. - Four
MCP tools: `list_spaces`, `search_space_knowledge`,
`get_evidence_context`, `get_source_details`. - Canonical retrieval
service shared by the app and MCP. - Space-level authorization and owner
isolation. - Static Contexo bearer-token authentication. -
Database-backed MCP token revocation. - Neon PostgreSQL, pgvector, and
Neon Auth / Better Auth.

The audit reported: - Public HTTPS hosting is supported by configuration
but unverified. - OAuth authorization-server functionality is
disabled. - OAuth discovery endpoints are missing. - Interactive OAuth
sign-in and consent are missing. - OAuth refresh is unverified. - Native
ChatGPT and Claude OAuth connections are unverified.

Keep the existing bearer-token flow where needed for compatibility and
controlled testing. Add OAuth without weakening existing authorization.

## 2. Hosting and deployment topology

### Recommended initial hosting

  -----------------------------------------------------------------------
  Component               Suggested hosting       Responsibility
  ----------------------- ----------------------- -----------------------
  Next.js frontend        Vercel                  Web app, sign-in and
                                                  OAuth consent UI

  FastAPI + FastMCP       Railway                 REST API and public MCP
                                                  endpoint

  Dispatcher              Railway worker service  Discover and dispatch
                                                  eligible jobs

  Scoped processors       Separate Railway worker Execute assigned
                          service(s)              extraction jobs

  Storage broker          Separate Railway        Authorize job-bound
                          private service         storage access

  Derivation worker       Separate Railway        Chunk, embed, and
                          worker service          index extracted results

  Legacy worker           Separate worker if      Existing compatible
                          still required          workloads

  Database                Existing Neon           PostgreSQL, pgvector
                          project/branch          and RLS

  Authentication          Existing Neon Auth /    User identity and
                          Better Auth             proposed OAuth provider

  Object storage          Existing configured     Original files and
                          provider                ingestion artifacts
  -----------------------------------------------------------------------

Railway is a suggested option, not a hard requirement. Any host that
supports the required long-running processes, public HTTPS, streaming
HTTP behavior, and worker execution can be used.

Use provider subdomains for initial staging. A custom domain is optional
if the hosting provider supplies a stable public HTTPS URL accepted by
the OAuth clients.

### Staging URL examples

Replace these examples with actual assigned URLs: - Frontend:
`https://<staging-app>.vercel.app` - API and MCP:
`https://<staging-api>.up.railway.app` - MCP endpoint:
`https://<staging-api>.up.railway.app/knowledge/mcp` - Health:
`https://<staging-api>.up.railway.app/knowledge/health` - Readiness:
`https://<staging-api>.up.railway.app/knowledge/ready`

### Read-only audit findings and proposed staging topology

**Verified in the repository:** `Induce-Labs/Contexo` is an npm workspace.
The local `origin/main` reference and audited `HEAD` both resolve to
`3c06429`; use that as the code baseline and pin the approved deploy revision
after the startup changes below. Vercel's proposed app root is `apps/web`,
with repository-root lockfile and workspace access for `packages/contracts`.
Use Next.js framework detection and the existing `next build` workspace
script. Backend service root is `apps/api`; install `requirements.txt`
with Python 3.11 or newer. The repository has no checked-in Railway or
Vercel deployment manifest or container definition.

**Verified account inventory:** Railway MCP lists zero projects in the
connected personal workspace `aiavatar-2's Projects`; no Railway staging
service is available to inspect or reuse there. Vercel MCP shows project
`contexo` in team `aiavatar082-5700`, with ready `main` production
deployments, `contexo-seven.vercel.app`, and no custom environments. A
preview for `codex/ingestion-phase-0-1` failed at `npm run build`; the
underlying cause was not confirmed. Plan a separate Vercel staging project
and a fresh staging build; leave the existing project and domain alone.

**Verified Neon inventory and approved branch constraint:** Reuse only
`codex-scoped-lease-implementation` (`br-royal-king-bijb55ww`, project
`restless-bonus-60434246`), derived from `development`, with all 23
migrations 039–061 present. Do not create or reset a Neon branch. The
existing branch contains inherited application records and connected-account
rows. Before public exposure, require an application-side staging allowlist
of synthetic Neon Auth subjects on the public API and MCP paths, deny real
account identities even if they can sign in at the issuer, and keep automatic
provider imports/sync disabled. Verify that synthetic users cannot read
inherited items or download their objects. Use staging-only storage and
provider credentials and dedicated storage buckets on this branch. Keep
the public deployment closed if these controls cannot be verified.

The exact existing branch Auth URL is
`https://ep-frosty-river-bix72k6g.neonauth.c-5.ap-southeast-1.aws.neon.tech/neondb/auth`.
The live Auth integration is Managed Better Auth. The OAuth Provider plugin
is disabled, CIMD is configured on and DCR is off. Recheck the discovery
issuer and JWKS when the plugin is enabled. Use the existing branch Auth
endpoint consistently in staging rather than copying local auth settings.

**Proposed services, pending topology approval.** Use one instance per
service initially. Only the web and API endpoints receive public HTTPS
domains. Worker commands below run from `apps/api`.

| Service | Host | Entry point and responsibility |
| --- | --- | --- |
| `contexo-staging` web | Dedicated Vercel project | Next.js web, login and consent. Use its assigned stable HTTPS URL for Neon trusted domains. |
| `api` | Dedicated Railway staging project | `uvicorn app.main:app --host 0.0.0.0 --port "$PORT" --workers 1 --no-access-log`. Expose `/knowledge/mcp`. Use `/api/v1/ready` for deploy readiness and probe `/knowledge/health` and `/knowledge/ready` separately. |
| `dispatcher` | Private Railway service | `python -m app.services.scoped_extraction dispatcher`. Use a restricted dispatcher login and one explicitly registered processor target. |
| `extraction-processor` | Private Railway service | `python -m app.services.scoped_extraction processor`. Use a distinct restricted login, the broker URL, AnyAPI credential and OCR dependencies (Tesseract and Poppler). |
| `storage-broker` | Private Railway service | `python -m app.services.scoped_extraction broker`. Use only the broker login and staging storage read credential. Bind this listener to the single processor identity and certificate pin. |
| `derivation-worker` | Private Railway service | `python -m app.services.derivation_worker`. Run continuously without `--once`, with a distinct lease-scoped login and embedding credential. |
| `legacy-worker` | Conditional private Railway service | `python -m app.services.scoped_extraction legacy`. Enable only if approved legacy workload tests require it, after disabling the API-hosted extraction loop. |

**Repository prerequisites before service activation:** FastAPI currently
starts import scanning, sync suggestions and legacy extraction in every
process. Add explicit controls and test API-only startup before launching
independent workers. Retain the direct Neon LISTEN connection for SSE in the
API. Fresh Space jobs currently default to legacy mode; add and test explicit
staging-only scoped routing before enabling dispatcher-only extraction. The
private processor and broker listeners default to loopback, and their
current server class uses IPv4. Verify private address-family support and
bind to the internal network. Issue certificates with the selected private
DNS names and retain mutual TLS and identity pinning. Scale beyond one
processor only after verifying target registration and broker isolation.
Provisioning, build, private networking, public HTTPS, OAuth flows and
deployed duplicate-loop prevention are pending. No infrastructure changes
were made during the audit.

### Railway deployment through Railway MCP (Codex)

Use the Railway MCP connection in Codex as the primary interface for provisioning,
configuring, deploying, and inspecting Contexo's Railway backend services. This is
separate from Contexo's customer-facing MCP server.

- [x] Inspect the connected Railway account, workspaces, projects, and services before making changes.
- [x] Create or select a dedicated Contexo staging project/environment; reuse existing staging resources where appropriate.
- [ ] Connect the intended GitHub repository and deployment branch.
- [x] Create/configure the FastAPI API service using repository-verified root directory, build command, start command, port, and health-check path.
- [x] Verify the actual dispatcher, scoped extraction processor, storage broker, derivation worker, and legacy worker entry points; create/configure separate private services according to the approved topology. Include the legacy worker only if required.
- [x] Configure service-specific environment variables and secrets through Railway MCP, using staging-only credentials and a disposable Neon branch.
- [x] Expose only the API/MCP service publicly; keep workers and internal services private unless a verified requirement says otherwise.
- [ ] Deploy the staging services through Railway MCP.
- [x] Inspect deployment status, build/runtime logs, health checks, and service metrics through Railway MCP.
- [ ] Resolve deployment failures and redeploy through Railway MCP.
- [x] Verify API health/readiness, public HTTPS MCP endpoint, and worker operation against staging resources.
- [x] Record project, environment, service names, deployment commands, URLs, and health checks without recording secret values.
- [ ] Before each consequential action, identify the exact project, environment, service, and intended change. Never target production without explicit approval.
- [ ] Do not create duplicate services if suitable staging services already exist.

### Hosting tasks

-   [x] Review deployment requirements, process entry points, ports,
    health checks, and environment variables.
-   [x] Audit FastAPI lifespan/startup handlers and every worker entry
    point. Verify how API-hosted background loops are disabled or separated
    when independent services run, and test that deployment does not
    duplicate worker execution.
-   [x] Present the audited staging topology, service entry points,
    network exposure, and isolation plan to the user; obtain explicit
    approval before any infrastructure provisioning or modification.
-   [x] Confirm which services must run continuously and which can be
    scheduled or scaled independently.
-   [x] Create a Vercel staging project for Next.js. Verified in the signed-in dashboard.
-   [x] Create a Railway staging project for FastAPI.
-   [x] Create separate private Railway service shells for dispatcher, scoped
    extraction processor, storage broker, and derivation worker. No legacy
    service was provisioned. Configuration and deployment are tracked separately.
-   [x] Configure FastAPI to bind to the hosting provider's assigned
    port and public interface.
-   [x] Configure the proxy to preserve the MCP path, Host header,
    authorization headers, and streaming behavior.
-   [x] Confirm Streamable HTTP works through the public proxy.
-   [x] Configure health and readiness checks.
-   [ ] Configure logs without recording tokens, secrets, authorization
    headers, or sensitive retrieved content.
-   [ ] Configure restart behavior and conservative worker concurrency.
-   [ ] Confirm persistent local disk is not assumed for data that
    belongs in Neon or object storage.
-   [ ] Confirm worker runtime limits support the existing ingestion
    workloads.
-   [x] Document service names, commands, ports, health checks, and
    deployment URLs.

### Database and environment isolation

-   [x] Select the existing disposable Neon branch derived from the intended
    development baseline. Do not create a new Neon branch.
-   [x] Use the branch's restricted API database credential for FastAPI.
-   [x] Use restricted dispatcher and processor credentials for their
    respective services.
-   [ ] Never use Neon owner/admin credentials as application or worker
    credentials.
-   [x] Keep RLS enabled.
-   [ ] Configure frontend and backend to use the same intended staging
    Neon Auth issuer/project.
-   [ ] Resolve any mismatch between local auth configuration and the
    disposable branch.
-   [x] Configure staging-only object-storage credentials.
-   [x] Configure extraction and embedding provider credentials in the
    hosting secret manager.
-   [ ] Ensure no staging service can connect to production.
-   [ ] Keep staging tokens, signing keys, cookies, and credentials
    separate from production.

## 3. Public MCP endpoint verification

- [x] Backfilled indexing for the explicitly approved existing staging account.
  The account retains 119 Collection items and three Spaces containing 17
  distinct items. Sixteen completed indexing, including legacy social
  snapshots via migration 066 on disposable Neon. One image has no readable
  OCR or alternate text. A temporary read-only MCP credential listed all
  three Spaces and retrieved cited evidence from each, then was revoked.
- [x] Verify retrieval from the existing account in ChatGPT after the user
  completes Google sign-in and approves the account's MCP grant.
  The tester's ChatGPT transcript showed three owned Spaces searched and
  cited evidence from two Spaces, corroborating the existing-account flow.

- [x] Deployed all-owned-Space OAuth consent from `f22a05d` on staging.
  Migration 065 was applied on the existing disposable Neon branch, with
  existing grants retaining their selected Spaces. Railway API deployment
  `292379ac-7294-4208-8bc5-f96489da9b4d` reached SUCCESS and Vercel deployment
  `dpl_7DGSrsLoqSD4GcLpj7ZFNB5ENvjd` reached READY on the staging domain.
  The deployed consent bundle offers a single read-access approval. API
  and MCP readiness returned 200, and unauthenticated grant access returned 401.
- [x] A rollback-only test against disposable Neon used the restricted
  staging API role and two synthetic owners. It verified that all-Space
  grants include later-created Spaces, exclude the other owner's Spaces,
  and stop resolving after revocation.
- [x] Verify all-owned-Space access through the staging clients. The tester
  reported Claude working with the all-Space grant. ChatGPT kept its
  one-Space grant on reconnect, so staging web commit `3798013` added a
  ChatGPT-only approval action on Connected MCP clients. After the tester
  approved it, ChatGPT listed both owned Spaces. A read-only check on
  disposable Neon confirmed active all-Space grants for both clients and
  two visible owned Spaces for each. Earlier per-Space tests below apply
  to the previous consent flow.

- [x] Approved staging HTTPS ingress on Railway API only. Public URL:
  `https://api-staging-248f20d0.up.railway.app/knowledge/mcp`.
  The API and MCP health and readiness endpoints returned 200 over trusted
  HTTPS. Unauthenticated REST and MCP requests returned 401, and import,
  provider connection and documentation endpoints returned 404. A synthetic
  signed Neon session and temporary Contexo bearer verified MCP initialization,
  discovery of four tools, authorized Space listing and unexpected-origin
  rejection over the public proxy. The temporary token was revoked.
- OAuth implementation on Git branch `codex/ingestion-phase-0-1`, commit
  `6f75f7c`, adds migration 064 for durable
  owner/client-specific Space grants, an OAuth JWT verifier, protected-resource
  metadata, and frontend login, consent and grant-management pages. The
  Railway API deployment `be797e1c-307d-4de8-a828-6fca865ca383` reached
  `SUCCESS` with the new code. The disposable branch OAuth provider was
  enabled, and `MCP_OAUTH_ENABLED=true` was deployed on staging API only
  (deployment `062d0481-ec56-454d-b3d1-8ffdb4686461`, `SUCCESS`).
  Local TypeScript
  compilation and the FastMCP discovery challenge passed.
- [x] Applied migration 064 on the existing disposable branch only. The
  restricted-role, rollback-only test verified owner-scoped grant creation,
  cross-owner read/approval/revocation rejection, and owner revocation.
  Seven MCP unit tests passed, including synthetic signed JWT tests for wrong
  issuer/audience, missing or conflicting client identity, expiry, subject
  allowlist, and immediate denial when the grant resolver returns no Spaces.
  This does not yet verify the live Neon OAuth token contract.
- Vercel connector project access still returns 404. The current staging
  frontend returned 404 for the three new OAuth pages. The user must deploy
  the above Git revision to the dedicated Vercel staging project and set
  `NEXT_PUBLIC_API_BASE_URL=https://api-staging-248f20d0.up.railway.app/api/v1`.
  The first Preview build failed because the Auth environment variables were
  assigned only to the Vercel project's Production environment. Browser
  consent remains pending. Production infrastructure remains untouched.
- [x] Live Neon OAuth provider metadata confirmed exact branch issuer,
  public JWKS, S256 PKCE, CIMD enabled, and dynamic registration disabled.
  The four supported identity scopes are `openid`, `profile`, `email`, and
  `offline_access`. A temporary public client and synthetic owner completed
  a real authorization and signed consent request with PKCE. The issued JWT
  included `sub`, matching `client_id` and `azp`, `exp`, `iss`, `sid`, `jti`,
  `scope`, and an audience array containing both the exact staging MCP
  resource and issuer's userinfo endpoint. A refresh token was issued.
- [x] Public staging protected-resource metadata and 401 challenge advertise
  the exact MCP resource and issuer. The real OAuth access token discovered
  four tools and listed only the approved Space. An unapproved Space request
  failed. Refresh via a separate cookie-free token request succeeded and
  retained the subject, issuer, client identity and resource. Removing a Space
  from the grant denied it immediately to both original and refreshed tokens,
  and revoking the grant caused both tokens to receive HTTP 401. The provider
  rejected an invalid refresh token. Browser consent and external client
  verification remain open.
- [x] After explicit approval, the staging API referenced the staging
  derivation worker's OpenRouter key. A hosted OAuth test exercised all four
  MCP tools, including exact, hybrid semantic and multi-source search,
  evidence expansion, and source citations using two synthetic saved items.
- [x] The dedicated Vercel staging domain now serves the MCP sign-in, consent
  and grant-management pages. The sign-in and consent pages prevent framing.
  ChatGPT discovered the correct issuer, authorization and token endpoints,
  and selected CIMD. The browser reached Contexo's OAuth sign-in page, but
  the test account's initial password submission was rejected.
- [x] Reproduced the staging browser sign-in endpoint with a fresh request
  using ChatGPT's published CIMD and a synthetic credential account. Authorization
  redirected to Contexo sign-in, and the Next.js Auth proxy returned HTTP 200
  with the consent redirect after a valid signed request. This verifies the
  provider handoff through sign-in.
- [x] The staging ChatGPT plugin completed OAuth consent after the callback
  fix in `b4c7698`. In a real ChatGPT conversation, the plugin returned the
  expected synthetic codeword from MCP Test Space, cited the sample source,
  and included an evidence ID. The follow-up listed only MCP Test Space and
  returned no content from Unapproved Test Space.
- [x] The live issuer rejected an invalid PKCE verifier and a replayed
  authorization code. The correct verifier completed the exchange.
- [x] Full API regression against the disposable Neon branch passed 194 tests.

### Staging provisioning and local verification evidence

- [x] Topology approved by the user subject to synthetic-only access,
  scoped job routing and private worker mTLS. The public endpoint remains
  gated separately.
- [x] Railway MCP created `contexo-staging` in the approved workspace,
  with environment `staging` and five empty service shells. Environment
  inspection returned no source or deployment for any service. No public
  domain, credentials, source connection, or legacy worker was added.
- [x] Verified the dedicated Vercel project `contexo-staging` in the signed-in
  dashboard under `aiavatar082-5700`, ID `prj_2MFYeYtrTlTajXGbi3IbGpeEspGk`.
  Its first deployment built `Induce-Labs/Contexo` from `main` with root
  `apps/web`. The build failed while collecting `/api/auth/[...path]` because
  `NEON_AUTH_BASE_URL` was missing. After the user configured Auth variables,
  the `main` redeployment reached Ready at `https://contexo-staging.vercel.app`.
- [x] Verified the Vercel sign-in page, synthetic email login and authenticated
  browser session endpoint. The Google flow reached `accounts.google.com` with
  the disposable Neon branch's exact callback and no redirect mismatch. Google
  account consent and post-consent session verification remain open.
- [ ] Obtain Vercel MCP access to this project. The connector returned HTTP
  404 for the dashboard-verified project ID and HTTP 403 for its deployments
  after the user approved the team consent link. Staging needs a reviewed
  code revision, the disposable-branch `NEON_AUTH_BASE_URL`, a new
  `NEON_AUTH_COOKIE_SECRET` of at least 32 characters, and the staging
  `NEXT_PUBLIC_API_BASE_URL` once the API exposure gates pass.
- [x] Staged the `/apps/api` root directory and individual startup commands
  for all five Railway services. The API patch also sets `/api/v1/ready` as
  the readiness path and stages `ENVIRONMENT=staging`, `RLS_ENABLED=true`,
  and `DEBUG=false`. Railway confirmed 14 pending changes, no service sources
  or deployments, and no API service domain, custom domain, or TCP proxy.
- [x] Deployed the API privately from a clean local source bundle, with the
  disposable branch issuer and restricted API login, synthetic subject allowlist,
  and MCP enabled. Railway deployment `390ef694-99e7-429f-a6dc-fca3123d5afd`
  reached `SUCCESS` with the database readiness check. Railway reported no
  public service domain, custom domain, or TCP proxy.
- [x] Provisioned and connected to individual restricted dispatcher, extraction
  processor, broker, and derivation logins on the disposable branch. Verified the
  logins lack direct saved-item reads. Applied their Railway database variables.
- [x] Railway SSH tests over the private API passed readiness, synthetic Neon
  JWT authentication, disabled import/sync routes, cross-owner isolation,
  inherited REST file URL and retrieval denial, and inherited MCP tool denial.
  Unauthenticated MCP access was rejected and a scoped token listed four tools.
- [x] The dispatcher, processor, and storage broker deployed successfully
  without public ingress. The real Space flow created one synthetic scoped
  extraction, which completed on its first attempt and returned extracted text.
  The processor reached the private broker over mutual TLS. The broker rejected
  a missing client certificate and an invalid assignment.
- [x] Provisioned private bucket `contexo-railway-staging` on the disposable
  branch with a read-only broker credential. The test uploaded a synthetic
  fixture through a signed URL, downloaded it using that credential, checked its
  byte count and SHA-256, and confirmed the credential could not write.
- [x] Implemented API-only staging startup and staging-only provider route
  exclusion. The local isolated ASGI test confirms legacy extraction, import
  scanning and sync suggestions never start. Provider endpoints tested
  returned 404. No public deployment was used for the check.
- [x] Applied additive migration `062_staging_scoped_job_routing` only to
  `codex-scoped-lease-implementation`. Restricted-role integration verified
  Collection creates no jobs until Space membership, initial and revised
  content route to scoped mode, and repeated membership/refresh does not
  create an additional active job. Staging fails startup without this trigger.
- [x] Local ASGI plus restricted disposable Neon test denied a non-allowlisted
  subject and an allowlisted owner predating the cutoff. A synthetic subject
  could not read an inherited item, obtain its file URL, or use its Space in
  REST retrieval. With a real scoped MCP bearer for a synthetic Space,
  search, evidence expansion, and source-detail calls denied inherited data.
  The test used simulated Neon JWT identities and real database permissions;
  real hosted Neon OAuth remains unverified.
- [x] Full disposable-branch API regression after applying migration 062
  passed 193 tests.
- [x] Restricted-login lease regression passed on the existing disposable
  branch, including cross-owner and cross-processor denial, concurrent claim
  fencing, expiry and reclaim, retry, stale completion rejection, and legacy
  queue exclusion. This does not verify the Railway worker deployment.
- [x] Applied migration `063_staging_worker_queue_isolation` only to the
  disposable Neon branch. Temporary restricted logins with the staging worker
  marker confirmed both queues deny all work with an empty owner allowlist.
  The dispatcher claimed an enrolled owner's fixture, the extraction processor
  lost read and write access after owner removal, and derivation excluded the
  unenrolled owner's pending result and denied access after revocation. The
  broker resolved an enrolled owner's synthetic manifest and was denied after
  revocation of that owner. This exercised the database broker lookup. Live
  staging object access remains open. The test removed its owner enrollments
  and temporary logins.
- [x] Full API regression with the disposable Neon integration tests enabled
  passed all 193 tests after the migration 063 policy correction and again
  after adding the worker PEM loading path.
- [x] Railway applied `OPENROUTER_API_KEY` to `derivation-worker` and
  `ANYAPI_API_KEY` to `extraction-processor`. The derivation worker reached
  `SUCCESS` on private Railway deployment `5c2379e9-43fd-452b-80e6-3db649262106`.
- [x] Verified real hosted AnyAPI URL extraction and OpenRouter indexing of the
  URL and a saved-text item. The private Space endpoint showed both completed
  and returned their extracted content. The two results each produced one
  persisted `openai/text-embedding-3-small` embedding with 1536 dimensions.
  The URL result retained `provider_unverified`, with matching AnyAPI output
  SHA-256. AnyAPI fetched the URL independently.
- [x] Verified private hosted document extraction and retry. A missing Neon
  object produced no result and retried successfully after the synthetic object
  became available. The second attempt persisted one result with the expected
  SHA-256. A deliberately incorrect object checksum was rejected with no result.
- [x] Verified hosted worker recovery and stale completion rejection. A temporary
  process inside the Railway processor container read a real leased input and
  was terminated. The test advanced only that synthetic lease's expiry. The live
  dispatcher reclaimed it, the hosted processor finalized exactly one result on
  attempt two, and two stale completion requests were denied. The original
  attempt was recorded as abandoned with `lease_expired`.
- [x] After these tests, all five staging Railway services reported `SUCCESS`
  with no public service domains, custom domains, or TCP proxies. Provider
  imports and sync remain disabled. External MCP OAuth acceptance and public
  ingress remain tracked separately.

Railway project `a9edd29b-5b9f-48fa-aa2b-0053cfbd1718`, staging environment
`8fbea322-5886-42ce-a9b3-c904f8aa9078`.

| Railway service | Service ID |
| --- | --- |
| `api` | `8df8e2ac-4c33-4b20-bb78-4cec043c6349` |
| `dispatcher` | `e0abb8c1-41ff-4c31-92a1-6b40761aa15e` |
| `extraction-processor` | `dccb928b-0009-4f87-bff9-b0075cfb7417` |
| `storage-broker` | `f68a450a-1a1f-4295-b904-2e72e211fc2f` |
| `derivation-worker` | `ad0ab3ef-f069-475d-9598-c9fa0fa73c2a` |

### Final staging recheck

- The five Railway services reported `SUCCESS`, one replica each in AMS,
  and no pending changes. Only the API had a public domain. Its start command
  binds to Railway's assigned `PORT`; deploy readiness uses `/api/v1/ready`.
  The four private service commands use the entry points in the topology
  table above. Hosted worker reliability evidence remains in this section.
- Public API/MCP health and readiness returned HTTP 200. The scheduler/import
  probes returned 404. Public MCP requests with absent or malformed credentials
  returned 401 with the exact protected-resource metadata URL. The proxy
  rejected an unknown Host with 404 and MCP rejected an unexpected Origin
  with 403. REST preflight allowed the staging web origin and denied an
  unknown origin without an allow-origin header.
- From outside Railway, MCP discovery resolved the exact disposable Neon
  issuer `https://ep-frosty-river-bix72k6g.neonauth.c-5.ap-southeast-1.aws.neon.tech/neondb/auth`.
  The issuer's discovery document published matching authorize, token and
  JWKS URLs and S256 PKCE. MCP protected-resource metadata is at
  `https://api-staging-248f20d0.up.railway.app/.well-known/oauth-protected-resource/knowledge/mcp`.
- Full local API regression: **201 passed, 11 skipped**. A separate local JWT
  check passed eight denial cases and valid-token acceptance, including
  wrong issuer using the same signing key, wrong audience, expiry, future
  not-before, wrong signing key, conflicting client identity, disallowed
  subject and a missing active grant. This does not mint a token on any
  other Neon branch.
- A one-hour staging API sample covered 150 runtime and 27 build log lines.
  It contained no JWT, Contexo bearer or OpenRouter key pattern matches.
  Peak API memory in that window was approximately 205 MiB. The sample
  does not establish log safety for private passages or every service.
- The staging OpenAPI document returned HTTP 200 and listed no internal
  worker or administration routes. The interactive docs returned 404.

### Staging closeout

- [x] Rehearse disabling and restoring MCP through the staging API feature
  flag. Railway deployment `9abc630f-7c8f-42dc-9b6b-8201d6bc7341` reported
  success with MCP disabled. Public API readiness stayed at HTTP 200 and
  MCP readiness returned 404. Restoring the flag brought both readiness
  endpoints back to HTTP 200 on deployment
  `a93e22cb-e691-4802-9029-dd6cbfca9a46`. Post-restore discovery returned
  HTTP 200, and unauthenticated MCP `tools/list` returned HTTP 401 with
  the protected-resource challenge. No database rollback was required.
- [x] Record the staging database recovery window and a connection baseline.
  Neon reported a six-hour history retention setting and 22 client connections
  against a server maximum of 901 at the moment sampled. Before a risky change,
  record the pre-change timestamp, schema versions and last healthy deploys.
  For database recovery, first validate an isolated point-in-time restore
  against its own credentials. Confirm owner isolation and migration state
  before considering any cutover. Object recovery must be verified using the
  storage provider's own restore or backup process.
- [x] Review staging alert configuration and sample the runtime logs.
  Railway returned no staging monitors and no project webhooks. The sampled
  150 staging API runtime rows contained no JWT, Contexo bearer, OpenRouter
  key or credential-bearing PostgreSQL URI patterns. The worker queries
  returned no runtime rows in that interval, so this sample cannot close
  worker-log or private-content logging checks.
- [x] Verify API/MCP readiness and dispatcher, extraction processor and
  derivation worker failure logs without sending external notifications.
  Isolated failure injection produced three HTTP 503s and three safe
  warnings per readiness endpoint, and three safe warnings per worker
  path. Extraction recorded the expected storage-integrity failure and
  derivation recorded failed attempts. The injected secret marker did
  not appear in these logs. The 24-hour Railway warning sample found 33
  API warnings and zero worker warnings, with no credential-pattern
  matches. These results verify local failure signals and a bounded
  staging sample, not an end-to-end platform alert.
- [ ] Verify Railway alert rule evaluation and delivery once a destination is
  approved. Delivery is deferred at the user's direction. No destination,
  webhook, or delivery rule was created. Broker request rejection is
  represented by an HTTP error and downstream worker warning; a dedicated
  broker warning and a live repeated-failure threshold were not verified.
- [x] Exercise live staging OAuth refresh after grant revocation, browser
  logout and reauthorization, and explicit browser-session revocation.
  The existing public PKCE test client used two synthetic email/password
  test identities on disposable Neon. The tests used genuine staging
  provider tokens and the local Contexo verifier with the restricted
  staging API role. Only the test process allowlisted its own fixture.
  Both fixture grants were revoked afterward. No real account sessions
  or hosted allowlists were changed.
- [x] Verify exact issuer enforcement with a wrong-issuer token signed with
  the same test key. The user accepted this signed-token test for promotion.
  No separate live issuer was used.

### Configuration

Review the repository's actual environment variable names. The following
illustrates the intended values; do not copy placeholders literally.

``` env
MCP_ENABLED=true
RLS_ENABLED=true
MCP_PUBLIC_URL=https://<actual-staging-api-host>/knowledge/mcp
DATABASE_API_URL=<restricted-disposable-branch-connection>
```

-   [x] Verify in the repository that FastMCP is mounted at
    `/knowledge/mcp` with stateless Streamable HTTP. Public ingress
    verification remains below.
-   [x] Confirm MCP_PUBLIC_URL is externally reachable, not an internal
    service URL.
-   [x] Confirm MCP is mounted at `/knowledge/mcp`.
-   [x] Confirm Streamable HTTP transport and intended stateless/session
    behavior.
-   [x] Confirm HTTPS is valid and trusted.
-   [ ] Confirm the proxy does not buffer, rewrite, or break streaming
    requests.
-   [x] Confirm authorization headers reach FastMCP unchanged.
-   [x] Handle unexpected Host headers and origins safely.
-   [x] Configure CORS and origin checks for actual clients and the web
    app; avoid unnecessary permissive wildcards.

### Public endpoint checks

-   [x] Public health endpoint responds successfully.
-   [x] Public readiness endpoint responds successfully.
-   [x] MCP endpoint is reachable over HTTPS.
-   [x] MCP initialization succeeds using an MCP-compatible client.
-   [x] Unauthenticated protected MCP requests are rejected.
-   [x] Authenticated MCP requests can list authorized Spaces.
-   [x] All four MCP tools are discoverable and executable.
-   [ ] Proxy and hosting logs contain no leaked credentials or private
    retrieved content.
-   [ ] API restarts do not corrupt unrelated database state.
-   [x] No database administration or internal worker endpoints are
    publicly exposed.

## 4. OAuth authorization architecture

### Recommended direction

The audit recommends investigating and enabling the OAuth Provider
plugin in the existing Neon Auth / Better Auth setup, rather than
introducing a second identity provider.

Before implementation, verify current Neon Auth capabilities, plugin
configuration, issuer, discovery behavior, token claims, JWKS, signing
algorithm, and redirect requirements for the configured project and
installed SDK versions.

OAuth authenticates the user and client. Contexo must separately
authorize which Spaces that client can access.

Treat Managed Better Auth OAuth scopes as fixed/predefined unless the
exact installed managed version and documented token contract establish
otherwise. Enforce `knowledge:read` as an internal Contexo authorization
capability through client-specific, owner-scoped Space grants. Do not
advertise unsupported provider scopes or interpret identity scopes as
permission to read knowledge.

### OAuth implementation tasks

-   [x] Read current official Neon Auth OAuth Provider documentation.
-   [x] Confirm plugin support for the current Neon Auth configuration
    and plan.
-   [x] Enable/configure the plugin on staging only.
-   [x] Evaluate Client ID Metadata Documents (CIMD) support for ChatGPT
    and Claude.
-   [x] Keep dynamic client registration disabled initially unless a
    tested client requires it.
-   [x] Confirm the exact Neon Auth URL for the selected staging branch.
-   [x] Confirm the provider's supported scopes for the exact Managed
    Better Auth configuration and document how Contexo applies its own
    `knowledge:read` permission and client-specific grants.
-   [x] Confirm authorization-server metadata and JWKS URLs.
-   [x] Confirm the actual access-token format and claims.
-   [x] Configure the MCP protected resource identifier/audience to
    match the exact public MCP resource.
-   [x] Implement FastMCP OAuth integration using APIs supported by the
    pinned FastMCP version.
-   [x] Reuse existing identity mapping to `app_users`.
-   [x] Never accept model/client-supplied owner IDs or authorization
    claims as proof of identity.
-   [x] Preserve existing bearer-token compatibility only where
    intentionally required.
-   [x] Do not weaken Space authorization or RLS.

### Token validation

Validate the actual token contract issued by the configured
authorization server.

-   [x] Validate signature using the issuer's published JWKS.
-   [x] Validate exact issuer.
-   [x] Pin the issuer to the verified staging branch's Auth URL; do not
    rely on signing-key separation between Neon branches.
-   [x] Validate expected MCP resource audience.
-   [x] Validate expiration and not-before claims where present.
-   [x] Validate required subject and client identity claims.
-   [x] Map verified subject to the correct `app_users` identity.
-   [x] Reject a wrong issuer even when signed with the same key. Verified
    locally with synthetic claims and staging issuer pinning.
-   [x] Reject incorrect audience/resource.
-   [x] Reject expired, malformed, or invalid tokens and deny access when
    the Contexo grant is revoked.
-   [x] Do not assume a signing algorithm or claim exists until
    verified.
-   [ ] Cache signing keys safely and handle key rotation.
-   [x] Ensure OAuth tokens cannot bypass Contexo Space grants.

## 5. OAuth discovery and protected-resource metadata

External MCP clients must discover the authorization server from the
protected MCP resource.

-   [x] Implement OAuth protected-resource metadata at the correct path
    for the mounted MCP resource.
-   [x] Verify the exact metadata path required by the MCP authorization
    specification and pinned FastMCP version.
-   [x] Ensure the MCP authentication challenge advertises the correct
    metadata URL.
-   [x] Publish the correct resource identifier and authorization-server
    URL.
-   [x] Ensure the authorization server's discovery document is publicly
    accessible.
-   [x] Ensure JWKS is publicly accessible where required.
-   [x] Verify metadata uses exact public staging URLs.
-   [x] Test discovery through the deployed proxy, not only in-process.
-   [x] Verify the unauthenticated MCP response contains the appropriate
    OAuth challenge.
-   [x] Resolve 404s, incorrect path prefixes, internal-host redirects,
    or issuer/resource mismatches.

## 6. Sign-in, consent, and Space authorization grants

### Sign-in and consent

-   [x] Implement and locally verify Contexo-side disconnect. The Connected
    MCP clients page revokes the selected client's Space grant, then clears
    the signed-in owner's saved Neon consent for that client and MCP resource.
    Failed consent cleanup is retryable. Five local checks covered both
    clients, resource isolation, deletion failure and idempotent cleanup.
-   [x] Deploy the disconnect change to `contexo-staging`. The tester deployed
    `d0b8f51`. The public `/auth/mcp-grants` route returned HTTP 200 and its
    deployed bundle contained the new disconnect and consent cleanup controls.
-   [x] Verify that both ChatGPT and Claude show fresh consent after each is
    disconnected in Contexo and reconnected from the client. The staging tester
    confirmed that both clients displayed **Allow read access**. In the later
    revoke-and-reconnect retest, a read-only check on disposable Neon
    corroborated fresh OAuth consent and active Contexo grants for both clients.
-   [ ] Require fresh consent after a disconnect initiated only in ChatGPT or
    Claude. Managed Neon Auth exposes no always-prompt setting. The current
    integration receives no external disconnect notification, and a new
    client authorization can reuse previously stored Neon consent.

Reuse the existing Contexo sign-in experience. Do not create a second
user account system.

-   [ ] Preserve and validate the OAuth authorization transaction
    through sign-in.
-   [x] Return the user to the pending authorization after successful
    sign-in.
-   [x] Build a consent screen identifying the requesting
    application/client.
-   [x] Display requested permissions clearly.
-   The current approved flow replaces the per-Space selector with one explicit
    read approval for all current and future owned Spaces. Earlier limited
    grants keep their stored scope until the user changes them.
-   [x] Provide explicit Allow and Deny actions.
-   [x] Require explicit approval before granting all owned Spaces.
-   [ ] Validate the authorization request and authenticated user before
    saving consent.
-   [ ] Prevent forged, replayed, or cross-user authorization
    transactions.

### Durable authorization grant

Audit the existing schema before proposing changes. Reuse users, Spaces,
and existing authorization structures. Add only the minimum persistence
required.

The grant must link: - Authenticated `app_users` identity. - Verified
OAuth client identity. - MCP resource/audience. - Explicitly approved
Space IDs. - Grant status. - Creation/update timestamps. - Revocation
timestamp or equivalent state.

Tasks:

-   [x] Audit existing MCP token and authorization tables.
-   [x] Propose the minimal schema change for durable OAuth-to-Space
    grants.
-   [x] Ensure grants are owner-scoped and protected by RLS or
    equivalent trusted server-side controls.
-   [x] Prevent clients from modifying their own approved Space list
    through tool arguments.
-   [x] Prevent one client's grant from authorizing another client.
-   [x] Keep existing limited grants fixed. Explicit all-owned-Space grants
    include later-created owned Spaces under the disclosed consent.
-   [x] Ensure removing a Space from a grant immediately blocks access.
-   [ ] Ensure removing user ownership/membership also blocks access.
-   [x] Check grant revocation on every MCP request, not only at token
    issuance.
-   [x] Test grant persistence across token refresh.

## 7. OAuth refresh and revocation

-   [x] Verify how Neon Auth issues and refreshes tokens.
-   [x] Use the authorization server's supported refresh flow.
-   [x] Reuse Neon Auth as the only OAuth refresh-token issuer.
-   [x] Ensure refreshed tokens retain identity and client association.
-   [x] Ensure refresh does not silently expand Space permissions.
-   [x] Enforce Contexo grant revocation on authenticated requests.
-   [x] Ensure revocation blocks requests immediately, including
    requests with unexpired access tokens.
-   [x] Test revoked client grants.
-   [x] Test explicit browser-session revocation. Revoking other sessions
    invalidated the target browser session and kept the caller's browser
    session available. Its separate OAuth refresh still returned HTTP
    200, and the resulting MCP token was accepted while its Contexo grant
    remained active. Disconnecting the client in Contexo revokes MCP access.
-   [x] Test expired access tokens with a synthetic signed JWT locally.
-   [x] Test invalid refresh tokens.
-   [x] Test replayed/invalid authorization codes.
-   [x] Test PKCE validation using the supported flow.
-   [x] Test logout and reauthorization behavior. Logout ended the browser
    session, while a separate OAuth refresh and an unexpired MCP token
    remained usable when the Contexo grant was active. Signing back in
    and approving fresh consent issued a working token. The user confirmed
    that browser logout should leave ChatGPT and Claude connected. Use
    **Disconnect client** in Contexo to end MCP access.

## 8. External MCP client setup

Use the exact callback/redirect URI displayed by each client during
setup. Do not hardcode a callback from an old document without checking
the current client UI and documentation.

### ChatGPT

-   [x] Confirm the account/workspace supports remote MCP
    apps/connectors with the required capabilities.
-   [x] Confirm the custom connector feature is available in the test workspace.
-   [x] Add the public staging MCP endpoint.
-   [x] Select OAuth with ChatGPT's published client metadata.
-   [x] Verify the exact ChatGPT callback against the published client metadata
    and complete authorization using that callback.
-   [x] Complete Contexo sign-in.
-   [x] Approve a limited set of test Spaces.
-   [x] Confirm all four tools are callable in ChatGPT staging, based on the
    tester-provided conversation transcript. `list_spaces` returned only
    MCP Test Space. `search_space_knowledge` returned the expected codeword,
    sample citation, and evidence and item IDs. `get_evidence_context` reused
    the search evidence ID in parent mode and reported `truncated: false`.
    `get_source_details` reused the search item ID and reported the sample
    title, `legacy_unverified` provenance, and missing author and date fields.
-   [x] Test exact lookup and verify the returned source citation.
-   [x] Test context expansion and source details using the IDs from search.
-   [x] Test multi-source retrieval across Spaces with mixed file types.
    All four Harbor fixtures (PDF, TXT, PPTX, and PNG with OCR) completed
    scoped extraction and indexing on staging. A direct MCP test returned
    all four expected facts with distinct source citations across Harbor
    Planning - Staging and Harbor Operations - Staging. The tester reported
    that ChatGPT returned the same four answers and cited each file in its
    respective Space.
-   [x] Verify semantic-only search in a real ChatGPT conversation. The
    tester reported that the paraphrased headcount question returned 18
    participants, cited Harbor Capacity, and reported `semantic_fallback`,
    matching the direct staging MCP result.
-   [x] Verify no-evidence behavior in a real ChatGPT conversation. The
    tester reported that the future-dated Harbor catering budget query
    returned `no_evidence` with zero passages across both Harbor Spaces,
    matching the direct staging MCP result.
-   [x] Confirm the unapproved Space is absent from the ChatGPT connector's
    available Space list and the attempted lookup returns no content from it.
-   [ ] Record tool calls, arguments, outputs, citations, and failures
    without recording secrets.

### Claude

The Claude staging consent screen returned “The client's redirect URL is
unavailable.” Both published Claude client IDs list the same exact callback
(`https://claude.ai/api/mcp/auth_callback`), and live staging authorization
requests for both reached Contexo sign-in. Commit `f72b54b` adds both exact
pairs to the consent fallback. Thirteen local callback cases, lint, and type
checking passed. The tester reported deploying `f72b54b` to Vercel staging
and connecting Claude through OAuth. Claude returned the expected synthetic
codeword from MCP Test Space with a source citation. In that run, the tester
reported that a lookup in Unapproved Test Space returned no content. A later
transcript showed Claude listing only Unapproved Test Space and retrieving
its synthetic sample through all four tools. The tester believes that Space
was selected for the later grant. The saved grant was not independently
inspected. After the grant changed again, the tester shared a fresh Claude
result listing only MCP Test Space. The tester then shared a direct search
against the previously visible Unapproved Test Space ID. The tool returned
“One or more Spaces are unavailable” and returned no results.

-   [x] Add Contexo as a remote MCP connector using the public staging
    endpoint.
-   [x] Connect using OAuth.
-   [x] Verify Claude's published callback and complete authorization after
    deploying the exact callback fix.
-   [x] Complete Contexo sign-in.
-   [x] Approve a limited set of test Spaces.
-   [x] Confirm all four tools are callable in Claude staging, based on the
    tester-provided transcript. The search returned a cited passage with
    evidence and item IDs. Parent context reused the evidence ID and reported
    no truncation. Source details reused the item ID and returned provenance
    and missing metadata.
-   [x] Test exact lookup and verify the returned source citation.
-   [x] Test context expansion and source details using the IDs from search.
-   [x] Verify Claude's all-Space OAuth connection and tool availability for
    the approved existing staging account. The disposable Neon branch
    showed an active Claude grant covering all three owned Spaces and a
    fresh, unrevoked refresh token. Public MCP readiness and metadata
    returned HTTP 200. After Claude initially reported no available tools,
    the tester confirmed that the connector was working again.
-   [x] Test multi-source retrieval across all three owned Spaces in Claude.
    The tester reported that Claude retrieved content from each of the three
    Spaces in the approved existing staging account and supplied citations.
-   [x] Test semantic-only retrieval in a real Claude conversation. The
    tester confirmed both Claude and ChatGPT returned `semantic_fallback`
    with exclusively semantic match signals and cited relevant evidence
    when searching the three existing Spaces with a paraphrased query.
    The initial six passages included weak matches, which prompted reranking.
-   [x] Test no-evidence behavior after improving lexical relevance filtering.
    The original existing-account Mars colony budget search in 2045 returned
    six irrelevant lexical passages. On the updated staging API, the tester
    reported `no_evidence` with an empty evidence array across all three
    Spaces. Independent read-only staging verification reproduced the result.
-   [x] Implement and stage-verify Cohere Rerank 5 Pro via OpenRouter.
    Only the staging API enables it. Candidate passages are bounded and
    already owner/Space-authorized before provider submission. The live
    reranker returned two passages for the paraphrased awareness query across
    two Spaces, with scores 0.56493473 and 0.35194096. The Mars budget query
    returned zero passages, and the local-customer query returned one source
    with score 0.74547786. Exact codeword search retained both synthetic
    Spaces. Railway deployment `d72672c3-d764-4f40-bf6e-16850f0cd871` reached
    SUCCESS and public MCP readiness returned 200. Final local API regression
    suite: 200 passed, 11 skipped.
-   [x] Repeat semantic retrieval through real ChatGPT and Claude after
    the Cohere reranker deployment. ChatGPT returned `semantic_fallback`,
    two relevant cited sources across two of three searched Spaces, and
    Cohere Rerank 5 Pro status `completed`. Claude returned one relevant cited
    source across three searched Spaces, with `semantic_fallback`, completed
    reranking and a score of approximately 0.585. Both responses acknowledged
    missing author metadata and unverified provenance. The current clients
    still reported the optional `search_mode` argument unavailable, although
    the server-generated tool schema exposes both `hybrid` and `semantic`.
-   [x] Repeat the unsupported Mars budget query in both real clients after
    the Cohere reranker deployment. The staging tester confirmed that ChatGPT
    and Claude each returned `no_evidence` with zero passages.
-   [x] Verify natural conversational retrieval in Claude without naming a
    tool or selecting a Space. The tester's screenshots show a general
    business-growth question retrieving two relevant sources, and a second
    question about organic marketing, relationships and growth combining four
    saved items from the authorized Spaces. The answers distinguished saved
    evidence from additional synthesis and noted the juice shop outcome was
    still pending.
-   [x] Verify natural conversational retrieval in ChatGPT without requiring
    the user to choose a Space. The tester's screenshots show ChatGPT listing
    three Spaces and requesting a choice instead of searching authorized
    content. Updated MCP instructions, search scope parameter descriptions,
    and the `list_spaces` response explicitly direct the client to search all
    currently authorized Spaces when no Space was named. The local MCP and
    retrieval tests passed (28 passed), including query-only invocation and
    explicit narrowing. Railway staging deployment
    `a22478f8-a7aa-413a-811f-e64d20e04cad` reached SUCCESS and MCP readiness
    returned 200. In the follow-up tester transcript, ChatGPT answered the
    same general business-growth question directly, searched all three
    authorized Spaces, and returned three cited passages from two Spaces.
    The response reported `semantic_fallback` and Cohere Rerank 5 Pro.
    No Space-selection prompt appeared.
-   [x] Verify natural conversational follow-up context and unsupported
    questions in both external clients. The staging tester confirmed these
    conversation checks were complete. Per-client post-reranker raw
    no-evidence status and passage counts are tracked separately above.
-   [x] Confirm Claude's current Space list includes only MCP Test Space.
-   [x] Confirm a direct lookup by the previously visible Unapproved Test
    Space ID returns an access error and no results under the current Claude
    grant.
-   [ ] Record tool calls, arguments, outputs, citations, and failures
    without recording secrets.

### Client registration strategy

-   [x] Prefer CIMD only after verifying support in the current client
    and authorization-server implementations.
-   [x] Keep dynamic client registration disabled initially unless
    required.
-   [ ] If a client requires pre-registered OAuth credentials, register
    only verified official client details and callback URIs.
-   [ ] Store client secrets only in the appropriate server-side secret
    manager.
-   [ ] Never place confidential client secrets in frontend
    configuration.
-   [x] Document the supported registration method separately for
    ChatGPT and Claude. Configure each as a remote OAuth MCP connector with
    the staging MCP URL. ChatGPT uses its published CIMD at
    `https://chatgpt.com/oauth/client.json`; Claude uses its published CIMD at
    `https://claude.ai/oauth/mcp-oauth-client-metadata` or its supported
    confidential variant. The verified callback pairs are recorded in §8
    and in the consent page. No manually supplied bearer token is required.

## 9. Security and isolation acceptance tests

Run against staging with restricted credentials and synthetic test
users/Spaces.

-   [x] Unauthenticated MCP access is rejected.
-   [x] Invalid token is rejected. Public staging returned 401.
-   [x] Expired token is rejected in the local signed-token test.
-   [x] Wrong issuer is rejected in the local signed-token test.
-   [x] Wrong audience/resource is rejected in the local signed-token test.
-   [x] Reject the wrong issuer with a valid signature from the same test
    key. This signed-token check is the agreed cross-issuer acceptance test.
-   [x] User A can access only Spaces approved for the relevant client.
-   [x] User A cannot access User B's Spaces.
-   [x] Client cannot add arbitrary Space IDs to its grant.
-   [x] Client cannot access a Space removed from its grant.
-   [x] Revoking a grant blocks access immediately.
-   [ ] Removing user Space membership blocks access.
-   [x] Search, evidence expansion, and source details enforce identical
    authorization.
-   [x] An access token obtained by refresh loses access immediately when
    the Contexo grant is revoked. The hosted test denied both tokens.
-   [x] Attempt a new provider refresh after Contexo grant revocation.
    Neon issued a fresh token with HTTP 200. The Contexo verifier denied
    that fresh token and the original token against the revoked staging grant.
-   [x] Existing application authentication still works.
-   [x] Existing RLS and restricted worker tests still pass.
-   [ ] No secrets, tokens, authorization codes, refresh tokens, or
    private content appear in logs.

## 10. Operations and cost checks

-   [ ] Confirm Railway service sizing and current plan limits for API
    and workers.
-   [x] Confirm worker processes remain running as required.
-   [x] Verify API and independent worker startup configuration prevents
    duplicate processing across dispatcher, extraction, storage broker,
    derivation, and legacy services.
-   [x] Verify hosted recovery after terminating a leased processor attempt
    and confirm the dispatcher reassigns the work without duplicate results.
-   [ ] Avoid duplicating provider credentials and database connections
    unnecessarily.
-   [ ] Set reasonable resource limits and worker concurrency.
-   [ ] Monitor API/MCP latency, error rates, restarts, and memory.
-   [ ] Monitor Neon connection usage and database traffic.
-   [ ] Monitor object storage and extraction/embedding provider usage.
-   [ ] Configure and verify platform alerts for repeated worker failures and
    API unavailability. The underlying failure logs passed local checks.
    External delivery is deferred at the user's direction.
-   [x] Document backup and recovery expectations before production.
    The staging retention and restoration boundaries are recorded in §3.
-   [ ] Document secret rotation and compromised-credential revocation.

## 11. Final end-to-end acceptance test

A successful test follows this user journey:

- [x] Open ChatGPT or Claude. Verified with both staging clients.
- [x] Add Contexo using its public HTTPS MCP endpoint.
- [x] Complete OAuth sign-in using an existing Contexo account.
- [x] Select only the intended test Spaces on the Contexo consent screen.
- [x] Complete the connection.
- [x] Ask a question whose answer exists in a saved source.
- [x] Confirm the model calls `search_space_knowledge`. Verified from the
  tester-provided ChatGPT conversation transcript.
- [x] Confirm returned evidence includes the correct source reference.
- [x] Ask a follow-up requiring more context in ChatGPT.
- [x] Confirm ChatGPT calls `get_evidence_context` with the returned evidence
  reference.
- [x] Ask for source metadata and confirm `get_source_details` works in ChatGPT.
- [x] Ask about an unapproved Space and confirm the connector only lists the
  approved Space and returns no content from the unapproved Space.
- [x] Revoke the Contexo grant for each staging client using **Disconnect client**.
- [x] Retry and confirm access is denied immediately. The staging tester
  confirmed that retrieval was blocked in ChatGPT and Claude after disconnect
  and worked again after reconnection. A read-only check confirmed active grants
  and newly created Neon OAuth consent records for both clients.
- [x] Repeat the OAuth connection, cited lookup, and unapproved Space checks
  with the other MCP client.

## Development promotion

- [x] Freeze the disposable Neon and `contexo-staging` infrastructure.
    Commit and push the verified staging source and checklist to
    `codex/ingestion-phase-0-1` (`ee701ec`) before switching.
- [x] Create local Git branch `development` from the current `origin/main`
    (`54bb6a6`) and merge the verified staging history (`42946bf`). The
    source working tree was clean before switching.
- [x] Rehearse and apply migrations 039–066 in an atomic batch on Neon
    `development` (`br-long-sun-bijxozpt`) only. The rollback-only rehearsal
    passed first. A fresh database read verified all 28 versions through
    `066_legacy_social_derivation`, OAuth grant RLS and 33 lease functions.
- [x] Run the development checks available without deploying services.
    The web build passed using the development issuer. API regression with
    rollback-only development PostgreSQL queue tests passed 203 tests with
    9 skipped. The local API and MCP readiness endpoints returned 200 against
    the restricted development API login, unauthenticated MCP returned 401,
    and the development legacy worker role was denied scoped-schema access.
- [x] Create a separate Railway project `contexo-development` with a
    `development` environment. Project ID `c688095b-62be-4dfa-afd6-a3f5a2182ebe`,
    environment ID `bf015f85-9843-438f-b2b7-76616d4c8d72`.
- [x] Provision the development API and four private services. All five
    Railway deployments succeeded from development commit `63e06aa`.
    Verified that only the API has a public domain; each worker has no
    public domain or TCP proxy. Restricted development database logins,
    development storage and independent internal mTLS credentials were used.
- [x] Publish the development ref and deploy a branch-scoped Preview in
    the existing Vercel `contexo` project. Preview `dpl_ApM9sQsvFjEJM84fQSDDCkkoJhKV`
    reached Ready with development-only Preview variables. The branch alias
    is `https://contexo-git-development-aiavatar082-5700.vercel.app`.
    The production domain and settings were not changed.
- [x] Verify development HTTPS and OAuth discovery. API and MCP readiness
    returned HTTP 200, unauthenticated REST and MCP calls returned HTTP 401,
    and discovery reported the development Neon issuer. MCP endpoint:
    `https://api-development-6311b4bd.up.railway.app/knowledge/mcp`.
- [x] Verify hosted scoped extraction and automatic derivation with synthetic
    text. Collection capture did not enqueue deep extraction, Space membership
    produced a scoped job, and the deployed dispatcher, processor and
    derivation worker completed work on the development database.
- [x] Verify hosted storage broker with a synthetic uploaded text file. The
    scoped job completed on its first attempt, extracted text matched the
    fixture, and its persisted input reference matched the SHA-256, byte size
    and manifest ID in development storage. Automatic derivation completed on
    the second attempt after the temporary test-owner enrollment was restored;
    enrollment was removed after completion. The result remains labeled
    `legacy_unverified` by the existing scoped completion function; stronger
    broker-backed result attestation remains open in the ingestion checklist.
- [ ] Verify authenticated development Preview login and actual ChatGPT and
    Claude OAuth/retrieval using the approved development account. The hosted
    frontend and discovery are ready; external client sign-in is still pending.
- [x] Rehearse development migration 067 and verify one-time Google Drive and
    Notion OAuth state consumption using the restricted API role. The
    migration was applied to development; rollback-only synthetic callback
    tests rejected replay. API regression: 201 passed, 11 skipped. The actual
    browser-saved image downloaded and produced 11 OCR blocks locally.
- [x] Deploy the updated development API and extraction processor and
    configure the explicitly approved development provider credentials.
    All five Railway services deployed `eb6ad6e` from main. The provider
    worker role has owner-enrolled import access and no access to extraction
    jobs or provider token ciphertext. The existing Drive connection
    refreshed and listed 50 real files; Notion listed one real resource.
    The exact previously failed browser image completed scoped OCR on the
    first new attempt (364 extracted characters), and derivation completed.
- [ ] Verify a fresh provider OAuth connection/import and ChatGPT/Claude
    connection on the production dashboard. Existing provider listing and
    unauthenticated endpoint checks passed; real user authorization remains.
    ChatGPT's production consent was restored by adding the exact HTTPS
    dashboard origin to development Neon Auth. The owner has an active
    all-Space ChatGPT grant. Existing Space results were backfilled on the
    shared development database: 15 derivation jobs completed and one image
    was skipped for having no OCR text. The restricted API role successfully
    retrieved a known indexed source from each of the three Spaces. A
    broader semantic cutoff of 0.30 with the Cohere rerank cutoff of 0.35
    recovered business-growth and customer-relationship evidence; the
    unrelated Mars budget query returned zero passages. External-client
    retrieval was then confirmed by the tester in ChatGPT; hosted logs
    recorded successful `search_space_knowledge` calls after deployment.
- [x] Verify real production-dashboard ChatGPT OAuth and content retrieval.
    The owner has an active all-Space ChatGPT grant, and the hosted API
    recorded completed MCP search calls following reindexing.
- [ ] Verify complete Space inventory from the real external clients.
    The new `list_space_sources` tool distinguishes saved membership from
    relevance-ranked search. The restricted development API role verified
    paginated inventories of 6, 1 and 9 items across the existing Spaces;
    unauthorized Space IDs were denied. Regression: 201 passed, 11 skipped.
    The user approved deployment; GitHub PR #9 merged the tested commit
    `7c19f9d` with identical source into `main` at `7c20877`. Railway API
    deployment `314a1eb8-9682-4fbb-8bb7-2081a1177813` succeeded. API/MCP
    readiness and OAuth discovery returned 200; unauthenticated tools/list
    returned 401. Await hosted client inventory verification.
    ChatGPT settings initially exposed four stale tools. Refresh tools
    succeeded and the plugin catalog then displayed all five read tools;
    the user subsequently confirmed it found the FLUTTER DEV item by title.
- [ ] Verify direct reading of a named saved source in external clients.
    FLUTTER DEV had 21,195 saved Notion characters but an older webpage
    result indexing only 440 characters. Re-queued through the normal Space
    service and verified the scoped text result and all 18 child chunks.
    The read-only source reader passed real restricted-owner checks for
    15 readable items, one no-text image, pagination (21,611 indexed
    characters over four pages), and unknown/unauthorized item rejection.
    Natural Flutter queries returned evidence from research - AI and the
    unrelated budget query returned no evidence. Regression: 201 passed,
    11 skipped. The user approved deployment; commit `d9bf476` was pushed to
    main and Railway API deployment `2f91bee8-1780-482b-9d18-a8ab9d520014`
    succeeded. Refreshed ChatGPT's connector and verified all six read tools,
    including `read_space_source`, appear in the live tool catalog. Client
    source-read output verification remains pending.
- [x] Verify production-dashboard Claude OAuth and content retrieval.
    The live Contexo connector opened the Contexo sign-in page from Claude.
    After authorizing access, the user confirmed that Claude retrieved and
    cited saved items from their Contexo Spaces.

## 12. Production promotion checklist

- [x] Build the MCP sidebar setup page and separate production browser
    extension. The sidebar exposes the MCP URL and copyable OAuth setup
    instructions for ChatGPT and Claude. The production extension is built
    with `https://contexo-seven.vercel.app` as its only auth handoff origin.
- [x] Apply migration 068 to the shared development Neon database. The
    restricted API login verified that the second verified account could
    establish a private workspace with zero access to existing users' saved
    items or Spaces. The verification transaction was rolled back. The full
    API suite passed 201 tests with 11 skipped, and the web and extension
    builds passed.
- [ ] Verify live account switching and the MCP sidebar clipboard controls
    in the signed-in browser using the updated production extension.

Do not promote solely because local or disposable-branch tests pass.

-   [x] Public staging hosting works over trusted HTTPS.
-   [x] OAuth discovery works from outside the hosting network.
-   [x] ChatGPT OAuth connection passes in staging.
-   [x] Claude OAuth connection passes in staging.
-   [x] All four tools are callable in both staging clients, based on the
    tester-provided conversations. Additional retrieval scenarios remain open.
-   [x] Space consent and grant enforcement pass for the tested staging flows.
-   [ ] Token expiry, refresh, and revocation pass.
-   [x] Cross-owner and wrong-Space tests pass.
-   [x] Existing API regression suite passes. Latest local run: 201 passed,
    11 skipped. Earlier restricted disposable-branch runs are recorded in §3.
-   [x] Existing worker security and reliability tests pass on staging.
-   [ ] Staging logs and monitoring show no credential leakage.
-   [x] Review the migration and rollback plan and rehearse the staging MCP
    feature-flag rollback. Database restore rehearsal is a separate operation.
-   [ ] Production secrets and database credentials provisioned
    separately.
-   [x] Production GitHub main merge and migration application explicitly
    approved by the user on 2026-12-20. The empty application schema on
    Neon `production` (`br-wild-violet-bixx4m26`) was initialized atomically
    after rollback-only rehearsal of migrations 001–067. A fresh read
    verified 67 ledger entries, 67 execution artifacts and all nine
    existing Neon Auth tables. GitHub main and development both point to
    `eb6ad6e`. At the user's request the production Vercel dashboard
    temporarily shares the existing development Railway API, restricted
    workers, development Neon Auth, and development database/storage.
    The independent production database retains the initialized schema.
    Cross-branch comparison verified 48 public tables, 469 columns,
    616 constraints, 171 indexes, and 211 public/lease functions;
    historical migration ledger aliases differ, and nine function definitions
    differ only in whitespace. Production dashboard, CORS preflight, API
    readiness, and MCP discovery returned HTTP 200; private worker services
    have no public domains or proxies. Provider routes returned HTTP 401
    without a token. Vercel deployment `dpl_6LEAz4NQJAKrMP8DteMYLPkf3WNv`
    is Ready at `https://contexo-seven.vercel.app`.
-   [ ] Production smoke test completed after deployment.

### Promotion and rollback preparation

Finish the open OAuth and operations checks before requesting production
approval. Publish the exact tested API and web revisions from source, verify
production-specific issuer/resource settings and credentials separately, and
record the previously healthy deployment for each service before promotion.
Migrations 064 and 065 add the grant table and all-Space scope. Rolling back the
application can leave those schema changes in place. Reinstating the old
nonempty array constraint while all-Space grants exist would fail.

If MCP must be taken offline, disable the MCP mount with `MCP_ENABLED=false`
on the affected API environment and verify that MCP is unavailable while
the ordinary API stays healthy. Restore the recorded compatible API and web
deployments if necessary. Keep existing grant records for investigation and
recovery. The staging MCP disable-and-restore rehearsal passed as recorded
in §3. Schema restore and deployment-version rollback have separate recovery
procedures and were not exercised by this feature-flag rehearsal.

## 13. Required deliverables

At completion, update this TODO and provide:

- [x] Hosting topology and actual staging URLs.
- [x] Railway service inventory, commands, ports, and health checks.
- [ ] Vercel project and environment configuration summary.
- [x] Neon Auth OAuth configuration and issuer/discovery details.
- [x] MCP protected-resource metadata URL.
- [x] OAuth consent and Space-grant implementation summary.
- [x] Supported ChatGPT and Claude connection instructions.
- [ ] Test report for security, OAuth lifecycle, and MCP tool scenarios.
- [x] Record known limitations and unresolved staging verification in §3,
  §6–9, and the production promotion checklist.
- [x] Document the production promotion and rollback steps. Staging rehearsal
  and approval remain open in the promotion checklist.

## 14. Codex execution instructions

- [ ] Audit the repository and deployment configuration before changing
    anything.
- [ ] Complete read-only infrastructure discovery and receive explicit
    approval of the proposed staging topology before provisioning or
    modifying infrastructure.
- [ ] Reuse existing FastAPI, FastMCP, Neon Auth, `app_users`, Space
    authorization, RLS, and retrieval services.
- [ ] Read current official FastMCP and Neon Auth documentation for
    installed versions.
- [ ] Verify actual OAuth Provider capabilities and token contract; do not
    assume claims, signing algorithms, callback URLs, or metadata paths.
- [ ] Propose database migrations before applying them.
- [ ] Use only a disposable Neon branch for schema and integration
    testing.
- [ ] Keep staging and production credentials completely separate.
- [ ] Implement and test public hosting before OAuth client integration.
- [ ] Implement OAuth discovery, sign-in, consent, token verification,
    grant enforcement, refresh, and revocation incrementally.
- [x] Test real ChatGPT and Claude external connections with a cited lookup
  and an unapproved Space check.
- [ ] Preserve the existing static bearer-token flow where needed for
    compatibility, but do not treat it as proof that OAuth works.
- [ ] Do not modify production or promote migrations without explicit
    approval.
- [ ] Update this TODO with evidence-based results. Distinguish
    planned, implemented, locally tested, staging verified, and production
    verified.

Broker-attested input evidence and AnyAPI input provenance remain tracked
in [ingestion-pipeline-todo.md](ingestion-pipeline-todo.md). This deployment
checklist references those independent requirements without duplicating or
removing them.


## 15. Railway MCP for Codex: connection and deployment workflow

### Purpose

Codex should use the connected Railway MCP integration to manage Contexo's
Railway staging infrastructure: inspect the account, create or reuse the staging
project/environment, configure backend and worker services, deploy them, inspect
logs, and iterate on deployment failures.

Railway MCP is an infrastructure-management interface. It is distinct from
Contexo's own FastMCP server at `/knowledge/mcp`, which GPT and Claude will use
to access the Contexo knowledge base.

### Connection verification

- [x] Confirm Railway MCP is visible and connected in Codex.
- [x] Confirm Codex can inspect Railway projects and services using read-only tools.
- [ ] If unavailable, follow Railway's current official setup instructions; do not invent MCP commands or configuration fields.
- [ ] Keep Railway credentials and tokens out of chat, source files, and logs.

### Use Railway MCP to deploy Contexo staging

- [x] Inspect Railway account/workspace and existing projects/environments before creating anything.
- [x] Create or select a dedicated Contexo staging project/environment.
- [ ] Connect the intended GitHub repository and deployment branch.
- [ ] Configure the FastAPI API service using repository-verified build/start commands, service directory, port, public domain, and health/readiness paths.
- [ ] Configure separate dispatcher, scoped extraction processor, storage broker, and derivation worker services using their verified entry points and approved topology; add the legacy worker only if still required.
- [ ] Verify FastAPI startup and independent worker services cannot execute duplicate processing loops.
- [ ] Keep workers private/internal; expose only the API/MCP service.
- [ ] Configure per-service variables and secrets through Railway MCP, using staging-only credentials and a disposable Neon branch.
- [ ] Deploy the services through Railway MCP.
- [ ] Inspect build/runtime logs, deployment status, health checks, and service metrics through Railway MCP.
- [ ] Resolve failures and redeploy through Railway MCP.
- [ ] Verify public API health/readiness and MCP Streamable HTTP over HTTPS.
- [ ] Verify workers start and process staging jobs using only staging credentials.
- [ ] Document service names, commands, URLs, health checks, and non-secret configuration.

### Safety and approval rules

- [ ] Use Railway MCP for staging only until all staging acceptance criteria pass.
- [ ] Before every create/update/deploy/restart/delete action, identify the exact project, environment, and service.
- [ ] Do not modify or deploy production without explicit user approval.
- [ ] Never connect staging to production Neon, production object storage, or production provider credentials.
- [ ] Do not expose workers or internal administration endpoints publicly.
- [ ] Never print or commit secrets, Railway tokens, API keys, or credential values.
- [ ] Do not delete existing projects/services or overwrite environments as a cleanup shortcut.
- [ ] Prefer inspecting and reusing correctly configured resources over creating duplicates.

### Acceptance criteria

- [x] Codex can inspect Railway resources through Railway MCP.
- [ ] Contexo staging API and required worker services are deployed through Railway MCP.
- [ ] API health/readiness checks pass.
- [x] Public staging MCP endpoint is reachable over HTTPS.
- [x] Worker services are healthy and use staging-only credentials.
- [ ] No production resources or data were changed.
- [ ] Deployment details and unresolved issues are documented.

### Codex execution instruction

Use Railway MCP to perform the Railway staging deployment work in Sections 2,
3, and 10. First inspect the Railway account and repository deployment
requirements. Derive commands, ports, service directories, and environment
variable names from the repository; do not guess. Reuse existing staging
resources where possible. Do not touch production or perform destructive
actions. Pause for approval if the target or impact of an action is ambiguous.


## 16. Vercel MCP for Codex: frontend deployment workflow

### Availability

Vercel MCP has been added to Codex and is available for use. Codex should use
the connected Vercel MCP tools to inspect and manage Contexo's Vercel frontend
project and staging deployments. Do not spend time reconnecting it unless the
tools are unavailable or authentication has expired.

Vercel MCP manages the Next.js frontend infrastructure. It is separate from
Railway MCP (backend/worker infrastructure) and Contexo's own customer-facing
MCP endpoint (`/knowledge/mcp`).

### Use Vercel MCP for Contexo staging

- [x] Verify the connected Vercel MCP tools are available; begin with read-only project inspection.
- [ ] Inspect existing Vercel teams, projects, environments, Git integrations, and deployments before creating anything.
- [x] Identify or create the dedicated Contexo staging Vercel project/environment. The signed-in dashboard confirmed the dedicated project and its first failed deployment.
- [ ] Connect the intended GitHub repository and staging branch.
- [ ] Verify the Next.js root directory, framework preset, install/build commands, and output settings against the repository.
- [ ] Configure staging environment variables through Vercel MCP, using the staging API URL and staging Neon Auth configuration.
- [ ] Ensure frontend staging points only to staging backend, Neon branch, and auth issuer; never production credentials.
- [ ] Configure staging deployment behavior and the assigned HTTPS domain.
- [ ] Deploy the frontend through Vercel MCP.
- [ ] Inspect build/deployment logs and deployment status through Vercel MCP.
- [ ] Resolve build or runtime configuration failures and redeploy through Vercel MCP.
- [ ] Verify the frontend loads, authentication uses the intended staging issuer, and API calls reach the staging Railway backend.
- [ ] Record the Vercel project/team, environment, Git branch, deployment URL, and non-secret configuration details.

### Safety and approval rules

- [ ] Use Vercel MCP for staging until staging acceptance criteria pass.
- [ ] Before changing project settings, environment variables, domains, Git integration, or deployment configuration, identify the exact Vercel project and environment.
- [ ] Do not modify or deploy production without explicit user approval.
- [ ] Never print or commit environment-variable secret values, access tokens, or credentials.
- [ ] Do not point staging frontend at production API, Neon, or auth credentials.
- [ ] Avoid creating duplicate Vercel projects when an appropriate staging project already exists.

### Acceptance criteria

- [x] Vercel MCP is available to Codex and project inspection succeeds.
- [ ] Contexo staging frontend is deployed through Vercel MCP.
- [ ] Deployment/build succeeds and the frontend is reachable over HTTPS.
- [ ] Frontend uses the staging Railway API and staging Neon Auth configuration.
- [ ] No production resources or credentials were changed.
- [ ] Deployment details and unresolved issues are documented.

### Codex execution instruction

Use the already-added Vercel MCP integration to manage the Contexo Next.js
staging frontend. Inspect existing projects first, reuse the intended staging
project where possible, and derive build settings from the repository. Do not
reconnect Vercel MCP unless it is unavailable. Do not touch production or
perform destructive actions; pause for approval if the target or impact is
ambiguous.
