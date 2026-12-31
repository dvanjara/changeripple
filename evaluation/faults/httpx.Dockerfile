# Test image for encode/httpx at e347fb5e. Build from a checkout of it, as `eval-httpx`.
FROM python:3.14-slim
WORKDIR /work
COPY . /work
RUN pip install -q --root-user-action=ignore -e '.[brotli,cli,http2,socks,zstd]' chardet==5.2.0 'coverage[toml]==7.10.6' cryptography==45.0.7 pytest==8.4.1 trio==0.31.0 trustme==1.2.1 uvicorn==0.38.0 'click==8.1.8'
