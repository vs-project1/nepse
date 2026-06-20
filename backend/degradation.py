"""Structured degradation events surfaced through the provider-chain meta dict.

A warning is a plain dict: {"code": str, "message": str, "detail": dict}.
`add_warning` appends one and flips meta["degraded"] True.
`ensure_warning_fields` guarantees the stable meta shape.
"""
from typing import Optional

PROVIDER_DETAILS_FAILED = "PROVIDER_DETAILS_FAILED"
PROVIDER_HISTORY_FAILED = "PROVIDER_HISTORY_FAILED"
SERVING_STALE_CACHE = "SERVING_STALE_CACHE"
MARKET_STATUS_UNKNOWN = "MARKET_STATUS_UNKNOWN"
TIMESTAMP_FALLBACK = "TIMESTAMP_FALLBACK"


def ensure_warning_fields(meta: dict) -> dict:
    meta.setdefault("warnings", [])
    meta.setdefault("degraded", False)
    return meta


def add_warning(meta: dict, code: str, message: str, detail: Optional[dict] = None) -> dict:
    ensure_warning_fields(meta)
    meta["warnings"].append({"code": code, "message": message, "detail": detail or {}})
    meta["degraded"] = True
    return meta
