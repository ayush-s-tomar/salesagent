import React, { useState, useRef, useEffect } from 'react';
import { MAX_BATCH, parseUrls, runBatch } from '../utils/batch';
import { loadSender, senderPayload } from '../utils/sender';

const API = process.env.REACT_APP_API_URL || '';

const STATUS = {
  queued: { label: 'QUEUED', color: 'var(--muted)' },
  waiting: { label: 'WAITING', color: 'var(--yellow)' },
  running: { label: 'RUNNING', color: 'var(--accent2)' },
  done: { label: 'DONE', color: 'var(--green)' },
  failed: { label: 'FAILED', color: 'var(--red)' },
  skipped: { label: 'NOT RUN', color: 'var(--muted)' },
};

function slugOf(url) {
  return String(url).replace(/\/$/, '').split('/').pop();
}

export default function BatchPage() {
  const [text, setText] = useState('');
  const [items, setItems] = useState([]);
  const [running, setRunning] = useState(false);
  const [notice, setNotice] = useState('');
  const stopRef = useRef(false);
  const mountedRef = useRef(true);

  // Leaving the page stops the batch after the profile in progress.
  useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; stopRef.current = true; };
  }, []);

  async function start() {
    const parsed = parseUrls(text);
    if (parsed.urls.length === 0) {
      setNotice('Paste one to five LinkedIn profile URLs (linkedin.com/in/...), one per line.');
      return;
    }
    const notes = [];
    if (parsed.invalid.length) notes.push(`${parsed.invalid.length} not valid`);
    if (parsed.duplicates) notes.push(`${parsed.duplicates} duplicate${parsed.duplicates === 1 ? '' : 's'}`);
    if (parsed.overflow) notes.push(`${parsed.overflow} over the limit of ${MAX_BATCH}`);
    setNotice(notes.length ? `Skipped: ${notes.join(', ')}.` : '');

    stopRef.current = false;
    setRunning(true);
    try {
      await runBatch(parsed.urls, {
        fetchFn: (url, init) => window.fetch(url, init),
        sleep: ms => new Promise(resolve => setTimeout(resolve, ms)),
        apiBase: API,
        extra: senderPayload(loadSender()),
        shouldStop: () => stopRef.current,
        onUpdate: next => { if (mountedRef.current) setItems(next); },
      });
    } finally {
      if (mountedRef.current) setRunning(false);
    }
  }

  const finished = items.filter(i => i.status === 'done').length;

  return (
    <div style={{ padding: 32, maxWidth: 900, margin: '0 auto' }}>
      <h1 style={{ fontSize: 24, fontWeight: 700, marginBottom: 6 }}>Batch</h1>
      <p style={{ color: 'var(--muted)', marginBottom: 20 }}>
        Paste up to {MAX_BATCH} LinkedIn profile URLs, one per line. They run one after another. The server allows one
        run every 30 seconds, so {MAX_BATCH} profiles take roughly 5 to 8 minutes. Keep this tab open. Results are saved
        to your Leads and Pipeline like any other run, and your sender settings from the Agent page are used.
      </p>

      <textarea
        value={text}
        onChange={e => setText(e.target.value)}
        disabled={running}
        rows={6}
        placeholder={'https://www.linkedin.com/in/satyanadella/\nhttps://www.linkedin.com/in/sundarpichai/'}
        style={{ width: '100%', padding: '12px 16px', background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 8, color: 'var(--text)', fontSize: 13, outline: 'none', resize: 'vertical', fontFamily: 'var(--mono)' }}
      />

      <div style={{ display: 'flex', gap: 10, alignItems: 'center', margin: '12px 0 16px', flexWrap: 'wrap' }}>
        <button
          onClick={start}
          disabled={running || !text.trim()}
          style={{ padding: '10px 20px', background: 'var(--accent)', border: 'none', borderRadius: 8, color: 'white', fontWeight: 600, fontSize: 14, cursor: running || !text.trim() ? 'not-allowed' : 'pointer', opacity: !text.trim() ? 0.5 : 1 }}
        >
          {running ? 'Running...' : 'Run batch'}
        </button>
        {running && (
          <button
            onClick={() => { stopRef.current = true; }}
            style={{ padding: '10px 16px', background: 'var(--surface2)', border: '1px solid var(--border)', borderRadius: 8, color: 'var(--text)', fontSize: 13, cursor: 'pointer' }}
          >
            Stop after this one
          </button>
        )}
        {items.length > 0 && (
          <span style={{ fontSize: 12, color: 'var(--muted)' }}>{finished} of {items.length} done</span>
        )}
      </div>

      {notice && <div style={{ fontSize: 12, color: 'var(--yellow)', marginBottom: 12 }}>{notice}</div>}

      {items.length > 0 && (
        <div style={{ background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 12, padding: '4px 20px' }}>
          {items.map(item => {
            const status = STATUS[item.status] || STATUS.queued;
            const result = item.result;
            return (
              <div key={item.url} style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '12px 0', borderBottom: '1px solid var(--border)' }}>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ fontWeight: 600, fontSize: 13 }}>
                    {result && result.name ? result.name : slugOf(item.url)}
                    {result && result.company ? <span style={{ color: 'var(--muted)', fontWeight: 400 }}> · {result.company}</span> : null}
                  </div>
                  <div style={{ fontSize: 11, color: 'var(--muted)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {item.message || item.url}
                  </div>
                </div>
                {result && result.score !== null && (
                  <div style={{ fontWeight: 700, fontSize: 13 }}>{Math.round(result.score)}/100</div>
                )}
                <span style={{ fontSize: 10, padding: '2px 8px', borderRadius: 4, background: 'var(--surface2)', color: status.color }}>
                  {status.label}
                </span>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}