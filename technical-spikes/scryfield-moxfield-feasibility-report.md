# Scryfield — Moxfield Integration Feasibility Report

**Test date:** December 4, 2026  
**Status:** Core public read operations, full 18-page collection reconciliation, deck board schema, and `pinned` deduplication verified; Moxfield API usage/User-Agent approval remains pending external response.  
**Scope:** Public Moxfield collections, public deck enumeration, and public deck contents. This report records the feasibility spike, not a final MCP tool specification.

## 1. Objective and conclusion

Scryfield is a local Python MCP server intended to supply factual data to an agent collaborating with a Magic: The Gathering player on deck design. Moxfield remains the authoritative source for the player's collection and decks. The agent, rather than the server, makes deck-design decisions.

The spike investigated whether a conventional HTTP client can retrieve these data without authentication or browser automation. The three essential read operations were demonstrated against the user's real public data:

- Retrieve a public collection and its pagination metadata.
- Retrieve an individual public deck.
- Enumerate a user's public decks.

The collection request explicitly returned HTTP 200 and JSON. The individual deck request returned a substantial JSON response consistent with the requested deck, although its HTTP status and full body were not retained in the supplied transcript. The corrected deck enumeration request returned a paginated JSON response containing 22 decks.

These results support a straightforward read-only Python integration. They do **not** establish that the entire collection has been retrieved, that every endpoint is stable, or that Moxfield has authorized third-party use. Moxfield support was contacted for approved access; no response had been reported at the end of the spike.

## 2. Test environment and configuration

Tests were run using `curl` from the user's Ubuntu desktop and Chrome's Network developer tools. The successful command-line requests did not supply an authorization header, session cookie, or browser session. Chrome incognito was used independently to confirm that the public collection is visible without signing in.

| Setting | Value |
|---|---|
| API base URL | `https://api2.moxfield.com` |
| Test User-Agent | `Scryfield/0.1` (not yet approved) |
| Accept header | `application/json` |
| Moxfield username | `eriksalt` |
| Public collection ID | `8I4oZR0GtkK_XnJo4siPuA` |
| Test deck | Aikido Unlimited |
| Test deck ID | `yM27NkNnbEuS-MaCtATNPw` |
| Collection URL | https://moxfield.com/collection/8I4oZR0GtkK_XnJo4siPuA |
| Deck URL | https://moxfield.com/decks/yM27NkNnbEuS-MaCtATNPw |

The identifiers are real public test data, not application defaults. Replace them with user configuration in production. Commands below reproduce the successful or attempted requests from the spike; use an approved User-Agent and follow Moxfield's usage guidance before routine automated access.

## 3. Endpoint inventory

| Operation | Method and path | Evidence / status |
|---|---|---|
| Public collection | `GET /v1/collections/search/{publicId}` | HTTP 200; JSON; confirmed in incognito Network tab |
| Public deck contents | `GET /v3/decks/all/{publicId}` | JSON response reported; full schema and status not recorded |
| Public deck enumeration | `GET /v2/decks/search-sfw` | JSON with 22 deck entries returned |
| Earlier proposed deck enumeration | `GET /v2/users/{username}/decks` | HTTP 404; do not use as the verified listing endpoint |
| Signed-in collection search | `GET /v1/collections/search` | Observed in normal browser session; anonymous behavior not tested |

These are observed website API endpoints, not a verified official public API contract. Keep the provider-specific paths and response parsing isolated in a Moxfield adapter.

## 4. Experiments and results

### A — Anonymous public collection retrieval

```bash
curl -i \
  -H 'Accept: application/json' \
  -H 'User-Agent: Scryfield/0.1' \
  'https://api2.moxfield.com/v1/collections/search/8I4oZR0GtkK_XnJo4siPuA?pageNumber=1&pageSize=1'
```

**Result:** HTTP/2 200, `content-type: application/json; charset=utf-8`, timestamp `Fri, 04 Dec 2026 20:35:58 GMT`. Relevant headers included `server: cloudflare`, `cache-control: no-cache, private`, `vary: X-Session-User`, `vary: Accept-Encoding`, and `cf-cache-status: BYPASS`. These describe the observed response; they are not an API usage policy or guarantee of future access.

