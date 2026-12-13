#!/usr/bin/env bash
set -e

BLUE='\033[0;34m'
GREEN='\033[0;32m'
RESET='\033[0m'

ROOT="$(cd "$(dirname "$0")" && pwd)"

# Prefix each line of a process's output with a colored tag
prefix() {
  local color="$1" label="$2"
  while IFS= read -r line; do
    echo -e "${color}[${label}]${RESET} $line"
  done
}

cleanup() {
  echo -e "\n${RESET}Stopping..."
  kill "$BOT_PID" "$WEB_PID" 2>/dev/null
  wait "$BOT_PID" "$WEB_PID" 2>/dev/null
  exit 0
}
trap cleanup INT TERM

source "$ROOT/.venv/bin/activate"

cd "$ROOT/node-bot"
node index.js 2>&1 | prefix "$BLUE" "bot" &
BOT_PID=$!

cd "$ROOT"
uvicorn web:app --port 8000 2>&1 | prefix "$GREEN" "web" &
WEB_PID=$!

echo -e "${BLUE}[bot]${RESET} started (pid $BOT_PID)"
echo -e "${GREEN}[web]${RESET} started at http://localhost:8000 (pid $WEB_PID)"
echo "Press Ctrl+C to stop both."

wait
