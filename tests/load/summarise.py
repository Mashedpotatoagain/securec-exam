"""Print the result files of loadtest.py as Markdown tables.

    .venv/Scripts/python.exe tests/load/summarise.py tests/load/results/load-*.json

Used to write docs/PERFORMANCE_REPORT.md, so the numbers there can be regenerated.
"""

from __future__ import annotations

import glob
import json
import sys
from pathlib import Path

OPERATIONS = [
    ("login", "Sign in"),
    ("join", "Join"),
    ("preflight", "Preflight"),
    ("enter_waiting_room", "Enter waiting room"),
    ("start_examination", "Start examination (one request)"),
    ("paper", "Fetch paper"),
    ("heartbeat", "Heartbeat"),
    ("autosave", "Autosave"),
    ("run_request", "Compile/run request"),
    ("job_poll", "Job status poll"),
    ("compile_turnaround", "Compile turnaround (request to result)"),
    ("final_submit", "Final submission"),
]


def main() -> int:
    paths = [p for pattern in sys.argv[1:] for p in sorted(glob.glob(pattern))]
    if not paths:
        print(__doc__)
        return 1
    levels = []
    for path in paths:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        print(f"<!-- {Path(path).name}: started {data['started_at']}, machine {data['machine']}, configuration {data['configuration']} -->")
        levels += [level for level in data["levels"] if "failed" not in level]
        for level in data["levels"]:
            if "failed" in level:
                print(f"<!-- level {level['students']} FAILED: {level['failed']} -->")
    levels.sort(key=lambda level: (level["students"], level["ramp_seconds"]))
    names = [f"{level['students']}" + ("" if level["ramp_seconds"] >= level["students"] * 0.3 else f" (burst {level['ramp_seconds']:.0f} s)") for level in levels]

    def row(label: str, values: list[object]) -> None:
        print(f"| {label} | " + " | ".join(str(v) for v in values) + " |")

    print("\n### Outcome\n")
    row("Students", names)
    print("|---|" + "---:|" * len(levels))
    row("Arrival window (s)", [f"{level['ramp_seconds']:.0f}" for level in levels])
    row("Entered the waiting room", [level["entered_waiting_room"] for level in levels])
    row("Failed to enter", [level["failed_entry"] for level in levels])
    row("Requests sent", [level["requests_total"] for level in levels])
    row("Requests failed", [sum(v for k, v in level["errors"].items() if not k.startswith("worker")) for level in levels])
    row("Autosaves acknowledged / attempted", [f"{level['autosave']['acknowledged']} / {level['autosave']['attempts']}" for level in levels])
    row("Submissions confirmed / attempted", [f"{level['submission']['confirmed']} / {level['submission']['attempts']}" for level in levels])
    row("Sessions the server holds as submitted", [level["submission"]["server_sessions_submitted"] for level in levels])
    row("Compile jobs completed / failed", [f"{level['compile']['jobs_completed']} / {level['compile']['jobs_failed']}" for level in levels])
    row("Monitoring messages per connection", [round(level["websocket"]["messages"] / max(1, level["websocket"]["connections"])) for level in levels])
    row("Monitoring data per connection (MB)", [round(level["websocket"]["megabytes"] / max(1, level["websocket"]["connections"]), 2) for level in levels])
    row("Monitoring connections dropped", [level["websocket"]["dropped_or_failed"] for level in levels])
    row("Server log: 'database is locked'", [level.get("server_log", {}).get("database_is_locked", "") for level in levels])
    row("Server log: tracebacks", [level.get("server_log", {}).get("tracebacks", "") for level in levels])

    print("\n### Latency (milliseconds): median / 95th percentile / maximum\n")
    row("Operation", names)
    print("|---|" + "---:|" * len(levels))
    for key, label in OPERATIONS:
        cells = []
        for level in levels:
            stats = level["latency_ms"].get(key)
            cells.append(f"{stats['p50_ms']:.0f} / {stats['p95_ms']:.0f} / {stats['max_ms']:.0f}" if stats else "")
        row(label, cells)

    print("\n### Resources\n")
    row("Measure", names)
    print("|---|" + "---:|" * len(levels))
    for key, label in [
        ("server_cpu_percent_of_one_core", "Server process CPU, % of one core, mean / peak"),
        ("server_rss_mb", "Server process memory (MB), mean / peak"),
        ("system_cpu_percent", "Whole machine CPU %, mean / peak (includes the simulated clients)"),
        ("system_memory_percent", "Whole machine memory %, mean / peak"),
    ]:
        row(label, [f"{level['resources'].get(key, {}).get('mean', '')} / {level['resources'].get(key, {}).get('max', '')}" for level in levels])
    row("Database file after the run (MB)", [level.get("database_file_mb", "") for level in levels])
    row("Preparation, including issuing credentials (s)", [level.get("preparation_seconds", "") for level in levels])
    row("Wall time of the level (s)", [level["wall_seconds"] for level in levels])
    for level in levels:
        if level["errors"]:
            print(f"\nErrors at {level['students']} students (arrival {level['ramp_seconds']:.0f} s): {level['errors']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