Selected response fields:

```json
{
  "totalOverall": 1763,
  "totalCommon": 793,
  "totalUncommon": 539,
  "totalRare": 389,
  "totalMythic": 42,
  "areTotalsPartial": false,
  "isEmpty": false,
  "user": {
    "userName": "eriksalt",
    "displayName": "eriksalt",
    "badges": []
  },
  "pageNumber": 1,
  "pageSize": 1,
  "totalResults": 1760,
  "totalPages": 1760,
  "data": [
    {
      "id": "405lyer",
      "quantity": 1,
      "condition": "nearMint",
      "game": "paper",
      "finish": "nonFoil",
      "isFoil": false,
      "isAlter": false,
      "isProxy": false,
      "card": {
        "id": "kAvde",
        "uniqueCardId": "Yjz9g",
        "scryfall_id": "98496d5b-1519-4f0c-8b46-0a43be643dfb",
        "name": "Zof Consumption // Zof Bloodbog",
        "set": "znr",
        "cn": "132"
      }
    }
  ]
}
```

This is an abridged transcription of the actual response, not a complete fixture. The full response also included nested `totals`, `totalPrices`, language information, timestamps, legality, prices, card faces and numerous vendor identifiers.

**Finding:** Public collection lookup works anonymously and provides rich card records. The response distinguishes `totalOverall` (apparently the sum of quantities) from `totalResults` (apparently collection records); that interpretation must be confirmed by retrieving all pages. The rarity counts sum to 1,763, which is consistent with the interpretation.

### B — Anonymous individual deck retrieval

```bash
curl -i \
  -H 'Accept: application/json' \
  -H 'User-Agent: Scryfield/0.1' \
  'https://api2.moxfield.com/v3/decks/all/yM27NkNnbEuS-MaCtATNPw'
```

**Result:** A large JSON response was reported as successful. The supplied tail included nested card records, token metadata (`isToken: true`), `createdAtUtc`, `lastUpdatedAtUtc`, `colors`, `colorIdentity`, `ownerUserId`, `autoBracket: 2`, `bracket: 2`, and deck pricing configuration flags. The observed colors and color identity were `['W', 'R']`.

**Finding:** Anonymous deck detail access appears functional. The full JSON and status were not captured in the conversation, so exact board paths, deck counts, visibility and metadata types still need a saved fixture. In particular, the previously proposed `boards.mainboard.cards` and analogous paths are hypotheses from community documentation, not verified by this response excerpt. Token records should not automatically be treated as mainboard cards.

To capture and inspect a fixture (follow-up experiment F, not yet reported as run):

```bash
curl -fsS \
  -H 'Accept: application/json' \
  -H 'User-Agent: Scryfield/0.1' \
  'https://api2.moxfield.com/v3/decks/all/yM27NkNnbEuS-MaCtATNPw' \
  -o /tmp/moxfield-deck.json
jq 'keys' /tmp/moxfield-deck.json
jq '{name, format, visibility, boards: (.boards // {} | keys)}' /tmp/moxfield-deck.json
```

### C — Public collection endpoint discovery in Chrome

The initial Network capture from the normal browser session used `/v1/collections/search` with query parameters but no collection ID. It included filters `q`, `setId`, `deckId`, `rarity`, `condition`, `game`, `cardLanguageId`, `finish`, `isAlter`, `isProxy`, `tradeBinderId`, `pricingProvider`, `priceMinimum`, `priceMaximum`, pagination and sorting. Their accepted values and precise behavior were not tested.

The user then opened the public collection in incognito and confirmed visibility. The actual request was:

```text
https://api2.moxfield.com/v1/collections/search/8I4oZR0GtkK_XnJo4siPuA?sortType=cardName&sortDirection=ascending&pageNumber=1&pageSize=50&pricingProvider=cardkingdom
```

**Finding:** The public collection ID belongs in the path. This independently confirms the endpoint used by experiment A. The normal browser's ID-less endpoint may be session-dependent; it is not necessary for Scryfield's public-only scope.

### D — Collection page size limit

