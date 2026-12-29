from __future__ import annotations
import argparse, os, sys
from pathlib import Path
from .profile import load_profiles
from .parse import parse_file, parse_snapshots_file
from .db import connect, insert_many, add_balance_snapshot
from .categorize import load_categories, load_rules, make_categorizer


def cmd_import(a):
    profiles = load_profiles(a.profiles)
    if a.bank not in profiles:
        sys.exit(f"profile '{a.bank}' がありません。候補: {', '.join(profiles)}")
    p = profiles[a.bank]
    con = connect(a.db)
    if p.type == "balance":
        for f in a.files:
            snapshots = parse_snapshots_file(f, p)
            added = 0
            for s in snapshots:
                add_balance_snapshot(con, s["account"], s["date"], s["balance"], s["note"])
                added += 1
            print(f"{f}: 残高{added}件を登録")
    else:
        cat = make_categorizer(load_rules(a.rules))
        for f in a.files:
            txs = parse_file(f, p)
            added, skipped = insert_many(con, p.account, txs, cat, Path(f).name)
            print(f"{f}: 読込{len(txs)}件 / 追加{added}件 / 重複スキップ{skipped}件")


def cmd_list(a):
    con = connect(a.db)
    categories = load_categories(a.categories)
    q, args = "SELECT * FROM transactions WHERE 1=1", []
    if a.month: q += " AND substr(date,1,7)=?"; args.append(a.month)
    if a.account: q += " AND account=?"; args.append(a.account)
    for r in con.execute(q + " ORDER BY date,id", args):
        category = r["category"] or ""
        parent = categories["parent_of"].get(category)
        label = f"{parent} / {category}" if parent else category
        print(f"{r['date']}  {r['account']:<10} {r['amount']:>10,}  {label:<16} {r['description']}")


def cmd_summary(a):
    con = connect(a.db)
    categories = load_categories(a.categories)
    print("== 月別 収支 ==")
    for r in con.execute("SELECT substr(date,1,7) m, SUM(CASE WHEN amount>0 THEN amount END) inc,"
                         " SUM(CASE WHEN amount<0 THEN amount END) exp, SUM(amount) net"
                         " FROM transactions GROUP BY m ORDER BY m"):
        print(f"{r['m']}  収入{(r['inc'] or 0):>11,}  支出{(r['exp'] or 0):>11,}  差引{r['net']:>11,}")
    print("== カテゴリ別 支出 ==")
    q, args = "SELECT category, SUM(amount) s FROM transactions WHERE amount<0", []
    if a.month: q += " AND substr(date,1,7)=?"; args.append(a.month)
    totals = {}
    for r in con.execute(q + " GROUP BY category ORDER BY s", args):
        category = r["category"] or "未分類"
        parent = categories["parent_of"].get(category, category)
        totals[parent] = totals.get(parent, 0) + r["s"]
    for category, amount in sorted(totals.items(), key=lambda item: item[1]):
        print(f"{category:<12}{amount:>12,}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="kakeibo")
    ap.add_argument("--db", default=os.environ.get("KAKEIBO_DB", "kakeibo.db"))
    ap.add_argument("--profiles", default="profiles")
    ap.add_argument("--rules", default=os.environ.get("KAKEIBO_RULES", "rules.toml"))
    ap.add_argument("--categories", default=os.environ.get("KAKEIBO_CATEGORIES", "categories.toml"))
    sp = ap.add_subparsers(required=True)
    s = sp.add_parser("import"); s.add_argument("bank"); s.add_argument("files", nargs="+"); s.set_defaults(fn=cmd_import)
    s = sp.add_parser("list"); s.add_argument("--month"); s.add_argument("--account"); s.set_defaults(fn=cmd_list)
    s = sp.add_parser("summary"); s.add_argument("--month"); s.set_defaults(fn=cmd_summary)
    a = ap.parse_args(argv); a.fn(a)


if __name__ == "__main__":
    main()
