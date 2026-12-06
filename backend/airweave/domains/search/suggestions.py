"""'Did you mean' suggestions when part of a search query matches nothing.

No AI: plain string distance. Two kinds of suggestion:

- **Identifier**: the query names an ID that does not exist (``SPOT-418``, ``#9``,
  ``acme/api#9``, a GitHub file link). We look up IDs one typo away (a swapped,
  missing, extra or wrong digit, or swapped letters in the project key) and
  suggest the closest ones that exist. For file links, files in the same repo
  with a similar name.
- **Spelling**: a word in the query appears nowhere in the collection
  (``websoket``). We suggest the closest known word, taken from item names and
  the text of the results the search did find.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Iterable, Literal, Optional

from pydantic import BaseModel, ConfigDict

from airweave.domains.search.identifiers import (
    GITHUB_PR_ENTITY_TYPE,
    JIRA_ISSUE_ENTITY_TYPE,
    QueryIdentifiers,
    strip_identifiers,
)
from airweave.domains.search.types.identifiers import IdentifierLookup
from airweave.domains.search.types.results import SearchResult, SearchSuggestion

MAX_SUGGESTIONS_PER_IDENTIFIER = 3
# Only the first few words are spell-checked; each unknown word costs one lookup.
MAX_SPELLING_WORDS = 6
MIN_SPELLING_WORD_LENGTH = 4

_REPO_PR_ID = re.compile(r"(.+/.+)#(\d+)")
_PR_NUMBER_SUFFIX = re.compile(r"#(\d+)$")
_WORD = re.compile(r"[A-Za-z]+")
_URL_OR_WORD = re.compile(r"(https?://\S+)|([A-Za-z]+)", re.IGNORECASE)
_CAMEL_PART = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+")
_STOPWORDS = frozenset(
    "about after also been before being could does doing done each from have having here "
    "into just like made make many more most much need only other over same show some "
    "such than that their them then there these they this those very want what when where "
    "which while will with within without would your".split()
)


class MissingIdentifier(BaseModel):
    """An identifier the query names that matched no item."""

    model_config = ConfigDict(frozen=True)

    kind: Literal["jira_key", "repo_pr", "pr_number", "file_link"]
    text: str
    repo: Optional[str] = None
    number: Optional[str] = None


# ---------------------------------------------------------------------------
# Identifiers
# ---------------------------------------------------------------------------


def find_missing_identifiers(
    identifiers: QueryIdentifiers, exact: list[SearchResult]
) -> list[MissingIdentifier]:
    """Return the identifiers in the query that the exact lookup did not find."""
    found_ids = {r.airweave_system_metadata.original_entity_id for r in exact}
    found_keys = {str(r.raw_source_fields.get("issue_key", "")).upper() for r in exact}
    file_candidates = {c for link in identifiers.file_links for c in link}
    missing: list[MissingIdentifier] = []

    for item_id in identifiers.entity_ids:
        match = _REPO_PR_ID.fullmatch(item_id)
        if item_id not in file_candidates and match and item_id not in found_ids:
            missing.append(
                MissingIdentifier(
                    kind="repo_pr", text=item_id, repo=match.group(1), number=match.group(2)
                )
            )
    for link in identifiers.file_links:
        if not found_ids.intersection(link):
            repo = "/".join(link[0].split("/")[:2])
            missing.append(MissingIdentifier(kind="file_link", text=link[0], repo=repo))
    for number in identifiers.pr_numbers:
        if not any(_is_pr(r) and _pr_number(r) == str(number) for r in exact):
            missing.append(
                MissingIdentifier(kind="pr_number", text=f"#{number}", number=str(number))
            )
    for key in identifiers.jira_keys:
        if key not in found_keys:
            missing.append(MissingIdentifier(kind="jira_key", text=key))
    return missing


def close_match_lookups(missing: list[MissingIdentifier]) -> list[IdentifierLookup]:
    """Build lookups for the IDs one typo away from each missing identifier."""
    lookups: list[IdentifierLookup] = []
    for item in missing:
        if item.kind == "jira_key":
            lookups.append(
                IdentifierLookup(
                    text_terms=tuple(sorted(jira_key_variants(item.text))),
                    entity_type=JIRA_ISSUE_ENTITY_TYPE,
                )
            )
        elif item.kind == "repo_pr" and item.number:
            ids = tuple(f"{item.repo}#{n}" for n in sorted(number_variants(item.number)))
            lookups.append(
                IdentifierLookup(original_entity_ids=ids, entity_type=GITHUB_PR_ENTITY_TYPE)
            )
        elif item.kind == "pr_number" and item.number:
            suffixes = tuple(f"#{n}" for n in sorted(number_variants(item.number)))
            lookups.append(
                IdentifierLookup(
                    original_entity_id_suffixes=suffixes, entity_type=GITHUB_PR_ENTITY_TYPE
                )
            )
        elif item.kind == "file_link":
            lookups.append(
                IdentifierLookup(
                    name_like=_basename(item.text), original_entity_id_prefix=f"{item.repo}/"
                )
            )
    return lookups


def rank_identifier_suggestions(
    missing: list[MissingIdentifier], hits: list[SearchResult]
) -> list[SearchSuggestion]:
    """Pick the closest existing items for each missing identifier."""
    suggestions: list[SearchSuggestion] = []
    for item in missing:
        candidates: dict[str, SearchResult] = {}
        for hit in hits:
            label = _candidate_label(item, hit)
            if label is None or label == item.text:
                continue
            current = candidates.get(label)
            if current is None or _chunk(hit) < _chunk(current):
                candidates[label] = hit
        ranked = sorted(candidates, key=lambda label: _closeness(item, label))
        for label in ranked[:MAX_SUGGESTIONS_PER_IDENTIFIER]:
            hit = candidates[label]
            suggestions.append(
                SearchSuggestion(
                    kind="identifier",
                    not_found=item.text,
                    suggestion=_search_text(item, label, hit),
                    name=hit.name,
                    entity_type=hit.airweave_system_metadata.entity_type,
                    web_url=hit.web_url,
                )
            )
    return suggestions


def number_variants(digits: str) -> set[str]:
    """Numbers one typo away: a swapped, missing, extra or wrong digit."""
    variants: set[str] = set()
    for i in range(len(digits) + 1):
        for d in "0123456789":
            variants.add(digits[:i] + d + digits[i:])
    for i in range(len(digits)):
        variants.add(digits[:i] + digits[i + 1 :])
        for d in "0123456789":
            variants.add(digits[:i] + d + digits[i + 1 :])
    for i in range(len(digits) - 1):
        variants.add(digits[:i] + digits[i + 1] + digits[i] + digits[i + 2 :])
    return {v for v in variants if v and v != digits and not v.startswith("0")}


def jira_key_variants(key: str) -> set[str]:
    """Jira keys one typo away: in the number, or two swapped project letters."""
    project, _, number = key.rpartition("-")
    variants = {f"{project}-{n}" for n in number_variants(number)}
    for i in range(len(project) - 1):
        swapped = project[:i] + project[i + 1] + project[i] + project[i + 2 :]
        variants.add(f"{swapped}-{number}")
    variants.discard(key)
    return variants


def _candidate_label(item: MissingIdentifier, hit: SearchResult) -> Optional[str]:
    """How a hit answers a missing identifier (its ID or key), or None if it doesn't."""
    item_id = hit.airweave_system_metadata.original_entity_id
    if item.kind == "jira_key":
        key = str(hit.raw_source_fields.get("issue_key", "")).upper()
        is_jira = hit.airweave_system_metadata.entity_type == JIRA_ISSUE_ENTITY_TYPE
        return key if is_jira and key in jira_key_variants(item.text) else None
    if item.kind in ("repo_pr", "pr_number"):
        number = _pr_number(hit)
        if not _is_pr(hit) or number is None or number not in number_variants(item.number or ""):
            return None
        if item.kind == "repo_pr" and not item_id.startswith(f"{item.repo}#"):
            return None
        return item_id
    if item.kind == "file_link" and item_id.startswith(f"{item.repo}/") and not _is_pr(hit):
        return item_id
    return None


