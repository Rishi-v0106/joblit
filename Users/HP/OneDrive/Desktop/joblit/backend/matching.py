"""Cheap vector prefilter: TF-IDF + cosine similarity, implemented in ~60 lines
with no numpy/sklearn dependency.

In production this is replaced by a real embedding model (voyage-3 / Cohere)
stored in pgvector. The interface -- `score(profile_text, job_texts)` -> floats
in 0..1 -- stays identical, so the swap is one file.

The point of this stage is cost: it cuts hundreds of jobs down to a few dozen
*before* any of them reach an LLM.
"""
from __future__ import annotations

import math
import re
from collections import Counter

STOPWORDS = {
    "the", "and", "for", "with", "you", "our", "are", "will", "have", "this",
    "that", "from", "your", "who", "all", "can", "has", "not", "but", "job",
    "work", "team", "role", "about", "into", "more", "them", "they", "their",
    "what", "when", "which", "would", "should", "were", "been", "also", "any",
    "may", "each", "such", "than", "then", "there", "these", "those", "over",
}

TOKEN_RE = re.compile(r"[a-z0-9+#.]+")


def tokenize(text: str) -> list[str]:
    toks = TOKEN_RE.findall((text or "").lower())
    return [t for t in toks if len(t) > 2 and t not in STOPWORDS]


def _tf(tokens: list[str]) -> dict[str, float]:
    counts = Counter(tokens)
    total = sum(counts.values()) or 1
    return {t: c / total for t, c in counts.items()}


def _idf(docs: list[list[str]]) -> dict[str, float]:
    n = len(docs) or 1
    df: Counter = Counter()
    for doc in docs:
        df.update(set(doc))
    return {t: math.log((n + 1) / (c + 1)) + 1.0 for t, c in df.items()}


def _vec(tokens: list[str], idf: dict[str, float]) -> dict[str, float]:
    return {t: w * idf.get(t, 1.0) for t, w in _tf(tokens).items()}


def _cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    small, large = (a, b) if len(a) < len(b) else (b, a)
    dot = sum(w * large.get(t, 0.0) for t, w in small.items())
    na = math.sqrt(sum(w * w for w in a.values()))
    nb = math.sqrt(sum(w * w for w in b.values()))
    return dot / (na * nb) if na and nb else 0.0


def score(profile_text: str, job_texts: list[str]) -> list[float]:
    """Cosine similarity of the profile against each job. Returns 0..1."""
    docs = [tokenize(profile_text)] + [tokenize(t) for t in job_texts]
    idf = _idf(docs)
    pvec = _vec(docs[0], idf)
    return [round(_cosine(pvec, _vec(d, idf)), 4) for d in docs[1:]]
