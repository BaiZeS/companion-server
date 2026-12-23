# 个人成长导师 Web 服务

> 独立应用：用户数据、画像、记忆、计划都在应用里；Skill 只通过只读 token 查询。
> 当前是单用户本地服务，不是公网 SaaS。

## 组成

- `app.py` — stdlib HTTP 服务 + SQLite；应用 token 可写，Skill token 只读。
- `intake.py` — 15 题定义、评分映射、方向假设（按约束检索知识库）、动作卡生成。
- `chat.py` — 对话跟进：有模型走模型，没模型走确定性追问；都能写回记忆。
- `memory_agent.py` — 对话里的长期记忆：抽取（带原文校验/PII 过滤/高敏待确认）、检索、滚动摘要、忘掉与提醒；见下节。
- `voice.py` — 知夏的说话方式：系统提示、内部词清洗、无模型兜底。
- `files.py` — 个人文件留存：按用户隔离、内容去重、真删、配额。
- `parse.py` — 文件解析：PDF/DOCX/图片 → 带页码的文本块，扫描件自动转 OCR。
- `wiki.py` — 记忆 wiki：把记忆写成 Markdown 页面，索引到同进程 SQLite FTS5。
- `retrieval.py` — 本地检索：SQLite FTS5 中文二元组，不依赖外部服务。
- `static/` — **星野形态**移动端优先 SPA：`index.html` + `app.js`（核心/路由）+ `views.js`（首页/连接/发现/创作/我的/记忆簿/导师主页）+ `onboarding.js`（建档向导与弹层）+ `chat.js`（聊天/流式/朗读/通话）+ `styles.css` + 本地 `assets/` 与字体。
- `prefs.py` — 个人偏好（称呼、形象、声音、聊天背景、技能开关）与星念卡收藏，存 settings 表，随用户导出/删除。
- `.env.example` — **唯一配置模板**，每项带注释。
- `docker-compose.yml` / `Dockerfile` / `deploy.sh` — 部署三件套。
- `tests/` — 鉴权、intake、wiki、chat、方向状态。

## 星野形态界面（2026-12）

参照星野（MiniMax）v2.65 的页面结构与交互节奏，把内核换成知夏的成长导师内核：

- **五个主入口**：首页 / 连接 / 创作（中央 AI 按钮）/ 发现 / 我的。
- **首页**：问候、搜索、今天的一件事（Hero）、星光榜/记忆簿入口、分类、知夏角色卡、今天候选动作卡、本周三件事、三条方向假设、知夏读过的知识卡、最近的星念。
- **连接**：知夏会话、陪伴天数/阶段进度（代替亲密度）、她的主动留言、许愿池、继续聊/打电话。
- **发现**：她会的技能（简历诊断、模拟面试、选 offer、考公算账、先接住情绪、这周复盘）、分类知识卡、方向假设、工具箱。
- **创作**：定制知夏的五步向导——形象（头像风格、聊天背景）、人设（互相称呼、开场方式）、声音（四档声线 + 试听）、技能（开关）、预览；样式与判断边界不随外观变化。
- **我的**：陪伴统计、星月卡（内测全部免费，不设聊天次数墙）、星念/记忆簿/许愿池/复盘入口、设置、导出、删除、退出。
- **聊天**：全屏立绘 + 消息流；SSE 流式（服务端推全文快照）；灵感回复三选一；长按/点按气泡：换个说法（重说）、自己改这句、说到了/没说到点上、收进星念、朗读、复制；许愿池、评论区（回音壁）、记忆簿、语音通话。
- **建档向导**：把原来的 8 张信息卡改造成星野式全屏选择题（进度、选项卡、上一题/下一题、生成中动效、结果页三条方向 + 今天一件事 + 第一张星念）。
- **语音**：朗读与通话使用浏览器 Web Speech API（`speechSynthesis` / `SpeechRecognition`）；不可用时提示并退回文字，不依赖后端 TTS。
- **星念**：从对话/建档/许愿收下的记忆卡，存 settings（`stars_v1`），可删除，不做抽卡与交易。
- **视觉**：暖墨色底 + 纸张颗粒 + 暖金、衬线标题（子集字体 `fonts/zhixia-serif.woff`）、3:4 卡片、底部抽屉、全屏通话；全部资源本地化，CSP 无需放开外部域。背景不再使用星空/星点/光斑，改为深夜书桌感的暖墨渐变与纸纹。
- **角色素材**：`assets/zhixia-*.jpg` 为内测期 AI 生成的示意形象；上线前替换为有授权的正式角色图。

