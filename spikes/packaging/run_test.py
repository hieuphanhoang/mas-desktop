"""Phase 0 spike: run the bundled engine as on a PC without Python, Node or uv, and without internet.

    uv run --no-project --with psutil==7.2.2 run_test.py --bundle bundle/full --work work/run --case plain
    ... --case special      (bundle, state, profile and project in folders with a space and non-ASCII letters)

The bundle is MOVED to the test place, so an absolute path to its build folder cannot work by accident, and moved
back afterwards. The engine gets an environment built from nothing: PATH holds only Windows, the stand-in agent
CLI (FakeAgent.cs, a native program) and, where stated, the bundle's own Scripts folder; the user folders are new
and empty. HTTP(S) goes to a local proxy that refuses and logs everything. No model is called: the engine must
report the stand-in as its only agent CLI before the test sends any work.
"""
import argparse
import http.cookiejar
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import psutil

HERE = Path(__file__).resolve().parent
TOOLS = Path(os.environ.get("TOOLS_DIR", "D:/tools"))
# Folder of the installed bundle, and folder for state, user profile and project.
PLACES = {"plain": ("MAS", "main"), "special": ("Ví dụ é/MAS Desktop", "Dữ liệu é/my data")}
NO_WINDOW = subprocess.CREATE_NO_WINDOW
START = ["-I", "-X", "utf8", "-c", "from mas_backend.cli import main; main()"]
results = []


def check(name, ok, evidence=""):
    results.append(dict(check=name, ok=bool(ok), evidence=str(evidence)))
    print(("PASS  " if ok else "FAIL  ") + name + (f"  |  {evidence}" if evidence else ""), flush=True)
    return ok


def note(name, evidence):
    results.append(dict(check=name, ok=None, evidence=str(evidence)))
    print(f"NOTE  {name}  |  {evidence}", flush=True)


def environment(profile, first=(), extra=None):
    windows = os.environ["SystemRoot"]
    local = profile / "AppData/Local"
    for folder in (local / "Temp", profile / "AppData/Roaming"):
        folder.mkdir(parents=True, exist_ok=True)
    env = dict(SystemRoot=windows, windir=windows, SystemDrive=os.environ["SystemDrive"], OS="Windows_NT",
               ComSpec=windows + r"\System32\cmd.exe", PATHEXT=".COM;.EXE;.BAT;.CMD",
               PATH=";".join([*map(str, first), windows + r"\System32", windows]),
               USERPROFILE=str(profile), APPDATA=str(profile / "AppData/Roaming"), LOCALAPPDATA=str(local),
               TEMP=str(local / "Temp"), TMP=str(local / "Temp"), USERNAME="tester")
    env.update(extra or {})
    return env


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Client:
    """The Owner's browser session."""

    def __init__(self, port):
        self.base = f"http://127.0.0.1:{port}"
        self.http = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                                urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.csrf = None

    def send(self, method, path, body=None, revision=None):
        headers = {}
        if method != "GET":
            headers = {"X-MAS-CSRF": self.csrf, "Idempotency-Key": secrets.token_hex(12), "Content-Type": "application/json"}
        if revision:
            headers["If-Match"] = f'"{revision}"'
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with self.http.open(request, timeout=60) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()

    def api(self, method, path, body=None, revision=None):
        status, raw = self.send(method, "/api/v1" + path, body, revision)
        return status, json.loads(raw) if raw else None


class Watch(threading.Thread):
    """Every program the engine starts, and every TCP connection of the whole tree."""

    def __init__(self, pid):
        super().__init__(daemon=True)
        self.root, self.programs, self.remote, self.stopped = psutil.Process(pid), {}, set(), threading.Event()

    def run(self):
        while not self.stopped.is_set():
            try:
                tree = [self.root, *self.root.children(recursive=True)]
            except psutil.Error:
                return
            for process in tree:
                try:
                    if process.pid not in self.programs:
                        self.programs[process.pid] = (process.exe(), process.cmdline())
                    for link in process.net_connections("inet"):
                        if link.raddr:
                            self.remote.add(link.raddr.ip)
                except (psutil.Error, OSError):
                    continue
            self.stopped.wait(0.01)


