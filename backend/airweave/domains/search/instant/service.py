"""Instant search service.

Converts request directly into a SearchPlan (no LLM) and executes
via the shared SearchPlanExecutor. Emits lifecycle events.

When the query names an item by identifier (a Jira key, a PR number, a GitHub
link), that exact item is returned first. See `airweave.domains.search.identifiers`.

When a named ID or a word in the query matches nothing, the first page also
carries "did you mean" suggestions. See `airweave.domains.search.suggestions`.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable
from typing import TYPE_CHECKING

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from airweave.api.context import ApiContext
from airweave.core.events.search import SearchCompletedEvent, SearchFailedEvent, SearchTier
from airweave.core.protocols.event_bus import EventBus
from airweave.domains.collections.protocols import CollectionRepositoryProtocol
from airweave.domains.search.identifiers import (
    QueryIdentifiers,
    extract_identifiers,
    pin_exact_matches,
)
from airweave.domains.search.protocols import (
    InstantSearchServiceProtocol,
    SearchPlanExecutorProtocol,
)
from airweave.domains.search.types import (
    SearchPlan,
    SearchQuery,
    SearchResult,
    SearchResults,
    SearchSuggestion,
)

if TYPE_CHECKING:
    from airweave.schemas.search_v2 import InstantSearchRequest


class InstantSearchService(InstantSearchServiceProtocol):
    """Instant search — convert request to plan, execute against Vespa.

    No LLM involved. The user's query becomes the plan directly.
    """

    def __init__(
        self,
        executor: SearchPlanExecutorProtocol,
        collection_repo: CollectionRepositoryProtocol,
        event_bus: EventBus,
    ) -> None:
        """Initialize with executor, collection repo, and event bus."""
        self._executor = executor
        self._collection_repo = collection_repo
        self._event_bus = event_bus

    async def search(
        self,
        db: AsyncSession,
        ctx: ApiContext,
        readable_id: str,
        request: InstantSearchRequest,
        user_principal_override: str | None = None,
    ) -> SearchResults:
        """Build plan from request and execute."""
        start_time = time.monotonic()
        ctx.logger.info(f"Instant search started collection={readable_id} query={request.query!r}")

        try:
            result = await self._execute(
                db, ctx, readable_id, request, start_time, user_principal_override
            )
            duration_ms = int((time.monotonic() - start_time) * 1000)
            ctx.logger.info(
                f"Instant search completed collection={readable_id} "
                f"results={len(result.results)} duration_ms={duration_ms}"
            )
            return result
        except Exception as e:
            duration_ms = int((time.monotonic() - start_time) * 1000)
            ctx.logger.error(
                f"Instant search failed collection={readable_id} "
                f"duration_ms={duration_ms} error={e}"
            )
            await self._event_bus.publish(
                SearchFailedEvent(
                    organization_id=ctx.organization.id,
                    request_id=ctx.request_id,
                    tier=SearchTier.INSTANT,
                    plan=ctx.billing_plan,
                    message=str(e),
                    duration_ms=duration_ms,
                )
            )
            raise

    async def _execute(
        self,
        db: AsyncSession,
        ctx: ApiContext,
        readable_id: str,
        request: InstantSearchRequest,
        start_time: float,
        user_principal_override: str | None = None,
    ) -> SearchResults:
        """Internal execution — resolve collection, build plan, execute."""
        collection = await self._collection_repo.get_by_readable_id(db, readable_id, ctx)
        if not collection:
            raise HTTPException(status_code=404, detail=f"Collection '{readable_id}' not found")

        plan = SearchPlan(
            query=SearchQuery(primary=request.query),
            limit=request.limit,
            offset=request.offset,
            retrieval_strategy=request.retrieval_strategy,
        )

        search = self._executor.execute(
            plan=plan,
            user_filter=request.filter or [],
            collection_id=str(collection.id),
            db=db,
            ctx=ctx,
            collection_readable_id=readable_id,
            user_principal=user_principal_override,
        )

        # Exact matches and suggestions belong to the first page only.
        if request.offset:
            results = await search
        else:
            results = await self._first_page(
                search,
                request,
                str(collection.id),
                db,
                ctx,
                readable_id,
                user_principal_override,
            )

        duration_ms = int((time.monotonic() - start_time) * 1000)
        await self._event_bus.publish(
            SearchCompletedEvent(
                organization_id=ctx.organization.id,
                request_id=ctx.request_id,
                tier=SearchTier.INSTANT,
                plan=ctx.billing_plan,
                results=[r.model_dump(mode="json") for r in results.results],
                duration_ms=duration_ms,
            )
        )

        return results

    async def _first_page(
        self,
        search: Awaitable[SearchResults],
        request: InstantSearchRequest,
        collection_id: str,
        db: AsyncSession,
        ctx: ApiContext,
        readable_id: str,
        user_principal_override: str | None,
    ) -> SearchResults:
        """Ranked results with named items pinned first, plus 'did you mean' suggestions."""
        identifiers = extract_identifiers(request.query)
        exact: list[SearchResult] = []
        if identifiers.is_empty:
            ranked = await search
        else:
            ranked, exact = await asyncio.gather(
                search,
                self._find_exact_matches(
                    identifiers,
                    request,
                    collection_id,
                    db,
                    ctx,
                    readable_id,
                    user_principal_override,
                ),
            )
        results = pin_exact_matches(exact, ranked.results, request.limit)
        suggestions = await self._find_suggestions(
            identifiers,
            exact,
            results,
            request,
            collection_id,
            db,
            ctx,
            readable_id,
            user_principal_override,
        )
        return SearchResults(results=results, suggestions=suggestions)

    async def _find_suggestions(
        self,
        identifiers: QueryIdentifiers,
        exact: list[SearchResult],
        results: list[SearchResult],
        request: InstantSearchRequest,
        collection_id: str,
        db: AsyncSession,
        ctx: ApiContext,
        readable_id: str,
        user_principal_override: str | None,
    ) -> list[SearchSuggestion]:
        """Suggest close matches for what found nothing; never fail the search over it."""
        try:
            suggestions = await self._executor.find_suggestions(
                query=request.query,
                identifiers=identifiers,
                exact=exact,
                results=results,
                user_filter=request.filter or [],
                collection_id=collection_id,
                db=db,
                ctx=ctx,
                collection_readable_id=readable_id,
                user_principal=user_principal_override,
            )
        except Exception as e:
            ctx.logger.warning(f"Suggestions failed, returning results without them: {e}")
            return []
        if suggestions:
            ctx.logger.info(
                f"Search suggestions collection={readable_id} "
                f"suggestions={[s.suggestion for s in suggestions]}"
            )
        return suggestions

    async def _find_exact_matches(
        self,
        identifiers: QueryIdentifiers,
        request: InstantSearchRequest,
        collection_id: str,
        db: AsyncSession,
        ctx: ApiContext,
        readable_id: str,
        user_principal_override: str | None,
    ) -> list[SearchResult]:
        """Look up the identified items; never fail the search over it."""
        try:
            exact = await self._executor.find_exact_matches(
                identifiers=identifiers,
                user_filter=request.filter or [],
                collection_id=collection_id,
                db=db,
                ctx=ctx,
                collection_readable_id=readable_id,
                user_principal=user_principal_override,
            )
        except Exception as e:
            ctx.logger.warning(f"Exact identifier lookup failed, using ranked results only: {e}")
            return []
        ctx.logger.info(
            f"Exact identifier lookup collection={readable_id} "
            f"identifiers={identifiers.model_dump()} matches={len(exact)}"
        )
        return exact
