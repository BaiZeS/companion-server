#!/usr/bin/env python3
"""任务簿：把「今天做什么」从写死的分支，改成按处境组装。

原来 today.py / week.py 各有一套 if/elif，两者文案互抄，且只读 4 个约束键：
2500 种填写组合只产出 5 个标题。用户填的其它六项（城市、专业、学历、家庭、
地域、状态）对任务内容零影响。

这里改成三层：
1. Facts：把 constraints 解析成可判定的处境（有没有 offer、钱能撑几个月、
   应届身份、专业、城市限制……）；
2. 任务档案（CATALOG）：每条任务声明「什么处境下出现、优先级、文案用什么槽位」；
3. compose()：筛、排、去重、取前 N，再按需挂一条知识库依据。

不引入模型调用：全程纯字符串与规则，单次 <1ms。
"""
from __future__ import annotations

from dataclasses import dataclass

import facts

UNKNOWN = ("", "未填", "None", "null")

# 投递口径：同一个动作，在不同身份下说法不一样
_TRACK = {
    "校招": "校招",
    "社招": "社招",
    "在职": "在职可投",
    "灵活": "不限专业",
}


@dataclass(frozen=True)
class Facts:
    """一次判定用的处境快照。缺省即未知，未知不能当事实用。"""

    offers: str = "未填"
    buffer: str = "未填"
    exam: str = "未填"
    fresh: str = "未填"
    status: str = "未填"
    education: str = "未填"
    major: str = "未填"
    city_tier: str = "未填"
    city_lock: str = "未填"
    family: str = "未填"
    focus: str = ""
    done_last_week: int = 0
    rest_last_week: int = 0

    # ---- 派生判定 ----
    @property
    def has_offer(self) -> bool:
        return facts.known(self.offers) and not str(self.offers).startswith("0")

    @property
    def offer_count(self) -> int:
        text = str(self.offers)
        for n in ("3", "2", "1"):
            if text.startswith(n):
                return int(n)
        return 1 if self.has_offer else 0

    @property
    def buffer_months(self) -> int | None:
        text = str(self.buffer)
        if not facts.known(text):
            return None
        digits = "".join(ch for ch in text if ch.isdigit())
        if text.startswith("不到") or text.startswith("0"):
            return 0
        return int(digits) if digits else None

    @property
    def tight_money(self) -> bool:
        m = self.buffer_months
        return m is not None and m <= 3

    @property
    def preparing_exam(self) -> bool:
        return self.exam in ("认真备考", "在考虑", "考过未上岸", "已进面")

    @property
    def fresh_valid(self) -> bool:
        """应届身份还在（含快到期）。"已非应届"不算。"""
        text = str(self.fresh)
        if "已非" in text or "失效" in text:
            return False
        return "应届" in text

    @property
    def fresh_expiring(self) -> bool:
        text = str(self.fresh)
        if "已非" in text or "失效" in text:
            return False
        return "到期" in text or "快" in text

    @property
    def is_student(self) -> bool:
        return "在读" in str(self.status) or "在读" in str(self.education)

    @property
    def employed(self) -> bool:
        return "在职" in str(self.status)

    @property
    def city_blocked(self) -> bool:
        return str(self.city_lock).startswith("有") or "只" in str(self.city_lock)

    @property
    def family_burden(self) -> bool:
        return "补贴" in str(self.family) or "负担" in str(self.family)

    @property
    def major_known(self) -> bool:
        return facts.known(self.major) and len(str(self.major)) >= 2

    @property
    def track(self) -> str:
        if self.is_student or self.fresh_valid:
            return _TRACK["校招"]
        if self.employed:
            return _TRACK["在职"]
        if self.preparing_exam:
            return _TRACK["灵活"]
        return "不同梯度"


KEY_MAP = {
    "offers": "offers", "economic_buffer_months": "buffer", "exam_track": "exam",
    "fresh_grad": "fresh", "status": "status", "education": "education",
    "major": "major", "city_tier": "city_tier", "city_lock": "city_lock",
    "family_dependency": "family", "week_focus": "focus",
}


