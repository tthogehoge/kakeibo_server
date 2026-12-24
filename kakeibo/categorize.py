"""rules.toml のキーワードで自動分類。上から順に最初に一致したものを採用。"""
from __future__ import annotations
import tomllib, unicodedata
from pathlib import Path
from .parse import Tx


def load_rules(path="rules.toml") -> list[tuple[str, str]]:
    if not Path(path).exists(): return []
    with open(path, "rb") as f:
        d = tomllib.load(f)
    return [(unicodedata.normalize("NFKC", r["keyword"]).upper(), r["category"]) for r in d.get("rule", [])]


def make_categorizer(rules):
    def f(t: Tx) -> str:
        s = unicodedata.normalize("NFKC", t.description).upper()
        for kw, cat in rules:
            if kw in s: return cat
        return "未分類" if t.amount < 0 else "収入(未分類)"
    return f


DEFAULT_EXPENSE = ["食費", "住居", "光熱費", "通信費", "交通費", "日用品", "通販", "医療", "娯楽", "未分類"]
DEFAULT_INCOME = ["給与", "賞与", "配当", "利息", "その他収入", "収入(未分類)"]
DEFAULT_NEUTRAL = ["振替", "移動", "除外"]


def load_categories(path="categories.toml") -> dict:
    """categories.toml を読み、(expense, income, neutral, all) を返す。無い場合は既定値。"""
    expense, income, neutral = list(DEFAULT_EXPENSE), list(DEFAULT_INCOME), list(DEFAULT_NEUTRAL)
    p = Path(path)
    if p.exists():
        with open(p, "rb") as f:
            d = tomllib.load(f)
        if d.get("expense"):
            expense = list(d["expense"])
        if d.get("income"):
            income = list(d["income"])
        if d.get("neutral"):
            neutral = list(d["neutral"])
    # 重複を除き順序を保つ
    seen = set()
    all_cats = []
    for c in expense + income + neutral:
        if c and c not in seen:
            seen.add(c)
            all_cats.append(c)
    return {
        "expense": expense,
        "income": income,
        "neutral": frozenset(neutral),
        "all": all_cats,
    }

def save_categories(path, expense, income, neutral) -> None:
    """categories.toml に書き出す（標準ライブラリのみ）。"""
    def fmt(items):
        items = [c for c in items if c]
        if not items:
            return "[]"
        body = "\n".join(f'  "{c}",' for c in items)
        return "[\n" + body + "\n]"

    neutral_list = list(neutral) if isinstance(neutral, (set, frozenset)) else list(neutral)
    parts = [
        "# カテゴリ定義（Webのカテゴリ編集ページからも変更できます）",
        "# 支出 / 収入 / 振替（収入・支出に含めない）",
        "",
        f"expense = {fmt(expense)}",
        "",
        f"income = {fmt(income)}",
        "",
        f"neutral = {fmt(neutral_list)}",
        "",
    ]
    Path(path).write_text("\n".join(parts), encoding="utf-8")
