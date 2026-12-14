"""AGENT 2 -- DISCOVERY.

Four stages, in cost order:
  1. Query planning   (Sonnet, once per profile, cached 7 days)
  2. Fan-out fetch    (no LLM -- parallel HTTP across all sources)
  3. Cheap filter     (no LLM -- hard rules + TF-IDF cosine, keeps top N)
  4. Rubric scoring   (Haiku, batched)

Stage 3 is the whole cost story. Sending every raw result to an LLM would cost
~$8 per run per user; filtering first brings it under two cents.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from .. import config, db, llm, matching
from ..sources.base import SearchQuery
from ..sources.registry import fan_out
from . import intake

PLAN_TOOL = {
    "name": "emit_search_plan",
    "description": "Turn a candidate profile into concrete job-board queries.",
    "input_schema": {
        "type": "object",
        "properties": {
            "queries": {
                "type": "array", "minItems": 3, "maxItems": 12,
                "items": {
                    "type": "object",
                    "properties": {
                        "keywords": {"type": "string"},
                        "location": {"type": "string"},
                        "rationale": {"type": "string"},
                    },
                    "required": ["keywords"],
                },
            }
        },
        "required": ["queries"],
    },
}

PLAN_SYSTEM = """You convert a candidate profile into job-board search queries.

A single query wastes the profile. Generate 5-12 queries that cover the same \
role under the different titles employers actually use -- a Python backend \
profile should reach "Backend Engineer", "Platform Engineer", "Python \
Developer", "API Engineer", and so on, crossed with their locations.

Keywords must be short board-style phrases (2-4 words), not sentences. Job \
boards do keyword matching, not semantic search."""

SCORE_TOOL = {
    "name": "emit_job_scores",
    "description": "Score each job against the candidate profile using the rubric.",
    "input_schema": {
        "type": "object",
        "properties": {
            "scores": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "job_id": {"type": "integer"},
                        "score": {"type": "integer", "minimum": 0, "maximum": 100},
                        "reasoning": {"type": "string",
                                      "description": "One sentence, concrete, names the actual overlap."},
                        "gaps": {"type": "array", "items": {"type": "string"},
                                 "description": "Skills the job requires that the candidate lacks."},
                    },
                    "required": ["job_id", "score", "reasoning", "gaps"],
                },
            }
        },
        "required": ["scores"],
    },
}

SCORE_SYSTEM = """Score each job against the candidate on this rubric, out of 100:

  Title / role alignment      25
  Must-have skill coverage    30
  Seniority fit               15
  Location + work mode        15
  Compensation fit            10
  Industry / preference fit    5

Be harsh. If every job scores 80+ the ranking is useless -- the candidate's time \
is the scarce resource. Reserve 85+ for jobs you would tell a friend to drop \
what they are doing and apply to today.

`reasoning` must be one sentence naming the specific overlap ("Kafka and Go map \
directly to their streaming team"), never a generic statement of fit.

`gaps` must list only skills the job explicitly requires that the candidate does \
not have. These feed the resume advisor, so precision matters more than recall."""


def plan_queries(profile: dict) -> list[SearchQuery]:
    out = llm.call_tool(
        agent="A2.plan",
        system=PLAN_SYSTEM,
        user=("Profile:\n" + db.dumps({
            "target_titles": profile.get("target_titles"),
            "seniority": profile.get("seniority"),
            "skills": profile.get("must_have_skills"),
            "locations": profile.get("locations"),
            "work_mode": profile.get("work_mode"),
            "years": profile.get("years_experience"),
        })),
        tool=PLAN_TOOL,
        model=config.MODEL_SMART,
    )
    queries = [
        SearchQuery(keywords=q["keywords"], location=q.get("location", ""))
        for q in out.get("queries", []) if q.get("keywords")
    ]
    if not queries:  # never let a bad plan produce an empty search
        queries = [SearchQuery(keywords=t) for t in profile.get("target_titles", ["engineer"])]
    return queries[:12]


def upsert_jobs(jobs) -> dict[str, int]:
    """Insert new jobs, dedupe on content_hash, return hash -> row id."""
    ids: dict[str, int] = {}
    with db.cursor() as conn:
        for j in jobs:
            h = j.content_hash()
            if h in ids:
                continue
            row = conn.execute("SELECT id FROM jobs WHERE content_hash = ?", (h,)).fetchone()
            if row:
                ids[h] = row["id"]
                continue
            cur = conn.execute(
                """INSERT INTO jobs (source, source_job_id, url, title, company,
                       location, work_mode, description, salary_min, salary_max,
                       currency, employment_type, posted_at, content_hash)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (j.source, j.source_job_id, j.url, j.title, j.company, j.location,
                 j.work_mode, j.description, j.salary_min, j.salary_max, j.currency,
                 j.employment_type, j.posted_at, h),
            )
            ids[h] = cur.lastrowid
    return ids


def hard_filter(jobs, profile: dict) -> tuple[list, list[str]]:
    """Rule-based drops. No LLM, no network -- this is free and runs first."""
    modes = set(profile.get("work_mode") or [])
    locs = [l.lower() for l in profile.get("locations", [])]
    exclusions = [e.lower() for e in profile.get("exclusions", []) if e]
    floor = profile.get("min_salary")
    cutoff = (datetime.utcnow() - timedelta(days=45)).strftime("%Y-%m-%d")

    kept, dropped = [], []
    for j in jobs:
        if modes and j.work_mode not in modes:
            dropped.append(f"{j.title}: work mode {j.work_mode}")
            continue
        if locs and j.work_mode != "remote":
            if not any(l.split(" - ")[0] in j.location.lower() or "remote" in l for l in locs):
                dropped.append(f"{j.title}: location {j.location}")
                continue
        if floor and j.salary_max and j.salary_max < floor:
            dropped.append(f"{j.title}: below salary floor")
            continue
        blob = f"{j.company} {j.title} {j.description}".lower()
        if any(x in blob for x in exclusions):
            dropped.append(f"{j.title}: matched an exclusion")
            continue
        if j.posted_at and j.posted_at < cutoff:
            dropped.append(f"{j.title}: stale posting")
            continue
        kept.append(j)
    return kept, dropped


