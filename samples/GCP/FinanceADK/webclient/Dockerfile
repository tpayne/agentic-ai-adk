# Finance web client: a static site (HTML/CSS/JS, no build step) served by nginx.
# It talks to the Finance API purely over REST/SSE; point it at the API with
#   docker run -p 8081:8080 -e FINANCE_API_URL=http://localhost:8080 finance-web
# FINANCE_API_URL is the API address as seen from the user's BROWSER (not from this container).
FROM nginxinc/nginx-unprivileged:1.27-alpine

# Only the site itself is published (not the build files). config.js is served from
# /tmp/finance-web, where the start-up hook writes it from FINANCE_API_URL, so the
# root filesystem can be read-only (docker run --read-only --tmpfs /tmp).
COPY index.html styles.css config.js app.js charts.js markdown.js trends.js portfolio.js \
     /usr/share/nginx/html/
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --chmod=755 write-config.sh /docker-entrypoint.d/40-finance-config.sh

ENV FINANCE_API_URL=http://127.0.0.1:8080
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD wget -q -O /dev/null http://127.0.0.1:8080/healthz || exit 1
