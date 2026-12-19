"""Command line entry point.

    margin sync ynab                 # pull from YNAB into the local store
    margin sync csv --path bank.csv  # import a CSV export
    margin report [--month 2026-12]  # print the monthly check-in
"""
from __future__ import annotations

import argparse
from datetime import date

from . import plugins  # noqa: F401  (registers built-in plugins)
from .core import plugins as registry
from .core.store import Store
from .modules.budget import month_bounds, render_markdown, summarize


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="margin")
    p.add_argument("--db", default="margin.db")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("sync", help="pull data from a plugin")
    s.add_argument("plugin", choices=registry.available())
    s.add_argument("--path", help="file path (csv plugin)")
    s.add_argument("--full", action="store_true", help="ignore last sync date")

    r = sub.add_parser("report", help="monthly check-in")
    r.add_argument("--month", help="YYYY-MM (default: this month)")

    args = p.parse_args(argv)
    store = Store(args.db)

    if args.cmd == "sync":
        opts = {"path": args.path} if args.path else {}
        src = registry.create(args.plugin, **opts)
        since = None if args.full else store.last_sync(args.plugin)
        result = src.sync(since)
        store.save(result, source=args.plugin)
        print(f"Synced {len(result.transactions)} transactions, {len(result.accounts)} accounts, "
              f"{len(result.goals)} goals from {args.plugin}.")
        return 0

    month = date.fromisoformat(args.month + "-01") if args.month else date.today().replace(day=1)
    start, end = month_bounds(month)
    print(render_markdown(summarize(start, store.transactions(start, end),
                                    store.budgets(start), store.goals())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
