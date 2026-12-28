import { NextResponse } from "next/server";
import { callBackend, COOKIE, startSession } from "@/lib/backend";

export async function POST(request: Request) {
  const { email, password } = await request.json();
  const form = new URLSearchParams({ username: String(email), password: String(password) });
  return startSession(await callBackend("/auth/login", { method: "POST", body: form }));
}

export async function DELETE() {
  const response = new NextResponse(null, { status: 204 });
  response.cookies.delete(COOKIE);
  return response;
}
