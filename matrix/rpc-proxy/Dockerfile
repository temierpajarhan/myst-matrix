FROM python:3.11-slim
WORKDIR /app
RUN apt-get update \
 && apt-get install -y --no-install-recommends openssl ca-certificates \
 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir aiohttp
COPY main.py /app/main.py
VOLUME ["/certs"]
EXPOSE 8443
CMD ["python", "-u", "/app/main.py"]
