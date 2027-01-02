import sys
import types
import unittest
from unittest import mock

from kakeibo.parse import parse_pdf
from kakeibo.profile import Profile


HEADER = ["ご利用年月日", "ご利用内容／店名", "ご利用金額(円)", "割引額(円)"]


def fake_pdfplumber(*pages):
    """pages はページごとの表のリスト。"""
    class Page:
        def __init__(self, tables):
            self.tables = tables

        def extract_tables(self, settings=None):
            return self.tables

    class Pdf:
        def __enter__(self):
            self.pages = [Page(t) for t in pages]
            return self

        def __exit__(self, *exc):
            return False

    return types.SimpleNamespace(open=lambda path: Pdf())


class PdfImportTest(unittest.TestCase):
    profile = Profile(
        name="t", account="t", type="pdf", date="ご利用年月日",
        description="ご利用内容／店名", amount=["ご利用金額(円)", "割引額(円)"],
        amount_sign=-1,
    )

    def parse(self, *pages):
        with mock.patch.dict(sys.modules, {"pdfplumber": fake_pdfplumber(*pages)}):
            return parse_pdf("x.pdf", self.profile)

    def test_details_after_other_tables(self):
        txs = self.parse(
            [[["お支払日", "ご請求額"], ["2026/08/27", "1,000"]]],
            [[HEADER, ["2026/07/02", "店A", "648", "-32"], ["", "合 計", "648", "-32"]]],
            [[HEADER, ["2026/07/06", "店B", "740", ""]]],
            [[["2026/07/07", "店C", "613", "-30"]]],
        )
        self.assertEqual(
            [(t.date.isoformat(), t.description, t.amount) for t in txs],
            [("2026-07-02", "店A", -616), ("2026-07-06", "店B", -740),
             ("2026-07-07", "店C", -583)],
        )

    def test_missing_detail_table(self):
        with self.assertRaisesRegex(KeyError, "表がPDFにありません"):
            self.parse([[["お支払日", "ご請求額"]]])


if __name__ == "__main__":
    unittest.main()
