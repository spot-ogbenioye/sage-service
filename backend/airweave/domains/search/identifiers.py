"""Spot item identifiers in a search query so the exact item can be returned first.

No AI: plain pattern matching. Recognised identifiers:

- GitHub links to a pull request (``github.com/o/r/pull/12``), a file (``.../blob/...``)
  or a folder (``.../tree/...``)
- Repo-qualified pull request references: ``owner/repo#12``
- Pull request numbers: ``#12``, ``PR 12``, ``PR #12``, ``pull request 12``
- Jira issue keys: ``SPOT-481``, also inside Jira links (``.../browse/SPOT-481``)

Without an identifier, search behaves exactly as before.
"""

from __future__ import annotations

import re
from urllib.parse import unquote

from pydantic import BaseModel, Field

from airweave.domains.search.types.identifiers import IdentifierLookup
from airweave.domains.search.types.results import SearchResult

GITHUB_PR_ENTITY_TYPE = "GitHubPullRequestEntity"
JIRA_ISSUE_ENTITY_TYPE = "JiraIssueEntity"

# Keep lookups cheap: a query naming more identifiers than this is a list, not a lookup.
MAX_IDENTIFIERS = 5
# Branch names can contain "/", so a file link maps to several possible item IDs.
MAX_PATH_CANDIDATES = 8

_GITHUB_URL = re.compile(
    r"https?://(?:www\.)?github\.com/([\w.-]+)/([\w.-]+)(/[^\s?#]*)?[^\s]*", re.IGNORECASE
)
_REPO_PR_REF = re.compile(r"(?<![\w/.-])([\w.-]+)/([\w.-]+)#(\d+)\b")
_PR_NUMBER = re.compile(
    r"(?:\bPR\s*#?\s*|\bpull\s+request\s*#?\s*|(?<![\w/#&])#)(\d+)\b", re.IGNORECASE
)
_JIRA_KEY = re.compile(r"(?<![\w-])([A-Za-z][A-Za-z0-9]{1,9}-\d+)(?![\w-])")
_ANY_URL = re.compile(r"https?://\S+", re.IGNORECASE)
_TRAILING_PUNCTUATION = ".,;:!?)]}'\""


class QueryIdentifiers(BaseModel):
    """Identifiers found in one search query."""

    entity_ids: list[str] = Field(default_factory=list, description="Exact item IDs.")
    pr_numbers: list[int] = Field(default_factory=list, description="PR numbers, any repo.")
    jira_keys: list[str] = Field(default_factory=list, description="Upper-cased Jira keys.")
    file_links: list[list[str]] = Field(
        default_factory=list,
        description="Possible item IDs for each GitHub file or folder link (also in entity_ids).",
    )

    @property
    def is_empty(self) -> bool:
        """True when the query names no identifier."""
        return not (self.entity_ids or self.pr_numbers or self.jira_keys)

    def to_lookups(self) -> list[IdentifierLookup]:
        """Build the exact lookups the vector DB runs (OR-ed together)."""
        lookups: list[IdentifierLookup] = []
        if self.entity_ids:
            lookups.append(IdentifierLookup(original_entity_ids=tuple(self.entity_ids)))
        for number in self.pr_numbers:
            lookups.append(
                IdentifierLookup(
                    original_entity_id_suffixes=(f"#{number}",), entity_type=GITHUB_PR_ENTITY_TYPE
                )
            )
        for key in self.jira_keys:
            lookups.append(IdentifierLookup(text_terms=(key,), entity_type=JIRA_ISSUE_ENTITY_TYPE))
        return lookups

    def select_exact_matches(self, hits: list[SearchResult]) -> list[SearchResult]:
        """Keep confirmed exact matches, one result per item, in query order."""
        best: dict[str, SearchResult] = {}
        for hit in hits:
            if not self._confirms(hit):
                continue
            item_id = hit.airweave_system_metadata.original_entity_id
            current = best.get(item_id)
            if current is None or (
                hit.airweave_system_metadata.chunk_index
                < current.airweave_system_metadata.chunk_index
            ):
                best[item_id] = hit
        return sorted(best.values(), key=self._query_position)

    def _confirms(self, hit: SearchResult) -> bool:
        """Jira keys are matched by text, so check the key itself; other lookups are exact."""
        if hit.airweave_system_metadata.entity_type != JIRA_ISSUE_ENTITY_TYPE:
            return True
        issue_key = str(hit.raw_source_fields.get("issue_key", "")).upper()
        return issue_key in self.jira_keys

    def _query_position(self, hit: SearchResult) -> int:
        """Order exact matches by which identifier they answer."""
        item_id = hit.airweave_system_metadata.original_entity_id
        if item_id in self.entity_ids:
            return self.entity_ids.index(item_id)
        offset = len(self.entity_ids)
        for i, number in enumerate(self.pr_numbers):
            if item_id.endswith(f"#{number}"):
                return offset + i
        offset += len(self.pr_numbers)
        issue_key = str(hit.raw_source_fields.get("issue_key", "")).upper()
        if issue_key in self.jira_keys:
            return offset + self.jira_keys.index(issue_key)
        return offset + len(self.jira_keys)


