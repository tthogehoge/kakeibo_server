"""標準ライブラリのみのWeb UI。  python -m kakeibo.web  → http://127.0.0.1:8000"""
from __future__ import annotations
import argparse, tempfile, os, math
from email import message_from_bytes
from email.policy import HTTP
from html import escape as h
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, urlencode
from .profile import load_profiles
from .parse import parse_file
from .db import connect, insert_many
from .categorize import load_rules, make_categorizer, load_categories, save_categories, add_rule, save_rules, Rule

CFG = {
    "db": os.environ.get("KAKEIBO_DB", "kakeibo.db"),
    "profiles": "profiles",
    "rules": "rules.toml",
    "categories": "categories.toml",
}
_CATS = load_categories(CFG["categories"])
CATS = _CATS["all"]
NEUTRAL_CATS = _CATS["neutral"]


def reload_categories():
    """categories.toml を再読み込みして CATS / NEUTRAL_CATS を更新する。"""
    global CATS, NEUTRAL_CATS, _CATS
    _CATS = load_categories(CFG["categories"])
    CATS = _CATS["all"]
    NEUTRAL_CATS = _CATS["neutral"]
    return _CATS


# 直近で選んだカテゴリ（明細にカテゴリが無いときの検索ページ初期値）
LAST_CATEGORY = ""


def remember_category(cat: str) -> None:
    global LAST_CATEGORY
    cat = (cat or "").strip()
    if cat:
        LAST_CATEGORY = cat

CSS = """
body{font-family:system-ui,"Hiragino Sans","Yu Gothic",sans-serif;margin:0;background:#f5f6f8;color:#222}
header{background:#1f3a5f;color:#fff;padding:12px 24px;display:flex;gap:24px;align-items:center}
header a{color:#cfe0ff;text-decoration:none}header a:hover{color:#fff}header b{font-size:18px;margin-right:12px}
main{max-width:1100px;margin:20px auto;padding:0 16px}
.card{background:#fff;border-radius:8px;padding:16px 20px;margin-bottom:16px;box-shadow:0 1px 3px #0001}
table{border-collapse:collapse;width:100%}th,td{padding:6px 10px;border-bottom:1px solid #eee;text-align:left;font-size:14px}
th{background:#fafafa}td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
.pos{color:#1a7f37}.neg{color:#c0392b}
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
"""


def yen(n): return f"{n:,}"
def cls(n): return "pos" if n > 0 else "neg" if n < 0 else ""


def page(title, body, msg="", err=False):
    m = f'<div class="msg{" err" if err else ""}">{h(msg)}</div>' if msg else ""
    return f"""<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{h(title)} - 家計簿</title><style>{CSS}</style>
<header><b>家計簿</b><a href="/">ダッシュボード</a><a href="/transactions">明細</a><a href="/search">検索</a><a href="/categories">カテゴリ</a><a href="/rules">ルール</a><a href="/import">取り込み</a></header>
<main>{m}{body}</main><div id="pie-tooltip" class="pie-tooltip"></div>
<script>
const pieTooltip=document.getElementById("pie-tooltip");
document.addEventListener("mouseover",e=>{{const el=e.target.closest(".pie-slice");if(!el)return;pieTooltip.textContent=el.dataset.tooltip;pieTooltip.style.display="block"}});
document.addEventListener("mousemove",e=>{{if(pieTooltip.style.display==="none")return;pieTooltip.style.left=(e.clientX+12)+"px";pieTooltip.style.top=(e.clientY+12)+"px"}});
document.addEventListener("mouseout",e=>{{if(e.target.closest(".pie-slice"))pieTooltip.style.display="none"}});
</script></html>"""


def bar_chart(rows):
    """年別または月別の収入(緑)/支出(赤)を簡易SVG棒グラフで表示"""
    if not rows: return "<p>データがありません。</p>"
    mx = max(max(r["inc"] or 0, -(r["exp"] or 0)) for r in rows) or 1
    w, hh, bw = 60 * len(rows) + 40, 220, 18
    chart = '<div style="overflow-x:auto">'
    s = [chart, f'<svg width="{w}" height="{hh + 30}" role="img">']
    for i, r in enumerate(rows):
        x = 30 + i * 60
        ih = (r["inc"] or 0) / mx * hh; eh = -(r["exp"] or 0) / mx * hh
        s.append(f'<rect x="{x}" y="{hh - ih}" width="{bw}" height="{ih}" fill="#2e9d57"><title>収入 {yen(r["inc"] or 0)}</title></rect>')
        s.append(f'<rect x="{x + bw + 2}" y="{hh - eh}" width="{bw}" height="{eh}" fill="#d9534f"><title>支出 {yen(-(r["exp"] or 0))}</title></rect>')
        label = r["m"] if len(r["m"]) == 4 else r["m"][5:]
        s.append(f'<text x="{x + bw}" y="{hh + 16}" font-size="11" text-anchor="middle">{label}</text>')
    s.append(f'<line x1="20" y1="{hh}" x2="{w}" y2="{hh}" stroke="#999"/></svg></div>')
    return "".join(s)


