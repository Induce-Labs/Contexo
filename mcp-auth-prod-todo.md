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
- [ ] Create/configure the FastAPI API service using repository-verified root directory, build command, start command, port, and health-check path.
- [ ] Verify the actual dispatcher, scoped extraction processor, storage broker, derivation worker, and legacy worker entry points; create/configure separate private services according to the approved topology. Include the legacy worker only if required.
- [ ] Configure service-specific environment variables and secrets through Railway MCP, using staging-only credentials and a disposable Neon branch.
- [ ] Expose only the API/MCP service publicly; keep workers and internal services private unless a verified requirement says otherwise.
- [ ] Deploy the staging services through Railway MCP.
- [ ] Inspect deployment status, build/runtime logs, health checks, and service metrics through Railway MCP.
- [ ] Resolve deployment failures and redeploy through Railway MCP.
- [ ] Verify API health/readiness, public HTTPS MCP endpoint, and worker operation against staging resources.
- [ ] Record project, environment, service names, deployment commands, URLs, and health checks without recording secret values.
- [ ] Before each consequential action, identify the exact project, environment, service, and intended change. Never target production without explicit approval.
- [ ] Do not create duplicate services if suitable staging services already exist.

### Hosting tasks

-   [x] Review deployment requirements, process entry points, ports,
    health checks, and environment variables.
-   [ ] Audit FastAPI lifespan/startup handlers and every worker entry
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
-   [ ] Configure FastAPI to bind to the hosting provider's assigned
    port and public interface.
-   [ ] Configure the proxy to preserve the MCP path, Host header,
    authorization headers, and streaming behavior.
-   [ ] Confirm Streamable HTTP works through the public proxy.
-   [ ] Configure health and readiness checks.
-   [ ] Configure logs without recording tokens, secrets, authorization
    headers, or sensitive retrieved content.
-   [ ] Configure restart behavior and conservative worker concurrency.
-   [ ] Confirm persistent local disk is not assumed for data that
    belongs in Neon or object storage.
-   [ ] Confirm worker runtime limits support the existing ingestion
    workloads.
-   [ ] Document service names, commands, ports, health checks, and
    deployment URLs.

### Database and environment isolation

-   [x] Select the existing disposable Neon branch derived from the intended
    development baseline. Do not create a new Neon branch.
-   [ ] Use the branch's restricted API database credential for FastAPI.
-   [ ] Use restricted dispatcher and processor credentials for their
    respective services.
-   [ ] Never use Neon owner/admin credentials as application or worker
    credentials.
-   [ ] Keep RLS enabled.
-   [ ] Configure frontend and backend to use the same intended staging
    Neon Auth issuer/project.
-   [ ] Resolve any mismatch between local auth configuration and the
    disposable branch.
-   [ ] Configure staging-only object-storage credentials.
-   [ ] Configure extraction and embedding provider credentials in the
    hosting secret manager.
-   [ ] Ensure no staging service can connect to production.
-   [ ] Keep staging tokens, signing keys, cookies, and credentials
    separate from production.

## 3. Public MCP endpoint verification

- [x] Approved staging HTTPS ingress on Railway API only. Public URL:
  `https://api-staging-248f20d0.up.railway.app/knowledge/mcp`.
  The API and MCP health and readiness endpoints returned 200 over trusted
  HTTPS. Unauthenticated REST and MCP requests returned 401, and import,
  provider connection and documentation endpoints returned 404. A synthetic
  signed Neon session and temporary Contexo bearer verified MCP initialization,
  discovery of four tools, authorized Space listing and unexpected-origin
  rejection over the public proxy. The temporary token was revoked.
- OAuth implementation in the local checkout adds migration 064 for durable
  owner/client-specific Space grants, an OAuth JWT verifier, protected-resource
  metadata, and frontend login, consent and grant-management pages. The
  OAuth flag remains disabled in staging pending the actual Neon provider
  token and deployed consent transaction verification. Local TypeScript
  compilation and the FastMCP discovery challenge passed.
- [x] Applied migration 064 on the existing disposable branch only. The
  restricted-role, rollback-only test verified owner-scoped grant creation,
  cross-owner read/approval/revocation rejection, and owner revocation.
  Seven MCP unit tests passed, including synthetic signed JWT tests for wrong
  issuer/audience, missing or conflicting client identity, expiry, subject
  allowlist, and immediate denial when the grant resolver returns no Spaces.
  This does not yet verify the live Neon OAuth token contract.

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
-   [ ] Handle unexpected Host headers and origins safely.
-   [ ] Configure CORS and origin checks for actual clients and the web
    app; avoid unnecessary permissive wildcards.

