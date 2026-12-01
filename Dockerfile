ARG PHP_IMAGE=php:8.5.13-fpm-alpine3.24@sha256:51414d5291758fe27f58a64c7e8a078465d32cc7dcef7bda803f5b36019802e0
ARG MARIADB_IMAGE=mariadb:12.3.4@sha256:7a6c5d2070f93bb2b233ca818e46dc5ae2f25dd655f794e5216e36dba2d114a3
ARG PYTHON_IMAGE=python:3.14.10-slim-trixie@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604
ARG MINISTACK_IMAGE=ministackorg/ministack:1.5.45@sha256:fff1ea43e5cfd65726fc76ddcfa1c0cf8ca05048ee00ef6c91a927e22d882e34

FROM ${PHP_IMAGE} AS php-extensions
RUN docker-php-ext-install mysqli

FROM ${PHP_IMAGE} AS php-base
COPY --from=php-extensions /usr/local/lib/php/extensions/ /usr/local/lib/php/extensions/
COPY --from=php-extensions /usr/local/etc/php/conf.d/docker-php-ext-mysqli.ini /usr/local/etc/php/conf.d/
COPY --chmod=0644 docker/php/php.ini /usr/local/etc/php/conf.d/zz-htzshop.ini
COPY --chmod=0755 docker/common/check-listening docker/common/idle /usr/local/bin/
RUN rm -rf /usr/src/php.tar.xz* /usr/local/include/php \
        /usr/local/bin/phpize /usr/local/bin/php-config /usr/local/bin/docker-php-ext-* \
        /usr/local/bin/docker-php-source /usr/local/bin/pecl /usr/local/bin/pear /usr/local/bin/peardev \
    && find /usr/local/lib/php -mindepth 1 -maxdepth 1 ! -name extensions -exec rm -rf {} +

FROM php-base AS web
RUN apk add --no-cache 'nginx~=1.30' 'mariadb-client~=11.8' 'bash~=5.3' \
    && mkdir -p /srv/app/public /etc/web
COPY --chmod=0644 docker/web/nginx.conf.template docker/web/php-fpm.conf /etc/web/
COPY --chmod=0755 docker/web/entrypoint /usr/local/bin/web-entrypoint
VOLUME ["/tmp"]
WORKDIR /srv/app
USER 82:82
EXPOSE 8080
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=5s --timeout=3s --start-period=20s --retries=12 \
    CMD kill -0 "$(cat /tmp/nginx.pid)" && kill -0 "$(cat /tmp/php-fpm.pid)" && test -S /tmp/php-fpm.sock && check-listening 8080
ENTRYPOINT []
CMD ["web-entrypoint"]

FROM php-base AS website-api
RUN mkdir -p /srv/app
VOLUME ["/tmp"]
WORKDIR /srv/app
USER 82:82
EXPOSE 8080
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=5s --timeout=3s --start-period=20s --retries=12 \
    CMD kill -0 "$(cat /tmp/idle.pid)"
ENTRYPOINT []
CMD ["idle"]

FROM ${PYTHON_IMAGE} AS llm-api-build
COPY --chmod=0644 docker/llm-api/requirements.txt /tmp/requirements.txt
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --require-hashes --only-binary=:all: -r /tmp/requirements.txt \
    && /opt/venv/bin/pip uninstall --yes pip

FROM ${PYTHON_IMAGE} AS llm-api
RUN pip uninstall --yes --root-user-action=ignore pip \
    && rm -rf /usr/local/lib/python3.14/ensurepip \
    && groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app \
    && mkdir -p /srv/app
COPY --from=llm-api-build /opt/venv /opt/venv
COPY --chmod=0755 docker/common/check-listening docker/common/idle /usr/local/bin/
COPY --chmod=0755 docker/llm-api/entrypoint /usr/local/bin/llm-api-entrypoint
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
VOLUME ["/tmp"]
WORKDIR /srv/app
USER 10001:10001
EXPOSE 8000
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=5s --timeout=3s --start-period=20s --retries=12 \
    CMD kill -0 "$(cat /tmp/idle.pid)"
ENTRYPOINT ["llm-api-entrypoint"]
CMD ["idle"]

FROM ${MARIADB_IMAGE} AS db
RUN mkdir -p /srv/app
COPY --chmod=0755 docker/common/check-listening /usr/local/bin/check-listening
COPY --chmod=0755 docker/db/entrypoint /usr/local/bin/db-entrypoint
ENV MARIADB_ROOT_HOST=localhost
VOLUME ["/tmp", "/run/mysqld"]
USER 999:999
HEALTHCHECK --interval=5s --timeout=3s --start-period=120s --retries=12 CMD check-listening 3306
ENTRYPOINT ["db-entrypoint"]
CMD ["mariadbd"]

FROM ${MINISTACK_IMAGE} AS aws-emulator
RUN mkdir -p /srv/app
COPY --chmod=0755 docker/common/check-listening /usr/local/bin/check-listening
COPY --chmod=0755 docker/aws-emulator/entrypoint /usr/local/bin/aws-emulator-entrypoint
ENV SERVICES=bedrock-runtime \
    IOT_MTLS_ENABLED=0
USER 10001:10001
HEALTHCHECK --interval=5s --timeout=3s --start-period=30s --retries=12 CMD check-listening 4566
ENTRYPOINT ["aws-emulator-entrypoint"]
CMD ["python", "-m", "ministack"]
