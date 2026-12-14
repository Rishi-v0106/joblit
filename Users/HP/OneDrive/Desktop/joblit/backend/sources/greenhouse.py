"""Greenhouse public job boards. Free, no API key, no rate limit worth worrying
about, and the listings are first-party -- direct apply links and no aggregator
duplication. Curate a list of target companies in GREENHOUSE_BOARDS."""
from __future__ import annotations

import asyncio
import re

import httpx

from .. import config
from .base import Job, JobSource, SearchQuery, infer_work_mode

BOARD_URL = "https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true"
TAG_RE = re.compile(r"<[^>]+>")


def strip_html(raw: str) -> str:
    text = TAG_RE.sub(" ", raw or "")
    for entity, char in (("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"),
                         ("&nbsp;", " "), ("&#39;", "'"), ("&quot;", '"')):
        text = text.replace(entity, char)
    return re.sub(r"\s+", " ", text).strip()


class GreenhouseSource(JobSource):
    name = "greenhouse"

    def __init__(self) -> None:
        self.boards = config.GREENHOUSE_BOARDS
        self.enabled = bool(self.boards)

    async def _fetch_board(self, http: httpx.AsyncClient, board: str) -> list[Job]:
        try:
            resp = await http.get(BOARD_URL.format(board=board))
            resp.raise_for_status()
            data = resp.json()
        except Exception:
            return []          # one dead board must never fail the whole run

        jobs = []
        for r in data.get("jobs", []):
            desc = strip_html(r.get("content", ""))[:6000]
            loc = (r.get("location") or {}).get("name", "")
            jobs.append(Job(
                source=self.name,
                source_job_id=str(r.get("id", "")),
                url=r.get("absolute_url", ""),
                title=(r.get("title") or "").strip(),
                company=board.replace("-", " ").title(),
                location=loc,
                work_mode=infer_work_mode(desc, loc),
                description=desc,
                currency="USD",
                posted_at=(r.get("updated_at") or "")[:10],
            ))
        return jobs

    async def search(self, q: SearchQuery) -> list[Job]:
        if not self.enabled:
            return []
        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as http:
            results = await asyncio.gather(
                *[self._fetch_board(http, b) for b in self.boards]
            )
        jobs = [j for batch in results for j in batch]

        # Greenhouse has no server-side search, so filter client-side.
        terms = [t for t in q.keywords.lower().split() if len(t) > 2]
        if terms:
            jobs = [j for j in jobs
                    if any(t in f"{j.title} {j.description}".lower() for t in terms)]
        return jobs[:q.max_results]
