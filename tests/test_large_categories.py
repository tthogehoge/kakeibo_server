import tempfile
import unittest
from pathlib import Path

from kakeibo.categorize import load_categories, save_categories
from kakeibo.db import connect
import kakeibo.web as web


class LargeCategoriesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.categories_path = Path(self.tmp.name) / "categories.toml"
        self.db_path = Path(self.tmp.name) / "kakeibo.db"
        self.old_categories = web.CFG["categories"]
        self.old_db = web.CFG["db"]
        web.CFG["categories"] = str(self.categories_path)
        web.CFG["db"] = str(self.db_path)
        save_categories(
            self.categories_path,
            ["食費"],
            ["給与"],
            ["振替"],
            {},
            large_income=["退職金"],
            large_expense=["住宅購入"],
        )
        con = connect(self.db_path)
        rows = [
            ("n1", "bank", "2024-01-10", "給料", 300000, "給与"),
            ("n2", "bank", "2024-01-15", "スーパー", -5000, "食費"),
            ("l1", "bank", "2024-02-01", "退職金", 5000000, "退職金"),
            ("l2", "bank", "2024-03-01", "住宅", -20000000, "住宅購入"),
            ("t1", "bank", "2024-01-20", "移動", -10000, "振替"),
        ]
        for row in rows:
            con.execute(
                "INSERT INTO transactions(uid,account,date,description,amount,category) "
                "VALUES(?,?,?,?,?,?)",
                row,
            )
        con.commit()
        con.close()
        web.reload_categories()

    def tearDown(self):
        web.CFG["categories"] = self.old_categories
        web.CFG["db"] = self.old_db
        web.reload_categories()
        self.tmp.cleanup()

    def test_excluded_from_dashboard_income_expense(self):
        html = web.dashboard({})
        # 通常収支のみ（退職金・住宅購入・振替は含めない）
        self.assertIn("300,000", html)  # 給与
        self.assertIn("5,000", html)  # 食費
        self.assertNotIn("5,000,000", html)
        self.assertNotIn("20,000,000", html)

    def test_period_detail_link_shows_only_large_transactions(self):
        self.assertIn(
            "/transactions?year=2024&amp;category=__large__", web.large_page({})
        )
        html = web.transactions({"year": ["2024"], "category": ["__large__"]})
        self.assertIn("2件", html)
        self.assertIn('value="__large__" selected', html)
        self.assertNotIn("スーパー", html)
        self.assertNotIn("給料", html)

    def test_large_page_shows_large_income_and_expense(self):
        html = web.large_page({})
        self.assertIn("大型収支", html)
        self.assertIn("退職金", html)
        self.assertIn("住宅購入", html)
        self.assertIn("5,000,000", html)
        self.assertIn("20,000,000", html)
        self.assertIn('href="/large"', web.page("x", ""))  # nav

    def test_defaults_include_large_categories(self):
        path = Path(self.tmp.name) / "defaults.toml"
        # ファイル無し → デフォルト
        c = load_categories(str(path))
        self.assertEqual(c["large_income"], ["大型収入"])
        self.assertEqual(c["large_expense"], ["大型支出"])
        self.assertIn("大型収入", c["excluded"])
        self.assertIn("大型支出", c["excluded"])

    def test_categories_page_lists_large_sections(self):
        html = web.categories_page()
        self.assertIn("大型収入", html)
        self.assertIn("大型支出", html)
        self.assertIn('value="large_income"', html)
        self.assertIn('value="large_expense"', html)

    def test_change_kind_to_large_expense(self):
        html = web.do_categories({
            "action": ["change_kind"],
            "name": ["食費"],
            "new_kind": ["large_expense"],
        })
        self.assertIn("大型支出", html)
        c = load_categories(self.categories_path)
        self.assertIn("食費", c["large_expense"])
        self.assertNotIn("食費", c["expense"])
