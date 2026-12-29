import tempfile
import unittest
from pathlib import Path

from kakeibo.db import connect, add_balance_snapshot, delete_balance_snapshot, list_balance_snapshots, latest_balance_as_of
import kakeibo.web as web


class BalanceSnapshotDbTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "kakeibo.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_and_list_snapshots(self):
        con = connect(self.path)
        sid = add_balance_snapshot(con, "定期預金", "2024-01-01", 1000000, "1年物")
        self.assertIsNotNone(sid)
        snapshots = list_balance_snapshots(con)
        self.assertEqual(len(snapshots), 1)
        self.assertEqual(snapshots[0]["account"], "定期預金")
        self.assertEqual(snapshots[0]["date"], "2024-01-01")
        self.assertEqual(snapshots[0]["balance"], 1000000)
        self.assertEqual(snapshots[0]["note"], "1年物")
        con.close()

    def test_delete_snapshot(self):
        con = connect(self.path)
        sid = add_balance_snapshot(con, "証券口座", "2024-06-01", 500000)
        self.assertTrue(delete_balance_snapshot(con, sid))
        self.assertEqual(len(list_balance_snapshots(con)), 0)
        self.assertFalse(delete_balance_snapshot(con, sid))
        con.close()

    def test_latest_balance_from_snapshot_only(self):
        con = connect(self.path)
        add_balance_snapshot(con, "定期預金", "2024-01-01", 1000000)
        add_balance_snapshot(con, "定期預金", "2024-06-01", 1200000)
        balance, source = latest_balance_as_of(con, "定期預金", "2024-12-31")
        # スナップショットは合計される（定期預金の複数預入に対応）
        self.assertEqual(balance, 1000000 + 1200000)
        self.assertEqual(source, "snapshot")
        con.close()

    def test_latest_balance_as_of_intermediate_date(self):
        con = connect(self.path)
        add_balance_snapshot(con, "定期預金", "2024-01-01", 1000000)
        add_balance_snapshot(con, "定期預金", "2024-06-01", 1200000)
        balance, source = latest_balance_as_of(con, "定期預金", "2024-03-31")
        self.assertEqual(balance, 1000000)
        self.assertEqual(source, "snapshot")
        con.close()

    def test_latest_balance_prefers_newer_source(self):
        con = connect(self.path)
        # トランザクションに残高あり
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,balance) "
            "VALUES(?,?,?,?,?,?)",
            ("tx1", "銀行", "2024-01-01", "test", 1000, 5000),
        )
        # より新しいスナップショット
        add_balance_snapshot(con, "銀行", "2024-06-01", 8000)
        balance, source = latest_balance_as_of(con, "銀行", "2024-12-31")
        self.assertEqual(balance, 8000)
        self.assertEqual(source, "snapshot")
        con.close()

    def test_snapshots_override_transaction_balance(self):
        con = connect(self.path)
        add_balance_snapshot(con, "銀行", "2024-01-01", 5000)
        # より新しいトランザクションの残高があるが、スナップショットが優先
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,balance) "
            "VALUES(?,?,?,?,?,?)",
            ("tx1", "銀行", "2024-06-01", "test", 1000, 8000),
        )
        balance, source = latest_balance_as_of(con, "銀行", "2024-12-31")
        self.assertEqual(balance, 5000)
        self.assertEqual(source, "snapshot")
        con.close()

    def test_latest_balance_same_date_prefers_snapshot(self):
        con = connect(self.path)
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,balance) "
            "VALUES(?,?,?,?,?,?)",
            ("tx1", "銀行", "2024-06-01", "test", 1000, 5000),
        )
        add_balance_snapshot(con, "銀行", "2024-06-01", 8000)
        balance, source = latest_balance_as_of(con, "銀行", "2024-12-31")
        self.assertEqual(balance, 8000)
        self.assertEqual(source, "snapshot")
        con.close()

    def test_latest_balance_no_records(self):
        con = connect(self.path)
        balance, source = latest_balance_as_of(con, "存在しない口座", "2024-12-31")
        self.assertIsNone(balance)
        self.assertIsNone(source)
        con.close()


class BalanceSnapshotWebTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "kakeibo.db"
        self.old_db = web.CFG["db"]
        web.CFG["db"] = str(self.path)

    def tearDown(self):
        web.CFG["db"] = self.old_db
        self.tmp.cleanup()

    def test_accounts_page_shows_snapshot_form(self):
        html = web.accounts_page()
        self.assertIn("残高を手動登録", html)
        self.assertIn('action="/accounts/balance"', html)

    def test_add_snapshot_via_web(self):
        html = web.do_add_balance_snapshot({
            "account": ["定期預金"],
            "date": ["2024-01-01"],
            "balance": ["1000000"],
            "note": ["1年物"],
        })
        self.assertIn("登録しました", html)
        con = connect(self.path)
        snapshots = list_balance_snapshots(con)
        con.close()
        self.assertEqual(len(snapshots), 1)
        self.assertEqual(snapshots[0]["account"], "定期預金")
        self.assertEqual(snapshots[0]["balance"], 1000000)

    def test_add_snapshot_invalid_date(self):
        html = web.do_add_balance_snapshot({
            "account": ["定期預金"],
            "date": ["invalid"],
            "balance": ["1000000"],
        })
        self.assertIn("日付の形式が不正", html)

    def test_add_snapshot_invalid_balance(self):
        html = web.do_add_balance_snapshot({
            "account": ["定期預金"],
            "date": ["2024-01-01"],
            "balance": ["not_a_number"],
        })
        self.assertIn("数字で入力", html)

    def test_delete_snapshot_via_web(self):
        con = connect(self.path)
        sid = add_balance_snapshot(con, "証券口座", "2024-06-01", 500000)
        con.close()
        html = web.do_delete_balance_snapshot({"id": [str(sid)]})
        self.assertIn("削除しました", html)
        con = connect(self.path)
        self.assertEqual(len(list_balance_snapshots(con)), 0)
        con.close()

    def test_accounts_page_shows_snapshot_only_account(self):
        con = connect(self.path)
        add_balance_snapshot(con, "定期預金", "2024-01-01", 1000000)
        con.close()
        html = web.accounts_page()
        self.assertIn("定期預金", html)
        self.assertIn("1,000,000", html)
        self.assertIn("手動登録", html)

    def test_asset_trend_includes_snapshot_accounts(self):
        con = connect(self.path)
        # 通常の口座に取引
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,balance) "
            "VALUES(?,?,?,?,?,?)",
            ("tx1", "銀行", "2024-01-01", "salary", 100000, 500000),
        )
        # スナップショットのみの口座
        add_balance_snapshot(con, "定期預金", "2024-01-01", 1000000)
        con.commit()
        con.close()
        html = web.dashboard({})
        self.assertIn("資産推移", html)
        # 総資産 = 500000 + 1000000 = 1500000
        self.assertIn("1,500,000", html)

    def test_asset_trend_snapshot_only_no_transactions(self):
        con = connect(self.path)
        add_balance_snapshot(con, "定期預金", "2024-01-01", 1000000)
        add_balance_snapshot(con, "定期預金", "2024-06-01", 1200000)
        con.close()
        html = web.dashboard({"year": ["2024"]})
        self.assertIn("資産推移", html)
        # スナップショットは合計される
        self.assertIn("2,200,000", html)


if __name__ == "__main__":
    unittest.main()
