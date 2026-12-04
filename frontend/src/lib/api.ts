// API client for ClaimWard.
//
// Authentication rides on the HttpOnly session cookie set by `/auth/login`,
// which is why every request sends `credentials: "include"`. The cookie is
// deliberately the *only* place the token lives: `get_current_user` accepts a
// Bearer header too, but mirroring the JWT into localStorage would hand it to
// any successful XSS on the page, which is exactly what HttpOnly exists to
// prevent. A redundant copy in reachable storage is a vulnerability, not a
// fallback.

const API_BASE = "/api";

export async function apiFetch<T>(
  endpoint: string,
  options: RequestInit = {}
): Promise<T> {
  const response = await fetch(`${API_BASE}${endpoint}`, {
    ...options,
    headers: new Headers(options.headers || {}),
    credentials: "include",
  });

  if (!response.ok) {
    throw new Error(await errorMessage(response));
  }

  // 204, or any empty body: `response.json()` would throw on the empty string,
  // turning a successful DELETE into a failure the caller reports to the user.
  if (response.status === 204) return undefined as T;
  const body = await response.text();
  if (!body) return undefined as T;

  return JSON.parse(body) as T;
}

/** FastAPI's `detail`, reduced to one sentence fit to show a person. */
async function errorMessage(response: Response): Promise<string> {
  const fallback =
    response.status === 401
      ? "Your session has expired. Please sign in again."
      : response.status >= 500
      ? "Something went wrong at our end. Please try again."
      : response.statusText || "An unexpected error occurred.";

  let payload: unknown;
  try {
    payload = JSON.parse(await response.text());
  } catch {
    return fallback;
  }

  const detail = (payload as { detail?: unknown; message?: unknown })?.detail
    ?? (payload as { message?: unknown })?.message;

  if (typeof detail === "string" && detail.trim()) return detail;

  // A 422 from pydantic returns a list of field errors. Surface the first
  // message rather than `JSON.stringify`-ing the whole validation object at
  // the customer, which is what the previous version did.
  if (Array.isArray(detail)) {
    const first = detail.find(
      (entry) => typeof entry?.msg === "string" && entry.msg.trim()
    );
    if (first) return first.msg as string;
  }

  return fallback;
}
