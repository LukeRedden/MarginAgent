from datetime import date

import pytest

from margin import plugins  # noqa: F401
from margin.core import plugins as registry
from margin.core.guardrails import Guardrails, TradeBlocked
from margin.core.models import AccountKind, SavingsGoal
from margin.core.store import Store
from margin.modules.budget import goal_status, month_bounds, render_markdown, summarize

FAKE_YNAB = {
    "/budgets": {"budgets": [
        {"id": "p0", "name": "Sandbox", "last_modified_on": "2026-12-15T18:58:26Z"},
        {"id": "p1", "name": "Home Budget ", "last_modified_on": "2026-12-18T23:13:07Z"},
    ]},
    "/budgets/p1/accounts": {"accounts": [
        {"id": "a1", "name": "Checking", "type": "checking", "balance": 2500000, "closed": False},
        {"id": "a2", "name": "Visa", "type": "creditCard", "balance": -300000, "closed": False},
        {"id": "a3", "name": "Old", "type": "savings", "balance": 0, "deleted": True},
    ]},
    "/budgets/p1/transactions": {"transactions": [
        {"id": "t1", "account_id": "a1", "date": "2026-12-01", "amount": 4000000,
         "payee_name": "Employer", "category_name": "Inflow: Ready to Assign"},
        {"id": "t2", "account_id": "a2", "date": "2026-12-03", "amount": -125500,
         "payee_name": "Grocer", "category_name": "Groceries"},
        {"id": "t3", "account_id": "a1", "date": "2026-12-05", "amount": -1500000,
         "payee_name": "Landlord", "category_name": "Rent"},
        {"id": "t4", "account_id": "a1", "date": "2026-12-06", "amount": -200000,
         "payee_name": "Transfer : Visa", "category_name": None, "transfer_account_id": "a2"},
        {"id": "t5", "account_id": "a2", "date": "2026-12-07", "amount": 20000,
         "payee_name": "Grocer", "category_name": "Groceries"},
        {"id": "t6", "account_id": "a2", "date": "2026-12-08", "amount": -30000,
         "payee_name": "Target", "category_name": "Split", "subtransactions": [
             {"id": "s1", "amount": -20000, "category_name": "Groceries"},
             {"id": "s2", "amount": -10000, "category_name": "Household"}]},
    ]},
    "/budgets/p1/months/current": {"month": {"month": "2026-12-01", "categories": [
        {"id": "c1", "name": "Groceries", "category_group_id": "g1", "budgeted": 100000,
         "activity": -105500, "balance": -5500},
        {"id": "c2", "name": "Rent", "category_group_id": "g1", "budgeted": 1500000,
         "activity": -1500000, "balance": 0},
        {"id": "c3", "name": "Emergency Fund", "category_group_id": "g2", "budgeted": 50000,
         "activity": 0, "balance": 600000, "goal_type": "TBD", "goal_target": 1000000,
         "goal_target_month": "2027-04-01"},
        {"id": "c4", "name": "Ready to Assign", "category_group_id": "g0", "budgeted": 0,
         "activity": 0, "balance": 0},
    ]}},
    "/budgets/p1/categories": {"category_groups": [
        {"id": "g0", "name": "Internal Master Category"},
        {"id": "g1", "name": "Bills"}, {"id": "g2", "name": "Savings"}]},
}


def fake_get(path, params=None):
    return FAKE_YNAB[path]


@pytest.fixture
def synced(tmp_path):
    store = Store(tmp_path / "t.db")
    src = registry.create("ynab", getter=fake_get)
    store.save(src.sync(), source="ynab", synced_on=date(2026, 12, 19))
    return store


def test_ynab_maps_into_margin_models(synced):
    accts = {a.name: a for a in synced.accounts()}
    assert set(accts) == {"Checking", "Visa"}
    assert accts["Checking"].balance_cents == 250000
    assert accts["Visa"].kind is AccountKind.CREDIT
    assert synced.last_sync("ynab") == date(2026, 12, 19)
    names = {b.category for b in synced.budgets(date(2026, 12, 1))}
    assert "Ready to Assign" not in names


