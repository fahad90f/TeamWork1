# Standing up the real (live) integration

This is the part marked UNVERIFIED in the README: none of it was run while
building the orchestrator (no Docker daemon or NVIDIA key in that
environment). Follow it in order; each step has a command to check it
actually worked before moving on.

## 0. Get an NVIDIA API key

1. https://build.nvidia.com/settings → generate a key.
2. Confirm the two default model ids are still live:
   https://build.nvidia.com/models?q=nemotron — if either
   `llama-3.1-nemotron-ultra-253b-v1` or `llama-3.3-nemotron-super-49b-v1.5`
   is gone, pick a replacement from that page and set
   `DUAL_AGENT_DECISION_MODEL` / `DUAL_AGENT_EXECUTION_MODEL` accordingly.
3. Smoke-test the key directly (OpenAI SDK, NVIDIA's own documented
   pattern — not this repo's code):
   ```bash
   curl -s https://integrate.api.nvidia.com/v1/chat/completions \
     -H "Authorization: Bearer $NVIDIA_API_KEY" -H "Content-Type: application/json" \
     -d '{"model":"nvidia/llama-3.3-nemotron-super-49b-v1.5","messages":[{"role":"user","content":"ping"}],"max_tokens":8}'
   ```
   A 200 with a completion confirms the key and model id before either
   engine is wired to it.

## 1. Stand up ARTEX

```bash
git clone https://github.com/BaaRai/ARTEX artex && cd artex
cp .env.example .env
```

Edit `.env`: set
```
ARTEX_LLM_PROVIDER=openai
ARTEX_LLM_BASE_URL=https://integrate.api.nvidia.com/v1
ARTEX_LLM_API_KEY=<your NVIDIA_API_KEY>
ARTEX_LLM_MODEL=nvidia/llama-3.1-nemotron-ultra-253b-v1
```
(`dual_agent.config.Settings.artex_env()` prints exactly this dict, so you
can `python -c "from dual_agent.config import Settings; print(Settings.from_env().artex_env())"`
after sourcing your `.env` and diff it against what you typed.)

```bash
docker compose up -d
# → http://localhost:8787  (docker logs artex | grep "Setup token")
```

Open the UI, finish setup with that token, then in **System → LLM**
confirm the NVIDIA profile loaded (`GET /api/llm/profiles` should list
it). Create a task against your authorized target and copy its id into
`ARTEX_TASK_ID`.

Check: `curl -s -H "Authorization: Bearer $ARTEX_API_TOKEN" http://localhost:8787/api/tasks/$ARTEX_TASK_ID`
returns the task with `"status"` set.

## 2. Install Strix

```bash
curl -sSL https://strix.ai/install | bash
export STRIX_LLM="openai/nvidia/llama-3.3-nemotron-super-49b-v1.5"
export LLM_API_BASE="https://integrate.api.nvidia.com/v1"
export LLM_API_KEY="<your NVIDIA_API_KEY>"
strix --target https://your-authorized-target.test --scan-mode quick --non-interactive --max-turns 5
```

Check: a `strix_runs/<run-name>/vulnerabilities.json` (even an empty
`[]`) appears. That confirms the sandbox pulled, the model answered, and
the output path `StrixCLIExecutionEngine` expects is real.

## 3. Wire and run the Coordinator

```bash
cd /path/to/this/repo
pip install -e ".[dev]"
cp .env.example .env   # fill NVIDIA_API_KEY, ARTEX_BASE_URL, ARTEX_API_TOKEN,
                        # ARTEX_TASK_ID, STRIX_BIN (absolute path from step 2),
                        # STRIX_RUNS_DIR (the same strix_runs/ step 2 wrote to)
set -a; source .env; set +a
python -m dual_agent run --mode live
```

Each cycle prints one JSON line (`CycleLog`): `dispatched` (intent ids sent
to Strix), `findings_fed_back`, `assets_created`, and `errors` — read
`errors` first on any run; it is never silently empty when something
failed (pause/message/asset calls that fail are recorded there, not
retried blindly).

## 4. What to check once it's running

- In ARTEX's UI, the paused intent that received a message shows it in its
  session transcript, and its worker resumes on its own after reading it.
- `GET /api/assets?task_id=$ARTEX_TASK_ID` includes the asset(s) Strix
  discovered.
- `GET /api/exploration/findings?task=$ARTEX_TASK_ID` eventually shows a
  finding ARTEX's own worker closed using the evidence the message pointed
  it at — that confirms the "evidence, not chat logs" handoff actually
  moved a goal, not just that a message was delivered.

## Known unresolved items (do not treat as solved by this code)

- `ArtexHTTPDecisionEngine` and `StrixCLIExecutionEngine` are implemented
  against each project's documented/grepped contract but **not yet
  exercised against a live pair** — budget for the first live run to
  surface a field-name or status-code mismatch the synthetic tests cannot
  catch (they test the Coordinator's logic, not either engine's real
  wire format).
- `list_assets`'s `AssetRef.type` is passed through from ARTEX's raw JSON
  string without validating it against `AssetType`'s enum values — fine
  for the current read-only use (display/routing), but tighten it before
  relying on it for anything that writes back.
- Heuristic HTTP-evidence extraction remains off by default; turning it on
  is a per-operator judgment call, not something this code decides for you.
