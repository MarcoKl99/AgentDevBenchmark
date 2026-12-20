# Agent image for the benchmark container mode.
#
# Runs OpenCode inside a container that only sees the task working directory, so
# the agent cannot reach the repository (init-states/) on the host. Ollama and
# PostgreSQL stay on the host and are reached via host.docker.internal.
#
# The base image pins CPython 3.13.18, matching the host's .python-version; the
# digest pins the exact multi-arch manifest for reproducibility.
FROM python:3.13.18-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates curl git unzip xz-utils ripgrep \
    && rm -rf /var/lib/apt/lists/*

# uv (Python dependency management used by the benchmark tasks).
RUN curl -LsSf https://astral.sh/uv/install.sh | sh

# OpenCode 2 (Linux build), pinned to the version used on the host.
RUN curl -fsSL https://opencode.ai/v2/install | bash -s -- --version 2.4.3

ENV PATH="/root/.local/bin:/root/.opencode/bin:${PATH}"

WORKDIR /workspace
CMD ["opencode", "--version"]
