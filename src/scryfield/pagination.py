"""Opaque, query-bound pagination cursors for Page<T> responses."""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Any

from scryfield.errors import ValidationError


def make_query_fingerprint(tool_name: str, params: dict[str, Any]) -> str:
    """Compute a deterministic short hash binding a cursor to query + ordering + snapshot."""
    canonical = json.dumps({"tool": tool_name, "params": params}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def encode_cursor(offset: int, fingerprint: str) -> str:
    """Encode an integer offset and query fingerprint as an opaque URL-safe cursor."""
    payload = json.dumps({"o": offset, "f": fingerprint}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def decode_cursor(cursor: str | None, expected_fingerprint: str) -> int:
    """Decode and validate a cursor, returning its 0-based offset."""
    if cursor is None:
        return 0
    try:
        pad = "=" * (-len(cursor) % 4)
        raw = base64.urlsafe_b64decode((cursor + pad).encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise TypeError("not an object")
        offset = data.get("o")
        fp = data.get("f")
        if not isinstance(offset, int) or offset < 0 or not isinstance(fp, str):
            raise ValueError("invalid cursor payload")
    except Exception as exc:
        raise ValidationError(f"Invalid pagination cursor: {cursor!r}") from exc

    if fp != expected_fingerprint:
        raise ValidationError(
            "Pagination cursor does not match this query, sort order, or snapshot. "
            "Restart pagination without a cursor."
        )
    return offset


def paginate_list[T](
    items: list[T],
    *,
    tool_name: str,
    fingerprint_params: dict[str, Any],
    limit: int,
    cursor: str | None,
    total_count: int | None = None,
) -> tuple[list[T], str | None, int | None]:
    """Slice an in-memory sequence into a Page<T> triple (slice, next_cursor, total_count)."""
    fp = make_query_fingerprint(tool_name, fingerprint_params)
    offset = decode_cursor(cursor, fp)
    page_items = items[offset : offset + limit]
    next_offset = offset + len(page_items)
    next_cursor = encode_cursor(next_offset, fp) if next_offset < len(items) else None
    resolved_total = len(items) if total_count is None else total_count
    return page_items, next_cursor, resolved_total
