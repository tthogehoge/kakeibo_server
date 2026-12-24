"""標準ライブラリのみのWeb UI。  python -m kakeibo.web  → http://127.0.0.1:8000"""
from __future__ import annotations
import argparse, tempfile, os
from email import message_from_bytes
from email.policy import HTTP
from html import escape as h
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, urlencode
from .profile import load_profiles
from .parse import parse_file
from .db import connect, insert_many
from .categorize import load_rules, make_categorizer

CFG = {"db": "kakeibo.db", "profiles": "profiles", "rules": "rules.toml"}
CATS = ["食費", "住居", "光熱費", "通信費", "交通費", "日用品", "通販", "医療", "娯楽", "給与", "未分類", "収入(未分類)"]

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
"""


def yen(n): return f"{n:,}"
def cls(n): return "pos" if n > 0 else "neg" if n < 0 else ""


def page(title, body, msg="", err=False):
    m = f'<div class="msg{" err" if err else ""}">{h(msg)}</div>' if msg else ""
    return f"""<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{h(title)} - 家計簿</title><style>{CSS}</style>
<header><b>家計簿</b><a href="/">ダッシュボード</a><a href="/transactions">明細</a><a href="/import">取り込み</a></header>
<main>{m}{body}</main></html>"""


def bar_chart(rows):
    """月別 収入(緑)/支出(赤) の簡易SVG棒グラフ"""
    if not rows: return "<p>データがありません。</p>"
    mx = max(max(r["inc"] or 0, -(r["exp"] or 0)) for r in rows) or 1
    w, hh, bw = 60 * len(rows) + 40, 220, 18
    s = [f'<svg width="{w}" height="{hh + 30}" role="img">']
    for i, r in enumerate(rows):
        x = 30 + i * 60
        ih = (r["inc"] or 0) / mx * hh; eh = -(r["exp"] or 0) / mx * hh
        s.append(f'<rect x="{x}" y="{hh - ih}" width="{bw}" height="{ih}" fill="#2e9d57"><title>収入 {yen(r["inc"] or 0)}</title></rect>')
        s.append(f'<rect x="{x + bw + 2}" y="{hh - eh}" width="{bw}" height="{eh}" fill="#d9534f"><title>支出 {yen(-(r["exp"] or 0))}</title></rect>')
        s.append(f'<text x="{x + bw}" y="{hh + 16}" font-size="11" text-anchor="middle">{r["m"][2:]}</text>')
    s.append(f'<line x1="20" y1="{hh}" x2="{w}" y2="{hh}" stroke="#999"/></svg>')
    return "".join(s)


def dashboard(q):
    con = connect(CFG["db"])
    months = con.execute("SELECT substr(date,1,7) m, SUM(CASE WHEN amount>0 THEN amount END) inc,"
                         " SUM(CASE WHEN amount<0 THEN amount END) exp, SUM(amount) net"
                         " FROM transactions GROUP BY m ORDER BY m").fetchall()
    sel = q.get("month", [months[-1]["m"] if months else ""])[0]
    cats = con.execute("SELECT category, SUM(amount) s FROM transactions WHERE amount<0 AND substr(date,1,7)=?"
                       " GROUP BY category ORDER BY s", (sel,)).fetchall()
    tot = -sum(c["s"] for c in cats) or 1
    opts = "".join(f'<option value="{m["m"]}"{" selected" if m["m"] == sel else ""}>{m["m"]}</option>' for m in reversed(months))
    trs = "".join(f'<tr><td><a href="/transactions?month={r["m"]}">{r["m"]}</a></td><td class="n pos">{yen(r["inc"] or 0)}</td>'
                  f'<td class="n neg">{yen(r["exp"] or 0)}</td><td class="n {cls(r["net"])}">{yen(r["net"])}</td></tr>' for r in reversed(months))
    crow = "".join(f'<tr><td><a href="/transactions?month={sel}&category={h(c["category"] or "")}">{h(c["category"] or "")}</a></td>'
                   f'<td class="n neg">{yen(c["s"])}</td><td style="width:45%"><div style="background:#d9534f;height:10px;width:{-c["s"] / tot * 100:.1f}%"></div></td>'
                   f'<td class="n">{-c["s"] / tot * 100:.1f}%</td></tr>' for c in cats)
    body = f"""<div class="card"><h3>月別収支</h3>{bar_chart(months)}
