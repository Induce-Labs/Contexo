import { auth } from "@/lib/auth/server";
import { limitManagedSignIn } from "@/lib/auth/sign-in-limit";

const handlers = auth.handler();

export const { GET, PUT, PATCH, DELETE } = handlers;
export const POST = limitManagedSignIn(handlers.POST);
