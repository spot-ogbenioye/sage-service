"""In-memory fake for SearchPlanExecutorProtocol."""

from __future__ import annotations

from typing import Any

from airweave.domains.search.identifiers import QueryIdentifiers
from airweave.domains.search.protocols import SearchPlanExecutorProtocol
from airweave.domains.search.types import (
    FilterGroup,
    SearchPlan,
    SearchResult,
    SearchResults,
    SearchSuggestion,
)


class FakeSearchPlanExecutor(SearchPlanExecutorProtocol):
    """Returns seeded or empty SearchResults. Records calls.

    Supports error injection and multi-call sequences.
    """

    def __init__(self) -> None:
        self._result: SearchResults = SearchResults(results=[])
        self._sequence: list[SearchResults | Exception] = []
        self._calls: list[tuple] = []
        self._error: Exception | None = None
        self._exact_matches: list[SearchResult] | Exception = []
        self._suggestions: list[SearchSuggestion] | Exception = []

    def seed_result(self, result: SearchResults) -> None:
        """Seed the result to return on next execute call."""
        self._result = result

    def seed_error(self, error: Exception) -> None:
        """Inject an error to raise on next execute call (single-shot)."""
        self._error = error

    def seed_result_sequence(self, sequence: list[SearchResults | Exception]) -> None:
        """Seed a sequence of results/errors for successive execute calls."""
        self._sequence = list(sequence)

    async def execute(
        self,
        plan: SearchPlan,
        user_filter: list[FilterGroup],
        collection_id: str,
        db: Any = None,
        ctx: Any = None,
        collection_readable_id: str = "",
        user_principal: str | None = None,
    ) -> SearchResults:
        """Record the call and return seeded result, or raise seeded error."""
        self._calls.append(("execute", plan, user_filter, collection_id))
        if self._error:
            err = self._error
            self._error = None
            raise err
        if self._sequence:
            item = self._sequence.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        return self._result

    def seed_exact_matches(self, matches: list[SearchResult] | Exception) -> None:
        """Seed what find_exact_matches returns (or raises)."""
        self._exact_matches = matches

    async def find_exact_matches(
        self,
        identifiers: QueryIdentifiers,
        user_filter: list[FilterGroup],
        collection_id: str,
        db: Any = None,
        ctx: Any = None,
        collection_readable_id: str = "",
        user_principal: str | None = None,
    ) -> list[SearchResult]:
        """Record the call and return seeded exact matches, or raise a seeded error."""
        self._calls.append(("find_exact_matches", identifiers, user_filter, collection_id))
        if isinstance(self._exact_matches, Exception):
            raise self._exact_matches
        return self._exact_matches

    def seed_suggestions(self, suggestions: list[SearchSuggestion] | Exception) -> None:
        """Seed what find_suggestions returns (or raises)."""
        self._suggestions = suggestions

    async def find_suggestions(
        self,
        query: str,
        identifiers: QueryIdentifiers,
        exact: list[SearchResult],
        results: list[SearchResult],
        user_filter: list[FilterGroup],
        collection_id: str,
        db: Any = None,
        ctx: Any = None,
        collection_readable_id: str = "",
        user_principal: str | None = None,
    ) -> list[SearchSuggestion]:
        """Record the call and return seeded suggestions, or raise a seeded error."""
        self._calls.append(("find_suggestions", query, identifiers, exact, results))
        if isinstance(self._suggestions, Exception):
            raise self._suggestions
        return self._suggestions
