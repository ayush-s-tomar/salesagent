import React, { useState, useEffect, useRef } from 'react';
import { Search, BarChart3, PenLine, Save, PartyPopper, Loader2, Play, Copy, CheckCircle2, Mail, Download } from 'lucide-react';
import { mailtoHref, downloadTextFile, emailFileName } from '../utils/email';
import { loadSender, saveSender, senderPayload, LIMITS } from '../utils/sender';

const API = process.env.REACT_APP_API_URL || '';

const STEP_ICONS = { research: Search, score: BarChart3, email: PenLine, save: Save, complete: PartyPopper };

const EMAIL_ACTION_STYLE = {
  display: 'inline-flex', alignItems: 'center', gap: 6,
  padding: '6px 14px', background: 'var(--surface2)',
  border: '1px solid var(--border)', borderRadius: 6, color: 'var(--text)',
  cursor: 'pointer', fontSize: 12, textDecoration: 'none',
};

export default function AgentPage() {
  const [url, setUrl] = useState('');
  const [running, setRunning] = useState(false);
  const [trace, setTrace] = useState([]);
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const [elapsed, setElapsed] = useState(0);
  const [backendWarm, setBackendWarm] = useState(false);
  const [copied, setCopied] = useState(false);
  const [cooldown, setCooldown] = useState(0);
  const [sender, setSender] = useState(loadSender);
  const [senderOpen, setSenderOpen] = useState(false);

  useEffect(() => { saveSender(sender); }, [sender]);
  const timerRef = useRef(null);

  // FIX: Render's free-tier backend spins down after inactivity and takes
  // 30-60s to cold-start on the first request. Previously the only way a
  // visitor found this out was by staring at a static spinner for up to a
  // minute with zero feedback - indistinguishable from the app being
  // broken. Firing a lightweight health check the moment the page loads
  // (before the user has even pasted a URL) wakes the backend early, so by
  // the time they click "Run Agent" the real request is much more likely
  // to hit an already-warm instance instead of paying the cold-start cost
  // inline with their actual task.
  useEffect(() => {
    fetch(`${API}/api/health`)
      .then(r => r.json().catch(() => ({})))
      .then(d => {
        setBackendWarm(true);
        if (d && (d.groq_configured === false || d.tavily_configured === false)) {
          setError('The demo backend is missing an API key, so runs will fail until it is configured.');
        }
      })
      .catch(() => {});
  }, []);

  // FIX: elapsed-time counter so "Running..." shows a moving number
  // instead of a static label. A visitor watching "Running... 42s" can
  // tell the app is alive and working; a static spinner past ~10s reads as
  // frozen, and most people will bounce rather than wait out a silent
  // 60-second cold start.
  useEffect(() => {
    if (running) {
      setElapsed(0);
      timerRef.current = setInterval(() => setElapsed(e => e + 1), 1000);
    } else if (timerRef.current) {
      clearInterval(timerRef.current);
    }
    return () => timerRef.current && clearInterval(timerRef.current);
  }, [running]);

  // The API allows one run per 30 seconds per visitor. Counting down here avoids
  // sending the visitor into the "Please wait" error. The server still enforces it.
  useEffect(() => {
    if (cooldown <= 0) return undefined;
    const id = setTimeout(() => setCooldown(c => c - 1), 1000);
    return () => clearTimeout(id);
  }, [cooldown]);

  async function runAgent() {
    if (!url.trim()) return;
    setRunning(true); setTrace([]); setResult(null); setError('');

    try {
      const resp = await fetch(`${API}/api/agent/run`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ linkedin_url: url, ...senderPayload(sender) }),
      });

      if (!resp.ok) {
        let msg = `Request failed (${resp.status}).`;
        try {
          const j = await resp.json();
          if (j && j.detail) msg = j.detail;
        } catch (_) {}
        setError(msg);
        return;
      }

      setCooldown(30);

      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const parts = buffer.split('\n');
        buffer = parts.pop();
        const lines = parts.filter(l => l.startsWith('data:'));
        for (const line of lines) {
          const data = line.replace('data: ', '').trim();
          if (data === '[DONE]') { setRunning(false); break; }
          try {
            const event = JSON.parse(data);
            if (event.step === 'complete') setResult(event.data);
            else setTrace(prev => [...prev.filter(t => t.step !== event.step), event]);
          } catch (_) {}
        }
      }
    } catch (e) {
      setError('Agent failed. Is the backend running?');
    } finally {
      setRunning(false);
    }
  }

  return (
    <div style={{ padding: 32, maxWidth: 900, margin: '0 auto' }}>
      <h1 style={{ fontSize: 24, fontWeight: 700, marginBottom: 6 }}>AI Sales Agent</h1>
      <p style={{ color: 'var(--muted)', marginBottom: 28 }}>
        {/* FIX: was hardcoded "45 seconds" - real end-to-end runs (cold start
            included) were landing at 75-85s, so the claim didn't match what
            a visitor actually experienced. Framed as a range instead of a
            single number, with the cold-start caveat folded in up front
            rather than surfacing only after the visitor is already waiting. */}
        Paste a LinkedIn URL → Agent researches, scores, drafts an email &amp; adds to pipeline in ~45-90s (first run may take longer while the free-tier backend wakes up)
      </p>

      {/* Input */}
      <div style={{ display: 'flex', gap: 12, marginBottom: 8 }}>
        <input
          value={url}
          onChange={e => setUrl(e.target.value)}
          onKeyDown={e => e.key === 'Enter' && !running && runAgent()}
          placeholder="https://linkedin.com/in/john-doe"
          style={{
            flex: 1, padding: '12px 16px', background: 'var(--surface)',
            border: '1px solid var(--border)', borderRadius: 8, color: 'var(--text)',
            fontSize: 14, outline: 'none',
          }}
        />
        <button
          onClick={runAgent}
          disabled={running || cooldown > 0 || !url.trim()}
          style={{
            display: 'flex', alignItems: 'center', gap: 8,
            padding: '12px 24px', background: running ? 'var(--surface2)' : 'var(--accent)',
            border: 'none', borderRadius: 8, color: 'white', fontWeight: 600,
            cursor: running || cooldown > 0 ? 'not-allowed' : 'pointer', fontSize: 14,
            opacity: !url.trim() ? 0.5 : 1,
            minWidth: 150, justifyContent: 'center',
          }}
        >
          {running ? (
            <>
              <Loader2 size={15} style={{ animation: 'spin 1s linear infinite' }} />
              Running... {elapsed}s
            </>
          ) : (
            <>
              <Play size={15} fill="white" />
              {cooldown > 0 ? `Run again in ${cooldown}s` : 'Run Agent'}
            </>
          )}
        </button>
      </div>

      {!running && (
        <div style={{ fontSize: 12, color: 'var(--muted)', marginBottom: 16 }}>
          No URL handy?{' '}
          <button
            onClick={() => setUrl('https://www.linkedin.com/in/satyanadella/')}
            style={{ background: 'none', border: 'none', padding: 0, color: 'var(--accent2)', cursor: 'pointer', fontSize: 12, textDecoration: 'underline' }}
          >
            Try an example profile
          </button>
        </div>
      )}

      {/* Sender settings: who the email is signed by and what is offered. Kept in this browser only. */}
      <div style={{ marginBottom: 12 }}>
        <button
          onClick={() => setSenderOpen(o => !o)}
          style={{ background: 'none', border: 'none', padding: 0, color: 'var(--accent2)', cursor: 'pointer', fontSize: 12, textDecoration: 'underline' }}
        >
          {senderOpen ? 'Hide sender settings' : 'Sender settings (optional)'}
        </button>
        {senderOpen && (
          <div style={{ marginTop: 10, padding: 14, background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 8 }}>
            <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
              <input
                value={sender.name}
                onChange={e => setSender(s => ({ ...s, name: e.target.value }))}
                maxLength={LIMITS.name}
                disabled={running}
                placeholder="Your name (signs the email)"
                style={{ flex: '1 1 180px', padding: '8px 12px', background: 'var(--surface2)', border: '1px solid var(--border)', borderRadius: 6, color: 'var(--text)', fontSize: 13, outline: 'none' }}
              />
              <input
                value={sender.product}
                onChange={e => setSender(s => ({ ...s, product: e.target.value }))}
                maxLength={LIMITS.product}
                disabled={running}
                placeholder="What you offer, e.g. software that helps freelancers send invoices"
                style={{ flex: '3 1 280px', padding: '8px 12px', background: 'var(--surface2)', border: '1px solid var(--border)', borderRadius: 6, color: 'var(--text)', fontSize: 13, outline: 'none' }}
              />
            </div>
            <div style={{ fontSize: 11, color: 'var(--muted)', marginTop: 8 }}>
              Leave blank to use the demo defaults. Saved in this browser only.
            </div>
          </div>
        )}
      </div>

      {/* Cold-start hint, only shown once the wait is long enough to matter */}
      {running && elapsed >= 8 && elapsed < 70 && (
        <div style={{ fontSize: 12, color: 'var(--muted)', marginBottom: 20 }}>
          {backendWarm
            ? 'Working through research → scoring → drafting → saving...'
            : 'First request can take 30–60s while the free-tier backend wakes up. Hang tight.'}
        </div>
      )}
      {running && elapsed >= 70 && (
        <div style={{ fontSize: 12, color: 'var(--yellow)', marginBottom: 20 }}>
          This is taking longer than usual — the backend may still be waking up from a cold start, or a search step is running slow. Still working, no need to refresh.
        </div>
      )}
      {!running && trace.length === 0 && !error && (
        <div style={{ marginBottom: 20 }} />
      )}

      {error && (
        <div style={{ padding: 12, background: '#2d1a1a', border: '1px solid var(--red)', borderRadius: 8, color: '#fca5a5', marginBottom: 20 }}>
          {error}
        </div>
      )}

      {/* Live trace */}
      {(trace.length > 0 || running) && (
        <div style={{ background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 12, padding: 20, marginBottom: 24 }}>
          <div style={{ fontSize: 12, color: 'var(--muted)', marginBottom: 12, fontFamily: 'var(--mono)' }}>AGENT TRACE</div>
          {trace.map((t, i) => {
            const Icon = STEP_ICONS[t.step];
            // FIX: backend's event_stream (main.py) already emits
            // {step: 'error', status: 'error', msg: str(e)} when a node
            // throws (e.g. Groq daily token quota exhausted), but this
            // component only ever checked `t.status === 'done'` — any
            // other status, including 'error', fell through to the same
            // styling as 'running'. A real failure then rendered as a
            // bullet icon with a purple "RUNNING" badge and the raw
            // exception text as the message, which looks exactly like the
            // app being permanently stuck rather than clearly failed.
            const isError = t.status === 'error';
            return (
              <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '8px 0', borderBottom: '1px solid var(--border)' }}>
                <span style={{
                  display: 'flex', alignItems: 'center', justifyContent: 'center',
                  width: 22, height: 22, flexShrink: 0,
                }}>
                  {Icon ? (
                    <Icon size={16} strokeWidth={1.9} color={t.status === 'done' ? 'var(--accent2)' : isError ? 'var(--red)' : 'var(--muted)'} />
                  ) : (
                    <span style={{ color: isError ? 'var(--red)' : 'var(--muted)' }}>•</span>
                  )}
                </span>
                <span style={{ flex: 1, color: t.status === 'done' ? 'var(--text)' : isError ? 'var(--red)' : 'var(--muted)' }}>{t.msg}</span>
                <span style={{
                  fontSize: 10, padding: '2px 8px', borderRadius: 4,
                  background: t.status === 'done' ? '#064e3b' : isError ? '#450a0a' : '#1e1b4b',
                  color: t.status === 'done' ? 'var(--green)' : isError ? 'var(--red)' : 'var(--accent2)',
                }}>
                  {t.status === 'done' ? 'DONE' : isError ? 'FAILED' : 'RUNNING'}
                </span>
              </div>
            );
          })}
          {running && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '10px 0', color: 'var(--muted)' }}>
              <Loader2 size={15} style={{ animation: 'spin 1s linear infinite' }} />
              <span style={{ fontSize: 13 }}>Agent working... {elapsed}s elapsed</span>
            </div>
          )}
        </div>
      )}

      {/* Results */}
      {result && (
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16, alignItems: 'start' }}>
          {/* Lead card */}
          <div style={{ background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 12, padding: 20 }}>
            <div style={{ fontSize: 12, color: 'var(--muted)', marginBottom: 12 }}>LEAD PROFILE</div>
            <div style={{ fontSize: 18, fontWeight: 700 }}>{result.profile?.name || 'Lead'}</div>
            <div style={{ color: 'var(--muted)', marginBottom: 12 }}>{[result.profile?.title, result.profile?.company].filter(Boolean).join(' · ')}</div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <div style={{
                fontSize: 28, fontWeight: 700,
                color: result.score > 70 ? 'var(--green)' : result.score > 40 ? 'var(--yellow)' : 'var(--red)',
              }}>
                {result.score?.toFixed(0)}
              </div>
              <div style={{ fontSize: 12, color: 'var(--muted)' }}>/100<br />lead score</div>
            </div>
            {/* FIX: score_reasons was already being sent by the backend
                (ml/scorer.py + agent/graph.py::node_score) but the UI never
                rendered it, so the score looked like a bare unexplained
                number. Shown as small tags under the score. */}
            {result.score_reasons && result.score_reasons.length > 0 && (
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 10 }}>
                {result.score_reasons.map((reason, i) => (
                  <span key={i} style={{
                    fontSize: 11, padding: '3px 8px', borderRadius: 999,
                    background: 'var(--surface2)', border: '1px solid var(--border)',
                    color: 'var(--muted)',
                  }}>
                    {reason}
                  </span>
                ))}
              </div>
            )}
            {result.deal_id && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 12, fontSize: 12, color: 'var(--green)' }}>
                <CheckCircle2 size={14} />
                Added to pipeline · Follow-up: {result.followup}
              </div>
            )}
          </div>

          {/* Email draft */}
          <div style={{ background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 12, padding: 20 }}>
            <div style={{ fontSize: 12, color: 'var(--muted)', marginBottom: 12 }}>GENERATED EMAIL</div>
            {/* FIX: maxHeight: 220 with overflow:auto was clipping the email
                mid-sentence in a short visible window (only ~6 lines
                visible before scroll), which looked broken/truncated in
                screenshots since nothing signaled there was more below the
                fold. Raised to 640 so a typical <150-word email (the hard
                cap enforced in node_email/_validate_email) fits without
                scrolling at all in the common case; overflow:auto is kept
                as a safety net for the rare longer draft rather than as
                the default viewing mode. */}
            <pre style={{
              fontFamily: 'var(--font)', fontSize: 12, lineHeight: 1.7,
              color: 'var(--text)', whiteSpace: 'pre-wrap', maxHeight: 640, overflow: 'auto',
            }}>
              {result.email}
            </pre>
            <button
              onClick={() => { navigator.clipboard.writeText(result.email || ''); setCopied(true); setTimeout(() => setCopied(false), 2000); }}
              style={{
                display: 'flex', alignItems: 'center', gap: 6,
                marginTop: 12, padding: '6px 14px', background: 'var(--surface2)',
                border: '1px solid var(--border)', borderRadius: 6, color: 'var(--text)',
                cursor: 'pointer', fontSize: 12,
              }}
            >
              <Copy size={13} />
              {copied ? 'Copied' : 'Copy Email'}
            </button>
            <div style={{ display: 'flex', gap: 8, marginTop: 8, flexWrap: 'wrap' }}>
              <a href={mailtoHref(result.email)} style={EMAIL_ACTION_STYLE}>
                <Mail size={13} />
                Open in email app
              </a>
              <button
                onClick={() => downloadTextFile(result.email, emailFileName(result.profile && result.profile.name))}
                style={EMAIL_ACTION_STYLE}
              >
                <Download size={13} />
                Download .txt
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}