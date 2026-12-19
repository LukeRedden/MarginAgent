"""YNAB plugin.

Reads from the YNAB REST API (https://api.ynab.com/v1) with a personal access
token, and maps YNAB's data into Margin's own models. Margin never writes back
to YNAB. Create a token at YNAB > Account Settings > Developer Settings and
put it in the YNAB_TOKEN environment variable.

YNAB amounts are "milliunits" (1000 = 1.00), outflows negative.
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from datetime import date
from typing import Any, Callable

from ..core.models import (Account, AccountKind, CategoryBudget, SavingsGoal,
                           SyncResult, Transaction)
from ..core.plugins import register

API = "https://api.ynab.com/v1"

_KIND = {
    "checking": AccountKind.CASH, "savings": AccountKind.CASH, "cash": AccountKind.CASH,
    "creditCard": AccountKind.CREDIT, "lineOfCredit": AccountKind.CREDIT,
    "mortgage": AccountKind.LOAN, "autoLoan": AccountKind.LOAN,
    "studentLoan": AccountKind.LOAN, "personalLoan": AccountKind.LOAN,
    "medicalDebt": AccountKind.LOAN, "otherDebt": AccountKind.LOAN,
    "otherAsset": AccountKind.OTHER, "otherLiability": AccountKind.OTHER,
}

# Category names YNAB creates itself; not real spending categories.
_INTERNAL_GROUPS = {"Internal Master Category", "Credit Card Payments", "Hidden Categories"}


def milli_to_cents(m: int | None) -> int:
    return round((m or 0) / 10)


def _http_get(path: str, token: str, params: dict[str, str] | None = None) -> dict[str, Any]:
    url = f"{API}{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)["data"]


@register("ynab")
class YNABSource:
    def __init__(self, token: str | None = None, plan_id: str = "last-used",
                 getter: Callable[[str, dict[str, str] | None], dict] | None = None):
        token = token or os.environ.get("YNAB_TOKEN")
        if getter is None and not token:
            raise ValueError("YNAB plugin needs a token (YNAB_TOKEN env var).")
        self.plan_id = plan_id
        self._get = getter or (lambda path, params=None: _http_get(path, token, params))

    def sync(self, since: date | None = None) -> SyncResult:
        base = f"/budgets/{self.plan_id}"
        out = SyncResult()

        for a in self._get(f"{base}/accounts", None)["accounts"]:
            if a.get("deleted"):
                continue
            out.accounts.append(Account(
                id=a["id"], source=self.name, name=a["name"],
                kind=_KIND.get(a["type"], AccountKind.OTHER),
                balance_cents=milli_to_cents(a["balance"]), closed=a.get("closed", False)))

        params = {"since_date": since.isoformat()} if since else None
        for t in self._get(f"{base}/transactions", params)["transactions"]:
            if t.get("deleted"):
                continue
            out.transactions.append(Transaction(
                id=t["id"], source=self.name, account_id=t["account_id"],
                date=date.fromisoformat(t["date"]), amount_cents=milli_to_cents(t["amount"]),
                payee=t.get("payee_name"), category=t.get("category_name"),
                memo=t.get("memo"), transfer=bool(t.get("transfer_account_id"))))

        month = self._get(f"{base}/months/current", None)["month"]
        month_start = date.fromisoformat(month["month"])
        groups = {g["id"]: g["name"] for g in
                  self._get(f"{base}/categories", None)["category_groups"]}
        for c in month["categories"]:
            group = groups.get(c.get("category_group_id"), c.get("category_group_name"))
            if c.get("deleted") or c.get("hidden") or group in _INTERNAL_GROUPS:
                continue
            out.budgets.append(CategoryBudget(
                source=self.name, month=month_start, category=c["name"], group=group,
                assigned_cents=milli_to_cents(c["budgeted"]),
                spent_cents=-milli_to_cents(c["activity"]),
                available_cents=milli_to_cents(c["balance"])))
            if c.get("goal_type") and c.get("goal_target"):
                target_date = c.get("goal_target_month")
                monthly = None
                if c["goal_type"] in ("MF", "NEED"):
                    monthly = milli_to_cents(c["goal_target"])
                out.goals.append(SavingsGoal(
                    id=c["id"], source=self.name, name=c["name"],
                    target_cents=milli_to_cents(c["goal_target"]),
                    saved_cents=milli_to_cents(c["balance"]),
                    target_date=date.fromisoformat(target_date) if target_date else None,
                    monthly_target_cents=monthly))
        return out
