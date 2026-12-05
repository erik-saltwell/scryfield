# Scryfield — Retail Pricing (Card Kingdom / MTGJSON) Technical Spike

**Test date:** December 4, 2026  
**Status:** Passed — Card Kingdom's public `api/v2/pricelist` endpoint directly supplies retail prices, live stock counts, foil flags, URLs, and Scryfall printing IDs in a 9.4 MB gzipped payload, outperforming MTGJSON's ~232 MB multi-file footprint.  
**Scope:** Retail purchase pricing (`get_card_prices`) for owned and unowned cards, Card Kingdom as preferred vendor, nonfoil/foil selection, stock availability, and zero buylist leakage.

---

## 1. Objective and Conclusion

Scryfield's `get_card_prices` requires per-copy **retail purchase prices** (never buylist) for up to 120 arbitrary cards (owned or unowned), initially preferring Card Kingdom.

We evaluated two public, zero-authentication candidates:
1. **Card Kingdom public pricelist API** (`GET https://api.cardkingdom.com/api/v2/pricelist`)
2. **MTGJSON v5 daily pricing datasets** (`AllPricesToday.json.gz` + `AllIdentifiers.json.gz`)

**Conclusion:** **Card Kingdom's `api/v2/pricelist` is the clear V1 winner**, with MTGJSON retained as a documented fallback if multi-vendor pricing is ever added:
- **9.40 MB gzipped** (`66.1 MB` uncompressed), downloaded in **3.16 s** and parsed in **0.40 s** for **155,414 printings**.
- Directly includes **`scryfall_id`**, **`price_retail`**, **`qty_retail`** (real `"in_stock"` vs. `"out_of_stock"` availability!), **`is_foil`**, **`url`**, and **`meta.created_at`** (`price_as_of`) — plus per-condition retail breakdown (`condition_values`).
- By contrast, MTGJSON's `AllPricesToday.json.gz` is compact (`5.40 MB`), but maps prices by MTGJSON UUID—requiring `AllIdentifiers.json.gz` (`226.39 MB` compressed) to map to `scryfall_id`/`oracle_id`, and provides no live stock counts (`availability: "unknown"`).

---

## 2. Experiments and Observed Results

All requests used `User-Agent: Scryfield-Spike/0.1 (technical feasibility test)` and `Accept-Encoding: gzip`.

### A — Card Kingdom `GET https://api.cardkingdom.com/api/v2/pricelist`

- **HTTP status:** `200 OK`
- **Headers:** `Content-Encoding: gzip`, `Last-Modified: Sat, 05 Dec 2026 00:00:01 GMT`, `Content-Type: text/html; charset=utf-8` *(quirk: valid JSON served with `text/html` header)*
- **Payload size:** `9,860,469` bytes gzipped (`9.40 MB`) / `69,287,659` bytes uncompressed (`66.08 MB`)
- **Timing:** `3.16 s` download + `0.40 s` JSON parse
- **Metadata:** `{"created_at": "2026-12-04 15:11:12", "base_url": "https://www.cardkingdom.com/"}`
- **Total rows:** `155,414`

Observed record shape:

```json
{
  "id": 10000,
  "sku": "4ED-117",
  "scryfall_id": "a363bc91-8278-448e-9d5c-564e4b51eb62",
  "url": "mtg/4th-edition/abomination",
  "name": "Abomination",
  "variation": "",
  "edition": "4th Edition",
  "is_foil": "false",
  "price_retail": "0.35",
  "qty_retail": 23,
  "price_buy": "0.01",
  "qty_buying": 0,
  "condition_values": {
    "nm_price": "0.35",
    "nm_qty": 2,
    "ex_price": "0.28",
    "ex_qty": 12,
    "vg_price": "0.25",
    "vg_qty": 8,
    "g_price": "0.18",
    "g_qty": 1
  }
}
```

Spot checks against known cards:

| Card | Matching Rows | In-Stock Rows | Rows with `scryfall_id` | Lowest Nonfoil Retail | `qty_retail` | Observed `scryfall_id` |
|---|---:|---:|---:|---:|---:|---|
| `Sol Ring` | 176 | 157 | 173 | `$2.49` (Commander 2018) | 20 | `83a0f2eb-2f6d-4aaa-b7a9-ea06d5de7eca` |
| `Rhystic Study` | 16 | 16 | 16 | `$79.99` (Prophecy) | 24 | `3394cefd-a3c6-4917-8f46-234e441ecfb6` |
| `Zof Consumption` *(DFC)* | 2 | 2 | 2 | `$0.35` (Zendikar Rising) | 20 | `98496d5b-1519-4f0c-8b46-0a43be643dfb` |

Note that `Zof Consumption`'s retail price (`$0.35`) and `scryfall_id` (`98496d5b-1519-4f0c-8b46-0a43be643dfb`) match the exact Card Kingdom price and printing observed in [scryfield-moxfield-feasibility-report.md](scryfield-moxfield-feasibility-report.md).

### B — MTGJSON v5 Comparison (`HEAD` Checks)

`GET https://mtgjson.com/api/v5/Meta.json` returned `version: "5.3.0+20261204"`, `date: "2026-12-04"`.

| File | HTTP Status | Compressed Size | Last-Modified |
|---|---:|---:|---|
| `AllPricesToday.json.gz` | 200 | 5.40 MB | `2026-12-04 06:16:38 GMT` |
| `AllPricesToday.sqlite.gz` | 200 | 32.33 MB | `2026-12-04 06:16:42 GMT` |
| `AllIdentifiers.json.gz` | 200 | 226.39 MB | `2026-12-04 06:16:06 GMT` |
| `AllIdentifiers.sqlite.gz` | 404 | — | — |

---

## 3. Data Quirks & Implementation Recommendations

1. **Quirks to handle in the Card Kingdom adapter:**
   - **`Content-Type: text/html`:** Parse JSON explicitly rather than rejecting `text/html` (still guard against actual HTML error/challenge pages by validating `{"meta", "data"}` structure).
   - **String types:** `is_foil` is `"true"` / `"false"` (string, not boolean); `price_retail` is a decimal string (`"0.35"`).
   - **Strict buylist exclusion:** Ignore `price_buy` and `qty_buying` completely. If `price_retail` is missing, null, empty, or `<= 0`, treat as no usable quote (`quote: null`, never `$0`).
   - **DFC & special card names:** Card Kingdom lists `Zof Consumption // Zof Bloodbog` as `"Zof Consumption"` (front face only). Always join via **`scryfall_id`** (and group printings by `oracle_id` via Scryfall's `default_cards` or on-demand `get_cards` resolution) rather than matching Card Kingdom's `name` field directly.
   - **Stock semantics:** Map `qty_retail > 0` → `"in_stock"`, `qty_retail == 0` → `"out_of_stock"`. For `selection="lowest_listed"`, prefer lowest retail across eligible printings and report `availability` accurately (or note if the lowest listing is out of stock).
   - **URL construction:** Join `meta.base_url` (`https://www.cardkingdom.com/`) with entry `url`.
2. **Caching policy:** Cache `pricelist.json.gz` locally in `SCRYFIELD_CACHE_DIR` with conditional `If-Modified-Since` / `ETag` or a ~6–12 hour TTL, recording `meta.created_at` (converted to ISO-8601 UTC) as `price_as_of` and `source_updated_at`.
3. **Adapter boundary:** Keep Card Kingdom isolated behind Scryfield's `PricingAdapter` interface so MTGJSON or other vendors can be added later without changing `get_card_prices`.
