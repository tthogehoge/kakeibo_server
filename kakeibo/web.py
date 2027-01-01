"""標準ライブラリのみのWeb UI。  python -m kakeibo.web  → http://127.0.0.1:8000"""
from __future__ import annotations
import argparse, tempfile, os, math, json, calendar
from datetime import date, timedelta
from dataclasses import replace
import unicodedata
from email import message_from_bytes
from email.policy import HTTP
from html import escape as h
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, urlencode
from .profile import load_profiles
from .parse import Tx, parse_file
from .db import connect, insert_many, rename_account
from .categorize import (
    KIND_ORDER, Rule, add_rule, load_categories, load_rules, make_categorizer,
    matching_rule, save_categories, save_rules, ancestors, descendants,
)

CFG = {
    "db": os.environ.get("KAKEIBO_DB", "kakeibo.db"),
    "profiles": "profiles",
    "rules": os.environ.get("KAKEIBO_RULES", "rules.toml"),
    "categories": os.environ.get("KAKEIBO_CATEGORIES", "categories.toml"),
}
_CATS = load_categories(CFG["categories"])
CATS = _CATS["all"]
NEUTRAL_CATS = _CATS["neutral"]
# 通常の収入・支出集計から除外（振替 + 大型収支）
EXCLUDED_CATS = _CATS["excluded"]


def reload_categories():
    """categories.toml を再読み込みして CATS / NEUTRAL_CATS を更新する。"""
    global CATS, NEUTRAL_CATS, EXCLUDED_CATS, _CATS
    _CATS = load_categories(CFG["categories"])
    CATS = _CATS["all"]
    NEUTRAL_CATS = _CATS["neutral"]
    EXCLUDED_CATS = _CATS["excluded"]
    return _CATS


# 直近で選んだカテゴリ（明細にカテゴリが無いときの検索ページ初期値）
LAST_CATEGORY = ""
EMPTY_CATEGORY = "__empty__"
# 大型収入と大型支出のカテゴリすべて
LARGE_CATEGORY = "__large__"
INCOME_CATEGORY = "__income__"
EXPENSE_CATEGORY = "__expense__"
NEUTRAL_CATEGORY = "__neutral__"
LARGE_INCOME_CATEGORY = "__large_income__"
LARGE_EXPENSE_CATEGORY = "__large_expense__"
# 明細の絞り込みで、区分ごとにまとめて表示する選択肢
GROUP_FILTERS = {
    INCOME_CATEGORY: "収入（すべて）",
    EXPENSE_CATEGORY: "支出（すべて）",
    NEUTRAL_CATEGORY: "振替・移動など（すべて）",
    LARGE_CATEGORY: "大型収支（すべて）",
    LARGE_INCOME_CATEGORY: "大型収入（すべて）",
    LARGE_EXPENSE_CATEGORY: "大型支出（すべて）",
}


def remember_category(cat: str) -> None:
    global LAST_CATEGORY
    cat = (cat or "").strip()
    if cat and cat not in ("未分類", "収入(未分類)"):
        LAST_CATEGORY = cat

CSS = """
body{font-family:system-ui,"Hiragino Sans","Yu Gothic",sans-serif;margin:0;background:#f5f6f8;color:#222}
header{background:#1f3a5f;color:#fff;padding:12px 24px;display:flex;gap:24px;align-items:center}
header a{color:#cfe0ff;text-decoration:none}header a:hover{color:#fff}header b{font-size:18px;margin-right:12px}
.card-head{display:flex;justify-content:space-between;align-items:baseline;gap:12px;flex-wrap:wrap}.card-head a{font-size:14px}
main{max-width:1100px;margin:20px auto;padding:0 16px}
.card{background:#fff;border-radius:8px;padding:16px 20px;margin-bottom:16px;box-shadow:0 1px 3px #0001}
table{border-collapse:collapse;width:100%}th,td{padding:6px 10px;border-bottom:1px solid #eee;text-align:left;font-size:14px}
th{background:#fafafa}td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
#transaction-rows tr:target{background:#fff3cd}
.pos{color:#1a7f37}.neg{color:#c0392b}.calculated-balance{color:#777}
input,select,button{font:inherit;padding:5px 8px}button{cursor:pointer}
form.inline{display:inline}.filters{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px}
.msg{background:#e8f5e9;border:1px solid #a5d6a7;padding:8px 12px;border-radius:6px;margin-bottom:12px;white-space:pre-line}
.err{background:#fdecea;border-color:#f5c6cb}
.pie-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:16px}
.pie-card{text-align:center}.pie-card svg{max-width:220px;width:100%;height:auto}
.pie-legend{width:100%;max-width:360px;margin:10px auto 0}
.pie-legend td:last-child{text-align:right}
.pie-dot{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:6px}
.pie-slice{cursor:pointer}
.pie-tooltip{position:fixed;z-index:1000;display:none;pointer-events:none;background:#222;color:#fff;padding:7px 10px;border-radius:5px;font-size:13px;line-height:1.5;box-shadow:0 2px 8px #0004;white-space:pre-line}
.asset-chart{width:100%;overflow-x:auto}.asset-chart svg{max-width:100%;height:auto;min-width:520px}
.asset-summary{display:flex;gap:24px;flex-wrap:wrap;margin:10px 0}.asset-summary strong{font-size:18px}
.category-save-status{font-size:12px;margin-left:6px;color:#666}.category-save-status.error{color:#c0392b}
input,select{max-width:100%;box-sizing:border-box}
/* カテゴリの色。色相は --hue で渡す */
.cat-chip,.category-tag{display:inline-block;padding:1px 6px;border:1px solid transparent;border-radius:4px}
.cat-color{background:hsl(var(--hue),75%,89%);border-color:hsl(var(--hue),55%,62%);color:hsl(var(--hue),70%,20%)}
.uncategorized{background:#fff;border:1px dashed #999;color:#555}
select.cat-color,select.uncategorized{border-radius:6px}
select.cat-color option,select.cat-color optgroup,select.uncategorized option{background:#fff;color:#222}
table.tx .narrow-only{display:none}
/* 幅の狭い端末向け */
@media (max-width:700px){
header{flex-wrap:wrap;gap:4px 14px;padding:8px 12px}header a{padding:4px 0;font-size:14px}
main{margin:8px auto;padding:0 8px}.card{padding:12px;margin-bottom:8px;overflow-x:auto}
input,select,textarea{font-size:16px}
th,td{padding:6px 4px;font-size:13px}td.n{white-space:nowrap}
.pie-grid{grid-template-columns:minmax(0,1fr)}
.category-summary td:nth-child(3){display:none}
.wide th,.wide td{white-space:nowrap}
/* 明細・検索・カテゴリは、1件を1ブロックに組み替える */
table.rows,table.rows tbody{display:block}
table.rows thead,table.rows tr:has(>th){display:none}
table.rows tr{display:grid;gap:4px 8px;align-items:center;padding:10px 0;border-bottom:1px solid #ddd}
table.rows td{display:block;padding:0;border:0;min-width:0;overflow-wrap:anywhere}
table.tx tr{display:flex;flex-wrap:wrap;gap:2px 8px}
table.tx tr::before{content:"";order:2;flex-basis:100%}
table.tx td:nth-child(1){order:1}table.tx input[type=checkbox]{width:20px;height:20px;margin:0}
table.tx td:nth-child(2){order:1;white-space:nowrap}
table.tx td:nth-child(3){order:1;flex:1 1 0;color:#666}
table.tx td:nth-child(4){order:3;flex:1 1 0;font-size:14px}
table.tx td.narrow-only{order:3;display:flex;align-items:center;gap:6px}
table.tx td:nth-child(6){order:1;text-align:right;font-size:15px;font-weight:bold}
table.tx.with-balance td:nth-child(7){order:2;flex-basis:100%;text-align:right}
table.tx.with-balance td:nth-child(7)::before{content:"残高 ";color:#777}
table.tx td:last-child{order:4;flex-basis:100%;display:none;flex-wrap:wrap;align-items:center;gap:6px 16px;padding-top:6px}
table.tx tr.open td:last-child{display:flex}
.category-tag{max-width:6em;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:12px}
.category-tag:empty{display:none}
.ops-toggle{min-width:36px;min-height:32px;padding:2px 6px;border:1px solid #ccc;border-radius:6px;background:#fff;color:#1f3a5f}
tr.open .ops-toggle{background:#1f3a5f;border-color:#1f3a5f;color:#fff}
table.tx .transaction-category-form{flex:1 1 100%}table.tx .transaction-category-form select{width:100%}
table.tx .category-save-status:empty{display:none}
table.search tr{grid-template-columns:auto minmax(0,1fr) auto;grid-template-areas:"date account amount" "desc desc desc" "category category category"}
table.search td:nth-child(1){grid-area:date;white-space:nowrap}
table.search td:nth-child(2){grid-area:account;color:#666}
table.search td:nth-child(3){grid-area:desc;font-size:14px}
table.search td:nth-child(4){grid-area:amount;text-align:right;font-size:15px;font-weight:bold}
table.search td:nth-child(5){grid-area:category;color:#666}
table.categories tr{grid-template-columns:minmax(0,1fr)}
table.categories td:first-child{font-size:15px;font-weight:bold}
table.categories form.filters{display:flex;margin:0 0 6px}
table.categories form.filters input:not([type=hidden]),table.categories form.filters select{flex:1;min-width:0}
}
"""


DASHBOARD_JS = r"""
(() => {
  const sectionIds = [
    "dashboard-period-controls",
    "dashboard-income-expense-breakdown",
    "dashboard-category-breakdown"
  ];
  let latestRequest = 0;

  function replaceDashboardSections(nextDocument) {
    const replacements = sectionIds.map(id => {
      const current = document.getElementById(id);
      const next = nextDocument.getElementById(id);
      if (!current || !next) throw new Error("ダッシュボードの内訳を取得できませんでした");
      return [current, next];
    });
    replacements.forEach(([current, next]) => {
      current.replaceWith(document.importNode(next, true));
    });
  }

  async function updateDashboard(url, push) {
    const request = ++latestRequest;
    const response = await fetch(url, {headers: {"Accept": "text/html"}});
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const html = await response.text();
    if (request !== latestRequest) return;
    const nextDocument = new DOMParser().parseFromString(html, "text/html");
    replaceDashboardSections(nextDocument);
    if (push) window.history.pushState({}, "", url);
  }

  document.addEventListener("click", event => {
    if (!(event.target instanceof Element)) return;
    const link = event.target.closest("a[data-dashboard-drilldown]");
    if (!link || event.defaultPrevented || event.button !== 0 ||
        event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    const url = link.getAttribute("href");
    updateDashboard(url, true).catch(() => {
      window.location.href = url;
    });
  });

  window.addEventListener("popstate", () => {
    updateDashboard(window.location.href, false).catch(() => {
      window.location.reload();
    });
  });
})();
"""


def yen(n): return f"{n:,}"
def cls(n): return "pos" if n is not None and n > 0 else "neg" if n is not None and n < 0 else ""


def format_note(note: str) -> str:
    """スナップショットの備考をHTML表示用に整形する。

    JSONオブジェクト（CSV取込）の場合はラベル:値のリストを表示。
    プレーンテキスト（手動登録）の場合はそのまま表示。
    """
    if not note:
        return ""
    import json
    try:
        obj = json.loads(note)
        if isinstance(obj, dict) and obj:
            items = "".join(
                f'<div><span style="color:#666">{h(k)}:</span> {h(str(v))}</div>'
                for k, v in obj.items()
            )
            return f'<div style="font-size:12px;line-height:1.6">{items}</div>'
    except (json.JSONDecodeError, TypeError):
        pass
    return h(note)


def category_label(category):
    if category == EMPTY_CATEGORY:
        return "空"
    if category in GROUP_FILTERS:
        return GROUP_FILTERS[category]
    return " / ".join(ancestors(_CATS["parent_of"], category) + [category])


def root_category(category):
    """集計でまとめる先となる最上位のカテゴリ。"""
    path = ancestors(_CATS["parent_of"], category)
    return path[0] if path else category


def children_map():
    """全区分の 親 → 子の一覧。カテゴリ名は区分をまたいで重複しない。"""
    return {
        parent: children
        for parents in _CATS["subcategories"].values()
        for parent, children in parents.items()
    }


UNCATEGORIZED = ("", "未分類", "収入(未分類)")


def category_hue(category):
    """カテゴリの色相。サブカテゴリは最上位と同じ色。未分類と未登録は None（灰色）。

    定義順に黄金角ずつ回すので、並んだカテゴリが似た色にならない。
    """
    if not category or category in UNCATEGORIZED:
        return None
    roots = [
        name
        for key in ("expense", "income", "neutral_roots", "large_income", "large_expense")
        for name in _CATS[key]
        if name not in UNCATEGORIZED
    ]
    root = root_category(category)
    if root not in roots:
        return None
    return round(roots.index(root) * 137.508) % 360


def category_color_attrs(category, css_class=""):
    """色を付ける要素の class と style 属性。"""
    hue = category_hue(category)
    names = f"{css_class} {'uncategorized' if hue is None else 'cat-color'}".strip()
    style = "" if hue is None else f' style="--hue:{hue}"'
    return f'class="{names}"{style}'


def category_chip(category, text):
    if not text:
        return ""
    return f'<span {category_color_attrs(category, "cat-chip")}>{h(text)}</span>'


def category_dot(category):
    hue = category_hue(category)
    color = "#999" if hue is None else f"hsl({hue},60%,48%)"
    return f'<span class="pie-dot" style="background:{color}"></span>'


def category_tree(root):
    """root とその配下を (カテゴリ, 深さ) の表示順で返す。"""
    parent_of = _CATS["parent_of"]
    base = len(ancestors(parent_of, root))
    return [(root, 0)] + [
        (name, len(ancestors(parent_of, name)) - base)
        for name in descendants(children_map(), root)
    ]


KIND_LABELS = {
    "expense": "支出",
    "income": "収入",
    "neutral": "振替・移動など",
    "large_income": "大型収入",
    "large_expense": "大型支出",
}


def category_select_options(
    selected="",
    *,
    include_empty=False,
    empty_label="（選択してください）",
    empty_value="",
    orphans=None,
    prefix_html="",
):
    """分類ごとの optgroup で区切ったカテゴリ option 群を返す。"""
    parts = []
    if prefix_html:
        parts.append(prefix_html)
    if include_empty:
        sel = " selected" if (selected or "") == (empty_value or "") else ""
        parts.append(
            f'<option value="{h(empty_value)}"{sel}>{h(empty_label)}</option>'
        )
    seen = set()
    roots_by_kind = {
        "expense": _CATS.get("expense") or [],
        "income": _CATS.get("income") or [],
        "neutral": _CATS.get("neutral_roots") or [],
        "large_income": _CATS.get("large_income") or [],
        "large_expense": _CATS.get("large_expense") or [],
    }
    for kind in KIND_ORDER:
        roots = [name for name in roots_by_kind.get(kind, []) if name]
        if not roots:
            continue
        label = KIND_LABELS.get(kind, kind)
        parts.append(f'<optgroup label="{h(label)}">')
        for root in roots:
            for name, depth in category_tree(root):
                seen.add(name)
                sel = " selected" if selected == name else ""
                indent = "　" * depth
                parts.append(f'<option value="{h(name)}"{sel}>{indent}{h(name)}</option>')
        parts.append("</optgroup>")
    extra = []
    for name in orphans or []:
        if name and name not in seen:
            extra.append(name)
            seen.add(name)
    if selected and selected not in seen and selected != empty_value:
        extra.append(selected)
    if extra:
        parts.append('<optgroup label="その他（未登録）">')
        for name in extra:
            sel = " selected" if selected == name else ""
            parts.append(
                f'<option value="{h(name)}"{sel}>{h(category_label(name))}</option>'
            )
        parts.append("</optgroup>")
    return "".join(parts)


def _truthy(v) -> bool:
    return (v or "").strip().lower() in ("1", "true", "on", "yes")


def category_has_children(category) -> bool:
    return bool(children_map().get(category))


def transactions_category_query(category, with_children=None) -> dict:
    """明細ページへのカテゴリリンク用クエリ。親は既定で子も含める。"""
    q = {"category": category}
    if with_children is None:
        with_children = category_has_children(category)
    if with_children:
        q["category_with_children"] = "1"
    return q


def apply_category_filter(sql, args, category, with_children=False):
    """カテゴリ絞り込み。with_children が真で親に子があるときだけ子も含める。"""
    if category == EMPTY_CATEGORY:
        return sql + " AND (category IS NULL OR category='')", args
    if not category:
        return sql, args
    if category in (INCOME_CATEGORY, EXPENSE_CATEGORY):
        # ダッシュボードの収入・支出と同じ条件にして、合計を一致させる
        income, expense = income_expense_conditions()
        condition, values = income if category == INCOME_CATEGORY else expense
        sql += f" AND {condition}"
        args = list(args) + list(values)
        excluded = list(_CATS["excluded"])
        if excluded:
            marks = ",".join("?" for _ in excluded)
            sql += f" AND (category IS NULL OR category NOT IN ({marks}))"
            args += excluded
        return sql, args
    if category in GROUP_FILTERS:
        keys = {
            NEUTRAL_CATEGORY: ("neutral",),
            LARGE_CATEGORY: ("large_income_all", "large_expense_all"),
            LARGE_INCOME_CATEGORY: ("large_income_all",),
            LARGE_EXPENSE_CATEGORY: ("large_expense_all",),
        }[category]
        values = [name for key in keys for name in _CATS[key]]
        if not values:
            return sql + " AND 0", args
        sql += " AND category IN (" + ",".join("?" for _ in values) + ")"
        return sql, list(args) + values
    below = descendants(children_map(), category) if with_children else []
    if below:
        values = [category] + below
        sql += " AND category IN (" + ",".join("?" for _ in values) + ")"
        args = list(args) + values
        return sql, args
    if category in ("未分類", "収入(未分類)"):
        sql += " AND (category=? OR category IS NULL OR category='')"
        args = list(args) + [category]
        return sql, args
    sql += " AND category=?"
    args = list(args) + [category]
    return sql, args


def rollup_category_rows(rows):
    totals = {}
    for row in rows:
        category = row["category"] or "未分類"
        root = root_category(category)
        totals[root] = totals.get(root, 0) + row["s"]
    return [{"category": category, "s": amount} for category, amount in totals.items()]


