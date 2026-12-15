#!/usr/bin/env bash
set -euo pipefail

# 云效部署入口：
#   bash scripts/deploy.sh "${QA_PLATFORM_IMAGE}"
#
# 也可不传参数，由 CI_COMMIT_ID / CI_COMMIT_SHA 拼接镜像地址。
# 敏感值来自部署机环境变量或云效 Secret，不写入脚本。

DEPLOY_DIR="${DEPLOY_DIR:-/opt/qa_platform}"
GIT_REPO_URL="${GIT_REPO_URL:-https://zhiyuanyundao-cn-hangzhou.devops.aliyuncs.com/codeup/qa_platform/qa_platform.git}"
GIT_BRANCH="${GIT_BRANCH:-develop}"
HARBOR_REGISTRY="${HARBOR_REGISTRY:-harbor.wnpoint.com}"
HARBOR_PROJECT="${HARBOR_PROJECT:-onto-qa}"
IMAGE_NAME="${IMAGE_NAME:-qa-platform}"
FRONT_HOST_PORT="${FRONT_HOST_PORT:-8765}"
HEALTH_PATH="${HEALTH_PATH:-/api/health}"
SKIP_GIT_PULL="${SKIP_GIT_PULL:-0}"

export_if_set() {
  local key="$1"
  if [ -n "${!key:-}" ]; then
    export "$key"
  fi
}

require_value() {
  local key="$1"
  if [ -z "${!key:-}" ]; then
    echo "缺少环境变量: $key" >&2
    exit 1
  fi
}

build_image_name() {
  local passed="${1:-}"
  if [ -n "$passed" ]; then
    echo "$passed"
    return
  fi
  if [ -n "${QA_PLATFORM_IMAGE:-}" ]; then
    echo "$QA_PLATFORM_IMAGE"
    return
  fi
  local commit="${CI_COMMIT_ID:-${CI_COMMIT_SHA:-}}"
  if [ -z "$commit" ]; then
    echo "缺少 QA_PLATFORM_IMAGE / CI_COMMIT_ID / CI_COMMIT_SHA" >&2
    exit 1
  fi
  commit="${commit:0:8}"
  echo "${HARBOR_REGISTRY}/${HARBOR_PROJECT}/${IMAGE_NAME}:dev-${commit}"
}

for key in FRONT_BIND_HOST FRONT_HOST_PORT POSTGRES_DB POSTGRES_USER POSTGRES_PASSWORD \
           QA_MODEL_PROVIDER QA_MODEL_API_URL QA_MODEL_API_KEY QA_MODEL_NAME \
           QA_MODEL_VERSION QA_ADMIN_USER QA_ADMIN_PASSWORD QA_ALLOWED_ORIGINS \
           QA_JUDGE_BATCH_SIZE QA_MODEL_RETRY_LIMIT QA_MODEL_RETRY_BACKOFF \
           QA_LOCK_WAIT_SECONDS; do
  export_if_set "$key"
done

IMAGE="$(build_image_name "${1:-}")"
echo "目标镜像: ${IMAGE}"

command -v docker >/dev/null 2>&1 || { echo "未找到 docker" >&2; exit 1; }
command -v git >/dev/null 2>&1 || { echo "未找到 git" >&2; exit 1; }
command -v curl >/dev/null 2>&1 || { echo "未找到 curl" >&2; exit 1; }

mkdir -p "$DEPLOY_DIR"
cd "$DEPLOY_DIR"

if [ ! -f docker-compose.yml ]; then
  echo "首次部署：克隆代码到 ${DEPLOY_DIR}"
  git clone -b "$GIT_BRANCH" "$GIT_REPO_URL" .
elif [ "$SKIP_GIT_PULL" != "1" ]; then
  echo "更新部署代码：${GIT_BRANCH}"
  git checkout "$GIT_BRANCH"
  git pull --ff-only origin "$GIT_BRANCH"
fi

if [ ! -f .env ]; then
  echo "首次部署：生成 .env"
  require_value POSTGRES_PASSWORD
  require_value QA_ADMIN_PASSWORD
  umask 077
  cat > .env <<EOF
FRONT_BIND_HOST=${FRONT_BIND_HOST:-0.0.0.0}
FRONT_HOST_PORT=${FRONT_HOST_PORT:-8765}
POSTGRES_DB=${POSTGRES_DB:-qa_platform}
POSTGRES_USER=${POSTGRES_USER:-qa}
POSTGRES_PASSWORD=${POSTGRES_PASSWORD}
QA_DATABASE_BACKEND=postgres
QA_MODEL_PROVIDER=${QA_MODEL_PROVIDER:-openai}
QA_MODEL_API_URL=${QA_MODEL_API_URL:-https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1}
QA_MODEL_API_KEY=${QA_MODEL_API_KEY:-}
QA_MODEL_NAME=${QA_MODEL_NAME:-deepseek-v4.1-flash}
QA_MODEL_VERSION=${QA_MODEL_VERSION:-deepseek-v4.1-flash}
QA_ADMIN_USER=${QA_ADMIN_USER:-admin}
QA_ADMIN_PASSWORD=${QA_ADMIN_PASSWORD}
QA_JUDGE_BATCH_SIZE=${QA_JUDGE_BATCH_SIZE:-0}
QA_MODEL_RETRY_LIMIT=${QA_MODEL_RETRY_LIMIT:-2}
QA_MODEL_RETRY_BACKOFF=${QA_MODEL_RETRY_BACKOFF:-1}
QA_LOCK_WAIT_SECONDS=${QA_LOCK_WAIT_SECONDS:-60}
QA_ALLOWED_ORIGINS=${QA_ALLOWED_ORIGINS:-}
EOF
  chmod 600 .env
fi

# Harbor 登录：使用独立 DOCKER_CONFIG，不污染全局登录态。
if [ -n "${HARBOR_USER:-}" ] || [ -n "${HARBOR_PASSWORD:-}" ]; then
  require_value HARBOR_USER
  require_value HARBOR_PASSWORD
  export DOCKER_CONFIG="$(mktemp -d)"
  trap 'rm -rf "$DOCKER_CONFIG"' EXIT
  printf '%s' "$HARBOR_PASSWORD" | docker login "$HARBOR_REGISTRY" \
    -u "$HARBOR_USER" --password-stdin
fi

HAS_PREVIOUS=0
if docker image inspect qa-platform:latest >/dev/null 2>&1; then
  docker tag qa-platform:latest qa-platform:previous
  HAS_PREVIOUS=1
fi

echo "拉取镜像"
docker pull "$IMAGE"
docker tag "$IMAGE" qa-platform:latest

echo "重建 front 与 qa-platform"
docker compose up -d --no-build --force-recreate qa-platform front

echo "健康检查"
if curl -fsS --max-time 15 "http://127.0.0.1:${FRONT_HOST_PORT}${HEALTH_PATH}"; then
  echo ""
  echo "部署完成: ${IMAGE}"
  exit 0
fi

echo "健康检查失败" >&2
if [ "$HAS_PREVIOUS" = "1" ]; then
  echo "回滚到上一版本" >&2
  docker tag qa-platform:previous qa-platform:latest
  docker compose up -d --no-build --force-recreate qa-platform front
fi
exit 1
