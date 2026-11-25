const SESSION_KEY = "seap_session";

export const DEV_PRESETS = Object.freeze({
  tenantId: "11111111-1111-4111-8111-111111111111",
  student: Object.freeze({
    role: "STUDENT",
    subject: "S01",
    email: "s01@seap.local",
    user_id: "33333333-3333-4333-8333-333333333333",
  }),
  instructor: Object.freeze({
    role: "INSTRUCTOR",
    subject: "instructor-demo",
    email: "instructor@seap.local",
    user_id: "22222222-2222-4222-8222-222222222222",
  }),
  admin: Object.freeze({
    role: "ADMIN",
    subject: "admin-demo",
    email: "admin@seap.local",
    user_id: "44444444-4444-4444-8444-444444444444",
  }),
});

const BADGE_CLASS_MAP = Object.freeze({
  verified: "b-verified",
  finalized: "b-verified",
  adjudicated: "b-verified",
  proposed: "b-proposed",
  ready_for_review: "b-proposed",
  in_review: "b-proposed",
  accepted: "b-accepted",
  reviewed: "b-accepted",
  overridden: "b-overridden",
  needs_manual_alignment: "b-overridden",
  stale: "b-stale",
  rejected: "b-rejected",
  failed: "b-failed",
  dead_lettered: "b-failed",
  upload_invalid: "b-failed",
  uncertain: "b-uncertain",
  processing: "b-uncertain",
  verifying: "b-uncertain",
  uploading: "b-uncertain",
  abstained: "b-abstained",
  archived: "b-abstained",
});

