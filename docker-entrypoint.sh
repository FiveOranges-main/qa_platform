#!/bin/sh
set -e

# 挂载空目录时补齐默认配置；已有文件不覆盖，避免升级丢失用户修改。
mkdir -p /app/runs /app/config /app/config/adapters /app/profiles

if [ -d /app/defaults/config ]; then
  cp -an /app/defaults/config/. /app/config/ 2>/dev/null || true
fi
if [ -d /app/defaults/profiles ]; then
  cp -an /app/defaults/profiles/. /app/profiles/ 2>/dev/null || true
fi
if [ ! -f /app/config/platform.json ] && [ -f /app/config/platform.example.json ]; then
  cp /app/config/platform.example.json /app/config/platform.json
fi

exec "$@"