```bash
curl -fsS \
  -H 'Accept: application/json' \
  -H 'User-Agent: Scryfield/0.1' \
  'https://api2.moxfield.com/v1/collections/search/8I4oZR0GtkK_XnJo4siPuA?sortType=cardName&sortDirection=ascending&pageNumber=1&pageSize=2000&pricingProvider=cardkingdom' \
  -o /tmp/moxfield-collection.json
jq '{totalOverall, totalResults, pageSize, totalPages, areTotalsPartial,
     recordsReturned: (.data | length), quantityReturned: ([.data[].quantity] | add)}' \
  /tmp/moxfield-collection.json
```

Actual summarized result:

```json
{
  "totalOverall": 1763,
  "totalResults": 1760,
  "pageSize": 100,
  "totalPages": 18,
  "areTotalsPartial": false,
  "recordsReturned": 100,
  "quantityReturned": 100
}
```

**Finding:** The server silently reduced the requested page size from 2,000 to 100. For this collection, the reported page count is 18. A complete unchanged snapshot would be expected to contain 17 full pages and a final page of 60 records. Only the first page was tested; completeness remains unverified. Clients should use the returned pagination metadata rather than the requested size.

### E — Initial user deck enumeration (failed)

```bash
curl -fsS \
  -H 'Accept: application/json' \
  -H 'User-Agent: Scryfield/0.1' \
  'https://api2.moxfield.com/v2/users/eriksalt/decks?pageNumber=1&pageSize=100' \
  -o /tmp/moxfield-decks.json
```

**Result:** HTTP 404.

**Finding:** This previously suggested endpoint was not usable in the test. The cause was not established; the result does not demonstrate that the username was invalid or that enumeration requires authentication.

### E2 — Discover current deck search endpoint

The user inspected the public profile's network traffic and supplied:

```text
https://api2.moxfield.com/v2/decks/search-sfw?includePinned=true&showIllegal=true&authorUserNames=eriksalt&pageNumber=1&pageSize=12&sortType=updated&sortDirection=descending&board=mainboard
```

**Finding:** The current observed public listing route is `/v2/decks/search-sfw`, filtered by `authorUserNames`. The meaning of all other parameters was not independently tested; the next experiment retained them while increasing `pageSize`.

### E3 — Validate corrected public deck enumeration

```bash
curl -fsS \
  -H 'Accept: application/json' \
  -H 'User-Agent: Scryfield/0.1' \
  'https://api2.moxfield.com/v2/decks/search-sfw?includePinned=true&showIllegal=true&authorUserNames=eriksalt&pageNumber=1&pageSize=100&sortType=updated&sortDirection=descending&board=mainboard' \
  -o /tmp/moxfield-decks.json
jq 'keys' /tmp/moxfield-decks.json
jq '{totalResults, totalPages, pageSize, decks: [.data[] | {name, publicId, format}]}' \
  /tmp/moxfield-decks.json
```

Observed top-level keys:

```json
["data", "pageNumber", "pageSize", "pinned", "totalPages", "totalResults"]
```

Selected result (abridged):

```json
{
  "totalResults": 22,
  "totalPages": 1,
  "pageSize": 100,
  "decks": [
    {"name": "Aikido Unlimited", "publicId": "yM27NkNnbEuS-MaCtATNPw", "format": "commander"},
    {"name": "Mythic baby", "publicId": "4GAibyP2bE-Gvh3UWK4H5w", "format": "standard"},
    {"name": "To The Face!", "publicId": "kfEa1vUZ9UyzhIXnW8InWQ", "format": "standard"},
    {"name": "Twitching Doll - 2026-10-03", "publicId": "JXrGJXySVUiQMaKyTPL37w", "format": "commander"}
  ]
}
```

The actual `data` array contained 22 entries: **20 Commander and 2 Standard** (recounted from the supplied list; an earlier conversational summary incorrectly stated 19 and 3). All 22 reported results fit on one page. A separate `pinned` field exists, but its contents were not inspected. The response was not compared to the complete profile listing, so whether pinned decks are omitted from or duplicated in `data` remains unknown.

