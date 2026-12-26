import tempfile
import unittest
from datetime import date
from pathlib import Path

from kakeibo.categorize import Rule, add_rule, load_rules, matching_rule, save_rules
from kakeibo.db import connect
from kakeibo.parse import Tx
import kakeibo.web as web


class AmountFilterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "kakeibo.db"
        self.rules_path = Path(self.tmp.name) / "rules.toml"
        self.old_db = web.CFG["db"]
        self.old_rules = web.CFG["rules"]
        web.CFG["db"] = str(self.db_path)
        web.CFG["rules"] = str(self.rules_path)
        self.rules_path.write_text("# rules\n", encoding="utf-8")
        con = connect(self.db_path)
        for uid, amount, desc in (
            ("a1", -500, "ATM 小"),
            ("a2", -10000, "ATM 中"),
            ("a3", -25000, "ATM 大"),
            ("a4", 8000, "入金"),
        ):
            con.execute(
                "INSERT INTO transactions(uid,account,date,description,amount,category) "
                "VALUES(?,?,?,?,?,?)",
                (uid, "bank", "2024-01-10", desc, amount, "未分類"),
            )
        con.commit()
        con.close()

    def tearDown(self):
        web.CFG["db"] = self.old_db
        web.CFG["rules"] = self.old_rules
        self.tmp.cleanup()

    def test_search_filters_by_amount_absolute(self):
        html = web.search_page({"q": ["ATM"], "amount_max": ["10000"]})
        self.assertIn("ATM 小", html)
        self.assertIn("ATM 中", html)
        self.assertNotIn("ATM 大", html)
        self.assertIn('name="amount_max"', html)
        self.assertIn('value="10000"', html)

        html = web.search_page({"amount_min": ["10000"], "amount_max": ["10000"]})
        self.assertIn("ATM 中", html)
        self.assertNotIn("ATM 小", html)
        self.assertNotIn("ATM 大", html)

    def test_rule_matches_amount_max(self):
        rules = [Rule(keyword="ATM", category="現金", amount_max=10000, keyword_raw="ATM")]
        self.assertEqual(
            matching_rule(Tx(date(2024, 1, 10), "ATM 出金", -5000), "bank", rules).category,
            "現金",
        )
        self.assertIsNone(matching_rule(Tx(date(2024, 1, 10), "ATM 出金", -15000), "bank", rules))

    def test_register_rule_with_amount_from_search(self):
        html = web.do_search_rule({
            "q": ["ATM"],
            "category": ["現金"],
            "direction": ["expense"],
            "amount_max": ["10000"],
        })
        self.assertIn("ルールを登録しました", html)
        self.assertIn("金額10000円以下", html)
        rules = load_rules(self.rules_path)
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0].amount_max, 10000)
        self.assertIsNone(rules[0].amount_min)
        self.assertEqual(rules[0].direction, "expense")

        # rules page shows amount
        html = web.rules_page()
        self.assertIn("〜10000", html)
        self.assertIn("金額", html)

        # edit link carries amount
        self.assertIn("amount_max=10000", html)

    def test_save_and_load_amount_range(self):
        add_rule(self.rules_path, "FEE", "手数料", amount_min=100, amount_max=500)
        rules = load_rules(self.rules_path)
        self.assertEqual((rules[0].amount_min, rules[0].amount_max), (100, 500))
        save_rules(self.rules_path, rules)
        rules2 = load_rules(self.rules_path)
        self.assertEqual((rules2[0].amount_min, rules2[0].amount_max), (100, 500))
