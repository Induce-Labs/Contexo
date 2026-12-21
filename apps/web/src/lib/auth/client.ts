"use client";

import { createAuthClient } from "@neon/auth/next";
import { createAuthClient as createSelfHostedClient } from "better-auth/react";
import { oauthProviderClient } from "@better-auth/oauth-provider/client";

export const usesAuthPrototype = process.env.NEXT_PUBLIC_CONTEXO_AUTH_PROTOTYPE === "1";
export const managedAuthClient = createAuthClient();
export const authClient = usesAuthPrototype
  ? createSelfHostedClient({ basePath: "/api/auth-prototype", plugins: [oauthProviderClient()] })
  : managedAuthClient;
