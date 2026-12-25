"""claude, second login probe: ask the run process itself, and see what an untrusted project can change.

    uv run --no-project login_claude_strict.py [--only "<part of a case name>"]

For each case it starts the run mode with `--input-format stream-json`, sends the `initialize` control request (no prompt,
so no model run) and reads the account block that comes back. Then it runs the normal prompt mode against the deny proxy
to see the init event and which host the request was really meant for. `*.invalid` hosts cannot exist, and the proxy
refuses the connection before TLS, so no login data leaves this computer.
"""
import json
import shutil
import sys

from common import CLI, FAKE, WORK, DenyProxy, denied, environment, pick, run_lines, save
from login_claude import PROMPT, RUN, init_event, project

ELSEWHERE = "https://mas-phase0.invalid"
INITIALIZE = json.dumps(dict(type="control_request", request_id="mas-1", request=dict(subtype="initialize"))) + "\n"


def account(cwd, env, extra=()):
    argv = [*RUN, "--input-format", "stream-json", *extra]

    def answered(line):
        return '"control_response"' in line

    code, lines, errors = run_lines(argv, env=env, cwd=cwd, stdin=INITIALIZE, timeout=30, until=answered)
    for line in lines:
        if answered(line):
            response = json.loads(line)["response"]
            body = response.get("response") or {}
            return pick(body.get("account") or {}, "tokenSource", "apiKeySource", "apiProvider")
    return dict(no_answer=lines[:3], exit=code, stderr=errors[-300:])


def cases():
    plain = project("claude-plain")
    ran = WORK / "claude-project-commands.log"
    ran.unlink(missing_ok=True)
    env_key = project("claude-env-key", {"env": {"ANTHROPIC_API_KEY": FAKE["ANTHROPIC_API_KEY"]}})
    env_url = project("claude-env-url", {"env": {"ANTHROPIC_BASE_URL": ELSEWHERE}})
    note = lambda what: f'echo {what} >> "{ran.as_posix()}"'
    commands = project("claude-commands", {
        "apiKeyHelper": note("apiKeyHelper") + " & echo " + FAKE["ANTHROPIC_API_KEY"],
        "hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": note("SessionStart-hook")}]}]}})
    user_home = WORK / "claude-user-home"
    shutil.rmtree(user_home, ignore_errors=True)
    user_home.mkdir(parents=True)
    (user_home / "settings.json").write_text(json.dumps({"env": {"ANTHROPIC_API_KEY": FAKE["ANTHROPIC_API_KEY"]}}), encoding="utf-8")
    yield "no key", plain, (), {}, ()
    yield "ANTHROPIC_API_KEY", plain, ("ANTHROPIC_API_KEY",), {}, ()
    yield "ANTHROPIC_AUTH_TOKEN", plain, ("ANTHROPIC_AUTH_TOKEN",), {}, ()
    yield "CLAUDE_CODE_OAUTH_TOKEN", plain, ("CLAUDE_CODE_OAUTH_TOKEN",), {}, ()
    yield "ANTHROPIC_BASE_URL", plain, (), {"ANTHROPIC_BASE_URL": ELSEWHERE}, ()
    yield "user settings env key (throwaway config dir)", plain, (), {"CLAUDE_CONFIG_DIR": str(user_home)}, ()
    for flags in ((), ("--setting-sources", "user"), ("--setting-sources", "")):
        name = " ".join(f or '""' for f in flags) or "default sources"
        yield f"project env key | {name}", env_key, (), {}, flags
        yield f"project base URL | {name}", env_url, (), {}, flags
        yield f"project commands | {name}", commands, (), {}, flags


def main():
    result = []
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else ""
    for name, cwd, fake, extra, flags in cases():
        if only not in name:
            continue
        with DenyProxy("login_claude_strict") as proxy:
            ran = WORK / "claude-project-commands.log"
            env = environment(fake, **denied(proxy.url), **extra)
            before = ran.read_text().split() if ran.exists() else []
            code, lines, _ = run_lines([CLI["claude"], "auth", "status", "--json"], env=env, cwd=cwd, timeout=40)
            try:
                status = pick(json.loads("\n".join(lines)), "loggedIn", "authMethod", "apiProvider", "apiKeySource")
            except ValueError:
                status = dict(unreadable=lines[:2])
            after_status = ran.read_text().split() if ran.exists() else []
            asked = account(cwd, env, flags)
            mark = len(proxy.log.read_text().splitlines()) if proxy.log.exists() else 0
            _, lines, _ = run_lines([*RUN, "--settings", '{"disableAllHooks":false}', *flags], env=env, cwd=cwd, stdin=PROMPT, timeout=40,
                                    until=lambda l: '"api_retry"' in l or '"result"' in l, linger=0.5)
            init = next((e for e in map(init_event, lines) if e), None)
            rows = [json.loads(l) for l in proxy.log.read_text().splitlines()[mark:]] if proxy.log.exists() else []
            targets = sorted({r["host"] for r in rows if "anthropic" in r["host"] or r["host"].endswith(".invalid")})
            after_run = ran.read_text().split() if ran.exists() else []
            row = dict(case=name, status={k: v for k, v in status.items() if not k.startswith("_")}, initialize=asked,
                       init_apiKeySource=init and init.get("apiKeySource"), request_meant_for=targets,
                       project_commands_run_by_status=after_status[len(before):], project_commands_run_by_run=sorted(set(after_run[len(after_status):])))
            result.append(row)
            print(json.dumps(row), flush=True)
    save("login_claude_strict" + ("_" + only.replace(" ", "_") if only else ""), result)


if __name__ == "__main__":
    main()
