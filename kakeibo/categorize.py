"""rules.toml のキーワードで自動分類。上から順に最初に一致したものを採用。

ルールは keyword（必須）に加え、任意で account（口座）と day_from/day_to（毎月の日の幅）を指定できる。
例: 毎月23〜27日・A銀行・摘要に「給与」→ 給与
旧形式の day のみ指定も day_from=day_to として読み込む。
"""
from __future__ import annotations
import json
import tomllib, unicodedata
from dataclasses import dataclass
from pathlib import Path
from .parse import Tx


@dataclass(frozen=True)
class Rule:
    keyword: str  # NFKC+upper 済み（照合用）
    category: str
    account: str = ""  # 空なら口座条件なし
    day_from: int | None = None  # 1-31
    day_to: int | None = None  # 1-31
    keyword_raw: str = ""
    account_raw: str = ""
    direction: str = ""  # "" = income/expense both, otherwise income | expense


def _norm(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "").upper()


def _parse_day(v) -> int | None:
    if v is None or v == "":
        return None
    try:
        d = int(v)
        if 1 <= d <= 31:
            return d
    except (TypeError, ValueError):
        pass
    return None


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
        direction = (r.get("direction") or "").strip()
        if direction not in ("", "income", "expense"):
            raise ValueError(f"ルールの収支区分が不正です: {direction}")
        day_from = _parse_day(r.get("day_from"))
        day_to = _parse_day(r.get("day_to"))
        # 旧形式 day=25 → 幅なしの単日
        legacy = _parse_day(r.get("day"))
        if legacy is not None and day_from is None and day_to is None:
            day_from = day_to = legacy
        if day_from is not None and day_to is None:
            day_to = day_from
        if day_to is not None and day_from is None:
            day_from = day_to
        if day_from is not None and day_to is not None and day_from > day_to:
            day_from, day_to = day_to, day_from
        out.append(Rule(
            keyword=_norm(kw),
            category=cat,
            account=_norm(acc) if acc else "",
            day_from=day_from,
            day_to=day_to,
            keyword_raw=kw,
            account_raw=acc,
            direction=direction,
        ))
    return out


def make_categorizer(rules: list[Rule]):
    """categorize(tx, account="") -> category 名。"""
    def f(t: Tx, account: str = "") -> str:
        rule = matching_rule(t, account, rules)
        return rule.category if rule else ("未分類" if t.amount < 0 else "収入(未分類)")
    return f


def matching_rule(t: Tx, account: str, rules: list[Rule]) -> Rule | None:
    """最初に一致するルールを返す。"""
    description = _norm(t.description)
    normalized_account = _norm(account)
    day = t.date.day if t.date else None
    for rule in rules:
        if rule.keyword not in description:
            continue
        if rule.account and rule.account != normalized_account:
            continue
        if rule.direction == "income" and t.amount <= 0:
            continue
        if rule.direction == "expense" and t.amount >= 0:
            continue
        if rule.day_from is not None and rule.day_to is not None:
            if day is None or not (rule.day_from <= day <= rule.day_to):
                continue
        return rule
    return None


def add_rule(
    path: str | Path,
    keyword: str,
    category: str,
    account: str = "",
    day_from: int | None = None,
    day_to: int | None = None,
    direction: str = "",
) -> None:
    """rules.toml にルールを1件追記する。"""
    keyword = (keyword or "").strip()
    category = (category or "").strip()
    account = (account or "").strip()
    if not keyword or not category:
        raise ValueError("keyword and category required")
    if direction not in ("", "income", "expense"):
        raise ValueError("direction must be income or expense")
    if day_from is not None:
        day_from = int(day_from)
        if day_from < 1 or day_from > 31:
            raise ValueError("day_from must be 1-31")
    if day_to is not None:
        day_to = int(day_to)
        if day_to < 1 or day_to > 31:
            raise ValueError("day_to must be 1-31")
    if day_from is not None and day_to is None:
        day_to = day_from
    if day_to is not None and day_from is None:
        day_from = day_to
    if day_from is not None and day_to is not None and day_from > day_to:
        day_from, day_to = day_to, day_from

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
    if direction:
        lines.append(f'direction = "{direction}"')
    if day_from is not None and day_to is not None:
        lines.append(f"day_from = {day_from}")
        lines.append(f"day_to = {day_to}")
    lines.append("")
    path.write_text(existing + "\n".join(lines), encoding="utf-8")