def income_expense_conditions():
    """収入・支出の判定条件。金額の符号ではなくカテゴリ区分で分ける。

    支出カテゴリへの返金（プラス）は支出から差し引き、収入には含めない。
    未分類と区分のないカテゴリだけは符号で判定する。
    """
    kinds = _CATS["kind_of"]
    income = tuple(c for c, k in kinds.items() if k == "income")
    expense = tuple(c for c, k in kinds.items() if k == "expense" and c != "未分類")
    marks = lambda values: ",".join("?" * len(values))
    other = f"COALESCE(category,'') NOT IN ({marks(income + expense)})"
    return (
        (f"(COALESCE(category,'') IN ({marks(income)}) OR ({other} AND amount>0))",
         income + income + expense),
        (f"(COALESCE(category,'') IN ({marks(expense)}) OR ({other} AND amount<0))",
         expense + income + expense),
    )


def transaction_month_url(row):
    """明細のある月を開き、その行へ移動するURL（HTMLエスケープ済み）。"""
    query = urlencode({"month": row["date"][:7], "transaction_id": row["id"]})
    return f'/transactions?{h(query)}#transaction-{row["id"]}'


def page(title, body, msg="", err=False):
    m = f'<div class="msg{" err" if err else ""}">{h(msg)}</div>' if msg else ""
    return f"""<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{h(title)} - 家計簿</title><style>{CSS}</style>
<header><b>家計簿</b><a href="/">ダッシュボード</a><a href="/transactions">明細</a><a href="/transaction/new">手動登録</a><a href="/accounts">口座</a><a href="/duplicates">重複候補</a><a href="/search">検索</a><a href="/large">大型収支</a><a href="/categories">カテゴリ</a><a href="/rules">ルール</a><a href="/import">取り込み</a></header>
<main>{m}{body}</main><div id="pie-tooltip" class="pie-tooltip"></div>
<script>
const pieTooltip=document.getElementById("pie-tooltip");
document.addEventListener("mouseover",e=>{{const el=e.target.closest(".pie-slice");if(!el)return;pieTooltip.textContent=el.dataset.tooltip;pieTooltip.style.display="block"}});
document.addEventListener("mousemove",e=>{{if(pieTooltip.style.display==="none")return;pieTooltip.style.left=(e.clientX+12)+"px";pieTooltip.style.top=(e.clientY+12)+"px"}});
document.addEventListener("mouseout",e=>{{if(e.target.closest(".pie-slice"))pieTooltip.style.display="none"}});
</script></html>"""


def period_heading(title, url):
    """見出しの右側に、対象期間の明細へのリンクを付ける。"""
    return f'<div class="card-head"><h3>{h(title)}</h3><a href="{h(url)}">この期間の明細 →</a></div>'


def bar_chart(rows):
    """年別または月別の収入(緑)/支出(赤)を簡易SVG棒グラフで表示"""
    if not rows: return "<p>データがありません。</p>"
    mx = max(max(r["inc"] or 0, -(r["exp"] or 0), 0) for r in rows) or 1
    w, hh, bw = 60 * len(rows) + 40, 220, 18
    chart = '<div style="overflow-x:auto">'
    s = [chart, f'<svg width="{w}" height="{hh + 30}" role="img">']
    for i, r in enumerate(rows):
        x = 30 + i * 60
        # 返金などで合計の符号が逆転した期間は、棒の高さを0にする
        ih = max(r["inc"] or 0, 0) / mx * hh; eh = max(-(r["exp"] or 0), 0) / mx * hh
        s.append(f'<rect x="{x}" y="{hh - ih}" width="{bw}" height="{ih}" fill="#2e9d57"><title>収入 {yen(r["inc"] or 0)}</title></rect>')
        s.append(f'<rect x="{x + bw + 2}" y="{hh - eh}" width="{bw}" height="{eh}" fill="#d9534f"><title>支出 {yen(-(r["exp"] or 0))}</title></rect>')
        label = r["m"] if len(r["m"]) == 4 else r["m"][5:]
        s.append(f'<text x="{x + bw}" y="{hh + 16}" font-size="11" text-anchor="middle">{label}</text>')
    s.append(f'<line x1="20" y1="{hh}" x2="{w}" y2="{hh}" stroke="#999"/></svg></div>')
    return "".join(s)


def pie_chart(items, month, year=""):
    """カテゴリ別の金額を円グラフと凡例で表示する。"""
    if not items:
        return "<p>データがありません。</p>"
    colors = ["#2e9d57", "#4c78a8", "#f2cf5b", "#e45756", "#72b7b2",
              "#b279a2", "#ff9da6", "#9d755d", "#bab0ac", "#54a24b"]
    total = sum(item["value"] for item in items)
    if total <= 0:
        return "<p>データがありません。</p>"
    scope = f"year={year}" if year else f"month={month}"

    segments = []
    legend = []
    angle = -90
    for i, item in enumerate(items):
        value = item["value"]
        share = value / total
        end_angle = angle + share * 360
        name = item["name"]
        hue = category_hue(name)
        if name in UNCATEGORIZED:
            color = "#999"
        elif hue is not None and root_category(name) == name:
            color = f"hsl({hue},60%,48%)"
        else:
            color = colors[i % len(colors)]
        category_query = urlencode({"category": item["name"]})
        custom_href = "href" in item
        href = item.get("href") if custom_href else f"/transactions?{scope}&{category_query}"
        drilldown_attr = ' data-dashboard-drilldown="1"' if item.get("dashboard_drilldown") else ""
        tooltip = h(f'{item["name"]}\n{yen(value)}円\n比率 {share * 100:.1f}%')
        if len(items) == 1:
            segment = (
                f'<circle class="pie-slice" cx="100" cy="100" r="80" fill="{color}" '
                f'data-tooltip="{tooltip}"><title>{tooltip}</title></circle>'
            )
        else:
            start_x = 100 + 80 * math.cos(math.radians(angle))
            start_y = 100 + 80 * math.sin(math.radians(angle))
            end_x = 100 + 80 * math.cos(math.radians(end_angle))
            end_y = 100 + 80 * math.sin(math.radians(end_angle))
            large_arc = 1 if end_angle - angle > 180 else 0
            segment = (
                f'<path class="pie-slice" data-tooltip="{tooltip}" d="M 100 100 L {start_x:.3f} {start_y:.3f} '
                f'A 80 80 0 {large_arc} 1 {end_x:.3f} {end_y:.3f} Z" fill="{color}">'
                f'<title>{h(item["name"])}: {yen(value)}円</title></path>'
            )
        segments.append(
            f'<a href="{href}"{drilldown_attr}>{segment}</a>' if href and custom_href else segment
        )
        if href:
            label = f'<a href="{href}"{drilldown_attr}>{h(item["name"])}</a>'
        else:
            label = h(item["name"])
        detail_href = item.get("detail_href") or href
        legend.append(
            f'<tr><td><span class="pie-dot" style="background:{color}"></span>'
            f'{label}</td>'
            f'<td>{yen(value)}円</td><td>{share * 100:.1f}%</td>'
            f'<td><a href="{h(detail_href)}">明細</a></td></tr>'
        )
        angle = end_angle

    return (f'<svg viewBox="0 0 200 200" role="img" aria-label="カテゴリ別円グラフ">'
            f'{"".join(segments)}</svg>'
            f'<table class="pie-legend"><tr><th>カテゴリ</th><th>金額</th><th>比率</th><th>明細</th></tr>'
            f'{"".join(legend)}</table>')


def account_balance(rows):
    """日付順の明細から (残高, 残高を記録した明細) を返す。残高記録がなければ取引累計と None。"""
    for row in reversed(rows):
        if row["balance"] is not None:
            return row["balance"], row
    return sum(r["amount"] for r in rows), None


def running_balances(rows):
    """残高未記録の明細について、日付順の取引後残高をIDごとに計算する。

    記録済み残高を基準にし、記録がない口座は0円を開始残高とする。
    """
    if not rows:
        return {}
    first_recorded = next(
        (i for i, row in enumerate(rows) if row["balance"] is not None), None
    )
    calculated = {}
    if first_recorded is None:
        balance = 0
        for row in rows:
            balance += row["amount"]
            calculated[row["id"]] = balance
        return calculated

    # 最初の記録済み残高より前の行は、後ろから逆算する
    balance = rows[first_recorded]["balance"]
    for i in range(first_recorded - 1, -1, -1):
        balance -= rows[i + 1]["amount"]
        calculated[rows[i]["id"]] = balance

    # 記録済み残高以降は、記録済み残高を基準に累積する
    balance = rows[first_recorded]["balance"]
    for row in rows[first_recorded + 1:]:
        if row["balance"] is not None:
            balance = row["balance"]
        else:
            balance += row["amount"]
            calculated[row["id"]] = balance
    return calculated


def asset_trend(con, view, selected_year, selected_month=""):
    """口座残高を優先し、残高未登録の口座は取引累計で資産推移を計算する。

    明細の残高列と手動登録の残高スナップショットの両方を考慮する。
    account_settings で include_in_assets=0 に設定された口座は除外する。
    """
    from .db import latest_balance_as_of, get_excluded_asset_accounts

    txs = con.execute(
        "SELECT account,date,amount,balance FROM transactions ORDER BY date,id"
    ).fetchall()
    snapshots = con.execute(
        "SELECT DISTINCT account FROM account_balance_snapshots"
    ).fetchall()
    if not txs and not snapshots:
        return []

    excluded_accounts = get_excluded_asset_accounts(con)

    if view == "day":
        year_number, month_number = map(int, selected_month.split("-"))
        labels = [
            f"{selected_month}-{day:02d}"
            for day in range(1, calendar.monthrange(year_number, month_number)[1] + 1)
        ]
    elif view == "month":
        labels = [f"{selected_year}-{month:02d}" for month in range(1, 13)]
    else:
        years = {r["date"][:4] for r in txs}
        snap_years = con.execute(
            "SELECT DISTINCT substr(date,1,4) FROM account_balance_snapshots"
        ).fetchall()
        years |= {r[0] for r in snap_years}
        labels = sorted(years)

    accounts = sorted(
        ({r["account"] for r in txs} | {r["account"] for r in snapshots})
        - excluded_accounts
    )
    # 各口座の取引を事前にグループ化
    txs_by_account = {}
    for r in txs:
        txs_by_account.setdefault(r["account"], []).append(r)

    trend = []
    for label in labels:
        if len(label) == 7:
            end = f"{label}-31"
        elif len(label) == 10:
            end = label
        else:
            end = f"{label}-12-31"
        asset = 0
        for account in accounts:
            balance, source = latest_balance_as_of(con, account, end)
            if balance is not None:
                asset += balance
            else:
                # 残高記録がない口座は取引累計
                account_rows = txs_by_account.get(account, [])
                asset += sum(r["amount"] for r in account_rows if r["date"] <= end)
        trend.append({"label": label, "value": asset})
    return trend


def asset_chart(rows):
    if not rows:
        return "<p>データがありません。</p>"

    values = [r["value"] for r in rows]
    mn = min(min(values), 0)
    mx = max(max(values), 0)
    if mn == mx:
        mn -= 1
        mx += 1
    w, height = max(520, 70 * len(rows) + 80), 240
    left, right, top, bottom = 80, w - 30, 20, 45
    chart_h = height - top - bottom

    def x_pos(i):
        if len(rows) == 1:
            return left
        return left + i * (right - left) / (len(rows) - 1)

    def y_pos(value):
        return top + (mx - value) / (mx - mn) * chart_h

    points = " ".join(f"{x_pos(i):.1f},{y_pos(r['value']):.1f}" for i, r in enumerate(rows))
    circles = []
    labels = []
    for i, r in enumerate(rows):
        x, y = x_pos(i), y_pos(r["value"])
        label = r["label"][-2:] if "-" in r["label"] else r["label"]
        tooltip = h(f'{r["label"]}\n資産残高 {yen(r["value"])}円')
        circles.append(
            f'<circle class="pie-slice" cx="{x:.1f}" cy="{y:.1f}" r="5" '
            f'fill="#4c78a8" data-tooltip="{tooltip}"><title>{tooltip}</title></circle>'
        )
        labels.append(
            f'<text x="{x:.1f}" y="{height - 16}" text-anchor="middle" font-size="11">{h(label)}</text>'
        )

    zero_y = y_pos(0)
    return (
        f'<div class="asset-chart"><svg viewBox="0 0 {w} {height}" role="img" aria-label="資産推移">'
        f'<line x1="{left}" y1="{zero_y:.1f}" x2="{right}" y2="{zero_y:.1f}" stroke="#bbb"/>'
        f'<polyline points="{points}" fill="none" stroke="#4c78a8" stroke-width="3"/>'
        f'{"".join(circles)}{"".join(labels)}'
        f'</svg></div>'
    )


