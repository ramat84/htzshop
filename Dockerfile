ARG PHP_IMAGE=php:8.5.13-fpm-alpine3.24@sha256:51414d5291758fe27f58a64c7e8a078465d32cc7dcef7bda803f5b36019802e0
ARG MARIADB_IMAGE=mariadb:12.3.4@sha256:7a6c5d2070f93bb2b233ca818e46dc5ae2f25dd655f794e5216e36dba2d114a3
ARG PYTHON_IMAGE=python:3.14.10-slim-trixie@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604

FROM ${PHP_IMAGE} AS web
RUN apk add --no-cache 'nginx~=1.30' 'bash~=5.3' \
    && rm -rf /usr/src/php.tar.xz* /usr/local/include/php \
        /usr/local/bin/phpize /usr/local/bin/php-config /usr/local/bin/docker-php-ext-* \
        /usr/local/bin/docker-php-source /usr/local/bin/pecl /usr/local/bin/pear /usr/local/bin/peardev \
    && find /usr/local/lib/php -mindepth 1 -maxdepth 1 ! -name extensions -exec rm -rf {} + \
    && mkdir -p /srv/app /etc/web
COPY --chmod=0644 docker/php/php.ini /usr/local/etc/php/conf.d/zz-htzshop.ini
COPY --chmod=0644 docker/web/nginx.conf.template docker/web/php-fpm.conf /etc/web/
COPY --chmod=0755 docker/web/entrypoint /usr/local/bin/web-entrypoint
COPY --chmod=0644 src/index.php /srv/app/index.php
COPY src/catalog/ /srv/app/catalog/
COPY src/config/ /srv/app/config/
COPY src/routing/ /srv/app/routing/
COPY src/public/ /srv/app/public/
VOLUME ["/tmp"]
WORKDIR /srv/app
USER 82:82
EXPOSE 8080
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=5s --timeout=3s --start-period=20s --retries=12 \
    CMD base="$(printf '%s' "$HTZSHOP_BASE_PATH" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' -e 's|/*$||' -e 's|^/*||')"; \
    wget -q -O /dev/null -T 2 -U htzshop-docker-healthcheck "http://$(cat /tmp/web-listen):8080/${base:+$base/}"
ENTRYPOINT ["web-entrypoint"]

FROM ${PYTHON_IMAGE} AS website-api-build
WORKDIR /build
COPY src/product_api/pyproject.toml src/product_api/uv.lock ./
RUN pip install --no-cache-dir --only-binary=:all: uv==0.13.9 \
    && UV_PROJECT_ENVIRONMENT=/opt/venv uv sync --locked --no-dev --no-install-project --no-cache

FROM ${PYTHON_IMAGE} AS llm-api-build
COPY --chmod=0644 docker/llm-api/requirements.txt /tmp/requirements.txt
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --require-hashes --only-binary=:all: -r /tmp/requirements.txt \
    && /opt/venv/bin/pip uninstall --yes pip

FROM ${PYTHON_IMAGE} AS python-api
RUN pip uninstall --yes --root-user-action=ignore pip \
    && rm -rf /usr/local/lib/python3.14/ensurepip \
    && groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
COPY --chmod=0755 docker/common/check-http /usr/local/bin/check-http
VOLUME ["/tmp"]
WORKDIR /srv/app
USER 10001:10001
STOPSIGNAL SIGTERM

FROM python-api AS website-api
COPY --from=website-api-build /opt/venv /opt/venv
COPY src/product_api/*.py /srv/app/product_api/
EXPOSE 8080
HEALTHCHECK --interval=5s --timeout=3s --start-period=20s --retries=12 \
    CMD check-http 8080 website-api
CMD ["sh", "-c", "exec uvicorn product_api.app:app --host \"${LISTEN_ADDRESS:-0.0.0.0}\" --port 8080 --workers 1 --no-proxy-headers --no-access-log"]

FROM python-api AS llm-api
COPY --from=llm-api-build /opt/venv /opt/venv
COPY services/llm-api/llm_api/ /srv/app/llm_api/
COPY --chmod=0755 docker/llm-api/entrypoint /usr/local/bin/llm-api-entrypoint
EXPOSE 8000
HEALTHCHECK --interval=5s --timeout=3s --start-period=20s --retries=12 \
    CMD check-http 8000 llm-api
ENTRYPOINT ["llm-api-entrypoint"]
CMD ["uvicorn", "--factory", "llm_api.main:create", "--port", "8000", "--workers", "1", "--http", "h11", "--ws", "none", "--no-proxy-headers", "--no-server-header", "--no-access-log", "--log-level", "warning", "--timeout-keep-alive", "5", "--limit-concurrency", "128", "--timeout-graceful-shutdown", "30"]

FROM ${MARIADB_IMAGE} AS db
RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 \
    && rm -rf /var/lib/apt/lists/* \
    && install -d -o 999 -g 999 -m 0755 /run/htzshop-db-reader \
    && mkdir -p /srv/app/migration /srv/app/scripts
COPY --chmod=0644 migration/products.sql migration/products_import_guard.sql /srv/app/migration/
COPY --chmod=0755 scripts/csv_importer_client.sh /srv/app/scripts/
COPY --chmod=0755 docker/common/check-listening /usr/local/bin/check-listening
COPY --chmod=0755 docker/db/entrypoint /usr/local/bin/db-entrypoint
VOLUME ["/tmp", "/run/mysqld"]
USER 0:0
HEALTHCHECK --interval=5s --timeout=3s --start-period=120s --retries=12 \
    CMD test -f /run/mysqld/htzshop-ready && check-listening 3306
ENTRYPOINT ["db-entrypoint"]
CMD ["mariadbd"]
