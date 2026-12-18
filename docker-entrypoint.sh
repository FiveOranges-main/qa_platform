#!/bin/sh
set -e

# 挂载空目录时补齐默认配置；已有文件不覆盖，避免升级丢失用户修改。
mkdir -p /app/runs /app/config /app/config/adapters /app/profiles

if [ -d /app/defaults/config ]; then
  cp -an /app/defaults/config/. /app/config/ 2>/dev/null || true
  # 版本化配置必须随镜像更新，否则宿主机挂载目录会长期保留旧锚题。
  # 私有配置（platform.json、users.json、local.env、非 example adapter）不会被覆盖。
  for file in \
    anchors.json \
    anchors.full.json \
    anchors.example.json \
    platform.example.json \
    templates.example.json \
    adapters/k3cloud.example.json \
    adapters/ontoqa.example.json
  do
    if [ -f "/app/defaults/config/$file" ]; then
      mkdir -p "/app/config/$(dirname "$file")"
      cp -f "/app/defaults/config/$file" "/app/config/$file" 2>/dev/null || true
    fi
  done
fi
if [ -d /app/defaults/profiles ]; then
  cp -an /app/defaults/profiles/. /app/profiles/ 2>/dev/null || true
  for file in \
    index.json \
    customer-faq-v5.json \
    customer-faq-v5.yaml \
    ontoqa-smoke-binary-v2.json \
    ontoqa-smoke-binary-v2.yaml
  do
    if [ -f "/app/defaults/profiles/$file" ]; then
      cp -f "/app/defaults/profiles/$file" "/app/profiles/$file" 2>/dev/null || true
    fi
  done
  rm -f /app/profiles/ontoqa-smoke-binary.json /app/profiles/ontoqa-smoke-binary.yaml
fi
if [ ! -f /app/config/platform.json ] && [ -f /app/config/platform.example.json ]; then
  cp /app/config/platform.example.json /app/config/platform.json
fi

exec "$@"
