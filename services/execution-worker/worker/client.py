"""HTTP client for the backend's internal worker API."""

from __future__ import annotations

from typing import Any

import httpx

from worker.config import WorkerConfig

PREFIX = "/internal/v1/worker"


class BackendClient:
    def __init__(self, config: WorkerConfig, transport: httpx.BaseTransport | None = None) -> None:
        self._worker_id = config.worker_id
        self._http = httpx.Client(
            base_url=config.api_url,
            headers={"Authorization": f"Bearer {config.worker_token}"},
            timeout=httpx.Timeout(30.0, connect=5.0),
            verify=config.tls_verification(),
            transport=transport,
        )

    def close(self) -> None:
        self._http.close()

    def heartbeat(self, sandbox: str, selftest_passed: bool, info: dict[str, Any]) -> None:
        response = self._http.post(
            f"{PREFIX}/heartbeat",
            json={"worker_id": self._worker_id, "sandbox": sandbox, "selftest_passed": selftest_passed, "info": info},
        )
        response.raise_for_status()

    def claim(self, wait_seconds: float) -> dict[str, Any] | None:
        response = self._http.post(
            f"{PREFIX}/claim",
            json={"worker_id": self._worker_id, "wait_seconds": wait_seconds},
            timeout=wait_seconds + 15,
        )
        response.raise_for_status()
        return response.json()["data"]["job"]

    def is_cancelled(self, job_id: str) -> bool:
        response = self._http.get(f"{PREFIX}/jobs/{job_id}/cancelled", timeout=5)
        response.raise_for_status()
        return bool(response.json()["data"]["cancelled"])

    def submit_result(self, job_id: str, result: dict[str, Any]) -> bool:
        response = self._http.post(
            f"{PREFIX}/jobs/{job_id}/result", json={"worker_id": self._worker_id, "result": result}
        )
        response.raise_for_status()
        return bool(response.json()["data"]["accepted"])
