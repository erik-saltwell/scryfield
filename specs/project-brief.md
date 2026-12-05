# Scryfield — Project Brief

## Purpose

Scryfield is a Python MCP server that gives an LLM agent the Magic: The Gathering data it needs to act as a deck-building co-designer. The motivating insight: an LLM is far more useful for designing and tuning decks when it knows which cards the user actually owns, what their existing decks contain, what cards cost, and what cards fit a strategy or commander.

## Shape

- **Language:** Python.
- **Transport:** stdio. The server runs inline, launched by the MCP client.
- **Data access:** live lookups against each source on demand, with a modest local cache for performance and to be a good netizen. The Moxfield collection is the main candidate for caching.

## Capabilities

| Capability | Source | Example use |
|---|---|---|
| Read the user's card collection | Moxfield | "Which of these cards do I already own?" |
| Read the user's decks | Moxfield | "Let's work on my Twitching Doll deck, I want to…" |
| Card prices | Card Kingdom | "How expensive is that card?" / "Any cards in this list I don't own over $20?" |
| Card details | Scryfall | Oracle text, types, mana cost, etc. |
| Tags on a card | Scryfall Tagger | "What does this card do, functionally?" |
| Cards with a tag | Scryfall | "Find all landfall cards" |
| Commander legality | Scryfall | "Is this card legal in Commander?" |
| Cards recommended for a commander | EDHREC | "What cards work well with this commander?" |

## Settled definitions

- **Owned:** a card is owned if any printing of it appears in the user's Moxfield collection. Cards already used in other decks still count as owned.
- **Price:** Card Kingdom's retail price, meaning what the user would pay to buy the card. Buylist prices are not used.
- **Scryfall tags:** only oracle/function tags, like `landfall`, `ramp` or `sac-outlet`. Art/illustration tags are out of scope.
- **Tag search:** searches every card on Scryfall, not just the user's collection. The agent finds which results the user owns by checking them against the Moxfield collection.

## Usage model

The user and an agent design or revise a deck together in conversation. The server supplies facts (ownership, deck contents, prices, card data, tags, legality, EDHREC suggestions), and the agent does the reasoning and combines results across tools.
