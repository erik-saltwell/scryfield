# MTG Deck Manager (Artillect)
- `upload_deck(deck_list: str) → str` – Uploads a decklist.  
- `draw_card(count: int = 1) → str` – Draws cards (default 1).  
- `play_card(card_name: str) → str` – Plays a card from hand.  
- `view_hand() → str` – Lists cards in hand.  
- `view_deck_stats() → str` – Shows counts and top cards in deck.  
- `mulligan(new_hand_size: Optional[int] = None) → str` – Mulligans current hand (new size defaults to current hand size).  
- `sideboard_swap(remove_card: str, add_card: str) → str` – Swap one card from deck with one from sideboard.  
- `reset_game() → str` – Reset deck and hand (shuffle deck).  

# MTG Scryfall API (Artillect)  
- `search_cards(query: str, page_size: int = 5, page: int = 1) → str` – Scryfall search (returns formatted card info).  
- `get_random_card(query: Optional[str] = None) → str` – Fetch a (filtered) random card.  
- `get_card_by_name(name: str, fuzzy: bool = True) → str` – Lookup a card by name (exact or fuzzy).  

# ArcaneMetriX MCP (api.arcanemetrix.com)  
- `analyze_my_deck(deck_id: str) → *` – (Undocumented return) Analyze a saved deck.  
- `bracket_check(decklist: str) → *` – (Undocumented) Check deck bracket compatibility.  
- `card_lookup(card: str) → *` – (Undocumented) Lookup card data.  
- `card_synergy(card: str, with: Optional[str], limit: Optional[int]) → *` – (Undocumented) Find synergies.  
- `deck_analyze(decklist: str) → *` – (Undocumented) Analyze deck features.  
- `get_my_deck(deck_id: str) → *` – (Undocumented) Retrieve a saved deck.  
- `list_my_decks(limit: Optional[int], offset: Optional[int]) → *` – (Undocumented) List user decks.  
- `check_my_collection(cards: List[str]) → *` – (Undocumented) Check owned copies of cards.  
- `my_pod_schedule(pod_id: str) → *` – (Undocumented) Get tournament pod schedule.  
- `suggest_cards(decklist: str, limit: Optional[int], bracket: Optional[str]) → *` – (Undocumented) Suggest cards for deck improvement.  

# MTG Tools – Commander (Landfiller by io.github.obrientt)  
- `build_mana_base(commanderName: str, …) → *` – (Undocumented) Generate a mana base.  
- `change_deck_bracket(deck: str, commander: str, owned: Optional[bool], locked: Optional[bool], …) → *` – (Undocumented) Review/up- or downgrade deck bracket.  
- `delete_collection_plan(id: str, revision: int, …) → *` – (Undocumented) Delete a saved collection plan.  
- `find_replacements(deck: str, commander: str, replaceCard: str, owned: Optional[bool], …) → *` – (Undocumented) Find replacements for a card in a deck.  
- `import_deck(url: str) → *` – (Undocumented) Import deck by URL (Archidekt or Moxfield).  
- `list_collection_plans() → *` – (Undocumented) List saved collection plans.  
- `plan_collection(mode: str, decks: List[str], owned: Optional[bool], planId: Optional[str], …) → *` – (Undocumented) Plan upgrades for multiple decks with shared inventory.  
- `reduce_deck_cost(deck: str, commander: str, owned: Optional[bool], locked: Optional[bool], …) → *` – (Undocumented) Suggest swaps to lower deck cost.  
- `repair_deck(deck: str, commander: str, owned: Optional[bool], locked: Optional[bool], …) → *` – (Undocumented) Fix deck roles/consistency.  
- `save_collection_plan(name: str, input: any, id: Optional[str], …) → *` – (Undocumented) Save/update a collection plan.  
- `search_cards(query: str, sort: Optional[str], limit: Optional[int], colors: Optional[List[str]], …) → {cards, followUp, warnings, alternative, …}` – Search Commander-legal cards; **Returns:** cards list and metadata.  
- `search_commanders(query: str) → *` – (Undocumented) Search commander candidates by name.  
- `upgrade_precon(deck: str, commander: str, owned: Optional[bool], locked: Optional[bool], …) → *` – (Undocumented) Upgrade a precon deck within budget.  

