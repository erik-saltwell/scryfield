"""Scryfall Oracle Tags bulk-data cache and search index."""

from __future__ import annotations

import asyncio
import difflib
import gzip
import json
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from scryfield.clients.http import RateLimiter, request_json
from scryfield.errors import UpstreamError, ValidationError
from scryfield.models import CardTagEntry, TagCatalogEntry
from scryfield.pagination import paginate_list

ORACLE_TAGS_BULK_URL = "https://api.scryfall.com/bulk-data/oracle-tags"
TAGS_CACHE_TTL_SECONDS = 86400  # 24 hours


@dataclass(frozen=True)
class OracleTagRecord:
    id: str
    slug: str
    label: str | None
    description: str | None
    aliases: tuple[str, ...]
    parent_ids: tuple[str, ...]
    child_ids: tuple[str, ...]
    direct_count: int
    effective_count: int


class OracleTagsStore:
    """Caches Scryfall's daily oracle_tags bulk file (~6.1 MB gzipped) and indexes it in memory."""

    def __init__(self, http_client: httpx.AsyncClient, cache_dir: Path) -> None:
        self._http = http_client
        self._cache_dir = cache_dir
        self._limiter = RateLimiter(0.15)
        self._lock = asyncio.Lock()

        self._loaded = False
        self._loaded_at: float = 0.0
        self._source_updated_at: str | None = None
        self._stale = False
        self._tags_by_slug: dict[str, OracleTagRecord] = {}
        self._alias_to_slug: dict[str, str] = {}
        self._oracle_to_slugs: dict[str, list[str]] = {}

    @property
    def source_updated_at(self) -> str | None:
        return self._source_updated_at

    @property
    def stale(self) -> bool:
        return self._stale

    def _gz_path(self) -> Path:
        return self._cache_dir / "oracle_tags.jsonl.gz"

    def _meta_path(self) -> Path:
        return self._cache_dir / "oracle_tags_meta.json"

    async def ensure_loaded(self, *, force_refresh: bool = False) -> None:
        if self._loaded and not force_refresh and (time.time() - self._loaded_at) < TAGS_CACHE_TTL_SECONDS:
            return
        async with self._lock:
            if self._loaded and not force_refresh and (time.time() - self._loaded_at) < TAGS_CACHE_TTL_SECONDS:
                return
            await self._load_or_refresh(force_refresh=force_refresh)

    async def _load_or_refresh(self, *, force_refresh: bool) -> None:
        gz_path = self._gz_path()
        meta_path = self._meta_path()
        disk_meta = _read_json_safe(meta_path)
        disk_fetched_at = float(disk_meta.get("fetched_at") or 0.0) if disk_meta else 0.0
        disk_updated_at = disk_meta.get("updated_at") if disk_meta else None

        disk_is_fresh = (
            not force_refresh
            and gz_path.exists()
            and disk_fetched_at > 0
            and (time.time() - disk_fetched_at) < TAGS_CACHE_TTL_SECONDS
        )
        if disk_is_fresh:
            self._parse_gz_file(gz_path, updated_at=disk_updated_at, stale=False)
            return

        # Fetch manifest and download if updated or missing
        try:
            _, _, manifest = await request_json(
                self._http,
                "GET",
                ORACLE_TAGS_BULK_URL,
                source="scryfall",
                rate_limiter=self._limiter,
            )
            if not isinstance(manifest, dict):
                raise UpstreamError("Scryfall /bulk-data/oracle-tags returned unexpected payload.")
            remote_updated = manifest.get("updated_at")
            download_uri = manifest.get("jsonl_download_uri") or manifest.get("download_uri")
            if not download_uri:
                raise UpstreamError("Scryfall oracle_tags manifest missing download URI.")

            if not force_refresh and gz_path.exists() and remote_updated and remote_updated == disk_updated_at:
                _write_json_atomic(meta_path, {"updated_at": remote_updated, "fetched_at": time.time()})
                self._parse_gz_file(gz_path, updated_at=str(remote_updated), stale=False)
                return

            resp = await self._http.get(str(download_uri))
            if resp.status_code >= 400:
                raise UpstreamError(f"Failed downloading Scryfall oracle_tags bulk file: HTTP {resp.status_code}")

            self._cache_dir.mkdir(parents=True, exist_ok=True)
            _write_bytes_atomic(gz_path, resp.content)
            _write_json_atomic(meta_path, {"updated_at": remote_updated, "fetched_at": time.time()})
            self._parse_gz_file(gz_path, updated_at=str(remote_updated) if remote_updated else None, stale=False)
        except Exception:
            # Graceful fallback to stale disk cache if available
            if gz_path.exists():
                self._parse_gz_file(gz_path, updated_at=str(disk_updated_at) if disk_updated_at else None, stale=True)
                return
            raise

    def _parse_gz_file(self, gz_path: Path, *, updated_at: str | None, stale: bool) -> None:
        raw_by_id: dict[str, dict[str, Any]] = {}
        direct_oids_by_id: dict[str, set[str]] = {}
        oracle_to_slugs: dict[str, list[str]] = {}

        with gzip.open(gz_path, "rt", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                obj = json.loads(line)
                if obj.get("type") not in (None, "oracle"):
                    continue
                tid = str(obj.get("id") or "")
                slug = str(obj.get("slug") or "").strip().lower()
                if not tid or not slug:
                    continue
                raw_by_id[tid] = obj
                oids: set[str] = set()
                for tg in obj.get("taggings") or []:
                    oid = tg.get("oracle_id") if isinstance(tg, dict) else tg
                    if isinstance(oid, str) and oid:
                        oids.add(oid)
                        oracle_to_slugs.setdefault(oid, []).append(slug)
                direct_oids_by_id[tid] = oids

        # Compute descendant union counts (memoized with cycle guard) so parent tags reflect live otag: counts
        memo_oids: dict[str, set[str]] = {}

        def effective_oids(tid: str, visiting: set[str]) -> set[str]:
            if tid in memo_oids:
                return memo_oids[tid]
            if tid in visiting:
                return set()
            visiting.add(tid)
            acc = set(direct_oids_by_id.get(tid, ()))
            obj = raw_by_id.get(tid) or {}
            for cid in obj.get("child_ids") or []:
                if cid in raw_by_id:
                    acc.update(effective_oids(str(cid), visiting))
            visiting.remove(tid)
            memo_oids[tid] = acc
            return acc

        tags_by_slug: dict[str, OracleTagRecord] = {}
        alias_to_slug: dict[str, str] = {}

        for tid, obj in raw_by_id.items():
            slug = str(obj["slug"]).strip().lower()
            aliases = tuple(str(a).strip().lower() for a in (obj.get("aliases") or []) if str(a).strip())
            eff = effective_oids(tid, set())
            rec = OracleTagRecord(
                id=tid,
                slug=slug,
                label=str(obj["label"]) if obj.get("label") else None,
                description=str(obj["description"]) if obj.get("description") else None,
                aliases=aliases,
                parent_ids=tuple(str(p) for p in (obj.get("parent_ids") or [])),
                child_ids=tuple(str(c) for c in (obj.get("child_ids") or [])),
                direct_count=len(direct_oids_by_id.get(tid, ())),
                effective_count=len(eff),
            )
            tags_by_slug[slug] = rec
            for alias in aliases:
                alias_to_slug.setdefault(alias, slug)

        for oid, slugs in oracle_to_slugs.items():
            oracle_to_slugs[oid] = sorted(set(slugs))

        self._tags_by_slug = tags_by_slug
        self._alias_to_slug = alias_to_slug
        self._oracle_to_slugs = oracle_to_slugs
        self._source_updated_at = updated_at
        self._stale = stale
        self._loaded = True
        self._loaded_at = time.time()

    async def get_tags_for_oracle_id(self, oracle_id: str) -> list[CardTagEntry]:
        await self.ensure_loaded()
        slugs = self._oracle_to_slugs.get(oracle_id, [])
        return [
            CardTagEntry(
                slug=slug,
                label=self._tags_by_slug[slug].label if slug in self._tags_by_slug else None,
                searchable=True,
            )
            for slug in slugs
        ]

    async def search_tags(
        self,
        *,
        query: str,
        limit: int = 25,
        cursor: str | None = None,
    ) -> tuple[list[TagCatalogEntry], str | None, int]:
        await self.ensure_loaded()
        q = query.strip().lower()
        if not q:
            raise ValidationError("Tag search query cannot be empty.")
        q_hyphen = q.replace(" ", "-")

        scored: list[tuple[int, int, str, OracleTagRecord]] = []
        for rec in self._tags_by_slug.values():
            label_low = (rec.label or "").lower()
            desc_low = (rec.description or "").lower()
            if rec.slug == q or rec.slug == q_hyphen or q in rec.aliases or q_hyphen in rec.aliases:
                tier = 0
            elif rec.slug.startswith((q, q_hyphen)) or any(
                a.startswith((q, q_hyphen)) for a in rec.aliases
            ):
                tier = 1
            elif q in rec.slug or q_hyphen in rec.slug or q in label_low or any(
                q in a or q_hyphen in a for a in rec.aliases
            ):
                tier = 2
            elif q in desc_low:
                tier = 3
            else:
                continue
            scored.append((tier, -rec.effective_count, rec.slug, rec))

        scored.sort(key=lambda item: (item[0], item[1], item[2]))
        entries = [
            TagCatalogEntry(
                slug=rec.slug,
                label=rec.label,
                description=rec.description,
                card_count=rec.effective_count,
                searchable=True,
            )
            for _, _, _, rec in scored
        ]
        page_items, next_cursor, total = paginate_list(
            entries,
            tool_name="search_tags",
            fingerprint_params={"query": q},
            limit=limit,
            cursor=cursor,
        )
        return page_items, next_cursor, total or 0

    async def validate_and_canonicalize_tags(self, tags: list[str]) -> list[str]:
        """Validate tag slugs against the cached oracle_tags catalog and resolve aliases."""
        await self.ensure_loaded()
        canonical: list[str] = []
        unknown: list[str] = []

        for raw in tags:
            cleaned = raw.strip().lower()
            if cleaned.startswith("otag:"):
                cleaned = cleaned[5:]
            elif cleaned.startswith("oracletag:"):
                cleaned = cleaned[10:]
            cleaned = cleaned.replace(" ", "-")
            if cleaned in self._tags_by_slug:
                canonical.append(cleaned)
            elif cleaned in self._alias_to_slug:
                canonical.append(self._alias_to_slug[cleaned])
            else:
                unknown.append(raw)

        if unknown:
            all_names = list(self._tags_by_slug.keys()) + list(self._alias_to_slug.keys())
            hints: list[str] = []
            for bad in unknown:
                close = difflib.get_close_matches(bad.strip().lower(), all_names, n=3, cutoff=0.5)
                if close:
                    hints.append(f"{bad!r} (did you mean: {', '.join(close)}?)")
                else:
                    hints.append(repr(bad))
            raise ValidationError(
                f"Unknown Scryfall oracle tag(s): {'; '.join(hints)}. "
                "Use search_tags to discover valid oracle tag slugs."
            )

        return list(dict.fromkeys(canonical))


def _read_json_safe(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write_bytes_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    _write_bytes_atomic(path, (json.dumps(payload, indent=2) + "\n").encode("utf-8"))
