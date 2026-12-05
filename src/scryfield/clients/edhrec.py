"""EDHREC JSON client for commander recommendations, themes, categories, and price tiers."""

from __future__ import annotations

import re
import time
import unicodedata
from typing import Any, Literal

import httpx

from scryfield.clients.http import RateLimiter, request_json
from scryfield.clients.scryfall import ScryfallClient, to_card_summary
from scryfield.errors import UpstreamError, ValidationError
from scryfield.models import (
    CardRef,
    CardSummary,
    CommanderRecommendationItem,
    EdhrecTheme,
    GetCommanderRecommendationsOutput,
    Provenance,
    utc_now_iso,
)
from scryfield.pagination import paginate_list

EDHREC_BASE = "https://json.edhrec.com/pages/commanders"
EDHREC_CACHE_TTL_SECONDS = 6 * 3600  # 6 hours


def slugify_edhrec_name(card_name: str) -> str:
    """Convert a Magic card name (using front face for DFCs) to an EDHREC URL slug."""
    # DFC commanders use front-face slug (e.g. "Esika, God of the Tree // The Prismatic Bridge" -> "esika-god-of-the-tree")
    front = card_name.split(" // ", 1)[0].strip()
    normalized = unicodedata.normalize("NFKD", front).encode("ascii", "ignore").decode("ascii")
    low = normalized.lower()
    # Remove apostrophes and punctuation that EDHREC strips rather than turning into hyphens
    low = re.sub(r"['\",.!?:;()]", "", low)
    low = re.sub(r"[^a-z0-9]+", "-", low).strip("-")
    return low


def build_commander_slug(commander_names: list[str]) -> str:
    """Build single or alphabetically-sorted partner/background commander slug."""
    slugs = [slugify_edhrec_name(nm) for nm in commander_names]
    if len(slugs) == 2:
        slugs.sort()  # Verified in spike: reversed partner order returns silent empty stub!
    return "-".join(slugs)


