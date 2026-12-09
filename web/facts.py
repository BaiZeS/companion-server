#!/usr/bin/env python3
"""把约束值变成能读的短语。

约束的缺省值是「未填」，但 today/week 原来直接把它拼进句子，用户第一眼
看到的是「你现在手上未填，缓冲 未填 个月」。这里统一处理：
知道就具体说，不知道就说不知道，不把占位符当事实。
"""
from __future__ import annotations

UNKNOWN = ("", "未填", "不确定", "None", "null")


def known(value) -> bool:
    return str(value if value is not None else "").strip() not in UNKNOWN


def offers_phrase(offers) -> str:
    """『没有 offer』/『手上 2 个 offer』/『』"""
    if not known(offers):
        return ""
    text = str(offers).strip()
    if text.startswith("0"):
        return "没有 offer"
    return f"手上 {text} offer"


def buffer_phrase(buffer) -> str:
    """『缓冲 3 个月』/『』"""
    if not known(buffer):
        return ""
    return f"缓冲 {str(buffer).strip()} 个月"


def situation_clause(offers, buffer) -> str:
    """一句完整的话，可以单独成句。"""
    kept = [p for p in (offers_phrase(offers), buffer_phrase(buffer)) if p]
    if not kept:
        return "手上有几个 offer、钱能撑多久，这两条我还不清楚"
    return "你现在" + "，".join(kept)


def money_clause(buffer) -> str:
    """『你手头的钱大概能撑 3 个月』/『你还没说手头的钱能撑多久』"""
    if not known(buffer):
        return "你还没说手头的钱能撑多久"
    return f"你手头的钱大概能撑 {str(buffer).strip()} 个月"
