#!/usr/bin/env bash
#
# deploy.sh —— 刷新 docker-compose.yml 中的 web/api 镜像并重启 qa-platform。
#
# 用法：
#   ./deploy.sh <web镜像> <api镜像>
#   ./deploy.sh --prune <web镜像> <api镜像>
#
# 示例：
#   ./deploy.sh \
#     harbor.wnpoint.com/qa-platform/qa-platform-web:dev-99c4b122 \
#     harbor.wnpoint.com/qa-platform/qa-platform-api:dev-99c4b122
#
# 说明：
#   - web/api 的 image 行必须带 “# managed by deploy.sh”
#   - 使用项目级 DOCKER_CONFIG 登录 Harbor，不污染全局 docker login
#   - 拉取失败不修改 compose 文件
#   - 健康检查失败自动回滚到上一组镜像
#   - 敏感值只从环境变量读取，不写入仓库
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.yml}"
HEALTH_TIMEOUT="${HEALTH_TIMEOUT:-90}"
HEALTH_INTERVAL=3
CONTAINER_NAME="${CONTAINER_NAME:-qa-platform-gateway}"

# 只从 .env 读取部署端口，不整份 source。
# 否则 .env.example 中的占位符会覆盖云效注入的 Secret。
read_env_value() {
  local key="$1"
  [ -f ".env" ] || return 0
  awk -v key="$key" '
    /^[[:space:]]*#/ { next }
    index($0, "=") == 0 { next }
    {
      k=$0; sub(/=.*/, "", k); gsub(/^[[:space:]]+|[[:space:]]+$/, "", k);
      if (k == key) {
        v=$0; sub(/^[^=]*=/, "", v);
        gsub(/^[[:space:]]+|[[:space:]]+$/, "", v);
        if ((v ~ /^".*"$/) || (v ~ /^\047.*\047$/)) v=substr(v, 2, length(v)-2);
        print v;
      }
    }' ".env" | tail -n 1
}

if [ -z "${GATEWAY_PORT:-}" ]; then
  GATEWAY_PORT="$(read_env_value GATEWAY_PORT)"
fi
if [ -z "${FRONT_HOST_PORT:-}" ]; then
  FRONT_HOST_PORT="$(read_env_value FRONT_HOST_PORT)"
fi
GATEWAY_PORT="${GATEWAY_PORT:-${FRONT_HOST_PORT:-8765}}"

HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:${GATEWAY_PORT}/api/health}"

log()  { printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }
fail() { log "错误: $*" >&2; exit 1; }

PRUNE=0
[ "${1:-}" = "--prune" ] && { PRUNE=1; shift; }
NEW_WEB_IMAGE="${1:-}"
NEW_API_IMAGE="${2:-}"

[ -n "$NEW_WEB_IMAGE" ] || fail "用法: $0 [--prune] <web镜像> <api镜像>"
[ -n "$NEW_API_IMAGE" ] || fail "缺少 api 镜像"

[ -f "$COMPOSE_FILE" ] || fail "未找到 $COMPOSE_FILE"
[ -f "nginx.conf" ] || fail "未找到 nginx.conf，gateway 需要它串联 web/api"
command -v docker >/dev/null 2>&1 || fail "未找到 docker 命令"

if docker compose version >/dev/null 2>&1; then
  DC="docker compose"
elif command -v docker-compose >/dev/null 2>&1; then
  DC="docker-compose"
else
  fail "未找到 docker compose"
fi

extract_images() {
  awk '/^[[:space:]]*image:.*# managed by deploy.sh/ {
    n++;
    line=$0; sub(/#.*/, "", line); sub(/^[[:space:]]*image:[[:space:]]*/, "", line); gsub(/[[:space:]]+$/, "", line);
    if (n == 1) web=line; else if (n == 2) api=line;
  }
  END { print web; if (api != "") print api }' "$COMPOSE_FILE"
}

