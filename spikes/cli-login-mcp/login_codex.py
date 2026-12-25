"""Which login pays: codex. Compares its status outputs with the run mode MAS uses (`codex exec --json`).

    uv run --no-project login_codex.py [--throwaway-only]

Free: every request is refused by the deny proxy before TLS. The refused host tells which login the run picked: ChatGPT
runs go to chatgpt.com, API key runs to api.openai.com. The first half uses an empty CODEX_HOME in work/, where no real
login exists, and checks that no login file appears there; only then the owner's CODEX_HOME is used, and nothing in it is
opened: its login file is compared by size and time only.
"""
import json
import os
from pathlib import Path
import shutil
import sys

from common import CLI, WORK, DenyProxy, denied, environment, redact, run_lines, save
from codex_app import AppServer

PROMPT = "Reply with the single word OK"
CASES = [("no key", ()), ("OPENAI_API_KEY", ("OPENAI_API_KEY",)), ("CODEX_API_KEY", ("CODEX_API_KEY",)), ("CODEX_ACCESS_TOKEN", ("CODEX_ACCESS_TOKEN",)),
         ("OPENAI_API_KEY + CODEX_API_KEY", ("OPENAI_API_KEY", "CODEX_API_KEY"))]


def folder(name):
    root = WORK / "projects" / name
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    return root


def account(env, cwd):
    with AppServer(env, cwd) as app:
        read = app.call("account/read", dict(refreshToken=False))
        old = app.call("getAuthStatus", dict(includeToken=False, refreshToken=False))
        info = read.get("account") if isinstance(read, dict) else None
        return dict(account_type=info and info.get("type"), requiresOpenaiAuth=read.get("requiresOpenaiAuth") if isinstance(read, dict) else None,
                    error=read.get("error"), getAuthStatus=old.get("authMethod", old.get("error")) if isinstance(old, dict) else None)


def run(env, cwd, flags, model="gpt-6-luna"):
    with DenyProxy("login_codex") as proxy:
        argv = [CLI["codex"], "exec", "--json", "--ephemeral", "--sandbox", "read-only", "--skip-git-repo-check", "-m", model,
                "-c", 'model_reasoning_effort="low"', *flags, "-"]
        code, lines, errors = run_lines(argv, env={**env, **denied(proxy.url)}, cwd=cwd, stdin=PROMPT, timeout=25)
        events = []
        for line in lines:
            try:
                value = json.loads(line)
            except ValueError:
                continue
            text = value.get("message") or (value.get("error") or {}).get("message") or ""
            events.append(value.get("type", "?") + (": " + redact(text)[:160] if text else ""))
        return dict(exit=code, refused=[t for t in proxy.attempts()], events=sorted(set(events))[:6], stderr=redact(errors.strip())[-300:])


def stat(path):
    return (os.stat(path).st_size, os.stat(path).st_mtime_ns) if path.exists() else None


def half(name, home):
    rows = []
    login_file = (home or Path.home() / ".codex") / "auth.json"
    before = stat(login_file)
    for case, fake in CASES:
        if stat(login_file) != before:
            raise SystemExit("the login file changed: stopping")
        cwd = folder("codex-plain")
        env = environment(fake, **({"CODEX_HOME": str(home)} if home else {}))
        with DenyProxy("login_codex") as proxy:
            shut = {**env, **denied(proxy.url)}
            code, lines, errors = run_lines([CLI["codex"], "login", "status"], env=shut, cwd=cwd, timeout=30)
            status = redact(" ".join(lines + errors.split("\n"))).strip()
            app = account(shut, cwd)
        row = dict(home=name, case=case, login_status=dict(exit=code, text=status[:200]), app_server=app, run=run(env, cwd, ["--ignore-user-config"]))
        if home:
            row["files_in_home_like_auth"] = sorted(p.name for p in home.rglob("*") if "auth" in p.name.lower() or "cred" in p.name.lower())
        rows.append(row)
        print(json.dumps(row), flush=True)
    return rows


def main():
    empty = WORK / "codex-empty-home"
    shutil.rmtree(empty, ignore_errors=True)
    empty.mkdir(parents=True)
    rows = half("empty throwaway CODEX_HOME", empty)
    if "--throwaway-only" not in sys.argv:
        login_file = Path.home() / ".codex/auth.json"
        before = stat(login_file)
        rows += half("owner's CODEX_HOME", None)
        rows.append(dict(owner_login_file_unchanged=stat(login_file) == before, exists=before is not None))
        print(json.dumps(rows[-1]))
    save("login_codex", rows)


if __name__ == "__main__":
    main()
