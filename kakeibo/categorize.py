"""rules.toml のキーワードで自動分類。上から順に最初に一致したものを採用。

ルールは keyword（必須）に加え、任意で account（口座）と day（毎月の日）を指定できる。
例: 毎月25日・A銀行・摘要に「給与」→ 給与
"""
from __future__ import annotations
import tomllib, unicodedata
from dataclasses import dataclass
from pathlib import Path
from .parse import Tx


@dataclass(frozen=True)
class Rule:
    keyword: str  # NFKC+upper 済み（照合用）
    category: str
    account: str = ""  # 空なら口座条件なし
    day: int | None = None  # 1-31、None なら日付条件なし
    keyword_raw: str = ""
    account_raw: str = ""


def _norm(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "").upper()


def load_rules(path="rules.toml") -> list[Rule]:
    if not Path(path).exists():
        return []
    with open(path, "rb") as f:
        d = tomllib.load(f)
    out: list[Rule] = []
    for r in d.get("rule", []):
        kw = (r.get("keyword") or "").strip()
        cat = (r.get("category") or "").strip()
        if not kw or not cat:
            continue
        acc = (r.get("account") or "").strip()
        day = r.get("day")
        if day is not None:
            try:
                day = int(day)
                if day < 1 or day > 31:
                    day = None
            except (TypeError, ValueError):
                day = None
        out.append(Rule(
            keyword=_norm(kw),
            category=cat,
            account=_norm(acc) if acc else "",
            day=day,
            keyword_raw=kw,
            account_raw=acc,
        ))
    return out


def make_categorizer(rules: list[Rule]):
    """categorize(tx, account="") -> category 名。"""
    def f(t: Tx, account: str = "") -> str:
        s = _norm(t.description)
        acc = _norm(account)
        day = t.date.day if t.date else None
        for rule in rules:
            if rule.keyword not in s:
                continue
            if rule.account and rule.account != acc:
                continue
            if rule.day is not None and day != rule.day:
                continue
            return rule.category
        return "未分類" if t.amount < 0 else "収入(未分類)"
    return f


def add_rule(
    path: str | Path,
    keyword: str,
    category: str,
    account: str = "",
    day: int | None = None,
) -> None:
    """rules.toml にルールを1件追記する。"""
    keyword = (keyword or "").strip()
    category = (category or "").strip()
    account = (account or "").strip()
    if not keyword or not category:
        raise ValueError("keyword and category required")
    if day is not None:
        day = int(day)
        if day < 1 or day > 31:
            raise ValueError("day must be 1-31")

    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace('"', '\\"')

    path = Path(path)
    existing = path.read_text(encoding="utf-8") if path.exists() else "# 分類ルール\n"
    if not existing.endswith("\n"):
        existing += "\n"
    lines = [
        "",
        "[[rule]]",
        f'keyword = "{esc(keyword)}"',
        f'category = "{esc(category)}"',
    ]
    if account:
        lines.append(f'account = "{esc(account)}"')
    if day is not None:
        lines.append(f"day = {day}")
    lines.append("")
    path.write_text(existing + "\n".join(lines), encoding="utf-8")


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
