# agy 1.6.4: Phase 0 results

> The test code and raw logs were removed on 2026-12-29. The code is in the Git tag `v0.1.2`, in `spikes/cli-agy/`.

2026-12-25, Windows 11. Model `gemini-4-hydrogen-low`, 8 model runs (`model-runs.md`). Everything else was free.

| Part | Result |
|---|---|
| `agy` as an agent | **PASS** with `agy acp --process-per-session`. `agy -p --no-server` works as the fallback; one point about its permission rules is **NOT PROVEN**. |
| Which login pays | **PASS**. The app can tell before a run, for free. |
| MCP isolation | **FAIL** with agy's defaults. **PASS** with a config folder of our own and the project's plugins switched off. |

## 1. ACP compared with `-p`

Commands:

```text
agy acp --process-per-session --gemini-dir <own folder>
agy --gemini_dir <own folder> --no-server --model <id> --input-format stream-json --output-format stream-json
    [--conversation <id>] --settings '{"agentMode": ""}' -p ""        (prompt on stdin: {"event":"user","message":{"content":"..."}})
```

| | ACP | `-p` |
|---|---|---|
| Continue in a new process | `session/load`: remembered the word (run 4). Old messages are replayed first. | `--conversation`: remembered the word (run 7) |
| Streaming | `agent_message_chunk` | `step_update` with `text_delta` |
| Tool without a rule | Asks through `session/request_permission`. The only options are `allow` (once) and `deny` (once). | Refused, **but only when `agentMode` is Default**, see below |
| After a refusal | The turn ends: tool `failed`, `end_turn`, no text (run 3) | The turn ends: exit 0, `SUCCESS`, empty answer, `denied_actions` (run 6) |
| MCP servers for one session | The `mcpServers` list. It must be sent again after `session/load`. | No option. Only through `config/mcp_config.json` in an own config folder. |
| Stop during an answer | `session/cancel`: `cancelled` after 0.01 s (run 4) | No cancel found. Killing agy left nothing behind (run 7). |
| End | Closing stdin: exit 0 in 0.1 to 1.4 s, worker and MCP servers gone. Killing the front process also ends them (0.3 s). | Ends by itself |

**`-p` can run commands without a rule.** Since a recent version, sessions with no saved mode start in Auto mode, and headless runs do too.
- Run 5: `echo hello > made2.txt` had no rule and **ran**.
- Run 6: with `--settings '{"agentMode": ""}'` a command like it was refused.
- The `permission_mode` field says `request-review` in both cases, so it does not help. `agy -p "/config"` shows the real mode for free.
- ACP sessions started in mode `default` each time.

This corrects the fact in the session request that headless agy refuses every tool without a rule.

**Not proven:** a rule that allows a command for one `-p` run. `command(echo)` was listed by `/permissions`, but `echo hello > made4.txt` was still refused (run 8). Rules given with `--settings` were not saved.

## 2. Which login pays

| Set-up (fake key values) | `agy usage --json` | ACP `session/new` |
|---|---|---|
| No key | exit 0, `SUCCESS`, subscription quota | `_meta.antigravity.tier`: Google AI Pro |
| `GEMINI_API_KEY`, `GOOGLE_API_KEY` or `AGY_LLM_GATEWAY_API_KEY` set | the same | the same |
| Setting `modelProvider: "gemini"` and a key | exit 2, "usage is not available with a Gemini API key" | no tier |
| Setting `modelProvider: "gemini"`, no key | exit 1, names the missing key | error `-32000`, "Authentication required" |

- A key in the environment alone does not change who pays. Run 1 succeeded with a fake key set, so it used the sign-in. The setting is what switches.
- agy's own log says `authMethod=consumer`, but it also holds the account's e-mail address. Do not keep that log.
- Not tested: Vertex AI and Application Default Credentials.

## 3. MCP isolation

Checked with `marker_mcp.py`, which writes a line when it is really started.

| Session | Chosen server | "Global" server | Project plugin's server |
|---|---|---|---|
| One server chosen, own config folder with a "global" server (run 2) | started, tool called | **started** | **started** |
| None chosen, `--include-default-customizations=false` (run 3) | not started | **started** | **started** |
| None chosen, own empty config folder, plugin off by name (runs 4 and 6) | not started | not started | not started |

- **Servers load at the first turn**, not at `session/new`. A check that only opens a session looks clean when it is not.
- **A project folder can start its own server.** `.agents/plugins/<name>/mcp_config.json` ran at the first turn without a trust question. For MAS that is a command from an untrusted folder.
- **The owner's global list** holds one enabled HTTP server. agy's log does not show whether run 1 contacted it. Assume it does, because the stand-in "global" server started every time.
- **MCP servers inherit agy's environment.** A listed server saw `MAS_AGENT_TOKEN` and `GEMINI_API_KEY`. Setting a name to `""` in the list hides its value for a listed server.

## 4. What this means for Phase 2

1. Use ACP with `--process-per-session`. Keep `-p` as the fallback, always with `agentMode` set to Default.
2. Give agy a config folder that belongs to the app. The sign-in still works, because agy keeps it in the Windows credential store; no token file is copied or read. It leaves out the owner's global servers, settings and history.
   - `acp` documents this option as `--gemini-dir`. For `-p` the spelling is `--gemini_dir` and it is not in the help, so test it again after each agy update.
   - `--settings` has no effect on `acp`. Put settings in the folder's `antigravity-cli/settings.json`.
3. Pass the chosen MCP servers in `mcpServers`, with `MAS_AGENT_TOKEN` and keys set to `""`.
4. Before each run, look for plugins in the project's `.agents` folders, up to the repository root, and write them as `{"plugins": {"<name>": {"enabled": false}}}` in the folder's `config/config.json`. If that is not possible, do not start.
5. Before each run, call `agy usage --json` with the same folder and environment. Start only if the answer matches the chosen connection.

**Still open for Phase 2:** plugins whose folder name differs from their manifest name, plugins listed in `plugins.json`, and project hooks (`.agents/hooks.json`). None were tested.

## 5. Run it again

`uv run --no-project --with psutil==7.2.2 <script>`. Free: `probe_free.py`, `probe_login.py`, `probe_mcp.py`, `probe_turn0.py`, `probe_home.py`, `probe_offline_turn.py`, `probe_kill.py`, `probe_last.py`. `runs.py <1-8>` uses a model run each time and stops at 8. The scripts remove real keys from the environment first.

Raw logs are in `work/` (ignored by git, e-mail addresses masked). `probe_login.py`, `probe_mcp.py`, `probe_free.py` and `probe_turn0.py` use the owner's own agy folder, where every opened session leaves an empty conversation. The 19 from this test were removed by ID; the other 187 are untouched.
