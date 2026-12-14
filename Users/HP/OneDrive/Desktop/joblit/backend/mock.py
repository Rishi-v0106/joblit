"""Deterministic stand-ins for Claude, used when no API key is set.

These are not random stubs -- they run real regex/heuristic extraction over the
actual input so the whole product is demoable and the shape of every response
exactly matches what the live model returns. Swapping in a real key changes
quality, not plumbing.
"""
from __future__ import annotations

import re

SKILL_VOCAB = [
    "python", "java", "javascript", "typescript", "go", "golang", "rust", "c++",
    "c#", "ruby", "php", "kotlin", "swift", "scala", "sql", "r",
    "react", "angular", "vue", "next.js", "node.js", "express", "django",
    "flask", "fastapi", "spring", "spring boot", "rails", ".net",
    "aws", "azure", "gcp", "docker", "kubernetes", "terraform", "ansible",
    "jenkins", "github actions", "ci/cd", "linux",
    "postgresql", "postgres", "mysql", "mongodb", "redis", "elasticsearch",
    "kafka", "rabbitmq", "spark", "hadoop", "airflow", "snowflake", "dbt",
    "pandas", "numpy", "pytorch", "tensorflow", "scikit-learn", "llm", "nlp",
    "machine learning", "deep learning", "data analysis", "tableau", "power bi",
    "graphql", "rest api", "grpc", "microservices", "system design",
    "git", "agile", "scrum", "jira", "figma", "product management",
]

SENIORITY_MARKERS = {
    "principal": ["principal", "distinguished", "architect"],
    "lead": ["lead", "staff", "head of", "manager", "director"],
    "senior": ["senior", "sr.", "sr "],
    "junior": ["junior", "jr.", "intern", "trainee", "fresher", "graduate"],
}

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PHONE_RE = re.compile(r"(?:\+\d{1,3}[\s-]?)?\(?\d{3,5}\)?[\s.-]?\d{3,4}[\s.-]?\d{4}")
YEARS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)", re.I)
DATE_RANGE_RE = re.compile(
    r"((?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s*\d{4}|\d{4})"
    r"\s*(?:-|--|to|–|—)\s*"
    r"((?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s*\d{4}|\d{4}|present|current)",
    re.I,
)
TITLE_HINTS = [
    "engineer", "developer", "scientist", "analyst", "manager", "designer",
    "architect", "consultant", "administrator", "specialist", "lead",
]


CANONICAL = {
    "fastapi": "FastAPI", "postgresql": "PostgreSQL", "postgres": "PostgreSQL",
    "mysql": "MySQL", "mongodb": "MongoDB", "graphql": "GraphQL",
    "javascript": "JavaScript", "typescript": "TypeScript", "nodejs": "Node.js",
    "node.js": "Node.js", "next.js": "Next.js", "github actions": "GitHub Actions",
    "ci/cd": "CI/CD", "rest api": "REST API", "grpc": "gRPC", "llm": "LLM",
    "nlp": "NLP", "pytorch": "PyTorch", "tensorflow": "TensorFlow",
    "scikit-learn": "scikit-learn", "numpy": "NumPy", "dbt": "dbt",
    "go": "Go", "golang": "Go", "power bi": "Power BI", "elasticsearch": "Elasticsearch",
    "rabbitmq": "RabbitMQ", "jira": "Jira", ".net": ".NET", "c#": "C#",
    "c++": "C++", "aws": "AWS", "gcp": "GCP", "sql": "SQL", "r": "R",
}


def canon(skill: str) -> str:
    return CANONICAL.get(skill, skill.title() if len(skill) > 3 else skill.upper())


def find_skills(text: str) -> list[str]:
    low = text.lower()
    found = []
    for skill in SKILL_VOCAB:
        if re.search(r"(?<![a-z0-9+#.])" + re.escape(skill) + r"(?![a-z0-9+#])", low):
            found.append(canon(skill))
    return sorted(set(found), key=str.lower)


def guess_seniority(text: str, years: float) -> str:
    low = text.lower()[:2000]
    for level, markers in SENIORITY_MARKERS.items():
        if any(m in low for m in markers):
            return level
    if years >= 10:
        return "principal"
    if years >= 7:
        return "lead"
    if years >= 4:
        return "senior"
    if years >= 1.5:
        return "mid"
    return "junior"


