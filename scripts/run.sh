#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -x .venv/bin/hryukalka ]; then
  ./scripts/install.sh
fi

exec .venv/bin/hryukalka "$@"
