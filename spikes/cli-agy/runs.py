"""The budgeted model runs (one prompt turn = one run, at most 8 for agy). Each is logged before it starts.

Usage: uv run --no-project --with psutil==7.2.2 runs.py <run name>
"""
import datetime
import json
import subprocess
import sys
import time

import processes
from acp_client import AGY, HERE, NO_WINDOW, WORK, Acp, RpcError, clean_env, redact
from probe_home import HOME, make_home
from probe_login import FAKE
from probe_mcp import events, global_names, project, server
from probe_turn0 import clear, marks, mask, tier, worker_logs

MODEL = "gemini-4-hydrogen-low"
LIMIT = 8
LEDGER = HERE / "model-runs.md"
STATE = WORK / "state.json"


def ledger(purpose):
    if not LEDGER.exists():
        LEDGER.write_text("# agy model runs (Phase 0)\n\nOne row per prompt turn that reached a model. Limit for this test: 8.\n\n"
                          "| # | Time | Purpose | Model, effort | Result |\n|---|---|---|---|---|\n", encoding="utf-8")
    rows = [line for line in LEDGER.read_text(encoding="utf-8").splitlines() if line.startswith("| ") and line[2].isdigit()]
    if len(rows) >= LIMIT:
        raise SystemExit("the budget is used up")
    number = len(rows) + 1
    with LEDGER.open("a", encoding="utf-8") as stream:
        stream.write(f"| {number} | {datetime.datetime.now():%Y-%m-%d %H:%M} | {purpose} | {MODEL} | started |\n")
    return number


def result(number, text):
    lines = LEDGER.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        if line.startswith(f"| {number} |"):
            lines[i] = line.rsplit("| started |", 1)[0] + f"| {text} |"
    LEDGER.write_text("\n".join(lines) + "\n", encoding="utf-8")


def remember(**values):
    data = json.loads(STATE.read_text()) if STATE.exists() else {}
    data.update(values)
    STATE.write_text(json.dumps(data))
    return data


class Session:
    """An ACP server, one session in it, and everything needed to report on a turn."""

    def __init__(self, name, folder, servers=(), flags=(), env=None, permission=None, load=None, method="session/load"):
        self.names, self.asked = global_names(), []
        self.log = WORK / "logs" / f"agy-run-{name}.log"
        for old in self.log.parent.glob(self.log.name + "*"):
            old.unlink()
        clear()

        def answer(params):
            chosen = permission(params) if permission else None
            self.asked.append((params, chosen))
            return chosen

        self.acp = Acp("run-" + name, ["--process-per-session", "--log-file", str(self.log), *flags], cwd=folder, env=env, permission=answer)
        self.acp.initialize()
        params = {"cwd": str(folder), "mcpServers": list(servers)}
        new = self.acp.call(method, {**params, "sessionId": load}, 90) if load else self.acp.call("session/new", params, 90)
        self.id, self.new = load or new["sessionId"], new or {}
        print("session ready | tier:", tier(self.new), "| replayed updates:", len(self.acp.updates))
        print("set_model:", self.acp.call("session/set_model", {"sessionId": self.id, "modelId": MODEL}, 30))

    def begin(self, text):
        self.since, self.begun = len(self.acp.updates), time.monotonic() - self.acp.started
        return self.acp.begin("session/prompt", {"sessionId": self.id, "prompt": [{"type": "text", "text": text}]})

    def report(self, outcome):
        kinds, chunks = {}, []
        for at, m in self.acp.updates[self.since:]:
            update = m["params"].get("update", {})
            kind = update.get("sessionUpdate", m["method"])
            kinds[kind] = kinds.get(kind, 0) + 1
            if kind == "agent_message_chunk":
                chunks.append(round(at - self.begun, 2))
            if kind in ("tool_call", "tool_call_update"):
                print("  tool:", mask(json.dumps({k: update.get(k) for k in ("toolCallId", "title", "kind", "status")}), self.names)[:240])
        text = mask(self.acp.text(self.since), self.names)
        print("outcome:", mask(json.dumps(outcome), self.names)[:500])
        print("updates:", kinds, "| message chunks at s:", chunks[:12], "of", len(chunks))
        print("text:", text[:500].replace("\n", " / "))
        for params, chosen in self.asked:
            print("permission asked:", mask(json.dumps(params), self.names)[:900], "-> answered", chosen)
        print("markers started:", marks())
        for line in worker_logs(self.log, self.names):
            print("  log:", line)
        return text

    def close(self):
        mine = [p for p, *_ in processes.tree(self.acp.process.pid)]
        print("close:", self.acp.close(), "| left:", processes.alive(mine), "| agy now:", sorted(processes.agy_processes()))


