# Build from this directory:   docker build -t adkagent .
# Dependencies come from pyproject.toml + uv.lock (the same lock used locally).
# Python 3.14 matches .python-version; uv is pinned so a new uv release can't change the build.
FROM python:3.14-slim

COPY --from=ghcr.io/astral-sh/uv:0.14 /uv /uvx /usr/local/bin/

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

# Install dependencies first (cached layer), then the app code.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-dev

COPY resources ./resources
COPY adk ./adk

ARG account=emailuser
RUN useradd --system --create-home --shell /usr/sbin/nologin ${account}
USER ${account}

# Cloud Run sets PORT itself. Configuration (GOOGLE_API_KEY, AGENTSPACE_AI_URL,
# EMAIL_MODEL, ...) comes from environment variables, which override resources/app.properties.
ENV PATH="/app/.venv/bin:$PATH" \
    PORT=8080 \
    PYTHONUNBUFFERED=1
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python3 -c "import os,urllib.request as u; u.urlopen(f'http://127.0.0.1:{os.getenv(\"PORT\",\"8080\")}/status', timeout=4)" || exit 1

# A production WSGI server instead of Flask's development server. Each request runs
# the full agent workflow, hence the long timeout.
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${PORT} --workers 2 --threads 4 --timeout 300 adk.adkCloudRunService:app"]
