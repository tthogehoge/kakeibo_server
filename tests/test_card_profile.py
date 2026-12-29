import tempfile
import unittest
from pathlib import Path

from kakeibo.db import connect
from kakeibo.parse import parse_file
from kakeibo.profile import load_profile


CARD_CSV = """日付,内容,カテゴリ,金額
2018-01-31,radiko.jpプレミアム,WEBサービス,-¥378
2018-01-31,ヤフージャパン,WEBサービス,"-¥11,275"
2018-01-31,BIGLOBE利用料,インターネット,"-¥3,220"
"""


class CardProfileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.csv_path = Path(self.tmp.name) / "card.csv"
        self.csv_path.write_text(CARD_CSV, encoding="utf-8")
        self.profile_path = Path(self.tmp.name) / "card.toml"
        self.profile_path.write_text(
            'name = "カードサンプル"\n'
            'account = "カード"\n'
            'encoding = "utf-8-sig"\n'
            'header_row = 0\n'
            'date_format = "%Y-%m-%d"\n'
            'date = "日付"\n'
            'description = ["内容", "カテゴリ"]\n'
            'amount = "金額"\n'
            'amount_sign = 1\n',
            encoding="utf-8",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_parse_card_csv(self):
        p = load_profile(self.profile_path)
        txs = parse_file(self.csv_path, p)
        self.assertEqual(len(txs), 3)

        # 1件目: radiko.jpプレミアム -378
        self.assertEqual(txs[0].date.isoformat(), "2018-01-31")
        self.assertEqual(txs[0].amount, -378)
        self.assertIn("radiko.jpプレミアム", txs[0].description)
        self.assertIn("WEBサービス", txs[0].description)

        # 2件目: ヤフージャパン -11275
        self.assertEqual(txs[1].amount, -11275)
        self.assertIn("ヤフージャパン", txs[1].description)

        # 3件目: BIGLOBE利用料 -3220
        self.assertEqual(txs[2].amount, -3220)
        self.assertIn("BIGLOBE利用料", txs[2].description)

    def test_amount_sign(self):
        p = load_profile(self.profile_path)
        txs = parse_file(self.csv_path, p)
        # すべて出金（マイナス）
        for tx in txs:
            self.assertLess(tx.amount, 0)

    def test_total_amount(self):
        p = load_profile(self.profile_path)
        txs = parse_file(self.csv_path, p)
        total = sum(tx.amount for tx in txs)
        self.assertEqual(total, -378 - 11275 - 3220)


if __name__ == "__main__":
    unittest.main()
