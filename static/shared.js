export const byId = (id) => document.getElementById(id);

export async function api(path, options = {}) {
  const { body, ...rest } = options;
  const headers = { "X-Policy-Desk": "1" };
  if (body && !(body instanceof FormData)) headers["Content-Type"] = "application/json";
  const requestBody = headers["Content-Type"] ? JSON.stringify(body) : body;
  const response = await fetch(path, { ...rest, body: requestBody, headers });
  if (response.status === 204) return null;
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(typeof data.detail === "string" ? data.detail : "Check the values you entered and try again.");
    error.status = response.status;
    throw error;
  }
  return data;
}

export function element(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}
