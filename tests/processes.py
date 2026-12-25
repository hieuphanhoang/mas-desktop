"""Usage: processes.py <text>. Prints JSON [[pid, ppid, name], ...] of processes whose command line contains it."""
import json
import os
import sys

import psutil

needle = os.path.normcase(sys.argv[1]).replace("\\", "/")
me = {os.getpid(), os.getppid()}
found = []
for process in psutil.process_iter(["pid", "ppid", "name", "cmdline"]):
    line = os.path.normcase(" ".join(process.info["cmdline"] or [])).replace("\\", "/")
    if needle in line and process.info["pid"] not in me:
        found.append([process.info["pid"], process.info["ppid"], process.info["name"]])
print(json.dumps(found))
