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


if __name__ == "__main__":
    unittest.main()