<table><tr><th>月</th><th class="n">収入</th><th class="n">支出</th><th class="n">差引</th></tr>{trs}</table></div>
<div class="card"><h3>カテゴリ別支出</h3><form class="filters"><select name="month" onchange="this.form.submit()">{opts}</select></form>
<table>{crow or "<tr><td>データなし</td></tr>"}</table></div>"""
    return page("ダッシュボード", body)


def transactions(q, msg=""):
    con = connect(CFG["db"])
    g = lambda k: q.get(k, [""])[0]
    sql, args = "SELECT * FROM transactions WHERE 1=1", []
    for k, col in (("month", "substr(date,1,7)"), ("account", "account"), ("category", "category")):
        if g(k): sql += f" AND {col}=?"; args.append(g(k))
    if g("q"): sql += " AND description LIKE ?"; args.append(f"%{g('q')}%")
    rows = con.execute(sql + " ORDER BY date DESC, id DESC LIMIT 500", args).fetchall()
    accts = [r[0] for r in con.execute("SELECT DISTINCT account FROM transactions")]
    catall = sorted(set(CATS) | {r[0] for r in con.execute("SELECT DISTINCT category FROM transactions") if r[0]})
    sel = lambda cur, vals, name: f'<select name="{name}"><option value="">{name_jp[name]}: すべて</option>' + "".join(
        f'<option{" selected" if v == cur else ""}>{h(v)}</option>' for v in vals) + "</select>"
    name_jp = {"account": "口座", "category": "カテゴリ"}
    back = h(urlencode({k: v[0] for k, v in q.items()}))
    trs = ""
    for r in rows:
        co = "".join(f'<option{" selected" if c == r["category"] else ""}>{h(c)}</option>' for c in catall)
        trs += (f'<tr><td>{r["date"]}</td><td>{h(r["account"])}</td><td>{h(r["description"])}</td>'
                f'<td class="n {cls(r["amount"])}">{yen(r["amount"])}</td>'
                f'<td><form class="inline" method="post" action="/category"><input type="hidden" name="id" value="{r["id"]}">'
                f'<input type="hidden" name="back" value="{back}"><select name="category" onchange="this.form.submit()">{co}</select> '
                f'<label title="同じ摘要の明細すべてに適用"><input type="checkbox" name="all" value="1">同摘要も</label></form></td></tr>')
    total = sum(r["amount"] for r in rows)
    body = f"""<div class="card"><form class="filters" method="get">
<input type="month" name="month" value="{h(g('month'))}">{sel(g('account'), accts, 'account')}{sel(g('category'), catall, 'category')}
<input name="q" placeholder="摘要を検索" value="{h(g('q'))}"><button>絞り込み</button> <a href="/transactions">クリア</a></form>
<p>{len(rows)}件 / 合計 <b class="{cls(total)}">{yen(total)}</b> 円（最大500件表示）</p>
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


def set_category(f):
    con = connect(CFG["db"])
    cat = f.get("category", "")
    if f.get("all"):
        con.execute("UPDATE transactions SET category=? WHERE description=(SELECT description FROM transactions WHERE id=?)", (cat, f["id"]))
    else:
        con.execute("UPDATE transactions SET category=? WHERE id=?", (cat, f["id"]))
    con.commit()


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
            else: self._send(page("404", "<p>ページがありません</p>"), 404)
        except Exception as e:
            self._send(page("エラー", "", f"{type(e).__name__}: {e}", True), 500)

    def log_message(self, *a): pass


def serve(host="127.0.0.1", port=8000):
    print(f"http://{host}:{port}  (Ctrl+C で終了)")
    ThreadingHTTPServer((host, port), H).serve_forever()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="kakeibo.db"); ap.add_argument("--profiles", default="profiles")
    ap.add_argument("--rules", default="rules.toml"); ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args(); CFG.update(db=a.db, profiles=a.profiles, rules=a.rules); serve(port=a.port)
