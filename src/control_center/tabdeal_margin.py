"""Read-only Tabdeal margin market catalogue and symbol classification."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any

API_URL = "https://api1.tabdeal.org/r/api/v1/margin/allAssets"


def normalize_symbol(value: Any) -> str:
    """Normalize common exchange symbol spellings without guessing the asset."""
    text = str(value or "").strip().upper()
    for separator in ("/", "_", "-", " ", ":"):
        text = text.replace(separator, "")
    return "".join(ch for ch in text if ch.isalnum())


def _records(payload: Any) -> list[dict[str, Any]]:
    candidates: list[tuple[int, int, list[dict[str, Any]]]] = []
    preferred = {"assets", "symbols", "data", "result", "rows", "list", "items"}

    def walk(value: Any, path: tuple[str, ...] = ()) -> None:
        if isinstance(value, list):
            if value and all(isinstance(item, dict) for item in value):
                score = sum(3 for part in path if part.lower() in preferred)
                candidates.append((score, len(value), value))
            for index, item in enumerate(value):
                if isinstance(item, (dict, list)):
                    walk(item, path + (str(index),))
        elif isinstance(value, dict):
            for key, item in value.items():
                if isinstance(item, (dict, list)):
                    walk(item, path + (str(key),))
    walk(payload)
    return max(candidates, key=lambda x: (x[0], x[1]))[2] if candidates else []


def fetch_margin_catalogue(timeout: int = 35) -> dict[str, Any]:
    """Fetch once per consolidated run. Failure is represented as unavailable, not NO."""
    fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    request = urllib.request.Request(
        API_URL, headers={"Accept": "application/json",
                          "User-Agent": "MEVERD-Scanner-Control-Center/1.0"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = response.status
            payload = json.loads(response.read().decode("utf-8"))
        records = _records(payload)
        if not records:
            raise ValueError("API response contained no asset records")
        pairs: dict[str, dict[str, Any]] = {}
        for record in records:
            raw_symbol = record.get("symbol")
            tabdeal_symbol = str(record.get("tabdealSymbol") or "")
            normalized = normalize_symbol(raw_symbol)
            if not normalized:
                normalized = normalize_symbol(tabdeal_symbol)
            if not normalized:
                continue
            pair = pairs.setdefault(normalized, {
                "symbol": raw_symbol or tabdeal_symbol,
                "tabdealSymbol": tabdeal_symbol,
                "baseBorrowable": None,
                "quoteBorrowable": None,
                "maxLeverage": record.get("maxLeverage"),
            })
            asset_name = str(record.get("assetName") or "").upper()
            if tabdeal_symbol and "_" in tabdeal_symbol:
                base_asset, quote_asset = tabdeal_symbol.rsplit("_", 1)
                if asset_name == base_asset.upper():
                    pair["baseBorrowable"] = record.get("isBorrowable")
                elif asset_name == quote_asset.upper():
                    pair["quoteBorrowable"] = record.get("isBorrowable")
            if pair.get("maxLeverage") is None:
                pair["maxLeverage"] = record.get("maxLeverage")
        if not pairs:
            raise ValueError("Could not normalize any margin trading symbols")
        return {
            "available": True, "api_url": API_URL, "http_status": status,
            "fetched_at_utc": fetched_at, "symbols": pairs,
            "raw_record_count": len(records), "unique_symbols": len(pairs),
            "error": "",
        }
    except Exception as exc:
        return {
            "available": False, "api_url": API_URL, "http_status": "",
            "fetched_at_utc": fetched_at, "symbols": {},
            "raw_record_count": 0, "unique_symbols": 0,
            "error": f"{type(exc).__name__}: {exc}",
        }


def classify_margin_symbol(symbol: Any, catalogue: dict[str, Any]) -> str:
    if not catalogue or not catalogue.get("available"):
        return "نامشخص"
    return "اهرم‌دار" if normalize_symbol(symbol) in catalogue.get("symbols", {}) else "غیر‌اهرم‌دار"
