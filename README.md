# Margin

A personal finance HQ with its own codebase and data store. Outside services
(YNAB, bank CSVs, and later brokerages) plug in as **plugins** that translate
their data into Margin's own models. Nothing in Margin depends on any one
provider, so you can swap or add sources without touching the core.

## Layout

```
margin/
  core/
    models.py      Source-neutral types: Account, Transaction, CategoryBudget, SavingsGoal, Holding
    plugins.py     Plugin contracts (DataSource, PortfolioSource, TradingBroker) + registry
    store.py       Local SQLite store (Margin owns the data)
    guardrails.py  Hard trade limits, enforced in code (speculative accounts only, paper by default)
  plugins/
    ynab.py        Read-only YNAB plugin (REST API, personal access token, plan picking, split transactions)
    csv_import.py  Bank or card CSV exports
  modules/
    budget.py      Monthly summary, overspending, savings-goal pace
  cli.py           `margin sync ...` and `margin report`
```

## Quick start

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"

export YNAB_TOKEN=...        # YNAB > Account Settings > Developer Settings
margin plans                 # list your YNAB plans; the most recently edited is the default
margin sync ynab             # or: margin sync ynab --plan "Plan Name"
margin status                # what was pulled, by month
margin report                # this month's check-in (or --month 2026-11)
margin sync csv --path bank.csv
pytest
```

Data is stored in `~/.margin/margin.db` (override with `--db` or `MARGIN_DB`), so the
commands work from any folder. To always use one YNAB plan, set `YNAB_PLAN="Plan Name"`.
Switching plans clears the old plan's YNAB data so the two never mix.

```bash
```

## Writing a plugin

```python
from margin.core.plugins import register
from margin.core.models import SyncResult

@register("mybank")
class MyBank:
    def sync(self, since=None) -> SyncResult:
        ...  # fetch, then return Margin models
```

## Roadmap

1. Budget and savings HQ (this version): YNAB + CSV plugins, monthly check-in.
2. Retirement monitor: read-only PortfolioSource plugins, benchmark comparison, drift alerts, rebalancing suggestions.
3. Speculative account: TradingBroker plugin, paper trading first, every order through `Guardrails`.
4. Agent layer: Claude reads the store, writes check-ins and market theses, runs on a schedule.
