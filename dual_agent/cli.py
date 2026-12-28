"""Entry point: python -m dual_agent run [--mode synthetic|live]

``synthetic`` always works (no Docker, no network, no API key) and exists
to demonstrate/verify the Coordinator's routing and feedback logic against
the fixtures in tests/fixtures.py -- it is not a pentest, it is a dry run
of the orchestration logic.

``live`` is the real target integration: it talks to a running ARTEX
server and shells out to a real strix binary. Both must already be set up
per docs/SETUP.md, including NVIDIA_API_KEY.
"""

from __future__ import annotations

import argparse
import json
import sys

from dual_agent.config import Settings
from dual_agent.coordinator import Coordinator
from dual_agent.decision_engine import ArtexHTTPDecisionEngine, SyntheticDecisionEngine
from dual_agent.execution_engine import StrixCLIExecutionEngine


def _run_synthetic(settings: Settings) -> int:
    from tests.fixtures import (
        make_synthetic_decision_engine,
        make_synthetic_execution_engine,
    )

    decision = make_synthetic_decision_engine()
    execution = make_synthetic_execution_engine()
    coordinator = Coordinator(decision, execution, max_concurrency=settings.max_concurrency)
    logs = coordinator.run(max_cycles=settings.max_cycles)
    for log in logs:
        print(json.dumps(log.__dict__), file=sys.stderr)
    return 0


def _run_live(settings: Settings) -> int:
    if not settings.artex_task_id:
        print("ARTEX_TASK_ID is required for --mode live", file=sys.stderr)
        return 2
    if not settings.decision_route.api_key:
        print(
            "NVIDIA_API_KEY is not set -- ARTEX's and Strix's own model calls will fail",
            file=sys.stderr,
        )
    decision: ArtexHTTPDecisionEngine | SyntheticDecisionEngine = ArtexHTTPDecisionEngine(
        settings.artex_base_url, settings.artex_task_id, settings.artex_api_token
    )
    execution = StrixCLIExecutionEngine(
        settings.strix_bin,
        settings.strix_runs_dir,
        env=settings.strix_env(),
        enable_heuristic_evidence=settings.enable_heuristic_evidence,
    )
    coordinator = Coordinator(decision, execution, max_concurrency=settings.max_concurrency)
    logs = coordinator.run(max_cycles=settings.max_cycles)
    for log in logs:
        print(json.dumps(log.__dict__))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m dual_agent")
    sub = parser.add_subparsers(dest="command", required=True)
    run_parser = sub.add_parser("run")
    run_parser.add_argument("--mode", choices=["synthetic", "live"], default="synthetic")
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    if args.command == "run" and args.mode == "synthetic":
        return _run_synthetic(settings)
    if args.command == "run" and args.mode == "live":
        return _run_live(settings)
    parser.error("unreachable")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
