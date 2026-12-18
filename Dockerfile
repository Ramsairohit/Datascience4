FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS training
ENV PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
WORKDIR /app
COPY requirements.txt .
RUN grep -Ev '^(pytest|ruff|pygments|iniconfig|pluggy|httpx|httpcore|certifi|colorama)==' requirements.txt > runtime.txt && \
    python -m pip install --no-cache-dir --only-binary=:all: -r runtime.txt && python -m pip check
COPY peakcast/ peakcast/
COPY data/ data/
COPY examples/ examples/
RUN python -m peakcast.pipeline --release && \
    mkdir -p /release && cp -R runs/$(python -c "import json; print(json.load(open('runs/release.json'))['active'])") /release/ && \
    cp runs/release.json /release/ && chmod -R a+rX /release reports examples

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 PORT=8000
WORKDIR /app
COPY --from=training /usr/local /usr/local
COPY --from=training /app/peakcast peakcast/
COPY --from=training /release runs/
COPY --from=training /app/reports reports/
COPY --from=training /app/examples examples/
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ['PORT']+'/health',timeout=3)"
CMD ["sh", "-c", "exec python -m uvicorn peakcast.api:app --host 0.0.0.0 --port \"$PORT\" --limit-concurrency 24 --timeout-keep-alive 5 --no-server-header --no-access-log"]
