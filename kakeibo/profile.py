"""銀行ごとの取り込み設定(TOML)を読み込む。"""
from __future__ import annotations
import tomllib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Profile:
    name: str
    account: str
    type: str = "csv"                 # csv | pdf | balance
    encoding: str = "utf-8-sig"       # Shift-JIS系は "cp932"
    delimiter: str = ","
    header_row: int = 0               # 見出し行の位置(0始まり、ファイル先頭から)
    skip_footer: int = 0              # 末尾の無視行数
    date_format: str = "%Y/%m/%d"
    # 列指定: 見出し名(str) か 列番号(int, 0始まり)
    date: str | int = "日付"
    description: str | int | list = "摘要"
    amount: str | int | list | None = None   # 符号付き。リストなら合計する(利用額と割引額など)
    deposit: str | int | None = None         # 入金/出金が別列の場合
    withdrawal: str | int | None = None
    balance: str | int | None = None
    amount_sign: int = 1              # amount列で「出金が正」なら -1 (カード明細など)
    era: bool = False                 # 和暦(R6.1.5 など)を使う場合
    filter_column: str | int | None = None
    filter_value: str | list | None = None   # リストならいずれかに一致
    pdf_table_settings: dict = field(default_factory=dict)
    # balanceタイプ用: スナップショットの備考に含める列
    note: str | int | list | None = None
    # balanceタイプ用: 日付列がない「現在の残高」一覧。取込日の残高として登録する
    current: bool = False


def load_profile(path: str | Path) -> Profile:
    with open(path, "rb") as f:
        d = tomllib.load(f)
    return Profile(**d)


def load_profiles(dirpath: str | Path) -> dict[str, Profile]:
    return {p.stem: load_profile(p) for p in sorted(Path(dirpath).glob("*.toml"))}
