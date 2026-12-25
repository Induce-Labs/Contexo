import { auth } from "@/lib/auth/server";
import { getStagingAuthPrototype } from "@/lib/auth/prototype-server";
import { NextResponse, type NextRequest } from "next/server";

const managedMiddleware = auth.middleware({
  loginUrl: "/auth/sign-in",
});

export default async function proxy(request: NextRequest) {
  const selfHosted = process.env.NEXT_PUBLIC_CONTEXO_AUTH_PROTOTYPE === "1"
    ? getStagingAuthPrototype(request) : null;
  if (!selfHosted) return managedMiddleware(request);
  const session = await selfHosted.api.getSession({ headers: request.headers });
  if (session?.user.emailVerified) return NextResponse.next();
  const signIn = new URL("/auth/sign-in", request.nextUrl.origin);
  signIn.searchParams.set("next", request.nextUrl.pathname + request.nextUrl.search);
  return NextResponse.redirect(signIn);
}

export const config = {
  matcher: [
    "/categories",
    "/categories/:path*",
    "/spaces",
    "/spaces/:path*",
    "/brain",
    "/brain/:path*",
    "/recents",
    "/recents/:path*",
    "/connections",
    "/connections/:path*",
    "/search",
    "/search/:path*",
  ],
};