def extract_identifiers(query: str) -> QueryIdentifiers:
    """Find the item identifiers named in a search query."""
    found = QueryIdentifiers()
    count = 0

    def remaining() -> bool:
        return count < MAX_IDENTIFIERS

    text = query
    for match in _GITHUB_URL.finditer(query):
        candidates = _ids_from_github_url(match.group(1), match.group(2), match.group(3) or "")
        if candidates and remaining():
            _add_github_link(found, candidates)
            count += 1
        text = text.replace(match.group(0), " ", 1)

    for match in _REPO_PR_REF.finditer(text):
        if remaining():
            _add_unique(found.entity_ids, [f"{match.group(1)}/{match.group(2)}#{match.group(3)}"])
            count += 1
    text = _REPO_PR_REF.sub(" ", text)

    for match in _PR_NUMBER.finditer(text):
        number = int(match.group(1))
        if remaining() and number not in found.pr_numbers:
            found.pr_numbers.append(number)
            count += 1

    for match in _JIRA_KEY.finditer(text):
        key = match.group(1).upper()
        if remaining() and key not in found.jira_keys:
            found.jira_keys.append(key)
            count += 1

    return found


def strip_identifiers(query: str) -> str:
    """Remove links and identifiers from a query, leaving only its words."""
    text = _ANY_URL.sub(" ", query)
    for pattern in (_REPO_PR_REF, _PR_NUMBER, _JIRA_KEY):
        text = pattern.sub(" ", text)
    return text


def pin_exact_matches(
    exact: list[SearchResult], results: list[SearchResult], limit: int
) -> list[SearchResult]:
    """Put exact matches first, then the ranked results without repeating those items.

    Exact matches get the top score so scores stay in descending order.
    """
    if not exact:
        return results
    pinned_ids = {r.airweave_system_metadata.original_entity_id for r in exact}
    top_score = max((r.relevance_score for r in results), default=1.0)
    pinned = [
        r.model_copy(update={"relevance_score": max(top_score, r.relevance_score)}) for r in exact
    ]
    rest = [r for r in results if r.airweave_system_metadata.original_entity_id not in pinned_ids]
    return (pinned + rest)[:limit]


def _ids_from_github_url(owner: str, repo: str, path: str) -> list[str]:
    """Map a GitHub link to the item IDs it could point at."""
    repo = repo.removesuffix(".git")
    parts = [unquote(p) for p in path.rstrip(_TRAILING_PUNCTUATION).split("/") if p]
    if len(parts) >= 2 and parts[0] == "pull" and parts[1].isdigit():
        return [f"{owner}/{repo}#{parts[1]}"]
    if len(parts) >= 3 and parts[0] in ("blob", "tree"):
        # parts[1:] is "<branch>/<path>"; the branch may itself contain "/".
        after = parts[1:]
        candidates = [f"{owner}/{repo}/{'/'.join(after[i:])}" for i in range(1, len(after))]
        return candidates[:MAX_PATH_CANDIDATES]
    return []


def _add_github_link(found: QueryIdentifiers, candidates: list[str]) -> None:
    """Record the item IDs a GitHub link could point at; file links are also kept as a group."""
    _add_unique(found.entity_ids, candidates)
    if "#" not in candidates[0]:
        found.file_links.append(candidates)


def _add_unique(target: list[str], values: list[str]) -> None:
    """Append values not already present, keeping order."""
    for value in values:
        if value not in target:
            target.append(value)