## 对话上下文与长期记忆（2026-12）

> 回答「为什么她像个记得你的人，而不只是一个前端」：表达层之外，对话现在有一层可抽取、可检索、可修订、可删除的长期记忆与上下文管理。模块在 `web/memory_agent.py`。

### 分层

| 层 | 内容 | 位置 |
| --- | --- | --- |
| 工作记忆 | 最近 14 条对话（条数 + 9000 字预算，单条最多 1200 字）、正在聊的话题 | `chat_turns` → `chat.build_messages` |
| 滚动摘要 | 超出最近窗口的旧对话压成 120–260 字，保留事实/变化/约定/未了事/开放问题 | `conversation_summaries` |
| 长期记忆 | 事实/偏好/事件/目标/心事/关系/边界/模式/小事；带 kind、importance、occurred_at、evidence_quote、来源 event/turn | `memory_items`（新增列） |
| 关系与时间 | 认识第几天、上次聊天隔了多久、今天的一件事、本周三件事、还没放下的方向 | 每轮动态拼进 prompt |
| 程序性 | 称呼、声音、聊天背景、她叫你的名字 | `settings.preferences_v1` |
| 证据/版本 | 每条记忆绑定当轮用户消息 event；修订写 memory_revisions；结构化条件变更写 constraint_revisions | `memory_evidence` / `memory_revisions` / `constraint_revisions` |

### 一轮对话怎么走

1. 用户消息落 event + turn，先挂起「旧事检索 + 抽取线程」（和主回复并行，不拖首字）。
2. `chat_context()` 拼上下文：现实条件、知识卡（带来源/日期）、按当前消息检索的记忆（最多 8 条：相关的旧事 + 偏好/边界/高重要度 + 最近事）、滚动摘要、关系时间、今天/本周计划、称呼、最近 14 条历史。
3. 主回复照旧由 `chat.py` + `voice.py` 生成；`【怎么用这些旧事】` 规则要求：接得上才提、一次最多一件、不编细节、对不上先指出、不每轮都提、忘掉就别再提。
4. 抽取线程从**用户这轮原话**提取：记忆（add/update/forget）、用户的承诺、称呼偏好、结构化条件。每条必须带原文 quote，服务端校验 quote 必须出现在原话；PII 直接丢弃；健康/心理/家庭冲突等高敏进入「待确认」，不注入上下文。
5. 去重/更新：相同内容或同 topic 高相似不新增；更正用 update 改原条并留修订；改变主意（不考公、换方向）要求 update/forget 旧条，不能只新增。
6. 存储：新记忆绑定事件 event_id；未来 1–14 天的重要事件自动进 `p_outbox`，前一天早上由 `proactive.tick` 主动问一句；用户承诺进 `p_commitments` 到期追问。
7. 后台滚动摘要：最近窗口之外的旧 turn 压成摘要；摘要生成前会过滤「已忘掉」的相关句，避免旧事从摘要回来。
8. 每轮记录 `memory_uses`（用了哪些记忆），chat meta 带 `memory_used` / `memory_added` / `memory_updated` / `memory_forgotten` 等，便于调试与评测。

### 忘掉与记忆簿

- 聊天里说「忘掉/别记/删掉」且原话支持时，抽取器会删对应记忆；`forget_memory` 同步做四件事：删 `memory_items`（证据/修订级联）、写不可反查的 token 哈希标记（`forgotten_v1`，不存原文）、清洗已有摘要、取消该记忆的待发提醒。
- 网页「记忆簿 → 记忆」的「忘掉」走同一个 `forget_memory`；「改一改」走修订并写 revision；「待你确认」的敏感记忆可确认或删。卡片显示「你当时说：『原话片段』」与日期/类型。
- 「删除我的全部数据」会清空：memory_items/evidence/revisions、conversation_summaries、memory_uses、constraint_revisions、p_events/p_commitments/p_outbox、settings、chat_turns、events 等（`store.wipe_user`）。
- 注意边界：忘掉/删除记忆 ≠ 删除原始聊天记录（聊天记录在「删除我的全部数据」或导出里处理）；「不再主动提」由摘要清洗和 prompt 约束保证。

