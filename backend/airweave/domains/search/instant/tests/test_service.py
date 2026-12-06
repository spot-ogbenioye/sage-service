"""Tests for InstantSearchService."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from airweave.adapters.event_bus.fake import FakeEventBus
from airweave.api.context import ApiContext
from airweave.core.events.search import SearchCompletedEvent, SearchFailedEvent
from airweave.core.logging import logger
from airweave.core.shared_models import AuthMethod
from airweave.domains.collections.fakes.repository import FakeCollectionRepository
from airweave.domains.search.agentic.tests.conftest import make_result
from airweave.domains.search.fakes.executor import FakeSearchPlanExecutor
from airweave.domains.search.instant.service import InstantSearchService
from airweave.domains.search.types import SearchResults, SearchSuggestion
from airweave.domains.search.types.filters import (
    FilterableField,
    FilterCondition,
    FilterGroup,
    FilterOperator,
)
from airweave.models.collection import Collection
from airweave.schemas.search_v2 import InstantSearchRequest

# ── Constants ────────────────────────────────────────────────────────

DEFAULT_ORG_ID = uuid4()
DEFAULT_COLLECTION_ID = uuid4()
DEFAULT_READABLE_ID = "test-col"


# ── Helpers ──────────────────────────────────────────────────────────


def _make_ctx() -> ApiContext:
    """Build a minimal ApiContext for tests."""
    from airweave.schemas.organization import Organization

    now = datetime.now(timezone.utc)
    org = Organization(
        id=str(DEFAULT_ORG_ID),
        name="Test Org",
        created_at=now,
        modified_at=now,
        enabled_features=[],
    )
    return ApiContext(
        request_id="test-req-001",
        organization=org,
        auth_method=AuthMethod.SYSTEM,
        auth_metadata={},
        logger=logger.with_context(request_id="test-req-001"),
    )


def _make_collection() -> Collection:
    """Build a minimal Collection model."""
    now = datetime.now(timezone.utc)
    col = Collection(
        id=DEFAULT_COLLECTION_ID,
        name="Test Collection",
        readable_id=DEFAULT_READABLE_ID,
        organization_id=DEFAULT_ORG_ID,
        vector_db_deployment_metadata_id=uuid4(),
    )
    col.created_at = now
    col.modified_at = now
    return col


def _make_request(query: str = "test query", **kwargs) -> InstantSearchRequest:
    """Build an InstantSearchRequest with defaults."""
    return InstantSearchRequest(query=query, **kwargs)


def _make_service(
    *,
    executor: FakeSearchPlanExecutor | None = None,
    collection_repo: FakeCollectionRepository | None = None,
    event_bus: FakeEventBus | None = None,
) -> tuple[InstantSearchService, FakeSearchPlanExecutor, FakeCollectionRepository, FakeEventBus]:
    """Build an InstantSearchService with fakes, returning the service and key fakes."""
    executor = executor or FakeSearchPlanExecutor()
    collection_repo = collection_repo or FakeCollectionRepository()
    event_bus = event_bus or FakeEventBus()

    svc = InstantSearchService(
        executor=executor,
        collection_repo=collection_repo,
        event_bus=event_bus,
    )
    return svc, executor, collection_repo, event_bus


# ── Tests ────────────────────────────────────────────────────────────


class TestInstantSearchService:
    """Tests for InstantSearchService.search()."""

    @pytest.mark.asyncio
    async def test_happy_path_emits_completed_event(self) -> None:
        """Executor returns results -> SearchCompletedEvent published."""
        svc, executor, repo, bus = _make_service()

        # Seed collection
        col = _make_collection()
        repo.seed_readable(DEFAULT_READABLE_ID, col)

        # Seed executor with results
        result = make_result(entity_id="ent-1", name="Result 1")
        executor.seed_result(SearchResults(results=[result]))

        results = await svc.search(AsyncMock(), _make_ctx(), DEFAULT_READABLE_ID, _make_request())

        assert len(results.results) == 1
        assert results.results[0].entity_id == "ent-1"

        # Verify completed event was published
        event = bus.assert_published("search.completed")
        assert isinstance(event, SearchCompletedEvent)
        assert event.tier.value == "instant"

    @pytest.mark.asyncio
    async def test_executor_error_emits_failed_event(self) -> None:
        """Executor raises -> SearchFailedEvent published, exception raised."""
        svc, executor, repo, bus = _make_service()

        # Seed collection
        col = _make_collection()
        repo.seed_readable(DEFAULT_READABLE_ID, col)

        # Seed executor with error
        executor.seed_error(RuntimeError("db down"))

        with pytest.raises(RuntimeError, match="db down"):
            await svc.search(AsyncMock(), _make_ctx(), DEFAULT_READABLE_ID, _make_request())

        # Verify failed event was published
        event = bus.assert_published("search.failed")
        assert isinstance(event, SearchFailedEvent)
        assert "db down" in event.message
        assert event.tier.value == "instant"

    @pytest.mark.asyncio
    async def test_collection_not_found_raises_404(self) -> None:
        """Collection repo returns None -> HTTPException with 404."""
        svc, executor, repo, bus = _make_service()

        # Do not seed any collection — repo returns None

        with pytest.raises(HTTPException) as exc_info:
            await svc.search(AsyncMock(), _make_ctx(), "nonexistent", _make_request())

        assert exc_info.value.status_code == 404

    @pytest.mark.asyncio
    async def test_filters_passed_to_executor(self) -> None:
        """Request with filters -> executor _calls shows filters were passed."""
        svc, executor, repo, bus = _make_service()

        # Seed collection
        col = _make_collection()
        repo.seed_readable(DEFAULT_READABLE_ID, col)

        # Seed executor with empty results
        executor.seed_result(SearchResults(results=[]))

        # Build a request with filters
        filter_groups = [
            FilterGroup(
                conditions=[
                    FilterCondition(
                        field=FilterableField.SYSTEM_METADATA_SOURCE_NAME,
                        operator=FilterOperator.EQUALS,
                        value="notion",
                    )
                ]
            )
        ]
        request = _make_request(filter=filter_groups)

        await svc.search(AsyncMock(), _make_ctx(), DEFAULT_READABLE_ID, request)

        # Verify executor was called with the filters as user_filter
        assert [c[0] for c in executor._calls] == ["execute", "find_suggestions"]
        _, plan, user_filter, _ = executor._calls[0]
        assert len(user_filter) == 1
        assert user_filter[0].conditions[0].field == FilterableField.SYSTEM_METADATA_SOURCE_NAME
        assert user_filter[0].conditions[0].value == "notion"


class TestExactIdentifierMatches:
    """A query naming an item by identifier returns that item first."""

    @staticmethod
    def _setup() -> tuple[InstantSearchService, FakeSearchPlanExecutor]:
        svc, executor, repo, _ = _make_service()
        repo.seed_readable(DEFAULT_READABLE_ID, _make_collection())
        return svc, executor

    @staticmethod
    def _ids(results: SearchResults) -> list[str]:
        return [r.entity_id for r in results.results]

    @pytest.mark.asyncio
    async def test_exact_match_is_first_and_not_repeated(self) -> None:
        svc, executor = self._setup()
        executor.seed_result(
            SearchResults(
                results=[
                    make_result(entity_id="other", score=0.9),
                    make_result(
                        entity_id="pr__chunk_1", original_entity_id="acme/api#12", score=0.5
                    ),
                ]
            )
        )
        executor.seed_exact_matches(
            [make_result(entity_id="pr__chunk_0", original_entity_id="acme/api#12", score=0.0)]
        )

        results = await svc.search(
            AsyncMock(), _make_ctx(), DEFAULT_READABLE_ID, _make_request(query="what did PR 12 do")
        )

        assert self._ids(results) == ["pr__chunk_0", "other"]
        lookup = [c for c in executor._calls if c[0] == "find_exact_matches"]
        assert lookup[0][1].pr_numbers == [12]

    @pytest.mark.asyncio
    async def test_plain_query_does_not_look_up_identifiers(self) -> None:
        svc, executor = self._setup()
        await svc.search(
            AsyncMock(), _make_ctx(), DEFAULT_READABLE_ID, _make_request(query="auth flow")
        )
        assert "find_exact_matches" not in [c[0] for c in executor._calls]

    @pytest.mark.asyncio
    async def test_later_pages_do_not_look_up_identifiers(self) -> None:
        svc, executor = self._setup()
        await svc.search(
            AsyncMock(),
            _make_ctx(),
            DEFAULT_READABLE_ID,
            _make_request(query="SPOT-481", offset=10),
        )
        assert [c[0] for c in executor._calls] == ["execute"]

    @pytest.mark.asyncio
    async def test_lookup_failure_falls_back_to_ranked_results(self) -> None:
        svc, executor = self._setup()
        executor.seed_result(SearchResults(results=[make_result(entity_id="ranked")]))
        executor.seed_exact_matches(RuntimeError("vespa hiccup"))

        results = await svc.search(
            AsyncMock(), _make_ctx(), DEFAULT_READABLE_ID, _make_request(query="SPOT-481")
        )

        assert self._ids(results) == ["ranked"]

    @pytest.mark.asyncio
    async def test_filters_are_passed_to_the_lookup(self) -> None:
        svc, executor = self._setup()
        source_filter = [
            FilterGroup(
                conditions=[
                    FilterCondition(
                        field=FilterableField.SYSTEM_METADATA_SOURCE_NAME,
                        operator=FilterOperator.EQUALS,
                        value="jira",
                    )
                ]
            )
        ]
        await svc.search(
            AsyncMock(),
            _make_ctx(),
            DEFAULT_READABLE_ID,
            _make_request(query="SPOT-481", filter=source_filter),
        )
        lookup = [c for c in executor._calls if c[0] == "find_exact_matches"]
        assert lookup[0][2] == source_filter


class TestSuggestions:
    """'Did you mean' suggestions come with the first page and never break a search."""

    @staticmethod
    def _setup() -> tuple[InstantSearchService, FakeSearchPlanExecutor]:
        svc, executor, repo, _ = _make_service()
        repo.seed_readable(DEFAULT_READABLE_ID, _make_collection())
        executor.seed_result(SearchResults(results=[make_result(entity_id="a")]))
        return svc, executor

    @pytest.mark.asyncio
    async def test_suggestions_are_returned_with_the_results(self) -> None:
        svc, executor = self._setup()
        suggestion = SearchSuggestion(kind="identifier", not_found="SPOT-418", suggestion="SPOT-481")
        executor.seed_suggestions([suggestion])

        results = await svc.search(
            AsyncMock(), _make_ctx(), DEFAULT_READABLE_ID, _make_request(query="SPOT-418")
        )

        assert results.suggestions == [suggestion]
        assert [r.entity_id for r in results.results] == ["a"]
        call = next(c for c in executor._calls if c[0] == "find_suggestions")
        assert call[1] == "SPOT-418"
        assert call[2].jira_keys == ["SPOT-418"]

    @pytest.mark.asyncio
    async def test_failed_suggestions_still_return_results(self) -> None:
        svc, executor = self._setup()
        executor.seed_suggestions(RuntimeError("vespa down"))

        results = await svc.search(
            AsyncMock(), _make_ctx(), DEFAULT_READABLE_ID, _make_request(query="websoket")
        )

        assert results.suggestions == []
        assert [r.entity_id for r in results.results] == ["a"]

    @pytest.mark.asyncio
    async def test_later_pages_have_no_suggestions(self) -> None:
        svc, executor = self._setup()
        executor.seed_suggestions(
            [SearchSuggestion(kind="spelling", not_found="websoket", suggestion="websocket")]
        )

        results = await svc.search(
            AsyncMock(),
            _make_ctx(),
            DEFAULT_READABLE_ID,
            _make_request(query="websoket", offset=10),
        )

        assert results.suggestions == []
        assert "find_suggestions" not in [c[0] for c in executor._calls]
