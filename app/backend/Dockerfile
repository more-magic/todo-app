# Production image of the backend. Build it from this directory; test_image.sh shows how.
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM python:3.14-slim-trixie@sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76 AS python

FROM python AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Install the dependencies first, so that a change to the source reuses this layer.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

FROM python
COPY --from=build /app/.venv /app/.venv
# A number rather than a name, so that a host can verify that it is not root.
USER 10001
EXPOSE 8000
# Last, because it changes with every commit.
ARG BUILD_COMMIT=unknown
ENV BUILD_COMMIT=$BUILD_COMMIT
CMD ["/app/.venv/bin/uvicorn", "todo_backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
