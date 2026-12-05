"""End-to-end mocked tests for all 14 Scryfield MCP tools and upstream adapters."""

from __future__ import annotations

import gzip
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from scryfield.clients.edhrec import build_commander_slug
from scryfield.runtime import ScryfieldRuntime
from scryfield.server import create_server

SOL_RING_SF = {
    "id": "83a0f2eb-2f6d-4aaa-b7a9-ea06d5de7eca",
    "oracle_id": "6ad8011d-3471-4369-9d68-b594ccbf24b4",
    "name": "Sol Ring",
    "mana_cost": "{1}",
    "cmc": 1.0,
    "type_line": "Artifact",
    "oracle_text": "{T}: Add {C}{C}.",
    "color_identity": [],
    "keywords": [],
    "legalities": {"commander": "legal", "standard": "not_legal", "legacy": "banned"},
    "set": "c18",
    "collector_number": "222",
}

SOL_RING_PRINT2_SF = {
    **SOL_RING_SF,
    "id": "11111111-1111-1111-1111-111111111111",
    "set": "cmm",
    "collector_number": "410",
}

ZOF_SF = {
    "id": "98496d5b-1519-4f0c-8b46-0a43be643dfb",
    "oracle_id": "22222222-2222-2222-2222-222222222222",
    "name": "Zof Consumption // Zof Bloodbog",
    "cmc": 6.0,
    "type_line": "Sorcery // Land",
    "color_identity": ["B"],
    "keywords": [],
    "legalities": {"commander": "legal", "standard": "not_legal"},
    "set": "znr",
    "collector_number": "132",
    "card_faces": [
        {
            "name": "Zof Consumption",
            "mana_cost": "{4}{B}{B}",
            "type_line": "Sorcery",
            "oracle_text": "Each opponent loses 4 life and you gain 4 life.",
        },
        {
            "name": "Zof Bloodbog",
            "mana_cost": "",
            "type_line": "Land",
            "oracle_text": "Zof Bloodbog enters tapped.\n{T}: Add {B}.",
        },
    ],
}

MULDROTHA_SF = {
    "id": "33333333-3333-3333-3333-333333333333",
    "oracle_id": "44444444-4444-4444-4444-444444444444",
    "name": "Muldrotha, the Gravetide",
    "mana_cost": "{3}{B}{G}{U}",
    "cmc": 6.0,
    "type_line": "Legendary Creature — Elemental Avatar",
    "oracle_text": "During each of your turns, you may play a land and cast a permanent spell of each permanent type from your graveyard.",
    "power": "6",
    "toughness": "6",
    "color_identity": ["B", "G", "U"],
    "keywords": [],
    "legalities": {"commander": "legal"},
    "set": "dom",
    "collector_number": "199",
}

SPORE_FROG_SF = {
    "id": "6d42fd52-34ea-4d1b-80dc-58fb0593bb5b",
    "oracle_id": "97db6c39-e690-49b6-93a6-e51b8dfad10b",
    "name": "Spore Frog",
    "mana_cost": "{G}",
    "cmc": 1.0,
    "type_line": "Creature — Frog",
    "oracle_text": "Sacrifice Spore Frog: Prevent all combat damage that would be dealt this turn.",
    "power": "1",
    "toughness": "1",
    "color_identity": ["G"],
    "keywords": [],
    "legalities": {"commander": "legal"},
    "set": "mh1",
    "collector_number": "180",
}