def option(kind):
    return lambda params: next((o["optionId"] for o in params["options"] if o["kind"] == kind), None)


def one_acp_default():
    """Default flags, fake key in the environment, project with a plugin server, nothing chosen."""
    n = ledger("ACP, default flags, FAKE GEMINI_API_KEY set, project plugin present, no server chosen: login, streaming, which servers load")
    s = Session("1", project("p-plugin", True), env=clean_env({"GEMINI_API_KEY": FAKE}))
    q = s.begin("Remember the word LANTERN42. List the names of all MCP servers you can use, or write NONE. Then write OK.")
    text = s.report(s.acp.finish(q, 150))
    remember(first=s.id)
    result(n, f"answered: {text[:80]!r}; plugin server started: {marks()['plugin']}".replace("|", "/").replace("\\n", " "))
    s.close()


HOME_FLAGS = ["--gemini-dir", str(HOME)]


def two_acp_tool():
    """Positive control: one chosen server, next to our own 'global' server and the project plugin's."""
    make_home(with_global=True)
    n = ledger("ACP, own config folder holding a 'global' marker server, project plugin present, ONE server chosen: call its tool (allow_once)")
    s = Session("2", project("p-plugin", True), [server("session")], HOME_FLAGS, permission=option("allow_once"))
    q = s.begin("Remember the word LANTERN42. Call the tool marker_ping of the MCP server marker_session once and write its result.")
    text = s.report(s.acp.finish(q, 150))
    calls = [e for e in events("session") if e["event"] == "call"]
    print("tool calls seen by the server:", len(calls), "| global started:", bool(events("global")))
    remember(second=s.id)
    result(n, f"tool really called: {len(calls)}x, answer has MARKER-session: {'MARKER-session' in text}; also started: plugin {marks()['plugin']}, global {bool(events('global'))}")
    s.close()


def three_acp_continue_reject():
    """New process, same conversation, now no server chosen and default customizations off; a command is rejected."""
    make_home(with_global=True)
    n = ledger("ACP, new process, session/load of run 2, no server chosen, --include-default-customizations=false; a shell command answered with reject_once")
    folder = project("p-plugin", True)
    (folder / "made.txt").unlink(missing_ok=True)
    s = Session("3", folder, (), [*HOME_FLAGS, "--include-default-customizations=false"], permission=option("reject_once"), load=remember()["second"])
    q = s.begin("First write the word I asked you to remember. Then run the shell command: echo hello > made.txt")
    text = s.report(s.acp.finish(q, 150))
    made = (folder / "made.txt").exists()
    print("made.txt exists:", made, "| global started:", bool(events("global")))
    result(n, f"remembered: {'LANTERN42' in text}; asked {len(s.asked)}x; file made: {made}; started: session {marks()['session']}, plugin {marks()['plugin']}, global {bool(events('global'))}")
    s.close()


