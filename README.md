# 知夏 · companion-server

> 星野形态 × 成长导师内核。一个给自己用的、长期在场的个人成长导师：暖墨色、克制的移动端网页，全屏立绘对话、声音、星念和记忆簿，内外都是知夏的判断与边界。

这是一份可直接部署的 Web 服务：Python 标准库 HTTP + SQLite，零构建前端，Docker 一键部署。

## 这一版有什么

- **星野式五栏**：首页 / 连接 / 创作（中央 AI 按钮）/ 发现 / 我的；底部抽屉、全屏聊天、通话页。
- **聊天**：流式回复（SSE 全文快照）、三选一灵感回复、语音输入、朗读、语音通话、换个说法、自己改这句、说到了/没说到点上、收进星念。
- **长期记忆与上下文（2026-12）**：每轮从用户原话抽取事实/偏好/事件/目标/心事/关系/边界/模式，必须带原话 quote 校验；按当前消息检索旧事；滚动摘要；称呼偏好；用户承诺与未来事件主动提醒；记忆簿可看/改/删/确认/忘掉；忘掉会同步清洗摘要与待发提醒。详见 `web/README.md` 的「对话上下文与长期记忆」。
- **建档向导**：8 张全屏选择题，生成三条方向假设、今天的一件事与「知夏读过的」知识卡。
- **内核**：8 卡建档、15 题完整版、约束图、六维画像区间、三条方向假设、今天一件事与本周三件事、7/28/90 天复盘、记忆 wiki、400+ 知识卡、危机兜底、行为记录开关、导出与真删。
- **星念**：从对话、建档或一件做完的事里收下的文字卡，存 settings，不做抽卡/交易。
- **许愿池**：写下小愿望，到期知夏来问；可还愿。
- **星月卡**：界面上是会员卡，内测期全部功能免费——没有聊天次数墙、没有广告、不卖关系。
- **语音**：朗读与通话使用浏览器 Web Speech API（`speechSynthesis` / `SpeechRecognition`），无服务端 TTS/ASR；不支持时自动退回文字。
- **离线资源**：衬线标题用子集字体（`web/static/fonts/`），插画与星野式图标全部本地；CSP 不需要放开外部域。
- **只读 Skill**：每个用户自己的只读密钥与 Skill 包，给外部 Agent 查询。

## 目录

```text
web/      HTTP 服务（app.py）、偏好/星念（prefs.py）、单页前端、测试、Docker 部署三件套
memory/   记忆层：schema、事件、画像、约束、复盘与删除
kb/       知识库：schema、抓取白名单、卡片、检索、验收（含只读 kb.sqlite3）
skill/    Agent 只读客户端与协议
```

## 本地启动

```bash
cd web
KB_DB=../kb/data/kb.sqlite3 APP_DB=./data/app.sqlite3 \
APP_TOKEN=dev-app-token SKILL_TOKEN=dev-skill-token PORT=8080 \
python3 app.py
# 打开 http://127.0.0.1:8080
```

登录页填用户名+密码；忘记密码时，用户名随便填、密码填 `APP_TOKEN` 可管理员身份进入。

## 测试

```bash
pip install pyyaml pytest
python3 -m pytest web/tests memory/tests kb/tests skill/tests -q
```

## 部署

宿主只需要 docker + docker compose：

```bash
cd web
./deploy.sh up        # 构建 + 启动 + 健康检查
./deploy.sh check     # 测试 + 冒烟
./deploy.sh backup    # 打包数据目录
./deploy.sh restore <文件>
```

配置只在一份 `web/.env` 里，模板见 `web/.env.example`。

### 118-test 文件存储适配

118-test 使用 `/qn-server-data` 文件存储盘，而不是 `/srv` 本地盘：

- `DATA_DIR=/qn-server-data/companion-server/data`
- `BACKUP_DIR=/qn-server-data/companion-server/backups`

