import tempfile
import unittest
from datetime import date
from pathlib import Path

from kakeibo.categorize import Rule, add_rule, load_rules, matching_rule, save_rules
from kakeibo.db import connect
from kakeibo.parse import Tx
import kakeibo.web as web


class ExactMatchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "kakeibo.db"
        self.rules_path = Path(self.tmp.name) / "rules.toml"
        self.old_db = web.CFG["db"]
        self.old_rules = web.CFG["rules"]
        self.old_last = web.LAST_CATEGORY
        web.CFG["db"] = str(self.db_path)
        web.CFG["rules"] = str(self.rules_path)
        web.LAST_CATEGORY = ""
        connect(self.db_path).close()

    def tearDown(self):
        web.CFG["db"] = self.old_db
        web.CFG["rules"] = self.old_rules
        web.LAST_CATEGORY = self.old_last
        self.tmp.cleanup()

    def test_matching_rule_exact_vs_partial(self):
        rules = [
            Rule(keyword="給与", category="給与", keyword_raw="給与", keyword_exact=True),
            Rule(keyword="給与", category="給与部分", keyword_raw="給与", keyword_exact=False),
        ]
        self.assertEqual(
            matching_rule(Tx(date(2024, 1, 10), "給与", 100), "bank", rules).category,
            "給与",
        )
        self.assertEqual(
            matching_rule(Tx(date(2024, 1, 10), "給与振込", 100), "bank", rules).category,
            "給与部分",
        )
        self.assertIsNone(
            matching_rule(Tx(date(2024, 1, 10), "賞与", 100), "bank",
                          [rules[0]]),
        )

    def test_add_rule_persists_exact(self):
        add_rule(self.rules_path, "給与振込", "給与", keyword_exact=True)
        rules = load_rules(self.rules_path)
        self.assertTrue(rules[0].keyword_exact)
        text = self.rules_path.read_text(encoding="utf-8")
        self.assertIn("exact = true", text)
        # round-trip via save_rules
        save_rules(self.rules_path, rules)
        rules2 = load_rules(self.rules_path)
        self.assertTrue(rules2[0].keyword_exact)

    def test_search_exact_match_sql(self):
        con = connect(self.db_path)
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("e1", "A銀行", "2024-01-10", "給与", 100, ""),
        )
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("e2", "A銀行", "2024-01-11", "給与振込", 200, ""),
        )
        con.commit()
        con.close()
        html = web.search_page({"q": ["給与"], "q_exact": ["1"]})
        self.assertIn("給与", html)
        self.assertIn('value="1" checked', html)  # q_exact checked
        # partial would include 給与振込; exact should not show 振込 row amount 200
        self.assertNotIn(">200<", html)
        html_partial = web.search_page({"q": ["給与"]})
        self.assertIn(">200<", html_partial)

    def test_all_accounts_button_clears_account(self):
        con = connect(self.db_path)
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("a1", "A銀行", "2024-01-10", "ATM", -100, ""),
        )
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("a2", "B銀行", "2024-01-11", "ATM", -200, ""),
        )
        con.commit()
        con.close()
        html = web.search_page({"q": ["ATM"], "account": ["A銀行"], "all_accounts": ["1"]})
        self.assertIn("口座をすべてで検索", html)
        self.assertIn("-100", html)
        self.assertIn("-200", html)
        # account select should not keep A銀行 selected after clear
        self.assertNotRegex(html, r'<option value="A銀行" selected>')
