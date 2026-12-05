"""Configuration resolution, OS-native persistence, and input normalization."""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from platformdirs import user_cache_dir, user_config_dir

from scryfield import __version__
from scryfield.errors import ValidationError

DEFAULT_USER_AGENT = f"Scryfield/{__version__}"
DEFAULT_PRICING_VENDOR = "cardkingdom"
DEFAULT_PRICING_PROVIDER = "cardkingdom"
DEFAULT_INCLUDE_PROXIES = True
DEFAULT_COLLECTION_TTL_SECONDS = 86400  # 24 hours

FORMAT_ALIASES: dict[str, str] = {
    "edh": "commander",
    "cmd": "commander",
    "cmdr": "commander",
    "cedh": "commander",
    "pdh": "paupercommander",
    "pedh": "paupercommander",
    "std": "standard",
    "mod": "modern",
    "pio": "pioneer",
    "leg": "legacy",
    "vin": "vintage",
    "pau": "pauper",
    "hl": "highlander",
    "canlander": "canadianhighlander",
}

_PUBLIC_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")


def normalize_format(fmt: str | None) -> str | None:
    """Normalize format name and standard aliases (e.g. 'edh' -> 'commander')."""
    if fmt is None:
        return None
    cleaned = fmt.strip().lower().replace(" ", "").replace("-", "")
    if not cleaned:
        return None
    return FORMAT_ALIASES.get(cleaned, cleaned)


def parse_moxfield_collection_id(raw: str) -> str:
    """Extract a public collection ID from a Moxfield browser URL or bare ID.

    Explicitly detects the signed-in private URL (`https://moxfield.com/collection`)
    and provides a clear recovery message.
    """
    text = raw.strip()
    if not text:
        raise ValidationError("Collection URL or ID cannot be empty.")

    if "://" in text or text.lower().startswith(("moxfield.com/", "www.moxfield.com/")):
        url_str = text if "://" in text else f"https://{text}"
        parsed = urlparse(url_str)
        host = (parsed.netloc or "").lower()
        if host not in ("moxfield.com", "www.moxfield.com", "api2.moxfield.com"):
            raise ValidationError(
                f"Expected a Moxfield collection URL (moxfield.com/collection/<id>), got host {host!r}."
            )
        parts = [p for p in parsed.path.split("/") if p]
        # Handle https://moxfield.com/collection (missing public ID)
        if parts == ["collection"] or parts == ["collections"]:
            raise ValidationError(
                "That URL is Moxfield's signed-in personal collection link and does not include a public ID. "
                "On Moxfield, open your collection, make sure it is set to Public, and copy the shareable URL "
                "that includes the ID (e.g., https://moxfield.com/collection/<id>)."
            )
        if len(parts) >= 2 and parts[0] in ("collection", "collections"):
            candidate = parts[1]
            if candidate == "search" and len(parts) >= 3:
                candidate = parts[2]
            if _PUBLIC_ID_RE.match(candidate):
                return candidate
        if len(parts) >= 4 and parts[0] == "v1" and parts[1] == "collections" and parts[2] == "search":
            candidate = parts[3]
            if _PUBLIC_ID_RE.match(candidate):
                return candidate
        raise ValidationError(
            f"Could not extract a public collection ID from {raw!r}. "
            "Expected https://moxfield.com/collection/<id> or a bare collection ID."
        )

    if _PUBLIC_ID_RE.match(text):
        return text
    raise ValidationError(
        f"Invalid Moxfield collection ID {raw!r}. "
        "Provide your public collection URL (https://moxfield.com/collection/<id>) or bare public ID."
    )


