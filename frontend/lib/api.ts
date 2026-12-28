export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

export async function api<T>(path: string, body?: unknown, method?: string): Promise<T> {
  const response = await fetch(`/api${path}`, {
    method: method ?? (body === undefined ? "GET" : "POST"),
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    // FastAPI sends a string for its own errors and a list for invalid input.
    const detail = data?.detail;
    const message = Array.isArray(detail) ? detail[0]?.msg?.replace(/^Value error, /, "") : detail;
    throw new ApiError(message ?? "Something went wrong. Please try again.", response.status);
  }
  return data as T;
}