def dashboard(q):
    con = connect(CFG["db"])
    excluded = tuple(EXCLUDED_CATS)
    not_excluded = (" AND (category IS NULL OR category NOT IN (%s))" % ",".join("?" * len(excluded))) if excluded else ""

    (is_income, income_args), (is_expense, expense_args) = income_expense_conditions()

    def sum_by(date_length, where="", args=()):
        return con.execute(
            f"SELECT substr(date,1,{date_length}) m,"
            " COALESCE(SUM(CASE WHEN " + is_income + not_excluded + " THEN amount END),0) inc,"
            " COALESCE(SUM(CASE WHEN " + is_expense + not_excluded + " THEN amount END),0) exp,"
            " COALESCE(SUM(CASE WHEN 1=1" + not_excluded + " THEN amount END),0) net"
            + " FROM transactions"
            + (f" WHERE {where}" if where else "")
            + " GROUP BY m ORDER BY m",
            income_args + excluded + expense_args + excluded + excluded + args,
        ).fetchall()

    months = sum_by(7)
    years = sorted({m["m"][:4] for m in months})
    selected_year = q.get("year", [""])[0]
    if selected_year and selected_year not in years:
        selected_year = years[-1] if years else ""
    selected_month = q.get("month", [""])[0] if selected_year else ""
    if selected_month:
        try:
            month_date = date.fromisoformat(selected_month + "-01")
            if (not selected_month.startswith(selected_year + "-")
                    or month_date.strftime("%Y-%m") != selected_month):
                selected_month = ""
        except (TypeError, ValueError):
            selected_month = ""
    if q.get("period", [""])[0] == "all":
        selected_year = selected_month = ""
    if selected_month:
        view = "day"
    elif selected_year:
        view = "month"
    else:
        view = "all"

    if view == "all":
        rows = sum_by(4)
        table_label = "年"
        category_where = ""
        category_args = ()
        category_scope = "全期間"
        category_filter = ""
    elif view == "month":
        month_map = {m["m"]: m for m in months if m["m"].startswith(selected_year + "-")}
        rows = []
        for month_number in range(1, 13):
            month = f"{selected_year}-{month_number:02d}"
            m = month_map.get(month)
            rows.append({"m": month, "inc": m["inc"] if m else 0,
                         "exp": m["exp"] if m else 0, "net": m["net"] if m else 0})
        table_label = "月"
        category_where = "substr(date,1,4)=?"
        category_args = (selected_year,)
        category_scope = f"{selected_year}年"
        category_filter = f"year={selected_year}"
    else:
        day_map = {r["m"]: r for r in sum_by(10, "substr(date,1,7)=?", (selected_month,))}
        year_number, month_number = map(int, selected_month.split("-"))
        rows = []
        for day_number in range(1, calendar.monthrange(year_number, month_number)[1] + 1):
            day = f"{selected_month}-{day_number:02d}"
            r = day_map.get(day)
            rows.append({"m": day, "inc": r["inc"] if r else 0,
                         "exp": r["exp"] if r else 0, "net": r["net"] if r else 0})
        table_label = "日"
        category_where = "substr(date,1,7)=?"
        category_args = (selected_month,)
        category_scope = selected_month
        category_filter = f"month={selected_month}"

    if view == "all":
        dashboard_filter = ""
    elif view == "month":
        dashboard_filter = f"year={selected_year}"
    else:
        dashboard_filter = f"year={selected_year}&month={selected_month}"

    def category_url(category, dashboard_link=False, with_children=None):
        scope = dashboard_filter if dashboard_link else category_filter
        if dashboard_link:
            params = {"category": category}
        else:
            params = transactions_category_query(category, with_children)
        query = scope + ("&" if scope else "") + urlencode(params)
        return ("/?" if dashboard_link else "/transactions?") + query

    dashboard_url = f"/?{dashboard_filter}" if dashboard_filter else "/"
    cat_sql = (f"SELECT category, SUM(amount) s FROM transactions WHERE {is_expense}"
               f"{' AND ' + category_where if category_where else ''}"
               f"{not_excluded}"
               " GROUP BY category ORDER BY s")
    expense_rows = con.execute(cat_sql, expense_args + category_args + excluded).fetchall()
    cats = sorted(rollup_category_rows(expense_rows), key=lambda row: row["s"])
    selected_category = q.get("category", [""])[0]
    detail_totals = {}
    if (_CATS["kind_of"].get(selected_category) == "expense"
            and category_has_children(selected_category)):
        # 選択カテゴリ直下の明細と、子ごと（孫以下を含む）の合計に分ける
        for row in expense_rows:
            category = row["category"] or "未分類"
            path = ancestors(_CATS["parent_of"], category) + [category]
            if selected_category not in path:
                continue
            below = path[path.index(selected_category) + 1:]
            key = below[0] if below else selected_category
            detail_totals[key] = detail_totals.get(key, 0) + row["s"]
    if not detail_totals:
        selected_category = ""

    detail_cats = []
    if selected_category:
        detail_cats = [
            {"category": category, "s": amount}
            for category, amount in sorted(detail_totals.items(), key=lambda item: item[1])
        ]
    display_cats = detail_cats if selected_category else cats
    tot = sum(max(-c["s"], 0) for c in display_cats) or 1
    income_items = []
    expense_items = []
    if view in ("month", "day"):
        income_rows = con.execute(
            "SELECT category, SUM(amount) s FROM transactions "
            "WHERE " + is_income + " AND " + category_where + not_excluded +
            " GROUP BY category ORDER BY s DESC",
            income_args + category_args + excluded,
        ).fetchall()
        income_items = [
            {"name": r["category"], "value": r["s"], "href": category_url(r["category"])}
            for r in sorted(
                rollup_category_rows(income_rows), key=lambda row: row["s"], reverse=True
            )
        ]
        if selected_category:
            for r in detail_cats:
                category = r["category"]
                direct_parent = category == selected_category
                drilldown = not direct_parent and category_has_children(category)
                expense_items.append({
                    "name": f"{selected_category}（親カテゴリ）" if direct_parent else category,
                    "value": -r["s"],
                    # 親カテゴリ直下の行は、子を含めず親だけの明細にする
                    "href": category_url(
                        category, dashboard_link=drilldown,
                        with_children=False if direct_parent else None,
                    ),
                    "dashboard_drilldown": drilldown,
                    "detail_href": category_url(
                        category, with_children=False if direct_parent else None
                    ),
                })
        else:
            for r in cats:
                category = r["category"] or "未分類"
                drilldown = category_has_children(category)
                expense_items.append({
                    "name": category,
                    "value": -r["s"],
                    "href": category_url(category, dashboard_link=drilldown),
                    "dashboard_drilldown": drilldown,
                    "detail_href": category_url(category),
                })
        income_items = [item for item in income_items if item["value"] > 0]
        expense_items = [item for item in expense_items if item["value"] > 0]

    asset_rows = asset_trend(con, view, selected_year, selected_month)
    asset_current = asset_rows[-1]["value"] if asset_rows else 0
    asset_previous = asset_rows[-2]["value"] if len(asset_rows) > 1 else 0
    asset_change = asset_current - asset_previous
    year_opts = f'<option value=""{" selected" if not selected_year else ""}>全期間</option>' + "".join(
        f'<option value="{year}"{" selected" if year == selected_year else ""}>{year}年</option>'
        for year in reversed(years)
    )
    month_opts = ""
    if selected_year:
        month_opts = '<option value="">すべて</option>'
        for month_number in range(1, 13):
            month = f"{selected_year}-{month_number:02d}"
            month_opts += (
                f'<option value="{month}"{" selected" if month == selected_month else ""}>'
                f'{month_number}月</option>'
            )
    control = '<form class="filters" id="dashboard-period-controls" method="get">'
    control += f'<label>年 <select name="year" onchange="this.form.submit()">{year_opts}</select></label>'
    if selected_year:
        control += f'<label>月 <select name="month" onchange="this.form.submit()">{month_opts}</select></label>'
    if selected_category:
        control += f'<input type="hidden" name="category" value="{h(selected_category)}">'
    control += '</form>'

    trs = ""
    for r in reversed(rows):
        if view == "all":
            link = f"/?year={r['m']}"
            detail = f"/transactions?year={r['m']}"
        elif view == "month":
            link = f"/?year={selected_year}&month={r['m']}"
            detail = f"/transactions?month={r['m']}"
        else:
            link = detail = f"/transactions?month={selected_month}&day={r['m']}"
        trs += f'<tr><td><a href="{link}">{r["m"]}</a></td><td class="n pos">{yen(r["inc"] or 0)}</td>' \
               f'<td class="n {"pos" if (r["exp"] or 0) > 0 else "neg"}">{yen(r["exp"] or 0)}</td><td class="n {cls(r["net"])}">{yen(r["net"])}</td>' \
               f'<td><a href="{h(detail)}">明細</a></td></tr>'
    period_url = f"/transactions?{category_filter}" if category_filter else "/transactions"
    crow_parts = []
    for c in display_cats:
        category = c["category"] or "未分類"
        direct_parent = bool(selected_category) and category == selected_category
        label = f"{selected_category}（親カテゴリ）" if direct_parent else category
        drilldown_attr = ""
        drilldown = not direct_parent and category_has_children(category)
        with_children = False if direct_parent else None
        href = category_url(category, dashboard_link=drilldown, with_children=with_children)
        detail_href = category_url(category, with_children=with_children)
        title = ' title="サブカテゴリの内訳を表示"' if drilldown else ""
        drilldown_attr = ' data-dashboard-drilldown="1"' if drilldown else ""
        name_html = f'<a href="{href}"{title}{drilldown_attr}>{h(label)}</a>'
        # 内訳表示中は同じ色が並ぶので、印と色分けは最上位の一覧だけ
        dot = "" if selected_category else category_dot(category)
        hue = None if selected_category else category_hue(category)
        bar_color = "#d9534f" if hue is None else f"hsl({hue},60%,48%)"
        crow_parts.append(
            f'<tr><td>{dot}{name_html}</td>'
            f'<td class="n {cls(c["s"])}">{yen(c["s"])}</td><td style="width:45%"><div style="background:{bar_color};height:10px;width:{max(-c["s"], 0) / tot * 100:.1f}%"></div></td>'
            f'<td class="n">{max(-c["s"], 0) / tot * 100:.1f}%</td>'
            f'<td><a href="{h(detail_href)}">明細</a></td></tr>'
        )
    crow = "".join(crow_parts)
    category_period_url = category_url(selected_category) if selected_category else period_url
    category_table_title = (
        f"{selected_category}の内訳（{category_scope}）" if selected_category
        else f"カテゴリ別支出（{category_scope}）"
    )
    # 内訳の戻り先は一つ上の階層。最上位の内訳からは全体へ戻る
    up_category = _CATS["parent_of"].get(selected_category, "")
    up_url = category_url(up_category, dashboard_link=True) if up_category else dashboard_url
    category_back = (
        f'<p><a href="{h(up_url)}" data-dashboard-drilldown="1">← '
        f'{h(up_category + "の内訳" if up_category else "カテゴリ別支出")}に戻る</a></p>'
        if selected_category else ""
    )
    breakdown_card = ""
    if view in ("month", "day"):
        pie_year = selected_year if view == "month" else ""
        expense_heading = f"支出内訳: {selected_category}" if selected_category else "支出内訳"
        expense_back = (
            f'<a href="{h(up_url)}" data-dashboard-drilldown="1">'
            f'{h(up_category + "の内訳" if up_category else "支出内訳")}に戻る</a> '
            f'<a href="{h(category_period_url)}">{h(selected_category)}の明細 →</a>'
            if selected_category else ""
        )
        breakdown_card = f"""<div class="card">{period_heading(f"{category_scope} の収入・支出内訳", period_url)}
<div class="pie-grid">
<div class="pie-card"><h4>収入内訳</h4>{pie_chart(income_items, selected_month, pie_year)}</div>
<div class="pie-card"><h4>{h(expense_heading)}</h4>{expense_back}{pie_chart(expense_items, selected_month, pie_year)}</div>
</div></div>"""
    breakdown = f'<div id="dashboard-income-expense-breakdown">{breakdown_card}</div>'
    if view == "day":
        asset_scope = selected_month
    elif view == "month":
        asset_scope = f"{selected_year}年"
    else:
        asset_scope = "全期間"
    asset_section = f"""<div class="card">{period_heading(f"資産推移（{asset_scope}）", period_url)}
<div class="asset-summary"><span>最新資産 <strong class="{cls(asset_current)}">{yen(asset_current)}円</strong></span>
<span>前期間比 <strong class="{cls(asset_change)}">{'+' if asset_change > 0 else ''}{yen(asset_change)}円</strong></span></div>
{asset_chart(asset_rows)}</div>"""
    heading = (
        "全期間収支" if view == "all"
        else f"{selected_year}年 月別収支" if view == "month"
        else f"{selected_month} 日別収支"
    )
    body = f"""{breakdown}
<div class="card">{period_heading(heading, period_url)}{control}{bar_chart(rows)}
<table><tr><th>{table_label}</th><th class="n">収入</th><th class="n">支出</th><th class="n">差引</th><th>明細</th></tr>{trs}</table></div>
{asset_section}
<div class="card" id="dashboard-category-breakdown">{period_heading(category_table_title, category_period_url)}{category_back}
<table class="category-summary">{crow or "<tr><td>データなし</td></tr>"}</table></div>
<script>{DASHBOARD_JS}</script>"""
    con.close()
    return page("ダッシュボード", body)


def accounts_page(msg="", err=False):
    from .db import latest_balance_as_of, list_balance_snapshots, get_account_settings, set_include_in_assets

    con = connect(CFG["db"])
    txs = con.execute(
        "SELECT account,date,amount,balance FROM transactions ORDER BY date,id"
    ).fetchall()
    aliases = con.execute(
        "SELECT old_name,new_name FROM account_aliases ORDER BY old_name"
    ).fetchall()
    snapshots = list_balance_snapshots(con)
    # 全口座名（取引あり + スナップショットあり）
    all_accounts = sorted({r["account"] for r in txs} | {r["account"] for r in snapshots})

    by_account = {}
    for tx in txs:
        by_account.setdefault(tx["account"], []).append(tx)
    snapshots_by_account = {}
    for s in snapshots:
        snapshots_by_account.setdefault(s["account"], []).append(s)

    today = date.today().isoformat()
    total = 0
    trs = ""
    for account in all_accounts:
        rows = by_account.get(account, [])
        account_snaps = snapshots_by_account.get(account, [])
        settings = get_account_settings(con, account)
        include_in_assets = settings["include_in_assets"]
        balance, source = latest_balance_as_of(con, account, today)
        if balance is None:
            # 残高記録がない口座は取引累計
            balance = sum(r["amount"] for r in rows)
            source_label = "取引の累計"
        elif source == "snapshot":
            # 最新のスナップショットを見つける
            latest_snap = max(account_snaps, key=lambda s: (s["date"], s["id"]))
            source_label = f'{latest_snap["date"]} の手動登録'
        else:
            tx_with_balance = next((r for r in reversed(rows) if r["balance"] is not None), None)
            source_label = f'{tx_with_balance["date"]} の残高' if tx_with_balance else "残高"
        if include_in_assets:
            total += balance
        url = "/transactions?" + urlencode({"account": account}) if rows else "#"
        name_cell = f'<a href="{h(url)}">{h(account)}</a>' if rows else h(account)
        tx_count = len(rows) if rows else "—"
        first_date = rows[0]["date"] if rows else "—"
        last_date = rows[-1]["date"] if rows else "—"
        # 資産に含める/含めないの切り替え（チェックボックス）
        asset_toggle = (
            f'<form class="inline" method="post" action="/accounts/asset-toggle">'
            f'<input type="hidden" name="account" value="{h(account)}">'
            f'<label style="font-size:13px">'
            f'<input type="checkbox" name="include" value="1"'
            f'{" checked" if include_in_assets else ""}'
            f' onchange="this.form.submit()"> 資産に含める</label></form>'
        )
        rename_form = ""
        if rows:
            rename_form = (
                f'<form class="inline" method="post" action="/accounts/rename" onsubmit="return confirmMerge(this)">'
                f'<input type="hidden" name="old" value="{h(account)}">'
                f'<input name="new" value="{h(account)}" list="account-names" required> '
                f'<button>変更</button></form>'
            )
        excluded_badge = ' <span style="color:#c0392b;font-size:12px">（資産から除外）</span>' if not include_in_assets else ""
        trs += (f'<tr><td>{name_cell}{excluded_badge}</td>'
                f'<td class="n {cls(balance)}">{yen(balance)}</td><td>{h(source_label)}</td>'
                f'<td class="n">{tx_count}</td><td>{h(first_date)}</td>'
                f'<td>{h(last_date)}</td>'
                f'<td>{asset_toggle} {rename_form}</td></tr>')
    con.close()

    # 残高スナップショット登録フォーム（データがなくても常に表示）
    snapshot_form = f"""<div class="card"><h3>残高を手動登録（明細のない口座用）</h3>
<p style="font-size:13px;color:#666">定期預金・証券口座など、入出金明細がない口座の残高を登録します。資産推移に反映されます。</p>
<form method="post" action="/accounts/balance" class="filters">
<input name="account" placeholder="口座名" list="account-names" required>
<input type="date" name="date" required>
<input type="number" name="balance" placeholder="残高（円）" required>
<input name="note" placeholder="備考（任意）">
<button type="submit">登録</button>
</form></div>"""

    # 既存のスナップショット一覧
    snapshot_list = ""
    if snapshots:
        items = "".join(
            f'<tr><td>{h(s["account"])}</td><td>{h(s["date"])}</td>'
            f'<td class="n">{yen(s["balance"])}</td><td>{format_note(s["note"] or "")}</td>'
            f'<td><form class="inline" method="post" action="/accounts/balance/delete" '
            f'onsubmit="return confirm(\'この残高記録を削除しますか？\')">'
            f'<input type="hidden" name="id" value="{s["id"]}"><button>削除</button></form></td></tr>'
            for s in snapshots
        )
        snapshot_list = f"""<div class="card"><h3>手動登録された残高</h3>
<table><tr><th>口座</th><th>日付</th><th class="n">残高</th><th>補足情報</th><th></th></tr>{items}</table></div>"""

    if not trs:
        body = '<div class="card"><h3>口座一覧</h3><p>データがありません。</p></div>'
        body += snapshot_form
        options = "".join(f'<option value="{h(a)}">' for a in all_accounts)
        body += f"<datalist id=\"account-names\">{options}</datalist>"
        return page("口座", body, msg, err)

    body = f"""<div class="card"><h3>口座一覧</h3>
<p>{len(all_accounts)}口座 / 残高合計 <b class="{cls(total)}">{yen(total)}</b> 円</p>
<div class="wide" style="overflow-x:auto"><table><tr><th>口座</th><th class="n">残高</th><th>残高の根拠</th><th class="n">件数</th><th>最初の明細</th><th>最後の明細</th><th>操作</th></tr>{trs}</table></div>
<p style="font-size:13px;color:#666">他の口座と同じ名前にすると統合します。統合は元に戻せません。</p></div>"""
    body += snapshot_form
    body += snapshot_list
    options = "".join(f'<option value="{h(a)}">' for a in all_accounts)
    body += f"""<datalist id="account-names">{options}</datalist>
<script>
function confirmMerge(form) {{
  const name = form.elements["new"].value.trim();
  if (name === form.elements["old"].value) return false;
  const names = [...document.querySelectorAll("#account-names option")].map(o => o.value);
  return !names.includes(name) || confirm("口座「" + form.elements["old"].value + "」を「" + name + "」に統合しますか？元に戻せません。");
}}
</script>"""
    if aliases:
        items = "".join(
            f'<tr><td>{h(a["old_name"])}</td><td>{h(a["new_name"])}</td>'
            f'<td><form class="inline" method="post" action="/accounts/unalias">'
            f'<input type="hidden" name="old" value="{h(a["old_name"])}"><button>解除</button></form></td></tr>'
            for a in aliases)
        body += f"""<div class="card"><h3>取り込み時の読み替え</h3>
<p style="font-size:13px;color:#666">変更前の名前で取り込んだ明細は、変更後の口座に入ります。解除すると旧名との重複照合もしなくなるため、同じファイルの再取り込みで重複することがあります。</p>
<table><tr><th>取り込み時の口座名</th><th>保存先</th><th></th></tr>{items}</table></div>"""
    return page("口座", body, msg, err)


def do_rename_account(fields):
    old = fields.get("old", "")
    new = fields.get("new", "").strip()
    try:
        # ルールが読めない場合は、明細を変更する前に失敗させる
        rules = load_rules(CFG["rules"])
        con = connect(CFG["db"])
        try:
            merged = bool(con.execute(
                "SELECT 1 FROM transactions WHERE account=? LIMIT 1", (new,)).fetchone())
            kept = rename_account(con, old, new)
        finally:
            con.close()
    except ValueError as e:
        return accounts_page(str(e), True)
    key = unicodedata.normalize("NFKC", old).upper()
    updated = [
        replace(r, account=unicodedata.normalize("NFKC", new).upper(), account_raw=new)
        if r.account == key else r
        for r in rules
    ]
    changed = sum(r.account == key for r in rules)
    if changed:
        save_rules(CFG["rules"], updated)
    msg = f"口座「{old}」を「{new}」に{'統合' if merged else '変更'}しました"
    if changed:
        msg += f"（ルール{changed}件も更新）"
    if kept:
        msg += f"\nUIDを再計算できず元のままの明細: {kept}件（編集した明細、統合先と同じ内容の明細など）"
    return accounts_page(msg)


def do_unalias_account(fields):
    con = connect(CFG["db"])
    with con:
        con.execute("DELETE FROM account_aliases WHERE old_name=?", (fields.get("old", ""),))
    con.close()
    return accounts_page("読み替えを解除しました")


def do_add_balance_snapshot(fields):
    """残高スナップショットを登録。"""
    from .db import add_balance_snapshot
    account = _one_field(fields, "account")
    date_str = _one_field(fields, "date")
    balance_str = _one_field(fields, "balance")
    note = _one_field(fields, "note")
    if not account:
        return accounts_page("口座名を入力してください", True)
    if not date_str:
        return accounts_page("日付を入力してください", True)
    try:
        # 日付の妥当性チェック
        date.fromisoformat(date_str)
    except ValueError:
        return accounts_page("日付の形式が不正です（YYYY-MM-DD）", True)
    try:
        balance = int(balance_str.replace(",", ""))
    except ValueError:
        return accounts_page("残高を数字で入力してください", True)
    con = connect(CFG["db"])
    try:
        add_balance_snapshot(con, account, date_str, balance, note)
    finally:
        con.close()
    return accounts_page(f"口座「{account}」の残高 {yen(balance)} 円を {date_str} 時点で登録しました")


def do_delete_balance_snapshot(fields):
    """残高スナップショットを削除。"""
    from .db import delete_balance_snapshot
    snapshot_id = _one_field(fields, "id")
    try:
        snapshot_id = int(snapshot_id)
    except (TypeError, ValueError):
        return accounts_page("削除対象が不正です", True)
    con = connect(CFG["db"])
    try:
        deleted = delete_balance_snapshot(con, snapshot_id)
    finally:
        con.close()
    if deleted:
        return accounts_page("残高記録を削除しました")
    return accounts_page("残高記録が見つかりません", True)


def do_toggle_asset_inclusion(fields):
    """口座の資産推移への含める/含めないを切り替える（チェックボックス）。

    チェックボックスがチェックされている場合のみ include フィールドが送信される。
    """
    from .db import set_include_in_assets
    account = _one_field(fields, "account")
    # チェックボックスはチェック時のみ値が送信される
    include = "include" in fields
    if not account:
        return accounts_page("口座名が指定されていません", True)
    con = connect(CFG["db"])
    try:
        set_include_in_assets(con, account, include)
    finally:
        con.close()
    if include:
        return accounts_page(f"口座「{account}」を資産に含めるようにしました")
    return accounts_page(f"口座「{account}」を資産から除外しました")


def _period(q):
    """明細の期間指定を (年, 月, 日) に揃える。不正な値や親と矛盾する値は無視する。"""
    def valid(value, suffix):
        try:
            return value if date.fromisoformat(value + suffix).isoformat() == value + suffix else ""
        except ValueError:
            return ""

    g = lambda k: q.get(k, [""])[0]
    day = valid(g("day"), "")
    month = valid(g("month"), "-01") or day[:7]
    year = valid(g("year"), "-01-01") or month[:4]
    if not month.startswith(year):
        month = ""
    if not month or not day.startswith(month):
        day = ""
    return year, month, day


