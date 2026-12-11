# Dependencies come from pyproject.toml + uv.lock (the same lock used locally and in CI).
# Python 3.12 matches .python-version; uv is pinned so a new uv release can't change the build.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /uvx /usr/local/bin/

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

# Install dependencies first (cached layer), then the app code.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-dev

COPY finance_agents ./finance_agents
COPY finance_api ./finance_api

ARG account=yahoo_finance_user
RUN useradd --system --create-home --shell /usr/sbin/nologin ${account}

USER ${account}

# REST + SSE API only. The web client is a separate image (webclient/Dockerfile) that
# calls this API from the browser; see docker-compose.yml to run both.
# Bind to all interfaces inside the container; Cloud Run sets PORT itself.
# For HTTPS without a proxy, mount a cert/key and set SSL_CERTFILE/SSL_KEYFILE.
ENV PATH="/app/.venv/bin:$PATH" \
    HOST=0.0.0.0 \
    PORT=8080 \
    PYTHONUNBUFFERED=1
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python3 -c "import os,ssl,urllib.request as u; s='https' if os.getenv('SSL_CERTFILE') else 'http'; u.urlopen(f'{s}://127.0.0.1:{os.getenv(\"PORT\",\"8080\")}/api/health', timeout=4, context=ssl._create_unverified_context())" || exit 1

# Arguments are not used by the server; configure it with environment variables
# (GOOGLE_API_KEY, FINANCE_MODEL, FINANCE_API_KEY, ... — see README).
ENTRYPOINT ["python3", "-m", "finance_api"]
CMD []
