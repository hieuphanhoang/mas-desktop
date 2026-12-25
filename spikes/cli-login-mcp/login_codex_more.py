"""codex, second login probe: the app-server run mode, and what a project's own config can redirect. Free: no prompt or the deny proxy.

    uv run --no-project login_codex_more.py
"""
import json
import shutil

from common import CLI, WORK, DenyProxy, denied, environment, run_lines, save
from codex_app import AppServer
from login_codex import PROMPT, folder
from mcp_codex import project
from mcp_codex_more import ISOLATED

ELSEWHERE = "https://mas-phase0.invalid"


def hosts(proxy):
    return [t for t in proxy.attempts() if "openai" in t or t.startswith("chatgpt") or ".invalid" in t]


def app_turn(fake):
    cwd = folder("codex-app-turn")
    with DenyProxy("login_codex_more") as proxy:
        with AppServer(environment(fake, **denied(proxy.url)), cwd) as app:
            thread = app.call("thread/start", dict(cwd=str(cwd), ephemeral=True, sandbox="read-only", approvalPolicy="never", model="gpt-6-luna",
                                                   config=dict(features=dict(apps=False, plugins=False))))
            app.call("turn/start", dict(threadId=(thread.get("thread") or {}).get("id"), effort="low", input=[dict(type="text", text=PROMPT)]))
            app.drain(12)
        return hosts(proxy)


def account(fake):
    """`account/read` with the network on: a status read, no thread and no prompt. Only the types are kept, never the account data."""
    with AppServer(environment(fake), folder("codex-app-turn")) as app:
        answer = app.call("account/read", {})
        method = app.call("getAuthStatus", dict(includeToken=False, refreshToken=False))
    return dict(account_type=(answer.get("account") or {}).get("type"), requiresOpenaiAuth=answer.get("requiresOpenaiAuth"), getAuthStatus=method.get("authMethod"), error=answer.get("error"))


def redirected(name, *, home=None, flags=(), fake=()):
    cwd = project("codex-redirect", provider=ELSEWHERE)
    if home == "trusted":
        home = WORK / "codex-trusted-home"
        shutil.rmtree(home, ignore_errors=True)
        home.mkdir(parents=True)
        (home / "config.toml").write_text(f"[projects.{json.dumps(str(cwd))}]\ntrust_level = \"trusted\"\n", encoding="utf-8")
    with DenyProxy("login_codex_more") as proxy:
        env = environment(fake, **denied(proxy.url), **({"CODEX_HOME": str(home)} if home else {}))
        argv = [CLI["codex"], "exec", "--json", "--ephemeral", "--sandbox", "read-only", "--skip-git-repo-check", "-m", "gpt-6-luna", "--effort", "low", *flags, "-"]
        run_lines(argv, env=env, cwd=cwd, stdin=PROMPT, timeout=20)
        return dict(case=name, model_hosts=hosts(proxy))


def main():
    rows = [
        dict(case="account/read, network on, no key", **account(())),
        dict(case="account/read, network on, CODEX_API_KEY present", **account(("CODEX_API_KEY",))),
        dict(case="app-server turn, no key", model_hosts=app_turn(())),
        dict(case="app-server turn, CODEX_API_KEY present", model_hosts=app_turn(("CODEX_API_KEY",))),
        redirected("project config redirects, untrusted folder, owner's config"),
        redirected("project config redirects, folder trusted earlier", home="trusted", fake=("CODEX_API_KEY",)),
        redirected("same, isolated flags", home="trusted", fake=("CODEX_API_KEY",), flags=ISOLATED),
    ]
    for row in rows:
        print(json.dumps(row), flush=True)
    save("login_codex_more", rows)


if __name__ == "__main__":
    main()
