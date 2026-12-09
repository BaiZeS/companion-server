# companion-server

个人成长陪伴 Web 服务：用一组信息卡建立约束与画像，给出可验证的发展方向，并把方向拆成今天能做的一件事。

A self-hosted growth companion. Intake → constraints & profile → directions → today's action, with a memory wiki and an evidence-backed knowledge base. Chinese-first.

---

## 功能

- **信息卡建档**：约 15 题，可跳过；自动生成约束图、六维画像和三条方向假设。
- **今天这件事**：从周计划里取，含理由、代价、验证人、截止日；可完成、换一件或今天不动。
- **方向管理**：保留 / 调整 / 放弃，决定与理由写进记忆。
- **对话跟进**：可接任意 OpenAI 兼容模型；没模型时用确定性追问，功能不中断。
- **记忆 wiki**：Markdown 页面 + 版本快照，SQLite FTS5 检索，人和 Agent 都能读。
- **知识库**：400+ 张公开来源知识卡，带证据等级、来源 URL、抓取日期与半衰期。
- **文件与解析**：PDF / DOCX / 图片 OCR，按用户隔离、内容去重、真删、配额。
- **复盘与提醒**：7 / 28 / 90 天复盘，站内提醒，可选 webhook 外发。
- **多用户与 Skill**：用户名密码注册、数据隔离、只读 Skill token 供 Agent 查询。
- **危机兜底**：识别硬信号时给出当地援助与急诊路径，不做分析或追问。

## 目录

```text
kb/       知识库：schema、抓取白名单、卡片构建、检索、验收
memory/   记忆层：事件、画像、约束、召回
skill/    Agent 只读客户端与协议说明
web/      Web 服务、单页 UI、测试、Docker 部署三件套
```

## 快速开始

要求：Docker 与 Docker Compose v2。

```bash
git clone https://github.com/BaiZeS/companion-server.git
cd companion-server/web
cp .env.example .env
./deploy.sh up
```

`deploy.sh up` 会生成 token、构建镜像、初始化知识库、启动容器并等待健康检查。结束时会打印访问地址与 token，也可以：

```bash
grep -E '^(APP_TOKEN|SKILL_TOKEN)=' .env
```

浏览器打开 <http://127.0.0.1:8089>，输入 `APP_TOKEN`。

- **局域网访问**：把 `.env` 的 `BIND_ADDR` 改为 `0.0.0.0`，执行 `./deploy.sh restart`。
- **国内构建慢**：把 `.env` 的 `PIP_INDEX_URL` 换成可用镜像站。
- **公网部署**：请在前面加 TLS 与反向代理登录；本服务是 token 鉴权的单用户模型，不是加固过的公网 SaaS。

## 配置

只有一份配置：`web/.env`（从 `web/.env.example` 复制）。模板里每一项都写了「不填会怎样」。改完执行：

```bash
./deploy.sh restart
```

常用命令：

| 命令 | 用途 |
| --- | --- |
| `./deploy.sh up` | 构建并启动 |
| `./deploy.sh restart` | 改配置后重建 |
| `./deploy.sh status` | 容器与健康状态 |
| `./deploy.sh logs` | 跟日志 |
| `./deploy.sh backup` | 备份数据目录 |
| `./deploy.sh restore <文件>` | 从备份恢复 |
| `./deploy.sh down` | 停止并移除容器 |

## 模型（可选）

在 `.env` 填 `LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL` 即可接任意 OpenAI 兼容网关。不填也能完整走完建档、计划、复盘——对话与追问会退回确定性规则。

追问判定可选地使用外部决策模型（Jev `/systemone` 协议），通过 `SAG_DECISION_*` 配置；不可用时自动退回关键词规则。

## 数据与隐私

- 运行时数据在宿主机 `web/data/`：`app.sqlite3`、`kb.sqlite3`、记忆 wiki、用户上传文件。
- `.env`、`web/data/`、`web/memory-wiki/`、备份与截图都不进仓库（见 `.gitignore` 与 `.dockerignore`）。
- 仓库内的知识库来自公开来源，卡片保留来源 URL 与抓取日期，不含用户数据。
- 备份用 `./deploy.sh backup`，恢复用 `./deploy.sh restore <文件>`。

## 测试

```bash
python3 -m pytest web/tests kb/tests memory/tests skill/tests
```

文件解析相关用例需要镜像里的依赖；其余用例只需要 Python 3.12。

## 安全边界

- 单用户/小团队自托管定位，token 鉴权；多用户隔离与权限已实现，但未做公网级加固与审计。
- 抓取只允许公网 http/https，拒绝 `file://`、内网地址与云元数据地址。
- 文件解析、上传与导出都按用户隔离；Skill token 只读。
- 不提供医疗或心理治疗建议；危机场景只给援助路径，不替代专业帮助。

## 贡献

欢迎 issue 与 PR。提交前请先跑上面的测试，并确认没有把 `.env`、用户数据或密钥带进仓库。