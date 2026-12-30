# PLAN: MAS Desktop

A Windows desktop app built on MAS, whose engine and pages are part of this repository ([engine/](engine/README.md)): open folders, read and edit code and Markdown, chat with AI models, and run a team of agents, using your CLI subscriptions or API keys, with MCP servers.

| | |
|---|---|
| Status | Approved by the Owner, 2026-12-25. Phase 0 ([results](docs/phase-0-results.md)) and Phase 1 are done, 2026-12-25. Phase 1 is proven in the running app ([tests](tests/workspace.test.mjs), [with a real agent](tests/live-agent.mjs)) and merged into `main` of `mas/` on 2026-12-27. Phases 2 and 3 are done, 2026-12-27: chat and connections ([test](tests/live-chat.mjs)) and MCP servers ([test](tests/live-servers.mjs)) are proven with your subscriptions in the running app. Phase 4 is done, 2026-12-28: install, use, upgrade and uninstall pass on a clean Windows, in Windows Sandbox ([test](tests/sandbox.mjs)). Version 0.2.0 with [seven features for daily work](#version-020---seven-features-for-daily-work) is done, 2026-12-29: each one passes its check in the running app ([test](tests/features.test.mjs)), and an installed 0.1.2 was upgraded with its data in Windows Sandbox. It was published on 2026-12-30. Version 0.2.1 fixes the five findings of its review, 2026-12-30. |
| Agreed by | Claude Opus 5.6, Codex GPT-6.3 Astra, agy Gemini 4 Carbon (see [section 9](#9-how-the-three-reviewers-agreed)) |
| Who builds it | Claude only for now. Codex and agy join as builders later, when the Owner says so |
| Next step | The Owner decides whether version 0.2.1 is published. A chat with a real Google API key works ([test](tests/live-chat.mjs)); keys of Anthropic and OpenAI are untested, because they cost money. Phase 5 only when the Owner decides it |

Where this plan or its results name `mas/`, that code is now in `engine/` (since 2026-12-28).

## 1. What you asked for, and where it lands

| Requirement | Phase |
|---|---|
| A desktop app, like Hermes, Proxyma or Ollama | 1 (window), 4 (installer) |
| Import folders and show the file list | 1 |
| Read `.c`, `.h`, `.md` and other text files | 1 |
| Markdown preview | 1 |
| Edit and save files | 1 |
| Use the Claude / Codex / agy subscriptions through their CLIs | 2 |
| Connect API keys (Claude, ChatGPT, Google Gemini, others) | 2 |
| Connect MCP servers | 3 |
| More requirements later | Added as new phases; see [section 8](#8-later-not-planned-yet) |

**Your decisions (2026-12-25)**

| Question | Answer |
|---|---|
| Who uses it? | You first, public later |
| Markdown review | Preview only |
| Files | View and edit |
| MCP | Agents first; API-key chat gets it later |

## 2. The shape of the app

```text
+-------------------- MAS Desktop (Electron window, tray icon) --------------------+
| Workspace (new) | Agents | Threads | Inbox | Projects | Connections, MCP (new)   |
+----------------------------------------------------------------------------------+
                                         |  this computer only (127.0.0.1)
+----------------------------------------v-----------------------------------------+
| MAS engine (existing Python service + SQLite)                                    |
| projects, queues, threads | files (new) | connections + keys (new) | MCP (new)   |
+----------------------------------------------------------------------------------+
        |                              |                            |
  claude / codex / agy / opencode   vendor APIs with a key     MCP servers
  (your own sign-in)                (plain chat)               (started for an agent)
```

The engine stays as it is and gains new parts. The desktop part is a thin window around it, so the browser version of MAS keeps working and gets the same new pages.

**Workspace page:** folder tree on the left, file tabs in the middle, chat on the right (can be hidden).

## 3. Main decisions

| # | Decision | Why |
|---|---|---|
| 1 | **Electron** for the desktop window, not Tauri | Same language as the MAS UI, no Rust to install, same browser engine on every PC, and Hermes already does it this way over a Python service. The cost is a larger installer and more memory. |
| 2 | **One repository.** `engine/` holds the engine, the API contract and all pages; the rest holds the window, tray, installer and app documents. The app needs no other MAS folder. (Until 2026-12-28 the engine was in the separate `mas/` repository.) | One clone is enough to build, run, test and package the app. An installer is made from one commit. |
| 3 | **An opened folder is a MAS project with no agents.** Opening writes nothing into it; only your own saves or a team setup do. A folder MAS already knows opens as it is, with its team unchanged. | MAS already accepts this, so no second folder system is needed. |
| 4 | **Every chat and agent uses one named connection**, for example "Claude subscription" or "OpenAI key - work". | You always see what pays for a run. Changing the connection of an existing session needs your confirmation. |
| 5 | **Keys live in Windows Credential Manager.** The database stores only a name and the last 4 characters. | Keys never appear in project files, logs, command lines or API answers. If the store is unavailable, saving fails; there is no plain-text fallback. |
| 6 | **Subscriptions only through the official, unmodified CLIs.** Sign-in opens the vendor's own flow. The app never reads their token files. | This is what the vendors' terms allow (see [section 6](#6-vendor-rules)). |
| 7 | **`agy` becomes a new agent type.** The reserved `gemini` name stays, so old records remain valid. | `agy` is not supported in MAS today. |
| 8 | **MCP servers are listed once in the app** and switched on per agent. The global settings of Claude, Codex and agy are never edited. | An agent gets exactly the servers you chose, and none if you chose none. |

## 4. Problems in today's MAS that this work must fix

| Problem | Effect | Fixed in |
|---|---|---|
| API keys set on the computer are passed to every agent (`adapters.py`, `clean_environment`), also to the terminals you open | An agent meant for your subscription may be billed to an API key | 2 |
| Agent runs load your global MCP servers | Agents can use tools you did not choose for them | 2 |
| A project folder can bring its own MCP servers and, for Claude, hooks and another model address | Starting an agent in a folder is enough to run programs from that folder | 2 |
| Any program on this computer can open a MAS session without login | Unsafe once the app holds keys, saves files and starts MCP servers | 1 |
| The project list always reports 0 active runs | The app cannot warn before closing | 1 |
| Stopping the engine during a run leaves the agent "unknown" with a paused queue | Quitting the app would break running work | 1 |
| The engine needs `uv` at run time, not only at install time | Your replies failed without it, and one failed start blocked a thread log | 1 |
| Agents need a Python or `uv` of their own to reply in a thread | On a PC without them, an agent's reply fails | 4 |

## 5. Phases

Each phase ends with something you can use, and a check that proves it.

### Phase 0 - Prove the risky parts (throwaway code)

| Test | Passes when |
|---|---|
| Window + engine | Start, quit, crash of either side and restart leave no engine process behind; terminals you opened survive |
| Packaging | On a clean Windows without Python, Node or `uv`, a bundled engine starts offline and `mas call` and a thread reply work |
| Address and session | The window keeps its settings between starts; live updates work; another local program cannot use the protected actions |
| `agy` | Compare `agy acp` (one worker per session) with `agy -p --no-server`: continuing a conversation, permissions, MCP per session, clean stop |
| Which login pays | For each CLI, with and without a key present, the app can tell which one a run will use |
| MCP isolation | For each CLI, an agent with no servers chosen really gets none |

These tests need a few short model runs on your subscriptions. You approve those, and the new packages, before they start.

### Phase 1 - Desktop window and Workspace

- **Window:** one instance, tray icon, native folder picker. Closing hides the window while agents run, since version 0.2.0 also while a scheduled request is enabled. Quit lists running work, asks, then stops it cleanly.
- **First start:** choose *use the existing MAS data*, *move it*, or *start fresh*. This happens before the engine starts, because an engine that has already started blocks the move.
- **Folders:** open or import several folders; tree loaded one level at a time; build output and `node_modules` hidden by default; find a file by name (Ctrl+P).
- **Viewer:** C/C++ highlighting, line numbers, search in file, tabs. Files up to 5 MiB; larger or binary files show a notice.
- **Text encoding:** detected and shown (UTF-8, UTF-16, older Windows and Asian code pages), with a manual choice when unsure.
- **Markdown:** Preview, Source, or side by side. Tables, task lists, code blocks and images from the folder. Embedded HTML and images from the internet are blocked.
- **Edit and save** (Ctrl+S, no autosave):
  - A save goes through only if the file on disk is still the one you opened. Otherwise nothing is lost: the app shows both versions and you choose.
  - Encoding, BOM, line endings and file permissions are kept. Text that does not fit the file's encoding is refused, not changed silently.
  - A warning appears when an agent that is running (or in an unknown state), or a terminal you opened, could change that file.
  - An agent can still change a file after you saved it. The open tab then tells you.
  - `.git`, `.handoff`, `.agents/mas`, agent prompt files, the project's protected paths and files marked read-only in Windows cannot be edited here.
- **Not included:** creating, renaming and deleting files.

*Done when:* you can open a real C project, read it, edit a file, and your save never overwrites a change an agent made in the meantime.

### Phase 2 - Connections and chat

- **Connections page:** finds `claude`, `codex`, `agy` and `opencode`, and shows version and sign-in state, with a button that opens the vendor's sign-in.
- **API keys:** Anthropic, OpenAI, Google Gemini, and any OpenAI-compatible address (Ollama, LM Studio, OpenRouter). Add, test, replace, delete. The test says whether it costs anything.
- **Clean separation:** each run receives only the key of its own connection; subscription runs receive none. Before each run the app checks which login the CLI will really use, and refuses to start if that is unclear or not the one you chose.
- **Closed runs:** every agent starts with the options proven in Phase 0, so your global MCP servers and the project folder's own servers, hooks and addresses stay out.
- **`agy` agents** in teams, next to Claude, Codex and opencode.
- **Chat in the Workspace** through an API key or a subscription CLI. It can read the opened folder but not change it, and writes nothing into it.
- **Add to chat:** attach a file or selected lines. The app shows exactly what will be sent.
- **Agents with an API key:** only for combinations that have been tested. No automatic switch to another model or connection.

*Done when:* the same question about a `.c` file works through all three subscriptions and one API key, and the app shows which connection each answer used.

### Phase 3 - MCP

- **Server list:** local (command) and remote (HTTP) servers; secrets go to Credential Manager.
- **Import** from existing Claude and Codex settings, read-only.
- **Approval:** a server starts only after you approve its exact command or address. A change asks again.
- **Test button** showing the server's tools.
- **Per agent:** choose servers and allowed tools. A tool that is not allowed is refused, not asked about.

*Done when:* Claude, Codex and agy agents each use one chosen server, and an agent without it cannot.

### Phase 4 - Installer for daily use

- Windows installer with its own Python and MAS inside. Until then the app starts from a shortcut to the checkout.
- A `mas` command for the agents' own replies, so they need no Python or `uv` on the PC. Agents get a folder on their PATH that holds only `mas.exe`, so your own `uv` stays visible to them. The installer builds that `mas.exe` itself, because the usual one stops working after a move.
- Finds your CLIs when started from the Start menu; uninstall keeps your data; database backup before every upgrade.

*Done when:* install, upgrade and uninstall pass on a clean Windows. (Passed on 2026-12-28 in Windows Sandbox, Windows 11 build 26100.)

### Version 0.2.0 - Seven features for daily work

You set up a team once, give it recurring work, and read the results in the Inbox and in Threads. All seven are released together. They were built in this order, because the later ones use the earlier ones:

| Feature | What it adds | Its check |
|---|---|---|
| Needs attention, and a lead | The Inbox lists work that stopped in any project. Each project has a lead, who gets your requests | With the reviewer first in the team, a request waits once for the busy lead. A missing reply is one entry with a link to its run |
| Task summaries | A thread shows its request, latest reply, linked changes, tests, review and your decision together | A bare "done" leaves tests, review and your decision open |
| Team templates | A team is saved without its project and used for other folders | A test folder that the new project does not have is named before the launch, and nothing leads back to the old folder |
| Project notes | Decisions, constraints and testing instructions that every run in a project gets | A pinned decision is still there after a restart, and a second project with the same team does not have it |
| Usage | Runs, chat turns, reported tokens and charges by project, connection and model | A chat with tokens and a run without are both counted. The total is marked as partial, the charge as unavailable |
| Recommendation | **Recommend** beside the choice of a model, by rules on this computer | A review without a fitting connection is explained, and nothing is started or sent |
| Scheduled requests | MAS sends a request to the lead every day or every week, while it runs | A planned time gives one request, also after a restart. A time without MAS is only told |

*Done when:* every check passes as a test in the running app, with simulated agents, and an installed 0.1.2 can be upgraded with its data. (Passed on 2026-12-29, the upgrade in Windows Sandbox, Windows 11 build 26100.)

### Phase 5 - Public release (only when you decide)

- Code signing, automatic updates, licence notices, privacy text, a fresh check of vendor terms, and macOS/Linux if wanted.
- Published through a filtered copy, as MAS is today, without `.handoff/`.

## 6. Vendor rules

Checked on 2026-12-25. Read them again before a public release.

| Vendor | Allowed | Not allowed |
|---|---|---|
| Anthropic | A user signs in to the unmodified Claude Code with their own subscription | Offering Claude.ai login in your app, handling its tokens, or sending users' requests through plan credentials |
| Google | Running unmodified `agy` headless, through ACP, or from another tool | Using its login token outside `agy`; using `agy` as a raw model proxy; sharing an account |
| OpenAI | Codex documents its app-server for building Codex into other products | Not checked in detail; to do before Phase 5 |

Anthropic's page does not say whether a *published* desktop app that starts the user's own Claude Code is fine. For you alone the risk is low. For a public release, API keys are the safe route for Claude until this is clear.

Sources: [Anthropic legal](https://code.claude.com/docs/en/legal-and-compliance), [Agent SDK](https://code.claude.com/docs/en/agent-sdk/overview), [Antigravity terms](https://antigravity.google/terms), [Antigravity FAQ](https://antigravity.google/docs/faq), [Codex app-server](https://developers.openai.com/codex/app-server).

## 7. Technical rules for the builders

**Shell security**
- `contextIsolation` and `sandbox` on; `nodeIntegration` and `webviewTag` off; new windows denied; navigation locked to the engine's address; all web permissions denied.
- The preload bridge offers only: pick folders, open an `https` link in the browser, engine status, quit.
- Content-Security-Policy on every page: scripts from the app only. Images from imported folders are served with `CSP: sandbox` and `nosniff`.
- Folder contents, Markdown, project settings and MCP definitions are untrusted input.

**Window to engine**
- The window loads the engine's loopback address on a port that is chosen once and remembered, so saved UI settings survive. If another program holds that port, the app chooses a new one, says so, and the saved view settings start fresh.
- The shell gives its engine a random secret at start, over a private pipe. Its main process adds the secret only to requests that come from the app's main frame and go to the engine. Page JavaScript never sees it. A worker of the main frame counts as the main frame, so workers may only come from the app's own files (CSP).
- With the shell, `GET /api/v1/session`, shutdown and every other `/api/` route except `/health` and the agents' own Bearer calls need an Owner session opened with that secret. This covers existing routes too (project changes, agent runs, terminals). `mas web` in a browser gets a one-time token in its start address instead. Sessions live in the engine's memory and end with it.
- Never attach to an engine the shell did not start. If one already holds the data folder, offer to stop it (after its runs finish) or to use it in the browser.
- Shutdown order: pause the queue, finish or cancel runs, close streams, close SQLite. An engine the app did not start is stopped only when the Owner chooses that.

**Files API** (`mas/`, Owner only, never with an agent credential)
- List one directory level. Read files up to 5 MiB (today 512 KiB) with their encoding and a digest of the raw bytes. The save route needs a larger body limit (12 MiB) than today's 4 MiB.
- Save existing regular files only. During a save no other program can write or replace the file: the engine locks it, checks the protected paths again, compares it byte by byte with the version you opened, renames it away, and gives the new text its name only if the name is still free. If anything differs, nothing is written and the answer is `409` with the version on disk.
- Windows `ReplaceFileW` is used only between private copies beside the file, to carry permissions, attributes and streams over. A save is noted in the MAS database first, so the next start repairs one that a crash cut off.
- Files with a second name (hard links) are read-only, because the other name would keep the old text.
- Text that cannot be encoded returns `422`. Detect UTF-16 and code pages before the binary check, because today's check treats them as binary.
- Keep the existing path, link and special-file checks. Truncated, binary, LFS and uncertain-encoding files cannot be saved.
- Network drives and linked folders stay refused, as in MAS today.

**Runs**
- Separate environments for agent runs, probes, team suggestions, terminals and MCP servers. Besides the API keys, remove `CLAUDE_CODE_OAUTH_TOKEN`, `GOOGLE_GENERATIVE_AI_API_KEY` and custom endpoints unless the connection needs them. `MAS_AGENT_TOKEN` never reaches an MCP server.
- A connection is recorded in the MAS database, not in the project's shareable JSON.
- Start options for every run, also when no server is chosen, because they protect the login too: [start commands](docs/phase-0/logins-and-mcp.md#start-commands-mas-must-use). In short: Claude `--strict-mcp-config --mcp-config --setting-sources user`; Codex `--ignore-user-config --disable apps --disable plugins` with `windows.sandbox` passed again; opencode its config content with the project's config switched off; agy the ACP `session/new` list. MAS tests each installed version of `claude`, `codex` and `opencode` itself, without a model, in a folder full of traps (`mas check-clis`); a version that fails is not started.
- The project's `AGENTS.md` is handed to Claude and opencode explicitly, because these options also switch off their own reading of it.
- Login check just before each run: Claude's `initialize` answer before the prompt is sent; `codex login status` after removing `CODEX_API_KEY` and `CODEX_ACCESS_TOKEN`; `opencode auth list` in the run's environment; `agy usage --json` with the run's config folder. The CLIs' status commands are not enough on their own.
- Codex runs use `--no-subagents` at the start of a session. The session keeps it, and Codex 0.180 ends with an error when it is repeated. The setting `features.multi_agent=false` that MAS passes today no longer removes the subagent tools.
- `agy`: ACP with `--process-per-session`. The fallback is `agy -p --no-server`, always with `agentMode` set to Default, because agy now starts in Auto mode and then runs commands without a rule. Extend the process inspector and session checks together with it.
- `agy` gets a config folder that belongs to the app, and the plugins of the project's `.agents` folders are switched off by name before each run. Without both, it starts MCP servers nobody chose. If that is not possible, the run does not start.

**Tests**
- Extend the fake-provider tests: broken streams, wrong session, cancel, duplicate request, leaked secret.
- File saves: changed on disk, changed during the save, each encoding, line endings, link swap, crash during a write.
- Paid live checks stay separate and need the Owner's approval.

**Working method**
- For now Claude does all the work, in `mas/backend/` too, although the `mas/` roster gives that folder to Codex (Owner's decision, 2026-12-25). Codex and agy do not write, review or test this project's code.
- Codex and agy are still started as test subjects: to prove that the app can run them as agents.
- Claude reviews each change in a separate pass before it is committed. Changes in `engine/` are described in the commits; the agent log of `mas/` did not move here.
- The Owner allowed merges into `master` of this repository (2026-12-25) and into `main` of `mas/` (2026-12-27), so finished and tested phases are merged without asking until Phase 4 is done. Global installs, changes to the CLIs' own settings, runs billed to an API key and every push still need the Owner's approval. Phase 5 starts only when the Owner decides it.

## 8. Later, not planned yet

- MCP tools in API-key chat, with an approval prompt per call
- Live "allow this action?" prompts for agents inside the app
- Comments on Markdown lines, handed to an agent
- Creating, renaming and deleting files; search inside files; Git commit from the app
- Network drives and linked folders, read-only

## 9. How the three reviewers agreed

Claude wrote the first draft. Codex and agy checked it against the code without changing any file. Both accepted the engine reuse, Electron, the credential store and CLI-only subscriptions. In a second round both signed off on this plan with changes to saving, the start secret and the login check; those changes are included.

| Point | Views | Settled as |
|---|---|---|
| How to drive `agy` | Claude: simple headless first. Codex: test ACP early. agy: ACP from the start | ACP preferred, confirmed in Phase 0 |
| `gemini` name | Claude: replace it. Codex and agy: keep it and add `agy` | Keep and add |
| When to do packaging | Codex: early. agy: last | Proven in Phase 0, built in Phase 4 |
| Order of file viewing | Claude: after the packaged window. agy: after a slimmer window. Codex: together with it | Together, Phase 1 |
| File editing | Codex and agy: view only first | View and edit in Phase 1 (Owner's choice) |
| Chat through subscriptions | Claude: API keys only at first. agy: both | Both, read-only, Phase 2 |
| Live approval prompts | Codex: with MCP. agy: later | Later; until then anything not allowed is refused automatically |
| Window address | Claude: a new port each start. agy: custom protocol, because a changing port loses saved UI settings | One remembered port, with agy's way as the fallback |
| Engine already running | Codex: use it after separate approval. agy: never attach | Never attach; offer to stop it or use the browser |

## 10. Plan changes

| Date | What changed | Why | Evidence |
|---|---|---|---|
| 2026-12-25 | Finished features are merged into `master` of `multi-agents-app/` without asking | The Owner's message at the start of the session. Merging into `main` of `mas/` and pushing still need approval | Section 7, Working method |
| 2026-12-25 | A busy port is replaced by a new one; the custom protocol is dropped | The remembered port passed every address test. Losing the view settings in the rare busy case is simpler than a second way to load the app | [Phase 0 results](docs/phase-0-results.md), address and session |
| 2026-12-25 | Workers may only come from the app's own files | Electron gives a worker of the main frame the same rights as the page, so it could open a session too | [Phase 0 results](docs/phase-0-results.md), address and session |
| 2026-12-25 | Moved from Phase 4 to Phase 1: your replies in a thread run in the engine's own Python, not through `uv` | The packaging test failed without `uv`, and one failed start blocked the log for good. The same problem already exists today when MAS starts without `uv` on PATH | [Packaging](docs/phase-0/packaging.md) |
| 2026-12-25 | New in Phase 4: a `mas` command for agents' replies, a PATH folder with only `mas.exe`, a `mas.exe` built by the installer. With these, the installer no longer needs `uv` | An agent's reply failed on a PC without Python; the bundle's `uv` hid the user's own; launchers break when the folder moves | [Packaging](docs/phase-0/packaging.md) |
| 2026-12-25 | `agy` needs its own config folder, project plugins switched off, and Default mode for `-p` | With its defaults it started MCP servers nobody chose, and ran a command without a rule | [agy](docs/phase-0/agy.md) |
| 2026-12-25 | Moved from Phase 3 to the start of Phase 2: agents start without your global MCP servers and without anything the project folder brings along. Choosing servers per agent stays in Phase 3 | The same start options protect the login, and today a project folder can run its own programs when an agent starts in it | [Logins and MCP](docs/phase-0/logins-and-mcp.md) |
| 2026-12-25 | The login check is different for each CLI and runs just before the prompt | The status commands of Claude, Codex and opencode can name the wrong login | [Logins and MCP](docs/phase-0/logins-and-mcp.md) |
| 2026-12-25 | A save locks and compares the file itself instead of relying on `ReplaceFileW`. Files with a second name (hard links) are read-only | `ReplaceFileW` overwrites a file that appears between its two internal renames: against a program that saved at the same moment it lost 132 of 1,100 versions. The new way lost none in the same race | `backend/tests/test_safe_save.py` in `mas/` |
| 2026-12-25 | The encoding guess for old code pages checks first whether a text reads like everyday Korean, Chinese or Japanese | Without this, a short comment was often read in the wrong code page. A guess is still only a guess: you confirm it before you can edit | `backend/tests/test_textcodec.py` in `mas/` |
| 2026-12-25 | Until the `mas/` branch is merged, the app runs from a second working copy of `mas/` in `engine/` | Your normal checkout stays on `main`, untouched | [README](README.md) |
| 2026-12-27 | Phase 1 is merged into `main` of `mas/`, and Phases 2, 3 and 4 follow without a stop between them. The second working copy in `engine/` stays while they are built | The Owner's message: "do as you want until done the app" | Section 7, Working method |
| 2026-12-27 | Phases 2, 3 and 4 were built side by side and merged together | You asked for parallel work. The parts share one contract, so one merge was simpler than three | [README](README.md), `docs/contract/` in `mas/` |
| 2026-12-27 | MAS tests each CLI version itself before it uses it, instead of the script `recommended.py` | A script that somebody must remember to run after an update protects nobody. The new test closed three holes in how MAS started opencode | `closed_check.py` and `mas check-clis` in `mas/` |
| 2026-12-27 | Chat with an API key talks to the providers over plain HTTPS, without their SDKs | Four providers would mean three more large packages in the installer. MAS needs only streaming text and file reading | `vendor_http.py` in `mas/` |
| 2026-12-27 | `agy` never starts inside the project folder. MAS answers each of its permission questions, so an `agy` agent can read, edit and reply, but not build or test | A folder's plugins could otherwise start programs. MAS cannot check a free command well enough to allow it | `backend/tests/test_agy.py` in `mas/` |
| 2026-12-27 | Phase 4 stays open until the installer is tested on a clean Windows. The rest of it is built and merged | Windows Sandbox is off on this PC, and turning it on needs your approval | [installed.mjs](tests/installed.mjs) |
| 2026-12-27 | The engine's database connection no longer reuses prepared statements | A test failed once because two threads got each other's rows. Only the test read from a second thread, but the mistake would have been silent | `test_two_threads_never_read_each_others_rows` in `mas/` |
| 2026-12-28 | Windows Sandbox is turned on, and Phase 4 is done | You approved it. The installer passed there without Python, Node, `uv`, Git or a CLI on the PC | [sandbox.mjs](tests/sandbox.mjs) |
| 2026-12-28 | The installer refuses the folders where MAS keeps its data, also when they are still empty | A review found that `/D=` could put the program into the data folder. An upgrade or uninstall would then have deleted the data | [installed.mjs](tests/installed.mjs) |
| 2026-12-28 | "Quit when they finish" keeps waiting when the engine answers late, and asks before it stops anything | The same review: one answer that took over three seconds cancelled the running work | [app.test.mjs](tests/app.test.mjs) |
| 2026-12-28 | The data question offers every data folder of the app, the latest first | The same review: after lost settings only the oldest one was offered | [app.test.mjs](tests/app.test.mjs) |
| 2026-12-28 | One chat was tested with a real API key of Google and the model `gemini-3.6-flash`, which is in Google's free tier | The Owner allowed it for this key. It searched the folder, read a file and answered correctly, and the app showed the connection and the last 4 characters of the key | [live-chat.mjs](tests/live-chat.mjs) |
| 2026-12-28 | The engine moved from `mas/` into `engine/` of this repository, as an independent copy. The app no longer looks for a `mas/` folder, and the installer is built from this repository alone | The Owner's message: the app must work without `mas/` before it goes to GitHub. The first commit of `engine/` is identical to `mas/` at `ee60772`, without its agent log. Later changes in one do not reach the other | [build.py](packaging/build.py), [paths.ts](src/paths.ts) |
| 2026-12-28 | The `agents-collaboration-protocol` skill comes with the engine, agents are told where its rules are when it is not installed, and the installer is a release in the private GitHub repository | The Owner's message: the app must install on another PC without anything from this one. The skill was the last thing the engine expected on the PC | [README](README.md), `test_wheel_bundle.py` in `engine/` |
| 2026-12-28 | Agents are told that another member of the roster is not a subagent, and Codex keeps the cache of `uv` in the folder for temporary files. Version 0.1.1 | A test with Codex and `agy` without the skill: Codex did not call the reviewer because "Subagents are disabled", and its own sandbox did not let `uv` write in `.agents` | [live-skill.mjs](tests/live-skill.mjs), `test_adapters.py` in `engine/` |
| 2026-12-28 | A CLI that ends at once no longer fails with `process_tree_unavailable` | A test failed on a busy PC: Windows puts no process into a group that has already ended, so the CLI's own message was lost | `test_adapters.py` in `engine/` |
| 2026-12-28 | Each database has an id. Open folders, tabs, the last chat and the last model count only for the database they were chosen with, and a page never goes on with another one. Version 0.1.2 | Codex's review: after "Start fresh" the old view came back, and with a second folder of the same name the tree showed one folder while a save went to the other | [app.test.mjs](tests/app.test.mjs), `client.test.ts` and `workspace.test.ts` in `engine/` |
| 2026-12-28 | Text typed while a file is read again stays, and the app asks before it replaces it | The same review: a change of the encoding removed it, and Undo did not bring it back | `openFile.test.ts` in `engine/` |
| 2026-12-28 | The key of a question whose answer was lost stays with its draft, not with the open pane | The same review: closed, opened again and sent again, the question was asked twice | `ChatPane.test.tsx` in `engine/` |
| 2026-12-28 | After three checks without an answer, an open file says that its version on disk is unknown | The same review: a file that had grown past 5 MiB looked unchanged | `openFile.test.ts` in `engine/` |
| 2026-12-29 | The Phase 0 test code (`spikes/`) and `prompt_request.md` are removed. The Phase 0 results are in `docs/` | The Owner asked for a clean project. The app never used them, and `mas check-clis` replaced the one script that was worth repeating | [Phase 0 results](docs/phase-0-results.md), Git tag `v0.1.2` |
| 2026-12-29 | Version 0.2.0: seven features for daily work, in the order of section 5 and in one release | The Owner's proposal and task of this day | [features.test.mjs](tests/features.test.mjs) |
| 2026-12-29 | The lead, notes, saved teams, your acceptance of a result and schedules are in the engine's database, not in the settings of the project | A change of the settings makes waiting requests fail, and opening a folder must write nothing into it | `test_attention.py`, `test_notes.py`, `test_schedules.py` in `engine/` |
| 2026-12-29 | Quick Task can also give a team to a folder that is already open in the Workspace. It shows and sets the connection, effort and role of each agent | A saved team should fit any folder, and a connection that is missing on this computer must be chosen before the launch | `test_templates.py`, `Templates.test.tsx` in `engine/` |
| 2026-12-29 | When the first page does not load, the app tries again and then asks | A busy PC once left an empty window | [app.test.mjs](tests/app.test.mjs) |
| 2026-12-29 | Codex gets `--no-subagents` only at the start of a session, and the free check of a CLI version also continues a session | With Codex 0.180 no agent of 0.1.2 could go on with its session. The check had only started one | `test_closed_runs.py`, `test_closed_check.py` in `engine/` |
| 2026-12-29 | A project holds at most 12 notes of 600 characters, each with a switch | Every run of every agent gets them, so a long list would cost quota each time | `test_notes.py` in `engine/` |
| 2026-12-29 | Usage is a tab of the Connections page. It counts what the programs and providers report, in one way for all, and leaves out older chat counts of Codex and agy. Charges come only from a provider that names them (OpenRouter), a quota only from a program that says it by itself (Claude Code) | Each program counts in another way, and 0.1.2 showed wrong numbers for these chats. A guessed price or quota would be worse than "Unavailable" | `test_usage.py` in `engine/` |
| 2026-12-29 | **Recommend** uses fixed rules and the list of models that a program offers. It never chooses an API key or opencode by itself | Model names in the rules would soon be old, and a provider bills each use of a key | `recommend.test.ts` in `engine/` |
| 2026-12-29 | Schedules are in the database. `Ritual` in `project.schema.json` stays reserved and unused | It is a part of the settings, so a new time would make waiting requests fail. Old projects stay valid | `test_schedules.py` in `engine/` |
| 2026-12-29 | A scheduled request always goes to the lead. Each planned time is settled by one record, stored in one step with its request. MAS sends nothing more than a minute late and never makes up for a missed time by itself. When the lead, the team, a model, a connection, the notes or the time zone changes, nothing is sent until you check it again | It spends quota while nobody watches, and the protection against repeated requests ends after 7 days | `test_schedules.py` in `engine/`, [features.test.mjs](tests/features.test.mjs) |
| 2026-12-29 | While a scheduled request is enabled, closing the window leaves the app in the tray. Every quit, also for an update, names the next one | Closing the window ended the app, so a schedule would have done nothing without a word | [features.test.mjs](tests/features.test.mjs) |
| 2026-12-29 | A thread that was written in the hour that a clock change repeats can be read, and a request that is written but cannot be queued no longer blocks its log | The review of the schedules found both. In 0.1.2 each of them stopped all later messages to that log | `test_schedules.py` in `engine/` |
| 2026-12-30 | **Wake up** leaves out a scheduled request that still waits or that was taken back before it started, also in the list of waiting threads that the agent gets | The review of 0.2.0: **Wake up** started a request that the Owner had paused, or that waited for approval. Its thread stays open, and only the thread was looked at | `test_schedules.py` in `engine/` |
| 2026-12-30 | The approval of a schedule also covers what is in the role file of every agent. A schedule that 0.2.0 enabled asks once | The same review: the guide tells the Owner to edit this file, but a changed one was used without a question | `test_schedules.py` in `engine/`, [upgrade test](tests/installed.mjs) |
| 2026-12-30 | A request of **Run once now** keeps the setup that the Owner saw. If it changes while the request waits, the request is held, and the Owner runs it again or takes it back | The same review: only planned requests were checked again before their start | `test_schedules.py`, `Schedules.test.tsx` in `engine/` |
| 2026-12-30 | A thread shows "approved" only for a plain approval of a known member who reported no edit. Else it quotes the whole line and gives no label | The same review: "Passed 5 of 8 tests. Changes requested." was shown as approved, and so was a reviewer's word about their own edit | `threadSummary.test.ts` in `engine/` |