# Reliquary (reliquary.gg)  
- `search_collection(...) → *` – Search user’s collection (filters; returns cards with location, decks, free quantity, prices).  
- `add_holdings(...) → *` – Add cards to collection (bulk).  
- `update_holding(...) → *` – Update one holding’s attributes.  
- `remove_holding(...) → *` – Delete a holding (dry-run with `confirm:true` to apply).  
- `crack_pack(...) → *` – Add cards from booster-opening (bulk, origin="booster").  
- `where_is(...) → *` – Locate a card by name across holdings (shows location, qty, allocations).  
- `card_detail(...) → *` – Get full oracle data for one card (oracle text, legalities, etc.).  
- `move_holding(...) → *` – Move a holding to a new location (reconcile allocations).  
- `list_sets() → *` – List Magic sets (with per-set owned/total counts).  
- `set_completion(set: str, rarity: Optional[str]) → *` – Show owned vs missing printings in a set/rarity.  
- `collection_value(currency: str = "USD", include_proxies: bool = false) → *` – Total value of collection (by source).  
- `price_history(printing_id: str, currency: str = "USD") → *` – Price history for a card printing.  
- `list_decks() → *` – List all user decks (format, counts, allocation).  
- `create_deck(format: str, name: str, ... ) → *` – Create a new deck (formats: commander, pdh, etc.).  
- `update_deck(...) → *` – Update deck metadata (name, format, commander, etc.).  
- `delete_deck(deck: str) → *` – Delete a deck (dry-run unless `confirm:true`).  
- `add_wants(deck: Optional[str], wants: List[{card, qty, section}]) → *` – Set wantlist items for a deck (or personal).  
- `update_want(want_id: str, quantity: int, section: str) → *` – Change one wantlist entry (qty or section).  
- `replace_card(deck: str, want_id: str, replacement: {card, qty, section}) → *` – Swap one card in decklist for another.  
- `deck_status(deck: str) → *` – Status of each card in a deck (sleeved, staged, etc.).  

# Tomebound (benson-perry)  
- `import_cards(...) → *` – Import cards into collection (CSV/text or Moxfield/Archidekt URL).  
- `export_collection(...) → *` – Export collection as CSV/JSON (Tomebound/Moxfield/ManaBox formats).  
- `create_deck(...) → *` – Create a deck from imported data or URL (with preview).  
- `deck_ownership(deck_name: str or list, decklistText: str or list) → *` – Check physical ownership vs list (buy list).  
- `get_collection_overview() → *` – Get collection summary, recent changes, containers.  
- `query_collection(...) → *` – Query inventory or history with filters (SQL-like syntax).  
- `resolve_printing(query: str) → *` – Resolve card names or IDs to exact printings with pricing.  
- `mutate_inventory(request: object) → *` – Create/edit/move/duplicate/delete inventory, decks, etc. (requires previewToken for large changes).  
- `card_allocation(oracle_id: str, finish: Optional[str], language: Optional[str]) → *` – Owned vs claimed allocation for one printing.  
- `collection_value(source: str) → *` – Total collection value for a source (usd/eur/tix).  
- `card_prices(oracle_id: str, finish: Optional[str]) → *` – Source prices for a printing (owned and unowned).  
- `validate_deck(deck: str or list, format: Optional[str]) → *` – Validate decklist (legalities, singleton, sideboard, etc.).  
- `search(query: str) → *` – Search signed-in collection (returns result IDs and metadata).  
- `fetch(result_id: str or URL) → *` – Fetch details for a collection search result (Deep Research format).  
- `list_mcp_recovery_points() → *` – List saved recovery snapshots.  
- `restore_mcp_recovery_point(recovery_id: str, dryRun: bool) → *` – Restore a snapshot (dry-run or apply).  
- `undo_last_mcp_change() → *` – Undo the last MCP change (with safety check).  

