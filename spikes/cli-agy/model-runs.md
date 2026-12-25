# agy model runs (Phase 0)

One row per prompt turn that reached a model. Limit for this test: 8.

| # | Time | Purpose | Model, effort | Result |
|---|---|---|---|---|
| 1 | 2026-12-25 12:22 | ACP, default flags, FAKE GEMINI_API_KEY set, project plugin present, no server chosen: login, streaming, which servers load | gemini-4-hydrogen-low | answered: 'NONE OK'; plugin server started: True |
| 2 | 2026-12-25 12:23 | ACP, own config folder holding a 'global' marker server, project plugin present, ONE server chosen: call its tool (allow_once) | gemini-4-hydrogen-low | tool really called: 1x, answer has MARKER-session: True; also started: plugin True, global True |
| 3 | 2026-12-25 12:23 | ACP, new process, session/load of run 2, no server chosen, --include-default-customizations=false; a shell command answered with reject_once | gemini-4-hydrogen-low | remembered: False; asked 1x; file made: False; started: session False, plugin True, global True |
| 4 | 2026-12-25 12:26 | ACP, own config folder without servers and with the project plugin switched off by name; session/load of run 2; session/cancel in the middle of a long answer | gemini-4-hydrogen-low | remembered: True; stopReason cancelled after 27 lines; started: plugin False, global False |
| 5 | 2026-12-25 12:28 | -p --no-server, own config folder with a 'global' marker server, project plugin present: read allowed by --settings for this run, a command without a rule | gemini-4-hydrogen-low | exit 0; read the word: True; file made: True; started: plugin True, global True |
| 6 | 2026-12-25 12:31 | -p --no-server, new process, --conversation of run 5, agentMode Default and no allow rule, no servers, project plugin off: memory, a read, a command | gemini-4-hydrogen-low | exit 0; remembered: False; read other.txt: False; command ran: False; denied_actions: [[{"action": "command", "display_name": "Bash"}]]; started: plugin False, global False |
| 7 | 2026-12-25 12:31 | -p --no-server, new process, --conversation of run 5: memory, streaming, then agy is killed in the middle of the answer (an MCP child is running) | gemini-4-hydrogen-low | remembered: True; killed after 18 lines, exit 1; MCP child had started: True |
| 8 | 2026-12-25 12:32 | -p --no-server, new conversation, agentMode Default, --settings allow rule command(echo) for this run: the command must run | gemini-4-hydrogen-low | exit 0; command ran: False; denied_actions: [[{"action": "command", "display_name": "Bash"}]]; rule saved to the settings file: False |

Runs 3 and 6 show "remembered: False" only because a refused tool ends the turn before any text is
written. Runs 4 and 7 repeat the memory question on the same two conversations, and both remembered.
