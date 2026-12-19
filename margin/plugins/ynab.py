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
import ssl
import urllib.error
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


def _ssl_context() -> ssl.SSLContext:
    """Use certifi's CA bundle when installed. python.org builds of Python on
    macOS ship without system certificates, which makes every HTTPS call fail
    with CERTIFICATE_VERIFY_FAILED. An explicit SSL_CERT_FILE still wins."""
    if os.environ.get("SSL_CERT_FILE"):
        return ssl.create_default_context()
    try:
        import certifi
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


def clean_token(raw: str | None) -> str | None:
    """Undo common paste mistakes: whitespace or newlines, wrapping quotes,
    angle brackets, a leading 'Bearer '."""
    if not raw:
        return None
    t = raw.strip().strip("\"'<>").strip()
    if t.lower().startswith("bearer "):
        t = t[7:].strip()
    return t or None


def _http_get(path: str, token: str, params: dict[str, str] | None = None) -> dict[str, Any]:
    url = f"{API}{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=30, context=_ssl_context()) as resp:
            return json.load(resp)["data"]
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise PermissionError(
                f"YNAB rejected the token (401). The token Margin sent is {len(token)} "
                "characters long. Check that YNAB_TOKEN holds the full token from YNAB > "
                "Account Settings > Developer Settings, set in this same terminal window "
                "(run `echo $YNAB_TOKEN` to see it), and that the token wasn't revoked."
            ) from None
        if e.code == 429:
            raise RuntimeError("YNAB rate limit hit (200 requests/hour). Try again later.") from None
        raise


@register("ynab")
class YNABSource:
    """`plan` may be a plan id, a plan name (case-insensitive, partial match
    allowed), or None. With None, the YNAB_PLAN env var is used, and failing
    that the most recently modified plan, since YNAB's own "last-used" plan is
    often a sandbox or test plan."""

    def __init__(self, token: str | None = None, plan: str | None = None,
                 getter: Callable[[str, dict[str, str] | None], dict] | None = None):
        token = clean_token(token or os.environ.get("YNAB_TOKEN"))
        if getter is None and not token:
            raise ValueError("YNAB plugin needs a token (YNAB_TOKEN env var).")
        self.plan = plan or os.environ.get("YNAB_PLAN")
        self._get = getter or (lambda path, params=None: _http_get(path, token, params))
        self.plan_id: str | None = None
        self.plan_name: str | None = None

    def plans(self) -> list[dict[str, Any]]:
        """Plans sorted most recently modified first."""
        plans = self._get("/budgets", None)["budgets"]
        return sorted(plans, key=lambda b: b.get("last_modified_on") or "", reverse=True)

    def resolve_plan(self) -> tuple[str, str]:
        plans = self.plans()
        if not plans:
            raise ValueError("This YNAB token can't see any plans.")
        if not self.plan:
            chosen = plans[0]
        else:
            want = self.plan.strip().lower()
            matches = [b for b in plans if b["id"] == self.plan
                       or b["name"].strip().lower() == want]
            matches = matches or [b for b in plans if want in b["name"].lower()]
            if len(matches) != 1:
                names = ", ".join(repr(b["name"].strip()) for b in plans)
                raise ValueError(f"Plan {self.plan!r} matched {len(matches)} plans. Yours: {names}")
            chosen = matches[0]
        self.plan_id, self.plan_name = chosen["id"], chosen["name"].strip()
        return self.plan_id, self.plan_name

    def _txn(self, t: dict[str, Any], **override: Any) -> Transaction:
        fields = dict(
            id=t["id"], source=self.name, account_id=t["account_id"],
            date=date.fromisoformat(t["date"]), amount_cents=milli_to_cents(t["amount"]),
            payee=t.get("payee_name"), category=t.get("category_name"),
            memo=t.get("memo"), transfer=bool(t.get("transfer_account_id")))
        fields.update(override)
        return Transaction(**fields)

    def sync(self, since: date | None = None) -> SyncResult:
        if not self.plan_id:
            self.resolve_plan()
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
            subs = [st for st in t.get("subtransactions") or [] if not st.get("deleted")]
            if not subs:
                out.transactions.append(self._txn(t))
                continue
            # Split: store each piece under its own category instead of "Split".
            for st in subs:
                out.transactions.append(self._txn(
                    t, id=st["id"], amount_cents=milli_to_cents(st["amount"]),
                    payee=st.get("payee_name") or t.get("payee_name"),
                    category=st.get("category_name"), memo=st.get("memo") or t.get("memo"),
                    transfer=bool(st.get("transfer_account_id"))))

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
