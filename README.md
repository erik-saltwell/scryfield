# Scryfield

Give your AI assistant live access to your Magic: The Gathering collection, decks, card rules, functional tags, Card Kingdom prices, and EDHREC recommendations—so you can brew and tune decks together using facts instead of guesswork.

## Problem Solved

You sit down to tune a Commander deck with Claude. You ask for upgrades, and the AI invents text on a card that doesn't exist, recommends a $45 staple you don't own, and has no idea what's already sitting in your binders or your other decks.

Scryfield gives your AI assistant the real facts while keeping you and the AI in charge of the deck-building decisions:

- **Know what you already own:** checks your public Moxfield collection so suggestions prioritize cards you already have on hand (including copies currently in other decks).
- **Work on your real decks:** pulls your public Moxfield decklists cleanly—commanders, mainboard, sideboard, and maybeboard—and preserves exact set/collector printings so you can paste agreed changes straight back into Moxfield's Bulk Edit.
- **Find cards by what they actually *do*:** searches Scryfall's community oracle/functional tags (like `landfall`, `free-sacrifice-outlet`, or `ramp`) and pulls real Oracle text and Commander legality.
- **Check real retail prices & EDHREC synergy:** looks up live in-stock Card Kingdom retail prices (never buylist prices) and EDHREC community recommendations with theme and budget views.

## Demonstration

Here is what a deck-tuning conversation looks like with Scryfield connected:

> **You:** Let's find some Golgari landfall upgrades for my Gitrog Monster deck under $5—tell me which ones I already own and what the rest cost on Card Kingdom.
>
> **Claude:** *(checks your Moxfield decks, searches Scryfall oracle tags for `landfall`, checks your Moxfield collection, and pulls live Card Kingdom retail prices)*
>
> Found 152 Commander-legal Golgari cards tagged `landfall`. Here are the strongest fits for your list under $5:
>
> **Already in your collection**
> - **Tireless Provisioner** — Owned (1 copy). Creates Treasures or Food on every landfall trigger.
> - **Scute Swarm** — Owned (1 copy). Snowballs token count fast once you hit six lands.
>
> **Unowned (in stock at Card Kingdom)**
> - **Lotus Cobra** — **$3.99** (in stock, nonfoil)
> - **Springheart Nantuko** — **$2.49** (in stock, nonfoil)
> - **Rampaging Baloths** — **$0.79** (in stock, nonfoil)
>
> Want to cut 3 cards and add these? If we agree on swaps, I'll format a ready-to-paste Moxfield Bulk Edit block so you can update your deck in one click.

## Before You Start

Scryfield requires **no API keys, no paid API subscriptions, and no passwords**. You only need:

