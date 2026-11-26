# SecureC Exam execution worker: GCC plus the isolate sandbox.
#
# Build from the repository root:
#   docker build -f infrastructure/docker/worker.Dockerfile -t securec/worker:0.1.0 .
#
# This container must run PRIVILEGED, because isolate creates namespaces and
# control groups for each program it runs. Run it ONLY on a dedicated virtual
# machine that holds nothing else: no database, no API, no secrets other than
# the worker token. The virtual machine, not the container, is the outer
# boundary around student code. See docs/DEPLOYMENT.md and ADR-005.
#
# STATUS: written from isolate's documentation but NOT built or run during
# development (no Linux host was available). Before first use, build it on the
# worker host and run the self-test:
#   docker run --rm --privileged --cgroupns=private securec/worker:0.1.0 selftest
# Every probe must pass. The worker also refuses jobs on its own if one fails.

FROM debian:bookworm-slim AS isolate-build
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential ca-certificates git libcap-dev libsystemd-dev pkg-config \
 && rm -rf /var/lib/apt/lists/*
# Pin the isolate release. Review the changelog and security notes before changing it.
ARG ISOLATE_REF=v2.0
RUN git clone --depth 1 --branch "${ISOLATE_REF}" https://github.com/ioi/isolate.git /src/isolate \
 && make -C /src/isolate isolate isolate-cg-keeper

FROM debian:bookworm-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SECUREC_SANDBOX=isolate \
    SECUREC_ISOLATE_PATH=/usr/local/bin/isolate \
    SECUREC_GCC_PATH=/usr/bin/gcc

RUN apt-get update \
 && apt-get install -y --no-install-recommends gcc libc6-dev libcap2 python3 python3-venv ca-certificates util-linux \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --system --uid 10002 --create-home --shell /usr/sbin/nologin worker

COPY --from=isolate-build /src/isolate/isolate /usr/local/bin/isolate
COPY --from=isolate-build /src/isolate/isolate-cg-keeper /usr/local/sbin/isolate-cg-keeper
COPY infrastructure/docker/isolate.conf /usr/local/etc/isolate
# isolate is installed setuid root, as its documentation requires; it drops to a per-box UID for the program.
RUN chown root:root /usr/local/bin/isolate /usr/local/sbin/isolate-cg-keeper /usr/local/etc/isolate \
 && chmod 4755 /usr/local/bin/isolate \
 && chmod 0755 /usr/local/sbin/isolate-cg-keeper \
 && chmod 0644 /usr/local/etc/isolate \
 && mkdir -p /var/local/lib/isolate /run/isolate/locks

WORKDIR /app
COPY services/execution-worker/requirements.txt ./requirements.txt
RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt
COPY services/execution-worker/worker ./worker
COPY infrastructure/docker/worker-entrypoint.sh /usr/local/bin/worker-entrypoint.sh
RUN chmod 0755 /usr/local/bin/worker-entrypoint.sh

ENV PATH="/opt/venv/bin:${PATH}"
ENTRYPOINT ["/usr/local/bin/worker-entrypoint.sh"]
CMD ["run"]
