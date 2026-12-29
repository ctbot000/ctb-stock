FROM node:24-slim AS web
WORKDIR /src/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --ignore-scripts
COPY web ./
RUN npm run build

FROM python:3.15-slim AS wheels
WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY ctb_stock ctb_stock
COPY --from=web /src/ctb_stock/static ctb_stock/static
RUN pip wheel --no-cache-dir --wheel-dir /wheels .

FROM python:3.15-slim
RUN --mount=from=wheels,source=/wheels,target=/wheels \
    pip install --no-cache-dir --no-index --find-links /wheels ctb-stock \
    && useradd --system ctb-stock \
    && install --directory --owner=ctb-stock --mode=0700 /data
USER ctb-stock
WORKDIR /data
ENV CTB_STOCK_HOST=0.0.0.0 CTB_STOCK_DATA_DIR=/data
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/api/session')"]
CMD ["ctb-stock"]
