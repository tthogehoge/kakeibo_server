import tempfile
import unittest
from pathlib import Path

from kakeibo.categorize import save_categories
from kakeibo.db import connect
import kakeibo.web as web


class GroupFilterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        categories = Path(self.tmp.name) / "categories.toml"
        db = Path(self.tmp.name) / "kakeibo.db"
        self.old = dict(web.CFG)
        web.CFG.update(categories=str(categories), db=str(db))
        save_categories(
            categories, ["食費"], ["給与"], ["振替"], {"expense": {"食費": ["外食"]}},
            large_income=["大型収入"], large_expense=["大型支出"],
        )
        web.reload_categories()
        con = connect(db)
        for uid, category, amount in (
            ("pay", "給与", 5000), ("food", "外食", -1000), ("refund", "食費", 300),
            ("unknown-in", None, 50), ("unknown-out", "未分類", -20),
            ("move", "振替", -7000), ("sale", "大型収入", 90000), ("house", "大型支出", -80000),
        ):
            con.execute(
                "INSERT INTO transactions(uid,account,date,description,amount,category) "
                "VALUES(?,?,?,?,?,?)",
                (uid, "bank", "2026-01-10", uid, amount, category),
            )
        con.commit()
        con.close()

    def tearDown(self):
        web.CFG.update(self.old)
        web.reload_categories()
        self.tmp.cleanup()

    def test_group_filters(self):
        cases = {
            web.INCOME_CATEGORY: {"pay", "unknown-in"},
            web.EXPENSE_CATEGORY: {"food", "refund", "unknown-out"},
            web.NEUTRAL_CATEGORY: {"move"},
            web.LARGE_CATEGORY: {"sale", "house"},
            web.LARGE_INCOME_CATEGORY: {"sale"},
            web.LARGE_EXPENSE_CATEGORY: {"house"},
        }
        uids = ("pay", "food", "refund", "unknown-in", "unknown-out", "move", "sale", "house")
        for value, expected in cases.items():
            with self.subTest(value=value):
                html = web.transactions({"category": [value]})
                self.assertEqual({u for u in uids if f"<td>{u}</td>" in html}, expected)
                self.assertIn(f'value="{value}" selected', html)


if __name__ == "__main__":
    unittest.main()
