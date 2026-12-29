# Which login pays, and MCP isolation (Phase 0)

> The test code and raw logs were removed on 2026-12-29. The code is in the Git tag `v0.1.2`, in `spikes/cli-login-mcp/`.

claude 2.1.355, codex 0.180.0 and opencode 1.19.6 on Windows 11, 25 December 2026. agy is tested in [agy.md](agy.md).

**Both goals can be met for all three CLIs, but not with the commands MAS uses today (commit `80c7c61`).**

| | claude | codex | opencode |
|---|---|---|---|
| MAS can know before a run which login pays | PASS | PASS, after MAS removes two variables | PASS, if MAS supplies the whole config |
| The CLI's status command alone is enough | FAIL | FAIL | FAIL |
| No server chosen means no server | PASS | PASS | PASS |
| The same with today's MAS command | FAIL | FAIL | FAIL |

`recommended.py` runs today's command and the recommended one in a project folder that tries to interfere. One MCP server is in the global config, one in the project, and MAS chose a third:

| Command | Servers started | Project hook ran | Request went to the project's address | Keys given to servers | AGENTS.md reached the model |
|---|---|---|---|---|---|
| claude, today | global, project | yes | yes | API key, MAS agent token | not seen, request went elsewhere |
| claude, recommended | chosen only | no | no | none | yes |
| codex, today | global, project (folder trusted before) | no | no | none | yes |
| codex, recommended | chosen only | no | no | none | yes |
| opencode, today | global, project | no hooks tested | no (see test 1) | both Google keys, MAS agent token | yes |
| opencode, recommended | chosen only | no hooks tested | no | none | yes |

So today, starting a claude or opencode agent in a project folder is enough to run programs that the folder brings along.

## Start commands MAS must use

```text
claude --print --verbose --input-format stream-json --output-format stream-json
       --strict-mcp-config --mcp-config <file with the chosen servers, or {"mcpServers":{}}>
       --setting-sources user --append-system-prompt-file <the project's AGENTS.md or CLAUDE.md>
       + model, effort, permission and --settings flags as today

codex  exec --json --ignore-user-config --disable apps --disable plugins
       -c windows.sandbox="elevated" --no-subagents --effort <level>
       -c mcp_servers.<name>.command="..." -c mcp_servers.<name>.args=[...]     (chosen servers only)
       + model, sandbox, approval and network flags as today, then: resume <id> -

opencode, as environment
       OPENCODE_DISABLE_PROJECT_CONFIG=true
       XDG_CONFIG_HOME=<an empty folder MAS owns>
       OPENCODE_CONFIG_CONTENT=<today's content
           + "mcp": {chosen servers}
           + "<name>_*": "allow" in both permission blocks
           + "instructions": ["<project>/AGENTS.md"]>
```

`recommended.py` gave claude its prompt as plain text. The stream input, which the login check needs, was tested with the same isolation flags in `claude_gate.py`.

## Test 1: which login pays

| CLI | Check before each run | Time |
|---|---|---|
| claude | Start the run process, send `{"type":"control_request","request_id":"mas-1","request":{"subtype":"initialize"}}`, read `account`, and only then send the prompt | 0.2 to 1.0 s |
| codex | Remove `CODEX_API_KEY` and `CODEX_ACCESS_TOKEN`, then `codex login status` | 0.1 s |
| opencode | `opencode auth list` in the environment of the run | about 1 s |

### claude

