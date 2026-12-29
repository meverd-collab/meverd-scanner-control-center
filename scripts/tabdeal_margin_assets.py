#!/usr/bin/env python3
"""Fetch Tabdeal's public read-only margin asset catalogue and export it to Excel."""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

API_URL = "https://api1.tabdeal.org/r/api/v1/margin/allAssets"
OUTPUT_DIR = Path("output")


def fetch_payload() -> tuple[Any, int]:
    request = urllib.request.Request(
        API_URL,
        headers={
            "Accept": "application/json",
            "User-Agent": "MEVERD-Tabdeal-Margin-Assets/1.0",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=35) as response:
            status = response.status
            body = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:2000]
        raise RuntimeError(f"Tabdeal API returned HTTP {exc.code}: {detail}") from exc
    except Exception as exc:
        raise RuntimeError(f"Could not reach Tabdeal API: {type(exc).__name__}: {exc}") from exc

    try:
        return json.loads(body.decode("utf-8")), status
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        preview = body[:1000].decode("utf-8", "replace")
        raise RuntimeError(f"Tabdeal API response was not valid JSON: {preview}") from exc


def find_asset_records(payload: Any) -> list[dict[str, Any]]:
    """Find the most plausible asset list while retaining the complete raw response."""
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
    if candidates:
        return max(candidates, key=lambda item: (item[0], item[1]))[2]
    if isinstance(payload, dict):
        return [payload]
    if isinstance(payload, list):
        return [{"value": item} for item in payload]
    return [{"value": payload}]



def build_pair_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse the two asset rows per margin symbol into one trading-pair row."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        symbol = str(record.get("symbol") or "").strip()
        if symbol:
            grouped.setdefault(symbol, []).append(record)

    pairs: list[dict[str, Any]] = []
    for symbol, rows in sorted(grouped.items()):
        tabdeal_symbol = str(rows[0].get("tabdealSymbol") or "")
        if "_" in tabdeal_symbol:
            base_asset, quote_asset = tabdeal_symbol.rsplit("_", 1)
        else:
            base_asset, quote_asset = "", ""

        base_row = next((row for row in rows if str(row.get("assetName") or "") == base_asset), None)
        quote_row = next((row for row in rows if str(row.get("assetName") or "") == quote_asset), None)
        pairs.append({
            "symbol": symbol,
            "tabdealSymbol": tabdeal_symbol,
            "baseAsset": base_asset,
            "quoteAsset": quote_asset,
            "baseBorrowable": base_row.get("isBorrowable") if base_row else None,
            "quoteBorrowable": quote_row.get("isBorrowable") if quote_row else None,
            "maxLeverage": (base_row or rows[0]).get("maxLeverage"),
            "baseMaxBorrow": base_row.get("userMaxBorrow") if base_row else None,
            "quoteMaxBorrow": quote_row.get("userMaxBorrow") if quote_row else None,
            "shortBorrowFlag": base_row.get("isBorrowable") if base_row else None,
        })
    return pairs


def excel_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def autosize(ws) -> None:
    for column_cells in ws.columns:
        letter = get_column_letter(column_cells[0].column)
        width = min(max(max((len(str(cell.value or "")) for cell in column_cells), default=10) + 2, 12), 55)
        ws.column_dimensions[letter].width = width
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    payload, http_status = fetch_payload()
    records = find_asset_records(payload)
    pairs = build_pair_records(records)

    filename = f"Tabdeal_Margin_All_Assets_{datetime.now(timezone.utc):%Y%m%d_%H%M%S}UTC.xlsx"
    output_path = OUTPUT_DIR / filename

    wb = Workbook()
    summary = wb.active
    summary.title = "Summary"
    summary.append(["Field", "Value"])
    summary_rows = [
        ("Exchange", "Tabdeal"),
        ("Endpoint", API_URL),
        ("HTTP status", http_status),
        ("Fetched at (UTC)", fetched_at),
        ("Extracted asset records", len(records)),
        ("Unique margin symbols", len(pairs)),
        ("Base assets marked borrowable", sum(1 for pair in pairs if pair["shortBorrowFlag"] is True)),
        ("Base assets not marked borrowable", sum(1 for pair in pairs if pair["shortBorrowFlag"] is False)),
        ("Authentication", "Not used; public read-only endpoint"),
        ("Trading actions", "None — GET request only"),
        ("Raw response included", "Yes; see Raw_JSON sheet"),
    ]
    for row in summary_rows:
        summary.append(list(row))

    assets = wb.create_sheet("Margin_Assets")
    all_keys: list[str] = []
    seen: set[str] = set()
    for record in records:
        for key in record:
            key = str(key)
            if key not in seen:
                seen.add(key)
                all_keys.append(key)
    if not all_keys:
        all_keys = ["raw_record"]
    assets.append(all_keys)
    for record in records:
        assets.append([excel_value(record.get(key)) if key != "raw_record" else json.dumps(record, ensure_ascii=False) for key in all_keys])

    pair_sheet = wb.create_sheet("Margin_Pairs")
    pair_headers = [
        "symbol", "tabdealSymbol", "baseAsset", "quoteAsset",
        "baseBorrowable", "quoteBorrowable", "maxLeverage",
        "baseMaxBorrow", "quoteMaxBorrow", "shortBorrowFlag",
    ]
    pair_sheet.append(pair_headers)
    for pair in pairs:
        pair_sheet.append([excel_value(pair.get(key)) for key in pair_headers])

    raw = wb.create_sheet("Raw_JSON")
    raw.append(["Part", "JSON"])
    raw_text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
    chunk_size = 30000
    for index in range(0, len(raw_text), chunk_size):
        raw.append([index // chunk_size + 1, raw_text[index:index + chunk_size]])

    header_fill = PatternFill("solid", fgColor="17365D")
    for ws in (summary, assets, pair_sheet, raw):
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = header_fill
            cell.alignment = Alignment(vertical="center", wrap_text=True)
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
        autosize(ws)
    wb.save(output_path)

    # Keep a machine-readable copy beside the workbook for audit/reprocessing.
    json_path = output_path.with_suffix(".json")
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "status": "SUCCESS",
        "endpoint": API_URL,
        "http_status": http_status,
        "asset_records": len(records),
        "unique_symbols": len(pairs),
        "base_assets_borrowable": sum(1 for pair in pairs if pair["shortBorrowFlag"] is True),
        "workbook": str(output_path),
        "raw_json": str(json_path),
        "authentication_used": False,
        "orders_placed": False,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
