"""Command line entry point.

    margin plans                        # list your YNAB plans
    margin sync ynab [--plan "Name"]    # pull from YNAB into the local store
    margin sync csv --path bank.csv     # import a CSV export
    margin status                       # what's stored, and where
    margin report [--month 2026-12]     # print the monthly check-in
    margin dashboard                    # sync (if YNAB_TOKEN is set) and open the dashboard
    margin export --out data.json       # dashboard data as JSON (used by the web dashboard)

Data lives in ~/.margin/margin.db unless --db or MARGIN_DB says otherwise, so
commands work the same from any folder.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date
from pathlib import Path

from . import plugins  # noqa: F401  (registers built-in plugins)
from .core import plugins as registry
from .core.store import Store
from .modules.budget import month_bounds, render_markdown, summarize


def default_db() -> str:
    return os.environ.get("MARGIN_DB") or str(Path.home() / ".margin" / "margin.db")


def _fail(msg: str) -> int:
    print(f"margin: {msg}", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="margin")
    p.add_argument("--db", default=None, help="database file (default ~/.margin/margin.db)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("sync", help="pull data from a plugin")
    s.add_argument("plugin", choices=registry.available())
    s.add_argument("--path", help="file path (csv plugin)")
    s.add_argument("--plan", help="YNAB plan name or id (default: most recently edited)")
    s.add_argument("--full", action="store_true", help="ignore last sync date")

    sub.add_parser("plans", help="list YNAB plans this token can see")
    sub.add_parser("status", help="show what's in the local store")

    dsh = sub.add_parser("dashboard", help="open the visual dashboard in your browser")
    dsh.add_argument("--no-sync", action="store_true", help="skip pulling fresh data first")
    dsh.add_argument("--no-open", action="store_true", help="write the file but don't open it")

    ex = sub.add_parser("export", help="write dashboard data as JSON")
    ex.add_argument("--out", required=True, help="output file")

    r = sub.add_parser("report", help="monthly check-in")
    r.add_argument("--month", help="YYYY-MM (default: this month)")

    args = p.parse_args(argv)
    db_path = args.db or default_db()
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    needs_token = args.cmd == "plans" or (args.cmd == "sync" and args.plugin == "ynab")
    if needs_token and not os.environ.get("YNAB_TOKEN"):
        return _fail("YNAB_TOKEN isn't set. Create a personal access token in YNAB "
                     "(Account Settings > Developer Settings), then run:\n"
                     "  export YNAB_TOKEN=your-token-here")

    if args.cmd == "plans":
        src = registry.create("ynab")
        for i, b in enumerate(src.plans()):
            mark = "  <- used by default" if i == 0 else ""
            print(f"{b['name'].strip()}  (last edited {(b.get('last_modified_on') or '?')[:10]}){mark}")
        return 0

    store = Store(db_path)

    if args.cmd == "sync":
        opts: dict = {}
        if args.path:
            opts["path"] = args.path
        if args.plan:
            if args.plugin != "ynab":
                return _fail("--plan only applies to the ynab plugin.")
            opts["plan"] = args.plan
        if args.plugin == "csv" and not args.path:
            return _fail("the csv plugin needs --path to a CSV file.")
        try:
            src = registry.create(args.plugin, **opts)
            scope = None
            label = args.plugin
            if args.plugin == "ynab":
                scope, name = src.resolve_plan()
                label = f"YNAB plan '{name}'"
                print(f"Using {label}.")
            # A plan switch forces a full pull so nothing from the new plan is skipped.
            fresh = args.full or (scope is not None and store.scope(args.plugin) != scope)
            since = None if fresh else store.last_sync(args.plugin)
            result = src.sync(since)
        except Exception as e:  # surface API/auth/file errors as one clear line
            return _fail(f"sync from {args.plugin} failed: {e}")
        store.save(result, source=args.plugin, scope=scope)
        print(f"Synced {len(result.transactions)} transactions, {len(result.accounts)} accounts, "
              f"{len(result.budgets)} categories, {len(result.goals)} goals from {label}"
              f"{' (changes since ' + since.isoformat() + ')' if since else ''}.")
        print(f"Saved to {db_path}")
        return 0

    if args.cmd == "dashboard":
        if not args.no_sync and os.environ.get("YNAB_TOKEN"):
            code = main(["--db", db_path, "sync", "ynab"])
            if code:
                print("Showing the data you already have.", file=sys.stderr)
        elif not args.no_sync:
            print("YNAB_TOKEN isn't set, so showing the data you already have.", file=sys.stderr)
        from .modules.dashboard import build_data, render
        out = Path(db_path).parent / "dashboard.html"
        out.write_text(render(build_data(store)), encoding="utf-8")
        print(f"Dashboard: {out}")
        if not args.no_open:
            import webbrowser
            webbrowser.open(out.resolve().as_uri())
        return 0

    if args.cmd == "export":
        import json
        from .modules.dashboard import build_data
        data = build_data(store)
        if not data["months"]:
            return _fail("nothing to export; the store has no transactions. Sync first.")
        Path(args.out).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        print(f"Exported {len(data['months'])} months to {args.out}")
        return 0

    if args.cmd == "status":
        st = store.stats()
        print(f"Database: {db_path}")
        if not st["syncs"]:
            print("Nothing synced yet. Run `margin sync ynab` or `margin sync csv --path FILE`.")
            return 0
        for sy in st["syncs"]:
            print(f"Last sync from {sy['source']}: {sy['last_sync']}")
        print(f"{st['accounts']} accounts, {st['transactions']} transactions "
              f"({st['first_txn']} to {st['last_txn']}), {st['budgets']} category-months, "
              f"{st['goals']} goals")
        for m, n, total in st["months"]:
            print(f"  {m}: {n} transactions, net ${total / 100:,.2f}")
        return 0

    month = date.fromisoformat(args.month + "-01") if args.month else date.today().replace(day=1)
    start, end = month_bounds(month)
    txns, budgets = store.transactions(start, end), store.budgets(start)
    if not txns and not budgets:
        st = store.stats()
        if not st["syncs"]:
            return _fail(f"no data yet in {db_path}. Run `margin sync ynab` first.")
        return _fail(f"no transactions for {start:%B %Y} in {db_path}. "
                     f"Stored data runs {st['first_txn']} to {st['last_txn']}; "
                     "try `margin status` or --month.")
    print(render_markdown(summarize(start, txns, budgets, store.goals())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
