# Build from the REPO ROOT (like samples/GCP/ProcessEngineering), so the image can include
# the web client in samples/WebClient/FinanceADK:
#   docker build -f samples/GCP/FinanceADK/Dockerfile -t adkfinance .
# Dependencies come from pyproject.toml + uv.lock (the same lock used locally and in CI).
# Python 3.14 matches .python-version; uv is pinned so a new uv release can't change the build.
FROM python:3.14-slim

COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /uvx /usr/local/bin/

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

# Install dependencies first (cached layer), then the app code.
COPY samples/GCP/FinanceADK/pyproject.toml samples/GCP/FinanceADK/uv.lock samples/GCP/FinanceADK/.python-version ./
RUN uv sync --locked --no-dev

COPY samples/GCP/FinanceADK/finance_agents ./finance_agents
COPY samples/GCP/FinanceADK/finance_api ./finance_api
# The web client the server hosts at / (see WEBCLIENT_DIR below).
COPY samples/WebClient/FinanceADK/public ./webclient

ARG account=yahoo_finance_user
RUN useradd --system --create-home --shell /usr/sbin/nologin ${account}

USER ${account}

# One server: the REST + SSE API and the web client it hosts at /.
# Bind to all interfaces inside the container; Cloud Run sets PORT itself.
# For HTTPS without a proxy, mount a cert/key and set SSL_CERTFILE/SSL_KEYFILE.
ENV PATH="/app/.venv/bin:$PATH" \
    WEBCLIENT_DIR=/app/webclient \
    HOST=0.0.0.0 \
    PORT=8080 \
    PYTHONUNBUFFERED=1
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python3 -c "import os,ssl,urllib.request as u; s='https' if os.getenv('SSL_CERTFILE') else 'http'; u.urlopen(f'{s}://127.0.0.1:{os.getenv(\"PORT\",\"8080\")}/api/health', timeout=4, context=ssl._create_unverified_context())" || exit 1

# Server options can be passed as arguments (docker run IMAGE --no-webclient ...) or as
# environment variables (GOOGLE_API_KEY, FINANCE_MODEL, ... — see README). Set the port
# with -e PORT=... rather than --port, so the health check above follows it.
ENTRYPOINT ["python3", "-m", "finance_api"]
CMD []