def save_rules(path: str | Path, rules: list[Rule]) -> None:
    """rules.toml をルール一覧で上書きする（並び順＝先勝ちの優先順）。"""
    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace('"', '\\"')

    lines = [
        "# 分類ルール（上から順に最初に一致したものを採用＝先勝ち）",
        "# keyword 必須。任意: account / day_from / day_to",
        "",
    ]
    for r in rules:
        kw = r.keyword_raw or r.keyword
        cat = r.category
        acc = r.account_raw or ""
        lines.append("[[rule]]")
        lines.append(f'keyword = "{esc(kw)}"')
        lines.append(f'category = "{esc(cat)}"')
        if acc:
            lines.append(f'account = "{esc(acc)}"')
        if r.direction:
            lines.append(f'direction = "{r.direction}"')
        if r.day_from is not None and r.day_to is not None:
            lines.append(f"day_from = {r.day_from}")
            lines.append(f"day_to = {r.day_to}")
        lines.append("")
    Path(path).write_text("\n".join(lines), encoding="utf-8")



DEFAULT_EXPENSE = ["食費", "住居", "光熱費", "通信費", "交通費", "日用品", "通販", "医療", "娯楽", "未分類"]
DEFAULT_INCOME = ["給与", "賞与", "配当", "利息", "その他収入", "収入(未分類)"]
DEFAULT_NEUTRAL = ["振替", "移動", "除外"]


def load_categories(path="categories.toml") -> dict:
    """categories.toml を読み、カテゴリと2階層のサブカテゴリを返す。"""
    expense, income, neutral = list(DEFAULT_EXPENSE), list(DEFAULT_INCOME), list(DEFAULT_NEUTRAL)
    subcategories = {"expense": {}, "income": {}, "neutral": {}}
    p = Path(path)
    if p.exists():
        with open(p, "rb") as f:
            d = tomllib.load(f)
        if "expense" in d:
            expense = list(d["expense"])
        if "income" in d:
            income = list(d["income"])
        if "neutral" in d:
            neutral = list(d["neutral"])
        for kind in subcategories:
            subcategories[kind] = {
                parent: list(children)
                for parent, children in d.get("subcategories", {}).get(kind, {}).items()
            }

    roots_by_kind = {"expense": expense, "income": income, "neutral": neutral}
    neutral_all = neutral + [
        child
        for children in subcategories["neutral"].values()
        for child in children
    ]
    root_names = [name for names in roots_by_kind.values() for name in names]
    if len(root_names) != len(set(root_names)):
        raise ValueError("カテゴリ名は重複できません")
    child_names = []
    for kind, parents in subcategories.items():
        for parent, children in parents.items():
            if parent not in roots_by_kind[kind]:
                raise ValueError(f"サブカテゴリの親が見つかりません: {parent}")
            child_names.extend(children)
    if len(child_names) != len(set(child_names)) or set(child_names) & set(root_names):
        raise ValueError("カテゴリ名は重複できません")

    seen = set()
    all_cats = []
    kind_of = {}
    parent_of = {}
    for kind, roots in roots_by_kind.items():
        for parent in roots:
            if parent and parent not in seen:
                seen.add(parent)
                all_cats.append(parent)
                kind_of[parent] = kind
            for child in subcategories[kind].get(parent, []):
                if child and child not in seen:
                    seen.add(child)
                    all_cats.append(child)
                    kind_of[child] = kind
                    parent_of[child] = parent
    return {
        "expense": expense,
        "income": income,
        "neutral": frozenset(neutral_all),
        "neutral_roots": neutral,
        "all": all_cats,
        "subcategories": subcategories,
        "parent_of": parent_of,
        "kind_of": kind_of,
    }


def save_categories(path, expense, income, neutral, subcategories=None) -> None:
    """categories.toml に書き出す（標準ライブラリのみ）。"""
    def esc(s):
        return json.dumps(str(s), ensure_ascii=False)

    def fmt(items):
        items = [c for c in items if c]
        if not items:
            return "[]"
        body = "\n".join(f"  {esc(c)}," for c in items)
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
    for kind in ("expense", "income", "neutral"):
        parents = (subcategories or {}).get(kind, {})
        if not parents:
            continue
        parts.extend(["", f"[subcategories.{kind}]"])
        for parent, children in parents.items():
            parts.append(f"{esc(parent)} = {fmt(children)}")
    Path(path).write_text("\n".join(parts), encoding="utf-8")
