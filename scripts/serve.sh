#!/usr/bin/env sh
# Starts the interview UI on http://127.0.0.1:8000/ (API docs at /docs).
# Usage: scripts/serve.sh            (mock extractor, no API key)
#        scripts/serve.sh --llm      (uses the key in .env; add --allow-unpriced if prices are not set)
set -e
cd "$(dirname "$0")/.."
PY=.venv/bin/python
[ -x "$PY" ] || PY=.venv/Scripts/python.exe
[ -x "$PY" ] || PY=python3
FLAGS="--mock-llm"
for a in "$@"; do
  case "$a" in
    --llm) FLAGS="" ;;
    --allow-unpriced) FLAGS="$FLAGS --allow-unpriced" ;;
  esac
done
URL="http://127.0.0.1:8000/"
( sleep 2; (command -v xdg-open >/dev/null && xdg-open "$URL") || (command -v open >/dev/null && open "$URL") || echo "Open $URL" ) &
export PYTHONIOENCODING=utf-8
exec "$PY" -m cad.api $FLAGS
