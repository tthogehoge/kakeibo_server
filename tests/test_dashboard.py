import tempfile
import unittest
from pathlib import Path

from kakeibo.db import connect
import kakeibo.web as web


class DashboardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "kakeibo.db"
        web.CFG["db"] = str(self.db_path)
        con = connect(self.db_path)
        for date in ("2023-12-10", "2024-01-15", "2024-05-20", "2025-03-01"):
            category = "給与" if date == "2025-03-01" else "食費"
            con.execute(
                "INSERT INTO transactions(uid,account,date,description,amount,category) "
                "VALUES(?,?,?,?,?,?)",
                (date, "bank", date, "test", -100 if date != "2025-03-01" else 500, category),
            )
        con.commit()
        con.close()

    def tearDown(self):
        self.tmp.cleanup()

    def test_default_dashboard_uses_yearly_view(self):
        html = web.dashboard({})
        self.assertIn("年別収支", html)
        self.assertIn(">2023<", html)
        self.assertIn(">2024<", html)
        self.assertIn(">2025<", html)
        self.assertNotIn(">2024-01<", html)

    def test_monthly_view_shows_selected_years_twelve_months(self):
        html = web.dashboard({"period": ["month"], "year": ["2024"]})
        self.assertIn("2024年 月別収支", html)
        self.assertIn('<option value="2024-01"', html)
        self.assertIn('<option value="2024-12"', html)

    def test_monthly_view_shows_income_and_expense_charts(self):
        html = web.dashboard({
            "period": ["month"],
            "year": ["2024"],
            "month": ["2024-01"],
        })
        self.assertIn("2024-01 の収入・支出内訳", html)
        self.assertIn("収入内訳", html)
        self.assertIn("支出内訳", html)
        self.assertIn("円グラフ", html)
        self.assertIn("食費", html)
        self.assertIn('class="pie-slice"', html)
        self.assertIn("data-tooltip=", html)
        self.assertIn("pie-tooltip", html)

    def test_dashboard_shows_asset_trend(self):
        html = web.dashboard({"period": ["month"], "year": ["2024"], "month": ["2024-05"]})
        self.assertIn("資産推移（2024年）", html)
        self.assertIn("最新資産", html)
        self.assertIn("前期間比", html)
        self.assertIn("aria-label=\"資産推移\"", html)


if __name__ == "__main__":
    unittest.main()
