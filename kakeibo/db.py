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


def insert_many(con, account: str, txs: list[Tx], categorize, source: str = "") -> tuple[int, int]:
    seen, added, skipped = Counter(), 0, 0
    for t in txs:
        k = (t.date, t.amount, t.description)
        seen[k] += 1
        cur = con.execute(
            "INSERT OR IGNORE INTO transactions(uid,account,date,description,amount,balance,category,source)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (_uid(account, t, seen[k]), account, t.date.isoformat(), t.description,
             t.amount, t.balance, categorize(t, account), source))
        if cur.rowcount: added += 1
        else: skipped += 1
    con.commit()
    return added, skipped
