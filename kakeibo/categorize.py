"""rules.toml のキーワードで自動分類。上から順に最初に一致したものを採用。

ルールは keyword（必須）に加え、任意で account（口座）、day_from/day_to（毎月の日の幅）、
amount_min/amount_max（金額の絶対値・円）、exact（摘要の完全一致）を指定できる。
例: 毎月23〜27日・A銀行・摘要に「給与」→ 給与
例: 摘要に「ATM」・金額10000円以下 → 現金
例: 摘要が「給与振込」と完全一致 → 給与
旧形式の day のみ指定も day_from=day_to として読み込む。
"""
from __future__ import annotations
import json
import tomllib, unicodedata
from dataclasses import dataclass
from pathlib import Path
from .parse import Tx
from .paths import resolve_path


@dataclass(frozen=True)
class Rule:
    keyword: str  # NFKC+upper 済み（照合用）
    category: str
    account: str = ""  # 空なら口座条件なし
    day_from: int | None = None  # 1-31
    day_to: int | None = None  # 1-31
    amount_min: int | None = None  # 絶対値の下限（円）
    amount_max: int | None = None  # 絶対値の上限（円）
    keyword_raw: str = ""
    account_raw: str = ""
    direction: str = ""  # "" = income/expense both, otherwise income | expense
    keyword_exact: bool = False  # True なら摘要の完全一致（正規化後）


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


def _parse_amount(v) -> int | None:
    """金額（絶対値・円）。空は None。負数や小数は不正として None。"""
    if v is None or v == "":
        return None
    try:
        if isinstance(v, str):
            v = v.strip().replace(",", "")
        n = int(v)
        if n < 0:
            return None
        return n
    except (TypeError, ValueError):
        return None


def _normalize_amount_range(amount_min, amount_max):
    if amount_min is not None and amount_max is not None and amount_min > amount_max:
        amount_min, amount_max = amount_max, amount_min
    return amount_min, amount_max


