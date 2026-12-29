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

COPY --platform=linux/amd64 --from=ghcr.io/temierpajarhan/layer1-bin:latest /layer1-bridge /opt/layer1/layer1-bridge
COPY --platform=linux/amd64 --from=ghcr.io/temierpajarhan/layer1-bin:latest /cfc_granule.wasm /opt/layer1/cfc_granule.wasm
COPY --platform=linux/amd64 --from=ghcr.io/temierpajarhan/layer1-bin:latest /cfc_granule.cwasm /opt/layer1/cfc_granule.cwasm
RUN chmod +x /opt/layer1/layer1-bridge 2>/dev/null || true

ENV TMPFS_DIR=/var/lib/mysterium-node

ENTRYPOINT ["/entrypoint.sh"]
CMD []
