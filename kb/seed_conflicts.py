#!/usr/bin/env python3
"""W5: 写入 10 组冲突候选。冲突不取平均，保留两种说法与验证路径。"""
from __future__ import annotations

import argparse
import sqlite3
from datetime import date
from pathlib import Path

KB = Path(__file__).resolve().parent
DB = KB / "data" / "kb.sqlite3"

CONFLICTS = [
    ("CF-01", "C-M039", "C-M040", "跳槽周期：全样本 23→20 个月 vs 互联网科技 16–18 个月", "回 BOSS 直聘 2020 报告与 2025 行业报告，统一“全行业/互联网科技”样本口径；不能直接平均。"),
    ("CF-02", "C-M041", "C-M042", "跳槽涨薪：3–4 年节点平均 +30% vs 半年内跳槽 70% 低于同龄人", "按“任职时长”分层重算；3–4 年与 <6 个月不是同一人群，结论按分层保留。"),
    ("CF-03", "C-M043", "C-M042", "跳槽动机：为涨工资而跳 vs 半年内跳槽 70% 薪资低于同龄人", "区分“动机”与“结果”；回 BOSS/脉脉问卷与薪酬追踪，检查短期跳槽的样本选择偏差。"),
    ("CF-04", "C-M005", "C-M010", "青年失业率：国内不含在校生 16.9% vs 世界银行 ILO 模型 15.8%", "保留两个口径与定义；只比较方向，不做差值或排名。"),
    ("CF-05", "C-K059", "C-K060", "招聘需求：超六成企业缩减 vs BOSS 营收 +12.4%", "区分“企业招聘量”与“平台营收/货币化率”；回艾瑞与 BOSS 财报，查平台增长是否来自份额提升。"),
    ("CF-06", "C-K050", "C-V003", "教练效果：厂商称 72% 敬业度提升 vs 会谈次数与效果无关", "厂商自报与元分析分层；找第三方对照实验，检查“敬业度”定义与选择偏差。"),
    ("CF-07", "C-S002", "C-S003", "平台期中介：医师样本情绪耗竭 vs 教师样本职业满意度", "两样本职业不同，不能合并；保留两个中介模型，标“样本差异”。"),
    ("CF-08", "C-V005", "C-V006", "反馈效果：平均 d=0.48 vs 反馈不是单一同质处理", "平均效应与异质性并置；按反馈类型/时机分层，禁止用均值代替个体判断。"),
    ("CF-09", "C-K019", "C-K060", "AI 匹配效率：65% 订单 2 小时交付 vs 平台增速与行业增速背离", "区分“匹配效率”与“平台收入”；查订单口径、退款率与企业付费意愿。"),
    ("CF-10", "C-T041", "C-K050", "企业教练：human+AI、无公开个人价 vs 厂商称广泛组织采用", "查企业合同价与个人市场价；厂商案例不能证明个人可购买或效果。"),
]

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=Path, default=DB)
    args = ap.parse_args()
    conn = sqlite3.connect(args.db)
    now = date.today().isoformat()
    for cid, a, b, note, verify in CONFLICTS:
        conn.execute(
            "INSERT OR REPLACE INTO card_conflicts(id,card_id,rival_card_id,conflict_note,verification,created_at) VALUES(?,?,?,?,?,?)",
            (cid, a, b, note, verify, now),
        )
    conn.commit()
    print("conflicts", conn.execute("SELECT COUNT(*) FROM card_conflicts").fetchone()[0])
    conn.close()

if __name__ == "__main__":
    main()
