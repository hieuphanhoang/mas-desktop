# MAS Desktop

A Windows window around [MAS](../multi-agents-system/mas): open folders, read and edit files, and run your team of agents. The plan and what is done so far are in [PLAN.md](PLAN.md).

There is no installer yet. The app runs from this folder and uses a MAS checkout as its engine.

## Set up (once)

You need Node 24 and `uv`. From this folder:

```text
npm ci
node node_modules/electron/install.js
npm run build
```

Then the engine. The app uses the first of these folders that has `backend\.venv`:

1. `engine\` in this folder: a second working copy (git worktree) of the MAS repository. It holds the version this app is developed with.
2. `..\multi-agents-system\mas`: your normal MAS checkout.

From the engine folder:

```text
uv sync --project backend --frozen
npm --prefix frontend ci
npm --prefix frontend run build
```

## Start

```text
npm start
```

To start it without a console, run this once and use the shortcut it makes. You can move the shortcut to the desktop or pin it.

```text
powershell -ExecutionPolicy Bypass -File scripts\make-shortcut.ps1
```

## What to expect

- **First start.** If this computer already has MAS data, the app asks whether to use it, move it into the app's own folder, or start fresh. Nothing is changed before you answer.
- **Workspace** is the first page: open a folder, find a file with Ctrl+P, read and edit it. Ctrl+S saves only while the file on disk is still the version you opened. If an agent changed it meanwhile, the app shows both versions and you choose. The MAS README (section 9) has the details.
- **Agents only in folders you trust, for now.** Opening a folder runs nothing. But today a Claude or opencode agent that starts in a folder also starts programs which that folder brings along. Phase 2 fixes this first.
- **Closing the window** ends the app, unless agents are working. Then it goes on in the tray; open or quit it with the tray icon.
- **Quit** lists the running work and lets you wait for it or stop it. Waiting tasks stay in their queues. Terminals you opened stay open.
- **MAS already runs with the same data** (started with `mas web`): the app never joins it. It offers to stop it after its runs, or to go on in the browser.

## Where things are

| | |
|---|---|
| `%LOCALAPPDATA%\MAS Desktop\settings.json` | The chosen data folder, the engine's port and the window position |
| `%LOCALAPPDATA%\MAS Desktop\logs\` | `desktop.log` (window) and `engine.log`. Also in the menu: App, Open the log folder. |
| `%LOCALAPPDATA%\MAS Desktop\state\` | MAS data, if you started fresh or moved it |

To choose the data folder again, quit the app and remove `stateDir` from `settings.json`.

## Work on it

| Path | Holds |
|---|---|
| [src/main.ts](src/main.ts) | Start, tray, dialogs, quit |
| [src/engine.ts](src/engine.ts) | Starts and stops the engine over a private pipe |
| [src/window.ts](src/window.ts) | The window and its security rules |
| [src/firstStart.ts](src/firstStart.ts), [src/otherEngine.ts](src/otherEngine.ts) | Existing data; an engine the app did not start |
| [src/words.ts](src/words.ts) | Every text of the native dialogs |
| [spikes/](spikes/) | Phase 0 test code. The app does not use it. |

All pages, including the Workspace, are in the MAS repository under `frontend/`.

`npm test` compiles the app and runs its tests in about a minute. They start the real app, off screen, with made-up data and simulated agents. They need the `engine\` folder; set `MAS_DESKTOP_ENGINE` to use another one.

`node tests/live-agent.mjs` lets a real Claude agent change a file that you have open with unsaved text. It uses one short run on your Claude subscription, so it is not part of `npm test`.
