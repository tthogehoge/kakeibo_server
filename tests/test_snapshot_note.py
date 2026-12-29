import json
import tempfile
import unittest
from pathlib import Path

from kakeibo.db import connect, add_balance_snapshot, list_balance_snapshots
from kakeibo.parse import parse_snapshots_file
from kakeibo.profile import Profile
import kakeibo.web as web


TERM_DEPOSIT_CSV = """預入番号,種類,元金,継続方法,利息受取区分,預入日,期間,満期日,利率,課税区分,ステータス
001,自由金利型期日指定定期預金,"\\579",自動継続,元金成長型,2025/07/28,3年,2028/07/28,0.27000%,分離課税,-
002,スーパー定期,"\\3,172",自動継続,元金成長型,2026/01/21,1年,2027/01/21,0.25000%,分離課税,-
"""

SECURITIES_CSV = """銘柄コード,銘柄名,数量,単価,評価額,約定日
1234,A株,100,1000,"100,000",2024/01/15
5678,B株,50,2000,"100,000",2024/06/20
"""


class SnapshotNoteJsonTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_term_deposit_note_is_json(self):
        csv_path = Path(self.tmp.name) / "term.csv"
        csv_path.write_text(TERM_DEPOSIT_CSV, encoding="utf-8")
        p = Profile(
            name="定期預金", account="定期預金", type="balance",
            date="預入日", balance="元金",
            note=["預入番号", "種類", "満期日", "利率"],
        )
        snapshots = parse_snapshots_file(csv_path, p)
        self.assertEqual(len(snapshots), 2)
        note = json.loads(snapshots[0]["note"])
        self.assertEqual(note["預入番号"], "001")
        self.assertEqual(note["種類"], "自由金利型期日指定定期預金")
        self.assertEqual(note["満期日"], "2028/07/28")
        self.assertEqual(note["利率"], "0.27000%")

    def test_securities_note_is_json(self):
        csv_path = Path(self.tmp.name) / "sec.csv"
        csv_path.write_text(SECURITIES_CSV, encoding="utf-8")
        p = Profile(
            name="証券口座", account="証券口座", type="balance",
            date="約定日", balance="評価額",
            note=["銘柄コード", "銘柄名", "数量", "単価"],
        )
        snapshots = parse_snapshots_file(csv_path, p)
        self.assertEqual(len(snapshots), 2)
        note = json.loads(snapshots[0]["note"])
        self.assertEqual(note["銘柄コード"], "1234")
        self.assertEqual(note["銘柄名"], "A株")
        self.assertEqual(note["数量"], "100")
        self.assertEqual(note["単価"], "1000")

    def test_note_skips_empty_and_dash_values(self):
        csv_path = Path(self.tmp.name) / "test.csv"
        csv_path.write_text(
            "番号,備考,金額,日付\n001,-,1000,2024/01/01\n",
            encoding="utf-8",
        )
        p = Profile(
            name="test", account="test", type="balance",
            date="日付", balance="金額", note=["番号", "備考"],
        )
        snapshots = parse_snapshots_file(csv_path, p)
        note = json.loads(snapshots[0]["note"])
        self.assertEqual(note["番号"], "001")
        self.assertNotIn("備考", note)  # "-" は除外


class FormatNoteTest(unittest.TestCase):
    def test_format_json_note(self):
        note = json.dumps({"銘柄名": "A株", "数量": "100", "単価": "1000"}, ensure_ascii=False)
        html = web.format_note(note)
        self.assertIn("銘柄名", html)
        self.assertIn("A株", html)
        self.assertIn("数量", html)
        self.assertIn("100", html)
        self.assertIn("単価", html)
        self.assertIn("1000", html)

    def test_format_plain_text_note(self):
        html = web.format_note("1年物の定期預金")
        self.assertIn("1年物の定期預金", html)

    def test_format_empty_note(self):
        html = web.format_note("")
        self.assertEqual(html, "")

    def test_format_note_escapes_html(self):
        note = json.dumps({"備考": "<script>alert(1)</script>"}, ensure_ascii=False)
        html = web.format_note(note)
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)


class SnapshotNoteWebTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "kakeibo.db"
        self.old_db = web.CFG["db"]
        web.CFG["db"] = str(self.db_path)

    def tearDown(self):
        web.CFG["db"] = self.old_db
        self.tmp.cleanup()

    def test_accounts_page_displays_structured_note(self):
        con = connect(self.db_path)
        note = json.dumps(
            {"銘柄名": "A株", "数量": "100", "単価": "1000"},
            ensure_ascii=False,
        )
        add_balance_snapshot(con, "証券口座", "2024-01-15", 100000, note)
        con.close()
        html = web.accounts_page()
        self.assertIn("証券口座", html)
        self.assertIn("銘柄名", html)
        self.assertIn("A株", html)
        self.assertIn("数量", html)
        self.assertIn("100", html)

    def test_accounts_page_displays_plain_note(self):
        con = connect(self.db_path)
        add_balance_snapshot(con, "定期預金", "2024-01-01", 1000000, "1年物")
        con.close()
        html = web.accounts_page()
        self.assertIn("定期預金", html)
        self.assertIn("1年物", html)


if __name__ == "__main__":
    unittest.main()