| Set for the run | `claude auth status --json` | `initialize` answer | What the run did |
|---|---|---|---|
| nothing | `claude.ai` | neither `tokenSource` nor `apiKeySource` | used the subscription, "OK" |
| `ANTHROPIC_API_KEY` | `api_key` | `apiKeySource: ANTHROPIC_API_KEY` | 401 "Invalid API key", although the login was there |
| `CLAUDE_CODE_OAUTH_TOKEN` | `oauth_token` | `tokenSource: CLAUDE_CODE_OAUTH_TOKEN` | 401 "OAuth access token is invalid" |
| `ANTHROPIC_AUTH_TOKEN` | `oauth_token` | `tokenSource: ANTHROPIC_AUTH_TOKEN` | sent it as `authorization` |
| key in the project's `.claude/settings.json` | `claude.ai`, **wrong** | `apiKeySource: ANTHROPIC_API_KEY` | used the project's key |
| `ANTHROPIC_BASE_URL`, from environment or project | `claude.ai`, silent | silent | sent the request to that address |
| no login, no key | exit 1, `loggedIn: false` | `tokenSource: none` | no model request |

- No model request leaves before the prompt is sent (`claude_gate.py`: 0 before, then the credential that `initialize` had named).
- The `init` event is not enough: `apiKeySource` is `none` for the subscription and also for a token variable.
- `--setting-sources user` stops the project's key, address, hooks and `apiKeyHelper`. `auth status` has no such flag and always reads the folder it runs in, so run it in a neutral folder.

### codex

| Set for the run | `codex login status` | What `codex exec --json` did |
|---|---|---|
| nothing | "Logged in using ChatGPT" | used the ChatGPT login |
| `OPENAI_API_KEY` | same | ignored it, went to chatgpt.com |
| `CODEX_API_KEY` | same, **wrong** | 401 "Incorrect API key provided" from `api.openai.com/v1/responses` |
| `CODEX_ACCESS_TOKEN` (fake) | exit 1, "failed to decode agent identity JWT" | "Not logged in", although the login was there |

- The app-server behaves differently: its turns ignore `CODEX_API_KEY`, so its `account/read` (`chatgpt`, needs the network) is true there and only there.
- A project's `.codex/config.toml` could not change the model address, trusted or not.

### opencode

| Key available | `opencode auth list` | Key the run used |
|---|---|---|
| none | "0 credentials" | none, clear `ProviderAuthError` |
| `GEMINI_API_KEY` and `GOOGLE_GENERATIVE_AI_API_KEY` | both names | the second |
| stored and environment | both | stored |
| `OPENCODE_AUTH_CONTENT` and stored | "1 credentials" | the one in the variable |
| inside a config, and stored or environment | **config key not shown** | the one in the config |

- MAS itself copies `GEMINI_API_KEY` to the second name (`opencode.py:59`), so the list shows both.
- A project's `opencode.json` can send the provider's requests to another address. `OPENCODE_DISABLE_PROJECT_CONFIG` stops that.

## Test 2: MCP isolation

The marker server (`marker_server.py`) writes a line when it is started, so the proof does not depend on what a CLI reports.

| CLI | Nothing chosen | Marker chosen | What today's command lets in |
|---|---|---|---|
| claude | 0 servers, also with network and 11 plugins | only `chosen`; the model called it, "pong" | 7 servers with 48 tools (user, plugin, 2 claude.ai connectors), and the project's `.mcp.json` without any approval |
| codex | 0; the model listed its `mcp__` tools as "NONE" | only `chosen`; `mcp_tool_call` completed, "pong" | configured servers, 14 groups of ChatGPT account apps (mail, GitHub, automations), and the project's server if the folder was trusted before |
| opencode | 0 | only `chosen_marker_ping` | global and project servers are started; their tools stay hidden by MAS's `"*": "deny"` |

- claude: `--setting-sources ""` without the strict flags still lets the 2 claude.ai connectors in.
- codex: `--ignore-user-config` alone keeps the 14 app groups, so `--disable apps` is needed. `-c mcp_servers={}` removes nothing. No second `CODEX_HOME` is needed.
- codex app-server has no such flag. Read the names with `config/read`, then pass `mcp_servers.<name>.enabled=false` for each, `features.apps=false` and `features.plugins=false` in `thread/start`: 0 tools. With the marker added: only its tool.
- Continued session, first turn with the marker and second turn without: not started again (claude and codex).
- claude and opencode servers inherit the run's whole environment, including `MAS_AGENT_TOKEN`. An empty value in the server's own `env` / `environment` stops that. codex passes no keys.
- One secret for one server, by name and never on the command line, works in all three (`mcp_one_secret.py`): `"env": {"X": "${NAME}"}` for claude, `env_vars=["X"]` for codex, `"environment": {"X": "{env:NAME}"}` for opencode.

