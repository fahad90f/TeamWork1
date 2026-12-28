# dual-agent — ARTEX (decision) × Strix (execution), coordinated

Both upstream projects' full source now lives in this repo --
`vendor/artex/` ([ARTEX](https://github.com/BaaRai/ARTEX), AGPLv3) and
`vendor/strix/` ([Strix](https://github.com/usestrix/strix), Apache-2.0),
copied verbatim with license preserved; exact upstream commits in
`THIRD_PARTY_SOURCES.md`. They are not source-merged into one codebase --
that would mean grafting a Go/Postgres/Next.js platform onto a
Python/Docker-sandbox CLI with no shared internals, for no functional
gain, while also requiring the whole result to carry ARTEX's AGPLv3
instead of Strix keeping its own Apache-2.0. Each tree stays exactly as
upstream built it, under its own license, and the orchestrator in
`dual_agent/` integrates them as peers over their own real interfaces:
ARTEX's REST API (served by `vendor/artex`) and Strix's CLI/file outputs
(installed from `vendor/strix`).

## Why this split

| | ARTEX | Strix |
|---|---|---|
| What it already is | A long-running **decision** engine: dual-graph planner (exploration graph of goal→intent→fact→finding, plus a shared asset graph), coverage frontier, multi-LLM profile rotation, proof-gated goal closing. | A concentrated **execution** engine: a per-run toolkit (HTTP proxy, browser automation, terminal, Python exploit sandbox) that validates vulnerabilities with working PoCs. |
| What it is bad at doing instead | Does not ship the active-exploitation tooling (browser/proxy-driven PoC runs) Strix has. | Does not keep a persistent, continuously-updated asset/coverage model across a long campaign the way ARTEX's task does. |
| Role here | **Decision**: owns scope, priority, and what counts as proof. | **Execution**: owns concentrated bursts of real tool use against what ARTEX flags as worth a deeper look. |

So the Coordinator (`dual_agent/coordinator.py`) does not duplicate work
between them -- it routes. An ARTEX intent whose goal text reads as
active-exploitation or business-logic work is dispatched to Strix as one
CLI run; everything else (recon, asset discovery, coverage bookkeeping)
stays exactly where it already runs well: inside ARTEX's own
planner/worker loop. See `docs/ARCHITECTURE.md` for the full mechanism and
the exact ARTEX route each integration point calls.

## Help-each-other loop (both directions, both real APIs)

```
         ARTEX (decision)                           Strix (execution)
  exploration graph + asset graph                browser/proxy/terminal/
  + coverage frontier                               exploit sandbox
            |                                                |
            |  GET /api/exploration/intents                  |
            |  GET /api/assets                                |
            |  GET /api/tasks/{id}/coverage/frontier           |
            |------------------------------------------------>|
            |   -> one ExecutionRequest per routed intent,    |
            |      dispatched concurrently (ThreadPoolExecutor)|
            |                                                |
            |          vulnerabilities.json (validated PoC)   |
            |<------------------------------------------------|
            |  POST /api/assets (new assets Strix touched)    |
            |  POST /api/tasks/{id}/assets (attach them)       |
            |  POST /api/tasks/{id}/intents/{iid}/control      |
            |    {"action":"pause"}                            |
            |  POST /api/tasks/{id}/intents/{iid}/messages     |
            |    (summary of what Strix validated)             |
            |                                                |
     ARTEX's own worker reads the message and independently
     verifies/closes the goal with its own evidence-binding
     tools -- the Coordinator never writes a "finding" into
     ARTEX on Strix's behalf.
```

Every arrow above names a route that exists in ARTEX's own
`server/server.go` route table or a flag documented in Strix's own
`strix/interface/cli_args.py` / docs -- grepped from each project's source
while building this, not assumed. `decision_engine.py` and
`execution_engine.py` cite the exact handler/flag next to each call.

## Models: NVIDIA NIM for both roles

Both engines already accept a plain `provider/model` string against an
OpenAI-compatible endpoint (that is each project's own, pre-existing
mechanism — nothing NVIDIA-specific was added to either):

- ARTEX: `ARTEX_LLM_PROVIDER=openai` + `ARTEX_LLM_BASE_URL` + `ARTEX_LLM_MODEL`
  (`artex/docs/local-models.md`, written for self-hosted vLLM/llama.cpp —
  the same shape fits any OpenAI-compatible endpoint, NVIDIA NIM included).
- Strix: `STRIX_LLM=openai/<model>` + `LLM_API_BASE`
  (`strix/docs/llm-providers/local.mdx`, the "LM Studio / OpenAI
  Compatible" section).

`dual_agent/config.py` wires both to `https://integrate.api.nvidia.com/v1`
with one `NVIDIA_API_KEY`, using two roles so each engine gets a model
sized to what it actually does:

| Role | Default model | Used by |
|---|---|---|
| Decision (`DUAL_AGENT_DECISION_MODEL`) | `nvidia/llama-3.1-nemotron-ultra-253b-v1` — large, reasoning-tuned | ARTEX's planner/main-agent/worker |
| Execution (`DUAL_AGENT_EXECUTION_MODEL`) | `nvidia/llama-3.3-nemotron-super-49b-v1.5` — smaller, faster, high tool-call volume | Strix's agent loop |

**FILL:** confirm both ids are still live on
[build.nvidia.com](https://build.nvidia.com/models) before a real run —
NVIDIA's catalog changes without notice; this was last checked 2026-12.
Either engine's own model list stays available too (Anthropic, OpenAI,
etc.) — NVIDIA is the default, not the only option; override either
`DUAL_AGENT_*_MODEL` or either engine's native env vars directly if a
different provider fits a given task better.

## Repository layout

```
vendor/artex/              full ARTEX source, verbatim, AGPLv3 (own LICENSE kept)
vendor/strix/               full Strix source, verbatim, Apache-2.0 (own LICENSE kept)
THIRD_PARTY_SOURCES.md       upstream commit + license for each vendored tree
dual_agent/
  contracts.py        wire-format dataclasses shared by both adapters
  config.py            role -> model routing (NVIDIA NIM by default)
  decision_engine.py   ArtexHTTPDecisionEngine (real) + SyntheticDecisionEngine (tests)
  execution_engine.py  StrixCLIExecutionEngine (real) + SyntheticExecutionEngine (tests)
  coordinator.py        division of labor + concurrency + feedback loop
  report_merge.py       unifies each engine's own findings into one report
  cli.py / __main__.py   `python -m dual_agent run --mode synthetic|live`
tests/                   24 tests, all synthetic -- no Docker/network/API key required
docs/ARCHITECTURE.md      the mechanism in full, route by route
docs/SETUP.md             build vendor/artex + install vendor/strix + wire NVIDIA keys
```

## Running it

**Synthetic (works right now, proves the orchestration logic only):**

```bash
pip install -e ".[dev]"
pytest -q                               # 24 passed
python -m dual_agent run --mode synthetic
```

**Live (the real target integration — see `docs/SETUP.md` for every step):**

```bash
cp .env.example .env   # fill NVIDIA_API_KEY, ARTEX_TASK_ID, etc.
set -a; source .env; set +a
python -m dual_agent run --mode live
```

## Verification record

- **Feature core (routing policy, contracts, coordinator, report merge):**
  implemented and unit-tested — `pytest -q` → **24 passed**, against
  deterministic synthetic fixtures (`tests/fixtures.py`), no live service
  involved.
- **Adapter contracts:** `ArtexHTTPDecisionEngine` and
  `StrixCLIExecutionEngine` are written against each project's real,
  grepped API routes and CLI flags (cited in `docs/ARCHITECTURE.md`), with
  `httpx`/`subprocess` imported lazily so the synthetic path never needs
  them.
- **Target integration: UNVERIFIED.** No Postgres-backed ARTEX server and
  no Strix sandbox Docker image were stood up while building this (no
  Docker daemon / NVIDIA key available in this environment) — the HTTP and
  CLI adapters have not been exercised against a live instance of either
  tool. `docs/SETUP.md` gives the exact commands to do that and what to
  check once it's running.
- **Heuristic HTTP-evidence extraction** (`extract_heuristic_http_evidence`)
  is off by default and explicitly labeled best-effort in code and docs: it
  parses a human-readable Markdown report, not Strix's internal proxy
  store, and feeding a misparsed exchange into ARTEX's proof pipeline would
  be worse than feeding nothing.
