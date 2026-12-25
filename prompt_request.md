!direct
Start building MAS Desktop. The plan is approved: D:\AIStudio\multi-agents-app\PLAN.md. Read all of it first. It is the source of truth for scope, decisions and phases.

GOAL OF THIS SESSION
1. Do Phase 0 (prove the risky parts) and write down the results.
2. If "window + engine" and "address and session" both pass, continue to Phase 1 without waiting for me.
3. Stop when Phase 1 is done, and report. Do not start Phase 2.
Stop earlier and ask me if one of those two tests fails, or if any result needs my decision (see CHANGING THE PLAN).

CHANGING THE PLAN
The plan can change when the evidence calls for it.
- You may, without asking: change technical choices, use the fallbacks named in the plan, split, merge or reorder phases, move work between phases, and add missing steps.
- Ask me first if a change removes or delays something I asked for, weakens security or the protection of my files, could cause API charges, replaces a main decision in section 3, or adds a feature I did not ask for.
- For every change, update PLAN.md at once and add a line to a "Plan changes" section at its end: date, what changed, why, and the evidence. Never leave PLAN.md and the code disagreeing.

WHO WORKS
- Claude only. You do all design, code, tests and review, including mas/backend/, even though the mas/ roster gives that folder to Codex. This is my decision.
- Do not ask Codex or agy to write, review or test this project's code. They join later, when I say so.
- Do start codex and agy as test subjects, to check that the agent system can run them: start, stream, continue a session, permissions, MCP, stop.

WHERE
- D:\AIStudio\multi-agents-app\ : the desktop window, tray and app documents. Not a git repository yet: run git init there, then work on a feature branch. Phase 0 test code goes in spikes\, results in docs\phase-0-results.md.
- D:\AIStudio\multi-agents-system\mas\ : the existing engine, API contract and all pages. Its own git repository (branch main, clean at 80c7c61). Read its AGENTS.md, README.md and .handoff\PROTOCOL.md.
  - Phase 0: do not change it. If a test needs an engine change, use a copy inside spikes\ and note what must change later.
  - Phase 1: change it only on a new feature branch from main. Log the work in its .handoff\ with handoff.py. Regenerate the API types after a contract change.
- D:\AIStudio\hermes-agent\apps\desktop : read-only example of an Electron window over a Python service.
- Never open D:\AIStudio\multi-agents-system\mas-reference (private data).

FACTS ALREADY CHECKED (2026-12-25)
- Installed: node 24.18, npm 11.16, uv 0.10.12, claude 2.1.355, codex 0.180.0, agy 1.6.4, opencode 1.19.6, ollama 0.40.21. No Rust. The system Python is 3.12.3, but MAS needs 3.12.12 or newer, so use uv.
- agy: "agy acp --process-per-session" is preferred. Plain "agy -p" can attach to a shared background server, so test it with --no-server. In headless mode agy refuses tools that have no allow rule; pass rules for one run with --settings. "agy mcp add" changes my global config, so do not use it.
- codex: "codex exec --json" is what MAS uses today; "codex app-server" is the two-way option. My default effort is xhigh, so always pass a lower one.
- claude: use --strict-mcp-config with --mcp-config to control MCP servers.
- Windows Sandbox is not enabled on this PC. For the packaging test, use an environment without Python, Node and uv on PATH, and say clearly that this is not a true clean-Windows test. Ask me before turning on any Windows feature.

PHASE 0
Run the six tests in PLAN.md section 5: window + engine, packaging, address and session, agy, which login pays, MCP isolation. Give each a clear PASS, FAIL or NOT PROVEN, with the command used and the evidence. A failed test is a useful result: report it, do not hide it.

PHASE 1
Build what PLAN.md lists under Phase 1, following the technical rules in section 7. Start with the start/stop and session-secret work, then folders and viewer, then Markdown, then edit and save. Phase 1 is done when:
- its "Done when" line in the plan is shown to be true in the running app, not only in unit tests;
- new and existing backend and frontend tests pass;
- saving is tested for: file changed on disk, file changed during the save, each supported encoding, and line endings.

YOU MAY, WITHOUT ASKING
- Install Electron and other needed packages inside D:\AIStudio\multi-agents-app\, and in Phase 1 also in mas\frontend and mas\backend. Pin versions and keep the list short.
- Make short model runs for the tests, at most 10 per CLI (claude, codex, agy) in this whole session, with a cheap model at low effort. Ask me if you need more.
- Commit locally on the feature branches of both repositories, after reviewing each diff yourself in a separate pass.

ASK ME FIRST
- Any global install, any change to my Claude, Codex or agy settings, any push, any merge into main, any run billed to an API key.

SAFETY
- Never read, copy or print login tokens or keys. To test "which login pays", use a fake key value and the CLI's own status output.
- Use a separate --state-dir and a port other than 8790 for every test engine. Never touch mas\backend\state: it holds my real MAS data. Test "use, move or start fresh" only with made-up data.
- Use throwaway folders inside spikes\ as test projects, and copies of real C files, never the originals. Leave no work folders elsewhere, and stop only processes you started.
- Set MODEL_ROUTER=off when you start codex or agy.

REPORTS
1. After Phase 0: write docs\phase-0-results.md with a result table, the evidence, and the decisions it settles (agy through ACP or -p, remembered port or custom protocol, how each CLI gets its MCP servers). Give me a short summary, then continue or stop as described above.
2. After Phase 1: update the Status and Next step rows in PLAN.md. Tell me in simple English what works, what does not, what changed in the plan, how to start the app, and exactly what you need me to approve next (merge, Phase 2).