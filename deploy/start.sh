#!/usr/bin/env bash
# mojave-harness 启动示例（macOS 10.14 Mojave · Python 3.12）
# 生产可用 launchd / 手动前台跑；这里只给一个最小可复制的模板。
set -euo pipefail
cd "$(dirname "$0")/.."

# 用 conda 的 py312 环境；若已激活可注释掉这一行
# conda activate py312
PY="${PY:-python}"

export AGENT_ROOT="${AGENT_ROOT:-$PWD/workspace}"
export HARNESS_DB="${HARNESS_DB:-$PWD/harness.db}"
export HARNESS_LOG_DIR="${HARNESS_LOG_DIR:-$PWD/logs}"
export HARNESS_BACKUP_DIR="${HARNESS_BACKUP_DIR:-$PWD/backups}"
export PORT="${PORT:-8765}"

# 必填：主模型密钥。也可以写进 shell 配置，不要提交到仓库。
: "${DEEPSEEK_API_KEY:?请先 export DEEPSEEK_API_KEY=sk-...}"

# 可选：VLM 多模态、联网搜索、本地代理、MySQL 工具凭据
export VLM_API_KEY="${VLM_API_KEY:-}"
export SEARCH_API_KEY="${SEARCH_API_KEY:-}"
export MYSQL_USER="${MYSQL_USER:-}"
export MYSQL_PASSWORD="${MYSQL_PASSWORD:-}"

echo "mojave-harness $(cat VERSION 2>/dev/null || echo '?')  http://127.0.0.1:${PORT}/"
exec "$PY" app.py
