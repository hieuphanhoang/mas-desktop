"""Usage: procs.py find <text> | suspend <pid>
find prints JSON [[pid, ppid, name], ...] for processes whose command line or folder contains the text."""
import json, os, sys
import psutil

if sys.argv[1] == "suspend":
    psutil.Process(int(sys.argv[2])).suspend()
else:
    needle = os.path.normcase(sys.argv[2]).replace("\\", "/")
    found = []
    for p in psutil.process_iter(["pid", "ppid", "name", "cmdline"]):
        text = os.path.normcase(" ".join(p.info["cmdline"] or [])).replace("\\", "/")
        if needle in text and p.info["pid"] != os.getpid() and p.info["pid"] != os.getppid():
            found.append([p.info["pid"], p.info["ppid"], p.info["name"]])
    print(json.dumps(found))