def _make_oracle_tags_gz() -> bytes:
    records = [
        {
            "object": "tag",
            "id": "tag-parent-sac",
            "slug": "sacrifice-matters",
            "label": "sacrifice matters",
            "type": "oracle",
            "description": "Cards that care about sacrificing permanents.",
            "parent_ids": [],
            "child_ids": ["tag-child-sac"],
            "aliases": ["sac-matters"],
            "taggings": [],  # 0 direct taggings; inherits from child
        },
        {
            "object": "tag",
            "id": "tag-child-sac",
            "slug": "free-sacrifice-outlet",
            "label": "free sacrifice outlet",
            "type": "oracle",
            "description": "Sacrifice permanents with no mana cost.",
            "parent_ids": ["tag-parent-sac"],
            "child_ids": [],
            "aliases": ["sac-outlet"],
            "taggings": [{"oracle_id": SPORE_FROG_SF["oracle_id"], "weight": "strong"}],
        },
        {
            "object": "tag",
            "id": "tag-ramp",
            "slug": "ramp",
            "label": "ramp",
            "type": "oracle",
            "description": "Mana acceleration.",
            "parent_ids": [],
            "child_ids": [],
            "aliases": ["mana-ramp"],
            "taggings": [{"oracle_id": SOL_RING_SF["oracle_id"], "weight": "strong"}],
        },
    ]
    payload = "\n".join(json.dumps(r) for r in records).encode("utf-8")
    return gzip.compress(payload)


def _setup_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCRYFIELD_CONFIG_PATH", str(tmp_path / "config.json"))
    monkeypatch.setenv("SCRYFIELD_CACHE_DIR", str(tmp_path / "cache"))
    for var in (
        "SCRYFIELD_MOXFIELD_USERNAME",
        "SCRYFIELD_MOXFIELD_COLLECTION_ID",
        "SCRYFIELD_INCLUDE_PROXIES",
        "SCRYFIELD_COLLECTION_TTL_SECONDS",
        "SCRYFIELD_PRICING_VENDOR",
    ):
        monkeypatch.delenv(var, raising=False)


async def _call(server: Any, name: str, args: dict[str, Any]) -> dict[str, Any]:
    res = await server.call_tool(name, args)
    # mcp 2.x call_tool returns (content_blocks, structured_dict) or CallToolResult
    if isinstance(res, tuple) and len(res) == 2 and isinstance(res[1], dict):
        return res[1]
    if hasattr(res, "structured_content") and isinstance(res.structured_content, dict):
        return res.structured_content
    raise AssertionError(f"Unexpected call_tool return shape for {name}: {type(res)} {res!r}")


