import { oauthProviderOpenIdConfigMetadata } from "@better-auth/oauth-provider";
import { getStagingAuthPrototype } from "@/lib/auth/prototype-server";

export function GET(request: Request) {
  const auth = getStagingAuthPrototype(request);
  return auth ? oauthProviderOpenIdConfigMetadata(auth)(request) : new Response(null, { status: 404 });
}