### 需要配的环境变量（都有默认值）

```bash
CHAT_HISTORY_TURNS=14
CHAT_HISTORY_CHAR_BUDGET=9000
CHAT_HISTORY_ITEM_CHARS=1200
CHAT_SUMMARY_KEEP_RECENT=12
MEMORY_AGENT=on                      # off 时退回最近对话 + 档案 + 记忆簿（不抽取/不总结）
MEMORY_AGENT_TIMEOUT_SECONDS=18
INDUSTRY_PUSH_ENABLED=on             # 行业推送：启动延迟 + 只给聊过的人 + 8–22 点
INDUSTRY_PUSH_STARTUP_DELAY_SECONDS=600
```

记忆抽取与滚动摘要是额外的模型调用（每轮约 1 次抽取；每 3 轮左右 1 次摘要），与主回复并行或后台执行；模型不可用时自动跳过，不影响聊天本身。`web/tests/test_memory_agent.py` 覆盖抽取校验、去重/更新/遗忘、检索、摘要、忘掉清洗、提醒、称呼修改、迁移与删除级联。

## 记忆 wiki

记忆不是一堆数据库行，而是一组人和 Agent 都能读的 Markdown 页面：

```
/data/memory-wiki/
├── README.md            索引 + 当前核心问题
├── 档案/约束图.md        10 项硬条件 + 检索别名
├── 档案/画像.md          六维区间 + 证据/反证条数
├── 决策/决策档案.md      每个决定：选项、理由、结果
├── 成长/成长档案.md      长期层，只增版本
└── 对话/2026-12-03.md    当天对话纪要
```

- 每次同步留快照到 `.history/`，可以回看「三个月前导师怎么看我的」。
- 检索走同进程 SQLite FTS5（`retrieval.py`），不依赖外部服务；旧数据卷里的索引仍可读取，索引丢了会自动重建一次。
- `WIKI_DIR` 必须是**容器内绝对路径**（`/data/...`）。写成 `./data/...` 会落到镜像里的 `/app/data`，和卷里的目录不是同一个，表现为「检索永远返回空」。
- Skill 只读 token 可以 `wiki_pages` / `wiki_page` / `wiki_search`，Agent 读到的是同一份页面。
- 行为日志也走 wiki：`行为/行为总览.md` + `行为/YYYY-MM.md`，可检索。开关默认开，关掉后不再写入新记录，已有记录保留。

## 数据

| 数据 | 位置 | 权限 |
|---|---|---|
| 知识库 | 镜像内 `/app/data/kb.sqlite3` | 只读 |
| 用户数据 | 宿主机 `DATA_DIR/app.sqlite3`（容器 `/data`） | 应用读写 |
| Token | `web/.env` | 本机 600 |
| Skill | 只读 token | 只读 `/api/v1/skill/*` |

## 本地直接跑

```bash
cd web
KB_DB=../kb/data/kb.sqlite3 APP_DB=./data/app.sqlite3 \
APP_TOKEN=dev-app-token SKILL_TOKEN=dev-skill-token PORT=8080 \
python3 app.py
```

打开 `http://127.0.0.1:8080`，输入应用 token。

## 一键部署

宿主只需要 **docker + docker compose**。Python、PDF/OCR 解析依赖、知识库种子全在镜像里，不用在宿主机装任何东西。

```bash
cd companion-server/web
./deploy.sh up
```

这一条命令会做完全部事情：

1. 没有 `.env` 就从 `.env.example` 生成，权限设为 600；
2. 两个 token 为空就随机生成；
3. 校验配置（端口、地址格式、数值范围），有错立刻指出是哪一项；
4. 构建镜像（失败即中止，不会拿旧镜像冒充成功）；
5. 建数据目录、启动容器、等健康检查通过；
6. 打印访问地址与 token。

首次启动时如果数据卷是空的，会自动把镜像里的知识库复制过去，并写入三个内置订阅源，**不需要手工导入任何数据**。

常用命令：