### Public endpoint checks

-   [x] Public health endpoint responds successfully.
-   [x] Public readiness endpoint responds successfully.
-   [x] MCP endpoint is reachable over HTTPS.
-   [x] MCP initialization succeeds using an MCP-compatible client.
-   [x] Unauthenticated protected MCP requests are rejected.
-   [x] Authenticated MCP requests can list authorized Spaces.
-   [ ] All four MCP tools are discoverable and executable.
-   [ ] Proxy and hosting logs contain no leaked credentials or private
    retrieved content.
-   [ ] API restarts do not corrupt unrelated database state.
-   [ ] No database administration or internal worker endpoints are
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
-   [ ] Enable/configure the plugin on staging only.
-   [ ] Evaluate Client ID Metadata Documents (CIMD) support for ChatGPT
    and Claude.
-   [ ] Keep dynamic client registration disabled initially unless a
    tested client requires it.
-   [x] Confirm the exact Neon Auth URL for the selected staging branch.
-   [ ] Confirm the provider's supported scopes for the exact Managed
    Better Auth configuration and document how Contexo applies its own
    `knowledge:read` permission and client-specific grants.
-   [ ] Confirm authorization-server metadata and JWKS URLs.
-   [ ] Confirm the actual access-token format and claims.
-   [ ] Configure the MCP protected resource identifier/audience to
    match the exact public MCP resource.
-   [x] Implement FastMCP OAuth integration using APIs supported by the
    pinned FastMCP version.
-   [ ] Reuse existing identity mapping to `app_users`.
-   [ ] Never accept model/client-supplied owner IDs or authorization
    claims as proof of identity.
-   [ ] Preserve existing bearer-token compatibility only where
    intentionally required.
-   [ ] Do not weaken Space authorization or RLS.

### Token validation

Validate the actual token contract issued by the configured
authorization server.

-   [ ] Validate signature using the issuer's published JWKS.
-   [ ] Validate exact issuer.
-   [ ] Pin the issuer to the verified staging branch's Auth URL; do not
    rely on signing-key separation between Neon branches.
-   [ ] Validate expected MCP resource audience.
-   [ ] Validate expiration and not-before claims where present.
-   [ ] Validate required subject and client identity claims.
-   [ ] Map verified subject to the correct `app_users` identity.
-   [ ] Reject tokens from other Neon projects/branches.
-   [ ] Reject incorrect audience/resource.
-   [ ] Reject expired, malformed, revoked, or invalid tokens.
-   [ ] Do not assume a signing algorithm or claim exists until
    verified.
-   [ ] Cache signing keys safely and handle key rotation.
-   [ ] Ensure OAuth tokens cannot bypass Contexo Space grants.

## 5. OAuth discovery and protected-resource metadata

External MCP clients must discover the authorization server from the
protected MCP resource.

-   [ ] Implement OAuth protected-resource metadata at the correct path
    for the mounted MCP resource.
-   [ ] Verify the exact metadata path required by the MCP authorization
    specification and pinned FastMCP version.
-   [ ] Ensure the MCP authentication challenge advertises the correct
    metadata URL.
-   [ ] Publish the correct resource identifier and authorization-server
    URL.
-   [ ] Ensure the authorization server's discovery document is publicly
    accessible.
-   [ ] Ensure JWKS is publicly accessible where required.
-   [ ] Verify metadata uses exact public staging URLs.
-   [ ] Test discovery through the deployed proxy, not only in-process.
-   [ ] Verify the unauthenticated MCP response contains the appropriate
    OAuth challenge.
-   [ ] Resolve 404s, incorrect path prefixes, internal-host redirects,
    or issuer/resource mismatches.

## 6. Sign-in, consent, and Space authorization grants

### Sign-in and consent

Reuse the existing Contexo sign-in experience. Do not create a second
user account system.

-   [ ] Preserve and validate the OAuth authorization transaction
    through sign-in.
-   [ ] Return the user to the pending authorization after successful
    sign-in.
-   [ ] Build a consent screen identifying the requesting
    application/client.
