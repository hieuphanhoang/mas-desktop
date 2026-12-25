"""More zero-cost probes: slash commands that need no model, a separate config folder, and --settings with acp.

Usage: uv run --no-project --with psutil==7.2.2 probe_turn0.py [slash|home|settings|print-mcp ...]
"""
import json
import re
import subprocess
import sys
import time

import processes
from acp_client import AGY, NO_WINDOW, WORK, Acp, RpcError, clean_env, redact
from probe_login import FAKE
from probe_mcp import MARK, events, global_names, project, server, server_log


def mask(text, names):
    for n in names:
        text = text.replace(n, "<global-server>")
    return redact(re.sub(r"https?://\S+", "<url>", text))


def clear():
    MARK.mkdir(parents=True, exist_ok=True)
    for old in MARK.glob("*.log"):
        old.unlink()


def marks():
    return {k: any(e["event"] == "start" for e in events(k)) for k in ("session", "plugin")}


def tier(new):
    return ((new.get("_meta") or {}).get("antigravity") or {}).get("tier", {}).get("id")


def worker_logs(log, names):
    out = []
    for path in sorted(log.parent.glob(log.name + ".*")):
        out += server_log(path, names)
    return [re.sub(r"^\S+ (\S+)\s+\d+ ", r"\1 ", line)[:260] for line in out if "initialize response" not in line]


def slash():
    """Does a turn that needs no model load the plugin's or the global servers?"""
    names = global_names()
    for command in ("/usage", "/mcp"):
        clear()
        log = WORK / "logs" / f"agy-slash{command.replace('/', '-')}.log"
        for old in log.parent.glob(log.name + "*"):
            old.unlink()
        acp = Acp("slash" + command.replace("/", "-"), ["--process-per-session", "--log-file", str(log)], cwd=project("p-plugin", True))
        acp.initialize()
        new = acp.call("session/new", {"cwd": str(WORK / "p-plugin"), "mcpServers": []}, 90)
        time.sleep(1.5)  # the command list arrives just after the answer to session/new
        commands = [c["name"] for _, m in acp.updates for c in m["params"].get("update", {}).get("availableCommands", [])]
        print("===", command, "offered:", command[1:] in commands)
        if command[1:] in commands:
            try:
                result = acp.call("session/prompt", {"sessionId": new["sessionId"], "prompt": [{"type": "text", "text": command}]}, 60)
                print("stop:", result.get("stopReason"), "| usage:", result.get("usage"), "| text:", mask(acp.text(), names)[:300].replace("\n", " / "))
            except RpcError as e:
                print("error:", mask(str(e), names)[:300])
            time.sleep(5)
        print("markers started:", marks())
        print("\n".join(worker_logs(log, names)))
        print("close:", acp.close())


def home():
    """A config folder of our own: is agy still signed in, and is the global server gone?"""
    names = global_names()
    folder = WORK / "gemini-home"
    folder.mkdir(exist_ok=True)
    for flags in (["--gemini-dir", str(folder)], ["--app-data-dir", "mas-spike"]):
        if flags[0] == "--app-data-dir":
            continue  # it would create a folder inside the owner's own config folder
        acp = Acp("home", ["--process-per-session", *flags], cwd=project("p-plain"))
        print("===", flags[0])
        try:
            first = acp.initialize()
            new = acp.call("session/new", {"cwd": str(WORK / "p-plain"), "mcpServers": []}, 90)
            print("tier:", tier(new), "models:", len(new["models"]["availableModels"]))
        except RpcError as e:
            print("error:", mask(str(e), names)[:400])
        print("close:", acp.close())
        print("files made:", sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file())[:25])


def settings():
    """Does `agy --settings ... acp` reach the ACP session? A key provider must then drop the tier."""
    for title, env, given in (("provider gemini + fake key", {"GEMINI_API_KEY": FAKE}, {"modelProvider": "gemini"}),
                              ("provider gemini, no key", {}, {"modelProvider": "gemini"})):
        import acp_client
        real = acp_client.Acp
        acp = real.__new__(real)
        # The global flag has to stand before the subcommand, so build the command line by hand.
        original = acp_client.subprocess.Popen

        def popen(argv, **kw):
            return original([argv[0], "--settings", json.dumps(given), *argv[1:]], **kw)

        acp_client.subprocess.Popen = popen
        try:
            acp.__init__("settings", ["--process-per-session"], env=clean_env(env), cwd=project("p-plain"))
        finally:
            acp_client.subprocess.Popen = original
        print("===", title)
        try:
            acp.initialize()
            new = acp.call("session/new", {"cwd": str(WORK / "p-plain"), "mcpServers": []}, 90)
            print("tier:", tier(new), "models:", len(new["models"]["availableModels"]))
        except RpcError as e:
            print("error:", redact(str(e))[:300])
        print("close:", acp.close(), "| stderr:", acp.stderr[:3])


def print_mcp():
    """The same question for `agy -p`: a slash command that needs no model."""
    names = global_names()
    for command in ("/mcp", "/usage"):
        clear()
        r = subprocess.run([AGY, "--no-server", "--output-format", "json", "-p", command], cwd=project("p-plugin", True), env=clean_env(),
                           capture_output=True, timeout=90, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
        print("===", command, "exit", r.returncode, "| markers:", marks())
        print(mask(r.stdout.decode("utf-8", "replace"), names)[:700])
        print("stderr:", mask(r.stderr.decode("utf-8", "replace"), names)[:200])


if __name__ == "__main__":
    todo = {"slash": slash, "home": home, "settings": settings, "print-mcp": print_mcp}
    for selected in sys.argv[1:] or todo:
        todo[selected]()
    print("agy processes now:", sorted(processes.agy_processes()))