def parse_moxfield_deck_id(raw: str) -> str:
    """Extract a Moxfield deck publicId from a public deck URL or bare publicId."""
    text = raw.strip()
    if not text:
        raise ValidationError("Deck ID or URL cannot be empty.")

    if "://" in text or text.lower().startswith(("moxfield.com/", "www.moxfield.com/")):
        url_str = text if "://" in text else f"https://{text}"
        parsed = urlparse(url_str)
        host = (parsed.netloc or "").lower()
        if host not in ("moxfield.com", "www.moxfield.com", "api2.moxfield.com"):
            raise ValidationError(
                f"Expected a Moxfield deck URL (moxfield.com/decks/<id>), got host {host!r}."
            )
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2 and parts[0] == "decks" and _PUBLIC_ID_RE.match(parts[1]):
            return parts[1]
        if len(parts) >= 4 and parts[1] == "decks" and parts[2] == "all" and _PUBLIC_ID_RE.match(parts[3]):
            return parts[3]
        raise ValidationError(
            f"Could not extract a Moxfield deck ID from {raw!r}. "
            "Expected https://moxfield.com/decks/<id> or a bare deck publicId."
        )

    if _PUBLIC_ID_RE.match(text):
        return text
    raise ValidationError(f"Invalid Moxfield deck ID {raw!r}.")


def parse_moxfield_username(raw: str) -> str:
    """Extract a Moxfield username from a profile URL or bare username."""
    text = raw.strip().lstrip("@")
    if not text:
        raise ValidationError("Moxfield username cannot be empty.")

    if "://" in text or text.lower().startswith(("moxfield.com/", "www.moxfield.com/")):
        url_str = text if "://" in text else f"https://{text}"
        parsed = urlparse(url_str)
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2 and parts[0] == "users":
            text = parts[1]
        else:
            raise ValidationError(f"Could not extract a Moxfield username from URL {raw!r}.")

    if not _USERNAME_RE.match(text):
        raise ValidationError(f"Invalid Moxfield username {raw!r}.")
    return text


def _parse_bool_env(val: str | None) -> bool | None:
    if val is None or not val.strip():
        return None
    low = val.strip().lower()
    if low in ("1", "true", "yes", "on"):
        return True
    if low in ("0", "false", "no", "off"):
        return False
    return None


def _parse_int_env(val: str | None) -> int | None:
    if val is None or not val.strip():
        return None
    try:
        parsed = int(val.strip())
        return parsed if parsed >= 0 else None
    except ValueError:
        return None


@dataclass(frozen=True)
class ScryfieldConfig:
    username: str | None
    collection_id: str | None
    user_agent: str
    pricing_vendor: str
    pricing_provider: str
    include_proxies: bool
    collection_ttl_seconds: int
    config_path: Path
    cache_dir: Path
    config_source: Literal["env", "file", "mixed", "unconfigured"]
    env_overrides: tuple[str, ...]

    @property
    def configured(self) -> bool:
        return bool(self.username or self.collection_id)

    @property
    def collection_url(self) -> str | None:
        return f"https://moxfield.com/collection/{self.collection_id}" if self.collection_id else None


def resolve_config_path() -> Path:
    override = os.environ.get("SCRYFIELD_CONFIG_PATH")
    if override and override.strip():
        return Path(override).expanduser()
    return Path(user_config_dir("scryfield")) / "config.json"


def resolve_cache_dir() -> Path:
    override = os.environ.get("SCRYFIELD_CACHE_DIR")
    if override and override.strip():
        return Path(override).expanduser()
    return Path(user_cache_dir("scryfield"))


