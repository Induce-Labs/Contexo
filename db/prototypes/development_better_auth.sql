-- Self-hosted auth rollout. Generated from Better Auth 1.7.28 against an empty PostgreSQL schema.
-- Apply only to the development branch backing the live site. Provision runtime privileges separately.
create schema if not exists "contexo_auth_prototype";

create table "contexo_auth_prototype"."user" ("id" text not null primary key, "name" text not null, "email" text not null unique, "emailVerified" boolean not null, "image" text, "createdAt" timestamptz default CURRENT_TIMESTAMP not null, "updatedAt" timestamptz default CURRENT_TIMESTAMP not null);

create table "contexo_auth_prototype"."session" ("id" text not null primary key, "expiresAt" timestamptz not null, "token" text not null unique, "createdAt" timestamptz default CURRENT_TIMESTAMP not null, "updatedAt" timestamptz not null, "ipAddress" text, "userAgent" text, "userId" text not null references "contexo_auth_prototype"."user" ("id") on delete cascade);

create table "contexo_auth_prototype"."account" ("id" text not null primary key, "accountId" text not null, "providerId" text not null, "userId" text not null references "contexo_auth_prototype"."user" ("id") on delete cascade, "accessToken" text, "refreshToken" text, "idToken" text, "accessTokenExpiresAt" timestamptz, "refreshTokenExpiresAt" timestamptz, "scope" text, "password" text, "createdAt" timestamptz default CURRENT_TIMESTAMP not null, "updatedAt" timestamptz not null);

create table "contexo_auth_prototype"."verification" ("id" text not null primary key, "identifier" text not null, "value" text not null, "expiresAt" timestamptz not null, "createdAt" timestamptz default CURRENT_TIMESTAMP not null, "updatedAt" timestamptz default CURRENT_TIMESTAMP not null);

create table "contexo_auth_prototype"."jwks" ("id" text not null primary key, "publicKey" text not null, "privateKey" text not null, "createdAt" timestamptz not null, "expiresAt" timestamptz, "alg" text, "crv" text);

create table "contexo_auth_prototype"."oauthClient" ("id" text not null primary key, "clientId" text not null unique, "clientSecret" text, "clientDiscoveryId" text, "disabled" boolean, "skipConsent" boolean, "enableEndSession" boolean, "subjectType" text, "scopes" jsonb, "clientCredentialsScopes" jsonb, "userId" text references "contexo_auth_prototype"."user" ("id") on delete cascade, "createdAt" timestamptz, "updatedAt" timestamptz, "name" text, "uri" text, "icon" text, "contacts" jsonb, "tos" text, "policy" text, "softwareId" text, "softwareVersion" text, "softwareStatement" text, "redirectUris" jsonb not null, "postLogoutRedirectUris" jsonb, "backchannelLogoutUri" text, "backchannelLogoutSessionRequired" boolean, "tokenEndpointAuthMethod" text, "applicationType" text, "jwks" text, "jwksUri" text, "grantTypes" jsonb, "responseTypes" jsonb, "requirePKCE" boolean, "dpopBoundAccessTokens" boolean, "referenceId" text, "metadata" jsonb);

create table "contexo_auth_prototype"."oauthResource" ("id" text not null primary key, "identifier" text not null unique, "name" text not null, "accessTokenTtl" integer, "refreshTokenTtl" integer, "signingAlgorithm" text, "signingKeyId" text, "allowedScopes" jsonb, "customClaims" jsonb, "dpopBoundAccessTokensRequired" boolean, "disabled" boolean, "createdAt" timestamptz, "updatedAt" timestamptz, "policyVersion" integer, "metadata" jsonb);

create table "contexo_auth_prototype"."oauthClientResource" ("id" text not null primary key, "clientId" text not null references "contexo_auth_prototype"."oauthClient" ("clientId") on delete cascade, "resourceId" text not null references "contexo_auth_prototype"."oauthResource" ("identifier") on delete cascade, "metadata" jsonb, "createdAt" timestamptz);

