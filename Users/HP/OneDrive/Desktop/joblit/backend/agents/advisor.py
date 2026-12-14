"""AGENT 3 -- ADVISOR & NOTIFIER.

Two subsystems that happen to share a model:
  (a) resume advisory  -- general critique, job-tailored critique, and the
      aggregate gap analysis across the user's match history
  (b) notification engine -- threshold rules, daily caps, suppression

The aggregate gap analysis is the payoff for coupling the agents: Agent 2
already computed per-job skill gaps during scoring, so Agent 3 starts from real
data instead of re-reading every job.

Grounding rule, enforced both in the prompt and in code (`flag_unsupported`):
rewrites may restructure and sharpen wording, but may never introduce a number
that is not already in the resume. Invented metrics end up in real applications.
"""
from __future__ import annotations

import re
from collections import Counter

from .. import config, db, llm

CRITIQUE_TOOL = {
    "name": "emit_resume_critique",
    "description": "Critique a resume and propose concrete, grounded rewrites.",
    "input_schema": {
        "type": "object",
        "properties": {
            "overall_score": {"type": "integer", "minimum": 0, "maximum": 100},
            "summary": {"type": "string"},
            "findings": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "severity": {"type": "string", "enum": ["high", "medium", "low"]},
                        "section": {"type": "string"},
                        "issue": {"type": "string"},
                        "original": {"type": "string"},
                        "rewrite": {"type": "string"},
                        "rationale": {"type": "string"},
                    },
                    "required": ["severity", "issue", "original", "rewrite"],
                },
            },
            "ats_issues": {"type": "array", "items": {"type": "string"}},
            "keyword_gaps": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["overall_score", "summary", "findings", "ats_issues"],
    },
}

CRITIQUE_SYSTEM = """You are a resume reviewer for technical roles. You give \
specific, actionable edits -- never generic advice like "add more detail".

THE GROUNDING RULE, which overrides everything else: you may restructure, \
re-verb, and sharpen wording, but you may NOT introduce facts. No invented \
metrics, percentages, team sizes, employers, or dates. If a bullet needs a \
number to land, write the rewrite with an explicit placeholder like \
"[add: % latency reduction]" so the candidate fills it in. A fabricated metric \
on a resume is a serious harm -- it goes to real employers under their name.

Prioritise, in order:
  1. Duty statements that should be outcome statements ("responsible for X" -> \
     what changed because of them)
  2. Bullets with no quantification where quantification is plausible
  3. Missing keywords the target role screens for
  4. ATS parsing risks (multi-column layouts, text in images, no skills section)

Score honestly. A typical mid-level resume is 60-75. Reserve 85+ for resumes \
that need almost nothing."""

GAP_TOOL = {
    "name": "emit_gap_analysis",
    "description": "Turn aggregate skill-gap frequency data into a learning plan.",
    "input_schema": {
        "type": "object",
        "properties": {
            "summary": {"type": "string"},
            "recommendations": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "skill": {"type": "string"},
                        "appears_in": {"type": "integer"},
                        "impact": {"type": "string"},
                        "action": {"type": "string"},
                    },
                    "required": ["skill", "action"],
                },
            },
        },
        "required": ["summary", "recommendations"],
    },
}

GAP_SYSTEM = """You are given how often each missing skill appeared across a \
candidate's real job matches. Turn it into a short, prioritised learning plan.

Lead with frequency -- "Kubernetes appears in 34 of your 50 matches" is far more \
persuasive than "consider learning Kubernetes". Recommend at most 5 skills; a \
list of 20 is the same as no list. For each, give one concrete action that could \
plausibly be finished in two weeks."""

NUM_RE = re.compile(r"\d[\d,.]*\s*%?")


def flag_unsupported(findings: list[dict], resume_text: str) -> list[dict]:
    """Post-validation of the grounding rule: any number in a rewrite that does
    not appear in the source resume gets flagged for confirmation before the
    user can accept it. Prompts are guidance; this is enforcement."""
    source_nums = {n.strip().rstrip("%").replace(",", "")
                   for n in NUM_RE.findall(resume_text)}
    for f in findings:
        new_nums = {n.strip().rstrip("%").replace(",", "")
                    for n in NUM_RE.findall(f.get("rewrite", ""))}
        invented = sorted(
            n for n in new_nums - source_nums
            if len(n) > 1 or n not in "0123456789"   # ignore bare single digits
        )
        f["needs_confirmation"] = bool(invented)
        f["unsupported_numbers"] = invented
    return findings


def _resume(user_id: str, resume_id: int | None):
    with db.cursor() as conn:
        if resume_id:
            row = conn.execute(
                "SELECT * FROM resumes WHERE id = ? AND user_id = ?",
                (resume_id, user_id)).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM resumes WHERE user_id = ? ORDER BY id DESC LIMIT 1",
                (user_id,)).fetchone()
    return row


