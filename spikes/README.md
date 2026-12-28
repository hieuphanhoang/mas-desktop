# Phase 0 spikes

Throwaway code that proves the risky parts of [PLAN.md](../PLAN.md) section 5. The results are in [docs/phase-0-results.md](../docs/phase-0-results.md). The app does not use anything in this folder.

| Folder | Test | Run |
|---|---|---|
| [shell/](shell/) | Window + engine | `bash setup.sh <mas checkout>`, then `node window-engine.mjs` |
| [shell/](shell/) | Address and session | `bash setup.sh <mas checkout>`, then `node address-session.mjs` |
| [packaging/](packaging/) | Packaging | see its `RESULTS.md` |
| [cli-agy/](cli-agy/) | `agy` (ACP and `-p`), its login and MCP isolation | see its `RESULTS.md` |
| [cli-login-mcp/](cli-login-mcp/) | Which login pays, MCP isolation (Claude, Codex, opencode) | see its `RESULTS.md` |

`npm install` and `node node_modules/electron/install.js` in the repository root come first. Engine copies, bundles and work folders are git-ignored.

This is a record, not part of the app. `shell/setup.sh` and `packaging/build_bundle.py` worked on the separate MAS repository of that time (commit `80c7c61`), which is not in this repository.