def load_facts(conn, user_id: str) -> Facts:
    cons = {r["key"]: r["value"] for r in conn.execute(
        "SELECT key,value FROM constraints WHERE user_id=?", (user_id,))}
    kwargs = {}
    for key, field in KEY_MAP.items():
        if key in cons and facts.known(cons[key]):
            kwargs[field] = cons[key]
    # 上周结果：做完/搁置的条数决定这周加码还是退一档
    try:
        row = conn.execute(
            "SELECT SUM(status='done'), SUM(status='rest') FROM week_items "
            "WHERE user_id=? AND week_start < date('now','weekday 1','-7 day')",
            (user_id,)).fetchone()
        if row:
            kwargs["done_last_week"] = int(row[0] or 0)
            kwargs["rest_last_week"] = int(row[1] or 0)
    except Exception:
        pass
    return Facts(**kwargs)


# ---------------------------------------------------------------- 任务档案
# priority 越大越靠前；None 表示这条不出现。

def _apply_batch(f: Facts) -> dict | None:
    if f.has_offer:
        return None
    n = 5 if (f.buffer_months is None or f.buffer_months <= 6) else 3
    if f.rest_last_week >= 2:
        n = 3  # 上周基本没动，这周先退一档，别一上手就压死
    heads = []
    if f.major_known:
        heads.append("专业对口")
    if f.track != "不同梯度":
        heads.append(f.track)
    head = "、".join(heads[:1]) or "不同梯度"
    return {
        "id": "t_apply",
        "priority": 80,
        "title": f"投 {n} 个{head}的岗位，把反馈记下来",
        "why": (f"{facts.situation_clause(f.offers, f.buffer)}。"
                f"投得太少就下「我不适合」的结论，这个结论站不住脚。"),
        "cost": "3–5 小时" if n >= 5 else "2 小时", "verify": "投递记录表",
        "done_def": f"{n} 份投递，每份写明岗位、渠道、反馈类型",
        "keywords": ["投递"],
    }


def _resume_version(f: Facts) -> dict | None:
    if f.has_offer or f.done_last_week == 0:
        return None  # 没投过就别急着改简历，先拿市场信号
    role = "目标行业" if not f.major_known else "你专业对口的岗位"
    return {
        "id": "t_resume",
        "priority": 45,
        "title": f"把简历改成投{role}的版本",
        "why": "已经有一轮反馈了。同一份简历投所有岗位，等于把反馈信号搅浑。",
        "cost": "1–2 小时", "verify": "改完再投 1 份试水",
        "done_def": "改出一版，写明改了哪三处、为什么改",
        "keywords": ["简历"],
    }


def _offer_terms(f: Facts) -> dict | None:
    if not f.has_offer:
        return None
    if f.offer_count >= 2:
        return {
            "id": "t_offer_compare",
            "priority": 95,
            "title": "把两个 offer 摊成一张对照表",
            "why": (f"你{facts.offers_phrase(f.offers)}。两个 offer 放一起看，"
                    f"比分别想清楚快得多：城市、钱、成长、稳定性，各打一分。"),
            "cost": "40 分钟", "verify": "写成表格",
            "done_def": "四个维度各有一个分数，并能说清最在意哪个",
            "keywords": ["offer", "试用期", "违约"],
        }
    return {
        "id": "t_offer_terms",
        "priority": 95,
        "title": "把 offer 的关键条款写成一行事实",
        "why": (f"你{facts.offers_phrase(f.offers)}。试用期、转正条件、违约金、"
                f"提前几天提离职，这四条不清楚就先别签。"),
        "cost": "30 分钟", "verify": "合同原文",
        "done_def": "四条都写下来，写在同一个地方",
        "keywords": ["试用期", "违约金", "离职"],
    }


def _cash(f: Facts) -> dict | None:
    return {
        "id": "t_cash",
        "priority": 70,
        "title": "把每月真实支出算清楚",
        "why": (f"{facts.money_clause(f.buffer)}。这个数决定你能不能全职备考，"
                f"也决定要不要接低收入起步。"),
        "cost": "30 分钟", "verify": "银行流水对一遍",
        "done_def": "写出一行：每月固定支出多少，能撑几个月",
        "keywords": ["支出"],
    }


