# Changelog

Notable changes by release. Only features present in the repository when the release was prepared are listed.

## v1.1.0 - 2026-12-28

### Added

- Postgres storage through `DATABASE_URL` (Neon), so leads survive redeploys; SQLite remains the fallback, and `/api/health` reports which backend is active.
- Private per-browser workspaces: an anonymous visitor id scopes every lead, deal, rating and outcome, so visitors never see leads that belong to someone else.
- Live trace: the graph runs in a worker thread and each step is sent as it starts and finishes, instead of being replayed after the run.
- Rate each generated email up or down with an optional reason; the rating is stored with a snapshot of the draft.
- Outcome tracking (sent, replied, meeting, no reply) with reply and meeting rates and a small-sample flag.
- CSV export of leads, with spreadsheet formulas neutralised.
- Save an edited email draft on a lead; each save is logged in the activity log.
- Search, stage filter and sort by score on the Leads page.
- Follow-up dates saved with each deal and shown on Pipeline cards, red when overdue.
- Open a generated email in the mail app, or download it as a .txt file.
- Error boundary so a rendering bug shows a message instead of a blank screen.
- One structured log line per agent run (outcome, duration, fallback, score), with no email text or keys.
- Run-again countdown on the Agent page that matches the 30-second server limit.

### Changed

- The run endpoint accepts only LinkedIn profile URLs, and bad input is rejected before it uses any quota.
- The health endpoint reports whether the API keys are configured, never their values.
- The evaluation golden set grew from 3 to 12 cases in three groups, with objective checks for invented companies and a configurable judge model. The README results table covers the earlier 3-case runs.

### Fixed

- A profile search that returns a different person is retried once with a different query.
- A compound company name such as "Google / Alphabet" keeps the part found in the search text instead of being dropped.
- Company names and job titles copied from the URL slug are rejected, so a thin profile no longer gets an invented company.
- Failed searches are no longer treated as research or credited as news in the score.
- Moving a deal on the Pipeline page now updates the lead stage shown on the Leads page.

### Security

- Web text is treated as untrusted: instruction-like sentences and invisible characters are removed, prompts delimit research data, and drafts containing links or email addresses that are not in the research are rejected. This is a heuristic defence, not a guarantee.

### Tests and CI

- Offline pipeline scenarios (scripted search and model responses, network blocked) run in CI on every push.
- CI builds the frontend.
- Frontend tests run in CI before the production build.

## v1.0.0

First public release: a tool-calling LangGraph agent that researches a LinkedIn lead, scores it and drafts a cold email, with output guardrails, retries and fallbacks, smoke tests and CI. Known limits are listed in the README.
