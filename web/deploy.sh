#!/usr/bin/env bash
# 个人成长导师 · 一键部署
# 用法：./deploy.sh [up|down|restart|logs|status|check|token|backup|restore|config]
set -euo pipefail
cd "$(dirname "$0")"

ENV_FILE=".env"
EXAMPLE=".env.example"
# 受限环境里 BuildKit 元数据目录可能只读，默认退回经典构建
export DOCKER_BUILDKIT="${DOCKER_BUILDKIT:-0}"

c_red()   { printf '\033[31m%s\033[0m\n' "$*"; }
c_green() { printf '\033[32m%s\033[0m\n' "$*"; }
c_dim()   { printf '\033[2m%s\033[0m\n' "$*"; }
die()     { c_red "错误：$*"; exit 1; }

need_docker() {
  command -v docker >/dev/null 2>&1 || die "未安装 docker"
  docker compose version >/dev/null 2>&1 || die "未安装 docker compose v2"
}

env_get() { grep -E "^$1=" "$ENV_FILE" | tail -1 | cut -d= -f2- || true; }

env_set() {
  local key="$1" val="$2"
  if grep -qE "^${key}=" "$ENV_FILE"; then
    python3 - "$ENV_FILE" "$key" "$val" <<'PY'
import sys, pathlib
path, key, val = sys.argv[1], sys.argv[2], sys.argv[3]
p = pathlib.Path(path)
lines = p.read_text(encoding="utf-8").splitlines()
out = []
for line in lines:
    if line.startswith(key + "="):
        out.append(f"{key}={val}")
    else:
        out.append(line)
p.write_text("\n".join(out) + "\n", encoding="utf-8")
PY
  else
    printf '%s=%s\n' "$key" "$val" >> "$ENV_FILE"
  fi
}

gen_token() { python3 -c 'import secrets;print(secrets.token_urlsafe(32))'; }

ensure_env() {
  if [ ! -f "$ENV_FILE" ]; then
    [ -f "$EXAMPLE" ] || die "缺少 $EXAMPLE，无法生成配置"
    cp "$EXAMPLE" "$ENV_FILE"
    chmod 600 "$ENV_FILE"
    c_green "已从 $EXAMPLE 生成 $ENV_FILE"
  fi

  # 空 token 自动补
  local app skill
  app="$(env_get APP_TOKEN)"; skill="$(env_get SKILL_TOKEN)"
  if [ -z "$app" ]; then
    app="$(gen_token)"; env_set APP_TOKEN "$app"
    c_green "已生成应用 token"
  fi
  if [ -z "$skill" ]; then
    skill="$(gen_token)"; env_set SKILL_TOKEN "$skill"
    c_green "已生成 Skill token"
  fi

  # 老 .env 缺少后来新增的键时，按模板补上（不覆盖已有值）
  local key def
  while IFS='=' read -r key def; do
    case "$key" in ''|'#'*) continue ;; esac
    grep -qE "^${key}=" "$ENV_FILE" || printf '%s=%s\n' "$key" "$def" >> "$ENV_FILE"
  done < "$EXAMPLE"
}