def test_monthly_summary(synced):
    start, end = month_bounds(date(2026, 12, 1))
    s = summarize(start, synced.transactions(start, end), synced.budgets(start),
                  synced.goals(), today=date(2026, 12, 19))
    assert s.income_cents == 400000
    assert s.by_category == {"Rent": 150000, "Groceries": 12550, "Household": 1000}  # refund nets out, transfer ignored, split expanded
    assert [b.category for b in s.overspent] == ["Groceries"]
    (g,) = s.goals
    assert g.needed_per_month_cents == 8000  # $400 left over Dec..Apr = 5 months
    md = render_markdown(s)
    assert "Emergency Fund: 60%" in md and "over by $5.50" in md


def test_goal_on_track_with_monthly_target():
    g = SavingsGoal("x", "t", "Trip", 120000, 0, date(2027, 11, 1), monthly_target_cents=12000)
    assert goal_status(g, date(2026, 12, 1)).on_track is True
    g2 = SavingsGoal("y", "t", "Car", 120000, 0, date(2027, 2, 1), monthly_target_cents=12000)
    assert goal_status(g2, date(2026, 12, 1)).on_track is False


def test_csv_plugin(tmp_path):
    p = tmp_path / "bank.csv"
    p.write_text("Date,Amount,Payee,Category\n12/02/2026,\"(1,200.00)\",Landlord,Rent\n"
                 "2026-12-03,-45.10,Cafe,Dining\n")
    r = registry.create("csv", path=str(p)).sync()
    assert [t.amount_cents for t in r.transactions] == [-120000, -4510]


def test_guardrails_block_by_default():
    g = Guardrails(allowed_symbols={"SPY"})
    base = dict(symbol="SPY", order_value_cents=10000, account_value_cents=1000000,
                todays_pnl_cents=0, broker_is_paper=True)
    g.check(account_kind=AccountKind.SPECULATIVE, **base)
    with pytest.raises(TradeBlocked):
        g.check(account_kind=AccountKind.RETIREMENT, **base)
    with pytest.raises(TradeBlocked):
        g.check(account_kind=AccountKind.SPECULATIVE, **{**base, "broker_is_paper": False})
    with pytest.raises(TradeBlocked):
        g.check(account_kind=AccountKind.SPECULATIVE, **{**base, "symbol": "TSLA"})
    with pytest.raises(TradeBlocked):
        g.check(account_kind=AccountKind.SPECULATIVE, **{**base, "todays_pnl_cents": -30000})


def test_default_plan_is_most_recently_edited_not_last_used():
    src = registry.create("ynab", getter=fake_get)
    assert src.resolve_plan() == ("p1", "Home Budget")


def test_plan_by_name_and_bad_name():
    assert registry.create("ynab", getter=fake_get, plan="home budget").resolve_plan()[0] == "p1"
    assert registry.create("ynab", getter=fake_get, plan="sand").resolve_plan()[0] == "p0"
    with pytest.raises(ValueError, match="Sandbox"):
        registry.create("ynab", getter=fake_get, plan="nope").resolve_plan()


def test_switching_plan_clears_old_rows(tmp_path):
    from margin.core.models import SyncResult, Transaction
    store = Store(tmp_path / "s.db")
    old = SyncResult(transactions=[Transaction("x", "ynab", "a", date(2026, 12, 1), -100)])
    store.save(old, source="ynab", scope="p0")
    store.save(SyncResult(), source="ynab", scope="p1")
    assert store.stats()["transactions"] == 0


def test_cli_without_token_or_data(tmp_path, monkeypatch, capsys):
    from margin.cli import main
    monkeypatch.delenv("YNAB_TOKEN", raising=False)
    db = str(tmp_path / "c.db")
    assert main(["--db", db, "sync", "ynab"]) == 1
    assert "YNAB_TOKEN isn't set" in capsys.readouterr().err
    assert main(["--db", db, "report"]) == 1
    assert "no data yet" in capsys.readouterr().err
    assert main(["--db", db, "status"]) == 0
    assert "Nothing synced yet" in capsys.readouterr().out


def test_clean_token():
    from margin.plugins.ynab import clean_token
    assert clean_token('  "abc123"\n') == "abc123"
    assert clean_token("Bearer abc123") == "abc123"
    assert clean_token("<abc123>") == "abc123"
    assert clean_token("  ") is None


def test_dashboard_renders(synced):
    from margin.modules.dashboard import build_data, render
    data = build_data(synced, today=date(2026, 12, 19))
    (m,) = data["months"]
    assert m["income"] == 400000 and m["overspent"][0]["name"] == "Groceries"
    html = render(data)
    assert "/*__MARGIN_DATA__*/null" not in html and '"Emergency Fund"' in html
