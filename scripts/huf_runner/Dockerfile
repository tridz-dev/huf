# Reference HUF Runner. Build from the repo root:
#   docker build -f scripts/huf_runner/Dockerfile -t huf-runner .
FROM python:3.12-slim
RUN pip install --no-cache-dir "litellm>=1.40,<2" \
 && useradd --create-home --uid 10001 runner
WORKDIR /opt
COPY scripts/huf_runner /opt/huf_runner
USER 10001
ENV PYTHONUNBUFFERED=1
# Required at run time: HUF_URL (https) and HUF_RUNNER_TOKEN.
ENTRYPOINT ["python", "-m", "huf_runner"]
