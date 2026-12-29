# The tools that make the drive, so nothing is installed on the computer that builds it.
FROM ghcr.io/astral-sh/uv:0.12 AS uv
FROM node:26-bookworm-slim AS node

FROM ubuntu:24.04
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates cryptsetup-bin dosfstools e2fsprogs gdisk mmdebstrap \
    && rm -rf /var/lib/apt/lists/*
# Copied onto the drive by install.sh, for coding without a network
COPY --from=uv /uv /uvx /coding/bin/
COPY --from=node /usr/local/bin/node /coding/bin/
COPY --from=node /usr/local/lib/node_modules /coding/lib/node_modules
