"""Unit tests for configuration, URL parsing, CardRef validation, and pagination cursors."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError as PydanticValidationError

from scryfield.config import (
    load_config,
    normalize_format,
    parse_moxfield_collection_id,
    parse_moxfield_deck_id,
    parse_moxfield_username,
    save_file_config,
)
from scryfield.errors import ValidationError
from scryfield.models import CardRef
from scryfield.pagination import decode_cursor, encode_cursor, make_query_fingerprint, paginate_list


def test_parse_moxfield_collection_id_variants() -> None:
    cid = "8I4oZR0GtkK_XnJo4siPuA"
    assert parse_moxfield_collection_id(cid) == cid
    assert parse_moxfield_collection_id(f"https://moxfield.com/collection/{cid}") == cid
    assert parse_moxfield_collection_id(f"https://www.moxfield.com/collection/{cid}?sort=name") == cid
    assert parse_moxfield_collection_id(f"moxfield.com/collection/{cid}") == cid


def test_parse_moxfield_collection_id_detects_private_nav_url() -> None:
    with pytest.raises(ValidationError) as exc_info:
        parse_moxfield_collection_id("https://moxfield.com/collection")
    msg = str(exc_info.value)
    assert "signed-in personal collection link" in msg
    assert "Public" in msg


def test_parse_moxfield_deck_id_variants() -> None:
    did = "yM27NkNnbEuS-MaCtATNPw"
    assert parse_moxfield_deck_id(did) == did
    assert parse_moxfield_deck_id(f"https://www.moxfield.com/decks/{did}") == did
    assert parse_moxfield_deck_id(f"https://api2.moxfield.com/v3/decks/all/{did}") == did
    with pytest.raises(ValidationError):
        parse_moxfield_deck_id("https://archidekt.com/decks/12345")


def test_parse_moxfield_username_variants() -> None:
    assert parse_moxfield_username("eriksalt") == "eriksalt"
    assert parse_moxfield_username("@eriksalt") == "eriksalt"
    assert parse_moxfield_username("https://moxfield.com/users/eriksalt") == "eriksalt"


def test_normalize_format_aliases() -> None:
    assert normalize_format("EDH") == "commander"
    assert normalize_format("cEDH") == "commander"
    assert normalize_format("pdh") == "paupercommander"
    assert normalize_format("Standard") == "standard"
    assert normalize_format(None) is None


def test_config_precedence_and_atomic_save(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg_file = tmp_path / "config.json"
    cache_dir = tmp_path / "cache"
    monkeypatch.setenv("SCRYFIELD_CONFIG_PATH", str(cfg_file))
    monkeypatch.setenv("SCRYFIELD_CACHE_DIR", str(cache_dir))
    for var in (
        "SCRYFIELD_MOXFIELD_USERNAME",
        "SCRYFIELD_MOXFIELD_COLLECTION_ID",
        "SCRYFIELD_INCLUDE_PROXIES",
        "SCRYFIELD_COLLECTION_TTL_SECONDS",
        "SCRYFIELD_PRICING_VENDOR",
    ):
        monkeypatch.delenv(var, raising=False)

    cfg0 = load_config()
    assert cfg0.configured is False
    assert cfg0.config_source == "unconfigured"
    assert cfg0.include_proxies is True
    assert cfg0.collection_ttl_seconds == 86400

    save_file_config(
        cfg_file,
        username="eriksalt",
        collection_id="8I4oZR0GtkK_XnJo4siPuA",
        pricing_vendor="cardkingdom",
        include_proxies=False,
        collection_ttl_seconds=3600,
    )
    cfg1 = load_config()
    assert cfg1.configured is True
    assert cfg1.config_source == "file"
    assert cfg1.username == "eriksalt"
    assert cfg1.collection_id == "8I4oZR0GtkK_XnJo4siPuA"
    assert cfg1.include_proxies is False
    assert cfg1.collection_ttl_seconds == 3600

    monkeypatch.setenv("SCRYFIELD_MOXFIELD_USERNAME", "override_user")
    cfg2 = load_config()
    assert cfg2.config_source == "mixed"
    assert cfg2.username == "override_user"
    assert "SCRYFIELD_MOXFIELD_USERNAME" in cfg2.env_overrides


def test_card_ref_exactly_one_validator() -> None:
    assert CardRef(name="Sol Ring").name == "Sol Ring"
    assert CardRef(oracle_id="abc").oracle_id == "abc"
    assert CardRef(printing_id="xyz").printing_id == "xyz"

    with pytest.raises(PydanticValidationError):
        CardRef()
    with pytest.raises(PydanticValidationError):
        CardRef(name="Sol Ring", oracle_id="abc")


def test_pagination_cursor_binding() -> None:
    items = [f"item-{i}" for i in range(60)]
    p1, c1, total = paginate_list(items, tool_name="t", fingerprint_params={"q": "a"}, limit=25, cursor=None)
    assert len(p1) == 25
    assert total == 60
    assert c1 is not None

    p2, c2, _ = paginate_list(items, tool_name="t", fingerprint_params={"q": "a"}, limit=25, cursor=c1)
    assert len(p2) == 25
    assert p2[0] == "item-25"
    assert c2 is not None

    p3, c3, _ = paginate_list(items, tool_name="t", fingerprint_params={"q": "a"}, limit=25, cursor=c2)
    assert len(p3) == 10
    assert c3 is None

    # Mismatched query fingerprint fails cleanly
    with pytest.raises(ValidationError):
        paginate_list(items, tool_name="t", fingerprint_params={"q": "different"}, limit=25, cursor=c1)

    fp = make_query_fingerprint("t", {"q": "a"})
    assert decode_cursor(encode_cursor(10, fp), fp) == 10
    with pytest.raises(ValidationError):
        decode_cursor("not-valid-base64!!!", fp)