create table "contexo_auth_prototype"."oauthRefreshToken" ("id" text not null primary key, "token" text not null unique, "clientId" text not null references "contexo_auth_prototype"."oauthClient" ("clientId") on delete cascade, "sessionId" text references "contexo_auth_prototype"."session" ("id") on delete set null, "userId" text not null references "contexo_auth_prototype"."user" ("id") on delete cascade, "referenceId" text, "authorizationCodeId" text, "resources" jsonb, "requestedUserInfoClaims" jsonb, "expiresAt" timestamptz not null, "createdAt" timestamptz not null, "revoked" timestamptz, "rotatedAt" timestamptz, "rotationReplayResponse" text, "rotationReplayExpiresAt" timestamptz, "authTime" timestamptz, "confirmation" jsonb, "scopes" jsonb not null);

create table "contexo_auth_prototype"."oauthAccessToken" ("id" text not null primary key, "token" text not null unique, "clientId" text not null references "contexo_auth_prototype"."oauthClient" ("clientId") on delete cascade, "sessionId" text references "contexo_auth_prototype"."session" ("id") on delete set null, "userId" text references "contexo_auth_prototype"."user" ("id") on delete cascade, "referenceId" text, "authorizationCodeId" text, "resources" jsonb, "requestedUserInfoClaims" jsonb, "refreshId" text references "contexo_auth_prototype"."oauthRefreshToken" ("id") on delete cascade, "expiresAt" timestamptz not null, "createdAt" timestamptz not null, "revoked" timestamptz, "confirmation" jsonb, "scopes" jsonb not null);

create table "contexo_auth_prototype"."oauthConsent" ("id" text not null primary key, "clientId" text not null references "contexo_auth_prototype"."oauthClient" ("clientId") on delete cascade, "userId" text references "contexo_auth_prototype"."user" ("id") on delete cascade, "referenceId" text, "resources" jsonb, "requestedUserInfoClaims" jsonb, "scopes" jsonb not null, "createdAt" timestamptz not null, "updatedAt" timestamptz not null);

create table "contexo_auth_prototype"."oauthClientAssertion" ("id" text not null primary key, "expiresAt" timestamptz not null);

create index "session_userId_idx" on "contexo_auth_prototype"."session" ("userId");

create index "account_userId_idx" on "contexo_auth_prototype"."account" ("userId");

create index "verification_identifier_idx" on "contexo_auth_prototype"."verification" ("identifier");

create index "oauthClient_userId_idx" on "contexo_auth_prototype"."oauthClient" ("userId");

create index "oauthClientResource_clientId_idx" on "contexo_auth_prototype"."oauthClientResource" ("clientId");

create index "oauthClientResource_resourceId_idx" on "contexo_auth_prototype"."oauthClientResource" ("resourceId");

create index "oauthRefreshToken_clientId_idx" on "contexo_auth_prototype"."oauthRefreshToken" ("clientId");

create index "oauthRefreshToken_sessionId_idx" on "contexo_auth_prototype"."oauthRefreshToken" ("sessionId");

create index "oauthRefreshToken_userId_idx" on "contexo_auth_prototype"."oauthRefreshToken" ("userId");

create index "oauthRefreshToken_authorizationCodeId_idx" on "contexo_auth_prototype"."oauthRefreshToken" ("authorizationCodeId");

create index "oauthAccessToken_clientId_idx" on "contexo_auth_prototype"."oauthAccessToken" ("clientId");

create index "oauthAccessToken_sessionId_idx" on "contexo_auth_prototype"."oauthAccessToken" ("sessionId");

create index "oauthAccessToken_userId_idx" on "contexo_auth_prototype"."oauthAccessToken" ("userId");

create index "oauthAccessToken_authorizationCodeId_idx" on "contexo_auth_prototype"."oauthAccessToken" ("authorizationCodeId");

create index "oauthAccessToken_refreshId_idx" on "contexo_auth_prototype"."oauthAccessToken" ("refreshId");

create index "oauthConsent_clientId_idx" on "contexo_auth_prototype"."oauthConsent" ("clientId");

create index "oauthConsent_userId_idx" on "contexo_auth_prototype"."oauthConsent" ("userId");

create unique index "oauthClientResource_clientId_resourceId_uidx" on "contexo_auth_prototype"."oauthClientResource" ("clientId", "resourceId");
