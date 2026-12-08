#!/usr/bin/env bash
set -euo pipefail

DIR="${MODEL_DIR:-$HOME/Downloads/qwen3-vl-8b}"
MODEL_URL="https://huggingface.co/unsloth/Qwen3-VL-8B-Instruct-GGUF/resolve/main/Qwen3-VL-8B-Instruct-Q4_K_M.gguf"
MMPROJ_URL="https://huggingface.co/unsloth/Qwen3-VL-8B-Instruct-GGUF/resolve/main/mmproj-F16.gguf"

mkdir -p "$DIR"
cd "$DIR"

download() {
  local url="$1" name="$2" min_bytes="$3"
  if [ -f "$name" ] && [ "$(stat -c%s "$name")" -ge "$min_bytes" ] \
    && [ "$(head -c4 "$name")" = "GGUF" ]; then
    echo "Уже скачано: $DIR/$name"
    return
  fi
  echo "Скачиваю $name ..."
  rm -f "$name" "$name.aria2"
  if command -v aria2c >/dev/null 2>&1; then
    aria2c -x 8 -s 8 -c --file-allocation=none -o "$name" "$url"
  else
    curl -L -C - -o "$name" "$url"
  fi
}

download "$MODEL_URL" "Qwen3-VL-8B-Instruct-Q4_K_M.gguf" 4500000000
download "$MMPROJ_URL" "mmproj-F16.gguf" 1000000000

echo
echo "Готово:"
ls -lh "$DIR"/*.gguf