def pie_chart(items, month):
    """カテゴリ別の金額を円グラフと凡例で表示する。"""
    if not items:
        return "<p>データがありません。</p>"
    colors = ["#2e9d57", "#4c78a8", "#f2cf5b", "#e45756", "#72b7b2",
              "#b279a2", "#ff9da6", "#9d755d", "#bab0ac", "#54a24b"]
    total = sum(item["value"] for item in items)
    if total <= 0:
        return "<p>データがありません。</p>"

    segments = []
    legend = []
    angle = -90
    for i, item in enumerate(items):
        value = item["value"]
        share = value / total
        end_angle = angle + share * 360
        color = colors[i % len(colors)]
        tooltip = h(f'{item["name"]}\n{yen(value)}円\n比率 {share * 100:.1f}%')
        if len(items) == 1:
            segments.append(
                f'<circle class="pie-slice" cx="100" cy="100" r="80" fill="{color}" '
                f'data-tooltip="{tooltip}"><title>{tooltip}</title></circle>'
            )
        else:
            start_x = 100 + 80 * math.cos(math.radians(angle))
            start_y = 100 + 80 * math.sin(math.radians(angle))
            end_x = 100 + 80 * math.cos(math.radians(end_angle))
            end_y = 100 + 80 * math.sin(math.radians(end_angle))
            large_arc = 1 if end_angle - angle > 180 else 0
            segments.append(
                f'<path class="pie-slice" data-tooltip="{tooltip}" d="M 100 100 L {start_x:.3f} {start_y:.3f} '
                f'A 80 80 0 {large_arc} 1 {end_x:.3f} {end_y:.3f} Z" fill="{color}">'
                f'<title>{h(item["name"])}: {yen(value)}円</title></path>'
            )
        legend.append(
            f'<tr><td><span class="pie-dot" style="background:{color}"></span>'
            f'<a href="/transactions?month={h(month)}&category={urlencode({"category": item["name"]})[9:]}">'
            f'{h(item["name"])}</a></td>'
            f'<td>{yen(value)}円</td><td>{share * 100:.1f}%</td></tr>'
        )
        angle = end_angle

    return (f'<svg viewBox="0 0 200 200" role="img" aria-label="カテゴリ別円グラフ">'
            f'{"".join(segments)}</svg>'
            f'<table class="pie-legend"><tr><th>カテゴリ</th><th>金額</th><th>比率</th></tr>'
            f'{"".join(legend)}</table>')


