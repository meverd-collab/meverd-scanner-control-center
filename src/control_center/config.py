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


def parse_exchanges(value: str, supported: tuple[str, ...]) -> tuple[str, ...]:
    lookup = {name.casefold(): name for name in supported}
    selected: list[str] = []
    for raw in (value or "").split(","):
        name = raw.strip()
        if not name:
            continue
        canonical = lookup.get(name.casefold())
        if canonical is None:
            raise ValueError(f"Unsupported exchange '{name}'. Supported: {', '.join(supported)}")
        if canonical not in selected:
            selected.append(canonical)
    return tuple(selected)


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
    confirm_live_scans: bool

    @property
    def has_selection(self) -> bool:
        return any(x.enabled for x in (self.ichimoku, self.supertrend, self.gold))


def from_env(env: dict[str, str] | None = None) -> RunConfig:
    e = env if env is not None else os.environ
    selections = {}
    for key in ("ichimoku", "supertrend", "gold"):
        enabled = parse_bool(e.get(f"RUN_{key.upper()}"))
        exchanges = parse_exchanges(e.get(f"{key.upper()}_EXCHANGES", ""), EXCHANGES[key])
        direction = e.get(f"{key.upper()}_DIRECTION", "BOTH").strip().upper()
        if direction not in DIRECTIONS:
            raise ValueError(f"{key.upper()}_DIRECTION must be BUY, SELL, or BOTH")
        if enabled and not exchanges:
            raise ValueError(f"Select at least one {key} exchange")
        selections[key] = ScannerSelection(enabled, exchanges, direction)
    config = RunConfig(**selections, confirm_live_scans=e.get("CONFIRM_LIVE_SCANS", "NO").strip().upper() == "YES")
    if not config.has_selection:
        raise ValueError("Select at least one scanner")
    return config