-   [ ] Display requested permissions clearly.
-   [ ] Display the user's available Spaces.
-   [ ] Allow selection of the Spaces the client may access.
-   [ ] Provide explicit Allow and Deny actions.
-   [ ] Do not grant all Spaces by default.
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

-   [ ] Audit existing MCP token and authorization tables.
-   [x] Propose the minimal schema change for durable OAuth-to-Space
    grants.
-   [x] Ensure grants are owner-scoped and protected by RLS or
    equivalent trusted server-side controls.
-   [ ] Prevent clients from modifying their own approved Space list
    through tool arguments.
-   [ ] Prevent one client's grant from authorizing another client.
-   [ ] Do not silently add new Spaces to an existing grant.
-   [ ] Ensure removing a Space from a grant immediately blocks access.
-   [ ] Ensure removing user ownership/membership also blocks access.
-   [ ] Check grant revocation on every MCP request, not only at token
    issuance.
-   [ ] Test grant persistence across token refresh.

## 7. OAuth refresh and revocation

-   [ ] Verify how Neon Auth issues and refreshes tokens.
-   [ ] Use the authorization server's supported refresh flow.
-   [ ] Do not implement a second refresh-token issuer unnecessarily.
-   [ ] Ensure refreshed tokens retain identity and client association.
-   [ ] Ensure refresh does not silently expand Space permissions.
-   [ ] Enforce Contexo grant revocation on authenticated requests.
-   [ ] Ensure revocation blocks requests immediately, including
    requests with unexpired access tokens.
-   [ ] Test revoked client grants.
-   [ ] Test revoked user sessions where supported.
-   [ ] Test expired access tokens.
-   [ ] Test invalid refresh tokens.
-   [ ] Test replayed/invalid authorization codes.
-   [ ] Test PKCE validation using the supported flow.
-   [ ] Test logout and reauthorization behavior.

## 8. External MCP client setup

Use the exact callback/redirect URI displayed by each client during
setup. Do not hardcode a callback from an old document without checking
the current client UI and documentation.

### ChatGPT

-   [ ] Confirm the account/workspace supports remote MCP
    apps/connectors with the required capabilities.
-   [ ] Enable developer/connector features if required by the current
    product.
-   [ ] Add the public staging MCP endpoint.
-   [ ] Select OAuth if offered.
-   [ ] Use the exact redirect URI supplied by ChatGPT if registration
    requires it.
-   [ ] Complete Contexo sign-in.
-   [ ] Approve a limited set of test Spaces.
-   [ ] Confirm all four tools are discoverable and callable.
-   [ ] Test exact lookup, semantic query, multi-source question,
    context expansion, source details, and no-evidence behavior.
-   [ ] Confirm unapproved Spaces cannot be accessed.
-   [ ] Record tool calls, arguments, outputs, citations, and failures
    without recording secrets.

### Claude

-   [ ] Add Contexo as a remote MCP connector using the public staging
    endpoint.
-   [ ] Select OAuth if offered.
-   [ ] Use the exact redirect URI supplied by Claude if registration
    requires it.
-   [ ] Complete Contexo sign-in.
-   [ ] Approve a limited set of test Spaces.
-   [ ] Confirm all four tools are discoverable and callable.
-   [ ] Test exact lookup, semantic query, multi-source question,
    context expansion, source details, and no-evidence behavior.
-   [ ] Confirm unapproved Spaces cannot be accessed.
-   [ ] Record tool calls, arguments, outputs, citations, and failures
    without recording secrets.

### Client registration strategy

-   [ ] Prefer CIMD only after verifying support in the current client
    and authorization-server implementations.
-   [ ] Keep dynamic client registration disabled initially unless
    required.
-   [ ] If a client requires pre-registered OAuth credentials, register
    only verified official client details and callback URIs.
-   [ ] Store client secrets only in the appropriate server-side secret
    manager.
-   [ ] Never place confidential client secrets in frontend
    configuration.
-   [ ] Document the supported registration method separately for
    ChatGPT and Claude.

## 9. Security and isolation acceptance tests

Run against staging with restricted credentials and synthetic test
users/Spaces.

