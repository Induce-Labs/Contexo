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
                          service(s)              extraction and
                                                  derivation jobs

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

### Hosting tasks

-   [ ] Review deployment requirements, process entry points, ports,
    health checks, and environment variables.
-   [ ] Confirm which services must run continuously and which can be
    scheduled or scaled independently.
-   [ ] Create a Vercel staging project for Next.js.
-   [ ] Create a Railway staging project for FastAPI.
-   [ ] Create separate Railway services for dispatcher, scoped
    processors, and legacy workers where required by the current
    architecture.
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

-   [ ] Create/select a disposable Neon branch derived from the intended
    development baseline.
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

### Configuration

Review the repository's actual environment variable names. The following
illustrates the intended values; do not copy placeholders literally.

``` env
MCP_ENABLED=true
RLS_ENABLED=true
MCP_PUBLIC_URL=https://<actual-staging-api-host>/knowledge/mcp
DATABASE_API_URL=<restricted-disposable-branch-connection>
```

-   [ ] Confirm MCP_PUBLIC_URL is externally reachable, not an internal
    service URL.
-   [ ] Confirm MCP is mounted at `/knowledge/mcp`.
-   [ ] Confirm Streamable HTTP transport and intended stateless/session
    behavior.
-   [ ] Confirm HTTPS is valid and trusted.
-   [ ] Confirm the proxy does not buffer, rewrite, or break streaming
    requests.
-   [ ] Confirm authorization headers reach FastMCP unchanged.
-   [ ] Handle unexpected Host headers and origins safely.
-   [ ] Configure CORS and origin checks for actual clients and the web
    app; avoid unnecessary permissive wildcards.

### Public endpoint checks

-   [ ] Public health endpoint responds successfully.
-   [ ] Public readiness endpoint responds successfully.
-   [ ] MCP endpoint is reachable over HTTPS.
-   [ ] MCP initialization succeeds using an MCP-compatible client.
-   [ ] Unauthenticated protected MCP requests are rejected.
-   [ ] Authenticated MCP requests can list authorized Spaces.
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

### OAuth implementation tasks

-   [ ] Read current official Neon Auth OAuth Provider documentation.
-   [ ] Confirm plugin support for the current Neon Auth configuration
    and plan.
-   [ ] Enable/configure the plugin on staging only.
-   [ ] Evaluate Client ID Metadata Documents (CIMD) support for ChatGPT
    and Claude.
-   [ ] Keep dynamic client registration disabled initially unless a
    tested client requires it.
-   [ ] Confirm the exact staging issuer URL.
-   [ ] Confirm authorization-server metadata and JWKS URLs.
-   [ ] Confirm the actual access-token format and claims.
-   [ ] Configure the MCP protected resource identifier/audience to
    match the exact public MCP resource.
-   [ ] Implement FastMCP OAuth integration using APIs supported by the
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
-   [ ] Propose the minimal schema change for durable OAuth-to-Space
    grants.
-   [ ] Ensure grants are owner-scoped and protected by RLS or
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
    implemented, locally tested, staging verified, and production
    verified.
