#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

LOCK="data/bot.lock"
if [ ! -f "$LOCK" ]; then
  echo "Бот не запущен: $LOCK не найден."
  exit 0
fi

PID="$(cat "$LOCK" 2>/dev/null || true)"
if ! [[ "$PID" =~ ^[0-9]+$ ]]; then
  echo "В $LOCK нет корректного PID."
  exit 1
fi

if ! kill -0 "$PID" 2>/dev/null; then
  echo "Процесс $PID уже не работает."
  exit 0
fi

if ! grep -qa "hryukalka" "/proc/$PID/cmdline" 2>/dev/null; then
  echo "PID $PID не похож на hryukalka — не трогаю."
  exit 1
fi

echo "Останавливаю бота (pid $PID)..."
kill -INT "$PID"

for _ in $(seq 1 40); do
  if ! kill -0 "$PID" 2>/dev/null; then
    echo "Бот остановлен."
    exit 0
  fi
  sleep 0.5
done

echo "Не остановился за 20 секунд, отправляю SIGTERM."
kill -TERM "$PID" 2>/dev/null || true
