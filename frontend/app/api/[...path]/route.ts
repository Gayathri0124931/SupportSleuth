// Passes every other /api request to FastAPI and adds the token from the cookie.
import type { NextRequest } from "next/server";
import { callBackend, COOKIE } from "@/lib/backend";

async function forward(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const { path } = await context.params;
  const token = request.cookies.get(COOKIE)?.value;
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await callBackend(
    `/${path.map(encodeURIComponent).join("/")}${request.nextUrl.search}`,
    {
      method: request.method,
      headers,
      body: request.method === "GET" ? undefined : await request.text(),
    },
  );
  return new Response(response.status === 204 ? null : await response.text(), {
    status: response.status,
    headers: { "Content-Type": response.headers.get("Content-Type") ?? "application/json" },
  });
}

export { forward as GET, forward as POST };
