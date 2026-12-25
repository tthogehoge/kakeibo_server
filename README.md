# 家計簿(自作)

```
python -m kakeibo.web          # http://127.0.0.1:8000 を開く
python -m kakeibo import bank_a samples/bank_a.csv   # CLIでも取り込み可
python -m kakeibo import gnucash_rokin path/to/gnucash.csv
```
- データベースの保存先は `--db` で指定できます（親ディレクトリは自動作成）。
  - `python -m kakeibo.web --db ~/家計簿/kakeibo.db`
  - `python -m kakeibo --db /任意の場所/kakeibo.db list`
- 環境変数 `KAKEIBO_DB` を設定すると既定の保存先にできます。`--db` 指定が優先されます。
- 依存: Python 3.11+ のみ(PDF取り込みを使う場合は `pip install pdfplumber`)
- 銀行ごとの設定: `profiles/*.toml` / 分類ルール: `rules.toml`
- GnuCashの取引レポートCSVは「勘定科目別の取引」を含めてエクスポートし、`gnucash_rokin` 設定で取り込めます。設定はサンプルの「ろうきん」勘定科目に絞っています。
- 既定は 127.0.0.1 のみで待ち受けます（外部公開しないでください。認証はありません）
  - LAN などから接続したい場合のみ: `python -m kakeibo.web --host 0.0.0.0`
  - ファイアウォールやルーターの設定も必要です。インターネットへ公開するのは危険です

- カテゴリ一覧は `categories.toml` で自由に追加・変更できます（支出 / 収入 / 振替）
  - 既定の収入カテゴリ: 給与, 賞与, 配当, 利息, その他収入, 収入(未分類)
  - 「振替」「移動」「除外」は収入・支出の集計から除外されます
  - 明細では定義済みカテゴリから選ぶだけ（追加・削除はカテゴリページ）

- 検索ページ（/search）: 日付・口座・摘要・毎月の日で検索
  - 明細の各行「検索」から、その口座・日付・摘要で開けます
  - 検索結果へカテゴリ一括適用
  - ルール登録（キーワード / 口座 / 毎月の日 → カテゴリ）。取り込み時に自動分類

- ルール管理（/rules）: 一覧・削除・上下移動。照合は**先勝ち**（上から最初に一致）
  - 「編集」で検索ページを開き、同じフォームでルール更新

