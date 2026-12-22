import assert from "node:assert/strict";
import { createHash, randomBytes } from "node:crypto";
import { DatabaseSync } from "node:sqlite";
import { betterAuth } from "better-auth";
import { getMigrations } from "better-auth/db/migration";
import { oauthProviderAuthServerMetadata } from "@better-auth/oauth-provider";
import { prototypeOptions, prototypeBasePath, stagingMcpResource } from "../src/lib/auth/prototype-options.ts";
import { signedOAuthQuery } from "../src/lib/auth/signed-oauth-query.ts";

const live = process.argv.includes("--live-config");
const baseURL = live ? "https://contexo-seven.vercel.app" : "https://contexo-staging.vercel.app";
const resource = live ? "https://api-development-6311b4bd.up.railway.app/knowledge/mcp" : stagingMcpResource;
const db = new DatabaseSync(":memory:");
try {
  const options = prototypeOptions({
    baseURL,
    resource,
    database: db,
    secret: randomBytes(32).toString("hex"),
    google: { clientId: "fixture.apps.googleusercontent.com", clientSecret: "fixture-only" },
  });
  const migration = await getMigrations(options);
  await migration.runMigrations();
  const auth = betterAuth(options);
  const send = (path, body, cookie) => auth.handler(new Request(new URL(prototypeBasePath + path, baseURL), {
    method: body ? "POST" : "GET",
    headers: {
      origin: baseURL,
      "content-type": body instanceof URLSearchParams ? "application/x-www-form-urlencoded" : "application/json",
      ...(cookie ? { cookie } : {}),
    },
    body: body instanceof URLSearchParams ? body : body ? JSON.stringify(body) : undefined,
  }));

  const response = await send("/sign-in/social", { provider: "google", disableRedirect: true });
  assert.equal(response.status, 200);
  const location = new URL((await response.json()).url);
  assert.equal(location.hostname, "accounts.google.com");
  assert.equal(location.searchParams.get("redirect_uri"), baseURL + prototypeBasePath + "/callback/google");

  const request = new Request(baseURL + "/.well-known/oauth-authorization-server" + prototypeBasePath);
  const discovery = await oauthProviderAuthServerMetadata(auth)(request);
  assert.equal(discovery.status, 200);
  const metadata = await discovery.json();
  assert.equal(metadata.issuer, baseURL + prototypeBasePath);
  assert.equal(metadata.authorization_endpoint, baseURL + prototypeBasePath + "/oauth2/authorize");
  assert.equal(metadata.token_endpoint, baseURL + prototypeBasePath + "/oauth2/token");
  assert.equal(metadata.client_id_metadata_document_supported, true);
  assert.equal(metadata.registration_endpoint, undefined);

  const blockedSignup = await send("/sign-up/email", {
    name: "Synthetic staging user", email: "synthetic@example.invalid", password: "test-password-only",
  });
  assert.ok(blockedSignup.status >= 400);

  const existingSubject = "48bfda71-4a56-4432-a6e3-6971c21315f3";
  const existingEmail = "existing-staging@example.invalid";
  const existingPassword = "fixture-password-only";
  const context = await auth.$context;
  const now = new Date();
  await context.adapter.create({
    model: "user",
    forceAllowId: true,
    data: { id: existingSubject, email: existingEmail, emailVerified: true, name: "Existing fixture", createdAt: now, updatedAt: now },
  });
  await context.internalAdapter.linkAccount({
    userId: existingSubject,
    accountId: existingSubject,
    providerId: "credential",
    password: await context.password.hash(existingPassword),
  });
  const login = await send("/sign-in/email", { email: existingEmail, password: existingPassword });
  assert.equal(login.status, 200);
  assert.equal((await login.json()).user.id, existingSubject);
  const cookie = login.headers.getSetCookie().map((value) => value.split(";", 1)[0]).join("; ");
  const session = await send("/get-session", undefined, cookie);
  assert.equal(session.status, 200);
  assert.equal((await session.json()).user.id, existingSubject);
  const webToken = await send("/token", undefined, cookie);
  assert.equal(webToken.status, 200);
  const webClaims = JSON.parse(Buffer.from((await webToken.json()).token.split(".")[1], "base64url"));
  assert.equal(webClaims.iss, baseURL + prototypeBasePath);
  assert.equal(webClaims.aud, baseURL);
  assert.equal(webClaims.sub, existingSubject);

  const callback = "https://example.invalid/oauth/callback";
  const registered = await auth.api.adminCreateOAuthClient({ headers: new Headers({ cookie }), body: {
    client_name: "Local OAuth fixture",
    redirect_uris: [callback],
    scope: "openid offline_access",
    resources: [resource],
    grant_types: ["authorization_code", "refresh_token"],
    token_endpoint_auth_method: "none",
    require_pkce: true,
  } });
  const verifier = randomBytes(32).toString("base64url");
  const authQuery = new URLSearchParams({
    client_id: registered.client_id,
    redirect_uri: callback,
    response_type: "code",
    scope: "openid offline_access",
    resource,
    state: randomBytes(16).toString("hex"),
    code_challenge: createHash("sha256").update(verifier).digest("base64url"),
    code_challenge_method: "S256",
  });
  const authorize = await send("/oauth2/authorize?" + authQuery, undefined, cookie);
  assert.equal(authorize.status, 302);
  const accountUrl = new URL(authorize.headers.get("location"), baseURL);
  assert.equal(accountUrl.pathname, "/auth/mcp-sign-in");
  const accountChoice = await send("/oauth2/continue", {
    selected: true, oauth_query: signedOAuthQuery(accountUrl.search),
  }, cookie);
  assert.equal(accountChoice.status, 200);
  const accountChoiceData = await accountChoice.json();
  const consentUrl = new URL(accountChoiceData.url ?? accountChoiceData.uri, baseURL);
  assert.equal(consentUrl.pathname, "/auth/mcp-consent");
  const consent = await send("/oauth2/consent", { accept: true, oauth_query: consentUrl.search.slice(1) }, cookie);
  assert.equal(consent.status, 200);
  const consentResult = await consent.json();
  const approved = new URL(consentResult.uri ?? consentResult.url ?? consentResult.redirect_uri);
  assert.equal(approved.origin + approved.pathname, callback);
  assert.equal(approved.searchParams.get("state"), authQuery.get("state"));
  const token = await send("/oauth2/token", new URLSearchParams({
    grant_type: "authorization_code",
    code: approved.searchParams.get("code"),
    client_id: registered.client_id,
    redirect_uri: callback,
    code_verifier: verifier,
    resource,
  }));
  assert.equal(token.status, 200);
  const exchanged = await token.json();
  assert.ok(exchanged.refresh_token);
  const claims = JSON.parse(Buffer.from(exchanged.access_token.split(".")[1], "base64url"));
  assert.equal(claims.iss, baseURL + prototypeBasePath);
  assert.equal(claims.sub, existingSubject);
  assert.ok([claims.aud].flat().includes(resource));
  assert.equal(claims.client_id ?? claims.azp, registered.client_id);
  const reconnectQuery = new URLSearchParams(authQuery);
  reconnectQuery.set("state", randomBytes(16).toString("hex"));
  const reconnect = await send("/oauth2/authorize?" + reconnectQuery, undefined, cookie);
  assert.equal(reconnect.status, 302);
  assert.equal(new URL(reconnect.headers.get("location"), baseURL).pathname, "/auth/mcp-sign-in");
  const refresh = await send("/oauth2/token", new URLSearchParams({
    grant_type: "refresh_token", refresh_token: exchanged.refresh_token, client_id: registered.client_id, resource,
  }));
  assert.equal(refresh.status, 200);
  assert.ok((await refresh.json()).access_token);

  const selectQuery = new URLSearchParams(authQuery);
  selectQuery.set("prompt", "select_account consent");
  const select = await send("/oauth2/authorize?" + selectQuery, undefined, cookie);
  const selectUrl = new URL(select.headers.get("location"), baseURL);
  assert.equal(selectUrl.pathname, "/auth/mcp-sign-in");
  const continued = await send("/oauth2/continue", { selected: true, oauth_query: selectUrl.search.slice(1) }, cookie);
  assert.equal(continued.status, 200);
  const continuedData = await continued.json();
  assert.equal(new URL(continuedData.url ?? continuedData.uri, baseURL).pathname, "/auth/mcp-consent");

  const freshQuery = new URLSearchParams(authQuery);
  freshQuery.set("prompt", "login consent");
  const fresh = await send("/oauth2/authorize?" + freshQuery, undefined, cookie);
  const freshUrl = new URL(fresh.headers.get("location"), baseURL);
  assert.equal(freshUrl.pathname, "/auth/mcp-sign-in");
  const googleStart = await send("/sign-in/social", {
    provider: "google", disableRedirect: true, oauth_query: signedOAuthQuery(freshUrl.search),
    additionalParams: { prompt: "select_account" },
    callbackURL: freshUrl.href, errorCallbackURL: freshUrl.href,
  });
  assert.equal(googleStart.status, 200);
  const googleDestination = new URL((await googleStart.json()).url);
  assert.equal(googleDestination.origin, "https://accounts.google.com");
  assert.equal(googleDestination.searchParams.get("prompt"), "select_account");
  const expired = new URLSearchParams(freshUrl.search);
  expired.set("exp", "1");
  assert.throws(() => signedOAuthQuery(expired.toString()), /expired/);
  const freshLogin = await send("/sign-in/email", { email: existingEmail, password: existingPassword, oauth_query: freshUrl.search.slice(1) });
  assert.equal(freshLogin.status, 200);
  const freshData = await freshLogin.json();
  assert.equal(new URL(freshData.url ?? freshData.uri, baseURL).pathname, "/auth/mcp-consent");

  const rejectedClient = await send("/oauth2/authorize?" + new URLSearchParams({
    client_id: "https://unknown.example/client.json",
    redirect_uri: "https://unknown.example/callback",
    response_type: "code",
    scope: "openid",
  }));
  assert.ok(rejectedClient.status >= 400);
  console.log("Passed: isolated schema, Google callback on Vercel, OAuth discovery, closed password signup, existing fixture retaining its ID, separate web and OAuth token audiences, PKCE consent and token exchange, and rejection of unknown client metadata.");
} finally {
  db.close();
}
