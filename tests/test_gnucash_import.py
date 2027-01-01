import tempfile
import unittest
from pathlib import Path

from kakeibo.parse import parse_csv, rows_to_txs
from kakeibo.profile import Profile


class GnuCashImportTest(unittest.TestCase):
    def test_imports_only_the_selected_account_splits(self):
        profile = Profile(
            name="GnuCash ろうきん", account="ろうきん",
            date="日付", description="説明", amount="金額数値",
            filter_column="勘定科目フルネーム",
            filter_value="資産:流動資産:普通預金:ろうきん",
        )
        csv_data = (
            "日付,説明,勘定科目フルネーム,金額数値\n"
            "2005年03月31日,開始残高,資産:流動資産:普通預金:ろうきん,393869\n"
            "2005年03月31日,開始残高,純資産:開始残高,-393869\n"
            "2017年08月22日,ｻｲﾊﾂｺｳﾃｽｳﾘﾖｳ,資産:流動資産:普通預金:ろうきん,-1080\n"
            "2017年08月22日,ｻｲﾊﾂｺｳﾃｽｳﾘﾖｳ,費用:銀行手数料,1080\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "gnucash.csv"
            path.write_text(csv_data, encoding="utf-8")

            txs = parse_csv(path, profile)

        self.assertEqual(len(txs), 2)
        self.assertEqual(txs[0].date.isoformat(), "2005-03-31")
        self.assertEqual(txs[0].description, "開始残高")
        self.assertEqual(txs[0].amount, 393869)
        self.assertEqual(txs[1].amount, -1080)

    def test_filter_requires_both_column_and_value(self):
        profile = Profile(name="broken", account="account", filter_column="勘定科目")
        with self.assertRaisesRegex(ValueError, "両方指定"):
            rows_to_txs([["日付", "勘定科目"], ["2024/01/01", "銀行"]], profile)


if __name__ == "__main__":
    unittest.main()
