# Architecture

## Why not merge the two codebases

ARTEX (`github.com/BaaRai/ARTEX`) is a self-hosted platform: a Go server,
Postgres, a Next.js web UI, Helm charts, an egress proxy, and per-task
worker containers. Strix (`github.com/usestrix/strix`) is a Python CLI
that launches a Docker sandbox per run (Caido proxy, browser, terminal,
Python exploit runtime), built on the OpenAI Agents SDK. They share no
runtime, no language, and no data model. Grafting one's source into the
other would mean re-implementing most of one of them inside the other for
no functional gain. Instead, both run unmodified, as peers, integrated
over interfaces each already exposes.

## Division of labor

`dual_agent/decision_engine.py::classify_intent` is the Coordinator's own
routing policy (not a field ARTEX returns) over the goal text of each
pending intent from `GET /api/exploration/intents`:

- Matches business-logic hints (`checkout`, `payment`, `workflow`, `race
  condition`, …) → `IntentKind.BUSINESS_LOGIC` → routed to Strix.
- Matches active-exploit hints (`injection`, `xss`, `ssrf`, `rce`, `idor`,
  `auth bypass`, …) → `IntentKind.ACTIVE_EXPLOIT` → routed to Strix.
- Anything else (recon, fingerprinting, asset discovery, …) →
  `IntentKind.UNKNOWN` → **left with ARTEX**, which is already running it
  through its own planner/worker loop; the Coordinator does nothing for
  these intents at all, by design — rerouting them to Strix would just
  duplicate work ARTEX's dual-graph engine already does well.

This is intentionally conservative: a misclassified recon intent costs
nothing (ARTEX keeps doing it), while a misclassified exploit intent
dispatched to Strix wastes a run. The hint lists in
`decision_engine.py` are a starting policy, not a fixed classifier — they
are plain Python tuples, meant to be edited as real intent phrasing from a
live ARTEX task is observed.

## The exact API surface used (grepped from `artex/server/server.go`)

| Call | ARTEX route | Purpose here |
|---|---|---|
| `list_pending_intents` | `GET /api/exploration/intents?task={id}` | pull ARTEX's planning queue |
| `list_assets` | `GET /api/assets?task_id={id}` | current asset graph, for scoping |
| `coverage_frontier` | `GET /api/tasks/{id}/coverage/frontier` | what ARTEX itself considers uncovered |
| `create_assets` | `POST /api/assets` `{"task_id","assets":[...]}` | register assets Strix discovered |
| `attach_assets` | `POST /api/tasks/{id}/assets` `{"asset_ids":[...]}` | bind them to the task |
| `pause_intent` | `POST /api/tasks/{id}/intents/{iid}/control` `{"action":"pause"}` | required before messaging (server enforces this) |
| `send_intent_message` | `POST /api/tasks/{id}/intents/{iid}/messages` `{"message","request_id"}` | hand Strix's summary to ARTEX's own worker |
| `deepen_finding` | `POST /api/exploration/findings/{id}/deepen` | ask ARTEX to re-investigate with new evidence |

`findingPayload`/`FindingDTO` (ARTEX's own finding schema, written
internally by its worker's `report_finding` tool) has **no public POST
route** for a third party to create a finding directly — this is
deliberate on ARTEX's part (`README.md`: "Evidence, not chat logs" — a
finding is only as good as the proof ARTEX's own worker bound to it). The
Coordinator respects that boundary: it never fabricates an ARTEX finding
on Strix's behalf. Instead it delivers Strix's validated result as a
**message into the paused intent**, and ARTEX's own LLM-backed worker
decides whether and how to close the goal, using its own evidence tools.

## The exact CLI surface used (grepped from `strix/interface/cli_args.py`)

`ExecutionRequest.to_argv()` builds: `--target`, `--instruction`,
`--scan-mode {quick|standard|deep}`, `--non-interactive`, optionally
`--max-budget`, `--max-turns`, `--fail-on`. (Verified against the real
installed CLI, strix 1.8.1: `--scan-mode` has no `diff` value — that is a
separate `--scope-mode {auto,diff,full}` flag for repository-diff
targets, not modeled here.) In headless mode strix exits **2** when a
finding meets `--fail-on`'s threshold (default: any finding), **0**
otherwise; `StrixCLIExecutionEngine` treats anything else as a real
execution failure, not a scan outcome. A run's output directory
(`strix_runs/<run-name>/`, per `strix/core/paths.py`) is located by diffing
the run-dir listing before/after the subprocess call, then parsed from
`vulnerabilities.json` (`strix/report/writer.py`) into `Finding` objects
via `Finding.from_strix_vulnerability`.

## Findings evidence: what is and isn't carried across

A Strix finding's `http_exchange_ids` (`strix/tools/reporting/tool.py`)
names rows in Strix's **internal, per-run Caido proxy store** — not a file
on disk. That store is not exported by Strix itself as of this writing, so
the Coordinator cannot read back the literal request/response bytes
outside the sandbox. Rather than fabricate them, `Finding.evidence_confidence`
is set to `"captured"` only to record *that* Strix itself anchored the
finding to real traffic — the Coordinator forwards that signal to ARTEX as
prose in the intent message, not as a synthetic `/api/traffic/ingest`
exchange it invented. `extract_heuristic_http_evidence` is a separate,
opt-in, clearly-labeled best-effort fallback that regexes a fenced
` ```http ` block out of the finding's human-readable Markdown report when
no `http_exchange_ids` are present at all; it is off by default
(`DUAL_AGENT_ENABLE_HEURISTIC_EVIDENCE`) because a misparsed exchange fed
into ARTEX's proof-closing pipeline would be worse than nothing.

## Concurrency

`Coordinator.run_cycle` dispatches up to `max_concurrency` routed intents
at once via `concurrent.futures.ThreadPoolExecutor` — both engines are
I/O-bound from the Coordinator's point of view (one is an HTTP client, the
other blocks on a subprocess), so threads are sufficient; no asyncio
event loop is needed on either side of this boundary. `Coordinator.run`
loops cycles until either `max_cycles` is reached or a cycle routes
nothing, at which point ARTEX's own loop is left to run the remaining
(recon/coverage) work on its own — the Coordinator does not need to drive
every last step of a task, only the parts it was built to hand off.
