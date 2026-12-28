import { callBackend, startSession } from "@/lib/backend";

export async function POST(request: Request) {
  return startSession(
    await callBackend("/auth/register", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: await request.text(),
    }),
  );
}
