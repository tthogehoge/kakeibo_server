import tempfile
import unittest
from pathlib import Path

from kakeibo.db import (
    connect, set_include_in_assets, get_account_settings,
    get_excluded_asset_accounts, add_balance_snapshot,
)
import kakeibo.web as web


class AccountSettingsDbTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "kakeibo.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_default_include_in_assets_is_true(self):
        con = connect(self.path)
        settings = get_account_settings(con, "銀行")
        self.assertEqual(settings["include_in_assets"], 1)
        con.close()

    def test_set_include_in_assets_false(self):
        con = connect(self.path)
        set_include_in_assets(con, "カード", False)
        settings = get_account_settings(con, "カード")
        self.assertEqual(settings["include_in_assets"], 0)
        con.close()

    def test_set_include_in_assets_true(self):
        con = connect(self.path)
        set_include_in_assets(con, "カード", False)
        set_include_in_assets(con, "カード", True)
        settings = get_account_settings(con, "カード")
        self.assertEqual(settings["include_in_assets"], 1)
        con.close()

    def test_get_excluded_asset_accounts(self):
        con = connect(self.path)
        set_include_in_assets(con, "カード", False)
        set_include_in_assets(con, "ローン", False)
        excluded = get_excluded_asset_accounts(con)
        self.assertEqual(excluded, {"カード", "ローン"})
        con.close()

    def test_get_excluded_asset_accounts_empty(self):
        con = connect(self.path)
        excluded = get_excluded_asset_accounts(con)
        self.assertEqual(excluded, set())
        con.close()


class AssetTrendExclusionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "kakeibo.db"
        self.old_db = web.CFG["db"]
        web.CFG["db"] = str(self.db_path)

    def tearDown(self):
        web.CFG["db"] = self.old_db
        self.tmp.cleanup()

    def test_asset_trend_excludes_card_account(self):
        con = connect(self.db_path)
        # 銀行口座: 残高500,000
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,balance) "
            "VALUES(?,?,?,?,?,?)",
            ("tx1", "銀行", "2024-01-01", "salary", 500000, 500000),
        )
        # カード口座: 利用明細 -10,000（残高列なし）
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,balance) "
            "VALUES(?,?,?,?,?,?)",
            ("tx2", "カード", "2024-01-15", "買い物", -10000, None),
        )
        con.commit()
        # カードを資産から除外
        set_include_in_assets(con, "カード", False)
        con.close()

        # asset_trend を直接呼び出して検証
        con = connect(self.db_path)
        trend = web.asset_trend(con, "all", "")
        con.close()
        self.assertEqual(len(trend), 1)
        # 総資産 = 500,000（カードは除外）
        self.assertEqual(trend[0]["value"], 500000)

    def test_asset_trend_includes_card_account_by_default(self):
        con = connect(self.db_path)
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,balance) "
            "VALUES(?,?,?,?,?,?)",
            ("tx1", "銀行", "2024-01-01", "salary", 500000, 500000),
        )
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,balance) "
            "VALUES(?,?,?,?,?,?)",
            ("tx2", "カード", "2024-01-15", "買い物", -10000, None),
        )
        con.commit()
        con.close()

        con = connect(self.db_path)
        trend = web.asset_trend(con, "all", "")
        con.close()
        self.assertEqual(len(trend), 1)
        # 総資産 = 500,000 + (-10,000) = 490,000（デフォルトは含める）
        self.assertEqual(trend[0]["value"], 490000)

    def test_asset_trend_excludes_snapshot_account(self):
        con = connect(self.db_path)
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,balance) "
            "VALUES(?,?,?,?,?,?)",
            ("tx1", "銀行", "2024-01-01", "salary", 500000, 500000),
        )
        add_balance_snapshot(con, "定期預金", "2024-01-01", 1000000)
        con.commit()
        # 定期預金を資産から除外
        set_include_in_assets(con, "定期預金", False)
        con.close()

        con = connect(self.db_path)
        trend = web.asset_trend(con, "all", "")
        con.close()
        self.assertEqual(len(trend), 1)
        # 総資産 = 500,000（定期預金は除外）
        self.assertEqual(trend[0]["value"], 500000)


class AccountsPageAssetToggleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "kakeibo.db"
        self.old_db = web.CFG["db"]
        web.CFG["db"] = str(self.db_path)

    def tearDown(self):
        web.CFG["db"] = self.old_db
        self.tmp.cleanup()

    def test_accounts_page_shows_asset_toggle(self):
        con = connect(self.db_path)
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,balance) "
            "VALUES(?,?,?,?,?,?)",
            ("tx1", "銀行", "2024-01-01", "test", 1000, 5000),
        )
        con.commit()
        con.close()
        html = web.accounts_page()
        self.assertIn("資産に含める", html)
        self.assertIn('action="/accounts/asset-toggle"', html)
        self.assertIn('type="checkbox"', html)
        self.assertIn('name="include"', html)

    def test_accounts_page_shows_excluded_badge(self):
        con = connect(self.db_path)
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,balance) "
            "VALUES(?,?,?,?,?,?)",
            ("tx1", "カード", "2024-01-01", "test", -1000, None),
        )
        con.commit()
        set_include_in_assets(con, "カード", False)
        con.close()
        html = web.accounts_page()
        self.assertIn("（資産から除外）", html)
        # チェックボックスが unchecked であること
        self.assertRegex(
            html,
            r'<input type="checkbox" name="include" value="1"\s+onchange='
        )

    def test_toggle_asset_inclusion_via_web(self):
        con = connect(self.db_path)
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,balance) "
            "VALUES(?,?,?,?,?,?)",
            ("tx1", "カード", "2024-01-01", "test", -1000, None),
        )
        con.commit()
        con.close()

        # チェックボックスが unchecked の場合 include フィールドは送信されない
        html = web.do_toggle_asset_inclusion({
            "account": ["カード"],
        })
        self.assertIn("資産から除外しました", html)
        con = connect(self.db_path)
        settings = get_account_settings(con, "カード")
        con.close()
        self.assertEqual(settings["include_in_assets"], 0)

    def test_toggle_asset_inclusion_back_to_include(self):
        con = connect(self.db_path)
        set_include_in_assets(con, "カード", False)
        con.close()

        # チェックボックスが checked の場合 include=1 が送信される
        html = web.do_toggle_asset_inclusion({
            "account": ["カード"],
            "include": ["1"],
        })
        self.assertIn("資産に含めるようにしました", html)
        con = connect(self.db_path)
        settings = get_account_settings(con, "カード")
        con.close()
        self.assertEqual(settings["include_in_assets"], 1)


if __name__ == "__main__":
    unittest.main()