def _cash_focus(f: Facts) -> dict | None:
    if f.focus != "先解决现金流":
        return None
    return {
        "id": "t_cash_focus",
        "priority": 100,
        "title": "把现金情况算成一行数",
        "why": "你在复盘里说先解决钱。这个数不清，后面所有决定都是猜的。",
        "cost": "40 分钟", "verify": "银行流水对一遍",
        "done_def": "写出一行：每月要花多少、还能撑几个月、缺口多少",
        "keywords": ["支出"],
    }


def _rest_day(f: Facts) -> dict | None:
    if f.focus != "先歇一歇":
        return None
    return {
        "id": "t_rest_day",
        "priority": 100,
        "title": "给自己排一天完全不碰求职的事",
        "why": "你在复盘里说想歇一歇。休息要排进计划，不然会变成内疚。",
        "cost": "一天", "verify": "自己记一下那天做了什么",
        "done_def": "那天真的没打开招聘软件",
        "keywords": [],
    }


def _exam_schedule(f: Facts) -> dict | None:
    if f.focus != "备考":
        return None
    return {
        "id": "t_exam_schedule",
        "priority": 100,
        "title": "确认今年的考试时间表和报名条件",
        "why": "你在复盘里把重心放到备考。先确认硬条件，再谈复习计划。",
        "cost": "1 小时", "verify": "公告原文",
        "done_def": "写出：报名截止日、考试日、你差哪一条",
        "keywords": ["国考", "应届"],
    }


def _exam_conditions(f: Facts) -> dict | None:
    if not f.preparing_exam:
        return None
    if f.exam in ("认真备考", "已进面"):
        return {
            "id": "t_exam_mock",
            "priority": 75,
            "title": "掐表做一套真题，先估个分",
            "why": "备考最怕的是不知道自己现在几分。估一次分，复习计划才有靶子。",
            "cost": "2 小时", "verify": "计时记录",
            "done_def": "写出总分、各模块得分、最该补的一块",
            "keywords": ["国考"],
        }
    return {
        "id": "t_exam_cond",
        "priority": 75,
        "title": "查清目标岗位的三条硬条件",
        "why": "专业、学历、基层经历，缺一条这条路上这一年就白费。先查清楚再决定要不要投入。",
        "cost": "1 小时", "verify": "岗位表原文",
        "done_def": "三条条件逐条写下「符合 / 不符合」，缺哪条写明",
        "keywords": ["国考", "应届"],
    }


def _ask_practitioner(f: Facts) -> dict | None:
    who = "同专业的从业者" if f.major_known else "目标行业的从业者"
    return {
        "id": "t_ask",
        "priority": 50,
        "title": f"找 1 位{who}问 3 个具体问题",
        "why": "你要的是能核对的事实，不是「感觉还行」。三个人里问通一个就够。",
        "cost": "30 分钟", "verify": "聊天记录里三条事实",
        "done_def": "拿到 3 条能写进简历或判断的具体信息",
        "keywords": [],
    }


def _fresh_window(f: Facts) -> dict | None:
    if not f.fresh_expiring:
        return None
    return {
        "id": "t_fresh",
        "priority": 85,
        "title": "确认应届身份还能用到哪天、哪些岗位认它",
        "why": "应届身份是限时资源。过期一天，校招入口就关一整年。",
        "cost": "40 分钟", "verify": "公告或 HR 原话",
        "done_def": "写出：失效日期、还能用的岗位类型、要不要赶这一批",
        "keywords": ["应届", "校招"],
    }


def _city_list(f: Facts) -> dict | None:
    if not f.city_blocked:
        return None
    return {
        "id": "t_city",
        "priority": 65,
        "title": "把只接受的城市列出来，查这些城市本月在招的岗位数",
        "why": "地域限制放在心里，就会变成「投了也没用」的自我劝退。写成数字才知道要不要松。",
        "cost": "1 小时", "verify": "招聘网站搜索结果",
        "done_def": "每个城市一行：在招岗位数、你够条件的条数",
        "keywords": ["城市", "落户"],
    }


