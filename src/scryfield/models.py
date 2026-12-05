"""Shared Pydantic v2 models implementing Scryfield's V1 API specification."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format with Z suffix."""
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class StrictModel(BaseModel):
    """Base model forbidding unexpected fields for strict MCP JSON schemas."""

    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------------------
# Shared Provenance, Snapshot & Card Identity Contracts
# ---------------------------------------------------------------------------


class Provenance(StrictModel):
    source: str = Field(description="Upstream source identifier (e.g. 'moxfield', 'scryfall', 'cardkingdom', 'edhrec').")
    retrieved_at: str = Field(description="ISO-8601 UTC timestamp when Scryfield assembled this response.")
    source_updated_at: str | None = Field(default=None, description="Upstream dataset/price timestamp when known.")
    stale: bool = Field(default=False, description="True if served from a cache snapshot past its freshness window.")
    warnings: list[str] = Field(default_factory=list, description="Explicit notices about staleness, caps, or caveats.")


class SnapshotMeta(StrictModel):
    snapshot_id: str = Field(description="Stable identifier for the cached Moxfield collection snapshot.")
    retrieved_at: str = Field(description="ISO-8601 UTC timestamp when the snapshot was fetched from Moxfield.")
    complete: bool = Field(description="True only if all pages were fetched and reconciled against reported totals.")
    stale: bool = Field(description="True if snapshot age exceeds configured freshness TTL.")
    record_count: int | None = Field(default=None, description="Total Moxfield collection records (totalResults).")
    physical_count: int | None = Field(default=None, description="Total physical copies (totalOverall).")


class CardRef(StrictModel):
    """Reference to a Magic card. Provide exactly one of oracle_id, printing_id, or name."""

    oracle_id: str | None = Field(default=None, min_length=1, max_length=64, description="Scryfall Oracle UUID (preferred cross-tool identifier).")
    printing_id: str | None = Field(default=None, min_length=1, max_length=64, description="Scryfall printing UUID.")
    name: str | None = Field(default=None, min_length=1, max_length=200, description="Exact English canonical card name (case-insensitive).")

    @model_validator(mode="after")
    def check_exactly_one(self) -> CardRef:
        provided = sum(1 for v in (self.oracle_id, self.printing_id, self.name) if v is not None)
        if provided != 1:
            raise ValueError("CardRef must specify exactly one of 'oracle_id', 'printing_id', or 'name'.")
        return self


class CardFaceSummary(StrictModel):
    name: str
    mana_cost: str | None = None
    type_line: str


class CardSummary(StrictModel):
    """Fixed-key compact card summary (all keys always emitted; null when absent)."""

    oracle_id: str
    name: str
    mana_cost: str | None = None
    type_line: str
    mana_value: float
    color_identity: list[str]
    faces: list[CardFaceSummary] | None = None


class CardFaceDetails(StrictModel):
    name: str
    mana_cost: str | None = None
    type_line: str
    oracle_text: str | None = None
    power: str | None = None
    toughness: str | None = None
    loyalty: str | None = None
    defense: str | None = None


class CardDetails(CardSummary):
    """Fixed-key detailed card record extending CardSummary."""

    oracle_text: str | None = None
    faces: list[CardFaceDetails] | None = None
    power: str | None = None
    toughness: str | None = None
    loyalty: str | None = None
    defense: str | None = None
    keywords: list[str]
    legalities: dict[str, str]
    printing_id: str | None = None
    set_code: str | None = None
    collector_number: str | None = None


BatchStatus = Literal["ok", "not_found", "ambiguous", "unavailable"]


# ---------------------------------------------------------------------------
# Tool Output Models (all 14 tools)
# ---------------------------------------------------------------------------


# 1. get_config
class GetConfigOutput(StrictModel):
    configured: bool
    username: str | None = None
    collection_id: str | None = None
    collection_url: str | None = None
    pricing_vendor: str
    include_proxies: bool
    collection_ttl_seconds: int
    config_path: str
    config_source: Literal["env", "file", "mixed", "unconfigured"]
    collection_snapshot: SnapshotMeta | None = None


# 2. configure_profile
class VerifiedProfileInfo(StrictModel):
    collection_accessible: bool | None = None
    collection_record_count: int | None = None
    collection_physical_count: int | None = None
    public_deck_count: int | None = None


class ConfigureProfileOutput(StrictModel):
    username: str | None = None
    collection_id: str | None = None
    collection_url: str | None = None
    pricing_vendor: str
    include_proxies: bool
    config_path: str
    verified: VerifiedProfileInfo
    provenance: Provenance


# 3. list_decks
class DeckSummary(StrictModel):
    deck_id: str
    name: str
    format: str
    author: str
    url: str
    updated_at: str | None = None
    commanders: list[CardRef] | None = None
    pinned: bool | None = None


class ListDecksOutput(StrictModel):
    items: list[DeckSummary]
    next_cursor: str | None = None
    total_count: int | None = None
    provenance: Provenance


