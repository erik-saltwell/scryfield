"""Card Kingdom retail pricing adapter (GET api/v2/pricelist with local gzip cache)."""

from __future__ import annotations

import asyncio
import gzip
import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import httpx

from scryfield.clients.http import RateLimiter
from scryfield.clients.scryfall import ScryfallClient
from scryfield.clients.tags import _read_json_safe, _write_bytes_atomic, _write_json_atomic
from scryfield.errors import UpstreamError, ValidationError
from scryfield.models import CardPriceBatchItem, CardPriceValue, CardRef, PriceQuote

CARD_KINGDOM_PRICELIST_URL = "https://api.cardkingdom.com/api/v2/pricelist"
PRICING_CACHE_TTL_SECONDS = 6 * 3600  # 6 hours


@dataclass(frozen=True)
class CKEntry:
    scryfall_id: str | None
    name: str
    is_foil: bool
    price_retail: float
    qty_retail: int
    url: str | None


def _parse_ck_price(raw_val: Any) -> float | None:
    if raw_val is None or raw_val == "":
        return None
    try:
        val = float(raw_val)
        return val if val > 0 else None
    except (ValueError, TypeError):
        return None


def _parse_ck_foil(raw_val: Any) -> bool:
    if isinstance(raw_val, bool):
        return raw_val
    return str(raw_val).strip().lower() == "true"


def _normalize_ck_timestamp(created_at: Any) -> str | None:
    if not isinstance(created_at, str) or not created_at.strip():
        return None
    text = created_at.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            dt = datetime.strptime(text, fmt).replace(tzinfo=UTC)
            return dt.isoformat().replace("+00:00", "Z")
        except ValueError:
            continue
    return text