export function getSession() {
  try {
    const raw = sessionStorage.getItem(SESSION_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function saveSession(session) {
  if (!session || typeof session !== "object" || typeof session.access_token !== "string") {
    throw new TypeError("Invalid SEAP session");
  }
  sessionStorage.setItem(SESSION_KEY, JSON.stringify(session));
  return session;
}

export function clearSession() {
  sessionStorage.removeItem(SESSION_KEY);
}

function redirectToExpiredLogin() {
  clearSession();
  const path = String(window.location?.pathname || "");
  if (path !== "/login" && path !== "/login.html") {
    window.location.assign("/login?reason=expired");
  }
}

export function requireRole(allowedRoles) {
  const session = getSession();
  const roles = Array.isArray(allowedRoles) ? allowedRoles : [allowedRoles];
  if (!session?.access_token || !session.me?.role) {
    window.location.assign("/login");
    return null;
  }
  if (!roles.includes(session.me.role)) {
    window.location.assign(session.me.role === "STUDENT" ? "/student" : "/reviewer");
    return null;
  }
  return session;
}

export function makeIdempotencyKey() {
  if (globalThis.crypto?.randomUUID) {
    return globalThis.crypto.randomUUID();
  }
  const bytes = new Uint8Array(16);
  globalThis.crypto.getRandomValues(bytes);
  return Array.from(bytes, (x) => x.toString(16).padStart(2, "0")).join("");
}

export function extractApiError(data, text, fallback) {
  if (data?.error?.message) {
    return data.error.code ? `${data.error.code}: ${data.error.message}` : data.error.message;
  }
  if (Array.isArray(data?.detail) && data.detail.length) {
    return data.detail
      .map((item) => item?.msg || JSON.stringify(item))
      .filter(Boolean)
      .join("; ");
  }
  return data?.detail || data?.message || text || fallback || "Request failed";
}

export async function apiRequest(
  path,
  { method = "GET", body, rawBody, contentType = "application/json", idempotencyKey, expectHtml = false } = {},
) {
  const headers = new Headers();
  const session = getSession();
  if (session?.access_token) {
    headers.set("Authorization", `Bearer ${session.access_token}`);
  }
  let payload;
  if (rawBody !== undefined) {
    payload = rawBody;
  } else if (body !== undefined) {
    headers.set("Content-Type", contentType);
    payload = contentType.includes("application/json") ? JSON.stringify(body) : body;
  }
  if (idempotencyKey) {
    headers.set("Idempotency-Key", idempotencyKey);
  }
  try {
    const response = await fetch(path, {
      method,
      headers,
      body: payload,
      credentials: "same-origin",
    });
    const text = await response.text();
    let data = null;
    if (!expectHtml && text) {
      try {
        data = JSON.parse(text);
      } catch {
        data = null;
      }
    }
    if (response.status === 401 && !String(path).startsWith("/api/v1/auth/dev-token")) {
      redirectToExpiredLogin();
    }
    return {
      ok: response.ok,
      status: response.status,
      data,
      text,
      headers: response.headers,
      error: response.ok ? null : extractApiError(data, text, response.statusText),
    };
  } catch (err) {
    return {
      ok: false,
      status: 0,
      data: null,
      text: "",
      headers: new Headers(),
      error: err?.message || "Network request failed",
    };
  }
}

export async function fetchAudioBlobUrl(submissionId) {
  const session = getSession();
  if (!session?.access_token) {
    throw new Error("Authentication required");
  }
  const response = await fetch(`/api/v1/submissions/${encodeURIComponent(submissionId)}/audio`, {
    headers: { Authorization: `Bearer ${session.access_token}` },
    credentials: "same-origin",
  });
  if (response.status === 401) {
    redirectToExpiredLogin();
  }
  if (!response.ok) {
    throw new Error(`Audio request failed (${response.status})`);
  }
  return URL.createObjectURL(await response.blob());
}

export function formatMs(ms) {
  const raw = Number(ms);
  const safe = Number.isFinite(raw) ? Math.max(0, raw) : 0;
  const totalSec = Math.floor(safe / 1000);
  const minutes = String(Math.floor(totalSec / 60)).padStart(2, "0");
  const seconds = String(totalSec % 60).padStart(2, "0");
  const millis = String(Math.floor(safe % 1000)).padStart(3, "0");
  return `${minutes}:${seconds}.${millis}`;
}

export function badgeClassFor(status) {
  const key = String(status || "").trim().toLowerCase();
  return BADGE_CLASS_MAP[key] || "badge";
}

export function createEl(tag, opts = {}, ...children) {
  const el = document.createElement(tag);
  if (opts.id !== undefined && opts.id !== null) {
    el.id = String(opts.id);
  }
  if (opts.className) {
    el.className = String(opts.className);
  }
  if (opts.text !== undefined) {
    el.textContent = String(opts.text);
  }
  if (opts.title !== undefined && opts.title !== null) {
    el.title = String(opts.title);
  }
  if (opts.type !== undefined && opts.type !== null) {
    el.type = String(opts.type);
  }
  if (opts.href !== undefined && opts.href !== null) {
    el.setAttribute("href", String(opts.href));
  }
  if (opts.value !== undefined && opts.value !== null) {
    el.value = String(opts.value);
  }
  if (opts.hidden !== undefined) {
    el.hidden = Boolean(opts.hidden);
  }
  if (opts.disabled !== undefined) {
    el.disabled = Boolean(opts.disabled);
  }
  if (opts.checked !== undefined) {
    el.checked = Boolean(opts.checked);
  }
  if (opts.dataset && typeof opts.dataset === "object") {
    for (const [k, v] of Object.entries(opts.dataset)) {
      if (v !== undefined && v !== null) {
        el.dataset[k] = String(v);
      }
    }
  }
  if (opts.attrs && typeof opts.attrs === "object") {
    for (const [k, v] of Object.entries(opts.attrs)) {
      if (v === undefined || v === null) continue;
      if (k.startsWith("aria-")) {
        el.setAttribute(k, String(v));
      } else if (v === false) {
        continue;
      } else if (v === true) {
        el.setAttribute(k, "");
      } else {
        el.setAttribute(k, String(v));
      }
    }
  }
  if (opts.on && typeof opts.on === "object") {
    for (const [k, fn] of Object.entries(opts.on)) {
      if (typeof fn === "function") {
        el.addEventListener(k, fn);
      }
    }
  }
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return el;
}

export function clearNode(el) {
  while (el.firstChild) {
    el.removeChild(el.firstChild);
  }
  return el;
}
