"""Worker configuration from environment variables."""

from __future__ import annotations

import os
import socket
import ssl
from dataclasses import dataclass, field

DEV_WORKER_TOKEN = "dev-only-worker-token"
# The same three names the server accepts. Anything else is refused: a
# misspelt "production" must never be read as "not production".
ENVIRONMENTS = ("development", "test", "production")


def _flag(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class WorkerConfig:
    env: str = "development"
    api_url: str = "http://127.0.0.1:8000"
    worker_token: str = DEV_WORKER_TOKEN
    worker_id: str = field(default_factory=lambda: f"{socket.gethostname()}-{os.getpid()}")
    # "isolate" (production) or "dev-unsafe" (no isolation; development only).
    sandbox: str = "isolate"
    allow_unsafe_dev_runner: bool = False
    concurrency: int = 2
    claim_wait_seconds: float = 5.0
    heartbeat_seconds: float = 10.0
    isolate_path: str = "/usr/local/bin/isolate"
    gcc_path: str = "/usr/bin/gcc"
    # Box identifiers used by this worker: first_box_id .. first_box_id + concurrency - 1.
    first_box_id: int = 0
    # Compiler for the development runner, as a command prefix (for example
    # "gcc" or "python -m ziglang cc"). Auto-detected when empty.
    dev_compiler: str = ""
    verify_tls: bool = True
    # PEM bundle used to verify the internal API's certificate, for an
    # institution's private certificate authority. Empty: the system's trust store.
    ca_bundle: str = ""

    def tls_verification(self) -> bool | ssl.SSLContext:
        """What the HTTP client is given as ``verify``."""
        if not self.verify_tls:
            return False
        if self.ca_bundle:
            return ssl.create_default_context(cafile=self.ca_bundle)
        return True

    @classmethod
    def from_env(cls) -> WorkerConfig:
        config = cls(
            env=os.environ.get("SECUREC_ENV", "development"),
            api_url=os.environ.get("SECUREC_INTERNAL_API_URL", "http://127.0.0.1:8000").rstrip("/"),
            worker_token=os.environ.get("SECUREC_WORKER_TOKEN", DEV_WORKER_TOKEN),
            sandbox=os.environ.get("SECUREC_SANDBOX", "isolate"),
            allow_unsafe_dev_runner=_flag("SECUREC_ALLOW_UNSAFE_DEV_RUNNER"),
            concurrency=int(os.environ.get("SECUREC_WORKER_CONCURRENCY", "2")),
            isolate_path=os.environ.get("SECUREC_ISOLATE_PATH", "/usr/local/bin/isolate"),
            gcc_path=os.environ.get("SECUREC_GCC_PATH", "/usr/bin/gcc"),
            first_box_id=int(os.environ.get("SECUREC_FIRST_BOX_ID", "0")),
            dev_compiler=os.environ.get("SECUREC_DEV_COMPILER", ""),
            verify_tls=_flag("SECUREC_VERIFY_TLS", True),
            ca_bundle=os.environ.get("SECUREC_INTERNAL_CA_BUNDLE", "").strip(),
        )
        if os.environ.get("SECUREC_WORKER_ID"):
            config.worker_id = os.environ["SECUREC_WORKER_ID"]
        return config

    def problems(self) -> list[str]:
        """Reasons this configuration must not start."""
        found: list[str] = []
        if self.env not in ENVIRONMENTS:
            found.append(f"unknown environment '{self.env}': SECUREC_ENV must be one of {', '.join(ENVIRONMENTS)}")
        if self.sandbox not in ("isolate", "dev-unsafe"):
            found.append(f"unknown sandbox '{self.sandbox}'")
        if self.sandbox == "dev-unsafe":
            if self.env == "production":
                found.append("the dev-unsafe sandbox provides no isolation and cannot run in production")
            if not self.allow_unsafe_dev_runner:
                found.append("the dev-unsafe sandbox requires SECUREC_ALLOW_UNSAFE_DEV_RUNNER=1")
        if self.env == "production":
            if self.worker_token == DEV_WORKER_TOKEN or len(self.worker_token) < 32:
                found.append("SECUREC_WORKER_TOKEN must be a random value of at least 32 characters")
            if not self.api_url.startswith("https://"):
                found.append("SECUREC_INTERNAL_API_URL must use https in production")
            if self.allow_unsafe_dev_runner:
                found.append("SECUREC_ALLOW_UNSAFE_DEV_RUNNER must not be set in production")
            if not self.verify_tls:
                found.append("SECUREC_VERIFY_TLS must not be switched off in production")
        if self.ca_bundle and not os.path.isfile(self.ca_bundle):
            found.append(f"SECUREC_INTERNAL_CA_BUNDLE does not name a readable file: {self.ca_bundle}")
        if not 1 <= self.concurrency <= 64:
            found.append("SECUREC_WORKER_CONCURRENCY must be between 1 and 64")
        return found
