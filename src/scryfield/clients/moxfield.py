"""Moxfield public API client (decks, deck lists, and public collection pagination)."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx

from scryfield.clients.http import RateLimiter, request_json
from scryfield.clients.scryfall import ScryfallClient
from scryfield.config import normalize_format, parse_moxfield_deck_id, parse_moxfield_username
from scryfield.errors import UpstreamError
from scryfield.models import (
    CardRef,
    DeckEntry,
    DeckSummary,
    GetDeckOutput,
    ListDecksOutput,
    Provenance,
    utc_now_iso,
)
from scryfield.pagination import paginate_list

MOXFIELD_BASE = "https://api2.moxfield.com"
_SATURATED_TOTAL_THRESHOLD = 10000
_IGNORED_BOARDS = frozenset({"tokens"})


@dataclass(frozen=True)
class CollectionVerification:
    collection_id: str
    username: str | None
    record_count: int | None
    physical_count: int | None
    is_empty: bool


@dataclass(frozen=True)
class FullCollectionFetch:
    collection_id: str
    username: str | None
    records: list[dict[str, Any]]
    complete: bool
    record_count: int
    physical_count: int
    warnings: list[str]
    elapsed_seconds: float


class MoxfieldClient:
    """Async client for Moxfield's public read-only endpoints."""

    def __init__(self, http_client: httpx.AsyncClient, *, min_interval: float = 0.35) -> None:
        self._http = http_client
        self._limiter = RateLimiter(min_interval)

    async def verify_collection(self, collection_id: str) -> CollectionVerification:
        """Fetch page 1 (pageSize=1) of a public collection to verify access and discover username."""
        status, _, body = await request_json(
            self._http,
            "GET",
            f"{MOXFIELD_BASE}/v1/collections/search/{collection_id}",
            source="moxfield",
            rate_limiter=self._limiter,
            params={"pageNumber": 1, "pageSize": 1},
            allow_statuses={403, 404},
        )
        if status in (403, 404):
            raise UpstreamError(
                f"Moxfield collection {collection_id!r} is not publicly accessible (HTTP {status}). "
                "Verify that your collection is set to Public on Moxfield and that the URL includes its public ID."
            )
        if not isinstance(body, dict):
            raise UpstreamError("Moxfield collection endpoint returned unexpected payload.")

        user_obj = body.get("user") if isinstance(body.get("user"), dict) else {}
        username = str(user_obj["userName"]) if user_obj.get("userName") else None
        total_results = body.get("totalResults") if isinstance(body.get("totalResults"), int) else None
        total_overall = body.get("totalOverall") if isinstance(body.get("totalOverall"), int) else None
        return CollectionVerification(
            collection_id=collection_id,
            username=username,
            record_count=total_results,
            physical_count=total_overall,
            is_empty=bool(body.get("isEmpty")),
        )

    async def count_user_decks(self, username: str) -> int | None:
        """Fetch page 1 (pageSize=1) of a user's public decks to count them in one request."""
        clean_user = parse_moxfield_username(username)
        _, _, body = await request_json(
            self._http,
            "GET",
            f"{MOXFIELD_BASE}/v2/decks/search-sfw",
            source="moxfield",
            rate_limiter=self._limiter,
            params={
                "includePinned": "true",
                "showIllegal": "true",
                "authorUserNames": clean_user,
                "pageNumber": 1,
                "pageSize": 1,
                "sortType": "updated",
                "sortDirection": "descending",
                "board": "mainboard",
            },
        )
        if not isinstance(body, dict):
            return None
        tr = body.get("totalResults")
        if isinstance(tr, int) and tr < _SATURATED_TOTAL_THRESHOLD:
            return tr
        return None

    async def list_decks(
        self,
        *,
        username: str,
        fmt: str | None = None,
        name_contains: str | None = None,
        limit: int = 25,
        cursor: str | None = None,
    ) -> ListDecksOutput:
        """List public decks for a Moxfield user via GET /v2/decks/search-sfw."""
        clean_user = parse_moxfield_username(username)
        norm_fmt = normalize_format(fmt)
        needle = name_contains.strip().lower() if name_contains and name_contains.strip() else None

        all_raw_decks: dict[str, dict[str, Any]] = {}
        pinned_ids: set[str] = set()
        warnings: list[str] = []
        saturated = False
        page = 1
        total_pages = 1
        max_pages = 25

        while page <= total_pages and page <= max_pages:
            params: dict[str, Any] = {
                "includePinned": "true",
                "showIllegal": "true",
                "authorUserNames": clean_user,
                "pageNumber": page,
                "pageSize": 100,
                "sortType": "updated",
                "sortDirection": "descending",
                "board": "mainboard",
            }
            _, _, body = await request_json(
                self._http,
                "GET",
                f"{MOXFIELD_BASE}/v2/decks/search-sfw",
                source="moxfield",
                rate_limiter=self._limiter,
                params=params,
            )
            if not isinstance(body, dict):
                raise UpstreamError("Moxfield deck search returned unexpected payload.")

            if page == 1:
                total_pages = int(body.get("totalPages") or 1)
                reported_total = body.get("totalResults")
                if isinstance(reported_total, int) and reported_total >= _SATURATED_TOTAL_THRESHOLD:
                    saturated = True
                    warnings.append(
                        f"Moxfield reported saturated totalResults ({reported_total}); exact total unknown."
                    )

            # Verified in Spike 4: `pinned` duplicates entries in `data` -> deduplicate by publicId!
            for p_entry in body.get("pinned") or []:
                if isinstance(p_entry, dict) and p_entry.get("publicId"):
                    pid = str(p_entry["publicId"])
                    pinned_ids.add(pid)
                    all_raw_decks.setdefault(pid, p_entry)

            for d_entry in body.get("data") or []:
                if isinstance(d_entry, dict) and d_entry.get("publicId"):
                    pid = str(d_entry["publicId"])
                    all_raw_decks[pid] = d_entry

            if page >= total_pages:
                break
            page += 1

        summaries: list[DeckSummary] = []
        for pid, d in all_raw_decks.items():
            d_fmt = str(d.get("format") or "")
            d_name = str(d.get("name") or "")
            if norm_fmt and normalize_format(d_fmt) != norm_fmt:
                continue
            if needle and needle not in d_name.lower():
                continue

            cmd_refs = _extract_summary_commanders(d.get("commanders"))
            author = _extract_deck_author(d, fallback=clean_user)
            public_url = str(d.get("publicUrl") or f"https://moxfield.com/decks/{pid}")
            updated_at = str(d["lastUpdatedAtUtc"]) if d.get("lastUpdatedAtUtc") else None

            summaries.append(
                DeckSummary(
                    deck_id=pid,
                    name=d_name,
                    format=d_fmt,
                    author=author,
                    url=public_url,
                    updated_at=updated_at,
                    commanders=cmd_refs,
                    pinned=pid in pinned_ids,
                )
            )

        # Deterministic sort: most recently updated first, tie-break by deck_id
        summaries.sort(key=lambda s: (s.updated_at or "", s.deck_id), reverse=True)

        page_items, next_cursor, resolved_total = paginate_list(
            summaries,
            tool_name="list_decks",
            fingerprint_params={"username": clean_user, "format": norm_fmt, "name_contains": needle},
            limit=limit,
            cursor=cursor,
            total_count=None if saturated else len(summaries),
        )

        return ListDecksOutput(
            items=page_items,
            next_cursor=next_cursor,
            total_count=resolved_total,
            provenance=Provenance(
                source="moxfield",
                retrieved_at=utc_now_iso(),
                source_updated_at=None,
                stale=False,
                warnings=warnings,
            ),
        )

    async def get_deck(self, *, deck_id_or_url: str, scryfall: ScryfallClient) -> GetDeckOutput:
        """Retrieve a public deck by publicId or URL via GET /v3/decks/all/{publicId}."""
        public_id = parse_moxfield_deck_id(deck_id_or_url)
        status, _, body = await request_json(
            self._http,
            "GET",
            f"{MOXFIELD_BASE}/v3/decks/all/{public_id}",
            source="moxfield",
            rate_limiter=self._limiter,
            allow_statuses={403, 404},
        )
        if status in (403, 404):
            raise UpstreamError(
                f"Moxfield deck {public_id!r} was not found or is private/inaccessible (HTTP {status})."
            )
        if not isinstance(body, dict):
            raise UpstreamError("Moxfield deck endpoint returned unexpected payload.")

        raw_boards = body.get("boards") if isinstance(body.get("boards"), dict) else {}

        # Collect all playable printing_ids to batch-enrich oracle_id via Scryfall
        printing_ids: list[str] = []
        raw_board_entries: dict[str, list[dict[str, Any]]] = {}

        for board_name, board_obj in raw_boards.items():
            if board_name in _IGNORED_BOARDS or not isinstance(board_obj, dict):
                continue
            cards_map = board_obj.get("cards")
            if not isinstance(cards_map, dict) or not cards_map:
                continue
            entries: list[dict[str, Any]] = []
            for entry in cards_map.values():
                if not isinstance(entry, dict):
                    continue
                card_obj = entry.get("card") if isinstance(entry.get("card"), dict) else {}
                if card_obj.get("isToken"):
                    continue
                sid = card_obj.get("scryfall_id")
                if isinstance(sid, str) and sid:
                    printing_ids.append(sid)
                entries.append(entry)
            if entries:
                raw_board_entries[str(board_name)] = entries

        # Enrich oracle_ids via Scryfall (chunked at 75; cached in ScryfallClient)
        missing_sids = [
            {"id": sid}
            for sid in dict.fromkeys(printing_ids)
            if scryfall.get_cached_raw_by_printing(sid) is None
        ]
        if missing_sids:
            await scryfall.fetch_collection_by_identifiers(missing_sids)

        boards: dict[str, list[DeckEntry]] = {}
        for board_name, entries in raw_board_entries.items():
            board_list: list[DeckEntry] = []
            for entry in entries:
                card_obj = entry.get("card") if isinstance(entry.get("card"), dict) else {}
                sid = str(card_obj["scryfall_id"]) if card_obj.get("scryfall_id") else None
                sf_raw = scryfall.get_cached_raw_by_printing(sid) if sid else None
                oracle_id: str | None = None
                if sf_raw is not None:
                    oid = sf_raw.get("oracle_id")
                    if not oid and isinstance(sf_raw.get("card_faces"), list) and sf_raw["card_faces"]:
                        oid = sf_raw["card_faces"][0].get("oracle_id")
                    oracle_id = str(oid) if oid else None

                finish = str(entry["finish"]) if entry.get("finish") else None
                board_list.append(
                    DeckEntry(
                        oracle_id=oracle_id,
                        name=str(card_obj.get("name") or ""),
                        quantity=int(entry.get("quantity") or 1),
                        printing_id=sid,
                        set_code=str(card_obj["set"]) if card_obj.get("set") else None,
                        collector_number=str(card_obj["cn"]) if card_obj.get("cn") else None,
                        finish=finish,
                    )
                )
            board_list.sort(key=lambda e: (e.name.lower(), e.printing_id or ""))
            boards[board_name] = board_list

        color_id = body.get("colorIdentity")
        bracket = body.get("bracket") if isinstance(body.get("bracket"), int) else (
            body.get("autoBracket") if isinstance(body.get("autoBracket"), int) else None
        )
        author = _extract_deck_author(body, fallback="unknown")
        public_url = str(body.get("publicUrl") or f"https://moxfield.com/decks/{public_id}")

        return GetDeckOutput(
            deck_id=public_id,
            name=str(body.get("name") or ""),
            format=str(body.get("format") or ""),
            author=author,
            url=public_url,
            updated_at=str(body["lastUpdatedAtUtc"]) if body.get("lastUpdatedAtUtc") else None,
            color_identity=[str(c) for c in color_id] if isinstance(color_id, list) else None,
            bracket=bracket,
            boards=boards,
            provenance=Provenance(
                source="moxfield+scryfall" if printing_ids else "moxfield",
                retrieved_at=utc_now_iso(),
                source_updated_at=str(body["lastUpdatedAtUtc"]) if body.get("lastUpdatedAtUtc") else None,
                stale=False,
                warnings=[],
            ),
        )

    async def fetch_full_collection(self, collection_id: str) -> FullCollectionFetch:
        """Sequentially traverse all pages of a public Moxfield collection with completeness checks."""
        t0 = time.monotonic()
        records: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        duplicate_ids: list[str] = []
        warnings: list[str] = []

        username: str | None = None
        expected_records: int | None = None
        expected_physical: int | None = None
        total_pages = 1
        page = 1
        drift_detected = False

        while page <= total_pages:
            status, _, body = await request_json(
                self._http,
                "GET",
                f"{MOXFIELD_BASE}/v1/collections/search/{collection_id}",
                source="moxfield",
                rate_limiter=self._limiter,
                params={
                    "sortType": "cardName",
                    "sortDirection": "ascending",
                    "pageNumber": page,
                    "pageSize": 100,
                    "pricingProvider": "cardkingdom",
                },
                allow_statuses={403, 404},
            )
            if status in (403, 404):
                raise UpstreamError(
                    f"Moxfield collection {collection_id!r} is not publicly accessible (HTTP {status})."
                )
            if not isinstance(body, dict):
                raise UpstreamError("Moxfield collection page returned unexpected payload.")

            if page == 1:
                user_obj = body.get("user") if isinstance(body.get("user"), dict) else {}
                username = str(user_obj["userName"]) if user_obj.get("userName") else None
                expected_records = int(body.get("totalResults") or 0)
                expected_physical = int(body.get("totalOverall") or 0)
                total_pages = max(1, int(body.get("totalPages") or 1))
            else:
                cur_records = int(body.get("totalResults") or 0)
                cur_physical = int(body.get("totalOverall") or 0)
                if cur_records != expected_records or cur_physical != expected_physical:
                    drift_detected = True

            for rec in body.get("data") or []:
                if not isinstance(rec, dict):
                    continue
                rid = str(rec.get("id") or "")
                if rid and rid in seen_ids:
                    duplicate_ids.append(rid)
                    continue
                if rid:
                    seen_ids.add(rid)
                records.append(rec)

            page += 1

        observed_records = len(records)
        observed_physical = sum(int(r.get("quantity") or 0) for r in records)

        complete = True
        if drift_detected:
            complete = False
            warnings.append("Moxfield collection totals changed mid-fetch; snapshot may be incomplete.")
        if duplicate_ids:
            complete = False
            warnings.append(f"Detected {len(duplicate_ids)} duplicate Moxfield record ID(s) during pagination.")
        if expected_records is not None and observed_records != expected_records:
            complete = False
            warnings.append(
                f"Expected {expected_records} collection records from Moxfield but retrieved {observed_records}."
            )
        if expected_physical is not None and observed_physical != expected_physical:
            complete = False
            warnings.append(
                f"Expected {expected_physical} total physical copies from Moxfield but summed {observed_physical}."
            )

        return FullCollectionFetch(
            collection_id=collection_id,
            username=username,
            records=records,
            complete=complete,
            record_count=observed_records,
            physical_count=observed_physical,
            warnings=warnings,
            elapsed_seconds=round(time.monotonic() - t0, 2),
        )


def _extract_deck_author(deck_obj: dict[str, Any], *, fallback: str) -> str:
    created_by = deck_obj.get("createdByUser")
    if isinstance(created_by, dict) and created_by.get("userName"):
        return str(created_by["userName"])
    authors = deck_obj.get("authors")
    if isinstance(authors, list) and authors:
        first = authors[0]
        if isinstance(first, dict) and first.get("userName"):
            return str(first["userName"])
    return fallback


def _extract_summary_commanders(raw_commanders: Any) -> list[CardRef] | None:
    if not raw_commanders:
        return None
    refs: list[CardRef] = []
    items = raw_commanders.values() if isinstance(raw_commanders, dict) else (
        raw_commanders if isinstance(raw_commanders, list) else []
    )
    for item in items:
        if not isinstance(item, dict):
            continue
        card_obj = item.get("card") if isinstance(item.get("card"), dict) else item
        sid = card_obj.get("scryfall_id")
        name = card_obj.get("name")
        if isinstance(sid, str) and sid:
            refs.append(CardRef(printing_id=sid))
        elif isinstance(name, str) and name:
            refs.append(CardRef(name=name))
    return refs or None
