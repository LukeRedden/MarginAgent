"""Source-neutral data models.

Every plugin translates its provider's data into these types, so the rest of
Margin never depends on YNAB, a bank export, or a brokerage format.
Money is stored as integer cents to avoid float rounding.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum


class AccountKind(str, Enum):
    CASH = "cash"              # checking, savings
    CREDIT = "credit"          # credit cards, lines of credit
    LOAN = "loan"
    RETIREMENT = "retirement"  # 401k, IRA: monitor only
    BROKERAGE = "brokerage"    # taxable investing
    SPECULATIVE = "speculative"  # account Margin may trade (with guardrails)
    OTHER = "other"


@dataclass(frozen=True)
class Account:
    id: str
    source: str
    name: str
    kind: AccountKind
    balance_cents: int
    closed: bool = False


@dataclass(frozen=True)
class Transaction:
    id: str
    source: str
    account_id: str
    date: date
    amount_cents: int          # outflows negative, inflows positive
    payee: str | None = None
    category: str | None = None
    memo: str | None = None
    transfer: bool = False     # moves between own accounts are not spending


@dataclass(frozen=True)
class SavingsGoal:
    id: str
    source: str
    name: str
    target_cents: int
    saved_cents: int
    target_date: date | None = None
    monthly_target_cents: int | None = None


@dataclass(frozen=True)
class CategoryBudget:
    """What was planned vs spent for one category in one month."""
    source: str
    month: date                # first day of the month
    category: str
    group: str | None
    assigned_cents: int
    spent_cents: int           # positive number = money spent
    available_cents: int


@dataclass(frozen=True)
class Holding:
    account_id: str
    source: str
    symbol: str
    quantity: float
    market_value_cents: int
    cost_basis_cents: int | None = None
    asset_class: str | None = None   # e.g. us_equity, intl_equity, bonds, cash


@dataclass
class SyncResult:
    accounts: list[Account] = field(default_factory=list)
    transactions: list[Transaction] = field(default_factory=list)
    goals: list[SavingsGoal] = field(default_factory=list)
    budgets: list[CategoryBudget] = field(default_factory=list)
    holdings: list[Holding] = field(default_factory=list)