| 命令 | 用途 |
| --- | --- |
| `./deploy.sh up` | 构建并启动（首次就是这一步） |
| `./deploy.sh restart` | 改了 `.env` 后重启生效 |
| `./deploy.sh config` | 打印生效配置（token 打码）并做校验 |
| `./deploy.sh status` | 容器与健康状态 |
| `./deploy.sh logs` | 跟日志 |
| `./deploy.sh token` | 查看配置（token 打码） |
| `./deploy.sh backup` | 打包数据目录 |
| `./deploy.sh backup-install` | 装每天自动备份 |
| `./deploy.sh restore <文件>` | 从备份恢复 |
| `./deploy.sh down` | 停止并移除容器 |

### 配置在哪

只有一份：`web/.env`。模板是 `web/.env.example`，每一项都写了「不填会怎样」。

| 分组 | 主要项 |
| --- | --- |
| 访问 | `BIND_ADDR`、`HOST_PORT`、`APP_PORT`、`APP_PUBLIC_URL` |
| 鉴权 | `APP_TOKEN`、`SKILL_TOKEN`、`COMPANION_USER_ID` |
| 容器 | `CONTAINER_NAME`、`IMAGE_NAME`、`IMAGE_TAG`、`RESTART_POLICY`、`TZ`、`APP_MEM_LIMIT`、`APP_PIDS_LIMIT`、`HOST_UID`、`HOST_GID` |
| 数据 | `DATA_DIR`、`APP_DB`、`KB_DB`、`BACKUP_DIR`、`BACKUP_KEEP` |
| 记忆 | `WIKI_DIR`、`WIKI_AUTO_INDEX` |
| 对话模型 | `LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL`、`LLM_TIMEOUT_SECONDS`、`DAILY_LLM_CALLS` |
| 决策模型（可选） | `SAG_DECISION_URL`、`SAG_DECISION_MODEL`、`SAG_DECISION_KEY`、`DECISION_TIMEOUT_SECONDS`、`DECISION_MIN_CONFIDENCE`、`DAILY_DECISION_CALLS` |
| 采集 | `DAILY_INGEST_ENABLED`、`DAILY_INGEST_HOUR`、`DAILY_MAX_CARDS`、`DAILY_MAX_LLM`、`DAILY_KEEP_SCORE`、`DAILY_DISAGREE_GAP`、`DAILY_CLUSTER_SIM`、`INGEST_MAX_BYTES`、`ALLOW_PRIVATE_SOURCES` |
| 提醒 | `REMINDER_WEBHOOK_URL`、`REMINDER_CHECK_SECONDS`、`REMINDER_TIMEOUT_SECONDS` |
| 行为 | `MAX_BODY_BYTES`、`MAX_MESSAGE_CHARS`、`RATE_REGISTER_PER_HOUR`、`RATE_CHAT_PER_MINUTE`、`READ_ONLY`、`LOG_LEVEL` |

全部配置以 `.env.example` 为准，代码里没有第二份配置。改完 `./deploy.sh restart` 生效。

对话模型默认走 qwen-token-plan 的 `deepseek-v4.1-flash-1017`，基址 `https://token-plan.maas.qianwenaiapi.com/compatible-mode/v1`（注意是 qianwen**a**iapi）。模型不可用时不再走本地规则话术，直接回一句"我这会儿断了"，`mode=unavailable`，便于统计回退率。

## 安全约束

| 项 | 现在怎么做的 |
| --- | --- |
| 抓取来源 | 只允许公网 http/https；`file://`、内网地址、云元数据地址、常见服务端口一律拒绝（`kb/safeurl.py`） |
| 只读凭据 | skill token 只能读，`/api/v1/skill/*` 之外全部 403；与读写 token 无任何推导关系 |
| 账号管理 | `/api/v1/accounts` 仅管理员可用；不能覆盖已存在账号 |
| 用户隔离 | 数据、wiki 目录、导出、skill 包都按用户分开 |
| 限流 | 注册按 IP（10 次/小时）、对话按用户（30 次/分钟） |
| 输入 | 消息 4000 字上限；行为字符数、布尔开关做类型校验；卡片自由文本去标签截断 |
| 错误 | 内部异常只回通用文案，细节进服务端日志 |
| 容器 | 非 root 建议、`cap_drop: ALL`、`no-new-privileges`、内存与进程数上限、日志轮转 |