**Finding:** User deck enumeration works anonymously. Multiple decks have similar names or dated versions (e.g., Bad Gifts and Twitching Doll). Preserve `publicId` as the stable lookup key and use the name for display and discovery.

## 5. Technical contract notes

### 5.1 Public collection endpoint

`GET /v1/collections/search/{publicId}`

| Input | Observed values | Interpretation / caveat |
|---|---|---|
| `publicId` (path) | Public collection ID | Required for tested anonymous route |
| `pageNumber` | `1` | Appears one-based; subsequent pages untested |
| `pageSize` | `1`, `50`, `2000` requested | Observed response cap of 100 |
| `sortType` | `cardName` | Observed frontend setting |
| `sortDirection` | `ascending` | Observed frontend setting |
| `pricingProvider` | `cardkingdom` | Observed frontend setting; impact on returned prices not isolated |

| Response field | Observed type | Use |
|---|---|---|
| `data` | Array of collection records | Iterate and normalize |
| `totalResults` | Integer | Expected record count |
| `totalOverall` | Integer | Apparent quantity total |
| `totalPages`, `pageNumber`, `pageSize` | Integer | Pagination control |
| `areTotalsPartial`, `isEmpty` | Boolean | Upstream metadata; exact semantics need validation |
| `user.userName` | String | Collection owner; may provide deck enumeration username |
| `totals`, `totalPrices` | Objects | Aggregate metadata; not needed for basic ownership |

`areTotalsPartial: false` on a one-record page is not evidence that all collection records were retrieved. Track client-side completeness independently.

### 5.2 Collection record and card identity

| Field | Observed meaning / type |
|---|---|
| `data[].id` | Moxfield collection record ID, string |
| `quantity` | Owned quantity for that record, integer |
| `condition`, `game`, `finish` | String categories (examples: `nearMint`, `paper`, `nonFoil`) |
| `isFoil`, `isProxy`, `isAlter` | Boolean flags |
| `language` | Object with `id`, `code`, `name` |
| `createdAtUtc`, `lastUpdatedAtUtc` | UTC timestamp strings |
| `card.id` | Moxfield card/printing identifier, string |
| `card.uniqueCardId` | Moxfield identifier, string; cross-printing semantics unverified |
| `card.scryfall_id` | Scryfall printing UUID, string |
| `card.name` | Full card name, including double-faced names |
| `card.set`, `card.cn` | Set code and collector number strings |
| `card.cmc` | Numeric mana value |
| `card.color_identity` | Array of color symbols |
| `card.legalities` | Object mapping format to legality strings |
| `card.card_faces` | Array of face objects; observed `name`, `mana_cost`, `type_line`, `oracle_text` and other fields |
| `card.prices` | Object of provider-specific numeric price and quantity fields |
| `card.edhrec_rank` | Integer popularity rank in the example; not a commander-specific recommendation |

Scryfield's settled ownership rule is that any printing counts as owned, including copies used in other decks. Prefer a validated card-level identifier rather than comparing printing IDs directly. The observed `scryfall_id` provides a bridge to Scryfall's printing data and potentially its `oracle_id`; no `oracle_id` was present in the supplied collection card example. Validate the relationship between Moxfield `uniqueCardId` and Scryfall Oracle IDs before using it as the cross-printing key. Handle double-faced cards, tokens and missing IDs explicitly. Whether proxies or non-paper records count as owned is not settled by this spike; preserve those flags until a policy is chosen.

### 5.3 Public deck enumeration endpoint

`GET /v2/decks/search-sfw`

| Query parameter | Tested value | Apparent purpose (inferred unless stated) |
|---|---|---|
| `authorUserNames` | `eriksalt` | Filter by author; successful result |
| `includePinned` | `true` | Include pinned results; exact behavior unknown |
| `showIllegal` | `true` | Include decks not legal in their format |
| `pageNumber` | `1` | Pagination |
| `pageSize` | `100` | Accepted in E3; maximum not established |
| `sortType` | `updated` | Sort by update time |
| `sortDirection` | `descending` | Most recent first |
| `board` | `mainboard` | Likely card-search board selector; untested |

