"""CSV/PDF -> 共通形式 Transaction への変換。"""
from __future__ import annotations
import csv, io, re, unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from .profile import Profile


@dataclass
class Tx:
    date: date
    description: str
    amount: int          # 入金=+ / 出金=-  (円)
    balance: int | None = None
    raw: str = ""


ERA = {"R": 2018, "H": 1988, "S": 1925, "令和": 2018, "平成": 1988, "昭和": 1925}


def parse_amount(s) -> int | None:
    if s is None: return None
    s = unicodedata.normalize("NFKC", str(s)).strip()
    if s in ("", "-", "−"): return None
    neg = s.startswith("(") and s.endswith(")") or s.startswith(("-", "▲", "△", "−"))
    s = re.sub(r"[^\d.]", "", s)
    if not s: return None
    v = int(float(s))
    return -v if neg else v


def parse_date(s: str, fmt: str, era: bool = False) -> date:
    s = unicodedata.normalize("NFKC", str(s)).strip()
    if era:
        m = re.match(r"(令和|平成|昭和|[RHS])\s*(\d+|元)\D+(\d+)\D+(\d+)", s)
        if not m: raise ValueError(f"和暦を解釈できません: {s}")
        y = 1 if m[2] == "元" else int(m[2])
        return date(ERA[m[1]] + y, int(m[3]), int(m[4]))
    for f in (fmt, "%Y/%m/%d", "%Y-%m-%d", "%Y%m%d", "%Y年%m月%d日"):
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            continue
    raise ValueError(f"日付を解釈できません: {s}")


def _clean(s) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(s or ""))).strip()


def _col(row: list[str], header: list[str] | None, key):
    if key is None: return None
    if isinstance(key, int): return row[key] if key < len(row) else None
    if header is None: raise KeyError(f"見出し行がないため列名 '{key}' は使えません。列番号で指定してください")
    names = [_clean(h) for h in header]
    if _clean(key) not in names:
        raise KeyError(f"列 '{key}' が見つかりません。見出し: {names}")
    i = names.index(_clean(key))
    return row[i] if i < len(row) else None


def _matches(value, expected: str | list) -> bool:
    values = expected if isinstance(expected, list) else [expected]
    return _clean(value) in [_clean(v) for v in values]


def rows_to_txs(rows: list[list[str]], p: Profile, has_header: bool = True) -> list[Tx]:
    header = rows[0] if has_header else None
    body = rows[1:] if has_header else rows
    if (p.filter_column is None) != (p.filter_value is None):
        raise ValueError("filter_column と filter_value は両方指定してください")
    out: list[Tx] = []
    for row in body:
        if not any(_clean(c) for c in row): continue
        if p.filter_column is not None:
            if not _matches(_col(row, header, p.filter_column), p.filter_value):
                continue
        ds = _col(row, header, p.date)
        try:
            d = parse_date(ds, p.date_format, p.era)
        except (ValueError, TypeError):
            continue    # 合計行・注記行などは読み飛ばす
        if p.amount is not None:
            amt = parse_amount(_col(row, header, p.amount))
            amt = None if amt is None else amt * p.amount_sign
        else:
            dep = parse_amount(_col(row, header, p.deposit)) or 0
            wd = parse_amount(_col(row, header, p.withdrawal)) or 0
            amt = abs(dep) - abs(wd)
        if amt is None: continue
        keys = p.description if isinstance(p.description, list) else [p.description]
        desc = " ".join(x for x in (_clean(_col(row, header, k)) for k in keys) if x and x not in ("-", "－"))
        bal = parse_amount(_col(row, header, p.balance)) if p.balance is not None else None
        out.append(Tx(d, desc, amt, bal, ",".join(row)))
    return out


def rows_to_snapshots(rows: list[list[str]], p: Profile, has_header: bool = True) -> list[dict]:
    """残高スナップショット用CSVをパースして、スナップショットのdictリストを返す。

    各行が個別の預入・残高レコードに対応する（定期預金など）。
    返すdictのキー: account, date, balance, note
    note はJSON文字列（列名をキーとしたオブジェクト）。
    """
    import json
    header = rows[0] if has_header else None
    body = rows[1:] if has_header else rows
    if (p.filter_column is None) != (p.filter_value is None):
        raise ValueError("filter_column と filter_value は両方指定してください")
    if p.balance is None:
        raise ValueError("balanceタイプでは balance 列の指定が必要です")
    out: list[dict] = []
    for row in body:
        if not any(_clean(c) for c in row): continue
        if p.filter_column is not None:
            if not _matches(_col(row, header, p.filter_column), p.filter_value):
                continue
        if p.current:
            d = date.today()
        else:
            ds = _col(row, header, p.date)
            try:
                d = parse_date(ds, p.date_format, p.era)
            except (ValueError, TypeError):
                continue    # 合計行・注記行などは読み飛ばす
        bal = parse_amount(_col(row, header, p.balance))
        if bal is None: continue
        bal *= p.amount_sign    # 借入残高は -1 で負債にする
        # 備考列をJSONオブジェクトとして保存（列名をキーにする）
        note_obj = {}
        if p.note is not None:
            keys = p.note if isinstance(p.note, list) else [p.note]
            for k in keys:
                v = _clean(_col(row, header, k))
                if v and v not in ("-", "－"):
                    note_obj[str(k)] = v
        out.append({
            "account": p.account,
            "date": d.isoformat(),
            "balance": bal,
            "note": json.dumps(note_obj, ensure_ascii=False) if note_obj else "",
            "current": p.current,
        })
    return out


def parse_csv(path: str | Path, p: Profile) -> list[Tx]:
    text = Path(path).read_bytes().decode(p.encoding)
    rows = list(csv.reader(io.StringIO(text), delimiter=p.delimiter))
    rows = rows[p.header_row:]
    if p.skip_footer: rows = rows[:-p.skip_footer]
    has_header = isinstance(p.date, str)
    return rows_to_txs(rows, p, has_header=has_header)


def parse_csv_snapshots(path: str | Path, p: Profile) -> list[dict]:
    """残高スナップショット用CSVをパース。"""
    text = Path(path).read_bytes().decode(p.encoding)
    rows = list(csv.reader(io.StringIO(text), delimiter=p.delimiter))
    rows = rows[p.header_row:]
    if p.skip_footer: rows = rows[:-p.skip_footer]
    has_header = isinstance(p.date, str)
    return rows_to_snapshots(rows, p, has_header=has_header)


def parse_pdf(path: str | Path, p: Profile) -> list[Tx]:
    import pdfplumber
    rows: list[list[str]] = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            for tbl in page.extract_tables(p.pdf_table_settings or None):
                rows += [[c or "" for c in r] for r in tbl]
    rows = rows[p.header_row:]
    return rows_to_txs(rows, p, has_header=isinstance(p.date, str))


def parse_file(path: str | Path, p: Profile) -> list[Tx]:
    return parse_pdf(path, p) if p.type == "pdf" else parse_csv(path, p)


def parse_snapshots_file(path: str | Path, p: Profile) -> list[dict]:
    """残高スナップショット用ファイルをパース（CSVのみ）。"""
    return parse_csv_snapshots(path, p)
