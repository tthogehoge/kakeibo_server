import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlencode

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

        # 既定は親カテゴリのみ
        transactions = web.transactions({"category": ["食費"]})
        self.assertEqual(transactions.count("<td>test</td>"), 1)
        # サブカテゴリも含む
        transactions = web.transactions({
            "category": ["食費"], "category_with_children": ["1"],
        })
        self.assertEqual(transactions.count("<td>test</td>"), 2)

    def test_dashboard_expense_drilldown_shows_subcategory_breakdown(self):
        save_categories(
            self.categories_path,
            ["食費", "住居"],
            ["給与"],
            ["振替"],
            {"expense": {"食費": ["外食", "コンビニ"]}},
        )
        web.reload_categories()
        con = connect(self.db_path)
        for uid, category, amount in (
            ("food-direct", "食費", -100),
            ("restaurant", "外食", -200),
            ("convenience", "コンビニ", -50),
            ("housing", "住居", -70),
        ):
            con.execute(
                "INSERT INTO transactions(uid,account,date,description,amount,category) "
                "VALUES(?,?,?,?,?,?)",
                (uid, "bank", "2024-01-10", uid, amount, category),
            )
        con.commit()
        con.close()

        html = web.dashboard({"year": ["2024"]})
        self.assertIn(f'href="/?year=2024&{urlencode({"category": "食費"})}"', html)
        self.assertIn('data-dashboard-drilldown="1"', html)
        self.assertIn('id="dashboard-period-controls"', html)
        self.assertIn('id="dashboard-income-expense-breakdown"', html)
        self.assertIn('id="dashboard-category-breakdown"', html)
        self.assertIn("fetch(url", html)
        self.assertIn("window.history.pushState", html)
        self.assertIn('window.addEventListener("popstate"', html)

        html = web.dashboard({"year": ["2024"], "category": ["食費"]})
        self.assertIn("支出内訳: 食費", html)
        self.assertIn("食費の内訳（2024年）", html)
        self.assertIn("食費（親カテゴリ）", html)
        self.assertIn("外食", html)
        self.assertIn("コンビニ", html)
        self.assertNotIn(">住居</a>", html)
        self.assertIn(">-100</td>", html)
        self.assertIn(">-200</td>", html)
        self.assertIn(">-50</td>", html)
        self.assertIn(
            f'href="/transactions?year=2024&{urlencode({"category": "外食"})}"', html
        )
        self.assertIn('href="/?year=2024"', html)

        all_period_html = web.dashboard({"category": ["食費"]})
        self.assertIn("食費の内訳（全期間）", all_period_html)
        self.assertIn("外食", all_period_html)

    def test_dashboard_orders_rolled_up_categories_by_total_amount(self):
        save_categories(
            self.categories_path,
            ["食費", "住居"],
            ["給与"],
            ["振替"],
            {"expense": {"食費": ["外食", "コンビニ"]}},
        )
        web.reload_categories()
        con = connect(self.db_path)
        for uid, category, amount in (
            ("housing", "住居", -150),
            ("restaurant", "外食", -100),
            ("convenience", "コンビニ", -100),
        ):
            con.execute(
                "INSERT INTO transactions(uid,account,date,description,amount,category) "
                "VALUES(?,?,?,?,?,?)",
                (uid, "bank", "2024-01-10", uid, amount, category),
            )
        con.commit()
        con.close()

        html = web.dashboard({"year": ["2024"]})
        category_table = html.split('id="dashboard-category-breakdown"', 1)[1]
        self.assertLess(category_table.index("食費</a>"), category_table.index("住居</a>"))
        breakdown = html.split('id="dashboard-income-expense-breakdown"', 1)[1].split(
            'id="dashboard-category-breakdown"', 1
        )[0]
        self.assertLess(breakdown.index("食費</a>"), breakdown.index("住居</a>"))

    def _three_levels(self):
        save_categories(
            self.categories_path, ["食費", "住居"], ["給与"], ["振替"],
            {"expense": {"食費": ["外食"], "外食": ["昼食"]}},
        )
        web.reload_categories()
        con = connect(self.db_path)
        for uid, category, amount in (
            ("food", "食費", -100), ("restaurant", "外食", -200), ("lunch", "昼食", -400),
        ):
            con.execute(
                "INSERT INTO transactions(uid,account,date,description,amount,category) "
                "VALUES(?,?,?,?,?,?)",
                (uid, "bank", "2024-01-10", uid, amount, category),
            )
        con.commit()
        con.close()

    def test_third_level_rollup_filter_and_drilldown(self):
        self._three_levels()
        self.assertEqual(web.category_label("昼食"), "食費 / 外食 / 昼食")
        self.assertIn(">　　昼食</option>", web.category_select_options())
        html = web.transactions({"category": ["食費"], "category_with_children": ["1"]})
        self.assertIn("<td>lunch</td>", html)
        self.assertIn(">-700</td>", web.dashboard({"year": ["2024"]}))
        html = web.dashboard({"year": ["2024"], "category": ["食費"]})
        self.assertIn(">-600</td>", html)
        self.assertIn(f'href="/?year=2024&{urlencode({"category": "外食"})}"', html)
        html = web.dashboard({"year": ["2024"], "category": ["外食"]})
        self.assertIn(">-400</td>", html)
        self.assertIn("食費の内訳に戻る", html)

    def test_move_subtree_and_reject_cycle(self):
        self._three_levels()
        html = web.do_categories({"action": ["move"], "name": ["食費"], "parent": ["昼食"]})
        self.assertIn("移動先の親カテゴリが不正です", html)
        web.do_categories({"action": ["move"], "name": ["外食"], "parent": ["住居"]})
        parents = load_categories(self.categories_path)["parent_of"]
        self.assertEqual((parents["外食"], parents["昼食"]), ("住居", "外食"))

    def test_rename_change_kind_and_delete_middle_level(self):
        self._three_levels()
        html = web.do_categories({"action": ["delete"], "name": ["外食"]})
        self.assertIn("先にサブカテゴリを削除または移動してください", html)
        web.do_categories({"action": ["rename"], "name": ["外食"], "new_name": ["外で食事"]})
        self.assertEqual(load_categories(self.categories_path)["parent_of"]["昼食"], "外で食事")
        web.do_categories({"action": ["change_kind"], "name": ["外で食事"], "new_kind": ["neutral"]})
        categories = load_categories(self.categories_path)
        self.assertNotIn("外で食事", categories["parent_of"])
        self.assertEqual(categories["kind_of"]["昼食"], "neutral")
        self.assertEqual(categories["parent_of"]["昼食"], "外で食事")

    def test_load_rejects_cyclic_parents(self):
        self.categories_path.write_text(
            'expense = ["食費"]\n[subcategories.expense]\n"a" = ["b"]\n"b" = ["a"]\n',
            encoding="utf-8",
        )
        with self.assertRaises(ValueError):
            load_categories(self.categories_path)
        self.categories_path.write_text('expense = ["食費"]\n', encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
