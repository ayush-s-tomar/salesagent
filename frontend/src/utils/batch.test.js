import { normalizeUrl, parseUrls, takeEvents, readRun, runBatch } from './batch';

const COMPLETE = { step: 'complete', status: 'done', msg: 'ok', data: { profile: { name: 'Jane Doe', company: 'Acme' }, score: 75 } };

function sse(events, chunkSize = 1000000) {
  const text = events.map(e => `data: ${typeof e === 'string' ? e : JSON.stringify(e)}\n\n`).join('');
  const chunks = [];
  for (let i = 0; i < text.length; i += chunkSize) chunks.push(text.slice(i, i + chunkSize));
  let n = 0;
  return {
    ok: true,
    status: 200,
    body: { getReader: () => ({ read: () => Promise.resolve(n < chunks.length ? { done: false, value: chunks[n++] } : { done: true }) }) },
  };
}
const okRun = () => sse([{ step: 'research', status: 'done', msg: 'x' }, COMPLETE, '[DONE]']);
const rejected = (status, detail) => ({ ok: false, status, json: () => Promise.resolve({ detail }) });
const URLS = ['https://linkedin.com/in/a1', 'https://linkedin.com/in/b2', 'https://linkedin.com/in/c3'];

function setup(extra = {}) {
  const sleep = jest.fn(() => Promise.resolve());
  const updates = [];
  return { sleep, updates, opts: { sleep, gapMs: 3000, onUpdate: u => updates.push(u), shouldStop: () => false, ...extra } };
}

// ---------- parsing ----------

test('only linkedin profile urls are accepted, and queries are dropped', () => {
  expect(normalizeUrl('https://www.linkedin.com/in/satyanadella/')).toBe('https://www.linkedin.com/in/satyanadella/');
  expect(normalizeUrl(' http://uk.linkedin.com/in/jane-doe?trk=1#top ')).toBe('http://uk.linkedin.com/in/jane-doe');
  ['https://example.com/in/x', 'https://linkedin.com/company/acme', 'https://linkedin.com/in/', 'not a url', '', null, 5]
    .forEach(bad => expect(normalizeUrl(bad)).toBeNull());
});

test('pasted text is split on newlines, commas and spaces', () => {
  const { urls } = parseUrls('https://linkedin.com/in/a1, https://linkedin.com/in/b2\nhttps://linkedin.com/in/c3 ;');
  expect(urls).toEqual(URLS);
});

test('duplicates are dropped whatever the www or trailing slash', () => {
  const parsed = parseUrls('https://linkedin.com/in/a1\nhttps://www.linkedin.com/in/A1/\nhttps://linkedin.com/in/b2');
  expect(parsed.urls).toHaveLength(2);
  expect(parsed.duplicates).toBe(1);
});

test('invalid entries are reported, not silently dropped', () => {
  const parsed = parseUrls('https://linkedin.com/in/a1\nhello\nhttps://example.com/x');
  expect(parsed.urls).toHaveLength(1);
  expect(parsed.invalid).toEqual(['hello', 'https://example.com/x']);
});

test('only the first five are kept and the rest are counted', () => {
  const text = Array.from({ length: 8 }, (_, i) => `https://linkedin.com/in/p${i}`).join('\n');
  const parsed = parseUrls(text);
  expect(parsed.urls).toHaveLength(5);
  expect(parsed.overflow).toBe(3);
});

test('empty input gives nothing', () => {
  expect(parseUrls('').urls).toEqual([]);
  expect(parseUrls(null).urls).toEqual([]);
});

// ---------- the event stream ----------

test('only complete lines are read and the unfinished rest is kept', () => {
  const { events, rest } = takeEvents('data: {"step":"a"}\n\ndata: {"step":"b"');
  expect(events).toEqual([{ event: { step: 'a' } }]);
  expect(rest).toBe('data: {"step":"b"');
});

test('the done marker is recognised and bad json is ignored', () => {
  const { events } = takeEvents('data: nope\n\ndata: [DONE]\n\n');
  expect(events).toEqual([{ done: true }]);
});

test('a run returns its final result even when the stream arrives in tiny chunks', async () => {
  const { data, error } = await readRun(sse([COMPLETE, '[DONE]'], 7));
  expect(error).toBeNull();
  expect(data.score).toBe(75);
});

test('an error event is reported', async () => {
  const run = await readRun(sse([{ step: 'error', status: 'error', msg: 'Quota used up' }, '[DONE]']));
  expect(run).toEqual({ data: null, error: 'Quota used up' });
});

test('a stream with no result is an error', async () => {
  const run = await readRun(sse([{ step: 'research', status: 'done', msg: 'x' }, '[DONE]']));
  expect(run.data).toBeNull();
  expect(run.error).toMatch(/without a result/);
});

test('a result wins over an earlier error event', async () => {
  const run = await readRun(sse([{ step: 'error', status: 'error', msg: 'x' }, COMPLETE, '[DONE]']));
  expect(run.error).toBeNull();
  expect(run.data).not.toBeNull();
});

// ---------- running a batch ----------

