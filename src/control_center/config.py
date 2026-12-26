"""Validated checkbox-based manual-run configuration for the MEVERD Scanner Control Center."""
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


def _selected(env: dict[str, str], prefix: str, supported: tuple[str, ...]) -> tuple[str, ...]:
    selected = tuple(name for name in supported if parse_bool(env.get(f"{prefix}_{name.upper()}")))
    return selected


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

    selections = {
        "ichimoku": ScannerSelection(False, _selected(e, "ICHI", EXCHANGES["ichimoku"]), crypto_direction),
        "supertrend": ScannerSelection(False, _selected(e, "ST", EXCHANGES["supertrend"]), crypto_direction),
        "gold": ScannerSelection(False, _selected(e, "GOLD", EXCHANGES["gold"]), gold_direction),
    }
    selections = {
        key: ScannerSelection(bool(value.exchanges), value.exchanges, value.direction)
        for key, value in selections.items()
    }
    config = RunConfig(**selections, preflight_only=parse_bool(e.get("PREFLIGHT_ONLY", "false")))
    if not config.has_selection:
        raise ValueError("Select at least one exchange checkbox in at least one scanner")
    return config
