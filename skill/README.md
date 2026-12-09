# Skill 只读接口（最小版）

> 对应 v3.0 §9：独立应用拥有数据与知识，Skill 只读；写入走应用授权。
> 当前是 Python 只读模块 + CLI，还没有 MCP server、SKILL.md、插件包。

## 接口

对应 v3.0 §2.3 的 8 个工具：

1. `profile_summary(user_id)` — 摘要画像 + 约束图摘要。
2. `profile_detail(user_id, dimension)` — 单维区间 + 证据事件。
3. `knowledge_lookup(keyword, card_type, granularity)` — 知识卡 + 等级 + 有效期。
4. `convention_lookup(scenario)` — 约定卡 + 来源 + 边界。
5. `decision_history(user_id, start, end)` — 中期决策记忆。
6. `plan_status(user_id)` — 计划、动作卡、完成率。
7. `draft_decision(payload)` — 六段式草案骨架，不落库。
8. `handoff_link(user_id, target)` — 授权跳转链接，不写入。

底层 `connect_ro(path)` 一律 `mode=ro`；写操作由 SQLite 拒绝。

## 用法

只读代码（本地库）：

```bash
cd skill
python3 readonly.py --keyword 试用期
python3 readonly.py --card C-X007
python3 -m unittest discover -s tests -v
```

连接独立 Web 应用（Skill 形态）：

```bash
export COMPANION_URL="http://127.0.0.1:8089"
export COMPANION_SKILL_TOKEN="<部署时打印的 Skill token>"
python3 client.py profile_summary
python3 client.py knowledge_lookup --query 试用期
python3 client.py draft_decision --question "先接 offer 还是考公？" --keyword 国考
```

`SKILL.md` 给出 Agent 侧使用规则：只读、证据优先、无依据说“不足”、写入回应用授权。

## 只读证明

`write_probe()` 对知识库执行 `DELETE`，测试预期抛 `sqlite3.OperationalError: attempt to write a readonly database`；6/6 测试通过。

## 边界

- 只读连接，不提供写入函数。
- 画像/记忆默认只返回 active；`proposed` 高敏记忆不暴露给 Skill。
- 不返回删除审计，不返回原始事件正文。
- 没有鉴权/多用户隔离；当前是单机本地库，接入前需加应用层授权。

## 未做

- MCP server / SKILL.md / 插件打包。
- 按用户授权 scope 过滤（当前只按 user_id）。
- 审计日志、速率限制、导出接口。