OLD_IMAGES=($(extract_images))
OLD_WEB_IMAGE="${OLD_IMAGES[0]:-}"
OLD_API_IMAGE="${OLD_IMAGES[1]:-}"
[ -n "$OLD_WEB_IMAGE" ] || fail "未在 $COMPOSE_FILE 中找到第 1 个受管 image 行（web）"
[ -n "$OLD_API_IMAGE" ] || fail "未在 $COMPOSE_FILE 中找到第 2 个受管 image 行（api）"

log "当前 web 镜像: $OLD_WEB_IMAGE"
log "当前 api 镜像: $OLD_API_IMAGE"
log "目标 web 镜像: $NEW_WEB_IMAGE"
log "目标 api 镜像: $NEW_API_IMAGE"

PULL_DOCKER_CONFIG=""
cleanup_pull_docker_config() {
  if [ -n "$PULL_DOCKER_CONFIG" ] && [ -d "$PULL_DOCKER_CONFIG" ]; then
    rm -rf "$PULL_DOCKER_CONFIG"
  fi
}
trap cleanup_pull_docker_config EXIT

setup_pull_credentials() {
  local reg=""
  local first_seg="${NEW_WEB_IMAGE%%/*}"
  case "$first_seg" in
    *.*|*:*) reg="$first_seg" ;;
  esac

  local user="${HARBOR_USERNAME:-${HARBOR_USER:-}}"
  local pass="${HARBOR_PASSWORD:-}"

  if [ -n "$reg" ] && [ -n "$user" ] && [ -n "$pass" ]; then
    PULL_DOCKER_CONFIG="$(mktemp -d "${TMPDIR:-/tmp}/qa-platform-docker-config.XXXXXX")" || fail "无法创建临时凭据目录"
    log "使用项目级凭据登录 $reg（独立 DOCKER_CONFIG）..."
    printf '%s' "$pass" | docker --config "$PULL_DOCKER_CONFIG" login "$reg" \
      --username "$user" --password-stdin >/dev/null 2>&1 \
      || fail "镜像仓库登录失败: $reg"
    export DOCKER_CONFIG="$PULL_DOCKER_CONFIG"
    log "拉取凭据已隔离: DOCKER_CONFIG=$PULL_DOCKER_CONFIG"
  elif [ -n "${HARBOR_DOCKER_CONFIG:-}" ] && [ -d "$HARBOR_DOCKER_CONFIG" ]; then
    export DOCKER_CONFIG="$HARBOR_DOCKER_CONFIG"
    log "使用项目级 Docker 凭据目录: $DOCKER_CONFIG"
  else
    log "警告: 未配置项目级拉取凭据，使用全局 docker login（可能有跨项目互踢风险）"
  fi
}
setup_pull_credentials

pull_or_exist() {
  local ref="$1"
  if docker pull "$ref" >/dev/null 2>&1; then
    log "新镜像拉取成功: $ref"
  elif docker image inspect "$ref" >/dev/null 2>&1; then
    log "远端拉取不可用，使用本地已有镜像: $ref"
  else
    fail "镜像 $ref 拉取失败且本地不存在"
  fi
}
pull_or_exist "$NEW_WEB_IMAGE"
pull_or_exist "$NEW_API_IMAGE"