## 改配置

只有 `.env` 一份配置，改完执行：

```bash
./deploy.sh restart
```

常用改法：

| 想改什么 | 改哪一项 |
| --- | --- |
| 换端口 | `HOST_PORT` 与 `APP_PORT` 两个一起改 |
| 只允许本机访问 | `BIND_ADDR=127.0.0.1` |
| 对外演示只读 | `READ_ONLY=true` |
| 轮换 token | 把 `APP_TOKEN`/`SKILL_TOKEN` 清空，再 `./deploy.sh up` 自动生成 |
| 换数据位置 | `DATA_DIR=/srv/companion-data` |
| 关掉每日采集 | `DAILY_INGEST_ENABLED=false` |
| 换采集时间 | `DAILY_INGEST_HOUR=6` |
| 收紧注册 | `RATE_REGISTER_PER_HOUR=3` |

不确定当前值是什么：`./deploy.sh config`（token 会打码）。

## API

前端主路径：

- `GET /api/v1/cards` — 八张信息卡定义
- `POST /api/v1/cards` — 提交八卡作答，生成约束、画像、方向，并落今天的任务
- `GET /api/v1/state` — 是否已建档；含服务端时间、方向、动作
- `GET /api/v1/ingest/status` / `POST /api/v1/ingest/run` — 今日采集状态与手动触发
- `POST /api/v1/ingest/feed` — 手动投喂一条（链接或正文）
- `GET/POST /api/v1/sources` — 订阅源：列表、新增、启停、删除、试抓
- `GET/POST /api/v1/ingest/pending` — 待核条目：列出、留下、丢掉
- `GET /api/v1/research` — 背景调研：主题分组、决策依据、数据覆盖率
- `GET /api/v1/reminders` — 此刻该提醒什么（复盘到期、今天没动、几天没来）
- `GET /api/v1/reviews` — 三档复盘的到期情况与问题
- `POST /api/v1/reviews/<id>/complete` — 完成复盘
- `POST /api/v1/reviews/<id>/skip` — 跳过这次
- `GET /api/v1/docs` / `GET /api/v1/docs/<id>` — 简历投递方案、90 天适应计划
- `POST /api/v1/data/delete` — 删除我的全部数据（需 confirm=删除）
- `POST /api/v1/wiki/import/preview` / `import` — 把 wiki 约束图上的改动写回
- `GET/POST /api/v1/accounts` — 多用户账号（建/吊销/恢复）
- `POST /api/v1/auth/register|login|password` — 注册、登录、改密码
- `GET /api/v1/skill_token` / `POST /api/v1/skill_token/rotate` — 查看与更换自己的只读密钥
- `POST /api/v1/skill_package` — 下载带好配置的 skill 包（zip）
- 登录页填用户名+密码；忘记密码时，用户名随便填、密码填 `APP_TOKEN` 可以管理员身份进入
- `GET /api/v1/week` — 本周三件事（含哪天做、截止、完成状态）
- `POST /api/v1/week/plan` — 按当前条件重排本周
- `POST /api/v1/week/status` — 更新某件周计划的状态
- `GET /api/v1/today` — 今天的任务（取自周计划）、4 条候选、本周清单
- `POST /api/v1/today/pick` — 换一件，或自己写一件
- `POST /api/v1/today/status` — 做完 / 今天不动
- `GET /api/v1/profile/entries` — 档案条目
- `POST /api/v1/profile/entry/update`、`/delete` — 改一条 / 删一条（写行为日志）
- `GET /api/v1/behavior`、`POST /api/v1/behavior`、`/clear` — 行为记录
- `GET`/`POST /api/v1/settings` — 行为记录开关
- `GET`/`POST /api/v1/preferences` — 知夏称呼/用户称呼/形象/声音/聊天背景/开场方式/技能开关
- `GET`/`POST /api/v1/stars`、`POST /api/v1/stars/delete` — 星念卡收藏、添加、删除
- `GET`/`POST /api/v1/commitments`、`POST /api/v1/commitments/<id>/done` — 许愿池列表、还愿
- `POST /api/v1/directions/<id>/status` — 方向假设：kept / adjusted / dropped（可带 note）
- `POST /api/v1/chat/retry` — 重说（同一条消息换说法）或 `{turn_id, text}` 手动改写（只改自己的记录）
- `GET /api/v1/intake`、`POST /api/v1/intake` — 15 题完整版（保留给需要细问的场景）