def _closeness(item: MissingIdentifier, label: str) -> tuple:
    """Sort key: fewest typos first, then nearest number or path."""
    if item.kind == "jira_key":
        number = label.rsplit("-", 1)[-1]
        target = item.text.rsplit("-", 1)[-1]
        return (edit_distance(label, item.text), abs(int(number) - int(target)), label)
    if item.kind in ("repo_pr", "pr_number"):
        number = label.rsplit("#", 1)[-1]
        target = item.number or "0"
        return (edit_distance(number, target), abs(int(number) - int(target)), label)
    return (
        edit_distance(_basename(label), _basename(item.text)),
        edit_distance(label, item.text),
        label,
    )


def _search_text(item: MissingIdentifier, label: str, hit: SearchResult) -> str:
    """What to search to get the suggested item first (a link for files)."""
    if item.kind == "file_link":
        return hit.web_url or label
    return label


def _is_pr(hit: SearchResult) -> bool:
    return hit.airweave_system_metadata.entity_type == GITHUB_PR_ENTITY_TYPE


def _pr_number(hit: SearchResult) -> Optional[str]:
    match = _PR_NUMBER_SUFFIX.search(hit.airweave_system_metadata.original_entity_id)
    return match.group(1) if match else None


def _chunk(hit: SearchResult) -> int:
    return hit.airweave_system_metadata.chunk_index


