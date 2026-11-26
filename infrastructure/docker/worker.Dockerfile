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
# STATUS: written from isolate's documentation and source but NOT built or run
# during development (no Linux host was available). Before first use, build it
# on the worker host and run the self-test:
#   docker run --rm --privileged --cgroupns=private \
#     --tmpfs /var/local/lib/isolate:size=512m,exec,mode=0755 securec/worker:0.1.0 selftest
# Every probe must pass. The worker also refuses jobs on its own if one fails.

FROM debian:bookworm-slim AS isolate-build
# libseccomp: isolate 2.4 and later install a system-call filter.
# pkg-config and libsystemd-dev: isolate's Makefile asks pkg-config for
# libsystemd whatever target is built (it is needed only by isolate-cg-keeper,
# which this image does not use; see worker-entrypoint.sh).
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      build-essential ca-certificates git libcap-dev libseccomp-dev libsystemd-dev pkg-config \
 && rm -rf /var/lib/apt/lists/*
# Pin the isolate release by tag AND by commit: the result is a setuid-root
# binary and the security boundary around student code, so a moved tag must
# fail the build instead of changing what is installed.
#
# Why not 2.0, which this file used before it was reviewed (isolate's NEWS file):
#   2.1  control-group CPU time is correct when --run is used more than once
#        on one box. The worker compiles and then runs in the same box, so
#        under 2.0 the compiler's CPU time was charged to the student's program.
#   2.4  a system-call filter closes channels between boxes (keyrings, vsock,
#        file locks, io_uring).
#   2.5  fixes for several privilege-boundary bugs in isolate itself.
#   2.6  /dev/shm is no longer shared between boxes: it let one student's
#        program leave data for another's.
# Review the NEWS file and the manual page before changing either value, then
# re-run the self-test: worker/sandbox/isolate.py depends on isolate's options
# and on the keys of its meta file.
ARG ISOLATE_REF=v2.7
ARG ISOLATE_COMMIT=8f185bb37f3f23e29b33b0c7727c91c13429abe3
RUN git clone --depth 1 --branch "${ISOLATE_REF}" https://github.com/ioi/isolate.git /src/isolate \
 && actual="$(git -C /src/isolate rev-parse HEAD)" \
 && if [ "${actual}" != "${ISOLATE_COMMIT}" ]; then \
      echo "isolate ${ISOLATE_REF} is at commit ${actual}, expected ${ISOLATE_COMMIT}" >&2; exit 1; \
    fi \
 && make -C /src/isolate isolate

FROM debian:bookworm-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SECUREC_SANDBOX=isolate \
    SECUREC_ISOLATE_PATH=/usr/local/bin/isolate \
    SECUREC_GCC_PATH=/usr/bin/gcc

# libcap2 and libseccomp2 are isolate's run-time libraries. setpriv, used by the
# entry point, is part of util-linux. The worker runs on Debian's python3 (3.11);
# services/execution-worker/pyproject.toml declares 3.11 as its minimum.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      gcc libc6-dev libcap2 libseccomp2 python3 python3-venv ca-certificates util-linux \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --system --uid 10002 --create-home --shell /usr/sbin/nologin worker

COPY --from=isolate-build /src/isolate/isolate /usr/local/bin/isolate
COPY infrastructure/docker/isolate.conf /usr/local/etc/isolate
# isolate is installed setuid root, as its documentation requires; it drops to a per-box UID for the program.
RUN chown root:root /usr/local/bin/isolate /usr/local/etc/isolate \
 && chmod 4755 /usr/local/bin/isolate \
 && chmod 0644 /usr/local/etc/isolate \
 && mkdir -p /var/local/lib/isolate /run/isolate/locks

WORKDIR /app
COPY services/execution-worker/requirements.txt ./requirements.txt
RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt
COPY services/execution-worker/worker ./worker
COPY infrastructure/docker/worker-entrypoint.sh /usr/local/bin/worker-entrypoint.sh
RUN chmod 0755 /usr/local/bin/worker-entrypoint.sh

ENV PATH="/opt/venv/bin:${PATH}"
# The entry point starts as root to prepare control groups and then runs the
# worker as the unprivileged "worker" user. There is deliberately no USER line:
# the control-group preparation cannot be done by another user.
ENTRYPOINT ["/usr/local/bin/worker-entrypoint.sh"]
CMD ["run"]
