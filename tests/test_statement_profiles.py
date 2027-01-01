import tempfile
import unittest
from datetime import date
from pathlib import Path

from kakeibo.db import connect, latest_balance_as_of, save_balance_snapshots
from kakeibo.parse import parse_file, parse_snapshots_file
from kakeibo.profile import Profile

def summary(**kwargs):
    return Profile(name="t", type="balance", current=True, balance="金額", note="名称",
                   filter_column="名称", **kwargs)


class CurrentBalanceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def parse(self, p, text):
        path = Path(self.tmp.name) / "in.csv"
        path.write_text(text, encoding="utf-8")
        return parse_snapshots_file(path, p)

    def test_current_balances_replace_and_keep_history(self):
        jibun = ('名称,金額\n預かり資産残高,"900円"\n円定期預金,100円\n'
                 '円仕組預金,"200円"\n外貨普通預金,-円\n')
        rows = self.parse(summary(account="じぶん銀行 定期",
                                  filter_value=["円定期預金", "円仕組預金", "外貨普通預金"]), jibun)
        self.assertEqual([r["balance"] for r in rows], [100, 200])
        db = Path(self.tmp.name) / "a.db"
        con = connect(db)
        self.addCleanup(con.close)
        old = [dict(r, date="2026-01-01") for r in rows]
        save_balance_snapshots(con, old)
        save_balance_snapshots(con, rows)
        save_balance_snapshots(con, rows)
        today = date.today().isoformat()
        self.assertEqual(latest_balance_as_of(con, "じぶん銀行 定期", today)[0], 300)
        self.assertEqual(latest_balance_as_of(con, "じぶん銀行 定期", "2026-01-01")[0], 300)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM account_balance_snapshots").fetchone()[0], 4)

    def test_loan_is_negative(self):
        p = summary(account="ローン", filter_value="ローン", amount_sign=-1)
        rows = self.parse(p, '名称,金額\n資産,"1,000円"\nローン,"5,000円"\n')
        self.assertEqual([r["balance"] for r in rows], [-5000])

    def test_old_database_gets_new_column(self):
        db = Path(self.tmp.name) / "old.db"
        con = connect(db)
        con.execute("ALTER TABLE account_balance_snapshots DROP COLUMN is_current")
        con.commit()
        con.close()
        con = connect(db)
        self.addCleanup(con.close)
        columns = [r["name"] for r in con.execute("PRAGMA table_info(account_balance_snapshots)")]
        self.assertIn("is_current", columns)


if __name__ == "__main__":
    unittest.main()
