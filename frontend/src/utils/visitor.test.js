import { getVisitorId, installVisitorHeader, newVisitorId } from './visitor';

const VALID = /^[A-Za-z0-9_-]{16,64}$/;

beforeEach(() => {
  window.localStorage.clear();
});

test('a new id is 32 hex characters and differs each time', () => {
  const a = newVisitorId();
  const b = newVisitorId();
  expect(a).toMatch(/^[0-9a-f]{32}$/);
  expect(a).not.toBe(b);
});

test('the id is created once and then reused', () => {
  const first = getVisitorId();
  expect(first).toMatch(VALID);
  expect(getVisitorId()).toBe(first);
  expect(window.localStorage.getItem('salesagent_visitor_id')).toBe(first);
});

test('a stored id that is not valid is replaced', () => {
  window.localStorage.setItem('salesagent_visitor_id', 'short');
  const id = getVisitorId();
  expect(id).toMatch(VALID);
  expect(id).not.toBe('short');
});

test('API requests get the visitor header', async () => {
  const mock = jest.fn(() => Promise.resolve({ ok: true }));
  window.fetch = mock;
  installVisitorHeader();
  await window.fetch('/api/leads/', { headers: { 'Content-Type': 'application/json' } });
  const [, init] = mock.mock.calls[0];
  expect(init.headers['X-Visitor-Id']).toBe(getVisitorId());
  expect(init.headers['Content-Type']).toBe('application/json');
});

test('other URLs are left alone', async () => {
  const mock = jest.fn(() => Promise.resolve({ ok: true }));
  window.fetch = mock;
  installVisitorHeader();
  await window.fetch('https://example.com/data');
  expect(mock.mock.calls[0][1]).toEqual({});
});

test('an id the caller already set is not overwritten, whatever the case', async () => {
  const mock = jest.fn(() => Promise.resolve({ ok: true }));
  window.fetch = mock;
  installVisitorHeader();
  await window.fetch('/api/leads/', { headers: { 'x-visitor-id': 'mine-mine-mine-mine' } });
  const headers = mock.mock.calls[0][1].headers;
  expect(headers['x-visitor-id']).toBe('mine-mine-mine-mine');
  expect(headers['X-Visitor-Id']).toBeUndefined();
});

test('installing twice wraps fetch only once', () => {
  window.fetch = jest.fn(() => Promise.resolve({ ok: true }));
  installVisitorHeader();
  const first = window.fetch;
  installVisitorHeader();
  expect(window.fetch).toBe(first);
  expect(first.__visitorPatched).toBe(true);
});

test('a blocked localStorage still gives a stable valid id', () => {
  const spy = jest.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
    throw new Error('blocked');
  });
  const a = getVisitorId();
  const b = getVisitorId();
  spy.mockRestore();
  expect(a).toMatch(VALID);
  expect(b).toBe(a);
});