"""Claude wrapper: structured tool-use calls, response caching, cost ledger,
and a deterministic MOCK mode so the app is fully clickable without an API key.

Every call goes through `call_tool()`. Nothing else in the codebase talks to
Anthropic directly -- that is what makes cost and caching enforceable.
"""
from __future__ import annotations

import hashlib
import json
import time
from typing import Any

from . import config, db, mock

try:
    import anthropic
except ImportError:  # pragma: no cover - optional until a key is configured
    anthropic = None

_client = None


def client():
    global _client
    if _client is None:
        if anthropic is None:
            raise RuntimeError("pip install anthropic")
        _client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)
    return _client


def _hash(model: str, system: str, messages: list, tool: dict) -> str:
    blob = json.dumps([model, system, messages, tool], sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


def _cache_get(key: str):
    with db.cursor() as conn:
        row = conn.execute(
            "SELECT response FROM llm_cache WHERE prompt_hash = ?", (key,)
        ).fetchone()
    return db.loads(row["response"]) if row else None


def _cache_put(key: str, value: Any) -> None:
    with db.cursor() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO llm_cache (prompt_hash, response) VALUES (?, ?)",
            (key, db.dumps(value)),
        )


def _log_run(agent, model, in_tok, out_tok, latency_ms, status, error=None):
    p_in, p_out = config.PRICES.get(model, (0.0, 0.0))
    cost = (in_tok / 1e6) * p_in + (out_tok / 1e6) * p_out
    with db.cursor() as conn:
        conn.execute(
            """INSERT INTO agent_runs
               (user_id, agent, model, input_tokens, output_tokens, cost_usd,
                latency_ms, status, error)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (config.DEMO_USER, agent, model, in_tok, out_tok, cost,
             latency_ms, status, error),
        )
    return cost


def call_tool(
    *,
    agent: str,
    system: str,
    user: str,
    tool: dict,
    model: str | None = None,
    max_tokens: int = 4096,
    use_cache: bool = True,
) -> dict:
    """Force a structured response via tool-use. Returns the tool input dict.

    Tool-use is used rather than "reply in JSON" because it is schema-validated
    by the API -- no brittle parsing of prose-wrapped JSON.
    """
    model = model or config.MODEL_FAST
    messages = [{"role": "user", "content": user}]
    key = _hash(model, system, messages, tool)

    if use_cache:
        hit = _cache_get(key)
        if hit is not None:
            _log_run(agent, model, 0, 0, 0, "cache_hit")
            return hit

    if config.MOCK_MODE:
        result = mock.respond(tool["name"], user)
        _cache_put(key, result)
        _log_run(agent, "mock", 0, 0, 0, "mock")
        return result

    started = time.time()
    try:
        resp = client().messages.create(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=messages,
            tools=[tool],
            tool_choice={"type": "tool", "name": tool["name"]},
        )
        latency = int((time.time() - started) * 1000)
        block = next(b for b in resp.content if b.type == "tool_use")
        result = block.input
        _log_run(agent, model, resp.usage.input_tokens,
                 resp.usage.output_tokens, latency, "ok")
        if use_cache:
            _cache_put(key, result)
        return result
    except Exception as exc:  # degrade to mock rather than break the pipeline
        latency = int((time.time() - started) * 1000)
        _log_run(agent, model, 0, 0, latency, "error", str(exc))
        return mock.respond(tool["name"], user)


def cost_summary() -> dict:
    with db.cursor() as conn:
        row = conn.execute(
            """SELECT COALESCE(SUM(cost_usd),0) AS total,
                      COUNT(*) AS calls,
                      COALESCE(SUM(input_tokens),0) AS in_tok,
                      COALESCE(SUM(output_tokens),0) AS out_tok,
                      SUM(CASE WHEN status='cache_hit' THEN 1 ELSE 0 END) AS hits
               FROM agent_runs"""
        ).fetchone()
    return {
        "total_usd": round(row["total"], 6),
        "calls": row["calls"],
        "cache_hits": row["hits"] or 0,
        "input_tokens": row["in_tok"],
        "output_tokens": row["out_tok"],
        "mode": "mock" if config.MOCK_MODE else "live",
    }
