"""Scryfield domain errors surfaced as MCP ToolError (isError: true)."""

from __future__ import annotations


class ScryfieldError(Exception):
    """Base actionable error raised by Scryfield adapters and tool handlers."""


class ConfigError(ScryfieldError):
    """Missing, invalid, or conflicting Scryfield configuration."""


class ValidationError(ScryfieldError):
    """Invalid caller input or mismatched pagination cursor."""


class UpstreamError(ScryfieldError):
    """Upstream API error, rate limit, timeout, or unexpected payload."""