def asset_trend(con, period, selected_year):
    """口座残高を優先し、残高未登録の口座は取引累計で資産推移を計算する。"""
    txs = con.execute(
        "SELECT account,date,amount,balance FROM transactions ORDER BY date,id"
    ).fetchall()
    if not txs:
        return []

    if period == "month":
        labels = [f"{selected_year}-{month:02d}" for month in range(1, 13)]
    else:
        labels = sorted({r["date"][:4] for r in txs})

    accounts = sorted({r["account"] for r in txs})
    trend = []
    for label in labels:
        end = f"{label}-31" if len(label) == 7 else f"{label}-12-31"
        asset = 0
        for account in accounts:
            account_rows = [r for r in txs if r["account"] == account and r["date"] <= end]
            balance_rows = [r for r in account_rows if r["balance"] is not None]
            if balance_rows:
                asset += balance_rows[-1]["balance"]
            else:
                asset += sum(r["amount"] for r in account_rows)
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
    neutral = tuple(NEUTRAL_CATS)
    not_neutral = (" AND (category IS NULL OR category NOT IN (%s))" % ",".join("?" * len(neutral))) if neutral else ""
    months = con.execute(
        "SELECT substr(date,1,7) m,"
        " SUM(CASE WHEN amount>0" + not_neutral + " THEN amount END) inc,"
        " SUM(CASE WHEN amount<0" + not_neutral + " THEN amount END) exp,"
        " SUM(CASE WHEN 1=1" + not_neutral + " THEN amount END) net"
        " FROM transactions GROUP BY m ORDER BY m",
        (neutral * 3) if neutral else (),
    ).fetchall()
    years = sorted({m["m"][:4] for m in months})
    period = q.get("period", ["year"])[0]
    if period not in ("year", "month"):
        period = "year"

    selected_year = q.get("year", [years[-1] if years else ""])[0]
    if selected_year not in years:
        selected_year = years[-1] if years else ""

    if period == "year":
        rows = con.execute(
            "SELECT substr(date,1,4) m,"
            " SUM(CASE WHEN amount>0" + not_neutral + " THEN amount END) inc,"
            " SUM(CASE WHEN amount<0" + not_neutral + " THEN amount END) exp,"
            " SUM(CASE WHEN 1=1" + not_neutral + " THEN amount END) net"
            " FROM transactions GROUP BY m ORDER BY m",
            (neutral * 3) if neutral else (),
        ).fetchall()
        table_label = "年"
        category_where = "substr(date,1,4)=?"
        category_args = (selected_year,) if selected_year else ("",)
        category_scope = f"{selected_year}年" if selected_year else "年"
        category_filter = f"year={selected_year}" if selected_year else ""
    else:
        month_map = {m["m"]: m for m in months if m["m"].startswith(selected_year + "-")}
        rows = []
        for month_number in range(1, 13):
            month = f"{selected_year}-{month_number:02d}"
            m = month_map.get(month)
            rows.append({"m": month, "inc": m["inc"] if m else 0,
                         "exp": m["exp"] if m else 0, "net": m["net"] if m else 0})
        table_label = "月"
        sel = q.get("month", [months[-1]["m"] if months else ""])[0]
        if not sel.startswith(selected_year + "-"):
            sel = f"{selected_year}-12" if selected_year else ""
        category_where = "substr(date,1,7)=?"
        category_args = (sel,)
        category_scope = sel
        category_filter = f"month={sel}"

    cat_sql = (f"SELECT category, SUM(amount) s FROM transactions WHERE amount<0"
               f"{' AND ' + category_where if selected_year else ''}"
               f"{not_neutral}"
               " GROUP BY category ORDER BY s")
    cats = con.execute(cat_sql, (category_args if selected_year else ()) + neutral).fetchall()
    tot = -sum(c["s"] for c in cats) or 1
    income_items = []
    expense_items = []
    if period == "month" and selected_year:
        income_rows = con.execute(
            "SELECT category, SUM(amount) s FROM transactions "
            "WHERE amount>0 AND substr(date,1,7)=?" + not_neutral +
            " GROUP BY category ORDER BY s DESC",
            (sel,) + neutral,
        ).fetchall()
        income_items = [{"name": r["category"] or "未分類", "value": r["s"]} for r in income_rows]
        expense_items = [{"name": r["category"] or "未分類", "value": -r["s"]} for r in cats]

    asset_rows = asset_trend(con, period, selected_year)
    asset_current = asset_rows[-1]["value"] if asset_rows else 0
    asset_previous = asset_rows[-2]["value"] if len(asset_rows) > 1 else 0
    asset_change = asset_current - asset_previous
    year_opts = "".join(f'<option value="{year}"{" selected" if year == selected_year else ""}>{year}年</option>' for year in reversed(years))
    month_opts = "".join(f'<option value="{selected_year}-{month_number:02d}"'
                         f'{" selected" if f"{selected_year}-{month_number:02d}" == category_args[0] else ""}'
                         f'>{month_number}月</option>' for month_number in range(1, 13)) if period == "month" else ""
    period_opts = "".join(
        f'<option value="{value}"{" selected" if value == period else ""}>{label}</option>'
        for value, label in (("year", "年別"), ("month", "月別"))
    )
    control = f'<form class="filters" method="get">'
    control += f'<select name="period" onchange="this.form.submit()">{period_opts}</select>'
    control += f'<select name="year" onchange="this.form.submit()">{year_opts}</select>' if selected_year else ""
    control += f'<select name="month" onchange="this.form.submit()">{month_opts}</select>' if period == "month" else ""
    control += '</form>'

    trs = ""
    for r in reversed(rows):
        link = f"/transactions?month={r['m']}" if table_label == "月" else f"/?period=month&year={r['m']}"
        trs += f'<tr><td><a href="{link}">{r["m"]}</a></td><td class="n pos">{yen(r["inc"] or 0)}</td>' \
               f'<td class="n neg">{yen(r["exp"] or 0)}</td><td class="n {cls(r["net"])}">{yen(r["net"])}</td></tr>'
    crow = "".join(f'<tr><td><a href="/transactions?{category_filter}&{urlencode({"category": c["category"] or ""})}">'
                   f'{h(c["category"] or "")}</a></td>'
                   f'<td class="n neg">{yen(c["s"])}</td><td style="width:45%"><div style="background:#d9534f;height:10px;width:{-c["s"] / tot * 100:.1f}%"></div></td>'
                   f'<td class="n">{-c["s"] / tot * 100:.1f}%</td></tr>' for c in cats)
    breakdown = ""
    if period == "month" and selected_year:
        breakdown = f"""<div class="card"><h3>{h(sel)} の収入・支出内訳</h3>
<div class="pie-grid">
<div class="pie-card"><h4>収入内訳</h4>{pie_chart(income_items, sel)}</div>
<div class="pie-card"><h4>支出内訳</h4>{pie_chart(expense_items, sel)}</div>
</div></div>"""
    asset_scope = f"{selected_year}年" if period == "month" and selected_year else "全期間"
    asset_section = f"""<div class="card"><h3>資産推移（{asset_scope}）</h3>
<div class="asset-summary"><span>最新資産 <strong class="{cls(asset_current)}">{yen(asset_current)}円</strong></span>
<span>前期間比 <strong class="{cls(asset_change)}">{'+' if asset_change > 0 else ''}{yen(asset_change)}円</strong></span></div>
{asset_chart(asset_rows)}</div>"""
    body = f"""<div class="card"><h3>{"年別収支" if period == "year" else f"{selected_year}年 月別収支"}</h3>{control}{bar_chart(rows)}
<table><tr><th>{table_label}</th><th class="n">収入</th><th class="n">支出</th><th class="n">差引</th></tr>{trs}</table></div>
{breakdown}
{asset_section}
<div class="card"><h3>カテゴリ別支出（{category_scope}）</h3>
<table>{crow or "<tr><td>データなし</td></tr>"}</table></div>"""
    con.close()
    return page("ダッシュボード", body)


