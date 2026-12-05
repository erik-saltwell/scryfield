# Scryfield — Scryfall Tagger (Oracle Tags) Technical Spike

**Test date:** December 4, 2026  
**Status:** Passed — Official, daily-updated Scryfall `oracle_tags` bulk data + live `otag:` search cleanly power `search_tags`, `get_card_tags`, and `search_cards_by_tag` with zero authentication and sub-second local indexing.  
**Scope:** Anonymous oracle/functional tag discovery (`search_tags`), per-card oracle tag enumeration (`get_card_tags`), and multi-tag card search (`search_cards_by_tag`), strictly excluding art/illustration tags.

---

## 1. Objective and Conclusion

Scryfield's V1 API requires three functional-tag capabilities:
1. **`search_tags`** — Find valid oracle/functional tag slugs by full or partial name (e.g., `"landfall"`, `"sac"`).
2. **`get_card_tags`** — Return all oracle/functional tags for up to 120 cards by `oracle_id`.
3. **`search_cards_by_tag`** — Find global Scryfall cards matching one or more oracle tags (`any` / `all`), with optional color-identity and format filters.

**Conclusion:** All three are fully feasible using **official, documented, unauthenticated Scryfall endpoints**:
- Scryfall publishes a daily **`oracle_tags`** bulk-data file (`GET https://api.scryfall.com/bulk-data/oracle-tags`) containing **all 4,609 oracle tags** and their `oracle_id` taggings (**6.1 MB gzipped**, downloaded in **0.18 s** and parsed in **0.18 s**). Art tags live in a separate `art_tags` bulk file, so there is zero art-tag leakage.
- Caching and indexing `oracle_tags` locally powers **`search_tags`** and **`get_card_tags`** instantaneously with **zero per-card network calls** and zero rate-limit pressure.
- Live Scryfall search (`GET https://api.scryfall.com/cards/search`) cleanly handles single and multi-tag `(otag:a OR otag:b)` queries, color identity (`id<=bg`), format legality (`legal:commander`), and `order=edhrec` for **`search_cards_by_tag`**.

---

## 2. Experiments and Observed Results

All requests used `User-Agent: Scryfield-Spike/0.1 (technical feasibility test)` and `Accept: application/json`, with polite pacing between live API calls.

### A — Scryfall Bulk Data Manifest (`GET /bulk-data` & `/bulk-data/oracle-tags`)

`GET https://api.scryfall.com/bulk-data` returned 7 official bulk-data types (all gzipped JSONL, updated daily):

| Bulk Type | Compressed Size | Observed `updated_at` (UTC) |
|---|---:|---|
| `oracle_cards` | 25.6 MB | `2026-12-04T22:02:02Z` |
| `unique_artwork` | 39.4 MB | `2026-12-04T22:03:11Z` |
| `default_cards` | 81.4 MB | `2026-12-04T22:06:29Z` |
| `all_cards` | 408.3 MB | `2026-12-04T22:23:15Z` |
| `rulings` | 5.5 MB | `2026-12-04T22:00:35Z` |
| `art_tags` | 13.7 MB | `2026-12-04T22:01:13Z` |
| **`oracle_tags`** | **6.1 MB** (`6,147,394` bytes) | **`2026-12-04T22:00:34Z`** |

### B — `oracle_tags` Download, Parse Speed, and Schema

- **Download time:** `0.18 s` (`6.15 MB` gzipped)
- **Decompress + full JSONL parse + reverse index build (`oracle_id → slugs`):** `0.18 s`
- **Coverage:** `4,609` oracle tags covering `36,575` unique `oracle_id`s.

Observed record schema:

```json
{
  "object": "tag",
  "id": "00155182-3099-4742-be68-f8b4ea259d78",
  "label": "tutor-creature-giant",
  "slug": "tutor-creature-giant",
  "type": "oracle",
  "uri": "https://tagger.scryfall.com/tags/card/tutor-creature-giant",
  "description": "Cards that tutor Giant cards.",
  "parent_ids": ["23fd5e7c-3ddc-49b0-818f-bd5fabb04d8f"],
  "child_ids": [],
  "aliases": ["tutor-giant"],
  "taggings": [
    {
      "oracle_id": "2445e58b-87ed-4ab2-8209-a5e1f566fba7",
      "weight": "median"
    }
  ]
}
```

