# syntax=docker/dockerfile:1
#
# Multi-stage build (see ADR-0001):
#   build   - Debian trixie + uv: creates a virtualenv in /app
#   runtime - distroless Python 3.13: no shell, no package manager, non-root
#
# Debian trixie ships the same CPython 3.13 as distroless/python3-debian13, so
# the virtualenv's interpreter link (/app/bin/python -> /usr/bin/python3.13)
# is valid in the runtime image. All base images are pinned by digest and
# updated by Dependabot.

FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

# ---------------------------------------------------------------------------
FROM debian:trixie-slim@sha256:353279db7fe205451ab3aaf24621c31ce51c344b72fc8a1e9e8003dc03833747 AS build

# hadolint ignore=DL3008  # the base image digest pins the package set
RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=uv /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON=/usr/bin/python3.13 \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app

WORKDIR /src

# 1) Third-party dependencies only. This layer stays cached until uv.lock changes.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-dev --no-install-project

# 2) The application itself, installed as a regular (non-editable) package.
#    The build context has no .git, so the version is passed in explicitly.
COPY . .
ARG VERSION=0.0.0+docker
RUN --mount=type=cache,target=/root/.cache/uv \
    SETUPTOOLS_SCM_PRETEND_VERSION="${VERSION}" \
    uv sync --locked --no-dev --no-editable

# ---------------------------------------------------------------------------
FROM gcr.io/distroless/python3-debian13:nonroot@sha256:ea9e345788506e3b546f48ac256f461ab4c98bd08360878ae27fb1ec500304f0 AS runtime

LABEL org.opencontainers.image.source="https://github.com/rootofpower/ci-radar" \
      org.opencontainers.image.description="CI reliability radar for GitHub Actions" \
      org.opencontainers.image.licenses="Apache-2.0"

COPY --from=build /app /app
COPY rules /rules

ENV PATH="/app/bin:${PATH}" \
    CI_RADAR_RULES_DIR=/rules \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Numeric UID so Kubernetes `runAsNonRoot: true` can verify it.
USER 65532:65532
EXPOSE 8000

ENTRYPOINT ["/app/bin/ci-radar"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8000"]