def transactions(q, msg=""):
    con = connect(CFG["db"])
    g = lambda k: q.get(k, [""])[0]
    sql, args = "SELECT * FROM transactions WHERE 1=1", []
    for k, col in (("month", "substr(date,1,7)"), ("year", "substr(date,1,4)"),
                   ("account", "account"), ("category", "category")):
        if g(k): sql += f" AND {col}=?"; args.append(g(k))
    if g("q"): sql += " AND description LIKE ?"; args.append(f"%{g('q')}%")
    rows = con.execute(sql + " ORDER BY date DESC, id DESC LIMIT 500", args).fetchall()
    accts = [r[0] for r in con.execute("SELECT DISTINCT account FROM transactions")]
    orphans = [r[0] for r in con.execute("SELECT DISTINCT category FROM transactions")
               if r[0] and r[0] not in CATS]
    catall = list(CATS) + sorted(orphans)
    sel = lambda cur, vals, name: f'<select name="{name}"><option value="">{name_jp[name]}: すべて</option>' + "".join(
        f'<option{" selected" if v == cur else ""}>{h(v)}</option>' for v in vals) + "</select>"
    name_jp = {"account": "口座", "category": "カテゴリ"}
    back = h(urlencode({k: v[0] for k, v in q.items()}))
    trs = ""
    for r in rows:
        co = "".join(f'<option{" selected" if c == r["category"] else ""}>{h(c)}</option>' for c in catall)
        # 口座・摘要（毎月の日は空）。カテゴリが付いていれば検索ページにも渡す
        sq_params = {
            "account": r["account"] or "",
            "q": r["description"] or "",
        }
        if r["category"]:
            sq_params["category"] = r["category"]
        sq = urlencode(sq_params)
        trs += (f'<tr><td>{r["date"]}</td><td>{h(r["account"])}</td><td>{h(r["description"])}</td>'
                f'<td class="n {cls(r["amount"])}">{yen(r["amount"])}</td>'
                f'<td><form class="inline" method="post" action="/category">'
                f'<input type="hidden" name="id" value="{r["id"]}">'
                f'<input type="hidden" name="back" value="{back}">'
                f'<select name="category" onchange="this.form.submit()">{co}</select>'
                f'</form> '
                f'<a href="/search?{sq}">検索</a></td></tr>')
    total = sum(r["amount"] for r in rows)
    body = f"""<div class="card"><form class="filters" method="get">
<input type="month" name="month" value="{h(g('month'))}">{sel(g('account'), accts, 'account')}{sel(g('category'), catall, 'category')}
<input name="q" placeholder="摘要を検索" value="{h(g('q'))}"><button>絞り込み</button> <a href="/transactions">クリア</a></form>
<p>{len(rows)}件 / 合計 <b class="{cls(total)}">{yen(total)}</b> 円（最大500件表示）</p>
<p style="font-size:13px;color:#666">「検索」で同口座・同摘要の明細を全期間から開きます。給与・賞与などは検索画面で「毎月の日」に幅を付けてルール登録できます。</p>
<table><tr><th>日付</th><th>口座</th><th>摘要</th><th class="n">金額</th><th>カテゴリ</th></tr>{trs}</table></div>"""
    return page("明細", body, msg)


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
    ps = load_profiles(CFG["profiles"])
    p = ps.get(fields.get("bank", ""))
    if not p: return import_form("設定が見つかりません", True)
    con, cat, lines = connect(CFG["db"]), make_categorizer(load_rules(CFG["rules"])), []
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
    return import_form("\n".join(lines), any("失敗" in l for l in lines))



