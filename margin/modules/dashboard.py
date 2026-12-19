"""Builds Margin's dashboard: one self-contained HTML file (no internet, no
server) that opens in the browser. Data is embedded as JSON; charts are drawn
with plain SVG so the page works offline and stays private."""
from __future__ import annotations

import json
from datetime import date
from importlib import resources

from ..core.store import Store
from .budget import goal_status, month_bounds, summarize


def _month_list(store: Store, limit: int = 12) -> list[date]:
    rows = store.db.execute(
        "SELECT DISTINCT substr(date,1,7) m FROM transactions ORDER BY m DESC LIMIT ?", (limit,))
    months = {date.fromisoformat(r["m"] + "-01") for r in rows}
    months |= {date.fromisoformat(m) for m in store.stats()["budget_months"][:limit]}
    return sorted(months, reverse=True)[:limit]


def build_data(store: Store, today: date | None = None) -> dict:
    today = today or date.today()
    goals = store.goals()
    months = []
    for m in _month_list(store):
        start, end = month_bounds(m)
        txns = store.transactions(start, end)
        budgets = store.budgets(start)
        s = summarize(start, txns, budgets, goals, today=today)
        plan = {b.category: b for b in budgets}
        cats = []
        for name, spent in s.by_category.items():
            b = plan.get(name)
            cats.append({"name": name, "spent": spent,
                         "assigned": b.assigned_cents if b else None,
                         "available": b.available_cents if b else None,
                         "group": b.group if b else None})
        payees = {}
        for t in txns:
            if t.amount_cents < 0 and not t.transfer:
                payees.setdefault(t.payee or "Unknown", [0, 0])
                payees[t.payee or "Unknown"][0] -= t.amount_cents
                payees[t.payee or "Unknown"][1] += 1
        recent = [{"date": t.date.isoformat(), "payee": t.payee, "category": t.category,
                   "amount": t.amount_cents}
                  for t in sorted(txns, key=lambda t: t.date, reverse=True)
                  if not t.transfer][:25]
        months.append({
            "month": start.isoformat(), "income": s.income_cents, "spending": s.spending_cents,
            "net": s.net_cents, "savings_rate": s.savings_rate, "categories": cats,
            "overspent": [{"name": b.category, "over": -b.available_cents} for b in s.overspent],
            "payees": sorted(([k, v[0], v[1]] for k, v in payees.items()), key=lambda r: -r[1])[:8],
            "recent": recent,
        })
    goal_rows = []
    for g in goals:
        gs = goal_status(g, today)
        goal_rows.append({"name": g.name, "target": g.target_cents, "saved": g.saved_cents,
                          "pct": gs.pct_complete,
                          "target_date": g.target_date.isoformat() if g.target_date else None,
                          "needed": gs.needed_per_month_cents, "on_track": gs.on_track})
    syncs = store.stats()["syncs"]
    return {"generated": today.isoformat(), "months": months, "goals": goal_rows,
            "last_sync": max((s["last_sync"] for s in syncs), default=None)}


def render(data: dict) -> str:
    template = resources.files("margin.modules").joinpath("dashboard.html").read_text("utf-8")
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return template.replace("/*__MARGIN_DATA__*/null", payload)
