"""Plugin contracts and registry.

A plugin is any class that implements one or more of these protocols:

- DataSource:      read accounts, transactions, budgets, goals (YNAB, CSV, Plaid)
- PortfolioSource: read investment holdings (read-only brokerage access)
- TradingBroker:   place orders. Only ever wired to SPECULATIVE accounts, and
                   always behind margin.core.guardrails.

Register a plugin with @register("name") so it can be enabled from config.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Callable, Protocol, runtime_checkable

from .models import SyncResult


@runtime_checkable
class DataSource(Protocol):
    name: str

    def sync(self, since: date | None = None) -> SyncResult:
        """Return everything changed since `since` (or a full pull if None)."""
        ...


@runtime_checkable
class PortfolioSource(Protocol):
    name: str

    def holdings(self) -> SyncResult:
        ...


@runtime_checkable
class TradingBroker(Protocol):
    name: str
    paper: bool

    def place_order(self, symbol: str, side: str, quantity: float,
                    order_type: str = "market",
                    limit_price: float | None = None) -> dict[str, Any]:
        ...


_REGISTRY: dict[str, Callable[..., Any]] = {}


def register(name: str):
    def wrap(cls):
        _REGISTRY[name] = cls
        cls.name = name
        return cls
    return wrap


def create(name: str, **options: Any):
    try:
        factory = _REGISTRY[name]
    except KeyError:
        raise KeyError(f"No plugin named {name!r}. Known: {sorted(_REGISTRY)}") from None
    return factory(**options)


def available() -> list[str]:
    return sorted(_REGISTRY)
