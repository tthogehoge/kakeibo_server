import tempfile
import unittest
from pathlib import Path

from kakeibo.categorize import load_rules
from kakeibo.db import connect
import kakeibo.web as web


class RulesBulkUpdateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.rules_path = Path(self.tmp.name) / "rules.toml"
        self.db_path = Path(self.tmp.name) / "kakeibo.db"
        self.old_rules = web.CFG["rules"]
        self.old_db = web.CFG["db"]
        web.CFG["rules"] = str(self.rules_path)
        web.CFG["db"] = str(self.db_path)
        self.rules_path.write_text(
            '[[rule]]\nkeyword = "Coffee"\ncategory = "食費"\naccount = "Bank A"\nday_from = 10\nday_to = 20\n\n'
            '[[rule]]\nkeyword = "Coffee Shop"\ncategory = "食費"\naccount = "Bank A"\n\n'
            '[[rule]]\nkeyword = "Salary"\ncategory = "給与"\naccount = "Bank B"\n',
            encoding="utf-8",
        )

    def tearDown(self):
        web.CFG["rules"] = self.old_rules
        web.CFG["db"] = self.old_db
        self.tmp.cleanup()

    def test_search_and_bulk_update_only_selected_matching_rules(self):
        html = web.rules_page(q={
            "keyword": ["Coffee"],
            "account": ["Bank A"],
            "category": ["食費"],
        })
        self.assertIn("2件 / 全3件", html)
        self.assertIn("Coffee Shop", html)
        self.assertNotIn(">Salary<", html)
        self.assertIn("表示中をすべて選択", html)
        self.assertIn("チェックしたルールだけ", html)

        html = web.do_rules({
            "action": ["bulk_update"],
            "selected": ["0", "1"],
            "keyword": ["Coffee"],
            "account": ["Bank A"],
            "category": ["食費"],
            "bulk_account": ["Bank C"],
            "bulk_category": ["娯楽"],
        })
        self.assertIn("2件のルールを変更しました", html)

        rules = load_rules(self.rules_path)
        self.assertEqual([(r.account_raw, r.category) for r in rules[:2]],
                         [("Bank C", "娯楽"), ("Bank C", "娯楽")])
        self.assertEqual((rules[0].day_from, rules[0].day_to), (10, 20))
        self.assertEqual((rules[2].account_raw, rules[2].category), ("Bank B", "給与"))
        self.assertEqual([r.keyword_raw for r in rules], ["Coffee", "Coffee Shop", "Salary"])

    def test_bulk_update_can_clear_account_condition(self):
        html = web.do_rules({
            "action": ["bulk_update"],
            "selected": ["2"],
            "bulk_account": [""],
            "clear_account": ["1"],
            "bulk_category": [""],
        })
        self.assertIn("1件のルールを変更しました", html)
        rules = load_rules(self.rules_path)
        self.assertEqual(rules[2].account_raw, "")
        self.assertEqual(rules[2].category, "給与")

    def test_bulk_update_requires_selection_and_a_change(self):
        before = self.rules_path.read_text(encoding="utf-8")
        html = web.do_rules({"action": ["bulk_update"], "selected": []})
        self.assertIn("変更するルールを選択してください", html)
        self.assertEqual(self.rules_path.read_text(encoding="utf-8"), before)

    def test_delete_preserves_current_search_filters(self):
        filters = {
            "keyword": ["Coffee"],
            "account": ["Bank A"],
            "category": ["食費"],
            "direction_filter": ["any"],
        }
        before = web.rules_page(q=filters)
        self.assertIn('<input type="hidden" name="keyword" value="Coffee">', before)
        self.assertIn('<input type="hidden" name="direction_filter" value="any">', before)

        html = web.do_rules({
            "action": ["delete"],
            "index": ["0"],
            **filters,
        })

        self.assertIn("削除しました: Coffee", html)
        self.assertIn("1件 / 全2件", html)
        self.assertIn("Coffee Shop", html)
        self.assertNotIn(">Salary<", html)
        self.assertIn('<option value="any" selected>区分指定なし</option>', html)

    def test_reapply_only_unclassified_or_overwrite_as_checked(self):
        self.rules_path.write_text(
            '[[rule]]\nkeyword = "Coffee"\ncategory = "食費"\naccount = "Bank A"\n\n'
            '[[rule]]\nkeyword = "Coffee"\ncategory = "娯楽"\naccount = "Bank A"\n',
            encoding="utf-8",
        )
        con = connect(self.db_path)
        for uid, description, category in (
            ("classified", "Coffee purchase", "医療"),
            ("unclassified", "Coffee purchase", "未分類"),
            ("not-matching", "Bus fare", "未分類"),
        ):
            con.execute(
                "INSERT INTO transactions(uid,account,date,description,amount,category) "
                "VALUES(?,?,?,?,?,?)",
                (uid, "Bank A", "2024-01-15", description, -100, category),
            )
        con.commit()
        con.close()

        fields = {
            "action": ["reapply"],
            "selected": ["0", "1"],
            "keyword": ["Coffee"],
            "account": ["Bank A"],
            "category": [""],
        }
        html = web.do_rules(fields)
        self.assertIn("取引1件を更新しました", html)
        con = connect(self.db_path)
        categories = {
            row["uid"]: row["category"]
            for row in con.execute("SELECT uid,category FROM transactions")
        }
        con.close()
        self.assertEqual(categories, {
            "classified": "医療",
            "unclassified": "食費",
            "not-matching": "未分類",
        })

        html = web.do_rules({**fields, "overwrite": ["1"]})
        self.assertIn("取引2件を更新しました", html)
        con = connect(self.db_path)
        category = con.execute(
            "SELECT category FROM transactions WHERE uid='classified'"
        ).fetchone()[0]
        con.close()
        self.assertEqual(category, "食費")

    def test_reapply_uses_only_rules_matching_current_filters(self):
        self.rules_path.write_text(
            '[[rule]]\nkeyword = "Coffee"\ncategory = "食費"\naccount = "Bank A"\n\n'
            '[[rule]]\nkeyword = "Coffee"\ncategory = "娯楽"\naccount = "Bank A"\n',
            encoding="utf-8",
        )
        con = connect(self.db_path)
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("coffee", "Bank A", "2024-01-15", "Coffee purchase", -100, "食費"),
        )
        con.commit()
        con.close()

        html = web.do_rules({
            "action": ["reapply"],
            "selected": ["1"],
            "keyword": ["Coffee"],
            "account": ["Bank A"],
            "category": ["娯楽"],
            "overwrite": ["1"],
        })
        self.assertIn("1件の選択ルールを再適用", html)
        con = connect(self.db_path)
        category = con.execute(
            "SELECT category FROM transactions WHERE uid='coffee'"
        ).fetchone()[0]
        con.close()
        self.assertEqual(category, "娯楽")


if __name__ == "__main__":
    unittest.main()
