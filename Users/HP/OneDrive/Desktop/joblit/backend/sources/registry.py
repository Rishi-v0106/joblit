"""Source registry + parallel fan-out. One dead source degrades the run; it
never fails it."""
from __future__ import annotations

import asyncio

from .. import config
from .adzuna import AdzunaSource
from .base import Job, SearchQuery
from .greenhouse import GreenhouseSource
from .mock_source import MockSource


def active_sources():
    sources = [AdzunaSource(), GreenhouseSource()]
    if config.USE_MOCK_JOBS:
        sources.append(MockSource())
    return [s for s in sources if s.enabled]


async def fan_out(queries: list[SearchQuery]) -> tuple[list[Job], list[dict]]:
    sources = active_sources()
    tasks, labels = [], []
    for src in sources:
        for q in queries:
            tasks.append(src.search(q))
            labels.append({"source": src.name, "query": q.keywords})

    results = await asyncio.gather(*tasks, return_exceptions=True)

    jobs: list[Job] = []
    report: list[dict] = []
    for label, res in zip(labels, results):
        if isinstance(res, Exception):
            report.append({**label, "ok": False, "count": 0, "error": str(res)})
        else:
            jobs.extend(res)
            report.append({**label, "ok": True, "count": len(res)})
    return jobs, report