class Engine:
    def __init__(self, bundle, env, state, log):
        self.bundle, self.state = bundle, state
        self.port = free_port()
        self.log = open(log, "ab")
        self.command = [str(bundle / "python/python.exe"), *START, "serve", "--real-adapters", "--port",
                        str(self.port), "--state-dir", str(state)]
        begin = time.monotonic()
        self.process = subprocess.Popen(self.command, env=env, cwd=os.environ["SystemRoot"], stdin=subprocess.DEVNULL,
                                        stdout=self.log, stderr=self.log, creationflags=NO_WINDOW)
        self.watch = Watch(self.process.pid)
        self.watch.start()
        self.client = Client(self.port)
        while True:
            try:
                status, _ = self.client.send("GET", "/api/v1/health")
                break
            except OSError:
                if self.process.poll() is not None or time.monotonic() - begin > 60:
                    raise RuntimeError(f"Engine did not start, see {log}")
                time.sleep(0.05)
        self.start_seconds, self.health = round(time.monotonic() - begin, 1), status

    def stop(self):
        """Ctrl+Break on the engine's own hidden console, as `mas` handles it today."""
        report = subprocess.run([sys.executable, str(TOOLS / "console-ctrl-c/console_ctrl_c.py"), "send", "--pid",
                                 str(self.process.pid), "--expect-name", "python.exe", "--event", "ctrl-break",
                                 "--wait", "20"], capture_output=True, text=True)
        try:
            code = self.process.wait(20)
        except subprocess.TimeoutExpired:
            self.process.kill()
            code = f"had to be killed; {report.stdout[-200:]}"
        self.watch.stopped.set()
        self.watch.join(5)
        self.log.close()
        return code


def project_config(root):
    def agent(ident, name, folder):
        return dict(id=ident, name=name, level_id="members", role=f"{name} of a made-up project.", harness="claude",
                    model="fake-model", cwd_folder_id="root", owns=[dict(folder_id="root", path=folder)],
                    reads=[dict(folder_id="root", path=".")], log_ids=["main"], skills=[], log_duty="member",
                    invocation="callable", launch_mode="managed", permission_profile="default")
    return dict(schema_version=1,
                project=dict(id="demo", name="Demo", root=root.as_posix(), timezone="UTC", archived=False),
                folders=[dict(id="root", path=root.as_posix())],
                logs=[dict(id="main", folder_id="root", relative_path=".handoff", members=["lead", "helper"])],
                levels=[dict(id="members", label="Members", order=0)],
                agents=[agent("lead", "Lead", "lead"), agent("helper", "Helper", "helper")],
                call_policy=dict(mode="orchestrated", allowed_edges=[dict(from_agent_id="lead", to_agent_id="helper")],
                                 subagents="disabled", max_parallel=2, max_chain_depth=8, max_calls_per_chain=32,
                                 run_timeout_seconds=120, paid_model_fallback=False),
                guard_policy=dict(mode="guarded", protected_paths=[], merge_by="owner", pushes="owner",
                                  review_before_merge=True, leases_enabled=False),
                rituals=[], retention=dict(output_days=7, event_days=7, capture_output=True, copy_provider_transcripts=False),
                adapter_options=dict(claude={}, codex={}, opencode={}, gemini={}))


def open_project(client, root):
    root.mkdir(parents=True)
    status, session = client.api("GET", "/session")
    client.csrf = session["csrf_token"]
    capabilities = client.api("GET", "/capabilities")[1]
    found = {a["harness"]: a["version"] for a in capabilities["adapters"] if a["availability"] == "available"}
    if found != {"claude": "fake-agent 1.0"}:  # never start a real CLI from this test
        raise RuntimeError(f"Unexpected agent CLIs, stopping: {found}")
    status, record = client.api("POST", "/projects", project_config(root))
    if status != 201:
        raise RuntimeError(f"register {status}: {record}")
    status, preview = client.api("POST", "/projects/demo/preview", None, record["revision"])
    status, record = client.api("POST", "/projects/demo/apply", dict(preview_id=preview["preview_id"]), record["revision"])
    return found, status, record