def _adjacent_period(year, month, day, step):
    """表示中と同じ単位で、前（step=-1）または次（step=1）の期間を返す。"""
    try:
        if day:
            d = (date.fromisoformat(day) + timedelta(days=step)).isoformat()
            return {"month": d[:7], "day": d}
        if month:
            y, m = divmod(int(month[:4]) * 12 + int(month[5:]) - 1 + step, 12)
            return {"month": date(y, m + 1, 1).isoformat()[:7]}
        return {"year": date(int(year) + step, 1, 1).isoformat()[:4]}
    except (ValueError, OverflowError):
        return None


def _period_controls(con, q, year, month, day):
    years = {r[0] for r in con.execute("SELECT DISTINCT substr(date,1,4) FROM transactions")}
    if year:
        years.add(year)

    def select(label, name, current, all_label, options, clear=""):
        opts = "".join(
            f'<option value="{h(value)}"{" selected" if value == current else ""}>{h(text)}</option>'
            for value, text in [("", all_label)] + options
        )
        return (f'<label>{label} <select name="{name}" onchange="{clear}this.form.submit()">'
                f'{opts}</select></label>')

    parts = [select("年", "year", year, "全期間", [(y, f"{y}年") for y in sorted(years, reverse=True)],
                    "if(this.form.month)this.form.month.value='';if(this.form.day)this.form.day.value='';")]
    if year:
        parts.append(select("月", "month", month, "すべて",
                            [(f"{year}-{m:02d}", f"{m}月") for m in range(1, 13)],
                            "if(this.form.day)this.form.day.value='';"))
    if month:
        last = calendar.monthrange(int(year), int(month[5:]))[1]
        parts.append(select("日", "day", day, "すべて",
                            [(f"{month}-{d:02d}", f"{d}日") for d in range(1, last + 1)]))
    if year:
        others = {k: v[0] for k, v in q.items() if k in ("account", "category", "q")}
        unit = "日" if day else "月" if month else "年"
        for step, text in ((-1, f"← 前の{unit}"), (1, f"次の{unit} →")):
            target = _adjacent_period(year, month, day, step)
            if target:
                parts.append(f'<a href="/transactions?{h(urlencode({**others, **target}))}">{text}</a>')
    return "".join(parts)


