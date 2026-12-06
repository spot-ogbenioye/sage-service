"""Search V2 endpoints — instant tier and browse.

Sage does not call AI models (LLMs) during search: the calling
agent does the reasoning, and the engine only retrieves. The upstream Airweave
classic and agentic tiers (which call an LLM on every request) are therefore
not exposed. Only the endpoints were removed; the service logic behind them is
kept. See docs/REMOVED_AI_SEARCH_ENDPOINTS.md for what was removed and how to
restore it.

Design: endpoints emit SearchStartedEvent (they own the request).
Services emit SearchCompletedEvent/SearchFailedEvent (they own the execution).
"""

from fastapi import Depends, HTTPException, Path, Query
from sqlalchemy.ext.asyncio import AsyncSession

from airweave.api import deps
from airweave.api.context import ApiContext
from airweave.api.deps import Inject
from airweave.api.router import TrailingSlashRouter
from airweave.api.v1.endpoints.admin import _require_admin
from airweave.core.events.search import SearchStartedEvent, SearchTier
from airweave.core.protocols import EventBus
from airweave.core.shared_models import FeatureFlag
from airweave.domains.search.protocols import (
    BrowseServiceProtocol,
    InstantSearchServiceProtocol,
)
from airweave.domains.usage.protocols import UsageLimitCheckerProtocol
from airweave.domains.usage.types import ActionType
from airweave.schemas.search_v2 import (
    BrowseRequest,
    BrowseResponse,
    InstantSearchRequest,
    SearchV2Response,
)

router = TrailingSlashRouter()


@router.post(
    "/{readable_id}/search/instant",
    response_model=SearchV2Response,
    summary="Instant Search",
    description="Direct vector search.",
)
async def instant_search(
    readable_id: str = Path(...),
    request: InstantSearchRequest = ...,  # type: ignore[assignment]
    db: AsyncSession = Depends(deps.get_db),
    ctx: ApiContext = Depends(deps.get_context),
    usage_checker: UsageLimitCheckerProtocol = Inject(UsageLimitCheckerProtocol),
    event_bus: EventBus = Inject(EventBus),
    service: InstantSearchServiceProtocol = Inject(InstantSearchServiceProtocol),
) -> SearchV2Response:
    """Instant search — embed query, fire at Vespa, return results."""
    await usage_checker.is_allowed(db, ctx.organization.id, ActionType.QUERIES)

    await event_bus.publish(
        SearchStartedEvent(
            organization_id=ctx.organization.id,
            request_id=ctx.request_id,
            tier=SearchTier.INSTANT,
            collection_readable_id=readable_id,
            query=request.query,
            plan=ctx.billing_plan,
            retrieval_strategy=request.retrieval_strategy.value,
            filter=[f.model_dump() for f in request.filter] if request.filter else None,
            limit=request.limit,
            offset=request.offset,
        )
    )

    results = await service.search(db, ctx, readable_id, request)
    return SearchV2Response(results=results.results, suggestions=results.suggestions)


@router.post(
    "/{readable_id}/search/browse",
    response_model=BrowseResponse,
    summary="Browse Collection",
    description=(
        "Paginated tabular listing of a collection (POC, flag-gated on the frontend). "
        "No query, no embeddings, no ranking. Returns one row per source entity."
    ),
)
async def browse_collection(
    readable_id: str = Path(...),
    request: BrowseRequest = ...,  # type: ignore[assignment]
    db: AsyncSession = Depends(deps.get_db),
    ctx: ApiContext = Depends(deps.get_context),
    usage_checker: UsageLimitCheckerProtocol = Inject(UsageLimitCheckerProtocol),
    service: BrowseServiceProtocol = Inject(BrowseServiceProtocol),
) -> BrowseResponse:
    """Browse a collection with offset/limit pagination."""
    if not ctx.has_feature(FeatureFlag.COLLECTION_BROWSE):
        raise HTTPException(status_code=404, detail="Not found")
    await usage_checker.is_allowed(db, ctx.organization.id, ActionType.QUERIES)
    return await service.browse(db, ctx, readable_id, request)


# ── Admin endpoints ───────────────────────────────────────────────────

admin_router = TrailingSlashRouter()


@admin_router.post(
    "/{readable_id}/search/instant/as-user",
    response_model=SearchV2Response,
    summary="Instant Search as User (Admin)",
    description=(
        "Admin-only: Instant search with access control applied for a specific user principal."
    ),
)
async def admin_instant_search_as_user(
    readable_id: str = Path(...),
    request: InstantSearchRequest = ...,  # type: ignore[assignment]
    user_principal: str = Query(
        ...,
        description="User principal (email) to search as. "
        "Access control filtering will use this user's resolved group memberships.",
    ),
    db: AsyncSession = Depends(deps.get_db),
    ctx: ApiContext = Depends(deps.get_context),
    usage_checker: UsageLimitCheckerProtocol = Inject(UsageLimitCheckerProtocol),
    service: InstantSearchServiceProtocol = Inject(InstantSearchServiceProtocol),
) -> SearchV2Response:
    """Admin-only: instant search with ACL filtering for a specific user."""
    _require_admin(ctx)
    await usage_checker.is_allowed(db, ctx.organization.id, ActionType.QUERIES)

    results = await service.search(
        db, ctx, readable_id, request, user_principal_override=user_principal
    )
    return SearchV2Response(results=results.results, suggestions=results.suggestions)
