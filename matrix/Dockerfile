FROM mysteriumnetwork/myst:1.43.8-alpine

ARG TARGETARCH
ARG LAYER1_RELEASE_REPO=temierpajarhan/myst-matrix

RUN apk add --no-cache \
      age \
      zstd \
      python3 \
      py3-pip \
      py3-bcrypt \
      openssl \
      ca-certificates \
      curl \
      gcompat \
      libgcc \
 && (pip3 install --no-cache-dir --break-system-packages google-genai boto3 \
     || pip3 install --no-cache-dir google-genai boto3)

RUN mkdir -p /opt/matrix /opt/layer1
COPY bundle.py probe.py storage.py nodecfg.py gemini_advisor.py /opt/matrix/
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh /opt/matrix/*.py

# Holonomy bridge + portable granule wasm from the `layer1-latest` pre-release.
# The amd64 release bundle is optional at build time (a fresh push may not have
# published it yet); entrypoint.sh also restores it from the state bundle.
RUN set -e; \
    if [ -z "$TARGETARCH" ] || [ "$TARGETARCH" = "amd64" ]; then \
      URL="https://github.com/${LAYER1_RELEASE_REPO}/releases/download/layer1-latest/layer1-release-linux-amd64.tar.gz"; \
      if curl -fsSL --retry 2 --max-time 120 "$URL" -o /tmp/layer1-release.tar.gz; then \
        tar -C /opt/layer1 -xzf /tmp/layer1-release.tar.gz \
        && chmod +x /opt/layer1/layer1-bridge; \
      else \
        echo "layer1-latest release not published yet; runtime will fetch or restore it"; \
      fi; \
    fi; \
    rm -f /tmp/layer1-release.tar.gz; \
    ls -l /opt/layer1

ENV TMPFS_DIR=/var/lib/mysterium-node

ENTRYPOINT ["/entrypoint.sh"]
CMD []
