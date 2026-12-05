"""CLI entry point for Scryfield (`scryfield`, `scryfield init`, `scryfield status`)."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from scryfield import __version__
from scryfield.config import (
    load_config,
    parse_moxfield_collection_id,
    parse_moxfield_username,
    save_file_config,
)
from scryfield.errors import ScryfieldError
from scryfield.runtime import ScryfieldRuntime
from scryfield.server import main as run_mcp_server


async def _run_init(collection_url: str | None, username: str | None) -> int:
    rt = ScryfieldRuntime()
    try:
        cfg = rt.config
        print(f"Scryfield v{__version__} Setup")
        print(f"Config file: {cfg.config_path}")
        print()

        raw_col = collection_url
        if raw_col is None and username is None:
            print("Open your public collection on Moxfield and copy the URL from your browser address bar")
            print("(e.g., https://moxfield.com/collection/8I4oZR0GtkK_XnJo4siPuA).")
            print("Press Enter to skip collection setup and configure a username only.")
            raw_col = input("Public Moxfield collection URL (or ID): ").strip() or None

        new_cid = cfg.collection_id
        new_user = cfg.username

        if raw_col:
            new_cid = parse_moxfield_collection_id(raw_col)
            print(f"Verifying public collection {new_cid}...")
            ver = await rt.moxfield.verify_collection(new_cid)
            print(
                f"Verified collection: {ver.record_count} records, {ver.physical_count} total cards "
                f"(owner: {ver.username or 'unknown'})."
            )
            if ver.username:
                new_user = ver.username

        raw_user = username
        if raw_user is None and not new_user:
            raw_user = input("Public Moxfield username: ").strip() or None
        if raw_user:
            parsed_user = parse_moxfield_username(raw_user)
            if new_user and raw_col and parsed_user.lower() != new_user.lower():
                print(
                    f"Error: Collection belongs to {new_user!r}, which conflicts with username {parsed_user!r}.",
                    file=sys.stderr,
                )
                return 1
            new_user = parsed_user

        if not new_cid and not new_user:
            print("No collection URL or username provided; nothing saved.", file=sys.stderr)
            return 1

        if new_user:
            deck_count = await rt.moxfield.count_user_decks(new_user)
            print(f"Verified public decks for {new_user}: {deck_count} deck(s).")

        save_file_config(
            cfg.config_path,
            username=new_user,
            collection_id=new_cid,
            pricing_vendor=cfg.pricing_vendor,
            include_proxies=cfg.include_proxies,
            collection_ttl_seconds=cfg.collection_ttl_seconds,
        )
        print(f"\nSaved configuration to {cfg.config_path}")
        return 0
    except ScryfieldError as exc:
        print(f"Setup failed: {exc}", file=sys.stderr)
        return 1
    finally:
        await rt.aclose()


def _run_status() -> int:
    cfg = load_config()
    rt = ScryfieldRuntime()
    snap = rt.collections.peek_snapshot_meta(cfg.collection_id, ttl_seconds=cfg.collection_ttl_seconds)
    out = {
        "version": __version__,
        "configured": cfg.configured,
        "username": cfg.username,
        "collection_id": cfg.collection_id,
        "collection_url": cfg.collection_url,
        "pricing_vendor": cfg.pricing_vendor,
        "include_proxies": cfg.include_proxies,
        "collection_ttl_seconds": cfg.collection_ttl_seconds,
        "config_path": str(cfg.config_path),
        "cache_dir": str(cfg.cache_dir),
        "config_source": cfg.config_source,
        "collection_snapshot": snap.model_dump() if snap else None,
    }
    print(json.dumps(out, indent=2))
    return 0


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="scryfield", description="Scryfield MTG MCP server & CLI")
    parser.add_argument("--version", action="version", version=f"scryfield {__version__}")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("serve", help="Run the stdio MCP server (default)")
    p_init = sub.add_parser("init", help="Interactively configure your public Moxfield profile")
    p_init.add_argument("--collection-url", default=None, help="Public Moxfield collection URL or ID")
    p_init.add_argument("--username", default=None, help="Public Moxfield username or profile URL")
    sub.add_parser("status", help="Show current Scryfield configuration and cache state")

    args = parser.parse_args(argv)
    if args.command in (None, "serve"):
        run_mcp_server()
    elif args.command == "init":
        raise SystemExit(asyncio.run(_run_init(args.collection_url, args.username)))
    elif args.command == "status":
        raise SystemExit(_run_status())
