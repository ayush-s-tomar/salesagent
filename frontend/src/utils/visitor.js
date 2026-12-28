// Anonymous visitor id: a random id kept in localStorage and sent with every API request
// so the backend can keep each browser's leads separate. It is not a login. Clearing site
// data or using a private window creates a new id (an empty workspace).

const KEY = 'salesagent_visitor_id';
const API = process.env.REACT_APP_API_URL || '';
const VALID = /^[A-Za-z0-9_-]{16,64}$/;

let memoryId = null; // used only when localStorage is blocked

export function newVisitorId() {
  const bytes = new Uint8Array(16);
  const c = typeof window !== 'undefined' ? (window.crypto || window.msCrypto) : null;
  if (c && c.getRandomValues) {
    c.getRandomValues(bytes);
  } else {
    // Old browsers and test environments only. Real browsers always take the branch above.
    for (let i = 0; i < bytes.length; i += 1) bytes[i] = Math.floor(Math.random() * 256);
  }
  return Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');
}

export function getVisitorId() {
  try {
    const existing = window.localStorage.getItem(KEY);
    if (existing && VALID.test(existing)) return existing;
    const created = newVisitorId();
    window.localStorage.setItem(KEY, created);
    return created;
  } catch (_) {
    if (!memoryId) memoryId = newVisitorId();
    return memoryId;
  }
}

function isApiUrl(input) {
  const url = typeof input === 'string' ? input : '';
  return API ? url.startsWith(API) : url.startsWith('/api');
}

function headerObject(headers) {
  if (!headers) return {};
  if (typeof Headers !== 'undefined' && headers instanceof Headers) {
    const out = {};
    headers.forEach((value, key) => { out[key] = value; });
    return out;
  }
  if (Array.isArray(headers)) return Object.fromEntries(headers);
  return { ...headers };
}

// Adds the X-Visitor-Id header to every request that goes to this app's API.
export function installVisitorHeader() {
  if (typeof window === 'undefined' || typeof window.fetch !== 'function') return;
  if (window.fetch.__visitorPatched) return;
  const original = window.fetch.bind(window);
  const patched = (input, init = {}) => {
    if (!isApiUrl(input)) return original(input, init);
    const headers = headerObject(init.headers);
    const hasId = Object.keys(headers).some(k => k.toLowerCase() === 'x-visitor-id');
    if (!hasId) headers['X-Visitor-Id'] = getVisitorId();
    return original(input, { ...init, headers });
  };
  patched.__visitorPatched = true;
  window.fetch = patched;
}