"""Tests for 'did you mean' suggestions (no AI, string distance)."""

from __future__ import annotations

from collections import Counter
from uuid import uuid4

import pytest

from airweave.domains.search.identifiers import (
    GITHUB_PR_ENTITY_TYPE,
    JIRA_ISSUE_ENTITY_TYPE,
    QueryIdentifiers,
    extract_identifiers,
)
from airweave.domains.search.suggestions import (
    MAX_SUGGESTIONS_PER_IDENTIFIER,
    MissingIdentifier,
    build_vocabulary,
    close_match_lookups,
    correct_word,
    corrected_query,
    edit_distance,
    find_missing_identifiers,
    jira_key_variants,
    number_variants,
    rank_identifier_suggestions,
    spelling_candidates,
    spelling_suggestion,
)
from airweave.domains.search.types.results import (
    SearchAccessControl,
    SearchResult,
    SearchSystemMetadata,
)


def _result(
    item_id: str,
    entity_type: str = "GitHubCodeFileEntity",
    chunk_index: int = 0,
    issue_key: str | None = None,
    name: str | None = None,
) -> SearchResult:
    return SearchResult(
        entity_id=f"{item_id}__chunk_{chunk_index}",
        name=name or item_id,
        relevance_score=1.0,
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
        web_url=f"https://example.com/{item_id}",
        raw_source_fields={"issue_key": issue_key} if issue_key else {},
    )


def _pr(item_id: str) -> SearchResult:
    return _result(item_id, GITHUB_PR_ENTITY_TYPE)


def _jira(issue_id: str, key: str) -> SearchResult:
    return _result(issue_id, JIRA_ISSUE_ENTITY_TYPE, issue_key=key, name=f"Issue {key}")


class TestEditDistance:
    @pytest.mark.parametrize(
        "a,b,distance",
        [
            ("418", "481", 1),  # swapped neighbours count as one typo
            ("websoket", "websocket", 1),
            ("matchng", "matching", 1),
            ("servise", "service", 1),
            ("abc", "abc", 0),
            ("kitten", "sitting", 3),
        ],
    )
    def test_distance(self, a: str, b: str, distance: int) -> None:
        assert edit_distance(a, b) == distance

    def test_stops_early_past_the_limit(self) -> None:
        assert edit_distance("publisher", "zz", max_distance=2) == 3
        assert edit_distance("abcdef", "uvwxyz", max_distance=1) == 2


class TestVariants:
    def test_number_variants_cover_each_kind_of_typo(self) -> None:
        variants = number_variants("418")
        assert {"481", "148"} <= variants  # swapped
        assert {"18", "48", "41"} <= variants  # missing digit
        assert {"4180", "1418"} <= variants  # extra digit
        assert {"419", "518"} <= variants  # wrong digit
        assert "418" not in variants
        assert not any(v.startswith("0") for v in variants)

    def test_jira_key_variants_include_swapped_project_letters(self) -> None:
        variants = jira_key_variants("SPTO-481")
        assert "SPOT-481" in variants
        assert "SPTO-418" in variants
        assert "SPTO-481" not in variants


class TestFindMissingIdentifiers:
    def test_each_kind_of_missing_identifier(self) -> None:
        identifiers = extract_identifiers(
            "SPOT-418 #9 acme/api#12 https://github.com/acme/api/blob/main/src/mian.py"
        )
        missing = find_missing_identifiers(identifiers, [])
        assert missing == [
            MissingIdentifier(kind="repo_pr", text="acme/api#12", repo="acme/api", number="12"),
            MissingIdentifier(kind="file_link", text="acme/api/src/mian.py", repo="acme/api"),
            MissingIdentifier(kind="pr_number", text="#9", number="9"),
            MissingIdentifier(kind="jira_key", text="SPOT-418"),
        ]

    def test_found_identifiers_are_not_missing(self) -> None:
        identifiers = extract_identifiers(
            "SPOT-481 #2 https://github.com/acme/api/blob/main/src/main.py"
        )
        exact = [_jira("10481", "SPOT-481"), _pr("acme/api#2"), _result("acme/api/src/main.py")]
        assert find_missing_identifiers(identifiers, exact) == []


class TestCloseMatchLookups:
    def test_lookup_per_missing_identifier(self) -> None:
        lookups = close_match_lookups(
            [
                MissingIdentifier(kind="jira_key", text="SPOT-418"),
                MissingIdentifier(kind="repo_pr", text="acme/api#12", repo="acme/api", number="12"),
                MissingIdentifier(kind="pr_number", text="#9", number="9"),
                MissingIdentifier(kind="file_link", text="acme/api/src/mian.py", repo="acme/api"),
            ]
        )
        jira, repo_pr, pr_number, file_link = lookups
        assert "SPOT-481" in jira.text_terms and jira.entity_type == JIRA_ISSUE_ENTITY_TYPE
        assert "acme/api#2" in repo_pr.original_entity_ids
        assert "#19" in pr_number.original_entity_id_suffixes
        assert pr_number.entity_type == GITHUB_PR_ENTITY_TYPE
        assert file_link.name_like == "mian.py"
        assert file_link.original_entity_id_prefix == "acme/api/"


