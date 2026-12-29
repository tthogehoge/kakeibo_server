import tempfile
import unittest
from pathlib import Path

from kakeibo.db import connect, list_balance_snapshots, latest_balance_as_of
from kakeibo.parse import parse_snapshots_file
from kakeibo.profile import Profile
import kakeibo.web as web


SAMPLE_CSV = """銘柄コード,銘柄名,数量,単価,評価額,約定日
1234,A株,100,1000,"100,000",2024/01/15
5678,B株,50,2000,"100,000",2024/06/20
9012,C株,200,500,"100,000",2024/09/10
"""


class SecuritiesImportParseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.csv_path = Path(self.tmp.name) / "securities.csv"
        self.csv_path.write_text(SAMPLE_CSV, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def _make_profile(self):
        return Profile(
            name="証券口座",
            account="証券口座",
            type="balance",
            date="約定日",
            balance="評価額",
            note=["銘柄コード", "銘柄名", "数量", "単価"],
        )

    def test_parse_securities_snapshots(self):
        p = self._make_profile()
        snapshots = parse_snapshots_file(self.csv_path, p)
        self.assertEqual(len(snapshots), 3)
        self.assertEqual(snapshots[0]["account"], "証券口座")
        self.assertEqual(snapshots[0]["date"], "2024-01-15")
        self.assertEqual(snapshots[0]["balance"], 100000)
        self.assertIn("1234", snapshots[0]["note"])
        self.assertIn("A株", snapshots[0]["note"])
        self.assertIn("100", snapshots[0]["note"])

    def test_parse_securities_total(self):
        p = self._make_profile()
        snapshots = parse_snapshots_file(self.csv_path, p)
        total = sum(s["balance"] for s in snapshots)
        self.assertEqual(total, 300000)


class SecuritiesImportDbTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "kakeibo.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_securities_balance_is_summed(self):
        from kakeibo.db import add_balance_snapshot
        con = connect(self.path)
        add_balance_snapshot(con, "証券口座", "2024-01-15", 100000, "1234 A株")
        add_balance_snapshot(con, "証券口座", "2024-06-20", 100000, "5678 B株")
        add_balance_snapshot(con, "証券口座", "2024-09-10", 100000, "9012 C株")
        balance, source = latest_balance_as_of(con, "証券口座", "2024-12-31")
        self.assertEqual(balance, 300000)
        self.assertEqual(source, "snapshot")
        # 一部のみの時点
        balance, source = latest_balance_as_of(con, "証券口座", "2024-07-31")
        self.assertEqual(balance, 200000)
        con.close()


class SecuritiesImportWebTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "kakeibo.db"
        self.old_db = web.CFG["db"]
        web.CFG["db"] = str(self.db_path)

    def tearDown(self):
        web.CFG["db"] = self.old_db
        self.tmp.cleanup()

    def test_accounts_page_shows_securities_balance(self):
        from kakeibo.db import add_balance_snapshot
        con = connect(self.db_path)
        add_balance_snapshot(con, "証券口座", "2024-01-15", 100000, "1234 A株")
        add_balance_snapshot(con, "証券口座", "2024-06-20", 100000, "5678 B株")
        con.close()
        html = web.accounts_page()
        self.assertIn("証券口座", html)
        self.assertIn("200,000", html)

    def test_dashboard_includes_securities(self):
        from kakeibo.db import add_balance_snapshot
        con = connect(self.db_path)
        # 銀行口座
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,balance) "
            "VALUES(?,?,?,?,?,?)",
            ("tx1", "銀行", "2024-01-01", "salary", 500000, 500000),
        )
        # 証券口座
        add_balance_snapshot(con, "証券口座", "2024-06-01", 300000, "ポートフォリオ")
        con.commit()
        con.close()
        html = web.dashboard({})
        self.assertIn("資産推移", html)
        # 総資産 = 500000 + 300000 = 800000
        self.assertIn("800,000", html)


if __name__ == "__main__":
    unittest.main()
