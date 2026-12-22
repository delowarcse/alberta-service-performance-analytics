# Runs the demo and serves the dashboard on port 8501:
#   docker build -t serviceperf .
#   docker run --rm -p 8501:8501 serviceperf
# To measure your own data, mount a folder with your project and pass a command:
#   docker run --rm -p 8501:8501 -v "$PWD:/work" -w /work serviceperf perf run --config project.yaml
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
# The wheel bundles the demo config and sample, so they are copied before the install.
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY configs ./configs
COPY data/sample ./data/sample
RUN pip install .

# Run as an unprivileged user. The demo writes synthetic data and outputs
# under /app; both folders are writable by any user id, so `--user` works too.
RUN useradd --create-home --uid 1000 perf \
    && mkdir -p data/synthetic outputs \
    && chmod 1777 data/synthetic outputs
USER perf

EXPOSE 8501
# Inside a container the dashboard must listen beyond localhost for -p to reach it.
CMD ["perf", "demo", "--address", "0.0.0.0", "--headless"]
