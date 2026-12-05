# Scryfield — EDHREC JSON Technical Spike

**Test date:** December 4, 2026  
**Status:** Passed — Public `json.edhrec.com` JSON endpoints cleanly support single commanders, partner pairs, themes, `budget`/`expensive` price tiers, and combined theme+price views without authentication. Several critical slug/ID/error quirks were uncovered and documented below.  
**Scope:** `get_commander_recommendations` (commanders, partner pairs, themes, categories, `price_tier`, synergy/inclusion metrics, denominator accuracy, and card-identity mapping).

---

## 1. Objective and Conclusion

Scryfield's `get_commander_recommendations` needs EDHREC community recommendations with reliable `total_decks` denominators, self-discoverable `available_themes` and `available_categories`, optional `price_tier` (`budget` | `expensive`), partner-pair support, and canonical `oracle_id`s.

**Conclusion:** Fully feasible via anonymous `GET https://json.edhrec.com/pages/commanders/...` requests:
- **True `total_decks` denominator** lives at `container.json_dict.card.num_decks` (not top-level `num_decks`, which is absent — explaining the `(0 decks)` bug observed in `j4th`).
- **`available_themes`** lives at `panels.taglinks` (`[{slug, value, count}]`).
- **Combined theme + price tier URLs work** (`/{commander}/{theme}/{budget|expensive}.json`).
- **Four critical quirks** were caught that would otherwise cause silent bugs:
  1. Partner pairs MUST be sorted **alphabetically by slug**; reversed order returns HTTP 200 with an empty stub (`cardlists: []`, `num_decks: null`).
  2. Missing commanders or invalid themes return **HTTP 403** (S3/CDN behavior), not 404.
  3. `cardview.id` is a Scryfall **printing UUID (`printing_id`)**, **not** `oracle_id`, and `cardview` omits mana cost/type line — so returned pages must be batch-enriched via Scryfall `/cards/collection` (1 request per page) to emit full `CardSummary` objects with canonical `oracle_id`s.
  4. Double-faced commanders use their **front-face slug** (`esika-god-of-the-tree.json`).

---

## 2. Experiments and Observed Results

All requests used `User-Agent: Scryfield-Spike/0.1 (technical feasibility test)` and `Accept: application/json` with polite pacing.

### A — URL Matrix Verification

| Case | URL Path (under `https://json.edhrec.com/pages/commanders/`) | HTTP | `card.num_decks` | `cardlists` | Notes |
|---|---|---:|---:|---:|---|
| Single commander | `muldrotha-the-gravetide.json` | 200 | `25,838` | 13 | 176 themes in `panels.taglinks` |
| Budget tier | `muldrotha-the-gravetide/budget.json` | 200 | `2,583` | 13 | Works cleanly |
| Expensive tier | `muldrotha-the-gravetide/expensive.json` | 200 | `2,583` | 13 | Works cleanly |
| Theme | `muldrotha-the-gravetide/reanimator.json` | 200 | `1,558` | 13 | Matches `taglinks[0].count` |
| Theme + Budget | `muldrotha-the-gravetide/reanimator/budget.json` | 200 | `155` | 13 | Combined filter works |
| Partner (alphabetical) | `thrasios-triton-hero-tymna-the-weaver.json` | 200 | `11,620` | 12 | Full data |
| Partner (reversed) | `tymna-the-weaver-thrasios-triton-hero.json` | 200 | `null` | **0** | **Silent empty stub!** |
| DFC (front-face slug) | `esika-god-of-the-tree.json` | 200 | `27,129` | 13 | Front face works |
| Invalid theme | `muldrotha-the-gravetide/not-a-real-theme.json` | **403** | — | — | Missing page returns 403 |
| Nonexistent commander | `definitely-not-a-commander-xyz.json` | **403** | — | — | Missing page returns 403 |

### B — Observed Response Structure (`muldrotha-the-gravetide.json`)

