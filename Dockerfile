FROM python:3.12-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build

RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml requirements.txt README.md ./
COPY src ./src

RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --upgrade pip \
    && /opt/venv/bin/pip install -r requirements.txt \
    && /opt/venv/bin/pip install --no-deps .


FROM python:3.12-slim AS runtime

ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FACTORY_MODE=local

RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 1000 factory \
    && useradd --uid 1000 --gid 1000 --create-home --shell /bin/sh factory

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
COPY --chown=factory:factory policies ./policies
COPY --chown=factory:factory specs ./specs
COPY --chown=factory:factory catalogue ./catalogue
COPY --chown=factory:factory demo_app ./demo_app
COPY --chown=factory:factory docs/adrs ./docs/adrs

USER 1000:1000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import factory; print(factory.__version__)"]

ENTRYPOINT ["factory"]
CMD ["--help"]