def categories_page(msg="", err=False):
    """カテゴリ編集画面（支出 / 収入 / 振替）。"""
    c = reload_categories()
    def section(title, kind, items, note=""):
        rows = ""
        for name in items:
            rows += (
                f'<tr><td>{h(name)}</td><td>'
                f'<form class="inline" method="post" action="/categories" style="display:inline">'
                f'<input type="hidden" name="action" value="delete">'
                f'<input type="hidden" name="kind" value="{kind}">'
                f'<input type="hidden" name="name" value="{h(name)}">'
                f'<button type="submit" onclick="return confirm(\'削除しますか？\')">削除</button>'
                f'</form></td></tr>'
            )
        return (
            f'<div class="card"><h3>{h(title)}</h3>'
            f'{f"<p style=\"font-size:13px;color:#666\">{h(note)}</p>" if note else ""}'
            f'<table><tr><th>名前</th><th></th></tr>'
            f'{rows or "<tr><td colspan=2>なし</td></tr>"}</table></div>'
        )
    neutral_list = sorted(c["neutral"])
    add_form = """<div class="card"><h3>カテゴリを追加</h3>
<form method="post" action="/categories" class="filters">
<input type="hidden" name="action" value="add">
<input name="name" placeholder="カテゴリ名" required maxlength="40">
<select name="kind">
<option value="expense">支出</option>
<option value="income">収入</option>
<option value="neutral">振替（収支に含めない）</option>
</select>
<button type="submit">追加</button>
</form></div>"""
    body = add_form
    body += section("支出", "expense", c["expense"])
    body += section("収入", "income", c["income"])
    body += section("振替（収入・支出に含めない）", "neutral", neutral_list,
                    "口座間の移動など。ダッシュボードの収入・支出・差引から除外されます。")
    body += '<p style="font-size:13px;color:#666">変更は categories.toml に保存されます。</p>'
    return page("カテゴリ", body, msg, err)


