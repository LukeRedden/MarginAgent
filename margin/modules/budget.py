"""Budget, spending and savings-goal accountability."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from ..core.models import CategoryBudget, SavingsGoal, Transaction


def month_bounds(d: date) -> tuple[date, date]:
    start = d.replace(day=1)
    end = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
    return start, end


def months_between(a: date, b: date) -> int:
    """Whole months from a's month to b's month (0 if same month or past)."""
    return max(0, (b.year - a.year) * 12 + b.month - a.month)


@dataclass
class GoalStatus:
    goal: SavingsGoal
    pct_complete: float
    needed_per_month_cents: int | None
    on_track: bool | None      # None when the goal has no date or monthly target


@dataclass
class MonthSummary:
    month: date
    income_cents: int = 0
    spending_cents: int = 0
    by_category: dict[str, int] = field(default_factory=dict)
    top_payees: list[tuple[str, int]] = field(default_factory=list)
    overspent: list[CategoryBudget] = field(default_factory=list)
    goals: list[GoalStatus] = field(default_factory=list)

    @property
    def net_cents(self) -> int:
        return self.income_cents - self.spending_cents

    @property
    def savings_rate(self) -> float | None:
        return self.net_cents / self.income_cents if self.income_cents else None


def goal_status(g: SavingsGoal, today: date) -> GoalStatus:
    pct = min(1.0, g.saved_cents / g.target_cents) if g.target_cents else 0.0
    remaining = max(0, g.target_cents - g.saved_cents)
    if g.target_date:
        months_left = months_between(today, g.target_date) + 1
        needed = -(-remaining // months_left)  # ceil
        on_track = None if g.monthly_target_cents is None else g.monthly_target_cents >= needed
        # Without a planned monthly amount, judge on track by linear pace is not
        # possible from a single snapshot; report the required pace instead.
        return GoalStatus(g, pct, needed, on_track if remaining else True)
    if g.monthly_target_cents is not None:
        return GoalStatus(g, pct, g.monthly_target_cents, g.saved_cents >= g.target_cents)
    return GoalStatus(g, pct, None, None)


def summarize(month: date, txns: list[Transaction], budgets: list[CategoryBudget],
              goals: list[SavingsGoal], today: date | None = None) -> MonthSummary:
    today = today or date.today()
    s = MonthSummary(month=month)
    cats: dict[str, int] = defaultdict(int)
    payees: dict[str, int] = defaultdict(int)
    for t in txns:
        if t.transfer:
            continue
        if t.amount_cents > 0 and (t.category in (None, "Inflow: Ready to Assign", "Ready to Assign")):
            s.income_cents += t.amount_cents
            continue
        # Refunds into a spending category reduce that category's spend.
        cats[t.category or "Uncategorized"] -= t.amount_cents
        if t.amount_cents < 0:
            payees[t.payee or "Unknown"] -= t.amount_cents
    s.by_category = dict(sorted(((k, v) for k, v in cats.items() if v), key=lambda kv: -kv[1]))
    s.spending_cents = sum(s.by_category.values())
    s.top_payees = sorted(payees.items(), key=lambda kv: -kv[1])[:5]
    s.overspent = sorted((b for b in budgets if b.available_cents < 0),
                         key=lambda b: b.available_cents)
    s.goals = [goal_status(g, today) for g in goals]
    return s


def money(c: int) -> str:
    sign = "-" if c < 0 else ""
    return f"{sign}${abs(c) / 100:,.2f}"


def render_markdown(s: MonthSummary) -> str:
    lines = [f"# {s.month:%B %Y} money check-in", ""]
    rate = f"{s.savings_rate:.0%}" if s.savings_rate is not None else "n/a"
    lines += [f"Income {money(s.income_cents)}, spending {money(s.spending_cents)}, "
              f"net {money(s.net_cents)} (savings rate {rate}).", ""]
    if s.by_category:
        lines.append("## Where it went")
        lines += [f"- {k}: {money(v)}" for k, v in list(s.by_category.items())[:10]]
        lines.append("")
    if s.overspent:
        lines.append("## Over plan")
        lines += [f"- {b.category}: over by {money(-b.available_cents)}" for b in s.overspent]
        lines.append("")
    if s.goals:
        lines.append("## Savings goals")
        for gs in s.goals:
            pace = ""
            if gs.needed_per_month_cents is not None:
                pace = f", needs {money(gs.needed_per_month_cents)}/mo"
            flag = {True: " ✅ on track", False: " ⚠️ behind", None: ""}[gs.on_track]
            lines.append(f"- {gs.goal.name}: {gs.pct_complete:.0%} of "
                         f"{money(gs.goal.target_cents)}{pace}{flag}")
        lines.append("")
    return "\n".join(lines)