class TestRankIdentifierSuggestions:
    def test_closest_jira_key_first(self) -> None:
        missing = [MissingIdentifier(kind="jira_key", text="SPOT-418")]
        hits = [_jira("2", "SPOT-4180"), _jira("1", "SPOT-481"), _jira("3", "PAY-481")]
        suggestions = rank_identifier_suggestions(missing, hits)
        # PAY-481 is not one typo away from SPOT-418, so it is never suggested.
        assert [s.suggestion for s in suggestions] == ["SPOT-481", "SPOT-4180"]
        assert suggestions[0].name == "Issue SPOT-481"
        assert suggestions[0].entity_type == JIRA_ISSUE_ENTITY_TYPE

    def test_pr_numbers_prefer_fewest_typos_then_nearest(self) -> None:
        missing = [MissingIdentifier(kind="pr_number", text="#9", number="9")]
        hits = [_pr("acme/api#1"), _pr("acme/api#8"), _pr("acme/web#19")]
        suggestions = rank_identifier_suggestions(missing, hits)
        assert [s.suggestion for s in suggestions] == ["acme/api#8", "acme/api#1", "acme/web#19"]

    def test_repo_pr_only_suggests_the_same_repo(self) -> None:
        missing = [
            MissingIdentifier(kind="repo_pr", text="acme/api#12", repo="acme/api", number="12")
        ]
        hits = [_pr("acme/web#2"), _pr("acme/api#2")]
        assert [s.suggestion for s in rank_identifier_suggestions(missing, hits)] == [
            "acme/api#2"
        ]

    def test_file_link_suggests_the_file_link(self) -> None:
        missing = [
            MissingIdentifier(kind="file_link", text="acme/api/src/mian.py", repo="acme/api")
        ]
        hits = [_result("acme/api/src/main.py", chunk_index=2), _result("acme/api/src/main.py")]
        suggestions = rank_identifier_suggestions(missing, hits)
        assert [s.suggestion for s in suggestions] == ["https://example.com/acme/api/src/main.py"]

    def test_at_most_three_per_identifier(self) -> None:
        missing = [MissingIdentifier(kind="pr_number", text="#5", number="5")]
        hits = [_pr(f"acme/api#{n}") for n in (1, 2, 3, 4, 6)]
        assert len(rank_identifier_suggestions(missing, hits)) == MAX_SUGGESTIONS_PER_IDENTIFIER


class TestSpelling:
    def test_candidates_skip_ids_links_short_and_common_words(self) -> None:
        query = "what does the websoket publisher do for SPOT-418 https://github.com/a/b"
        assert spelling_candidates(query) == ["websoket", "publisher"]

    def test_vocabulary_splits_names_and_joins_neighbours(self) -> None:
        vocabulary = build_vocabulary(["WebSocketConfig.java"], ["the courier service"])
        assert {"web", "socket", "websocket", "config", "java", "courier", "service"} <= set(
            vocabulary
        )

    def test_correct_word_prefers_fewest_typos_then_most_common(self) -> None:
        vocabulary = Counter({"service": 5, "servile": 1, "servers": 9})
        assert correct_word("servise", vocabulary) == "service"

    def test_short_words_allow_one_typo_only(self) -> None:
        assert correct_word("abcd", Counter({"abef": 3})) is None

    def test_no_close_word_means_no_correction(self) -> None:
        assert correct_word("zzzzzzzz", Counter({"service": 1})) is None

    def test_corrected_query_keeps_links_and_case_of_other_words(self) -> None:
        corrections = {"websoket": "websocket"}
        query = "Websoket in https://x.io/websoket README"
        assert corrected_query(query, corrections) == "websocket in https://x.io/websoket README"

    def test_spelling_suggestion(self) -> None:
        suggestion = spelling_suggestion(
            "courier matchng servise", {"matchng": "matching", "servise": "service"}
        )
        assert suggestion is not None
        assert suggestion.not_found == "matchng, servise"
        assert suggestion.suggestion == "courier matching service"
        assert spelling_suggestion("query", {}) is None


class TestQueryIdentifiersFileLinks:
    def test_file_links_are_grouped(self) -> None:
        found = extract_identifiers("https://github.com/acme/api/blob/main/src/a.py and acme/api#3")
        assert found.file_links == [["acme/api/src/a.py", "acme/api/a.py"]]

    def test_pr_links_are_not_file_links(self) -> None:
        assert extract_identifiers("https://github.com/acme/api/pull/3").file_links == []

    def test_default_is_empty(self) -> None:
        assert QueryIdentifiers().file_links == []
