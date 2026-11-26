"""Print Markdown tables for the experiment results written by run_experiments.ps1.

    .venv/Scripts/python.exe tests/load/summarise_experiments.py [results-directory]

Reads every ``load-<label>-<time>.json`` in the directory (default:
tests/load/results) and, where a label occurs more than once, the newest. The
tables in docs/PRODUCTION_LOAD_TEST_REPORT.md are this script's output.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

TARGETS_P95_MS = {"autosave": 500, "login": 2000, "dashboard_shows_submission": 2000, "final_submit": 3000, "compile_queue": 5000}
ORDER = ["E1", "E2", "E3", "E4", "E5", "E6", "E7", "E8", "B1", "B2", "I1", "S1", "S2", "S3", "S4", "S5", "FULL"]


def newest(directory: Path) -> dict[str, dict[str, Any]]:
    found: dict[str, tuple[str, dict[str, Any]]] = {}
    for path in sorted(directory.glob("load-*-*.json")):
        match = re.fullmatch(r"load-(.+)-(\d{8}T\d{6}Z)\.json", path.name)
        if not match:
            continue
        label, stamp = match.groups()
        data = json.loads(path.read_text(encoding="utf-8"))
        if not data.get("levels"):
            continue
        if label not in found or stamp > found[label][0]:
            found[label] = (stamp, {**data, "file": path.name})
    return {label: data for label, (_, data) in found.items()}


def cell(latency: dict[str, Any], name: str) -> str:
    if name not in latency:
        return "n/a"
    item = latency[name]
    return f"{item['p50_ms']:.0f} / {item['p95_ms']:.0f} / {item['max_ms']:.0f}"


def verdict(value: float | None, limit: float) -> str:
    if value is None:
        return "n/a"
    return f"{value:.0f} ({'met' if value < limit else 'NOT met'})"


def main() -> int:
    directory = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent / "results"
    results = newest(directory)
    labels = [label for label in ORDER if label in results] + sorted(set(results) - set(ORDER))
    if not labels:
        print("no experiment results found")
        return 1

    rows = []
    for label in labels:
        data = results[label]
        level = data["levels"][0]
        servers = data["configuration"]["server_processes"]
        rows.append((label, servers["api"] if isinstance(servers, dict) else servers, data, level))

    print("### Latency (milliseconds: median / 95th percentile / worst)\n")
    print("| Experiment | API processes | Students | Sign-in | Heartbeat | Autosave | Final submission | Compile turnaround | Dashboard shows submission |")
    print("| --- | ---: | ---: | --- | --- | --- | --- | --- | --- |")
    for label, processes, _data, level in rows:
        if "failed" in level:
            print(f"| {label} | {processes} | {level['students']} | FAILED: {level['failed'][:80]} | | | | | |")
            continue
        lat = level["latency_ms"]
        print(f"| {label} | {processes} | {level['students']} | {cell(lat, 'login')} | {cell(lat, 'heartbeat')} | {cell(lat, 'autosave')} | "
              f"{cell(lat, 'final_submit')} | {cell(lat, 'compile_turnaround')} | {cell(lat, 'dashboard_shows_submission')} |")

    print("\n### Work kept (asked of the database itself after each run)\n")
    print("| Experiment | Requests | Failed requests | Autosaves acknowledged / attempted | Submissions confirmed / attempted | Acknowledged revisions lost "
          "| Confirmed submissions missing | Duplicate submissions | Duplicate sessions | Server errors logged |")
    print("| --- | ---: | ---: | --- | --- | ---: | ---: | ---: | ---: | ---: |")
    for label, _processes, _data, level in rows:
        if "failed" in level:
            continue
        integrity = level["integrity"]
        errors = sum(level["errors"].values())
        print(f"| {label} | {level['requests_total']} | {errors} | {level['autosave']['acknowledged']} / {level['autosave']['attempts']} | "
              f"{level['submission']['confirmed']} / {level['submission']['attempts']} | {integrity.get('acknowledged_revisions_lost', 'n/a')} | "
              f"{integrity.get('confirmed_submissions_missing', 'n/a')} | {integrity.get('duplicate_finalised_submissions', 'n/a')} | "
              f"{integrity.get('unauthorised_duplicate_sessions', 'n/a')} | {level['server_log']['tracebacks']} |")

    print("\n### Resources (mean / peak)\n")
    print("| Experiment | Server processes CPU, % of one core | Server memory, MB | Database CPU, % of one core | Database connections | "
          "Queries active at once | Lock waits at once | Machine CPU % | Machine memory % | Simulated worker utilisation |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- | --- | ---: |")

    def pair(resources: dict[str, Any], name: str) -> str:
        item = resources.get(name)
        return f"{item['mean']:.0f} / {item['max']:.0f}" if item else "n/a"

    for label, _processes, _data, level in rows:
        if "failed" in level:
            continue
        res = level["resources"]
        print(f"| {label} | {pair(res, 'server_cpu_percent_of_one_core')} | {pair(res, 'server_rss_mb')} | {pair(res, 'database_cpu_percent_of_one_core')} | "
              f"{pair(res, 'database_connections')} | {pair(res, 'database_active_queries')} | {pair(res, 'database_lock_waits')} | "
              f"{pair(res, 'system_cpu_percent')} | {pair(res, 'system_memory_percent')} | {level['compile'].get('simulated_worker_utilisation', 'n/a')} |")

    print("\n### Proposed targets (95th percentile, milliseconds)\n")
    print("| Experiment | Autosave < 500 | Sign-in < 2000 | Final submission < 3000 | Dashboard shows submission < 2000 | Compile queue delay < 5000 |")
    print("| --- | --- | --- | --- | --- | --- |")
    for label, _processes, _data, level in rows:
        if "failed" in level:
            continue
        lat = level["latency_ms"]

        def p95(name: str) -> float | None:
            return lat[name]["p95_ms"] if name in lat else None

        # Queue delay: from the server's own timestamps where the run recorded them. Older runs did
        # not; for those, turnaround less the simulated service time is an upper bound (it also
        # contains up to 0.7 s of the simulated client's polling interval).
        measured = (level["integrity"].get("interactive_job_queue_delay_ms") or {}).get("p95_ms")
        if measured is not None:
            queue = verdict(measured, 5000)
        else:
            turnaround = p95("compile_turnaround")
            bound = None if turnaround is None else max(0.0, turnaround - level["compile"]["simulated_service_ms"])
            queue = "n/a" if bound is None else f"at most {verdict(bound, 5000)}"
        dashboard = p95("dashboard_shows_submission") if not level["dashboard"]["note"] else None
        print(f"| {label} | {verdict(p95('autosave'), 500)} | {verdict(p95('login'), 2000)} | {verdict(p95('final_submit'), 3000)} | "
              f"{verdict(dashboard, 2000) if dashboard is not None else 'not measurable without Redis'} | {queue} |")

    print("\n### Files\n")
    for label, _processes, data, level in rows:
        extra = ""
        if level.get("interruption"):
            extra = f"  interruption: {level['interruption']}; requests retried on another process: {level.get('requests_retried_on_another_process')}"
        if level.get("errors"):
            extra += f"  errors: {level['errors']}"
        print(f"- {label}: `tests/load/results/{data['file']}`{extra}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
