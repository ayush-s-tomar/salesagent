// Batch mode: run several LinkedIn profiles one after another from the browser.
// The server allows one agent run per 30 seconds per visitor, so each run starts after a gap.
// Everything that talks to the network or the clock is passed in, so it can be tested.

export const MAX_BATCH = 5;
export const GAP_MS = 31000;

// Same rule as the backend: linkedin.com/in/<name>, optional www or country subdomain.
const PROFILE = /^https?:\/\/(?:[a-z]{2,3}\.)?linkedin\.com\/in\/[\w%-]+\/?$/i;

export function normalizeUrl(raw) {
  if (typeof raw !== 'string') return null;
  const url = raw.trim().split('#')[0].split('?')[0];
  if (url.length > 300) return null;
  return PROFILE.test(url) ? url : null;
}

// Splits pasted text into profile URLs. Duplicates are dropped (www and a trailing slash do not
// make a different profile), and only the first `max` are kept.
export function parseUrls(text, max = MAX_BATCH) {
  const tokens = String(text || '').split(/[\s,;]+/).filter(Boolean);
  const urls = [];
  const invalid = [];
  const seen = new Set();
  let duplicates = 0;
  for (const token of tokens) {
    const url = normalizeUrl(token);
    if (!url) { invalid.push(token); continue; }
    const key = url.toLowerCase().replace(/\/$/, '').replace(/^https?:\/\/(?:[a-z]{2,3}\.)?/, '');
    if (seen.has(key)) { duplicates += 1; continue; }
    seen.add(key);
    urls.push(url);
  }
  return { urls: urls.slice(0, max), overflow: Math.max(0, urls.length - max), invalid, duplicates };
}

// Reads complete "data:" lines out of a server-sent-events buffer and returns the unfinished rest.
export function takeEvents(buffer) {
  const parts = buffer.split('\n');
  const rest = parts.pop();
  const events = [];
  for (const line of parts) {
    if (!line.startsWith('data:')) continue;
    const data = line.slice(5).trim();
    if (data === '[DONE]') { events.push({ done: true }); continue; }
    try { events.push({ event: JSON.parse(data) }); } catch (_) {}
  }
  return { events, rest };
}

// Reads one agent run's stream. Returns { data, error }: data is the final result, or error says why not.
export async function readRun(response) {
  const reader = response.body.getReader();
  const decoder = typeof TextDecoder !== 'undefined' ? new TextDecoder() : null;
  let buffer = '';
  let data = null;
  let error = null;
  let finished = false;
  while (!finished) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += typeof value === 'string' ? value : decoder.decode(value, { stream: true });
    const taken = takeEvents(buffer);
    buffer = taken.rest;
    for (const item of taken.events) {
      if (item.done) { finished = true; break; }
      const ev = item.event;
      if (ev.step === 'complete') data = ev.data || {};
      else if (ev.step === 'error' || ev.status === 'error') error = ev.msg || 'The run failed.';
    }
  }
  if (data) return { data, error: null };
  return { data: null, error: error || 'The run ended without a result.' };
}

async function detailOf(response) {
  const body = await response.json().catch(() => ({}));
  return body && typeof body.detail === 'string' ? body.detail : `Request failed (${response.status}).`;
}

// Runs the URLs one at a time. onUpdate receives a fresh copy of every item whenever something
// changes. Statuses: queued, waiting, running, done, failed, skipped.
export async function runBatch(urls, options) {
  const {
    fetchFn, sleep, apiBase = '', extra = {}, onUpdate, shouldStop = () => false, gapMs = GAP_MS,
  } = options;
  const gapSeconds = Math.ceil(gapMs / 1000);
  const items = urls.map(url => ({ url, status: 'queued', message: '', result: null }));
  const emit = () => { if (onUpdate) onUpdate(items.map(i => ({ ...i, result: i.result ? { ...i.result } : null }))); };
  const skipFrom = (from, message) => {
    for (let k = from; k < items.length; k += 1) {
      if (['queued', 'waiting', 'running'].includes(items[k].status)) {
        items[k].status = 'skipped';
        items[k].message = message;
      }
    }
    emit();
  };
  const fail = (item, message) => { item.status = 'failed'; item.message = message; emit(); };
  const wait = async (item, seconds, label) => {
    for (let s = seconds; s > 0; s -= 1) {
      if (shouldStop()) return false;
      item.message = `${label} ${s}s`;
      emit();
      await sleep(1000);
    }
    item.message = '';
    return true;
  };

  emit();
  let needGap = false;
  for (let i = 0; i < items.length; i += 1) {
    if (shouldStop()) { skipFrom(i, 'Stopped.'); break; }
    const item = items[i];
    if (needGap) {
      item.status = 'waiting';
      if (!(await wait(item, gapSeconds, 'Starting in'))) { skipFrom(i, 'Stopped.'); break; }
    }

    let attempt = 0;
    let finished = false;
    let stopAll = false;
    while (!finished) {
      attempt += 1;
      item.status = 'running';
      item.message = '';
      emit();

      let response;
      try {
        response = await fetchFn(`${apiBase}/api/agent/run`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ linkedin_url: item.url, ...extra }),
        });
      } catch (_) {
        fail(item, 'Could not reach the server.');
        needGap = false;
        finished = true;
        continue;
      }

      if (response.status === 429) {
        const detail = await detailOf(response);
        const match = /^Please wait ([\d.]+)s/.exec(detail);
        if (match && attempt < 2) {
          item.status = 'waiting';
          if (!(await wait(item, Math.ceil(parseFloat(match[1])) + 1, 'Retrying in'))) {
            skipFrom(i, 'Stopped.');
            stopAll = true;
            finished = true;
          }
          continue;
        }
        fail(item, detail);
        finished = true;
        if (match) {
          needGap = false;
        } else {
          skipFrom(i + 1, 'Not run: a usage limit was reached.');
          stopAll = true;
        }
        continue;
      }

      if (!response.ok) {
        fail(item, await detailOf(response));
        needGap = false;
        finished = true;
        continue;
      }

      let run;
      try {
        run = await readRun(response);
      } catch (_) {
        run = { data: null, error: 'The connection dropped before the run finished.' };
      }
      if (run.data) {
        const profile = run.data.profile || {};
        item.status = 'done';
        item.message = '';
        item.result = {
          name: profile.name || '',
          company: profile.company || '',
          score: typeof run.data.score === 'number' ? run.data.score : null,
        };
        emit();
      } else {
        fail(item, run.error);
      }
      needGap = true;
      finished = true;
    }
    if (stopAll) break;
  }
  emit();
  return items;
}