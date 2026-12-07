"""Tests for VespaVectorDB.identifier_search (exact-identifier lookups).

No real Vespa: `_app.query` is mocked and the generated YQL is checked.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from airweave.core.logging import logger
from airweave.domains.search.adapters.vector_db.filter_translator import FilterTranslator
from airweave.domains.search.adapters.vector_db.vespa_client import VespaVectorDB
from airweave.domains.search.types.filters import (
    FilterableField,
    FilterCondition,
    FilterGroup,
    FilterOperator,
)
from airweave.domains.search.types.identifiers import IdentifierLookup


def _make_client() -> tuple[VespaVectorDB, MagicMock]:
    app = MagicMock()
    response = MagicMock()
    response.is_successful.return_value = True
    response.hits = []
    app.query.return_value = response
    ctx_logger = logger.with_context(request_id="test")
    client = VespaVectorDB(
        app=app, logger=ctx_logger, filter_translator=FilterTranslator(logger=ctx_logger)
    )
    return client, app


def _yql(app: MagicMock) -> str:
    return app.query.call_args.kwargs["body"]["yql"]


class TestBuildIdentifierClause:
    """YQL for one lookup."""

    def test_exact_ids(self) -> None:
        client, _ = _make_client()
        clause = client._build_identifier_clause(
            IdentifierLookup(original_entity_ids=("acme/api#1", "acme/api/a.py"))
        )
        assert clause == (
            "((airweave_system_metadata_original_entity_id contains 'acme/api#1' OR "
            "airweave_system_metadata_original_entity_id contains 'acme/api/a.py'))"
        )

    def test_pr_number_suffix_is_anchored_regex(self) -> None:
        client, _ = _make_client()
        clause = client._build_identifier_clause(
            IdentifierLookup(original_entity_id_suffix="#12", entity_type="GitHubPullRequestEntity")
        )
        assert "airweave_system_metadata_entity_type contains 'GitHubPullRequestEntity'" in clause
        assert 'airweave_system_metadata_original_entity_id matches "\\\\#12$"' in clause

    def test_jira_key_is_a_text_phrase(self) -> None:
        client, _ = _make_client()
        clause = client._build_identifier_clause(
            IdentifierLookup(text_term="SPOT-481", entity_type="JiraIssueEntity")
        )
        assert 'textual_representation contains "SPOT-481"' in clause
        assert " AND " in clause

    def test_quotes_are_escaped(self) -> None:
        client, _ = _make_client()
        clause = client._build_identifier_clause(
            IdentifierLookup(original_entity_ids=("it's",), text_term='say "hi"')
        )
        assert "contains 'it\\'s'" in clause
        assert 'contains "say \\"hi\\""' in clause


class TestIdentifierSearch:
    """The full query."""

    @pytest.mark.asyncio
    async def test_no_lookups_skips_vespa(self) -> None:
        client, app = _make_client()
        assert await client.identifier_search([], [], "col-1") == []
        app.query.assert_not_called()

    @pytest.mark.asyncio
    async def test_lookups_are_ored_within_collection_and_filters(self) -> None:
        client, app = _make_client()
        source_filter = FilterGroup(
            conditions=[
                FilterCondition(
                    field=FilterableField.SYSTEM_METADATA_SOURCE_NAME,
                    operator=FilterOperator.EQUALS,
                    value="github",
                )
            ]
        )
        await client.identifier_search(
            [
                IdentifierLookup(original_entity_ids=("acme/api#1",)),
                IdentifierLookup(text_term="SPOT-1", entity_type="JiraIssueEntity"),
            ],
            [source_filter],
            "col-1",
            limit=40,
        )
        yql = _yql(app)
        assert "airweave_system_metadata_collection_id contains 'col-1'" in yql
        assert ") OR (" in yql
        assert "airweave_system_metadata_source_name contains 'github'" in yql
        assert app.query.call_args.kwargs["body"]["hits"] == 40