# MTG Sim (GeminiGeorge22)  
- `mtg_deck_check(decklist: str, format: Optional[str]) → object` – Validate deck (format legality, color identity, mana curve, color sources).  
- `mtg_draw_odds(cards: List[str], min: Optional[int], card: Optional[str], turn: Optional[int], …) → object` – Compute exact draw odds by turn.  
- `mtg_goldfish(decklist: str, keep: Optional[bool], seed: Optional[int], tags: Optional[List[str]], …) → object` – Monte Carlo goldfish/mulligan sim (up to 20k games).  
- `mtg_land_count(lands: int, colors: List[str], format: Optional[str], on_play: bool, …) → object` – Calculate needed land count and colored sources.  
- `mtg_opening_hand_odds(cards: List[str], format: Optional[str]) → object` – Odds one of given cards is in opening hand (free tool).  

# MTG Commander MCP (GrooGruxKing27)  
- `edhrec_commander_recommendations(commander: str, themes: Optional[List[str]]) → *` – Top EDHRec cards for a commander by category.  
- `edhrec_commander_combos(commander: str) → *` – Popular combos for a commander (with popularity %).  
- `edhrec_commander_themes() → *` – Available EDHRec archetypes/themes.  
- `edhrec_top_cards(period: str) → *` – Top EDH cards (year/month/week).  
- `edhrec_search_commanders(colors: Optional[List[str]]) → *` – Search commanders by color identity.  
- `spellbook_combos(card: str, colors: Optional[str]) → *` – Find Commander Spellbook combos involving a card and/or colors.  
- `scryfall_card(name: str) → *` – Full card data from Scryfall (oracle text, types, prices, etc.).  
- `scryfall_search(query: str) → *` – Search cards via Scryfall syntax.  
- `scryfall_rulings(card: str) → *` – Official rulings for a card.  
- `import_deck(url: str) → *` – Import deck from Archidekt/Moxfield URL.  
- `analyze_deck(source: str) → *` – Import and analyze deck (curve, roles, colors, EDHRec suggestions, bracket report).  
- `build_deck(commander: str, budget: Optional[float], theme: Optional[str]) → *` – Auto-build a Commander deck (with options).  
- `price_deck(decks: List[str]) → *` – Price a deck (TCGPlayer and Card Kingdom; returns costs and availability).  
- `refresh_pricing_data() → *` – Refresh local MTGJSON pricing cache.  
- `pricing_cache_status() → *` – Check MTGJSON cache state (size, age).  
- `import_collection(source: str, persist: bool) → *` – Import collection from Delver Lens/CSV (set as active if `persist=True`).  
- `collection_summary() → *` – Active collection stats (unique count, total qty, USD value, color breakdown, top sets).  
- `compute_card_allocation(decks: List[str]) → *` – For given deck URLs, show cards “committed” vs “free” (flags over-committed).  
- `pull_and_buy_lists(new_deck: str, existing_decks: List[str], include_basics: Optional[bool]) → *` – Given a deck and existing decks, returns a pull list (cards to use from collection) and a priced buy list.  
- `mtg_rules(query: str) → *` – Search the comprehensive MTG rules by keyword or number.  

# Commander Workshop MCP (gregario)  
- `search_cards(...) → *` – Search local catalog (with filters, pagination).  
- `load_collection_snapshot(...) → *` – Import a local collection snapshot.  
- `load_deck(...) → *` – Parse deck text into normalized form (no ownership inference).  
- `search_library(...) → *` – Search physical holdings and allocations.  
- `check_deck(...) → *` – Validate a deck’s construction, legality, and scenario assumptions.  
- `analyze_deck(...) → *` – Report deck structure (curve, roles, packages, etc.).  
- `plan_deck(...) → *` – Find best-fitting deck candidate under given constraints.  
- `compare_decks(...) → *` – Compare decks side-by-side (differences, evidence).  
- `resolve_availability(...) → *` – Find exact owned copies, alternatives, proxies, and shortages (without reserving).  
- `price_purchases(...) → *` – Create a dated snapshot of purchase pricing (itemized, no actual order).  
- `create_fulfillment_plan(...) → *` – Generate pull list, swaps, substitutes, proxies, and purchase plan (fulfillment).  

**Sources:** Official repositories and documentation for each server. Each tool’s parameters and return values are drawn from code or schema; undocumented aspects are noted above.