test('profiles run one after another with a gap only between accepted runs', async () => {
  const { sleep, updates, opts } = setup();
  const fetchFn = jest.fn().mockResolvedValueOnce(okRun()).mockResolvedValueOnce(okRun());
  const items = await runBatch(URLS.slice(0, 2), { ...opts, fetchFn, extra: { sender_name: 'Ayush' } });
  expect(items.map(i => i.status)).toEqual(['done', 'done']);
  expect(items[0].result).toEqual({ name: 'Jane Doe', company: 'Acme', score: 75 });
  expect(fetchFn).toHaveBeenCalledTimes(2);
  expect(fetchFn.mock.calls[0][0]).toBe('/api/agent/run');
  expect(JSON.parse(fetchFn.mock.calls[0][1].body)).toEqual({ linkedin_url: URLS[0], sender_name: 'Ayush' });
  expect(sleep).toHaveBeenCalledTimes(3); // 3 one-second ticks, once, between the two runs
  expect(updates[0].map(i => i.status)).toEqual(['queued', 'queued']);
  expect(updates[updates.length - 1].map(i => i.status)).toEqual(['done', 'done']);
});

test('a rejected url fails fast and the next one starts without waiting', async () => {
  const { sleep, opts } = setup();
  const fetchFn = jest.fn().mockResolvedValueOnce(rejected(400, 'Please enter a LinkedIn profile URL')).mockResolvedValueOnce(okRun());
  const items = await runBatch(URLS.slice(0, 2), { ...opts, fetchFn });
  expect(items.map(i => i.status)).toEqual(['failed', 'done']);
  expect(items[0].message).toMatch(/LinkedIn profile URL/);
  expect(sleep).not.toHaveBeenCalled();
});

test('a "please wait" answer waits as long as the server says, then retries once', async () => {
  const { sleep, opts } = setup();
  const fetchFn = jest.fn()
    .mockResolvedValueOnce(rejected(429, 'Please wait 12.3s before running the agent again.'))
    .mockResolvedValueOnce(okRun());
  const items = await runBatch([URLS[0]], { ...opts, fetchFn });
  expect(items[0].status).toBe('done');
  expect(fetchFn).toHaveBeenCalledTimes(2);
  expect(sleep).toHaveBeenCalledTimes(14); // ceil(12.3) + 1
});

test('a second "please wait" answer fails that profile and the batch carries on', async () => {
  const { opts } = setup();
  const wait = () => rejected(429, 'Please wait 5.0s before running the agent again.');
  const fetchFn = jest.fn().mockResolvedValueOnce(wait()).mockResolvedValueOnce(wait()).mockResolvedValueOnce(okRun());
  const items = await runBatch(URLS.slice(0, 2), { ...opts, fetchFn });
  expect(items.map(i => i.status)).toEqual(['failed', 'done']);
});

test('a usage limit stops the batch and marks the rest as not run', async () => {
  const { opts } = setup();
  const fetchFn = jest.fn()
    .mockResolvedValueOnce(okRun())
    .mockResolvedValueOnce(rejected(429, 'You have used your 6 runs for today.'));
  const items = await runBatch(URLS, { ...opts, fetchFn });
  expect(items.map(i => i.status)).toEqual(['done', 'failed', 'skipped']);
  expect(items[1].message).toMatch(/6 runs/);
  expect(items[2].message).toMatch(/usage limit/);
  expect(fetchFn).toHaveBeenCalledTimes(2);
});

test('stopping skips the profiles that have not started', async () => {
  let stop = false;
  const { opts } = setup({ shouldStop: () => stop });
  const fetchFn = jest.fn().mockImplementation(() => { stop = true; return Promise.resolve(okRun()); });
  const items = await runBatch(URLS, { ...opts, fetchFn });
  expect(items.map(i => i.status)).toEqual(['done', 'skipped', 'skipped']);
  expect(fetchFn).toHaveBeenCalledTimes(1);
});

test('stopping during the gap skips the next profile', async () => {
  let stop = false;
  const sleep = jest.fn(() => { stop = true; return Promise.resolve(); });
  const fetchFn = jest.fn().mockResolvedValueOnce(okRun()).mockResolvedValueOnce(okRun());
  const items = await runBatch(URLS.slice(0, 2), { fetchFn, sleep, gapMs: 3000, shouldStop: () => stop });
  expect(items.map(i => i.status)).toEqual(['done', 'skipped']);
  expect(fetchFn).toHaveBeenCalledTimes(1);
});

test('a network error fails that profile and the batch carries on', async () => {
  const { sleep, opts } = setup();
  const fetchFn = jest.fn().mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce(okRun());
  const items = await runBatch(URLS.slice(0, 2), { ...opts, fetchFn });
  expect(items.map(i => i.status)).toEqual(['failed', 'done']);
  expect(items[0].message).toMatch(/reach the server/);
  expect(sleep).not.toHaveBeenCalled();
});

test('a stream that ends with an error is a failed profile, and the gap still applies', async () => {
  const { sleep, opts } = setup();
  const failed = sse([{ step: 'error', status: 'error', msg: 'Search is down' }, '[DONE]']);
  const fetchFn = jest.fn().mockResolvedValueOnce(failed).mockResolvedValueOnce(okRun());
  const items = await runBatch(URLS.slice(0, 2), { ...opts, fetchFn });
  expect(items.map(i => i.status)).toEqual(['failed', 'done']);
  expect(items[0].message).toBe('Search is down');
  expect(sleep).toHaveBeenCalledTimes(3);
});

test('updates are copies, so later changes do not alter earlier snapshots', async () => {
  const { updates, opts } = setup();
  await runBatch([URLS[0]], { ...opts, fetchFn: jest.fn().mockResolvedValueOnce(okRun()) });
  expect(updates[0][0].status).toBe('queued');
  expect(updates[updates.length - 1][0].status).toBe('done');
});