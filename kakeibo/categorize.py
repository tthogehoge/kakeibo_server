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