def do_categories(fields):
    """カテゴリの追加・削除。fields は parse_qs の結果。"""
    def one(key):
        v = fields.get(key, [""])
        return (v[0] if isinstance(v, list) else v or "").strip()
    action, kind, name = one("action"), one("kind"), one("name")

    c = reload_categories()
    expense, income = list(c["expense"]), list(c["income"])
    neutral = list(c["neutral"])

    if action == "add":
        if not name:
            return categories_page("名前を入力してください", True)
        if kind not in ("expense", "income", "neutral"):
            return categories_page("種別が不正です", True)
        # 他グループにあれば移す
        for lst in (expense, income, neutral):
            if name in lst:
                lst.remove(name)
        if kind == "expense":
            expense.append(name)
        elif kind == "income":
            income.append(name)
        else:
            neutral.append(name)
        save_categories(CFG["categories"], expense, income, neutral)
        reload_categories()
        return categories_page(f"追加しました: {name}")
    if action == "delete":
        if not name:
            return categories_page("削除対象がありません", True)
        target = {"expense": expense, "income": income, "neutral": neutral}.get(kind)
        if target is None or name not in target:
            return categories_page("見つかりませんでした", True)
        target.remove(name)
        save_categories(CFG["categories"], expense, income, neutral)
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
    account, desc = g("account"), g("q")
    day_from, day_to = g("day_from"), g("day_to")
    sql, args = "SELECT * FROM transactions WHERE 1=1", []
    if date_from:
        sql += " AND date>=?"; args.append(date_from)
    if date_to:
        sql += " AND date<=?"; args.append(date_to)
    if account:
        sql += " AND account=?"; args.append(account)
    if desc:
        sql += " AND description LIKE ?"; args.append(f"%{desc}%")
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
    return sql, args, {
        "date_from": date_from, "date_to": date_to,
        "account": account, "q": desc,
        "day_from": day_from, "day_to": day_to,
    }