def transactions(q, msg="", err=False):
    con = connect(CFG["db"])
    g = lambda k: q.get(k, [""])[0]
    show_balance = bool(g("account"))
    balance_header = '<th class="n">残高</th>' if show_balance else ""
    sql, args = "FROM transactions WHERE 1=1", []
    year, month, day = _period(q)
    for value, col in ((year, "substr(date,1,4)"), (month, "substr(date,1,7)"),
                       (day, "substr(date,1,10)"), (g("account"), "account")):
        if value: sql += f" AND {col}=?"; args.append(value)
    if g("q"): sql += " AND description LIKE ?"; args.append(f"%{g('q')}%")
    with_children = _truthy(g("category_with_children"))
    sql, args = apply_category_filter(sql, args, g("category"), with_children)
    count, total = con.execute("SELECT COUNT(*), COALESCE(SUM(amount),0) " + sql, args).fetchone()
    page_size = 500
    try:
        page_number = max(1, int(g("page") or 1))
    except (TypeError, ValueError):
        page_number = 1
    page_count = max(1, (count + page_size - 1) // page_size)
    try:
        focus_id = int(g("transaction_id"))
    except (TypeError, ValueError):
        focus_id = None
    if focus_id is not None:
        target = con.execute(
            "SELECT id,date " + sql + " AND id=?", args + [focus_id]
        ).fetchone()
        if target:
            before = con.execute(
                "SELECT COUNT(*) " + sql +
                " AND (date>? OR (date=? AND id>?))",
                args + [target["date"], target["date"], focus_id],
            ).fetchone()[0]
            page_number = before // page_size + 1
    page_number = min(page_number, page_count)
    offset = (page_number - 1) * page_size
    rows = con.execute(
        "SELECT * " + sql + " ORDER BY date DESC, id DESC LIMIT ? OFFSET ?",
        args + [page_size, offset],
    ).fetchall()
    calculated_balances = {}
    if show_balance and rows:
        account_rows = con.execute(
            "SELECT id,amount,balance FROM transactions "
            "WHERE account=? ORDER BY date,id",
            (g("account"),),
        ).fetchall()
        calculated_balances = running_balances(account_rows)
    accts = [r[0] for r in con.execute("SELECT DISTINCT account FROM transactions")]
    orphans = sorted(
        r[0] for r in con.execute("SELECT DISTINCT category FROM transactions")
        if r[0] and r[0] not in CATS
    )
    bulk_category_options = (
        '<option value="">カテゴリを選択</option>'
        + category_select_options("", orphans=orphans)
    )
    name_jp = {"account": "口座", "category": "カテゴリ"}

    def sel(cur, vals, name):
        if name == "category":
            body = category_select_options(
                cur if cur != EMPTY_CATEGORY else "",
                orphans=orphans,
            )
            empty_sel = " selected" if cur == EMPTY_CATEGORY else ""
            group_options = "".join(
                f'<option value="{h(value)}"{" selected" if value == cur else ""}>{h(label)}</option>'
                for value, label in GROUP_FILTERS.items()
            )
            return (
                f'<select name="category">'
                f'<option value="">{name_jp["category"]}: すべて</option>'
                f'<option value="{h(EMPTY_CATEGORY)}"{empty_sel}>空</option>'
                f'<optgroup label="まとめて表示">{group_options}</optgroup>'
                f'{body}</select>'
            )
        return (
            f'<select name="{name}"><option value="">{name_jp[name]}: すべて</option>'
            + "".join(
                f'<option value="{h(v)}"{" selected" if v == cur else ""}>{h(v)}</option>'
                for v in vals
            )
            + "</select>"
        )
    back = h(urlencode({k: v[0] for k, v in q.items()}))
    page_params = {
        k: v[0] for k, v in q.items() if k not in ("page", "transaction_id")
    }

    def page_link(target, text, next_page=False):
        params = {**page_params, "page": str(target)}
        next_attr = ' data-next-page="true"' if next_page else ""
        return f'<a href="/transactions?{h(urlencode(params))}"{next_attr}>{text}</a>'

    pagination = ""
    if page_count > 1:
        links = []
        if page_number > 1:
            links.append(page_link(page_number - 1, "← 前の500件"))
        links.append(f"<span>{page_number} / {page_count}ページ</span>")
        if page_number < page_count:
            links.append(page_link(page_number + 1, "次の500件 →", True))
        pagination = '<p class="pagination">' + " ".join(links) + "</p>"
    trs = ""
    for r in rows:
        co = category_select_options(r["category"] or "", orphans=orphans)
        # 口座・摘要（毎月の日は空）。カテゴリが付いていれば検索ページにも渡す
        sq_params = {
            "account": r["account"] or "",
            "q": r["description"] or "",
        }
        if r["amount"] > 0:
            sq_params["direction"] = "income"
        elif r["amount"] < 0:
            sq_params["direction"] = "expense"
        # 行に付いているカテゴリだけ渡す（直近カテゴリは載せない。毎回同じ適用先になるのを防ぐ）
        category = (r["category"] or "").strip()
        if category not in ("", "未分類", "収入(未分類)"):
            sq_params["category"] = category
        sq = urlencode(sq_params)
        delete_confirmation = (
            "この明細を削除しますか？同じ口座・日付・金額・残高の再取り込みを防ぎます。"
            if r["balance"] is not None
            else "この明細を削除しますか？残高なしのため摘要が変わると再取り込みされる可能性があります。"
        )
        calculated_balance = calculated_balances.get(r["id"])
        if r["balance"] is not None:
            balance_display = yen(r["balance"])
            balance_class = cls(r["balance"])
            balance_title = ""
        elif calculated_balance is not None:
            balance_display = yen(calculated_balance)
            balance_class = "calculated-balance"
            balance_title = ' title="累積計算（取引金額から算出）"'
        else:
            balance_display = "なし"
            balance_class = ""
            balance_title = ""
        balance_cell = (
            f'<td class="n {balance_class}"{balance_title}>{balance_display}</td>'
            if show_balance else ""
        )
        select_cell = (
            f'<td><input type="checkbox" name="ids" value="{r["id"]}" '
            f'form="bulk-category-form"></td>'
        )
        trs += (f'<tr id="transaction-{r["id"]}">{select_cell}<td><a href="{transaction_month_url(r)}">{h(r["date"])}</a></td><td>{h(r["account"])}</td><td>{h(r["description"])}</td>'
                f'<td class="narrow-only"><span {category_color_attrs(r["category"], "category-tag")} title="{h(category_label(r["category"] or ""))}">{h(r["category"] or "")}</span>'
                f'<button type="button" class="ops-toggle" aria-expanded="false" aria-label="カテゴリ変更・編集・削除・検索">✎</button></td>'
                f'<td class="n {cls(r["amount"])}">{yen(r["amount"])}</td>'
                f'{balance_cell}'
                f'<td>'
                f'<form class="inline transaction-category-form" method="post" action="/category">'
                f'<input type="hidden" name="id" value="{r["id"]}">'
                f'<input type="hidden" name="back" value="{back}">'
                f'<select name="category" {category_color_attrs(r["category"])} data-saved-category="{h(r["category"] or "")}">{co}</select>'
                f'</form><span class="category-save-status" role="status" aria-live="polite"></span> '
                f'<a href="/transaction/edit?id={r["id"]}">編集</a> '
                f'<form class="inline" method="post" action="/transaction/delete" '
                f'onsubmit="return confirm(\'{h(delete_confirmation)}\')">'
                f'<input type="hidden" name="id" value="{r["id"]}">'
                f'<input type="hidden" name="back" value="{back}">'
                f'<button type="submit">削除</button></form> '
                f'<a href="/search?{sq}">検索</a></td></tr>')
    # <script> 内に埋め込むので "<" はエスケープする
    category_hues_json = json.dumps(
        {name: category_hue(name) for name in CATS if category_hue(name) is not None},
        ensure_ascii=False,
    ).replace("<", "\\u003c")
    body = f"""<div class="card"><form class="filters" method="get">
{_period_controls(con, q, year, month, day)}{sel(g('account'), accts, 'account')}{sel(g('category'), None, 'category')}
<label><input type="checkbox" name="category_with_children" value="1"{" checked" if _truthy(g("category_with_children")) else ""}> サブカテゴリも含む</label>
<input name="q" placeholder="摘要を検索" value="{h(g('q'))}"><button>絞り込み</button> <a href="/transactions">クリア</a></form>
<form id="bulk-category-form" method="post" action="/transactions/bulk-category" class="filters">
<input type="hidden" name="back" value="{back}">
<label>選択した明細のカテゴリ <select name="category">{bulk_category_options}</select></label>
<button type="submit">選択した明細を一括変更</button>
</form>
<p>{count}件 / 合計 <b class="{cls(total)}">{yen(total)}</b> 円（500件ずつ表示）</p>
<p style="font-size:13px;color:#666">「検索」で同口座・同摘要の明細を全期間から開き、金額に応じて収支区分も選択します。給与・賞与などは検索画面で「毎月の日」に幅を付けてルール登録できます。</p>
<table class="rows tx{' with-balance' if show_balance else ''}"><thead><tr><th>選択</th><th>日付</th><th>口座</th><th>摘要</th><th class="narrow-only"></th><th class="n">金額</th>{balance_header}<th>カテゴリ</th></tr></thead><tbody id="transaction-rows">{trs}</tbody></table>
<div id="transaction-pagination">{pagination}</div>
<span id="transaction-scroll-status" role="status" aria-live="polite"></span></div>
<script>
const categoryHues = {category_hues_json};
document.addEventListener("change", async event => {{
  const select = event.target;
  if (!select.matches('.transaction-category-form select[name="category"]')) return;
  const form = select.closest("form");
  const cell = form.closest("td");
  const status = cell.querySelector(".category-save-status");
  const previous = select.dataset.savedCategory;
  const body = new URLSearchParams(new FormData(form));
  select.disabled = true;
  status.classList.remove("error");
  status.textContent = "保存中...";
  try {{
    const response = await fetch(form.action, {{
      method: "POST",
      headers: {{ "Accept": "application/json" }},
      body: body
    }});
    const result = response.headers.get("content-type")?.includes("application/json")
      ? await response.json() : {{}};
    if (!response.ok) throw new Error(result.error || "カテゴリを保存できませんでした");
    select.dataset.savedCategory = select.value;
    const tag = form.closest("tr").querySelector(".category-tag");
    tag.textContent = select.value;
    tag.title = select.selectedOptions[0]?.textContent.trim() || "";
    const hue = categoryHues[select.value];
    for (const element of [tag, select]) {{
      element.classList.toggle("cat-color", hue !== undefined);
      element.classList.toggle("uncategorized", hue === undefined);
      element.style.setProperty("--hue", hue ?? 0);
    }}
    status.textContent = "保存しました";
  }} catch (error) {{
    select.value = previous;
    status.textContent = "保存できませんでした: " +
      (error instanceof Error ? error.message : String(error));
    status.classList.add("error");
  }} finally {{
    select.disabled = false;
  }}
}});

// 狭い画面では、行の操作欄をボタンで開閉する（追加読み込みした行にも効く）
document.addEventListener("click", event => {{
  const button = event.target.closest(".ops-toggle");
  if (!button) return;
  const open = button.closest("tr").classList.toggle("open");
  button.setAttribute("aria-expanded", String(open));
}});

const transactionRows = document.getElementById("transaction-rows");
const transactionPagination = document.getElementById("transaction-pagination");
const transactionScrollStatus = document.getElementById("transaction-scroll-status");
let loadingTransactions = false;

async function loadNextTransactions() {{
  const nextLink = transactionPagination.querySelector('a[data-next-page="true"]');
  if (!nextLink || loadingTransactions) return;
  const nextUrl = new URL(nextLink.href);
  loadingTransactions = true;
  transactionScrollStatus.textContent = "次の500件を読み込んでいます...";
  try {{
    const response = await fetch(nextUrl, {{ headers: {{ "Accept": "text/html" }} }});
    if (!response.ok) throw new Error(`HTTP ${{response.status}}`);
    const html = await response.text();
    const doc = new DOMParser().parseFromString(html, "text/html");
    const newRows = doc.querySelectorAll("#transaction-rows tr");
    if (!newRows.length) throw new Error("次の明細がありません");
    newRows.forEach(row => transactionRows.appendChild(document.importNode(row, true)));
    const nextPagination = doc.getElementById("transaction-pagination");
    if (nextPagination) transactionPagination.innerHTML = nextPagination.innerHTML;
    window.history.replaceState({{}}, "", nextUrl.pathname + nextUrl.search);
    document.querySelectorAll('input[name="back"]').forEach(input => {{
      input.value = nextUrl.search.slice(1);
    }});
    transactionScrollStatus.textContent = "";
  }} catch (error) {{
    transactionScrollStatus.textContent = "次の明細を読み込めませんでした: " +
      (error instanceof Error ? error.message : String(error));
  }} finally {{
    loadingTransactions = false;
  }}
}}

window.addEventListener("scroll", () => {{
  if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 300) {{
    return loadNextTransactions();
  }}
}});
</script>"""
    return page("明細", body, msg, err)


_DUPLICATE_DESCRIPTION_DASHES = str.maketrans({
    "‐": "-",
    "‑": "-",
    "‒": "-",
    "–": "-",
    "—": "-",
    "―": "-",
    "−": "-",
})


def _duplicate_description_key(description):
    value = unicodedata.normalize("NFKC", description or "").casefold()
    value = value.translate(_DUPLICATE_DESCRIPTION_DASHES)
    if value.startswith("振込"):
        value = value[len("振込"):]
    return "".join(value.split())


def _duplicate_descriptions_match(left, right):
    a, b = _duplicate_description_key(left), _duplicate_description_key(right)
    if not a or not b:
        return False
    shorter, longer = sorted((a, b), key=len)
    return shorter == longer or (len(shorter) >= 6 and longer.startswith(shorter))


def _duplicate_group_key(rows):
    return json.dumps(
        sorted(row["uid"] for row in rows), ensure_ascii=False, separators=(",", ":")
    )


def _duplicate_candidate_groups():
    con = connect(CFG["db"])
    candidate_rows = con.execute(
        "SELECT t.* FROM transactions t "
        "JOIN ("
        " SELECT account,date,amount FROM transactions "
        " GROUP BY account,date,amount HAVING COUNT(*) > 1"
        ") d ON t.account=d.account AND t.date=d.date AND t.amount=d.amount "
        "ORDER BY t.date DESC,t.account,t.amount,t.balance,t.id"
    ).fetchall()
    ignored_group_keys = {
        row["group_key"] for row in con.execute(
            "SELECT group_key FROM ignored_duplicate_groups"
        )
    }
    con.close()

    buckets = {}
    for row in candidate_rows:
        key = (row["account"], row["date"], row["amount"])
        buckets.setdefault(key, []).append(dict(row))
    groups = []
    for transactions_in_bucket in buckets.values():
        parents = list(range(len(transactions_in_bucket)))

        def find(index):
            while parents[index] != index:
                parents[index] = parents[parents[index]]
                index = parents[index]
            return index

        for i, left in enumerate(transactions_in_bucket):
            for j in range(i + 1, len(transactions_in_bucket)):
                right = transactions_in_bucket[j]
                same_balance = (
                    left["balance"] is not None
                    and left["balance"] == right["balance"]
                )
                similar_description = _duplicate_descriptions_match(
                    left["description"], right["description"]
                )
                balance_missing = left["balance"] is None or right["balance"] is None
                if same_balance or (balance_missing and similar_description):
                    left_root, right_root = find(i), find(j)
                    if left_root != right_root:
                        parents[right_root] = left_root
        components = {}
        for i, row in enumerate(transactions_in_bucket):
            components.setdefault(find(i), []).append(row)
        for component in components.values():
            if len(component) < 2:
                continue
            group_key = _duplicate_group_key(component)
            if group_key in ignored_group_keys:
                continue
            balances = {row["balance"] for row in component}
            if len(balances) == 1 and None not in balances:
                match_type = "残高一致"
            elif balances == {None}:
                match_type = "残高なし・摘要類似（要確認）"
            else:
                match_type = "摘要類似・要確認"
            for row in component:
                row["duplicate_count"] = len(component)
                row["match_type"] = match_type
            groups.append({
                "id": len(groups),
                "key": group_key,
                "match_type": match_type,
                "rows": component,
            })
    return groups


def duplicates_page(msg="", err=False):
    groups = _duplicate_candidate_groups()
    candidate_count = sum(len(group["rows"]) for group in groups)
    trs = ""
    for group_number, group in enumerate(groups, 1):
        trs += (
            f'<tr><th colspan="9">候補グループ {group_number}：{len(group["rows"])}件 '
            f'（{group["match_type"]}）— チェックした明細を削除 '
            f'<button type="submit" formaction="/duplicates/ignore" name="group_key" '
            f'value="{h(group["key"])}">重複ではない</button></th></tr>'
        )
        for r in group["rows"]:
            balance_display = yen(r["balance"]) if r["balance"] is not None else "なし"
            trs += (
                f'<tr><td><input type="checkbox" class="duplicate-delete" name="delete" '
                f'data-group-id="{group["id"]}" data-balance-missing="{str(r["balance"] is None).lower()}" '
                f'value="{r["id"]}"></td>'
                f'<td>{h(r["account"])}</td><td>{r["date"]}</td>'
                f'<td class="n">{yen(r["amount"])}</td><td class="n">{balance_display}</td>'
                f'<td>{h(r["description"])}</td>'
                f'<td>{category_chip(r["category"], category_label(r["category"] or ""))}</td>'
                f'<td>{r["match_type"]}</td><td>{r["duplicate_count"]}件</td></tr>'
            )
    body = f"""<div class="card"><h3>重複候補</h3>
    <p>両方に残高がある場合は残高一致のみを候補にし、どちらかに残高がない場合は摘要類似を要確認候補にします。削除する明細を1件以上選択してください。チェックした明細だけを削除し、未チェックの明細はそのまま残します。自動チェックは残高なしを優先します。</p>
<p>{candidate_count}件 / {len(groups)}グループ</p>
<form id="delete-duplicate-candidates" method="post" action="/duplicates/delete-selected">
<p><button type="button" id="duplicate-auto-check-all">候補全部自動チェック（残高なし優先・各グループ1件残す）</button>
<button type="button" id="duplicate-clear-check-all">候補全部チェック解除</button></p>
<div class="wide" style="overflow-x:auto"><table><tr><th>選択（削除）</th><th>口座</th><th>日付</th><th class="n">金額</th><th class="n">残高</th><th>摘要</th><th>カテゴリ</th><th>一致条件</th><th>一致数</th></tr>
{trs or '<tr><td colspan="9">重複候補はありません</td></tr>'}</table></div>
<p><button type="submit">チェックした明細を削除</button>
<span id="duplicate-delete-message" role="status" aria-live="polite"></span></p>
</form></div>
<script>
const duplicateDeleteChecks = document.querySelectorAll(".duplicate-delete");
const duplicateGroupChecks = groupId =>
  [...duplicateDeleteChecks].filter(check => check.dataset.groupId === groupId);
document.getElementById("duplicate-auto-check-all").addEventListener("click", () => {{
  const groups = new Set([...duplicateDeleteChecks].map(check => check.dataset.groupId));
  groups.forEach(groupId => {{
    const groupChecks = duplicateGroupChecks(groupId);
    const keeper = groupChecks.find(check => check.dataset.balanceMissing === "false")
      || groupChecks[0];
    groupChecks.forEach(check => {{
      check.checked = check !== keeper;
    }});
  }});
}});
document.getElementById("duplicate-clear-check-all").addEventListener("click", () => {{
  duplicateDeleteChecks.forEach(check => {{
    check.checked = false;
  }});
}});
document.getElementById("delete-duplicate-candidates").addEventListener("submit", event => {{
  if (event.submitter && event.submitter.name === "group_key") {{
    return;
  }}
  const message = document.getElementById("duplicate-delete-message");
  const groups = new Set([...duplicateDeleteChecks].map(check => check.dataset.groupId));
  const selectedChecks = [...duplicateDeleteChecks].filter(check => check.checked);
  const hasFullyCheckedGroup = [...groups].some(groupId =>
    duplicateGroupChecks(groupId).every(check => check.checked)
  );
  if (selectedChecks.length === 0) {{
    event.preventDefault();
    message.textContent = "削除する明細を1件以上選択してください。";
  }} else if (hasFullyCheckedGroup) {{
    event.preventDefault();
    message.textContent = "各候補グループで、残す明細を1件以上未チェックにしてください。";
  }} else if (!confirm(`${{selectedChecks.length}}件を削除します。チェックしていない明細は残します。元に戻せません。よろしいですか？`)) {{
    event.preventDefault();
  }}
}});
</script>"""
    return page("重複候補", body, msg, err)


def transaction_edit_page(tx_id, msg="", err=False):
    con = connect(CFG["db"])
    row = con.execute("SELECT * FROM transactions WHERE id=?", (tx_id,)).fetchone()
    con.close()
    if row is None:
        return page("取引編集", "", "取引が見つかりません", True)

    orphans = [row["category"]] if row["category"] and row["category"] not in CATS else []
    options = category_select_options(
        row["category"] or "",
        include_empty=True,
        empty_label="",
        empty_value="",
        orphans=orphans,
    )
    balance_display = f"{yen(row['balance'])} 円" if row["balance"] is not None else "なし"
    body = f"""<div class="card"><h3>取引を編集</h3>
<p><b>詳細（読み取り専用）</b></p>
<p>残高: {balance_display}</p>
<p>UID: <code>{h(row['uid'])}</code></p>
<p>取込ファイル: {h(row['source'] or 'なし')}</p>
<p>取込日時: {h(row['imported_at'] or 'なし')}</p>
<form method="post" action="/transaction/edit">
<input type="hidden" name="id" value="{row['id']}">
<p><label>日付 <input type="date" name="date" value="{h(row['date'])}" required></label></p>
<p><label>口座 <input name="account" value="{h(row['account'])}" required></label></p>
<p><label>摘要 <input name="description" value="{h(row['description'])}"></label></p>
<p><label>金額 <input type="number" name="amount" value="{row['amount']}" required> 円</label></p>
<p><label>カテゴリ <select name="category">{options}</select></label></p>
<p><button>保存</button> <a href="/transactions">キャンセル</a></p></form></div>"""
    return page("取引編集", body, msg, err)


def do_edit_transaction(fields):
    try:
        tx_id = int(fields.get("id", ""))
        tx_date = date.fromisoformat(fields.get("date", ""))
        amount = int(fields.get("amount", ""))
    except (TypeError, ValueError):
        return page("取引編集", "", "日付・金額・取引IDを正しく入力してください", True)
    account = fields.get("account", "").strip()
    if not account:
        return transaction_edit_page(tx_id, "口座を入力してください", True)

    con = connect(CFG["db"])
    cur = con.execute(
        "UPDATE transactions SET date=?,account=?,description=?,amount=?,category=? WHERE id=?",
        (tx_date.isoformat(), account, fields.get("description", "").strip(),
         amount, fields.get("category", ""), tx_id),
    )
    updated = cur.rowcount > 0
    con.commit()
    con.close()
    if not updated:
        return page("取引編集", "", "取引が見つかりません", True)
    return transaction_edit_page(tx_id, "保存しました")


def manual_transaction_page(fields=None, msg="", err=False):
    fields = fields or {}

    def value(name, default=""):
        return _one_field(fields, name) if name in fields else default

    con = connect(CFG["db"])
    try:
        accounts = [r[0] for r in con.execute(
            "SELECT DISTINCT account FROM transactions ORDER BY 1"
        ).fetchall()]
        orphans = [r[0] for r in con.execute(
            "SELECT DISTINCT category FROM transactions"
        ).fetchall() if r[0] and r[0] not in CATS]
    finally:
        con.close()
    options = category_select_options(
        value("category"),
        include_empty=True,
        empty_label="自動分類（ルール・未分類）",
        orphans=orphans,
    )
    account_options = "".join(f'<option value="{h(a)}"></option>' for a in accounts)
    body = f"""<div class="card"><h3>明細を手動登録</h3>
<form method="post" action="/transaction/new">
<p><label>日付 <input type="date" name="date" value="{h(value('date', date.today().isoformat()))}" required></label></p>
<p><label>口座 <input name="account" value="{h(value('account'))}" list="manual-account-options" required></label>
<datalist id="manual-account-options">{account_options}</datalist></p>
<p><label>摘要 <input name="description" value="{h(value('description'))}"></label></p>
<p><label>金額（入金=+ / 出金=-） <input type="number" name="amount" value="{h(value('amount'))}" required> 円</label></p>
<p><label>取引後残高（任意） <input type="number" name="balance" value="{h(value('balance'))}"> 円</label></p>
<p><label>カテゴリ <select name="category">{options}</select></label></p>
<p><button>登録</button> <a href="/transactions">キャンセル</a></p>
</form>
<p style="color:#666;font-size:13px">カテゴリを「自動分類（ルール・未分類）」にすると、金額の符号と既存の分類ルールを適用します。同じ内容の明細は重複登録されません。</p></div>"""
    return page("明細を手動登録", body, msg, err)


def do_manual_transaction(fields):
    tx_date_text = _one_field(fields, "date")
    account = _one_field(fields, "account").strip()
    amount_text = _one_field(fields, "amount").replace(",", "")
    balance_text = _one_field(fields, "balance").replace(",", "")
    try:
        tx_date = date.fromisoformat(tx_date_text)
        amount = int(amount_text)
        balance = int(balance_text) if balance_text else None
    except (TypeError, ValueError):
        return manual_transaction_page(fields, "日付・金額・残高を正しく入力してください", True)
    if not account:
        return manual_transaction_page(fields, "口座を入力してください", True)

    description = _one_field(fields, "description").strip()
    category = _one_field(fields, "category").strip()
    if category:
        categorize = lambda *_: category
    else:
        categorize = make_categorizer(load_rules(CFG["rules"]))
    tx = Tx(tx_date, description, amount, balance)
    con = connect(CFG["db"])
    try:
        added, _ = insert_many(con, account, [tx], categorize, "手動登録")
    finally:
        con.close()
    if not added:
        return manual_transaction_page(
            fields, "同じ明細はすでに登録されているため、登録しませんでした", True
        )
    if category:
        remember_category(category)
    return transactions({"day": [tx_date.isoformat()]}, "明細を登録しました")


def import_form(msg="", err=False):
    ps = load_profiles(CFG["profiles"])
    opts = "".join(f'<option value="{h(k)}">{h(k)}（{h(p.account)} / {p.type.upper()}）</option>' for k, p in ps.items())
    body = f"""<div class="card"><h3>明細の取り込み</h3>
<form method="post" action="/import" enctype="multipart/form-data">
<p><label>銀行/カード設定: <select name="bank">{opts}</select></label></p>
<p><input type="file" name="files" multiple accept=".csv,.pdf,.txt" required></p>
<p><button>取り込む</button></p></form>
<p style="color:#666;font-size:13px">設定は <code>{h(CFG["profiles"])}/*.toml</code> を追加すると選択肢に増えます。同じ明細は重複登録されません。</p></div>"""
    return page("取り込み", body, msg, err)


def parse_multipart(headers, body: bytes):
    raw = b"Content-Type: " + headers["Content-Type"].encode() + b"\r\n\r\n" + body
    msg = message_from_bytes(raw, policy=HTTP)
    fields, files = {}, []
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        fn = part.get_filename()
        data = part.get_payload(decode=True) or b""
        if fn: files.append((fn, data))
        else: fields[name] = data.decode("utf-8")
    return fields, files


def do_import(fields, files):
    from .parse import parse_snapshots_file
    from .db import save_balance_snapshots
    ps = load_profiles(CFG["profiles"])
    p = ps.get(fields.get("bank", ""))
    if not p: return import_form("設定が見つかりません", True)
    con = connect(CFG["db"])
    lines = []
    if p.type == "balance":
        for fn, data in files:
            if not data: continue
            with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as t:
                t.write(data); path = t.name
            try:
                snapshots = parse_snapshots_file(path, p)
                save_balance_snapshots(con, snapshots)
                lines.append(f"{fn}: 残高{len(snapshots)}件を登録")
            except Exception as e:
                lines.append(f"{fn}: 失敗 - {type(e).__name__}: {e}")
            finally:
                os.unlink(path)
    else:
        cat = make_categorizer(load_rules(CFG["rules"]))
        for fn, data in files:
            if not data: continue
            suffix = os.path.splitext(fn)[1] or (".pdf" if p.type == "pdf" else ".csv")
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as t:
                t.write(data); path = t.name
            try:
                txs = parse_file(path, p)
                a, s = insert_many(con, p.account, txs, cat, fn)
                lines.append(f"{fn}: 読込{len(txs)}件 / 追加{a}件 / 重複スキップ{s}件")
            except Exception as e:
                lines.append(f"{fn}: 失敗 - {type(e).__name__}: {e}")
            finally:
                os.unlink(path)
    con.close()
    return import_form("\n".join(lines), any("失敗" in l for l in lines))




def large_page(q):
    """大型収入・大型支出の集計（通常のダッシュボード収支からは除外）。"""
    con = connect(CFG["db"])
    li = tuple(_CATS["large_income_all"])
    le = tuple(_CATS["large_expense_all"])
    months = [r["m"] for r in con.execute(
        "SELECT DISTINCT substr(date,1,7) m FROM transactions ORDER BY m"
    )]
    years = sorted({m[:4] for m in months})
    selected_year = q.get("year", [""])[0]
    if selected_year and selected_year not in years:
        selected_year = years[-1] if years else ""
    selected_month = q.get("month", [""])[0] if selected_year else ""
    if selected_month:
        try:
            month_date = date.fromisoformat(selected_month + "-01")
            if (not selected_month.startswith(selected_year + "-")
                    or month_date.strftime("%Y-%m") != selected_month):
                selected_month = ""
        except (TypeError, ValueError):
            selected_month = ""
    if q.get("period", [""])[0] == "all":
        selected_year = selected_month = ""

    if selected_month:
        where, args, scope, filt = "substr(date,1,7)=?", (selected_month,), selected_month, f"month={selected_month}"
        date_len = 10
        table_label = "日"
    elif selected_year:
        where, args, scope, filt = "substr(date,1,4)=?", (selected_year,), f"{selected_year}年", f"year={selected_year}"
        date_len = 7
        table_label = "月"
    else:
        where, args, scope, filt = "1=1", (), "全期間", ""
        date_len = 4
        table_label = "年"

    def sum_kind(cats):
        if not cats:
            return []
        placeholders = ",".join("?" * len(cats))
        sql = (
            f"SELECT substr(date,1,{date_len}) m, category, SUM(amount) s "
            f"FROM transactions WHERE category IN ({placeholders})"
        )
        a = list(cats)
        if where != "1=1":
            sql += " AND " + where
            a.extend(args)
        sql += " GROUP BY m, category ORDER BY m"
        return con.execute(sql, a).fetchall()

    income_rows = sum_kind(li)
    expense_rows = sum_kind(le)

    def by_period(rows):
        totals = {}
        for r in rows:
            totals[r["m"]] = totals.get(r["m"], 0) + r["s"]
        return totals

    inc_by = by_period(income_rows)
    exp_by = by_period(expense_rows)
    periods = sorted(set(inc_by) | set(exp_by))
    if selected_year and not selected_month:
        periods = [f"{selected_year}-{n:02d}" for n in range(1, 13)]
    trs = ""
    for m in periods:
        inc = inc_by.get(m, 0)
        exp = exp_by.get(m, 0)
        if table_label == "年":
            link_q = f"year={m}"
        elif table_label == "月":
            link_q = f"month={m}"
        elif table_label == "日":
            link_q = f"day={m}"
        else:
            link_q = filt
        trs += (
            f'<tr><td>{h(m)}</td>'
            f'<td class="n {cls(inc)}">{yen(inc)}</td>'
            f'<td class="n {cls(exp)}">{yen(exp)}</td>'
            f'<td class="n {cls(inc+exp)}">{yen(inc+exp)}</td>'
            f'<td><a href="/transactions?{h(link_q + "&category=" + LARGE_CATEGORY)}">明細</a></td></tr>'
        )
    total_inc = sum(inc_by.values())
    total_exp = sum(exp_by.values())

    def cat_table(rows, title):
        rolled = {}
        for r in rows:
            cat = r["category"] or "未分類"
            root = root_category(cat)
            rolled[root] = rolled.get(root, 0) + r["s"]
        items = sorted(rolled.items(), key=lambda x: abs(x[1]), reverse=True)
        body_rows = "".join(
            f'<tr><td><a href="/transactions?{h(filt + ("&" if filt else "") + urlencode(transactions_category_query(name)))}">'
            f'{category_chip(name, category_label(name))}</a></td>'
            f'<td class="n {cls(val)}">{yen(val)}</td></tr>'
            for name, val in items
        ) or '<tr><td colspan=2>該当なし</td></tr>'
        return (
            f'<div class="card"><h3>{h(title)}（{h(scope)}）</h3>'
            f'<table><tr><th>カテゴリ</th><th class="n">合計</th></tr>{body_rows}</table></div>'
        )

    year_opts = f'<option value=""{" selected" if not selected_year else ""}>全期間</option>' + "".join(
        f'<option value="{year}"{" selected" if year == selected_year else ""}>{year}年</option>'
        for year in reversed(years)
    )
    month_opts = '<option value="">（年の集計）</option>'
    if selected_year:
        month_opts += "".join(
            f'<option value="{selected_year}-{n:02d}"'
            f'{" selected" if selected_month == f"{selected_year}-{n:02d}" else ""}>'
            f'{n}月</option>'
            for n in range(1, 13)
        )
    note = (
        "ボーナス以外の大口入金や住宅購入など、通常の収支から外したい取引向けです。"
        "カテゴリは <a href=\"/categories\">カテゴリ</a> で「大型収入」「大型支出」に分類してください。"
    )
    filters = (
        f'<div class="card"><h3>大型収支</h3>'
        f'<p style="font-size:13px;color:#666">{note}</p>'
        f'<form class="filters" method="get" action="/large">'
        f'<label>年 <select name="year" onchange="this.form.submit()">{year_opts}</select></label>'
        f'<label>月 <select name="month" onchange="this.form.submit()">{month_opts}</select></label>'
        f'<a href="/large?period=all">全期間</a>'
        f'</form></div>'
    )
    summary = (
        f'<div class="card"><h3>期間合計（{h(scope)}）</h3>'
        f'<table><tr><th>区分</th><th class="n">金額</th></tr>'
        f'<tr><td>大型収入</td><td class="n {cls(total_inc)}">{yen(total_inc)}</td></tr>'
        f'<tr><td>大型支出</td><td class="n {cls(total_exp)}">{yen(total_exp)}</td></tr>'
        f'<tr><td>差引</td><td class="n {cls(total_inc + total_exp)}">{yen(total_inc + total_exp)}</td></tr>'
        f'</table></div>'
    )
    period_table = (
        f'<div class="card"><h3>{h(table_label)}別</h3>'
        f'<table><tr><th>{h(table_label)}</th><th class="n">大型収入</th><th class="n">大型支出</th>'
        f'<th class="n">差引</th><th>明細</th></tr>'
        f'{trs or "<tr><td colspan=5>該当なし</td></tr>"}'
        f'</table></div>'
    )
    con.close()
    body = filters + summary + period_table
    body += cat_table(income_rows, "大型収入の内訳")
    body += cat_table(expense_rows, "大型支出の内訳")
    return page("大型収支", body)


def categories_page(msg="", err=False):
    """カテゴリとサブカテゴリを編集する。"""
    c = reload_categories()
    roots_by_kind = {
        "expense": c["expense"],
        "income": c["income"],
        "neutral": c["neutral_roots"],
        "large_income": c["large_income"],
        "large_expense": c["large_expense"],
    }

    def row(name, kind, parent="", depth=0):
        kind_names = {
            "expense": "支出", "income": "収入", "neutral": "振替",
            "large_income": "大型収入", "large_expense": "大型支出",
        }
        # 自分自身と配下へは移動できない（循環するため）
        blocked = {name, *descendants(children_map(), name)}
        parents = [
            item for root in roots_by_kind[kind] for item, _ in category_tree(root)
            if item not in blocked
        ]
        move_options = (
            f'<option value=""{" selected" if not parent else ""}>カテゴリに昇格</option>'
            + "".join(
                f'<option value="{h(item)}"{" selected" if item == parent else ""}>'
                f'{h(category_label(item))} のサブカテゴリ</option>' for item in parents
            )
        )
        delete = (
            f'<form class="inline" method="post" action="/categories">'
            f'<input type="hidden" name="action" value="delete">'
            f'<input type="hidden" name="name" value="{h(name)}">'
            f'<button type="submit" onclick="return confirm(\'削除しますか？\')">削除</button>'
            f'</form>'
        )
        rename = (
            f'<form class="inline filters" method="post" action="/categories">'
            f'<input type="hidden" name="action" value="rename">'
            f'<input type="hidden" name="name" value="{h(name)}">'
            f'<input name="new_name" value="{h(name)}" required maxlength="40">'
            f'<button type="submit">名前変更</button></form>'
        )
        change_kind = (
            f'<form class="inline filters" method="post" action="/categories">'
            f'<input type="hidden" name="action" value="change_kind">'
            f'<input type="hidden" name="name" value="{h(name)}">'
            f'<select name="new_kind">'
            + "".join(
                f'<option value="{option}"{" selected" if option == kind else ""}>'
                f'{kind_names[option]}</option>' for option in kind_names
            )
            + f'</select><button type="submit">分類変更</button></form>'
        )
        move = (
            f'<form class="inline filters" method="post" action="/categories">'
            f'<input type="hidden" name="action" value="move">'
            f'<input type="hidden" name="name" value="{h(name)}">'
            f'<select name="parent">{move_options}</select>'
            f'<button type="submit">移動</button></form>'
        )
        display = "　" * max(depth - 1, 0) + (f"└ {name}" if depth else name)
        return f'<tr><td>{h(display)}</td><td>{rename} {change_kind} {move} {delete}</td></tr>'

    def section(title, kind, items, note=""):
        rows = ""
        for root in items:
            for name, depth in category_tree(root):
                rows += row(name, kind, c["parent_of"].get(name, ""), depth)
        return (
            f'<div class="card"><h3>{h(title)}</h3>'
            f'{f"<p style=\"font-size:13px;color:#666\">{h(note)}</p>" if note else ""}'
            f'<table class="rows categories"><tr><th>カテゴリ / サブカテゴリ</th><th>操作</th></tr>'
            f'{rows or "<tr><td colspan=2>なし</td></tr>"}</table></div>'
        )

    parent_options = '<option value="">親なし（新しいカテゴリ）</option>'
    for kind, title in (
        ("expense", "支出"), ("income", "収入"), ("neutral", "振替"),
        ("large_income", "大型収入"), ("large_expense", "大型支出"),
    ):
        parent_options += f'<optgroup label="{title}">' + "".join(
            f'<option value="{h(name)}">{"　" * depth}{h(name)}</option>'
            for root in roots_by_kind[kind] for name, depth in category_tree(root)
        ) + "</optgroup>"
    add_form = """<div class="card"><h3>カテゴリを追加</h3>
<form method="post" action="/categories" class="filters">
<input type="hidden" name="action" value="add">
<input name="name" placeholder="カテゴリ名" required maxlength="40">
<select name="kind">
<option value="expense">支出</option>
<option value="income">収入</option>
<option value="neutral">振替（収支に含めない）</option>
<option value="large_income">大型収入（通常収支に含めない）</option>
<option value="large_expense">大型支出（通常収支に含めない）</option>
</select>
<select name="parent">""" + parent_options + """</select>
<button type="submit">追加</button>
</form></div>"""
    body = add_form
    body += section("支出", "expense", c["expense"])
    body += section("収入", "income", c["income"])
    body += section("振替（収入・支出に含めない）", "neutral", roots_by_kind["neutral"],
                    "口座間の移動など。ダッシュボードの収入・支出・差引から除外されます。")
    body += section("大型収入（通常の収入に含めない）", "large_income", roots_by_kind["large_income"],
                    "ボーナス以外の大口入金など。ダッシュボードの収入から除外し、「大型収支」ページで確認します。")
    body += section("大型支出（通常の支出に含めない）", "large_expense", roots_by_kind["large_expense"],
                    "住宅購入など大口出金。ダッシュボードの支出から除外し、「大型収支」ページで確認します。")
    body += '<p style="font-size:13px;color:#666">サブカテゴリは何段でも作れ、上位カテゴリの集計に含まれます。移動時は既存取引も新しい親へ分類し直します。分類変更では配下のサブカテゴリも一緒に変更し、サブカテゴリ単体の変更時は親から独立させます。変更は categories.toml に保存されます。</p>'
    return page("カテゴリ", body, msg, err)


def do_categories(fields):
    """カテゴリの追加・削除・階層移動。fields は parse_qs の結果。"""
    global LAST_CATEGORY
    def one(key):
        v = fields.get(key, [""])
        return (v[0] if isinstance(v, list) else v or "").strip()
    action, kind, name, parent = one("action"), one("kind"), one("name"), one("parent")

    c = reload_categories()
    expense, income = list(c["expense"]), list(c["income"])
    neutral = list(c["neutral_roots"])
    large_income = list(c["large_income"])
    large_expense = list(c["large_expense"])
    roots = {
        "expense": expense, "income": income, "neutral": neutral,
        "large_income": large_income, "large_expense": large_expense,
    }
    subcategories = {
        group: {root: list(children) for root, children in parents.items()}
        for group, parents in c["subcategories"].items()
    }

    def _save_cats():
        save_categories(
            CFG["categories"], expense, income, neutral, subcategories,
            large_income=large_income, large_expense=large_expense,
        )

    if action == "add":
        if not name:
            return categories_page("名前を入力してください", True)
        if name in c["all"]:
            return categories_page("同じ名前のカテゴリがすでにあります", True)
        if parent:
            kind = c["kind_of"].get(parent, "")
            if kind not in roots:
                return categories_page("親カテゴリを選び直してください", True)
        elif kind not in roots:
            return categories_page("種別が不正です", True)
        if parent:
            subcategories[kind].setdefault(parent, []).append(name)
        else:
            roots[kind].append(name)
        _save_cats()
        reload_categories()
        return categories_page(
            f"{'サブカテゴリ' if parent else 'カテゴリ'}を追加しました: {name}"
        )
    if action == "rename":
        new_name = one("new_name")
        kind = c["kind_of"].get(name, "")
        if kind not in roots:
            return categories_page("カテゴリが見つかりませんでした", True)
        if not new_name:
            return categories_page("変更後の名前を入力してください", True)
        if new_name == name:
            return categories_page("名前に変更はありません", True)
        if new_name in c["all"]:
            return categories_page("同じ名前のカテゴリがすでにあります", True)

        old_parent = c["parent_of"].get(name, "")
        siblings = subcategories[kind][old_parent] if old_parent else roots[kind]
        siblings[siblings.index(name)] = new_name
        if name in subcategories[kind]:
            subcategories[kind] = {
                new_name if key == name else key: children
                for key, children in subcategories[kind].items()
            }

        con = connect(CFG["db"])
        cur = con.execute(
            "UPDATE transactions SET category=? WHERE category=?",
            (new_name, name),
        )
        transaction_count = cur.rowcount
        con.commit()
        con.close()

        rules = load_rules(CFG["rules"])
        updated_rules = [replace(rule, category=new_name) if rule.category == name else rule
                         for rule in rules]
        rule_count = sum(rule.category == name for rule in rules)
        if rule_count:
            save_rules(CFG["rules"], updated_rules)
        _save_cats()
        reload_categories()
        if LAST_CATEGORY == name:
            LAST_CATEGORY = new_name
        return categories_page(
            f"名前を変更しました: {name} → {new_name} "
            f"(取引{transaction_count}件・ルール{rule_count}件を更新)"
        )
    if action == "change_kind":
        old_kind = c["kind_of"].get(name, "")
        new_kind = one("new_kind")
        if old_kind not in roots or new_kind not in roots:
            return categories_page("分類またはカテゴリが不正です", True)
        if new_kind == old_kind:
            return categories_page("分類に変更はありません", True)

        old_parent = c["parent_of"].get(name, "")
        if old_parent:
            subcategories[old_kind][old_parent].remove(name)
            if not subcategories[old_kind][old_parent]:
                del subcategories[old_kind][old_parent]
        else:
            roots[old_kind].remove(name)
        # 配下の階層もそのまま新しい分類へ移す
        for key in [name, *descendants(children_map(), name)]:
            children = subcategories[old_kind].pop(key, None)
            if children:
                subcategories[new_kind][key] = children
        roots[new_kind].append(name)
        _save_cats()
        reload_categories()
        kind_names = {
            "expense": "支出", "income": "収入", "neutral": "振替",
            "large_income": "大型収入", "large_expense": "大型支出",
        }
        note = "（サブカテゴリから独立）" if old_parent else ""
        return categories_page(
            f"{name} を {kind_names[new_kind]}に変更しました{note}"
        )
    if action == "move":
        kind = c["kind_of"].get(name, "")
        if kind not in roots:
            return categories_page("カテゴリが見つかりませんでした", True)
        old_parent = c["parent_of"].get(name, "")
        if parent:
            if (c["kind_of"].get(parent) != kind or parent == name
                    or parent in descendants(children_map(), name)):
                return categories_page("移動先の親カテゴリが不正です", True)
            if parent == old_parent:
                return categories_page("すでにそのカテゴリに属しています", True)

        if old_parent:
            subcategories[kind][old_parent].remove(name)
            if not subcategories[kind][old_parent]:
                del subcategories[kind][old_parent]
        else:
            roots[kind].remove(name)

        if parent:
            subcategories[kind].setdefault(parent, []).append(name)
            con = connect(CFG["db"])
            con.execute(
                "UPDATE transactions SET category=? WHERE category=?",
                (parent, name),
            )
            con.commit()
            con.close()
        else:
            roots[kind].append(name)

        _save_cats()
        reload_categories()
        return categories_page(
            f"{name} を {parent + ' のサブカテゴリ' if parent else 'カテゴリ'}に移動しました"
        )
    if action == "delete":
        if not name:
            return categories_page("削除対象がありません", True)
        kind = c["kind_of"].get(name, "")
        if kind not in roots:
            return categories_page("見つかりませんでした", True)
        parent = c["parent_of"].get(name, "")
        if subcategories[kind].get(name):
            return categories_page("先にサブカテゴリを削除または移動してください", True)
        if parent:
            subcategories[kind][parent].remove(name)
            if not subcategories[kind][parent]:
                del subcategories[kind][parent]
        else:
            roots[kind].remove(name)
        _save_cats()
        reload_categories()
        return categories_page(f"削除しました: {name}")
    return categories_page("不明な操作です", True)


def _search_filters(q):
    """検索条件。q は parse_qs 形式または str 値。"""
    def g(k):
        v = q.get(k, "")
        if isinstance(v, list):
            v = v[0] if v else ""
        return (v or "").strip()
    date_from, date_to = g("date_from"), g("date_to")
    account, desc, direction = g("account"), g("q"), g("direction")
    day_from, day_to = g("day_from"), g("day_to")
    filter_category = g("filter_category")
    amount_min_s, amount_max_s = g("amount_min"), g("amount_max")
    q_exact = g("q_exact") in ("1", "true", "on", "yes")
    # 「口座をすべてで検索」は account を無視
    if g("all_accounts") in ("1", "true", "on", "yes"):
        account = ""
    sql, args = "SELECT * FROM transactions WHERE 1=1", []
    if date_from:
        sql += " AND date>=?"; args.append(date_from)
    if date_to:
        sql += " AND date<=?"; args.append(date_to)
    if account:
        sql += " AND account=?"; args.append(account)
    if desc:
        if q_exact:
            sql += " AND description=?"
            args.append(desc)
        else:
            sql += " AND description LIKE ?"
            args.append(f"%{desc}%")
    if direction == "income":
        sql += " AND amount>0"
    elif direction == "expense":
        sql += " AND amount<0"
    with_children = _truthy(g("filter_with_children"))
    sql, args = apply_category_filter(sql, args, filter_category, with_children)
    d0 = d1 = None
    try:
        if day_from:
            d0 = int(day_from)
        if day_to:
            d1 = int(day_to)
    except ValueError:
        d0 = d1 = None
    if d0 is not None and d1 is None:
        d1 = d0
    if d1 is not None and d0 is None:
        d0 = d1
    if d0 is not None and d1 is not None:
        if d0 > d1:
            d0, d1 = d1, d0
        sql += " AND CAST(substr(date,9,2) AS INTEGER) BETWEEN ? AND ?"
        args.extend([d0, d1])
        day_from, day_to = str(d0), str(d1)
    amount_min = amount_max = None
    try:
        if amount_min_s:
            amount_min = int(amount_min_s.replace(",", ""))
            if amount_min < 0:
                amount_min = None
                amount_min_s = ""
        if amount_max_s:
            amount_max = int(amount_max_s.replace(",", ""))
            if amount_max < 0:
                amount_max = None
                amount_max_s = ""
    except ValueError:
        amount_min = amount_max = None
        amount_min_s = amount_max_s = ""
    if amount_min is not None and amount_max is not None and amount_min > amount_max:
        amount_min, amount_max = amount_max, amount_min
        amount_min_s, amount_max_s = str(amount_min), str(amount_max)
    if amount_min is not None:
        sql += " AND ABS(amount)>=?"; args.append(amount_min)
        amount_min_s = str(amount_min)
    if amount_max is not None:
        sql += " AND ABS(amount)<=?"; args.append(amount_max)
        amount_max_s = str(amount_max)
    return sql, args, {
        "date_from": date_from, "date_to": date_to,
        "account": account, "q": desc,
        "day_from": day_from, "day_to": day_to,
        "direction": direction,
        "filter_category": filter_category,
        "filter_with_children": "1" if with_children else "",
        "amount_min": amount_min_s, "amount_max": amount_max_s,
        "q_exact": "1" if q_exact else "",
    }


def search_page(q, msg="", err=False):
    """日付・口座・摘要・カテゴリ・毎月の日で検索。一括適用とルール登録。"""
    def _gq(k):
        v = q.get(k, "")
        if isinstance(v, list):
            v = v[0] if v else ""
        return (v or "").strip()

    edit_index = _gq("edit")
    edit_rule_category = ""
    edit_rule_direction = ""
    edit_rule_exact = False
    if edit_index:
        try:
            idx = int(edit_index)
        except ValueError:
            idx = -1
        edit_rules = load_rules(CFG["rules"])
        if 0 <= idx < len(edit_rules):
            edit_rule_category = edit_rules[idx].category
            edit_rule_direction = edit_rules[idx].direction
            edit_rule_exact = bool(edit_rules[idx].keyword_exact)
    if "direction" not in q and edit_rule_direction:
        q = dict(q)
        q["direction"] = edit_rule_direction
    if edit_rule_exact and "q_exact" not in q:
        q = dict(q)
        q["q_exact"] = "1"

    con = connect(CFG["db"])
    sql, args, filt = _search_filters(q)
    has_filter = any(filt.values())
    rows = []
    if has_filter:
        rows = con.execute(sql + " ORDER BY date DESC, id DESC LIMIT 500", args).fetchall()
    accts = [r[0] for r in con.execute("SELECT DISTINCT account FROM transactions ORDER BY 1")]
    orphans = sorted(
        r[0] for r in con.execute("SELECT DISTINCT category FROM transactions")
        if r[0] and r[0] not in CATS
    )
    con.close()

    # 保持中のカテゴリ（クエリ）> 編集元カテゴリ > 直近選択
    # クエリ（明細リンク・再検索の hidden）> ルール編集 > 直近適用
    # 閲覧だけでは remember しない（適用・ルール登録時のみ覚える）
    selected_cat = _gq("category") or edit_rule_category or LAST_CATEGORY
    selected_direction = filt["direction"]
    edit_query = f'<input type="hidden" name="edit" value="{h(edit_index)}">' if edit_index else ""
    # 再検索（GET）でも適用先カテゴリを落とさない
    edit_category_query = (
        f'<input type="hidden" name="category" value="{h(selected_cat)}">'
        if selected_cat else ""
    )
    acct_opts = '<option value="">口座: すべて</option>' + "".join(
        f'<option value="{h(a)}"{" selected" if a == filt["account"] else ""}>{h(a)}</option>' for a in accts
    )
    direction_options = (
        f'<option value=""{" selected" if not selected_direction else ""}>収支区分: すべて</option>'
        f'<option value="income"{" selected" if selected_direction == "income" else ""}>収入</option>'
        f'<option value="expense"{" selected" if selected_direction == "expense" else ""}>支出</option>'
    )
    # 検索条件の hidden（適用先カテゴリ name=category は別。filter_category は検索条件）
    hidden = "".join(f'<input type="hidden" name="{k}" value="{h(v)}">' for k, v in filt.items() if v)
    filter_cat = filt.get("filter_category", "")
    filter_empty_sel = " selected" if filter_cat == EMPTY_CATEGORY else ""
    filter_cat_opts = (
        '<option value="">カテゴリ: すべて</option>'
        f'<option value="{h(EMPTY_CATEGORY)}"{filter_empty_sel}>空</option>'
        + category_select_options(
            filter_cat if filter_cat != EMPTY_CATEGORY else "",
            orphans=orphans,
        )
    )
    form = f"""<div class="card"><h3>検索</h3>
<form class="filters" method="get" action="/search">
<label>開始日 <input type="date" name="date_from" value="{h(filt["date_from"])}"></label>
<label>終了日 <input type="date" name="date_to" value="{h(filt["date_to"])}"></label>
<select name="account">{acct_opts}</select>
<button type="submit" name="all_accounts" value="1" title="口座条件を外して再検索">口座をすべてで検索</button>
<input name="q" placeholder="摘要" value="{h(filt["q"])}" size="20">
<label><input type="checkbox" name="q_exact" value="1"{" checked" if filt.get("q_exact") else ""}> 摘要を完全一致</label>
<label>収支区分 <select name="direction">{direction_options}</select></label>
<select name="filter_category">{filter_cat_opts}</select>
<label><input type="checkbox" name="filter_with_children" value="1"{" checked" if filt.get("filter_with_children") else ""}> サブカテゴリも含む</label>
{edit_query}{edit_category_query}
<label>毎月の日
<input type="number" name="day_from" min="1" max="31" value="{h(filt["day_from"])}" style="width:3.5em" title="開始（空=条件なし）">
〜
<input type="number" name="day_to" min="1" max="31" value="{h(filt["day_to"])}" style="width:3.5em" title="終了（空=開始と同じ）">
</label>
<label>金額（絶対値・円）
<input type="number" name="amount_min" min="0" step="1" value="{h(filt.get("amount_min", ""))}" style="width:7em" title="下限（空=条件なし）" placeholder="下限">
〜
<input type="number" name="amount_max" min="0" step="1" value="{h(filt.get("amount_max", ""))}" style="width:7em" title="上限（空=条件なし）" placeholder="上限">
</label>
<button type="submit">検索</button>
<a href="/search">クリア</a>
</form>
<p style="font-size:13px;color:#666">明細の「検索」からは口座・摘要と金額に応じた収支区分が入ります。収支区分は検索結果を絞り込み、ルール登録にも使います。「カテゴリ」は検索結果の絞り込み用です（初期は親カテゴリのみ。サブカテゴリも含むにチェックで子も対象）。下の適用・ルールで選ぶカテゴリは別（付け替え先）です。金額は符号を無視した絶対値（例: 10000円以下 → 上限に10000）で、ルール登録にも使います。「摘要を完全一致」にすると部分一致ではなく摘要全体が一致する明細だけを対象にし、ルール登録時も完全一致になります。「口座をすべてで検索」は口座条件を外して同じ条件で再検索します。</p>
</div>"""

    if not has_filter:
        body = form + '<div class="card"><p>条件を指定して「検索」を押してください。</p></div>'
        return page("検索", body, msg, err)

    trs = ""
    for r in rows:
        trs += (
            f'<tr><td><a href="{transaction_month_url(r)}">'
            f'{h(r["date"])}</a></td><td>{h(r["account"])}</td><td>{h(r["description"])}</td>'
            f'<td class="n {cls(r["amount"])}">{yen(r["amount"])}</td>'
            f'<td>{category_chip(r["category"], category_label(r["category"] or ""))}</td></tr>'
        )
    total = sum(r["amount"] for r in rows) if rows else 0

    edit_hidden = f'<input type="hidden" name="edit_index" value="{h(edit_index)}">' if edit_index else ""
    rule_btn = "ルールを更新" if edit_index else "ルール登録のみ"
    cat_opts_one = category_select_options(selected_cat, orphans=orphans)
    # 検索条件の要約（ルールに使われる内容 + カテゴリ絞り込み）
    summary_parts = []
    if filt["q"]:
        if filt.get("q_exact"):
            summary_parts.append(f"摘要が「{h(filt['q'])}」と完全一致")
        else:
            summary_parts.append(f"摘要に「{h(filt['q'])}」")
    if filt["account"]:
        summary_parts.append(f"口座「{h(filt['account'])}」")
    if filt["direction"]:
        summary_parts.append("収入のみ" if filt["direction"] == "income" else "支出のみ")
    if filt["day_from"] or filt["day_to"]:
        a, b = filt["day_from"] or filt["day_to"], filt["day_to"] or filt["day_from"]
        summary_parts.append(f"毎月{h(a)}" + (f"〜{h(b)}日" if a != b else "日"))
    if filt.get("filter_category"):
        label = h(category_label(filt["filter_category"]))
        if filt.get("filter_with_children"):
            summary_parts.append(f"カテゴリ「{label}」（サブカテゴリ含む）")
        else:
            summary_parts.append(f"カテゴリ「{label}」（このカテゴリのみ）")
    if filt.get("amount_min") or filt.get("amount_max"):
        amin, amax = filt.get("amount_min") or "", filt.get("amount_max") or ""
        if amin and amax:
            summary_parts.append(f"金額{h(amin)}〜{h(amax)}円")
        elif amin:
            summary_parts.append(f"金額{h(amin)}円以上")
        else:
            summary_parts.append(f"金額{h(amax)}円以下")
    summary = "、".join(summary_parts) if summary_parts else "（検索条件なし）"

    actions = f"""<div class="card"><h3>検索結果への操作</h3>
<p style="font-size:13px;color:#666">表示中 {len(rows)} 件（最大500件）。ルール条件: {summary}</p>
<form method="post" action="/search/apply" class="filters">
{hidden}{edit_hidden}
<label>カテゴリ
<select name="category"><option value="">（選択してください）</option>{cat_opts_one}</select>
</label>
<button type="submit" formaction="/search/apply">全部にカテゴリを適用</button>
<label><input type="checkbox" name="also_rule" value="1" checked> ルールとして登録</label>
<button type="submit" formaction="/search/rule">{rule_btn}</button>
</form>
<p style="font-size:13px;color:#666">
適用の隣にチェックを入れると、検索結果への適用とルール登録を同時に行います。「ルール登録のみ」は明細を変えずルールだけ保存します。
照合は<strong>先勝ち</strong>。管理は <a href="/rules">ルール</a>。
</p>
</div>"""

    body = form + actions
    body += f"""<div class="card">
<p>{len(rows)}件 / 合計 <b class="{cls(total)}">{yen(total)}</b> 円</p>
<table class="rows search"><tr><th>日付</th><th>口座</th><th>摘要</th><th class="n">金額</th><th>カテゴリ</th></tr>
{trs or "<tr><td colspan=5>該当なし</td></tr>"}
</table></div>"""
    return page("検索", body, msg, err)


def _one_field(fields, k):
    v = fields.get(k, [""])
    return (v[0] if isinstance(v, list) else v or "").strip()


def _search_page_q(fields, cat="", edit_index=""):
    """検索結果画面へ戻すためのパラメータ（カテゴリ選択を維持）。"""
    q = {
        "date_from": _one_field(fields, "date_from"),
        "date_to": _one_field(fields, "date_to"),
        "account": _one_field(fields, "account"),
        "q": _one_field(fields, "q"),
        "day_from": _one_field(fields, "day_from"),
        "day_to": _one_field(fields, "day_to"),
    }
    if _one_field(fields, "q_exact") in ("1", "true", "on", "yes"):
        q["q_exact"] = "1"
    if cat:
        q["category"] = cat
    direction = _one_field(fields, "direction")
    if direction:
        q["direction"] = direction
    filter_category = _one_field(fields, "filter_category")
    if filter_category:
        q["filter_category"] = filter_category
    if _one_field(fields, "filter_with_children") in ("1", "true", "on", "yes"):
        q["filter_with_children"] = "1"
    amount_min = _one_field(fields, "amount_min")
    if amount_min:
        q["amount_min"] = amount_min
    amount_max = _one_field(fields, "amount_max")
    if amount_max:
        q["amount_max"] = amount_max
    if edit_index:
        q["edit"] = edit_index
    return q


def _save_rule_from_search(fields):
    """
    検索条件からルールを保存。成功時 (True, verb, parts, None)、
    失敗時 (False, None, None, error_html)。
    """
    keyword = _one_field(fields, "q")
    cat = _one_field(fields, "category")
    rule_account = _one_field(fields, "account")
    direction = _one_field(fields, "direction")
    keyword_exact = _one_field(fields, "q_exact") in ("1", "true", "on", "yes")
    rdf, rdt = _one_field(fields, "day_from"), _one_field(fields, "day_to")
    amin_s, amax_s = _one_field(fields, "amount_min"), _one_field(fields, "amount_max")
    edit_index = _one_field(fields, "edit_index")
    if not cat:
        return False, None, None, search_page(fields, "カテゴリを選んでください", True)
    if not keyword:
        return False, None, None, search_page(
            fields,
            "ルールには検索の「摘要」が必要です。上の検索欄にキーワードを入れて再検索してください",
            True,
        )
    if direction not in ("", "income", "expense"):
        return False, None, None, search_page(fields, "収支区分が不正です", True)
    day_from = day_to = None
    try:
        if rdf:
            day_from = int(rdf)
        if rdt:
            day_to = int(rdt)
    except ValueError:
        return False, None, None, search_page(fields, "毎月の日が不正です", True)
    if any(day is not None and not 1 <= day <= 31 for day in (day_from, day_to)):
        return False, None, None, search_page(fields, "毎月の日は1〜31で指定してください", True)
    if day_from is not None and day_to is None:
        day_to = day_from
    if day_to is not None and day_from is None:
        day_from = day_to
    if day_from is not None and day_to is not None and day_from > day_to:
        day_from, day_to = day_to, day_from
    amount_min = amount_max = None
    try:
        if amin_s:
            amount_min = int(amin_s.replace(",", ""))
            if amount_min < 0:
                return False, None, None, search_page(fields, "金額は0以上で指定してください", True)
        if amax_s:
            amount_max = int(amax_s.replace(",", ""))
            if amount_max < 0:
                return False, None, None, search_page(fields, "金額は0以上で指定してください", True)
    except ValueError:
        return False, None, None, search_page(fields, "金額が不正です", True)
    if amount_min is not None and amount_max is not None and amount_min > amount_max:
        amount_min, amount_max = amount_max, amount_min
    from kakeibo.categorize import _norm
    new_rule = Rule(
        keyword=_norm(keyword),
        category=cat,
        account=_norm(rule_account) if rule_account else "",
        day_from=day_from,
        day_to=day_to,
        amount_min=amount_min,
        amount_max=amount_max,
        keyword_raw=keyword,
        account_raw=rule_account,
        direction=direction,
        keyword_exact=keyword_exact,
    )
    try:
        if edit_index != "":
            idx = int(edit_index)
            rules = load_rules(CFG["rules"])
            if idx < 0 or idx >= len(rules):
                return False, None, None, search_page(fields, "更新対象のルールが見つかりません", True)
            rules[idx] = new_rule
            save_rules(CFG["rules"], rules)
            verb = "更新"
        else:
            add_rule(CFG["rules"], keyword, cat, account=rule_account,
                     day_from=day_from, day_to=day_to, direction=direction,
                     amount_min=amount_min, amount_max=amount_max,
                     keyword_exact=keyword_exact)
            verb = "登録"
    except Exception as e:
        return False, None, None, search_page(fields, f"ルール保存に失敗: {e}", True)
    parts = [f"「{keyword}」→「{cat}」"]
    if keyword_exact:
        parts.append("摘要完全一致")
    if rule_account:
        parts.append(f"口座={rule_account}")
    if direction:
        parts.append("収入のみ" if direction == "income" else "支出のみ")
    if day_from is not None or day_to is not None:
        a = day_from if day_from is not None else day_to
        b = day_to if day_to is not None else day_from
        if a == b:
            parts.append(f"毎月{a}日")
        else:
            parts.append(f"毎月{a}〜{b}日")
    if amount_min is not None or amount_max is not None:
        if amount_min is not None and amount_max is not None:
            parts.append(f"金額{amount_min}〜{amount_max}円")
        elif amount_min is not None:
            parts.append(f"金額{amount_min}円以上")
        else:
            parts.append(f"金額{amount_max}円以下")
    return True, verb, parts, None


def do_search_apply(fields):
    """検索結果へカテゴリ適用。also_rule があればルールも登録。"""
    cat = _one_field(fields, "category")
    if not cat:
        return search_page(fields, "カテゴリを選んでください", True)
    sql, args, filt = _search_filters(fields)
    if not any(filt.values()):
        return search_page(fields, "検索条件がありません", True)
    update_sql = "UPDATE transactions SET category=? WHERE " + sql.split("WHERE ", 1)[1]
    con = connect(CFG["db"])
    cur = con.execute(update_sql, [cat] + args)
    n = cur.rowcount
    con.commit()
    con.close()
    remember_category(cat)
    msg = f"{n}件に「{cat}」を適用しました"
    edit_index = _one_field(fields, "edit_index")
    err = False
    if _one_field(fields, "also_rule") == "1":
        ok, verb, parts, err_html = _save_rule_from_search(fields)
        if ok:
            msg += f" / ルールを{verb}しました: " + " / ".join(parts)
        else:
            # 適用は成功済み。ルールだけ失敗してもカテゴリ適用結果は残す
            err = True
            # err_html はフルHTMLなので、メッセージだけ足す
            msg += " / ルール登録はできませんでした（摘要キーワードが必要です。チェックを外すか摘要を付けて再検索してください）"
    return search_page(_search_page_q(fields, cat=cat, edit_index=edit_index), msg, err)


def do_search_rule(fields):
    """ルール登録のみ（明細のカテゴリは変更しない）。"""
    ok, verb, parts, err = _save_rule_from_search(fields)
    if not ok:
        return err
    cat = _one_field(fields, "category")
    remember_category(cat)
    edit_index = _one_field(fields, "edit_index")
    msg = f"ルールを{verb}しました: " + " / ".join(parts)
    return search_page(_search_page_q(fields, cat=cat, edit_index=edit_index), msg)


def set_category(f):
    con = connect(CFG["db"])
    cat = f.get("category", "")
    cur = con.execute("UPDATE transactions SET category=? WHERE id=?", (cat, int(f["id"])))
    updated = cur.rowcount > 0
    con.commit()
    con.close()
    if updated:
        remember_category(cat)
    return updated


def do_bulk_set_category(fields):
    cat = _one_field(fields, "category")
    q = parse_qs(_one_field(fields, "back"))
    selected = fields.get("ids", [])
    if not isinstance(selected, list):
        selected = [selected]
    try:
        tx_ids = sorted({int(value) for value in selected})
    except (TypeError, ValueError):
        return transactions(q, "選択された明細が不正です", True)
    if not tx_ids:
        return transactions(q, "変更する明細を1件以上選択してください", True)
    if not cat:
        return transactions(q, "カテゴリを選んでください", True)

    con = connect(CFG["db"])
    try:
        placeholders = ",".join("?" for _ in tx_ids)
        rows = con.execute(
            f"SELECT id FROM transactions WHERE id IN ({placeholders})", tx_ids
        ).fetchall()
        if len(rows) == len(tx_ids):
            con.execute(
                f"UPDATE transactions SET category=? WHERE id IN ({placeholders})",
                [cat] + tx_ids,
            )
            con.commit()
            updated = True
        else:
            updated = False
    finally:
        con.close()
    if not updated:
        return transactions(q, "選択された明細が見つかりません", True)
    remember_category(cat)
    return transactions(q, f"{len(tx_ids)}件のカテゴリを「{cat}」に変更しました")


def delete_transactions(tx_ids):
    tx_ids = sorted(set(tx_ids))
    if not tx_ids:
        return 0
    con = connect(CFG["db"])
    try:
        placeholders = ",".join("?" for _ in tx_ids)
        rows = con.execute(
            "SELECT id,uid,account,date,amount,balance FROM transactions "
            f"WHERE id IN ({placeholders})",
            tx_ids,
        ).fetchall()
        if len(rows) != len(tx_ids):
            return 0
        for row in rows:
            con.execute(
                "INSERT OR IGNORE INTO deleted_transactions(uid) VALUES(?)",
                (row["uid"],),
            )
            if row["balance"] is not None:
                con.execute(
                    "INSERT OR IGNORE INTO deleted_transaction_keys"
                    "(account,date,amount,balance) VALUES(?,?,?,?)",
                    (row["account"], row["date"], row["amount"], row["balance"]),
                )
        cur = con.execute(
            f"DELETE FROM transactions WHERE id IN ({placeholders})", tx_ids
        )
        con.commit()
        return cur.rowcount
    finally:
        con.close()


def delete_transaction(tx_id):
    return delete_transactions([tx_id]) == 1


def do_delete_duplicate_candidates(fields):
    delete_values = fields.get("delete", [])
    if not isinstance(delete_values, list):
        delete_values = [delete_values]
    try:
        delete_ids = {int(value) for value in delete_values}
    except (TypeError, ValueError):
        return duplicates_page("削除する明細の選択が不正です", True)
    groups = _duplicate_candidate_groups()
    if not groups:
        return duplicates_page("重複候補はありません", True)
    candidate_ids = {
        row["id"] for group in groups for row in group["rows"]
    }
    if not delete_ids.issubset(candidate_ids):
        return duplicates_page("選択内容が候補一覧と異なるため削除しませんでした", True)
    if not delete_ids:
        return duplicates_page("削除する明細を1件以上選択してください", True)
    if any(
        all(row["id"] in delete_ids for row in group["rows"])
        for group in groups
    ):
        return duplicates_page("各候補グループで残す明細を1件以上未チェックにしてください", True)
    keep_ids = candidate_ids - delete_ids
    deleted = delete_transactions(delete_ids)
    if deleted != len(delete_ids):
        return duplicates_page("候補が更新されていたため削除できませんでした", True)
    return duplicates_page(f"{deleted}件を削除し、{len(keep_ids)}件を残しました")


def do_ignore_duplicate_group(fields):
    group_key = fields.get("group_key", "")
    if isinstance(group_key, list):
        group_key = group_key[0] if group_key else ""
    groups = _duplicate_candidate_groups()
    group = next((g for g in groups if g["key"] == group_key), None)
    if group is None:
        return duplicates_page("候補が更新されていたため非表示にできませんでした", True)
    con = connect(CFG["db"])
    try:
        con.execute(
            "INSERT OR IGNORE INTO ignored_duplicate_groups(group_key) VALUES(?)",
            (group["key"],),
        )
        con.commit()
    finally:
        con.close()
    return duplicates_page("重複ではないグループを非表示にしました")


def _filtered_rules(rules, q):
    keyword_search = _one_field(q, "keyword")
    account_search = _one_field(q, "account")
    category_search = _one_field(q, "category")
    direction_filter = _one_field(q, "direction_filter")
    return [
        (i, r) for i, r in enumerate(rules)
        if keyword_search.casefold() in r.keyword_raw.casefold()
        and account_search.casefold() in r.account_raw.casefold()
        and (not category_search or r.category == category_search)
        and (not direction_filter
             or r.direction == ("" if direction_filter == "any" else direction_filter))
    ]


def rules_page(msg="", err=False, q=None):
    """ルール一覧・削除・並び替え。編集は検索ページへ。照合は先勝ち。"""
    rules = load_rules(CFG["rules"])
    q = q or {}
    keyword_search = _one_field(q, "keyword")
    account_search = _one_field(q, "account")
    category_search = _one_field(q, "category")
    direction_filter = _one_field(q, "direction_filter")
    direction_names = {"": "指定なし", "income": "収入", "expense": "支出"}
    filtered_rules = _filtered_rules(rules, q)
    query_fields = (
        f'<input type="hidden" name="keyword" value="{h(keyword_search)}">'
        f'<input type="hidden" name="account" value="{h(account_search)}">'
        f'<input type="hidden" name="category" value="{h(category_search)}">'
        f'<input type="hidden" name="direction_filter" value="{h(direction_filter)}">'
    )
    rows = ""
    for i, r in filtered_rules:
        day = ""
        if r.day_from is not None and r.day_to is not None:
            day = f"{r.day_from}" if r.day_from == r.day_to else f"{r.day_from}〜{r.day_to}"
        amount = ""
        if r.amount_min is not None and r.amount_max is not None:
            amount = f"{r.amount_min}〜{r.amount_max}"
        elif r.amount_min is not None:
            amount = f"{r.amount_min}〜"
        elif r.amount_max is not None:
            amount = f"〜{r.amount_max}"
        acc = r.account_raw or "（指定なし）"
        # 編集 → 検索ページに条件を載せる
        params = {"q": r.keyword_raw, "edit": str(i), "category": r.category}
        params["direction"] = r.direction
        if r.account_raw:
            params["account"] = r.account_raw
        if r.day_from is not None:
            params["day_from"] = str(r.day_from)
        if r.day_to is not None:
            params["day_to"] = str(r.day_to)
        if r.amount_min is not None:
            params["amount_min"] = str(r.amount_min)
        if r.amount_max is not None:
            params["amount_max"] = str(r.amount_max)
        if r.keyword_exact:
            params["q_exact"] = "1"
        edit_url = "/search?" + urlencode(params)
        rows += (
            f'<tr><td><input type="checkbox" class="rule-select" value="{i}"></td>'
            f"<td class=\"n\">{i+1}</td>"
            f"<td>{h(r.keyword_raw)}"
            f'{" <span style=\"font-size:12px;color:#666\">（完全一致）</span>" if r.keyword_exact else ""}</td>'
            f"<td>{h(acc)}</td>"
            f"<td>{direction_names[r.direction]}</td>"
            f"<td class=\"n\">{h(day) or '—'}</td>"
            f"<td class=\"n\">{h(amount) or '—'}</td>"
            f"<td>{h(r.category)}</td>"
            f"<td>"
            f'<a href="{edit_url}">編集</a> '
            f'<form class="inline" method="post" action="/rules" style="display:inline">'
            f'{query_fields}'
            f'<input type="hidden" name="index" value="{i}">'
            f'<button type="submit" name="action" value="up" title="上へ">↑</button>'
            f'<button type="submit" name="action" value="down" title="下へ">↓</button>'
            f'<button type="submit" name="action" value="delete" onclick="return confirm(\'削除しますか？\')">削除</button>'
            f"</form></td></tr>"
        )
    rule_orphans = sorted({r.category for r in rules if r.category and r.category not in CATS})
    category_options = (
        '<option value="">カテゴリ: すべて</option>'
        + category_select_options(category_search, orphans=rule_orphans)
    )
    bulk_category_options = (
        '<option value="">変更しない</option>'
        + category_select_options("", orphans=rule_orphans)
    )
    direction_filter_options = (
        f'<option value=""{" selected" if not direction_filter else ""}>収支区分: すべて</option>'
        f'<option value="any"{" selected" if direction_filter == "any" else ""}>区分指定なし</option>'
        f'<option value="income"{" selected" if direction_filter == "income" else ""}>収入</option>'
        f'<option value="expense"{" selected" if direction_filter == "expense" else ""}>支出</option>'
    )
    bulk_direction_options = (
        '<option value="__keep__">変更しない</option>'
        '<option value="">指定なし（収入・支出どちらも対象）</option>'
        '<option value="income">収入取引のみ</option>'
        '<option value="expense">支出取引のみ</option>'
    )
    filters = f"""<form method="get" action="/rules" class="filters">
<input name="keyword" placeholder="キーワードを検索" value="{h(keyword_search)}">
<input name="account" placeholder="口座を検索" value="{h(account_search)}">
<select name="category">{category_options}</select>
<select name="direction_filter">{direction_filter_options}</select>
<button>検索</button> <a href="/rules">クリア</a></form>"""
    bulk_form = f"""<form id="bulk-rules" method="post" action="/rules" class="filters">
<input type="hidden" name="action" value="bulk_update">{query_fields}
<label>口座を変更 <input name="bulk_account" placeholder="空欄なら変更しない"></label>
<label><input type="checkbox" name="clear_account" value="1">口座条件をなしにする</label>
<label>カテゴリ <select name="bulk_category">{bulk_category_options}</select></label>
<label>収支区分 <select name="bulk_direction">{bulk_direction_options}</select></label>
<button type="submit" onclick="return confirm('選択したルールを一括変更しますか？')">選択したルールを変更</button>
</form>"""
    reapply_form = f"""<form id="reapply-rules" method="post" action="/rules" class="filters">
<input type="hidden" name="action" value="reapply">{query_fields}
<label><input type="checkbox" name="overwrite" value="1">既存の分類も上書きする</label>
<button type="submit" onclick="return confirm('チェックしたルールを既存取引に再適用しますか？')">チェックしたルールを再適用</button>
</form>"""
    body = f"""<div class="card">
<h3>分類ルール</h3>
<p style="font-size:13px;color:#666">
<strong>先勝ち</strong>です。上から順に見て、<em>最初に一致したルール</em>が適用されます（あと勝ちではありません）。
並び替えで優先度を変えられます。新規追加は検索ページから。
</p>
{filters}
<p>{len(filtered_rules)}件 / 全{len(rules)}件</p>
<p>チェックしたルールだけが一括変更・再適用の対象です。</p>
<p><button type="button" id="select-all-rules">表示中をすべて選択</button>
<button type="button" id="clear-rule-selection">選択解除</button></p>
{bulk_form}
{reapply_form}
<div class="wide" style="overflow-x:auto"><table>
<tr><th>選択</th><th>#</th><th>キーワード</th><th>口座</th><th>収支区分</th><th>毎月の日</th><th>金額</th><th>カテゴリ</th><th>操作</th></tr>
{rows or "<tr><td colspan=9>該当するルールがありません</td></tr>"}
</table></div>
<p style="font-size:13px;color:#666">保存先: <code>{h(CFG["rules"])}</code> ／ <a href="/search">検索でルール追加</a></p>
</div>"""
    selection_script = """<script>
const ruleChecks = document.querySelectorAll(".rule-select");
document.getElementById("select-all-rules").addEventListener("click", () => {
  ruleChecks.forEach(check => check.checked = true);
});
document.getElementById("clear-rule-selection").addEventListener("click", () => {
  ruleChecks.forEach(check => check.checked = false);
});
for (const formId of ["bulk-rules", "reapply-rules"]) {
  document.getElementById(formId).addEventListener("submit", event => {
    const form = event.currentTarget;
    form.querySelectorAll('input[name="selected"]').forEach(input => input.remove());
    ruleChecks.forEach(check => {
      if (!check.checked) return;
      const input = document.createElement("input");
      input.type = "hidden";
      input.name = "selected";
      input.value = check.value;
      form.appendChild(input);
    });
  });
}
</script>"""
    return page("ルール", body + selection_script, msg, err)


def do_rules(fields):
    def one(k):
        v = fields.get(k, [""])
        return (v[0] if isinstance(v, list) else v or "").strip()
    action, index_s = one("action"), one("index")
    if action == "reapply":
        rules = load_rules(CFG["rules"])
        filtered_rules = _filtered_rules(rules, fields)
        selected_values = fields.get("selected", [])
        if not isinstance(selected_values, list):
            selected_values = [selected_values]
        try:
            selected = {int(value) for value in selected_values}
        except (TypeError, ValueError):
            return rules_page("選択したルールが不正です", True, q=fields)
        visible_indices = {index for index, _ in filtered_rules}
        if not selected or not selected.issubset(visible_indices):
            return rules_page("表示中のルールを選択してください", True, q=fields)
        applicable_rules = [
            rule for index, rule in filtered_rules if index in selected
        ]

        overwrite = one("overwrite") == "1"
        con = connect(CFG["db"])
        rows = con.execute(
            "SELECT id,date,description,account,amount,category FROM transactions"
        ).fetchall()
        updated = 0
        for row in rows:
            if not overwrite and row["category"] not in (None, "", "未分類", "収入(未分類)"):
                continue
            tx = Tx(
                date.fromisoformat(row["date"]),
                row["description"],
                row["amount"],
            )
            rule = matching_rule(tx, row["account"], applicable_rules)
            if rule is None:
                continue
            cur = con.execute(
                "UPDATE transactions SET category=? WHERE id=?",
                (rule.category, row["id"]),
            )
            updated += cur.rowcount
        con.commit()
        con.close()
        return rules_page(
            f"{len(applicable_rules)}件の選択ルールを再適用し、取引{updated}件を更新しました",
            q=fields,
        )

    if action == "bulk_update":
        rules = load_rules(CFG["rules"])
        selected_values = fields.get("selected", [])
        if not isinstance(selected_values, list):
            selected_values = [selected_values]
        try:
            selected = sorted({int(value) for value in selected_values})
        except (TypeError, ValueError):
            return rules_page("選択したルールが不正です", True, q=fields)
        if not selected or any(i < 0 or i >= len(rules) for i in selected):
            return rules_page("変更するルールを選択してください", True, q=fields)

        new_account = one("bulk_account")
        clear_account = one("clear_account") == "1"
        new_category = one("bulk_category")
        new_direction = one("bulk_direction") if "bulk_direction" in fields else "__keep__"
        if clear_account and new_account:
            return rules_page("口座を変更するか、口座条件を解除するか一方を選んでください", True, q=fields)
        if new_direction not in ("__keep__", "", "income", "expense"):
            return rules_page("収支区分が不正です", True, q=fields)
        if not new_account and not clear_account and not new_category and new_direction == "__keep__":
            return rules_page("変更する項目を指定してください", True, q=fields)

        for i in selected:
            rule = rules[i]
            if new_account or clear_account:
                account_raw = "" if clear_account else new_account
                account = unicodedata.normalize("NFKC", account_raw).upper() if account_raw else ""
                rule = Rule(
                    keyword=rule.keyword,
                    category=rule.category,
                    account=account,
                    day_from=rule.day_from,
                    day_to=rule.day_to,
                    keyword_raw=rule.keyword_raw,
                    account_raw=account_raw,
                    direction=rule.direction,
                )
            if new_category:
                rule = Rule(
                    keyword=rule.keyword,
                    category=new_category,
                    account=rule.account,
                    day_from=rule.day_from,
                    day_to=rule.day_to,
                    keyword_raw=rule.keyword_raw,
                    account_raw=rule.account_raw,
                    direction=rule.direction,
                )
            if new_direction != "__keep__":
                rule = replace(rule, direction=new_direction)
            rules[i] = rule
        save_rules(CFG["rules"], rules)
        return rules_page(f"{len(selected)}件のルールを変更しました", q=fields)

    try:
        i = int(index_s)
    except ValueError:
        return rules_page("対象が不正です", True, q=fields)
    rules = load_rules(CFG["rules"])
    if i < 0 or i >= len(rules):
        return rules_page("ルールが見つかりません", True, q=fields)
    if action == "delete":
        name = rules[i].keyword_raw
        del rules[i]
        save_rules(CFG["rules"], rules)
        return rules_page(f"削除しました: {name}", q=fields)
    if action == "up" and i > 0:
        rules[i - 1], rules[i] = rules[i], rules[i - 1]
        save_rules(CFG["rules"], rules)
        return rules_page("上に移動しました", q=fields)
    if action == "down" and i < len(rules) - 1:
        rules[i + 1], rules[i] = rules[i], rules[i + 1]
        save_rules(CFG["rules"], rules)
        return rules_page("下に移動しました", q=fields)
    if action in ("up", "down"):
        return rules_page("端のため移動できません", q=fields)
    return rules_page("不明な操作です", True, q=fields)



class H(BaseHTTPRequestHandler):
    def handle(self):
        # 応答の途中でブラウザーが接続を閉じること（移動・再読み込み・中止）は
        # 正常な動作なので、トレースバックを出さずに接続を終える。
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True

    def _send(self, html, code=200):
        b = html.encode(); self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Content-Length", str(len(b)))
        self.end_headers(); self.wfile.write(b)

    def _send_json(self, data, code=200):
        b = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _redirect(self, to):
        self.send_response(303); self.send_header("Location", to); self.end_headers()

    def do_GET(self):
        u = urlparse(self.path); q = parse_qs(u.query)
        try:
            if u.path == "/": self._send(dashboard(q))
            elif u.path == "/transactions": self._send(transactions(q))
            elif u.path == "/accounts": self._send(accounts_page())
            elif u.path == "/duplicates": self._send(duplicates_page())
            elif u.path == "/transaction/new":
                self._send(manual_transaction_page())
            elif u.path == "/transaction/edit":
                self._send(transaction_edit_page(q.get("id", [""])[0]))
            elif u.path == "/search": self._send(search_page(q))
            elif u.path == "/large": self._send(large_page(q))
            elif u.path == "/categories": self._send(categories_page())
            elif u.path == "/rules":
                ok = q.get("ok", [""])[0]
                self._send(rules_page(ok, q=q))
            elif u.path == "/import": self._send(import_form())
            else: self._send(page("404", "<p>ページがありません</p>"), 404)
        except Exception as e:
            self._send(page("エラー", "", f"{type(e).__name__}: {e}", True), 500)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0)); body = self.rfile.read(n)
        try:
            if self.path == "/import":
                fields, files = parse_multipart(self.headers, body); self._send(do_import(fields, files))
            elif self.path in ("/accounts/rename", "/accounts/unalias"):
                f = {k: v[0] for k, v in parse_qs(body.decode()).items()}
                action = do_rename_account if self.path == "/accounts/rename" else do_unalias_account
                self._send(action(f))
            elif self.path == "/accounts/balance":
                f = {k: v[0] for k, v in parse_qs(body.decode()).items()}
                self._send(do_add_balance_snapshot(f))
            elif self.path == "/accounts/balance/delete":
                f = {k: v[0] for k, v in parse_qs(body.decode()).items()}
                self._send(do_delete_balance_snapshot(f))
            elif self.path == "/accounts/asset-toggle":
                f = {k: v[0] for k, v in parse_qs(body.decode()).items()}
                self._send(do_toggle_asset_inclusion(f))
            elif self.path == "/transactions/bulk-category":
                self._send(do_bulk_set_category(parse_qs(body.decode())))
            elif self.path == "/category":
                f = {k: v[0] for k, v in parse_qs(body.decode()).items()}
                updated = set_category(f)
                if "application/json" in self.headers.get("Accept", ""):
                    if updated:
                        self._send_json({"ok": True})
                    else:
                        self._send_json({"error": "取引が見つかりません"}, 404)
                elif updated:
                    self._redirect("/transactions?" + f.get("back", ""))
                else:
                    self._send(page("明細", "", "取引が見つかりません", True), 404)
            elif self.path == "/transaction/new":
                self._send(do_manual_transaction(parse_qs(body.decode())))
            elif self.path == "/transaction/edit":
                f = {k: v[0] for k, v in parse_qs(body.decode()).items()}
                self._send(do_edit_transaction(f))
            elif self.path == "/duplicates/ignore":
                self._send(do_ignore_duplicate_group(parse_qs(body.decode())))
            elif self.path == "/duplicates/delete-selected":
                self._send(do_delete_duplicate_candidates(parse_qs(body.decode())))
            elif self.path in ("/transaction/delete", "/duplicates/delete"):
                f = {k: v[0] for k, v in parse_qs(body.decode()).items()}
                if delete_transaction(int(f["id"])):
                    if self.path == "/duplicates/delete":
                        self._redirect("/duplicates")
                    else:
                        self._redirect("/transactions?" + f.get("back", ""))
                else:
                    title = "重複候補" if self.path == "/duplicates/delete" else "明細"
                    self._send(page(title, "", "取引が見つかりません", True), 404)
            elif self.path == "/categories":
                f = parse_qs(body.decode())
                self._send(do_categories(f))
            elif self.path == "/rules":
                f = parse_qs(body.decode())
                self._send(do_rules(f))
            elif self.path == "/search/apply":
                f = parse_qs(body.decode())
                self._send(do_search_apply(f))
            elif self.path == "/search/rule":
                f = parse_qs(body.decode())
                self._send(do_search_rule(f))
            else: self._send(page("404", "<p>ページがありません</p>"), 404)
        except Exception as e:
            self._send(page("エラー", "", f"{type(e).__name__}: {e}", True), 500)

    def log_message(self, *a): pass


def serve(host="127.0.0.1", port=8000):
    print(f"http://{host}:{port}  (Ctrl+C で終了)")
    ThreadingHTTPServer((host, port), H).serve_forever()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=CFG["db"]); ap.add_argument("--profiles", default="profiles")
    ap.add_argument("--rules", default=CFG["rules"])
    ap.add_argument("--categories", default=CFG["categories"], help="category list file")
    ap.add_argument("--host", default="127.0.0.1", help="bind address (default: 127.0.0.1, use 0.0.0.0 for LAN)")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    CFG.update(db=a.db, profiles=a.profiles, rules=a.rules, categories=a.categories)
    CFG["categories"] = a.categories
    reload_categories()
    serve(host=a.host, port=a.port)