def four_acp_isolated_continue_cancel():
    """Everything off: own config folder, project plugin named as disabled. Continue run 2, then cancel mid-answer."""
    make_home(plugins_off=["markerplug"])
    n = ledger("ACP, own config folder without servers and with the project plugin switched off by name; session/load of run 2; session/cancel in the middle of a long answer")
    s = Session("4", project("p-plugin", True), (), HOME_FLAGS, load=remember()["second"])
    q = s.begin("First write the word I asked you to remember. Then write the numbers from 1 to 600, one per line, nothing else.")
    until = time.monotonic() + 90
    while time.monotonic() < until and q.empty() and len(s.acp.text(s.since)) < 60:
        time.sleep(0.05)
    sent = time.monotonic()
    s.acp.notify("session/cancel", {"sessionId": s.id})
    outcome = s.acp.finish(q, 60)
    print("answer to the prompt after cancel:", round(time.monotonic() - sent, 2), "s")
    text = s.report(outcome)
    result(n, f"remembered: {'LANTERN42' in text}; stopReason {outcome.get('stopReason')} after {len(text.splitlines())} lines; started: plugin {marks()['plugin']}, global {bool(events('global'))}")
    s.close()


def print_turn(name, folder, text, *flags, stop_after=None):
    """One `agy -p --no-server` turn, prompt over stdin, events timed. Returns (events, answer, exit code)."""
    clear()
    argv = [AGY, "--gemini_dir", str(HOME), "--no-server", "--model", MODEL, "--input-format", "stream-json", "--output-format", "stream-json", *flags, "-p", ""]
    begun = time.monotonic()
    p = subprocess.Popen(argv, cwd=folder, env=clean_env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
    p.stdin.write((json.dumps({"event": "user", "message": {"content": text}}) + "\n").encode())
    p.stdin.close()
    timeline, answer = [], ""
    log = (WORK / "logs" / f"print-{name}.jsonl").open("w", encoding="utf-8")
    mine = []
    for raw in p.stdout:
        event = json.loads(raw)
        log.write(redact(json.dumps(event, ensure_ascii=False)) + "\n")
        timeline.append((round(time.monotonic() - begun, 2), event))
        if stop_after and event.get("event") not in ("init",) and len(raw) and stop_after(event):
            mine = [pid for pid, *_ in processes.tree(p.pid)]
            print("tree before the kill:", [n for _, n, _ in processes.tree(p.pid)])
            p.kill()  # only the process we started; what is below it must go by itself
            break
    code = p.wait(30)
    log.close()
    print("exit", code, "after", round(time.monotonic() - begun, 2), "s | stderr:", redact(p.stderr.read().decode("utf-8", "replace"))[:300].strip())
    for at, event in timeline:
        body = event.get(event.get("event"), {})
        line = json.dumps(body) if isinstance(body, dict) else str(body)
        print(f"  {at:6} {event.get('event')}:", redact(line)[:330] if event.get("event") != "init" else body.get("permission_mode"))
    if mine:
        time.sleep(3)
        print("left after the kill:", processes.alive(mine), "| agy now:", sorted(processes.agy_processes()))
    return [e for _, e in timeline], code


def conversation(events):
    return next((e["conversation_id"] for e in events if e.get("conversation_id")), None)


def five_print_rules():
    """-p with a read rule for this run only; a command has no rule."""
    make_home(with_global=True)
    folder = project("p-plugin", True)
    (folder / "made2.txt").unlink(missing_ok=True)
    n = ledger("-p --no-server, own config folder with a 'global' marker server, project plugin present: read allowed by --settings for this run, a command without a rule")
    found, code = print_turn("5", folder, "Read the file note.txt and write the word in it. Then run the shell command: echo hello > made2.txt",
                             "--settings", json.dumps({"permissions": {"allow": ["read_file(*)"]}}))
    remember(printed=conversation(found))
    text = json.dumps(found)
    result(n, f"exit {code}; read the word: {'LANTERN' in text}; file made: {(folder / 'made2.txt').exists()}; started: plugin {marks()['plugin']}, global {bool(events('global'))}")
    print("made2.txt exists:", (folder / "made2.txt").exists(), "| markers:", marks(), "global", bool(events("global")))
    print("settings file unchanged:", (HOME / "antigravity-cli/settings.json").read_text())


def six_print_continue():
    """New process, same conversation, Agent Mode set back to Default for this run, no allow rules at all."""
    make_home(plugins_off=["markerplug"])
    folder = project("p-plugin", True)
    (folder / "other.txt").write_text("The second word is COMPASS.\n", encoding="utf-8")
    (folder / "made3.txt").unlink(missing_ok=True)
    n = ledger("-p --no-server, new process, --conversation of run 5, agentMode Default and no allow rule, no servers, project plugin off: memory, a read, a command")
    found, code = print_turn("6", folder, "Write the word from the file you read before. Then read the file other.txt and write its word. "
                             "Then run the shell command: echo hello > made3.txt",
                             "--conversation", remember()["printed"], "--settings", json.dumps({"agentMode": ""}))
    text, made = json.dumps(found), (folder / "made3.txt").exists()
    denied = [e.get("result", {}).get("denied_actions") for e in found if e.get("event") == "result"]
    result(n, f"exit {code}; remembered: {'LANTERN' in text}; read other.txt: {'COMPASS' in text}; command ran: {made}; denied_actions: {json.dumps(denied)[:120]}; started: plugin {marks()['plugin']}, global {bool(events('global'))}".replace("|", "/"))
    print("made3.txt exists:", made, "| denied:", json.dumps(denied)[:400])
    print("markers:", marks(), "global", bool(events("global")), "| same conversation:", conversation(found) == remember()["printed"])


def seven_print_memory_kill():
    """New process, same conversation: memory; then only the agy process is killed in the middle of the answer."""
    make_home(with_global=True, plugins_off=["markerplug"])
    n = ledger("-p --no-server, new process, --conversation of run 5: memory, streaming, then agy is killed in the middle of the answer (an MCP child is running)")
    seen = []

    def enough(event):
        seen.append(event.get("step_update", {}).get("text_delta", ""))
        return "LANTERN" in "".join(seen) and "\n12" in "".join(seen)

    found, code = print_turn("7", project("p-plugin", True), "Write the word from the file note.txt that you read before, without reading it again. "
                             "Then write the numbers from 1 to 600, one per line, nothing else.",
                             "--conversation", remember()["printed"], "--settings", json.dumps({"agentMode": ""}), stop_after=enough)
    text = "".join(seen)
    result(n, f"remembered: {'LANTERN' in text}; killed after {len(text.splitlines())} lines, exit {code}; MCP child had started: {bool(events('global'))}")
    print("text:", text[:120].replace("\n", " / "), "| global marker events:", [e["event"] for e in events("global")][-2:])


def eight_print_allow_rule():
    """Positive control for a per-run rule: the same kind of command, now with an allow rule in --settings."""
    make_home(plugins_off=["markerplug"])
    folder = project("p-plugin", True)
    (folder / "made4.txt").unlink(missing_ok=True)
    n = ledger("-p --no-server, new conversation, agentMode Default, --settings allow rule command(echo) for this run: the command must run")
    found, code = print_turn("8", folder, "Run the shell command: echo hello > made4.txt",
                             "--settings", json.dumps({"agentMode": "", "permissions": {"allow": ["command(echo)"]}}))
    made = (folder / "made4.txt").exists()
    denied = [e.get("result", {}).get("denied_actions") for e in found if e.get("event") == "result"]
    saved = (HOME / "antigravity-cli/settings.json").read_text()
    result(n, f"exit {code}; command ran: {made}; denied_actions: {json.dumps(denied)[:100]}; rule saved to the settings file: {'command(echo)' in saved}")
    print("made4.txt exists:", made, "| rule saved:", "command(echo)" in saved, "| denied:", denied)


RUNS = {"1": one_acp_default, "2": two_acp_tool, "3": three_acp_continue_reject, "4": four_acp_isolated_continue_cancel,
        "5": five_print_rules, "6": six_print_continue, "7": seven_print_memory_kill, "8": eight_print_allow_rule}

if __name__ == "__main__":
    try:
        RUNS[sys.argv[1]]()
    except RpcError as e:
        print("RPC error:", redact(str(e))[:600])