class CardKingdomPricingStore:
    """Caches Card Kingdom's public retail pricelist (~9.4 MB gzipped) and serves fast batch quotes."""

    def __init__(self, http_client: httpx.AsyncClient, cache_dir: Path) -> None:
        self._http = http_client
        self._cache_dir = cache_dir
        self._limiter = RateLimiter(0.5)
        self._lock = asyncio.Lock()

        self._loaded = False
        self._loaded_at: float = 0.0
        self._price_as_of: str | None = None
        self._stale = False
        self._by_scryfall_id: dict[str, list[CKEntry]] = {}
        self._by_name_lower: dict[str, list[CKEntry]] = {}

    @property
    def source_updated_at(self) -> str | None:
        return self._price_as_of

    @property
    def stale(self) -> bool:
        return self._stale

    def _gz_path(self) -> Path:
        return self._cache_dir / "cardkingdom_pricelist.json.gz"

    def _meta_path(self) -> Path:
        return self._cache_dir / "cardkingdom_pricelist_meta.json"

    async def ensure_loaded(self, *, force_refresh: bool = False) -> None:
        if self._loaded and not force_refresh and (time.time() - self._loaded_at) < PRICING_CACHE_TTL_SECONDS:
            return
        async with self._lock:
            if self._loaded and not force_refresh and (time.time() - self._loaded_at) < PRICING_CACHE_TTL_SECONDS:
                return
            await self._load_or_refresh(force_refresh=force_refresh)

    async def _load_or_refresh(self, *, force_refresh: bool) -> None:
        gz_path = self._gz_path()
        meta_path = self._meta_path()
        disk_meta = _read_json_safe(meta_path)
        disk_fetched_at = float(disk_meta.get("fetched_at") or 0.0) if disk_meta else 0.0
        disk_last_mod = disk_meta.get("last_modified") if disk_meta else None

        if (
            not force_refresh
            and gz_path.exists()
            and disk_fetched_at > 0
            and (time.time() - disk_fetched_at) < PRICING_CACHE_TTL_SECONDS
        ):
            self._parse_gz_file(gz_path, stale=False)
            return

        headers: dict[str, str] = {"Accept": "application/json", "Accept-Encoding": "gzip"}
        if not force_refresh and gz_path.exists() and isinstance(disk_last_mod, str) and disk_last_mod:
            headers["If-Modified-Since"] = disk_last_mod

        try:
            await self._limiter.wait()
            resp = await self._http.get(CARD_KINGDOM_PRICELIST_URL, headers=headers)
            if resp.status_code == 304 and gz_path.exists():
                _write_json_atomic(
                    meta_path,
                    {"fetched_at": time.time(), "last_modified": disk_last_mod},
                )
                self._parse_gz_file(gz_path, stale=False)
                return

            if resp.status_code >= 400:
                raise UpstreamError(f"Card Kingdom pricelist returned HTTP {resp.status_code}.")

            # Quirk verified in spike: CK serves valid JSON with Content-Type: text/html
            try:
                payload = resp.json()
            except ValueError as exc:
                raise UpstreamError("Card Kingdom pricelist returned non-JSON payload.") from exc

            if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
                raise UpstreamError("Card Kingdom pricelist JSON missing expected 'data' list.")

            compressed = gzip.compress(resp.content, compresslevel=1)
            self._cache_dir.mkdir(parents=True, exist_ok=True)
            _write_bytes_atomic(gz_path, compressed)
            _write_json_atomic(
                meta_path,
                {
                    "fetched_at": time.time(),
                    "last_modified": resp.headers.get("Last-Modified"),
                },
            )
            self._index_payload(payload, stale=False)
        except Exception:
            if gz_path.exists():
                self._parse_gz_file(gz_path, stale=True)
                return
            raise

    def _parse_gz_file(self, gz_path: Path, *, stale: bool) -> None:
        with gzip.open(gz_path, "rt", encoding="utf-8") as fh:
            payload = json.load(fh)
        self._index_payload(payload, stale=stale)

    def _index_payload(self, payload: dict[str, Any], *, stale: bool) -> None:
        meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
        base_url = str(meta.get("base_url") or "https://www.cardkingdom.com/")
        if not base_url.endswith("/"):
            base_url += "/"
        price_as_of = _normalize_ck_timestamp(meta.get("created_at"))

        by_sid: dict[str, list[CKEntry]] = {}
        by_name: dict[str, list[CKEntry]] = {}

        for row in payload.get("data") or []:
            if not isinstance(row, dict):
                continue
            # Strictly use price_retail; never price_buy
            price = _parse_ck_price(row.get("price_retail"))
            if price is None:
                continue
            name = str(row.get("name") or "").strip()
            if not name:
                continue
            sid_raw = row.get("scryfall_id")
            sid = str(sid_raw).strip() if isinstance(sid_raw, str) and sid_raw.strip() else None
            rel_url = row.get("url")
            full_url = f"{base_url}{str(rel_url).lstrip('/')}" if isinstance(rel_url, str) and rel_url.strip() else None
            try:
                qty = max(0, int(row.get("qty_retail") or 0))
            except (ValueError, TypeError):
                qty = 0

            entry = CKEntry(
                scryfall_id=sid,
                name=name,
                is_foil=_parse_ck_foil(row.get("is_foil")),
                price_retail=price,
                qty_retail=qty,
                url=full_url,
            )
            if sid:
                by_sid.setdefault(sid, []).append(entry)
            by_name.setdefault(name.lower(), []).append(entry)

        self._by_scryfall_id = by_sid
        self._by_name_lower = by_name
        self._price_as_of = price_as_of
        self._stale = stale
        self._loaded = True
        self._loaded_at = time.time()

    def _select_entry(
        self,
        entries: list[CKEntry],
        *,
        finish: Literal["nonfoil", "foil", "any"],
    ) -> CKEntry | None:
        if finish == "nonfoil":
            eligible = [e for e in entries if not e.is_foil]
        elif finish == "foil":
            eligible = [e for e in entries if e.is_foil]
        else:
            eligible = list(entries)

        if not eligible:
            return None

        # Locked product decision: prefer lowest in-stock printing first,
        # falling back to lowest out-of-stock listing only when none are in stock.
        in_stock = [e for e in eligible if e.qty_retail > 0]
        pool = in_stock if in_stock else eligible
        return min(pool, key=lambda e: e.price_retail)

    def _entry_to_quote(self, entry: CKEntry) -> PriceQuote:
        return PriceQuote(
            amount=entry.price_retail,
            currency="USD",
            vendor="cardkingdom",
            printing_id=entry.scryfall_id,
            finish="foil" if entry.is_foil else "nonfoil",
            url=entry.url,
            availability="in_stock" if entry.qty_retail > 0 else "out_of_stock",
            price_as_of=self._price_as_of,
        )

    async def get_prices_batch(
        self,
        *,
        refs: list[CardRef],
        scryfall: ScryfallClient,
        vendor: str = "cardkingdom",
        finish: Literal["nonfoil", "foil", "any"] = "nonfoil",
        selection: Literal["lowest_listed", "exact_printing"] = "lowest_listed",
    ) -> list[CardPriceBatchItem]:
        vendor_norm = vendor.strip().lower()
        if vendor_norm != "cardkingdom":
            raise ValidationError(
                f"Unsupported pricing vendor {vendor!r}. Currently supported vendor: 'cardkingdom'."
            )
        if selection == "exact_printing":
            missing_pid = [i for i, r in enumerate(refs) if not r.printing_id]
            if missing_pid:
                raise ValidationError(
                    "selection='exact_printing' requires every CardRef in 'cards' to specify 'printing_id'."
                )

        await self.ensure_loaded()
        resolved = await scryfall.resolve_card_refs(refs, include_candidates_on_miss=True)

        out: list[CardPriceBatchItem] = []
        for ref, raw, msg, cands in resolved:
            if raw is None:
                out.append(
                    CardPriceBatchItem(
                        request=ref,
                        status="not_found",
                        value=None,
                        message=msg,
                        candidates=cands,
                    )
                )
                continue

            oracle_id = str(raw.get("oracle_id") or "")
            if not oracle_id and isinstance(raw.get("card_faces"), list) and raw["card_faces"]:
                oracle_id = str(raw["card_faces"][0].get("oracle_id") or "")
            card_name = str(raw.get("name") or "")

            # Printing-pinned lookup when caller supplied printing_id (regardless of selection default)
            if ref.printing_id:
                entries = self._by_scryfall_id.get(ref.printing_id, [])
                chosen = self._select_entry(entries, finish=finish)
                if chosen is None:
                    reason = (
                        f"No Card Kingdom retail {finish} listing found for printing_id {ref.printing_id!r}."
                    )
                    out.append(
                        CardPriceBatchItem(
                            request=ref,
                            status="ok",
                            value=CardPriceValue(oracle_id=oracle_id, name=card_name, quote=None, reason=reason),
                            message=None,
                            candidates=None,
                        )
                    )
                else:
                    out.append(
                        CardPriceBatchItem(
                            request=ref,
                            status="ok",
                            value=CardPriceValue(
                                oracle_id=oracle_id,
                                name=card_name,
                                quote=self._entry_to_quote(chosen),
                                reason=None,
                            ),
                            message=None,
                            candidates=None,
                        )
                    )
                continue

            # Logical card lookup across eligible Card Kingdom printings:
            # CK names DFCs by front face (e.g., "Zof Consumption" for "Zof Consumption // Zof Bloodbog")
            candidates_ck = list(self._by_name_lower.get(card_name.lower(), []))
            if not candidates_ck and " // " in card_name:
                front = card_name.split(" // ", 1)[0].strip().lower()
                candidates_ck = list(self._by_name_lower.get(front, []))
            if not candidates_ck and raw.get("id"):
                candidates_ck = list(self._by_scryfall_id.get(str(raw["id"]), []))

            chosen = self._select_entry(candidates_ck, finish=finish)
            if chosen is None:
                reason = f"No Card Kingdom retail {finish} listing found for {card_name!r}."
                out.append(
                    CardPriceBatchItem(
                        request=ref,
                        status="ok",
                        value=CardPriceValue(oracle_id=oracle_id, name=card_name, quote=None, reason=reason),
                        message=None,
                        candidates=None,
                    )
                )
            else:
                out.append(
                    CardPriceBatchItem(
                        request=ref,
                        status="ok",
                        value=CardPriceValue(
                            oracle_id=oracle_id,
                            name=card_name,
                            quote=self._entry_to_quote(chosen),
                            reason=None,
                        ),
                        message=None,
                        candidates=None,
                    )
                )

        return out
