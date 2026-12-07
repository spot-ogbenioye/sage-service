"""Exact-identifier lookups — how the vector DB finds one specific item.

Built from the identifiers spotted in a search query (see
``airweave.domains.search.identifiers``) and from the close variants used for
"did you mean" suggestions (see ``airweave.domains.search.suggestions``).
Each lookup is one way an item can match; the vector DB ORs the lookups
together. Within a lookup, every set field must match (AND); a field holding
several values matches when any one of them does.
"""

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class IdentifierLookup(BaseModel):
    """One way to match an item."""

    model_config = ConfigDict(frozen=True)

    original_entity_ids: tuple[str, ...] = Field(
        default=(), description="Match an item whose ID is exactly one of these."
    )
    original_entity_id_suffixes: tuple[str, ...] = Field(
        default=(), description="Match an item whose ID ends with one of these."
    )
    original_entity_id_prefix: Optional[str] = Field(
        default=None, description="Match an item whose ID starts with this text."
    )
    text_terms: tuple[str, ...] = Field(
        default=(), description="Match an item whose text contains one of these exact terms."
    )
    name_like: Optional[str] = Field(
        default=None,
        description="Match an item whose name is this, allowing a few typos.",
    )
    entity_type: Optional[str] = Field(
        default=None, description="Only match items of this entity type."
    )
