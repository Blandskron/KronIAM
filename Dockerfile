# Bases fijadas por digest del índice, válido para amd64 y arm64.
FROM ghcr.io/astral-sh/uv:0.12.8@sha256:d1cbaeadc234fe19c0d93daabcf5e98738cd93c6d1dd4918ef6aa30735feb23a AS uv

FROM python:3.14.11-slim-trixie@sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76 AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/kroniam \
    UV_PYTHON=/usr/local/bin/python \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_NO_CACHE=1
WORKDIR /src
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-default-groups --no-install-project
COPY . .
RUN uv sync --locked --no-default-groups --no-editable
# jwcrypto instala sus pruebas, con claves privadas de ejemplo.
RUN find /opt/kroniam -path '*/jwcrypto/*' -name 'tests*' -delete
# Sin ella, con un «docker build» corriente, no hay nada que comprobar.
ARG VERSION=unknown
RUN test "$VERSION" = unknown || test "$VERSION" = "$(/opt/kroniam/bin/python -c 'from importlib.metadata import version; print(version("kroniam"))')"

FROM python:3.14.11-slim-trixie@sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76
# En producción no se instala nada: sin pip hay menos que vigilar.
RUN python -m pip uninstall --yes --quiet --root-user-action=ignore pip \
    && groupadd --gid 10001 kroniam \
    && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin kroniam \
    && install --directory --owner=10001 --group=10001 --mode=0700 /data
COPY --from=build /opt/kroniam /opt/kroniam
ENV PATH=/opt/kroniam/bin:/usr/local/bin:/usr/bin:/bin \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
ARG VERSION=unknown
ARG REVISION=unknown
ARG CREATED=1970-01-01T00:00:00Z
LABEL org.opencontainers.image.title="KronIAM" \
      org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.description="Gestión de identidades y accesos autoalojada, con OpenID Connect" \
      org.opencontainers.image.vendor="BLANDSKRON" \
      org.opencontainers.image.source="https://github.com/Blandskron/KronIAM" \
      org.opencontainers.image.url="https://github.com/Blandskron/KronIAM" \
      org.opencontainers.image.documentation="https://github.com/Blandskron/KronIAM/tree/main/docs" \
      org.opencontainers.image.version="$VERSION" \
      org.opencontainers.image.revision="$REVISION" \
      org.opencontainers.image.created="$CREATED"
USER 10001:10001
VOLUME /data
EXPOSE 8000
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --start-interval=1s \
    CMD ["python", "-m", "config.healthcheck"]
ENTRYPOINT ["kroniam"]
CMD ["serve"]
