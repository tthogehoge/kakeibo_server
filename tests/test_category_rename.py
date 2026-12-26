import tempfile
import unittest
from pathlib import Path

from kakeibo.categorize import load_categories, load_rules, save_categories
from kakeibo.db import connect
import kakeibo.web as web


class CategoryRenameTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.categories_path = Path(self.tmp.name) / "categories.toml"
        self.rules_path = Path(self.tmp.name) / "rules.toml"
        self.db_path = Path(self.tmp.name) / "kakeibo.db"
        self.old_categories = web.CFG["categories"]
        self.old_rules = web.CFG["rules"]
        self.old_db = web.CFG["db"]
        web.CFG.update(
            categories=str(self.categories_path),
            rules=str(self.rules_path),
            db=str(self.db_path),
        )
        save_categories(
            self.categories_path,
            ["食費"],
            ["給与"],
            ["振替"],
            {"expense": {"食費": ["食材"]}},
        )
        self.rules_path.write_text(
            '[[rule]]\nkeyword = "food"\ncategory = "食費"\n\n'
            '[[rule]]\nkeyword = "groceries"\ncategory = "食材"\n',
            encoding="utf-8",
        )
        con = connect(self.db_path)
        for uid, description, category in (
            ("food", "lunch", "食費"),
            ("groceries", "market", "食材"),
        ):
            con.execute(
                "INSERT INTO transactions(uid,account,date,description,amount,category) "
                "VALUES(?,?,?,?,?,?)",
                (uid, "bank", "2024-01-10", description, -100, category),
            )
        con.commit()
        con.close()
        web.reload_categories()

    def tearDown(self):
        web.CFG.update(
            categories=self.old_categories,
            rules=self.old_rules,
            db=self.old_db,
        )
        web.reload_categories()
        self.tmp.cleanup()

    def test_renaming_parent_updates_children_transactions_and_rules(self):
        html = web.do_categories({
            "action": ["rename"],
            "name": ["食費"],
            "new_name": ["生活費"],
        })
        self.assertIn("名前を変更しました: 食費 → 生活費", html)
        categories = load_categories(self.categories_path)
        self.assertIn("生活費", categories["expense"])
        self.assertEqual(categories["parent_of"]["食材"], "生活費")
        rules = load_rules(self.rules_path)
        self.assertEqual([rule.category for rule in rules], ["生活費", "食材"])

        con = connect(self.db_path)
        result = {
            row["uid"]: row["category"]
            for row in con.execute("SELECT uid,category FROM transactions")
        }
        con.close()
        self.assertEqual(result, {"food": "生活費", "groceries": "食材"})

    def test_renaming_subcategory_updates_its_references(self):
        html = web.do_categories({
            "action": ["rename"],
            "name": ["食材"],
            "new_name": ["食料品"],
        })
        self.assertIn("名前を変更しました: 食材 → 食料品", html)
        categories = load_categories(self.categories_path)
        self.assertEqual(categories["parent_of"]["食料品"], "食費")
        self.assertNotIn("食材", categories["all"])
        self.assertEqual([rule.category for rule in load_rules(self.rules_path)],
                         ["食費", "食料品"])
        con = connect(self.db_path)
        category = con.execute(
            "SELECT category FROM transactions WHERE uid='groceries'"
        ).fetchone()[0]
        con.close()
        self.assertEqual(category, "食料品")

    def test_rejects_duplicate_category_name_without_changing_data(self):
        html = web.do_categories({
            "action": ["rename"],
            "name": ["食費"],
            "new_name": ["給与"],
        })
        self.assertIn("同じ名前のカテゴリがすでにあります", html)
        self.assertIn("食費", load_categories(self.categories_path)["all"])


if __name__ == "__main__":
    unittest.main()
