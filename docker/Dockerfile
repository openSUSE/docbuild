# syntax=docker/dockerfile:1
#
# Build with Docker:
#   ./docker/docker-build.sh
#

ARG OPENSUSE_VERSION=16.0

# ------- Stage 1: Shared operating system and documentation tools -------
# Sharing the base keeps the builder and runtime Python libraries compatible.
FROM registry.opensuse.org/opensuse/leap:${OPENSUSE_VERSION} AS base
ARG OPENSUSE_VERSION

# Documentation:Tools supplies DAPS 4 and SUSE's DocBook stylesheets.
RUN zypper --non-interactive addrepo \
    https://download.opensuse.org/repositories/Documentation:/Tools/${OPENSUSE_VERSION}/ \
    Documentation_Tools && \
  zypper --gpg-auto-import-keys --non-interactive refresh && \
  zypper --non-interactive install --no-recommends \
    ca-certificates python313 python3-uv shadow \
    git-core openssh-clients rsync tar gzip \
    daps dia jing trang libxml2-tools libxslt-tools \
    suse-xsl-stylesheets geekodoc rsvg-convert dejavu-fonts && \
  zypper clean --all

# ------- Stage 2: Build a non-editable Python environment -------
FROM base AS builder

WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=never \
  UV_LINK_MODE=copy

# Install locked runtime dependencies before copying frequently changing source.
# trang in the shared base generates RNG schemas during project packaging.
COPY pyproject.toml uv.lock uv.toml _docbuild_backend.py README.md LICENSE ./
RUN --mount=type=cache,target=/root/.cache/uv \
  uv sync --frozen --python /usr/bin/python3.13 \
    --no-dev --no-install-project --no-editable

COPY src/ ./src/
RUN --mount=type=cache,target=/root/.cache/uv \
  uv sync --frozen --python /usr/bin/python3.13 --no-dev --no-editable

# ------- Stage 3: Runtime without uv or the source checkout -------
FROM base AS runtime

ARG APP_UID=1000
ARG APP_GID=1000
ARG APP_HOME=/home/app

# Configuration, caches, and build output must be writable by the runtime user.
# Group 0 write access lets arbitrary non-root UIDs in rootful Docker write files.
RUN (getent group "${APP_GID}" >/dev/null || groupadd --gid "${APP_GID}" app) && \
  useradd --create-home --home-dir "${APP_HOME}" --uid "${APP_UID}" --gid "${APP_GID}" app && \
  mkdir -p /app /workspace /run/docbuild && \
  chown -R "${APP_UID}:0" "${APP_HOME}" /app /workspace /run/docbuild && \
  chmod 0775 "${APP_HOME}" /app /workspace && \
  chmod 0700 /run/docbuild

COPY --from=builder --chown=${APP_UID}:0 /app/.venv /app/.venv
COPY --chown=0:0 --chmod=0644 docker/env.production.toml /etc/docbuild/env.production.toml
RUN chmod 0755 /etc/docbuild

ENV PATH="/app/.venv/bin:${PATH}" \
  HOME=${APP_HOME} \
  XDG_RUNTIME_DIR=/run/docbuild \
  LANG=C.UTF-8 \
  PYTHONUNBUFFERED=1

WORKDIR /workspace
USER app

# Arguments after the image name are passed directly to docbuild.
ENTRYPOINT ["docbuild"]
CMD ["--help"]
