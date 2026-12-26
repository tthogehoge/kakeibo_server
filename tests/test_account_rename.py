import tempfile
import unittest
from datetime import date
from pathlib import Path

from kakeibo.categorize import load_rules
from kakeibo.db import connect, insert_many, rename_account
from kakeibo.parse import Tx
import kakeibo.web as web


class AccountRenameTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "kakeibo.db"
        self.old_cfg = dict(web.CFG)
        web.CFG.update(db=str(self.path), rules=str(Path(self.tmp.name) / "rules.toml"))
        self.con = connect(self.path)

    def tearDown(self):
        self.con.close()
        web.CFG.update(self.old_cfg)
        self.tmp.cleanup()

    def add(self, account, *txs):
        return insert_many(self.con, account, list(txs), lambda t, a: "")

    def accounts(self):
        return [r[0] for r in self.con.execute("SELECT account FROM transactions ORDER BY id")]

    def test_reimport_after_rename_and_merge(self):
        plain = Tx(date(2024, 1, 1), "plain", -100)
        with_balance = Tx(date(2024, 1, 2), "balance", -200, 800)
        self.add("A", plain, with_balance)
        self.add("B", Tx(date(2024, 1, 3), "b", -300))
        rename_account(self.con, "A", "B")
        rename_account(self.con, "B", "C")
        self.assertEqual(self.accounts(), ["C", "C", "C"])
        self.assertEqual(self.add("A", plain, with_balance), (0, 2))
        self.assertEqual(self.add("A", Tx(date(2024, 2, 1), "new", -1)), (1, 0))
        self.assertEqual(self.accounts()[-1], "C")

    def test_rename_back_removes_redirect(self):
        self.add("A", Tx(date(2024, 1, 1), "x", -1))
        rename_account(self.con, "A", "B")
        rename_account(self.con, "B", "A")
        rows = self.con.execute("SELECT old_name,new_name FROM account_aliases").fetchall()
        self.assertEqual([tuple(r) for r in rows], [("B", "A")])

    def test_web_rename_updates_rules_and_rejects_empty(self):
        self.add("A", Tx(date(2024, 1, 1), "x", -1))
        Path(web.CFG["rules"]).write_text(
            '[[rule]]\nkeyword = "x"\ncategory = "食費"\naccount = "A"\n', encoding="utf-8")
        self.assertIn("入力してください", web.do_rename_account({"old": "A", "new": " "}))
        self.assertIn("ルール1件も更新", web.do_rename_account({"old": "A", "new": "B"}))
        self.assertEqual(load_rules(web.CFG["rules"])[0].account_raw, "B")
        self.assertEqual(self.accounts(), ["B"])


if __name__ == "__main__":
    unittest.main()