Observed response: `data` (array of deck summaries), `pinned` (type/content not inspected), `pageNumber`, `pageSize`, `totalPages`, `totalResults`. Verified summary fields: `name`, `publicId`, `format`, all strings in the sample. Retain other metadata only after inspecting the full schema.

### 5.4 Public deck contents endpoint

`GET /v3/decks/all/{publicId}` — input is the public deck identifier returned by search. Capture a full fixture before committing to a normalized deck contract. Preserve commanders, mainboard, sideboard and maybeboard separately where present; these are desired Scryfield semantics, not all confirmed fields in the excerpt. Avoid including tokens or unrelated auxiliary card objects in deck counts.

## 6. Pricing and card-data opportunities

The collection response includes prices from multiple vendors. For the observed Zof Consumption printing:

| Provider | Nonfoil | Foil | Observed fields |
|---|---:|---:|---|
| Card Kingdom | $0.35 | $0.49 | `prices.ck`, `prices.ck_foil` |
| CoolStuffInc | $0.29 | $0.49 | `prices.csi`, `prices.csi_foil` |
| Star City Games | $0.29 | $0.39 | `prices.scg`, `prices.scg_foil` |
| ManaPool | $0.15 | $0.15 | `prices.mp`, `prices.mp_foil` |
| Journeys End | $0.45 | $0.30 | `providerPrices.journeysend.nonFoil.retail`, `providerPrices.journeysend.foil.retail` |

Other fields include `usd`, `eur`, `tix`, buylist prices, and some vendor quantity fields. These are observed historical values, not current quotes. Retail interpretation of the abbreviated fields is consistent with their names and frontend configuration but has not been checked against vendor listings. Do not substitute buylist prices (`ck_buy`, etc.) for retail prices. Do not assume buylist quantities indicate retail inventory. Missing values or zero prices need investigation rather than being interpreted as free cards.

Moxfield may supply a convenient pricing integration **if** a general card lookup endpoint can provide equivalent data for cards the user does not own. This is untested. Verify lookup coverage, printing selection, freshness, currency and stock semantics before selecting it as Scryfield's pricing source. The collection response also supplies basic card data and legality, but does not establish coverage of functional tags or EDHREC commander-specific recommendations. Scryfall and EDHREC remain distinct capability requirements.

## 7. Implementation guidance (proposed, not tested)

### Client and configuration

- Implement a small provider adapter using a conventional Python HTTP client (e.g., `httpx`). No browser automation, credentials, session cookies or private-data support are required for the tested scope.
- Configure the username, public collection ID and approved User-Agent. The observed collection owner username can help resolve deck enumeration; check for mismatch if both are configured.
- Use explicit connect/read timeouts and validate HTTP status, content type and expected JSON shape. Treat non-JSON challenge pages, HTTP 403, 429, 404 and network errors as distinct failure conditions; do not convert them into empty successful results. Respect `Retry-After` and approved rate limits; avoid bypassing access restrictions.
- Keep raw upstream data structures out of the MCP contract. Normalize only the fields needed by agents, preserving source identifiers and provenance.

### Collection retrieval and completeness

1. Request page 1 with `pageSize=100` and the observed sorting parameters.
2. Read returned `pageSize`, `pageNumber`, `totalPages`, `totalResults` and `totalOverall`.
3. Fetch remaining pages sequentially with conservative pacing consistent with approved usage.
4. Check page metadata, detect repeated record IDs and reconcile record count and sum of quantities against the reported totals. Detect changes in totals or other evidence of a collection changing during retrieval.
5. Only publish a complete snapshot after checks pass. If pages fail or results change, retain the previous complete cache, mark freshness/completeness accurately and report the problem. Pagination is not demonstrated to provide snapshot isolation; consistent totals alone cannot prove no concurrent changes occurred.
6. Index by validated card identity and aggregate quantities across printings; do not subtract cards assigned to decks.

The first-page experiment indicates that one full refresh for the test collection requires 18 requests at the observed maximum page size. Avoid fetching every page for every ownership question. A cache of the last complete collection, with retrieval timestamp and explicit freshness policy, is a good fit for Scryfield. Cache lifetime and refresh semantics are still product decisions. Respect Moxfield's HTTP caching and usage policies; the observed `private, no-cache` response header warrants confirming permitted local storage rather than assuming unrestricted caching.

