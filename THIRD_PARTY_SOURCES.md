# Vendored source: provenance and licenses

`vendor/artex/` and `vendor/strix/` are unmodified, full working-tree copies
of the two upstream projects this repo combines. `.git` was stripped from
each (no history, no remotes) — the exact commit each copy was taken from
is recorded below so it can be re-verified or re-synced later.

| Directory | Upstream | Commit | License |
|---|---|---|---|
| `vendor/artex/` | https://github.com/BaaRai/ARTEX | `87ef47efaa8f065329393537d191a7740e34faa0` | **GNU AGPLv3** (`vendor/artex/LICENSE`) |
| `vendor/strix/` | https://github.com/usestrix/strix | `1435efc26a73d0fcf7f8f2e572c610980716d71d` | **Apache License 2.0** (`vendor/strix/LICENSE`) |

## What this means for this repo

- Neither vendored tree was modified, relicensed, or stripped of its
  license/notice files — both are copied verbatim, license included, as
  each license requires for redistribution.
- **ARTEX is AGPLv3.** That license's strongest obligation is the network
  clause (AGPLv3 §13): if a modified version of ARTEX is run as a network
  service that users interact with remotely, its complete corresponding
  source must be offered to those users. `vendor/artex/` here is
  unmodified; if anyone running this repo later *patches* the vendored
  ARTEX and deploys it as a reachable service, that clause applies to the
  patched copy. Treat this as the compliance-relevant fact, not legal
  advice -- read `vendor/artex/LICENSE` and `vendor/artex/README.md`'s own
  "License and disclaimer" section before deploying a modified build.
- **Strix is Apache-2.0** — permissive, redistribution requires only
  keeping the license and any NOTICE file, both present under
  `vendor/strix/`.
- `dual_agent/` (this repo's own orchestration code, see `README.md` and
  `docs/ARCHITECTURE.md`) talks to both only over their own public
  interfaces (ARTEX's REST API, Strix's CLI/file outputs) — it does not
  import, link against, or modify either tree's code, so it is kept as a
  separate work rather than folded into either license. It carries no
  license header of its own here; pick one before publishing this repo
  further if that matters for your use.
- Both upstream projects' own "Permitted use" / "Prohibited actions"
  sections (`vendor/artex/README.md`, `vendor/strix`'s own terms) still
  apply in full: authorized targets only, no unauthorized scanning or
  exploitation. Vendoring the source changes nothing about that.

## Re-syncing with upstream

```bash
# ARTEX
git clone https://github.com/BaaRai/ARTEX /tmp/artex-upstream
rsync -a --delete --exclude=.git /tmp/artex-upstream/ vendor/artex/
git -C /tmp/artex-upstream rev-parse HEAD   # update the table above

# Strix
git clone https://github.com/usestrix/strix /tmp/strix-upstream
rsync -a --delete --exclude=.git /tmp/strix-upstream/ vendor/strix/
git -C /tmp/strix-upstream rev-parse HEAD   # update the table above
```