1. **A free [Moxfield](https://www.moxfield.com) account** with your collection (and any decks you want to work on) set to **Public**.
2. **A desktop or local AI app that supports MCP servers**—**[Claude Desktop](https://claude.ai/download)** (free or paid, Mac & Windows) is the easiest option for non-technical players. Local versions of **Claude Code**, **Codex**, **Antigravity**, Cursor, and VS Code also work out of the box.

> **What about ChatGPT or Claude on the web/mobile?**
> Scryfield runs locally on your computer right now, so it needs a desktop MCP app like Claude Desktop. Web-only ChatGPT (`chatgpt.com`) and Claude (`claude.ai`) currently only connect to hosted remote servers over HTTPS and cannot launch local tools on your computer.

## Installation

### 1. Copy your public Moxfield collection URL

1. Sign in to [Moxfield](https://www.moxfield.com) and open your **Collection**.
2. Make sure your collection's visibility is set to **Public** (or click **Share** to open your public collection link).
3. Copy the URL from your browser's address bar. It should include an ID at the end, like:
   ```text
   https://moxfield.com/collection/AbCdEf123456_XyZ7890wQ
   ```
   *(You don't need any passwords or developer tools—just that public link! If you don't track your collection on Moxfield and only want to work on public decks, your Moxfield username is enough.)*

### 2. Install Scryfield

Choose the option that matches how you use AI:

#### Option A: Claude Desktop — macOS & Windows (Easiest — No Terminal Required)

1. Download the latest **`scryfield-*.mcpb`** file from the [GitHub Releases](https://github.com/erik-saltwell/scryfield/releases) page.
2. Open **Claude Desktop**, click your profile in the bottom-left corner, and choose **Settings**:

   ![Open Claude Desktop Settings from the bottom-left profile menu](images/01-claude-settings.png)

3. In the Settings window, click **Desktop app** in the left sidebar:

   ![Select Desktop app in the Settings sidebar](images/02-claude-desktop-app.png)

4. Scroll down to **Extensions** and click **Manage**:

   ![Scroll to Extensions and click Manage](images/03-claude-manage-extensions.png)

5. **Drag and drop** the downloaded `scryfield-*.mcpb` file onto **"Drag .MCPB or .DXT files here to install"** (or double-click the `.mcpb` file):

   ![Drag the scryfield .mcpb file into the Extensions area to install](images/04-claude-drag-mcpb.png)

Claude Desktop installs Scryfield and its Python runtime automatically—no terminal, no JSON editing, and no manual Python setup. *(Because the bundle is unsigned, Claude Desktop will ask you to confirm installation.)*

> **Using Claude Desktop on Linux?** Unofficial Linux builds do not include the native `.mcpb` installer helper. Use **Option B** below and add Scryfield via **Local MCP servers → Edit config** (`claude_desktop_config.json`).

#### Option B: CLI & Developer Tools (Claude Code, Codex, Antigravity, Cursor, VS Code)

1. **Install [uv](https://docs.astral.sh/uv/)** *(skip this step if you already have `uv` installed — it installs Python 3.12+ automatically)*:
   - **macOS / Linux (Terminal):**
     ```sh
     curl -LsSf https://astral.sh/uv/install.sh | sh
     ```
   - **Windows (PowerShell):**
     ```powershell
     powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
     ```
2. **Install Scryfield:**
   ```sh
   uv tool install git+https://github.com/erik-saltwell/scryfield.git
   ```
3. **Register Scryfield with your client:**

   **Claude Code:**
   ```sh
   claude mcp add scryfield -- scryfield
   ```

   **Codex:**
   ```sh
   codex mcp add scryfield -- scryfield
   ```

   **Antigravity CLI (`agy`):**
   ```sh
   agy mcp add scryfield scryfield
   ```
   *(Run `/mcp` inside `agy` to verify connection status; workspace-only config can also be placed in `.agents/mcp_config.json`.)*

   <details>
   <summary>Cursor, VS Code, or manual Claude Desktop JSON config</summary>

   Add to your client's MCP config (`claude_desktop_config.json` via **Settings → Desktop app → Extensions (Manage) → Local MCP servers → Edit config**, or `.vscode/mcp.json` / `~/.cursor/mcp.json`). If the file already has entries, add `"mcpServers"` alongside them rather than replacing the file:

   ```json
   {
     "mcpServers": {
       "scryfield": {
         "command": "scryfield",
         "args": []
       }
     }
   }
   ```
   *(If a GUI app cannot find `scryfield`, replace `"scryfield"` with the full path from `which scryfield` on macOS/Linux or `where.exe scryfield` on Windows.)*
   </details>

*Tip: All local clients share the same `config.json` and cache, so once you set up your Moxfield collection URL in one client, the others pick it up automatically.*

## Getting Started

1. Open a new chat in Claude Desktop and say something like:
   > *"Set up Scryfield with my Moxfield collection: `https://moxfield.com/collection/YOUR_ID_HERE`"*
2. Scryfield checks that the collection is public, automatically discovers your Moxfield username, and saves your setup locally so you never have to enter it again.
   - *(Prefer the terminal? Run `scryfield init` once to do the exact same setup.)*
3. Start brewing! Here are a few prompts to try right away:
   - *"Show me my Commander decks and let's work on my Gitrog Monster list."*
   - *"Find sacrifice outlets I already own that fit in a Golgari deck."*
   - *"What cards does EDHREC recommend for Muldrotha on a budget, and which ones do I still need to buy?"*
   - *"I just added new cards to Moxfield—refresh my collection."*
   - *"Give me a Moxfield Bulk Edit list with our agreed changes so I can paste it into Moxfield."*

### Updating Your Setup or Refreshing Your Collection

- **Just added cards to Moxfield?** Tell your AI *"refresh my collection"* (Scryfield caches your collection locally for 24 hours so ownership checks are instant, and refreshes on demand whenever you ask).
- **Switching collections or checking settings?** Ask *"What Moxfield account is Scryfield using?"* or *"Switch Scryfield to `<new collection URL>`."*
- **Where is my config saved?** Scryfield stores only your public Moxfield username, public collection ID, and preferences (no passwords) in your OS config folder:
  - **Linux:** `~/.config/scryfield/config.json`
  - **macOS:** `~/Library/Application Support/scryfield/config.json`
  - **Windows:** `%APPDATA%\scryfield\config.json`

## Privacy

- **No logins or secrets:** Scryfield never asks for your Moxfield password, cookies, or any API keys.
- **Local storage:** Your public Moxfield username, public collection ID, preferences, and local caches (your collection snapshot, Scryfall's oracle tag catalog, and Card Kingdom's retail pricelist) are stored on your own computer.
- **External requests:** Scryfield makes read-only requests directly from your computer to Moxfield, Scryfall, Card Kingdom, and EDHREC to answer your questions, and returns those facts to your chosen AI app.

## Built With & Data Attribution

- **Python** and the **[Model Context Protocol Python SDK](https://github.com/modelcontextprotocol/python-sdk)** (`mcp` v2).
- **[Moxfield](https://www.moxfield.com)** for your public decks and collection.
- **[Scryfall](https://scryfall.com)** for card rules, legalities, search, and daily Oracle Tags bulk data.
- **[Card Kingdom](https://www.cardkingdom.com)** for live retail pricing and stock availability.
- **[EDHREC](https://edhrec.com)** for Commander recommendations, synergy, and themes.

*Scryfield is unofficial Fan Content permitted under the Wizards of the Coast Fan Content Policy. Not approved/endorsed by Wizards. Portions of the materials used are property of Wizards of the Coast. © Wizards of the Coast LLC.*

## License

[PolyForm Noncommercial License 1.0.0](LICENSE) — free for personal, hobbyist, and non-commercial use.

## Author

Created by [Erik Saltwell](https://eriksaltwell.com).

## Uninstalling

### Claude Desktop

1. Open **Claude Desktop** and go to **Settings → Desktop app → Extensions (Manage)**.
2. Select **Scryfield** and click **Uninstall**.
3. *(If you added Scryfield manually via `claude_desktop_config.json`, click **Edit config** under **Local MCP servers** and remove the `"scryfield"` entry.)*

### CLI & Developer Tools

Remove Scryfield from whichever clients you registered it with, then uninstall the tool:

```sh
# Remove MCP registrations (run whichever apply to you)
claude mcp remove scryfield
codex mcp remove scryfield
agy mcp remove scryfield

# Uninstall the global tool
uv tool uninstall scryfield
```

### Remove Saved Config & Local Caches (Optional)

If you also want to delete your saved Moxfield settings and local card/price caches:

- **Linux:**
  ```sh
  rm -rf ~/.config/scryfield ~/.cache/scryfield
  ```
- **macOS:**
  ```sh
  rm -rf ~/Library/Application\ Support/scryfield ~/Library/Caches/scryfield
  ```
- **Windows (PowerShell):**
  ```powershell
  Remove-Item -Recurse -Force "$env:APPDATA\scryfield", "$env:LOCALAPPDATA\scryfield" -ErrorAction SilentlyContinue
  ```
