# PLAN: MAS Desktop

A Windows desktop app built on the existing MAS (`D:\AIStudio\multi-agents-system\mas`): open folders, read and edit code and Markdown, chat with AI models, and run a team of agents, using your CLI subscriptions or API keys, with MCP servers.

| | |
|---|---|
| Status | Approved by the Owner, 2026-12-25. Nothing is built yet. |
| Agreed by | Claude Opus 5.6, Codex GPT-6.3 Astra, agy Gemini 4 Carbon (see [section 9](#9-how-the-three-reviewers-agreed)) |
| Who builds it | Claude only for now. Codex and agy join as builders later, when the Owner says so |
| Next step | Phase 0 |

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
| 2 | **Two places for code.** `mas/` keeps the engine, the API contract and all pages. `multi-agents-app/` (its own git repository) holds the window, tray, installer and app documents. | One UI to maintain. During development the app runs from the `mas/` checkout; a release pins one MAS wheel by version and SHA-256. |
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
| Normal Claude and Codex runs load your global MCP servers | Agents can use tools you did not choose for them | 3 |
| Any program on this computer can open a MAS session without login | Unsafe once the app holds keys, saves files and starts MCP servers | 1 |
| The project list always reports 0 active runs | The app cannot warn before closing | 1 |
| Stopping the engine during a run leaves the agent "unknown" with a paused queue | Quitting the app would break running work | 1 |
| The engine needs `uv` at run time, not only at install time | The installer must include it | 4 |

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

- **Window:** one instance, tray icon, native folder picker. Closing hides the window while agents run. Quit lists running work, asks, then stops it cleanly.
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

- Windows installer with its own Python, `uv` and MAS inside. Until then the app starts from a shortcut to the checkout.
- Finds your CLIs when started from the Start menu; uninstall keeps your data; database backup before every upgrade.

*Done when:* install, upgrade and uninstall pass on a clean Windows.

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
- The window loads the engine's loopback address on a port that is chosen once and remembered, so saved UI settings survive. If that port is busy or Phase 0 shows problems, use an Electron custom protocol that forwards to the engine instead.
- The shell gives its engine a random secret at start, over a private pipe. Its main process adds the secret only to requests that come from the app's main frame and go to the engine. Page JavaScript never sees it.
- With the shell, `GET /api/v1/session`, shutdown and every other `/api/` route except `/health` and the agents' own Bearer calls need an Owner session opened with that secret. This covers existing routes too (project changes, agent runs, terminals). `mas web` in a browser gets a one-time token in its start address instead.
- Never attach to an engine the shell did not start. If one already holds the data folder, offer to stop it (after its runs finish) or to use it in the browser.
- Shutdown order: pause the queue, finish or cancel runs, close streams, close SQLite. An engine the app did not start is stopped only when the Owner chooses that.

**Files API** (`mas/`, Owner only, never with an agent credential)
- List one directory level. Read files up to 5 MiB (today 512 KiB) with their encoding and a digest of the raw bytes. The save route needs a larger body limit (12 MiB) than today's 4 MiB.
- Save existing regular files only, through Windows `ReplaceFileW`, which keeps permissions. Check file identity, digest and protected paths just before. Then compare the replaced file's digest with the opened one: if it differs, put it back and return `409` with both versions. A plain check followed by `os.replace` leaves a gap.
- Text that cannot be encoded returns `422`. Detect UTF-16 and code pages before the binary check, because today's check treats them as binary.
- Keep the existing path, link and special-file checks. Truncated, binary, LFS and uncertain-encoding files cannot be saved.
- Network drives and linked folders stay refused, as in MAS today.

**Runs**
- Separate environments for agent runs, probes, team suggestions, terminals and MCP servers. Besides the API keys, remove `CLAUDE_CODE_OAUTH_TOKEN`, `GOOGLE_GENERATIVE_AI_API_KEY` and custom endpoints unless the connection needs them. `MAS_AGENT_TOKEN` never reaches an MCP server.
- A connection is recorded in the MAS database, not in the project's shareable JSON.
- MCP per run: Claude `--strict-mcp-config --mcp-config`; Codex run-time configuration; opencode its config content; agy the ACP `session/new` list. A combination that fails the Phase 0 isolation test is disabled.
- `agy`: ACP with `--process-per-session` is preferred. The fallback is `agy -p --no-server` with per-run settings. Extend the process inspector and session checks together with it.

**Tests**
- Extend the fake-provider tests: broken streams, wrong session, cancel, duplicate request, leaked secret.
- File saves: changed on disk, changed during the save, each encoding, line endings, link swap, crash during a write.
- Paid live checks stay separate and need the Owner's approval.

**Working method**
- For now Claude does all the work, in `mas/backend/` too, although the `mas/` roster gives that folder to Codex (Owner's decision, 2026-12-25). Codex and agy do not write, review or test this project's code.
- Codex and agy are still started as test subjects: to prove that the app can run them as agents.
- Claude reviews each change in a separate pass before it is committed. Changes in `mas/` are still logged in its `.handoff/`.
- Installs, merges and pushes need the Owner's approval each time.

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