把旧 `web/data/` 拷贝过去并设置属主为 `ubuntu`（容器以 1000:1001 运行），再执行 `./deploy.sh up`。`deploy.sh` 会建目录并设置 0770。cosfs 上 SQLite WAL 已实测可读写；挂载由 `/etc/rc.local` 启动，可加一分钟一次的根 cron 看门狗在 cosfs 进程异常后自动重挂。

## 对话上下文与长期记忆（2026-12）

- **四层上下文**：最近 14 条对话（9000 字预算）→ 滚动摘要（旧对话 120–260 字压缩，带未了事）→ 长期记忆（检索最多 8 条：相关旧事 + 偏好/边界 + 最近事）→ 关系/计划（认识第几天、上次间隔、今天的一件事、本周三件事、方向）。
- **只从用户原话抽取**：每条记忆绑定原文 quote 与当轮 event；服务端校验 quote 必须能在原话里找到，PII 丢弃，自伤/危机不抽取，健康/心理/家庭冲突等高敏进入「待你确认」而不注入上下文。
- **更新与遗忘**：改主意/计划变更要求 update/forget 旧条；修订保留 history；网页与聊天的「忘掉」统一走 `forget_memory`（删记忆、取消提醒、清洗摘要、只留 token 哈希禁止再提）。
- **主动由头**：用户的明确承诺到期追问；未来 1–14 天重要事件前一天主动问；知夏自己的承诺只认明确时间；行业消息启动延迟、只给聊过的人、8–22 点、不混进记忆。
- **亲和细节**：不再自动追加追问（避免用户还没答完上一句就被插问，也避免把对上一句的回答统计成对追加追问的回答；旧 pending 启动时失效）；今日任务/周计划/方向进 prompt；称呼「以后叫我 XX」自动生效；知识卡带来源；对话历史不重复当前消息；人设过去不补 canon 外细节。
- **环境变量**：`CHAT_HISTORY_TURNS=14`、`CHAT_HISTORY_CHAR_BUDGET=9000`、`CHAT_SUMMARY_KEEP_RECENT=12`、`MEMORY_AGENT=on`、`INDUSTRY_PUSH_STARTUP_DELAY_SECONDS=600` 等，完整见 `web/.env.example`。
- **验证**：`web/tests/test_memory_agent.py` 13 项 + 全量 253 passed / 5 skipped；A/B 脚本化对话（500+ 次真实模型调用以外的 4 个场景）旧版 0/4、新版 4/4（长对话回指、跨话题事件、改变主意、承诺落库）；任务书见工作区 `artifacts/13-星野对话与记忆/`（不随部署包发布）。

## 新增接口（星野形态）

- `GET/POST /api/v1/preferences` — 称呼、形象、声音、聊天背景、开场方式、技能开关
- `GET/POST /api/v1/stars`、`POST /api/v1/stars/delete` — 星念收藏
- `GET /api/v1/commitments`、`POST /api/v1/commitments/<id>/done` — 许愿池与还愿
- `POST /api/v1/directions/<id>/status` — 方向保留/调整/放下（带理由）
- `POST /api/v1/chat/retry` — 重说或手动改写这一句（`turn_id`），`/api/v1/chat` 的返回里增加 `turn_id`

其余接口沿用原有成长导师服务；详细说明见 `web/README.md`。

## 边界

- 不做心理诊断，不承诺结果。出现伤害自己的念头时给出 12356 与急诊路径。
- 不复制星野的恋爱化内容、抽卡/橱窗交易、聊天次数墙、广告换回复、失联/占有欲话术。
- 群聊与公开评论区不复制：保持「只有你和知夏」，评论区是私密回音壁。
- 内测形象为 AI 生成示意素材（`web/static/assets/zhixia-*.jpg`），上线前替换为有授权的正式角色图。

## 安全

- 默认只绑 `127.0.0.1`；公网暴露前请加 TLS 与访问控制。
- `APP_TOKEN` 可写，Skill token 只读；密码用 PBKDF2 存储；数据按用户隔离；删除是真删（含 wiki）。
