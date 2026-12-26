import tempfile
import unittest
from datetime import date
from pathlib import Path

from kakeibo.categorize import Rule, load_rules, make_categorizer
from kakeibo.db import connect
from kakeibo.parse import Tx
import kakeibo.web as web


class RuleDirectionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.rules_path = Path(self.tmp.name) / "rules.toml"
        self.db_path = Path(self.tmp.name) / "kakeibo.db"
        self.old_rules = web.CFG["rules"]
        self.old_db = web.CFG["db"]
        web.CFG["rules"] = str(self.rules_path)
        web.CFG["db"] = str(self.db_path)
        self.rules_path.write_text(
            '[[rule]]\nkeyword = "transfer"\ncategory = "給与"\naccount = "bank"\ndirection = "income"\nday_from = 5\nday_to = 20\n\n'
            '[[rule]]\nkeyword = "shopping"\ncategory = "食費"\n',
            encoding="utf-8",
        )

    def tearDown(self):
        web.CFG["rules"] = self.old_rules
        web.CFG["db"] = self.old_db
        self.tmp.cleanup()

    def test_rule_direction_matches_amount_sign_and_legacy_rules_match_both(self):
        rules = [
            Rule("TRANSFER", "給与", direction="income"),
            Rule("TRANSFER", "食費", direction="expense"),
            Rule("SHOPPING", "通販"),
        ]
        categorize = make_categorizer(rules)
        self.assertEqual(categorize(Tx(date(2024, 1, 10), "transfer", 100), "bank"), "給与")
        self.assertEqual(categorize(Tx(date(2024, 1, 10), "transfer", -100), "bank"), "食費")
        self.assertEqual(categorize(Tx(date(2024, 1, 10), "shopping", -100), "bank"), "通販")
        self.assertEqual(categorize(Tx(date(2024, 1, 10), "shopping", 100), "bank"), "通販")

    def test_search_direction_filters_transactions_and_registers_rule_condition(self):
        con = connect(self.db_path)
        for uid, amount, description in (
            ("income", 100, "transfer income"),
            ("expense", -100, "transfer expense"),
            ("zero", 0, "transfer zero"),
        ):
            con.execute(
                "INSERT INTO transactions(uid,account,date,description,amount,category) "
                "VALUES(?,?,?,?,?,?)",
                (uid, "bank", "2024-01-10", description, amount, "未分類"),
            )
        con.commit()
        con.close()

        html = web.search_page({"q": ["transfer"], "direction": ["income"]})
        self.assertIn("transfer income", html)
        self.assertNotIn("transfer expense", html)
        self.assertNotIn("transfer zero", html)
        self.assertIn('<option value="income" selected>収入</option>', html)
        self.assertIn('<input type="hidden" name="direction" value="income">', html)

        html = web.do_search_rule({
            "category": ["給与"],
            "direction": ["income"],
            "q": ["transfer"],
        })
        self.assertIn("ルールを登録しました", html)
        self.assertEqual(load_rules(self.rules_path)[-1].direction, "income")

    def test_rule_edit_saves_and_preserves_direction(self):
        html = web.search_page({
            "q": ["transfer"], "edit": ["0"], "category": ["給与"],
        })
        self.assertIn('<option value="income" selected>収入</option>', html)

        html = web.do_search_rule({
            "category": ["給与"],
            "direction": ["expense"],
            "edit_index": ["0"],
            "q": ["transfer"],
            "account": ["bank"],
            "day_from": ["5"],
            "day_to": ["20"],
        })
        self.assertIn("更新しました", html)
        rules = load_rules(self.rules_path)
        self.assertEqual(len(rules), 2)
        self.assertEqual(rules[0].direction, "expense")
        self.assertEqual((rules[0].day_from, rules[0].day_to), (5, 20))
        self.assertEqual(rules[1].direction, "")

    def test_bulk_update_and_filter_by_direction(self):
        html = web.rules_page(q={"direction_filter": ["any"]})
        self.assertIn("shopping", html)
        self.assertNotIn(">transfer<", html)

        html = web.do_rules({
            "action": ["bulk_update"],
            "selected": ["0"],
            "keyword": [""],
            "account": [""],
            "category": [""],
            "direction_filter": [""],
            "bulk_direction": ["expense"],
        })
        self.assertIn("1件のルールを変更しました", html)
        rules = load_rules(self.rules_path)
        self.assertEqual(rules[0].direction, "expense")
        self.assertEqual((rules[0].category, rules[0].account_raw), ("給与", "bank"))
        self.assertEqual((rules[0].day_from, rules[0].day_to), (5, 20))
        self.assertEqual(rules[1].direction, "")


if __name__ == "__main__":
    unittest.main()
