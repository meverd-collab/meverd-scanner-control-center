"""Validated manual-run configuration for the MEVERD Scanner Control Center."""
from __future__ import annotations

from dataclasses import dataclass
import os

EXCHANGES = {
    "ichimoku": ("Binance", "Kifpool", "Bit24", "Bitpin", "Nobitex", "OMPFinex", "Tabdeal", "Wallex"),
    "supertrend": ("Binance", "Kifpool", "Bit24", "Bitpin", "Nobitex", "OMPFinex", "Tabdeal", "Wallex"),
    "gold": ("Kifpool", "Bit24", "Bitpin", "Nobitex", "OMPFinex", "Tabdeal", "Wallex"),
}
DIRECTIONS = {"BUY", "SELL", "BOTH"}


def parse_bool(value: str | None) -> bool:
    return str(value or "false").strip().lower() in {"1", "true", "yes", "on"}


def _parse_exchanges(raw: str | None, supported: tuple[str, ...], scanner: str) -> tuple[str, ...]:
    requested = [part.strip() for part in (raw or "").split(",") if part.strip()]
    if not requested:
        return ()
    by_lower = {name.lower(): name for name in supported}
    unknown = [name for name in requested if name.lower() not in by_lower]
    if unknown:
        raise ValueError(f"Unsupported {scanner} exchange(s): {', '.join(unknown)}")
    normalized = [by_lower[name.lower()] for name in requested]
    if len({name.lower() for name in normalized}) != len(normalized):
        raise ValueError(f"Duplicate exchange in {scanner} selection")
    # Keep a stable order in task generation and reports.
    selected = {name.lower() for name in normalized}
    return tuple(name for name in supported if name.lower() in selected)


@dataclass(frozen=True)
class ScannerSelection:
    enabled: bool
    exchanges: tuple[str, ...]
    direction: str


@dataclass(frozen=True)
class RunConfig:
    ichimoku: ScannerSelection
    supertrend: ScannerSelection
    gold: ScannerSelection
    preflight_only: bool

    @property
    def has_selection(self) -> bool:
        return any(x.enabled for x in (self.ichimoku, self.supertrend, self.gold))


def from_env(env: dict[str, str] | None = None) -> RunConfig:
    e = env if env is not None else os.environ
    crypto_direction = e.get("CRYPTO_DIRECTION", "BOTH").strip().upper()
    gold_direction = e.get("GOLD_DIRECTION", "BUY").strip().upper()
    if crypto_direction not in DIRECTIONS:
        raise ValueError("CRYPTO_DIRECTION must be BUY, SELL, or BOTH")
    if gold_direction not in DIRECTIONS:
        raise ValueError("GOLD_DIRECTION must be BUY, SELL, or BOTH")

    definitions = (
        ("ichimoku", "RUN_ICHIMOKU", "ICHI_EXCHANGES", crypto_direction),
        ("supertrend", "RUN_SUPERTREND", "ST_EXCHANGES", crypto_direction),
        ("gold", "RUN_GOLD", "GOLD_EXCHANGES", gold_direction),
    )
    selections = {}
    for name, run_key, exchange_key, direction in definitions:
        enabled = parse_bool(e.get(run_key))
        exchanges = _parse_exchanges(e.get(exchange_key), EXCHANGES[name], name)
        if enabled and not exchanges:
            raise ValueError(f"{name} repository is selected; provide at least one exchange")
        if not enabled and exchanges:
            raise ValueError(f"{name} exchanges were supplied but its repository is not selected")
        selections[name] = ScannerSelection(enabled, exchanges, direction)

    config = RunConfig(**selections, preflight_only=parse_bool(e.get("PREFLIGHT_ONLY", "false")))
    if not config.has_selection:
        raise ValueError("Select at least one source repository")
    return config
