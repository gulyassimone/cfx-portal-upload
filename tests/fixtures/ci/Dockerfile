FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
    bash docker-cli lua5.4 lua-cjson ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir PyMySQL==1.1.1