对话接口不再自动追加追问：返回里不带 `followup` / `followup_turn_id`，也不再把下一句当成上一轮追问的回答。旧版遗留的 `followups.status='asked'` 在应用启动时统一标为 `skipped`，避免误统计。`followup.py` 保留给历史数据与后续手动补充，不接入聊天主链路。

原始数据（高级）：

应用 token：

- `GET/PUT /api/v1/profile`
- `GET/POST /api/v1/events`
- `GET/POST /api/v1/memories`；`POST /memories/{id}/confirm|correct`；`DELETE /memories/{id}`
- `GET/POST /api/v1/plans`；`POST /plans/{id}/actions`；`POST /actions/{id}/complete`
- `GET /api/v1/knowledge?query=`
- `POST /api/v1/decision`
- `GET /api/v1/export`

Skill token：

- `/api/v1/skill/profile_summary`
- `/api/v1/skill/profile_detail?dimension=`
- `/api/v1/skill/knowledge_lookup?query=`
- `/api/v1/skill/convention_lookup?scenario=`
- `/api/v1/skill/decision_history`
- `/api/v1/skill/plan_status`
- `POST /api/v1/skill/draft_decision`
- `/api/v1/skill/handoff_link?target=`

## 118 文件存储适配

118-test 的持久化目录使用文件存储盘，而不是 `/srv` 本地盘：

- 数据：`/qn-server-data/companion-server/data`（`DATA_DIR`）
- 备份：`/qn-server-data/companion-server/backups`（`BACKUP_DIR`）

在 `web/.env` 把 `DATA_DIR` 与 `BACKUP_DIR` 改成上面的绝对路径，把旧 `web/data/` 内容拷过去，再执行 `./deploy.sh up`。目录属主需要是运行容器的宿主用户（`ubuntu`，uid 1000）；`deploy.sh` 会创建目录并设置 0770。cosfs 上 SQLite WAL 已实测可读写；仍建议保留每日 `./deploy.sh backup`（备份也落在文件存储盘）。

## 安全边界

- 默认只绑 `127.0.0.1:8089`（`BIND_ADDR` / `HOST_PORT`）；同一内网访问可改 `BIND_ADDR=0.0.0.0`。公网暴露前必须加 TLS、反向登录与审计。
- `APP_TOKEN` 可写；`SKILL_TOKEN` 只能读 skill 接口，写接口返回 403。
- 单用户；没有多租户隔离、速率限制、CSRF 防护（同源 UI 本地使用）。
- 当前只靠 `APP_TOKEN`/`SKILL_TOKEN` 区分读写；token 泄露等于权限泄露，需尽快轮换。
- 数据在宿主机 `data/`；备份就是备份这个目录，恢复前停容器。

## 模型接入（可选）

对话模型通过任意 OpenAI 兼容网关接入：在 `.env` 填 `LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL` 即可。不填也能用——对话退回确定性规则，功能不中断。

追问模块（仅保留、当前不接聊天）可选地使用外部决策模型（Jev `/systemone` 协议），通过 `SAG_DECISION_URL`、`SAG_DECISION_MODEL`、`SAG_DECISION_KEY` 配置；不可用时自动退回关键词规则。

## 用户怎么用

1. **首次进入**：登录/注册 → 星野式建档向导（8 张全屏选择题）→ 结果页（三条方向 + 今天的一件事）→ 第一张星念自动收好。
2. **首页**：今天的一件事（做完了 / 换一件 / 今天不想动）；星光榜、记忆簿；知夏角色卡；本周三件事；三条方向假设；知识卡。
3. **聊天**：全屏知夏；直接说，或用灵感回复开头；点气泡可换个说法、自己改、评分、收进星念、朗读、复制；点「+」可打开今天的事、许愿池、记忆簿、语音通话。
4. **发现 / 创作**：发现里是她会的技能和读过的知识卡；创作里调整称呼、形象、声音、技能和开场方式，最后预览。
5. **我的**：陪伴统计、星月卡说明、星念、档案、复盘、许愿池、设置、导出、删除、退出。

