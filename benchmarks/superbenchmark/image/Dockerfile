ARG BASE_IMAGE=python:3.11-slim
FROM ${BASE_IMAGE}

ARG SUPERBENCH_REPO_URL=https://github.com/microsoft/superbenchmark
ARG SUPERBENCH_TAG=v0.12.0

ENV DEBIAN_FRONTEND=noninteractive \
    PIP_DEFAULT_TIMEOUT=300 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    git \
    openssh-client \
    rsync \
    sshpass \
    vim \
    && rm -rf /var/lib/apt/lists/*

COPY patches/control-node-use-inventory-hosts.patch patches/container-cli.patch /tmp/

WORKDIR /opt/superbenchmark

RUN git clone --branch ${SUPERBENCH_TAG} --depth 1 ${SUPERBENCH_REPO_URL} /opt/superbenchmark

RUN git apply /tmp/control-node-use-inventory-hosts.patch && git apply /tmp/container-cli.patch

RUN python -m pip install --retries 10 --timeout 300 .

# sb v0.12.0 only requires pandas>=1.1.5; pandas 3.x breaks `sb result summary`
# ("Cannot specify both 'axis' and 'index'/'columns'").
RUN python -m pip install --retries 10 --timeout 300 'pandas<3'

RUN mkdir -p /etc/ssh && \
    printf '%s\n' \
    'Host *' \
    '    StrictHostKeyChecking no' \
    '    UserKnownHostsFile /dev/null' \
    '    LogLevel ERROR' \
    > /etc/ssh/ssh_config && \
    chmod 600 /etc/ssh/ssh_config

RUN sb version

COPY configs/ /workspace/
COPY scripts/ /workspace/scripts/
RUN chmod +x /workspace/scripts/*.sh

WORKDIR /workspace

ENTRYPOINT ["sleep"]
CMD ["infinity"]