update_images() {
  local web_ref="$1" api_ref="$2"
  local tmp_file
  tmp_file="$(mktemp "$COMPOSE_FILE.tmp.XXXXXX")" || fail "无法创建临时文件"
  awk -v web_ref="$web_ref" -v api_ref="$api_ref" '
    /^[[:space:]]*image:.*# managed by deploy.sh/ {
      n++;
      if (n == 1) sub(/^[[:space:]]*image:.*# managed by deploy.sh/, "    image: " web_ref "  # managed by deploy.sh");
      else if (n == 2) sub(/^[[:space:]]*image:.*# managed by deploy.sh/, "    image: " api_ref "  # managed by deploy.sh");
    }
    { print }
  ' "$COMPOSE_FILE" > "$tmp_file" && mv -f "$tmp_file" "$COMPOSE_FILE"
}
update_images "$NEW_WEB_IMAGE" "$NEW_API_IMAGE"

CURRENT_IMAGES=($(extract_images))
[ "${CURRENT_IMAGES[0]:-}" = "$NEW_WEB_IMAGE" ] || fail "更新 $COMPOSE_FILE 失败：web image 未匹配"
[ "${CURRENT_IMAGES[1]:-}" = "$NEW_API_IMAGE" ] || fail "更新 $COMPOSE_FILE 失败：api image 未匹配"

# PostgreSQL 密码以云效 Secret 为准。
# 避免此前手工改过库密码后，云效部署使用 Secret 密码导致认证失败。
sync_postgres_password() {
  if [ -z "${POSTGRES_USER:-}" ]; then
    POSTGRES_USER="$(read_env_value POSTGRES_USER)"
  fi
  if [ -z "${POSTGRES_DB:-}" ]; then
    POSTGRES_DB="$(read_env_value POSTGRES_DB)"
  fi
  if [ -z "${POSTGRES_PASSWORD:-}" ]; then
    POSTGRES_PASSWORD="$(read_env_value POSTGRES_PASSWORD)"
  fi
  export POSTGRES_USER POSTGRES_DB POSTGRES_PASSWORD

  if [ -z "${POSTGRES_PASSWORD:-}" ]; then
    log "警告: POSTGRES_PASSWORD 未注入，跳过数据库密码同步"
    return 0
  fi
  if ! docker ps --format '{{.Names}}' | grep -qx 'qa-platform-postgres'; then
    log "警告: qa-platform-postgres 未运行，跳过数据库密码同步"
    return 0
  fi

  local waited=0
  while [ "$waited" -lt 60 ]; do
    if docker exec qa-platform-postgres pg_isready \
        -U "${POSTGRES_USER:-qa}" -d "${POSTGRES_DB:-qa_platform}" >/dev/null 2>&1; then
      break
    fi
    sleep 2
    waited=$((waited + 2))
  done

  local escaped
  escaped="$(printf '%s' "$POSTGRES_PASSWORD" | sed "s/'/''/g")"
  printf "ALTER ROLE %s WITH PASSWORD '%s';\n" "${POSTGRES_USER:-qa}" "$escaped" \
    | docker exec -i qa-platform-postgres psql -U "${POSTGRES_USER:-qa}" \
        -d "${POSTGRES_DB:-qa_platform}" -v ON_ERROR_STOP=1 >/dev/null 2>&1 \
    || { log "警告: 数据库密码同步失败"; return 0; }
  log "数据库密码已与部署 Secret 对齐"
}

log "启动 PostgreSQL 并对齐数据库密码..."
$DC up -d --no-deps postgres >/dev/null
sync_postgres_password

# 宿主机 config/profiles 目录会覆盖镜像内同名目录。
# 镜像 default 副本中的版本化配置必须随部署同步，避免旧锚题/旧 profile 长期生效。
sync_versioned_config() {
  local tmp_name="qa-platform-config-sync-$$"
  local host_config host_profiles
  host_config="$($DC config 2>/dev/null | awk '
    /^[[:space:]]*api:/ { in_api=1; src=""; next }
    in_api && /^[[:space:]]{2}[A-Za-z0-9_-]+:/ { in_api=0 }
    in_api && /source:/ { src=$2; next }
    in_api && src && /target: \/app\/config([[:space:]]|$)/ { print src; exit }
  ')"
  host_profiles="$($DC config 2>/dev/null | awk '
    /^[[:space:]]*api:/ { in_api=1; src=""; next }
    in_api && /^[[:space:]]{2}[A-Za-z0-9_-]+:/ { in_api=0 }
    in_api && /source:/ { src=$2; next }
    in_api && src && /target: \/app\/profiles([[:space:]]|$)/ { print src; exit }
  ')"
  if [ -z "$host_config" ] || [ -z "$host_profiles" ]; then
    log "警告: 无法解析 config/profiles 挂载目录，跳过版本化配置同步"
    return 0
  fi

  docker rm -f "$tmp_name" >/dev/null 2>&1 || true
  docker create --name "$tmp_name" "$NEW_API_IMAGE" true >/dev/null 2>&1 \
    || { log "警告: 无法从新 API 镜像读取默认配置，跳过同步"; return 0; }

  mkdir -p "$host_config/adapters" "$host_profiles"
  local file
  for file in \
    anchors.json \
    anchors.full.json \
    anchors.example.json \
    platform.example.json \
    templates.example.json \
    adapters/k3cloud.example.json \
    adapters/ontoqa.example.json
  do
    docker cp "$tmp_name:/app/defaults/config/$file" "$host_config/$file" >/dev/null 2>&1 \
      || log "警告: 同步默认配置失败: config/$file"
  done
  for file in \
    index.json \
    customer-faq-v5.json \
    customer-faq-v5.yaml \
    ontoqa-smoke-binary-v2.json \
    ontoqa-smoke-binary-v2.yaml
  do
    docker cp "$tmp_name:/app/defaults/profiles/$file" "$host_profiles/$file" >/dev/null 2>&1 \
      || log "警告: 同步默认 profile 失败: profiles/$file"
  done
  rm -f "$host_profiles/ontoqa-smoke-binary.json" "$host_profiles/ontoqa-smoke-binary.yaml"
  docker rm -f "$tmp_name" >/dev/null 2>&1 || true
  log "版本化配置已从新 API 镜像同步到挂载目录"
}

sync_versioned_config

log "重建 web/api/gateway（含 gateway，重新解析 web/api 上游）..."
$DC up -d --no-deps --force-recreate web api >/dev/null
$DC up -d --no-deps --force-recreate gateway >/dev/null

curl_check() {
  if command -v curl >/dev/null 2>&1; then
    curl -sf --max-time 5 -o /dev/null "$HEALTH_URL"
  else
    wget -q -T 5 -O /dev/null "$HEALTH_URL"
  fi
}

log "等待健康检查（最长 ${HEALTH_TIMEOUT}s）：$HEALTH_URL ..."
STATUS="unknown"
WAITED=0
while [ "$WAITED" -lt "$HEALTH_TIMEOUT" ]; do
  if curl_check; then
    STATUS="healthy"
    break
  fi
  CONTAINER_HEALTH="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$CONTAINER_NAME" 2>/dev/null || true)"
  log "未就绪（容器 $CONTAINER_NAME 状态: ${CONTAINER_HEALTH:-无 healthcheck}，已等待 ${WAITED}s）..."
  sleep "$HEALTH_INTERVAL"
  WAITED=$((WAITED + HEALTH_INTERVAL))
done

if [ "$STATUS" != "healthy" ]; then
  log "部署失败：健康检查未通过，执行回滚"
  update_images "$OLD_WEB_IMAGE" "$OLD_API_IMAGE"
  $DC up -d --force-recreate
  log "已回滚，请检查容器日志: docker logs $CONTAINER_NAME"
  exit 1
fi

if [ "$PRUNE" -eq 1 ]; then
  for ref in "$OLD_WEB_IMAGE" "$OLD_API_IMAGE"; do
    [ -z "$ref" ] && continue
    if [ "$ref" != "$NEW_WEB_IMAGE" ] && [ "$ref" != "$NEW_API_IMAGE" ]; then
      docker image rm "$ref" >/dev/null 2>&1 && log "已清理旧镜像: $ref" || true
    fi
  done
fi

log "部署完成 ✔ web: $NEW_WEB_IMAGE / api: $NEW_API_IMAGE"