**Important hierarchy finding:**
- `oracle_tags` includes `parent_ids`, `child_ids`, and `aliases`.
- Some parent tags have `0` direct `taggings` (e.g., `sacrifice-matters` had `0` direct taggings, while child tags like `free-sacrifice-outlet` had `192` and `sacrifice-outlet-artifact` had `300`), and `landfall` had `251` direct taggings vs. `289` Commander-legal cards returned by live `otag:landfall` search (because Scryfall's `otag:` search traverses descendant tags in the hierarchy).
- **Implication for `search_tags`:** Compute effective `card_count` by traversing `child_ids` (union of descendant `oracle_id`s) or clearly document direct vs. inherited counts; match `query` against `slug`, `label`, `aliases`, and `description`.
- **Implication for `get_card_tags`:** Optionally propagate ancestor tags or return direct tags with clear documentation; direct tags already map 1-to-1 to `oracle_id` and avoid flooding a card with overly broad root tags.

### C — Live Scryfall `otag:` Search Validation

| Query | HTTP Status | Observed Result |
|---|---:|---|
| `otag:landfall legal:commander` | 200 | `total_cards: 289` (e.g., `Admonition Angel`, `Adventuring Gear`, `Aesi, Tyrant of Gyre Strait`) |
| `(otag:landfall OR otag:ramp) id<=bg legal:commander` (`order=edhrec`) | 200 | `total_cards: 1349` (e.g., `Sol Ring`, `Arcane Signet`, `Fellwar Stone`, `Cultivate`, `Thought Vessel`) |
| `otag:landfall cmc=99` (valid query, zero matches) | 404 | `code: "not_found"`, `"Your query didn't match any cards."` |
| `otag:definitely-not-a-real-tag-xyz` (unknown tag slug) | 404 | `code: "not_found"`, `"Your query didn't match any cards."` *(no `warnings` array)* |

**Critical error-handling finding:** Scryfall returns the **exact same HTTP 404 (`code: "not_found"`)** for both a valid zero-match query and a misspelled/nonexistent `otag:` slug! Because Scryfield already caches the full 4,609-tag `oracle_tags` catalog locally, **`search_cards_by_tag` can pre-validate every tag slug against the local catalog** before calling Scryfall—returning a helpful `isError: true` with close tag suggestions on typos, while cleanly translating genuine zero-match 404s into an empty `Page<CardSummary>`!

---

## 3. Implementation Recommendations

1. **Daily local cache of `oracle_tags`:** Check `GET /bulk-data/oracle-tags` once per 24 hours (comparing `updated_at`), download the ~6.1 MB `.jsonl.gz` to `SCRYFIELD_CACHE_DIR`, and load an in-memory index mapping:
   - `slug → TagRecord` (with `label`, `description`, `aliases`, `parent_ids`, `child_ids`, and direct + descendant `card_count`)
   - `oracle_id → list[slug]` (for O(1) `get_card_tags` lookups up to 120 cards)
2. **`search_tags`:** Search `slug`, `label`, `aliases`, and `description` case-insensitively; rank exact slug/alias matches first, then prefix matches, then substring matches ordered by descendant `card_count` descending.
3. **`search_cards_by_tag`:** Pre-validate all requested `tags` against the cached `oracle_tags` catalog (resolving known aliases or suggesting close matches on unknown slugs), then query live `GET /cards/search` with `(otag:a OR otag:b)` (for `match="any"`) or `otag:a otag:b` (for `match="all"`), translating valid 404s to an empty `Page<CardSummary>`.
4. **Provenance:** Set `source: "scryfall"`, `source_updated_at` from the `oracle_tags` bulk manifest `updated_at`, and `complete: true` on `get_card_tags` items resolved against the complete daily snapshot.