def search_page(q, msg="", err=False):
    """日付・口座・摘要・毎月の日で検索。一括適用とルール登録。"""
    def _gq(k):
        v = q.get(k, "")
        if isinstance(v, list):
            v = v[0] if v else ""
        return (v or "").strip()

    con = connect(CFG["db"])
    sql, args, filt = _search_filters(q)
    has_filter = any(filt.values())
    rows = []
    if has_filter:
        rows = con.execute(sql + " ORDER BY date DESC, id DESC LIMIT 500", args).fetchall()
    accts = [r[0] for r in con.execute("SELECT DISTINCT account FROM transactions ORDER BY 1")]
    orphans = [r[0] for r in con.execute("SELECT DISTINCT category FROM transactions")
               if r[0] and r[0] not in CATS]
    catall = list(CATS) + sorted(orphans)
    con.close()

    # クエリ明示 > 直近選択。検索フィルタには使わない（適用フォーム用）
    selected_cat = _gq("category") or LAST_CATEGORY

    acct_opts = '<option value="">口座: すべて</option>' + "".join(
        f'<option value="{h(a)}"{" selected" if a == filt["account"] else ""}>{h(a)}</option>' for a in accts
    )
    # 検索条件の hidden（カテゴリは検索条件ではないので入れない＝select と二重送信を防ぐ）
    hidden = "".join(f'<input type="hidden" name="{k}" value="{h(v)}">' for k, v in filt.items() if v)
    # 再検索してもカテゴリ選択が残るよう GET フォームにも載せる（結果の絞り込みには使わない）
    cat_opts_get = (
        '<option value="">カテゴリ（適用用）</option>'
        + "".join(
            f'<option value="{h(c)}"{" selected" if c == selected_cat else ""}>{h(c)}</option>'
            for c in catall
        )
    )

    form = f"""<div class="card"><h3>検索</h3>
<form class="filters" method="get" action="/search">
<label>開始日 <input type="date" name="date_from" value="{h(filt["date_from"])}"></label>
<label>終了日 <input type="date" name="date_to" value="{h(filt["date_to"])}"></label>
<select name="account">{acct_opts}</select>
<input name="q" placeholder="摘要（部分一致）" value="{h(filt["q"])}" size="20">
<label>毎月の日
<input type="number" name="day_from" min="1" max="31" value="{h(filt["day_from"])}" style="width:3.5em" title="開始（空=条件なし）">
〜
<input type="number" name="day_to" min="1" max="31" value="{h(filt["day_to"])}" style="width:3.5em" title="終了（空=開始と同じ）">
</label>
<select name="category" title="検索結果の絞り込みには使いません。適用・ルール用の初期値です">{cat_opts_get}</select>
<button type="submit">検索</button>
<a href="/search">クリア</a>
</form>
<p style="font-size:13px;color:#666">明細の「検索」からは口座・摘要のみ入ります（毎月の日は空）。カテゴリ欄は結果の絞り込みには使わず、下の適用・ルールの初期値になります。</p>
</div>"""

    if not has_filter:
        body = form + '<div class="card"><p>条件を指定して「検索」を押してください。</p></div>'
        return page("検索", body, msg, err)

    trs = ""
    for r in rows:
        trs += (
            f'<tr><td>{r["date"]}</td><td>{h(r["account"])}</td><td>{h(r["description"])}</td>'
            f'<td class="n {cls(r["amount"])}">{yen(r["amount"])}</td>'
            f'<td>{h(r["category"] or "")}</td></tr>'
        )
    total = sum(r["amount"] for r in rows) if rows else 0

    edit_index = _gq("edit")
    edit_hidden = f'<input type="hidden" name="edit_index" value="{h(edit_index)}">' if edit_index else ""
    rule_btn = "ルールを更新" if edit_index else "ルール登録のみ"
    cat_opts_one = "".join(
        f'<option value="{h(c)}"{" selected" if c == selected_cat else ""}>{h(c)}</option>' for c in catall
    )
    # 検索条件の要約（ルールに使われる内容）
    summary_parts = []
    if filt["q"]:
        summary_parts.append(f"摘要に「{h(filt['q'])}」")
    if filt["account"]:
        summary_parts.append(f"口座「{h(filt['account'])}」")
    if filt["day_from"] or filt["day_to"]:
        a, b = filt["day_from"] or filt["day_to"], filt["day_to"] or filt["day_from"]
        summary_parts.append(f"毎月{h(a)}" + (f"〜{h(b)}日" if a != b else "日"))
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
<table><tr><th>日付</th><th>口座</th><th>摘要</th><th class="n">金額</th><th>カテゴリ</th></tr>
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
    if cat:
        q["category"] = cat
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
    rdf, rdt = _one_field(fields, "day_from"), _one_field(fields, "day_to")
    edit_index = _one_field(fields, "edit_index")
    if not cat:
        return False, None, None, search_page(fields, "カテゴリを選んでください", True)
    if not keyword:
        return False, None, None, search_page(
            fields,
            "ルールには検索の「摘要」が必要です。上の検索欄にキーワードを入れて再検索してください",
            True,
        )
    day_from = day_to = None
    try:
        if rdf:
            day_from = int(rdf)
        if rdt:
            day_to = int(rdt)
    except ValueError:
        return False, None, None, search_page(fields, "毎月の日が不正です", True)
    if day_from is not None and day_to is None:
        day_to = day_from
    if day_to is not None and day_from is None:
        day_from = day_to
    if day_from is not None and day_to is not None and day_from > day_to:
        day_from, day_to = day_to, day_from
    from kakeibo.categorize import _norm
    new_rule = Rule(
        keyword=_norm(keyword),
        category=cat,
        account=_norm(rule_account) if rule_account else "",
        day_from=day_from,
        day_to=day_to,
        keyword_raw=keyword,
        account_raw=rule_account,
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
                     day_from=day_from, day_to=day_to)
            verb = "登録"
    except Exception as e:
        return False, None, None, search_page(fields, f"ルール保存に失敗: {e}", True)
    parts = [f"「{keyword}」→「{cat}」"]
    if rule_account:
        parts.append(f"口座={rule_account}")
    if day_from is not None or day_to is not None:
        a = day_from if day_from is not None else day_to
        b = day_to if day_to is not None else day_from
        if a == b:
            parts.append(f"毎月{a}日")
        else:
            parts.append(f"毎月{a}〜{b}日")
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
    con.execute("UPDATE transactions SET category=? WHERE id=?", (cat, f["id"]))
    con.commit()
    con.close()
    remember_category(cat)


