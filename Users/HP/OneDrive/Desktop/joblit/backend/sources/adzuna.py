"""Adzuna adapter -- free tier (~1000 calls/month), covers India plus 11 other
countries, and exposes salary histograms. Register at developer.adzuna.com and
set ADZUNA_APP_ID / ADZUNA_APP_KEY."""
from __future__ import annotations

import httpx

from .. import config
from .base import Job, JobSource, SearchQuery, infer_work_mode

BASE = "https://api.adzuna.com/v1/api/jobs"


class AdzunaSource(JobSource):
    name = "adzuna"

    def __init__(self) -> None:
        self.enabled = bool(config.ADZUNA_APP_ID and config.ADZUNA_APP_KEY)

    async def search(self, q: SearchQuery) -> list[Job]:
        if not self.enabled:
            return []
        params = {
            "app_id": config.ADZUNA_APP_ID,
            "app_key": config.ADZUNA_APP_KEY,
            "results_per_page": min(q.max_results, 50),
            "what": q.keywords,
            "content-type": "application/json",
        }
        if q.location:
            params["where"] = q.location

        url = f"{BASE}/{config.ADZUNA_COUNTRY}/search/1"
        async with httpx.AsyncClient(timeout=20) as http:
            resp = await http.get(url, params=params)
            resp.raise_for_status()
            payload = resp.json()

        jobs = []
        for r in payload.get("results", []):
            desc = r.get("description", "") or ""
            loc = (r.get("location") or {}).get("display_name", "")
            jobs.append(Job(
                source=self.name,
                source_job_id=str(r.get("id", "")),
                url=r.get("redirect_url", ""),
                title=r.get("title", "").strip(),
                company=(r.get("company") or {}).get("display_name", "").strip(),
                location=loc,
                work_mode=infer_work_mode(desc, loc),
                description=desc,
                salary_min=r.get("salary_min"),
                salary_max=r.get("salary_max"),
                currency="INR" if config.ADZUNA_COUNTRY == "in" else "USD",
                employment_type="fulltime",
                posted_at=(r.get("created") or "")[:10],
            ))
        return jobs

    async def salary_histogram(self, keywords: str) -> dict:
        """Used by the intake agent to anchor salary expectations in market data."""
        if not self.enabled:
            return {}
        async with httpx.AsyncClient(timeout=20) as http:
            resp = await http.get(
                f"{BASE}/{config.ADZUNA_COUNTRY}/histogram",
                params={"app_id": config.ADZUNA_APP_ID,
                        "app_key": config.ADZUNA_APP_KEY, "what": keywords},
            )
            resp.raise_for_status()
            return resp.json().get("histogram", {})
