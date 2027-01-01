"""SQLite保存。重複は(口座,日付,金額,摘要,同一内出現番号)のハッシュで排除。"""
from __future__ import annotations
import hashlib, sqlite3
from collections import Counter
from datetime import date
from pathlib import Path
from .parse import Tx
from .paths import resolve_path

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
CREATE TABLE IF NOT EXISTS account_balance_snapshots(
  id INTEGER PRIMARY KEY,
  account TEXT NOT NULL,
  date TEXT NOT NULL,
  balance INTEGER NOT NULL,
  note TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP,
  is_current INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_balance_snapshots_account_date
  ON account_balance_snapshots(account, date);
CREATE TABLE IF NOT EXISTS account_settings(
  account TEXT PRIMARY KEY,
  include_in_assets INTEGER NOT NULL DEFAULT 1
);
"""


def resolve_db_path(path: str | Path = "kakeibo.db") -> Path:
    """Expand a database path and create its parent directory."""
    if str(path) == ":memory:":
        return Path(":memory:")
    resolved = resolve_path(path).resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    return resolved


def connect(path="kakeibo.db") -> sqlite3.Connection:
    resolved = resolve_db_path(path)
    con = sqlite3.connect(":memory:" if resolved == Path(":memory:") else str(resolved))
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    # 既存DBに後から追加した列
    columns = {r["name"] for r in con.execute("PRAGMA table_info(account_balance_snapshots)")}
    if "is_current" not in columns:
        with con:
            con.execute("ALTER TABLE account_balance_snapshots "
                        "ADD COLUMN is_current INTEGER NOT NULL DEFAULT 0")
    return con


def _uid(account, t: Tx, n: int) -> str:
    # 同日・同額・同摘要が実際に複数ある場合に備え、ファイル内の出現番号nを含める
    s = f"{account}|{t.date}|{t.amount}|{t.description}|{n}"
    return hashlib.sha1(s.encode()).hexdigest()


def _former_names(con, name: str) -> list[str]:
    return [r[0] for r in con.execute(
        "SELECT old_name FROM account_aliases WHERE new_name=?", (name,))]


def _recompute_uids(con, names: list[str], new: str, old: str) -> int:
    """口座 old の明細のUIDを new で作り直し、作り直せなかった件数を返す。

    出現番号は保存していないので、現在の内容から元のUIDを再現できる番号を探す。
    編集した明細は再現できず、統合先に同じUIDがある明細とともに元のUIDを残す。
    """
    kept = 0
    rows = con.execute(
        "SELECT id,uid,date,description,amount FROM transactions WHERE account=? ORDER BY id",
        (old,)).fetchall()
    for r in rows:
        t = Tx(date.fromisoformat(r["date"]), r["description"], r["amount"])
        n = next((n for n in range(1, 1001)
                  if any(_uid(name, t, n) == r["uid"] for name in names)), None)
        if n is None or not con.execute(
            "UPDATE OR IGNORE transactions SET uid=? WHERE id=?", (_uid(new, t, n), r["id"])
        ).rowcount:
            kept += 1
    return kept


def rename_account(con, old: str, new: str) -> int:
    """口座名を変更してUIDを再計算する。new が既存の口座なら統合する。

    戻り値はUIDを再計算できなかった明細の件数。
    """
    if not new:
        raise ValueError("新しい口座名を入力してください")
    if old == new:
        raise ValueError("新しい口座名が変更前と同じです")
    with con:
        if not con.execute("SELECT 1 FROM transactions WHERE account=? LIMIT 1", (old,)).fetchone():
            raise ValueError(f"口座「{old}」がありません")
        kept = _recompute_uids(con, [old] + _former_names(con, old), new, old)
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
    return kept


def insert_many(con, account: str, txs: list[Tx], categorize, source: str = "") -> tuple[int, int]:
    seen, added, skipped = Counter(), 0, 0
    alias = con.execute(
        "SELECT new_name FROM account_aliases WHERE old_name=?", (account,)
    ).fetchone()
    name = alias[0] if alias else account
    # 削除記録や編集済みの明細は旧名のUIDのままなので、旧名でも照合する
    former = _former_names(con, name)
    for t in txs:
        k = (t.date, t.amount, t.description)
        seen[k] += 1
        uid = _uid(name, t, seen[k])
        uids = [uid] + [_uid(n, t, seen[k]) for n in former]
        marks = ",".join("?" * len(uids))
        if con.execute(
            f"SELECT 1 FROM deleted_transactions WHERE uid IN ({marks}) "
            f"UNION ALL SELECT 1 FROM transactions WHERE uid IN ({marks})", uids * 2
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


# --- 残高スナップショット（明細のない口座用） ---

def add_balance_snapshot(con, account: str, date_str: str, balance: int, note: str = "") -> int:
    """残高スナップショットを追加し、IDを返す。"""
    with con:
        cur = con.execute(
            "INSERT INTO account_balance_snapshots(account,date,balance,note) VALUES(?,?,?,?)",
            (account, date_str, balance, note or None),
        )
        return cur.lastrowid


def save_balance_snapshots(con, snapshots: list[dict]) -> int:
    """CSVから読んだスナップショットをまとめて登録し、件数を返す。

    current の行は同じ口座・同じ日の current を置き換える（取り込み直しで二重にしない）。
    """
    with con:
        for account, day in {(s["account"], s["date"]) for s in snapshots if s.get("current")}:
            con.execute(
                "DELETE FROM account_balance_snapshots "
                "WHERE account=? AND date=? AND is_current=1", (account, day),
            )
        con.executemany(
            "INSERT INTO account_balance_snapshots(account,date,balance,note,is_current) "
            "VALUES(?,?,?,?,?)",
            [(s["account"], s["date"], s["balance"], s["note"] or None, int(s.get("current", False)))
             for s in snapshots],
        )
    return len(snapshots)


def delete_balance_snapshot(con, snapshot_id: int) -> bool:
    """残高スナップショットを削除。成功時True。"""
    with con:
        cur = con.execute(
            "DELETE FROM account_balance_snapshots WHERE id=?", (snapshot_id,)
        )
        return cur.rowcount > 0


def list_balance_snapshots(con, account: str | None = None) -> list[sqlite3.Row]:
    """残高スナップショット一覧を日付降順で取得。"""
    if account:
        return con.execute(
            "SELECT * FROM account_balance_snapshots WHERE account=? ORDER BY date DESC, id DESC",
            (account,),
        ).fetchall()
    return con.execute(
        "SELECT * FROM account_balance_snapshots ORDER BY account, date DESC, id DESC"
    ).fetchall()


def latest_balance_as_of(con, account: str, as_of_date: str) -> tuple[int | None, str | None]:
    """指定日時点での口座残高を返す。(残高, 出典) のタプル。

    出典は "transaction" (明細の残高列), "snapshot" (手動登録/CSV取込), None (残高不明)。

    スナップショットが存在する口座は、指定日以下の全スナップショットを合計する。
    これは定期預金など、複数の預入が各行に記録されるケースに対応する。
    手動で残高を修正する場合も、古いスナップショットを削除してから新規登録する運用とする。

    ただし current（現在残高の一覧から取り込んだもの）は、指定日以下で最も新しい日の分だけを数える。

    スナップショットがない口座は、明細の残高列から最新のものを採用する。
    """
    # スナップショットを全件取得して合計
    snap_rows = con.execute(
        "SELECT date, balance, is_current FROM account_balance_snapshots "
        "WHERE account=? AND date<=?",
        (account, as_of_date),
    ).fetchall()
    if snap_rows:
        latest = max((r["date"] for r in snap_rows if r["is_current"]), default=None)
        total = sum(r["balance"] for r in snap_rows
                    if not r["is_current"] or r["date"] == latest)
        return total, "snapshot"

    # スナップショットがない場合は、明細の残高列から最新を採用
    tx_row = con.execute(
        "SELECT date, balance FROM transactions "
        "WHERE account=? AND balance IS NOT NULL AND date<=? "
        "ORDER BY date DESC, id DESC LIMIT 1",
        (account, as_of_date),
    ).fetchone()
    if tx_row:
        return tx_row["balance"], "transaction"
    return None, None


# --- 口座設定 ---

def get_account_settings(con, account: str) -> dict:
    """口座設定を取得。デフォルトは include_in_assets=1。"""
    row = con.execute(
        "SELECT include_in_assets FROM account_settings WHERE account=?",
        (account,),
    ).fetchone()
    return {
        "account": account,
        "include_in_assets": row["include_in_assets"] if row else 1,
    }


def set_include_in_assets(con, account: str, include: bool) -> None:
    """口座の資産推移への含める/含めないを設定。"""
    with con:
        con.execute(
            "INSERT OR REPLACE INTO account_settings(account, include_in_assets) VALUES(?,?)",
            (account, 1 if include else 0),
        )


def get_excluded_asset_accounts(con) -> set[str]:
    """資産推移から除外する口座名のセットを返す。"""
    rows = con.execute(
        "SELECT account FROM account_settings WHERE include_in_assets=0"
    ).fetchall()
    return {r["account"] for r in rows}
