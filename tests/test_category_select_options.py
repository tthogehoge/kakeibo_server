import tempfile
import unittest
from pathlib import Path

from kakeibo.db import connect
import kakeibo.web as web


class CategorySelectOptionsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "kakeibo.db"
        self.old_db = web.CFG["db"]
        web.CFG["db"] = str(self.db_path)
        connect(self.db_path).close()

    def tearDown(self):
        web.CFG["db"] = self.old_db
        self.tmp.cleanup()

    def test_options_use_optgroups_by_kind(self):
        html = web.category_select_options("食費")
        self.assertIn('<optgroup label="支出">', html)
        self.assertIn('<optgroup label="収入">', html)
        self.assertIn('<optgroup label="振替・移動など">', html)
        self.assertIn('value="食費" selected', html)

    def test_transactions_and_search_use_optgroups(self):
        con = connect(self.db_path)
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("c1", "A銀行", "2024-01-10", "テスト", -100, "食費"),
        )
        con.commit()
        con.close()
        tx = web.transactions({})
        self.assertIn('<optgroup label="支出">', tx)
        self.assertIn('<optgroup label="収入">', tx)
        search = web.search_page({"q": ["テスト"]})
        self.assertIn('<optgroup label="支出">', search)
        self.assertIn('<optgroup label="収入">', search)
