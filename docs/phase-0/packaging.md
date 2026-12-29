# Packaging test (Phase 0)

> The test code and raw logs were removed on 2026-12-29. The code is in the Git tag `v0.1.2`, in `spikes/packaging/`.

**Result: PASS on this PC. Not proven on a clean Windows.**

A folder with its own Python, MAS and `uv` starts offline without Python, Node or `uv` on PATH. `mas call` from an agent run works, and so do thread replies. Windows Sandbox is not enabled here, so this used an emptied environment on the owner's PC, not a true clean Windows.

Two things only work because the test prepared them, and must be solved before the installer (Phase 4):

- the program that starts the engine must set three environment values (see [Start command](#start-command));
- an agent's own reply fails on a PC without Python, until the engine is changed (change 2 below).

## What was tested

MAS commit `80c7c61`, Python 3.12.12, uv 0.10.12. The wheel and the web UI were built in a copy; the `mas/` repository was only read. No model was called: a small native program (`FakeAgent.cs`) stood in for the Claude CLI, and the engine had to report it as the only agent CLI before any work was sent.

| Check | Result |
|---|---|
| `where python, python3, py, node, npm, uv, git` in the test environment | all "not found" |
| Engine start | health `200` after 1.1 s |
| Web UI page and its 2 files | `200` |
| A made-up project registers and applies | yes |
| Owner message creates a thread | `202`, `AGENT-001` |
| `mas call` inside a run, from cmd and again from PowerShell | second agent started once, both runs `completed` |
| Owner reply to a question (`ASK-001`) | `201`, index synced, text with `xin chào ✓` intact |
| Python used for thread writes | only the bundled one; `uv` in the engine's environment resolves to it |
| Internet requests seen by the refusing proxy | 0 (a control request was refused with `403` and logged) |
| TCP connections of the engine and everything it started | `127.0.0.1` only |
| Files changed inside the bundle while running | none, so a read-only install folder is possible |
| Stop with Ctrl+Break | clean, `instance.json` removed, no process left |

All 17 checks passed in each of the four runs: full and slim bundle, each in a plain folder and in folders with a space and non-ASCII letters (`Ví dụ é\MAS Desktop`, data in `Dữ liệu é\my data`). The bundle was **moved** there, so its build folder no longer existed.

## Commands

```text
uv run --no-project build_bundle.py --mas <MAS repository> --python <standalone CPython 3.12.12 folder> --uv <uv.exe> --out bundle/slim --work work/build --slim
uv run --no-project --with psutil==7.2.2 run_test.py --bundle bundle/slim --work work/run --case plain
uv run --no-project --with psutil==7.2.2 run_test.py --bundle bundle/slim --work work/run --case special
```

The build takes about 25 seconds. Python packages came from the local uv cache with their locked hashes checked.

### Start command

```text
PATH=<bundle>\python\Scripts;<the user's PATH>
UV_PYTHON=<bundle>\python\python.exe
UV_PYTHON_DOWNLOADS=never
<bundle>\python\python.exe -I -X utf8 -c "from mas_backend.cli import main; main()" serve --port <port> --state-dir <folder>
```

## Size

| | Full | Slim |
|---|---|---|
| On disk | 153.0 MiB | 123.9 MiB |
| Compressed (xz) | not measured | 28.1 MiB |
| of which `uv.exe` | 62.3 MiB | 62.3 MiB (14.1 compressed) |
| of which Python packages | 32.5 MiB | 22.6 MiB |

Slim leaves out Tcl/Tk, the Python test suite, IDLE, headers and pip. Nothing in the test needed them. Another 0.6 MiB of package tests could go.

## What must change in the engine before Phase 4

1. **Thread writes need `uv` at run time** (`handoff.py`, `shutil.which("uv")`). The bridge script uses only Python's standard library, and the same write also worked when started directly with the bundled Python. Using the engine's own Python there removes the need for the start settings above.
2. **Agents cannot reply on a PC without Python.** They are told to run `uv run --no-project .handoff/handoff.py ...`, but `clean_environment` in `adapters.py` does not pass on which Python to use.
   - With no Python registered: `error: No interpreter found in virtual environments or managed installations`.
   - On this PC the same command quietly used another Python: `3.12.3 C:\Program Files\Python\python.exe`.
   - Suggested: a `mas` command for replies that runs on the bundled Python. Together with change 1, `uv.exe` could then be left out, which halves the download. Setting `UV_PYTHON` for the whole run is not a good fix, because it would also override the Python of the user's own projects.
3. **One failed start of `uv` blocks a log for good.** Without `uv` on PATH the first Owner message returns `503 handoff_unavailable`, and every later one `409 uncertain`. With `uv` but no Python, all return `409`. No code clears that state. The tool should be checked before the write is recorded. This can also happen today, when the engine is started from a place where `uv` is not on PATH.
4. **The whole `Scripts` folder goes first on the agents' PATH.** In a bundle that hides the user's own `uv` from agents. Agents should get a folder that holds only `mas.exe`.
5. **`mas.exe` must be made by the installer build.** Launchers made by pip or uv contain the absolute build path; after a move: `error: uv trampoline failed to canonicalize script path`. The test uses a launcher that finds Python relative to itself.
6. **The web page loads fonts from Google** (`fonts.googleapis.com`, `fonts.gstatic.com`). Offline it falls back to system fonts. The fonts should be shipped with the UI.

## Limits of this test

- This PC has a registered Python and Visual C++ runtimes. The import tables of every program in the bundle were checked: none needs a Visual C++ DLL from Windows. A clean Windows test is still needed.
- "Offline" means that HTTP(S) was refused by a proxy and connections were sampled about every 20 ms. The PC itself was online, so a program that ignores the proxy settings and connects very briefly could be missed.
- None of `python.exe`, `uv.exe` and `mas.exe` is signed. Windows SmartScreen and virus scanners were not tested, nor whether `mas.exe` still works after signing (Phase 5).
- Git is not in the bundle. Without it, Git review answers `503 git_unavailable`; everything else works.
- Path length: the longest file path inside the bundle has 120 characters, so the install folder may have up to about 135.
