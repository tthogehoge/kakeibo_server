# 家計簿(自作)

```
python -m kakeibo.web          # http://127.0.0.1:8000 を開く
python -m kakeibo import bank_a samples/bank_a.csv   # CLIでも取り込み可
```
- 依存: Python 3.11+ のみ(PDF取り込みを使う場合は `pip install pdfplumber`)
- 銀行ごとの設定: `profiles/*.toml` / 分類ルール: `rules.toml`
- 127.0.0.1 のみで待ち受けます(外部公開しないでください。認証はありません)
