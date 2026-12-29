import tempfile
import unittest
from pathlib import Path

from kakeibo.db import connect
import kakeibo.web as web


class CategoryParentFilterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "kakeibo.db"
        self.old_db = web.CFG["db"]
        web.CFG["db"] = str(self.db_path)
        con = connect(self.db_path)
        # 親: 食費 / 子: 外食 が categories.toml にある想定。無ければ親だけでも可
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("p1", "A銀行", "2024-01-10", "親のみ", -100, "食費"),
        )
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("c1", "A銀行", "2024-01-11", "子", -200, "外食"),
        )
        con.commit()
        con.close()

    def tearDown(self):
        web.CFG["db"] = self.old_db
        self.tmp.cleanup()

    def test_parent_only_excludes_children(self):
        html = web.transactions({"category": ["食費"]})
        self.assertIn("親のみ", html)
        self.assertNotIn(">子<", html)
        self.assertIn("サブカテゴリも含む", html)

    def test_parent_with_children_includes(self):
        # 外食が食費の子でない環境でも with_children は親+子リストを使う
        children = web._CATS["subcategories"].get("expense", {}).get("食費", [])
        if "外食" not in children:
            self.skipTest("categories.toml に 食費/外食 がない")
        html = web.transactions({
            "category": ["食費"],
            "category_with_children": ["1"],
        })
        self.assertIn("親のみ", html)
        self.assertIn("子", html)

    def test_search_parent_only(self):
        html = web.search_page({"filter_category": ["食費"]})
        self.assertIn("このカテゴリのみ", html)
        self.assertIn("親のみ", html)
        self.assertNotIn(">-200<", html)

    def test_search_with_children(self):
        children = web._CATS["subcategories"].get("expense", {}).get("食費", [])
        if "外食" not in children:
            self.skipTest("categories.toml に 食費/外食 がない")
        html = web.search_page({
            "filter_category": ["食費"],
            "filter_with_children": ["1"],
        })
        self.assertIn("サブカテゴリ含む", html)
        self.assertIn("親のみ", html)
        self.assertIn(">-200<", html)