def _parsed_resume(text: str) -> dict:
    emails = EMAIL_RE.findall(text)
    phones = PHONE_RE.findall(text)
    years_hits = [float(y) for y in YEARS_RE.findall(text)]
    years = max(years_hits) if years_hits else 0.0

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    # Drop the prompt's own label lines ("Resume text:", "Target role: ...").
    lines = [ln for ln in lines if not re.match(r"^[A-Za-z ]{,20}:$", ln)]
    name = ""
    for ln in lines[:5]:
        if EMAIL_RE.search(ln) or PHONE_RE.search(ln):
            continue
        words = ln.split()
        if 1 < len(words) <= 4 and not any(c.isdigit() for c in ln) \
                and not ln.isupper() and ":" not in ln:
            name = ln.title()
            break

    # Experience entries: lines that look like job titles, paired with any
    # date range on the same or adjacent line.
    experience = []
    for i, ln in enumerate(lines):
        low = ln.lower()
        if len(ln) > 70 or ln.endswith(".") or len(ln.split()) > 9:
            continue
        if not any(h in low for h in TITLE_HINTS):
            continue
        window = " ".join(lines[i:i + 7])
        m = DATE_RANGE_RE.search(" ".join(lines[i:i + 3]))
        bullets = [
            b.lstrip("-*• ").strip()
            for b in lines[i + 1:i + 6]
            if b.lstrip().startswith(("-", "*", "•"))
        ]
        experience.append({
            "title": re.split(r"\s+(?:at|@|\|,?)\s+", ln, maxsplit=1)[0].strip(" ,|-"),
            "company": (re.split(r"\s+(?:at|@|\|)\s+", ln, maxsplit=1) + [""])[1].strip(" ,|-"),
            "start": m.group(1) if m else None,
            "end": m.group(2) if m else None,
            "is_current": bool(m and m.group(2).lower() in ("present", "current")),
            "bullets": bullets,
            "tech": find_skills(window)[:8],
        })
        if len(experience) >= 6:
            break

    if not years and experience:
        yrs = [int(y) for e in experience for y in
               re.findall(r"\d{4}", f"{e.get('start')} {e.get('end')}")]
        if yrs:
            years = max(2026 - min(yrs), 0)

    education = [
        ln for ln in lines
        if re.search(r"\b(b\.?tech|b\.?e\b|b\.?sc|m\.?tech|m\.?sc|mba|bachelor|master|ph\.?d)\b",
                     ln, re.I)
    ][:3]

    inferred = experience[0]["title"] if experience else "Software Engineer"
    return {
        "contact": {
            "name": name or None,
            "email": emails[0] if emails else None,
            "phone": phones[0].strip() if phones else None,
        },
        "experience": experience,
        "education": education,
        "skills": find_skills(text),
        "certifications": [],
        "total_years_experience": round(years, 1),
        "inferred_current_title": inferred,
        "detected_gaps": [],
    }


def _intake_questions(text: str) -> dict:
    parsed_skills = find_skills(text)
    top = ", ".join(parsed_skills[:4]) or "your background"
    return {
        "questions": [
            {"id": "target_titles", "type": "multi",
             "question": "Which roles are you targeting?",
             "why": f"Inferred from {top}, but confirm before I search.",
             "suggestions": ["Backend Engineer", "Full Stack Engineer",
                             "Platform Engineer", "Data Engineer"]},
            {"id": "locations", "type": "multi",
             "question": "Where do you want to work?",
             "why": "Drives the location filter on every source.",
             "suggestions": ["Bengaluru", "Hyderabad", "Pune", "Remote - India",
                             "Remote - Global"]},
            {"id": "work_mode", "type": "multi",
             "question": "Onsite, hybrid or remote?",
             "why": "Hard filter -- wrong mode is the top cause of bad matches.",
             "suggestions": ["remote", "hybrid", "onsite"]},
            {"id": "min_salary", "type": "number",
             "question": "Minimum annual salary you would accept?",
             "why": "Anything below this gets dropped before it reaches you.",
             "suggestions": []},
            {"id": "exclusions", "type": "multi",
             "question": "Anything you want to avoid?",
             "why": "Negative filters matter as much as positive ones.",
             "suggestions": ["Service companies", "On-call heavy roles",
                             "Early-stage startups", "Crypto"]},
        ]
    }


def _search_plan(text: str) -> dict:
    """Expand target titles into the adjacent titles employers actually post
    under -- a single query wastes the profile."""
    import json
    try:
        profile = json.loads(text.split("Profile:", 1)[1].strip())
    except Exception:
        profile = {}
    titles = profile.get("target_titles") or ["Software Engineer"]
    skills = (profile.get("skills") or [])[:3]
    locations = profile.get("locations") or [""]

    keywords = list(titles)
    for sk in skills:
        keywords.append(f"{sk} Developer")
    seniority = profile.get("seniority")
    if seniority in ("senior", "lead", "principal"):
        keywords += [f"Senior {t}" for t in titles[:2]]

    queries, seen = [], set()
    for kw in keywords:
        for loc in locations[:2]:
            key = (kw.lower(), loc.lower())
            if key in seen:
                continue
            seen.add(key)
            queries.append({"keywords": kw, "location": loc,
                            "rationale": "title expansion"})
    return {"queries": queries[:12]}


