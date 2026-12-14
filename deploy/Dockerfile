# The platform's images. Build context: the repo root.
#
#   docker build -f deploy/Dockerfile --target app     -t banchan-app .
#   docker build -f deploy/Dockerfile --target migrate -t banchan-migrate .
#
# `app` holds the API and every worker; each deployment only changes the
# command. One image means the API and the workers always share one version of
# the event contracts.

# ---- Dependencies, with uv and its cache, thrown away afterwards ----
FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /bin/
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /srv
# Manifests first: code changes don't reinstall the dependencies.
COPY pyproject.toml uv.lock ./
COPY services/api/pyproject.toml services/api/
COPY services/stream/pyproject.toml services/stream/
RUN uv sync --frozen --no-dev --package banchan-api --no-install-workspace
COPY services/stream services/stream
RUN uv sync --frozen --no-dev --package banchan-api --no-editable

FROM python:3.12-slim AS app
RUN useradd --uid 10001 --no-create-home app
COPY --from=build /srv/.venv /srv/.venv
COPY services/api/app /srv/services/api/app
COPY services/api/skills /srv/services/api/skills
COPY services/api/data/knowledge /srv/services/api/data/knowledge
ENV PATH=/srv/.venv/bin:$PATH PYTHONUNBUFFERED=1
WORKDIR /srv/services/api
USER 10001
# Kubernetes stops a container with this signal. Python turns SIGINT into
# KeyboardInterrupt, so a worker finishes its batch and commits; its default for
# SIGTERM as process 1 is to ignore it until the kill 30 seconds later.
STOPSIGNAL SIGINT
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

# ---- Schema and dev data, versioned together with the code that needs them ----
FROM pgvector/pgvector:pg18 AS migrate
COPY platform/postgres /platform
ENTRYPOINT ["sh", "/platform/migrate.sh"]

FROM mongo:8.0 AS seed-menu
COPY platform/mongo /platform
ENTRYPOINT ["mongosh", "--quiet", "--file", "/platform/seed.js"]