### Ownership result semantics

Distinguish owned, not owned and unknown. A missing card in a complete validated snapshot can be reported as not owned as of its retrieval timestamp. A missing card in an incomplete or unavailable collection cannot establish non-ownership. Keep stale snapshots distinguishable from current results.

### Deck enumeration and retrieval

Follow response pagination; inspect `pinned` and deduplicate by `publicId` if necessary. Do not deduplicate by deck name. Fetch individual deck contents only when required. Validate board structures and compare counts against the Moxfield UI before exposing normalized deck contents. Store raw fixtures for parser tests, including decks with multiple commanders, maybeboards and tokens when feasible.

## 8. Remaining verification work

| Test / question | Status | Acceptance criterion |
|---|---|---|
| Anonymous public collection lookup | Passed | HTTP 200 and JSON without credentials (A) |
| Public visibility in incognito | Passed | Collection visible; ID-bearing API route observed (C) |
| Individual public deck lookup | Passed | HTTP 200; full fixture captured (`boards.<name>.cards`, 12 board keys, top-level `tokens` separate) (F) |
| Public deck enumeration | Passed | Corrected route returns 22 deck summaries; `pinned` overlaps `data` (`overlap=1`) — deduplicate by `publicId` (E3, G) |
| Earlier deck listing route | Failed | HTTP 404 (E); replaced by observed route |
| Collection page size behavior | Passed | Request 2,000, response 100 (D) |
| Full collection retrieval | Passed | All 18 pages fetched in 10.93 s (6.23 MB); 1,760 unique record IDs, 0 duplicates, 1,763 total quantity, 0 drift (H) |
| Cross-printing identity | Mitigated | Test collection had 0 multi-printing cards; normalize via `scryfall_id → oracle_id` rather than relying on `uniqueCardId` (H) |
| Deck listing completeness and pinned behavior | Passed | `pinned` (len 1) duplicates an entry in `data` (len 22, `overlap=1`); mark `pinned=true` and deduplicate by `publicId` (G) |
| Deck board schema and completeness | Passed | `boards.<name>.cards` dict with `quantity`, `finish`, `isProxy`, `card.{scryfall_id, set, cn, isToken}` verified (F) |
| Collection freshness | Pending | Make an ordinary collection change and observe it on subsequent retrieval |
| General retail pricing lookup | Resolved externally | Solved via Card Kingdom's public `api/v2/pricelist` (see `scryfield-retail-pricing-spike.md`) |
| Repeatability and failure handling | Pending | Test during adapter implementation |
| API access approval and usage guidelines | Pending external response | Confirm permitted access, User-Agent, rate limits and caching rules with Moxfield |

Do not repeatedly download the collection while awaiting guidance if unnecessary. The next technical test, once appropriate, should be a paced full-collection fetch that records counts, duplicate IDs, elapsed time and response sizes, and retains raw fixtures locally. No full-fetch performance measurements were made in this spike.

## 9. Scope decisions and residual risk

The user explicitly selected public collections only. Public decks only, read-only operations, no authentication, live retrieval with modest caching and Moxfield as the source of truth are the working V1 integration constraints established in the discussion. Private collection access, account authentication and editing operations are out of scope for this feasibility report.

Core anonymous data access is no longer an untested assumption. Remaining risks concern data correctness, authorized usage and long-term stability of undocumented endpoints. The observed HTTP success is not equivalent to permission or a service-level guarantee. The MCP tool surface can be designed around these demonstrated capabilities, while production integration remains contingent on validation and access guidance.

## 10. References and evidence provenance

Primary evidence for this report is the December 4, 2026 feasibility conversation: user-supplied terminal outputs for A, B, D, E and E3, browser Network URLs for C and E2, and the user's report that API access was requested by email. Response excerpts in this document are selected from those outputs; raw response files on the user's machine were not supplied or independently inspected. No new live requests were made to prepare this report.