def _basename(path: str) -> str:
    return path.rstrip("/").rsplit("/", 1)[-1]


# ---------------------------------------------------------------------------
# Spelling
# ---------------------------------------------------------------------------


def spelling_candidates(query: str) -> list[str]:
    """Words of the query worth spell-checking (lower-cased, no IDs or links)."""
    words: list[str] = []
    for word in _WORD.findall(strip_identifiers(query)):
        lowered = word.lower()
        if (
            len(lowered) >= MIN_SPELLING_WORD_LENGTH
            and lowered not in _STOPWORDS
            and lowered not in words
        ):
            words.append(lowered)
    return words[:MAX_SPELLING_WORDS]


def build_vocabulary(names: Iterable[str], texts: Iterable[str]) -> Counter[str]:
    """Count the known words in item names and result texts.

    Names like ``WebSocketConfig.java`` give ``web``, ``socket``, ``websocket``,
    ``config``, ``websocketconfig`` and ``java``.
    """
    vocabulary: Counter[str] = Counter()
    for source in (names, texts):
        for value in source:
            for token in _WORD.findall(value or ""):
                vocabulary.update(_token_words(token))
    return vocabulary


def correct_word(word: str, vocabulary: Counter[str]) -> Optional[str]:
    """Return the closest known word (fewest typos, then most common), or None."""
    max_distance = 1 if len(word) <= 5 else 2
    best: Optional[tuple[int, int, str]] = None
    for candidate, count in vocabulary.items():
        if abs(len(candidate) - len(word)) > max_distance or candidate == word:
            continue
        distance = edit_distance(word, candidate, max_distance)
        if distance > max_distance:
            continue
        key = (distance, -count, candidate)
        if best is None or key < best:
            best = key
    return best[2] if best else None


def corrected_query(query: str, corrections: dict[str, str]) -> str:
    """Rewrite the query with corrected words, leaving links untouched."""

    def replace(match: re.Match[str]) -> str:
        if match.group(1):
            return match.group(1)
        word = match.group(2)
        return corrections.get(word.lower(), word)

    return _URL_OR_WORD.sub(replace, query)


def spelling_suggestion(query: str, corrections: dict[str, str]) -> Optional[SearchSuggestion]:
    """One suggestion with every misspelled word corrected, or None."""
    if not corrections:
        return None
    return SearchSuggestion(
        kind="spelling",
        not_found=", ".join(corrections),
        suggestion=corrected_query(query, corrections),
    )


def _token_words(token: str) -> list[str]:
    """Lower-cased words in one token, splitting camelCase and joining neighbours."""
    parts = [p.lower() for p in _CAMEL_PART.findall(token)]
    words = [p for p in parts if len(p) >= 3]
    words.extend(a + b for a, b in zip(parts, parts[1:], strict=False))
    if len(parts) > 1:
        words.append(token.lower())
    return words


# ---------------------------------------------------------------------------
# Distance
# ---------------------------------------------------------------------------


def edit_distance(a: str, b: str, max_distance: Optional[int] = None) -> int:
    """Typos between two strings (insert, delete, replace, or swap two neighbours).

    With ``max_distance``, stops early and returns ``max_distance + 1`` once the
    strings are known to be further apart.
    """
    if a == b:
        return 0
    limit = max_distance + 1 if max_distance is not None else None
    if limit is not None and abs(len(a) - len(b)) >= limit:
        return limit
    before_previous: list[int] = []
    previous = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        current = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            current[j] = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                current[j] = min(current[j], before_previous[j - 2] + 1)
        if limit is not None and min(current) >= limit:
            return limit
        before_previous, previous = previous, current
    return previous[-1] if limit is None else min(previous[-1], limit)
