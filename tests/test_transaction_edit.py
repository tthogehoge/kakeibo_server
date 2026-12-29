import tempfile
import unittest
from datetime import date
from pathlib import Path

from kakeibo.db import connect, insert_many
from kakeibo.parse import Tx
import kakeibo.web as web


class TransactionEditTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "kakeibo.db"
        self.original_db = web.CFG["db"]
        web.CFG["db"] = str(self.db_path)
        con = connect(self.db_path)
        self.imported_tx = Tx(date(2024, 1, 15), "食料品", -100)
        insert_many(con, "ろうきん", [self.imported_tx], lambda *_: "食費", "gnucash.csv")
        self.tx_id = con.execute("SELECT id FROM transactions").fetchone()[0]
        self.uid = con.execute("SELECT uid FROM transactions WHERE id=?", (self.tx_id,)).fetchone()[0]
        con.close()

    def tearDown(self):
        web.CFG["db"] = self.original_db
        self.tmp.cleanup()

    def test_edit_preserves_import_identity_and_reimport_does_not_duplicate(self):
        html = web.do_edit_transaction({
            "id": str(self.tx_id),
            "date": "2024-01-16",
            "account": "ろうきん",
            "description": "修正済み摘要",
            "amount": "-200",
            "category": "食費",
        })
        self.assertIn("保存しました", html)

        con = connect(self.db_path)
        added, skipped = insert_many(
            con, "ろうきん", [self.imported_tx], lambda *_: "食費", "gnucash.csv"
        )
        row = con.execute("SELECT * FROM transactions WHERE id=?", (self.tx_id,)).fetchone()
        count = con.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        con.close()

        self.assertEqual((added, skipped), (0, 1))
        self.assertEqual(count, 1)
        self.assertEqual(row["uid"], self.uid)
        self.assertEqual((row["date"], row["description"], row["amount"]),
                         ("2024-01-16", "修正済み摘要", -200))

    def test_transactions_list_links_to_edit_form(self):
        html = web.transactions({})
        self.assertIn(f"/transaction/edit?id={self.tx_id}", html)
        self.assertIn('action="/transaction/delete"', html)
        self.assertIn("残高なしのため摘要が変わると再取り込みされる可能性", html)
        form = web.transaction_edit_page(str(self.tx_id))
        self.assertIn('name="description" value="食料品"', form)
        self.assertIn('name="amount" value="-100"', form)
        self.assertIn("詳細（読み取り専用）", form)
        self.assertIn("残高: なし", form)
        self.assertIn(f"UID: <code>{self.uid}</code>", form)
        self.assertIn("取込ファイル: gnucash.csv", form)
        self.assertIn("取込日時:", form)

    def test_edit_page_shows_balance_and_import_details(self):
        con = connect(self.db_path)
        tx = Tx(date(2024, 2, 1), "残高あり摘要", -500, 12000)
        insert_many(con, "ろうきん", [tx], lambda *_: "食費", "bank.csv")
        row = con.execute(
            "SELECT id,uid FROM transactions WHERE description=?", ("残高あり摘要",)
        ).fetchone()
        con.close()

        form = web.transaction_edit_page(str(row["id"]))
        self.assertIn("残高: 12,000 円", form)
        self.assertIn(f"UID: <code>{row['uid']}</code>", form)
        self.assertIn("取込ファイル: bank.csv", form)
        self.assertIn("取込日時:", form)
        self.assertNotIn('name="balance"', form)

    def test_transactions_list_shows_recorded_and_calculated_balance(self):
        con = connect(self.db_path)
        tx = Tx(date(2024, 2, 1), "残高あり摘要", -500, 12000)
        insert_many(con, "ろうきん", [tx], lambda *_: "食費", "bank.csv")
        con.close()

        html = web.transactions({"account": ["ろうきん"]})
        self.assertIn('<th class="n">残高</th>', html)
        self.assertIn('<td class="n pos">12,000</td>', html)
        self.assertIn(
            '<td class="n calculated-balance" title="累積計算（取引金額から算出）">12,500</td>',
            html,
        )
        self.assertNotIn(">なし</td>", html)

        all_accounts = web.transactions({})
        self.assertNotIn('<th class="n">残高</th>', all_accounts)
        self.assertNotIn('<td class="n pos">12,000</td>', all_accounts)
        self.assertNotIn('<td class="n calculated-balance"', all_accounts)
        self.assertNotIn(">なし</td>", all_accounts)

    def test_transactions_list_calculates_balances_in_date_order(self):
        con = connect(self.db_path)
        insert_many(
            con,
            "DREAMe-W",
            [
                Tx(date(2024, 3, 3), "3日目", -500),
                Tx(date(2024, 3, 1), "1日目", -1000),
                Tx(date(2024, 3, 2), "2日目", 200),
            ],
            lambda *_: "食費",
        )
        con.close()

        html = web.transactions({"account": ["DREAMe-W"]})
        for balance in ("-1,000", "-800", "-1,300"):
            self.assertIn(
                f'<td class="n calculated-balance" title="累積計算（取引金額から算出）">{balance}</td>',
                html,
            )

    def test_deleting_imported_transaction_keeps_reimport_tombstone(self):
        self.assertTrue(web.delete_transaction(self.tx_id))

        con = connect(self.db_path)
        count = con.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        tombstone = con.execute(
            "SELECT uid FROM deleted_transactions"
        ).fetchone()["uid"]
        added, skipped = insert_many(
            con, "ろうきん", [self.imported_tx], lambda *_: "食費", "gnucash.csv"
        )
        count_after_import = con.execute(
            "SELECT COUNT(*) FROM transactions"
        ).fetchone()[0]
        con.close()

        self.assertEqual(count, 0)
        self.assertEqual(tombstone, self.uid)
        self.assertEqual((added, skipped), (0, 1))
        self.assertEqual(count_after_import, 0)

    def test_import_deduplicates_description_variants_by_balance_identity(self):
        csv_tx = Tx(date(2024, 2, 1), "CSV摘要", -500, 12000)
        pdf_tx = Tx(date(2024, 2, 1), "PDF摘要", -500, 12000)
        different_balance_tx = Tx(date(2024, 2, 1), "別取引", -500, 11500)
        con = connect(self.db_path)
        first = insert_many(con, "ろうきん", [csv_tx], lambda *_: "食費")
        duplicate = insert_many(con, "ろうきん", [pdf_tx], lambda *_: "食費")
        different = insert_many(
            con, "ろうきん", [different_balance_tx], lambda *_: "食費"
        )
        count = con.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        con.close()

        self.assertEqual(first, (1, 0))
        self.assertEqual(duplicate, (0, 1))
        self.assertEqual(different, (1, 0))
        self.assertEqual(count, 3)

    def test_deleted_balance_identity_blocks_description_variant_reimport(self):
        tx = Tx(date(2024, 2, 1), "CSV摘要", -500, 12000)
        con = connect(self.db_path)
        insert_many(con, "ろうきん", [tx], lambda *_: "食費")
        tx_id = con.execute(
            "SELECT id FROM transactions WHERE description=?", ("CSV摘要",)
        ).fetchone()["id"]
        con.close()
        self.assertTrue(web.delete_transaction(tx_id))

        con = connect(self.db_path)
        added, skipped = insert_many(
            con,
            "ろうきん",
            [Tx(date(2024, 2, 1), "PDF摘要", -500, 12000)],
            lambda *_: "食費",
        )
        count = con.execute(
            "SELECT COUNT(*) FROM transactions WHERE date='2024-02-01'"
        ).fetchone()[0]
        con.close()

        self.assertEqual((added, skipped), (0, 1))
        self.assertEqual(count, 0)

    def test_duplicates_page_lists_matching_balance_candidates(self):
        con = connect(self.db_path)
        candidate_ids = []
        no_balance_ids = []
        for uid, description, balance in (
            ("dup-csv", "CSV摘要", 12000),
            ("dup-pdf", "PDF摘要", 12000),
            ("not-duplicate", "別取引", 11500),
            ("no-balance-1", "振込 ミツビシマテリア", None),
            ("no-balance-2", "振込 ミツビシマテリアル(カ", None),
            ("same-amount-1", "振込 タイヘイヨウセメント", None),
            ("same-amount-2", "振込 シヨウワサンギヨウ", None),
        ):
            cursor = con.execute(
                "INSERT INTO transactions(uid,account,date,description,amount,balance,category) "
                "VALUES(?,?,?,?,?,?,?)",
                (uid, "ろうきん", "2024-02-01", description, -500, balance, "食費"),
            )
            if uid == "dup-pdf":
                candidate_ids.append(cursor.lastrowid)
            if uid == "no-balance-2":
                no_balance_ids.append(cursor.lastrowid)
        con.commit()
        con.close()

        html = web.duplicates_page()
        self.assertIn("CSV摘要", html)
        self.assertIn("PDF摘要", html)
        self.assertNotIn("別取引", html)
        self.assertIn("振込 ミツビシマテリア", html)
        self.assertIn("振込 ミツビシマテリアル(カ", html)
        self.assertNotIn("振込 タイヘイヨウセメント", html)
        self.assertNotIn("振込 シヨウワサンギヨウ", html)
        self.assertIn("残高なし・摘要類似（要確認）", html)
        self.assertIn("摘要類似を要確認候補", html)
        self.assertIn('action="/duplicates/delete-selected"', html)
        self.assertIn('name="delete"', html)
        self.assertIn('data-balance-missing="false"', html)
        self.assertIn('data-balance-missing="true"', html)
        self.assertTrue(web.delete_transaction(candidate_ids[0]))
        self.assertTrue(web.delete_transaction(no_balance_ids[0]))
        self.assertIn("重複候補はありません", web.duplicates_page())

    def test_duplicates_page_shows_more_than_500_candidates(self):
        con = connect(self.db_path)
        transactions = []
        for i in range(501):
            for suffix in ("a", "b"):
                transactions.append(
                    (
                        f"many-{i}-{suffix}",
                        "bank",
                        "2024-03-01",
                        f"candidate-{i}-{suffix}",
                        -1000 - i,
                        5000 + i,
                        "食費",
                    )
                )
        con.executemany(
            "INSERT INTO transactions(uid,account,date,description,amount,balance,category) "
            "VALUES(?,?,?,?,?,?,?)",
            transactions,
        )
        con.commit()
        con.close()

        html = web.duplicates_page()
        self.assertIn("1002件", html)
        self.assertIn("candidate-500-a", html)
        self.assertIn("candidate-500-b", html)
        self.assertNotIn("最大500件表示", html)

    def test_no_balance_candidates_separate_similar_pairs_with_same_amount(self):
        descriptions = (
            "振込 タイヘイヨウセメ",
            "振込 タイヘイヨウセメント",
            "振込 シヨウワサンギヨ",
            "振込 シヨウワサンギヨウ",
        )
        con = connect(self.db_path)
        con.executemany(
            "INSERT INTO transactions(uid,account,date,description,amount,balance) "
            "VALUES(?,?,?,?,?,NULL)",
            [
                (f"pair-{i}", "じぶん銀行", "2018-12-04", description, -11953)
                for i, description in enumerate(descriptions)
            ],
        )
        con.commit()
        con.close()

        html = web.duplicates_page()
        for description in descriptions:
            self.assertIn(description, html)
        self.assertIn("4件", html)
        self.assertIn("一致数</th>", html)

    def test_no_balance_dash_variant_descriptions_are_candidates(self):
        con = connect(self.db_path)
        con.executemany(
            "INSERT INTO transactions(uid,account,date,description,amount,balance,category) "
            "VALUES(?,?,?,?,?,?,?)",
            (
                ("dash-ascii", "中国銀行", "2018-12-25", "ミツイイ-アンドエスシ", 509489, None, "給与"),
                ("dash-minus", "中国銀行", "2018-12-25", "ミツイイ−アンドエスシス", 509489, 123456, "給与"),
            ),
        )
        con.commit()
        con.close()

        groups = web._duplicate_candidate_groups()
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]["rows"]), 2)
        html = web.duplicates_page()
        self.assertIn("ミツイイ-アンドエスシ", html)
        self.assertIn("ミツイイ−アンドエスシス", html)
        self.assertIn("摘要類似・要確認", html)

    def test_similar_descriptions_with_different_balances_are_not_candidates(self):
        con = connect(self.db_path)
        con.executemany(
            "INSERT INTO transactions(uid,account,date,description,amount,balance) "
            "VALUES(?,?,?,?,?,?)",
            (
                ("balance-old", "じぶん銀行", "2018-12-04", "振込 タイヘイヨウセメ", 11953, 200000),
                ("balance-new", "じぶん銀行", "2018-12-04", "振込 タイヘイヨウセメント", 11953, 188047),
            ),
        )
        con.commit()
        con.close()

        html = web.duplicates_page()
        self.assertNotIn("振込 タイヘイヨウセメ", html)
        self.assertNotIn("振込 タイヘイヨウセメント", html)
        self.assertIn("重複候補はありません", html)

    def test_bulk_delete_checked_candidates_and_tombstones_deleted_candidates(self):
        con = connect(self.db_path)
        ids = {}
        for uid, description, amount, balance in (
            ("balance-a", "CSV summary", -500, 12000),
            ("balance-b", "PDF summary", -500, 12000),
            ("no-balance-a", "振込 サンプルカイシャ", -700, None),
            ("no-balance-b", "振込 サンプルカイシャ(カ", -700, None),
        ):
            cursor = con.execute(
                "INSERT INTO transactions(uid,account,date,description,amount,balance) "
                "VALUES(?,?,?,?,?,?)",
                (uid, "じぶん銀行", "2018-12-04", description, amount, balance),
            )
            ids[uid] = cursor.lastrowid
        con.commit()
        con.close()

        page = web.duplicates_page()
        self.assertIn("未チェックの明細はそのまま残します", page)
        self.assertIn("チェックした明細を削除", page)
        self.assertNotIn("表示中をすべて選択", page)
        self.assertIn('name="delete"', page)
        self.assertNotIn('name="keep"', page)
        self.assertEqual(page.count('id="duplicate-auto-check-all"'), 1)
        self.assertEqual(page.count('id="duplicate-clear-check-all"'), 1)
        self.assertIn("候補全部自動チェック", page)
        self.assertIn("候補全部チェック解除", page)
        self.assertNotIn('class="duplicate-auto-check"', page)
        self.assertNotIn('class="duplicate-clear-check"', page)
        empty_result = web.do_delete_duplicate_candidates({"delete": []})
        self.assertIn("削除する明細を1件以上選択してください", empty_result)
        invalid_result = web.do_delete_duplicate_candidates({
            "delete": [str(self.tx_id)],
        })
        self.assertIn("選択内容が候補一覧と異なる", invalid_result)
        all_deleted_result = web.do_delete_duplicate_candidates({
            "delete": [str(ids["balance-a"]), str(ids["balance-b"])],
        })
        self.assertIn("各候補グループで残す明細を1件以上未チェック", all_deleted_result)
        result = web.do_delete_duplicate_candidates({
            "delete": [str(ids["balance-b"]), str(ids["no-balance-a"])],
        })
        self.assertIn("2件を削除し、2件を残しました", result)
        self.assertIn("重複候補はありません", result)

        con = connect(self.db_path)
        remaining = con.execute(
            "SELECT COUNT(*) FROM transactions WHERE uid IN ('balance-a','no-balance-b')"
        ).fetchone()[0]
        deleted_uid_count = con.execute(
            "SELECT COUNT(*) FROM deleted_transactions"
        ).fetchone()[0]
        deleted_balance_key_count = con.execute(
            "SELECT COUNT(*) FROM deleted_transaction_keys"
        ).fetchone()[0]
        con.close()
        self.assertEqual(remaining, 2)
        self.assertEqual(deleted_uid_count, 2)
        self.assertEqual(deleted_balance_key_count, 1)

    def test_bulk_delete_allows_partial_group_selection(self):
        con = connect(self.db_path)
        ids = {}
        for uid, account, balance in (
            ("partial-a1", "a", 1000),
            ("partial-a2", "a", 1000),
            ("partial-a3", "a", 1000),
            ("partial-b1", "b", 2000),
            ("partial-b2", "b", 2000),
        ):
            cursor = con.execute(
                "INSERT INTO transactions(uid,account,date,description,amount,balance) "
                "VALUES(?,?,?,?,?,?)",
                (uid, account, "2024-05-01", f"description-{uid}", -500, balance),
            )
            ids[uid] = cursor.lastrowid
        con.commit()
        con.close()

        result = web.do_delete_duplicate_candidates({
            "delete": [str(ids["partial-a2"])],
        })
        self.assertIn("1件を削除し、4件を残しました", result)
        self.assertNotIn("description-partial-a2", result)
        for uid in ("partial-a1", "partial-a3", "partial-b1", "partial-b2"):
            self.assertIn(f"description-{uid}", result)

        con = connect(self.db_path)
        remaining = con.execute(
            "SELECT uid FROM transactions WHERE uid LIKE 'partial-%'"
        ).fetchall()
        con.close()
        self.assertEqual(
            {row["uid"] for row in remaining},
            {"partial-a1", "partial-a3", "partial-b1", "partial-b2"},
        )

    def test_ignore_duplicate_group_hides_it_without_deleting_transactions(self):
        con = connect(self.db_path)
        for uid, account, balance in (
            ("ignore-a1", "a", 1000),
            ("ignore-a2", "a", 1000),
            ("ignore-b1", "b", 2000),
            ("ignore-b2", "b", 2000),
        ):
            con.execute(
                "INSERT INTO transactions(uid,account,date,description,amount,balance) "
                "VALUES(?,?,?,?,?,?)",
                (uid, account, "2024-04-01", f"description-{uid}", -500, balance),
            )
        con.commit()
        con.close()

        groups = web._duplicate_candidate_groups()
        self.assertEqual(len(groups), 2)
        group_a = next(
            g for g in groups if any(r["uid"] == "ignore-a1" for r in g["rows"])
        )
        page = web.duplicates_page()
        self.assertEqual(page.count('formaction="/duplicates/ignore"'), 2)
        self.assertEqual(page.count(">重複ではない</button>"), 2)

        result = web.do_ignore_duplicate_group({"group_key": [group_a["key"]]})
        self.assertIn("非表示にしました", result)
        self.assertNotIn("description-ignore-a1", result)
        self.assertNotIn("description-ignore-a2", result)
        self.assertIn("description-ignore-b1", result)
        self.assertIn("description-ignore-b2", result)
        self.assertEqual(len(web._duplicate_candidate_groups()), 1)
        self.assertNotIn("description-ignore-a1", web.duplicates_page())

        con = connect(self.db_path)
        transaction_count = con.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        ignored_count = con.execute(
            "SELECT COUNT(*) FROM ignored_duplicate_groups"
        ).fetchone()[0]
        con.close()
        self.assertEqual(transaction_count, 5)
        self.assertEqual(ignored_count, 1)

    def test_manual_transaction_form_and_save(self):
        form = web.manual_transaction_page()
        self.assertIn('action="/transaction/new"', form)
        for name in ("date", "account", "description", "amount", "balance", "category"):
            self.assertIn(f'name="{name}"', form)
        self.assertNotIn('name="direction"', form)
        self.assertIn('href="/transaction/new"', web.transactions({}))
        self.assertIn('<option value="" selected>自動分類（ルール・未分類）</option>', form)
        self.assertIn("金額（入金=+ / 出金=-）", form)

        fields = {
            "date": ["2024-02-03"],
            "account": ["現金"],
            "description": ["手動登録"],
            "amount": ["-500"],
            "balance": ["12000"],
            "category": ["食費"],
        }
        result = web.do_manual_transaction(fields)
        self.assertIn("明細を登録しました", result)
        self.assertIn("手動登録", result)

        con = connect(self.db_path)
        row = con.execute(
            "SELECT * FROM transactions WHERE description=?", ("手動登録",)
        ).fetchone()
        con.close()
        self.assertIsNotNone(row)
        self.assertEqual(
            (row["account"], row["date"], row["amount"], row["balance"],
             row["category"], row["source"]),
            ("現金", "2024-02-03", -500, 12000, "食費", "手動登録"),
        )
        self.assertTrue(row["uid"])

    def test_manual_transaction_rejects_duplicate_and_invalid_input(self):
        fields = {
            "date": ["2024-02-03"],
            "account": ["現金"],
            "description": ["手動登録"],
            "amount": ["-500"],
            "balance": [""],
            "category": ["食費"],
        }
        web.do_manual_transaction(fields)
        duplicate = web.do_manual_transaction(fields)
        self.assertIn("すでに登録されている", duplicate)

        invalid_fields = dict(fields)
        invalid_fields["date"] = ["not-a-date"]
        invalid = web.do_manual_transaction(invalid_fields)
        self.assertIn("日付・金額・残高", invalid)

        con = connect(self.db_path)
        count = con.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        con.close()
        self.assertEqual(count, 2)

    def test_manual_transaction_applies_rules_when_category_is_empty(self):
        rules_path = Path(self.tmp.name) / "manual-rules.toml"
        rules_path.write_text(
            """[[rule]]
keyword = "年会費"
category = "会員費"
account = "DREAMe-W"
direction = "expense"
""",
            encoding="utf-8",
        )
        old_rules = web.CFG["rules"]
        web.CFG["rules"] = str(rules_path)
        try:
            result = web.do_manual_transaction({
                "date": ["2024-03-01"],
                "account": ["DREAMe-W"],
                "description": ["年会費"],
                "amount": ["-1000"],
                "balance": [""],
            })
            con = connect(self.db_path)
            row = con.execute(
                "SELECT category,amount FROM transactions WHERE description=?", ("年会費",)
            ).fetchone()
            con.close()
        finally:
            web.CFG["rules"] = old_rules
        self.assertIn("明細を登録しました", result)
        self.assertEqual((row["category"], row["amount"]), ("会員費", -1000))

    def test_manual_transaction_applies_income_rule_for_positive_amount(self):
        rules_path = Path(self.tmp.name) / "manual-income-rules.toml"
        rules_path.write_text(
            """[[rule]]
keyword = "給与"
category = "給与"
account = "DREAMe-W"
direction = "income"
""",
            encoding="utf-8",
        )
        old_rules = web.CFG["rules"]
        web.CFG["rules"] = str(rules_path)
        try:
            result = web.do_manual_transaction({
                "date": ["2024-03-02"],
                "account": ["DREAMe-W"],
                "description": ["給与"],
                "amount": ["200000"],
                "balance": [""],
            })
            con = connect(self.db_path)
            row = con.execute(
                "SELECT category,amount FROM transactions WHERE description=?", ("給与",)
            ).fetchone()
            con.close()
        finally:
            web.CFG["rules"] = old_rules
        self.assertIn("明細を登録しました", result)
        self.assertEqual((row["category"], row["amount"]), ("給与", 200000))


if __name__ == "__main__":
    unittest.main()
