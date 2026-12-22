# 知夏 · companion-server

> 星野形态 × 成长导师内核。一个给自己用的、长期在场的个人成长导师：深色星夜的移动端网页，全屏立绘对话、声音、星念和记忆簿，内外都是知夏的判断与边界。

这是一份可直接部署的 Web 服务：Python 标准库 HTTP + SQLite，零构建前端，Docker 一键部署。

## 这一版有什么

- **星野式五栏**：首页 / 连接 / 创作（中央 AI 按钮）/ 发现 / 我的；底部抽屉、全屏聊天、通话页。
- **聊天**：流式回复（SSE 全文快照）、三选一灵感回复、语音输入、朗读、语音通话、换个说法、自己改这句、说到了/没说到点上、收进星念。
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
