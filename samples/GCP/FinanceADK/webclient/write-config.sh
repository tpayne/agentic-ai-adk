#!/bin/sh
# Runs before nginx starts (nginx image /docker-entrypoint.d hook): writes config.js so
# the same image can point at any API. Only http(s) URLs are accepted.
set -eu
url="${FINANCE_API_URL:-http://127.0.0.1:8080}"
case "$url" in
  *[[:space:]]*|*[[:cntrl:]]*) echo "FINANCE_API_URL must not contain spaces or control characters" >&2; exit 1 ;;
  http://*|https://*) ;;
  *) echo "FINANCE_API_URL must start with http:// or https:// (got: $url)" >&2; exit 1 ;;
esac
# JSON-escape backslashes and quotes.
esc=$(printf '%s' "$url" | sed 's/\\/\\\\/g; s/"/\\"/g')
printf '// Generated at container start from FINANCE_API_URL.\nwindow.FINANCE_CONFIG = { apiBase: "%s" };\n' "$esc" \
  > "${FINANCE_CONFIG_JS:-/usr/share/nginx/html/config.js}"
echo "finance web client: API at $url"
