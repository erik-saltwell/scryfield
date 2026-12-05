"""Fail-closed local cache and oracle_id index for the player's Moxfield collection."""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from scryfield.clients.moxfield import MoxfieldClient
from scryfield.clients.scryfall import ScryfallClient, to_card_summary
from scryfield.clients.tags import _read_json_safe, _write_json_atomic
from scryfield.errors import UpstreamError
from scryfield.models import (
    CardFaceSummary,
    CardRef,
    CardSummary,
    CheckOwnershipOutput,
    CollectionItem,
    OwnedPrinting,
    OwnershipBatchItem,
    OwnershipValue,
    Provenance,
    RefreshCollectionOutput,
    SearchCollectionOutput,
    SnapshotMeta,
    utc_now_iso,
)
from scryfield.pagination import paginate_list


@dataclass
class IndexedHolding:
    oracle_id: str
    card: CardSummary
    printings: list[OwnedPrinting]

    def quantity(self, *, include_proxies: bool) -> int:
        return sum(p.quantity for p in self.printings if include_proxies or not p.is_proxy)

    def has_proxy(self) -> bool:
        return any(p.is_proxy and p.quantity > 0 for p in self.printings)


@dataclass
class CollectionSnapshot:
    collection_id: str
    snapshot_id: str
    retrieved_at: str
    fetched_epoch: float
    complete: bool
    record_count: int
    physical_count: int
    warnings: list[str]
    holdings_by_oracle: dict[str, IndexedHolding]

    def to_meta(self, *, ttl_seconds: int) -> SnapshotMeta:
        is_stale = (time.time() - self.fetched_epoch) >= ttl_seconds if ttl_seconds > 0 else False
        return SnapshotMeta(
            snapshot_id=self.snapshot_id,
            retrieved_at=self.retrieved_at,
            complete=self.complete,
            stale=is_stale,
            record_count=self.record_count,
            physical_count=self.physical_count,
        )

    def to_disk_dict(self) -> dict[str, Any]:
        return {
            "collection_id": self.collection_id,
            "snapshot_id": self.snapshot_id,
            "retrieved_at": self.retrieved_at,
            "fetched_epoch": self.fetched_epoch,
            "complete": self.complete,
            "record_count": self.record_count,
            "physical_count": self.physical_count,
            "warnings": self.warnings,
            "holdings": [
                {
                    "oracle_id": h.oracle_id,
                    "card": h.card.model_dump(),
                    "printings": [p.model_dump() for p in h.printings],
                }
                for h in self.holdings_by_oracle.values()
            ],
        }

    @classmethod
    def from_disk_dict(cls, data: dict[str, Any]) -> CollectionSnapshot:
        holdings: dict[str, IndexedHolding] = {}
        for item in data.get("holdings") or []:
            if not isinstance(item, dict):
                continue
            card = CardSummary.model_validate(item["card"])
            printings = [OwnedPrinting.model_validate(p) for p in item.get("printings") or []]
            holdings[card.oracle_id] = IndexedHolding(
                oracle_id=card.oracle_id,
                card=card,
                printings=printings,
            )
        return cls(
            collection_id=str(data["collection_id"]),
            snapshot_id=str(data["snapshot_id"]),
            retrieved_at=str(data["retrieved_at"]),
            fetched_epoch=float(data.get("fetched_epoch") or _parse_iso_epoch(str(data["retrieved_at"]))),
            complete=bool(data.get("complete")),
            record_count=int(data.get("record_count") or 0),
            physical_count=int(data.get("physical_count") or 0),
            warnings=[str(w) for w in data.get("warnings") or []],
            holdings_by_oracle=holdings,
        )


def _parse_iso_epoch(iso_str: str) -> float:
    try:
        dt = datetime.fromisoformat(iso_str)
        return dt.timestamp()
    except ValueError:
        return 0.0


def _moxfield_card_fallback_summary(card_obj: dict[str, Any], *, oracle_id: str) -> CardSummary:
    raw_faces = card_obj.get("card_faces")
    faces: list[CardFaceSummary] | None = None
    if isinstance(raw_faces, list) and raw_faces:
        faces = [
            CardFaceSummary(
                name=str(f.get("name") or ""),
                mana_cost=f.get("mana_cost") if f.get("mana_cost") not in (None, "") else None,
                type_line=str(f.get("type_line") or ""),
            )
            for f in raw_faces
            if isinstance(f, dict)
        ] or None
    mc = card_obj.get("mana_cost")
    return CardSummary(
        oracle_id=oracle_id,
        name=str(card_obj.get("name") or ""),
        mana_cost=mc if mc not in (None, "") else None,
        type_line=str(card_obj.get("type_line") or ""),
        mana_value=float(card_obj.get("cmc") or 0.0),
        color_identity=[str(c) for c in card_obj.get("color_identity") or []],
        faces=faces,
    )


