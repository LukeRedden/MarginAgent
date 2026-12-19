"""Hard limits that every trade must pass before it reaches a TradingBroker.

These are checked in code, not left to the agent's judgment. Defaults are
deliberately strict; loosen them in config only on purpose.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .models import AccountKind


class TradeBlocked(Exception):
    pass


@dataclass
class Guardrails:
    max_position_pct: float = 0.10        # of the speculative account's value
    max_daily_loss_pct: float = 0.03      # stop trading for the day past this
    approval_above_cents: int = 50_000    # trades over $500 need a human yes
    allowed_symbols: set[str] = field(default_factory=set)  # empty = nothing allowed
    paper_only: bool = True

    def check(self, *, account_kind: AccountKind, symbol: str, order_value_cents: int,
              account_value_cents: int, todays_pnl_cents: int, broker_is_paper: bool,
              human_approved: bool = False) -> None:
        if account_kind is not AccountKind.SPECULATIVE:
            raise TradeBlocked("Margin only trades in accounts marked speculative.")
        if self.paper_only and not broker_is_paper:
            raise TradeBlocked("Live trading is off (paper_only=True).")
        if symbol.upper() not in {s.upper() for s in self.allowed_symbols}:
            raise TradeBlocked(f"{symbol} is not on the allowed list.")
        if account_value_cents <= 0:
            raise TradeBlocked("Account value unknown or zero.")
        if order_value_cents > self.max_position_pct * account_value_cents:
            raise TradeBlocked("Order exceeds the max position size.")
        if -todays_pnl_cents >= self.max_daily_loss_pct * account_value_cents:
            raise TradeBlocked("Daily loss limit reached; trading paused until tomorrow.")
        if order_value_cents > self.approval_above_cents and not human_approved:
            raise TradeBlocked("Order needs your approval.")
