# 家計簿(自作)

```
python -m kakeibo.web          # http://127.0.0.1:8000 を開く
python -m kakeibo import bank_a samples/bank_a.csv   # CLIでも取り込み可
```
- データベースの保存先は `--db` で指定できます（親ディレクトリは自動作成）。
  - `python -m kakeibo.web --db ~/家計簿/kakeibo.db`
  - `python -m kakeibo --db /任意の場所/kakeibo.db list`
- 環境変数 `KAKEIBO_DB` を設定すると既定の保存先にできます。`--db` 指定が優先されます。
- 依存: Python 3.11+ のみ(PDF取り込みを使う場合は `pip install pdfplumber`)
- 銀行ごとの設定: `profiles/*.toml` / 分類ルール: `rules.toml`
- 既定は 127.0.0.1 のみで待ち受けます（外部公開しないでください。認証はありません）
  - LAN などから接続したい場合のみ: `python -m kakeibo.web --host 0.0.0.0`
  - ファイアウォールやルーターの設定も必要です。インターネットへ公開するのは危険です

- カテゴリ一覧は `categories.toml` で自由に追加・変更できます（支出 / 収入 / 振替）
  - 既定の収入カテゴリ: 給与, 賞与, 配当, 利息, その他収入, 収入(未分類)
  - 「振替」「移動」「除外」は収入・支出の集計から除外されます
  - 明細では定義済みカテゴリから選ぶだけ（追加・削除はカテゴリページ）