class CollectionStore:
    """Manages cached Moxfield collection snapshots with fail-closed publication."""

    def __init__(self, cache_dir: Path) -> None:
        self._cache_dir = cache_dir
        self._lock = asyncio.Lock()
        self._memory: dict[str, CollectionSnapshot] = {}

    def _snapshot_path(self, collection_id: str) -> Path:
        return self._cache_dir / f"collection_{collection_id}.json"

    def peek_snapshot_meta(self, collection_id: str | None, *, ttl_seconds: int) -> SnapshotMeta | None:
        """Read-only peek at cached snapshot metadata without network calls."""
        if not collection_id:
            return None
        snap = self._get_cached_snapshot(collection_id)
        return snap.to_meta(ttl_seconds=ttl_seconds) if snap else None

    def invalidate(self, collection_id: str | None) -> None:
        if not collection_id:
            return
        self._memory.pop(collection_id, None)
        path = self._snapshot_path(collection_id)
        if path.exists():
            try:
                path.unlink()
            except OSError:
                pass

    def _get_cached_snapshot(self, collection_id: str) -> CollectionSnapshot | None:
        if collection_id in self._memory:
            return self._memory[collection_id]
        raw = _read_json_safe(self._snapshot_path(collection_id))
        if not raw:
            return None
        try:
            snap = CollectionSnapshot.from_disk_dict(raw)
            self._memory[collection_id] = snap
            return snap
        except (KeyError, TypeError, ValueError):
            return None

    async def get_or_fetch(
        self,
        *,
        collection_id: str,
        ttl_seconds: int,
        moxfield: MoxfieldClient,
        scryfall: ScryfallClient,
        refresh: bool = False,
    ) -> tuple[CollectionSnapshot, list[str]]:
        """Return a fresh complete snapshot, refreshing if missing, stale, or requested."""
        existing = self._get_cached_snapshot(collection_id)
        if existing is not None and existing.complete and not refresh:
            meta = existing.to_meta(ttl_seconds=ttl_seconds)
            if not meta.stale:
                return existing, list(existing.warnings)

        async with self._lock:
            existing = self._get_cached_snapshot(collection_id)
            if existing is not None and existing.complete and not refresh:
                meta = existing.to_meta(ttl_seconds=ttl_seconds)
                if not meta.stale:
                    return existing, list(existing.warnings)

            try:
                new_snap, _ = await self._build_snapshot(
                    collection_id=collection_id,
                    moxfield=moxfield,
                    scryfall=scryfall,
                )
            except Exception as exc:
                if existing is not None and existing.complete and not refresh:
                    warns = list(existing.warnings)
                    warns.append(f"Refresh failed ({exc}); serving stale cached snapshot.")
                    return existing, warns
                raise

            if new_snap.complete:
                self._memory[collection_id] = new_snap
                _write_json_atomic(self._snapshot_path(collection_id), new_snap.to_disk_dict())
                return new_snap, list(new_snap.warnings)

            # Fail-closed: do NOT overwrite a prior complete snapshot with an incomplete fetch
            if existing is not None and existing.complete and not refresh:
                warns = list(existing.warnings) + list(new_snap.warnings)
                warns.append("Retained previous complete snapshot because refresh did not reconcile cleanly.")
                return existing, warns

            return new_snap, list(new_snap.warnings)

    async def refresh_now(
        self,
        *,
        collection_id: str,
        ttl_seconds: int,
        moxfield: MoxfieldClient,
        scryfall: ScryfallClient,
    ) -> RefreshCollectionOutput:
        """Force a full collection refresh; fail closed if incomplete."""
        async with self._lock:
            prev = self._get_cached_snapshot(collection_id)
            prev_id = prev.snapshot_id if prev else None
            new_snap, elapsed = await self._build_snapshot(
                collection_id=collection_id,
                moxfield=moxfield,
                scryfall=scryfall,
            )
            if not new_snap.complete:
                raise UpstreamError(
                    "Collection refresh did not reconcile cleanly; retained previous cached snapshot. "
                    f"Details: {'; '.join(new_snap.warnings)}"
                )
            self._memory[collection_id] = new_snap
            _write_json_atomic(self._snapshot_path(collection_id), new_snap.to_disk_dict())
            meta = new_snap.to_meta(ttl_seconds=ttl_seconds)
            return RefreshCollectionOutput(
                snapshot=meta,
                previous_snapshot_id=prev_id,
                elapsed_seconds=elapsed,
                provenance=Provenance(
                    source="moxfield+scryfall",
                    retrieved_at=new_snap.retrieved_at,
                    source_updated_at=None,
                    stale=False,
                    warnings=list(new_snap.warnings),
                ),
            )

    async def _build_snapshot(
        self,
        *,
        collection_id: str,
        moxfield: MoxfieldClient,
        scryfall: ScryfallClient,
    ) -> tuple[CollectionSnapshot, float]:
        fetch = await moxfield.fetch_full_collection(collection_id)

        # Normalize cross-printing identity via scryfall_id -> oracle_id (Spike 4 decision)
        sids: list[str] = []
        for rec in fetch.records:
            card_obj = rec.get("card") if isinstance(rec.get("card"), dict) else {}
            sid = card_obj.get("scryfall_id")
            if isinstance(sid, str) and sid:
                sids.append(sid)

        missing_sids = [
            {"id": sid}
            for sid in dict.fromkeys(sids)
            if scryfall.get_cached_raw_by_printing(sid) is None
        ]
        if missing_sids:
            await scryfall.fetch_collection_by_identifiers(missing_sids)

        holdings: dict[str, IndexedHolding] = {}
        unresolved_count = 0
        warnings = list(fetch.warnings)

        for rec in fetch.records:
            card_obj = rec.get("card") if isinstance(rec.get("card"), dict) else {}
            sid = str(card_obj.get("scryfall_id") or "")
            qty = int(rec.get("quantity") or 0)
            if qty <= 0:
                continue
            finish = str(rec["finish"]) if rec.get("finish") else None
            is_proxy = bool(rec.get("isProxy"))

            sf_raw = scryfall.get_cached_raw_by_printing(sid) if sid else None
            if sf_raw is not None:
                summary = to_card_summary(sf_raw)
                oid = summary.oracle_id
            else:
                unresolved_count += 1
                # Fallback key if Scryfall didn't have this printing UUID
                fallback_id = str(card_obj.get("uniqueCardId") or sid or card_obj.get("name") or "")
                oid = f"moxfield:{fallback_id}"
                summary = _moxfield_card_fallback_summary(card_obj, oracle_id=oid)

            printing = OwnedPrinting(
                printing_id=sid or oid,
                quantity=qty,
                finish=finish,
                is_proxy=is_proxy,
            )
            if oid not in holdings:
                holdings[oid] = IndexedHolding(oracle_id=oid, card=summary, printings=[printing])
            else:
                holdings[oid].printings.append(printing)

        if unresolved_count > 0:
            warnings.append(
                f"{unresolved_count} Moxfield record(s) could not be mapped to a Scryfall oracle_id."
            )

        now_iso = utc_now_iso()
        snap = CollectionSnapshot(
            collection_id=collection_id,
            snapshot_id=f"snap_{uuid.uuid4().hex[:12]}",
            retrieved_at=now_iso,
            fetched_epoch=time.time(),
            complete=fetch.complete,
            record_count=fetch.record_count,
            physical_count=fetch.physical_count,
            warnings=warnings,
            holdings_by_oracle=holdings,
        )
        return snap, fetch.elapsed_seconds

    async def search_collection(
        self,
        *,
        collection_id: str,
        ttl_seconds: int,
        include_proxies: bool,
        moxfield: MoxfieldClient,
        scryfall: ScryfallClient,
        query: str | None = None,
        name_contains: str | None = None,
        limit: int = 25,
        cursor: str | None = None,
        refresh: bool = False,
    ) -> SearchCollectionOutput:
        snap, warnings = await self.get_or_fetch(
            collection_id=collection_id,
            ttl_seconds=ttl_seconds,
            moxfield=moxfield,
            scryfall=scryfall,
            refresh=refresh,
        )
        meta = snap.to_meta(ttl_seconds=ttl_seconds)

        allowed_oids: set[str] | None = None
        source = "moxfield"
        clean_query = query.strip() if query and query.strip() else None
        if clean_query:
            allowed_oids, sf_warns = await scryfall.collect_query_oracle_ids(clean_query)
            warnings.extend(sf_warns)
            source = "moxfield+scryfall"

        needle = name_contains.strip().lower() if name_contains and name_contains.strip() else None

        matched: list[CollectionItem] = []
        for holding in snap.holdings_by_oracle.values():
            qty = holding.quantity(include_proxies=include_proxies)
            if qty <= 0:
                continue
            if allowed_oids is not None and holding.oracle_id not in allowed_oids:
                continue
            if needle and needle not in holding.card.name.lower():
                continue
            matched.append(
                CollectionItem(
                    card=holding.card,
                    quantity_owned=qty,
                    has_proxy=holding.has_proxy(),
                )
            )

        matched.sort(key=lambda item: (item.card.name.lower(), item.card.oracle_id))

        page_items, next_cursor, total_count = paginate_list(
            matched,
            tool_name="search_collection",
            fingerprint_params={
                "snapshot_id": snap.snapshot_id,
                "query": clean_query,
                "name_contains": needle,
                "include_proxies": include_proxies,
            },
            limit=limit,
            cursor=cursor,
        )

        return SearchCollectionOutput(
            items=page_items,
            next_cursor=next_cursor,
            total_count=total_count,
            snapshot=meta,
            provenance=Provenance(
                source=source,
                retrieved_at=utc_now_iso(),
                source_updated_at=snap.retrieved_at,
                stale=meta.stale,
                warnings=warnings,
            ),
        )

    async def check_ownership(
        self,
        *,
        collection_id: str,
        ttl_seconds: int,
        include_proxies: bool,
        moxfield: MoxfieldClient,
        scryfall: ScryfallClient,
        cards: list[CardRef],
        refresh: bool = False,
        include_printings: bool = False,
    ) -> CheckOwnershipOutput:
        snap, warnings = await self.get_or_fetch(
            collection_id=collection_id,
            ttl_seconds=ttl_seconds,
            moxfield=moxfield,
            scryfall=scryfall,
            refresh=refresh,
        )
        meta = snap.to_meta(ttl_seconds=ttl_seconds)

        resolved = await scryfall.resolve_card_refs(cards, include_candidates_on_miss=True)
        items: list[OwnershipBatchItem] = []

        for ref, raw, msg, cands in resolved:
            if raw is None:
                items.append(
                    OwnershipBatchItem(
                        request=ref,
                        status="not_found",
                        value=None,
                        message=msg,
                        candidates=cands,
                    )
                )
                continue

            oid = str(raw.get("oracle_id") or "")
            if not oid and isinstance(raw.get("card_faces"), list) and raw["card_faces"]:
                oid = str(raw["card_faces"][0].get("oracle_id") or "")
            name = str(raw.get("name") or "")

            holding = snap.holdings_by_oracle.get(oid)
            if holding is not None:
                qty = holding.quantity(include_proxies=include_proxies)
                has_proxy = holding.has_proxy()
                printings = list(holding.printings) if include_printings else None
                if qty > 0:
                    # Positive evidence establishes ownership even in an incomplete snapshot,
                    # but quantity remains unknown unless snapshot is complete!
                    items.append(
                        OwnershipBatchItem(
                            request=ref,
                            status="ok",
                            value=OwnershipValue(
                                oracle_id=oid,
                                name=name,
                                ownership="owned",
                                quantity_owned=qty if snap.complete else None,
                                has_proxy=has_proxy,
                                printings=printings,
                            ),
                            message=None,
                            candidates=None,
                        )
                    )
                else:
                    # Only proxy copies exist while include_proxies=False
                    items.append(
                        OwnershipBatchItem(
                            request=ref,
                            status="ok",
                            value=OwnershipValue(
                                oracle_id=oid,
                                name=name,
                                ownership="not_owned" if snap.complete else "unknown",
                                quantity_owned=0 if snap.complete else None,
                                has_proxy=has_proxy,
                                printings=printings,
                            ),
                            message=None,
                            candidates=None,
                        )
                    )
            else:
                # Fail-closed: absence in an incomplete snapshot NEVER establishes non-ownership!
                items.append(
                    OwnershipBatchItem(
                        request=ref,
                        status="ok",
                        value=OwnershipValue(
                            oracle_id=oid,
                            name=name,
                            ownership="not_owned" if snap.complete else "unknown",
                            quantity_owned=0 if snap.complete else None,
                            has_proxy=False if snap.complete else None,
                            printings=[] if include_printings else None,
                        ),
                        message=None,
                        candidates=None,
                    )
                )

        return CheckOwnershipOutput(
            items=items,
            snapshot=meta,
            provenance=Provenance(
                source="moxfield+scryfall",
                retrieved_at=utc_now_iso(),
                source_updated_at=snap.retrieved_at,
                stale=meta.stale,
                warnings=warnings,
            ),
        )
