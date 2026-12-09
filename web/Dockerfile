FROM python:3.12-slim

# 构建期 pip 源：默认官方源；内网/镜像站可用 --build-arg PIP_INDEX_URL=... 覆盖
ARG PIP_INDEX_URL=https://pypi.org/simple
ENV PIP_INDEX_URL=${PIP_INDEX_URL}

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    KB_DB=/data/kb.sqlite3 \
    APP_DB=/data/app.sqlite3 \
    WIKI_DIR=/data/memory-wiki \
    SAG_BIN=/usr/local/bin/sag \
    SAG_HOME=/data/sag-home \
    PORT=8080 \
    TZ=Asia/Shanghai

WORKDIR /app

# 依赖放在代码之前：改代码只重建最后几层，不用重装依赖。

# 构建期脚本（kb/answer.py、kb/build_cards.py）用 PyYAML 读 yaml 配置；
# 服务本身不依赖它，但装了才能在容器里跑构建脚本。
RUN pip install --no-cache-dir "pyyaml>=6.0" || echo "WARN: pyyaml 安装失败，构建脚本不可用（不影响服务）"

# 文件解析与 OCR：PDF 文本/版面、Word、图片、中文识别。
# 不装系统包：opencv 用 headless 版，避免 apt 拉 libGL；
# rapidocr 先 --no-deps 装，依赖自己补齐，防止它把带 GUI 的 opencv 拉进来。
RUN pip install --no-cache-dir \
      "pymupdf>=1.24" \
      "pdfplumber>=0.11" \
      "python-docx>=1.1" \
      "pillow>=10.0" \
      "onnxruntime>=1.17" \
      "opencv-python-headless>=4.9" \
      "pyclipper>=1.3" \
      "shapely>=2.0" \
      "six>=1.16" \
    && pip install --no-cache-dir --no-deps "rapidocr-onnxruntime>=1.3"

# 检索已改用 SQLite FTS5（见 web/retrieval.py），不再需要 37MB 的 SAG 原生二进制。
# 保留 /data 与 /data/sag-home 目录：老数据卷里可能还有历史索引，删目录会破坏可回滚性。
RUN mkdir -p /data /data/sag-home && chmod 0777 /data /data/sag-home

# kb 目录含 safeurl.py：抓取前的 URL 白名单
COPY kb /app/kb
COPY memory /app/memory
COPY skill /app/skill
COPY web /app/web
COPY kb/data/kb.sqlite3 /app/data/kb.sqlite3

# 宿主机上新建的文件可能是 0600，容器以非 root 运行会读不到；统一放开读权限
RUN chmod -R a+rX /app

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=8s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.getenv('PORT','8080') + '/health', timeout=3)"

CMD ["python", "/app/web/app.py"]