def rubric_score(profile: dict, scored_jobs: list[tuple]) -> dict[int, dict]:
    """Batch the survivors through the cheap model. `scored_jobs` is
    [(job_id, job), ...]."""
    profile_block = db.dumps({
        "target_titles": profile.get("target_titles"),
        "seniority": profile.get("seniority"),
        "years_experience": profile.get("years_experience"),
        "skills": profile.get("must_have_skills"),
        "nice_to_have": profile.get("nice_to_have_skills"),
        "locations": profile.get("locations"),
        "work_mode": profile.get("work_mode"),
        "min_salary": profile.get("min_salary"),
        "exclusions": profile.get("exclusions"),
    })

    results: dict[int, dict] = {}
    for i in range(0, len(scored_jobs), config.RUBRIC_BATCH_SIZE):
        batch = scored_jobs[i:i + config.RUBRIC_BATCH_SIZE]
        blocks = []
        for jid, j in batch:
            sal = f"{j.currency} {j.salary_min or '?'}-{j.salary_max or '?'}"
            blocks.append(
                f'<job id="{jid}">\n{j.title} at {j.company}\n'
                f"Location: {j.location} ({j.work_mode}) | Salary: {sal}\n"
                f"{j.description[:1800]}\n</job>"
            )
        out = llm.call_tool(
            agent="A2.score",
            system=SCORE_SYSTEM,
            user=f"<profile>{profile_block}</profile>\n\n" + "\n\n".join(blocks),
            tool=SCORE_TOOL,
            model=config.MODEL_FAST,
        )
        for s in out.get("scores", []):
            results[int(s["job_id"])] = s
    return results


async def run(user_id: str) -> dict:
    """The full discovery pipeline. Returns a stage-by-stage report -- being able
    to see where jobs were lost is what makes ranking debuggable."""
    profile = intake.get_profile(user_id)
    if not profile:
        raise ValueError("No profile yet -- run intake first.")

    # 1. plan
    queries = plan_queries(profile)

    # 2. fetch
    raw_jobs, source_report = await fan_out(queries)

    # 3a. dedupe + persist
    id_map = upsert_jobs(raw_jobs)
    unique = {}
    for j in raw_jobs:
        unique.setdefault(j.content_hash(), j)
    jobs = list(unique.values())

    # 3b. hard rules
    kept, dropped = hard_filter(jobs, profile)

    # 3c. vector prefilter -- the cost gate
    ptext = intake.profile_text(profile)
    sims = matching.score(ptext, [f"{j.title} {j.company} {j.description}" for j in kept])
    ranked = sorted(zip(kept, sims), key=lambda x: x[1], reverse=True)
    survivors = ranked[:config.PREFILTER_KEEP]

    # 4. rubric scoring, only for jobs not already scored for this user
    with db.cursor() as conn:
        seen = {r["job_id"] for r in conn.execute(
            "SELECT job_id FROM job_matches WHERE user_id = ?", (user_id,))}

    to_score = [(id_map[j.content_hash()], j) for j, _ in survivors
                if id_map[j.content_hash()] not in seen]
    sim_by_id = {id_map[j.content_hash()]: s for j, s in survivors}

    scores = rubric_score(profile, to_score) if to_score else {}

    new_matches = 0
    with db.cursor() as conn:
        for jid, _job in to_score:
            s = scores.get(jid)
            if not s:
                continue
            vec = sim_by_id.get(jid, 0.0)
            final = round(0.35 * (vec * 100) + 0.65 * s["score"], 1)
            conn.execute(
                """INSERT OR IGNORE INTO job_matches
                   (user_id, job_id, vector_score, rubric_score, final_score,
                    reasoning, gaps)
                   VALUES (?,?,?,?,?,?,?)""",
                (user_id, jid, vec, s["score"], final, s.get("reasoning", ""),
                 db.dumps(s.get("gaps", []))),
            )
            new_matches += 1

    return {
        "queries": [q.keywords for q in queries],
        "sources": source_report,
        "fetched": len(raw_jobs),
        "after_dedupe": len(jobs),
        "after_rules": len(kept),
        "rules_dropped": dropped[:12],
        "sent_to_llm": len(to_score),
        "new_matches": new_matches,
        "already_known": len(survivors) - len(to_score),
    }


def list_matches(user_id: str, status: str | None = None, min_score: float = 0) -> list[dict]:
    sql = """SELECT m.*, j.title, j.company, j.location, j.work_mode, j.url,
                    j.source, j.salary_min, j.salary_max, j.currency, j.posted_at,
                    substr(j.description, 1, 400) AS snippet
             FROM job_matches m JOIN jobs j ON j.id = m.job_id
             WHERE m.user_id = ? AND m.final_score >= ?"""
    params: list = [user_id, min_score]
    if status:
        sql += " AND m.status = ?"
        params.append(status)
    sql += " ORDER BY m.final_score DESC"
    with db.cursor() as conn:
        rows = conn.execute(sql, params).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["gaps"] = db.loads(d.get("gaps"), [])
        out.append(d)
    return out


def set_status(user_id: str, match_id: int, status: str) -> None:
    with db.cursor() as conn:
        conn.execute(
            "UPDATE job_matches SET status = ? WHERE id = ? AND user_id = ?",
            (status, match_id, user_id),
        )
