import tempfile
import unittest
from pathlib import Path

from kakeibo.db import connect, list_balance_snapshots, latest_balance_as_of
from kakeibo.parse import parse_snapshots_file
from kakeibo.profile import load_profile
import kakeibo.web as web


SAMPLE_CSV = """預入番号,種類,元金,継続方法,利息受取区分,預入日,期間,満期日,利率,課税区分,ステータス
001,自由金利型期日指定定期預金,"\\579",自動継続,元金成長型,2025/07/28,3年,2028/07/28,0.27000%,分離課税,-
002,スーパー定期,"\\3,172",自動継続,元金成長型,2026/01/21,1年,2027/01/21,0.25000%,分離課税,-
003,スーパー定期,"\\2,517",自動継続,元金成長型,2026/06/30,6か月,2026/12/30,0.35000%,分離課税,-
"""


class BalanceImportParseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.csv_path = Path(self.tmp.name) / "term_deposit.csv"
        self.csv_path.write_text(SAMPLE_CSV, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def _make_profile(self, **kwargs):
        from kakeibo.profile import Profile
        defaults = {
            "name": "test",
            "account": "定期預金",
            "type": "balance",
            "date": "預入日",
            "balance": "元金",
            "note": ["預入番号", "種類"],
        }
        defaults.update(kwargs)
        return Profile(**defaults)

    def test_parse_snapshots(self):
        p = self._make_profile()
        snapshots = parse_snapshots_file(self.csv_path, p)
        self.assertEqual(len(snapshots), 3)
        self.assertEqual(snapshots[0]["account"], "定期預金")
        self.assertEqual(snapshots[0]["date"], "2025-07-28")
        self.assertEqual(snapshots[0]["balance"], 579)
        self.assertIn("001", snapshots[0]["note"])
        self.assertIn("自由金利型", snapshots[0]["note"])

    def test_parse_snapshots_sum(self):
        p = self._make_profile()
        snapshots = parse_snapshots_file(self.csv_path, p)
        total = sum(s["balance"] for s in snapshots)
        self.assertEqual(total, 579 + 3172 + 2517)

    def test_parse_snapshots_dates(self):
        p = self._make_profile()
        snapshots = parse_snapshots_file(self.csv_path, p)
        dates = [s["date"] for s in snapshots]
        self.assertEqual(dates, ["2025-07-28", "2026-01-21", "2026-06-30"])

    def test_parse_snapshots_requires_balance_column(self):
        from kakeibo.profile import Profile
        p = Profile(name="test", account="test", type="balance", date="預入日")
        with self.assertRaises(ValueError):
            parse_snapshots_file(self.csv_path, p)


class BalanceImportDbTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "kakeibo.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_snapshots_are_summed(self):
        from kakeibo.db import add_balance_snapshot
        con = connect(self.path)
        # 定期預金の3つの預入
        add_balance_snapshot(con, "定期預金", "2025-07-28", 579, "001")
        add_balance_snapshot(con, "定期預金", "2026-01-21", 3172, "002")
        add_balance_snapshot(con, "定期預金", "2026-06-30", 2517, "003")
        # 全預入が揃った時点の残高
        balance, source = latest_balance_as_of(con, "定期預金", "2026-12-31")
        self.assertEqual(balance, 579 + 3172 + 2517)
        self.assertEqual(source, "snapshot")
        # 一部の預入のみの時点
        balance, source = latest_balance_as_of(con, "定期預金", "2026-03-31")
        self.assertEqual(balance, 579 + 3172)
        self.assertEqual(source, "snapshot")
        con.close()

    def test_snapshots_override_transaction_balance(self):
        from kakeibo.db import add_balance_snapshot
        con = connect(self.path)
        # トランザクションに残高あり
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,balance) "
            "VALUES(?,?,?,?,?,?)",
            ("tx1", "銀行", "2024-01-01", "test", 1000, 5000),
        )
        # スナップショットも登録
        add_balance_snapshot(con, "銀行", "2024-06-01", 8000)
        balance, source = latest_balance_as_of(con, "銀行", "2024-12-31")
        # スナップショットが優先
        self.assertEqual(balance, 8000)
        self.assertEqual(source, "snapshot")
        con.close()

    def test_transaction_balance_when_no_snapshots(self):
        con = connect(self.path)
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,balance) "
            "VALUES(?,?,?,?,?,?)",
            ("tx1", "銀行", "2024-01-01", "test", 1000, 5000),
        )
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,balance) "
            "VALUES(?,?,?,?,?,?)",
            ("tx2", "銀行", "2024-06-01", "test", -500, 4500),
        )
        balance, source = latest_balance_as_of(con, "銀行", "2024-12-31")
        self.assertEqual(balance, 4500)
        self.assertEqual(source, "transaction")
        con.close()


class BalanceImportWebTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "kakeibo.db"
        self.profiles_dir = Path(self.tmp.name) / "profiles"
        self.profiles_dir.mkdir()
        self.old_db = web.CFG["db"]
        self.old_profiles = web.CFG["profiles"]
        web.CFG["db"] = str(self.db_path)
        web.CFG["profiles"] = str(self.profiles_dir)
        # balanceタイプのプロファイルを作成
        (self.profiles_dir / "term_deposit.toml").write_text(
            'name = "定期預金"\n'
            'account = "定期預金"\n'
            'type = "balance"\n'
            'date = "預入日"\n'
            'balance = "元金"\n'
            'note = ["預入番号", "種類"]\n',
            encoding="utf-8",
        )
        self.csv_path = Path(self.tmp.name) / "term_deposit.csv"
        self.csv_path.write_text(SAMPLE_CSV, encoding="utf-8")

    def tearDown(self):
        web.CFG["db"] = self.old_db
        web.CFG["profiles"] = self.old_profiles
        self.tmp.cleanup()

    def test_import_form_shows_balance_profiles(self):
        html = web.import_form()
        self.assertIn("term_deposit", html)

    def test_do_import_balance_type(self):
        csv_data = SAMPLE_CSV.encode("utf-8")
        html = web.do_import(
            {"bank": "term_deposit"},
            [("term_deposit.csv", csv_data)],
        )
        self.assertIn("残高3件を登録", html)
        con = connect(self.db_path)
        snapshots = list_balance_snapshots(con)
        con.close()
        self.assertEqual(len(snapshots), 3)
        total = sum(s["balance"] for s in snapshots)
        self.assertEqual(total, 579 + 3172 + 2517)

    def test_accounts_page_shows_summed_snapshot_balance(self):
        from kakeibo.db import add_balance_snapshot
        con = connect(self.db_path)
        add_balance_snapshot(con, "定期預金", "2025-07-28", 579, "001")
        add_balance_snapshot(con, "定期預金", "2026-01-21", 3172, "002")
        add_balance_snapshot(con, "定期預金", "2026-06-30", 2517, "003")
        con.close()
        html = web.accounts_page()
        self.assertIn("定期預金", html)
        self.assertIn("6,268", html)  # 579 + 3172 + 2517
        self.assertIn("手動登録", html)

    def test_dashboard_asset_trend_includes_summed_snapshots(self):
        from kakeibo.db import add_balance_snapshot
        con = connect(self.db_path)
        add_balance_snapshot(con, "定期預金", "2025-07-28", 579, "001")
        add_balance_snapshot(con, "定期預金", "2026-01-21", 3172, "002")
        add_balance_snapshot(con, "定期預金", "2026-06-30", 2517, "003")
        con.close()
        html = web.dashboard({})
        self.assertIn("資産推移", html)
        self.assertIn("6,268", html)


if __name__ == "__main__":
    unittest.main()
