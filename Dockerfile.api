FROM docker.m.daocloud.io/library/python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    TZ=Asia/Shanghai

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY scripts ./scripts
COPY prototype ./prototype
COPY assets ./assets
COPY config ./config
COPY profiles ./profiles
COPY README.md HANDOFF.md ./

RUN mkdir -p /app/defaults \
    && cp -a /app/config /app/defaults/config \
    && cp -a /app/profiles /app/defaults/profiles \
    && mkdir -p /app/runs /app/data

COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh

EXPOSE 8765

ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["python", "scripts/server.py"]
