import tempfile
import unittest
from pathlib import Path

from kakeibo.categorize import load_categories, save_categories
from kakeibo.db import connect
import kakeibo.web as web


class CategoryKindTest(unittest.TestCase):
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
            {"expense": {"食費": ["食材"]}},
        )
        con = connect(self.db_path)
        for uid, category in (("parent", "食費"), ("child", "食材")):
            con.execute(
                "INSERT INTO transactions(uid,account,date,description,amount,category) "
                "VALUES(?,?,?,?,?,?)",
                (uid, "bank", "2024-01-10", "test", -100, category),
            )
        con.commit()
        con.close()
        web.reload_categories()

    def tearDown(self):
        web.CFG["categories"] = self.old_categories
        web.CFG["db"] = self.old_db
        web.reload_categories()
        self.tmp.cleanup()

    def test_changing_parent_kind_moves_its_subcategories_too(self):
        html = web.do_categories({
            "action": ["change_kind"],
            "name": ["食費"],
            "new_kind": ["neutral"],
        })
        self.assertIn("食費 を 振替に変更しました", html)
        categories = load_categories(self.categories_path)
        self.assertNotIn("食費", categories["expense"])
        self.assertEqual(categories["neutral_roots"][-1], "食費")
        self.assertEqual(categories["parent_of"]["食材"], "食費")
        self.assertIn("食材", categories["neutral"])

        con = connect(self.db_path)
        rows = {
            row["uid"]: row["category"]
            for row in con.execute("SELECT uid,category FROM transactions")
        }
        con.close()
        self.assertEqual(rows, {"parent": "食費", "child": "食材"})

    def test_changing_subcategory_kind_promotes_it_to_a_root(self):
        html = web.do_categories({
            "action": ["change_kind"],
            "name": ["食材"],
            "new_kind": ["income"],
        })
        self.assertIn("（サブカテゴリから独立）", html)
        categories = load_categories(self.categories_path)
        self.assertNotIn("食材", categories["parent_of"])
        self.assertIn("食材", categories["income"])
        self.assertNotIn("食材", categories["subcategories"]["expense"].get("食費", []))

    def test_category_page_exposes_kind_change(self):
        html = web.categories_page()
        self.assertIn('name="new_kind"', html)
        self.assertIn("分類変更", html)


if __name__ == "__main__":
    unittest.main()