def _family_budget(f: Facts) -> dict | None:
    if not f.family_burden:
        return None
    return {
        "id": "t_family",
        "priority": 60,
        "title": "把每月必须给家里的钱算进预算",
        "why": "这笔钱不写进预算，就会在每个月月底变成意外。算清楚才知道哪些工作不能选。",
        "cost": "20 分钟", "verify": "和家里核对一次",
        "done_def": "写出：每月固定给多少、最紧的一个月能少给多少",
        "keywords": ["家庭"],
    }


def _employed_move(f: Facts) -> dict | None:
    if not f.employed:
        return None
    return {
        "id": "t_employed",
        "priority": 55,
        "title": "在职投递：先定 3 家，别让简历落到现任公司",
        "why": "在职找工作最怕的不是被拒，是被现在的公司知道。先划掉有业务往来的公司。",
        "cost": "40 分钟", "verify": "名单写下来",
        "done_def": "3 家目标 + 一份要避开的公司名单",
        "keywords": ["离职", "竞业限制"],
    }


def _education_gate(f: Facts) -> dict | None:
    edu = str(f.education)
    if not facts.known(edu) or "本科（双一流" in edu or "硕士" in edu:
        return None
    return {
        "id": "t_edu",
        "priority": 40,
        "title": "查一遍招聘启事里的学历硬门槛",
        "why": "有些岗位写着「本科及以上」其实卡院校，有些写着「不限」却要专业对口。先分清哪条是真门槛。",
        "cost": "40 分钟", "verify": "10 条 JD 原文",
        "done_def": "10 条里标出几条你能投、几条卡死在哪",
        "keywords": [],
    }


def _review_round(f: Facts) -> dict | None:
    if f.done_last_week < 2:
        return None
    return {
        "id": "t_review",
        "priority": 35,
        "title": "把这周投过的岗位按反馈分三类",
        "why": "有反馈的、没回音的、直接被拒的，三类要分开看。混在一起只会得出「行情不好」这一个结论。",
        "cost": "40 分钟", "verify": "投递记录表",
        "done_def": "三类各写一条：哪一类最多，下一步动哪一类",
        "keywords": [],
    }




def _time_blocks(f: Facts) -> dict | None:
    return {
        "id": "t_time",
        "priority": 20,
        "title": "把这一周的时间排出来，标出能找工作的时段",
        "why": "不是没时间，是不知道时间在哪。先把它落到具体的小时上，再谈做不做得到。",
        "cost": "20 分钟", "verify": "日历上真的标了",
        "done_def": "标出 3 个能用的时段，各写清用来做什么",
        "keywords": [],
    }


def _market_scan(f: Facts) -> dict | None:
    if f.has_offer:
        return None
    return {
        "id": "t_market",
        "priority": 25,
        "title": "翻 10 条招聘启事，把「我会的」和「要我会的」分开",
        "why": "看清楚差的是经验、证书还是作品，比多投十份更能改结果。",
        "cost": "1 小时", "verify": "10 条 JD 原文",
        "done_def": "两列各写 5 条，缺的那几条排出先后",
        "keywords": [],
    }


def _interview_prep(f: Facts) -> dict | None:
    if f.exam != "已进面" and not f.has_offer:
        return None
    what = "考公面试" if f.exam == "已进面" else "offer 之后的终面"
    return {
        "id": "t_interview",
        "priority": 88,
        "title": f"{what}最常问的 5 个问题，各写一版答案",
        "why": "临场发挥是运气，写下来才是准备。答一遍就知道哪条会卡住。",
        "cost": "1 小时", "verify": "录音或写下来",
        "done_def": "5 个问题各有一个不超过 1 分钟的答案",
        "keywords": ["面试"],
    }


def _campus_timeline(f: Facts) -> dict | None:
    if not (f.is_student or f.fresh_valid):
        return None
    return {
        "id": "t_campus",
        "priority": 72,
        "title": "把今年校招的时间线拉出来，标出还赶得上的批次",
        "why": "校招是按批次关门的。不知道下一批什么时候开，就会一直等一个已经过去的窗口。",
        "cost": "40 分钟", "verify": "官方校招页",
        "done_def": "写出 3 个批次：开启时间、截止时间、你赶不赶得上",
        "keywords": ["应届"],
    }


