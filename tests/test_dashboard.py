import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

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

    def test_default_dashboard_uses_all_period_yearly_view(self):
        html = web.dashboard({})
        self.assertIn("全期間収支", html)
        self.assertIn("カテゴリ別支出（全期間）", html)
        self.assertIn(">2023<", html)
        self.assertIn(">2024<", html)
        self.assertIn(">2025<", html)
        self.assertNotIn(">2024-01<", html)
        self.assertIn('name="year"', html)
        self.assertIn("全期間</option>", html)

    def test_year_selection_shows_twelve_months(self):
        html = web.dashboard({"year": ["2024"]})
        self.assertIn("2024年 月別収支", html)
        self.assertIn("カテゴリ別支出（2024年）", html)
        self.assertIn('<option value="2024-01"', html)
        self.assertIn('<option value="2024-12"', html)
        self.assertIn(">2024-01<", html)
        self.assertIn(">2024-12<", html)
        self.assertIn('name="month"', html)

    def test_year_selection_shows_income_and_expense_charts(self):
        con = connect(self.db_path)
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("year-income", "bank", "2024-02-01", "income", 1000, "給与"),
        )
        con.commit()
        con.close()

        html = web.dashboard({"year": ["2024"]})
        self.assertIn("2024年 の収入・支出内訳", html)
        self.assertIn("収入内訳", html)
        self.assertIn("支出内訳", html)
        self.assertEqual(html.count('aria-label="カテゴリ別円グラフ"'), 2)
        self.assertIn("/transactions?year=2024&category=", html)

    def test_breakdown_is_displayed_before_period_table(self):
        html = web.dashboard({"year": ["2024"]})
        self.assertLess(
            html.index('id="dashboard-income-expense-breakdown"'),
            html.index("2024年 月別収支"),
        )

    def test_year_unclassified_income_link_shows_empty_categories(self):
        con = connect(self.db_path)
        con.executemany(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            [
                ("year-unclassified-null", "bank", "2024-02-01", "null income", 1000, None),
                ("year-unclassified-empty", "bank", "2024-02-02", "empty income", 2000, ""),
            ],
        )
        con.commit()
        con.close()

        html = web.dashboard({"year": ["2024"]})
        self.assertIn("category=%E6%9C%AA%E5%88%86%E9%A1%9E", html)
        filtered = web.transactions({"year": ["2024"], "category": ["未分類"]})
        self.assertIn("2件 /", filtered)
        self.assertIn("null income", filtered)
        self.assertIn("empty income", filtered)
        self.assertNotIn("<td>test</td>", filtered)

    def test_month_selection_shows_daily_view(self):
        html = web.dashboard({"year": ["2024"], "month": ["2024-01"]})
        self.assertIn("2024-01 日別収支", html)
        self.assertIn("カテゴリ別支出（2024-01）", html)
        self.assertIn("<th>日</th>", html)
        self.assertIn(">2024-01-01<", html)
        self.assertIn(">2024-01-15<", html)
        self.assertIn(">2024-01-31<", html)
        self.assertIn("/transactions?month=2024-01&day=2024-01-15", html)
        self.assertIn("資産推移（2024-01）", html)
        filtered = web.transactions({"month": ["2024-01"], "day": ["2024-01-15"]})
        self.assertIn("2024-01-15", filtered)
        self.assertNotIn("2024-05-20", filtered)

    def test_daily_view_shows_income_and_expense_charts(self):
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
        self.assertIn("/transactions?month=2024-01&category=", html)

    def test_dashboard_shows_asset_trend(self):
        html = web.dashboard({"period": ["month"], "year": ["2024"], "month": ["2024-05"]})
        self.assertIn("資産推移（2024-05）", html)
        self.assertIn("最新資産", html)
        self.assertIn("前期間比", html)
        self.assertIn("aria-label=\"資産推移\"", html)

    def test_dashboard_renders_month_with_only_neutral_transactions(self):
        con = connect(self.db_path)
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("neutral-only-year", "bank", "2018-01-01", "振替", -500, "振替"),
        )
        con.commit()
        con.close()

        html = web.dashboard({"year": ["2018"]})
        self.assertIn("2018年 月別収支", html)
        self.assertIn(">2018-01<", html)


    def test_neutral_category_excluded_from_income_expense(self):
        con = connect(self.db_path)
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("xfer", "bank", "2024-01-20", "他口座へ", -3000, "振替"),
        )
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("xfer2", "bank", "2024-01-21", "他口座から", 3000, "振替"),
        )
        con.commit()
        con.close()
        html = web.dashboard({"period": ["month"], "year": ["2024"], "month": ["2024-01"]})
        self.assertIn("食費", html)
        self.assertIn(">2024-01-15<", html)
        self.assertNotIn(">振替<", html)

    def test_default_categories_include_bonus_and_dividend(self):
        self.assertIn("賞与", web.CATS)
        self.assertIn("配当", web.CATS)
        self.assertIn("振替", web.CATS)

    def test_load_categories_from_custom_file(self):
        from kakeibo.categorize import load_categories
        path = Path(self.tmp.name) / "cats.toml"
        path.write_text(
            'expense = ["おやつ"]\nincome = ["臨時収入"]\nneutral = ["内部振替"]\n',
            encoding="utf-8",
        )
        c = load_categories(path)
        self.assertEqual(c["expense"], ["おやつ"])
        self.assertEqual(c["income"], ["臨時収入"])
        self.assertEqual(c["neutral"], frozenset({"内部振替"}))
        self.assertEqual(c["all"], ["おやつ", "臨時収入", "内部振替"])


    def test_categories_page_lists_defaults(self):
        html = web.categories_page()
        self.assertIn("カテゴリを追加", html)
        self.assertIn("賞与", html)
        self.assertIn("配当", html)
        self.assertIn("振替", html)

    def test_categories_add_and_delete(self):
        path = Path(self.tmp.name) / "categories.toml"
        web.CFG["categories"] = str(path)
        # start from defaults written out
        from kakeibo.categorize import save_categories, load_categories
        c = load_categories()  # defaults
        save_categories(path, c["expense"], c["income"], list(c["neutral"]))
        web.reload_categories()
        html = web.do_categories({"action": ["add"], "kind": ["expense"], "name": ["おやつ"]})
        self.assertIn("追加しました: おやつ", html)
        self.assertIn("おやつ", load_categories(path)["expense"])
        html = web.do_categories({"action": ["delete"], "kind": ["expense"], "name": ["おやつ"]})
        self.assertIn("削除しました: おやつ", html)
        self.assertNotIn("おやつ", load_categories(path)["expense"])

    def test_transactions_use_select_not_free_input(self):
        html = web.transactions({})
        self.assertIn("<select name=\"category\"", html)
        self.assertNotIn("datalist", html)
        self.assertNotIn("自由入力", html)

    def test_transaction_category_change_updates_without_form_submit(self):
        con = connect(self.db_path)
        cursor = con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("category-async", "A銀行", "2024-01-10", "買い物", -100, "食費"),
        )
        tx_id = cursor.lastrowid
        con.commit()
        con.close()

        html = web.transactions({})
        self.assertIn('class="inline transaction-category-form"', html)
        self.assertNotIn('class="transaction-category-label"', html)
        self.assertIn('data-saved-category="食費"', html)
        self.assertRegex(html, r'<option value="食費"[^>]*selected')
        self.assertNotIn("label.textContent", html)
        self.assertIn('fetch(form.action', html)
        self.assertNotIn('onchange="this.form.submit()"', html)
        form_data = "const body = new URLSearchParams(new FormData(form));"
        self.assertIn(form_data, html)
        self.assertLess(html.index(form_data), html.index("select.disabled = true;"))
        self.assertIn("body: body", html)

        self.assertTrue(web.set_category({"id": str(tx_id), "category": "定期"}))
        self.assertFalse(web.set_category({"id": "999999", "category": "娯楽"}))
        con = connect(self.db_path)
        category = con.execute(
            "SELECT category FROM transactions WHERE id=?", (tx_id,)
        ).fetchone()[0]
        con.close()
        self.assertEqual(category, "定期")



    def test_search_uses_last_category_when_row_has_none(self):
        """明細にカテゴリが無い検索では、直近で選んだカテゴリを初期選択する。"""
        web.LAST_CATEGORY = ""
        con = connect(self.db_path)
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("lc1", "A銀行", "2024-01-10", "コンビニ", -500, ""),
        )
        con.commit()
        con.close()
        # まだ直近なし → 空
        html = web.search_page({"account": ["A銀行"], "q": ["コンビニ"]})
        self.assertNotRegex(html, r'<option value="食費"[^>]*selected')
        # 直近を設定
        web.remember_category("食費")
        html = web.search_page({"account": ["A銀行"], "q": ["コンビニ"]})
        self.assertRegex(html, r'<option value="食費"[^>]*selected')
        # クエリで明示されていればそちら優先
        html = web.search_page({"account": ["A銀行"], "q": ["コンビニ"], "category": ["給与"]})
        self.assertRegex(html, r'<option value="給与"[^>]*selected')
        self.assertNotRegex(html, r'<option value="食費"[^>]*selected')

    def test_transactions_has_per_row_search_link(self):
        con = connect(self.db_path)
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("sr1", "A銀行", "2024-01-25", "給与振込", 100, "給与"),
        )
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("sr2", "A銀行", "2024-01-24", "コンビニ", -100, "食費"),
        )
        con.commit()
        con.close()
        html = web.transactions({})
        self.assertIn("/search?", html)
        self.assertNotIn("同摘要も", html)
        # 明細の検索リンクに開始日・終了日を付けない（全期間でヒットさせる）
        self.assertNotIn("date_from=", html)
        self.assertNotIn("date_to=", html)
        self.assertIn("account=A", html)
        self.assertNotIn("day=", html)
        self.assertNotIn("day_from=", html)
        # 明細にカテゴリがあれば検索リンクにも載せる
        self.assertIn("category=", html)
        self.assertIn("%E7%B5%A6%E4%B8%8E", html)  # 給与 URL-encoded
        self.assertIn("direction=income", html)
        self.assertIn("direction=expense", html)
        income_search = web.search_page({
            "account": ["A銀行"], "q": ["給与振込"], "direction": ["income"],
        })
        expense_search = web.search_page({
            "account": ["A銀行"], "q": ["コンビニ"], "direction": ["expense"],
        })
        self.assertIn('<option value="income" selected>収入</option>', income_search)
        self.assertIn('<option value="expense" selected>支出</option>', expense_search)
        self.assertIn("給与振込", income_search)
        self.assertIn('<td class="n pos">100</td>', income_search)
        self.assertNotIn('<td class="n neg">-100</td>', income_search)
        self.assertIn("コンビニ", expense_search)
        self.assertIn('<td class="n neg">-100</td>', expense_search)
        self.assertNotIn('<td class="n pos">100</td>', expense_search)

    def test_unclassified_transaction_search_omits_category_from_link(self):
        """未分類の明細の検索リンクに category を付けない（直近カテゴリの固定を防ぐ）。"""
        con = connect(self.db_path)
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("unclassified-search", "A銀行", "2024-01-10", "コンビニ", -500, "未分類"),
        )
        con.commit()
        con.close()
        web.remember_category("食費")
        html = web.transactions({})
        import re
        from urllib.parse import unquote
        links = re.findall(r'href="/search\?([^"]+)"', html)
        self.assertTrue(any("コンビニ" in unquote(link) for link in links))
        for link in links:
            if "コンビニ" in unquote(link):
                self.assertNotIn("category=", link)
        html = web.search_page({"account": ["A銀行"], "q": ["コンビニ"]})
        self.assertRegex(html, r'<option value="食費"[^>]*selected')

    def test_search_preserves_apply_category_across_re_search(self):
        """明細の検索リンクのカテゴリが、再検索しても適用先として残る。"""
        con = connect(self.db_path)
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("preserve-cat", "A銀行", "2024-01-10", "コンビニ", -500, "食費"),
        )
        con.commit()
        con.close()
        web.LAST_CATEGORY = ""
        # 明細から来た想定: category=食費 がクエリに付く
        html = web.search_page({
            "account": ["A銀行"], "q": ["コンビニ"], "category": ["食費"],
        })
        self.assertRegex(html, r'<option value="食費"[^>]*selected')
        self.assertIn('<input type="hidden" name="category" value="食費">', html)
        # 閲覧だけでは LAST_CATEGORY を更新しない
        self.assertEqual(web.LAST_CATEGORY, "")
        # 再検索: フォームの hidden で category が付いてくる想定
        html = web.search_page({
            "account": ["A銀行"], "q": ["コンビニ"], "category": ["食費"],
        })
        self.assertRegex(html, r'<option value="食費"[^>]*selected')
        self.assertIn('<input type="hidden" name="category" value="食費">', html)

    def test_search_page_has_category_filter_field(self):

        html = web.search_page({"account": ["A銀行"], "q": ["コンビニ"]})
        self.assertIn('name="filter_category"', html)
        self.assertIn('name="category"', html)  # 適用・ルール用カテゴリは残す
        self.assertIn("カテゴリ: すべて", html)

    def test_search_filter_by_category_and_bulk_apply(self):
        con = connect(self.db_path)
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("fc1", "A銀行", "2024-03-01", "店A", -100, "未分類"),
        )
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("fc2", "A銀行", "2024-03-02", "店B", -200, "食費"),
        )
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("fc3", "A銀行", "2024-03-03", "店C", -300, ""),
        )
        con.commit()
        con.close()
        html = web.search_page({"filter_category": ["未分類"]})
        self.assertIn("店A", html)
        self.assertIn("店C", html)  # 空カテゴリも未分類扱い
        self.assertNotIn("店B", html)
        html = web.do_search_apply({
            "filter_category": ["未分類"],
            "category": ["食費"],
            "also_rule": [""],
        })
        self.assertIn("件に「食費」を適用しました", html)
        con = connect(self.db_path)
        cats = {
            r["description"]: r["category"]
            for r in con.execute(
                "SELECT description, category FROM transactions WHERE uid LIKE 'fc%'"
            )
        }
        con.close()
        self.assertEqual(cats["店A"], "食費")
        self.assertEqual(cats["店C"], "食費")
        self.assertEqual(cats["店B"], "食費")  # もともと食費

    def test_empty_category_filter_in_transactions_and_search(self):
        con = connect(self.db_path)
        con.executemany(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            [
                ("empty-null", "A銀行", "2024-03-01", "空カテゴリNULL", -100, None),
                ("empty-string", "A銀行", "2024-03-02", "空カテゴリ空文字", -200, ""),
                ("labeled-unclassified", "A銀行", "2024-03-03", "未分類ラベル", -300, "未分類"),
            ],
        )
        con.commit()
        con.close()

        html = web.transactions({"category": [web.EMPTY_CATEGORY]})
        self.assertIn('<option value="__empty__" selected>空</option>', html)
        self.assertIn("2件 /", html)
        self.assertIn("空カテゴリNULL", html)
        self.assertIn("空カテゴリ空文字", html)
        self.assertNotIn("未分類ラベル", html)
        self.assertNotIn("<td>test</td>", html)

        search = web.search_page({"filter_category": [web.EMPTY_CATEGORY]})
        self.assertIn('<option value="__empty__" selected>空</option>', search)
        self.assertIn("カテゴリ「空」", search)
        self.assertIn("2件 /", search)
        self.assertIn("空カテゴリNULL", search)
        self.assertIn("空カテゴリ空文字", search)
        self.assertNotIn("未分類ラベル", search)

    def test_search_page_and_rule_with_day_account(self):
        from datetime import date
        from kakeibo.categorize import load_rules, make_categorizer
        from kakeibo.parse import Tx
        con = connect(self.db_path)
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("g1", "A銀行", "2024-01-25", "給与振込", 200000, "収入(未分類)"),
        )
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("g2", "A銀行", "2024-02-24", "給与振込", 200000, "収入(未分類)"),
        )
        con.commit()
        con.close()
        html = web.search_page({
            "account": ["A銀行"], "day_from": ["23"], "day_to": ["27"], "q": ["給与"],
        })
        self.assertIn("給与振込", html)
        self.assertIn("ルール登録のみ", html)
        self.assertIn("全部にカテゴリを適用", html)
        self.assertIn("ルールとして登録", html)  # checkbox label
        self.assertIn('name="also_rule"', html)
        self.assertIn('also_rule" value="1" checked', html)
        self.assertIn('formaction="/search/rule"', html)
        self.assertIn('formaction="/search/apply"', html)
        # 旧UIの二重カテゴリ・キーワード欄は出ない
        self.assertNotIn('name="keyword"', html)
        self.assertNotIn("rule_account", html)
        rules_path = Path(self.tmp.name) / "rules.toml"
        rules_path.write_text("#\n", encoding="utf-8")
        web.CFG["rules"] = str(rules_path)
        html = web.do_search_rule({
            "category": ["給与"],
            "account": ["A銀行"], "day_from": ["23"], "day_to": ["27"], "q": ["給与"],
            "date_from": [""], "date_to": [""],
        })
        self.assertIn("ルールを登録しました", html)
        self.assertIn("23", html)
        rules = load_rules(rules_path)
        cat = make_categorizer(rules)
        self.assertEqual(cat(Tx(date(2024, 3, 25), "給与振込", 1, None, ""), "A銀行"), "給与")
        self.assertEqual(cat(Tx(date(2024, 3, 23), "給与振込", 1, None, ""), "A銀行"), "給与")
        self.assertEqual(cat(Tx(date(2024, 3, 22), "給与振込", 1, None, ""), "A銀行"), "収入(未分類)")
        self.assertEqual(cat(Tx(date(2024, 3, 25), "給与振込", 1, None, ""), "B銀行"), "収入(未分類)")




    def test_apply_succeeds_even_if_rule_needs_keyword(self):
        """摘要なしでも適用は成功し、カテゴリが付く。ルールは失敗メッセージ。"""
        con = connect(self.db_path)
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("ak1", "A銀行", "2024-01-10", "なにか", -100, ""),
        )
        con.commit()
        con.close()
        html = web.do_search_apply({
            "category": ["食費"], "also_rule": ["1"],
            "account": ["A銀行"], "q": [""],  # 摘要なし → ルール不可
            "day_from": [""], "day_to": [""], "date_from": [""], "date_to": [""],
        })
        self.assertIn("適用しました", html)
        self.assertIn("ルール登録はできませんでした", html)
        self.assertRegex(html, r'<option value="食費"[^>]*selected')
        con = connect(self.db_path)
        row = con.execute("SELECT category FROM transactions WHERE uid=?", ("ak1",)).fetchone()
        con.close()
        self.assertEqual(row[0], "食費")

    def test_apply_with_also_rule_registers_and_applies(self):
        from kakeibo.categorize import load_rules
        con = connect(self.db_path)
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("ar1", "A銀行", "2024-01-25", "給与振込", 200000, "収入(未分類)"),
        )
        con.commit()
        con.close()
        rules_path = Path(self.tmp.name) / "rules.toml"
        rules_path.write_text("#\n", encoding="utf-8")
        web.CFG["rules"] = str(rules_path)
        html = web.do_search_apply({
            "category": ["給与"], "also_rule": ["1"],
            "account": ["A銀行"], "q": ["給与"],
            "day_from": [""], "day_to": [""], "date_from": [""], "date_to": [""],
        })
        self.assertIn("適用しました", html)
        self.assertIn("ルールを登録しました", html)
        self.assertRegex(html, r'<option value="給与"[^>]*selected')
        rules = load_rules(rules_path)
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0].category, "給与")
        con = connect(self.db_path)
        row = con.execute("SELECT category FROM transactions WHERE uid=?", ("ar1",)).fetchone()
        con.close()
        self.assertEqual(row[0], "給与")

    def test_rules_page_lists_and_reorder(self):
        rules_path = Path(self.tmp.name) / "rules.toml"
        rules_path.write_text(
            '[[rule]]\nkeyword = "AAA"\ncategory = "食費"\n\n'
            '[[rule]]\nkeyword = "BBB"\ncategory = "娯楽"\n',
            encoding="utf-8",
        )
        web.CFG["rules"] = str(rules_path)
        html = web.rules_page()
        self.assertIn("先勝ち", html)
        self.assertIn("AAA", html)
        self.assertIn("BBB", html)
        self.assertIn("編集", html)
        web.do_rules({"action": ["down"], "index": ["0"]})
        from kakeibo.categorize import load_rules
        rules = load_rules(rules_path)
        self.assertEqual(rules[0].keyword_raw, "BBB")
        self.assertEqual(rules[1].keyword_raw, "AAA")
        web.do_rules({"action": ["delete"], "index": ["0"]})
        rules = load_rules(rules_path)
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0].keyword_raw, "AAA")

    def test_search_rule_edit_updates_existing(self):
        from kakeibo.categorize import load_rules
        rules_path = Path(self.tmp.name) / "rules.toml"
        rules_path.write_text(
            '[[rule]]\nkeyword = "旧KW"\ncategory = "食費"\n',
            encoding="utf-8",
        )
        web.CFG["rules"] = str(rules_path)
        html = web.do_search_rule({
            "category": ["給与"],
            "edit_index": ["0"],
            "q": ["新KW"], "account": [""], "day_from": ["20"], "day_to": ["24"],
            "date_from": [""], "date_to": [""],
        })
        self.assertIn("更新しました", html)
        rules = load_rules(rules_path)
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0].keyword_raw, "新KW")
        self.assertEqual(rules[0].category, "給与")
        self.assertEqual((rules[0].day_from, rules[0].day_to), (20, 24))

    def test_rule_edit_index_survives_search_refresh(self):
        rules_path = Path(self.tmp.name) / "rules.toml"
        old_rules = web.CFG["rules"]
        old_last_category = web.LAST_CATEGORY
        rules_path.write_text(
            '[[rule]]\nkeyword = "給与"\ncategory = "食費"\n',
            encoding="utf-8",
        )
        web.CFG["rules"] = str(rules_path)
        web.remember_category("娯楽")
        html = web.search_page({
            "q": ["給与"], "edit": ["0"], "day_from": ["20"], "day_to": ["24"],
        })
        self.assertIn('name="edit" value="0"', html)
        self.assertIn('name="category" value="食費"', html)
        self.assertIn('name="edit_index" value="0"', html)
        self.assertIn("ルールを更新", html)
        self.assertRegex(html, r'<option value="食費" selected>食費</option>')
        self.assertNotRegex(html, r'<option value="娯楽" selected>')
        web.CFG["rules"] = old_rules
        web.LAST_CATEGORY = old_last_category

    def test_rule_edit_rejects_day_out_of_range(self):
        from kakeibo.categorize import load_rules
        rules_path = Path(self.tmp.name) / "rules.toml"
        rules_path.write_text(
            '[[rule]]\nkeyword = "旧KW"\ncategory = "食費"\nday_from = 5\nday_to = 10\n',
            encoding="utf-8",
        )
        web.CFG["rules"] = str(rules_path)
        html = web.do_search_rule({
            "category": ["食費"], "edit_index": ["0"], "q": ["旧KW"],
            "account": [""], "day_from": ["32"], "day_to": [""],
            "date_from": [""], "date_to": [""],
        })
        self.assertIn("毎月の日は1〜31で指定してください", html)
        rules = load_rules(rules_path)
        self.assertEqual((rules[0].day_from, rules[0].day_to), (5, 10))

    def test_each_view_links_to_transactions_of_its_period(self):
        cases = (
            ({}, "/transactions", "/transactions?year=2024"),
            ({"year": ["2024"]}, "/transactions?year=2024", "/transactions?month=2024-05"),
            ({"year": ["2024"], "month": ["2024-01"]}, "/transactions?month=2024-01",
             "/transactions?month=2024-01&amp;day=2024-01-15"),
        )
        for query, period_url, row_url in cases:
            with self.subTest(query=query):
                html = web.dashboard(query)
                self.assertIn(f'<a href="{period_url}">この期間の明細 →</a>', html)
                self.assertIn(f'<a href="{row_url}">明細</a>', html)

    def test_parent_category_breakdown_links_to_transactions(self):
        con = connect(self.db_path)
        con.executemany(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            [
                ("parent", "bank", "2024-01-05", "parent", -100, "食費"),
                ("child", "bank", "2024-01-06", "child", -200, "外食テスト"),
            ],
        )
        con.commit()
        con.close()
        parent = urlencode({"category": "食費"})
        with_children = f"/transactions?month=2024-01&amp;{parent}&amp;category_with_children=1"
        parent_only = f"/transactions?month=2024-01&amp;{parent}"

        children = {"expense": {"食費": ["外食テスト"]}}
        with patch.dict(web._CATS, {
            "subcategories": children,
            "parent_of": {"外食テスト": "食費"},
            "kind_of": {**web._CATS["kind_of"], "食費": "expense"},
        }):
            query = {"year": ["2024"], "month": ["2024-01"]}
            html = web.dashboard(query)
            # 円グラフの凡例と下の表の両方から明細へ行ける
            self.assertEqual(html.count(f'<a href="{with_children}">明細</a>'), 2)

            html = web.dashboard({**query, "category": ["食費"]})
            self.assertEqual(html.count(f'<a href="{parent_only}">明細</a>'), 2)
            self.assertIn(f'<a href="{with_children}">食費の明細 →</a>', html)
            self.assertIn(f'<a href="{with_children}">この期間の明細 →</a>', html)

    def test_refund_is_deducted_from_expense_not_added_to_income(self):
        con = connect(self.db_path)
        con.executemany(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            [
                ("buy", "bank", "2026-01-05", "buy", -1000, "食費"),
                ("refund", "bank", "2026-01-06", "refund", 300, "食費"),
                ("pay", "bank", "2026-01-25", "pay", 5000, "給与"),
                # 返金が支出を上回るカテゴリは、円グラフから除いて表にだけ出す
                ("over", "bank", "2026-01-07", "over", 200, "娯楽"),
            ],
        )
        con.commit()
        con.close()

        html = web.dashboard({"year": ["2026"], "month": ["2026-01"]})
        yearly = web.dashboard({"year": ["2026"]})
        self.assertIn('<td class="n pos">5,000</td><td class="n neg">-500</td>', yearly)
        self.assertIn('<td class="n neg">-700</td><td style', html)
        self.assertIn('<td class="n pos">200</td><td style', html)
        income_pie = html.split("<h4>収入内訳</h4>")[1].split("<h4>支出内訳</h4>")[0]
        self.assertIn(">給与</a>", income_pie)
        self.assertNotIn(">食費</a>", income_pie)
        self.assertNotIn(">娯楽</a>", income_pie)
        self.assertNotIn('height="-', html)

    def test_search_category_change_from_bonus_to_dividend(self):
        con = connect(self.db_path)
        con.execute(
            "INSERT INTO transactions(uid,account,date,description,amount,category) "
            "VALUES(?,?,?,?,?,?)",
            ("bonus-dividend", "A銀行", "2024-01-10", "配当金", 1000, "賞与"),
        )
        con.commit()
        con.close()

        web.remember_category("賞与")
        html = web.do_search_apply({
            "category": ["配当"],
            "account": ["A銀行"], "q": ["配当金"],
            "date_from": [""], "date_to": [""],
            "day_from": [""], "day_to": [""],
        })
        self.assertIn("配当", html)
        self.assertRegex(html, r'<option value="配当"[^>]*selected')
        con = connect(self.db_path)
        row = con.execute(
            "SELECT category FROM transactions WHERE uid=?", ("bonus-dividend",)
        ).fetchone()
        con.close()
        self.assertEqual(row[0], "配当")

    def test_transactions_bulk_category_change(self):
        con = connect(self.db_path)
        ids = {}
        for uid, category in (("bulk-a", "食費"), ("bulk-b", "食費"), ("bulk-c", "住居")):
            cursor = con.execute(
                "INSERT INTO transactions(uid,account,date,description,amount,category) "
                "VALUES(?,?,?,?,?,?)",
                (uid, "A銀行", "2024-02-01", uid, -100, category),
            )
            ids[uid] = cursor.lastrowid
        con.commit()
        con.close()

        html = web.transactions({})
        self.assertIn('id="bulk-category-form"', html)
        self.assertIn('action="/transactions/bulk-category"', html)
        self.assertIn('name="ids"', html)
        self.assertIn('form="bulk-category-form"', html)

        result = web.do_bulk_set_category({
            "ids": [str(ids["bulk-a"]), str(ids["bulk-b"])],
            "category": ["娯楽"],
            "back": ["year=2024"],
        })
        self.assertIn("2件のカテゴリを「娯楽」に変更しました", result)
        con = connect(self.db_path)
        categories = {
            row["uid"]: row["category"]
            for row in con.execute(
                "SELECT uid,category FROM transactions WHERE uid LIKE 'bulk-%'"
            )
        }
        con.close()
        self.assertEqual(categories, {
            "bulk-a": "娯楽", "bulk-b": "娯楽", "bulk-c": "住居",
        })

        empty = web.do_bulk_set_category({"ids": [], "category": ["娯楽"]})
        self.assertIn("1件以上選択してください", empty)


if __name__ == "__main__":
    unittest.main()
