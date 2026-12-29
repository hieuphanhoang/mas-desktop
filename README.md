# MAS Desktop

A Windows app to open folders, read and edit files, chat with AI models, and run your team of agents. Everything it needs is in this repository: the window, and in [engine/](engine/README.md) the MAS engine with all pages. The plan and what is done so far are in [PLAN.md](PLAN.md).

There are two ways to run it: install it with the [installer](#installer), or start it [from this folder](#from-this-folder).

## On another PC

It needs 64-bit Windows 10 or 11, and nothing from the PC where the app was built.

1. Download `mas-desktop-setup-<version>.exe` from [Releases](https://github.com/hieuphanhoang/mas-desktop/releases) (sign in to GitHub first while the repository is private). Compare its SHA-256 with the one in the release: `Get-FileHash <file>`.
2. Start it. Windows warns, because the file is not signed; see [Installer](#installer).
3. Opening folders, reading and editing files work at once. For chats, add an API key on the **Connections** page, or install one of the programs below and sign in there.

Agents need the program of their vendor. The app does not contain these programs: each has its own licence, updates and sign-in. Install only the ones you want, in PowerShell, and then start the app again:

| Program | For | Command |
|---|---|---|
| Claude Code | Claude agents and chats | `irm https://claude.ai/install.ps1 \| iex` |
| Codex | ChatGPT agents and chats | `powershell -ExecutionPolicy ByPass -c "irm https://chatgpt.com/codex/install.ps1 \| iex"` |
| agy | Google agents and chats | `irm https://antigravity.google/cli/install.ps1 \| iex` |
| opencode 1.x | Agents with other models | `npm install -g opencode-ai@1` (needs Node) |
| Git | The review pages | `winget install --id Git.Git -e --source winget` |

Sign-ins, API keys, projects and the MAS data stay on the PC where they were made. Agents need no skill or other file from another PC: the rules and the tool of their shared log come with the app.

## Installer

Start `mas-desktop-setup-<version>.exe`. It installs for your Windows account only, without administrator rights, into `%LOCALAPPDATA%\Programs\mas-desktop` (about 380 MB), adds a Start menu entry and starts the app. This takes about half a minute. The PC needs no Python, Node or `uv`. Agents need [the programs of their vendors](#on-another-pc).

- **Windows warns, because the installer is not signed.** "Windows protected your PC" appears: choose *More info*, then *Run anyway*, only if you built the file yourself or its SHA-256 matches the one you were given (`Get-FileHash <file>`). Where Smart App Control is on, Windows may block the app without such a choice.
- **Another version:** start its installer over the old one. An open app is asked to quit first, with its usual question about working agents; the installer never ends it by force. The first start of the new version copies the database into `registry-backups` in the data folder. An older version does not start on data that a newer one has used, and says how to go back.
- **Uninstall** in the Windows settings under Apps. Your projects and the MAS data stay, and the uninstaller says where.
- The installed app and the one from this folder share the data folder, so only one of them runs at a time. Data of the `mas` command in `engine\` is offered only by the app started from this folder.

Silent use: `/S` installs without a window, `/D=<folder>` (last, without quotes) chooses an empty folder. Exit code 3 means that the app was still open and nothing was changed; 4 means that the folder holds other files or is one where MAS keeps its data.

### Build it

You need git, Node 24 and `uv`, and the internet for the first build:

```text
uv run --no-project packaging/build.py
```

It takes about four minutes. The result is in `work\installer\`: the installer and a `.json` file with its SHA-256 and the commit and versions inside. Only committed files get in. `--help` lists the options, such as another commit or folder. `package.json` and `engine/backend/pyproject.toml` must have the same version number; raise it for every installer you give away.

The licence texts of everything inside are in `resources\engine\licenses` of the install folder. Electron's own are in the install folder itself.

## From this folder

### Set up (once)

You need Node 24 and `uv`. From this folder:

```text
npm ci
node node_modules/electron/install.js
npm run build
uv sync --project engine/backend --frozen
npm --prefix engine/frontend ci
npm --prefix engine/frontend run build
```

The repository has no `.gitignore`. In a new clone, add these lines to `.git/info/exclude`, so that Git does not list what the setup makes:

```text
node_modules/
.venv/
__pycache__/
.pytest_cache/
*.tsbuildinfo
/dist/
/work/
/engine/dist/
/engine/frontend/dist/
/engine/backend/state/
```

### Start

```text
npm start
```

To start it without a console, run this once and use the shortcut it makes. You can move the shortcut to the desktop or pin it.

```text
powershell -ExecutionPolicy Bypass -File scripts\make-shortcut.ps1
```

## What to expect

- **First start.** If this computer already has MAS data, the app asks whether to use it, move it into the app's own folder, or start fresh. Nothing is changed before you answer. It looks in its own folder, in `%LOCALAPPDATA%\mas\state` and, when started from this folder, in `engine\backend\state`. For data in another place, such as an older MAS folder, start the app once like this in PowerShell:

  ```text
  $env:MAS_DESKTOP_EXISTING = '["D:/path/to/mas/backend/state"]'; npm start
  ```

- **Workspace** is the first page: open a folder, find a file with Ctrl+P, read and edit it. Ctrl+S saves only while the file on disk is still the version you opened. If an agent changed it meanwhile, the app shows both versions and you choose. The [engine's guide](engine/README.md) (section 9) has the details.
- **Chat** (Ctrl+J, or Ctrl+L to add the selected lines) asks a model about the opened folder, through your Claude, ChatGPT or Google sign-in or an API key. It can read the folder but not change it. Each answer says which connection gave it.
- **Teams.** **Quick Task** on the **Projects** page sets up a team for a folder, also one that you saved from another project. The page of a project holds its lead, who gets your requests, the notes that every run gets, and requests that MAS sends by itself every day or every week. The [engine's guide](engine/README.md) (sections 4 and 6) has the details.
- **Inbox** holds the questions of your agents and, under **Needs attention**, the work that stopped.
- **Connections** holds the sign-ins and API keys, and under **Usage** what agents and chats used. **MCP servers** holds the extra tools that you approve and give to single agents.
- **Folders of others.** Opening a folder runs nothing, and an agent that starts in it does not start the servers, hooks or plugins that the folder brings along. An agent that may run commands can still decide to run a program from the folder.
- **After an update of a CLI** the app first tests the new version, for free and in up to a minute. Agents and chats wait for it.
- **Closing the window** ends the app, unless agents are working or a scheduled request is enabled. Then it goes on in the tray; open or quit it with the tray icon.
- **Quit** lists the running work and lets you wait for it or stop it. Waiting tasks stay in their queues. Terminals you opened stay open. It also names the next scheduled request, because MAS sends it only while the app runs. The app does not start with Windows, and a time that passed without it is shown in the Inbox and never made up for by itself.
- **MAS already runs with the same data** (started with `mas web`): the app never joins it. It offers to stop it after its runs, or to go on in the browser.

## Where things are

| | |
|---|---|
| `%LOCALAPPDATA%\MAS Desktop\settings.json` | The chosen data folder, the engine's port and the window position |
| `%LOCALAPPDATA%\MAS Desktop\logs\` | `desktop.log` (window) and `engine.log`. Also in the menu: App, Open the log folder. |
| `%LOCALAPPDATA%\MAS Desktop\state\` | MAS data, if you started fresh or moved it |

To choose the data folder again, quit the app and remove `stateDir` from `settings.json`. Open folders, tabs and the last chat belong to the data they were opened with, so with other data the Workspace starts empty.

## Work on it

| Path | Holds |
|---|---|
| [src/main.ts](src/main.ts) | Start, tray, dialogs, quit |
| [src/engine.ts](src/engine.ts) | Starts and stops the engine over a private pipe |
| [src/window.ts](src/window.ts) | The window and its security rules |
| [src/firstStart.ts](src/firstStart.ts), [src/otherEngine.ts](src/otherEngine.ts) | Existing data; an engine the app did not start |
| [src/words.ts](src/words.ts) | Every text of the native dialogs |
| [packaging/](packaging/) | [build.py](packaging/build.py) makes the installer, [installer.nsh](packaging/installer.nsh) closes a running app and keeps the data |
| [engine/](engine/README.md) | The MAS engine: Python service (`backend/`), all pages including the Workspace (`frontend/`) and the API contract (`docs/contract/`) |
| [docs/](docs/) | The results of Phase 0. Its test code is in the Git tag `v0.1.2`, in `spikes/`. |

`npm test` compiles the app and runs its tests in about three minutes. They start the real app, off screen, with made-up data and simulated agents. The engine has its own tests: `uv run --project engine/backend pytest engine/backend` and `npm --prefix engine/frontend test`. `MAS_DESKTOP_ENGINE` makes the app use the engine in another folder.

`node tests/installed.mjs <older setup.exe> <newer setup.exe>` installs, uses, upgrades and removes a test build in about four minutes and leaves nothing behind. Make the two files with `packaging/build.py --name "MAS Desktop Test" --version 0.1.0 --out work\installer-test`, and again with a higher version. The app window appears on the screen meanwhile.

`node tests/sandbox.mjs <older setup.exe> <newer setup.exe> work\installer\mas-desktop-setup-<version>.exe` runs the same test on a clean Windows, in Windows Sandbox, and takes a picture of what Windows says about the downloaded real installer. Windows Sandbox must be turned on (needs Windows Pro, administrator rights and a restart). It brings its own Node and Python, which the sandbox does not install.

Four tests use real models and are not part of `npm test`. Each word after the name is one short run on that subscription or key:

- `node tests/live-agent.mjs`: a Claude agent changes a file that you have open with unsaved text.
- `node tests/live-chat.mjs claude codex agy ollama gemini`: the same question about a `.c` file through each connection. `ollama` is free and needs Ollama with `qwen3.5:latest`. `gemini` uses the key in `GEMINI_API_KEY` with a model of Google's free tier; Google may bill it if the key's project has billing on.
- `node tests/live-servers.mjs --send with:claude with:codex with:agy without:claude without:codex`: agents with and without an MCP server. Without `--send` it only sets everything up, which is free.
- `node tests/live-skill.mjs --send`: Codex changes a file and lets `agy` review it, both without the collaboration skill, as on another PC. Without `--send` it is free.
