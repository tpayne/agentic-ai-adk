#!/bin/sh
# Runs before nginx starts (nginx image /docker-entrypoint.d hook): writes config.js so
# the same image can point at any API. Only http(s) URLs are accepted. The file goes under
# /tmp (nginx serves it from there), so the image also runs with a read-only root
# filesystem as long as /tmp is writable (e.g. docker run --read-only --tmpfs /tmp).
set -eu
url="${FINANCE_API_URL:-http://127.0.0.1:8080}"
out="${FINANCE_CONFIG_JS:-/tmp/finance-web/config.js}"
# Reject any whitespace or control character (incl. newlines): compare with a stripped copy.
if [ "$(printf '%s' "$url" | tr -d '[:space:][:cntrl:]')" != "$url" ]; then
  echo "FINANCE_API_URL must not contain spaces or control characters" >&2; exit 1
fi
case "$url" in
  http://*|https://*) ;;
  *) echo "FINANCE_API_URL must start with http:// or https:// (got: $url)" >&2; exit 1 ;;
esac
mkdir -p "$(dirname "$out")"
# JSON-escape backslashes and quotes.
esc=$(printf '%s' "$url" | sed 's/\\/\\\\/g; s/"/\\"/g')
printf '// Generated at container start from FINANCE_API_URL.\nwindow.FINANCE_CONFIG = { apiBase: "%s" };\n' "$esc" > "$out"
echo "finance web client: API at $url"
