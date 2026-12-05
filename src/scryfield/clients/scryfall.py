"""Scryfall API client (search, batch card resolution, and card normalization)."""

from __future__ import annotations

import math
from typing import Any

import httpx

from scryfield.clients.http import RateLimiter, request_json
from scryfield.errors import UpstreamError, ValidationError
from scryfield.models import (
    CardDetails,
    CardDetailsBatchItem,
    CardFaceDetails,
    CardFaceSummary,
    CardRef,
    CardSummary,
)
from scryfield.pagination import decode_cursor, encode_cursor, make_query_fingerprint

SCRYFALL_BASE = "https://api.scryfall.com"
SCRYFALL_COLLECTION_CHUNK = 75
SCRYFALL_PAGE_SIZE = 175

_ORDER_MAP = {
    "name": "name",
    "mana_value": "cmc",
    "edhrec_rank": "edhrec",
}


def to_card_summary(raw: dict[str, Any]) -> CardSummary:
    """Convert a Scryfall card object into a fixed-key CardSummary."""
    raw_faces = raw.get("card_faces")
    faces: list[CardFaceSummary] | None = None
    if isinstance(raw_faces, list) and raw_faces:
        faces = [
            CardFaceSummary(
                name=str(f.get("name") or ""),
                mana_cost=f.get("mana_cost") if f.get("mana_cost") not in (None, "") else None,
                type_line=str(f.get("type_line") or ""),
            )
            for f in raw_faces
        ]

    mana_cost = raw.get("mana_cost")
    if mana_cost == "":
        mana_cost = None

    oracle_id = raw.get("oracle_id")
    if not oracle_id and isinstance(raw_faces, list) and raw_faces:
        # Reversible cards carry oracle_id on each face
        oracle_id = raw_faces[0].get("oracle_id")

    return CardSummary(
        oracle_id=str(oracle_id or ""),
        name=str(raw.get("name") or ""),
        mana_cost=mana_cost,
        type_line=str(raw.get("type_line") or ""),
        mana_value=float(raw.get("cmc") or 0.0),
        color_identity=list(raw.get("color_identity") or []),
        faces=faces,
    )


def to_card_details(raw: dict[str, Any], *, include_printing: bool = False) -> CardDetails:
    """Convert a Scryfall card object into a fixed-key CardDetails."""
    summary = to_card_summary(raw)
    raw_faces = raw.get("card_faces")
    faces: list[CardFaceDetails] | None = None
    if isinstance(raw_faces, list) and raw_faces:
        faces = [
            CardFaceDetails(
                name=str(f.get("name") or ""),
                mana_cost=f.get("mana_cost") if f.get("mana_cost") not in (None, "") else None,
                type_line=str(f.get("type_line") or ""),
                oracle_text=f.get("oracle_text") if f.get("oracle_text") is not None else None,
                power=str(f["power"]) if f.get("power") is not None else None,
                toughness=str(f["toughness"]) if f.get("toughness") is not None else None,
                loyalty=str(f["loyalty"]) if f.get("loyalty") is not None else None,
                defense=str(f["defense"]) if f.get("defense") is not None else None,
            )
            for f in raw_faces
        ]

    return CardDetails(
        oracle_id=summary.oracle_id,
        name=summary.name,
        mana_cost=summary.mana_cost,
        type_line=summary.type_line,
        mana_value=summary.mana_value,
        color_identity=summary.color_identity,
        faces=faces,
        oracle_text=raw.get("oracle_text") if raw.get("oracle_text") is not None else None,
        power=str(raw["power"]) if raw.get("power") is not None else None,
        toughness=str(raw["toughness"]) if raw.get("toughness") is not None else None,
        loyalty=str(raw["loyalty"]) if raw.get("loyalty") is not None else None,
        defense=str(raw["defense"]) if raw.get("defense") is not None else None,
        keywords=list(raw.get("keywords") or []),
        legalities={str(k): str(v) for k, v in (raw.get("legalities") or {}).items()},
        printing_id=str(raw["id"]) if include_printing and raw.get("id") else None,
        set_code=str(raw["set"]) if include_printing and raw.get("set") else None,
        collector_number=str(raw["collector_number"]) if include_printing and raw.get("collector_number") else None,
    )