def rules_page(msg="", err=False):
    """ルール一覧・削除・並び替え。編集は検索ページへ。照合は先勝ち。"""
    rules = load_rules(CFG["rules"])
    rows = ""
    for i, r in enumerate(rules):
        day = ""
        if r.day_from is not None and r.day_to is not None:
            day = f"{r.day_from}" if r.day_from == r.day_to else f"{r.day_from}〜{r.day_to}"
        acc = r.account_raw or "（指定なし）"
        # 編集 → 検索ページに条件を載せる
        params = {"q": r.keyword_raw, "edit": str(i), "category": r.category}
        if r.account_raw:
            params["account"] = r.account_raw
        if r.day_from is not None:
            params["day_from"] = str(r.day_from)
        if r.day_to is not None:
            params["day_to"] = str(r.day_to)
        edit_url = "/search?" + urlencode(params)
        rows += (
            f"<tr><td class=\"n\">{i+1}</td>"
            f"<td>{h(r.keyword_raw)}</td>"
            f"<td>{h(acc)}</td>"
            f"<td class=\"n\">{h(day) or '—'}</td>"
            f"<td>{h(r.category)}</td>"
            f"<td>"
            f'<a href="{edit_url}">編集</a> '
            f'<form class="inline" method="post" action="/rules" style="display:inline">'
            f'<input type="hidden" name="index" value="{i}">'
            f'<button type="submit" name="action" value="up" title="上へ">↑</button>'
            f'<button type="submit" name="action" value="down" title="下へ">↓</button>'
            f'<button type="submit" name="action" value="delete" onclick="return confirm(\'削除しますか？\')">削除</button>'
            f"</form></td></tr>"
        )
    body = f"""<div class="card">
<h3>分類ルール</h3>
<p style="font-size:13px;color:#666">
<strong>先勝ち</strong>です。上から順に見て、<em>最初に一致したルール</em>が適用されます（あと勝ちではありません）。
並び替えで優先度を変えられます。新規追加は検索ページから。
</p>
<table>
<tr><th>#</th><th>キーワード</th><th>口座</th><th>毎月の日</th><th>カテゴリ</th><th>操作</th></tr>
{rows or "<tr><td colspan=6>ルールがありません</td></tr>"}
</table>
<p style="font-size:13px;color:#666">保存先: <code>{h(CFG["rules"])}</code> ／ <a href="/search">検索でルール追加</a></p>
</div>"""
    return page("ルール", body, msg, err)


def do_rules(fields):
    def one(k):
        v = fields.get(k, [""])
        return (v[0] if isinstance(v, list) else v or "").strip()
    action, index_s = one("action"), one("index")
    try:
        i = int(index_s)
    except ValueError:
        return rules_page("対象が不正です", True)
    rules = load_rules(CFG["rules"])
    if i < 0 or i >= len(rules):
        return rules_page("ルールが見つかりません", True)
    if action == "delete":
        name = rules[i].keyword_raw
        del rules[i]
        save_rules(CFG["rules"], rules)
        return rules_page(f"削除しました: {name}")
    if action == "up" and i > 0:
        rules[i - 1], rules[i] = rules[i], rules[i - 1]
        save_rules(CFG["rules"], rules)
        return rules_page("上に移動しました")
    if action == "down" and i < len(rules) - 1:
        rules[i + 1], rules[i] = rules[i], rules[i + 1]
        save_rules(CFG["rules"], rules)
        return rules_page("下に移動しました")
    if action in ("up", "down"):
        return rules_page("端のため移動できません")
    return rules_page("不明な操作です", True)



class H(BaseHTTPRequestHandler):
    def _send(self, html, code=200):
        b = html.encode(); self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Content-Length", str(len(b)))
        self.end_headers(); self.wfile.write(b)

    def _redirect(self, to):
        self.send_response(303); self.send_header("Location", to); self.end_headers()

    def do_GET(self):
        u = urlparse(self.path); q = parse_qs(u.query)
        try:
            if u.path == "/": self._send(dashboard(q))
            elif u.path == "/transactions": self._send(transactions(q))
            elif u.path == "/search": self._send(search_page(q))
            elif u.path == "/categories": self._send(categories_page())
            elif u.path == "/rules":
                ok = q.get("ok", [""])[0]
                self._send(rules_page(ok) if ok else rules_page())
            elif u.path == "/import": self._send(import_form())
            else: self._send(page("404", "<p>ページがありません</p>"), 404)
        except Exception as e:
            self._send(page("エラー", "", f"{type(e).__name__}: {e}", True), 500)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0)); body = self.rfile.read(n)
        try:
            if self.path == "/import":
                fields, files = parse_multipart(self.headers, body); self._send(do_import(fields, files))
            elif self.path == "/category":
                f = {k: v[0] for k, v in parse_qs(body.decode()).items()}
                set_category(f); self._redirect("/transactions?" + f.get("back", ""))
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
    ap.add_argument("--rules", default="rules.toml")
    ap.add_argument("--categories", default="categories.toml", help="category list file")
    ap.add_argument("--host", default="127.0.0.1", help="bind address (default: 127.0.0.1, use 0.0.0.0 for LAN)")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    CFG.update(db=a.db, profiles=a.profiles, rules=a.rules, categories=a.categories)
    _c = load_categories(a.categories)
    CATS, NEUTRAL_CATS = _c["all"], _c["neutral"]
    serve(host=a.host, port=a.port)
