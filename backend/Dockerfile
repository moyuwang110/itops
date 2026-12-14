FROM python:3.11-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Asia/Shanghai

WORKDIR /app

# 安装运维工具箱所需的系统命令（ping / arp / ip）
RUN apt-get update \
    && apt-get install -y --no-install-recommends iputils-ping iproute2 net-tools \
    && rm -rf /var/lib/apt/lists/*

# 先装依赖，利用层缓存
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 应用代码
COPY app ./app
# 运维脚本（数据导入、日志回填等）
COPY scripts ./scripts

# 非 root 运行 + SQLite 数据目录
RUN mkdir -p /app/data \
    && groupadd --system --gid 1001 itops \
    && useradd --system --uid 1001 --gid itops --home-dir /app itops \
    && chown -R 1001:1001 /app
USER 1001:1001

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3).status==200 else 1)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=*"]
