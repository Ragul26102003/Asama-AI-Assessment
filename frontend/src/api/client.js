/**
 * Shared HTTP client for communicating with the FastAPI backend.
 * Throws explicit Errors with backend `detail` messages rather than masking failures.
 */
export async function apiFetch(path, options = {}) {
  const { apiKey, adminKey, headers = {}, body, ...rest } = options;

  const mergedHeaders = {
    ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
    ...(apiKey ? { "X-API-Key": apiKey } : {}),
    ...(adminKey ? { "X-Admin-Key": adminKey } : {}),
    ...headers,
  };

  const response = await fetch(path, {
    ...rest,
    headers: mergedHeaders,
    body: body !== undefined ? (typeof body === "string" ? body : JSON.stringify(body)) : undefined,
  });

  const text = await response.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = { detail: text };
    }
  }

  if (!response.ok) {
    const message =
      (data && (data.detail || data.message)) ||
      `Request failed with HTTP ${response.status}`;
    const err = new Error(message);
    err.status = response.status;
    err.payload = data;
    throw err;
  }

  return data;
}