def wait_calls(client, count, seconds=90):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        calls = client.api("GET", "/projects/demo/calls?limit=100")[1]["items"]
        if len(calls) >= count and all(c["state"] in ("completed", "failed", "cancelled", "uncertain") for c in calls):
            return calls
        time.sleep(0.2)
    return calls


def left_over(folder):
    """Programs still running from, or for, the test folders."""
    found, needle = [], str(folder).casefold()
    for process in psutil.process_iter(["pid", "exe", "cmdline"]):
        text = " ".join([process.info["exe"] or "", *(process.info["cmdline"] or [])]).casefold()
        if needle in text and process.pid != os.getpid():
            found.append((process.pid, process.info["exe"]))
    return found


def tree_state(folder):
    return {p.relative_to(folder).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns) for p in folder.rglob("*") if p.is_file()}


def main_flow(bundle, work, cli, proxy):
    scripts, python = bundle / "python/Scripts", bundle / "python/python.exe"
    launcher = dict(proxy, UV_PYTHON=str(python), UV_PYTHON_DOWNLOADS="never")
    profile = work / "profile"
    env = environment(profile, [scripts, cli], launcher)
    before = tree_state(bundle)
    engine = Engine(bundle, env, work / "state", work / "engine.log")
    try:
        client = engine.client
        check("engine starts", engine.health == 200, f"health 200 after {engine.start_seconds} s")
        status, page = client.send("GET", "/")
        assets = re.findall(r'(?:src|href)="(/assets/[^"]+)"', page.decode())
        served = [client.send("GET", a)[0] for a in assets]
        check("UI page and its files are served", status == 200 and assets and set(served) == {200},
              f"/ {status}, {len(assets)} assets {served}")
        outside = re.findall(r'https?://[^"\')\s]+', page.decode())
        note("addresses outside this PC that the UI page asks for", outside)
        found, status, record = open_project(client, work / "project")
        check("made-up project registers and applies", status == 200 and record["scaffold_state"] == "applied",
              f"agent CLIs seen: {found}")
        status, delivery = client.api("POST", "/projects/demo/agents/lead/message",
                                      dict(text="Please ask the helper.", log_id="main"))
        check("Owner message creates a thread (bundled uv, offline)", status == 202, delivery.get("thread_ref") or delivery)
        calls = wait_calls(client, 2)
        brief = [(c["agent_id"], c["purpose"] if "purpose" in c else c.get("kind"), c["state"], c.get("caller")) for c in calls]
        rung = [c for c in calls if c["agent_id"] == "helper"]
        check("`mas call` from a run starts the second agent once", len(calls) == 2 and len(rung) == 1
              and rung[0]["caller"] == dict(kind="agent", agent_id="lead")
              and {c["state"] for c in calls} == {"completed"}, brief)
        records = [json.loads(line) for line in (cli / "agent-record.jsonl").read_text(encoding="utf-8").splitlines()]
        for item in records:
            text = item["output"].replace(str(bundle), "<bundle>").replace("\n", " / ")
            note(f"agent {item['agent']}: {item['step']} -> exit {item['exit']}", text[:260])
        thread = client.api("GET", "/projects/demo/logs/main/threads/AGENT-001")[1]
        check("agent replies are in the thread", "Reply written by the helper through uv." in thread["markdown"]
              and "The helper has answered." in thread["markdown"], f"status {thread['metadata']['status']}")
        inbox = client.api("GET", "/inbox")[1]["items"]
        ask = "/projects/demo/logs/main/threads/ASK-001"
        question = client.api("GET", ask)[1]
        status, receipt = client.api("POST", ask + "/reply", dict(body="Owner answer: xin chào ✓",
                                     expected_revision=question["metadata"]["revision"]))
        after = client.api("GET", ask)[1]
        check("Owner reply to a thread (bundled uv, offline)", len(inbox) == 1 and status == 201
              and receipt["sync_state"] == "synced" and "Owner answer: xin chào ✓" in after["markdown"],
              f"{status}, {receipt.get('sync_state', receipt)}, thread now {after['metadata']['status']}")
        package = bundle / "python/Lib/site-packages/mas_backend"
        body = work / "direct.md"
        body.write_text("Written without uv.\n", encoding="utf-8")
        direct = subprocess.run([str(python), "-I", "-X", "utf8", str(package / "handoff_bridge.py"), "--cli",
                                 str(package / "vendor_handoff.py"), "--body-file", str(body), "--", "--root",
                                 str(work / "project"), "--state-dir", ".handoff", "reply", "AGENT-001", "--frm", "Owner",
                                 "--status", "answered"], env=env, capture_output=True, text=True, encoding="utf-8",
                                creationflags=NO_WINDOW)
        note("the same thread write started with the bundled Python directly, no uv", f"exit {direct.returncode}: {direct.stdout.strip()[:120]}{direct.stderr.strip()[:200]}")
        (work / "project/readme.md").write_text("hello", encoding="utf-8")
        status, file = client.api("GET", "/projects/demo/folders/root/files/content?path=readme.md")
        check("reading a file works without Git", status == 200 and file["content"] == "hello", status)
        status, answer = client.api("GET", "/projects/demo/folders/root/vcs/status")
        note("Git review without Git", f"{status} {answer.get('code', 'no error')}: {answer.get('message', '')}")
    finally:
        code = engine.stop()
    check("clean stop", isinstance(code, int) and not (work / "state/instance.json").exists(),
          f"exit code {code}, instance.json removed")
    programs = sorted({exe for exe, _ in engine.watch.programs.values()})
    note("programs started by the engine", [p.replace(str(bundle), "<bundle>").replace(str(work), "<work>") for p in programs])
    # Sampled about every 20 ms, so a very short program can be missed; the probe below does not depend on that.
    writers = [exe for exe, line in engine.watch.programs.values() if exe.lower().endswith("python.exe") and any("handoff" in a for a in line)]
    probe = subprocess.run([str(scripts / "uv.exe"), "run", "--no-project", "python", "-I", "-X", "utf8", "-c", "import sys; print(sys.executable)"],
                           env=dict(env, UV_OFFLINE="true", UV_CACHE_DIR=str(work / "state/uv-cache")), cwd=work / "state",
                           capture_output=True, text=True, encoding="utf-8", creationflags=NO_WINDOW).stdout.strip()
    check("thread writes run on the bundled Python", writers and set(writers) == {str(python)} and probe == str(python),
          f"{len(writers)} of 5 writes seen, all by {[w.replace(str(bundle), '<bundle>') for w in set(writers)]}; uv resolves to {probe.replace(str(bundle), '<bundle>')}")
    check("TCP connections of the whole tree stay on this PC", engine.watch.remote <= {"127.0.0.1", "::1"}, sorted(engine.watch.remote))
    now = tree_state(bundle)
    changed = [n for n in now if before.get(n) != now[n]] + [n for n in before if n not in now]
    check("the engine writes nothing into its own folder", not changed, changed[:5])
    written = sorted({"/".join(p.relative_to(profile).parts[:6]) for p in profile.rglob("*") if p.is_file()})
    note("files written into the (new) user folders", written[:12])


