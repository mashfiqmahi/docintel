const BASE = process.env.NEXT_PUBLIC_API || "http://localhost:8000";

export const getToken = () =>
  typeof window !== "undefined" ? localStorage.getItem("token") : null;

export async function api(path, { json, ...opts } = {}) {
  const headers = { ...(opts.headers || {}) };
  const t = getToken();
  if (t) headers.Authorization = `Token ${t}`;
  if (json) {
    headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(json);
  }
  const r = await fetch(BASE + path, { ...opts, headers });
  if (r.status === 401 && t) {
    localStorage.removeItem("token");
    window.location.href = "/";
    throw new Error("Session expired");
  }
  const data = await r.json().catch(() => null);
  if (!r.ok) throw new Error(data?.error || data?.detail || r.statusText);
  return data;
}