def load_file_config(config_path: Path) -> dict[str, object]:
    if not config_path.exists():
        return {}
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def load_config() -> ScryfieldConfig:
    """Resolve ScryfieldConfig using precedence: env vars -> config.json -> defaults."""
    config_path = resolve_config_path()
    cache_dir = resolve_cache_dir()
    file_data = load_file_config(config_path)

    env_username = os.environ.get("SCRYFIELD_MOXFIELD_USERNAME") or None
    env_collection = os.environ.get("SCRYFIELD_MOXFIELD_COLLECTION_ID") or None
    env_ua = os.environ.get("SCRYFIELD_USER_AGENT") or None
    env_vendor = os.environ.get("SCRYFIELD_PRICING_VENDOR") or None
    env_provider = os.environ.get("SCRYFIELD_PRICING_PROVIDER") or None
    env_proxies = _parse_bool_env(os.environ.get("SCRYFIELD_INCLUDE_PROXIES"))
    env_ttl = _parse_int_env(os.environ.get("SCRYFIELD_COLLECTION_TTL_SECONDS"))

    env_overrides: list[str] = []
    used_env = False
    used_file = False

    def pick_str(env_val: str | None, env_name: str, file_key: str, default: str | None) -> str | None:
        nonlocal used_env, used_file
        if env_val is not None and env_val.strip():
            env_overrides.append(env_name)
            used_env = True
            return env_val.strip()
        fv = file_data.get(file_key)
        if isinstance(fv, str) and fv.strip():
            used_file = True
            return fv.strip()
        return default

    username = pick_str(env_username, "SCRYFIELD_MOXFIELD_USERNAME", "username", None)
    collection_id = pick_str(env_collection, "SCRYFIELD_MOXFIELD_COLLECTION_ID", "collection_id", None)
    user_agent = pick_str(env_ua, "SCRYFIELD_USER_AGENT", "user_agent", DEFAULT_USER_AGENT) or DEFAULT_USER_AGENT
    pricing_vendor = (
        pick_str(env_vendor, "SCRYFIELD_PRICING_VENDOR", "pricing_vendor", DEFAULT_PRICING_VENDOR)
        or DEFAULT_PRICING_VENDOR
    ).lower()
    pricing_provider = (
        pick_str(env_provider, "SCRYFIELD_PRICING_PROVIDER", "pricing_provider", DEFAULT_PRICING_PROVIDER)
        or DEFAULT_PRICING_PROVIDER
    ).lower()

    if env_proxies is not None:
        include_proxies = env_proxies
        env_overrides.append("SCRYFIELD_INCLUDE_PROXIES")
        used_env = True
    elif isinstance(file_data.get("include_proxies"), bool):
        include_proxies = bool(file_data["include_proxies"])
        used_file = True
    else:
        include_proxies = DEFAULT_INCLUDE_PROXIES

    if env_ttl is not None:
        collection_ttl_seconds = env_ttl
        env_overrides.append("SCRYFIELD_COLLECTION_TTL_SECONDS")
        used_env = True
    elif isinstance(file_data.get("collection_ttl_seconds"), int) and int(file_data["collection_ttl_seconds"]) >= 0:
        collection_ttl_seconds = int(file_data["collection_ttl_seconds"])
        used_file = True
    else:
        collection_ttl_seconds = DEFAULT_COLLECTION_TTL_SECONDS

    if not username and not collection_id and not file_data and not env_overrides:
        source: Literal["env", "file", "mixed", "unconfigured"] = "unconfigured"
    elif used_env and used_file:
        source = "mixed"
    elif used_env:
        source = "env"
    elif used_file:
        source = "file"
    else:
        source = "unconfigured"

    return ScryfieldConfig(
        username=username,
        collection_id=collection_id,
        user_agent=user_agent,
        pricing_vendor=pricing_vendor,
        pricing_provider=pricing_provider,
        include_proxies=include_proxies,
        collection_ttl_seconds=collection_ttl_seconds,
        config_path=config_path,
        cache_dir=cache_dir,
        config_source=source,
        env_overrides=tuple(env_overrides),
    )


def save_file_config(
    config_path: Path,
    *,
    username: str | None,
    collection_id: str | None,
    pricing_vendor: str,
    include_proxies: bool,
    collection_ttl_seconds: int = DEFAULT_COLLECTION_TTL_SECONDS,
    user_agent: str | None = None,
) -> None:
    """Atomically write Scryfield's local config.json file."""
    config_path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, object] = {
        "username": username,
        "collection_id": collection_id,
        "pricing_vendor": pricing_vendor,
        "include_proxies": include_proxies,
        "collection_ttl_seconds": collection_ttl_seconds,
    }
    if user_agent and user_agent != DEFAULT_USER_AGENT:
        payload["user_agent"] = user_agent

    fd, tmp_name = tempfile.mkstemp(dir=str(config_path.parent), prefix=".config.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)
            fh.write("\n")
        os.replace(tmp_name, config_path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