用户**不填**：字段名、事件 ID、画像区间、敏感度。这些由系统从回答里生成。

## 已跑通的流程

| 环节 | 状态 | 说明 |
|---|---|---|
| 八张信息卡 | 可用 | 逐张作答、可自己写、进度条，答完自动建档 |
| 自动落库 | 可用 | 15 条事件、10 项约束、6 维画像、1 个计划、3 张动作卡 |
| 今天这件事 | 可用 | 系统建议 + 4 条候选 + 自己写，截止日由系统给 |
| 发展规划 | 可用 | 三条折叠卡，可标保留/调整/放下，依据带等级与来源 |
| 我的档案 | 可用 | 逐条可改可删，改动写进行为日志 |
| 刷新保持 | 可用 | 从事件还原答案，重建方向与动作 |
| 方向状态 | 可用 | 保留 / 放弃（写理由）/ 调整后再定，落库并进档案 |
| 对话跟进 | 可用 | 规则模式开箱可用；配 `LLM_*` 自动切模型，超时退回规则 |
| 自动追问 | 已停用 | 聊天回复后不再自动插入追问；旧 pending 启动时标 skipped，下一句普通回答不会再被算成追问答案 |
| 追问模块 | 保留 | 缺口筛选/回答识别保留做历史数据与后续手动补充，不接在聊天主链路 |
| 待核复核 | 可用 | 两次评分分歧的条目进待核列表，人工留下或丢掉 |
| 订阅源 | 可用 | 页面上加 RSS 或列表页，先试抓再决定；内置源不可删只能停用 |
| 每日采集 | 可用 | 每天 7 点自动抓取→判重→双次评分→过线入库；页面上可手动触发或投喂单条 |
| 背景调研 | 可用 | 七个主题摊开知识库，每条带证据等级、日期、来源；并列出你的三条方向各挂了什么依据 |
| 复盘 | 可用 | 7 / 28 / 90 天各一次；到期在「今天」顶部提醒，答完会改排期、改画像、重开方向 |
| 外发提醒 | 可用 | 配 `REMINDER_WEBHOOK_URL` 后每天推一条到外部；不配就只在应用内提醒 |
| 产出文档 | 可用 | 简历投递方案、90 天适应计划，按你的约束生成，存进 wiki「计划」目录 |
| 危机兜底 | 可用 | 硬信号直接给 12356 与急诊路径；软信号先探一句，不分析不追问 |
| 配额 | 可用 | 每日 LLM / 决策模型调用上限，超限退回规则与模板，不中断 |
| 多用户 | 可用 | 用户名+密码注册登录，数据完全隔离，可吊销 |
| Skill 密钥 | 可用 | 每个用户自己生成只读密钥，随时可换，旧密钥立刻失效 |
| Skill 包 | 可用 | 更多 → Skill 接入 → 下载，包内已带好地址和自己的密钥 |
| 表达贴合 | 可用 | 从用户自己的话里看句长、语气词、标点习惯，回复跟着变短变口语 |
| 操作反馈 | 可用 | 今天/规划页的操作走屏幕提示，不写进聊天记录 |
| 记忆 wiki | 可用 | 6 类页面 + 版本快照 + FTS5 检索 + Skill 只读 |
| 高级区 | 可用 | 原始事件、知识卡检索、决策接口说明、导出 JSON |
| 移动端 | 已验证 | 390px 无横向溢出 |

## 当前限制

- 决策草案是证据约束模板，不接大模型；没有证据会返回“不足”。
- 语音朗读/通话依赖浏览器 Web Speech API：不同设备音色不同，部分浏览器没有语音识别；没有服务端 TTS/ASR，也不保存音频。
- 星念是文字卡（CSS 视觉），没有 AI 绘画 / 图片生成；不做抽卡、交易与公开橱窗。
- 没有群聊与公开评论区：保持「只有你和知夏」，评论区实现为私密回音壁。
- 没有记忆语义检索、月度对账页、加密存储。
- Docker 镜像未做多架构/离线包；依赖基础镜像拉取。