def load_rules(path="rules.toml") -> list[Rule]:
    p = resolve_path(path)
    if not p.exists():
        return []
    with p.open("rb") as f:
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
        amount_min = _parse_amount(r.get("amount_min"))
        amount_max = _parse_amount(r.get("amount_max"))
        amount_min, amount_max = _normalize_amount_range(amount_min, amount_max)
        keyword_exact = bool(r.get("exact") or r.get("keyword_exact"))
        out.append(Rule(
            keyword=_norm(kw),
            category=cat,
            account=_norm(acc) if acc else "",
            day_from=day_from,
            day_to=day_to,
            amount_min=amount_min,
            amount_max=amount_max,
            keyword_raw=kw,
            account_raw=acc,
            direction=direction,
            keyword_exact=keyword_exact,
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
        if rule.keyword_exact:
            if description != rule.keyword:
                continue
        elif rule.keyword not in description:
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
        abs_amount = abs(t.amount)
        if rule.amount_min is not None and abs_amount < rule.amount_min:
            continue
        if rule.amount_max is not None and abs_amount > rule.amount_max:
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
    amount_min: int | None = None,
    amount_max: int | None = None,
    keyword_exact: bool = False,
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
    if amount_min is not None:
        amount_min = int(amount_min)
        if amount_min < 0:
            raise ValueError("amount_min must be >= 0")
    if amount_max is not None:
        amount_max = int(amount_max)
        if amount_max < 0:
            raise ValueError("amount_max must be >= 0")
    amount_min, amount_max = _normalize_amount_range(amount_min, amount_max)

    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace('"', '\\"')

    path = resolve_path(path, create_parent=True)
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
    if amount_min is not None:
        lines.append(f"amount_min = {amount_min}")
    if amount_max is not None:
        lines.append(f"amount_max = {amount_max}")
    if keyword_exact:
        lines.append("exact = true")
    lines.append("")
    path.write_text(existing + "\n".join(lines), encoding="utf-8")


def save_rules(path: str | Path, rules: list[Rule]) -> None:
    """rules.toml をルール一覧で上書きする（並び順＝先勝ちの優先順）。"""
    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace('"', '\\"')

    lines = [
        "# 分類ルール（上から順に最初に一致したものを採用＝先勝ち）",
        "# keyword 必須。任意: account / day_from / day_to / amount_min / amount_max / exact",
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
        if r.amount_min is not None:
            lines.append(f"amount_min = {r.amount_min}")
        if r.amount_max is not None:
            lines.append(f"amount_max = {r.amount_max}")
        if r.keyword_exact:
            lines.append("exact = true")
        lines.append("")
    resolve_path(path, create_parent=True).write_text("\n".join(lines), encoding="utf-8")



DEFAULT_EXPENSE = ["食費", "住居", "光熱費", "通信費", "交通費", "日用品", "通販", "医療", "娯楽", "未分類"]
DEFAULT_INCOME = ["給与", "賞与", "配当", "利息", "その他収入", "収入(未分類)"]
DEFAULT_NEUTRAL = ["振替", "移動", "除外"]
DEFAULT_LARGE_INCOME = ["大型収入"]
DEFAULT_LARGE_EXPENSE = ["大型支出"]

KIND_ORDER = ("expense", "income", "neutral", "large_income", "large_expense")


def descendants(children_of, name) -> list[str]:
    """name の下にある全カテゴリ（子・孫…）を表示順（親の直後に子）で返す。"""
    out = []
    stack = list(reversed(children_of.get(name, [])))
    while stack:
        current = stack.pop()
        out.append(current)
        stack.extend(reversed(children_of.get(current, [])))
    return out


def ancestors(parent_of, name) -> list[str]:
    """name の祖先を、最上位から直接の親の順で返す。"""
    out = []
    while name in parent_of:
        name = parent_of[name]
        out.append(name)
    return out[::-1]


def _kind_all(roots, subcategories, kind):
    children_of = subcategories.get(kind, {})
    return [
        name
        for root in roots
        for name in [root] + descendants(children_of, root)
    ]


def load_categories(path="categories.toml") -> dict:
    """categories.toml を読み、カテゴリと多段のサブカテゴリを返す。

    [subcategories.<区分>] は「親 = [子, ...]」の一覧で、子を親にすれば何段でも重ねられる。
    """
    expense, income, neutral = list(DEFAULT_EXPENSE), list(DEFAULT_INCOME), list(DEFAULT_NEUTRAL)
    # 既存 categories.toml にキーが無い場合は空（後方互換）。新規時のみデフォルト名を入れる。
    large_income, large_expense = [], []
    subcategories = {k: {} for k in KIND_ORDER}
    p = resolve_path(path)
    if p.exists():
        with open(p, "rb") as f:
            d = tomllib.load(f)
        if "expense" in d:
            expense = list(d["expense"])
        if "income" in d:
            income = list(d["income"])
        if "neutral" in d:
            neutral = list(d["neutral"])
        if "large_income" in d:
            large_income = list(d["large_income"])
        if "large_expense" in d:
            large_expense = list(d["large_expense"])
        for kind in subcategories:
            subcategories[kind] = {
                parent: list(children)
                for parent, children in d.get("subcategories", {}).get(kind, {}).items()
            }
    else:
        large_income = list(DEFAULT_LARGE_INCOME)
        large_expense = list(DEFAULT_LARGE_EXPENSE)

    roots_by_kind = {
        "expense": expense,
        "income": income,
        "neutral": neutral,
        "large_income": large_income,
        "large_expense": large_expense,
    }
    neutral_all = _kind_all(neutral, subcategories, "neutral")
    large_income_all = _kind_all(large_income, subcategories, "large_income")
    large_expense_all = _kind_all(large_expense, subcategories, "large_expense")
    # ダッシュボードの通常収支から除外するカテゴリ
    excluded = frozenset(neutral_all + large_income_all + large_expense_all)
    root_names = [name for names in roots_by_kind.values() for name in names]
    if len(root_names) != len(set(root_names)):
        raise ValueError("カテゴリ名は重複できません")
    child_names = [
        child
        for parents in subcategories.values()
        for children in parents.values()
        for child in children
    ]
    if len(child_names) != len(set(child_names)) or set(child_names) & set(root_names):
        raise ValueError("カテゴリ名は重複できません")

    all_cats = []
    kind_of = {}
    parent_of = {}
    for kind, roots in roots_by_kind.items():
        parents = subcategories[kind]
        for name in _kind_all(roots, subcategories, kind):
            if not name:
                continue
            all_cats.append(name)
            kind_of[name] = kind
            for child in parents.get(name, []):
                parent_of[child] = name
        # 最上位から辿れない親は、未定義の親か循環している
        for parent in parents:
            if kind_of.get(parent) != kind:
                raise ValueError(f"サブカテゴリの親が見つかりません: {parent}")
    return {
        "expense": expense,
        "income": income,
        "neutral": frozenset(neutral_all),
        "neutral_roots": neutral,
        "large_income": large_income,
        "large_expense": large_expense,
        "large_income_all": frozenset(large_income_all),
        "large_expense_all": frozenset(large_expense_all),
        "excluded": excluded,
        "all": all_cats,
        "subcategories": subcategories,
        "parent_of": parent_of,
        "kind_of": kind_of,
    }


def save_categories(path, expense, income, neutral, subcategories=None,
                    large_income=None, large_expense=None) -> None:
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
    li = list(large_income) if large_income is not None else list(DEFAULT_LARGE_INCOME)
    le = list(large_expense) if large_expense is not None else list(DEFAULT_LARGE_EXPENSE)
    # 既存ファイルに large_* が無い呼び出しでは、ファイル上の値を維持する
    existing = resolve_path(path)
    if existing.exists() and (large_income is None or large_expense is None):
        try:
            with open(existing, "rb") as f:
                d = tomllib.load(f)
            if large_income is None and "large_income" in d:
                li = list(d["large_income"])
            if large_expense is None and "large_expense" in d:
                le = list(d["large_expense"])
        except Exception:
            pass
    parts = [
        "# カテゴリ定義（Webのカテゴリ編集ページからも変更できます）",
        "# 支出 / 収入 / 振替・大型収支（通常の収入・支出に含めない）",
        "",
        f"expense = {fmt(expense)}",
        "",
        f"income = {fmt(income)}",
        "",
        f"neutral = {fmt(neutral_list)}",
        "",
        f"large_income = {fmt(li)}",
        "",
        f"large_expense = {fmt(le)}",
        "",
    ]
    for kind in KIND_ORDER:
        parents = (subcategories or {}).get(kind, {})
        if not parents:
            continue
        parts.extend(["", f"[subcategories.{kind}]"])
        for parent, children in parents.items():
            parts.append(f"{esc(parent)} = {fmt(children)}")
    resolve_path(path, create_parent=True).write_text("\n".join(parts), encoding="utf-8")
