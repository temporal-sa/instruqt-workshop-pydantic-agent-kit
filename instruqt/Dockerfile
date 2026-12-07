# VendorGate Workshop Instruqt Sandbox Image (linux/amd64)
# Build from the repository root:
#   docker build --platform linux/amd64 -f instruqt/Dockerfile \
#     -t ghcr.io/temporal-sa/vendorgate-workshop:v1 .
FROM --platform=linux/amd64 python:3.13-slim

ENV DEBIAN_FRONTEND=noninteractive
ENV PYTHONUNBUFFERED=1

# 1. System packages
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        curl \
        ca-certificates \
        git \
        jq \
        procps \
        psmisc \
        nano \
        vim-tiny \
        tmux \
        zip \
    && rm -rf /var/lib/apt/lists/*

# 2. Invisible persistent tmux configuration (no status bar, mouse scrollback)
RUN printf 'set -g status off\nset -g mouse on\nset -g history-limit 50000\nsetw -g aggressive-resize on\n' \
    > /root/.tmux.conf

# 3. uv package manager
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/

# 4. Temporal CLI
RUN curl -sSf https://temporal.download/cli.sh -o /tmp/install-temporal.sh \
    && sh /tmp/install-temporal.sh \
    && rm /tmp/install-temporal.sh \
    && ln -sf /root/.temporalio/bin/temporal /usr/local/bin/temporal

# 5. VS Code code-server (port 8080, dark theme, no workspace trust prompt)
RUN curl -fsSL https://code-server.dev/install.sh | sh \
    && mkdir -p /root/.local/share/code-server/User \
    && printf '{\n  "workbench.colorTheme": "Default Dark+",\n  "workbench.startupEditor": "none",\n  "security.workspace.trust.enabled": false,\n  "editor.fontSize": 14,\n  "editor.tabSize": 4\n}\n' \
       > /root/.local/share/code-server/User/settings.json

# 6. Pre-install Temporal Instruqt Secret Broker CLI (best-effort at build; track setup verifies)
ARG SECRET_BROKER_BASE_URL=https://tmprl-dem-cld-secret-broker-429214323166-us-west-1.s3.us-west-1.amazonaws.com/secret-broker
ARG SECRET_BROKER_VERSION=main
RUN curl -fsSL "${SECRET_BROKER_BASE_URL}/${SECRET_BROKER_VERSION}/install.sh" -o /tmp/install-secret-broker.sh \
    && SECRET_BROKER_BASE_URL="${SECRET_BROKER_BASE_URL}" SECRET_BROKER_VERSION="${SECRET_BROKER_VERSION}" \
       sh /tmp/install-secret-broker.sh \
    && rm -f /tmp/install-secret-broker.sh || true

# 7. Workshop source and pre-synced Python 3.13 environment
WORKDIR /root/workshop
COPY pyproject.toml uv.lock .python-version ./
COPY vendorgate/ ./vendorgate/
COPY exercises/ ./exercises/
COPY downloads/ ./downloads/
COPY scripts/ ./scripts/
COPY tests/ ./tests/

RUN uv sync --frozen && rm -rf /root/.cache/uv

# 8. Stage clean take-home zip served on port 8000 (Download tab)
RUN mkdir -p /tmp/stage/vendorgate-workshop /root/workshop/dist \
    && cp -r pyproject.toml uv.lock .python-version vendorgate exercises tests \
         /tmp/stage/vendorgate-workshop/ \
    && find /tmp/stage -name __pycache__ -type d -exec rm -rf {} + \
    && (cd /tmp/stage && zip -qr /root/workshop/dist/vendorgate-workshop.zip vendorgate-workshop) \
    && cp downloads/index.html /root/workshop/dist/index.html \
    && rm -rf /tmp/stage

# 9. Shell environment (auto-source minted LiteLLM credentials)
RUN printf '\n# VendorGate workshop environment\nexport PATH="$PATH:/root/.temporalio/bin:/usr/local/bin"\nexport TEMPORAL_ADDRESS="${TEMPORAL_ADDRESS:-127.0.0.1:7233}"\nexport VENDORGATE_URL="${VENDORGATE_URL:-http://localhost:8090}"\nexport PYTHONUNBUFFERED=1\n[ -f /root/.litellm-env ] && . /root/.litellm-env\n' \
    >> /etc/bash.bashrc \
    && printf '\ncd /root/workshop\n[ -f /etc/bash.bashrc ] && . /etc/bash.bashrc\n[ -f /root/.litellm-env ] && . /root/.litellm-env\n' \
    >> /root/.bashrc

ENV SHELL=/bin/bash

# Keep PID 1 alive when started without a TTY in Instruqt sandboxes.
CMD ["sleep", "infinity"]