class EdhrecClient:
    """Async EDHREC JSON client with short-lived in-memory caching for pagination/filtering."""

    def __init__(self, http_client: httpx.AsyncClient, *, min_interval: float = 0.25) -> None:
        self._http = http_client
        self._limiter = RateLimiter(min_interval)
        self._page_cache: dict[str, tuple[float, dict[str, Any]]] = {}

    async def _fetch_page(self, url: str) -> dict[str, Any]:
        cached = self._page_cache.get(url)
        if cached and (time.time() - cached[0]) < EDHREC_CACHE_TTL_SECONDS:
            return cached[1]

        status, _, body = await request_json(
            self._http,
            "GET",
            url,
            source="edhrec",
            rate_limiter=self._limiter,
            allow_statuses={403, 404},
        )
        if status in (403, 404):
            raise ValidationError(
                f"EDHREC has no page for {url!r} (HTTP {status}). "
                "Verify the commander/partner combination, theme slug (from an unfiltered call's available_themes), "
                "and price_tier."
            )
        if not isinstance(body, dict):
            raise UpstreamError("EDHREC returned unexpected non-object JSON payload.")

        self._page_cache[url] = (time.time(), body)
        return body

    async def get_recommendations(
        self,
        *,
        commanders: list[CardRef],
        scryfall: ScryfallClient,
        theme: str | None = None,
        category: str | None = None,
        price_tier: Literal["budget", "expensive"] | None = None,
        limit: int = 25,
        cursor: str | None = None,
    ) -> GetCommanderRecommendationsOutput:
        if not (1 <= len(commanders) <= 2):
            raise ValidationError("'commanders' must contain 1 or 2 commander CardRef entries.")

        # Resolve commander CardRefs via Scryfall so DFC front-face names and oracle_ids are authoritative
        resolved = await scryfall.resolve_card_refs(commanders, include_candidates_on_miss=True)
        commander_summaries: list[CardSummary] = []
        for ref, raw, msg, cands in resolved:
            if raw is None:
                hint = ""
                if cands:
                    hint = f" Close matches: {', '.join(c.name for c in cands[:3])}."
                raise ValidationError(f"Could not resolve commander {ref.model_dump(exclude_none=True)}: {msg}{hint}")
            commander_summaries.append(to_card_summary(raw))

        cmd_slug = build_commander_slug([c.name for c in commander_summaries])
        path_parts = [cmd_slug]
        clean_theme: str | None = None
        if theme is not None and theme.strip():
            clean_theme = theme.strip().lower().strip("/")
            path_parts.append(clean_theme)
        if price_tier is not None:
            path_parts.append(price_tier)

        url = f"{EDHREC_BASE}/{'/'.join(path_parts)}.json"
        data = await self._fetch_page(url)

        json_dict = data.get("container", {}).get("json_dict", {}) if isinstance(data.get("container"), dict) else {}
        card_meta = json_dict.get("card") if isinstance(json_dict.get("card"), dict) else {}
        cardlists = json_dict.get("cardlists") if isinstance(json_dict.get("cardlists"), list) else []

        raw_total_decks = card_meta.get("num_decks")
        total_decks: int | None = int(raw_total_decks) if isinstance(raw_total_decks, int) and raw_total_decks > 0 else None

        # Catch EDHREC's silent empty stub (observed on unsupported/reversed pairs)
        if not cardlists and total_decks is None:
            raise ValidationError(
                f"EDHREC returned no recommendation data for {' + '.join(c.name for c in commander_summaries)!r} "
                "(unsupported commander combination or empty EDHREC stub)."
            )

        # Extract available themes from panels.taglinks
        panels = data.get("panels") if isinstance(data.get("panels"), dict) else {}
        raw_taglinks = panels.get("taglinks") if isinstance(panels.get("taglinks"), list) else []
        available_themes: list[EdhrecTheme] | None = [
            EdhrecTheme(
                slug=str(t.get("slug") or "").strip("/"),
                label=str(t["value"]) if t.get("value") else None,
                deck_count=int(t["count"]) if isinstance(t.get("count"), int) else None,
            )
            for t in raw_taglinks
            if isinstance(t, dict) and t.get("slug")
        ] or None

        available_categories = [
            str(cl.get("header"))
            for cl in cardlists
            if isinstance(cl, dict) and cl.get("header")
        ]

        # Optional category filtering (matches either header or tag slug case-insensitively)
        selected_category: str | None = None
        filtered_lists = cardlists
        if category is not None and category.strip():
            cat_q = category.strip().lower()
            matched_lists = []
            for cl in cardlists:
                if not isinstance(cl, dict):
                    continue
                hdr = str(cl.get("header") or "")
                tag = str(cl.get("tag") or "")
                if hdr.lower() == cat_q or tag.lower() == cat_q:
                    matched_lists.append(cl)
                    selected_category = hdr or tag
            if not matched_lists:
                raise ValidationError(
                    f"Unknown EDHREC category {category!r}. Available categories: {', '.join(available_categories)}."
                )
            filtered_lists = matched_lists

        # Flatten recommendations preserving EDHREC's category & card ordering
        flat_rows: list[tuple[str | None, dict[str, Any]]] = []
        for cl in filtered_lists:
            if not isinstance(cl, dict):
                continue
            hdr = str(cl.get("header")) if cl.get("header") else None
            for cv in cl.get("cardviews") or []:
                if isinstance(cv, dict) and cv.get("name"):
                    flat_rows.append((hdr, cv))

        page_rows, next_cursor, total_count = paginate_list(
            flat_rows,
            tool_name="get_commander_recommendations",
            fingerprint_params={
                "slug": cmd_slug,
                "theme": clean_theme,
                "category": selected_category,
                "price_tier": price_tier,
            },
            limit=limit,
            cursor=cursor,
        )

        # Batch-enrich only the returned page via Scryfall /cards/collection
        # Spike finding: cardview.id is a Scryfall printing_id, NOT oracle_id!
        identifiers: list[dict[str, str]] = []
        seen_id_keys: set[str] = set()
        for _, cv in page_rows:
            pid = cv.get("id")
            if isinstance(pid, str) and pid and pid not in seen_id_keys:
                if scryfall.get_cached_raw_by_printing(pid) is None:
                    identifiers.append({"id": pid})
                seen_id_keys.add(pid)
            elif cv.get("name"):
                nm = str(cv["name"])
                if nm not in seen_id_keys:
                    identifiers.append({"name": nm})
                    seen_id_keys.add(nm)

        if identifiers:
            await scryfall.fetch_collection_by_identifiers(identifiers)

        warnings: list[str] = []
        if total_decks is None:
            warnings.append("EDHREC did not report a reliable total_decks denominator for this selection.")

        items: list[CommanderRecommendationItem] = []
        for hdr, cv in page_rows:
            pid = str(cv.get("id") or "")
            raw_sf = scryfall.get_cached_raw_by_printing(pid) if pid else None
            if raw_sf is None and cv.get("name"):
                # Fallback lookup by exact name if printing_id wasn't in Scryfall cache
                res_list = await scryfall.resolve_card_refs([CardRef(name=str(cv["name"]))], include_candidates_on_miss=False)
                raw_sf = res_list[0][1] if res_list else None

            if raw_sf is not None:
                summary = to_card_summary(raw_sf)
            else:
                warnings.append(f"Could not enrich EDHREC card {cv.get('name')!r} via Scryfall.")
                summary = CardSummary(
                    oracle_id="",
                    name=str(cv.get("name") or ""),
                    mana_cost=None,
                    type_line="",
                    mana_value=0.0,
                    color_identity=[],
                    faces=None,
                )

            num_decks = cv.get("num_decks") if isinstance(cv.get("num_decks"), int) else None
            potential = cv.get("potential_decks") if isinstance(cv.get("potential_decks"), int) else None
            inclusion_rate: float | None = None
            if num_decks is not None and potential is not None and potential > 0:
                inclusion_rate = round(num_decks / potential, 4)

            raw_syn = cv.get("synergy")
            synergy = round(float(raw_syn), 4) if isinstance(raw_syn, (int, float)) else None

            items.append(
                CommanderRecommendationItem(
                    card=summary,
                    category=hdr,
                    inclusion_rate=inclusion_rate,
                    synergy=synergy,
                    deck_count=num_decks,
                )
            )

        return GetCommanderRecommendationsOutput(
            items=items,
            next_cursor=next_cursor,
            total_count=total_count,
            commanders=commander_summaries,
            selected_theme=clean_theme,
            selected_category=selected_category,
            selected_price_tier=price_tier,
            available_themes=available_themes,
            available_categories=available_categories or None,
            total_decks=total_decks,
            provenance=Provenance(
                source="edhrec+scryfall",
                retrieved_at=utc_now_iso(),
                source_updated_at=None,
                stale=False,
                warnings=warnings,
            ),
        )
