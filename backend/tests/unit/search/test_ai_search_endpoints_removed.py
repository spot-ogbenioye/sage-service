"""The AI search endpoints (classic and agentic) stay removed.

These endpoints call an AI model (LLM) on every request. They were removed to
keep search free of per-request AI cost; the service logic behind them is kept.
See docs/REMOVED_AI_SEARCH_ENDPOINTS.md. This test fails if an upstream merge
brings the endpoints back.
"""

from airweave.api.v1.api import api_router


def test_ai_search_endpoints_are_not_routed():
    """Classic and agentic search endpoints are not exposed; instant search is."""
    paths = [getattr(route, "path", "") for route in api_router.routes]

    ai_paths = [p for p in paths if "/search/classic" in p or "/search/agentic" in p]

    assert ai_paths == []
    assert any(p.endswith("/search/instant") for p in paths), "instant search must remain"