class ScryfallClient:
    """Async Scryfall client with polite pacing, bounded paging, and in-memory card cache."""

    def __init__(self, http_client: httpx.AsyncClient, *, min_interval: float = 0.11) -> None:
        self._http = http_client
        self._limiter = RateLimiter(min_interval)
        self._by_oracle_id: dict[str, dict[str, Any]] = {}
        self._by_printing_id: dict[str, dict[str, Any]] = {}
        self._by_name_lower: dict[str, dict[str, Any]] = {}

    def _remember(self, raw: dict[str, Any]) -> None:
        oid = raw.get("oracle_id")
        if not oid and isinstance(raw.get("card_faces"), list) and raw["card_faces"]:
            oid = raw["card_faces"][0].get("oracle_id")
        pid = raw.get("id")
        name = raw.get("name")
        if oid:
            self._by_oracle_id[str(oid)] = raw
        if pid:
            self._by_printing_id[str(pid)] = raw
        if isinstance(name, str) and name:
            self._by_name_lower[name.lower()] = raw
            if " // " in name:
                front = name.split(" // ", 1)[0].strip().lower()
                self._by_name_lower.setdefault(front, raw)

    def get_cached_raw_by_printing(self, printing_id: str) -> dict[str, Any] | None:
        return self._by_printing_id.get(printing_id)

    def get_cached_raw_by_oracle(self, oracle_id: str) -> dict[str, Any] | None:
        return self._by_oracle_id.get(oracle_id)

    async def search_cards(
        self,
        *,
        query: str,
        order: str = "name",
        direction: str = "asc",
        limit: int = 25,
        cursor: str | None = None,
        tool_name: str = "search_cards",
    ) -> tuple[list[CardSummary], str | None, int, list[str]]:
        """Search Scryfall with bounded pagination and zero-match 404 translation."""
        sf_order = _ORDER_MAP.get(order)
        if not sf_order:
            raise ValidationError(f"Unsupported order {order!r}. Must be one of: {', '.join(_ORDER_MAP)}.")
        if direction not in ("asc", "desc"):
            raise ValidationError(f"Unsupported direction {direction!r}. Must be 'asc' or 'desc'.")

        fp = make_query_fingerprint(
            tool_name,
            {"query": query, "order": order, "direction": direction},
        )
        offset = decode_cursor(cursor, fp)

        start_sf_page = (offset // SCRYFALL_PAGE_SIZE) + 1
        end_offset = offset + limit
        end_sf_page = ((end_offset - 1) // SCRYFALL_PAGE_SIZE) + 1

        collected: list[dict[str, Any]] = []
        total_cards = 0
        warnings: list[str] = []

        for sf_page in range(start_sf_page, end_sf_page + 1):
            params = {
                "q": query,
                "unique": "cards",
                "order": sf_order,
                "dir": direction,
                "page": sf_page,
            }
            status, _, body = await request_json(
                self._http,
                "GET",
                f"{SCRYFALL_BASE}/cards/search",
                source="scryfall",
                rate_limiter=self._limiter,
                params=params,
                allow_statuses={404},
            )
            if status == 404:
                if isinstance(body, dict) and body.get("code") == "not_found":
                    if sf_page == 1:
                        return [], None, 0, []
                    break
                detail = body.get("details") if isinstance(body, dict) else "not found"
                raise UpstreamError(f"Scryfall returned 404: {detail}")

            if not isinstance(body, dict):
                raise UpstreamError("Scryfall /cards/search returned unexpected payload.")

            total_cards = int(body.get("total_cards") or 0)
            if isinstance(body.get("warnings"), list):
                warnings.extend(str(w) for w in body["warnings"])

            page_data = body.get("data") or []
            for c in page_data:
                if isinstance(c, dict):
                    self._remember(c)
            page_start_global = (sf_page - 1) * SCRYFALL_PAGE_SIZE
            for idx, card in enumerate(page_data):
                g_idx = page_start_global + idx
                if offset <= g_idx < end_offset:
                    collected.append(card)

            if not body.get("has_more"):
                break

        summaries = [to_card_summary(c) for c in collected]
        next_offset = offset + len(summaries)
        next_cursor = encode_cursor(next_offset, fp) if next_offset < total_cards and summaries else None
        return summaries, next_cursor, total_cards, warnings

    async def collect_query_oracle_ids(self, query: str, *, max_pages: int = 12) -> tuple[set[str], list[str]]:
        """Fetch all matching oracle_ids for a Scryfall query (used for collection intersection).

        Fails closed if the result set exceeds max_pages (2,100 cards) so we never return a
        silently partial intersection.
        """
        oracle_ids: set[str] = set()
        warnings: list[str] = []
        page = 1
        while True:
            status, _, body = await request_json(
                self._http,
                "GET",
                f"{SCRYFALL_BASE}/cards/search",
                source="scryfall",
                rate_limiter=self._limiter,
                params={"q": query, "unique": "cards", "page": page},
                allow_statuses={404},
            )
            if status == 404:
                if isinstance(body, dict) and body.get("code") == "not_found":
                    return set(), []
                raise UpstreamError("Scryfall returned unexpected 404 during collection filter.")
            if not isinstance(body, dict):
                raise UpstreamError("Scryfall returned unexpected payload.")

            total_cards = int(body.get("total_cards") or 0)
            if page == 1 and total_cards > max_pages * SCRYFALL_PAGE_SIZE:
                raise ValidationError(
                    f"Query {query!r} matches {total_cards:,} cards on Scryfall, exceeding the "
                    f"{max_pages * SCRYFALL_PAGE_SIZE:,}-card intersection cap. Narrow your query "
                    "(e.g., add color identity, type, mana value, or a more specific otag:) or use "
                    "search_cards + check_ownership."
                )
            if isinstance(body.get("warnings"), list):
                warnings.extend(str(w) for w in body["warnings"])
            for card in body.get("data") or []:
                if isinstance(card, dict):
                    self._remember(card)
                    oid = card.get("oracle_id")
                    if not oid and isinstance(card.get("card_faces"), list) and card["card_faces"]:
                        oid = card["card_faces"][0].get("oracle_id")
                    if oid:
                        oracle_ids.add(str(oid))
            if not body.get("has_more"):
                break
            page += 1
            if page > max_pages:
                raise UpstreamError("Scryfall pagination exceeded safety bound during collection intersection.")
        return oracle_ids, warnings

    async def fetch_collection_by_identifiers(self, identifiers: list[dict[str, str]]) -> list[dict[str, Any]]:
        """Fetch cards via chunked POST /cards/collection (75 identifiers per chunk)."""
        found: list[dict[str, Any]] = []
        for i in range(0, len(identifiers), SCRYFALL_COLLECTION_CHUNK):
            chunk = identifiers[i : i + SCRYFALL_COLLECTION_CHUNK]
            _, _, body = await request_json(
                self._http,
                "POST",
                f"{SCRYFALL_BASE}/cards/collection",
                source="scryfall",
                rate_limiter=self._limiter,
                json_body={"identifiers": chunk},
            )
            if not isinstance(body, dict):
                raise UpstreamError("Scryfall /cards/collection returned unexpected payload.")
            for card in body.get("data") or []:
                if isinstance(card, dict):
                    self._remember(card)
                    found.append(card)
        return found

    async def fetch_by_oracle_ids(self, oracle_ids: list[str]) -> dict[str, dict[str, Any]]:
        """Resolve unique oracle_ids via batched Scryfall `oracleid:` searches (cached)."""
        missing = [oid for oid in dict.fromkeys(oracle_ids) if oid not in self._by_oracle_id]
        # Keep query lengths safely under Scryfall limits (~15 UUIDs per OR query)
        batch_size = 15
        for i in range(0, len(missing), batch_size):
            batch = missing[i : i + batch_size]
            q = " OR ".join(f"oracleid:{oid}" for oid in batch)
            status, _, body = await request_json(
                self._http,
                "GET",
                f"{SCRYFALL_BASE}/cards/search",
                source="scryfall",
                rate_limiter=self._limiter,
                params={"q": q, "unique": "cards"},
                allow_statuses={404},
            )
            if status == 404 or not isinstance(body, dict):
                continue
            for card in body.get("data") or []:
                if isinstance(card, dict):
                    self._remember(card)
        return {oid: self._by_oracle_id[oid] for oid in oracle_ids if oid in self._by_oracle_id}

    async def suggest_candidates(self, name_query: str, *, limit: int = 5) -> list[CardSummary] | None:
        """Fetch advisory close-match CardSummary candidates via Scryfall autocomplete."""
        q = name_query.strip()
        if len(q) < 2:
            return None
        try:
            _, _, body = await request_json(
                self._http,
                "GET",
                f"{SCRYFALL_BASE}/cards/autocomplete",
                source="scryfall",
                rate_limiter=self._limiter,
                params={"q": q},
            )
            names = (body.get("data") or [])[:limit] if isinstance(body, dict) else []
            if not names:
                return None
            raws = await self.fetch_collection_by_identifiers([{"name": n} for n in names])
            return [to_card_summary(c) for c in raws[:limit]] or None
        except UpstreamError:
            return None

    async def resolve_card_refs(
        self,
        refs: list[CardRef],
        *,
        include_candidates_on_miss: bool = True,
    ) -> list[tuple[CardRef, dict[str, Any] | None, str | None, list[CardSummary] | None]]:
        """Resolve a batch of CardRef items (up to 120) preserving order and duplicates.

        Returns list of (ref, raw_card_or_None, error_message_or_None, advisory_candidates_or_None).
        """
        # 1. Partition uncached lookups by identifier type
        needed_printings: list[str] = []
        needed_names: list[str] = []
        needed_oracles: list[str] = []

        for ref in refs:
            if ref.printing_id and ref.printing_id not in self._by_printing_id:
                needed_printings.append(ref.printing_id)
            elif ref.name and ref.name.strip().lower() not in self._by_name_lower:
                needed_names.append(ref.name.strip())
            elif ref.oracle_id and ref.oracle_id not in self._by_oracle_id:
                needed_oracles.append(ref.oracle_id)

        identifiers: list[dict[str, str]] = []
        for pid in dict.fromkeys(needed_printings):
            identifiers.append({"id": pid})
        for nm in dict.fromkeys(needed_names):
            # Scryfall POST /cards/collection rejects "Front // Back" for DFCs/MDFCs;
            # sending the front-face name resolves the full multiface card cleanly.
            sf_lookup_name = nm.split(" // ", 1)[0].strip() if " // " in nm else nm
            identifiers.append({"name": sf_lookup_name})

        if identifiers:
            await self.fetch_collection_by_identifiers(identifiers)
        if needed_oracles:
            await self.fetch_by_oracle_ids(needed_oracles)

        # 2. Assemble ordered results with advisory candidates for unresolved names
        results: list[tuple[CardRef, dict[str, Any] | None, str | None, list[CardSummary] | None]] = []
        candidate_cache: dict[str, list[CardSummary] | None] = {}
        candidate_lookups = 0

        for ref in refs:
            raw: dict[str, Any] | None = None
            if ref.printing_id:
                raw = self._by_printing_id.get(ref.printing_id)
            elif ref.oracle_id:
                raw = self._by_oracle_id.get(ref.oracle_id)
            elif ref.name:
                raw = self._by_name_lower.get(ref.name.strip().lower())

            if raw is not None:
                results.append((ref, raw, None, None))
                continue

            cands: list[CardSummary] | None = None
            if ref.name and include_candidates_on_miss and candidate_lookups < 5:
                key = ref.name.strip().lower()
                if key not in candidate_cache:
                    candidate_cache[key] = await self.suggest_candidates(ref.name)
                    candidate_lookups += 1
                cands = candidate_cache[key]

            if ref.name:
                msg = f"No exact card match found for name {ref.name!r}."
            elif ref.printing_id:
                msg = f"No Scryfall printing found for printing_id {ref.printing_id!r}."
            else:
                msg = f"No Scryfall card found for oracle_id {ref.oracle_id!r}."
            results.append((ref, None, msg, cands))

        return results

    async def get_cards_batch(self, refs: list[CardRef]) -> list[CardDetailsBatchItem]:
        resolved = await self.resolve_card_refs(refs, include_candidates_on_miss=True)
        out: list[CardDetailsBatchItem] = []
        for ref, raw, msg, cands in resolved:
            if raw is None:
                out.append(
                    CardDetailsBatchItem(
                        request=ref,
                        status="not_found",
                        value=None,
                        message=msg,
                        candidates=cands,
                    )
                )
            else:
                out.append(
                    CardDetailsBatchItem(
                        request=ref,
                        status="ok",
                        value=to_card_details(raw, include_printing=bool(ref.printing_id)),
                        message=None,
                        candidates=None,
                    )
                )
        return out

    async def get_all_printings_for_oracle(self, oracle_id: str) -> list[dict[str, Any]]:
        """Fetch all paper printings for an oracle_id (used when needed for printing-level joins)."""
        status, _, body = await request_json(
            self._http,
            "GET",
            f"{SCRYFALL_BASE}/cards/search",
            source="scryfall",
            rate_limiter=self._limiter,
            params={"q": f"oracleid:{oracle_id} game:paper", "unique": "prints"},
            allow_statuses={404},
        )
        if status == 404 or not isinstance(body, dict):
            return []
        cards = [c for c in (body.get("data") or []) if isinstance(c, dict)]
        for c in cards:
            self._remember(c)
        return cards


def estimate_pages(total_items: int, page_size: int) -> int:
    return math.ceil(total_items / page_size) if total_items > 0 else 0
