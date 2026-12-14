"""AGENT 1 -- INTAKE.

Parses the resume, then asks only the questions the resume cannot answer.
Two hard guardrails, both enforced in Python rather than in the prompt:
  1. Question count is capped (config.MAX_INTAKE_QUESTIONS).
  2. Extraction is null-biased -- a missing field is correct, a plausible guess
     is a bug. The system prompt says so and the schema allows nulls everywhere.
"""
from __future__ import annotations

import re

from .. import config, db, llm

PARSE_TOOL = {
    "name": "emit_parsed_resume",
    "description": "Emit structured resume data extracted verbatim from the text.",
    "input_schema": {
        "type": "object",
        "properties": {
            "contact": {
                "type": "object",
                "properties": {
                    "name": {"type": ["string", "null"]},
                    "email": {"type": ["string", "null"]},
                    "phone": {"type": ["string", "null"]},
                },
            },
            "experience": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string"},
                        "company": {"type": "string"},
                        "start": {"type": ["string", "null"]},
                        "end": {"type": ["string", "null"]},
                        "is_current": {"type": "boolean"},
                        "bullets": {"type": "array", "items": {"type": "string"}},
                        "tech": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["title", "company"],
                },
            },
            "education": {"type": "array", "items": {"type": "string"}},
            "skills": {"type": "array", "items": {"type": "string"}},
            "certifications": {"type": "array", "items": {"type": "string"}},
            "total_years_experience": {"type": "number"},
            "inferred_current_title": {"type": "string"},
            "detected_gaps": {
                "type": "array",
                "description": "Employment gaps over 6 months, as 'Mar 2021 - Nov 2021'.",
                "items": {"type": "string"},
            },
        },
        "required": ["contact", "experience", "skills", "total_years_experience"],
    },
}

PARSE_SYSTEM = """You extract structured data from resumes. You are an \
extractor, not an assistant.

Absolute rule: if a field is not explicitly present in the resume text, return \
null or an empty array. Do not infer, estimate, normalise, or fill from typical \
patterns. An empty field is a correct answer. A plausible-looking guess is a bug \
that will end up in a job application.

Copy bullet text verbatim. Do not rewrite, summarise, or improve it -- a later \
agent handles that, and it needs the original wording."""

QUESTION_TOOL = {
    "name": "emit_intake_questions",
    "description": "Emit only the questions the resume cannot already answer.",
    "input_schema": {
        "type": "object",
        "properties": {
            "questions": {
                "type": "array",
                "maxItems": config.MAX_INTAKE_QUESTIONS,
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "question": {"type": "string"},
                        "type": {"type": "string", "enum": ["single", "multi", "number", "text"]},
                        "why": {"type": "string", "description": "One line: why this is being asked."},
                        "suggestions": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["id", "question", "type"],
                },
            }
        },
        "required": ["questions"],
    },
}

QUESTION_SYSTEM = f"""You design a short intake conversation for a job seeker \
whose resume you have already parsed.

Ask ONLY what the resume cannot tell you: target roles, location and work-mode \
preference, salary floor, availability, and things they want to avoid. Never ask \
for information already visible in the parsed resume.

Hard limit: {config.MAX_INTAKE_QUESTIONS} questions. Fewer is better. Every \
question must change which jobs get surfaced -- if the answer would not alter \
the search, do not ask it.

For target roles, pre-fill `suggestions` with concrete titles inferred from their \
actual experience, so they can confirm rather than type."""


def rank_skills(skills: list, raw_text: str) -> list:
    """Order skills by prominence in the resume, not alphabetically.

    This matters downstream: the search planner takes the top N skills to build
    queries, and "Agile" appearing before "Kafka" produces useless searches."""
    low = raw_text.lower()

    def weight(skill: str) -> tuple:
        pattern = r"(?<![a-z0-9+#.])" + re.escape(skill.lower()) + r"(?![a-z0-9+#])"
        hits = [m.start() for m in re.finditer(pattern, low)]
        # More mentions first; ties broken by how early the skill appears.
        return (-len(hits), hits[0] if hits else 10 ** 6)

    return sorted(skills, key=weight)


