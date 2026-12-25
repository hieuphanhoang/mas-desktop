"""Which processes does one `claude --print` run start? Free: the deny proxy refuses every request.

    uv run --no-project tree_claude.py [extra claude flags...]

Prints the names and the program part of the command line of every descendant, never full command lines.
"""
import json
import subprocess
import sys
import threading
import time

from common import WORK, DenyProxy, denied, environment, redact
from login_claude import PROMPT, RUN, init_event, project

PS = ("Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,Name,CommandLine,"
      "@{n='Born';e={$_.CreationDate.ToString('HH:mm:ss.fff')}} | ConvertTo-Json -Compress")


def snapshot():
    out = subprocess.run(["powershell", "-NoProfile", "-Command", PS], capture_output=True).stdout.decode("utf-8", "replace")
    return json.loads(out)


def descendants(root, rows):
    found, todo = {}, [root]
    while todo:
        parent = todo.pop()
        for r in rows:
            if r["ParentProcessId"] == parent and r["ProcessId"] not in found and r["ProcessId"] != parent:
                found[r["ProcessId"]] = r
                todo.append(r["ProcessId"])
    return found


def main():
    cwd = project("claude-plain")
    with DenyProxy("tree_claude") as proxy:
        env = environment((), **denied(proxy.url))
        process = subprocess.Popen([str(a) for a in [*RUN, *sys.argv[1:]]], env=env, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        process.stdin.write(PROMPT.encode())
        process.stdin.close()
        lines = []
        threading.Thread(target=lambda: lines.extend(l.decode("utf-8", "replace") for l in process.stdout), daemon=True).start()
        seen = {}
        end = time.monotonic() + 14
        while time.monotonic() < end:
            seen.update(descendants(process.pid, snapshot()))
        init = next((e for e in map(init_event, lines) if e), None)
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
        process.wait(10)
        for r in sorted(seen.values(), key=lambda r: r["Born"]):
            print(r["Born"], r["ProcessId"], "<-", r["ParentProcessId"], r["Name"], "|", redact((r["CommandLine"] or "")[:170]))
        types = [json.loads(l).get("type", "?") + "/" + str(json.loads(l).get("subtype", "")) for l in lines if l.startswith("{")]
        print("events:", types)
        print("init mcp_servers:", init and init["mcp_servers"], "| mcp tools:", init and [t for t in init["tools"] if t.startswith("mcp__")])
        print("init plugins:", init and [p.get("name") for p in init.get("plugins", [])])
        print("refused:", proxy.attempts())


if __name__ == "__main__":
    main()
