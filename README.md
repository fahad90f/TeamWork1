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
| Decision (`DUAL_AGENT_DECISION_MODEL`) | `moonshotai/kimi-k3.1-pro` — 1M context, thinking + tool-calling | ARTEX's planner/main-agent/worker |
| Execution (`DUAL_AGENT_EXECUTION_MODEL`) | `qwen/qwen4-35b-a3b` — 1M context, thinking + tool-calling, fast MoE | Strix's agent loop |

**Live-verified, not guessed** (2026-12-28): both ids were checked against
the real `GET /v1/models` catalog (`supports_tools: true` -- required,
since both engines are tool-calling agents; most catalog entries do *not*
set this) and both reached NVIDIA's real auth boundary (clean 401 with a
placeholder key, not 404/410) through each engine's own actual wiring —
Strix's CLI directly, and a raw `chat/completions` call for the decision
role. An earlier, unverified pair of guessed Nemotron ids was caught by
this exact check: NVIDIA's API returned **HTTP 410 "has reached its end
of life"** for one of them. NVIDIA's catalog changes without notice, so
re-run the check before trusting these long-term:
```bash
curl https://integrate.api.nvidia.com/v1/models -H "Authorization: Bearer $NVIDIA_API_KEY" \
  | python3 -c "import json,sys; [print(m['id']) for m in json.load(sys.stdin)['data'] if m.get('supports_tools')]"
```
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

- **Feature core** (routing policy, contracts, coordinator, report merge):
  unit-tested — `pytest -q` → **24 passed**, deterministic synthetic
  fixtures, no live service involved.
- **Target integration: live-verified**, not just written-to-spec. A real
  ARTEX stack (Postgres + artex + artex-runner, GHCR images, `docker
  compose -f vendor/artex/docker-compose.ghcr.yml up -d`) was stood up and:
  - `/api/health` → `{"ok":true}`, `/api/ready` → `{"ready":true}`;
  - a real task was created (`POST /api/tasks`) and authenticated against
    with a real JWT (`/api/auth/init` → `/api/auth/login`);
  - `ArtexHTTPDecisionEngine.list_pending_intents/list_assets/
    coverage_frontier` all ran against it successfully;
  - `create_assets`/`attach_assets` were run end-to-end and the asset
    round-tripped back through `list_assets` — this caught and fixed three
    real bugs the synthetic tests could not: `POST /api/assets` requires
    `method` on an endpoint asset, `POST /api/tasks/{id}/assets` requires
    `source_summary`, and a fully-rejected `POST /api/assets` call returns
    `"results": null`, not `[]`.
  - Strix (installed from `vendor/strix`, `strix 1.8.1`) was run against
    its real sandbox (`ghcr.io/usestrix/strix-sandbox:1.4.2`, pulled live)
    through to NVIDIA NIM's real API — which caught a fourth real bug:
    Strix's headless "findings found" exit code is **2**, not the 1 this
    repo originally assumed (fixed in `execution_engine.py`).
  - **A complete real Strix scan was run to completion**, real model
    included (`qwen/qwen4-35b-a3b`, 1.6M input / 8K output tokens, 28
    requests): it correctly diagnosed `example.test` (RFC 2606, chosen so
    nothing real was touched) as unresolvable via genuine DNS diagnostics
    and control checks against known-good hosts, reported **zero
    fabricated findings**, and wrote a full report
    (`run.json`/`findings.sarif`/`coverage.json`/
    `penetration_test_report.md`). This caught a fifth real detail:
    **`vulnerabilities.json` is not written at all on a clean run** — not
    even an empty `[]`, contradicting this repo's own first guess.
    `StrixCLIExecutionEngine._parse_run` already handled it correctly
    (verified by running it against this exact real run directory), since
    it only reads the file when present.
  - **A real boundary, diagnosed rather than worked around:** ARTEX's own
    planner/worker LLM calls run inside its Docker container, and this
    sandbox's credential injection (for a key saved via a credential tool)
    only reaches the host's own process namespace — confirmed with a
    direct connection-refused test from inside the container to the host
    proxy's port, not guessed. `POST /api/llm/test` from inside the
    container does reach NVIDIA's real API (TLS trust fixed via
    `sandbox/artex-proxy-ca.override.yml`), just with whatever literal
    key value was configured, since injection does not apply there. This
    is why `pause_intent`/`send_intent_message`/`deepen_finding` (which
    need an actual ARTEX intent, which needs ARTEX's planner to make a
    working model call) remain unverified in *this* environment — not
    because the API routes are wrong, but because of where this sandbox
    scopes credential injection. Outside this kind of sandbox,
    `ARTEX_LLM_API_KEY` just holds the real key directly and the gap does
    not exist.
- **Models:** `DUAL_AGENT_DECISION_MODEL`/`DUAL_AGENT_EXECUTION_MODEL`
  were corrected from an initial guess to live-verified ids after NVIDIA's
  real API returned **HTTP 410 "has reached its end of life"** for one of
  the originals — see the Models section above.
- **Heuristic HTTP-evidence extraction** (`extract_heuristic_http_evidence`)
  is off by default and explicitly labeled best-effort in code and docs: it
  parses a human-readable Markdown report, not Strix's internal proxy
  store, and feeding a misparsed exchange into ARTEX's proof pipeline would
  be worse than feeding nothing. Not exercised live (needs a real finding).
