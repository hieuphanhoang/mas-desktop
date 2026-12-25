"""Tells the agy processes these tests started from the owner's own (read-only; it never stops anything)."""
import psutil


def agy_processes():
    found = {}
    for p in psutil.process_iter(["pid", "ppid", "name", "create_time"]):
        if (p.info["name"] or "").lower() == "agy.exe":
            found[p.info["pid"]] = p.info
    return found


def tree(pid):
    """The process and everything below it: [(pid, name, short command)]."""
    try:
        root = psutil.Process(pid)
        members = [root, *root.children(recursive=True)]
    except psutil.NoSuchProcess:
        return []
    out = []
    for p in members:
        try:
            args = " ".join(p.cmdline()[1:])[:160]
            out.append((p.pid, p.name(), args))
        except psutil.Error:
            pass
    return out


def alive(pids):
    return [p for p in pids if psutil.pid_exists(p)]
