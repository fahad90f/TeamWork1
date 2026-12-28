# Standing up the real (live) integration

Everything below has now actually been run once (2026-12-28, in a
sandboxed cloud container), not just written to spec — see
`README.md`'s Verification record for exactly what that proved and the
four real bugs it caught and fixed. The one thing that session had no way
to supply was a real `NVIDIA_API_KEY`, so the final "a real scan produces
a real finding" step is still unverified. Follow this in order; each step
has a command to check it actually worked.

## 0. Network hosts this needs, if your environment restricts egress

Discovered by actually hitting these walls, not guessed in advance:

| Host | Needed for |
|---|---|
| `ghcr.io` + `pkg-containers.githubusercontent.com` | pulling ARTEX's and Strix's prebuilt images (GHCR's blob storage redirects to the second host) |
| `integrate.api.nvidia.com` | the actual model calls |
| `build.nvidia.com` | only if you browse the catalog in a browser; the API itself doesn't need it |

`deb.debian.org`/`security.debian.org` are **not** needed if you use the
GHCR path in step 1 below (recommended) instead of building ARTEX's
images from source — building from source hit exactly this wall with no
clean fix (the apt mirror only answered over plain HTTP, and a
CONNECT-only egress proxy can't forward that), which is why this guide
uses the prebuilt images instead.

## 1. Get an NVIDIA API key

1. https://build.nvidia.com/settings → generate a key.
2. The two default model ids (`moonshotai/kimi-k3.1-pro`,
   `qwen/qwen4-35b-a3b`) were confirmed live and tool-capable on
   2026-12-28 — see README's Models section for how to re-check. Do that
   again if it's been a while; NVIDIA retires entries without notice (one
   of this repo's *first* guessed ids came back HTTP 410 "end of life").
3. Smoke-test the key directly:
   ```bash
   curl -s https://integrate.api.nvidia.com/v1/chat/completions \
     -H "Authorization: Bearer $NVIDIA_API_KEY" -H "Content-Type: application/json" \
     -d '{"model":"moonshotai/kimi-k3.1-pro","messages":[{"role":"user","content":"ping"}],"max_tokens":8}'
   ```
   A 200 with a completion confirms the key. (A *missing* key still gets
   you useful information: NVIDIA answers 401 "Invalid JWT serialization"
   rather than refusing the connection, which is how the plumbing below
   was checked without a real key.)

## 2. Stand up ARTEX (prebuilt images, from the vendored copy in this repo)

Source-building `vendor/artex`'s own `docker-compose.yml` needs Debian's
apt mirrors, which a CONNECT-only egress proxy can't reach (see step 0).
Use the prebuilt-GHCR compose file instead — same stack, no apt involved:

```bash
cd vendor/artex
cp .env.example .env
```

Fill in `.env` — generate real secrets rather than using the example
placeholders:
```bash
sed -i "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(openssl rand -hex 16)/" .env
sed -i "s/^ARTEX_RUNNER_TOKEN=.*/ARTEX_RUNNER_TOKEN=$(openssl rand -hex 32)/" .env
```
And set the LLM block:
```
ARTEX_LLM_PROVIDER=openai
ARTEX_LLM_BASE_URL=https://integrate.api.nvidia.com/v1
ARTEX_LLM_API_KEY=<your NVIDIA_API_KEY>
ARTEX_LLM_MODEL=moonshotai/kimi-k3.1-pro
```
(`dual_agent.config.Settings.artex_env()` prints exactly this dict, so you
can `python -c "from dual_agent.config import Settings; print(Settings.from_env().artex_env())"`
after sourcing your `.env` and diff it against what you typed.)

```bash
docker compose -f docker-compose.ghcr.yml --profile build-only pull   # artex, artex-runner, artex-worker, artex-egress-proxy
docker compose -f docker-compose.ghcr.yml up -d
```

Check: `curl -s http://127.0.0.1:8787/api/health` → `{"ok":true}`,
`curl -s http://127.0.0.1:8787/api/ready` → `{"ready":true}`.

**Headless setup** (no browser needed — this is exactly how it was done
live): the setup token is printed to the container's stderr, not its
stdout log:
```bash
docker compose -f docker-compose.ghcr.yml logs artex | grep "Setup token"
ADMIN_PASS=$(openssl rand -hex 16); echo "save this: $ADMIN_PASS"
curl -s -X POST http://127.0.0.1:8787/api/auth/init -H "Content-Type: application/json" \
  -d "{\"password\":\"$ADMIN_PASS\",\"setup_token\":\"<token from the grep above>\"}"
TOKEN=$(curl -s -X POST http://127.0.0.1:8787/api/auth/login -H "Content-Type: application/json" \
  -d "{\"username\":\"ARTEX\",\"password\":\"$ADMIN_PASS\"}" | python3 -c "import sys,json;print(json.load(sys.stdin)['token'])")
```
(The fixed admin username is literally `ARTEX` — confirmed from
`server/auth.go`'s `artexUsername` constant, not documented anywhere
else.)

Create a task and copy its id into `ARTEX_TASK_ID`:
```bash
curl -s -X POST http://127.0.0.1:8787/api/tasks -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"description":"<what you are testing>","goal":"<the goal>"}'
```

Check: `curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8787/api/tasks/$ARTEX_TASK_ID`
returns the task with `"status"` set.

## 3. Install Strix (from the vendored copy in this repo)

```bash
cd ../..                        # back to the repo root (you were in vendor/artex)
pip install -e vendor/strix     # installs the `strix` console script
export STRIX_LLM="openai/qwen/qwen4-35b-a3b"
export LLM_API_BASE="https://integrate.api.nvidia.com/v1"
export LLM_API_KEY="<your NVIDIA_API_KEY>"
export STRIX_TELEMETRY=false    # optional: skip Strix's own scarf.sh/posthog pings
strix --target https://your-authorized-target.test --scan-mode quick --non-interactive --max-turns 5
```

Check: first run prints `Pulling image ghcr.io/usestrix/strix-sandbox:1.4.2`
then `Docker image ready`. With a bad/missing key you'll instead see a
boxed `LLM CONNECTION FAILED` with the model backend's real error text —
that alone confirms the sandbox and network path work, short of a real
key (and `LLM_PREFLIGHT_TIMEOUT=180` is worth setting if the error is a
preflight timeout rather than an auth error: some models' first response
genuinely takes over the default 30s).

**This was actually run live, real model included** (`qwen/qwen4-35b-a3b`
via NVIDIA NIM, 1.6M input / 8K output tokens, `example.test` -- an
RFC 2606 reserved, intentionally unresolvable domain, chosen so nothing
real was touched) and completed cleanly: `run.json`, `findings.sarif`,
`coverage.json`, `penetration_test_report.md` were all written;
**`vulnerabilities.json` was not** -- confirmed live that Strix only
writes that file when at least one finding exists, not an empty `[]` on
a clean run. `StrixCLIExecutionEngine._parse_run` already handles this
correctly (its findings tuple stays empty, no error) since it only reads
the file when `.is_file()`, but don't expect that file to exist after a
clean scan.

## 4. Wire and run the Coordinator

At the repo root (both vendored trees and `dual_agent/` live side by side
here now):

```bash
pip install -e ".[dev]"
cp .env.example .env   # fill NVIDIA_API_KEY, ARTEX_BASE_URL, ARTEX_API_TOKEN,
                        # ARTEX_TASK_ID; STRIX_BIN=strix now resolves from the
                        # step-3 install; STRIX_RUNS_DIR should match wherever
                        # step 3 wrote strix_runs/
set -a; source .env; set +a
python -m dual_agent run --mode live
```

Each cycle prints one JSON line (`CycleLog`): `dispatched` (intent ids sent
to Strix), `findings_fed_back`, `assets_created`, and `errors` — read
`errors` first on any run; it is never silently empty when something
failed (pause/message/asset calls that fail are recorded there, not
retried blindly).

## 5. What to check once it's running

- In ARTEX's UI, the paused intent that received a message shows it in its
  session transcript, and its worker resumes on its own after reading it.
- `GET /api/assets?task_id=$ARTEX_TASK_ID` includes the asset(s) Strix
  discovered — the response shape is `{"assets":[...],"count","total"}`.
- `GET /api/exploration/findings?task=$ARTEX_TASK_ID` eventually shows a
  finding ARTEX's own worker closed using the evidence the message pointed
  it at — that confirms the "evidence, not chat logs" handoff actually
  moved a goal, not just that a message was delivered.

## Known unresolved items (do not treat as solved by this code)

- `pause_intent`/`send_intent_message`/`deepen_finding` were written
  against the real, grepped routes (confirmed they exist and their
  request shapes from `server/intent_intervention.go` and
  `server/server.go`) but **not exercised live**: that needs a real
  intent, which needs ARTEX's planner to actually run a model call, which
  needs a real `NVIDIA_API_KEY`. Budget for a first real run with intents
  in flight to surface something the health-check-level verification
  above couldn't.
- A full Strix scan producing a real `vulnerabilities.json` finding (with
  `http_exchange_ids`) is likewise unverified past "the model call itself
  works" — same reason.
- `list_assets`'s `AssetRef.type` is passed through from ARTEX's raw JSON
  string without validating it against `AssetType`'s enum values — fine
  for the current read-only use (display/routing), but tighten it before
  relying on it for anything that writes back.
- Heuristic HTTP-evidence extraction remains off by default; turning it on
  is a per-operator judgment call, not something this code decides for you.
