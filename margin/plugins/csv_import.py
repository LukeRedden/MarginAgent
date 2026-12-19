"""CSV plugin: import a bank or card export when there is no API.

Expected columns (case-insensitive): date, amount, and optionally payee,
category, memo, account. Column names can be remapped with `columns=`.
Amounts follow Margin's sign convention: spending negative.
"""
from __future__ import annotations

import csv
import hashlib
from datetime import date, datetime
from pathlib import Path

from ..core.models import SyncResult, Transaction
from ..core.plugins import register

_DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%d/%m/%Y")


def _parse_date(s: str) -> date:
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s.strip(), fmt).date()
        except ValueError:
            pass
    raise ValueError(f"Unrecognized date: {s!r}")


def _parse_cents(s: str) -> int:
    s = s.strip().replace("$", "").replace(",", "")
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    cents = round(float(s) * 100)
    return -cents if neg else cents


@register("csv")
class CSVSource:
    def __init__(self, path: str, account: str = "csv", columns: dict[str, str] | None = None):
        self.path = Path(path)
        self.account = account
        self.columns = {k.lower(): v.lower() for k, v in (columns or {}).items()}

    def _col(self, row: dict[str, str], key: str) -> str | None:
        return row.get(self.columns.get(key, key))

    def sync(self, since: date | None = None) -> SyncResult:
        out = SyncResult()
        with self.path.open(newline="", encoding="utf-8-sig") as f:
            for raw in csv.DictReader(f):
                row = {k.strip().lower(): (v or "") for k, v in raw.items() if k}
                d = _parse_date(self._col(row, "date"))
                if since and d < since:
                    continue
                amount = _parse_cents(self._col(row, "amount"))
                payee = self._col(row, "payee") or None
                key = f"{d}|{amount}|{payee}|{self._col(row, 'memo')}"
                out.transactions.append(Transaction(
                    id=hashlib.sha1(key.encode()).hexdigest()[:16], source=self.name,
                    account_id=self._col(row, "account") or self.account, date=d,
                    amount_cents=amount, payee=payee,
                    category=self._col(row, "category") or None,
                    memo=self._col(row, "memo") or None))
        return out
