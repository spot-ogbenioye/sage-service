"""Exact-identifier lookups — how the vector DB finds one specific item.

Built from the identifiers spotted in a search query (see
``airweave.domains.search.identifiers``). Each lookup is one way an item can
match exactly; the vector DB ORs the lookups together. Within a lookup, every
set field must match (AND).
"""

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class IdentifierLookup(BaseModel):
    """One exact way to match an item."""

    model_config = ConfigDict(frozen=True)

    original_entity_ids: tuple[str, ...] = Field(
        default=(), description="Match an item whose ID is exactly one of these."
    )
    original_entity_id_suffix: Optional[str] = Field(
        default=None, description="Match an item whose ID ends with this text."
    )
    text_term: Optional[str] = Field(
        default=None, description="Match an item whose text contains this exact term."
    )
    entity_type: Optional[str] = Field(
        default=None, description="Only match items of this entity type."
    )
