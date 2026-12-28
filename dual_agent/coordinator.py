"""The combined agent: divides intents between ARTEX (decision, kept
in-house for recon/coverage) and Strix (execution, dispatched for active
exploitation and business-logic work), runs the dispatched batch
concurrently, and feeds each engine's output back to the other.

Division-of-labor rule (decision_engine.classify_intent): an intent whose
goal text matches active-exploit or business-logic hints is handed to
Strix; everything else stays with ARTEX's own planner/worker loop, which
already runs it. This is a routing policy over ARTEX's real intents, not a
simulation of them.

Mutual-help loop, each step backed by a real route/behavior on the engine
named:
  ARTEX -> Strix : coverage_frontier() + list_assets() size the and scope
                   dispatch; each selected Intent becomes one
                   ExecutionRequest (contracts.py).
  Strix -> ARTEX : a confirmed Finding's asset is registered via
                   create_assets()+attach_assets() (POST /api/assets,
                   POST /api/tasks/{id}/assets) if ARTEX did not already
                   have it; the matching intent is paused and sent a
                   summary message (POST .../control, POST .../messages) so
                   ARTEX's own LLM-backed worker can independently verify
                   and close its goal with its own evidence tools --
                   the Coordinator never writes a "finding" into ARTEX on
                   Strix's behalf, consistent with ARTEX's own
                   evidence-not-chat-logs design.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field

from dual_agent.contracts import ExecutionRequest, ExecutionResult, Intent, IntentKind
from dual_agent.decision_engine import DecisionEngine
from dual_agent.execution_engine import ExecutionEngine

ROUTE_TO_EXECUTION = frozenset({IntentKind.ACTIVE_EXPLOIT, IntentKind.BUSINESS_LOGIC})


@dataclass
class CycleLog:
    cycle: int
    dispatched: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    findings_fed_back: int = 0
    assets_created: int = 0


def build_execution_request(
    intent: Intent,
    *,
    scan_mode: str = "standard",
    max_budget_usd: float | None = None,
    max_turns: int | None = None,
) -> ExecutionRequest:
    target = intent.anchored_assets[0].label if intent.anchored_assets else ""
    if not target:
        raise ValueError(f"intent {intent.id!r} has no anchored asset to target")
    return ExecutionRequest(
        intent_id=intent.id,
        target=target,
        instruction=(
            f"ARTEX planning intent {intent.id}: {intent.goal}\n"
            "Validate with a working proof-of-concept; do not report a finding "
            "without reproducible evidence."
        ),
        scan_mode=scan_mode,
        max_budget_usd=max_budget_usd,
        max_turns=max_turns,
    )


class Coordinator:
    def __init__(
        self,
        decision: DecisionEngine,
        execution: ExecutionEngine,
        *,
        max_concurrency: int = 2,
        scan_mode: str = "standard",
        max_budget_usd: float | None = None,
        max_turns: int | None = None,
    ) -> None:
        self._decision = decision
        self._execution = execution
        self._max_concurrency = max_concurrency
        self._scan_mode = scan_mode
        self._max_budget_usd = max_budget_usd
        self._max_turns = max_turns

    def run_cycle(self, cycle: int) -> CycleLog:
        log = CycleLog(cycle=cycle)
        pending = self._decision.list_pending_intents(limit=50)
        routable = [i for i in pending if i.kind in ROUTE_TO_EXECUTION]
        batch = routable[: self._max_concurrency]
        if not batch:
            return log

        requests: dict[str, ExecutionRequest] = {}
        for intent in batch:
            try:
                requests[intent.id] = build_execution_request(
                    intent,
                    scan_mode=self._scan_mode,
                    max_budget_usd=self._max_budget_usd,
                    max_turns=self._max_turns,
                )
            except ValueError as exc:
                log.errors.append(str(exc))

        with ThreadPoolExecutor(max_workers=self._max_concurrency) as pool:
            futures = {
                pool.submit(self._execution.run, request): intent_id
                for intent_id, request in requests.items()
            }
            for future in as_completed(futures):
                intent_id = futures[future]
                log.dispatched.append(intent_id)
                try:
                    result = future.result()
                except Exception as exc:  # noqa: BLE001 -- recorded, not swallowed
                    log.errors.append(f"{intent_id}: execution raised {exc!r}")
                    continue
                try:
                    self._feed_back(result, log)
                except Exception as exc:  # noqa: BLE001 -- recorded, not swallowed
                    # A real adapter call (asset registration, pause, message)
                    # can raise on the live server (seen live: POST /api/assets
                    # rejecting a malformed entry) -- one failed feedback must
                    # not drop the results already collected from other
                    # concurrently-dispatched intents in this cycle.
                    log.errors.append(f"{intent_id}: feedback raised {exc!r}")
        return log

    def _feed_back(self, result: ExecutionResult, log: CycleLog) -> None:
        if result.error:
            log.errors.append(f"{result.intent_id}: {result.error}")
            return

        if result.discovered_assets:
            new_ids = self._decision.create_assets(list(result.discovered_assets))
            if new_ids:
                self._decision.attach_assets(new_ids)
                log.assets_created += len(new_ids)

        if not result.findings:
            return

        paused = self._decision.pause_intent(result.intent_id)
        if not paused:
            log.errors.append(
                f"{result.intent_id}: could not pause intent to deliver "
                f"{len(result.findings)} finding(s); feedback dropped, not retried blindly"
            )
            return

        summary_lines = [
            f"Strix execution run {result.run_name} validated {len(result.findings)} "
            "finding(s) for this intent:"
        ]
        for finding in result.findings:
            confidence_note = (
                "captured HTTP evidence"
                if finding.evidence_confidence == "captured"
                else "no captured HTTP evidence -- verify independently before closing"
            )
            summary_lines.append(
                f"- [{finding.severity}] {finding.title} ({finding.vulnclass}) "
                f"on {finding.asset_label or 'unlabeled asset'}: {confidence_note}."
            )
        delivered = self._decision.send_intent_message(result.intent_id, "\n".join(summary_lines))
        if delivered:
            log.findings_fed_back += len(result.findings)
        else:
            log.errors.append(f"{result.intent_id}: pause succeeded but message delivery failed")

    def run(self, max_cycles: int) -> list[CycleLog]:
        logs: list[CycleLog] = []
        for cycle in range(max_cycles):
            log = self.run_cycle(cycle)
            logs.append(log)
            if not log.dispatched:
                break  # nothing left for Strix to do; ARTEX runs the rest itself
        return logs
