# syntax=docker/dockerfile:1

# ---- web: the web app, built into static files. Nothing of Node reaches the other stages ------
FROM docker.io/library/node:26-slim AS web
WORKDIR /app/web
COPY web/package.json web/package-lock.json web/.npmrc ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY assets/logo /app/assets/logo
COPY web ./
RUN npm run check && npm run build -- /static

# ---- base: locked dependencies + nheww installed into /app/.venv (no dev tools) -------------
FROM docker.io/library/python:3.12-slim AS base
COPY --from=ghcr.io/astral-sh/uv:0.10.11 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app
# Dependencies first: this layer is rebuilt only when the lock file changes.
COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project
COPY src ./src
COPY --from=web /static ./src/nheww/web/static
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable

# ---- test: adds the dev tools and the tests. `docker compose run --rm tests` ---------------
FROM base AS test
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked
COPY tests ./tests
ENV PATH="/app/.venv/bin:$PATH"
# The browser tests need a browser: `make test` runs them.
CMD ["sh", "-c", "ruff check src tests && pytest -q -m 'not browser'"]

# ---- runtime: only Python and the virtualenv, as an unprivileged user ----------------------
FROM docker.io/library/python:3.12-slim AS runtime
LABEL nheww=runtime
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin nheww \
    && mkdir /data && chown 10001:10001 /data
# The database lives here: a volume in production. A new named volume takes
# this folder's owner, so the unprivileged user can write the database into it.
WORKDIR /app
COPY --from=base /app/.venv /app/.venv
ENV NHEWW_DATABASE=/data/nheww.db \
    NHEWW_HOST=0.0.0.0 \
    NHEWW_PORT=8000 \
    PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
USER 10001
# Asks every part of nheww whether it works. compose.prod.yaml also has it restart nheww.
HEALTHCHECK --interval=30s --timeout=15s --start-period=60s --retries=3 \
    CMD ["python", "-m", "nheww.health"]
ENTRYPOINT ["nheww"]
CMD ["run"]

# ---- proxy: Caddy with our Caddyfile, as an unprivileged user --------------------------------
FROM docker.io/library/caddy:2.11-alpine AS proxy
LABEL nheww=proxy
# The program may not carry a privilege of its own where none can be gained (no-new-privileges).
# Docker lets anyone inside a container open ports 80 and 443.
RUN setcap -r /usr/bin/caddy \
    && mkdir -p /data /config && chown 10002:10002 /data /config
COPY Caddyfile /etc/caddy/Caddyfile
USER 10002
