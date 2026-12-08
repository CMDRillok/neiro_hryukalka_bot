#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

if ! command -v python3 >/dev/null 2>&1; then
  echo "Не найден python3" >&2
  exit 1
fi

python3 -m venv .venv
.venv/bin/pip install --upgrade pip wheel
.venv/bin/pip install -e .

mkdir -p data

if [ ! -f .env ]; then
  cp .env.example .env
  chmod 600 .env
  echo
  echo "Создан .env — впиши BOT_TOKEN и OWNER_ID, затем запусти ./scripts/run.sh"
fi

echo "Готово. Запуск: ./scripts/run.sh"
