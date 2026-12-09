#!/usr/bin/env python3
"""决策模型客户端：调用可选的外部决策模型（Jev /systemone 协议）。

用途有两个：
1. 判断用户这句话是不是在回答刚才那个追问；
2. 把口语答案归到固定选项上（多分类），比关键词匹配稳。

协议（实测）：
    POST {base}/systemone
    {"model":"decision-model","state":"<上下文>",
     "questions":{"q1":{"text":"...","type":"choice","criteria":{"yes":"...","no":"..."}}}}
    -> {"answers":{"q1":{"choice":"yes","confidence":0.9,"probabilities":{...}}}}

模型不可用、超时、返回异常时一律返回 None，由调用方退回规则判断。
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

DECISION_URL = os.getenv("SAG_DECISION_URL", "").strip()
DECISION_KEY = os.getenv("SAG_DECISION_KEY", "").strip()
DECISION_MODEL = os.getenv("SAG_DECISION_MODEL", "decision-model").strip()
DECISION_TIMEOUT = int(os.getenv("DECISION_TIMEOUT_SECONDS", "12"))
MIN_CONFIDENCE = float(os.getenv("DECISION_MIN_CONFIDENCE", "0.55"))

# 由 app 注入：返回 False 表示今天额度用完，不再调模型
BUDGET: object = None


def configured() -> bool:
    return bool(DECISION_URL and DECISION_KEY)


def _endpoint() -> str:
    url = DECISION_URL.rstrip("/")
    if url.endswith("/systemone") or url.endswith("/decisions"):
        return url
    return url + "/systemone"


def decide(state: str, questions: dict[str, dict]) -> dict | None:
    """调用决策模型；失败或额度用完返回 None。"""
    if not configured() or not questions:
        return None
    if callable(BUDGET) and not BUDGET():
        return None
    payload = {
        "model": DECISION_MODEL,
        "state": state,
        "questions": {
            qid: {"text": q["text"], "type": "choice", "criteria": q["criteria"]}
            for qid, q in questions.items()
        },
    }
    req = urllib.request.Request(
        _endpoint(), data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {DECISION_KEY}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=DECISION_TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, ValueError):
        return None
    except Exception:
        return None
    answers = data.get("answers") or {}
    out = {}
    for qid, ans in answers.items():
        choice = ans.get("choice")
        conf = ans.get("confidence")
        probs = ans.get("probabilities") or {}
        # 有些实现返回的 confidence 是概率本身，有些是概率的对数/差值；用最大值兜底
        if not isinstance(conf, (int, float)) or conf <= 0:
            conf = max(probs.values()) if probs else None
        out[qid] = {"choice": choice, "confidence": conf, "probabilities": probs}
    return out or None


def is_answer(context: str, question: str, message: str) -> tuple[bool, float] | None:
    """判断 message 是否在回答 question。返回 (是否, 置信度)；不可用时返回 None。"""
    state = (
        f"上一轮我问了用户一个问题：{question}\n"
        f"用户最新的回复是：{message}\n"
        f"之前聊到的背景：{context}"
    )
    res = decide(state, {"q1": {
        "text": "用户最新的回复，是在回答我刚才问的那个问题吗？",
        "criteria": {
            "yes": "是在回答那个问题，给出了对应的信息",
            "no": "没有回答那个问题，是在说别的，或者只是继续抱怨/叙述",
        },
    }})
    if not res or "q1" not in res:
        return None
    ans = res["q1"]
    conf = ans.get("confidence") or 0.0
    return ans.get("choice") == "yes", float(conf)


def pick_bucket(context: str, question: str, message: str, buckets: dict[str, str]) -> str | None:
    """把口语回答归到固定选项。buckets: {选项码: 说明}。置信度不够返回 None。"""
    state = (
        f"我问用户：{question}\n"
        f"用户回答：{message}\n"
        f"背景：{context}"
    )
    res = decide(state, {"q1": {
        "text": "用户的回答，最接近下面哪一类？",
        "criteria": {k: v for k, v in buckets.items()},
    }})
    if not res or "q1" not in res:
        return None
    ans = res["q1"]
    if (ans.get("confidence") or 0) < MIN_CONFIDENCE:
        return None
    return ans.get("choice")
