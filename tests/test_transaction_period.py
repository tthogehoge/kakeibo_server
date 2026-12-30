import tempfile
import unittest
from pathlib import Path

from kakeibo.db import connect
import kakeibo.web as web


class TransactionPeriodTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        path = Path(self.tmp.name) / "kakeibo.db"
        self.old_db = web.CFG["db"]
        web.CFG["db"] = str(path)
        con = connect(path)
        dates = ["2023-12-31"] + ["2024-01-15"] * 501
        for i, day in enumerate(dates):
            con.execute(
                "INSERT INTO transactions(uid,account,date,description,amount) VALUES(?,?,?,?,?)",
                (str(i), "bank", day, "test", -10),
            )
        con.commit()
        con.close()

    def tearDown(self):
        web.CFG["db"] = self.old_db
        self.tmp.cleanup()

    def test_period_is_normalized(self):
        self.assertEqual(web._period({"month": ["2024-01"]}), ("2024", "2024-01", ""))
        self.assertEqual(web._period({"year": ["2025"], "month": ["2024-01"]}), ("2025", "", ""))
        self.assertEqual(web._period({"day": ["2024-02-30"]}), ("", "", ""))

    def test_adjacent_period_crosses_boundaries(self):
        self.assertEqual(web._adjacent_period("2024", "2024-01", "", -1), {"month": "2023-12"})
        self.assertEqual(web._adjacent_period("2023", "2023-12", "2023-12-31", 1),
                         {"month": "2024-01", "day": "2024-01-01"})

    def test_controls_keep_period_and_filters(self):
        html = web.transactions({"month": ["2024-01"], "account": ["bank"]})
        self.assertIn('<option value="2024" selected>', html)
        self.assertIn('<option value="2024-01" selected>', html)
        self.assertIn("/transactions?account=bank&amp;month=2023-12", html)

    def test_count_and_total_include_rows_beyond_display_limit(self):
        html = web.transactions({"year": ["2024"]})
        self.assertIn("501件", html)
        self.assertIn("-5,010", html)

    def test_pages_show_rows_beyond_first_500(self):
        first = web.transactions({"year": ["2024"]})
        self.assertIn("次の500件", first)
        self.assertIn("page=2", first)
        self.assertNotIn('/transaction/edit?id=2"', first)

        second = web.transactions({"year": ["2024"], "page": ["2"]})
        self.assertIn('/transaction/edit?id=2"', second)
        self.assertNotIn('/transaction/edit?id=502"', second)
        self.assertIn("前の500件", second)
        self.assertIn("page=1", second)
        self.assertIn("2 / 2ページ", second)
        self.assertNotIn('data-next-page="true">次の500件', second)

    def test_infinite_scroll_loads_next_page(self):
        html = web.transactions({"year": ["2024"]})
        self.assertIn('id="transaction-rows"', html)
        self.assertIn('id="transaction-pagination"', html)
        self.assertIn('data-next-page="true"', html)
        self.assertIn('window.addEventListener("scroll"', html)
        self.assertIn("loadNextTransactions()", html)
        self.assertIn("new DOMParser()", html)
        self.assertIn('document.addEventListener("change"', html)

    def test_pagination_keeps_filters(self):
        html = web.transactions({"year": ["2024"], "account": ["bank"], "q": ["test"]})
        self.assertIn(
            "/transactions?year=2024&amp;account=bank&amp;q=test&amp;page=2",
            html,
        )

    def test_search_date_links_to_transaction_anchor(self):
        html = web.search_page({"q": ["test"]})
        self.assertIn(
            'href="/transactions?month=2024-01&amp;transaction_id=502#transaction-502"',
            html,
        )

    def test_transaction_date_links_to_its_month(self):
        html = web.transactions({"day": ["2024-01-15"]})
        self.assertIn(
            '<a href="/transactions?month=2024-01&amp;transaction_id=502#transaction-502">'
            '2024-01-15</a>',
            html,
        )

    def test_transaction_focus_opens_page_containing_target(self):
        html = web.transactions({"day": ["2024-01-15"], "transaction_id": ["2"]})
        self.assertIn('id="transaction-2"', html)
        self.assertIn("2 / 2ページ", html)
        self.assertNotIn('id="transaction-502"', html)


if __name__ == "__main__":
    unittest.main()