def critique(user_id: str, resume_id: int | None = None,
             job_id: int | None = None, target_role: str = "") -> dict:
    row = _resume(user_id, resume_id)
    if not row:
        raise ValueError("No resume on file.")
    resume_text = row["raw_text"]

    context = f"Target role: {target_role or 'general technical roles'}"
    if job_id:
        with db.cursor() as conn:
            job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            match = conn.execute(
                "SELECT gaps FROM job_matches WHERE user_id=? AND job_id=?",
                (user_id, job_id)).fetchone()
        if job:
            # Reuse Agent 2's gap analysis rather than recomputing it.
            known_gaps = db.loads(match["gaps"], []) if match else []
            context = (
                f"Tailor the critique to this specific job:\n"
                f"{job['title']} at {job['company']}\n{job['description'][:2500]}\n\n"
                f"Skill gaps already identified by the matching agent: "
                f"{', '.join(known_gaps) or 'none'}"
            )

    out = llm.call_tool(
        agent="A3.critique",
        system=CRITIQUE_SYSTEM,
        user=f"{context}\n\nResume:\n\n{resume_text[:18000]}",
        tool=CRITIQUE_TOOL,
        model=config.MODEL_SMART,
        max_tokens=6000,
    )
    out["findings"] = flag_unsupported(out.get("findings", []), resume_text)
    out["resume_id"] = row["id"]

    with db.cursor() as conn:
        conn.execute(
            "INSERT INTO critiques (user_id, resume_id, job_id, data) VALUES (?,?,?,?)",
            (user_id, row["id"], job_id, db.dumps(out)),
        )
    return out


def gap_analysis(user_id: str) -> dict:
    """The highest-value output: what is systematically costing this person
    matches, computed across their whole history rather than one job."""
    with db.cursor() as conn:
        rows = conn.execute(
            "SELECT gaps, final_score FROM job_matches WHERE user_id = ? "
            "ORDER BY final_score DESC LIMIT 50", (user_id,)).fetchall()

    total = len(rows)
    if not total:
        return {"summary": "No matches yet -- run a job search first.",
                "recommendations": [], "total_matches": 0, "frequency": []}

    counter: Counter = Counter()
    canonical: dict[str, str] = {}   # lowercase key -> best-cased label
    for r in rows:
        for g in db.loads(r["gaps"], []):
            skill = g.strip()
            if not skill:
                continue
            key = skill.lower()
            # Keep whichever spelling carries more capitals: "gRPC" over "grpc".
            best = canonical.get(key)
            if best is None or sum(c.isupper() for c in skill) > sum(c.isupper() for c in best):
                canonical[key] = skill
            counter[key] += 1

    freq = [{"skill": canonical.get(k, k), "count": c, "pct": round(100 * c / total)}
            for k, c in counter.most_common(12)]
    if not freq:
        return {"summary": "No recurring skill gaps found across your matches -- "
                           "your resume covers what these roles ask for.",
                "recommendations": [], "total_matches": total, "frequency": []}

    out = llm.call_tool(
        agent="A3.gaps",
        system=GAP_SYSTEM,
        user=f"Total matches analysed: {total}\nMissing-skill frequency:\n"
             + db.dumps(freq),
        tool=GAP_TOOL,
        model=config.MODEL_SMART,
    )
    # The mock path returns no recommendations; synthesise them from the counts
    # so the feature is demoable without a key.
    if not out.get("recommendations"):
        out["recommendations"] = [
            {"skill": f["skill"], "appears_in": f["count"],
             "impact": f"Requested in {f['pct']}% of your matches.",
             "action": f"Ship one small project using {f['skill']} and add it "
                       f"to your resume with a measurable outcome."}
            for f in freq[:5]
        ]
        out["summary"] = (
            f"Across your top {total} matches, {freq[0]['skill']} is the single "
            f"biggest gap -- it appears in {freq[0]['pct']}% of them and is not "
            f"on your resume.")
    out["total_matches"] = total
    out["frequency"] = freq
    return out


# --- Notification engine ----------------------------------------------------

def run_notifications(user_id: str) -> list[dict]:
    """Threshold rules + daily caps + suppression. Notification fatigue is what
    kills these products, so the caps are hard and enforced here."""
    with db.cursor() as conn:
        sent_today = conn.execute(
            "SELECT COUNT(*) c FROM notifications WHERE user_id = ? AND kind='instant' "
            "AND date(created_at) = date('now')", (user_id,)).fetchone()["c"]

        candidates = conn.execute(
            """SELECT m.id, m.job_id, m.final_score, m.reasoning,
                      j.title, j.company, j.location, j.url
               FROM job_matches m JOIN jobs j ON j.id = m.job_id
               WHERE m.user_id = ? AND m.status = 'new' AND m.notified_at IS NULL
               ORDER BY m.final_score DESC""", (user_id,)).fetchall()

    created = []
    slots = max(0, config.MAX_INSTANT_ALERTS_PER_DAY - sent_today)

    with db.cursor() as conn:
        for r in candidates:
            if r["final_score"] >= config.INSTANT_ALERT_THRESHOLD and slots > 0:
                kind, slots = "instant", slots - 1
            elif r["final_score"] >= config.DIGEST_THRESHOLD:
                kind = "digest"
            else:
                continue
            payload = {
                "match_id": r["id"], "job_id": r["job_id"],
                "title": r["title"], "company": r["company"],
                "location": r["location"], "url": r["url"],
                "score": r["final_score"],
                # Every alert carries a one-line why. A bare score trains people
                # to ignore notifications.
                "why": f"{round(r['final_score'])}% match -- {r['reasoning']}",
            }
            conn.execute(
                "INSERT INTO notifications (user_id, kind, payload) VALUES (?,?,?)",
                (user_id, kind, db.dumps(payload)))
            conn.execute(
                "UPDATE job_matches SET notified_at = CURRENT_TIMESTAMP WHERE id = ?",
                (r["id"],))
            created.append({"kind": kind, **payload})
    return created


def list_notifications(user_id: str) -> list[dict]:
    with db.cursor() as conn:
        rows = conn.execute(
            "SELECT * FROM notifications WHERE user_id = ? ORDER BY id DESC LIMIT 50",
            (user_id,)).fetchall()
    return [{"id": r["id"], "kind": r["kind"], "created_at": r["created_at"],
             "read": r["read"], **db.loads(r["payload"], {})} for r in rows]