## Side effects of these flags

- **codex becomes read-only without a warning.** With `--ignore-user-config`, `--sandbox workspace-write` turns into read-only on Windows unless `windows.sandbox` is passed again (`codex_sandbox.py`). Pass the user's own value, which `config/read` shows.
- **Project notes disappear** for claude (`--setting-sources user`) and opencode. The commands above give them back. codex still reads AGENTS.md.
- MAS's own `--settings` file, approval and network settings still work with the flags (`side_effects_more.py`).
- The user's Claude hooks still run in every agent run. `--setting-sources ""` removes them, together with the user's plugins and skills.
- Not part of these tests, but seen: `features.multi_agent=false` no longer takes codex's subagent tools away. `--no-subagents` does.

## For Phase 2 (connections)

1. Give each run only the variable of its chosen connection. Today `clean_environment` passes six keys to every CLI.
2. Use the checks of test 1 and stop the run if the answer is not the chosen connection.
3. codex with a key: set `CODEX_API_KEY` for that run only. The status command will not show it, so MAS must show its own choice. Do this with `exec`, not with the app-server.
4. opencode with a key: pass it in `OPENCODE_AUTH_CONTENT` and remove the Google variables.
5. Use the flags above for every run, not only when servers are chosen: they also protect the login.

## For Phase 3 (MCP)

1. Write the chosen servers per run as shown above, and send secrets by name.
2. Blank every key and `MAS_AGENT_TOKEN` in each claude and opencode server entry.
3. After the start, compare the running servers with the chosen ones: claude `mcp_status` control request, codex app-server `mcpServerStatus/list`. `codex exec --json` does not list its servers.
4. Keep `recommended.py` as a test to run after each CLI update. It is free, takes about 20 seconds and exits with 0 only if all three commands behave as described here.

## Limits

- No real API key was used. The proof is the service's own 401 for a fake key, or the header name that reached a local stub.
- `ANTHROPIC_AUTH_TOKEN` was checked by status and header only, Bedrock by status only.
- Not tested: settings managed by a company, a codex login made with an API key or kept in the system keyring (its setting is ignored too with `--ignore-user-config`), opencode subscription logins, continuing an opencode session.
- The owner has no global opencode servers, so those cases used a throwaway config.
- codex marks `-c` as deprecated, but `exec` has no other way to add a server for one run.
- `XDG_CONFIG_HOME` also reaches programs the opencode agent starts, such as git and gh. Not tested.
- The refusing proxy sees only programs that follow proxy settings.

## Run it again

`uv run --no-project <script>` in this folder. Only `vendor_runs.py` sends a prompt to a real service; its 7 runs (4 claude, 3 codex, 0 opencode) are in `model-runs.md`. In all other scripts the model is a local stub, or the refusing proxy from `D:\tools\net-deny-proxy` stops the request. Logs are in `work/logs`, which git ignores.

| Test | Scripts |
|---|---|
| Recommended commands, all together | `recommended.py` |
| Which login pays | `login_claude.py`, `login_claude_strict.py`, `claude_gate.py`, `login_codex.py`, `login_codex_more.py`, `opencode_probe.py` |
| MCP isolation | `mcp_claude.py`, `mcp_claude_network.py`, `mcp_codex.py`, `mcp_codex_more.py`, `opencode_probe.py`, `mcp_one_secret.py` |
| Side effects | `side_effects.py`, `side_effects_more.py`, `codex_sandbox.py` |