# 4. get_deck
class DeckEntry(StrictModel):
    oracle_id: str | None = None
    name: str
    quantity: int
    printing_id: str | None = None
    set_code: str | None = None
    collector_number: str | None = None
    finish: str | None = None


class GetDeckOutput(StrictModel):
    deck_id: str
    name: str
    format: str
    author: str
    url: str
    updated_at: str | None = None
    color_identity: list[str] | None = None
    bracket: int | None = None
    boards: dict[str, list[DeckEntry]]
    provenance: Provenance


# 5. search_collection
class CollectionItem(StrictModel):
    card: CardSummary
    quantity_owned: int
    has_proxy: bool


class SearchCollectionOutput(StrictModel):
    items: list[CollectionItem]
    next_cursor: str | None = None
    total_count: int | None = None
    snapshot: SnapshotMeta
    provenance: Provenance


# 6. check_ownership
class OwnedPrinting(StrictModel):
    printing_id: str
    quantity: int
    finish: str | None = None
    is_proxy: bool


class OwnershipValue(StrictModel):
    oracle_id: str
    name: str
    ownership: Literal["owned", "not_owned", "unknown"]
    quantity_owned: int | None = None
    has_proxy: bool | None = None
    printings: list[OwnedPrinting] | None = None


class OwnershipBatchItem(StrictModel):
    request: CardRef
    status: BatchStatus
    value: OwnershipValue | None = None
    message: str | None = None
    candidates: list[CardSummary] | None = None


class CheckOwnershipOutput(StrictModel):
    items: list[OwnershipBatchItem]
    snapshot: SnapshotMeta
    provenance: Provenance


# 7. refresh_collection
class RefreshCollectionOutput(StrictModel):
    snapshot: SnapshotMeta
    previous_snapshot_id: str | None = None
    elapsed_seconds: float
    provenance: Provenance


# 8. search_cards
class SearchCardsOutput(StrictModel):
    items: list[CardSummary]
    next_cursor: str | None = None
    total_count: int | None = None
    provenance: Provenance


# 9. get_cards
class CardDetailsBatchItem(StrictModel):
    request: CardRef
    status: BatchStatus
    value: CardDetails | None = None
    message: str | None = None
    candidates: list[CardSummary] | None = None


class GetCardsOutput(StrictModel):
    items: list[CardDetailsBatchItem]
    provenance: Provenance


# 10. get_card_tags
class CardTagEntry(StrictModel):
    slug: str
    label: str | None = None
    searchable: bool


class CardTagsValue(StrictModel):
    oracle_id: str
    name: str
    tags: list[CardTagEntry]
    complete: bool


class CardTagsBatchItem(StrictModel):
    request: CardRef
    status: BatchStatus
    value: CardTagsValue | None = None
    message: str | None = None
    candidates: list[CardSummary] | None = None


class GetCardTagsOutput(StrictModel):
    items: list[CardTagsBatchItem]
    provenance: Provenance


# 11. search_tags
class TagCatalogEntry(StrictModel):
    slug: str
    label: str | None = None
    description: str | None = None
    card_count: int | None = None
    searchable: bool


class SearchTagsOutput(StrictModel):
    items: list[TagCatalogEntry]
    next_cursor: str | None = None
    total_count: int | None = None
    provenance: Provenance


# 12. search_cards_by_tag
class SearchCardsByTagOutput(StrictModel):
    items: list[CardSummary]
    next_cursor: str | None = None
    total_count: int | None = None
    applied_tags: list[str]
    match: Literal["any", "all"]
    provenance: Provenance


# 13. get_card_prices
class PriceQuote(StrictModel):
    amount: float
    currency: str
    vendor: str
    printing_id: str | None = None
    finish: str
    url: str | None = None
    availability: Literal["in_stock", "out_of_stock", "unknown"]
    price_as_of: str | None = None


class CardPriceValue(StrictModel):
    oracle_id: str
    name: str
    quote: PriceQuote | None = None
    reason: str | None = None


class CardPriceBatchItem(StrictModel):
    request: CardRef
    status: BatchStatus
    value: CardPriceValue | None = None
    message: str | None = None
    candidates: list[CardSummary] | None = None


class GetCardPricesOutput(StrictModel):
    items: list[CardPriceBatchItem]
    provenance: Provenance


# 14. get_commander_recommendations
class EdhrecTheme(StrictModel):
    slug: str
    label: str | None = None
    deck_count: int | None = None


class CommanderRecommendationItem(StrictModel):
    card: CardSummary
    category: str | None = None
    inclusion_rate: float | None = None
    synergy: float | None = None
    deck_count: int | None = None


class GetCommanderRecommendationsOutput(StrictModel):
    items: list[CommanderRecommendationItem]
    next_cursor: str | None = None
    total_count: int | None = None
    commanders: list[CardSummary]
    selected_theme: str | None = None
    selected_category: str | None = None
    selected_price_tier: str | None = None
    available_themes: list[EdhrecTheme] | None = None
    available_categories: list[str] | None = None
    total_decks: int | None = None
    provenance: Provenance
