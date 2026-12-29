import tempfile
import unittest
from pathlib import Path

from kakeibo.parse import parse_file
from kakeibo.profile import load_profile


CARD_D_CSV = """ご利用日,ご利用先,支払区分,ご利用金額
2026/12/08,ダイソー,1回払い,110円
2026/12/08,鎌倉パスタ　倉敷店,1回払い,"3,928円"
"""


class CardDProfileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.csv_path = Path(self.tmp.name) / "card_d.csv"
        self.csv_path.write_text(CARD_D_CSV, encoding="utf-8")
        self.profile_path = Path(self.tmp.name) / "card_d.toml"
        self.profile_path.write_text(
            'name = "カードサンプル2"\n'
            'account = "カード2"\n'
            'encoding = "utf-8-sig"\n'
            'header_row = 0\n'
            'date_format = "%Y/%m/%d"\n'
            'date = "ご利用日"\n'
            'description = ["ご利用先", "支払区分"]\n'
            'amount = "ご利用金額"\n'
            'amount_sign = -1\n',
            encoding="utf-8",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_parse_card_d_csv(self):
        p = load_profile(self.profile_path)
        txs = parse_file(self.csv_path, p)
        self.assertEqual(len(txs), 2)

        # 1件目: ダイソー -110
        self.assertEqual(txs[0].date.isoformat(), "2026-12-08")
        self.assertEqual(txs[0].amount, -110)
        self.assertIn("ダイソー", txs[0].description)
        self.assertIn("1回払い", txs[0].description)

        # 2件目: 鎌倉パスタ -3928
        self.assertEqual(txs[1].amount, -3928)
        self.assertIn("鎌倉パスタ", txs[1].description)

    def test_amount_sign_is_negative(self):
        p = load_profile(self.profile_path)
        txs = parse_file(self.csv_path, p)
        # すべて出金（マイナス）
        for tx in txs:
            self.assertLess(tx.amount, 0)

    def test_total_amount(self):
        p = load_profile(self.profile_path)
        txs = parse_file(self.csv_path, p)
        total = sum(tx.amount for tx in txs)
        self.assertEqual(total, -110 - 3928)

    def test_amount_with_yen_symbol(self):
        """円記号付きの金額が正しくパースできること"""
        p = load_profile(self.profile_path)
        txs = parse_file(self.csv_path, p)
        self.assertEqual(txs[0].amount, -110)      # 110円
        self.assertEqual(txs[1].amount, -3928)     # 3,928円


if __name__ == "__main__":
    unittest.main()