def parse_resume(user_id: str, filename: str, raw_text: str) -> dict:
    parsed = llm.call_tool(
        agent="A1.parse",
        system=PARSE_SYSTEM,
        user=f"Resume text:\n\n{raw_text[:20000]}",
        tool=PARSE_TOOL,
        model=config.MODEL_FAST,       # extraction is a cheap-model job
    )
    parsed["skills"] = rank_skills(parsed.get("skills", []), raw_text)
    with db.cursor() as conn:
        cur = conn.execute(
            "INSERT INTO resumes (user_id, filename, raw_text, parsed_json) "
            "VALUES (?,?,?,?)",
            (user_id, filename, raw_text, db.dumps(parsed)),
        )
        resume_id = cur.lastrowid
    return {"resume_id": resume_id, "parsed": parsed}


def build_questions(parsed: dict) -> list[dict]:
    summary = {
        "titles": [e.get("title") for e in parsed.get("experience", [])][:4],
        "companies": [e.get("company") for e in parsed.get("experience", [])][:4],
        "skills": parsed.get("skills", [])[:25],
        "years": parsed.get("total_years_experience"),
        "education": parsed.get("education", []),
    }
    out = llm.call_tool(
        agent="A1.questions",
        system=QUESTION_SYSTEM,
        user=f"Parsed resume summary:\n{db.dumps(summary)}",
        tool=QUESTION_TOOL,
        model=config.MODEL_SMART,
    )
    # The cap is enforced here, in code -- not trusted to the model.
    return out.get("questions", [])[:config.MAX_INTAKE_QUESTIONS]


def _as_list(value) -> list:
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return [v for v in value if v not in (None, "")]
    return [value]


def save_profile(user_id: str, resume_id: int, parsed: dict, answers: dict) -> dict:
    """Merge resume-derived facts with the user's answers. Answers win."""
    profile = {
        "target_titles": _as_list(answers.get("target_titles"))
                         or [parsed.get("inferred_current_title", "Software Engineer")],
        "seniority": answers.get("seniority") or _seniority(parsed),
        "must_have_skills": parsed.get("skills", [])[:12],
        "nice_to_have_skills": parsed.get("skills", [])[12:24],
        "locations": _as_list(answers.get("locations")) or ["Remote - India"],
        "work_mode": _as_list(answers.get("work_mode")) or ["remote", "hybrid", "onsite"],
        "min_salary": _to_number(answers.get("min_salary")),
        "currency": answers.get("currency", "INR"),
        "employment_types": _as_list(answers.get("employment_types")) or ["fulltime"],
        "exclusions": _as_list(answers.get("exclusions")),
        "years_experience": parsed.get("total_years_experience", 0),
        "notice_period_days": _to_number(answers.get("notice_period_days")),
        "raw_answers": answers,
    }
    with db.cursor() as conn:
        conn.execute(
            "INSERT INTO profiles (user_id, resume_id, data, updated_at) "
            "VALUES (?,?,?,CURRENT_TIMESTAMP) "
            "ON CONFLICT(user_id) DO UPDATE SET resume_id=excluded.resume_id, "
            "data=excluded.data, updated_at=CURRENT_TIMESTAMP",
            (user_id, resume_id, db.dumps(profile)),
        )
    return profile


def _to_number(value):
    try:
        return float(str(value).replace(",", "").strip()) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _seniority(parsed: dict) -> str:
    years = parsed.get("total_years_experience") or 0
    title = (parsed.get("inferred_current_title") or "").lower()
    if any(w in title for w in ("principal", "distinguished", "architect")):
        return "principal"
    if any(w in title for w in ("lead", "staff", "head", "manager", "director")):
        return "lead"
    if "senior" in title or "sr" in title:
        return "senior"
    if years >= 7:
        return "lead"
    if years >= 4:
        return "senior"
    if years >= 1.5:
        return "mid"
    return "junior"


def get_profile(user_id: str) -> dict | None:
    with db.cursor() as conn:
        row = conn.execute(
            "SELECT resume_id, data, updated_at FROM profiles WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    if not row:
        return None
    profile = db.loads(row["data"], {})
    profile["resume_id"] = row["resume_id"]
    profile["updated_at"] = row["updated_at"]
    return profile


def profile_text(profile: dict) -> str:
    """Flatten the profile into the text used for vector similarity."""
    return " ".join([
        " ".join(profile.get("target_titles", [])),
        profile.get("seniority", ""),
        " ".join(profile.get("must_have_skills", [])),
        " ".join(profile.get("nice_to_have_skills", [])),
        " ".join(profile.get("locations", [])),
        " ".join(profile.get("work_mode", [])),
    ])
