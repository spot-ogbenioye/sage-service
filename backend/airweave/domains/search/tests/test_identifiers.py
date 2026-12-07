"""Tests for spotting item identifiers in search queries (no AI, pattern matching)."""

from __future__ import annotations

from uuid import uuid4

import pytest

from airweave.domains.search.identifiers import (
    GITHUB_PR_ENTITY_TYPE,
    JIRA_ISSUE_ENTITY_TYPE,
    MAX_IDENTIFIERS,
    QueryIdentifiers,
    extract_identifiers,
    pin_exact_matches,
)
from airweave.domains.search.types.identifiers import IdentifierLookup
from airweave.domains.search.types.results import (
    SearchAccessControl,
    SearchResult,
    SearchSystemMetadata,
)


def _result(
    item_id: str,
    entity_type: str = "GitHubCodeFileEntity",
    chunk_index: int = 0,
    score: float = 0.5,
    issue_key: str | None = None,
) -> SearchResult:
    return SearchResult(
        entity_id=f"{item_id}__chunk_{chunk_index}",
        name=item_id,
        relevance_score=score,
        breadcrumbs=[],
        textual_representation="text",
        airweave_system_metadata=SearchSystemMetadata(
            source_name="github",
            entity_type=entity_type,
            sync_id=str(uuid4()),
            sync_job_id=str(uuid4()),
            chunk_index=chunk_index,
            original_entity_id=item_id,
        ),
        access=SearchAccessControl(),
        web_url="https://example.com",
        raw_source_fields={"issue_key": issue_key} if issue_key else {},
    )


class TestExtractIdentifiers:
    """Which identifiers are spotted in a query."""

    @pytest.mark.parametrize(
        "query",
        [
            "how does auth work",
            "docker compose setup",
            "where is the websocket publisher",
            "",
        ],
    )
    def test_plain_queries_have_no_identifiers(self, query: str) -> None:
        assert extract_identifiers(query).is_empty

    @pytest.mark.parametrize(
        "query,keys",
        [
            ("SPOT-481", ["SPOT-481"]),
            ("what happened in spot-481?", ["SPOT-481"]),
            ("SPOT-481 and PAY-12", ["SPOT-481", "PAY-12"]),
            ("https://acme.atlassian.net/browse/SPOT-481", ["SPOT-481"]),
            ("branch feat/SPOT-481", ["SPOT-481"]),
        ],
    )
    def test_jira_keys(self, query: str, keys: list[str]) -> None:
        assert extract_identifiers(query).jira_keys == keys

    def test_jira_key_inside_longer_hyphenated_word_is_ignored(self) -> None:
        assert extract_identifiers("implement-couier-eta-2").jira_keys == []

    @pytest.mark.parametrize(
        "query,numbers",
        [
            ("#12", [12]),
            ("PR 12", [12]),
            ("pr #12", [12]),
            ("PR#12", [12]),
            ("pull request 12 review", [12]),
            ("compare #3 and #4", [3, 4]),
        ],
    )
    def test_pr_numbers(self, query: str, numbers: list[int]) -> None:
        assert extract_identifiers(query).pr_numbers == numbers

    def test_repo_qualified_pr_is_an_exact_id_not_a_bare_number(self) -> None:
        found = extract_identifiers("look at acme/api#42")
        assert found.entity_ids == ["acme/api#42"]
        assert found.pr_numbers == []

    def test_github_pr_link(self) -> None:
        found = extract_identifiers("https://github.com/acme/api/pull/42/files?w=1")
        assert found.entity_ids == ["acme/api#42"]
        assert found.pr_numbers == []
        assert found.jira_keys == []

    def test_github_pr_comment_link_points_at_the_pr(self) -> None:
        found = extract_identifiers("https://github.com/acme/api/pull/42#discussion_r123")
        assert found.entity_ids == ["acme/api#42"]
        assert found.pr_numbers == []

    def test_github_file_link_tries_each_branch_split(self) -> None:
        found = extract_identifiers(
            "https://github.com/acme/api/blob/feat/SPOT-1/src/main.py#L10"
        )
        assert found.entity_ids == [
            "acme/api/SPOT-1/src/main.py",
            "acme/api/src/main.py",
            "acme/api/main.py",
        ]
        # The key inside the branch name is part of the link, not a separate lookup.
        assert found.jira_keys == []

    def test_github_folder_link(self) -> None:
        found = extract_identifiers("see https://github.com/acme/api/tree/main/src/auth.")
        assert found.entity_ids == ["acme/api/src/auth", "acme/api/auth"]

    def test_github_repo_link_alone_is_not_an_item_lookup(self) -> None:
        assert extract_identifiers("https://github.com/acme/api").is_empty

    def test_mixed_query(self) -> None:
        found = extract_identifiers("did acme/api#7 fix SPOT-481 from #9?")
        assert found.entity_ids == ["acme/api#7"]
        assert found.pr_numbers == [9]
        assert found.jira_keys == ["SPOT-481"]

    def test_duplicates_are_dropped(self) -> None:
        found = extract_identifiers("SPOT-1 spot-1 #2 PR 2")
        assert found.jira_keys == ["SPOT-1"]
        assert found.pr_numbers == [2]

    def test_number_of_identifiers_is_capped(self) -> None:
        query = " ".join(f"SPOT-{i}" for i in range(MAX_IDENTIFIERS + 3))
        assert len(extract_identifiers(query).jira_keys) == MAX_IDENTIFIERS