def _city_compare(f: Facts) -> dict | None:
    if f.city_blocked or not facts.known(f.city_tier):
        return None
    if str(f.city_tier) in ("未填", ""):
        return None
    return {
        "id": "t_city_compare",
        "priority": 38,
        "title": f"对比{f.city_tier}和另一个城市的同类岗位：数量、起薪、门槛",
        "why": "只在一个城市里看，会把「这里没有」当成「没有」。多一个坐标，判断才成立。",
        "cost": "1 小时", "verify": "两个招聘网站的搜索结果",
        "done_def": "两个城市各写一行：岗位数、起薪区间、卡不卡学历",
        "keywords": ["城市", "起薪"],
    }


def _bridge_income(f: Facts) -> dict | None:
    m = f.buffer_months
    if m is None or m > 3 or f.has_offer:
        return None
    return {
        "id": "t_bridge",
        "priority": 90,
        "title": "找一份能覆盖房租的过渡收入，先谈条件再答应",
        "why": f"你{facts.buffer_phrase(f.buffer)}。钱太紧的时候，先止血再谈方向，"
               f"但要谈清楚每周占多少小时、会不会影响投递。",
        "cost": "半天", "verify": "把条件写下来",
        "done_def": "写清：每周几小时、给多少钱、什么时候能停",
        "keywords": ["工资", "起薪"],
    }


def _referral(f: Facts) -> dict | None:
    if f.has_offer or not f.major_known:
        return None
    return {
        "id": "t_referral",
        "priority": 42,
        "title": "找你专业里已经工作的 2 个人，问能不能内推",
        "why": "内推不是求人，是把你的简历放到能被人看见的地方。问两个就够，不用广撒。",
        "cost": "30 分钟", "verify": "聊天记录",
        "done_def": "2 个人回过话，其中一个给了具体岗位",
        "keywords": ["简历"],
    }


def _work_sample(f: Facts) -> dict | None:
    if f.has_offer or not f.major_known:
        return None
    return {
        "id": "t_sample",
        "priority": 30,
        "title": "做一份 1 页的作品或案例，放在简历后面",
        "why": "没有工作经历的时候，一份能看的作品比十行自我评价有用。",
        "cost": "2 小时", "verify": "能直接发出去的文件",
        "done_def": "1 页，写清你解决的是什么问题、怎么做的",
        "keywords": [],
    }


CATALOG = (
    _offer_terms, _cash_focus, _rest_day, _exam_schedule,
    _fresh_window, _apply_batch, _exam_conditions, _cash,
    _city_list, _family_budget, _employed_move, _ask_practitioner,
    _resume_version, _education_gate, _review_round,
    _market_scan, _interview_prep, _campus_timeline, _bridge_income,
    _referral, _city_compare, _work_sample, _time_blocks,
)


def compose(f: Facts, limit: int = 4, evidence=None) -> list[dict]:
    """按处境组装任务列表；标题去重，最多 limit 条。

    evidence: 可选回调 keyword -> dict，返回一条知识库依据；不给就不挂。
    """
    picked: list[dict] = []
    for builder in CATALOG:
        item = builder(f)
        if not item:
            continue
        picked.append(item)

    picked.sort(key=lambda x: -x["priority"])
    seen: set[str] = set()
    out: list[dict] = []
    for item in picked:
        if item["title"] in seen:
            continue
        seen.add(item["title"])
        row = {k: v for k, v in item.items() if k not in ("priority", "keywords")}
        if evidence and item.get("keywords"):
            hit = None
            for kw in item["keywords"]:
                hit = evidence(kw)
                if hit:
                    break
            if hit:
                row["basis"] = hit
        out.append(row)
        if len(out) >= limit:
            break
    return out


def basis_from_cards(cards: list[dict]) -> dict | None:
    """把知识卡裁成一句能给人看的依据。"""
    for c in cards or []:
        claim = (c.get("claim") or "").strip()
        if not claim:
            continue
        return {
            "claim": claim[:80],
            "level": c.get("evidence_level") or "",
            "valid_from": c.get("valid_from") or "",
            "id": c.get("id") or "",
        }
    return None