validate_env() {
  local port app_port keep bind ro
  port="$(env_get HOST_PORT)"; app_port="$(env_get APP_PORT)"
  keep="$(env_get BACKUP_KEEP)"; bind="$(env_get BIND_ADDR)"; ro="$(env_get READ_ONLY)"
  [[ "$port" =~ ^[0-9]+$ ]] || die "HOST_PORT 必须是数字，当前：$port"
  [[ "$app_port" =~ ^[0-9]+$ ]] || die "APP_PORT 必须是数字，当前：$app_port"
  [[ "$keep" =~ ^[0-9]+$ ]] || die "BACKUP_KEEP 必须是数字，当前：$keep"
  [[ "$bind" == "0.0.0.0" || "$bind" == "127.0.0.1" || "$bind" =~ ^[0-9.]+$ ]] || die "BIND_ADDR 不合法：$bind"
  case "$ro" in true|false|TRUE|FALSE|1|0) ;; *) die "READ_ONLY 只能是 true/false，当前：$ro" ;; esac
  local app skill
  app="$(env_get APP_TOKEN)"; skill="$(env_get SKILL_TOKEN)"
  [ ${#app} -ge 16 ] || die "APP_TOKEN 太短（至少 16 位）"
  [ ${#skill} -ge 16 ] || die "SKILL_TOKEN 太短（至少 16 位）"
  [ "$app" != "$skill" ] || die "APP_TOKEN 与 SKILL_TOKEN 不能相同"

  local url enable hour cards llm score gap sim data_dir
  # DATA_DIR 会被 restore 用于 rm -rf；空值或根路径必须先挡住
  data_dir="$(env_get DATA_DIR)"
  case "$data_dir" in
    ""|"/"|"."|".."|"~"|"~/"*) die "DATA_DIR 不合法：'$data_dir'（restore 会 rm -rf 这个路径）" ;;
    /*)
      # 绝对路径至少两层：/srv/companion/data 可以，/etc /usr /home 不行
      local depth
      depth="$(printf '%s' "$data_dir" | tr -cd '/' | wc -c)"
      [ "$depth" -ge 2 ] || die "DATA_DIR 不能是浅层系统目录：$data_dir" ;;
  esac
  url="$(env_get APP_PUBLIC_URL)"
  case "$url" in http://*|https://*) ;; *) die "APP_PUBLIC_URL 必须以 http:// 或 https:// 开头，当前：$url" ;; esac
  enable="$(env_get DAILY_INGEST_ENABLED)"
  case "$enable" in true|false|TRUE|FALSE|1|0) ;; *) die "DAILY_INGEST_ENABLED 只能是 true/false" ;; esac
  hour="$(env_get DAILY_INGEST_HOUR)"
  [[ "$hour" =~ ^([0-9]|1[0-9]|2[0-3])$ ]] || die "DAILY_INGEST_HOUR 必须是 0–23，当前：$hour"
  for kv in DAILY_MAX_CARDS:0:1000 DAILY_MAX_LLM:0:10000 DAILY_KEEP_SCORE:0:100 \
            DAILY_DISAGREE_GAP:0:100 INGEST_MAX_BYTES:1000:104857600 \
            DAILY_LLM_CALLS:0:100000 DAILY_DECISION_CALLS:0:100000 \
            MAX_BODY_BYTES:1024:104857600 MAX_MESSAGE_CHARS:100:100000 \
            RATE_REGISTER_PER_HOUR:1:1000 RATE_CHAT_PER_MINUTE:1:1000; do
    local k rest lo hi v
    k="${kv%%:*}"; rest="${kv#*:}"; lo="${rest%%:*}"; hi="${rest##*:}"
    v="$(env_get "$k")"
    [ -n "$v" ] || continue
    [[ "$v" =~ ^[0-9]+$ ]] || die "$k 必须是数字，当前：$v"
    { [ "$v" -ge "$lo" ] && [ "$v" -le "$hi" ]; } || die "$k 应在 $lo–$hi 之间，当前：$v"
  done
  sim="$(env_get DAILY_CLUSTER_SIM)"
  case "$sim" in ''|*[!0-9.]*) die "DAILY_CLUSTER_SIM 必须是 0–1 的小数" ;; esac
}

mask_secret() {
  local v="$1"
  [ ${#v} -le 8 ] && { echo "****"; return; }
  echo "${v:0:4}…${v: -4}"
}

show_config() {
  echo
  c_green "当前配置（$ENV_FILE）"
  echo "────────────────────────────────────────────"
  local k v
  while IFS='=' read -r k v; do
    case "$k" in ''|\#*) continue ;; esac
    [ -n "$v" ] || continue
    case "$k" in
      *_TOKEN|*_KEY|*API_KEY) v="$(mask_secret "$v")" ;;
    esac
    printf '  %-24s %s\n' "$k" "$v"
  done < "$ENV_FILE"
  echo
  c_dim "  密码类已打码；完整值看 $ENV_FILE"
}

wait_health() {
  local url="http://127.0.0.1:$(env_get HOST_PORT)/health"
  local i
  for i in $(seq 1 60); do
    if curl -fsS "$url" >/dev/null 2>&1; then return 0; fi
    sleep 1
  done
  return 1
}

configure_sag() {
  local url model key
  url="$(env_get SAG_DECISION_URL)"; model="$(env_get SAG_DECISION_MODEL)"; key="$(env_get SAG_DECISION_KEY)"
  [ -n "$url" ] && [ -n "$model" ] || { c_dim "  未配置 SAG 决策模型，语义检索降级为字面匹配"; return 0; }
  if docker compose exec -T companion sh -c 'command -v sag' > /dev/null 2>&1; then
    if [ -n "$key" ]; then
      printf '%s\n' "$key" | docker compose exec -T companion sh -c \
        "HOME=/data/sag-home sag config --url '$url' --model '$model' --auth bearer --key-stdin" > /dev/null 2>&1 \
        && c_green "  已配置 SAG 决策模型：$model" || c_red "  SAG 决策模型配置失败"
    else
      docker compose exec -T companion sh -c \
        "HOME=/data/sag-home sag config --url '$url' --model '$model' --auth none" > /dev/null 2>&1 \
        && c_green "  已配置 SAG 决策模型（无鉴权）：$model" || c_red "  SAG 决策模型配置失败"
    fi
    # 检索改用本地 FTS5，不再需要常驻 sag service
  fi
}

print_access() {
  local host_ip port
  port="$(env_get HOST_PORT)"
  host_ip="$(hostname -I 2>/dev/null | awk '{print $1}')"
  echo
  c_green "服务已就绪"
  echo "  本机访问：http://127.0.0.1:${port}"
  [ -n "${host_ip:-}" ] && echo "  内网访问：http://${host_ip}:${port}"
  echo
  echo "  应用 token（浏览器用，可读写）："
  echo "    $(env_get APP_TOKEN)"
  echo "  Skill token（Agent 用，只读）："
  echo "    $(env_get SKILL_TOKEN)"
  echo
  c_dim "  Skill 连接："
  echo "    export COMPANION_URL=http://127.0.0.1:${port}"
  echo "    export COMPANION_SKILL_TOKEN=$(env_get SKILL_TOKEN)"
  [ "$(env_get READ_ONLY)" = "true" ] && c_dim "  注意：READ_ONLY=true，写接口已关闭"
  echo
}

warn_if_root() {
  if [ "$(id -u)" = "0" ]; then
    c_red "注意：当前用 root 部署，容器会以 root 运行，数据目录也归 root。"
    c_dim "  生产环境建议：用普通用户部署，或设置 HOST_UID/HOST_GID 指向非 0 用户。"
  fi
}

build_or_die() {
  # 构建失败必须中止：否则 compose 会沿用旧镜像，看起来「部署成功」其实跑的是旧代码
  if ! docker compose build; then
    c_red "镜像构建失败，已中止。当前运行的仍是旧镜像，请先修好构建。"
    exit 1
  fi
}

recreate_or_die() {
  # 先删容器再起：复用同一个容器层时，镜像里旧的 /data 权限会盖住 bind mount，
  # 表现为启动就 PermissionError（踩过一次，排查花了一刻钟）。
  docker compose down >/dev/null 2>&1 || true
  docker compose up -d
}

cmd_up() {
  warn_if_root
  need_docker; ensure_env; validate_env
  mkdir -p "$(env_get DATA_DIR)" "$(env_get BACKUP_DIR)"
  # 容器用宿主 uid 跑，目录给属主可写即可；之前 0777 等于任何本机用户都能改数据
  chmod 0770 "$(env_get DATA_DIR)" 2>/dev/null || true
  [ -n "$(env_get HOST_UID)" ] && export HOST_UID="$(env_get HOST_UID)" || export HOST_UID="$(id -u)"
  [ -n "$(env_get HOST_GID)" ] && export HOST_GID="$(env_get HOST_GID)" || export HOST_GID="$(id -g)"
  build_or_die
  recreate_or_die
  if wait_health; then
    configure_sag
    print_access
  else
    c_red "健康检查超时，日志如下："
    docker compose logs --tail=80 || true
    exit 1
  fi
}

cmd_down() { need_docker; docker compose down; c_green "已停止"; }

cmd_restart() {
  need_docker; ensure_env; validate_env
  [ -n "$(env_get HOST_UID)" ] && export HOST_UID="$(env_get HOST_UID)" || export HOST_UID="$(id -u)"
  [ -n "$(env_get HOST_GID)" ] && export HOST_GID="$(env_get HOST_GID)" || export HOST_GID="$(id -g)"
  build_or_die
  recreate_or_die
  wait_health || die "重启后健康检查失败"
  configure_sag
  print_access
}

cmd_logs() { docker compose logs -f --tail=100; }

cmd_status() {
  need_docker
  docker compose ps
  echo
  curl -fsS "http://127.0.0.1:$(env_get HOST_PORT)/health" 2>/dev/null && echo || c_dim "  健康检查未通过"
}

cmd_token() { ensure_env; show_config; }

checkpoint_sqlite() {
  # 对数据目录下的每个库做一次 checkpoint（尽力而为，失败不阻断备份）
  local dir
  dir="$(env_get DATA_DIR)"
  for db in "$dir"/*.sqlite3; do
    [ -f "$db" ] || continue
    if command -v sqlite3 >/dev/null 2>&1; then
      sqlite3 "$db" "PRAGMA wal_checkpoint(TRUNCATE);" >/dev/null 2>&1 || true
    elif command -v python3 >/dev/null 2>&1; then
      python3 - "$db" <<'PYEOF' >/dev/null 2>&1 || true
import sqlite3, sys
try:
    c = sqlite3.connect(sys.argv[1], timeout=10)
    c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    c.close()
except Exception:
    pass
PYEOF
    fi
  done
}

cmd_backup_install() {
  # 装一个每天自动备份的定时任务（systemd timer 优先，退化为 cron）
  local dir cmdline
  dir="$(cd "$(dirname "$0")" && pwd)"
  cmdline="cd $dir && ./deploy.sh backup >> $dir/backups/backup.log 2>&1"
  if command -v systemctl >/dev/null 2>&1 && [ -d /etc/systemd/system ] && [ -w /etc/systemd/system ]; then
    cat > /etc/systemd/system/companion-backup.service <<UNIT
[Unit]
Description=Companion daily backup
[Service]
Type=oneshot
WorkingDirectory=$dir
ExecStart=/bin/bash -c '$cmdline'
UNIT
    cat > /etc/systemd/system/companion-backup.timer <<UNIT
[Unit]
Description=Companion daily backup timer
[Timer]
OnCalendar=*-*-* 03:30:00
Persistent=true
[Install]
WantedBy=timers.target
UNIT
    systemctl daemon-reload
    systemctl enable --now companion-backup.timer >/dev/null 2>&1
    c_green "已安装 systemd 定时任务：每天 03:30 备份"
    systemctl list-timers companion-backup.timer --no-pager 2>/dev/null | head -2
  elif command -v crontab >/dev/null 2>&1 && crontab -l >/dev/null 2>&1; then
    ( crontab -l 2>/dev/null | grep -v companion-backup; echo "30 3 * * * $cmdline # companion-backup" ) | crontab -
    c_green "已安装 cron 定时任务：每天 03:30 备份"
  else
    c_red "当前环境没有可用的定时器（systemd 不可写、也没有 crontab）。"
    c_dim "  请在宿主机上手工加一行："
    c_dim "  30 3 * * * $cmdline"
    return 0
  fi
}

cmd_backup() {
  ensure_env
  local dir keep ts file
  dir="$(env_get BACKUP_DIR)"; keep="$(env_get BACKUP_KEEP)"
  mkdir -p "$dir"
  ts="$(date +%Y%m%d-%H%M%S)"
  file="$dir/companion-${ts}.tar.gz"
  [ -d "$(env_get DATA_DIR)" ] || die "数据目录不存在：$(env_get DATA_DIR)"
  # SQLite 在 WAL 模式下，主库文件可能落后于 -wal；先 checkpoint 再打包，
  # 否则恢复出来的库可能少最近的写入。
  checkpoint_sqlite
  tar -czf "$file" -C "$(dirname "$(env_get DATA_DIR)")" "$(basename "$(env_get DATA_DIR)")"
  c_green "已备份：$file"
  # 只保留最近 N 份
  ls -1t "$dir"/companion-*.tar.gz 2>/dev/null | tail -n +$((keep + 1)) | xargs -r rm -f
  c_dim "  当前保留 $(ls -1 "$dir"/companion-*.tar.gz 2>/dev/null | wc -l) 份（上限 $keep）"
}

cmd_restore() {
  local file="${1:-}"
  [ -n "$file" ] || die "用法：./deploy.sh restore <备份文件>"
  [ -f "$file" ] || die "备份文件不存在：$file"
  need_docker
  c_red "确认要覆盖当前数据吗？这会先停止服务。"
  read -r -p "输入 yes 继续：" ans
  [ "$ans" = "yes" ] || { echo "已取消"; exit 0; }
  docker compose down
  local dir parent base
  dir="$(env_get DATA_DIR)"; parent="$(dirname "$dir")"; base="$(basename "$dir")"
  rm -rf "$dir"
  tar -xzf "$file" -C "$parent"
  [ -d "$dir" ] || die "恢复后目录不存在：$dir"
  c_green "已恢复 $dir"
  cmd_up
}

cmd_check() {
  local port base_token base ok=0
  port="$(env_get HOST_PORT)"; base="http://127.0.0.1:$port"
  c_dim "1/2 跑测试"
  if (cd .. && python3 -m pytest web/tests memory/tests kb/tests skill/tests -q 2>&1 | tail -3); then
    c_green "  测试通过"
  else
    c_red "  测试失败"; ok=1
  fi
  c_dim "2/2 冒烟"
  if curl -fsS "$base/health" >/dev/null 2>&1; then
    c_green "  /health 正常"
  else
    c_red "  /health 不可用"; ok=1
  fi
  local etag
  etag="$(curl -fsSI -H 'Accept-Encoding: gzip' "$base/static/app.js" 2>/dev/null | awk -F': ' 'tolower($1)=="etag"{print $2}' | tr -d '\r')"
  if [ -n "$etag" ]; then
    c_green "  静态资源带 ETag"
    if [ "$(curl -s -o /dev/null -w '%{http_code}' -H "If-None-Match: $etag" "$base/static/app.js")" = "304" ]; then
      c_green "  304 复验正常"
    else
      c_red "  304 复验失败"; ok=1
    fi
  else
    c_red "  静态资源缺 ETag"; ok=1
  fi
  base_token="$(docker inspect "$(env_get CONTAINER_NAME)" --format '{{range .Config.Env}}{{println .}}{{end}}' 2>/dev/null | awk -F= '/^APP_TOKEN=/{print substr($0,11)}')"
  if [ -n "$base_token" ] && curl -fsS -H "Authorization: Bearer $base_token" "$base/api/v1/today" | grep -q '"candidates"'; then
    c_green "  /api/v1/today 正常"
  else
    c_red "  /api/v1/today 异常"; ok=1
  fi
  [ "$ok" = "0" ] && c_green "检查通过" || die "检查未通过"
}

cmd_config() { ensure_env; validate_env; show_config; }

case "${1:-up}" in
  up)       cmd_up ;;
  down)     cmd_down ;;
  restart)  cmd_restart ;;
  logs)     cmd_logs ;;
  status)   cmd_status ;;
  check)    cmd_check ;;
  token)    cmd_token ;;
  backup)   cmd_backup ;;
  backup-install) cmd_backup_install ;;
  backup-status)  systemctl list-timers companion-backup.timer --no-pager 2>/dev/null | head -3 || crontab -l 2>/dev/null | grep companion-backup ;;
  restore)  shift; cmd_restore "$@" ;;
  config)   cmd_config ;;
  *) die "未知命令：$1（可用：up down restart logs status check token backup backup-install backup-status restore config）" ;;
esac