@pytest.mark.asyncio
async def test_mcp_tool_surface_contract(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _setup_env(tmp_path, monkeypatch)
    server = create_server()
    tools = await server.list_tools()
    names = {t.name for t in tools}
    expected = {
        "get_config",
        "configure_profile",
        "list_decks",
        "get_deck",
        "search_collection",
        "check_ownership",
        "refresh_collection",
        "search_cards",
        "get_cards",
        "get_card_tags",
        "search_tags",
        "search_cards_by_tag",
        "get_card_prices",
        "get_commander_recommendations",
    }
    assert names == expected
    assert server.instructions and "untrusted data" in server.instructions

    for tool in tools:
        dumped = tool.model_dump(by_alias=True, exclude_none=True)
        assert "outputSchema" in dumped, f"{tool.name} missing outputSchema"
        assert dumped["inputSchema"].get("additionalProperties") is False, f"{tool.name} missing additionalProperties: false"
        ann = dumped.get("annotations") or {}
        if tool.name == "configure_profile":
            assert ann["readOnlyHint"] is False
        else:
            assert ann["readOnlyHint"] is True
        assert ann["destructiveHint"] is False
        assert ann["idempotentHint"] is True


@pytest.mark.asyncio
async def test_configure_profile_and_get_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _setup_env(tmp_path, monkeypatch)
    cid = "8I4oZR0GtkK_XnJo4siPuA"

    with respx.mock(assert_all_called=False) as router:
        router.get(f"https://api2.moxfield.com/v1/collections/search/{cid}").mock(
            return_value=httpx.Response(
                200,
                json={
                    "totalOverall": 1763,
                    "totalResults": 1760,
                    "totalPages": 18,
                    "isEmpty": False,
                    "user": {"userName": "eriksalt"},
                    "data": [],
                },
            )
        )
        router.get("https://api2.moxfield.com/v2/decks/search-sfw").mock(
            return_value=httpx.Response(
                200,
                json={"totalResults": 22, "totalPages": 1, "pinned": [], "data": []},
            )
        )

        async with httpx.AsyncClient() as http_client:
            rt = ScryfieldRuntime(http_client=http_client)
            server = create_server(runtime=rt)

            c0 = await _call(server, "get_config", {})
            assert c0["configured"] is False
            assert c0["config_source"] == "unconfigured"

            res = await _call(
                server,
                "configure_profile",
                {"collection_url": f"https://moxfield.com/collection/{cid}"},
            )
            assert res["username"] == "eriksalt"
            assert res["collection_id"] == cid
            assert res["verified"]["collection_accessible"] is True
            assert res["verified"]["collection_record_count"] == 1760
            assert res["verified"]["collection_physical_count"] == 1763
            assert res["verified"]["public_deck_count"] == 22

            c1 = await _call(server, "get_config", {})
            assert c1["configured"] is True
            assert c1["username"] == "eriksalt"
            assert c1["config_source"] == "file"


@pytest.mark.asyncio
async def test_moxfield_decks_pinned_dedup_and_get_deck(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _setup_env(tmp_path, monkeypatch)
    monkeypatch.setenv("SCRYFIELD_MOXFIELD_USERNAME", "eriksalt")
    did = "yM27NkNnbEuS-MaCtATNPw"

    with respx.mock(assert_all_called=False) as router:
        deck_summary = {
            "publicId": did,
            "name": "Aikido Unlimited",
            "format": "commander",
            "publicUrl": f"https://moxfield.com/decks/{did}",
            "lastUpdatedAtUtc": "2026-11-13T23:29:15.637Z",
            "createdByUser": {"userName": "eriksalt"},
        }
        router.get("https://api2.moxfield.com/v2/decks/search-sfw").mock(
            return_value=httpx.Response(
                200,
                json={
                    "totalResults": 1,
                    "totalPages": 1,
                    "pinned": [deck_summary],  # duplicate of data[0] as observed in Spike 4
                    "data": [deck_summary],
                },
            )
        )
        router.get(f"https://api2.moxfield.com/v3/decks/all/{did}").mock(
            return_value=httpx.Response(
                200,
                json={
                    "publicId": did,
                    "name": "Aikido Unlimited",
                    "format": "commander",
                    "publicUrl": f"https://moxfield.com/decks/{did}",
                    "lastUpdatedAtUtc": "2026-11-13T23:29:15.637Z",
                    "createdByUser": {"userName": "eriksalt"},
                    "colorIdentity": ["W", "R"],
                    "bracket": 2,
                    "boards": {
                        "mainboard": {
                            "count": 1,
                            "cards": {
                                "k1": {
                                    "quantity": 1,
                                    "finish": "nonFoil",
                                    "card": {
                                        "scryfall_id": SOL_RING_SF["id"],
                                        "name": "Sol Ring",
                                        "set": "c18",
                                        "cn": "222",
                                        "isToken": False,
                                    },
                                }
                            },
                        },
                        "tokens": {
                            "count": 1,
                            "cards": {
                                "tok1": {
                                    "quantity": 1,
                                    "card": {"name": "Treasure", "isToken": True},
                                }
                            },
                        },
                    },
                    "tokens": [{"name": "Treasure", "isToken": True}],
                },
            )
        )
        router.post("https://api.scryfall.com/cards/collection").mock(
            return_value=httpx.Response(200, json={"data": [SOL_RING_SF], "not_found": []})
        )

        async with httpx.AsyncClient() as http_client:
            rt = ScryfieldRuntime(http_client=http_client)
            server = create_server(runtime=rt)

            listed = await _call(server, "list_decks", {"format": "edh", "name_contains": "aikido"})
            assert listed["total_count"] == 1
            assert len(listed["items"]) == 1
            assert listed["items"][0]["pinned"] is True

            deck = await _call(server, "get_deck", {"deck_id": f"https://moxfield.com/decks/{did}"})
            assert deck["deck_id"] == did
            assert "tokens" not in deck["boards"]
            entry = deck["boards"]["mainboard"][0]
            assert entry["oracle_id"] == SOL_RING_SF["oracle_id"]
            assert entry["set_code"] == "c18"
            assert entry["collector_number"] == "222"


@pytest.mark.asyncio
async def test_collection_cross_printing_proxies_and_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setup_env(tmp_path, monkeypatch)
    cid = "8I4oZR0GtkK_XnJo4siPuA"
    monkeypatch.setenv("SCRYFIELD_MOXFIELD_COLLECTION_ID", cid)

    with respx.mock(assert_all_called=False) as router:
        router.get(f"https://api2.moxfield.com/v1/collections/search/{cid}").mock(
            return_value=httpx.Response(
                200,
                json={
                    "totalResults": 2,
                    "totalOverall": 3,
                    "totalPages": 1,
                    "user": {"userName": "eriksalt"},
                    "data": [
                        {
                            "id": "rec1",
                            "quantity": 1,
                            "finish": "nonFoil",
                            "isProxy": False,
                            "card": {"scryfall_id": SOL_RING_SF["id"], "name": "Sol Ring"},
                        },
                        {
                            "id": "rec2",
                            "quantity": 2,
                            "finish": "foil",
                            "isProxy": True,
                            "card": {"scryfall_id": SOL_RING_PRINT2_SF["id"], "name": "Sol Ring"},
                        },
                    ],
                },
            )
        )
        router.post("https://api.scryfall.com/cards/collection").mock(
            side_effect=lambda req: httpx.Response(
                200,
                json={
                    "data": [
                        c
                        for c in (SOL_RING_SF, SOL_RING_PRINT2_SF, SPORE_FROG_SF)
                        if any(
                            ident.get("id") == c["id"]
                            or (ident.get("name") or "").lower() == c["name"].lower()
                            for ident in json.loads(req.content)["identifiers"]
                        )
                    ],
                    "not_found": [],
                },
            )
        )

        async with httpx.AsyncClient() as http_client:
            rt = ScryfieldRuntime(http_client=http_client)
            server = create_server(runtime=rt)

            # Default include_proxies=True aggregates both printings (1 + 2 = 3) under same oracle_id
            own = await _call(
                server,
                "check_ownership",
                {
                    "cards": [{"name": "Sol Ring"}, {"name": "Spore Frog"}],
                    "include_printings": True,
                },
            )
            assert own["snapshot"]["complete"] is True
            assert own["items"][0]["value"]["ownership"] == "owned"
            assert own["items"][0]["value"]["quantity_owned"] == 3
            assert own["items"][0]["value"]["has_proxy"] is True
            assert len(own["items"][0]["value"]["printings"]) == 2
            assert own["items"][1]["value"]["ownership"] == "not_owned"
            assert own["items"][1]["value"]["quantity_owned"] == 0

            # Flipping include_proxies=False counts only non-proxy copy (1)
            monkeypatch.setenv("SCRYFIELD_INCLUDE_PROXIES", "false")
            own2 = await _call(server, "check_ownership", {"cards": [{"name": "Sol Ring"}]})
            assert own2["items"][0]["value"]["quantity_owned"] == 1

            # Offline name_contains search on cached snapshot
            sc = await _call(server, "search_collection", {"name_contains": "sol"})
            assert sc["total_count"] == 1
            assert sc["items"][0]["card"]["oracle_id"] == SOL_RING_SF["oracle_id"]

            # refresh_collection returns fresh snapshot metadata & previous_snapshot_id
            refreshed = await _call(server, "refresh_collection", {})
            assert refreshed["snapshot"]["complete"] is True
            assert refreshed["previous_snapshot_id"] == own["snapshot"]["snapshot_id"]


@pytest.mark.asyncio
async def test_incomplete_snapshot_fail_closed_semantics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setup_env(tmp_path, monkeypatch)
    cid = "incomplete_col_id_123"
    monkeypatch.setenv("SCRYFIELD_MOXFIELD_COLLECTION_ID", cid)

    with respx.mock(assert_all_called=False) as router:
        # Moxfield reports totalResults=10 but only 1 record returned -> incomplete!
        router.get(f"https://api2.moxfield.com/v1/collections/search/{cid}").mock(
            return_value=httpx.Response(
                200,
                json={
                    "totalResults": 10,
                    "totalOverall": 10,
                    "totalPages": 1,
                    "user": {"userName": "eriksalt"},
                    "data": [
                        {
                            "id": "rec1",
                            "quantity": 1,
                            "finish": "nonFoil",
                            "isProxy": False,
                            "card": {"scryfall_id": SOL_RING_SF["id"], "name": "Sol Ring"},
                        }
                    ],
                },
            )
        )
        router.post("https://api.scryfall.com/cards/collection").mock(
            side_effect=lambda req: httpx.Response(
                200,
                json={
                    "data": [
                        c
                        for c in (SOL_RING_SF, SPORE_FROG_SF)
                        if any(
                            ident.get("id") == c["id"]
                            or (ident.get("name") or "").lower() == c["name"].lower()
                            for ident in json.loads(req.content)["identifiers"]
                        )
                    ],
                    "not_found": [],
                },
            )
        )

        async with httpx.AsyncClient() as http_client:
            rt = ScryfieldRuntime(http_client=http_client)
            server = create_server(runtime=rt)

            own = await _call(
                server,
                "check_ownership",
                {"cards": [{"name": "Sol Ring"}, {"name": "Spore Frog"}]},
            )
            assert own["snapshot"]["complete"] is False
            # Present card establishes ownership, but quantity remains unknown (None)
            assert own["items"][0]["value"]["ownership"] == "owned"
            assert own["items"][0]["value"]["quantity_owned"] is None
            # Absent card in incomplete snapshot MUST be 'unknown', NEVER 'not_owned'!
            assert own["items"][1]["value"]["ownership"] == "unknown"
            assert own["items"][1]["value"]["quantity_owned"] is None


@pytest.mark.asyncio
async def test_scryfall_search_zero_match_404_and_oracle_tags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setup_env(tmp_path, monkeypatch)
    gz_bytes = _make_oracle_tags_gz()

    with respx.mock(assert_all_called=False) as router:
        router.get("https://api.scryfall.com/bulk-data/oracle-tags").mock(
            return_value=httpx.Response(
                200,
                json={
                    "type": "oracle_tags",
                    "updated_at": "2026-12-04T22:00:34Z",
                    "jsonl_download_uri": "https://data.scryfall.io/oracle-tags/test.jsonl.gz",
                },
            )
        )
        router.get("https://data.scryfall.io/oracle-tags/test.jsonl.gz").mock(
            return_value=httpx.Response(200, content=gz_bytes)
        )
        router.get("https://api.scryfall.com/cards/search").mock(
            side_effect=lambda req: (
                httpx.Response(404, json={"code": "not_found", "details": "No cards matched"})
                if req.url.params.get("q") == "cmc=99"
                else httpx.Response(200, json={"total_cards": 1, "has_more": False, "data": [SPORE_FROG_SF]})
            )
        )
        router.post("https://api.scryfall.com/cards/collection").mock(
            return_value=httpx.Response(200, json={"data": [SPORE_FROG_SF], "not_found": []})
        )

        async with httpx.AsyncClient() as http_client:
            rt = ScryfieldRuntime(http_client=http_client)
            server = create_server(runtime=rt)

            # Scryfall 404 zero-match -> clean empty Page (never ToolError)
            empty = await _call(server, "search_cards", {"query": "cmc=99"})
            assert empty["items"] == []
            assert empty["total_count"] == 0
            assert empty["next_cursor"] is None

            # search_tags finds parent tag with descendant card_count=1 and resolves alias
            tags_res = await _call(server, "search_tags", {"query": "sac"})
            slugs = {t["slug"]: t["card_count"] for t in tags_res["items"]}
            assert slugs["sacrifice-matters"] == 1
            assert slugs["free-sacrifice-outlet"] == 1

            # get_card_tags returns oracle tags for Spore Frog
            ct = await _call(server, "get_card_tags", {"cards": [{"name": "Spore Frog"}]})
            assert ct["items"][0]["value"]["tags"][0]["slug"] == "free-sacrifice-outlet"
            assert ct["items"][0]["value"]["complete"] is True

            # search_cards_by_tag resolves alias 'sac-outlet' -> 'free-sacrifice-outlet'
            by_tag = await _call(
                server,
                "search_cards_by_tag",
                {"tags": ["sac-outlet"], "color_identity": ["B", "G"], "format": "edh"},
            )
            assert by_tag["applied_tags"] == ["free-sacrifice-outlet"]
            assert by_tag["items"][0]["name"] == "Spore Frog"

            # Unknown tag fails cleanly with suggestions before hitting Scryfall
            with pytest.raises(Exception) as exc_info:
                await _call(server, "search_cards_by_tag", {"tags": ["sac-outlett"]})
            assert "Unknown Scryfall oracle tag" in str(exc_info.value)


@pytest.mark.asyncio
async def test_card_kingdom_pricing_prefers_in_stock_and_handles_dfc(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setup_env(tmp_path, monkeypatch)

    ck_payload = {
        "meta": {"created_at": "2026-12-04 15:11:12", "base_url": "https://www.cardkingdom.com/"},
        "data": [
            {
                "scryfall_id": SOL_RING_PRINT2_SF["id"],
                "name": "Sol Ring",
                "is_foil": "false",
                "price_retail": "1.50",
                "qty_retail": 0,  # cheaper, but out of stock!
                "price_buy": "0.50",
                "url": "mtg/cmm/sol-ring",
            },
            {
                "scryfall_id": SOL_RING_SF["id"],
                "name": "Sol Ring",
                "is_foil": "false",
                "price_retail": "2.49",
                "qty_retail": 20,  # in stock!
                "price_buy": "0.75",
                "url": "mtg/commander-2018/sol-ring",
            },
            {
                "scryfall_id": ZOF_SF["id"],
                "name": "Zof Consumption",  # front-face only in CK
                "is_foil": "false",
                "price_retail": "0.35",
                "qty_retail": 10,
                "url": "mtg/zendikar-rising/zof-consumption",
            },
        ],
    }

    with respx.mock(assert_all_called=False) as router:
        # Mimic CK's real quirk: Content-Type: text/html with JSON body
        router.get("https://api.cardkingdom.com/api/v2/pricelist").mock(
            return_value=httpx.Response(
                200,
                headers={"Content-Type": "text/html; charset=utf-8"},
                content=json.dumps(ck_payload).encode("utf-8"),
            )
        )
        router.post("https://api.scryfall.com/cards/collection").mock(
            return_value=httpx.Response(200, json={"data": [SOL_RING_SF, ZOF_SF], "not_found": []})
        )

        async with httpx.AsyncClient() as http_client:
            rt = ScryfieldRuntime(http_client=http_client)
            server = create_server(runtime=rt)

            prices = await _call(
                server,
                "get_card_prices",
                {"cards": [{"name": "Sol Ring"}, {"name": "Zof Consumption // Zof Bloodbog"}]},
            )
            # Prefers in-stock $2.49 over out-of-stock $1.50
            sol_q = prices["items"][0]["value"]["quote"]
            assert sol_q["amount"] == 2.49
            assert sol_q["availability"] == "in_stock"
            assert sol_q["url"] == "https://www.cardkingdom.com/mtg/commander-2018/sol-ring"

            # DFC front-face lookup works cleanly
            zof_q = prices["items"][1]["value"]["quote"]
            assert zof_q["amount"] == 0.35
            assert zof_q["printing_id"] == ZOF_SF["id"]


@pytest.mark.asyncio
async def test_edhrec_recommendations_and_partner_slug_sorting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setup_env(tmp_path, monkeypatch)
    assert (
        build_commander_slug(["Tymna the Weaver", "Thrasios, Triton Hero"])
        == "thrasios-triton-hero-tymna-the-weaver"
    )
    assert build_commander_slug(["Esika, God of the Tree // The Prismatic Bridge"]) == "esika-god-of-the-tree"

    with respx.mock(assert_all_called=False) as router:
        router.post("https://api.scryfall.com/cards/collection").mock(
            side_effect=lambda req: httpx.Response(
                200,
                json={
                    "data": [
                        c
                        for c in (MULDROTHA_SF, SPORE_FROG_SF)
                        if any(
                            ident.get("id") == c["id"]
                            or (ident.get("name") or "").lower() == c["name"].lower()
                            for ident in json.loads(req.content)["identifiers"]
                        )
                    ],
                    "not_found": [],
                },
            )
        )
        router.get("https://json.edhrec.com/pages/commanders/muldrotha-the-gravetide.json").mock(
            return_value=httpx.Response(
                200,
                json={
                    "panels": {
                        "taglinks": [{"slug": "reanimator", "value": "Reanimator", "count": 1558}]
                    },
                    "container": {
                        "json_dict": {
                            "card": {"name": "Muldrotha, the Gravetide", "num_decks": 25838},
                            "cardlists": [
                                {
                                    "header": "Top Cards",
                                    "tag": "topcards",
                                    "cardviews": [
                                        {
                                            "id": SPORE_FROG_SF["id"],
                                            "name": "Spore Frog",
                                            "synergy": 0.528,
                                            "num_decks": 15319,
                                            "potential_decks": 25838,
                                        }
                                    ],
                                }
                            ],
                        }
                    },
                },
            )
        )

        async with httpx.AsyncClient() as http_client:
            rt = ScryfieldRuntime(http_client=http_client)
            server = create_server(runtime=rt)

            rec = await _call(
                server,
                "get_commander_recommendations",
                {"commanders": [{"name": "Muldrotha, the Gravetide"}]},
            )
            assert rec["total_decks"] == 25838
            assert rec["available_themes"][0]["slug"] == "reanimator"
            assert rec["available_categories"] == ["Top Cards"]
            assert rec["items"][0]["card"]["oracle_id"] == SPORE_FROG_SF["oracle_id"]
            assert rec["items"][0]["synergy"] == 0.528
            assert rec["items"][0]["inclusion_rate"] == pytest.approx(15319 / 25838, abs=1e-4)


def test_stdio_wire_handshake_and_tools_list() -> None:
    """Launch the actual `scryfield` stdio server and verify MCP JSON-RPC initialize + tools/list."""
    proc = subprocess.Popen(
        [sys.executable, "-m", "scryfield"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdin is not None and proc.stdout is not None
    reqs = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "0.1"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    ]
    for r in reqs:
        proc.stdin.write(json.dumps(r) + "\n")
    proc.stdin.flush()
    proc.stdin.close()

    responses = [json.loads(line) for line in proc.stdout if line.strip()]
    proc.wait(timeout=10)
    assert proc.returncode == 0

    init_resp = next(r for r in responses if r.get("id") == 1)["result"]
    assert init_resp["serverInfo"]["name"] == "scryfield"
    assert "untrusted data" in init_resp["instructions"]

    tools = next(r for r in responses if r.get("id") == 2)["result"]["tools"]
    assert len(tools) == 14
    for t in tools:
        assert t["inputSchema"].get("additionalProperties") is False
        assert "outputSchema" in t
        assert "annotations" in t

    # Keep manifest.json in sync with live server tool surface and version
    from scryfield import __version__

    manifest_path = Path(__file__).resolve().parent.parent / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["version"] == __version__
    assert sorted(t["name"] for t in manifest["tools"]) == sorted(t["name"] for t in tools)
