# 阶段一知识底座（可运行最小版）

> 对应 v3.0 §10 阶段一 W1–W6。当前完成 W1、W2（测试）、W3、W4；W5 检索/过期已通并写入 10 组冲突；W6 为草案（17 可答、2 部分、1 不足）；阶段 0 盲测 harness 见 `../blind/`。

## 快速开始

```bash
cd kb
python3 build_cards.py                 # 411 张卡（402 基础 + 9 补录）
python3 seed_conflicts.py              # 10 组冲突；重建 DB 后需重跑
python3 query.py --stats
python3 query.py --keyword 试用期 --limit 3
python3 acceptance/run_acceptance.py   # 20 问检索级检查
python3 answer.py                      # 20 问回答协议（有证据/不足）
python3 -m unittest discover -s tests -v
```

## 当前结果

| 项 | 结果 |
|---|---|
| 信源登记 | 30 条 curated（制度 8、组织自述 6、从业者 4、二手 8、研究 4）；卡内自动补录至 218 条 |
| 卡表 | 411 张：事实 185、共识 150、约定 60、趋势 16 |
| 粒度 | L0 73、L1 173、L2 120、L3 45 |
| 证据等级 | E1 87、E2 234、E3 50、E4 40 |
| 状态 | active 386、needs_review 25、已过期 74（检索默认排除） |
| 冲突卡 | 10 组已写入，待人工确认 |
| 20 问草案 | 检索 19/20；回答 17 题可答、2 题仅硬条件、1 题不足 |
| 测试 | 9/9 通过 |

## 文件

- `schema.sql` — `knowledge_cards`、`card_sources`、`card_conflicts`、`card_revisions` 四表，加 `sources`/`documents`/`fetch_receipts`。
- `sources.yaml` — W1 的 30 条 curated 信源。
- `build_cards.py` — W4 重切，规则可改；输出 `data/claims_cards.jsonl`。
- `data/supplement_claims.jsonl` — W6 跑出的 9 条补录（2026 届、1222 万、388 万、国考、职业咨询、匹配、试用期、银行延期支付）。
- `ingest.py` — W2 去重/回执/预算；测试用假 fetcher，不联网。
- `query.py` — W5 按类型/粒度/关键词检索；过期默认排除；`--include-expired` 可查。
- `acceptance/questions.yaml` — 20 问草案；`acceptance/run_acceptance.py` 生成 `acceptance_result.json`；`answer.py` 生成 `acceptance/answers.json`，无证据时明确说“不足”。
- `data/review_sample.csv` — 20 张人工复核样表（每类 5 张），填“人工类型/粒度/是否一致”。
- `data/conflicts.json`、`data/stats.json` — 当前冲突组与统计快照；重建后需重跑生成。

## 20 问仍待补的 4 个方向

1. **普通本科第一份工作怎么选**：仍无直接证据，需补招聘方/毕业生追踪研究。
2. **考公还是就业怎么按个人判断**：已有国考公告的硬条件，缺个体决策规则/机会成本数据；标为“部分”。
3. **考公失败后的校招窗口**：已有“市地级主要招录应届”的公告口径，缺择业期/校招时间线；标为“部分”。
4. **国考岗位专业/学历硬限制**：已补 2026 国考公告（专科以上、基层经历、职位条件见招考简章）；具体岗位表仍缺。

这 4 个方向不硬编；等盲测画像/轻量用户 intake 或补采后进 W4。

## 已知简化

- 一条 claim 对应一张卡，尚未做“一 claim 拆多卡”。
- `valid_from` 取来源日期；约定卡半衰期设 36500 天，避免旧法条被误判过期，仍需定期复核。
- 证据等级按来源机构/等级映射，未逐条人工复核；`needs_review` 25 张已显式标出。
- 冲突表已有 10 组候选，均标了验证路径；仍需人工确认是否成立。重建 DB 后要重跑 `seed_conflicts.py`。
- W6 是检索级草案，不是最终回答质量验收；20 问最终版必须来自盲测画像/轻量用户。

## 下一步

1. 人工抽 20 张卡复核类型/粒度，目标一致率 ≥90%。
2. 补 4 个缺口的证据，或明确“不覆盖”。
3. 人工确认 10 组冲突是否成立；不成立的移出，不硬留。
4. 用 20–30 个盲测画像替换 W6 草案问题。