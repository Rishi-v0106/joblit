# JobPilot — three-agent job search prototype

A working prototype of the architecture in `jobsearch-ai-architecture-spec.md`.
FastAPI + React, three agents, pluggable job sources.

## Run it

```bash
./run.sh          # creates a venv, installs deps, starts on :8000
```

Then open <http://localhost:8000>.

No API key needed. With `ANTHROPIC_API_KEY` unset the app runs in **mock mode**:
every agent returns deterministic heuristic output with the exact same schema the
real model returns, so the whole product is clickable end to end at zero cost.
Set the key and the same code paths call Claude — nothing else changes.

```bash
cp .env.example .env    # add keys when you want live mode
```

## The three agents

| | Agent | Model | What it does |
|---|---|---|---|
| **A1** | `agents/intake.py` | Haiku (parse) + Sonnet (converse) | Extracts the resume with schema-validated tool-use, then asks only the questions the resume can't answer. Capped at 8. |
| **A2** | `agents/discovery.py` | Sonnet (plan) + Haiku (score) | Plans queries → parallel fan-out → dedupe → rule filter → TF-IDF prefilter → rubric scoring |
| **A3** | `agents/advisor.py` | Sonnet | Resume critique with grounded rewrites, aggregate gap analysis across all matches, notification rules |

Agents never talk to each other. `main.py` decides what runs; the model only
decides what the content is. That's what keeps the system reproducible and its
cost bounded.

## Where the cost control lives

`discovery.run()` is staged in cost order. From ~200 raw results, hard rules and
TF-IDF cosine similarity cut it to 40 **before an LLM sees anything** — then only
jobs not already scored for this user get sent, batched 8 per call. Sending every
raw result to a model would cost roughly $8 per run per user.

Watch it work in the UI's pipeline strip, or:

```bash
curl -X POST localhost:8000/api/jobs/discover | jq
# fetched 216 -> after_dedupe 18 -> after_rules 11 -> sent_to_llm 11
```

`GET /api/usage` shows the running token/cost ledger. Every LLM call is logged to
`agent_runs` and cached by prompt hash in `llm_cache`.

## Job sources

`backend/sources/` — every source implements one interface, so adding another is
a new file, never a refactor.

| Source | Status | Notes |
|---|---|---|
| `mock_source.py` | on by default | 18 synthetic Indian tech jobs; deterministic fixture for testing ranking |
| `adzuna.py` | needs free key | ~1000 calls/mo, covers India, also exposes salary histograms |
| `greenhouse.py` | on, no key | Public company boards. Free, first-party listings, direct apply links |

**LinkedIn and Naukri have no public listings API.** LinkedIn's is partner-gated;
Naukri only offers an employer *posting* API. Scraping either violates their ToS
and breaks constantly. The legitimate route to LinkedIn-sourced postings is
JSearch (aggregates Google for Jobs) — drop in `sources/jsearch.py` following the
same interface.

Set `JOBPILOT_MOCK_JOBS=0` once you have real sources configured.

## Notable implementation details

- **Anti-hallucination in extraction** — the parse prompt is null-biased: a
  missing field must come back null, never a plausible guess.
- **Grounded rewrites** — A3 may restructure wording but never invent numbers.
  `flag_unsupported()` re-checks every rewrite against the source resume text and
  flags any number that isn't there, so it can't be accepted silently.
- **Agent coupling** — A2 computes per-job skill gaps during scoring, so A3's
  aggregate analysis starts from real data instead of re-reading every job.
- **Notification caps** — instant alerts at 85+ (max 3/day), digest at 70+,
  already-notified and dismissed jobs suppressed. Every alert carries a reason.
- **Database relocation** — SQLite needs real file locking. If the configured
  path can't provide it (network share, some FUSE mounts, Dropbox/OneDrive
  folders), `init_db()` relocates to a temp dir rather than refusing to boot.

## API

```
GET  /api/health                    mode, models, active sources
GET  /api/usage                     token + cost ledger

POST /api/profile/resume            multipart -> parsed resume + intake questions
POST /api/profile                   {resume_id, answers} -> CandidateProfile
GET  /api/profile

POST /api/jobs/discover             run A2, returns the stage-by-stage report
GET  /api/jobs?min_score=70         ranked matches
POST /api/jobs/{match_id}/status    saved | dismissed | applied

POST /api/resume/critique           {job_id?} -> critique with grounded rewrites
GET  /api/resume/gaps               aggregate gap analysis across matches
GET  /api/notifications
POST /api/notifications/run

POST /api/reset                     wipe everything (prototype convenience)
```

## What this prototype is not

Single-user, no auth. SQLite instead of Postgres+pgvector. TF-IDF instead of real
embeddings. Synchronous instead of Celery. Scheduled discovery runs aren't wired
up. All four are called out in the spec's roadmap — the interfaces are already
shaped so each swap is local.

**The highest-leverage next step is not any of those.** It's hand-labelling 50
(profile, job) pairs as good/bad, so you can measure whether a prompt change
improves ranking or quietly breaks it. Ranking quality is the entire product.
