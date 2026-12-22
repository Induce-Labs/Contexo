# Self-hosted Better Auth cutover rehearsal

## Deployment targets

- Stable web origin: `https://contexo-seven.vercel.app` (the live Contexo project).
- API/MCP: `https://api-development-6311b4bd.up.railway.app/knowledge/mcp`.
- Database: existing Neon `development` branch, which backs the live app.
- OAuth callback: `https://contexo-seven.vercel.app/api/auth-prototype/callback/google`.

The staging prototype is the reference implementation. Keep the existing managed
issuer active until the separate web route, database schema, and migration
rehearsal have passed.

## Account inventory and migration

The read-only development audit found eight managed identities, seven verified
identities, six identities linked to application owners, six Google identities,
two credential identities, and seven Spaces. Counts overlap by sign-in method.
Both credential hashes have the expected scrypt salt/hash shape. One credential
identity is unverified and one is linked to an application owner.

1. Record the current Vercel deployment, Railway deployment and issuer
   configuration. Retain the managed Auth schema and session records.
2. Generate the destination schema from the pinned Better Auth version, using
   a restricted login with access only to the separate self-hosted auth schema.
3. In a single transaction, copy eligible verified identity records with
   identical primary IDs and existing Google provider account IDs. Copy only
   compatible credential hashes. Do not copy provider access or refresh tokens,
   old sessions, grants, or signing private keys. Reject conflicting identifiers.
4. Assert that the existing application owner IDs, Space associations, saved
   items, and provider connection ownership are identical before and after.
   Treat unverified identities separately and preserve their managed records.
5. Test a synthetic migrated credential with the pinned password verifier,
   and test an actual existing account through the new callback. Establish
   recovery for verified credential users before switching the issuer.
6. Keep new email/password signup disabled until an email delivery service
   supports verification. New verified Google users must get unique owner IDs,
   and workers must be enrolled using the existing owner fence only.

## Deployment and rollback

First deploy the additive auth routes with the existing login flow still
enabled. Check the new issuer metadata, Google callback, JWKS, client metadata
and resource binding. Retest wrong-issuer rejection, account isolation,
current-user API access and the full extension save.

Switch the frontend and API issuer together only after the checks succeed.
The development Railway project serves the live web application. Update
the live Vercel domain only as the final cutover. Users will need to sign in
again and reconnect ChatGPT and Claude to the new issuer.

For rollback, restore the recorded Vercel deployment and Railway issuer,
JWKS and API deployment. The existing managed Auth records stay available.
New users created after the cutover require an explicit reconciliation plan
before rolling back, so a rollback does not leave those users orphaned.
Do not drop either schema or replay staging worker-owner lists.

## Pending before activation

- Dedicated Google OAuth client and secret on the live Vercel project.
- Review the isolated prototype changes against current main and development.
- Rehearse identity copying and both token classes with synthetic fixtures.
- Verify the existing-account migration and rollback conditions.
