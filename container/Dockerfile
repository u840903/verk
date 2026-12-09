# Image for running verk unattended in a container, with outbound traffic
# limited to an allowlist (see init-firewall.sh). Build from the repo root:
#   docker build -t verk -f container/Dockerfile .
FROM node:22-bookworm

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates curl dnsutils git ipset iptables jq python3 python3-venv tmux \
 && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg \
      -o /usr/share/keyrings/githubcli-archive-keyring.gpg \
 && echo "deb [signed-by=/usr/share/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
      > /etc/apt/sources.list.d/github-cli.list \
 && apt-get update && apt-get install -y --no-install-recommends gh \
 && rm -rf /var/lib/apt/lists/*

COPY container/init-firewall.sh /usr/local/bin/init-firewall
RUN chmod 755 /usr/local/bin/init-firewall

# Claude Code runs as the unprivileged "node" user, which has no sudo, so it
# can't change the firewall.
USER node
ENV PATH=/home/node/.local/bin:$PATH \
    VERK_CONTAINER=1
RUN curl -fsSL https://claude.ai/install.sh | bash \
 && curl -LsSf https://astral.sh/uv/install.sh | sh

# EGM and bruk come from their marketplaces. verk is this checkout, loaded
# with --plugin-dir, so the image always matches the code it was built from.
RUN claude plugin marketplace add google/elephant-goldfish-model \
 && claude plugin install egm@egm \
 && claude plugin marketplace add u840903/bruk \
 && claude plugin install bruk@bruk
COPY --chown=node:node . /opt/verk

RUN git config --global init.defaultBranch main && mkdir -p /home/node/work
WORKDIR /home/node/work
CMD ["sleep", "infinity"]
