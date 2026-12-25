# Phase 0 results

Tested on 2026-12-25 on the owner's PC (Windows 11 Pro). The tests are the six in [PLAN.md](../PLAN.md), section 5. Test code and raw results are in [spikes/](../spikes/).

| Test | Result | In short |
|---|---|---|
| Window + engine | **PASS** | No engine process stays behind after a quit, a crash of either side, or both. Your terminals survive. |
| Address and session | **PASS** | Settings survive restarts, live updates work, and another local program cannot use the protected actions. |
| Packaging | **PASS on this PC, NOT PROVEN on a clean Windows** | Windows Sandbox is off, so an emptied environment was used instead of a clean Windows. |
| `agy` | **PASS** | `agy acp --process-per-session` can do everything MAS needs. |
| Which login pays | **PASS** with a check before each run; **FAIL** with what MAS does today | The app can tell for all four CLIs, for free. Their status commands alone are not enough. |
| MCP isolation | **PASS** with new start options; **FAIL** with what MAS does today | With the options in section 6, an agent gets only the servers you chose. Today it also gets your global ones and those of the project folder. |

The two tests that decide whether Phase 1 may start, *window + engine* and *address and session*, both pass.

## Decisions

| Question | Decision |
|---|---|
| How to drive `agy` | Through ACP, one worker per session. `agy -p --no-server` is the fallback, always with `agentMode` set to Default. |
| Window address | One remembered port. No custom protocol. If another program holds the port, the app takes a new one and says so. |
| MCP servers for each CLI | Claude, Codex and opencode: start options for each run. `agy`: the ACP server list, plus a config folder that belongs to the app. Your global settings are never edited. See [section 6](#6-mcp-isolation-pass-with-new-start-options). |
| Check which login pays | A different check for each CLI, just before the run. If the answer is not the chosen connection, the run does not start. See [section 5](#5-which-login-pays-pass-with-a-check-before-each-run). |

## 1. Window + engine: PASS

`node window-engine.mjs` in [spikes/shell/](../spikes/shell/), with a real Electron window, a patched copy of the engine, a stand-in agent process and a stand-in terminal.

| Case | What was seen |
|---|---|
| Start and quit | 1.5 s from Quit to an ended app; nothing left |
| Window process killed | The engine noticed the closed pipe and ended within 0.1 s; the next start worked with the same data |
| Engine killed | The window noticed within 0.1 s; the agent process was gone; the new engine used the same port |
| Engine's launcher killed | Its Python and the agent ended within 0.1 s |
| Engine hangs at quit | Ended by the window after 12 s |
| Both killed at once | Nothing left after 0.1 s |
| Second start of the app | Ends at once; still one engine |

The terminal survived every quit and crash. How it works: the engine reads a private pipe from the window. When that pipe closes, for whatever reason, the engine cancels its runs and ends.

## 2. Address and session: PASS

`node address-session.mjs` in [spikes/shell/](../spikes/shell/).

- **Settings:** the theme and the layout were still there after a restart on the same port.
- **Live updates:** a change made elsewhere reached the page after 13 ms.
- **Another local program:** 18 of its 19 requests were refused, including ones with a guessed secret, a copied cookie name and made-up browser headers. Only the public health check answered. The secret is not in the command line, the environment or `instance.json`.
- **Another website, or MAS opened in a normal browser:** no session, no reading, no writing.
- **Finding:** Electron gives a worker of the page the same rights as the page itself. The app therefore allows only workers that are its own files.

## 3. Packaging: PASS here, NOT PROVEN on a clean Windows

[Details](../spikes/packaging/RESULTS.md). A folder with its own Python, MAS and `uv` started offline in 1.1 s, without Python, Node or `uv` on PATH. `mas call` from an agent and thread replies worked. All 17 checks passed in four set-ups, also in folders with spaces and non-English letters.

- Size: 124 MiB on disk, 28 MiB compressed. Half of that is `uv.exe`, which can be left out later.
- Not proven: a PC that never had Python or the Visual C++ runtimes, and what Windows SmartScreen says about unsigned programs.
- It found two faults that also exist in today's MAS. Your replies need `uv` on PATH, and one failed start of `uv` blocks a thread log for good. Both are fixed in Phase 1.

## 4. `agy`: PASS

[Details](../spikes/cli-agy/RESULTS.md).

| | ACP | `-p --no-server` |
|---|---|---|
| Continue a conversation in a new process | yes | yes |
| Permissions | Asks the app for each action | Refuses, but only in Default mode |
| MCP servers for one session | A list for each session | Only through a config folder |
| Stop in the middle of an answer | A clean cancel after 0.01 s | Only by ending the process |

**A fact in the session request has changed.** `agy -p` no longer refuses every tool without a rule. It now starts in Auto mode and ran a command without asking. With `--settings '{"agentMode": ""}'` it refuses again.

One point is **NOT PROVEN**: a rule that allows a command for a single `-p` run. It is not needed with ACP.

## 5. Which login pays: PASS with a check before each run

Details: [Claude, Codex, opencode](../spikes/cli-login-mcp/RESULTS.md), [agy](../spikes/cli-agy/RESULTS.md). Only fake key values were used.

| CLI | Check that tells the truth | What goes wrong without it |
|---|---|---|
| claude | Start the run, ask it which account it uses (`initialize`), and only then send the prompt | A key in the environment or in the project folder's settings replaces your subscription. `claude auth status` does not see the project's key. |
| codex | Remove `CODEX_API_KEY` and `CODEX_ACCESS_TOKEN`, then `codex login status` | With `CODEX_API_KEY` set, it says "Logged in using ChatGPT" but uses the key. |
| opencode | `opencode auth list` in the run's own environment | A key inside a config file is used but not listed. |
| agy | `agy usage --json` with the run's own config folder | A key alone changes nothing. The setting `modelProvider` does. |

Not proven: runs with a real API key, a Codex login kept in the system keyring or made with an API key, subscription logins in opencode, and Google cloud logins in agy.

## 6. MCP isolation: PASS with new start options

`uv run --no-project recommended.py` in [spikes/cli-login-mcp/](../spikes/cli-login-mcp/) is free and takes about 20 seconds. It starts each CLI in a project folder that tries to interfere, with one global server, one project server and one chosen server:

| CLI | Servers started with today's commands | With the new options |
|---|---|---|
| claude | global and project | only the chosen one |
| codex | global, and project if you trusted the folder before | only the chosen one |
| opencode | global and project | only the chosen one |
| agy (its defaults; MAS does not run it yet) | global and project | none when none was chosen |

**The most important finding:** with today's commands, starting a Claude or opencode agent in a folder is enough to run programs that the folder brings along. For Claude, the folder can also redirect the requests to another address. `agy` with its defaults has the same problem. The new options stop this. They move from Phase 3 to the start of Phase 2. **Until then, set up agents only in folders you trust.** Opening, reading and editing a folder in the Workspace starts nothing.

Side effects that Phase 2 must handle: Codex silently turns read-only unless one Windows setting is passed again, and the project's own notes (`AGENTS.md`) must be handed to Claude and opencode explicitly.

## Model runs

| CLI | Runs used | Limit |
|---|---|---|
| claude | 4 | 10 |
| codex | 3 | 10 |
| agy | 8 | 10 |

All on your subscriptions, with the cheapest model at low effort. No run was billed to an API key.
