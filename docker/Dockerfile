# Build only with the data-free context produced by docker/prepare.py.
FROM python:3.13-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7 AS deps
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
COPY application.lock engine.lock /tmp/
RUN set -eu; for env in application engine; do \
    python -m venv /opt/$env; \
    /opt/$env/bin/pip install --only-binary=:all: --require-hashes -r /tmp/$env.lock; \
    /opt/$env/bin/pip check; \
    done

FROM postgres:16-bookworm@sha256:13549a9e842d6c688c77087e518976f54fa998fb961eeb642e9f86ff0af27caa
COPY --from=deps /usr/local/ /usr/local/
COPY --from=deps /opt/ /opt/
WORKDIR /opt/ownbook
COPY app/ ./
RUN chmod -R a+rX . && ln -s /opt/engine engine && ln -s /var/lib/postgresql/data data
ENV PATH="/opt/application/bin:${PATH}" PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 HOME=/tmp LANG=C.UTF-8
USER postgres
RUN python -c "import app, uvicorn" && engine/bin/python -c "import psycopg, proteus, trytond"
EXPOSE 28317
HEALTHCHECK --interval=10s --timeout=5s --start-period=180s --retries=6 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:28317/api/books',timeout=4).close()"
ENTRYPOINT ["/bin/bash", "/opt/ownbook/run.sh"]
CMD []