def negative(bundle, work, cli, proxy, name, first, extra):
    """What happens to an Owner message when the shell does not prepare the environment."""
    work = work / name
    env = environment(work / "profile", [*first, cli], dict(proxy, **extra))
    engine = Engine(bundle, env, work / "state", work / "engine.log")
    try:
        open_project(engine.client, work / "project")
        body = dict(text="Hello", log_id="main")
        answers = [engine.client.api("POST", "/projects/demo/agents/lead/message", body) for _ in range(2)]
    finally:
        engine.stop()
    return [f"{status} {answer.get('code', 'ok')}" for status, answer in answers]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--case", choices=PLACES, required=True)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    built, work = args.bundle.resolve(), args.work.resolve() / args.case
    if work.exists():
        shutil.rmtree(work)
    place = work / "installed" / PLACES[args.case][0]
    place.parent.mkdir(parents=True)
    cli = work / "agent-cli"
    cli.mkdir()
    compiler = Path(os.environ["SystemRoot"], "Microsoft.NET/Framework64/v4.0.30319/csc.exe")
    subprocess.run([str(compiler), "/nologo", "/optimize", f"/out:{cli / 'claude.exe'}", str(HERE / "FakeAgent.cs")],
                   check=True, creationflags=NO_WINDOW)
    denied, ready = work / "denied.jsonl", work / "proxy.txt"
    guard = subprocess.Popen([sys.executable, str(TOOLS / "net-deny-proxy/deny_proxy.py"), "--log", str(denied),
                              "--ready-file", str(ready)], stdout=subprocess.DEVNULL, creationflags=NO_WINDOW)
    shutil.move(built, place)
    try:
        while not ready.is_file() or not ready.read_text().strip():
            time.sleep(0.05)
        address = ready.read_text().strip()
        proxy = dict(HTTP_PROXY=address, HTTPS_PROXY=address, ALL_PROXY=address, NO_PROXY="127.0.0.1,localhost")
        print(f"bundle moved to {place}; proxy {address}")
        check("the build folder is gone", not built.exists(), built)
        asked = subprocess.run([str(place / "python/python.exe"), "-I", "-c", "import urllib.request as u; u.urlopen('http://example.invalid/')"],
                               env=environment(work / "profile-where", [], proxy), capture_output=True, text=True, creationflags=NO_WINDOW)
        control = denied.read_text(encoding="utf-8").splitlines() if denied.exists() else []
        check("control: the proxy refuses and logs a request from the bundled Python", len(control) == 1
              and "403" in asked.stderr, asked.stderr.strip().splitlines()[-1:] + control)
        plain = environment(work / "profile-where", [cli])
        missing = {}
        for tool in ("python", "python3", "py", "node", "npm", "uv", "git"):
            answer = subprocess.run(["where", tool], env=plain, capture_output=True, text=True, creationflags=NO_WINDOW)
            missing[tool] = answer.stdout.strip() or "not found"
        check("no Python, Node or uv on PATH", all(missing[t] == "not found" for t in ("python", "python3", "py", "node", "npm", "uv")), missing)
        note("PATH of the engine without its launcher settings", plain["PATH"].replace(str(work), "<work>"))
        main_flow(place, work / PLACES[args.case][1], cli, proxy)
        if args.case == "plain":
            scripts = place / "python/Scripts"
            note("Owner messages when the bundle's Scripts folder is not on the engine's PATH",
                 negative(place, work, cli, proxy, "no-path", [], {}))
            note("Owner messages when uv is found but UV_PYTHON is not set, on a PC without any Python",
                 negative(place, work, cli, proxy, "no-uv-python", [scripts], dict(UV_PYTHON_PREFERENCE="only-managed")))
        attempts = denied.read_text(encoding="utf-8").splitlines()[len(control):] if denied.exists() else []
        check("nothing asked the proxy for the internet", not attempts, attempts[:5])
    finally:
        for process in [*psutil.Process(guard.pid).children(recursive=True), psutil.Process(guard.pid)]:
            process.kill()  # our own proxy, by its process IDs
        guard.wait(10)
        time.sleep(0.5)
        remaining = left_over(work)
        check("no process left", not remaining, remaining)
        shutil.move(place, built)
    (args.work / f"result-{built.name}-{args.case}.json").write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    failed = [r["check"] for r in results if r["ok"] is False]
    print(f"\n{built.name}/{args.case}: {sum(r['ok'] is True for r in results)} passed, {len(failed)} failed {failed}")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
