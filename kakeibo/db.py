"""SQLite保存。重複は(口座,日付,金額,摘要,同一内出現番号)のハッシュで排除。"""
from __future__ import annotations
import hashlib, os, sqlite3
from collections import Counter
from pathlib import Path
from .parse import Tx

SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions(
  id INTEGER PRIMARY KEY,
  uid TEXT UNIQUE NOT NULL,
  account TEXT NOT NULL,
  date TEXT NOT NULL,
  description TEXT NOT NULL,
  amount INTEGER NOT NULL,
  balance INTEGER,
  category TEXT,
  source TEXT,
  imported_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_tx_date ON transactions(date);
CREATE TABLE IF NOT EXISTS deleted_transactions(
  uid TEXT PRIMARY KEY,
  deleted_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS deleted_transaction_keys(
  account TEXT NOT NULL,
  date TEXT NOT NULL,
  amount INTEGER NOT NULL,
  balance INTEGER NOT NULL,
  PRIMARY KEY(account, date, amount, balance)
);
CREATE TABLE IF NOT EXISTS ignored_duplicate_groups(
  group_key TEXT PRIMARY KEY,
  ignored_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS account_aliases(
  old_name TEXT PRIMARY KEY,
  new_name TEXT NOT NULL
);
"""


def resolve_db_path(path: str | Path = "kakeibo.db") -> Path:
    """Expand a database path and create its parent directory."""
    path = os.path.expandvars(str(path))
    if path == ":memory:":
        return Path(":memory:")
    resolved = Path(path).expanduser().resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    return resolved


def connect(path="kakeibo.db") -> sqlite3.Connection:
    resolved = resolve_db_path(path)
    con = sqlite3.connect(":memory:" if resolved == Path(":memory:") else str(resolved))
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def _uid(account, t: Tx, n: int) -> str:
    # 同日・同額・同摘要が実際に複数ある場合に備え、ファイル内の出現番号nを含める
    s = f"{account}|{t.date}|{t.amount}|{t.description}|{n}"
    return hashlib.sha1(s.encode()).hexdigest()


def rename_account(con, old: str, new: str) -> None:
    """口座名を変更する。new が既存の口座なら統合する。"""
    if not new:
        raise ValueError("新しい口座名を入力してください")
    if old == new:
        raise ValueError("新しい口座名が変更前と同じです")
    with con:
        if not con.execute("SELECT 1 FROM transactions WHERE account=? LIMIT 1", (old,)).fetchone():
            raise ValueError(f"口座「{old}」がありません")
        # UIDは変えないので、同じファイルを再取り込みしても重複しない
        con.execute("UPDATE transactions SET account=? WHERE account=?", (new, old))
        con.execute(
            "INSERT OR IGNORE INTO deleted_transaction_keys(account,date,amount,balance) "
            "SELECT ?,date,amount,balance FROM deleted_transaction_keys WHERE account=?",
            (new, old))
        con.execute("DELETE FROM deleted_transaction_keys WHERE account=?", (old,))
        # new は実在の口座になるので読み替え対象から外し、old を指す読み替えは付け替える
        con.execute("DELETE FROM account_aliases WHERE old_name=?", (new,))
        con.execute("UPDATE account_aliases SET new_name=? WHERE new_name=?", (new, old))
        con.execute("INSERT OR REPLACE INTO account_aliases(old_name,new_name) VALUES(?,?)", (old, new))


def insert_many(con, account: str, txs: list[Tx], categorize, source: str = "") -> tuple[int, int]:
    seen, added, skipped = Counter(), 0, 0
    alias = con.execute(
        "SELECT new_name FROM account_aliases WHERE old_name=?", (account,)
    ).fetchone()
    name = alias[0] if alias else account
    for t in txs:
        k = (t.date, t.amount, t.description)
        seen[k] += 1
        uid = _uid(account, t, seen[k])
        if con.execute(
            "SELECT 1 FROM deleted_transactions WHERE uid=?", (uid,)
        ).fetchone():
            skipped += 1
            continue
        if t.balance is not None:
            identity = (name, t.date.isoformat(), t.amount, t.balance)
            if con.execute(
                "SELECT 1 FROM transactions "
                "WHERE account=? AND date=? AND amount=? AND balance=? LIMIT 1",
                identity,
            ).fetchone() or con.execute(
                "SELECT 1 FROM deleted_transaction_keys "
                "WHERE account=? AND date=? AND amount=? AND balance=?",
                identity,
            ).fetchone():
                skipped += 1
                continue
        cur = con.execute(
            "INSERT OR IGNORE INTO transactions(uid,account,date,description,amount,balance,category,source)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (uid, name, t.date.isoformat(), t.description,
             t.amount, t.balance, categorize(t, name), source))
        if cur.rowcount: added += 1
        else: skipped += 1
    con.commit()
    return added, skipped
