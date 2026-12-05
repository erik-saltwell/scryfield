"""Shared async runtime holding HTTP clients and local caches for Scryfield."""

from __future__ import annotations

import httpx

from scryfield.clients.edhrec import EdhrecClient
from scryfield.clients.http import DEFAULT_TIMEOUT
from scryfield.clients.moxfield import MoxfieldClient
from scryfield.clients.pricing import CardKingdomPricingStore
from scryfield.clients.scryfall import ScryfallClient
from scryfield.clients.tags import OracleTagsStore
from scryfield.collection_store import CollectionStore
from scryfield.config import ScryfieldConfig, load_config


class ScryfieldRuntime:
    """Lifecycle-managed container of Scryfield clients and caches."""

    def __init__(self, *, http_client: httpx.AsyncClient | None = None) -> None:
        self._config = load_config()
        self._owns_http = http_client is None
        self._http = http_client or httpx.AsyncClient(
            timeout=DEFAULT_TIMEOUT,
            headers={
                "User-Agent": self._config.user_agent,
                "Accept": "application/json",
            },
            follow_redirects=True,
        )
        self.scryfall = ScryfallClient(self._http)
        self.tags = OracleTagsStore(self._http, self._config.cache_dir)
        self.pricing = CardKingdomPricingStore(self._http, self._config.cache_dir)
        self.edhrec = EdhrecClient(self._http)
        self.moxfield = MoxfieldClient(self._http)
        self.collections = CollectionStore(self._config.cache_dir)

    @property
    def config(self) -> ScryfieldConfig:
        self._config = load_config()
        return self._config

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()
