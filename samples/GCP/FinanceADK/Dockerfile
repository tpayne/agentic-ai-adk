ARG pythonVersion=3.12.9
FROM python:${pythonVersion}-alpine AS builder

RUN apk add --no-cache --repository=http://dl-cdn.alpinelinux.org/alpine/edge/main \
    && apk -U upgrade \
    && apk add --no-cache curl cargo

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY finance_agents ./finance_agents
COPY finance_api ./finance_api

ARG account=yahoo_finance_user
RUN addgroup --system ${account} && adduser --system ${account}
RUN adduser ${account} ${account}

USER ${account}

# REST + SSE API only. The web client is a separate image (webclient/Dockerfile) that
# calls this API from the browser; see docker-compose.yml to run both.
# Bind to all interfaces inside the container; Cloud Run sets PORT itself.
# For HTTPS without a proxy, mount a cert/key and set SSL_CERTFILE/SSL_KEYFILE.
ENV HOST=0.0.0.0 \
    PORT=8080 \
    PYTHONUNBUFFERED=1
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python3 -c "import os,ssl,urllib.request as u; s='https' if os.getenv('SSL_CERTFILE') else 'http'; u.urlopen(f'{s}://127.0.0.1:{os.getenv(\"PORT\",\"8080\")}/api/health', timeout=4, context=ssl._create_unverified_context())" || exit 1

# Arguments are not used by the server; configure it with environment variables
# (GOOGLE_API_KEY, FINANCE_MODEL, FINANCE_API_KEY, ... — see README).
ENTRYPOINT ["python3", "-m", "finance_api"]
CMD []
