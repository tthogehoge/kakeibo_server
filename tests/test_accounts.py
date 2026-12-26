import tempfile
import unittest
from pathlib import Path

from kakeibo.db import connect
import kakeibo.web as web


class AccountsPageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "kakeibo.db"
        self.old_db = web.CFG["db"]
        web.CFG["db"] = str(self.path)

    def tearDown(self):
        web.CFG["db"] = self.old_db
        self.tmp.cleanup()

    def test_empty(self):
        self.assertIn("データがありません", web.accounts_page())

    def test_balances_and_links(self):
        con = connect(self.path)
        rows = (("銀行", "2024-01-01", 100, 5000), ("銀行", "2024-02-01", -100, None),
                ("A&B", "2024-01-01", -300, None), ("A&B", "2024-03-01", -200, None))
        for i, (account, day, amount, balance) in enumerate(rows):
            con.execute(
                "INSERT INTO transactions(uid,account,date,description,amount,balance) "
                "VALUES(?,?,?,?,?,?)", (str(i), account, day, "test", amount, balance))
        con.commit()
        con.close()

        html = web.accounts_page()
        self.assertIn("2口座", html)
        self.assertIn("2024-01-01 の残高", html)
        self.assertIn("取引の累計", html)
        self.assertIn(">4,500</b>", html)
        self.assertIn('href="/transactions?account=A%26B"', html)


if __name__ == "__main__":
    unittest.main()
