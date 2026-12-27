FROM mysteriumnetwork/myst:1.43.8-alpine

RUN apk add --no-cache \
      age \
      zstd \
      python3 \
      py3-pip \
      py3-bcrypt \
      openssl \
      ca-certificates \
 && (pip3 install --no-cache-dir --break-system-packages google-genai boto3 \
     || pip3 install --no-cache-dir google-genai boto3)

RUN mkdir -p /opt/matrix
COPY bundle.py probe.py storage.py nodecfg.py gemini_advisor.py /opt/matrix/
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh /opt/matrix/*.py

ENV TMPFS_DIR=/var/lib/mysterium-node

ENTRYPOINT ["/entrypoint.sh"]
CMD []
