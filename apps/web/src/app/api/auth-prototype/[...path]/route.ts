import { getStagingAuthPrototype } from "@/lib/auth/prototype-server";

export function GET(request: Request) {
  return getStagingAuthPrototype(request)?.handler(request) ?? new Response(null, { status: 404 });
}

export const POST = GET;
