"""Every job source implements this interface. Adding Naukri (via TheirStack or
a partnership) or JSearch later is one new file -- never a refactor."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field, asdict


@dataclass
class Job:
    source: str
    source_job_id: str
    url: str
    title: str
    company: str
    location: str = ""
    work_mode: str = "onsite"          # onsite | hybrid | remote
    description: str = ""
    salary_min: float | None = None
    salary_max: float | None = None
    currency: str = "INR"
    employment_type: str = "fulltime"
    posted_at: str = ""

    def content_hash(self) -> str:
        def norm(s: str) -> str:
            s = re.sub(r"\b(inc|ltd|llc|pvt|private|limited|technologies|labs)\b",
                       "", (s or "").lower())
            return re.sub(r"[^a-z0-9]", "", s)
        key = norm(self.company) + norm(self.title) + norm(self.location)
        return hashlib.sha256(key.encode()).hexdigest()

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class SearchQuery:
    keywords: str
    location: str = ""
    work_mode: list = field(default_factory=list)
    max_results: int = 50


class JobSource:
    name = "base"
    enabled = True

    async def search(self, q: SearchQuery) -> list[Job]:
        raise NotImplementedError


def infer_work_mode(text: str, location: str = "") -> str:
    blob = f"{location} {text}".lower()
    if "remote" in blob or "work from home" in blob or "wfh" in blob:
        return "remote"
    if "hybrid" in blob:
        return "hybrid"
    return "onsite"
