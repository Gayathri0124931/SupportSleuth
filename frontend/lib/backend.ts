// Server-side only. The browser talks to Next.js, and Next.js talks to FastAPI. The login
// token lives in an httpOnly cookie, so scripts in the page can never read it.
import { NextResponse } from "next/server";

export const BACKEND_URL = process.env.BACKEND_URL ?? "http://localhost:8000";
export const COOKIE = "supportsleuth_token";

export async function callBackend(path: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(`${BACKEND_URL}${path}`, { ...init, cache: "no-store" });
  } catch {
    return Response.json(
      { detail: "The server is not reachable. Check that the backend is running." },
      { status: 502 },
    );
  }
}

/** Turns a login answer from FastAPI into a cookie, and returns only the user. */
export async function startSession(response: Response): Promise<NextResponse> {
  const body = await response.json();
  if (!response.ok) return NextResponse.json(body, { status: response.status });
  const result = NextResponse.json(body.user);
  result.cookies.set(COOKIE, body.access_token, {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.COOKIE_SECURE === "true",
    path: "/",
    maxAge: 60 * 60,
  });
  return result;
}