class TestLookups:
    """How identifiers turn into exact lookups."""

    def test_lookups_per_identifier_kind(self) -> None:
        found = QueryIdentifiers(entity_ids=["a/b#1"], pr_numbers=[7], jira_keys=["SPOT-481"])
        assert found.to_lookups() == [
            IdentifierLookup(original_entity_ids=("a/b#1",)),
            IdentifierLookup(original_entity_id_suffixes=("#7",), entity_type=GITHUB_PR_ENTITY_TYPE),
            IdentifierLookup(text_terms=("SPOT-481",), entity_type=JIRA_ISSUE_ENTITY_TYPE),
        ]

    def test_no_identifiers_no_lookups(self) -> None:
        assert QueryIdentifiers().to_lookups() == []


class TestSelectExactMatches:
    """Confirming, de-duplicating and ordering lookup hits."""

    def test_jira_hit_must_have_the_exact_key(self) -> None:
        found = QueryIdentifiers(jira_keys=["SPOT-481"])
        right = _result("10001", JIRA_ISSUE_ENTITY_TYPE, issue_key="SPOT-481")
        wrong = _result("10002", JIRA_ISSUE_ENTITY_TYPE, issue_key="SPOT-4810")
        assert found.select_exact_matches([wrong, right]) == [right]

    def test_one_result_per_item_using_the_first_chunk(self) -> None:
        found = QueryIdentifiers(entity_ids=["acme/api/main.py"])
        chunk_3 = _result("acme/api/main.py", chunk_index=3)
        chunk_0 = _result("acme/api/main.py", chunk_index=0)
        assert found.select_exact_matches([chunk_3, chunk_0]) == [chunk_0]

    def test_results_follow_query_order(self) -> None:
        found = QueryIdentifiers(entity_ids=["acme/api#2"], pr_numbers=[5], jira_keys=["SPOT-1"])
        jira = _result("100", JIRA_ISSUE_ENTITY_TYPE, issue_key="SPOT-1")
        pr_5 = _result("acme/web#5", GITHUB_PR_ENTITY_TYPE)
        pr_2 = _result("acme/api#2", GITHUB_PR_ENTITY_TYPE)
        selected = found.select_exact_matches([jira, pr_5, pr_2])
        assert [r.airweave_system_metadata.original_entity_id for r in selected] == [
            "acme/api#2",
            "acme/web#5",
            "100",
        ]


class TestPinExactMatches:
    """Exact matches go first, without repeating them further down."""

    def test_exact_first_then_ranked_without_duplicates(self) -> None:
        exact = [_result("acme/api#1", GITHUB_PR_ENTITY_TYPE, score=0.0)]
        ranked = [
            _result("acme/api/a.py", score=2.0),
            _result("acme/api#1", GITHUB_PR_ENTITY_TYPE, chunk_index=1, score=1.5),
            _result("acme/api/b.py", score=1.0),
        ]
        pinned = pin_exact_matches(exact, ranked, limit=10)
        assert [r.entity_id for r in pinned] == [
            "acme/api#1__chunk_0",
            "acme/api/a.py__chunk_0",
            "acme/api/b.py__chunk_0",
        ]
        assert pinned[0].relevance_score == 2.0  # top score keeps the order consistent

    def test_respects_limit(self) -> None:
        exact = [_result("x")]
        ranked = [_result("a"), _result("b")]
        assert len(pin_exact_matches(exact, ranked, limit=2)) == 2

    def test_no_exact_matches_returns_ranked_unchanged(self) -> None:
        ranked = [_result("a")]
        assert pin_exact_matches([], ranked, limit=10) == ranked
