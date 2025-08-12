#!/bin/sh
# Serves the site locally; the Mindmap page can't load its file over file://.
cd "$(dirname "$0")" || exit 1
PORT="${1:-8000}"
echo "Open http://localhost:$PORT  (Ctrl+C to stop)"
exec python3 -m http.server "$PORT"
