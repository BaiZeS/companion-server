---
name: companion-mentor
description: 连接个人成长导师独立应用，只读查询画像、约束、知识卡、约定卡、决策历史、计划状态，并生成不落库的六段式决策草案。适用于毕业第一份工作、考公/就业分叉、行业隐性规则等场景。
---

# 个人成长导师（只读 Skill）

这个 Skill 不存数据、不写数据。所有事实、画像、记忆、计划都在用户的独立应用里；本 Skill 只通过 HTTP 读取，写入必须让用户回到应用里授权。

## 配置

需要两个环境变量：

```bash
export COMPANION_URL="http://127.0.0.1:8089"
export COMPANION_SKILL_TOKEN="<应用管理员提供的只读 token>"
```

`COMPANION_URL` 是应用地址；`COMPANION_SKILL_TOKEN` 只能读，不能写。

## 工具

在 `skill/` 目录下运行：

```bash
python3 client.py profile_summary
python3 client.py profile_detail --dimension risk
python3 client.py knowledge_lookup --query 试用期
python3 client.py convention_lookup --scenario 竞业限制
python3 client.py decision_history
python3 client.py plan_status
python3 client.py draft_decision --question "先接 offer 还是全职考公？" --keyword 国考
python3 client.py handoff_link --target write
python3 client.py wiki_search --q 考公
python3 client.py wiki_page --path 档案/约束图.md
```

| 工具 | 用途 |
|---|---|
| `profile_summary` | 摘要画像 + 约束 |
| `profile_detail` | 单维区间 + 证据 |
| `knowledge_lookup` | 事实/共识/趋势卡 + 来源 + 日期 |
| `convention_lookup` | 约定卡 + 边界 |
| `decision_history` | 过往决策 |
| `plan_status` | 计划、动作、完成率 |
| `draft_decision` | 六段式草案，不落库 |
| `handoff_link` | 需要写入时跳回应用授权 |
| `wiki_pages` | 列出记忆 wiki 页面 |
| `wiki_page` | 读某一页（约束、画像、决策、成长、对话） |
| `wiki_search` | 在记忆 wiki 里检索（SAG 检索，含行号） |

## 使用规则

1. 先 `profile_summary`，再查具体知识；没有画像时先让用户补约束。
2. 任何结论必须带卡 ID、证据等级、日期；没有证据就说“不足”，不要补事实。
3. 不做诊断、治疗、筛查；出现自伤/危机信号，停止分析，提示 12356 与线下资源。
4. 不承诺 offer、上岸、晋升、加薪；不给“性格适合什么”的标签。
5. 需要写入时用 `handoff_link` 让用户回应用确认，不在 Skill 里落库。
6. 用户问「你记得我什么」时，读 `wiki_page`，把原文给用户看，不要转述成结论。
