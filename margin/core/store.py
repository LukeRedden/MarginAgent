"""Local SQLite store. Margin owns its data; plugins only feed it."""
from __future__ import annotations

import sqlite3
from dataclasses import asdict
from datetime import date
from pathlib import Path

from .models import (Account, AccountKind, CategoryBudget, SavingsGoal,
                     SyncResult, Transaction)

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
  id TEXT, source TEXT, name TEXT, kind TEXT, balance_cents INTEGER, closed INTEGER,
  PRIMARY KEY (source, id));
CREATE TABLE IF NOT EXISTS transactions (
  id TEXT, source TEXT, account_id TEXT, date TEXT, amount_cents INTEGER,
  payee TEXT, category TEXT, memo TEXT, transfer INTEGER,
  PRIMARY KEY (source, id));
CREATE TABLE IF NOT EXISTS goals (
  id TEXT, source TEXT, name TEXT, target_cents INTEGER, saved_cents INTEGER,
  target_date TEXT, monthly_target_cents INTEGER, PRIMARY KEY (source, id));
CREATE TABLE IF NOT EXISTS budgets (
  source TEXT, month TEXT, category TEXT, grp TEXT, assigned_cents INTEGER,
  spent_cents INTEGER, available_cents INTEGER, PRIMARY KEY (source, month, category));
CREATE TABLE IF NOT EXISTS sync_state (source TEXT PRIMARY KEY, last_sync TEXT);
"""

DATA_TABLES = ("accounts", "transactions", "goals", "budgets")


def _d(v: str | None) -> date | None:
    return date.fromisoformat(v) if v else None


class Store:
    def __init__(self, path: str | Path = "margin.db"):
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        cols = {r["name"] for r in self.db.execute("PRAGMA table_info(sync_state)")}
        if "scope" not in cols:  # added in 0.1.1: which plan/file a source was synced from
            self.db.execute("ALTER TABLE sync_state ADD COLUMN scope TEXT")

    def save(self, r: SyncResult, source: str | None = None, synced_on: date | None = None,
             scope: str | None = None) -> None:
        """Store a sync. `scope` names what was synced (e.g. a YNAB plan id); when it
        differs from the last sync of this source, that source's old rows are dropped
        first so two plans never get mixed together."""
        with self.db:
            if source and scope is not None and self.scope(source) not in (None, scope):
                for table in DATA_TABLES:
                    self.db.execute(f"DELETE FROM {table} WHERE source=?", (source,))
            for a in r.accounts:
                self.db.execute("REPLACE INTO accounts VALUES (?,?,?,?,?,?)",
                                (a.id, a.source, a.name, a.kind.value, a.balance_cents, int(a.closed)))
            for t in r.transactions:
                self.db.execute("REPLACE INTO transactions VALUES (?,?,?,?,?,?,?,?,?)",
                                (t.id, t.source, t.account_id, t.date.isoformat(), t.amount_cents,
                                 t.payee, t.category, t.memo, int(t.transfer)))
            for g in r.goals:
                self.db.execute("REPLACE INTO goals VALUES (?,?,?,?,?,?,?)",
                                (g.id, g.source, g.name, g.target_cents, g.saved_cents,
                                 g.target_date.isoformat() if g.target_date else None,
                                 g.monthly_target_cents))
            for b in r.budgets:
                self.db.execute("REPLACE INTO budgets VALUES (?,?,?,?,?,?,?)",
                                (b.source, b.month.isoformat(), b.category, b.group,
                                 b.assigned_cents, b.spent_cents, b.available_cents))
            if source:
                self.db.execute(
                    "REPLACE INTO sync_state (source, last_sync, scope) VALUES (?,?,?)",
                    (source, (synced_on or date.today()).isoformat(), scope))

    def scope(self, source: str) -> str | None:
        row = self.db.execute("SELECT scope FROM sync_state WHERE source=?", (source,)).fetchone()
        return row["scope"] if row else None

    def stats(self) -> dict:
        """What's in the store, for `margin status`."""
        out = {t: self.db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in DATA_TABLES}
        lo, hi = self.db.execute("SELECT MIN(date), MAX(date) FROM transactions").fetchone()
        out["first_txn"], out["last_txn"] = lo, hi
        out["months"] = self.db.execute(
            "SELECT substr(date,1,7) m, COUNT(*), SUM(amount_cents) FROM transactions "
            "GROUP BY m ORDER BY m DESC LIMIT 6").fetchall()
        out["budget_months"] = [r[0] for r in self.db.execute(
            "SELECT DISTINCT month FROM budgets ORDER BY month DESC")]
        out["syncs"] = [dict(r) for r in self.db.execute("SELECT * FROM sync_state")]
        return out

    def last_sync(self, source: str) -> date | None:
        row = self.db.execute("SELECT last_sync FROM sync_state WHERE source=?", (source,)).fetchone()
        return _d(row["last_sync"]) if row else None

    def accounts(self) -> list[Account]:
        return [Account(r["id"], r["source"], r["name"], AccountKind(r["kind"]),
                        r["balance_cents"], bool(r["closed"]))
                for r in self.db.execute("SELECT * FROM accounts")]

    def transactions(self, start: date, end: date) -> list[Transaction]:
        rows = self.db.execute(
            "SELECT * FROM transactions WHERE date >= ? AND date < ? ORDER BY date",
            (start.isoformat(), end.isoformat()))
        return [Transaction(r["id"], r["source"], r["account_id"], date.fromisoformat(r["date"]),
                            r["amount_cents"], r["payee"], r["category"], r["memo"],
                            bool(r["transfer"])) for r in rows]

    def goals(self) -> list[SavingsGoal]:
        return [SavingsGoal(r["id"], r["source"], r["name"], r["target_cents"], r["saved_cents"],
                            _d(r["target_date"]), r["monthly_target_cents"])
                for r in self.db.execute("SELECT * FROM goals")]

    def budgets(self, month: date) -> list[CategoryBudget]:
        return [CategoryBudget(r["source"], date.fromisoformat(r["month"]), r["category"], r["grp"],
                               r["assigned_cents"], r["spent_cents"], r["available_cents"])
                for r in self.db.execute("SELECT * FROM budgets WHERE month=?", (month.isoformat(),))]