Earlier research identified the following community implementation references. They are useful starting points, not official API documentation; their current contents were not re-verified for this report:

- [MTG Collection Tracker](https://github.com/mirkwoodrunner/mtg-collection-tracker) — public collection retrieval.
- [MTG Deck Upgrader, Moxfield client](https://github.com/NickCross-79/mtg-deck-upgrader-desktop/blob/main/src/lib/moxfield.ts) — alternate collection integration.
- [Moxfield API Python client](https://github.com/Aleqsd/moxfield-api) — deck retrieval examples.
- [Community Moxfield API specification](https://github.com/wildfire111/moxfield_api_docs) — reverse-engineered endpoint reference.
- [j4th MTG MCP service contracts](https://github.com/j4th/mtg-mcp-server/blob/main/docs/SERVICE_CONTRACTS.md) — existing MCP integration.
- [Moxfield public issue tracker, API authentication issue](https://github.com/moxfield/moxfield-public/issues/143) — background on access concerns, not evidence of failure in this public-only spike.

Project scope and ownership semantics derive from the Scryfield project brief and the subsequent public-only scope decision. Implementation guidance in sections 7–9 is proposed based on the observed results, not a description of code already implemented.

---

## 11. Follow-Up Verification Results (Spike 4 — December 4, 2026)

Three remaining technical checks were executed against the same public test data (`User-Agent: Scryfield/0.1`, 0.35 s polite pacing between requests):

### F — Full Individual Deck Fixture (`GET /v3/decks/all/yM27NkNnbEuS-MaCtATNPw`)

- **HTTP 200** for `Aikido Unlimited` (`format: "commander"`, `visibility: "public"`, `bracket: 2`, `autoBracket: 2`).
- Confirmed exact board schema: `boards.<boardName>` is an object containing `count` and `cards` (a dict keyed by Moxfield card ID).
- Observed all 12 board keys: `mainboard` (count 100, 80 distinct entries), `commanders` (1), `sideboard` (0), `maybeboard` (0), `companions` (0), `signatureSpells` (0), `attractions` (0), `stickers` (0), `contraptions` (0), `planes` (0), `schemes` (0), `tokens` (0). Auxiliary tokens (18 items) live in a separate top-level `tokens` array.
- Each card entry includes `quantity`, `boardType`, `finish`, `isFoil`, `isAlter`, `isProxy`, and `card.{id, uniqueCardId, scryfall_id, name, set, cn, isToken}` — confirming `set` and `cn` are directly available for Moxfield Bulk Edit formatting.

### G — Deck Enumeration & `pinned` Inspection (`GET /v2/decks/search-sfw`)

- **HTTP 200**, `totalResults: 22`, `data` length `22`, `pinned` is a `list` of length `1`, with **`overlap = 1`** against `data` (`publicId` match).
- **Finding:** `pinned` entries **duplicate** entries already present in `data`. Clients MUST deduplicate by `publicId` and mark `pinned: true` on the matching summary rather than concatenating `pinned + data`.
- Confirmed `commanders`, `lastUpdatedAtUtc`, `publicUrl`, `isLegal`, `bracket`, and `visibility` are directly present on each deck summary object.

### H — Full 18-Page Paced Collection Traversal (`GET /v1/collections/search/8I4oZR0GtkK_XnJo4siPuA`)

- **Fetched all 18 pages** (`pageSize=100`, 0.35 s between pages) in **10.93 s**, totaling **6,530,197 bytes (6.23 MB)** uncompressed.
- **Exact reconciliation:** Page 1 reported `totalResults: 1760`, `totalOverall: 1763`; full traversal returned **`1,760` records**, **`1,760` unique record IDs**, **`0` duplicates**, **`1,763` total quantity**, and **zero mid-fetch drift** across all 18 pages.
- Observed `0` records with `isProxy: true` and `0` cards with multiple distinct `scryfall_id` printings in this snapshot. Because multi-printing `uniqueCardId` stability could not be stressed on this dataset alone, Scryfield should normalize collection ownership via **`scryfall_id → oracle_id`** (using Scryfall) rather than assuming `uniqueCardId` is cross-printing stable.

