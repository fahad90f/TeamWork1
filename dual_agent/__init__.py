"""Decision/execution orchestrator combining ARTEX and Strix.

ARTEX owns the decision layer: the exploration graph (goal/intent/fact/
finding), the asset graph, and coverage tracking, reached over its REST API.
Strix owns the execution layer: concentrated, tool-equipped pentesting runs
(browser, proxy, terminal, exploit sandbox) invoked through its CLI.

See docs/ARCHITECTURE.md for the division-of-labor contract and
docs/SETUP.md for wiring both engines to real NVIDIA NIM-backed models.
"""

from dual_agent.contracts import (
    AssetRef,
    ExecutionRequest,
    ExecutionResult,
    Finding,
    HttpExchange,
    Intent,
)

__all__ = [
    "AssetRef",
    "ExecutionRequest",
    "ExecutionResult",
    "Finding",
    "HttpExchange",
    "Intent",
]