-   [ ] Unauthenticated MCP access is rejected.
-   [ ] Invalid token is rejected.
-   [ ] Expired token is rejected.
-   [ ] Wrong issuer is rejected.
-   [ ] Wrong audience/resource is rejected.
-   [ ] Token from another Neon branch/project is rejected.
-   [ ] User A can access only Spaces approved for the relevant client.
-   [ ] User A cannot access User B's Spaces.
-   [ ] Client cannot add arbitrary Space IDs to its grant.
-   [ ] Client cannot access a Space removed from its grant.
-   [ ] Revoking a grant blocks access immediately.
-   [ ] Removing user Space membership blocks access.
-   [ ] Search, evidence expansion, and source details enforce identical
    authorization.
-   [ ] Refresh does not restore revoked access.
-   [ ] Existing application authentication still works.
-   [ ] Existing RLS and restricted worker tests still pass.
-   [ ] No secrets, tokens, authorization codes, refresh tokens, or
    private content appear in logs.

## 10. Operations and cost checks

-   [ ] Confirm Railway service sizing and current plan limits for API
    and workers.
-   [ ] Confirm worker processes remain running as required.
-   [ ] Verify API and independent worker startup configuration prevents
    duplicate processing across dispatcher, extraction, storage broker,
    derivation, and legacy services.
-   [ ] Confirm deployments restart safely.
-   [ ] Avoid duplicating provider credentials and database connections
    unnecessarily.
-   [ ] Set reasonable resource limits and worker concurrency.
-   [ ] Monitor API/MCP latency, error rates, restarts, and memory.
-   [ ] Monitor Neon connection usage and database traffic.
-   [ ] Monitor object storage and extraction/embedding provider usage.
-   [ ] Configure alerts for repeated worker failures and API
    unavailability.
-   [ ] Document backup and recovery expectations before production.
-   [ ] Document secret rotation and compromised-credential revocation.

## 11. Final end-to-end acceptance test

A successful test follows this user journey:

- [ ] Open ChatGPT or Claude.
- [ ] Add Contexo using its public HTTPS MCP endpoint.
- [ ] Complete OAuth sign-in using an existing Contexo account.
- [ ] Select only the intended test Spaces on the Contexo consent screen.
- [ ] Complete the connection.
- [ ] Ask a question whose answer exists in a saved source.
- [ ] Confirm the model calls `search_space_knowledge`.
- [ ] Confirm returned evidence includes the correct source reference.
- [ ] Ask a follow-up requiring more context.
- [ ] Confirm the model calls `get_evidence_context` with the returned
    evidence reference.
- [ ] Ask for source metadata and confirm `get_source_details` works.
- [ ] Ask about an unapproved Space and confirm access is denied.
- [ ] Revoke the client's Contexo grant.
- [ ] Retry and confirm access is denied immediately.
- [ ] Repeat the successful flow with the other MCP client.

## 12. Production promotion checklist

Do not promote solely because local or disposable-branch tests pass.

-   [ ] Public staging hosting works over trusted HTTPS.
-   [ ] OAuth discovery works from outside the hosting network.
-   [ ] ChatGPT OAuth connection passes.
-   [ ] Claude OAuth connection passes.
-   [ ] All four tools pass with both clients.
-   [ ] Space consent and grant enforcement pass.
-   [ ] Token expiry, refresh, and revocation pass.
-   [ ] Cross-owner and wrong-Space tests pass.
-   [ ] Existing API regression suite passes.
-   [ ] Existing worker security and reliability tests pass.
-   [ ] Staging logs and monitoring show no credential leakage.
-   [ ] Migration and rollback plan reviewed.
-   [ ] Production secrets and database credentials provisioned
    separately.
-   [ ] Production deployment explicitly approved.
-   [ ] Production smoke test completed after deployment.

## 13. Required deliverables

At completion, update this TODO and provide:

- [ ] Hosting topology and actual staging URLs.
- [ ] Railway service inventory, commands, ports, and health checks.
- [ ] Vercel project and environment configuration summary.
- [ ] Neon Auth OAuth configuration and issuer/discovery details.
- [ ] MCP protected-resource metadata URL.
- [ ] OAuth consent and Space-grant implementation summary.
- [ ] Supported ChatGPT and Claude connection instructions.
- [ ] Test report for security, OAuth lifecycle, and MCP tool scenarios.
- [ ] Known limitations and unresolved failures.
- [ ] Production promotion and rollback plan.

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
- [ ] Test with real ChatGPT and Claude external connections.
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
- [ ] Public staging MCP endpoint is reachable over HTTPS.
- [ ] Worker services are healthy and use staging-only credentials.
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
