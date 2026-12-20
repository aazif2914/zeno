"""Multi-perspective Council Mode: Operator, Growth, and Risk in one LLM call."""
from __future__ import annotations

from .grounding import sources_block
from .providers.base import ProviderError
from .providers.router import call_brain


def run_council(
    topic: str,
    *,
    second_brain=None,
    preferred_domains: tuple[str, ...] | list[str] = (),
    answer_fn=None,
) -> dict:
    """Ask a single fast question from 3 angles grounded in the Second Brain."""
    q = (topic or "").strip()
    if not q:
        return {"ok": False, "detail": "Give me a decision or topic, e.g. `council raise prices by 20%`."}
    sources = []
    if second_brain is not None:
        try:
            sources = second_brain.context_for(q, preferred_domains=preferred_domains, limit=4)
        except Exception:
            sources = []
    src_text = sources_block(sources)
    prompt = (
        f"TOPIC: {q}\n\n"
        + (f"SAVED KNOWLEDGE (cite [S#] when relevant):\n{src_text}\n\n" if src_text else "")
        + "Respond concisely with exactly these four short sections:\n"
        "1. Operator (execution, cost, time): 1-2 sentences.\n"
        "2. Growth (upside, demand, audience): 1-2 sentences.\n"
        "3. Risk (downside, failure modes, guardrails): 1-2 sentences.\n"
        "4. Recommendation: 1 crisp next move.\n"
        "Never invent private stats or promise guaranteed returns."
    )
    system = (
        "You are Zeno running a compact three-angle council review. Be practical, "
        "candid, concise, and grounded strictly in provided sources when personal facts are mentioned."
    )
    fn = answer_fn or call_brain
    try:
        res = fn(prompt, system=system, purpose="chat")
        content = str((res or {}).get("content") or "").strip()
        if not content:
            return {"ok": False, "detail": "Council returned an empty reply."}
        return {"ok": True, "topic": q, "sources": len(sources), "reply": content}
    except ProviderError as exc:
        return {"ok": False, "detail": f"AI route unavailable for council review: {exc}"}
    except Exception as exc:
        return {"ok": False, "detail": f"Council review failed: {str(exc)[:180]}"}
