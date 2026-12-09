# 阶段二最小记忆层（可运行）

> 对应 v3.0 §5–§6：三层记忆、六维画像、约束图、证据绑定、高敏确认、长期版本化、删除真删。
> 当前是 schema + CRUD + 检索/短期归档/月度对账 + 测试；还没有 UI、语义检索、加密与备份。

## 快速开始

```bash
cd memory
python3 -m unittest discover -s tests -v
python3 recall.py --user U1 --search 家庭
python3 recall.py --user U1 --archive-short 14
python3 recall.py --user U1 --reconcile
```

## 表

- `users` / `events` — 用户与原始事件；事件是记忆的唯一证据来源。
- `memory_items` — 短期 / 中期 / 长期三层；状态 `proposed/active/deleted`。
- `memory_evidence` — 记忆与事件绑定；没有证据不能建记忆。
- `memory_revisions` — 每次修订保留旧值、新值、理由、时间；长期层只增版本。
- `profile_dims` — 六维画像，只存区间 `low/high` + 证据 + 反证，不存人格标签。
- `constraints` — 约束图；经济缓冲、家庭、地域、身份、时间窗口。
- `plans` / `actions` — 30 天计划与动作卡；完成率可查。
- `audit_deletions` — 删除审计，只留 id/时间/理由，不留内容。

## 检索/归档/对账

- `recall.py search`：按关键词/层检索 active 记忆，带证据条数。
- `recall.py --archive-short 14`：短期层超过 14 天自动 `archived`，不进默认检索；长期层不动。
- `recall.py --reconcile`：输出月度对账清单：待确认高敏记忆、缺反证的画像维度、约束图、全部记忆。
- `apply_action`：确认 / 纠正（新版本） / 删除（真删+审计）。

## 已实现的规则

1. **证据绑定**：`propose_memory` 必须给至少一条属于该用户的事件。
2. **高敏确认**：`sensitivity=high` 的记忆先 `proposed`，用户确认后才 `active`；低敏直接 `active`。
3. **版本化**：`revise_memory` 写新版本，旧内容保留在 `memory_revisions`。
4. **删除真删**：`delete_memory` 删除记忆与证据，只留不含内容的审计记录。
5. **画像区间**：`set_dimension` 要求证据、`0 ≤ low ≤ high ≤ 1`；反证单独存。
6. **跨用户隔离**：事件与用户不匹配直接拒绝。

## 测试

12/12 通过：证据绑定、高敏确认、版本保留、删除审计、画像区间、跨用户、导出、短期归档、长期不归档、对账清单、确认/纠正/删除、计划完成率。

## 尚未做

- 短期记忆 7–14 天衰减/归档任务。
- 语义检索与上下文注入；当前只有关键词检索和导出。
- 用户可见的对账页面；当前只有 JSON 对账清单。
- 加密存储、密钥管理、备份恢复。
- 与知识库/Skill 的接口；Skill 只读约束尚未接。

## 结论

这层证明“证据绑定、授权、版本、删除”四条硬约束可以落库；不证明画像准确，也不证明陪伴效果。