def _job_scores(text: str) -> dict:
    """Heuristic rubric: token overlap between the profile block and each job."""
    prof_match = re.search(r"<profile>(.*?)</profile>", text, re.S)
    prof_skills = set(find_skills(prof_match.group(1) if prof_match else text))
    blocks = re.findall(r"<job id=\"(\d+)\">(.*?)</job>", text, re.S)
    scores = []
    for jid, body in blocks:
        job_skills = set(find_skills(body))
        overlap = prof_skills & job_skills
        missing = sorted(job_skills - prof_skills)
        cover = len(overlap) / len(job_skills) if job_skills else 0.4
        title_line = body.strip().splitlines()[0].lower() if body.strip() else ""
        title_bonus = 12 if any(
            w in title_line for w in
            [s.lower() for s in list(prof_skills)[:5]] + ["engineer", "developer"]
        ) else 0
        score = int(min(98, 38 + cover * 50 + title_bonus))
        hit = ", ".join(sorted(overlap)[:3]) or "general profile fit"
        scores.append({
            "job_id": int(jid),
            "score": score,
            "reasoning": f"Overlaps on {hit}."
                         + (f" Missing {', '.join(missing[:3])}." if missing else ""),
            "gaps": missing[:6],
        })
    return {"scores": scores}


def _resume_critique(text: str) -> dict:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    bullets = [ln.lstrip("-*• ").strip() for ln in lines
               if ln.lstrip().startswith(("-", "*", "•"))]
    weak_verbs = ("responsible for", "worked on", "helped with", "assisted",
                  "involved in", "participated in", "tasked with")
    findings = []
    for b in bullets:
        low = b.lower()
        has_number = bool(re.search(r"\d", b))
        weak = next((v for v in weak_verbs if low.startswith(v) or f" {v}" in low), None)
        if weak:
            findings.append({
                "severity": "high", "section": "experience",
                "issue": f"Passive phrasing: '{weak}' describes duties, not impact.",
                "original": b,
                "rewrite": "[Action verb] " + re.sub(
                    "|".join(weak_verbs), "", low).strip().capitalize()
                    + " -- add the measurable outcome here.",
                "rationale": "Screeners scan for outcomes; duty statements read as filler.",
            })
        elif not has_number:
            findings.append({
                "severity": "medium", "section": "experience",
                "issue": "No quantified outcome.",
                "original": b,
                "rewrite": b.rstrip(".") + ", [add scale: %, latency, users, revenue].",
                "rationale": "Quantified bullets consistently outperform qualitative ones.",
            })
        if len(findings) >= 8:
            break

    ats = []
    if len(re.findall(r"\t|\s{4,}", text)) > 30:
        ats.append("Heavy tabular/column whitespace -- many ATS parsers read "
                   "multi-column layouts out of order.")
    if not EMAIL_RE.search(text):
        ats.append("No email address detected in the text layer.")
    if len(text) < 1200:
        ats.append("Resume is short; most screeners expect 450-800 words of substance.")
    if not re.search(r"\b(skills?|technical skills)\b", text, re.I):
        ats.append("No explicit Skills section -- keyword matchers rely on one.")

    score = max(35, 92 - len(findings) * 5 - len(ats) * 4)
    return {
        "overall_score": score,
        "summary": f"{len(findings)} bullet-level issues and {len(ats)} ATS risks found. "
                   "Biggest lever: convert duty statements into quantified outcomes.",
        "findings": findings,
        "ats_issues": ats,
        "keyword_gaps": [],
    }


def _gap_analysis(text: str) -> dict:
    return {"summary": "Computed from your match history.", "recommendations": []}


_ROUTES = {
    "emit_parsed_resume": _parsed_resume,
    "emit_intake_questions": _intake_questions,
    "emit_search_plan": _search_plan,
    "emit_job_scores": _job_scores,
    "emit_resume_critique": _resume_critique,
    "emit_gap_analysis": _gap_analysis,
}


def respond(tool_name: str, user_text: str) -> dict:
    handler = _ROUTES.get(tool_name)
    return handler(user_text) if handler else {}
