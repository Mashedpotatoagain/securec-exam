# SecureC Exam backend (API, scheduler and internal worker API use this image).
#
# Build from the repository root:
#   docker build -f infrastructure/docker/backend.Dockerfile -t securec/backend:0.1.0 .
#
# STATUS: written but not built during development (no container runtime was
# available on the development machine).

FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN useradd --system --uid 10001 --create-home --shell /usr/sbin/nologin securec

WORKDIR /app
COPY services/backend/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt

COPY services/backend/app ./app
COPY services/backend/migrations ./migrations
COPY services/backend/alembic.ini ./alembic.ini
# Needed only by `python -m app.cli seed-demo`, which production refuses to run.
COPY sample-data ./sample-data

USER securec
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=4s --start-period=20s --retries=4 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3).status == 200 else 1)"

# --proxy-headers is safe here because only the reverse proxy can reach this port.
# --no-access-log: uvicorn's own access log prints the whole request line,
# query string included, and sign-in redirects carry one-time codes there. The
# application writes its own access line (app/core/middleware.py) without the
# query string. Found in the first real run: a query string sent through the
# proxy appeared in this container's log.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--no-server-header", "--no-access-log"]
