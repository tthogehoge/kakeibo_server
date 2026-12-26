import tempfile
import unittest
from pathlib import Path

from kakeibo.categorize import load_categories, save_categories
from kakeibo.db import connect
import kakeibo.web as web


class CategoryHierarchyTest(unittest.TestCase):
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
            ["食費", "外食"],
            ["給与"],
            ["振替"],
        )
        web.reload_categories()

    def tearDown(self):
        web.CFG["categories"] = self.old_categories
        web.CFG["db"] = self.old_db
        web.reload_categories()
        self.tmp.cleanup()

    def test_create_move_and_promote_subcategory(self):
        con = connect(self.db_path)
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("restaurant", "bank", "2024-01-10", "lunch", -500, "外食"),
        )
        con.commit()
        con.close()

        html = web.do_categories({
            "action": ["add"], "name": ["食材"], "kind": ["expense"], "parent": ["食費"],
        })
        self.assertIn("サブカテゴリを追加しました", html)
        self.assertEqual(load_categories(self.categories_path)["parent_of"]["食材"], "食費")

        html = web.do_categories({
            "action": ["move"], "name": ["外食"], "parent": ["食費"],
        })
        self.assertIn("食費 のサブカテゴリ", html)
        self.assertEqual(load_categories(self.categories_path)["parent_of"]["外食"], "食費")
        con = connect(self.db_path)
        category = con.execute(
            "SELECT category FROM transactions WHERE uid='restaurant'"
        ).fetchone()[0]
        con.close()
        self.assertEqual(category, "食費")

        web.do_categories({"action": ["move"], "name": ["外食"], "parent": [""]})
        categories = load_categories(self.categories_path)
        self.assertNotIn("外食", categories["parent_of"])
        self.assertIn("外食", categories["expense"])

    def test_dashboard_sums_subcategories_into_parent(self):
        path = self.categories_path
        save_categories(path, ["食費"], ["給与"], ["振替"],
                        {"expense": {"食費": ["外食"]}})
        web.reload_categories()
        con = connect(self.db_path)
        for uid, category, amount in (
            ("food", "食費", -100),
            ("restaurant", "外食", -200),
        ):
            con.execute(
                "INSERT INTO transactions(uid,account,date,description,amount,category) "
                "VALUES(?,?,?,?,?,?)",
                (uid, "bank", "2024-01-10", "test", amount, category),
            )
        con.commit()
        con.close()

        html = web.dashboard({"period": ["month"], "year": ["2024"], "month": ["2024-01"]})
        self.assertIn("食費", html)
        self.assertIn("300", html)
        self.assertNotIn("食費 / 外食", html)

        transactions = web.transactions({"category": ["食費"]})
        self.assertEqual(transactions.count("<td>test</td>"), 2)

    def test_cannot_create_a_third_level_by_moving_parent(self):
        save_categories(
            self.categories_path,
            ["食費", "住居"],
            ["給与"],
            ["振替"],
            {"expense": {"食費": ["外食"]}},
        )
        web.reload_categories()
        html = web.do_categories({
            "action": ["move"], "name": ["食費"], "parent": ["住居"],
        })
        self.assertIn("先にサブカテゴリを移動してください", html)
        self.assertNotIn("食費", load_categories(self.categories_path)["parent_of"])


if __name__ == "__main__":
    unittest.main()