- **Top-level keys:** `['creature', 'instant', 'sorcery', 'artifact', 'enchantment', 'battle', 'planeswalker', 'land', 'basic', 'nonbasic', 'similar', 'bracket_counts', 'budget_counts', 'tag_counts', 'savedate_counts', 'header', 'panels', 'description', 'container']`
- **Commander denominator:** `container.json_dict.card.num_decks` (`25838`)
- **Categories (`container.json_dict.cardlists`):** 13 groups, each with `header`, `tag`, and `cardviews`:
  - `New Cards` (`newcards`, 5)
  - `Top Cards` (`topcards`, 10)
  - `High Lift Cards` (`highliftcards`, 10)
  - `Creatures` (`creatures`, 50)
  - `Instants` (`instants`, 25)
  - `Sorceries` (`sorceries`, 26)
  - `Utility Artifacts` (`utilityartifacts`, 23)
  - `Enchantments` (`enchantments`, 31)
  - `Battles` (`battles`, 1)
  - `Planeswalkers` (`planeswalkers`, 7)
  - `Utility Lands` (`utilitylands`, 30)
  - `Mana Artifacts` (`manaartifacts`, 15)
  - `Lands` (`lands`, 50)
- **Themes (`panels.taglinks`):** 176 entries of `{slug, value, count}`, e.g.:
  `{"slug": "reanimator", "value": "Reanimator", "count": 1558}`

### C — Cardview Schema & Scryfall ID Verification

Observed `cardview` for `Spore Frog`:

```json
{
  "id": "6d42fd52-34ea-4d1b-80dc-58fb0593bb5b",
  "name": "Spore Frog",
  "sanitized": "spore-frog",
  "slug": "spore-frog",
  "url": "/cards/spore-frog",
  "image_version": "1783933092",
  "synergy": 0.5280124438819802,
  "lift": 9.1390452884656,
  "num_decks": 15319,
  "potential_decks": 25838,
  "trend_zscore": -0.015408290512462963
}
```

Verified against Scryfall `GET /cards/named?exact=Spore+Frog`:
- Scryfall `id` (printing UUID): `6d42fd52-34ea-4d1b-80dc-58fb0593bb5b` (**matches `cardview.id`**)
- Scryfall `oracle_id`: `97db6c39-e690-49b6-93a6-e51b8dfad10b` (**not present in EDHREC payload**)

Metric normalization:
- `inclusion_rate`: `num_decks / potential_decks` when `potential_decks > 0` (e.g., `15319 / 25838 = 0.5929`), else `null`.
- `synergy`: already a signed fraction (`0.5280`, representing `+52.8%`).
- `deck_count`: `num_decks` (`15319`).

---

## 3. Implementation Recommendations

1. **Deterministic slug builder:**
   - Resolve `commanders: CardRef[]` via Scryfall first so canonical names and front-face names (for DFCs) are known.
   - Slugify each commander's front-face name (lowercase, strip apostrophes/punctuation, collapse spaces to hyphens).
   - For 2 commanders (partner/background pairs), **sort the two slugs alphabetically** and join with `-`.
2. **URL routing & validation:**
   - Route to `commanders/{slug}[/{theme}][/{price_tier}].json`.
   - Treat HTTP 403/404 *or* an empty stub (`cardlists == []` and `card.num_decks is None`) as an explicit `isError: true` ("Unsupported commander/pair, theme, or price tier"), never as an empty recommendation list.
3. **Inline `available_themes` & `available_categories`:**
   - Map `panels.taglinks` → `available_themes: [{slug, label: value, deck_count: count}]`.
   - Map `[cl["header"] for cl in cardlists]` → `available_categories` (accepting either `header` or `tag` slug case-insensitively on `category` input).
4. **Batch `CardSummary` enrichment:**
   - Slice the requested page (`limit` 25 / max 100) first, then resolve only that page's `cardview.id` (`printing_id`) list via Scryfall `POST /cards/collection` (1 request for up to 75 cards, 2 for 100) to populate canonical `oracle_id`, `mana_cost`, `type_line`, `mana_value`, and `color_identity`.
5. **Caching:** Cache fetched commander JSON pages briefly in `SCRYFIELD_CACHE_DIR` (e.g., 6–12 hour TTL) so paging (`cursor`) or filtering by `category` makes zero repeat EDHREC requests.
