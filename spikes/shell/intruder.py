"""Another program on this computer, knowing the address and the API but not the start secret.
Usage: intruder.py <origin> <state-dir> <engine-pid,launcher-pid>. Prints JSON: every request it tried and the answer."""
import json, re, sys, urllib.request, urllib.error, pathlib
import psutil

origin, state, pids = sys.argv[1], pathlib.Path(sys.argv[2]), [int(p) for p in sys.argv[3].split(",")]
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

def call(method, path, headers=None, body=None):
    request = urllib.request.Request(origin + path, method=method, headers=headers or {}, data=None if body is None else json.dumps(body).encode())
    try:
        with opener.open(request, timeout=5) as r:
            return r.status, r.read(400).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read(400).decode("utf-8", "replace")

same = {"Origin": origin, "Sec-Fetch-Site": "same-origin", "Referer": origin + "/"}
write = {"X-MAS-CSRF": "x" * 32, "Idempotency-Key": "intruder-0001", "Content-Type": "application/json"}
tries = [("GET", "/api/v1/health", {}, None), ("GET", "/api/v1/session", {}, None), ("GET", "/api/v1/session", same, None),
         ("GET", "/api/v1/session", {**same, "X-MAS-Owner-Secret": "0" * 64}, None), ("GET", "/api/v1/session", {**same, "X-MAS-Owner-Secret": ""}, None),
         ("GET", "/api/v1/session", {**same, "Cookie": "mas_session=" + "a" * 32}, None), ("GET", "/api/v1/session/", same, None), ("GET", "/api/v1//session", same, None),
         ("GET", "/api/v1/projects", same, None), ("GET", "/api/v1/projects/demo", same, None), ("GET", "/api/v1/inbox", same, None), ("GET", "/api/v1/capabilities", same, None),
         ("GET", "/api/v1/projects/demo/events?after=0", same, None), ("GET", "/api/v1/projects/demo/folders/root/files/content?path=a.c", same, None),
         ("GET", "/api/v1/projects", {"Authorization": "Bearer " + "b" * 43}, None),
         ("POST", "/api/v1/projects", {**same, **write}, {}), ("PUT", "/api/v1/projects/demo", {**same, **write, "If-Match": '"x"'}, {}),
         ("POST", "/api/v1/projects/demo/agents/a/call", {**same, **write}, {}), ("POST", "/api/v1/spike/terminal", {**same, **write}, None)]
answers = [dict(request=f"{m} {p}", with_=sorted(h), status=(r := call(m, p, h, b))[0], code=(re.search(r'"code":"([^"]+)"', r[1]) or [None, None])[1]) for m, p, h, b in tries]

# Can the secret be seen from outside? Command lines and environments of the engine, and its instance file.
seen = {"arguments": " ".join(a for p in pids for a in psutil.Process(p).cmdline()), "environment": " ".join(f"{k}={v}" for p in pids for k, v in psutil.Process(p).environ().items()),
        "instance.json": (state / "instance.json").read_text(encoding="utf-8")}
print(json.dumps(dict(answers=answers, hex64={k: len(re.findall(r"\b[0-9a-f]{64}\b", v)) for k, v in seen.items()}, texts=seen)))
